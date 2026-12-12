from __future__ import annotations

import logging
import time
from datetime import timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import requests

from src.date_extractor import build_google_calendar_url, parse_primary_date_range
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


def _build_calendar_link(post: Post, result: FilterResult) -> str:
    parsed = parse_primary_date_range(result.extracted_dates)
    if not parsed:
        return ""
    detail_parts = [f"แหล่งข่าว: {post.source_name}"]
    if post.url:
        detail_parts.append(f"ลิงก์ต้นฉบับ: {post.url}")
    if post.body:
        detail_parts.append("")
        detail_parts.append(_truncate(post.body, 400))
    return build_google_calendar_url(
        title=post.title,
        date_range=parsed,
        details="\n".join(detail_parts),
    )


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
    calendar_url = _build_calendar_link(post, result)

    if result.extracted_dates:
        dates_text = "\n".join(f"• {d}" for d in result.extracted_dates)
        if calendar_url:
            dates_text += f"\n\n👉 [**➕ บันทึกลง Google Calendar (1 คลิก)**]({calendar_url})"
        fields.append(
            {
                "name": "📅 วันที่ / กำหนดการที่พบในประกาศ",
                "value": _truncate(dates_text, 1020),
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


def build_ntfy_payload(
    topic: str,
    post: Post,
    result: FilterResult,
) -> dict[str, Any]:
    """
    Build a UTF-8 JSON payload for ntfy.sh mobile push notifications
    with 1-click 'Open Post' and 'Add to Google Calendar' action buttons.
    """
    _, prefix = _pick_color_and_icon(result)
    title = _truncate(f"{prefix} {post.title}", 160)

    lines: list[str] = []
    if result.extracted_dates:
        lines.append("📅 วันที่: " + " | ".join(result.extracted_dates[:2]))
    if result.matched_topics:
        lines.append("🏷️ " + ", ".join(result.matched_topics))
    lines.append(f"📌 {post.source_name}")

    snippet_source = post.body.strip()
    if snippet_source.startswith(post.title) and len(snippet_source) > len(post.title) + 10:
        snippet_source = snippet_source[len(post.title) :].lstrip(" :-\n")
    if snippet_source:
        lines.append("")
        lines.append(_truncate(snippet_source, 320))

    priority = 5 if result.urgency == "HIGH" else 3
    tags = ["rotating_light", "mortar_board"] if result.urgency == "HIGH" else ["loudspeaker", "mortar_board"]

    actions: list[dict[str, Any]] = []
    if post.url:
        actions.append(
            {
                "action": "view",
                "label": "เปิดประกาศ",
                "url": post.url,
                "clear": False,
            }
        )

    calendar_url = _build_calendar_link(post, result)
    if calendar_url:
        actions.append(
            {
                "action": "view",
                "label": "📅 เพิ่มลงปฏิทิน",
                "url": calendar_url,
                "clear": False,
            }
        )

    payload: dict[str, Any] = {
        "topic": topic,
        "title": title,
        "message": "\n".join(lines),
        "priority": priority,
        "tags": tags,
    }
    if post.url:
        payload["click"] = post.url
    if post.images:
        payload["attach"] = post.images[0]
    if actions:
        payload["actions"] = actions
    return payload


class DiscordNotifier:
    name = "Discord"

    def __init__(self, webhook_url: str, mention_user_id: str = "", timeout: int = 15) -> None:
        self.webhook_url = (webhook_url or "").strip()
        self.mention_user_id = (mention_user_id or "").strip()
        self.timeout = timeout

    def send(self, post: Post, result: FilterResult) -> bool:
        if not self.webhook_url:
            raise ValueError("ยังไม่ได้ตั้งค่า DISCORD_WEBHOOK_URL")

        payload = build_discord_payload(post, result, mention_user_id=self.mention_user_id)
        for _ in range(3):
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


class NtfyNotifier:
    """
    Free mobile push notifier via ntfy.sh (no account required).
    Uses ntfy JSON publishing endpoint for full Thai UTF-8 support + action buttons.
    """

    name = "ntfy.sh"

    def __init__(self, topic: str, server: str = "https://ntfy.sh", timeout: int = 15) -> None:
        raw_topic = (topic or "").strip()
        raw_server = (server or "https://ntfy.sh").strip().rstrip("/")
        # รองรับกรณีผู้ใช้เผลอวางลิงก์เต็ม เช่น https://ntfy.sh/my-topic ลงใน NTFY_TOPIC
        if raw_topic.startswith(("http://", "https://")):
            parsed_u = urlparse(raw_topic)
            if parsed_u.scheme and parsed_u.netloc:
                raw_server = f"{parsed_u.scheme}://{parsed_u.netloc}"
                raw_topic = parsed_u.path.strip("/")
        elif raw_topic.lower().startswith("ntfy.sh/"):
            raw_topic = raw_topic[len("ntfy.sh/") :].strip("/")

        self.topic = raw_topic.strip("/")
        self.server = raw_server
        self.timeout = timeout

    def send(self, post: Post, result: FilterResult) -> bool:
        if not self.topic:
            raise ValueError("ยังไม่ได้ตั้งค่า NTFY_TOPIC")

        payload = build_ntfy_payload(self.topic, post, result)
        try:
            resp = requests.post(self.server, json=payload, timeout=self.timeout)
            if 200 <= resp.status_code < 300:
                return True
            logger.error(
                "ส่งเข้า ntfy.sh ไม่สำเร็จ (HTTP %s): %s",
                resp.status_code,
                resp.text[:300],
            )
            return False
        except Exception as exc:
            logger.error("เกิดข้อผิดพลาดระหว่างส่งเข้า ntfy.sh: %s", exc)
            return False
