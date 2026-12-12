import unittest

from src.config import load_config
from src.filter_engine import RuleBasedFilterEngine
from src.models import Post


def _make_post(
    title: str,
    body: str = "",
    scope: str = "campus",
    category: str = "",
    source_id: str = "test_src",
) -> Post:
    return Post(
        id=f"{source_id}:1",
        source_id=source_id,
        source_name="Test Source",
        source_scope=scope,
        title=title,
        body=body,
        url="https://example.com/post/1",
        category=category,
    )


class TestRuleBasedFilterEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cfg = load_config()
        cls.engine = RuleBasedFilterEngine(cfg["filters"])

    # --- กรณีต้องคัดทิ้ง (ข่าวจริงจากเว็บ มทร.ขอนแก่น และข่าวที่ไม่เกี่ยวกับ นศ.วิศวฯ คอม เทียบโอน) ---

    def test_reject_ebidding_even_if_mentions_engineering(self):
        post = _make_post(
            title="ประกาศประกวดราคาซื้อชุดเครื่องปรับอากาศคณะวิศวกรรมศาสตร์ จำนวน 1 ชุด ด้วยวิธีประกวดราคาอิเล็กทรอนิกส์ (e-bidding)",
            category="จัดซื้อจัดจ้าง",
            scope="campus",
        )
        res = self.engine.evaluate(post)
        self.assertFalse(res.is_relevant, res.reason)

    def test_reject_pr_ceremony_news(self):
        post = _make_post(
            title="มทร.อีสาน วิทยาเขตขอนแก่น ร่วมเป็นเกียรติในพิธีมอบทุนการศึกษาโครงการเพื่อเด็กพิการ",
            category="ข่าว",
            scope="campus",
        )
        res = self.engine.evaluate(post)
        self.assertFalse(res.is_relevant, res.reason)

    def test_reject_faculty_edpex_and_km_sharing(self):
        post = _make_post(
            title="คณะวิศวกรรมศาสตร์ ได้รับผลคะแนน EdPEx ประจำปีการศึกษา 2568 335 คะแนน",
            scope="faculty",
        )
        res = self.engine.evaluate(post)
        self.assertFalse(res.is_relevant, res.reason)

    def test_reject_other_major_only(self):
        post = _make_post(
            title="แจ้งกำหนดการลงทะเบียนกิจกรรมอบรมนักศึกษา สาขาวิศวกรรมโยธา",
            scope="faculty",
        )
        res = self.engine.evaluate(post)
        self.assertFalse(res.is_relevant, res.reason)

    def test_reject_other_faculty_only(self):
        post = _make_post(
            title="กิจกรรมปฐมนิเทศนักศึกษาใหม่ คณะบริหารธุรกิจและเทคโนโลยีสารสนเทศ",
            scope="campus",
        )
        res = self.engine.evaluate(post)
        self.assertFalse(res.is_relevant, res.reason)

    def test_reject_vocational_only(self):
        post = _make_post(
            title="ประกาศกำหนดการปฐมนิเทศและลงทะเบียนเรียน นักศึกษา ปวช. ปี 1",
            scope="campus",
        )
        res = self.engine.evaluate(post)
        self.assertFalse(res.is_relevant, res.reason)

    def test_reject_drafting_skill_test(self):
        post = _make_post(
            title="10/12/69 ประกาศรายชื่อผู้มีสิทธิ์เข้ารับการทดสอบฝีมือแรงงานแห่งชาติ สาขาช่างเขียนแบบ",
            category="ข่าวประชาสัมพันธ์",
            scope="campus",
        )
        res = self.engine.evaluate(post)
        self.assertFalse(res.is_relevant, res.reason)

    # --- กรณีต้องแจ้งเตือน (ตรงโปรไฟล์ วิศวกรรมคอมพิวเตอร์ หลักสูตรเทียบโอน / ลงทะเบียน / กิจกรรม) ---

    def test_accept_transfer_cpe_registration_urgent(self):
        post = _make_post(
            title="ด่วน! แจ้งนักศึกษาใหม่ หลักสูตรเทียบโอน สาขาวิศวกรรมคอมพิวเตอร์ ลงทะเบียนเรียน",
            body="ให้ดำเนินการผ่านระบบ ESS ภายในวันที่ 15 พ.ค. 69",
            scope="faculty",
        )
        res = self.engine.evaluate(post)
        self.assertTrue(res.is_relevant, res.reason)
        self.assertEqual(res.urgency, "HIGH")
        self.assertTrue(any("15 พ.ค. 69" in d for d in res.extracted_dates))

    def test_accept_pws_to_transfer_program_post(self):
        post = _make_post(
            title="ประกาศรายงานตัวนักศึกษา ปวส. เข้าศึกษาต่อหลักสูตรเทียบโอน วิศวกรรมคอมพิวเตอร์",
            body="รายงานตัวและขึ้นทะเบียนนักศึกษา วันที่ 20 พ.ค. 69",
            scope="campus",
        )
        res = self.engine.evaluate(post)
        self.assertTrue(res.is_relevant, res.reason)

    def test_accept_midterm_exam_schedule_labeled_as_campus_not_cpe_specific(self):
        post = _make_post(
            title="ตารางสอบกลางภาคเรียนที่ 2 /2569",
            body="สำหรับนักศึกษาคณะครุศาสตร์ฯ คณะวิศวกรรมศาสตร์ คณะบริหารธุรกิจฯ และ ปวส.",
            category="ข่าวประชาสัมพันธ์",
            scope="campus",
        )
        res = self.engine.evaluate(post, source_min_score=3)
        self.assertTrue(res.is_relevant, res.reason)
        self.assertIn("🏛️ ประกาศส่วนกลาง (รวมคณะวิศวฯ)", res.matched_topics)
        self.assertNotIn("🎯 วิศวะคอม (ECP) / เทียบโอน", res.matched_topics)

    def test_reject_student_org_election(self):
        post = _make_post(
            title="ประกาศเปลี่ยนแปลง กำหนดการการเลือกตั้งองค์กรนักศึกษา ประจำปีการศึกษา 2570",
            category="ข่าวประชาสัมพันธ์",
            scope="campus",
        )
        res = self.engine.evaluate(post, source_min_score=3)
        self.assertFalse(res.is_relevant, res.reason)

    def test_accept_cpe_specific_colloquial_thai(self):
        post = _make_post(
            title="แจ้งนักศึกษา วิศวะคอม เทียบโอน เข้าอบรมก่อนเปิดเทอม",
            body="วันที่ 1 มิ.ย. 69 ห้องปฏิบัติการคอมพิวเตอร์",
            scope="faculty",
        )
        res = self.engine.evaluate(post)
        self.assertTrue(res.is_relevant, res.reason)
        self.assertIn("🎯 วิศวะคอม (ECP) / เทียบโอน", res.matched_topics)

    def test_accept_ecp_acronym_on_faculty_page(self):
        post = _make_post(
            title="แจ้งนักศึกษาสาขา ECP เข้ารับคู่มือเรียนวันพรุ่งนี้",
            scope="faculty",
        )
        res = self.engine.evaluate(post)
        self.assertTrue(res.is_relevant, res.reason)
        self.assertIn("🎯 วิศวะคอม (ECP) / เทียบโอน", res.matched_topics)

    def test_department_scope_accepts_short_sudden_post_and_still_rejects_ebidding(self):
        sudden = _make_post(
            title="ด่วน! วันนี้ห้องแล็บตึก 18 ปิดปรับปรุงชั่วคราว",
            scope="department",
        )
        res_ok = self.engine.evaluate(sudden)
        self.assertTrue(res_ok.is_relevant, res_ok.reason)
        self.assertEqual(res_ok.urgency, "HIGH")
        self.assertIn("🎯 เพจสาขาวิศวะคอม (ECP) โดยตรง", res_ok.matched_topics)

        junk = _make_post(
            title="ประกาศประกวดราคาจัดซื้อจัดจ้างโต๊ะคอมพิวเตอร์",
            scope="department",
        )
        res_junk = self.engine.evaluate(junk)
        self.assertFalse(res_junk.is_relevant, res_junk.reason)

    def test_accept_engineering_all_majors_activity(self):
        post = _make_post(
            title="ขอเชิญนักศึกษาคณะวิศวกรรมศาสตร์ ทุกสาขา เข้าร่วมกิจกรรมรับน้องและเก็บชั่วโมงกิจกรรม",
            body="จัดขึ้นระหว่างวันที่ 10-12 มิ.ย. 69",
            scope="faculty",
        )
        res = self.engine.evaluate(post)
        self.assertTrue(res.is_relevant, res.reason)


if __name__ == "__main__":
    unittest.main()
