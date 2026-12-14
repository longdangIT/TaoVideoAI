"""Gói đăng YouTube cho từng truyện: tiêu đề, mô tả, mục lục (chapters), hashtag, tag và ảnh thumbnail.

projects/<slug>/youtube/youtube.json
{
  "title": "...",                       # tối đa 100 ký tự; ~60 ký tự đầu hiện đủ trên điện thoại
  "description": "...",                 # thân mô tả (chưa gồm mục lục và hashtag)
  "chapters": [{"shot": "001", "label": "Cold open"}],   # mốc chương neo theo cảnh -> giờ tự tính từ edit.json
  "hashtags": ["#SherlockHolmes", ...], # 3 cái đầu hiện phía trên tiêu đề
  "tags": ["sherlock holmes", ...],     # tag ẩn, tổng tối đa 500 ký tự
  "thumbnails": [ {cấu hình vẽ thumbnail, xem youtube.js} ],  # tối đa 3 mẫu (YouTube "Test & compare")
  "thumb_art": [{"name": "victim", "prompt": "...", "refs": ["characters/julia/v1/front.png"]}]
                                        # ảnh nền tạo bằng model ảnh: python -m tvai gen-thumb <slug> <name>
}
projects/<slug>/youtube/art_<name>.png      ảnh nền do gen-thumb tạo (chưa có chữ)
projects/<slug>/youtube/thumbnail_<n>.jpg   ảnh 1280x720 do Studio vẽ và lưu
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from ..project import Project, ProjectError, now, read_json, write_json
from . import edit as edit_mod

MAX_THUMBS = 3
THUMB_MAX_BYTES = 2 * 1024 * 1024  # giới hạn của YouTube


def yt_dir(p: Project) -> Path:
    return p.dir / "youtube"


def meta_path(p: Project) -> Path:
    return yt_dir(p) / "youtube.json"


def thumb_path(p: Project, n: int) -> Path:
    return yt_dir(p) / f"thumbnail_{n}.jpg"


def art_path(p: Project, name: str) -> Path:
    return yt_dir(p) / f"art_{name}.png"


def load(p: Project) -> dict:
    f = meta_path(p)
    data = read_json(f) if f.exists() else {}
    data.setdefault("title", p.meta.get("title", p.slug))
    data.setdefault("description", "")
    data.setdefault("chapters", [])
    data.setdefault("hashtags", [])
    data.setdefault("tags", [])
    data.setdefault("thumbnails", [])
    data.setdefault("thumb_art", [])
    return data


def _str(v, limit: int) -> str:
    return str(v or "")[:limit]


def save(p: Project, body: dict) -> dict:
    data = load(p)
    if "title" in body:
        data["title"] = _str(body["title"], 100)
    if "description" in body:
        data["description"] = _str(body["description"], 5000)
    if "chapters" in body:
        ch = []
        for c in body["chapters"] or []:
            if isinstance(c, dict) and re.match(r"^\d{3}$", str(c.get("shot", ""))):
                ch.append({"shot": str(c["shot"]), "label": _str(c.get("label"), 100)})
        data["chapters"] = ch
    if "hashtags" in body:
        tags = []
        for h in body["hashtags"] or []:
            h = re.sub(r"\s+", "", str(h))
            if h and not h.startswith("#"):
                h = "#" + h
            if len(h) > 1 and h not in tags:
                tags.append(h[:60])
        data["hashtags"] = tags[:30]
    if "tags" in body:
        data["tags"] = [_str(t, 100).strip() for t in body["tags"] or [] if str(t).strip()][:60]
    if "thumbnails" in body and isinstance(body["thumbnails"], list):
        data["thumbnails"] = [t for t in body["thumbnails"] if isinstance(t, dict)][:MAX_THUMBS]
    data["updated"] = now()
    yt_dir(p).mkdir(parents=True, exist_ok=True)
    write_json(meta_path(p), data)
    return data


def save_thumb(p: Project, n: int, data_url: str) -> Path:
    if not 1 <= n <= MAX_THUMBS:
        raise ProjectError(f"Chỉ có thumbnail 1..{MAX_THUMBS}")
    m = re.match(r"^data:image/jpeg;base64,(.+)$", data_url or "", re.S)
    if not m:
        raise ProjectError("Ảnh phải là JPEG (data URL)")
    raw = base64.b64decode(m.group(1))
    if len(raw) > THUMB_MAX_BYTES:
        raise ProjectError(f"Ảnh {len(raw) / 1e6:.1f} MB, YouTube chỉ nhận tối đa 2 MB")
    if not raw.startswith(b"\xff\xd8"):
        raise ProjectError("Dữ liệu không phải JPEG")
    yt_dir(p).mkdir(parents=True, exist_ok=True)
    out = thumb_path(p, n)
    out.write_bytes(raw)
    return out


def timeline(p: Project) -> tuple[list[dict], float]:
    """Thời điểm bắt đầu của mỗi cảnh trong bản dựng (edit.json), để tính giờ cho mục lục."""
    f = edit_mod.edit_path(p)
    clips = json.loads(f.read_text(encoding="utf-8")).get("clips", []) if f.exists() else []
    t, rows, seen = 0.0, [], set()
    for c in clips:
        sid = c.get("shot")
        if sid not in seen:
            seen.add(sid)
            beat = ""
            try:
                beat = p.load_shot(sid).get("beat", "")
            except Exception:  # noqa: BLE001
                pass
            rows.append({"shot": sid, "start": round(t, 2), "beat": beat})
        t += max(0.0, float(c.get("out", 0)) - float(c.get("in", 0)))
    return rows, round(t, 2)


def images(p: Project, rel_url) -> list[dict]:
    """Ảnh có thể dùng làm nền / ảnh chèn cho thumbnail."""
    out = []
    for f in sorted(yt_dir(p).glob("art_*.png")):
        out.append({"group": "Ảnh AI cho thumbnail", "label": f.stem.removeprefix("art_"),
                    "path": f.relative_to(p.dir).as_posix(), "url": rel_url(p, f)})
    for sid in p.shot_ids():
        sd = p.shot_dir(sid)
        beat = ""
        try:
            beat = p.load_shot(sid).get("beat", "")
        except Exception:  # noqa: BLE001
            pass
        for name, label in (("keyframe.png", "khung đầu"), ("last.png", "khung cuối")):
            f = sd / name
            if f.exists():
                out.append({"group": "Cảnh quay", "label": f"{sid} {label}: {beat}",
                            "path": f.relative_to(p.dir).as_posix(), "url": rel_url(p, f)})
    for kind, group in (("character", "Nhân vật"), ("location", "Bối cảnh")):
        for a in p.list_assets(kind):
            for v in a.get("versions", []):
                for view in v.get("prompts", {}):
                    f = p.version_image(kind, a["id"], v["id"], view)
                    if f.exists():
                        out.append({"group": group, "label": f"{a.get('name', a['id'])} · {v['id']} · {view}",
                                    "path": f.relative_to(p.dir).as_posix(), "url": rel_url(p, f)})
    return out


def payload(slug: str, rel_url) -> dict:
    p = Project(slug)
    rows, total = timeline(p)
    renders = sorted((p.dir / "renders").glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True)
    return {
        "slug": slug,
        "project_title": p.meta.get("title", slug),
        "language": p.meta.get("audio", {}).get("dialogue_language", ""),
        "meta": load(p),
        "timeline": rows,
        "duration": total,
        "images": images(p, rel_url),
        "saved_thumbs": {str(n): rel_url(p, thumb_path(p, n)) for n in range(1, MAX_THUMBS + 1)
                         if thumb_path(p, n).exists()},
        "latest_render": rel_url(p, renders[0]) if renders else None,
    }
