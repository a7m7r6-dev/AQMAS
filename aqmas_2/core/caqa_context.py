"""
مساعدات تنسيق وبناء سياق قوالب CAQA T3 المشتركة (`core/caqa_context.py`):
تنهي الاستيراد العكسي بين `academic_structure` و`program_specs` وتوفّر مصدراً واحداً
لتنسيق جدول الـ 10 صفوف، المرافق، المراجع، تقييم التدريب الميداني، والصور المؤسسية.
"""

from __future__ import annotations

from pathlib import Path
import re
from types import SimpleNamespace

from django.conf import settings

from core.context_processors import _encode_file_as_data_uri, get_ssot_context
from core.models import InstitutionProfile


def _load_ssot_context() -> dict:
    """جلب سياق الهوية المؤسسية المركزية (SSOT)."""
    return dict(get_ssot_context())


class _ResponsibleUnitProxy:
    """يتيح قراءة اسم الوحدة المسؤولة كنص مباشر أو عبر خاصية english_name في القوالب."""

    def __init__(self, display_text: str):
        self.english_name = display_text or "-"
        self.arabic_name = display_text or "-"

    def __str__(self) -> str:
        return self.english_name

    def __bool__(self) -> bool:
        return bool(self.english_name and self.english_name != "-")


class _LevelDisplayProxy:
    """يمثّل المستوى والفصل الدراسي في قوالب CAQA."""

    def __init__(self, level_number: str, semester_number: str, level_code: str = ""):
        self.level_number = str(level_number)
        self.semester_number = str(semester_number)
        self.level_code = level_code or f"{self.level_number}-{self.semester_number}"

    def __str__(self) -> str:
        return self.level_number


def _format_num(val):
    f_val = float(val or 0)
    return int(f_val) if f_val.is_integer() else f_val


def _resolve_header_images_b64() -> tuple[str, str]:
    """تحميل شعار الجامعة وشعار الوزارة/الدولة بصيغة Base64."""
    static_images_dir = Path(settings.BASE_DIR) / "static" / "images"
    default_logo = static_images_dir / "al_yemenia.png"
    default_callig = static_images_dir / "republic_calligraphy.jpg"

    logo_path = default_logo
    inst = InstitutionProfile.get_active()
    callig_path = None if (inst and inst.pk) else default_callig

    if inst:
        if inst.university_logo and getattr(inst.university_logo, "path", None):
            cand = Path(inst.university_logo.path)
            if cand.exists():
                logo_path = cand
        if inst.ministry_logo and getattr(inst.ministry_logo, "path", None):
            cand = Path(inst.ministry_logo.path)
            if cand.exists():
                callig_path = cand

    return _encode_file_as_data_uri(logo_path), _encode_file_as_data_uri(callig_path)


def _clean_intro_for_caqa_template(raw_intro: str | None) -> str:
    text = (raw_intro or "").strip()
    if not text:
        return ""
    marker = "Key objectives of the program include:"
    if marker in text:
        before, _after = text.split(marker, 1)
        return before.strip()
    return text


def _parse_training_assessment_rows(raw_text: str | None, is_arabic: bool) -> list[SimpleNamespace]:
    """تحويل نص تقييم مقرر التدريب الميداني (القسم 14) إلى بنود جدول منظمة."""
    text = (raw_text or "").strip()
    if not text:
        return []

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    colon_rows = []
    for ln in lines:
        if ln.endswith(":"):
            continue
        cleaned = ln.lstrip("•-*0123456789.) ").strip()
        for sep in (":", "—", "–"):
            if sep in cleaned:
                left, right = cleaned.split(sep, 1)
                if 2 <= len(left.strip()) <= 65 and right.strip():
                    colon_rows.append(
                        SimpleNamespace(
                            training_course_assessment_title=left.strip(),
                            training_course_assessment_text=right.strip(),
                        )
                    )
                    break

    if len(colon_rows) >= 2:
        return colon_rows

    grouped_rows = []
    current_title = None
    current_bullets: list[str] = []

    for ln in lines:
        if ln.endswith(":"):
            continue
        is_bullet = ln.startswith(("•", "-", "*"))
        no_bullet = ln.lstrip("•-* ").strip()
        is_short_heading = (
            not is_bullet
            and not no_bullet.endswith((".", "۔", ";"))
            and 3 <= len(no_bullet) <= 55
        )
        if is_short_heading:
            if current_title and current_bullets:
                grouped_rows.append(
                    SimpleNamespace(
                        training_course_assessment_title=current_title,
                        training_course_assessment_text="\n".join(current_bullets),
                    )
                )
            current_title = no_bullet
            current_bullets = []
        elif current_title:
            bullet_line = no_bullet if no_bullet.startswith("•") else f"• {no_bullet}"
            current_bullets.append(bullet_line)

    if current_title and current_bullets:
        grouped_rows.append(
            SimpleNamespace(
                training_course_assessment_title=current_title,
                training_course_assessment_text="\n".join(current_bullets),
            )
        )

    if grouped_rows:
        return grouped_rows

    default_title = (
        "آلية وضوابط تقييم التدريب الميداني"
        if is_arabic
        else "Field Training Assessment Criteria"
    )
    return [
        SimpleNamespace(
            training_course_assessment_title=default_title,
            training_course_assessment_text=text,
        )
    ]


