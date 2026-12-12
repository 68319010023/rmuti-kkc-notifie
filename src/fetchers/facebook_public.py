from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from src.fetchers.base import BaseFetcher, derive_title, make_stable_id
from src.models import Post

logger = logging.getLogger(__name__)

# ข้อความปุ่ม/เมนูของ Facebook ที่มักติดมากับ innerText ของการ์ดโพสต์
FB_UI_NOISE_LINES = {
    "like",
    "comment",
    "share",
    "send",
    "see more",
    "see less",
    "follow",
    "following",
    "all reactions:",
    "most relevant",
    "log in",
    "create new account",
    "ถูกใจ",
    "แสดงความคิดเห็น",
    "แชร์",
    "ส่ง",
    "ดูเพิ่มเติม",
    "ดูน้อยลง",
    "ติดตาม",
    "กำลังติดตาม",
    "ความรู้สึกทั้งหมด:",
    "เกี่ยวข้องมากที่สุด",
    "เข้าสู่ระบบ",
}

POST_URL_MARKERS = ("/posts/", "/permalink/", "/photos/", "/videos/", "/reel/", "story_fbid=", "pfbid")


def clean_facebook_text(raw_text: str) -> str:
    """Remove common Facebook button/chrome lines from scraped article innerText."""
    if not raw_text:
        return ""
    cleaned_lines: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if low in FB_UI_NOISE_LINES:
            continue
        if re.fullmatch(r"\d+(?:[.,]\d+)?[km]?", low):
            continue
        if re.fullmatch(r"\d+(?:[.,]\d+)?[km]?\s*(?:comments?|shares?|views?|ความคิดเห็น|แชร์|ครั้ง)", low):
            continue
        if re.fullmatch(r"[·•\-–]+", stripped):
            continue
        cleaned_lines.append(stripped)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned_lines)).strip()


def extract_post_link(article_links: list[str], fallback_url: str) -> str:
    for href in article_links:
        if any(marker in href for marker in POST_URL_MARKERS):
            return href.split("?__cft__")[0].split("&__cft__")[0]
    return fallback_url


def _extract_story_fields(node: Any) -> tuple[list[str], list[str], list[int], list[str]]:
    """Walk a Facebook GraphQL Story subtree to pull caption texts, post URLs, creation_times, and images."""
    texts: list[str] = []
    urls: list[str] = []
    times: list[int] = []
    images: list[str] = []

    stack: list[Any] = [node]
    visited = 0
    while stack and visited < 4000:
        cur = stack.pop()
        visited += 1
        if isinstance(cur, dict):
            # 1) ข้อความแคปชันหลักใน Story ("message": {"text": "..."})
            msg = cur.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("text"), str):
                t = msg["text"].strip()
                if len(t) >= 15 and t not in texts:
                    texts.append(t)

            # 2) ลิงก์โพสต์จริง
            for url_key in ("wwwURL", "permalink_url", "url"):
                u = cur.get(url_key)
                if isinstance(u, str) and "facebook.com" in u and any(m in u for m in POST_URL_MARKERS):
                    clean_u = u.split("?__cft__")[0].split("&__cft__")[0]
                    if clean_u not in urls:
                        urls.append(clean_u)

            # 3) เวลาโพสต์ (Unix timestamp)
            ct = cur.get("creation_time")
            if isinstance(ct, int) and 1500000000 <= ct <= 2500000000:
                times.append(ct)

            # 4) รูปภาพประกอบโพสต์
            for img_key in ("photo_image", "viewer_image", "image"):
                img_obj = cur.get(img_key)
                if isinstance(img_obj, dict):
                    uri = img_obj.get("uri")
                    w = img_obj.get("width") or 0
                    if (
                        isinstance(uri, str)
                        and "scontent" in uri
                        and "emoji.php" not in uri
                        and (w == 0 or w >= 200)
                        and uri not in images
                    ):
                        images.append(uri)

            for k, v in cur.items():
                # ไม่ลงลึกเข้า comments/feedback เพื่อไม่เอาคอมเมนต์คนอื่นมาปนกับแคปชันโพสต์
                if k in ("feedback", "comments", "comment_rendering_instance", "top_reactions", "reactors"):
                    continue
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append(item)

    return texts, urls, times, images


