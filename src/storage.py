from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.models import Post

GENERIC_PAGE_URLS = {
    "https://www.facebook.com/rmutikhonkaen",
    "https://www.facebook.com/eng.rmuti.kkc",
    "https://www.facebook.com/ecp.eng.rmuti.ac.th",
}


def _canonical_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    if not clean:
        return ""
    if clean.lower() in GENERIC_PAGE_URLS:
        return ""
    return clean


def _title_fingerprint(title: str) -> str:
    norm = re.sub(r"\s+", " ", (title or "").strip().lower())
    return norm[:120] if len(norm) >= 20 else ""


class SeenStore:
    """Persists processed post IDs & canonical URLs in data/seen_posts.json."""

    def __init__(self, path: str | Path, max_entries: int = 2000) -> None:
        self.path = Path(path)
        self.max_entries = max_entries
        self.seen_ids: dict[str, str] = {}
        self.seen_urls: dict[str, str] = {}
        self.seen_titles: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            with self.path.open("r", encoding="utf-8") as f:
                data: dict[str, Any] = json.load(f) or {}
            self.seen_ids = dict(data.get("seen_ids") or {})
            self.seen_urls = dict(data.get("seen_urls") or {})
            self.seen_titles = dict(data.get("seen_titles") or {})
        except (json.JSONDecodeError, OSError):
            self.seen_ids = {}
            self.seen_urls = {}
            self.seen_titles = {}

    def is_seen(self, post: Post) -> bool:
        if post.id in self.seen_ids:
            return True
        canon = _canonical_url(post.url)
        if canon and canon in self.seen_urls:
            return True
        tfp = _title_fingerprint(post.title)
        if tfp and tfp in self.seen_titles:
            return True
        return False

    def mark_seen(self, post: Post) -> None:
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.seen_ids[post.id] = now_iso
        canon = _canonical_url(post.url)
        if canon:
            self.seen_urls[canon] = now_iso
        tfp = _title_fingerprint(post.title)
        if tfp:
            self.seen_titles[tfp] = now_iso

    def _prune(self, mapping: dict[str, str]) -> dict[str, str]:
        if len(mapping) <= self.max_entries:
            return mapping
        items = sorted(mapping.items(), key=lambda kv: kv[1], reverse=True)
        return dict(items[: self.max_entries])

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seen_ids = self._prune(self.seen_ids)
        self.seen_urls = self._prune(self.seen_urls)
        self.seen_titles = self._prune(self.seen_titles)
        payload = {
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "seen_ids": self.seen_ids,
            "seen_urls": self.seen_urls,
            "seen_titles": self.seen_titles,
        }
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
