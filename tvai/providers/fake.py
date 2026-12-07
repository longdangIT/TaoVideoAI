"""Provider giả: tạo ảnh/video mẫu bằng ffmpeg để chạy thử quy trình không tốn credit."""
from __future__ import annotations

import random
import uuid

from .. import media
from ..config import ASPECT_SIZES
from .base import COST, GenRequest, GenResult, Provider


class FakeProvider(Provider):
    name = "fake"

    def generate(self, req: GenRequest) -> GenResult:
        w, h = ASPECT_SIZES.get(req.aspect_ratio, (1280, 720))
        req.out_path.parent.mkdir(parents=True, exist_ok=True)
        fit = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
        hue = random.randint(0, 359)
        if req.kind == "image":
            if req.first_frame:
                cmd = ["-i", str(req.first_frame), "-vf", f"{fit},hue=h={hue}", "-frames:v", "1"]
            else:
                color = f"0x{random.randint(0, 0xFFFFFF):06x}"
                cmd = ["-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}", "-frames:v", "1"]
        else:
            if req.first_frame:
                src = ["-loop", "1", "-i", str(req.first_frame)]
                vf = f"{fit},hue=h='{hue}+t*20',format=yuv420p"
            else:
                src = ["-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r=24"]
                vf = "format=yuv420p"
            cmd = src + [
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
                "-t", "10", "-r", "24", "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-shortest",
            ]
        media.ffmpeg(cmd + [str(req.out_path)])
        return GenResult(
            task_id=f"fake_{uuid.uuid4().hex[:10]}",
            kind=req.kind,
            path=req.out_path,
            cost=COST[req.kind],
            server_node="fake-local",
        )

    def balance(self) -> float | None:
        return None
