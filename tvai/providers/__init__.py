from __future__ import annotations

import os

from ..config import load_env
from .base import COST, GenRequest, GenResult, Provider, ProviderError

__all__ = ["COST", "GenRequest", "GenResult", "Provider", "ProviderError", "get_provider"]


def get_provider(name: str) -> Provider:
    if name == "fake":
        from .fake import FakeProvider

        return FakeProvider()
    if name == "tmtools":
        from .tmtools import TMToolsProvider

        load_env()
        return TMToolsProvider(
            api_key=os.environ.get("TMTOOLS_API_KEY", ""),
            base_url=os.environ.get("TMTOOLS_BASE_URL", "https://tmtools.io.vn"),
            server=os.environ.get("TMTOOLS_SERVER", "auto"),
            timeout=float(os.environ.get("TMTOOLS_TIMEOUT", "300")),
        )
    raise ValueError(f"Không có provider '{name}' (có: tmtools, fake)")
