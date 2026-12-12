from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlencode

THAI_DIGITS_TRANS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

THAI_MONTH_MAP: dict[str, int] = {
    "มกราคม": 1,
    "ม.ค.": 1,
    "กุมภาพันธ์": 2,
    "ก.พ.": 2,
    "มีนาคม": 3,
    "มี.ค.": 3,
    "เมษายน": 4,
    "เม.ย.": 4,
    "พฤษภาคม": 5,
    "พ.ค.": 5,
    "มิถุนายน": 6,
    "มิ.ย.": 6,
    "กรกฎาคม": 7,
    "ก.ค.": 7,
    "สิงหาคม": 8,
    "ส.ค.": 8,
    "กันยายน": 9,
    "ก.ย.": 9,
    "ตุลาคม": 10,
    "ต.ค.": 10,
    "พฤศจิกายน": 11,
    "พ.ย.": 11,
    "ธันวาคม": 12,
    "ธ.ค.": 12,
}

THAI_MONTHS = (
    r"(?:มกราคม|กุมภาพันธ์|มีนาคม|เมษายน|พฤษภาคม|มิถุนายน|"
    r"กรกฎาคม|สิงหาคม|กันยายน|ตุลาคม|พฤศจิกายน|ธันวาคม|"
    r"ม\.ค\.|ก\.พ\.|มี\.ค\.|เม\.ย\.|พ\.ค\.|มิ\.ย\.|"
    r"ก\.ค\.|ส\.ค\.|ก\.ย\.|ต\.ค\.|พ\.ย\.|ธ\.ค\.)"
)

SINGLE_DATE = rf"(?:\d{{1,2}}(?:\s*[-–ถึง]\s*\d{{1,2}})?\s*{THAI_MONTHS}(?:\s*(?:พ\.ศ\.?\s*)?\d{{2,4}})?)"
SLASH_DATE = r"(?:\d{1,2}/\d{1,2}/\d{2,4})"
DATE_ATOM = rf"(?:{SINGLE_DATE}|{SLASH_DATE})"

# จับช่วงเวลาหรือเดดไลน์ที่มีบริบทชัดก่อน เช่น "ตั้งแต่ ... ถึง ...", "ภายในวันที่ ..."
CONTEXT_DATE_PATTERNS = [
    re.compile(
        rf"(?:ตั้งแต่|ระหว่าง)(?:วันที่)?\s*{DATE_ATOM}\s*(?:ถึง|[-–])\s*(?:วันที่)?\s*{DATE_ATOM}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:บัดนี้)\s*(?:ถึง|[-–])\s*(?:วันที่)?\s*{DATE_ATOM}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:ภายใน|หมดเขต|ปิดรับ|สิ้นสุด|วันสุดท้าย|เปิดรับสมัคร|เปิดลงทะเบียน|ลงทะเบียนได้)(?:วันที่)?\s*[:\-]?\s*{DATE_ATOM}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"วันที่\s*{DATE_ATOM}(?:\s*เวลา\s*\d{{1,2}}[:.]\d{{2}}(?:\s*[-–]\s*\d{{1,2}}[:.]\d{{2}})?\s*น\.?)?",
        re.IGNORECASE,
    ),
    re.compile(DATE_ATOM, re.IGNORECASE),
]

# รูปแบบสำหรับแปลงข้อความวันที่ไทยให้เป็น date(YYYY, MM, DD) ค.ศ. เพื่อสร้างลิงก์ Google Calendar
RE_THAI_RANGE_SAME_MONTH = re.compile(
    rf"(?P<d1>\d{{1,2}})\s*[-–ถึง]\s*(?P<d2>\d{{1,2}})\s*(?P<m>{THAI_MONTHS})(?:\s*(?:พ\.ศ\.?\s*)?(?P<y>\d{{2,4}}))?"
)
RE_THAI_TWO_DATES = re.compile(
    rf"(?P<d1>\d{{1,2}})\s*(?P<m1>{THAI_MONTHS})(?:\s*(?:พ\.ศ\.?\s*)?(?P<y1>\d{{2,4}}))?"
    rf"\s*(?:ถึง|[-–])\s*(?:วันที่)?\s*"
    rf"(?P<d2>\d{{1,2}})\s*(?P<m2>{THAI_MONTHS})(?:\s*(?:พ\.ศ\.?\s*)?(?P<y2>\d{{2,4}}))?"
)
RE_THAI_SINGLE = re.compile(
    rf"(?P<d>\d{{1,2}})\s*(?P<m>{THAI_MONTHS})(?:\s*(?:พ\.ศ\.?\s*)?(?P<y>\d{{2,4}}))?"
)
RE_SLASH_DATE = re.compile(r"(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>\d{2,4})")


@dataclass
class ParsedDateRange:
    raw_text: str
    start_date: date
    end_date: date


def normalize_thai_digits(text: str) -> str:
    return (text or "").translate(THAI_DIGITS_TRANS)


