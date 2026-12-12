from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.config import load_config
from src.fetchers import create_fetcher
from src.filter_engine import RuleBasedFilterEngine
from src.models import FilterResult, Post
from src.notifier import DiscordNotifier, NtfyNotifier
from src.ocr import extract_text_from_images
from src.storage import SeenStore

# ให้ console Windows แสดงภาษาไทยได้ไม่ error
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

logger = logging.getLogger("rmuti_notifier")


def _configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def _is_too_old(post: Post, max_age_days: int) -> bool:
    if max_age_days <= 0 or post.published_at is None:
        return False
    now = datetime.now(timezone.utc)
    pub = post.published_at
    if pub.tzinfo is None:
        pub = pub.replace(tzinfo=timezone.utc)
    return (now - pub) > timedelta(days=max_age_days)


def _build_notifiers() -> list[DiscordNotifier | NtfyNotifier]:
    notifiers: list[DiscordNotifier | NtfyNotifier] = []
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    mention_user_id = os.environ.get("DISCORD_MENTION_USER_ID", "").strip()
    if webhook_url:
        notifiers.append(DiscordNotifier(webhook_url=webhook_url, mention_user_id=mention_user_id))

    ntfy_topic = os.environ.get("NTFY_TOPIC", "").strip()
    ntfy_server = os.environ.get("NTFY_SERVER", "").strip() or "https://ntfy.sh"
    if ntfy_topic:
        notifiers.append(NtfyNotifier(topic=ntfy_topic, server=ntfy_server))

    return notifiers


def _send_test_message(notifiers: list[DiscordNotifier | NtfyNotifier]) -> int:
    if not notifiers:
        logger.error("ไม่พบ DISCORD_WEBHOOK_URL หรือ NTFY_TOPIC ใน Environment Variable")
        return 1

    sample_post = Post(
        id="test:001",
        source_id="test",
        source_name="ทดสอบระบบแจ้งเตือน มทร.อีสาน ขอนแก่น",
        source_scope="department",
        title="ทดสอบการแจ้งเตือน + ปุ่มเพิ่มลงปฏิทิน (วิศวะคอม ECP เทียบโอน)",
        body=(
            "ถ้านายเห็นข้อความนี้ แปลว่าระบบพร้อมทำงานแล้ว!\n"
            "ลองกดปุ่ม 'เพิ่มลงปฏิทิน' ด้านล่างเพื่อทดสอบบันทึกวันสำคัญลง Google Calendar ได้เลย"
        ),
        url="https://web.kkc.rmuti.ac.th/news",
        published_at=datetime.now(timezone.utc),
    )
    sample_result = FilterResult(
        is_relevant=True,
        score=9,
        threshold=3,
        urgency="NORMAL",
        matched_topics=["🎯 วิศวะคอม (ECP) / เทียบโอน", "📘 ลงทะเบียนเรียน / วิชาการ"],
        matched_keywords=["ลงทะเบียน", "วิศวกรรมคอมพิวเตอร์", "ECP", "เทียบโอน"],
        extracted_dates=["ภายในวันที่ 15 พ.ค. 2569"],
        reason="ข้อความทดสอบระบบ",
    )

    any_ok = False
    for notifier in notifiers:
        ok = notifier.send(sample_post, sample_result)
        if ok:
            logger.info("ส่งข้อความทดสอบเข้า %s สำเร็จ!", notifier.name)
            any_ok = True
        else:
            logger.error("ส่งข้อความทดสอบเข้า %s ไม่สำเร็จ", notifier.name)
    return 0 if any_ok else 1


