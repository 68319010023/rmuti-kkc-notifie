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
from src.notifier import DiscordNotifier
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


def _send_test_message(webhook_url: str, mention_user_id: str) -> int:
    if not webhook_url:
        logger.error("ไม่พบ DISCORD_WEBHOOK_URL ใน Environment Variable")
        return 1
    notifier = DiscordNotifier(webhook_url=webhook_url, mention_user_id=mention_user_id)
    sample_post = Post(
        id="test:001",
        source_id="test",
        source_name="ทดสอบระบบแจ้งเตือน มทร.อีสาน ขอนแก่น",
        source_scope="faculty",
        title="ทดสอบการเชื่อมต่อ Discord — ระบบแจ้งเตือนวิศวกรรมคอมพิวเตอร์ (เทียบโอน)",
        body=(
            "ถ้านายเห็นข้อความนี้ แปลว่าระบบพร้อมทำงานแล้ว!\n"
            "ต่อไปนี้หากมีประกาศลงทะเบียนเรียน หรือกิจกรรมที่เกี่ยวกับวิศวฯ คอม (เทียบโอน) "
            "บอทจะคัดกรองและเด้งเตือนในห้องนี้ให้อัตโนมัติ"
        ),
        url="https://web.kkc.rmuti.ac.th/news",
        published_at=datetime.now(timezone.utc),
    )
    sample_result = FilterResult(
        is_relevant=True,
        score=8,
        threshold=3,
        urgency="NORMAL",
        matched_topics=["ลงทะเบียนเรียน / วิชาการ", "ตรงโปรไฟล์ (วิศวฯ คอม/เทียบโอน)"],
        matched_keywords=["ลงทะเบียน", "วิศวกรรมคอมพิวเตอร์", "เทียบโอน"],
        extracted_dates=["ตัวอย่าง: ภายในวันที่ 15 พ.ค. 2569"],
        reason="ข้อความทดสอบระบบ",
    )
    ok = notifier.send(sample_post, sample_result)
    if ok:
        logger.info("ส่งข้อความทดสอบเข้า Discord สำเร็จ!")
        return 0
    return 1


def run(args: argparse.Namespace) -> int:
    _configure_logging(args.verbose)
    cfg = load_config(args.config)

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    mention_user_id = os.environ.get("DISCORD_MENTION_USER_ID", "").strip()

    if args.test_discord:
        return _send_test_message(webhook_url, mention_user_id)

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

        # รองรับการอ่าน URL จาก Environment Variable / GitHub Secrets เช่น FB_RMUTIKKC_RSS_URL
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
        logger.info("โหมด --init-seen: บันทึกโพสต์เดิมทั้งหมด %d รายการแล้ว (ไม่ส่งเข้า Discord)", added)
        return 0

    notifier = DiscordNotifier(webhook_url=webhook_url, mention_user_id=mention_user_id) if webhook_url else None
    if not args.dry_run and notifier is None:
        logger.warning(
            "ไม่พบ DISCORD_WEBHOOK_URL — จะทำงานแบบตรวจสอบอย่างเดียว (ไม่ส่งเข้า Discord) "
            "หากต้องการทดสอบให้รันพร้อม --dry-run"
        )

    sent_count = 0
    matched_count = 0
    skipped_seen = 0
    skipped_old = 0
    rejected_count = 0

    # รันจากโพสต์เก่าไปใหม่ เพื่อให้เรียงลำดับสวยงามใน Discord
    for post, min_score in reversed(all_posts):
        if not args.ignore_seen and store.is_seen(post):
            skipped_seen += 1
            continue

        if _is_too_old(post, max_age_days):
            skipped_old += 1
            if not args.dry_run:
                store.mark_seen(post)
            continue

        # ถ้าเปิด OCR และข้อความโพสต์สั้นมาก ให้ลองอ่านข้อความจากรูปโปสเตอร์ก่อนกรอง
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
            logger.info("   🏷️ หมวด: %s | คำที่ตรง: %s", ", ".join(result.matched_topics), ", ".join(result.matched_keywords[:6]))

            if not args.dry_run and notifier is not None:
                if sent_count < max_per_run:
                    if notifier.send(post, result):
                        sent_count += 1
                        store.mark_seen(post)
                        time.sleep(0.8)  # กัน Discord rate limit
                else:
                    logger.warning("ส่งครบโควตาสูงสุด %d ข้อความต่อรอบแล้ว (โพสต์ที่เหลือจะเก็บไว้รอบถัดไป)", max_per_run)
            elif not args.dry_run:
                # กรณีไม่มี webhook ให้ไม่ mark seen จะได้ไม่พลาดส่งเมื่อตั้งค่า webhook แล้ว
                pass
        else:
            rejected_count += 1
            if args.verbose or args.dry_run:
                logger.info("❌ คัดออก [%s] (%s): %s", post.source_id, result.reason, post.title[:80])
            if not args.dry_run:
                store.mark_seen(post)

    if not args.dry_run:
        store.save()

    logger.info(
        "สรุปรอบนี้: ทั้งหมด=%d | ข้าม(เคยดูแล้ว)=%d | ข้าม(เก่าเกิน %d วัน)=%d | คัดออก=%d | ตรงเงื่อนไข=%d | ส่ง Discord=%d",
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
        description="RMUTI Khon Kaen Smart Notifier (Rule-Based, ไม่ใช้ AI) — แจ้งเตือนเข้า Discord"
    )
    parser.add_argument("--config", default=None, help="พาธไปยังไฟล์ config.yaml")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="ทดสอบดึงและคัดกรองโดยไม่ส่งเข้า Discord และไม่บันทึก seen_posts.json",
    )
    parser.add_argument(
        "--ignore-seen",
        action="store_true",
        help="ทดสอบกรองโพสต์ทั้งหมดโดยไม่สนใจประวัติใน seen_posts.json (เหมาะใช้คู่กับ --dry-run)",
    )
    parser.add_argument(
        "--init-seen",
        action="store_true",
        help="บันทึกโพสต์เก่าทั้งหมดว่าดูแล้วโดยไม่ส่งเข้า Discord (เหมาะใช้ครั้งแรก)",
    )
    parser.add_argument(
        "--test-discord",
        action="store_true",
        help="ส่งข้อความทดสอบ 1 ครั้งเข้า DISCORD_WEBHOOK_URL",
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
