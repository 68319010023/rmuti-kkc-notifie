from __future__ import annotations

import re

THAI_DIGITS_TRANS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")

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
        rf"(?:ภายใน|หมดเขต|ปิดรับ|สิ้นสุด|วันสุดท้าย|เปิดรับสมัคร|เปิดลงทะเบียน|ลงทะเบียนได้)(?:วันที่)?\s*[:\-]?\s*{DATE_ATOM}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"วันที่\s*{DATE_ATOM}(?:\s*เวลา\s*\d{{1,2}}[:.]\d{{2}}(?:\s*[-–]\s*\d{{1,2}}[:.]\d{{2}})?\s*น\.?)?",
        re.IGNORECASE,
    ),
    re.compile(DATE_ATOM, re.IGNORECASE),
]


def normalize_thai_digits(text: str) -> str:
    return (text or "").translate(THAI_DIGITS_TRANS)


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