def _to_ad_year(year_str: str | None, month: int, ref_date: date) -> int:
    if not year_str:
        # ถ้าไม่ระบุปี ให้เลือกปีปัจจุบัน (หรือปีหน้าหากเดือนนั้นผ่านไปแล้วเกิน 2 เดือน)
        candidate = ref_date.year
        if month < ref_date.month - 2:
            candidate += 1
        return candidate

    y = int(year_str)
    if y >= 2400:
        # พ.ศ. 4 หลัก เช่น 2569 -> 2026
        return y - 543
    if y >= 1900:
        # ค.ศ. 4 หลัก เช่น 2026
        return y
    if y >= 40:
        # พ.ศ. 2 หลัก เช่น 69 -> 2569 -> 2026
        return (2500 + y) - 543
    # ค.ศ. 2 หลัก เช่น 26 -> 2026
    return 2000 + y


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date_range_from_snippet(snippet: str, reference_date: date | None = None) -> ParsedDateRange | None:
    """Parse a Thai date snippet into a Gregorian (AD) start/end date range."""
    ref = reference_date or date.today()
    norm = re.sub(r"\s+", " ", normalize_thai_digits(snippet)).strip()
    if not norm:
        return None

    # 1) ช่วงวันที่ข้ามเดือน เช่น "28 พ.ค. 69 ถึง 2 มิ.ย. 69"
    m = RE_THAI_TWO_DATES.search(norm)
    if m:
        m1 = THAI_MONTH_MAP[m.group("m1")]
        m2 = THAI_MONTH_MAP[m.group("m2")]
        y2 = _to_ad_year(m.group("y2") or m.group("y1"), m2, ref)
        y1 = _to_ad_year(m.group("y1"), m1, ref) if m.group("y1") else (y2 - 1 if m1 > m2 else y2)
        d1 = _safe_date(y1, m1, int(m.group("d1")))
        d2 = _safe_date(y2, m2, int(m.group("d2")))
        if d1 and d2:
            if d2 < d1:
                d1, d2 = d2, d1
            return ParsedDateRange(raw_text=snippet, start_date=d1, end_date=d2)

    # 2) ช่วงวันที่ในเดือนเดียวกัน เช่น "1 – 8 ธันวาคม 2569" หรือ "10-12 มิ.ย. 69"
    m = RE_THAI_RANGE_SAME_MONTH.search(norm)
    if m:
        month = THAI_MONTH_MAP[m.group("m")]
        year = _to_ad_year(m.group("y"), month, ref)
        d1 = _safe_date(year, month, int(m.group("d1")))
        d2 = _safe_date(year, month, int(m.group("d2")))
        if d1 and d2:
            if d2 < d1:
                d1, d2 = d2, d1
            return ParsedDateRange(raw_text=snippet, start_date=d1, end_date=d2)

    # 3) วันที่เดี่ยวแบบชื่อเดือนไทย เช่น "25 มกราคม 2570" หรือ "ภายในวันที่ 15 พ.ค. 69"
    m = RE_THAI_SINGLE.search(norm)
    if m:
        month = THAI_MONTH_MAP[m.group("m")]
        year = _to_ad_year(m.group("y"), month, ref)
        d1 = _safe_date(year, month, int(m.group("d")))
        if d1:
            return ParsedDateRange(raw_text=snippet, start_date=d1, end_date=d1)

    # 4) วันที่แบบตัวเลขทับ เช่น "10/12/69" หรือ "15/05/2569"
    m = RE_SLASH_DATE.search(norm)
    if m:
        month = int(m.group("m"))
        day = int(m.group("d"))
        if 1 <= month <= 12 and 1 <= day <= 31:
            year = _to_ad_year(m.group("y"), month, ref)
            d1 = _safe_date(year, month, day)
            if d1:
                return ParsedDateRange(raw_text=snippet, start_date=d1, end_date=d1)

    return None


def parse_primary_date_range(
    extracted_dates: list[str],
    reference_date: date | None = None,
) -> ParsedDateRange | None:
    """Pick the most actionable date/deadline from extracted Thai date snippets."""
    if not extracted_dates:
        return None
    # ให้ความสำคัญกับประโยคที่มีคำบอกเดดไลน์ก่อน
    priority_keywords = ("ภายใน", "หมดเขต", "วันสุดท้าย", "สิ้นสุด", "ปิดรับ", "ตั้งแต่", "ระหว่าง", "บัดนี้")
    ordered = sorted(
        extracted_dates,
        key=lambda s: 0 if any(k in s for k in priority_keywords) else 1,
    )
    for snippet in ordered:
        parsed = parse_date_range_from_snippet(snippet, reference_date=reference_date)
        if parsed:
            return parsed
    return None


def build_google_calendar_url(
    title: str,
    date_range: ParsedDateRange,
    details: str = "",
    location: str = "มทร.อีสาน วิทยาเขตขอนแก่น",
) -> str:
    """
    Build a 1-click Google Calendar 'Add Event' template URL (no API key required).
    Google Calendar all-day end date is exclusive (+1 day).
    """
    start_str = date_range.start_date.strftime("%Y%m%d")
    end_exclusive = (date_range.end_date + timedelta(days=1)).strftime("%Y%m%d")

    clean_title = re.sub(r"\s+", " ", (title or "")).strip()[:140]
    clean_details = (details or "").strip()[:800]

    params = {
        "action": "TEMPLATE",
        "text": f"[มทร.ขอนแก่น] {clean_title}",
        "dates": f"{start_str}/{end_exclusive}",
        "details": clean_details,
        "location": location,
    }
    return f"https://calendar.google.com/calendar/render?{urlencode(params)}"


def extract_dates(text: str, max_results: int = 4) -> list[str]:
    """Extract Thai dates, ranges, and deadlines from announcement text."""
    if not text:
        return []
    normalized = re.sub(r"\s+", " ", normalize_thai_digits(text))
    found: list[str] = []

    for pattern in CONTEXT_DATE_PATTERNS:
        for match in pattern.finditer(normalized):
            snippet = match.group(0).strip(" .,;:-")
            if not snippet:
                continue
            # ไม่เก็บซ้ำถ้าเป็นส่วนย่อยของช่วงวันที่ที่จับได้แล้ว
            if any(snippet in existing for existing in found):
                continue
            # ถ้าจับช่วงที่ยาวกว่าและครอบคลุมอันเดิม ให้แทนที่
            found = [existing for existing in found if existing not in snippet]
            found.append(snippet)
            if len(found) >= max_results:
                return found

    return found
