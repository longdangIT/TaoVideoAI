"""Tách âm thanh, sóng âm và dải khung hình của từng cảnh để hiển thị trên timeline.

Kết quả để trong shots/<NNN>/studio/ và được tạo lại khi video.mp4 thay đổi
(ví dụ sau khi render lại một cảnh bị báo lỗi).
"""
from __future__ import annotations

import array
import json
import math
import subprocess
from pathlib import Path

from .. import media

PEAKS_PER_SEC = 50
FRAMES_PER_SEC = 2      # dải khung hình: 1 ảnh mỗi 0,5 giây
TILE_H = 90


def _has_audio(video: Path) -> bool:
    out = media._run([
        "ffprobe", "-v", "error", "-select_streams", "a",
        "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(video),
    ])
    return "audio" in out


def _peaks(video: Path) -> list[float]:
    """Biên độ đỉnh, PEAKS_PER_SEC giá trị mỗi giây, chuẩn hoá về 0..1."""
    rate = 8000
    p = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(rate),
         "-f", "s16le", "-"],
        capture_output=True,
    )
    if p.returncode != 0:
        return []
    samples = array.array("h")
    samples.frombytes(p.stdout[: len(p.stdout) // 2 * 2])
    step = rate // PEAKS_PER_SEC
    peaks = []
    for i in range(0, len(samples), step):
        chunk = samples[i:i + step]
        peaks.append(max((abs(x) for x in chunk), default=0) / 32768)
    top = max(peaks, default=0) or 1
    # nén nhẹ để tiếng nhỏ vẫn thấy được trên sóng âm
    return [round(math.sqrt(v / top), 3) for v in peaks]


def prepare(shot_dir: Path) -> dict | None:
    """Trả về thông tin media của cảnh, hoặc None nếu cảnh chưa có video."""
    video = shot_dir / "video.mp4"
    if not video.exists():
        return None
    st = video.stat()
    key = f"{st.st_mtime_ns}-{st.st_size}"
    cache = shot_dir / "studio"
    meta_path = cache / "meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("key") == key and (cache / "filmstrip.jpg").exists():
            return meta

    cache.mkdir(exist_ok=True)
    dur = media.duration(video)
    has_audio = _has_audio(video)
    if has_audio:
        media.ffmpeg(["-i", str(video), "-vn", "-c:a", "copy", str(cache / "audio.m4a")])
    n_frames = max(1, math.ceil(dur * FRAMES_PER_SEC))
    media.ffmpeg([
        "-i", str(video),
        "-vf", f"fps={FRAMES_PER_SEC},scale=-2:{TILE_H},tile={n_frames}x1",
        "-frames:v", "1", "-q:v", "4", str(cache / "filmstrip.jpg"),
    ])
    meta = {
        "key": key,
        "duration": round(dur, 3),
        "has_audio": has_audio,
        "frames": n_frames,
        "frames_per_sec": FRAMES_PER_SEC,
        "peaks_per_sec": PEAKS_PER_SEC,
        "peaks": _peaks(video) if has_audio else [],
    }
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return meta
