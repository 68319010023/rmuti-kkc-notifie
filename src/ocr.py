from __future__ import annotations

import io
import logging
from typing import Iterable

import requests

logger = logging.getLogger(__name__)


def extract_text_from_images(
    image_urls: Iterable[str],
    lang: str = "tha+eng",
    max_images: int = 2,
    timeout: int = 15,
) -> str:
    """
    Optional free OCR using local Tesseract (no AI API required).
    Returns empty string safely if pytesseract/Pillow/Tesseract binary is unavailable.
    """
    urls = [u for u in image_urls if u][:max_images]
    if not urls:
        return ""

    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.debug("ไม่ได้ติดตั้ง pytesseract/Pillow — ข้ามการอ่านข้อความจากรูปภาพ")
        return ""

    extracted_chunks: list[str] = []
    for url in urls:
        try:
            resp = requests.get(
                url,
                timeout=timeout,
                verify=False,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content))
            text = pytesseract.image_to_string(img, lang=lang).strip()
            if text:
                extracted_chunks.append(text)
        except Exception as exc:
            logger.debug("OCR รูปภาพ %s ไม่สำเร็จ: %s", url, exc)

    return "\n".join(extracted_chunks).strip()
