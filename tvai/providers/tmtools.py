"""Provider cho tmtools.io.vn (POST /v1/generate, multipart/form-data)."""
from __future__ import annotations

import base64
import contextlib
import mimetypes
import time
from pathlib import Path

import httpx

from .base import COST, GenRequest, GenResult, Provider, ProviderError

# Mã lỗi -> (tên, gửi lại an toàn?, không rõ đã trừ credit?)
_ERRORS = {
    400: ("bad_request", False, False),
    401: ("unauthorized", False, False),
    402: ("out_of_credits", False, False),
    # 409: đang có tác vụ trùng chạy. Gửi lại sau khi nó xong sẽ tạo thêm 1 tác vụ
    # và bị trừ tiền lần nữa -> không tự gửi lại.
    409: ("duplicate_running", False, False),
    413: ("file_too_large", False, False),
    422: ("invalid_params", False, False),
    429: ("rate_limited", True, False),
    # 502/504 từ nginx: máy chủ phía sau có thể vẫn đang render và đã trừ credit.
    502: ("bad_gateway", False, True),
    503: ("server_busy", True, False),
    504: ("gateway_timeout", False, True),
}


class TMToolsProvider(Provider):
    name = "tmtools"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://tmtools.io.vn",
        server: str = "auto",
        timeout: float = 300.0,
        max_retries: int = 3,
    ) -> None:
        if not api_key:
            raise ProviderError("no_api_key", "Thiếu TMTOOLS_API_KEY trong file .env")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.server = server
        self.timeout = timeout
        self.max_retries = max_retries

    # ------------------------------------------------------------------ helpers
    def _client(self, read_timeout: float = 60.0) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=httpx.Timeout(30.0, read=read_timeout, write=180.0),
            follow_redirects=True,
        )

    @staticmethod
    def _file(stack: contextlib.ExitStack, path: Path):
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return (path.name, stack.enter_context(open(path, "rb")), mime)

    @staticmethod
    def _error(r: httpx.Response) -> ProviderError:
        try:
            detail = r.json().get("detail", r.text)
        except Exception:
            detail = r.text[:500]
        code, retry_safe, charged_unknown = _ERRORS.get(
            r.status_code, (f"http_{r.status_code}", False, r.status_code >= 500)
        )
        return ProviderError(
            code,
            str(detail),
            status=r.status_code,
            retry_safe=retry_safe,
            charged_unknown=charged_unknown,
        )

    # ----------------------------------------------------------------- generate
    def generate(self, req: GenRequest) -> GenResult:
        data = {
            "prompt": req.prompt,
            "mode": req.kind,
            "aspect_ratio": req.aspect_ratio,
            "server": self.server,
            "response_format": "url",
        }
        for attempt in range(self.max_retries + 1):
            with contextlib.ExitStack() as stack:
                files = []
                if req.first_frame:
                    files.append(("file", self._file(stack, req.first_frame)))
                for ref in req.references:
                    files.append(("reference_files", self._file(stack, ref)))
                try:
                    with self._client(self.timeout) as client:
                        r = client.post("/v1/generate", data=data, files=files or None)
                except httpx.ConnectError as e:
                    # Chưa kết nối được -> chắc chắn chưa gửi, gửi lại an toàn.
                    if attempt < self.max_retries:
                        time.sleep(5 * 2**attempt)
                        continue
                    raise ProviderError("connect_error", str(e), retry_safe=True) from e
                except httpx.TimeoutException as e:
                    raise ProviderError(
                        "timeout_unknown",
                        f"Hết {self.timeout:.0f}s chờ mà chưa có kết quả. Tác vụ có thể vẫn "
                        "đang chạy và đã trừ credit: xem `python -m tvai history` trước khi gửi lại.",
                        charged_unknown=True,
                    ) from e
                except httpx.TransportError as e:
                    raise ProviderError("network_error", str(e), charged_unknown=True) from e

            if r.status_code == 200:
                break
            err = self._error(r)
            if err.retry_safe and attempt < self.max_retries:
                try:
                    wait = float(r.headers.get("retry-after") or 0)
                except ValueError:
                    wait = 0
                time.sleep(min(wait or 5 * 2**attempt, 60))
                continue
            raise err

        j = r.json()
        if j.get("status") in ("queued", "processing") and j.get("task_id"):
            j = self._wait_task(j)  # máy chủ chạy bất đồng bộ: trả task_id rồi mình hỏi trạng thái
        if j.get("status") not in (None, "success"):
            raise ProviderError("generation_failed", str(j)[:500], charged_unknown=True)
        self._save_output(j, req.out_path)
        return GenResult(
            task_id=str(j.get("task_id", "")),
            kind=req.kind,
            path=req.out_path,
            cost=float(j.get("cost") or COST[req.kind]),
            remaining_credits=j.get("remaining_credits"),
            server_node=j.get("server_node"),
            raw={k: v for k, v in j.items() if k not in ("b64_json", "data_url")},
        )

    def _wait_task(self, j: dict, every: float = 15.0, limit: float = 2400.0) -> dict:
        """Chờ tác vụ đã xếp hàng chạy xong (GET /v1/tasks/<id>). Đã trừ credit, nên hết giờ thì báo
        charged_unknown để lấy về sau bằng fetch-task, không gửi lại."""
        tid = str(j["task_id"])
        start = time.time()
        while time.time() - start < limit:
            time.sleep(every)
            try:
                with self._client() as client:
                    r = client.get(f"/v1/tasks/{tid}")
            except httpx.HTTPError:
                continue
            if r.status_code != 200:
                continue
            t = r.json()
            st = str(t.get("task_status") or "").lower()
            if st in ("completed", "success", "done"):
                if not (t.get("download_url") or t.get("result_url") or t.get("url")):
                    t.update(next((h for h in self.history(50) if h.get("id") == tid), {}))
                url = t.get("download_url") or t.get("result_url") or t.get("url")
                return {**j, **t, "status": "success", "task_id": tid, "download_url": url}
            if st in ("failed", "error", "cancelled", "canceled"):
                raise ProviderError("generation_failed", f"Tác vụ {tid} thất bại: {str(t)[:300]}",
                                    charged_unknown=True)
        raise ProviderError("timeout_unknown", f"Tác vụ {tid} chạy quá {limit:.0f}s chưa xong.",
                            charged_unknown=True)

    def _save_output(self, j: dict, out: Path) -> None:
        out.parent.mkdir(parents=True, exist_ok=True)
        url = j.get("download_url") or j.get("url")
        if url:
            full = url if url.startswith("http") else f"{self.base_url}{url}"
            # File chỉ được giữ 24h trên máy chủ -> tải về ngay.
            with self._client(300.0) as client, client.stream("GET", full) as r:
                if r.status_code != 200:
                    raise ProviderError(
                        "download_failed",
                        f"Tải {full} lỗi HTTP {r.status_code}. Đã trừ credit, thử tải lại thủ công.",
                        status=r.status_code,
                    )
                with open(out, "wb") as f:
                    for chunk in r.iter_bytes():
                        f.write(chunk)
        elif j.get("b64_json"):
            out.write_bytes(base64.b64decode(j["b64_json"]))
        else:
            raise ProviderError("no_output", f"Phản hồi không có download_url: {str(j)[:300]}")
        _ensure_png(out)


    # ------------------------------------------------------------------- others
    def balance(self) -> float | None:
        with self._client() as client:
            r = client.get("/v1/user/balance")
        if r.status_code != 200:
            raise self._error(r)
        j = r.json()
        for key in ("credits", "balance", "remaining_credits"):
            if key in j:
                return float(j[key])
        return None

    def history(self, limit: int = 20) -> object:
        with self._client() as client:
            r = client.get("/api/user/history", params={"limit": limit})
        if r.status_code != 200:
            raise self._error(r)
        return r.json()

    def download_task(self, task: dict, out: Path) -> None:
        url = task.get("download_url") or task.get("result_url") or task.get("url")
        if not url:
            raise ProviderError("no_output", f"Tác vụ {task.get('id')} không có đường dẫn kết quả")
        self._save_output({"download_url": url}, out)


def _ensure_png(path: Path) -> None:
    """Máy chủ trả ảnh WebP/JPEG dù đường dẫn ghi .png -> chuyển sang PNG thật cho khớp tên file."""
    if path.suffix.lower() != ".png":
        return
    with open(path, "rb") as f:
        head = f.read(12)
    if head.startswith(b"\x89PNG"):
        return
    from .. import media

    tmp = path.with_name(path.stem + ".src")
    path.replace(tmp)
    try:
        media.ffmpeg(["-i", str(tmp), "-frames:v", "1", str(path)])
    finally:
        tmp.unlink(missing_ok=True)
