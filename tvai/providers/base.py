"""Giao diện chung cho mọi nhà cung cấp tạo ảnh/video.

Agent và CLI chỉ làm việc với lớp này, nên muốn đổi từ tmtools sang nhà cung cấp
khác (Veo, Kling, Runway...) chỉ cần viết thêm một Provider mới.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

# Chi phí ước tính (credit) cho mỗi lần tạo.
COST = {"image": 1.0, "video": 5.0}


class ProviderError(Exception):
    """Lỗi khi gọi nhà cung cấp.

    retry_safe: gửi lại an toàn (chắc chắn chưa bị trừ credit).
    charged_unknown: KHÔNG biết đã bị trừ credit hay chưa -> phải xem lịch sử
    (`python -m tvai history`) trước khi gửi lại, tránh trả tiền 2 lần.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int | None = None,
        retry_safe: bool = False,
        charged_unknown: bool = False,
    ) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.status = status
        self.retry_safe = retry_safe
        self.charged_unknown = charged_unknown


@dataclass
class GenRequest:
    kind: str  # "image" | "video"
    prompt: str
    out_path: Path
    first_frame: Path | None = None
    references: list[Path] = field(default_factory=list)
    aspect_ratio: str = "16:9"


@dataclass
class GenResult:
    task_id: str
    kind: str
    path: Path
    cost: float
    remaining_credits: float | None = None
    server_node: str | None = None
    raw: dict = field(default_factory=dict)


class Provider(ABC):
    name = "base"

    def estimate_cost(self, kind: str) -> float:
        return COST[kind]

    @abstractmethod
    def generate(self, req: GenRequest) -> GenResult: ...

    @abstractmethod
    def balance(self) -> float | None: ...

    def history(self, limit: int = 20) -> object:
        return []