def extract_posts_from_fb_sjs_scripts(
    script_texts: list[str],
    fallback_url: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """
    Parse embedded Facebook Comet/Relay SSR JSON (<script type="application/json">)
    and /api/graphql/ NDJSON responses to extract public posts with full text,
    creation_time, permalink, and images.
    """
    extracted: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    # แตก NDJSON (ตอบกลับจาก /api/graphql/ มักมีหลาย JSON คั่นด้วยขึ้นบรรทัดใหม่)
    json_chunks: list[str] = []
    for raw in script_texts:
        if not raw:
            continue
        stripped = raw.strip()
        if stripped.startswith("for (;;);"):
            stripped = stripped[len("for (;;);") :].strip()
        if "\n" in stripped and stripped.startswith("{"):
            for line in stripped.splitlines():
                line = line.strip()
                if line.startswith("{"):
                    json_chunks.append(line)
        else:
            json_chunks.append(stripped)

    for raw in json_chunks:
        if not raw or ("creation_time" not in raw and "comet_sections" not in raw and "wwwURL" not in raw):
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue

        # ค้นหา Story / Feed node ของแต่ละโพสต์ โดยไม่ข้าม container ที่มี edges/nodes
        stack: list[Any] = [parsed]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                has_feed_children = any(k in cur for k in ("edges", "timeline_list_feed_units", "feed_units"))
                is_story = not has_feed_children and (
                    cur.get("__typename") == "Story"
                    or ("post_id" in cur and ("message" in cur or "comet_sections" in cur or "attachments" in cur))
                )
                if is_story:
                    texts, urls, times, images = _extract_story_fields(cur)
                    if texts:
                        unique_texts = list(dict.fromkeys(texts))
                        full_text = "\n\n".join(unique_texts).strip()
                        post_url = urls[0] if urls else fallback_url
                        creation_time = max(times) if times else None
                        dedup_key = post_url if post_url != fallback_url else full_text[:140]
                        if dedup_key not in seen_keys:
                            seen_keys.add(dedup_key)
                            extracted.append(
                                {
                                    "text": full_text,
                                    "url": post_url,
                                    "creation_time": creation_time,
                                    "images": images[:4],
                                }
                            )
                    continue

                for v in cur.values():
                    if isinstance(v, (dict, list)):
                        stack.append(v)
            elif isinstance(cur, list):
                for item in cur:
                    if isinstance(item, (dict, list)):
                        stack.append(item)

    # เรียงจากโพสต์ใหม่สุดไปเก่าสุด
    extracted.sort(key=lambda x: x.get("creation_time") or 0, reverse=True)
    return extracted[:limit]


class FacebookPublicFetcher(BaseFetcher):
    """
    Best-effort public Facebook Page scraper using Playwright Chromium (No Facebook API, No AI).

    ใช้ 2 ชั้นร่วมกันเพื่อให้ดึงโพสต์จากเพจสาธารณะได้ครบที่สุด:
    1) แกะข้อมูลโพสต์จาก Relay/Comet SSR JSON (<script type="application/json">) ที่ Facebook ส่งมากับหน้าเพจ
       (ได้ข้อความเต็มไม่โดนตัด "ดูเพิ่มเติม" + เวลาโพสต์จริง + ลิงก์โพสต์ + รูปโปสเตอร์)
    2) ดึงจาก DOM จริง (div[role="article"] / data-ad-preview / feed) เป็นตัวเสริม
    """

    def _dismiss_popups(self, page: Any) -> None:
        cookie_selectors = (
            'button:has-text("Decline optional cookies")',
            'button:has-text("Allow all cookies")',
            'div[role="button"]:has-text("Decline optional cookies")',
            'div[role="button"]:has-text("Allow all cookies")',
            'div[role="button"]:has-text("อนุญาตคุกกี้ทั้งหมด")',
        )
        for sel in cookie_selectors:
            try:
                btn = page.locator(sel).first
                if btn.is_visible(timeout=800):
                    btn.click()
                    page.wait_for_timeout(800)
                    break
            except Exception:
                pass

        close_selectors = (
            'div[role="dialog"] div[aria-label="Close"]',
            'div[role="dialog"] div[aria-label="ปิด"]',
            'div[aria-label="Close"]',
            'div[aria-label="ปิด"]',
        )
        for sel in close_selectors:
            try:
                btn = page.locator(sel).first
                if btn.is_visible(timeout=1000):
                    btn.click()
                    page.wait_for_timeout(800)
                    break
            except Exception:
                pass

        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
        except Exception:
            pass

        # หากยังมีป๊อปอัปล็อกอินค้างบังหน้าจอ ให้ซ่อนออกเพื่อให้เลื่อนโหลดฟีดได้
        try:
            page.evaluate(
                """() => {
                    document.querySelectorAll('div[role="dialog"]').forEach(d => d.remove());
                    document.body.style.overflow = 'auto';
                }"""
            )
        except Exception:
            pass

    def fetch(self) -> list[Post]:
        url = (self.cfg.get("url") or "").strip()
        if not url:
            return []

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            logger.warning(
                "[%s] ไม่ได้ติดตั้ง playwright (ข้ามการดึงหน้า Facebook โดยตรง)",
                self.source_id,
            )
            return []

        limit = int(self.cfg.get("limit", 8))
        posts: list[Post] = []

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
                )
                context = browser.new_context(
                    locale="th-TH",
                    timezone_id="Asia/Bangkok",
                    viewport={"width": 1280, "height": 2200},
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/126.0.0.0 Safari/537.36"
                    ),
                )
                page = context.new_page()

                # ดักจับข้อมูล GraphQL ที่ Facebook โหลดเพิ่มตอนเลื่อนหน้าจอ (จะได้โพสต์ที่ 2, 3, 4... ไม่ติดแค่โพสต์ปักหมุด)
                graphql_payloads: list[str] = []

                def _on_response(resp: Any) -> None:
                    try:
                        if "/api/graphql" in resp.url and resp.status == 200:
                            body_text = resp.text()
                            if body_text and ("creation_time" in body_text or "comet_sections" in body_text):
                                graphql_payloads.append(body_text)
                    except Exception:
                        pass

                page.on("response", _on_response)

                page.goto(url, wait_until="domcontentloaded", timeout=max(self.timeout, 30) * 1000)
                page.wait_for_timeout(4000)

                self._dismiss_popups(page)

                # เลื่อนทั้ง window.scrollTo และ mouse.wheel เพื่อกระตุ้น Facebook โหลดโพสต์ถัดไป
                for _ in range(4):
                    try:
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    except Exception:
                        pass
                    page.mouse.wheel(0, 1800)
                    page.wait_for_timeout(2000)
                    self._dismiss_popups(page)

                page_title = ""
                try:
                    page_title = page.title()
                except Exception:
                    pass

                current_url = page.url.lower()
                logger.info("[%s] เปิดหน้า Facebook แล้ว: title=%r | url=%s", self.source_id, page_title, page.url)

                if "/login" in current_url or "checkpoint" in current_url:
                    logger.warning("[%s] Facebook บังคับล็อกอิน (%s) — ข้ามรอบนี้ไปก่อน", self.source_id, page.url)
                    browser.close()
                    return []

                # 1) ดึงจาก <script type="application/json"> (Relay SSR) + GraphQL XHR ที่โหลดเพิ่มตอนเลื่อนจอ
                sjs_scripts: list[str] = page.evaluate(
                    """() => Array.from(document.querySelectorAll('script[type="application/json"]'))
                        .map(s => s.textContent || '')
                        .filter(t => t.length > 200)"""
                )
                sjs_items = extract_posts_from_fb_sjs_scripts(
                    sjs_scripts + graphql_payloads,
                    fallback_url=url,
                    limit=limit,
                )

                # 2) ลองกด "ดูเพิ่มเติม" / "See more" และดึงจาก DOM ควบคู่กันเป็นตัวเสริม
                for more_text in ("ดูเพิ่มเติม", "See more"):
                    try:
                        buttons = page.locator(f'div[role="article"] div[role="button"]:has-text("{more_text}")')
                        count = min(buttons.count(), 5)
                        for idx in range(count):
                            try:
                                if buttons.nth(idx).is_visible(timeout=300):
                                    buttons.nth(idx).click(timeout=500)
                                    page.wait_for_timeout(200)
                            except Exception:
                                pass
                    except Exception:
                        pass

                dom_data: dict[str, Any] = page.evaluate(
                    """(maxCount) => {
                        const extractFromNode = (node) => {
                            const msgNode =
                                node.querySelector('[data-ad-preview="message"]') ||
                                node.querySelector('[data-ad-comet-preview="message"]');
                            const text = ((msgNode && msgNode.innerText) || node.innerText || '').trim();
                            const links = Array.from(node.querySelectorAll('a[href]'))
                                .map(a => a.href)
                                .filter(h => h && h.startsWith('http'));
                            const imgs = Array.from(node.querySelectorAll('img[src]'))
                                .map(img => ({src: img.src, w: img.naturalWidth || 0, h: img.naturalHeight || 0}))
                                .filter(i => i.src.includes('scontent') && !i.src.includes('emoji.php') && (i.w === 0 || i.w >= 180))
                                .map(i => i.src);
                            return {text, links, imgs};
                        };

                        const articleNodes = Array.from(document.querySelectorAll('div[role="article"]'));
                        const msgNodes = Array.from(document.querySelectorAll('[data-ad-preview="message"], [data-ad-comet-preview="message"]'));
                        let nodes = articleNodes.length > 0 ? articleNodes : msgNodes;

                        // fallback เพิ่มเติม: บางเพจสาธารณะใส่โพสต์ใน div[data-pagelet*="ProfileTimeline"] หรือ div[role="feed"]
                        if (nodes.length === 0) {
                            const feed = document.querySelector('[data-pagelet*="ProfileTimeline"], div[role="feed"], div[role="main"]');
                            if (feed) {
                                nodes = Array.from(feed.querySelectorAll('div[dir="auto"]'))
                                    .filter(el => (el.innerText || '').trim().length >= 35)
                                    .map(el => el.closest('div[class]') || el);
                            }
                        }

                        const results = [];
                        for (const node of nodes) {
                            const item = extractFromNode(node);
                            if (item.text.length < 20) continue;
                            results.push(item);
                            if (results.length >= maxCount) break;
                        }
                        return {
                            articlesCount: articleNodes.length,
                            msgCount: msgNodes.length,
                            bodyLen: (document.body.innerText || '').length,
                            items: results,
                        };
                    }""",
                    limit,
                )
                browser.close()

            logger.info(
                "[%s] สรุปการแกะหน้า FB: json_posts=%d | dom_posts=%d (sjs=%d, graphql=%d, articles=%d, msgNodes=%d)",
                self.source_id,
                len(sjs_items),
                len(dom_data.get("items") or []),
                len(sjs_scripts),
                len(graphql_payloads),
                dom_data.get("articlesCount", 0),
                dom_data.get("msgCount", 0),
            )

            seen_snippets: set[str] = set()
            seen_urls: set[str] = set()

            # ใส่ผลจาก SJS JSON ก่อน (แม่นกว่า + มีเวลาโพสต์จริง)
            for item in sjs_items:
                cleaned = clean_facebook_text(item.get("text", ""))
                if len(cleaned) < 15:
                    continue
                post_url = item.get("url") or url
                snippet_key = cleaned[:140]
                if snippet_key in seen_snippets or (post_url != url and post_url in seen_urls):
                    continue
                seen_snippets.add(snippet_key)
                if post_url != url:
                    seen_urls.add(post_url)

                pub_dt = (
                    datetime.fromtimestamp(item["creation_time"], tz=timezone.utc)
                    if item.get("creation_time")
                    else None
                )
                stable_key = post_url if post_url != url else cleaned[:180]
                posts.append(
                    Post(
                        id=make_stable_id(self.source_id, stable_key),
                        source_id=self.source_id,
                        source_name=self.source_name,
                        source_scope=self.source_scope,
                        title=derive_title("", cleaned),
                        body=cleaned,
                        url=post_url,
                        published_at=pub_dt,
                        category="Facebook Page",
                        images=item.get("images") or [],
                    )
                )

            # เติมส่วนที่เจอเพิ่มใน DOM (ถ้ายังไม่ซ้ำกับ SJS)
            for art in dom_data.get("items") or []:
                if len(posts) >= limit:
                    break
                cleaned = clean_facebook_text(art.get("text", ""))
                if len(cleaned) < 20:
                    continue
                post_url = extract_post_link(art.get("links", []), url)
                snippet_key = cleaned[:140]
                if snippet_key in seen_snippets or (post_url != url and post_url in seen_urls):
                    continue
                seen_snippets.add(snippet_key)
                if post_url != url:
                    seen_urls.add(post_url)

                images = list(dict.fromkeys(art.get("imgs", [])))
                stable_key = post_url if post_url != url else cleaned[:180]
                posts.append(
                    Post(
                        id=make_stable_id(self.source_id, stable_key),
                        source_id=self.source_id,
                        source_name=self.source_name,
                        source_scope=self.source_scope,
                        title=derive_title("", cleaned),
                        body=cleaned,
                        url=post_url,
                        published_at=None,
                        category="Facebook Page",
                        images=images[:4],
                    )
                )

            if not posts:
                logger.warning(
                    "[%s] ไม่พบโพสต์สาธารณะจาก %s (Facebook อาจซ่อนโพสต์บน IP ของ Cloud นี้)",
                    self.source_id,
                    url,
                )
        except Exception as exc:
            logger.warning("[%s] ดึงหน้า Facebook %s ไม่สำเร็จ: %s", self.source_id, url, exc)
            return []

        return posts
