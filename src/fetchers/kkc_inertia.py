from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from src.fetchers.base import BaseFetcher, clean_html, derive_title, extract_images_from_html, make_stable_id
from src.models import Post

logger = logging.getLogger(__name__)

SKIP_DETAIL_CATEGORIES = {"จัดซื้อจัดจ้าง", "พัสดุ", "สมัครงาน"}


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def extract_inertia_json(html_text: str) -> dict[str, Any] | None:
    soup = BeautifulSoup(html_text, "html.parser")
    script = soup.find("script", attrs={"data-page": "app"})
    if script and script.string:
        try:
            return json.loads(script.string)
        except json.JSONDecodeError:
            pass
    m = re.search(r'<script[^>]+data-page="app"[^>]*>(.*?)</script>', html_text, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            return None
    return None


def parse_kkc_inertia_html(
    html_text: str,
    base_url: str,
    source_id: str,
    source_name: str,
    source_scope: str,
    limit: int = 20,
) -> list[Post]:
    payload = extract_inertia_json(html_text)
    if not payload:
        logger.warning("[%s] ไม่พบข้อมูล Inertia JSON ในหน้า %s", source_id, base_url)
        return []

    props = payload.get("props", {})
    raw_items = props.get("items") or props.get("recentNews") or []
    posts: list[Post] = []

    for item in raw_items[:limit]:
        if not isinstance(item, dict):
            continue
        href = str(item.get("href") or "").strip()
        full_url = urljoin(base_url, href) if href else base_url
        title = clean_html(str(item.get("title") or ""))
        excerpt = clean_html(str(item.get("excerpt") or ""))
        category = str(item.get("category") or "").strip()
        published_at = parse_iso_datetime(item.get("publishedAt"))
        image = str(item.get("image") or "").strip()
        images = [urljoin(base_url, image)] if image else []

        stable_key = href or f"{title}|{item.get('publishedAt', '')}"
        posts.append(
            Post(
                id=make_stable_id(source_id, stable_key),
                source_id=source_id,
                source_name=source_name,
                source_scope=source_scope,
                title=derive_title(title, excerpt),
                body=excerpt,
                url=full_url,
                published_at=published_at,
                category=category,
                images=images,
            )
        )
    return posts


class KkcInertiaFetcher(BaseFetcher):
    """Fetcher for RMUTI Khon Kaen official Inertia.js website (web.kkc.rmuti.ac.th/news)."""

    def _enrich_from_detail(self, post: Post) -> None:
        if post.category in SKIP_DETAIL_CATEGORIES:
            return
        try:
            resp = self.session.get(post.url, timeout=self.timeout, verify=False)
            resp.raise_for_status()
            payload = extract_inertia_json(resp.text)
            if not payload:
                return
            props = payload.get("props", {})
            detail_obj = None
            for key in ("news", "item", "article", "post", "newsDetail", "detail"):
                if isinstance(props.get(key), dict):
                    detail_obj = props[key]
                    break
            if not detail_obj:
                return
            for body_key in ("content", "body", "description", "detail", "details"):
                raw_body = detail_obj.get(body_key)
                if isinstance(raw_body, str) and raw_body.strip():
                    full_text = clean_html(raw_body)
                    if len(full_text) > len(post.body):
                        post.body = full_text
                    for img in extract_images_from_html(raw_body):
                        resolved = urljoin(post.url, img)
                        if resolved not in post.images:
                            post.images.append(resolved)
                    break
        except Exception as exc:
            logger.debug("[%s] ดึงรายละเอียดเพิ่มจาก %s ไม่สำเร็จ: %s", self.source_id, post.url, exc)

    def fetch(self) -> list[Post]:
        url = self.cfg["url"]
        limit = int(self.cfg.get("limit", 20))
        fetch_details = bool(self.cfg.get("fetch_details", False))

        resp = self.session.get(url, timeout=self.timeout, verify=False)
        resp.raise_for_status()
        posts = parse_kkc_inertia_html(
            html_text=resp.text,
            base_url=url,
            source_id=self.source_id,
            source_name=self.source_name,
            source_scope=self.source_scope,
            limit=limit,
        )
        if fetch_details:
            for post in posts:
                self._enrich_from_detail(post)
        return posts
