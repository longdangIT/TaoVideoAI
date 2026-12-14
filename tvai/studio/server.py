"""TaoVideoAI Studio: giao diện dựng phim chạy trên máy (http://127.0.0.1:<port>).

Server dùng thư viện chuẩn của Python. Mọi thao tác tốn credit hoặc ghi nhận duyệt đều đi qua
CLI `python -m tvai ...`, nên vẫn giữ nguyên các rào chắn: ngân sách, mỗi cảnh chỉ tạo 1 lần,
kiểm tra phiên bản, ghép âm thanh vào prompt.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from ..config import PROJECTS_DIR, ROOT
from ..project import Project, ProjectError, read_json
from . import edit as edit_mod
from . import media_cache
from . import youtube as yt_mod

STATIC = Path(__file__).parent / "static"
TOKEN = secrets.token_urlsafe(24)
SHOT_RE = re.compile(r"^\d{3}$")
SLUG_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
TRANSITIONS = ["continue", "cut", "scene_change", "time_skip", "flashback", "parallel"]
EDITABLE_TEXT = ["beat", "camera", "lighting", "ambience", "narration", "keyframe_prompt", "video_prompt"]

mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("text/javascript", ".js")

# ------------------------------------------------------------------ jobs
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


def _busy_job() -> dict | None:
    with JOBS_LOCK:
        for j in JOBS.values():
            if j["status"] == "running" and j["heavy"]:
                return j
    return None


def start_job(title: str, cmd: list[str], heavy: bool, on_done=None) -> dict:
    job = {"id": uuid.uuid4().hex[:10], "title": title, "status": "running", "code": None,
           "lines": [], "heavy": heavy, "started": time.time(), "result": None}
    with JOBS_LOCK:
        JOBS[job["id"]] = job

    def run():
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        try:
            proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    env=env, text=True, encoding="utf-8", errors="replace", bufsize=1)
            buf = ""
            while True:
                ch = proc.stdout.read(1)
                if not ch:
                    break
                if ch in "\r\n":  # ffmpeg -stats ghi đè dòng bằng \r
                    if buf:
                        # dòng tiến độ của ffmpeg: ghi đè dòng trước thay vì thêm mới
                        if buf.startswith("frame=") and job["lines"] and job["lines"][-1].startswith("frame="):
                            job["lines"][-1] = buf
                        else:
                            job["lines"].append(buf)
                    buf = ""
                else:
                    buf += ch
            if buf:
                job["lines"].append(buf)
            job["code"] = proc.wait()
        except Exception as e:  # noqa: BLE001
            job["lines"].append(f"Lỗi: {e}")
            job["code"] = 1
        if on_done and job["code"] == 0:
            try:
                job["result"] = on_done()
            except Exception as e:  # noqa: BLE001
                job["lines"].append(f"Lỗi: {e}")
        job["status"] = "done" if job["code"] == 0 else "failed"

    threading.Thread(target=run, daemon=True).start()
    return job


def tvai_cmd(*args: str) -> list[str]:
    return [sys.executable, "-m", "tvai", *args]


def run_tvai(*args: str) -> tuple[int, str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run(tvai_cmd(*args), cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return p.returncode, (p.stdout + p.stderr).strip()


# ------------------------------------------------------------------ data
def _rel_url(p: Project, path: Path) -> str | None:
    if not path.exists():
        return None
    rel = path.relative_to(p.dir).as_posix()
    return f"/media/{p.slug}/{rel}?v={path.stat().st_mtime_ns}"


def shot_media(p: Project) -> dict[str, dict]:
    out = {}
    for sid in p.shot_ids():
        m = media_cache.prepare(p.shot_dir(sid))
        if m:
            out[sid] = m
    return out


def project_payload(slug: str) -> dict:
    p = Project(slug)
    medias = shot_media(p)
    durations = {sid: m["duration"] for sid, m in medias.items()}
    shots = []
    for sid in p.shot_ids():
        s = p.load_shot(sid)
        sd = p.shot_dir(sid)
        m = medias.get(sid)
        budget = p.meta["budget"]
        allowed = {st: 1 + int(budget.get("max_retries_per_stage", 0)) + int(s.get("extra_attempts", {}).get(st, 0))
                   for st in ("keyframe", "video")}
        shots.append({
            **{k: s.get(k) for k in ("id", "status", "beat", "transition", "camera", "lighting",
                                     "ambience", "dialogue", "narration", "consistency_prefix",
                                     "keyframe_prompt", "video_prompt", "characters", "location",
                                     "approved", "summary", "feedback", "attempts")},
            "allowed": allowed,
            "keyframe_url": _rel_url(p, sd / "keyframe.png"),
            "last_url": _rel_url(p, sd / "last.png"),
            "video_url": _rel_url(p, sd / "video.mp4"),
            "audio_url": _rel_url(p, sd / "studio" / "audio.m4a") if m and m["has_audio"] else None,
            "filmstrip_url": _rel_url(p, sd / "studio" / "filmstrip.jpg") if m else None,
            "media": {k: v for k, v in m.items() if k != "key"} if m else None,
        })
    assets = {}
    for kind in ("character", "location"):
        items = []
        for a in p.list_assets(kind):
            versions = []
            for v in a.get("versions", []):
                versions.append({
                    "id": v["id"], "label": v.get("label", ""), "description": v.get("description", ""),
                    "approved": v.get("approved", False), "voice": v.get("voice", ""),
                    "images": {view: _rel_url(p, p.version_image(kind, a["id"], v["id"], view))
                               for view in v.get("prompts", {})},
                })
            items.append({"id": a["id"], "name": a.get("name", ""), "role": a.get("role", ""),
                          "voice": a.get("voice", ""), "versions": versions})
        assets[kind] = items
    renders = sorted((p.dir / "renders").glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)
    return {
        "slug": slug,
        "title": p.meta.get("title", slug),
        "aspect_ratio": p.meta.get("aspect_ratio", "16:9"),
        "provider": p.meta.get("provider"),
        "budget": {"max": p.meta["budget"]["max_credits"], "spent": p.spent()},
        "approvals": p.meta.get("approvals", {}),
        "review_mode": p.review_mode,
        "dialogue_language": p.meta.get("audio", {}).get("dialogue_language", ""),
        "state": p.state(),
        "shots": shots,
        "assets": assets,
        "edit": edit_mod.load(p, durations),
        "renders": [{"name": r.name, "url": _rel_url(p, r)} for r in renders[:10]],
    }


def save_shot_fields(slug: str, sid: str, body: dict) -> dict:
    p = Project(slug)
    shot = p.load_shot(sid)
    if shot.get("status") == "done":
        raise ProjectError(f"Cảnh {sid} đã chốt, không sửa phân cảnh được nữa.")
    for k in EDITABLE_TEXT:
        if k in body:
            shot[k] = str(body[k] or "")
    if "transition" in body:
        t = str(body["transition"] or "")
        if t and t not in TRANSITIONS:
            raise ProjectError(f"transition không hợp lệ: {t}")
        shot["transition"] = t
    if "consistency_prefix" in body:
        shot["consistency_prefix"] = bool(body["consistency_prefix"])
    if "dialogue" in body:
        lines = []
        for d in body["dialogue"] or []:
            if isinstance(d, dict) and str(d.get("line", "")).strip():
                lines.append({"speaker": str(d.get("speaker", "")), "line": str(d["line"]),
                              "delivery": str(d.get("delivery", ""))})
        shot["dialogue"] = lines
    if "actions" in body and isinstance(body["actions"], dict):
        for c in shot.get("characters", []):
            if c.get("id") in body["actions"]:
                c["action"] = str(body["actions"][c["id"]] or "")
    p.save_shot(shot)
    return {"ok": True}


# ------------------------------------------------------------------ http
class Handler(BaseHTTPRequestHandler):
    server_version = "TaoVideoAIStudio/1.0"

    def log_message(self, fmt, *args):  # giữ terminal gọn
        pass

    # --- helpers
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _json(self, data, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, msg: str, status: int = 400) -> None:
        self._json({"error": msg}, status)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 5_000_000:
            raise ProjectError("Dữ liệu gửi lên quá lớn")
        raw = self.rfile.read(n) if n else b"{}"
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ProjectError("Dữ liệu phải là object JSON")
        return data

    def _send_file(self, path: Path, html_token: bool = False) -> None:
        if not path.is_file():
            self._error("Không có file", 404)
            return
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if html_token:
            body = path.read_text(encoding="utf-8").replace("{{TOKEN}}", TOKEN).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        size = path.stat().st_size
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        status = 200
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    if m.group(2):
                        end = min(int(m.group(2)), size - 1)
                elif m.group(2):
                    start = max(size - int(m.group(2)), 0)
                if start > end or start >= size:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            pass

    def _project_file(self, slug: str, rel: str) -> Path | None:
        if not SLUG_RE.match(slug):
            return None
        base = (PROJECTS_DIR / slug).resolve()
        target = (base / rel).resolve()
        if base not in target.parents:
            return None
        # không bao giờ phục vụ file bí mật hay sổ sách
        if target.suffix.lower() in (".env", ".jsonl") or target.name.startswith("."):
            return None
        return target

    # --- routes
    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            self._error("Host không hợp lệ", 403)
            return
        url = urlparse(self.path)
        parts = [unquote(x) for x in url.path.split("/") if x]
        try:
            if not parts:
                self._send_file(STATIC / "index.html", html_token=True)
            elif parts == ["youtube"]:
                self._send_file(STATIC / "youtube.html", html_token=True)
            elif parts[0] == "static" and len(parts) == 2 and re.match(r"^[\w.\-]+$", parts[1]):
                self._send_file(STATIC / parts[1])
            elif parts[0] == "media" and len(parts) >= 3:
                f = self._project_file(parts[1], "/".join(parts[2:]))
                if f is None:
                    self._error("Không được phép", 403)
                else:
                    self._send_file(f)
            elif parts == ["api", "projects"]:
                items = []
                for d in sorted(PROJECTS_DIR.glob("*/project.json")):
                    m = read_json(d)
                    items.append({"slug": d.parent.name, "title": m.get("title", d.parent.name),
                                  "provider": m.get("provider")})
                self._json(items)
            elif len(parts) == 3 and parts[:2] == ["api", "project"]:
                self._json(project_payload(parts[2]))
            elif len(parts) == 3 and parts[:2] == ["api", "youtube"] and SLUG_RE.match(parts[2]):
                self._json(yt_mod.payload(parts[2], _rel_url))
            elif len(parts) == 3 and parts[:2] == ["api", "job"]:
                job = JOBS.get(parts[2])
                if not job:
                    self._error("Không có tác vụ", 404)
                else:
                    self._json({k: job[k] for k in ("id", "title", "status", "code", "lines", "result")})
            else:
                self._error("Không tìm thấy", 404)
        except (ProjectError, FileNotFoundError, ValueError) as e:
            self._error(str(e))
        except Exception as e:  # noqa: BLE001
            self._error(f"Lỗi máy chủ: {e}", 500)

    def do_POST(self):  # noqa: N802
        if not self._host_ok() or self.headers.get("X-TVAI-Token") != TOKEN:
            self._error("Không được phép", 403)
            return
        parts = [unquote(x) for x in urlparse(self.path).path.split("/") if x]
        try:
            body = self._body()
            if len(parts) < 4 or parts[:2] != ["api", "project"] or not SLUG_RE.match(parts[2]):
                self._error("Không tìm thấy", 404)
                return
            slug, action = parts[2], parts[3]
            p = Project(slug)

            if action == "edit":
                durations = {sid: m["duration"] for sid, m in shot_media(p).items()}
                self._json(edit_mod.save(p, body.get("clips", []), durations))

            elif action == "youtube":
                self._json(yt_mod.save(p, body))

            elif action == "youtube_thumb":
                try:
                    n = int(body.get("index", 0))
                except (TypeError, ValueError):
                    raise ProjectError("Số thứ tự thumbnail không hợp lệ") from None
                f = yt_mod.save_thumb(p, n, str(body.get("data", "")))
                self._json({"ok": True, "path": str(f), "url": _rel_url(p, f), "bytes": f.stat().st_size})

            elif action == "shot" and len(parts) == 5 and SHOT_RE.match(parts[4]):
                self._json(save_shot_fields(slug, parts[4], body))

            elif action == "approve":
                sid = str(body.get("shot", ""))
                if not SHOT_RE.match(sid):
                    raise ProjectError("Thiếu số cảnh")
                code, out = run_tvai("approve", slug, "shot", sid)
                self._json({"code": code, "output": out})

            elif action == "mode":
                mode = body.get("mode")
                if mode not in ("manual", "auto"):
                    raise ProjectError("Chế độ: manual | auto")
                code, out = run_tvai("mode", slug, mode)
                self._json({"code": code, "output": out})

            elif action == "reject":
                sid = str(body.get("shot", ""))
                note = str(body.get("note", "")).strip()
                redo = "keyframe" if body.get("redo") == "keyframe" else "video"
                if not SHOT_RE.match(sid) or not note:
                    raise ProjectError("Cần số cảnh và nội dung góp ý")
                code, out = run_tvai("reject-shot", slug, sid, "--note", note, "--redo", redo)
                self._json({"code": code, "output": out})

            elif action == "render":
                sid = str(body.get("shot", ""))
                stage = body.get("stage")
                dry = bool(body.get("dry_run", True))
                if not SHOT_RE.match(sid) or stage not in ("keyframe", "video"):
                    raise ProjectError("Cần số cảnh và bước keyframe|video")
                if not dry and _busy_job():
                    self._error("Đang có một tác vụ render/xuất phim chạy, chờ nó xong đã.", 409)
                    return
                args = ["render", slug, sid, stage] + (["--dry-run"] if dry else [])
                title = f"{'Xem trước' if dry else 'Render'} {stage} cảnh {sid}"
                self._json(start_job(title, tvai_cmd(*args), heavy=not dry))

            elif action == "export":
                if _busy_job():
                    self._error("Đang có một tác vụ render/xuất phim chạy, chờ nó xong đã.", 409)
                    return
                res = body.get("resolution", "720p")
                if res not in ("720p", "1080p"):
                    raise ProjectError("Độ phân giải: 720p | 1080p")
                out = edit_mod.export_path(p)
                cmd = tvai_cmd("export", slug, "--resolution", res, "--out", str(out))
                rel = out.relative_to(p.dir).as_posix()
                job = start_job("Xuất phim", cmd, heavy=True,
                                on_done=lambda: {"path": str(out), "url": f"/media/{slug}/{rel}"})
                self._json(job)
            else:
                self._error("Không tìm thấy", 404)
        except (ProjectError, FileNotFoundError, ValueError, json.JSONDecodeError) as e:
            self._error(str(e))
        except Exception as e:  # noqa: BLE001
            self._error(f"Lỗi máy chủ: {e}", 500)


def serve(slug: str | None = None, port: int = 8765, open_browser: bool = True) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/" + (f"#{slug}" if slug else "")
    print(f"TaoVideoAI Studio đang chạy: {url}  (Ctrl+C để dừng)", flush=True)
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
