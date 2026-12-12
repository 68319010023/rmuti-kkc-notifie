from __future__ import annotations

import hashlib
import html
import re
from abc import ABC, abstractmethod
from typing import Any

import requests
import urllib3
from bs4 import BeautifulSoup

from src.models import Post

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "th-TH,th;q=0.9,en;q=0.8",
}


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    return session


def clean_html(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return cleaned.strip()


def extract_images_from_html(raw_html: str) -> list[str]:
    if not raw_html:
        return []
    soup = BeautifulSoup(raw_html, "html.parser")
    images: list[str] = []
    for img in soup.find_all("img"):
        src = (img.get("src") or img.get("data-src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        # ข้ามไอคอนอีโมจิขนาดเล็กจาก Facebook/WordPress
        lowered = src.lower()
        if "emoji.php" in lowered or "s.w.org/images/core/emoji" in lowered:
            continue
        if src not in images:
            images.append(src)
    return images


def make_stable_id(source_id: str, key: str) -> str:
    digest = hashlib.sha256(f"{source_id}::{key}".encode("utf-8")).hexdigest()[:16]
    return f"{source_id}:{digest}"


def derive_title(title: str, body: str, max_len: int = 110) -> str:
    t = re.sub(r"\s+", " ", (title or "")).strip()
    if t:
        return t
    first_line = ""
    for line in (body or "").splitlines():
        line = line.strip()
        if line:
            first_line = line
            break
    if not first_line:
        return "(ไม่มีหัวข้อ)"
    if len(first_line) <= max_len:
        return first_line
    return first_line[: max_len - 1].rstrip() + "…"


class BaseFetcher(ABC):
    def __init__(self, source_cfg: dict[str, Any], timeout: int = 20) -> None:
        self.cfg = source_cfg
        self.source_id: str = source_cfg["id"]
        self.source_name: str = source_cfg.get("name", self.source_id)
        self.source_scope: str = source_cfg.get("scope", "campus")
        self.timeout = timeout
        self.session = build_session()

    @abstractmethod
    def fetch(self) -> list[Post]:
        raise NotImplementedError
