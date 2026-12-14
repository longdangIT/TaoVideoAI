"""Trạng thái dự án lưu bằng file JSON/Markdown để cả Agent lẫn người đều đọc, sửa được.

projects/<slug>/
  project.json            cấu hình, ngân sách, các mốc duyệt
  ledger.jsonl            sổ chi tiêu credit (chỉ CLI ghi)
  story/bible.md          thế giới, giọng kể, luật truyện
  story/outline.md        mạch truyện tổng (người duyệt)
  story/state.json        trạng thái hiện tại: nhân vật, bối cảnh, tuyến truyện
  story/log.md            nhật ký từng cảnh đã làm
  characters/<id>/asset.json + <version>/<view>.png
  locations/<id>/asset.json  + <version>/<view>.png
  shots/<NNN>/shot.json, keyframe.png, video.mp4, last.png, contact.png, review.md
  renders/                phim ghép
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from .config import PROJECTS_DIR

KIND_DIRS = {"character": "characters", "location": "locations"}
# "avatar": ảnh cận mặt (đầu và vai) của nhân vật. Khi tạo video, avatar được gửi đầu tiên trong reference_files
# để engine bám đúng khuôn mặt, vì ở ảnh toàn thân 9:16 khuôn mặt rất nhỏ.
AVATAR_VIEW = "avatar"
DEFAULT_VIEWS = {"character": ["front", AVATAR_VIEW, "side", "back"], "location": ["wide"]}
DEFAULT_ASPECT = {"character": "9:16", "location": "16:9"}
VIEW_ASPECT = {AVATAR_VIEW: "1:1"}  # góc nào cần tỉ lệ khác tỉ lệ của phiên bản


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class ProjectError(Exception):
    pass


class Project:
    def __init__(self, slug: str) -> None:
        self.slug = slug
        self.dir = PROJECTS_DIR / slug
        if not (self.dir / "project.json").exists():
            raise ProjectError(f"Chưa có dự án '{slug}' (tạo bằng: python -m tvai new-project {slug})")
        self.meta = read_json(self.dir / "project.json")

    # ------------------------------------------------------------------ create
    @classmethod
    def create(cls, slug: str, title: str, provider: str, aspect: str, budget: float) -> "Project":
        d = PROJECTS_DIR / slug
        if d.exists():
            raise ProjectError(f"Dự án '{slug}' đã tồn tại")
        write_json(d / "project.json", {
            "slug": slug,
            "title": title,
            "created": now(),
            "provider": provider,
            "aspect_ratio": aspect,
            "language": "vi",
            "target_duration_sec": 180,
            "budget": {
                "max_credits": budget,
                # 0 = Agent không tự tạo lại; mỗi lần người dùng báo lỗi (reject-shot) được thêm 1 lượt.
                "max_retries_per_stage": 0,
                # 0 = tắt. N > 0: cứ N cảnh xong thì dừng chờ người duyệt.
                "checkpoint_every_shots": 0,
            },
            # Âm thanh LUÔN lấy từ video của engine. Giọng mô tả bằng tiếng Anh, dùng y nguyên mọi cảnh.
            "audio": {
                "dialogue_language": "Vietnamese",
                "narrator_voice": "",  # vd "calm elderly male storyteller, deep warm voice, slow pace"
            },
            "approvals": {"outline": False, "checkpoint_done_count": 0, "final": False},
            "approval_log": [],
        })
        story = d / "story"
        story.mkdir(parents=True)
        (story / "bible.md").write_text(
            f"# {title} — Story Bible\n\n## Tiền đề (premise)\n\n## Thế giới & luật\n\n"
            "## Giọng kể, phong cách hình ảnh\n\n## Nhân vật chính\n\n## Chủ đề / thông điệp\n",
            encoding="utf-8",
        )
        (story / "outline.md").write_text(
            f"# {title} — Mạch truyện tổng\n\n> Agent tự quyết từng cảnh, nhưng phải đi theo mạch này.\n\n"
            "## Hồi 1 — Mở đầu\n\n## Hồi 2 — Xung đột\n\n## Hồi 3 — Cao trào & kết\n\n"
            "## Những thay đổi ngoại hình dự kiến\n",
            encoding="utf-8",
        )
        write_json(story / "state.json", {
            "act": 1,
            "story_time": "",
            "summary_so_far": "",
            "characters": {},
            "locations": {},
            "open_threads": [],
            "next_beat_hint": "",
            "updated": now(),
        })
        (story / "log.md").write_text(f"# Nhật ký cảnh — {title}\n", encoding="utf-8")
        for sub in ("characters", "locations", "shots", "renders"):
            (d / sub).mkdir()
        return cls(slug)

    def save_meta(self) -> None:
        write_json(self.dir / "project.json", self.meta)

    def log_approval(self, what: str) -> None:
        self.meta.setdefault("approval_log", []).append({"at": now(), "what": what})

    @property
    def review_mode(self) -> str:
        """manual = người dùng duyệt từng cảnh/ảnh; auto = CLI tự duyệt ngay khi tạo xong (người dùng chọn)."""
        return self.meta.get("review_mode", "manual")

    def auto_approve(self, what: str) -> None:
        self.log_approval(f"{what} (tự duyệt)")

    # ------------------------------------------------------------------ story
    @property
    def state_path(self) -> Path:
        return self.dir / "story" / "state.json"

    def state(self) -> dict:
        return read_json(self.state_path)

    # ----------------------------------------------------------------- assets
    def asset_dir(self, kind: str, asset_id: str) -> Path:
        if kind not in KIND_DIRS:
            raise ProjectError(f"Loại tài sản phải là character hoặc location, không phải '{kind}'")
        return self.dir / KIND_DIRS[kind] / asset_id

    def list_assets(self, kind: str) -> list[dict]:
        base = self.dir / KIND_DIRS[kind]
        return [read_json(p) for p in sorted(base.glob("*/asset.json"))]

    def load_asset(self, kind: str, asset_id: str) -> dict:
        path = self.asset_dir(kind, asset_id) / "asset.json"
        if not path.exists():
            raise ProjectError(f"Chưa có {kind} '{asset_id}'")
        return read_json(path)

    def save_asset(self, kind: str, asset: dict) -> None:
        write_json(self.asset_dir(kind, asset["id"]) / "asset.json", asset)

    def version(self, kind: str, asset_id: str, version_id: str) -> dict:
        asset = self.load_asset(kind, asset_id)
        for v in asset["versions"]:
            if v["id"] == version_id:
                return v
        raise ProjectError(f"{kind} '{asset_id}' không có phiên bản '{version_id}'")

    def version_image(self, kind: str, asset_id: str, version_id: str, view: str) -> Path:
        return self.asset_dir(kind, asset_id) / version_id / f"{view}.png"

    def version_images(self, kind: str, asset_id: str, version_id: str) -> list[Path]:
        """Ảnh của một phiên bản, theo thứ tự góc nhìn (front trước)."""
        v = self.version(kind, asset_id, version_id)
        paths = [self.version_image(kind, asset_id, version_id, view) for view in v["prompts"]]
        return [p for p in paths if p.exists()]

    def missing_views(self, kind: str, asset_id: str, version_id: str) -> list[str]:
        v = self.version(kind, asset_id, version_id)
        return [
            view for view in v["prompts"]
            if not self.version_image(kind, asset_id, version_id, view).exists()
        ]

    # ------------------------------------------------------------------ shots
    def shot_ids(self) -> list[str]:
        return sorted(p.parent.name for p in (self.dir / "shots").glob("*/shot.json"))

    def shot_dir(self, shot_id: str) -> Path:
        return self.dir / "shots" / shot_id

    def load_shot(self, shot_id: str) -> dict:
        path = self.shot_dir(shot_id) / "shot.json"
        if not path.exists():
            raise ProjectError(f"Chưa có cảnh {shot_id}")
        return read_json(path)

    def save_shot(self, shot: dict) -> None:
        write_json(self.shot_dir(shot["id"]) / "shot.json", shot)

    def done_shots(self) -> list[str]:
        return [s for s in self.shot_ids() if self.load_shot(s).get("status") == "done"]

    def previous_shot(self, shot_id: str) -> str | None:
        ids = self.shot_ids()
        idx = ids.index(shot_id) if shot_id in ids else len(ids)
        return ids[idx - 1] if idx > 0 else None

    # ----------------------------------------------------------------- ledger
    @property
    def ledger_path(self) -> Path:
        return self.dir / "ledger.jsonl"

    def ledger(self) -> list[dict]:
        if not self.ledger_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.ledger_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def record(self, entry: dict) -> None:
        entry = {"at": now(), **entry}
        with open(self.ledger_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def spent(self) -> float:
        return sum(float(e.get("cost", 0)) for e in self.ledger())

    def budget_left(self) -> float:
        return float(self.meta["budget"]["max_credits"]) - self.spent()


def keep_attempt(src: Path, current: Path) -> None:
    """Sao chép lần tạo mới nhất thành file 'hiện hành' (keyframe.png, video.mp4...)."""
    current.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, current)
