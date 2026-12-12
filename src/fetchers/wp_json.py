from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from src.fetchers.base import BaseFetcher, clean_html, derive_title, extract_images_from_html, make_stable_id
from src.models import Post

logger = logging.getLogger(__name__)

BANGKOK_TZ = timezone(timedelta(hours=7))


def parse_wp_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=BANGKOK_TZ)
        return dt
    except ValueError:
        return None


def parse_wp_json_items(
    items: list[dict[str, Any]],
    source_id: str,
    source_name: str,
    source_scope: str,
    category_map: dict[int, str] | None = None,
) -> list[Post]:
    posts: list[Post] = []
    cat_map = category_map or {}

    for item in items:
        if not isinstance(item, dict):
            continue
        post_num = item.get("id")
        link = str(item.get("link") or "").strip()
        raw_title = (item.get("title") or {}).get("rendered", "")
        raw_content = (item.get("content") or {}).get("rendered", "")
        raw_excerpt = (item.get("excerpt") or {}).get("rendered", "")

        title = clean_html(raw_title)
        body = clean_html(raw_content) or clean_html(raw_excerpt)
        images = extract_images_from_html(raw_content)
        published_at = parse_wp_datetime(item.get("date"))

        cat_ids = item.get("categories") or []
        cat_names = [cat_map[cid] for cid in cat_ids if cid in cat_map]
        category = ", ".join(cat_names)

        stable_key = str(post_num) if post_num is not None else (link or title)
        posts.append(
            Post(
                id=make_stable_id(source_id, stable_key),
                source_id=source_id,
                source_name=source_name,
                source_scope=source_scope,
                title=derive_title(title, body),
                body=body,
                url=link,
                published_at=published_at,
                category=category,
                images=images,
            )
        )
    return posts


class WordPressJsonFetcher(BaseFetcher):
    """Fetcher for WordPress REST API (e.g. www.eng.rmuti.ac.th/2019/?rest_route=/wp/v2/posts)."""

    def _fetch_category_map(self, base_rest_url: str) -> dict[int, str]:
        cat_url = self.cfg.get("categories_url")
        if not cat_url:
            if "/wp/v2/posts" in base_rest_url:
                cat_url = base_rest_url.replace("/wp/v2/posts", "/wp/v2/categories")
            else:
                return {}
        try:
            resp = self.session.get(cat_url, params={"per_page": 50}, timeout=self.timeout, verify=False)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                return {int(c["id"]): str(c["name"]) for c in data if "id" in c and "name" in c}
        except Exception as exc:
            logger.debug("[%s] โหลดรายชื่อหมวดหมู่ WordPress ไม่สำเร็จ: %s", self.source_id, exc)
        return {}

    def fetch(self) -> list[Post]:
        url = self.cfg["url"]
        limit = int(self.cfg.get("limit", 15))
        params: dict[str, Any] = {"per_page": limit}
        if self.cfg.get("categories"):
            cats = self.cfg["categories"]
            params["categories"] = ",".join(str(c) for c in cats) if isinstance(cats, list) else str(cats)

        resp = self.session.get(url, params=params, timeout=self.timeout, verify=False)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list):
            logger.warning("[%s] รูปแบบ WP JSON ไม่ใช่ list", self.source_id)
            return []

        cat_map = self._fetch_category_map(url)
        return parse_wp_json_items(
            items=data,
            source_id=self.source_id,
            source_name=self.source_name,
            source_scope=self.source_scope,
            category_map=cat_map,
        )
