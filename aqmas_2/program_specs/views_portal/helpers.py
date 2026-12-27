"""
دوال مساعدة مشتركة لمعالجات ورشة توصيف البرامج (`program_specs/views_portal/helpers.py`).
"""

from __future__ import annotations

import datetime
from decimal import Decimal, InvalidOperation
import re

from core.models import AcademicStaff
from program_specs.models import Course as RefCourse, ProgramSpecification


def _clean_pasted_lines(raw_text: str) -> list[str]:
    if not raw_text:
        return []
    cleaned_lines: list[str] = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^[\s•●▪▫◦\-–—\*]+", "", line).strip()
        line = re.sub(r"^\(?\d+[\.\)\-–:]\s*", "", line).strip()
        if line:
            cleaned_lines.append(line)
    return cleaned_lines


def _parse_outcome_line(raw_line: str, default_domain: str, seq_num: int) -> tuple[str, str, str]:
    line = raw_line.strip()
    match = re.match(r"^([A-Za-z]{1,4}\s*\d{1,2})\s*[:\-–—\)\.]\s*(.+)$", line)
    if match:
        code = re.sub(r"\s+", "", match.group(1)).upper()[:20]
        text = match.group(2).strip()
        first_char = code[:1]
        domain = first_char if first_char in ("A", "B", "C", "D") else default_domain
        return code, domain, text

    cleaned = re.sub(r"^[\s•●▪▫◦\-–—\*]+", "", line).strip()
    cleaned = re.sub(r"^\(?\d+[\.\)\-–:]\s*", "", cleaned).strip()
    domain = default_domain if default_domain in ("A", "B", "C", "D") else "A"
    code = f"{domain}{seq_num}"
    return code, domain, cleaned


def _parse_course_line(raw_line: str) -> tuple[str, int, int, str]:
    parts = [p.strip() for p in raw_line.split("|") if p.strip()]
    raw_name = parts[0] if parts else raw_line.strip()
    name = re.sub(r"^[\s•●▪▫◦\-–—\*]+", "", raw_name).strip()
    name = re.sub(r"^\(?\d+[\.\)\-–:]\s*", "", name).strip()[:150]
    theory = 0
    practical = 0
    ctype = RefCourse.CourseTypes.MANDATORY

    if len(parts) >= 2 and parts[1].isdigit():
        theory = min(int(parts[1]), 20)
    if len(parts) >= 3 and parts[2].isdigit():
        practical = min(int(parts[2]), 20)
    if len(parts) >= 4 and ("اختيار" in parts[3] or "opt" in parts[3].lower()):
        ctype = RefCourse.CourseTypes.OPTIONAL
    return name, theory, practical, ctype


def _parse_date_or_none(val: str | None) -> datetime.date | None:
    val_str = (val or "").strip()
    if not val_str:
        return None
    try:
        return datetime.date.fromisoformat(val_str)
    except ValueError:
        return None


def _parse_decimal_or_none(val: str | None) -> Decimal | None:
    val_str = (val or "").strip()
    if not val_str:
        return None
    try:
        return Decimal(val_str)
    except (InvalidOperation, ValueError):
        return None


def _parse_int(val: str | None, default: int = 0, *, min_v: int = 0, max_v: int = 99) -> int:
    s = (val or "").strip()
    try:
        n = int(s)
    except (TypeError, ValueError):
        return default
    return max(min_v, min(max_v, n))


def _parse_positive_int_or_none(val) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        n = int(str(val).strip())
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def _resolve_actor_staff(user) -> AcademicStaff | None:
    if not user or not user.is_authenticated:
        return None
    return getattr(user, "academic_staff", None)


def _attach_reviewer_notes_to_context(
    spec: ProgramSpecification, context: dict, review_summary: dict
) -> None:
    """إلحاق أحدث ReviewerNote بكل كائن في سياق خطوات المعالج ليظهر تنبيه المراجع بجوار السجل."""
    by_model = review_summary.get("notes_by_model_and_id") or {}
    context["spec_self_note"] = by_model.get("programspecification", {}).get(spec.pk)

    list_mappings = [
        ("project_assessment_items", "projectassessmentitem"),
        ("spec_domains", "domain"),
        ("teaching_strategies", "specteachingstrategy"),
        ("assessment_strategies", "specassessmentstrategy"),
        ("program_policies", "specprogrampolicy"),
        ("program_grading_scales", "specgradingscale"),
        ("facilities_required", "specfacilityrequired"),
        ("program_assessments", "specprogramassessment"),
        ("reference_programs", "referenceprogram"),
        ("uni_refs", "referenceprogram"),
        ("nars_refs", "referenceprogram"),
        ("bodies_refs", "referenceprogram"),
        ("obj_alignments", "objectiveslinkingmapping"),
        ("pilo_alignments", "learningoutcomeslinkingmapping"),
        ("grad_specifications", "graduatespecification"),
        ("course_alignments", "courseslinking"),
    ]
    for ctx_key, model_key in list_mappings:
        model_notes = by_model.get(model_key) or {}
        items = context.get(ctx_key) or []
        for obj in items:
            obj.reviewer_note = model_notes.get(obj.pk)
