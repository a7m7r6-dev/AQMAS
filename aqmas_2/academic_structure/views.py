"""
واجهات معاينة وطباعة وتصدير وثيقة توصيف البرنامج الأكاديمي (CAQA T3 ثنائي اللغة + Word + PDF) ومخرجات APP1.
"""

import base64
from collections import defaultdict
import mimetypes
from pathlib import Path
import re
from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string

from academic_structure.models import (
    AcademicProgram,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    TeachingStrategy,
)
from academic_structure.services.pdf_generator import render_html_to_pdf
from academic_structure.services.study_plan_helpers import build_study_plan_context
from program_specs.models import (
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceProgram,
)
from program_specs.views import _build_program_spec_context
from core.context_processors import resolve_active_university
from core.models import InstitutionProfile


def _load_ssot_context() -> dict:
    """جلب سياق الهوية المؤسسية المركزية (SSOT) من InstitutionProfile بأولوية قصوى."""
    try:
        from core.context_processors import get_ssot_context

        ctx = dict(get_ssot_context())
    except Exception:
        ctx = {}

    inst = ctx.get("institution") or InstitutionProfile.get_active()
    univ = ctx.get("aqmas_university") or resolve_active_university()

    uni_ar = (
        inst.university_name_ar
        if (inst and inst.university_name_ar)
        else (univ.arabic_name if univ else "")
    )
    uni_en = (
        inst.university_name_en
        if (inst and inst.university_name_en)
        else (univ.english_name if univ else "")
    )
    qa_ar = (
        inst.qa_center_name_ar
        if (inst and inst.qa_center_name_ar)
        else "مركز التطوير وضمان الجودة"
    )
    qa_en = (
        inst.qa_center_name_en
        if (inst and inst.qa_center_name_en)
        else "Development and Quality Assurance Center"
    )
    defaults = {
        "institution": inst,
        "aqmas_university": univ,
        "aqmas_university_name": uni_ar,
        "aqmas_university_name_en": uni_en,
        "aqmas_qa_center_name": qa_ar,
        "aqmas_university_logo_url": (
            inst.university_logo.url if (inst and inst.university_logo) else ""
        ),
        "aqmas_ministry_logo_url": (
            inst.ministry_logo.url if (inst and inst.ministry_logo) else ""
        ),
        "ssot_country_ar": (
            inst.country_name_ar if (inst and inst.country_name_ar) else "الجمهورية اليمنية"
        ),
        "ssot_country_en": (
            inst.country_name_en if (inst and inst.country_name_en) else "Republic of Yemen"
        ),
        "ssot_ministry_ar": (
            inst.ministry_name_ar
            if (inst and inst.ministry_name_ar)
            else "وزارة التعليم العالي والبحث العلمي"
        ),
        "ssot_ministry_en": (
            inst.ministry_name_en
            if (inst and inst.ministry_name_en)
            else "Ministry of Higher Education & Scientific Research"
        ),
        "ssot_university_ar": uni_ar,
        "ssot_university_en": uni_en,
        "ssot_qa_center_ar": qa_ar,
        "ssot_qa_center_en": qa_en,
        "ssot_council_ar": (
            inst.accreditation_council_ar
            if (inst and inst.accreditation_council_ar)
            else "مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)"
        ),
        "ssot_council_en": (
            inst.accreditation_council_en
            if (inst and inst.accreditation_council_en)
            else "Council for Accreditation & Quality Assurance"
        ),
        "ssot_campus_address": inst.campus_address if inst else "",
        "ssot_official_phone": inst.official_phone if inst else "",
        "ssot_website_url": inst.website_url if inst else "",
        "ssot_email_domain": inst.email_domain if inst else "",
        "ssot_active_academic_year": inst.active_academic_year if inst else "",
    }
    for k, v in defaults.items():
        if not ctx.get(k):
            ctx[k] = v
    return ctx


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
    """يمثّل المستوى والفصل الدراسي في قوالب CAQA دون المساس بـ AcademicLevel.__str__ في المودل."""

    def __init__(self, level_number: str, semester_number: str, level_code: str = ""):
        self.level_number = str(level_number)
        self.semester_number = str(semester_number)
        self.level_code = level_code or f"{self.level_number}-{self.semester_number}"

    def __str__(self) -> str:
        return self.level_number


