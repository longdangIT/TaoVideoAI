"""Tạo ảnh (hoặc video) hàng loạt từ file CSV (cột prompt) qua tmtools.

tmtools không có endpoint tạo hàng loạt: mỗi ảnh là một lần gọi POST /v1/generate.
Lệnh này gọi lần lượt (có thể vài luồng song song), lưu ảnh theo thứ tự và ghi sổ.

Ảnh lưu chung một thư mục, đặt tên theo scene_id của dòng: 008_image.png, 009_image.png…
Thư mục có thêm index.csv ghi ảnh nào ứng với scene_id / dòng nào trong CSV.
Với --media video: tạo video từ các dòng media_type=video, lưu 001_video.mp4… vào thư mục 'video'.

    python -m tvai batch-images <file.csv>                  # chỉ xem trước, không tốn credit
    python -m tvai batch-images <file.csv> --run --limit 3  # tạo thử 3 ảnh đầu
    python -m tvai batch-images <file.csv> --run            # tạo tất cả ảnh còn thiếu

An toàn:
- Không có --run thì chỉ liệt kê việc sẽ làm và số credit dự tính.
- Ảnh đã có trong thư mục thì bỏ qua, nên chạy lại sẽ làm tiếp phần còn thiếu.
- Gặp lỗi hết credit, sai key, hoặc lỗi không rõ đã bị trừ credit hay chưa thì dừng cả loạt,
  không tự gửi lại.
- --max-credits chặn tổng số credit được dùng trong một lần chạy.
"""
from __future__ import annotations

import csv
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from .providers import GenRequest, ProviderError, get_provider
from .providers.base import COST

STOP_CODES = {"out_of_credits", "unauthorized", "no_api_key"}
# Thử nghiệm 06/12/2026: chỉ dẫn đặt ở ký tự ~2.940 vẫn có tác dụng, ở ~3.165 thì bị bỏ qua.
SAFE_CHARS = 2900


def _p(msg: str = "") -> None:
    print(msg, flush=True)


def load_rows(csv_path: Path, media: str, prompt_col: str, id_col: str) -> list[dict]:
    csv.field_size_limit(sys.maxsize if sys.maxsize < 2**31 else 2**31 - 1)
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("File CSV trống")
    if prompt_col not in rows[0]:
        raise ValueError(f"Không có cột '{prompt_col}'. Các cột: {', '.join(rows[0])}")
    out = []
    for i, r in enumerate(rows, 1):
        if media != "all" and "media_type" in r and r["media_type"].strip() != media:
            continue
        prompt = (r.get(prompt_col) or "").strip()
        if not prompt:
            continue
        kind = "video" if (r.get("media_type") or media).strip() == "video" else "image"
        out.append({"row": i, "id": (r.get(id_col) or str(i)).strip(), "prompt": prompt, "kind": kind})
    return out


