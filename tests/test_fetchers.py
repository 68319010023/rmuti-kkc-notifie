import json
import tempfile
import unittest
from pathlib import Path

from src.fetchers.facebook_public import (
    clean_facebook_text,
    extract_post_link,
    extract_posts_from_fb_sjs_scripts,
)
from src.fetchers.kkc_inertia import parse_kkc_inertia_html
from src.fetchers.rss_fetcher import parse_rss_xml
from src.fetchers.wp_json import parse_wp_json_items
from src.models import FilterResult, Post
from src.notifier import NtfyNotifier, build_discord_payload, build_ntfy_payload
from src.storage import SeenStore


class TestFetchersAndStorage(unittest.TestCase):
    def test_kkc_inertia_parser(self):
        inertia_payload = {
            "component": "NewsIndex",
            "props": {
                "items": [
                    {
                        "title": "ตารางสอบกลางภาคเรียนที่ 2 /2569",
                        "href": "/news-details/midterm-2-2569",
                        "image": "https://web.kkc.rmuti.ac.th/uploads/sample.jpg",
                        "category": "ข่าวประชาสัมพันธ์",
                        "publishedAt": "2026-11-30T04:34:11+00:00",
                        "excerpt": "ประกาศตารางสอบสำหรับนักศึกษาทุกคณะ",
                    }
                ]
            },
        }
        html = f'<html><body><script data-page="app" type="application/json">{json.dumps(inertia_payload, ensure_ascii=False)}</script></body></html>'
        posts = parse_kkc_inertia_html(
            html_text=html,
            base_url="https://web.kkc.rmuti.ac.th/news",
            source_id="kkc_web_pr",
            source_name="เว็บ มทร.ขอนแก่น",
            source_scope="campus",
        )
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].url, "https://web.kkc.rmuti.ac.th/news-details/midterm-2-2569")
        self.assertEqual(posts[0].category, "ข่าวประชาสัมพันธ์")
        self.assertEqual(posts[0].images, ["https://web.kkc.rmuti.ac.th/uploads/sample.jpg"])

    def test_wp_json_parser_handles_empty_title_and_strips_emoji_img(self):
        wp_items = [
            {
                "id": 10200,
                "date": "2026-12-10T10:00:00",
                "link": "https://www.eng.rmuti.ac.th/2019/?p=10200",
                "title": {"rendered": ""},
                "content": {
                    "rendered": (
                        "<p>ประกาศลงทะเบียนเรียน นักศึกษาเทียบโอน วิศวกรรมคอมพิวเตอร์</p>"
                        '<img src="https://static.xx.fbcdn.net/images/emoji.php/v9/t8d/1/16/2699.png" />'
                        '<img src="https://www.eng.rmuti.ac.th/2019/wp-content/uploads/2026/12/poster.jpg" />'
                    )
                },
                "categories": [35],
            }
        ]
        posts = parse_wp_json_items(
            items=wp_items,
            source_id="eng_web",
            source_name="เว็บคณะวิศวฯ",
            source_scope="faculty",
            category_map={35: "ข่าวประชาสัมพันธ์"},
        )
        self.assertEqual(len(posts), 1)
        self.assertIn("ประกาศลงทะเบียนเรียน", posts[0].title)
        self.assertEqual(
            posts[0].images,
            ["https://www.eng.rmuti.ac.th/2019/wp-content/uploads/2026/12/poster.jpg"],
        )
        self.assertEqual(posts[0].category, "ข่าวประชาสัมพันธ์")

    def test_rss_parser_rss2_with_media(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
          <channel>
            <title>Facebook Page</title>
            <item>
              <title>แจ้งกำหนดการปฐมนิเทศนักศึกษาใหม่ เทียบโอน</title>
              <link>https://www.facebook.com/eng.rmuti.kkc/posts/12345</link>
              <pubDate>Fri, 11 Dec 2026 08:00:00 +0700</pubDate>
              <description><![CDATA[<p>ลงทะเบียนเข้าร่วมกิจกรรมวันที่ 15 พ.ค. 69</p><img src="https://example.com/p1.jpg" />]]></description>
              <media:content url="https://example.com/p2.jpg" medium="image" />
            </item>
          </channel>
        </rss>"""
        posts = parse_rss_xml(xml, "fb_eng_kkc_rss", "FB คณะวิศวฯ", "faculty")
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0].url, "https://www.facebook.com/eng.rmuti.kkc/posts/12345")
        self.assertIn("https://example.com/p2.jpg", posts[0].images)
        self.assertIn("https://example.com/p1.jpg", posts[0].images)

    def test_seen_store_deduplicates_across_sources_by_url(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = SeenStore(Path(tmpdir) / "seen.json")
            p1 = Post(
                id="kkc_web_pr:aaa",
                source_id="kkc_web_pr",
                source_name="PR",
                source_scope="campus",
                title="ตารางสอบกลางภาคเรียนที่ 2 /2569 สำหรับนักศึกษา",
                body="รายละเอียด",
                url="https://web.kkc.rmuti.ac.th/news-details/same-post",
            )
            p2 = Post(
                id="kkc_web_all:bbb",
                source_id="kkc_web_all",
                source_name="ALL",
                source_scope="campus",
                title="ตารางสอบกลางภาคเรียนที่ 2 /2569 สำหรับนักศึกษา",
                body="รายละเอียด",
                url="https://web.kkc.rmuti.ac.th/news-details/same-post",
            )
            self.assertFalse(store.is_seen(p1))
            store.mark_seen(p1)
            store.save()

            reloaded = SeenStore(Path(tmpdir) / "seen.json")
            self.assertTrue(reloaded.is_seen(p2))

    def test_discord_payload_urgent_mentions_user(self):
        post = Post(
            id="x:1",
            source_id="fb_eng_kkc_rss",
            source_name="Facebook คณะวิศวกรรมศาสตร์",
            source_scope="faculty",
            title="ด่วน! ปิดระบบลงทะเบียนคืนนี้",
            body="รีบลงทะเบียนภายในวันที่ 15 พ.ค. 69",
            url="https://www.facebook.com/eng.rmuti.kkc/posts/999",
            images=["https://example.com/poster.jpg"],
        )
        res = FilterResult(
            is_relevant=True,
            score=9,
            threshold=3,
            urgency="HIGH",
            matched_topics=["ลงทะเบียนเรียน / วิชาการ"],
            matched_keywords=["ด่วน", "ลงทะเบียน"],
            extracted_dates=["ภายในวันที่ 15 พ.ค. 69"],
        )
        payload = build_discord_payload(post, res, mention_user_id="123456789")
        self.assertIn("<@123456789>", payload["content"])
        self.assertEqual(payload["embeds"][0]["color"], 0xE74C3C)
        self.assertEqual(payload["embeds"][0]["image"]["url"], "https://example.com/poster.jpg")
        # ตรวจว่ามีปุ่ม 1-click เพิ่มลง Google Calendar ในฟิลด์วันที่
        date_fields = [f for f in payload["embeds"][0]["fields"] if "วันที่" in f["name"]]
        self.assertEqual(len(date_fields), 1)
        self.assertIn("https://calendar.google.com/calendar/render?", date_fields[0]["value"])
        self.assertIn("20260515%2F20260516", date_fields[0]["value"])

    def test_ntfy_payload_utf8_and_action_buttons(self):
        post = Post(
            id="x:2",
            source_id="fb_ecp_kkc_direct",
            source_name="Facebook สาขาวิศวกรรมคอมพิวเตอร์ (ECP)",
            source_scope="department",
            title="ด่วน! ปฐมนิเทศนักศึกษาเทียบโอน ECP",
            body="เข้าร่วมวันที่ 20 พฤษภาคม 2569 เวลา 09.00 น.",
            url="https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/123",
            images=["https://example.com/ecp_poster.jpg"],
        )
        res = FilterResult(
            is_relevant=True,
            score=10,
            threshold=0,
            urgency="HIGH",
            matched_topics=["🎯 วิศวะคอม (ECP) / เทียบโอน"],
            matched_keywords=["ด่วน", "เทียบโอน", "ECP"],
            extracted_dates=["วันที่ 20 พฤษภาคม 2569 เวลา 09.00 น."],
        )
        payload = build_ntfy_payload("rmuti-ecp-secret-topic", post, res)
        self.assertEqual(payload["topic"], "rmuti-ecp-secret-topic")
        self.assertEqual(payload["priority"], 5)
        self.assertEqual(payload["attach"], "https://example.com/ecp_poster.jpg")
        self.assertEqual(len(payload["actions"]), 2)
        self.assertEqual(payload["actions"][0]["label"], "เปิดประกาศ")
        self.assertEqual(payload["actions"][1]["label"], "📅 เพิ่มลงปฏิทิน")
        self.assertIn("dates=20260520%2F20260521", payload["actions"][1]["url"])

        # ทดสอบกรณีเผลอวางลิงก์เต็ม https://ntfy.sh/my-topic ลงใน NTFY_TOPIC
        n1 = NtfyNotifier("https://ntfy.sh/rmuti-ecp-test123/")
        self.assertEqual(n1.server, "https://ntfy.sh")
        self.assertEqual(n1.topic, "rmuti-ecp-test123")
        n2 = NtfyNotifier("ntfy.sh/rmuti-ecp-test456")
        self.assertEqual(n2.topic, "rmuti-ecp-test456")

    def test_facebook_text_cleaning_and_link_extraction(self):
        raw = "ประกาศลงทะเบียนนักศึกษา ECP\nภายในวันที่ 20 พ.ค. 69\n12\n3 comments\nLike\nComment\nShare\nถูกใจ"
        cleaned = clean_facebook_text(raw)
        self.assertIn("ประกาศลงทะเบียนนักศึกษา ECP", cleaned)
        self.assertNotIn("Like", cleaned)
        self.assertNotIn("3 comments", cleaned)
        self.assertNotIn("ถูกใจ", cleaned)

        link = extract_post_link(
            [
                "https://www.facebook.com/ecp.eng.rmuti.ac.th/",
                "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid0123456?__cft__[0]=abc",
            ],
            "https://www.facebook.com/ecp.eng.rmuti.ac.th/",
        )
        self.assertEqual(link, "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid0123456")

    def test_facebook_sjs_json_story_extraction(self):
        fake_sjs = json.dumps(
            {
                "require": [
                    [
                        "ScheduledServerJS",
                        "handle",
                        None,
                        [
                            {
                                "data": {
                                    "node": {
                                        "__typename": "Story",
                                        "post_id": "99887766",
                                        "wwwURL": "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid0999?__cft__[0]=xyz",
                                        "comet_sections": {
                                            "context_layout": {
                                                "story": {
                                                    "comet_sections": {
                                                        "metadata": [
                                                            {"story": {"creation_time": 1765450000}}
                                                        ]
                                                    }
                                                }
                                            },
                                            "content": {
                                                "story": {
                                                    "message": {
                                                        "text": "ด่วน! นักศึกษาเทียบโอน ECP มารับตารางเรียนภายในวันที่ 15 พ.ค. 69"
                                                    },
                                                    "attachments": [
                                                        {
                                                            "media": {
                                                                "photo_image": {
                                                                    "uri": "https://scontent.fbkk5-1.fna.fbcdn.net/v/t39.30808-6/poster.jpg",
                                                                    "width": 1080,
                                                                }
                                                            }
                                                        }
                                                    ],
                                                }
                                            },
                                        },
                                    }
                                }
                            }
                        ],
                    ]
                ]
            },
            ensure_ascii=False,
        )
        items = extract_posts_from_fb_sjs_scripts(
            [fake_sjs],
            fallback_url="https://www.facebook.com/ecp.eng.rmuti.ac.th/",
            limit=5,
        )
        self.assertEqual(len(items), 1)
        self.assertIn("นักศึกษาเทียบโอน ECP", items[0]["text"])
        self.assertEqual(items[0]["url"], "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid0999")
        self.assertEqual(items[0]["creation_time"], 1765450000)
        self.assertEqual(
            items[0]["images"],
            ["https://scontent.fbkk5-1.fna.fbcdn.net/v/t39.30808-6/poster.jpg"],
        )

    def test_facebook_graphql_ndjson_multiple_stories(self):
        line1 = json.dumps(
            {
                "data": {
                    "node": {
                        "timeline_list_feed_units": {
                            "edges": [
                                {
                                    "node": {
                                        "__typename": "Story",
                                        "post_id": "111",
                                        "wwwURL": "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid001",
                                        "creation_time": 1765400000,
                                        "message": {"text": "โพสต์ปักหมุดเก่า แนะนำสาขาวิศวกรรมคอมพิวเตอร์"},
                                    }
                                },
                                {
                                    "node": {
                                        "__typename": "Story",
                                        "post_id": "222",
                                        "wwwURL": "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid002",
                                        "creation_time": 1765500000,
                                        "message": {"text": "ด่วน! โพสต์ใหม่ล่าสุด เปิดลงทะเบียนเรียนเทียบโอน ECP"},
                                    }
                                },
                            ]
                        }
                    }
                }
            },
            ensure_ascii=False,
        )
        line2 = json.dumps(
            {
                "data": {
                    "node": {
                        "__typename": "Story",
                        "post_id": "333",
                        "wwwURL": "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid003",
                        "creation_time": 1765450000,
                        "message": {"text": "กำหนดการกิจกรรมปฐมนิเทศนักศึกษาใหม่ คณะวิศวกรรมศาสตร์"},
                    }
                }
            },
            ensure_ascii=False,
        )
        ndjson = f"for (;;);{line1}\n{line2}"
        items = extract_posts_from_fb_sjs_scripts(
            [ndjson],
            fallback_url="https://www.facebook.com/ecp.eng.rmuti.ac.th/",
            limit=5,
        )
        self.assertEqual(len(items), 3)
        # เรียงจากใหม่สุดไปเก่าสุด
        self.assertEqual(items[0]["url"], "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid002")
        self.assertEqual(items[1]["url"], "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid003")
        self.assertEqual(items[2]["url"], "https://www.facebook.com/ecp.eng.rmuti.ac.th/posts/pfbid001")


if __name__ == "__main__":
    unittest.main()