def _format_num(val):
    f_val = float(val or 0)
    return int(f_val) if f_val.is_integer() else f_val


def _encode_file_as_data_uri(file_path: Path | None) -> str:
    if not file_path or not file_path.exists() or not file_path.is_file():
        return ""
    mime_type, _ = mimetypes.guess_type(str(file_path))
    mime_type = mime_type or "image/png"
    raw = file_path.read_bytes()
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _resolve_header_images_b64() -> tuple[str, str]:
    """تحميل شعار الجامعة ومخطوطة الجمهورية بصيغة Base64 لضمان ظهورها في المتصفح وملفات PDF."""
    static_images_dir = Path(settings.BASE_DIR) / "static" / "images"
    default_logo = static_images_dir / "al_yemenia.png"
    default_callig = static_images_dir / "republic_calligraphy.jpg"

    logo_path = default_logo
    callig_path = default_callig

    inst = InstitutionProfile.get_active()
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
    """إزالة تكرار سطر Key objectives of the program include إن وُجد لأن القالب يعرض أهداف البرنامج ديناميكياً."""
    text = (raw_intro or "").strip()
    if not text:
        return ""
    marker = "Key objectives of the program include:"
    if marker in text:
        before, _after = text.split(marker, 1)
        return before.strip()
    return text