def _build_caqa_10_row_structure(offerings, is_arabic: bool):
    """بناء جدول هيكل البرنامج المعتمد في نموذج CAQA T3 (القسم 16 — 10 صفوف مرقمة 1..6)."""
    univ_comp, univ_elec = [], []
    fac_comp, fac_elec = [], []
    dept_comp, dept_elec = [], []
    prog_comp, prog_elec = [], []
    training_comp = []
    project_comp = []

    for off in offerings:
        c = off.course
        if getattr(c, "elective_mode", "") == "elective_option":
            continue

        nature = (getattr(c, "course_nature", "course") or "course").strip()
        if nature == "training":
            training_comp.append(c)
            continue
        if nature == "project":
            project_comp.append(c)
            continue

        source = (
            getattr(off, "effective_course_source", None)
            or getattr(c, "course_source", "program")
            or "program"
        ).strip()
        ctype = (
            getattr(off, "effective_course_type", None)
            or getattr(c, "course_type", "")
        )
        elec = bool(
            getattr(c, "is_elective_course", False)
            or ctype == "elective"
            or getattr(c, "elective_mode", "") == "plan_slot"
        )
        if source == "university":
            (univ_elec if elec else univ_comp).append(c)
        elif source == "faculty":
            (fac_elec if elec else fac_comp).append(c)
        elif source == "department":
            (dept_elec if elec else dept_comp).append(c)
        else:
            (prog_elec if elec else prog_comp).append(c)

    def _sum_ch(courses):
        return _format_num(sum(float(x.credit_hours or 0) for x in courses))

    spec_rows = [
        (1, "متطلبات الجامعة (إجباري)", "University Requirements (Compulsory)", "Compulsory", len(univ_comp), _sum_ch(univ_comp), False),
        (1, "متطلبات الجامعة (اختياري)", "University Requirements (Elective)", "Elective", len(univ_elec), _sum_ch(univ_elec), True),
        (2, "متطلبات الكلية (إجباري)", "Faculty Requirements (Compulsory)", "Compulsory", len(fac_comp), _sum_ch(fac_comp), False),
        (2, "متطلبات الكلية (اختياري)", "Faculty Requirements (Elective)", "Elective", len(fac_elec), _sum_ch(fac_elec), True),
        (3, "متطلبات القسم (إجباري)", "Department Requirements (Compulsory)", "Compulsory", len(dept_comp), _sum_ch(dept_comp), False),
        (3, "متطلبات القسم (اختياري)", "Department Requirements (Elective)", "Elective", len(dept_elec), _sum_ch(dept_elec), True),
        (4, "متطلبات البرنامج / التخصص (إجباري)", "Program Requirements (Compulsory)", "Compulsory", len(prog_comp), _sum_ch(prog_comp), False),
        (4, "متطلبات البرنامج / التخصص (اختياري)", "Program Requirements (Elective)", "Elective", len(prog_elec), _sum_ch(prog_elec), True),
        (5, "التدريب الميداني (إن وجد) (إجباري)", "Field Training (if any) (Compulsory)", "Compulsory", len(training_comp), _sum_ch(training_comp), False),
        (6, "مقررات مشروع التخرج والبحث (إجباري)", "Research Project Courses (Compulsory)", "Compulsory", len(project_comp), _sum_ch(project_comp), False),
    ]

    total_courses = sum(r[4] for r in spec_rows)
    total_hours = _format_num(sum(float(r[5] or 0) for r in spec_rows))
    denom = float(total_hours) if float(total_hours or 0) > 0 else 1.0

    out_rows = []
    for num, ar_title, en_title, rtype, cnt, hrs, is_elec_row in spec_rows:
        if cnt == 0 and is_elec_row:
            weight_str = "----"
        elif float(hrs or 0) > 0 and float(total_hours or 0) > 0:
            weight_str = f"{(float(hrs) / denom * 100):.2f}%"
        else:
            weight_str = "0.00%"

        out_rows.append(
            SimpleNamespace(
                requirement_number=num,
                requirement_title=(ar_title if is_arabic else en_title),
                requirement_type=rtype,
                number_of_courses=cnt,
                credit_hours=hrs,
                rational_weight=weight_str,
            )
        )

    return out_rows, total_courses, total_hours


