from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECTS_DIR = ROOT / "projects"

# Chỉ thị giữ nhân vật nhất quán (theo khuyến nghị của tài liệu tmtools).
CONSISTENCY_PREFIX = (
    "[Maintain exact character consistency, face, hairstyle, clothing, and features "
    "from reference images] "
)

ASPECT_SIZES = {
    "16:9": (1280, 720),
    "9:16": (720, 1280),
    "1:1": (1024, 1024),
    "4:3": (1024, 768),
}


def load_env() -> None:
    """Đọc file .env ở thư mục gốc (không cần thư viện ngoài)."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
