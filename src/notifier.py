from __future__ import annotations

import logging
import time
from datetime import timedelta, timezone
from typing import Any

import requests

from src.models import FilterResult, Post

logger = logging.getLogger(__name__)

BANGKOK_TZ = timezone(timedelta(hours=7))

COLOR_URGENT = 0xE74C3C        # แดง: ด่วน / ใกล้หมดเขต
COLOR_CPE_DIRECT = 0x9B59B6    # ม่วง: เจาะจง วิศวะคอม / เทียบโอน โดยตรง
COLOR_REGISTRATION = 0x3498DB  # ฟ้า: ลงทะเบียนเรียน / วิชาการ
COLOR_ACTIVITY = 0x2ECC71      # เขียว: กิจกรรม
COLOR_DEFAULT = 0xF39C12       # ส้ม: ประกาศทั่วไปที่เกี่ยวข้อง


def _truncate(text: str, max_len: int) -> str:
    clean = (text or "").strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def _pick_color_and_icon(result: FilterResult) -> tuple[int, str]:
    topics_joined = " ".join(result.matched_topics)
    if result.urgency == "HIGH":
        if "วิศวะคอม" in topics_joined or "เทียบโอน" in topics_joined:
            return COLOR_URGENT, "🚨🎯 [ด่วน - วิศวะคอม]"
        return COLOR_URGENT, "🚨 [ด่วน]"
    if "วิศวะคอม" in topics_joined or "เทียบโอน" in topics_joined:
        return COLOR_CPE_DIRECT, "🎯 [วิศวะคอม/เทียบโอน]"
    if "ลงทะเบียน" in topics_joined or "วิชาการ" in topics_joined:
        return COLOR_REGISTRATION, "📘 [ส่วนกลาง/วิชาการ]"
    if "กิจกรรม" in topics_joined:
        return COLOR_ACTIVITY, "🎉 [กิจกรรม]"
    return COLOR_DEFAULT, "📢"


def build_discord_payload(
    post: Post,
    result: FilterResult,
    mention_user_id: str = "",
) -> dict[str, Any]:
    color, prefix = _pick_color_and_icon(result)
    embed_title = _truncate(f"{prefix} {post.title}", 250)

    # สร้างข้อความเนื้อหาโดยหลีกเลี่ยงการซ้ำกับหัวข้อ
    snippet_source = post.body.strip()
    if snippet_source.startswith(post.title) and len(snippet_source) > len(post.title) + 10:
        snippet_source = snippet_source[len(post.title) :].lstrip(" :-\n")
    description = _truncate(snippet_source, 550) if snippet_source else "คลิกลิงก์ด้านบนเพื่อดูรายละเอียดประกาศฉบับเต็ม"

    fields: list[dict[str, Any]] = []

    if result.extracted_dates:
        dates_text = "\n".join(f"• {d}" for d in result.extracted_dates)
        fields.append(
            {
                "name": "📅 วันที่ / กำหนดการที่พบในประกาศ",
                "value": _truncate(dates_text, 1000),
                "inline": False,
            }
        )

    if result.matched_topics:
        fields.append(
            {
                "name": "🏷️ หมวดหมู่ที่ตรงกับคุณ",
                "value": ", ".join(result.matched_topics),
                "inline": True,
            }
        )

    fields.append(
        {
            "name": "📌 แหล่งข่าว",
            "value": post.source_name,
            "inline": True,
        }
    )

    if result.matched_keywords:
        fields.append(
            {
                "name": "🔎 คำสำคัญที่จับได้",
                "value": _truncate(", ".join(result.matched_keywords[:8]), 300),
                "inline": False,
            }
        )

    if post.url:
        fields.append(
            {
                "name": "🔗 ลิงก์ต้นทาง",
                "value": f"[เปิดดูประกาศต้นฉบับ]({post.url})",
                "inline": False,
            }
        )

    footer_parts = [f"คะแนนความเกี่ยวข้อง: {result.score}/{result.threshold}"]
    if post.published_at:
        dt_th = post.published_at.astimezone(BANGKOK_TZ)
        footer_parts.append(f"เผยแพร่: {dt_th.strftime('%d/%m/%Y %H:%M น.')}")

    embed: dict[str, Any] = {
        "title": embed_title,
        "description": description,
        "color": color,
        "fields": fields,
        "footer": {"text": " | ".join(footer_parts)},
    }
    if post.url:
        embed["url"] = post.url
    if post.images:
        embed["image"] = {"url": post.images[0]}

    content = ""
    if mention_user_id and result.urgency == "HIGH":
        content = f"<@{mention_user_id}> มีประกาศด่วนจาก มทร.ขอนแก่น!"

    payload: dict[str, Any] = {
        "username": "RMUTI-KKC แจ้งเตือนวิศวฯ คอม",
        "embeds": [embed],
    }
    if content:
        payload["content"] = content
    return payload


class DiscordNotifier:
    def __init__(self, webhook_url: str, mention_user_id: str = "", timeout: int = 15) -> None:
        self.webhook_url = (webhook_url or "").strip()
        self.mention_user_id = (mention_user_id or "").strip()
        self.timeout = timeout

    def send(self, post: Post, result: FilterResult) -> bool:
        if not self.webhook_url:
            raise ValueError("ยังไม่ได้ตั้งค่า DISCORD_WEBHOOK_URL")

        payload = build_discord_payload(post, result, mention_user_id=self.mention_user_id)
        for attempt in range(3):
            resp = requests.post(self.webhook_url, json=payload, timeout=self.timeout)
            if resp.status_code in (200, 204):
                return True
            if resp.status_code == 429:
                retry_after = 2.0
                try:
                    retry_after = float(resp.json().get("retry_after", 2.0))
                except Exception:
                    pass
                logger.warning("Discord rate limit — รอ %.1f วินาทีแล้วลองใหม่", retry_after)
                time.sleep(min(retry_after + 0.5, 10.0))
                continue
            logger.error(
                "ส่งเข้า Discord ไม่สำเร็จ (HTTP %s): %s",
                resp.status_code,
                resp.text[:300],
            )
            return False
        return False
