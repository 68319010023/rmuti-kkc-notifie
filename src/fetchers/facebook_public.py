from __future__ import annotations

import logging
import re
from typing import Any

from src.fetchers.base import BaseFetcher, derive_title, make_stable_id
from src.models import Post

logger = logging.getLogger(__name__)


def _extract_post_link(article_links: list[str], fallback_url: str) -> str:
    for href in article_links:
        if any(p in href for p in ("/posts/", "/permalink/", "/photos/", "/videos/", "story_fbid=")):
            return href.split("?__cft__")[0]
    return fallback_url


class FacebookPublicFetcher(BaseFetcher):
    """
    Best-effort public Facebook Page scraper using Playwright Chromium.

    หมายเหตุ:
    - ใช้ได้ฟรี 100% โดยไม่ต้องมี API Key (เหมาะสำหรับรันบนเครื่องคอมตัวเอง หรือทดลองบน GitHub Actions)
    - Facebook อาจแสดงหน้าล็อกอิน (login wall) เมื่อรันจาก Cloud IP เป็นบางครั้ง
      หากโดนบล็อก ตัวดึงนี้จะแจ้งเตือนใน log แล้วข้ามไปอย่างปลอดภัย ไม่ทำให้ระบบล่ม
      (สำหรับความเสถียร 24/7 บน GitHub Actions แนะนำใช้โหมด RSS Feed คู่กัน)
    """

    def fetch(self) -> list[Post]:
        url = (self.cfg.get("url") or "").strip()
        if not url:
            return []

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            logger.warning(
                "[%s] ไม่ได้ติดตั้ง playwright (ข้ามการดึงหน้า Facebook โดยตรง — "
                "ติดตั้งด้วย `pip install playwright && playwright install chromium` หรือใช้ RSS Feed แทน)",
                self.source_id,
            )
            return []

        limit = int(self.cfg.get("limit", 8))
        posts: list[Post] = []

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(
                    locale="th-TH",
                    viewport={"width": 1280, "height": 1800},
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/126.0.0.0 Safari/537.36"
                    ),
                )
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)
                page.wait_for_timeout(3500)

                # พยายามปิดป๊อปอัปขอเข้าสู่ระบบของ Facebook (ถ้ามี)
                for selector in (
                    'div[role="dialog"] div[aria-label="Close"]',
                    'div[role="dialog"] div[aria-label="ปิด"]',
                    'div[aria-label="Close"]',
                    'div[aria-label="ปิด"]',
                ):
                    try:
                        btn = page.locator(selector).first
                        if btn.is_visible(timeout=1000):
                            btn.click()
                            page.wait_for_timeout(800)
                            break
                    except Exception:
                        pass

                # เลื่อนลงเล็กน้อยเพื่อโหลดโพสต์ล่าสุด
                for _ in range(2):
                    page.mouse.wheel(0, 1400)
                    page.wait_for_timeout(1500)

                # เช็กว่าติดหน้าล็อกอินเต็มหน้าหรือไม่
                current_url = page.url.lower()
                if "/login" in current_url or "checkpoint" in current_url:
                    logger.warning(
                        "[%s] Facebook ขอให้เข้าสู่ระบบ (%s) — ข้ามรอบนี้ไปก่อน (แนะนำใช้ RSS Feed เพื่อความนิ่ง 24/7)",
                        self.source_id,
                        page.url,
                    )
                    browser.close()
                    return []

                # ดึงโพสต์จาก div[role="article"]
                raw_articles: list[dict[str, Any]] = page.evaluate(
                    """(maxCount) => {
                        const nodes = Array.from(document.querySelectorAll('div[role="article"]'));
                        const results = [];
                        for (const node of nodes) {
                            const text = (node.innerText || '').trim();
                            if (text.length < 25) continue;
                            const links = Array.from(node.querySelectorAll('a[href]'))
                                .map(a => a.href)
                                .filter(h => h && h.startsWith('http'));
                            const imgs = Array.from(node.querySelectorAll('img[src]'))
                                .map(img => ({src: img.src, w: img.naturalWidth || 0, h: img.naturalHeight || 0}))
                                .filter(i => i.src.includes('scontent') && !i.src.includes('emoji.php') && (i.w === 0 || i.w >= 180))
                                .map(i => i.src);
                            results.push({text, links, imgs});
                            if (results.length >= maxCount) break;
                        }
                        return results;
                    }""",
                    limit,
                )
                browser.close()

            if not raw_articles:
                logger.warning(
                    "[%s] ไม่พบโพสต์สาธารณะจาก %s (Facebook อาจซ่อนโพสต์บน IP นี้)",
                    self.source_id,
                    url,
                )
                return []

            for art in raw_articles:
                raw_text = re.sub(r"\n{3,}", "\n\n", art.get("text", "")).strip()
                if not raw_text:
                    continue
                post_url = _extract_post_link(art.get("links", []), url)
                images = list(dict.fromkeys(art.get("imgs", [])))
                # ใช้ลิงก์โพสต์ถ้าเจาะจงโพสต์ได้ ไม่งั้นใช้ข้อความช่วงแรกทำ hash
                stable_key = post_url if post_url != url else raw_text[:180]
                posts.append(
                    Post(
                        id=make_stable_id(self.source_id, stable_key),
                        source_id=self.source_id,
                        source_name=self.source_name,
                        source_scope=self.source_scope,
                        title=derive_title("", raw_text),
                        body=raw_text,
                        url=post_url,
                        published_at=None,
                        category="Facebook Page",
                        images=images[:4],
                    )
                )
        except Exception as exc:
            logger.warning("[%s] ดึงหน้า Facebook %s ไม่สำเร็จ: %s", self.source_id, url, exc)
            return []

        return posts
