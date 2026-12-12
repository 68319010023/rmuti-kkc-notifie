from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Post:
    """Normalized announcement item from any source (website, RSS, or Facebook)."""

    id: str
    source_id: str
    source_name: str
    source_scope: str  # "campus" | "faculty" | "department"
    title: str
    body: str
    url: str
    published_at: Optional[datetime] = None
    category: str = ""
    images: list[str] = field(default_factory=list)
    ocr_text: str = ""

    @property
    def combined_text(self) -> str:
        parts = [self.title, self.body, self.category, self.ocr_text]
        return "\n".join(p.strip() for p in parts if p and p.strip())


@dataclass
class FilterResult:
    """Decision and explanation produced by the rule-based filter engine."""

    is_relevant: bool
    score: int
    threshold: int
    urgency: str  # "HIGH" | "NORMAL"
    matched_topics: list[str] = field(default_factory=list)
    matched_keywords: list[str] = field(default_factory=list)
    extracted_dates: list[str] = field(default_factory=list)
    reason: str = ""
