import unittest

from src.date_extractor import extract_dates


class TestDateExtractor(unittest.TestCase):
    def test_thai_date_range(self):
        text = "เปิดลงทะเบียนเรียน ตั้งแต่ 15 พ.ค. 69 ถึง 20 พ.ค. 69 ผ่านระบบ ESS"
        dates = extract_dates(text)
        self.assertTrue(any("15 พ.ค. 69 ถึง 20 พ.ค. 69" in d for d in dates), dates)

    def test_deadline_with_thai_digits(self):
        text = "กรุณาส่งเอกสารเทียบโอนหน่วยกิต ภายในวันที่ ๓๐ พฤษภาคม ๒๕๖๙"
        dates = extract_dates(text)
        self.assertTrue(any("ภายในวันที่ 30 พฤษภาคม 2569" in d for d in dates), dates)

    def test_slash_date(self):
        text = "10/12/69 ประกาศกำหนดการปฐมนิเทศนักศึกษาใหม่"
        dates = extract_dates(text)
        self.assertIn("10/12/69", dates)

    def test_date_with_time(self):
        text = "ขอเชิญร่วมกิจกรรมปฐมนิเทศ วันที่ 5 มิถุนายน 2569 เวลา 08.30-16.00 น."
        dates = extract_dates(text)
        self.assertTrue(any("5 มิถุนายน 2569" in d and "08.30-16.00" in d for d in dates), dates)


if __name__ == "__main__":
    unittest.main()
