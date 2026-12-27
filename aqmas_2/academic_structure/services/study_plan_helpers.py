"""
خدمات مساعدة مشتركة لبناء بيانات الخطة الدراسية وحساب الساعات المعتمدة
وتجميع المقررات الاختيارية حسب مقررات الخطة الاختيارية (plan_slot -> elective_options).
تعتمد على المحرك الموحّد في `core.study_plan_engine`.
"""

from collections import defaultdict
from decimal import Decimal
import re

from academic_structure.models import Course, CourseOffering, StudyPlan
from core.study_plan_engine import (
    build_unified_study_plan_context,
    calc_category_totals as _calc_totals,
    format_course_entry as _format_course_dict,
    format_num as _format_num,
    format_prereq_text as _format_prereq,
)


def is_course_elective(course) -> bool:
    """تحديد ما إذا كان المقرر اختيارياً استناداً إلى الحقول المعتمدة الجديدة."""
    if not course:
        return False
    return bool(
        course.course_type == Course.CourseType.ELECTIVE
        or course.elective_mode
        in (Course.ElectiveMode.PLAN_SLOT, Course.ElectiveMode.ELECTIVE_OPTION)
    )


def classify_course_requirement(course) -> str:
    """تصنيف المقرر بدقة حسب طبيعته (course_nature) ومصدره (course_source) ونوعه (course_type)."""
    if not course:
        return "compulsory"

    if course.course_nature == Course.CourseNature.TRAINING:
        return "training"
    if course.course_nature == Course.CourseNature.PROJECT:
        return "project"

    if course.course_source == Course.CourseSource.UNIVERSITY:
        return "university"
    if course.course_source == Course.CourseSource.FACULTY:
        return "faculty"
    if course.course_source == Course.CourseSource.DEPARTMENT:
        return "department"

    if is_course_elective(course):
        return "elective"
    return "compulsory"


def calculate_study_plan_credit_hours(study_plan) -> Decimal:
    """
    حساب إجمالي الساعات المعتمدة لخطة دراسية:
    - تُستبعد أي مقررات بوضع elective_option من الجمع المباشر (حتى لو سُكّنت بالخطأ).
    - تُجمع ساعات المقررات المسكنة في الخطة شاملةً مقررات plan_slot مرة واحدة لكل مقرر.
    """
    if not study_plan:
        return Decimal("0.00")

    offerings = (
        CourseOffering.objects.filter(study_plan=study_plan)
        .select_related("course")
        .order_by("order", "pk")
    )
    total = Decimal("0.00")
    seen_course_ids = set()
    for off in offerings:
        c = off.course
        if not c or c.pk in seen_course_ids:
            continue
        if c.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION:
            continue
        seen_course_ids.add(c.pk)
        total += c.credit_hours or Decimal("0.00")
    return total


def _course_code_prefix(course, program=None) -> str:
    match = re.match(r"^([A-Za-z]+)", (course.course_code or "").strip())
    if match:
        return match.group(1).upper()
    if program and program.program_code:
        letters = [
            ch.upper()
            for ch in program.program_code
            if ch.isascii() and ch.isalpha()
        ]
        if len(letters) >= 2:
            return "".join(letters[:2])
    return "C"


def build_study_plan_context(program, study_plan=None, include_empty_req_rows=False):
    """
    بناء السياق الكامل للخطة الدراسية وهيكل البرنامج والمقررات الاختيارية
    باستعلامات مجمّعة (بدون N+1) اعتماداً على المحرك الموحّد في core.study_plan_engine.
    """
    if study_plan is None and program is not None:
        study_plan = (
            StudyPlan.objects.filter(academic_program_id=program)
            .order_by("-is_active", "-pk")
            .first()
        )

    raw_offerings = (
        list(
            CourseOffering.objects.filter(study_plan=study_plan)
            .select_related(
                "course",
                "course__pre_request",
                "course__course_request",
                "course__parent_elective_course",
                "course__domain",
                "academic_level",
                "domain",
            )
            .order_by(
                "academic_level__level_number",
                "academic_level__semester_number",
                "order",
                "pk",
            )
        )
        if study_plan
        else []
    )

    offerings = []
    seen_plan_course_ids = set()
    slot_ids = []
    for off in raw_offerings:
        if not off.course or off.course_id in seen_plan_course_ids:
            continue
        if off.course.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION:
            continue
        seen_plan_course_ids.add(off.course_id)
        offerings.append(off)
        if off.course.elective_mode == Course.ElectiveMode.PLAN_SLOT:
            slot_ids.append(off.course_id)

    # استعلام مجمّع واحد لجميع خيارات المقررات الاختيارية (يقضي على N+1)
    options_by_parent_id: dict[int, list[Course]] = defaultdict(list)
    if slot_ids:
        for opt in (
            Course.objects.filter(
                elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
                parent_elective_course_id__in=slot_ids,
            )
            .select_related("pre_request", "course_request", "domain")
            .order_by("order_in_domain", "course_code", "pk")
        ):
            options_by_parent_id[opt.parent_elective_course_id].append(opt)

    return build_unified_study_plan_context(
        offerings=offerings,
        options_by_parent_id=options_by_parent_id,
        study_plan=study_plan,
        fallback_target_credits=(program.total_credit_hours if program else 0) or 0,
        include_empty_req_rows=include_empty_req_rows,
        name_ar_fn=lambda c: c.arabic_name or c.course_name,
        name_en_fn=lambda c: c.english_name or c.course_name,
    )