def run(args: argparse.Namespace) -> int:
    _configure_logging(args.verbose)
    cfg = load_config(args.config)

    notifiers = _build_notifiers()

    if args.test_discord or args.test_notify:
        return _send_test_message(notifiers)

    settings = cfg.get("settings") or {}
    timeout = int(settings.get("http_timeout_seconds", 20))
    max_age_days = int(settings.get("max_age_days", 14))
    max_per_run = int(settings.get("max_notifications_per_run", 10))
    ocr_cfg = settings.get("ocr") or {}
    ocr_enabled = bool(args.ocr or ocr_cfg.get("enabled", False))
    ocr_min_text_len = int(ocr_cfg.get("only_when_text_shorter_than", 200))
    ocr_lang = str(ocr_cfg.get("lang", "tha+eng"))

    base_dir = Path(args.config).resolve().parent if args.config else Path(__file__).resolve().parent.parent
    seen_path = base_dir / settings.get("seen_store_path", "data/seen_posts.json")
    store = SeenStore(seen_path)
    engine = RuleBasedFilterEngine(cfg.get("filters") or {})

    sources = cfg.get("sources") or []
    if args.source:
        sources = [s for s in sources if s.get("id") == args.source]
        if not sources:
            logger.error("ไม่พบ source id '%s' ใน config.yaml", args.source)
            return 1

    all_posts: list[tuple[Post, int | None]] = []
    for src in sources:
        if not src.get("enabled", True) and not args.source:
            logger.debug("[%s] ปิดใช้งานอยู่ — ข้าม", src.get("id"))
            continue

        src_copy = dict(src)
        url_env = str(src_copy.get("url_env") or "").strip()
        if url_env and not str(src_copy.get("url") or "").strip():
            src_copy["url"] = os.environ.get(url_env, "").strip()

        try:
            fetcher = create_fetcher(src_copy, timeout=timeout)
            fetched = fetcher.fetch()
            logger.info("[%s] ดึงข้อมูลได้ %d รายการ", fetcher.source_id, len(fetched))
            min_score = src_copy.get("min_score")
            for post in fetched:
                all_posts.append((post, int(min_score) if min_score is not None else None))
        except Exception as exc:
            logger.error("[%s] เกิดข้อผิดพลาดระหว่างดึงข้อมูล: %s", src.get("id"), exc)

    if args.init_seen:
        added = 0
        for post, _ in all_posts:
            if not store.is_seen(post):
                store.mark_seen(post)
                added += 1
        store.save()
        logger.info("โหมด --init-seen: บันทึกโพสต์เดิมทั้งหมด %d รายการแล้ว (ไม่ส่งแจ้งเตือน)", added)
        return 0

    if not args.dry_run and not notifiers:
        logger.warning(
            "ไม่พบ DISCORD_WEBHOOK_URL หรือ NTFY_TOPIC — จะทำงานแบบตรวจสอบอย่างเดียว (ไม่ส่งแจ้งเตือน) "
            "หากต้องการทดสอบให้รันพร้อม --dry-run"
        )
    elif notifiers:
        logger.info("ช่องทางแจ้งเตือนที่เปิดใช้งาน: %s", ", ".join(n.name for n in notifiers))

    sent_count = 0
    matched_count = 0
    skipped_seen = 0
    skipped_old = 0
    rejected_count = 0

    # รันจากโพสต์เก่าไปใหม่ เพื่อให้เรียงลำดับสวยงาม
    for post, min_score in reversed(all_posts):
        if not args.ignore_seen and store.is_seen(post):
            skipped_seen += 1
            continue

        if _is_too_old(post, max_age_days):
            skipped_old += 1
            if not args.dry_run:
                store.mark_seen(post)
            continue

        if ocr_enabled and post.images and len(post.combined_text) < ocr_min_text_len:
            ocr_text = extract_text_from_images(post.images, lang=ocr_lang)
            if ocr_text:
                post.ocr_text = ocr_text
                logger.debug("[%s] OCR อ่านข้อความจากรูปได้ %d ตัวอักษร", post.source_id, len(ocr_text))

        result = engine.evaluate(post, source_min_score=min_score)

        if result.is_relevant:
            matched_count += 1
            logger.info(
                "✅ ตรงเงื่อนไข [%s] (%s | %d/%d): %s",
                post.source_id,
                result.urgency,
                result.score,
                result.threshold,
                post.title[:90],
            )
            if result.extracted_dates:
                logger.info("   📅 วันที่ที่พบ: %s", " | ".join(result.extracted_dates))
            logger.info(
                "   🏷️ หมวด: %s | คำที่ตรง: %s",
                ", ".join(result.matched_topics),
                ", ".join(result.matched_keywords[:6]),
            )

            if not args.dry_run and notifiers:
                if sent_count < max_per_run:
                    delivered_any = False
                    for notifier in notifiers:
                        if notifier.send(post, result):
                            delivered_any = True
                    if delivered_any:
                        sent_count += 1
                        store.mark_seen(post)
                        time.sleep(0.8)
                else:
                    logger.warning(
                        "ส่งครบโควตาสูงสุด %d ข้อความต่อรอบแล้ว (โพสต์ที่เหลือจะเก็บไว้รอบถัดไป)",
                        max_per_run,
                    )
        else:
            rejected_count += 1
            if args.verbose or args.dry_run:
                logger.info("❌ คัดออก [%s] (%s): %s", post.source_id, result.reason, post.title[:80])
            if not args.dry_run:
                store.mark_seen(post)

    if not args.dry_run:
        store.save()

    logger.info(
        "สรุปรอบนี้: ทั้งหมด=%d | ข้าม(เคยดูแล้ว)=%d | ข้าม(เก่าเกิน %d วัน)=%d | คัดออก=%d | ตรงเงื่อนไข=%d | ส่งแจ้งเตือน=%d",
        len(all_posts),
        skipped_seen,
        max_age_days,
        skipped_old,
        rejected_count,
        matched_count,
        sent_count,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="RMUTI Khon Kaen Smart Notifier (Rule-Based, ไม่ใช้ AI) — แจ้งเตือนเข้า Discord / ntfy.sh + ปุ่มเพิ่มลงปฏิทิน"
    )
    parser.add_argument("--config", default=None, help="พาธไปยังไฟล์ config.yaml")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="ทดสอบดึงและคัดกรองโดยไม่ส่งแจ้งเตือนและไม่บันทึก seen_posts.json",
    )
    parser.add_argument(
        "--ignore-seen",
        action="store_true",
        help="ทดสอบกรองโพสต์ทั้งหมดโดยไม่สนใจประวัติใน seen_posts.json (เหมาะใช้คู่กับ --dry-run)",
    )
    parser.add_argument(
        "--init-seen",
        action="store_true",
        help="บันทึกโพสต์เก่าทั้งหมดว่าดูแล้วโดยไม่ส่งแจ้งเตือน (เหมาะใช้ครั้งแรก)",
    )
    parser.add_argument(
        "--test-notify",
        action="store_true",
        help="ส่งข้อความทดสอบ 1 ครั้งไปยังทุกช่องทางที่ตั้งค่าไว้ (Discord และ/หรือ ntfy.sh)",
    )
    parser.add_argument(
        "--test-discord",
        action="store_true",
        help="ชื่อเดิมของ --test-notify (ส่งข้อความทดสอบเข้าทุกช่องทางที่ตั้งค่าไว้)",
    )
    parser.add_argument(
        "--source",
        default=None,
        help="ระบุ id ของแหล่งข่าวที่ต้องการรันทดสอบเฉพาะแหล่งเดียว",
    )
    parser.add_argument(
        "--ocr",
        action="store_true",
        help="เปิดการอ่านข้อความจากรูปโปสเตอร์ด้วย Tesseract OCR (ต้องติดตั้งเพิ่ม)",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="แสดง log ละเอียด")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
