from __future__ import annotations

import logging
import re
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
        # ข้ามบรรทัดที่เป็นตัวเลขล้วนๆ หรือยอดไลก์/คอมเมนต์สั้นๆ เช่น "12", "3 comments", "5 shares", "2 ความคิดเห็น"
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
        if any(
            p in href
            for p in ("/posts/", "/permalink/", "/photos/", "/videos/", "/reel/", "story_fbid=", "pfbid")
        ):
            return href.split("?__cft__")[0].split("&__cft__")[0]
    return fallback_url


class FacebookPublicFetcher(BaseFetcher):
    """
    Best-effort public Facebook Page scraper using Playwright Chromium (No Facebook API, No AI).

    หมายเหตุ:
    - ใช้ได้ฟรี 100% ไม่ต้องมี API Key
    - หาก Facebook แสดงหน้าล็อกอิน (login wall) บน Cloud IP จะแจ้งเตือนใน log แล้วข้ามอย่างปลอดภัย
      ไม่ทำให้การดึงข่าวจากเว็บไซต์หลักล่ม
    """

    def _dismiss_popups(self, page: Any) -> None:
        # 1) ปิดป๊อปอัปคุกกี้ (มักขึ้นเมื่อรันบน GitHub Actions US/EU)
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

        # 2) ปิดป๊อปอัปขอเข้าสู่ระบบของ Facebook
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
                    return
            except Exception:
                pass

        # 3) ลองกดปุ่ม Escape เผื่อปิด dialog ได้
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(500)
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
                    viewport={"width": 1280, "height": 2000},
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/126.0.0.0 Safari/537.36"
                    ),
                )
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=max(self.timeout, 30) * 1000)
                page.wait_for_timeout(4000)

                self._dismiss_popups(page)

                # เลื่อนลงเพื่อให้ Facebook โหลดโพสต์เพิ่มเติม
                for _ in range(3):
                    page.mouse.wheel(0, 1500)
                    page.wait_for_timeout(1500)

                page_title = ""
                try:
                    page_title = page.title()
                except Exception:
                    pass

                current_url = page.url.lower()
                logger.info("[%s] เปิดหน้า Facebook แล้ว: title=%r | url=%s", self.source_id, page_title, page.url)

                if "/login" in current_url or "checkpoint" in current_url:
                    logger.warning(
                        "[%s] Facebook บังคับล็อกอิน (%s) — ข้ามรอบนี้ไปก่อน",
                        self.source_id,
                        page.url,
                    )
                    browser.close()
                    return []

                # ลองกด "ดูเพิ่มเติม" / "See more" บนโพสต์ที่มองเห็น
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

                # ดึงโพสต์จาก div[role="article"] หรือ fallback เป็น data-ad-preview="message"
                raw_articles: list[dict[str, Any]] = page.evaluate(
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

                        let nodes = Array.from(document.querySelectorAll('div[role="article"]'));
                        if (nodes.length === 0) {
                            nodes = Array.from(document.querySelectorAll('[data-ad-preview="message"], [data-ad-comet-preview="message"]'));
                        }

                        const results = [];
                        for (const node of nodes) {
                            const item = extractFromNode(node);
                            if (item.text.length < 20) continue;
                            results.push(item);
                            if (results.length >= maxCount) break;
                        }
                        return results;
                    }""",
                    limit,
                )
                browser.close()

            if not raw_articles:
                logger.warning(
                    "[%s] ไม่พบโพสต์สาธารณะจาก %s (Facebook อาจซ่อนโพสต์บน IP ของ Cloud นี้)",
                    self.source_id,
                    url,
                )
                return []

            seen_snippets: set[str] = set()
            for art in raw_articles:
                cleaned = clean_facebook_text(art.get("text", ""))
                if len(cleaned) < 20:
                    continue
                snippet_key = cleaned[:140]
                if snippet_key in seen_snippets:
                    continue
                seen_snippets.add(snippet_key)

                post_url = extract_post_link(art.get("links", []), url)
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
        except Exception as exc:
            logger.warning("[%s] ดึงหน้า Facebook %s ไม่สำเร็จ: %s", self.source_id, url, exc)
            return []

        return posts
