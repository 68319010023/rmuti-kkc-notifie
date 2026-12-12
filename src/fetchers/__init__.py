from __future__ import annotations

from typing import Any

from src.fetchers.base import BaseFetcher
from src.fetchers.facebook_public import FacebookPublicFetcher
from src.fetchers.kkc_inertia import KkcInertiaFetcher
from src.fetchers.rss_fetcher import RssFetcher
from src.fetchers.wp_json import WordPressJsonFetcher

FETCHER_REGISTRY: dict[str, type[BaseFetcher]] = {
    "kkc_inertia": KkcInertiaFetcher,
    "wp_json": WordPressJsonFetcher,
    "rss": RssFetcher,
    "facebook_public": FacebookPublicFetcher,
}


def create_fetcher(source_cfg: dict[str, Any], timeout: int = 20) -> BaseFetcher:
    source_type = source_cfg.get("type", "")
    cls = FETCHER_REGISTRY.get(source_type)
    if not cls:
        raise ValueError(f"ไม่รู้จักประเภท source '{source_type}' (รองรับ: {', '.join(FETCHER_REGISTRY)})")
    return cls(source_cfg=source_cfg, timeout=timeout)