def run(a) -> int:
    csv_path = Path(a.csv)
    if not csv_path.exists():
        _p(f"Không thấy file {csv_path}")
        return 1
    rows = load_rows(csv_path, a.media, a.prompt_col, a.id_col)
    if a.media == "all" and len({r["kind"] for r in rows}) > 1:
        _p("CSV có cả ảnh và video: chạy riêng --media image và --media video.")
        return 1
    kind = rows[0]["kind"] if rows else ("video" if a.media == "video" else "image")
    ext = "mp4" if kind == "video" else "png"
    out_dir = Path(a.out) if a.out else csv_path.parent / kind

    jobs = []
    for seq, r in enumerate(rows, 1):
        num = seq if a.numbering == "seq" else int(r["id"]) if r["id"].isdigit() else seq
        jobs.append({**r, "name": f"{num:03d}_{kind}.{ext}"})
    if a.start:
        jobs = [j for j in jobs if int(j["name"][:3]) >= a.start]
    todo = [j for j in jobs if not (out_dir / j["name"]).exists()]
    if a.limit:
        todo = todo[: a.limit]

    cost_each = COST[kind]
    lens = [len(j["prompt"]) for j in todo] or [0]
    _p(f"File: {csv_path}")
    _p(f"Thư mục lưu: {out_dir}")
    _p(f"{'Video' if kind == 'video' else 'Ảnh'} trong CSV: {len(jobs)} | đã có: {len(jobs) - len([j for j in jobs if not (out_dir / j['name']).exists()])}"
       f" | sẽ tạo lần này: {len(todo)} | dự tính: {len(todo) * cost_each:g} credit")
    _p(f"Độ dài prompt: trung bình {sum(lens) // len(lens)} ký tự, dài nhất {max(lens)} ký tự | khung hình {a.aspect}")
    long_n = sum(1 for n in lens if n > SAFE_CHARS)
    if long_n:
        _p(f"⚠️ {long_n} prompt dài hơn {SAFE_CHARS} ký tự. Thử nghiệm cho thấy máy chủ ảnh bỏ qua phần sau "
           "khoảng 3.000 ký tự đầu, nên phần cuối các prompt này sẽ không có tác dụng.")
    if todo:
        _p(f"Đầu tiên: {todo[0]['name']}  …  cuối cùng: {todo[-1]['name']}")
    if not a.run:
        _p("\nĐây là bản xem trước, chưa tạo gì. Thêm --run để tạo thật.")
        return 0
    if not todo:
        _p("Không còn ảnh nào cần tạo.")
        return 0
    budget = a.max_credits if a.max_credits is not None else len(todo) * cost_each
    if len(todo) * cost_each > budget:
        todo = todo[: int(budget // cost_each)]
        _p(f"--max-credits {budget:g}: chỉ tạo {len(todo)} ảnh đầu.")

    provider = get_provider("tmtools")
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "index.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["image", "scene_id", "csv_row"])
        w.writerows([j["name"], j["id"], j["row"]] for j in jobs)
    log_path = out_dir / "batch_log.jsonl"
    lock = threading.Lock()
    stop = threading.Event()
    done = {"ok": 0, "fail": 0, "spent": 0.0}

    def log(entry: dict) -> None:
        with lock, open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), **entry},
                               ensure_ascii=False) + "\n")

    def work(j: dict) -> None:
        if stop.is_set():
            return
        target = out_dir / j["name"]
        tmp = out_dir / f".{j['name']}.part.{ext}"
        t0 = time.time()
        try:
            for attempt in range(6):
                try:
                    res = provider.generate(GenRequest(kind=kind, prompt=j["prompt"], out_path=tmp,
                                                       aspect_ratio=a.aspect))
                    break
                except ProviderError as e:
                    # 409: máy chủ coi prompt giống nhau đang chạy song song là bấm đúp và từ chối
                    # (không trừ credit). Prompt của mỗi dòng là khác nhau nên chờ rồi gửi lại.
                    if e.code != "duplicate_running" or attempt == 5 or stop.is_set():
                        raise
                    time.sleep(15 + 10 * attempt)
            tmp.replace(target)
        except ProviderError as e:
            tmp.unlink(missing_ok=True)
            with lock:
                done["fail"] += 1
            log({"name": j["name"], "scene": j["id"], "error": e.code, "message": str(e)[:300],
                 "charged_unknown": e.charged_unknown})
            _p(f"✕ {j['name']}: {e}")
            if e.code in STOP_CODES or e.charged_unknown:
                stop.set()
                _p("⛔ Dừng cả loạt: " + ("có thể đã bị trừ credit, kiểm tra `python -m tvai history` trước khi chạy lại."
                                          if e.charged_unknown else "lỗi tài khoản / hết credit."))
            return
        with lock:
            done["ok"] += 1
            done["spent"] += res.cost
            n = done["ok"] + done["fail"]
        log({"name": j["name"], "scene": j["id"], "task_id": res.task_id, "cost": res.cost,
             "remaining_credits": res.remaining_credits, "seconds": round(time.time() - t0, 1)})
        _p(f"✓ [{n}/{len(todo)}] {j['name']}  ({time.time() - t0:.0f}s, còn {res.remaining_credits} credit)")

    _p(f"\nBắt đầu tạo {len(todo)} {'video' if kind == 'video' else 'ảnh'}, {a.workers} luồng song song…")
    with ThreadPoolExecutor(max_workers=max(1, a.workers)) as ex:
        futures = [ex.submit(work, j) for j in todo]
        try:
            for _ in as_completed(futures):
                pass
        except KeyboardInterrupt:
            stop.set()
            _p("Đang dừng: chờ các ảnh đang tạo dở xong…")
    noun = "video" if kind == "video" else "ảnh"
    _p(f"\nXong: {done['ok']} {noun}, lỗi {done['fail']}, đã dùng {done['spent']:g} credit. Sổ ghi: {log_path}")
    remaining = [j for j in jobs if not (out_dir / j["name"]).exists()]
    if remaining:
        _p(f"Còn thiếu {len(remaining)} {noun}. Chạy lại cùng lệnh để làm tiếp ({noun} đã có sẽ được bỏ qua).")
    return 2 if stop.is_set() else (3 if done["fail"] else 0)


def add_parser(sub) -> None:
    s = sub.add_parser("batch-images", help="Tạo ảnh hàng loạt từ cột prompt của file CSV")
    s.add_argument("csv")
    s.add_argument("--out", help="Thư mục lưu (mặc định: thư mục 'image' hoặc 'video' cạnh file CSV)")
    s.add_argument("--run", action="store_true", help="Tạo thật (không có thì chỉ xem trước)")
    s.add_argument("--limit", type=int, default=0, help="Chỉ tạo N ảnh còn thiếu đầu tiên")
    s.add_argument("--start", type=int, default=0, help="Bắt đầu từ số thứ tự này")
    s.add_argument("--workers", type=int, default=2, help="Số ảnh tạo song song (mặc định 2)")
    s.add_argument("--max-credits", type=float, default=None, help="Giới hạn credit cho lần chạy này")
    s.add_argument("--aspect", default="16:9", choices=["16:9", "9:16", "1:1", "4:3"])
    s.add_argument("--media", default="image", help="Lọc theo cột media_type: image | video | all")
    s.add_argument("--numbering", default="scene", choices=["scene", "seq"],
                   help="scene (mặc định): số ảnh = scene_id trong CSV; seq: đánh số liên tục 001, 002…")
    s.add_argument("--prompt-col", default="prompt")
    s.add_argument("--id-col", default="scene_id")
    s.set_defaults(fn=run)