def _wrap_course_for_caqa_template(course) -> SimpleNamespace:
    p_hours = (course.practical_hours or 0) + (course.training_hours or 0)
    is_slot = bool(
        getattr(course, "is_plan_elective_slot", False)
        or getattr(course, "elective_mode", "") == "plan_slot"
    )
    is_elec = bool(
        getattr(course, "is_elective_course", False)
        or getattr(course, "course_type", "") == "elective"
        or getattr(course, "elective_mode", "") in ("plan_slot", "elective_option")
    )
    fallback_name = getattr(course, "final_course_name", None) or getattr(course, "course_name", "")
    return SimpleNamespace(
        id=course.pk,
        pk=course.pk,
        course_code=course.course_code,
        arabic_name=getattr(course, "arabic_name", None) or fallback_name,
        english_name=course.english_name or fallback_name,
        credit_hours=_format_num(course.credit_hours),
        lecture_hours=course.lecture_hours or 0,
        tutorial_hours=course.tutorial_hours or 0,
        practical_hours=p_hours,
        training_hours=course.training_hours or 0,
        pre_request=course.pre_request,
        course_request=course.course_request,
        is_plan_slot=is_slot,
        is_elective=is_elec,
    )


def _format_facility_for_caqa(fac, is_arabic: bool) -> SimpleNamespace:
    disp = fac.get_facility_type_display() or fac.facility_type or "-"
    if is_arabic:
        ftype = fac.facility_type or disp
    else:
        match = re.search(r"\(([^)]+)\)", disp)
        ftype = match.group(1).strip() if match else (fac.facility_type or disp)
    return SimpleNamespace(
        id=fac.pk,
        pk=fac.pk,
        facility_name=fac.facility_name,
        facility_type=ftype,
    )


def _format_reference_for_caqa(ref, is_arabic: bool) -> SimpleNamespace:
    en_ref_types = {
        "programs": "Programs",
        "nars": "NARS",
        "bodies": "Bodies",
    }
    rtype = (
        ref.get_reference_type_display()
        if is_arabic
        else en_ref_types.get(ref.reference_type, ref.reference_type or "")
    )
    return SimpleNamespace(
        id=ref.pk,
        pk=ref.pk,
        university_name=ref.university_name,
        faculty=ref.faculty,
        department=ref.department,
        country=ref.country,
        program_accrediting_body=ref.program_accrediting_body,
        url=ref.url,
        reference_type=rtype,
        degree_type=ref.degree_type,
    )


CAQA_STUDY_SYSTEM_EN = {
    "semester": "Semesters",
    "annual": "Annual",
    "block": "Blocks / Modules",
    "bluck": "Blocks / Modules",
}
CAQA_ATTENDANCE_SYSTEM_EN = {
    "compulsory": "Compulsory Attendance",
    "complusory": "Compulsory Attendance",
    "optional": "Optional",
}
CAQA_STUDY_SYSTEM_AR = {
    "semester": "فصلي",
    "annual": "سنوي",
    "block": "نظام الوحدات / الكتل",
    "bluck": "نظام الوحدات / الكتل",
}
CAQA_ATTENDANCE_SYSTEM_AR = {
    "compulsory": "حضور إلزامي (انتظام)",
    "complusory": "حضور إلزامي (انتظام)",
    "optional": "اختياري / منتسب",
}
