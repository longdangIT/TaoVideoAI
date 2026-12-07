"""Xử lý video bằng ffmpeg: lấy khung cuối để nối cảnh, cắt khung hình, ghép phim."""
from __future__ import annotations

import subprocess
from pathlib import Path


class MediaError(Exception):
    pass


def _run(cmd: list[str]) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise MediaError(f"{cmd[0]} lỗi:\n{p.stderr[-1500:]}")
    return p.stdout


def ffmpeg(args: list[str]) -> None:
    _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args])


def duration(video: Path) -> float:
    out = _run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(video),
    ])
    return float(out.strip())


def last_frame(video: Path, out: Path) -> Path:
    """Khung hình cuối: dùng làm khung đầu cho cảnh sau để nối mạch."""
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(["-sseof", "-0.5", "-i", str(video), "-update", "1", "-q:v", "1", str(out)])
    if not out.exists():
        raise MediaError(f"Không lấy được khung cuối của {video}")
    return out


def extract_frames(video: Path, out_dir: Path, every_sec: float = 1.0) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg(["-i", str(video), "-vf", f"fps=1/{every_sec}", str(out_dir / "f_%03d.png")])
    return sorted(out_dir.glob("f_*.png"))


def concat(videos: list[Path], out: Path) -> Path:
    """Ghép các cảnh thành 1 phim (mã hoá lại để thống nhất định dạng)."""
    if not videos:
        raise MediaError("Không có cảnh nào để ghép")
    out.parent.mkdir(parents=True, exist_ok=True)
    lst = out.with_suffix(".txt")
    lst.write_text(
        "".join(f"file '{v.resolve().as_posix()}'\n" for v in videos), encoding="utf-8"
    )
    ffmpeg([
        "-f", "concat", "-safe", "0", "-i", str(lst),
        "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", str(out),
    ])
    lst.unlink(missing_ok=True)
    return out