def _parse_training_assessment_rows(raw_text: str | None, is_arabic: bool) -> list[SimpleNamespace]:
    """
    تحويل نص تقييم مقرر التدريب الميداني (القسم 14) إلى بنود جدول منظمة:
    يدعم صيغة (العنوان: الوصف) وكذلك صيغة العناوين الفرعية المتبوعة بأسطر التقييم التفصيلية.
    """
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

    # دعم صيغة العناوين المستقلة المتبوعة بنقاط/جمل تفصيلية (مثل البنود الـ 7 المعتمدة في التوصيف)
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
    """
    بناء جدول هيكل البرنامج المعتمد في نموذج CAQA T3 (القسم 16 — 10 صفوف مرقمة 1..6)
    بشكل ديناميكي بالكامل من المقررات المسكّنة في الخطة النشطة للبرنامج المحدد.
    """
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

        source = (getattr(c, "course_source", "program") or "program").strip()
        elec = bool(
            getattr(c, "is_elective_course", False)
            or getattr(c, "course_type", "") == "elective"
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

    prog_elec_count = len(prog_elec)
    prog_elec_ch = _sum_ch(prog_elec)

    spec_rows = [
        (1, "متطلبات الجامعة (إجباري)", "University Requirements (Compulsory)", "Compulsory", len(univ_comp), _sum_ch(univ_comp), False),
        (1, "متطلبات الجامعة (اختياري)", "University Requirements (Elective)", "Elective", len(univ_elec), _sum_ch(univ_elec), True),
        (2, "متطلبات الكلية (إجباري)", "Faculty Requirements (Compulsory)", "Compulsory", len(fac_comp), _sum_ch(fac_comp), False),
        (2, "متطلبات الكلية (اختياري)", "Faculty Requirements (Elective)", "Elective", len(fac_elec), _sum_ch(fac_elec), True),
        (3, "متطلبات القسم (إجباري)", "Department Requirements (Compulsory)", "Compulsory", len(dept_comp), _sum_ch(dept_comp), False),
        (3, "متطلبات القسم (اختياري)", "Department Requirements (Elective)", "Elective", len(dept_elec), _sum_ch(dept_elec), True),
        (4, "متطلبات البرنامج / التخصص (إجباري)", "Program Requirements (Compulsory)", "Compulsory", len(prog_comp), _sum_ch(prog_comp), False),
        (4, "متطلبات البرنامج / التخصص (اختياري)", "Program Requirements (Elective)", "Elective", prog_elec_count, prog_elec_ch, True),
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
    return SimpleNamespace(
        id=course.pk,
        pk=course.pk,
        course_code=course.course_code,
        arabic_name=course.arabic_name or course.course_name,
        english_name=course.english_name or course.course_name,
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


def _format_facility_for_caqa(fac: FacilityRequired, is_arabic: bool) -> SimpleNamespace:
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


def _format_reference_for_caqa(ref: ReferenceProgram, is_arabic: bool) -> SimpleNamespace:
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


def get_bilingual_caqa_context(program_id=None, is_arabic=False, is_pdf=False):
    """
    تجهيز السياق الكامل لقالب توصيف البرنامج المعتمد (CAQA T3) باللغتين العربية والإنجليزية،
    مع عزل بيانات كل برنامج أكاديمي وخطته الدراسية النشطة وموائماته في app2 بشكل تام.
    """
    if program_id:
        program = get_object_or_404(
            AcademicProgram.objects.select_related(
                "academic_unit_id",
                "academic_unit_id__parent_unit_id",
                "academic_unit_id__parent_unit_id__parent_unit_id",
            ),
            pk=program_id,
        )
    else:
        program = (
            AcademicProgram.objects.select_related(
                "academic_unit_id",
                "academic_unit_id__parent_unit_id",
                "academic_unit_id__parent_unit_id__parent_unit_id",
            )
            .order_by("order", "pk")
            .first()
        )
        if not program:
            raise Http404("لا يوجد برنامج أكاديمي مسجل حالياً.")

    spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .prefetch_related("preparation_team")
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )

    department = program.academic_unit_id
    faculty = department.parent_unit_id if department else None
    university = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    univ_objs = (
        list(AcademicUnitObjective.objects.filter(academic_unit_id=university).order_by("order", "pk"))
        if university
        else []
    )
    faculty_objs = (
        list(AcademicUnitObjective.objects.filter(academic_unit_id=faculty).order_by("order", "pk"))
        if faculty
        else []
    )
    dept_objs = (
        list(AcademicUnitObjective.objects.filter(academic_unit_id=department).order_by("order", "pk"))
        if department
        else []
    )
    program_objs = list(
        ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "objective_id")
    )
    promising_jobs = list(
        PromisingJob.objects.filter(academic_program_id=program).order_by("job_order", "pk")
    )
    graduate_attrs = list(
        GraduateAttribute.objects.filter(academic_program_id=program).order_by("order", "attribute_code")
    )

    en_domain_labels = {
        "A": "Knowledge and Understanding",
        "B": "Cognitive/Intellectual Skills",
        "C": "Practical and Professional Skills",
        "D": "General and Transferable Skills",
    }
    raw_pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by(
        "pilos_type", "order", "plo_code"
    )
    pilos = [
        SimpleNamespace(
            id=p.pk,
            pk=p.pk,
            plo_code=p.plo_code,
            pilos_text=p.pilos_text,
            pilos_type=(
                p.get_pilos_type_display()
                if is_arabic
                else en_domain_labels.get(p.domain_code, p.pilos_type)
            ),
        )
        for p in raw_pilos
    ]

    teaching_strats = list(
        TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    assessment_strats = list(
        AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    policies = list(
        ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    facilities = [
        _format_facility_for_caqa(f, is_arabic)
        for f in FacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk")
    ]
    assessments = list(
        ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
    )

    # تجهيز محوّل بيانات وثيقة التوصيف (app2.ProgramSpecification)
    team_names = [str(member) for member in spec.preparation_team.all()] if spec else []
    prepared_by_text = ""
    if spec and spec.prepared_by:
        prepared_by_text = spec.prepared_by
    elif team_names:
        prepared_by_text = "\n".join(team_names)

    resp_unit_str = ""
    if spec and spec.responsible_unit:
        resp_unit_str = spec.responsible_unit
    elif faculty:
        resp_unit_str = (faculty.arabic_name if is_arabic else faculty.english_name) or ""

    study_sys_en = {
        "semester": "Semesters",
        "annual": "Annual",
        "bluck": "Blocks / Modules",
    }
    attend_sys_en = {
        "complusory": "Compulsory Attendance",
        "optional": "Optional",
    }
    degree_en = {
        "diploma": "Diploma",
        "bachelor's degree": "Bachelor's Degree",
        "higher diploma": "Higher Diploma",
        "master's": "Master's",
        "doctorate": "Doctorate",
    }

    ssot_ctx = _load_ssot_context()
    inst = ssot_ctx.get("institution")
    active_year = ssot_ctx.get("ssot_active_academic_year") or ""

    if spec:
        deg_label = (
            spec.get_degree_type_display()
            if is_arabic
            else degree_en.get(spec.degree_type, spec.degree_type or program.degree_awarded)
        )
        spec_proxy = SimpleNamespace(
            id=spec.pk,
            pk=spec.pk,
            degree_type=deg_label,
            responsible_unit=_ResponsibleUnitProxy(resp_unit_str),
            participators=spec.participators or "-",
            language_of_instruction=spec.language_of_instruction or "English and Arabic",
            beginning_of_study_year=(
                spec.beginning_of_study_year.strftime("%Y-%m-%d")
                if spec.beginning_of_study_year
                else (spec.academic_year or active_year or "-")
            ),
            attendance_system=(
                spec.get_attendance_system_display()
                if is_arabic
                else attend_sys_en.get(spec.attendance_system, spec.attendance_system or "Compulsory Attendance")
            ),
            place_implementation=spec.place_implementation or ("الحرم الجامعي" if is_arabic else "University Campus"),
            study_system=(
                spec.get_study_system_display()
                if is_arabic
                else study_sys_en.get(spec.study_system, spec.study_system or "Semesters")
            ),
            durationSemesters=spec.duration_semesters or ((program.duration_years or 4) * 2),
            admission_qualifications=spec.admission_qualifications or "-",
            prepared_by=prepared_by_text,
            last_date_approval=(
                spec.last_approval_date.strftime("%Y-%m-%d")
                if spec.last_approval_date
                else (program.approval_date.strftime("%Y-%m-%d") if program.approval_date else "")
            ),
            introduction=_clean_intro_for_caqa_template(spec.introduction or spec.specification_text),
            mission=spec.mission or program.mission or "",
        )
        reference_programs = [
            _format_reference_for_caqa(r, is_arabic)
            for r in ReferenceProgram.objects.filter(program_specification_id=spec).order_by("order", "pk")
        ]
        proj_items = list(
            ProjectAssessmentItem.objects.filter(program_specification=spec).order_by("display_order", "pk")
        )
        project_assessment = [
            SimpleNamespace(item=pi.item_title, marks_distribution=pi.marks_distribution)
            for pi in proj_items
        ]
        total_project_marks = sum(pi.marks_distribution for pi in proj_items) if proj_items else 100
        training_assessment = _parse_training_assessment_rows(spec.training_assessment, is_arabic)
    else:
        spec_proxy = SimpleNamespace(
            id=None,
            pk=None,
            degree_type=program.degree_awarded or "",
            responsible_unit=_ResponsibleUnitProxy(resp_unit_str),
            participators="-",
            language_of_instruction="English and Arabic",
            beginning_of_study_year=active_year or "-",
            attendance_system="حضور إلزامي (انتظام)" if is_arabic else "Compulsory Attendance",
            place_implementation="الحرم الجامعي" if is_arabic else "University Campus",
            study_system="فصلي" if is_arabic else "Semesters",
            durationSemesters=(program.duration_years or 4) * 2,
            admission_qualifications="-",
            prepared_by="",
            last_date_approval=(
                program.approval_date.strftime("%Y-%m-%d") if program.approval_date else ""
            ),
            introduction="",
            mission=program.mission or "",
        )
        reference_programs = []
        project_assessment = []
        total_project_marks = 100
        training_assessment = []

    # بناء هيكل البرنامج المعتمد (10 صفوف 1..6) والخطة الدراسية حصراً من الخطة النشطة لهذا البرنامج
    plan_ctx = build_study_plan_context(program, include_empty_req_rows=True)
    (
        program_structures,
        total_structure_courses,
        total_structure_hours,
    ) = _build_caqa_10_row_structure(plan_ctx["offerings"], is_arabic)

    plan_courses_by_sem = defaultdict(list)
    level_meta_by_sem = {}
    elective_groups = []
    seen_slot_ids = set()

    for off in plan_ctx["offerings"]:
        c = off.course
        if getattr(c, "elective_mode", "") == "elective_option":
            continue

        lvl_obj = off.academic_level
        lvl_num = str(lvl_obj.level_number if (lvl_obj and lvl_obj.level_number) else (c.level_number or 1))
        sem_num = str(lvl_obj.semester_number if (lvl_obj and lvl_obj.semester_number) else (c.semester_number or 1))
        key = (int(lvl_num) if lvl_num.isdigit() else 99, int(sem_num) if sem_num.isdigit() else 99, lvl_num, sem_num)
        level_code = f"{lvl_num}-{sem_num}"

        plan_courses_by_sem[key].append(_wrap_course_for_caqa_template(c))
        if key not in level_meta_by_sem:
            level_meta_by_sem[key] = _LevelDisplayProxy(lvl_num, sem_num, level_code)

        if getattr(c, "elective_mode", "") == "plan_slot" and c.pk not in seen_slot_ids:
            seen_slot_ids.add(c.pk)
            opts_qs = (
                Course.objects.filter(
                    elective_mode="elective_option",
                    parent_elective_course=c,
                )
                .select_related("pre_request", "course_request")
                .order_by("order_in_domain", "course_code", "pk")
            )
            grp_courses = [_wrap_course_for_caqa_template(opt) for opt in opts_qs]
            if grp_courses:
                grp_num = len(elective_groups) + 1
                elective_groups.append(
                    {
                        "group_number": grp_num,
                        "slot_course": c,
                        "slot_code": c.course_code,
                        "title": c.arabic_name or f"مقرر اختياري ({grp_num})",
                        "title_en": c.english_name or f"Elective Course ({grp_num})",
                        "level_semester": level_code,
                        "courses": grp_courses,
                        "count": len(grp_courses),
                    }
                )

    semesters_data = []
    for key in sorted(plan_courses_by_sem.keys()):
        courses_list = plan_courses_by_sem[key]
        semesters_data.append(
            {
                "level": level_meta_by_sem[key],
                "courses": courses_list,
                "total_credit_hours": _format_num(
                    sum(float(item.credit_hours or 0) for item in courses_list)
                ),
            }
        )

    fallback_logo_b64, fallback_callig_b64 = _resolve_header_images_b64()
    logo_b64 = ssot_ctx.get("ssot_logo_b64") or fallback_logo_b64
    calligraphy_b64 = ssot_ctx.get("ssot_calligraphy_b64") or fallback_callig_b64
    qa_center_name = ssot_ctx.get("ssot_qa_center_ar") or (
        inst.qa_center_name_ar if (inst and inst.qa_center_name_ar) else "مركز التطوير وضمان الجودة"
    )
    grading_scales = list(
        ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
            "-min_score", "order", "pk"
        )
    )
    effective_passing_grade = program.get_effective_passing_grade()

    return {
        **ssot_ctx,
        "ssot_logo_b64": logo_b64,
        "ssot_calligraphy_b64": calligraphy_b64,
        "program": program,
        "spec": spec,
        "program_specification": spec_proxy,
        "academic_year": (spec.academic_year if spec and spec.academic_year else active_year),
        "department": department,
        "faculty": faculty,
        "university": university,
        "univ_objs": univ_objs,
        "faculty_objs": faculty_objs,
        "dept_objs": dept_objs,
        "program_objs": program_objs,
        "promising_jobs": promising_jobs,
        "graduate_attrs": graduate_attrs,
        "pilos": pilos,
        "teaching_strats": teaching_strats,
        "assessment_strats": assessment_strats,
        "policies": policies,
        "grading_scales": grading_scales,
        "effective_passing_grade": effective_passing_grade,
        "facilities": facilities,
        "assessments": assessments,
        "reference_program": reference_programs,
        "reference_programs": reference_programs,
        "project_assessment": project_assessment,
        "total_project_marks": total_project_marks,
        "training_assessment": training_assessment,
        "program_structures": program_structures,
        "total_structure_courses": total_structure_courses,
        "total_structure_course": total_structure_courses,
        "total_plan_courses": total_structure_courses,
        "total_structure_hours": total_structure_hours,
        "semesters_data": semesters_data,
        "elective_groups": elective_groups,
        "logo_b64": logo_b64,
        "calligraphy_b64": calligraphy_b64,
        "signature_prepared_by": prepared_by_text,
        "qa_center_name": qa_center_name,
        "is_arabic_template": is_arabic,
        "is_pdf": is_pdf,
    }


@login_required
def program_specification_view(request, program_id=None):
    """معاينة وثيقة توصيف البرنامج الأكاديمي (القالب الإنجليزي CAQA T3)."""
    context = get_bilingual_caqa_context(program_id=program_id, is_arabic=False, is_pdf=False)
    context["auto_print"] = request.GET.get("print") == "1"
    return render(request, "academic_structure/program_specification.html", context)


@login_required
def program_specification_ar_view(request, program_id=None):
    """معاينة وثيقة توصيف البرنامج الأكاديمي (القالب العربي CAQA T3)."""
    context = get_bilingual_caqa_context(program_id=program_id, is_arabic=True, is_pdf=False)
    context["auto_print"] = request.GET.get("print") == "1"
    return render(request, "academic_structure/program_specification_ar.html", context)


@login_required
def program_print_view(request, program_id=None):
    """فتح نافذة الطباعة المباشرة للقالب الإنجليزي CAQA T3."""
    context = get_bilingual_caqa_context(program_id=program_id, is_arabic=False, is_pdf=False)
    context["auto_print"] = True
    return render(request, "academic_structure/program_specification.html", context)


@login_required
def program_print_ar_view(request, program_id=None):
    """فتح نافذة الطباعة المباشرة للقالب العربي CAQA T3."""
    context = get_bilingual_caqa_context(program_id=program_id, is_arabic=True, is_pdf=False)
    context["auto_print"] = True
    return render(request, "academic_structure/program_specification_ar.html", context)


@login_required
def generate_program_pdf_view(request, program_id=None):
    """تصدير وتحميل ملف PDF مباشر لوثيقة توصيف البرنامج (القالب الإنجليزي CAQA T3)."""
    context = get_bilingual_caqa_context(program_id=program_id, is_arabic=False, is_pdf=True)
    html_string = render_to_string(
        "academic_structure/program_specification.html", context=context, request=request
    )
    pdf_bytes = render_html_to_pdf(html_string)
    program = context["program"]
    code = program.program_code or "Program"
    disposition = "inline" if request.GET.get("inline") == "1" else "attachment"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'{disposition}; filename="Program_Specification_{code}.pdf"'
    return response


@login_required
def generate_program_ar_pdf_view(request, program_id=None):
    """تصدير وتحميل ملف PDF مباشر لوثيقة توصيف البرنامج (القالب العربي CAQA T3)."""
    context = get_bilingual_caqa_context(program_id=program_id, is_arabic=True, is_pdf=True)
    html_string = render_to_string(
        "academic_structure/program_specification_ar.html", context=context, request=request
    )
    pdf_bytes = render_html_to_pdf(html_string)
    program = context["program"]
    code = program.program_code or "Program"
    disposition = "inline" if request.GET.get("inline") == "1" else "attachment"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'{disposition}; filename="Program_Specification_AR_{code}.pdf"'
    return response


@login_required
def print_program_specification(request, spec_id=None):
    """معاينة وطباعة وثيقة توصيف البرنامج الأكاديمي الكاملة الشاملة لمصفوفات المواءمة (APP2)."""
    if spec_id:
        spec = get_object_or_404(
            ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id
        )
    else:
        spec = ProgramSpecification.objects.select_related("academic_program_id").first()
        if not spec:
            raise Http404("لا يوجد توصيف برنامج متاح للطباعة حالياً.")

    context = _build_program_spec_context(spec)
    return render(request, "program_specs/program_specification_pdf.html", context)


@login_required
def export_program_specification_docx(request, spec_id=None):
    """تصدير وتحميل وثيقة توصيف البرنامج الأكاديمي الكاملة بصيغة Word (.docx)."""
    program = None
    spec = None
    if spec_id:
        spec = get_object_or_404(
            ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id
        )
        program = spec.academic_program_id
    else:
        program = AcademicProgram.objects.first()
        if program:
            spec = (
                ProgramSpecification.objects.filter(academic_program_id=program)
                .order_by("-is_active", "-pk")
                .first()
            )

    from academic_structure.services.program_docx import generate_program_specification_docx

    docx_buffer = generate_program_specification_docx(program.id if program else None)
    prog_code = program.program_code if program and program.program_code else "Program"
    version_tag = f"_v{spec.version_number}" if spec else ""
    file_name = f"Program_Specification_{prog_code}{version_tag}.docx"

    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response


@login_required
def print_academic_program(request, program_id=None):
    """معاينة وطباعة مخرجات وبيانات البرنامج الأكاديمي (APP1)."""
    if program_id:
        program = get_object_or_404(AcademicProgram, pk=program_id)
    else:
        program = AcademicProgram.objects.first()
        if not program:
            raise Http404("لا يوجد برنامج أكاديمي مسجل حالياً.")

    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    univ_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=univ) if univ else []
    fac_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=faculty) if faculty else []
    dept_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=dept) if dept else []
    prog_objectives = ProgramObjective.objects.filter(academic_program_id=program).order_by(
        "order", "objective_id"
    )

    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by("pilos_type", "order")

    pilos_alignment_matrix = []
    prog_objs = list(prog_objectives)
    for p in pilos:
        aligned_obj_ids = set(p.objectives.values_list("id", flat=True))
        pilos_alignment_matrix.append(
            {
                "code": p.plo_code or str(p.id),
                "domain": p.domain_name,
                "text": p.pilos_text,
                "matches": [obj.id in aligned_obj_ids for obj in prog_objs],
            }
        )

    grad_attributes = GraduateAttribute.objects.filter(academic_program_id=program).order_by(
        "order", "attribute_code"
    )
    teaching_strategies = TeachingStrategy.objects.filter(academic_program_id=program).order_by("order")
    assessment_strategies = AssessmentStrategy.objects.filter(academic_program_id=program).order_by(
        "order"
    )
    policies = ProgramPolicy.objects.filter(academic_program_id=program).order_by("order")
    facilities = FacilityRequired.objects.filter(academic_program_id=program).order_by("order")
    assessments = ProgramAssessment.objects.filter(academic_program_id=program).order_by("order")

    plan_context = build_study_plan_context(program, include_empty_req_rows=True)
    ssot_ctx = _load_ssot_context()
    fallback_logo_b64, fallback_callig_b64 = _resolve_header_images_b64()
    logo_b64 = ssot_ctx.get("ssot_logo_b64") or fallback_logo_b64
    calligraphy_b64 = ssot_ctx.get("ssot_calligraphy_b64") or fallback_callig_b64

    context = {
        **ssot_ctx,
        "ssot_logo_b64": logo_b64,
        "ssot_calligraphy_b64": calligraphy_b64,
        "academic_year": ssot_ctx.get("ssot_active_academic_year") or "",
        "program": program,
        "dept": dept,
        "faculty": faculty,
        "univ": univ,
        "univ_objectives": univ_objectives,
        "fac_objectives": fac_objectives,
        "dept_objectives": dept_objectives,
        "prog_objectives": prog_objectives,
        "pilos": pilos,
        "pilos_alignment_matrix": pilos_alignment_matrix,
        "grad_attributes": grad_attributes,
        "teaching_strategies": teaching_strategies,
        "assessment_strategies": assessment_strategies,
        "policies": policies,
        "grading_scales": ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
            "-min_score", "order", "pk"
        ),
        "effective_passing_grade": program.get_effective_passing_grade(),
        "facilities": facilities,
        "assessments": assessments,
        **plan_context,
    }
    return render(request, "academic_structure/program_outcomes_pdf.html", context)
