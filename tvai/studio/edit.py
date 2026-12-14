"""Bản dựng (edit.json): thứ tự cảnh, điểm cắt hình, track âm thanh tách riêng, xuất phim.

projects/<slug>/edit.json
{
  "clips": [
    {"id": "c1", "shot": "001", "in": 0.0, "out": 10.0,
     "audio": {"linked": true, "offset": 0.0, "in": 0.0, "out": 10.0,
               "volume": 1.0, "mute": false, "fade_in": 0.0, "fade_out": 0.0}}
  ]
}

- Track hình (V1): các clip nối liền nhau theo thứ tự, mỗi clip lấy đoạn [in, out] của video cảnh.
- Track âm (A1): mỗi clip có một đoạn âm lấy từ chính video đó. "linked" = đi theo hình.
  Khi tách ra (linked=false) thì có điểm cắt riêng và có thể lệch sớm/muộn (offset, giây)
  so với đầu clip hình, để làm kiểu J-cut / L-cut.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from datetime import datetime
from pathlib import Path

from ..project import Project, now, write_json

MIN_LEN = 0.3
RESOLUTIONS = {
    "16:9": {"720p": (1280, 720), "1080p": (1920, 1080)},
    "9:16": {"720p": (720, 1280), "1080p": (1080, 1920)},
    "1:1": {"720p": (720, 720), "1080p": (1080, 1080)},
    "4:3": {"720p": (960, 720), "1080p": (1440, 1080)},
}


def _f(v, default: float = 0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if x == x else default  # loại NaN


def new_clip(shot_id: str, dur: float) -> dict:
    return {
        "id": "c" + uuid.uuid4().hex[:8],
        "shot": shot_id,
        "in": 0.0,
        "out": round(dur, 3),
        "audio": {"linked": True, "offset": 0.0, "in": 0.0, "out": round(dur, 3),
                  "volume": 1.0, "mute": False, "fade_in": 0.0, "fade_out": 0.0},
    }


def normalize(clips: list, durations: dict[str, float]) -> list[dict]:
    """Kiểm tra và kẹp giá trị cho hợp lệ. Bỏ clip của cảnh không còn video."""
    out = []
    seen = set()
    for c in clips if isinstance(clips, list) else []:
        if not isinstance(c, dict):
            continue
        sid = str(c.get("shot", ""))
        if sid not in durations:
            continue
        dur = durations[sid]
        cid = str(c.get("id") or "") or "c" + uuid.uuid4().hex[:8]
        if cid in seen:
            cid = "c" + uuid.uuid4().hex[:8]
        seen.add(cid)
        vin = min(max(_f(c.get("in")), 0.0), max(dur - MIN_LEN, 0.0))
        vout = min(max(_f(c.get("out"), dur), vin + MIN_LEN), dur)
        a = c.get("audio") if isinstance(c.get("audio"), dict) else {}
        linked = bool(a.get("linked", True))
        if linked:
            ain, aout, off = vin, vout, 0.0
        else:
            ain = min(max(_f(a.get("in")), 0.0), max(dur - MIN_LEN, 0.0))
            aout = min(max(_f(a.get("out"), dur), ain + MIN_LEN), dur)
            off = max(min(_f(a.get("offset")), 60.0), -60.0)
        alen = aout - ain
        out.append({
            "id": cid,
            "shot": sid,
            "in": round(vin, 3),
            "out": round(vout, 3),
            "audio": {
                "linked": linked,
                "offset": round(off, 3),
                "in": round(ain, 3),
                "out": round(aout, 3),
                "volume": round(min(max(_f(a.get("volume"), 1.0), 0.0), 2.0), 3),
                "mute": bool(a.get("mute", False)),
                "fade_in": round(min(max(_f(a.get("fade_in")), 0.0), alen / 2), 3),
                "fade_out": round(min(max(_f(a.get("fade_out")), 0.0), alen / 2), 3),
            },
        })
    return out


def edit_path(p: Project) -> Path:
    return p.dir / "edit.json"


def load(p: Project, durations: dict[str, float]) -> dict:
    """Đọc edit.json. Cảnh có video mà chưa từng lên timeline thì tự thêm vào cuối."""
    path = edit_path(p)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    clips = normalize(data.get("clips", []), durations)
    known = set(data.get("known_shots", []))
    on_timeline = {c["shot"] for c in clips}
    for sid in sorted(durations):
        if sid not in known and sid not in on_timeline:
            clips.append(new_clip(sid, durations[sid]))
    data = {"clips": clips, "known_shots": sorted(known | set(durations)),
            "updated": data.get("updated", "")}
    return data


def save(p: Project, clips: list, durations: dict[str, float]) -> dict:
    data = {
        "clips": normalize(clips, durations),
        # cảnh người dùng đã xoá khỏi timeline thì không tự thêm lại
        "known_shots": sorted(durations),
        "updated": now(),
    }
    write_json(edit_path(p), data)
    return data


# ------------------------------------------------------------------ export
FPS = 24
_V_ENC = ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-r", str(FPS)]


def _ff(args: list[str], cwd: Path) -> None:
    """Chạy ffmpeg không đọc stdin (tránh treo khi chạy nền). Lỗi thì báo phần cuối stderr."""
    p = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], cwd=cwd,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise ValueError(f"ffmpeg lỗi:\n{p.stderr[-1500:]}")


COVER_TOLERANCE = 0.2  # clip lệch tỷ lệ khung tới 20% thì phóng lấp đầy (cắt mép), lệch hơn thì thêm viền đen


def _fit_filter(src: str, w: int, h: int) -> str:
    """Engine đôi khi trả video tỷ lệ hơi khác (vd 3:2 trong phim 16:9). Lệch ít thì phóng lấp khung và cắt
    phần mép thừa, để phim không bị viền đen chớp tắt giữa các cảnh; lệch nhiều (vd video dọc) thì giữ
    nguyên hình và thêm viền."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height", "-of", "csv=p=0", src], capture_output=True, text=True)
        sw, sh = (int(x) for x in r.stdout.strip().split(",")[:2])
        off = abs((sw / sh) / (w / h) - 1)
    except Exception:
        off = 1.0
    if off <= COVER_TOLERANCE:
        return (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={w}:{h}")
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")


def export(p: Project, clips: list[dict], has_audio: dict[str, bool], resolution: str, out: Path,
           log=print) -> Path:
    """Xuất bản dựng thành một file mp4.

    Làm từng bước, mỗi lệnh ffmpeg chỉ mở ít luồng: (1) cắt từng clip hình thành đoạn có số khung cố
    định, (2) cắt từng đoạn âm ra WAV (đã fade, chỉnh âm lượng), (3) trộn các WAV theo vị trí trên
    timeline (giữ được J-cut / L-cut), (4) nối hình bằng concat demuxer rồi ghép tiếng.
    Một lệnh filter_complex duy nhất cho cả timeline sẽ treo khi có nhiều clip, vì concat đọc các
    video lần lượt còn amix cần đọc mọi luồng âm cùng lúc."""
    if not clips:
        raise ValueError("Timeline trống, không có gì để xuất")
    w, h = RESOLUTIONS.get(p.meta.get("aspect_ratio", "16:9"), RESOLUTIONS["16:9"]).get(
        resolution, (1280, 720))
    tmp = out.parent / f".{out.stem}_parts"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        tail = f",setsar=1,fps={FPS},tpad=stop_mode=clone:stop_duration=1"
        segs: list[str] = []
        audio: list[tuple[str, float]] = []  # (file wav, giây bắt đầu trên timeline)
        t = 0.0
        n = len(clips)
        for i, c in enumerate(clips):
            src = str(p.shot_dir(c["shot"]) / "video.mp4")
            frames = max(1, round((c["out"] - c["in"]) * FPS))
            seg = f"v{i:04d}.mp4"
            vf = _fit_filter(src, w, h) + tail
            _ff(["-ss", f"{c['in']:.3f}", "-i", src, "-an", "-vf", vf, "-frames:v", str(frames),
                 *_V_ENC, seg], tmp)
            segs.append(seg)

            a = c["audio"]
            if has_audio.get(c["shot"]) and not a["mute"] and a["volume"] > 0:
                ain, aout = a["in"], a["out"]
                start = t + a["offset"]
                if start < 0:  # âm kéo sớm hơn đầu phim: cắt bớt phần thừa
                    ain, start = ain - start, 0.0
                length = aout - ain
                if length > 0.05:
                    af = f"aresample=48000,aformat=channel_layouts=stereo,volume={a['volume']}"
                    if a["fade_in"] > 0:
                        af += f",afade=t=in:st=0:d={a['fade_in']}"
                    if a["fade_out"] > 0:
                        af += f",afade=t=out:st={max(length - a['fade_out'], 0):.3f}:d={a['fade_out']}"
                    af += f",apad,atrim=0:{length:.3f}"
                    wav = f"a{i:04d}.wav"
                    _ff(["-ss", f"{ain:.3f}", "-i", src, "-vn", "-af", af, "-c:a", "pcm_s16le", wav], tmp)
                    audio.append((wav, start))
            t += frames / FPS
            log(f"Đoạn {i + 1}/{n} xong", flush=True)

        (tmp / "video.txt").write_text("".join(f"file '{s}'\n" for s in segs), encoding="utf-8")
        _ff(["-f", "concat", "-safe", "0", "-i", "video.txt", "-c", "copy", "video.mp4"], tmp)

        log("Trộn tiếng...", flush=True)
        if audio:
            ins: list[str] = []
            parts = []
            for k, (wav, start) in enumerate(audio):
                ins += ["-i", wav]
                parts.append(f"[{k}:a]adelay={int(round(start * 1000))}:all=1[a{k}]")
            parts.append("".join(f"[a{k}]" for k in range(len(audio)))
                         + f"amix=inputs={len(audio)}:normalize=0:duration=longest,apad,atrim=0:{t:.3f}[out]")
            (tmp / "mix.txt").write_text(";\n".join(parts), encoding="utf-8")
            _ff([*ins, "-/filter_complex", "mix.txt", "-map", "[out]", "-c:a", "pcm_s16le", "mix.wav"], tmp)
        else:
            _ff(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{t:.3f}",
                 "-c:a", "pcm_s16le", "mix.wav"], tmp)

        log("Ghép hình và tiếng...", flush=True)
        _ff(["-i", "video.mp4", "-i", "mix.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out.resolve())], tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"Đã xuất phim: {out}  ({t:.1f} giây)", flush=True)
    return out


def export_path(p: Project) -> Path:
    return p.dir / "renders" / f"{p.slug}_edit_{datetime.now():%Y%m%d_%H%M%S}.mp4"

