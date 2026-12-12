import unittest
from datetime import date

from src.date_extractor import (
    build_google_calendar_url,
    extract_dates,
    parse_date_range_from_snippet,
    parse_primary_date_range,
)


class TestDateExtractor(unittest.TestCase):
    def test_thai_date_range(self):
        text = "เปิดลงทะเบียนเรียน ตั้งแต่ 15 พ.ค. 69 ถึง 20 พ.ค. 69 ผ่านระบบ ESS"
        dates = extract_dates(text)
        self.assertTrue(any("15 พ.ค. 69 ถึง 20 พ.ค. 69" in d for d in dates), dates)
        parsed = parse_primary_date_range(dates, reference_date=date(2026, 5, 1))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.start_date, date(2026, 5, 15))
        self.assertEqual(parsed.end_date, date(2026, 5, 20))

    def test_deadline_with_thai_digits(self):
        text = "กรุณาส่งเอกสารเทียบโอนหน่วยกิต ภายในวันที่ ๓๐ พฤษภาคม ๒๕๖๙"
        dates = extract_dates(text)
        self.assertTrue(any("ภายในวันที่ 30 พฤษภาคม 2569" in d for d in dates), dates)
        parsed = parse_primary_date_range(dates, reference_date=date(2026, 5, 1))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.start_date, date(2026, 5, 30))
        self.assertEqual(parsed.end_date, date(2026, 5, 30))

    def test_slash_date(self):
        text = "10/12/69 ประกาศกำหนดการปฐมนิเทศนักศึกษาใหม่"
        dates = extract_dates(text)
        self.assertIn("10/12/69", dates)
        parsed = parse_date_range_from_snippet("10/12/69", reference_date=date(2026, 12, 1))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.start_date, date(2026, 12, 10))

    def test_date_with_time(self):
        text = "ขอเชิญร่วมกิจกรรมปฐมนิเทศ วันที่ 5 มิถุนายน 2569 เวลา 08.30-16.00 น."
        dates = extract_dates(text)
        self.assertTrue(any("5 มิถุนายน 2569" in d and "08.30-16.00" in d for d in dates), dates)

    def test_same_month_range_and_google_calendar_url(self):
        parsed = parse_date_range_from_snippet("1 – 8 ธันวาคม 2569", reference_date=date(2026, 11, 30))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.start_date, date(2026, 12, 1))
        self.assertEqual(parsed.end_date, date(2026, 12, 8))

        url = build_google_calendar_url(
            title="ลงทะเบียนเรียนเทียบโอน ECP",
            date_range=parsed,
            details="https://web.kkc.rmuti.ac.th/news",
        )
        self.assertTrue(url.startswith("https://calendar.google.com/calendar/render?"))
        self.assertIn("action=TEMPLATE", url)
        # All-day end date in Google Calendar is exclusive (+1 day -> 20261209)
        self.assertIn("dates=20261201%2F20261209", url)

    def test_buddhist_year_2570_and_until_now_range(self):
        text = "ยื่นเอกสารได้ตั้งแต่ บัดนี้ – 25 มกราคม 2570"
        dates = extract_dates(text)
        parsed = parse_primary_date_range(dates, reference_date=date(2026, 12, 12))
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.start_date, date(2027, 1, 25))
        self.assertEqual(parsed.end_date, date(2027, 1, 25))


if __name__ == "__main__":
    unittest.main()
