from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from src.fetchers.base import BaseFetcher, clean_html, derive_title, extract_images_from_html, make_stable_id
from src.models import Post

logger = logging.getLogger(__name__)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = value.strip()
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _find_child_text(elem: ET.Element, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for child in elem:
        if _strip_ns(child.tag) in wanted and child.text:
            return child.text.strip()
    return ""


def parse_rss_xml(
    xml_text: str,
    source_id: str,
    source_name: str,
    source_scope: str,
    limit: int = 20,
) -> list[Post]:
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError as exc:
        logger.warning("[%s] แปลง XML RSS ไม่สำเร็จ: %s", source_id, exc)
        return []

    root_tag = _strip_ns(root.tag)
    posts: list[Post] = []

    if root_tag == "feed":
        # Atom feed
        entries = [el for el in root if _strip_ns(el.tag) == "entry"]
        for entry in entries[:limit]:
            raw_title = _find_child_text(entry, "title")
            raw_content = _find_child_text(entry, "content", "summary")
            entry_id = _find_child_text(entry, "id")
            pub = _find_child_text(entry, "published", "updated")
            link = ""
            images: list[str] = []
            categories: list[str] = []

            for child in entry:
                cname = _strip_ns(child.tag)
                if cname == "link":
                    href = (child.attrib.get("href") or "").strip()
                    rel = (child.attrib.get("rel") or "alternate").lower()
                    if href and (not link or rel == "alternate"):
                        link = href
                elif cname == "category":
                    term = (child.attrib.get("label") or child.attrib.get("term") or child.text or "").strip()
                    if term:
                        categories.append(term)
                elif cname in ("content", "thumbnail") and child.attrib.get("url"):
                    img_url = child.attrib["url"].strip()
                    if img_url and img_url not in images:
                        images.append(img_url)

            for img in extract_images_from_html(raw_content):
                if img not in images:
                    images.append(img)

            body = clean_html(raw_content)
            title = derive_title(clean_html(raw_title), body)
            stable_key = entry_id or link or f"{title}|{pub}"
            posts.append(
                Post(
                    id=make_stable_id(source_id, stable_key),
                    source_id=source_id,
                    source_name=source_name,
                    source_scope=source_scope,
                    title=title,
                    body=body,
                    url=link,
                    published_at=_parse_date(pub),
                    category=", ".join(categories),
                    images=images,
                )
            )
        return posts

    # RSS 2.0 / RDF
    items: list[ET.Element] = []
    for elem in root.iter():
        if _strip_ns(elem.tag) == "item":
            items.append(elem)

    for item in items[:limit]:
        raw_title = _find_child_text(item, "title")
        link = _find_child_text(item, "link")
        guid = _find_child_text(item, "guid")
        pub = _find_child_text(item, "pubdate", "date", "updated")
        encoded = _find_child_text(item, "encoded")
        desc = _find_child_text(item, "description")
        raw_body = encoded if len(encoded) >= len(desc) else desc

        images: list[str] = []
        categories: list[str] = []
        for child in item:
            cname = _strip_ns(child.tag)
            if cname == "enclosure":
                enc_url = (child.attrib.get("url") or "").strip()
                enc_type = (child.attrib.get("type") or "").lower()
                if enc_url and (not enc_type or enc_type.startswith("image/")) and enc_url not in images:
                    images.append(enc_url)
            elif cname in ("content", "thumbnail") and child.attrib.get("url"):
                media_url = child.attrib["url"].strip()
                if media_url and media_url not in images:
                    images.append(media_url)
            elif cname == "category" and child.text and child.text.strip():
                categories.append(child.text.strip())

        for img in extract_images_from_html(raw_body):
            if img not in images:
                images.append(img)

        body = clean_html(raw_body)
        title = derive_title(clean_html(raw_title), body)
        stable_key = guid or link or f"{title}|{pub}"
        posts.append(
            Post(
                id=make_stable_id(source_id, stable_key),
                source_id=source_id,
                source_name=source_name,
                source_scope=source_scope,
                title=title,
                body=body,
                url=link or guid,
                published_at=_parse_date(pub),
                category=", ".join(categories),
                images=images,
            )
        )
    return posts


class RssFetcher(BaseFetcher):
    """Generic RSS/Atom fetcher — ideal for Facebook Pages via RSS.app / FetchRSS / RSS-Bridge."""

    def fetch(self) -> list[Post]:
        url = (self.cfg.get("url") or "").strip()
        if not url or "YOUR_RSS_URL" in url:
            logger.info(
                "[%s] ยังไม่ได้ใส่ลิงก์ RSS Feed (ข้ามแหล่งนี้ไปก่อน — ใส่ลิงก์ใน config.yaml เพื่อเปิดใช้งาน)",
                self.source_id,
            )
            return []

        limit = int(self.cfg.get("limit", 20))
        resp = self.session.get(url, timeout=self.timeout, verify=False)
        resp.raise_for_status()
        return parse_rss_xml(
            xml_text=resp.text,
            source_id=self.source_id,
            source_name=self.source_name,
            source_scope=self.source_scope,
            limit=limit,
        )
