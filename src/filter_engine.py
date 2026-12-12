from __future__ import annotations

import re
from typing import Any

from src.date_extractor import extract_dates, normalize_thai_digits
from src.models import FilterResult, Post


def _normalize(text: str) -> str:
    text = normalize_thai_digits(text or "")
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def _find_matches(text_norm: str, keywords: list[str]) -> list[str]:
    matched: list[str] = []
    for kw in keywords:
        kw_norm = _normalize(kw)
        if not kw_norm:
            continue
        # สำหรับคำอังกฤษสั้นๆ (เช่น cpe, ess, reg) เช็กขอบเขตคำเพื่อกันการไปตรงกลางคำอื่น
        if re.fullmatch(r"[a-z0-9._-]+", kw_norm) and len(kw_norm) <= 4:
            if re.search(rf"(?<![a-z0-9]){re.escape(kw_norm)}(?![a-z0-9])", text_norm):
                matched.append(kw)
        elif kw_norm in text_norm:
            matched.append(kw)
    return matched


class RuleBasedFilterEngine:
    """
    Deterministic, zero-AI rule-based filter tailored for:
    RMUTI Khon Kaen — Faculty of Engineering, Computer Engineering (Transfer Program).
    """

    def __init__(self, filter_cfg: dict[str, Any]) -> None:
        self.cfg = filter_cfg or {}
        self.excluded_categories: set[str] = {
            _normalize(c) for c in self.cfg.get("excluded_categories", [])
        }
        self.hard_exclude_keywords: list[str] = list(self.cfg.get("hard_exclude_keywords", []))
        self.scope_thresholds: dict[str, int] = {
            "campus": 4,
            "faculty": 3,
            "department": 1,
            **{k: int(v) for k, v in (self.cfg.get("scope_thresholds") or {}).items()},
        }
        self.conditional_exclusions: list[dict[str, Any]] = list(
            self.cfg.get("conditional_exclusions", [])
        )
        self.topics: dict[str, dict[str, Any]] = dict(self.cfg.get("topics", {}))
        self.urgency_keywords: list[str] = list(self.cfg.get("urgency_keywords", []))
        self.urgency_bonus: int = int(self.cfg.get("urgency_bonus", 2))
        self.required_topics_by_scope: dict[str, list[str]] = dict(
            self.cfg.get("required_topics_by_scope", {})
        )

    def evaluate(self, post: Post, source_min_score: int | None = None) -> FilterResult:
        threshold = (
            int(source_min_score)
            if source_min_score is not None
            else self.scope_thresholds.get(post.source_scope, 4)
        )
        full_text = post.combined_text
        text_norm = _normalize(full_text)
        extracted_dates = extract_dates(full_text)

        # 1) ตรวจหมวดหมู่ที่คัดทิ้งทันที (เช่น จัดซื้อจัดจ้าง, พัสดุ, สมัครงาน)
        if post.category:
            post_cats = [_normalize(c) for c in post.category.split(",") if c.strip()]
            for cat in post_cats:
                if cat in self.excluded_categories:
                    return FilterResult(
                        is_relevant=False,
                        score=-999,
                        threshold=threshold,
                        urgency="NORMAL",
                        extracted_dates=extracted_dates,
                        reason=f"คัดทิ้งจากหมวดหมู่: {post.category}",
                    )

        # 2) ตรวจคำต้องห้ามถาวร (จัดซื้อจัดจ้าง / รับสมัครอาจารย์ / ข่าวพิธีการทั่วไป)
        excluded_hits = _find_matches(text_norm, self.hard_exclude_keywords)
        if excluded_hits:
            return FilterResult(
                is_relevant=False,
                score=-999,
                threshold=threshold,
                urgency="NORMAL",
                extracted_dates=extracted_dates,
                reason=f"คัดทิ้งจากคำต้องห้าม: {', '.join(excluded_hits[:3])}",
            )

        # 3) ตรวจเงื่อนไขคัดทิ้งแบบมีข้อยกเว้น (คณะอื่น / สาขาอื่น / ปวช.-ปวส. อย่างเดียว)
        for rule in self.conditional_exclusions:
            rule_name = rule.get("name", "เงื่อนไขเฉพาะกลุ่มอื่น")
            exclude_hits = _find_matches(text_norm, rule.get("exclude_if", []))
            if exclude_hits:
                unless_hits = _find_matches(text_norm, rule.get("unless_contains", []))
                if not unless_hits:
                    return FilterResult(
                        is_relevant=False,
                        score=-100,
                        threshold=threshold,
                        urgency="NORMAL",
                        extracted_dates=extracted_dates,
                        reason=f"คัดทิ้ง ({rule_name}): {', '.join(exclude_hits[:3])}",
                    )

        # 4) ให้คะแนนตามหมวดหมู่ที่สนใจ (ลงทะเบียนเรียน / กิจกรรม / ตรงโปรไฟล์)
        total_score = 0
        matched_topics: list[str] = []
        matched_keywords: list[str] = []

        for topic_id, topic_cfg in self.topics.items():
            keywords = topic_cfg.get("keywords", [])
            weight = int(topic_cfg.get("weight", 2))
            max_points = int(topic_cfg.get("max_points", weight * 2))
            label = str(topic_cfg.get("label", topic_id))

            hits = _find_matches(text_norm, keywords)
            if hits:
                pts = min(len(hits) * weight, max_points)
                total_score += pts
                matched_topics.append(label)
                for h in hits:
                    if h not in matched_keywords:
                        matched_keywords.append(h)

        # 5) ตรวจคำเร่งด่วน
        urgency_hits = _find_matches(text_norm, self.urgency_keywords)
        urgency = "HIGH" if urgency_hits else "NORMAL"
        if urgency_hits and (total_score > 0 or post.source_scope == "department"):
            total_score += self.urgency_bonus
            for h in urgency_hits:
                if h not in matched_keywords:
                    matched_keywords.append(h)

        # ถ้ามาจากเพจสาขาวิศวะคอม (ECP) โดยตรง ให้ติดป้ายสาขาอัตโนมัติ (เมื่อผ่านด่านคัดทิ้งมาแล้ว)
        if post.source_scope == "department" and not any("วิศวะคอม" in t for t in matched_topics):
            matched_topics.insert(0, "🎯 เพจสาขาวิศวะคอม (ECP) โดยตรง")

        # 6) ตรวจว่าตรงหมวดหมู่บังคับของ scope นั้นๆ หรือไม่ (ป้องกันข่าวที่มีแต่คำว่า "วิศวกรรม" แต่ไม่ใช่เรื่องเรียน/กิจกรรม)
        required_topic_ids = self.required_topics_by_scope.get(post.source_scope, [])
        if required_topic_ids:
            required_labels = {
                str(self.topics[tid].get("label", tid))
                for tid in required_topic_ids
                if tid in self.topics
            }
            if required_labels and not (set(matched_topics) & required_labels):
                return FilterResult(
                    is_relevant=False,
                    score=total_score,
                    threshold=threshold,
                    urgency=urgency,
                    matched_topics=matched_topics,
                    matched_keywords=matched_keywords[:8],
                    extracted_dates=extracted_dates,
                    reason="ไม่ตรงหมวดหมู่หลักที่ติดตาม (ลงทะเบียนเรียน / กิจกรรม)",
                )

        is_relevant = total_score >= threshold
        reason = (
            f"ผ่านเกณฑ์ ({total_score}/{threshold} คะแนน) — หมวด: {', '.join(matched_topics)}"
            if is_relevant
            else f"คะแนนไม่ถึงเกณฑ์ ({total_score}/{threshold})"
        )

        return FilterResult(
            is_relevant=is_relevant,
            score=total_score,
            threshold=threshold,
            urgency=urgency,
            matched_topics=matched_topics,
            matched_keywords=matched_keywords[:10],
            extracted_dates=extracted_dates,
            reason=reason,
        )
