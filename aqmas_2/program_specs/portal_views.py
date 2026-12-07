"""
البوابة التفاعلية المعزولة لإعداد ومواءمة وثائق توصيف البرامج الأكاديمية (program_specs).
تطبق مبدأ العزل الأكاديمي أثناء الإعداد والمراجعة والترحيل التلقائي عند الاعتماد النهائي:
- يقتصر الارتباط بـ academic_structure أثناء المسودة والمراجعة على هوية الغلاف والترويسة (AcademicProgram).
- لا يتم سحب أو استيراد بيانات المسودات من academic_structure.
- يتبع المعالج 6 خطوات متسلسلة: (1) الهوية ← (2) التأسيس القبلي (المجالات/طرق التدريس والتقييم/السياسات/المرافق)
  ← (3) المرجعيات وملحق 1 ← (4) المواءمة أولاً ← صياغة POs/PILOs/GAs ← (5) مواءمة المقررات أولاً ← الخطة وخريطة المنهج
  ← (6) بوابات الجودة، الإرسال للمراجع الأكاديمي، والاعتماد النهائي والترحيل التلقائي إلى academic_structure من ضابط الجودة، والتصدير.
"""

from __future__ import annotations

import datetime
from decimal import Decimal, InvalidOperation
import json
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import ProtectedError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from academic_structure.models import AcademicProgram, AcademicUnit, StudyPlan as AcadStudyPlan
from core.context_processors import get_ssot_context, resolve_active_university
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    InstitutionProfile,
    WorkflowAuditLog,
    WorkflowNotification,
)
from core.services import (
    approve_and_promote_program_specification,
    audit_program_validation_gates,
    validate_program_specification,
)
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceObjective,
    ReferenceProgram,
    ReviewerNote,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecPILOsType,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
    cleanup_reviewer_notes_for_instance,
)
from program_specs.services.alignment_helpers import (
    COVERAGE_INPUT_MAP,
    enrich_program_spec_context,
    get_consumed_reference_maps,
    get_scoped_preparation_team_qs,
    normalize_coverage_code,
)
from program_specs.services.annexes_docx import ANNEX_CATALOG_META
from program_specs.services.rich_text_docx import sanitize_rich_html
from program_specs.services.spec_cloner import clone_program_specification
from program_specs.services.workflow_permissions import (
    can_access_program,
    can_access_spec,
    can_edit_spec,
    get_accessible_programs_qs,
    get_accessible_specs_qs,
    get_accessible_unit_ids,
    get_spec_review_summary,
    get_unit_role_recipients,
    get_user_role_profile,
)


# ==============================================================================
# دوال مساعدة لتنظيف المدخلات واللصق الجماعي
# ==============================================================================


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


def _generate_unique_unit_code(prefix: str) -> str:
    n = AcademicUnit.objects.count() + 1
    while True:
        cand = f"{prefix}_{n}"[:20]
        if not AcademicUnit.objects.filter(code=cand).exists():
            return cand
        n += 1


def _resolve_actor_staff(user) -> AcademicStaff | None:
    if not user or not user.is_authenticated:
        return None
    return getattr(user, "academic_staff", None)


def _evaluate_workflow_progress(spec: ProgramSpecification, audit: dict | None = None) -> dict:
    """
    تقييم حالة اكتمال وإتاحة المراحل الست وفق سير العمل الإلزامي المتسلسل:
    لا يُفتح الانتقال إلى المرحلة (ن + 1) إلا بعد استكمال متطلبات المرحلة (ن) فعلياً.
    """
    if audit is None:
        audit = audit_program_validation_gates(spec)
    gates_by_id = {g["id"]: g for g in audit.get("gates", [])}

    # --- المرحلة 1: الهوية وبيانات البرنامج ---
    missing_1: list[str] = []
    if not (spec.mission or "").strip():
        missing_1.append("إدخال رسالة البرنامج")
    if not ((spec.introduction or "").strip() or (spec.specification_text or "").strip()):
        missing_1.append("إدخال مقدمة البرنامج")
    if not (spec.academic_year or "").strip():
        missing_1.append("تحديد العام الجامعي")
    if not (spec.duration_semesters and spec.duration_semesters > 0):
        missing_1.append("تحديد عدد الفصول الدراسية")
    proj_items = list(spec.project_assessment_items.all())
    if proj_items and sum(i.marks_distribution for i in proj_items) != 100:
        missing_1.append("اكتمال مجموع درجات مشروع التخرج إلى 100")
    done_1 = len(missing_1) == 0

    # --- المرحلة 2: البنية التأسيسية ---
    dom_cnt = spec.spec_domains.count()
    ts_cnt = spec.spec_teaching_strategies.count()
    as_cnt = spec.spec_assessment_strategies.count()
    pol_cnt = spec.spec_policies.count()
    gs_cnt = spec.spec_grading_scales.count()
    fac_cnt = spec.spec_facilities.count()
    pa_cnt = spec.spec_program_assessments.count()

    missing_2: list[str] = []
    if dom_cnt == 0:
        missing_2.append("إضافة مجال علمي واحد على الأقل")
    if ts_cnt == 0:
        missing_2.append("إضافة طريقة تدريس واحدة على الأقل")
    if as_cnt == 0:
        missing_2.append("إضافة طريقة تقييم واحدة على الأقل")
    if pol_cnt == 0:
        missing_2.append("إضافة سياسة أكاديمية واحدة على الأقل")
    if gs_cnt == 0:
        missing_2.append("إضافة بنود سلم التقديرات")
    if fac_cnt == 0:
        missing_2.append("إضافة مرفق تعليمي واحد على الأقل")
    if pa_cnt == 0:
        missing_2.append("إضافة بند في خطة تقييم البرنامج")
    done_2 = len(missing_2) == 0
    step2_tabs_done = {
        "domains": dom_cnt > 0,
        "strategies": ts_cnt > 0 and as_cnt > 0,
        "policies": pol_cnt > 0 and gs_cnt > 0,
        "facilities": fac_cnt > 0 and pa_cnt > 0,
    }

    # --- المرحلة 3: المرجعيات الأكاديمية المقارنة ---
    ref_cnt = ReferenceProgram.objects.filter(program_specification_id=spec).count()
    ro_cnt = ReferenceObjective.objects.filter(
        reference_program_id__program_specification_id=spec
    ).count()
    lo_cnt = LearningOutcomes.objects.filter(
        reference_program_id__program_specification_id=spec
    ).count()
    rc_cnt = RefCourse.objects.filter(
        reference_program_id__program_specification_id=spec
    ).count()

    missing_3: list[str] = []
    if ref_cnt == 0:
        missing_3.append("إضافة مرجعية مقارنة واحدة على الأقل")
    else:
        if ro_cnt == 0:
            missing_3.append("إضافة هدف مرجعي واحد على الأقل")
        if lo_cnt == 0:
            missing_3.append("إضافة مخرج تعلم مرجعي واحد على الأقل")
        if rc_cnt == 0:
            missing_3.append("إضافة مقرر مرجعي واحد على الأقل")
    done_3 = len(missing_3) == 0

    # --- المرحلة 4: الأهداف والمخرجات وسمات الخريج ---
    g1_ok = gates_by_id.get(1, {}).get("passed", False)
    g2_ok = gates_by_id.get(2, {}).get("passed", False)
    g3_ok = gates_by_id.get(3, {}).get("passed", False)
    strat_linked_cnt = (
        PILOStrategyAlignment.objects.filter(program_specification=spec)
        .filter(
            models.Q(spec_teaching_strategies__isnull=False)
            | models.Q(spec_assessment_strategies__isnull=False)
        )
        .distinct()
        .count()
    )
    ga_cnt = GraduateSpecification.objects.filter(program_specification_id=spec).count()

    missing_4: list[str] = []
    if not g1_ok:
        missing_4.append("صياغة هدف واحد للبرنامج على الأقل")
    if not g2_ok:
        missing_4.append("تغطية مجالات مخرجات التعلم الأربعة (A, B, C, D)")
    if not g3_ok:
        missing_4.append("ربط جميع أهداف البرنامج بمخرجات التعلم في المصفوفة")
    if strat_linked_cnt == 0:
        missing_4.append("ربط مخرجات التعلم بطرق التدريس والتقييم")
    if ga_cnt == 0:
        missing_4.append("إضافة سمة خريج واحدة على الأقل")
    done_4 = len(missing_4) == 0
    step4_tabs_done = {
        "pos": g1_ok,
        "pilos": g2_ok,
        "matrix": g3_ok,
        "strategies": strat_linked_cnt > 0,
        "gas": ga_cnt > 0,
    }

    # --- المرحلة 5: المقررات والخطة الدراسية وخريطة المنهج ---
    g4_ok = gates_by_id.get(4, {}).get("passed", False)
    g5_ok = gates_by_id.get(5, {}).get("passed", False)
    missing_5: list[str] = []
    if not g5_ok:
        g5_errs = gates_by_id.get(5, {}).get("errors", [])
        missing_5.append(g5_errs[0] if g5_errs else "استكمال مقررات الخطة الدراسية والساعات المعتمدة")
    if not g4_ok:
        missing_5.append("تغطية جميع مخرجات التعلم في خريطة المنهج حتى مستوى الإتقان (M/A)")
    done_5 = len(missing_5) == 0
    step5_tabs_done = {
        "courses": spec.derived_courses.exists(),
        "plan": g5_ok,
        "cmap": g4_ok,
    }

    # --- المرحلة 6: المراجعة والاعتماد والتصدير ---
    all_gates_ok = bool(audit["summary"]["is_all_passed"])
    done_6 = bool(all_gates_ok and spec.status == ApprovalStatus.APPROVED)
    missing_6 = [] if done_6 else ["إرسال التوصيف للمراجع الأكاديمي واعتماده وترحيله من ضابط الجودة"]

    raw_steps = [
        (1, "الهوية والبيانات", done_1, missing_1),
        (2, "البنية التأسيسية", done_2, missing_2),
        (3, "المرجعيات المقارنة", done_3, missing_3),
        (4, "الأهداف والمخرجات", done_4, missing_4),
        (5, "المقررات والخطة", done_5, missing_5),
        (6, "الاعتماد والتصدير", done_6, missing_6),
    ]

    steps_map: dict[int, dict] = {}
    all_prev_done = True
    first_incomplete_num = None
    first_incomplete_title = ""
    first_incomplete_missing: list[str] = []
    max_unlocked = 1

    for num, title, is_done, missing in raw_steps:
        unlocked = True if num == 1 else all_prev_done
        if unlocked:
            max_unlocked = num
        lock_reason = ""
        if not unlocked and first_incomplete_num is not None:
            details_txt = "، ".join(first_incomplete_missing[:3])
            lock_reason = (
                f"لا يمكن الانتقال إلى المرحلة {num} قبل إكمال المرحلة {first_incomplete_num} "
                f"({first_incomplete_title}): {details_txt}."
            )

        steps_map[num] = {
            "num": num,
            "title": title,
            "done": is_done,
            "unlocked": unlocked,
            "missing": missing,
            "lock_reason": lock_reason,
            "url": reverse("program_specs:wizard_step", args=[spec.pk, num]),
        }

        if not is_done and first_incomplete_num is None:
            first_incomplete_num = num
            first_incomplete_title = title
            first_incomplete_missing = missing
        all_prev_done = all_prev_done and is_done

    completed_count = sum(1 for s in steps_map.values() if s["done"])
    return {
        "steps": steps_map,
        "ordered": [steps_map[i] for i in range(1, 7)],
        "max_unlocked_step": max_unlocked,
        "completed_count": completed_count,
        "progress_percent": int((completed_count / 6) * 100),
        "step2_tabs_done": step2_tabs_done,
        "step4_tabs_done": step4_tabs_done,
        "step5_tabs_done": step5_tabs_done,
    }


def _build_wizard_steps_meta(
    spec: ProgramSpecification,
    audit: dict,
    current_step: int,
    workflow: dict | None = None,
) -> list[dict]:
    if workflow is None:
        workflow = _evaluate_workflow_progress(spec, audit)
    meta_list = []
    for st in workflow["ordered"]:
        item = dict(st)
        item["active"] = st["num"] == current_step
        meta_list.append(item)
    return meta_list


# ==============================================================================
# 1. بوابة وثائق توصيف البرامج وإنشاء إصدار جديد (فارغ أو مستنسخ داخل program_specs)
# ==============================================================================


@login_required
def dashboard_view(request):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        return redirect(role_prof["home_url"])

    programs = list(
        get_accessible_programs_qs(request.user)
        .select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
        )
        .order_by("order", "program_code", "pk")
    )

    specs_by_prog: dict[int, list[ProgramSpecification]] = {}
    for sp in (
        get_accessible_specs_qs(request.user)
        .select_related("academic_program_id")
        .order_by("-is_active", "-version_number", "-pk")
    ):
        specs_by_prog.setdefault(sp.academic_program_id_id, []).append(sp)

    program_cards = []
    total_specs = 0
    approved_specs = 0

    for prog in programs:
        prog_specs = specs_by_prog.get(prog.pk, [])
        total_specs += len(prog_specs)
        primary_spec = prog_specs[0] if prog_specs else None
        latest_spec = (
            max(prog_specs, key=lambda s: (s.version_number, s.pk))
            if prog_specs
            else None
        )
        approved_spec = next(
            (s for s in prog_specs if s.status == ApprovalStatus.APPROVED),
            None,
        )
        next_version_number = (latest_spec.version_number + 1) if latest_spec else 1
        audit = audit_program_validation_gates(primary_spec) if primary_spec else None
        wf = _evaluate_workflow_progress(primary_spec, audit) if primary_spec else None
        rev_summary = get_spec_review_summary(primary_spec) if primary_spec else None
        spec_credits = primary_spec.compute_total_credit_hours() if primary_spec else None
        spec_courses_cnt = primary_spec.derived_courses.count() if primary_spec else 0
        if primary_spec and primary_spec.status == ApprovalStatus.APPROVED:
            approved_specs += 1

        dept = prog.academic_unit_id
        faculty = dept.parent_unit_id if dept else None
        program_cards.append(
            {
                "program": prog,
                "department": dept,
                "faculty": faculty,
                "primary_spec": primary_spec,
                "latest_spec": latest_spec,
                "approved_spec": approved_spec,
                "next_version_number": next_version_number,
                "spec_credits": spec_credits,
                "spec_courses_count": spec_courses_cnt,
                "all_specs": prog_specs,
                "audit": audit,
                "workflow": wf,
                "review_summary": rev_summary,
                "resume_step": wf["max_unlocked_step"] if wf else 1,
                "export_unlocked": wf["steps"][6]["unlocked"] if wf else False,
            }
        )

    unit_ids = get_accessible_unit_ids(request.user)
    dept_qs = AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT)
    fac_qs = AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY)
    if unit_ids is not None:
        dept_qs = dept_qs.filter(pk__in=unit_ids)
        fac_qs = fac_qs.filter(pk__in=unit_ids)
    departments = list(dept_qs.select_related("parent_unit_id").order_by("order", "arabic_name", "pk"))
    faculties = list(fac_qs.order_by("order", "arabic_name", "pk"))
    inst = InstitutionProfile.get_active()
    default_year = inst.active_academic_year if (inst and inst.active_academic_year) else ""

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "program_specs",
            "program_cards": program_cards,
            "departments": departments,
            "faculties": faculties,
            "degree_choices": ProgramSpecification.DegreeTypes.choices,
            "default_academic_year": default_year,
            "stats": {
                "programs_count": len(programs),
                "specs_count": total_specs,
                "approved_count": approved_specs,
            },
        }
    )
    return render(request, "program_specs/portal/dashboard.html", context)


@login_required
@require_POST
def create_program_and_spec_view(request):
    """
    إنشاء سجل غلاف لبرنامج أكاديمي جديد + فتح أول إصدار وثيقة توصيف (v1 — فارغة 100%)
    مباشرة من داخل بوابة program_specs دون الحاجة لزيارة academic_structure.
    """
    role_prof = get_user_role_profile(request.user)
    if not role_prof["is_manager"]:
        messages.error(
            request,
            "إنشاء الوحدات والبرامج الأكاديمية الجديدة من صلاحية مدير النظام فقط عبر بوابة إدارة النظام والهيكل.",
        )
        return redirect(role_prof["home_url"])

    program_name = (request.POST.get("program_name") or "").strip()
    program_code = re.sub(r"\s+", "_", (request.POST.get("program_code") or "").strip().upper())[:20]
    degree_type = (request.POST.get("degree_type") or ProgramSpecification.DegreeTypes.BACHELORS_DEGREE).strip()
    if degree_type not in dict(ProgramSpecification.DegreeTypes.choices):
        degree_type = ProgramSpecification.DegreeTypes.BACHELORS_DEGREE
    degree_label = dict(ProgramSpecification.DegreeTypes.choices).get(degree_type, "بكالوريوس")
    target_ch = _parse_decimal_or_none(request.POST.get("target_credit_hours"))
    dur_sem_raw = (request.POST.get("duration_semesters") or "").strip()
    duration_semesters = (
        max(1, min(20, int(dur_sem_raw))) if dur_sem_raw.isdigit() and int(dur_sem_raw) > 0 else None
    )
    duration_years = max(1, (duration_semesters + 1) // 2) if duration_semesters else 4
    academic_year = (request.POST.get("academic_year") or "").strip()

    if not program_name or not program_code:
        messages.error(request, "يرجى إدخال اسم البرنامج الأكاديمي ورمز البرنامج.")
        return redirect("program_specs:dashboard")

    inst = InstitutionProfile.get_active()
    if not academic_year and inst and inst.active_academic_year:
        academic_year = inst.active_academic_year

    dept_id = (request.POST.get("department_id") or "").strip()
    new_dept_name = (request.POST.get("new_department_name") or "").strip()
    faculty_id = (request.POST.get("faculty_id") or "").strip()
    new_faculty_name = (request.POST.get("new_faculty_name") or "").strip()

    with transaction.atomic():
        dept = None
        if new_dept_name:
            faculty = None
            if new_faculty_name:
                root_univ = resolve_active_university()
                if root_univ is None:
                    root_univ = AcademicUnit.objects.create(
                        code="UNIV_MAIN",
                        arabic_name=(inst.university_name_ar if inst and inst.university_name_ar else "الجامعة"),
                        english_name=(inst.university_name_en if inst and inst.university_name_en else "University"),
                        unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
                        unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
                    )
                fac_code = _generate_unique_unit_code("FAC")
                faculty = AcademicUnit.objects.create(
                    code=fac_code,
                    arabic_name=new_faculty_name[:150],
                    english_name=new_faculty_name[:150],
                    unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
                    unit_type_2=AcademicUnit.UnitType2.FACULTY,
                    parent_unit_id=root_univ,
                )
            elif faculty_id.isdigit():
                faculty = AcademicUnit.objects.filter(pk=int(faculty_id)).first()
            if faculty is None:
                faculty = (
                    AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY).first()
                    or resolve_active_university()
                )
            dept_code = _generate_unique_unit_code("DEPT")
            dept = AcademicUnit.objects.create(
                code=dept_code,
                arabic_name=new_dept_name[:150],
                english_name=new_dept_name[:150],
                unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
                unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
                parent_unit_id=faculty,
            )
        elif dept_id.isdigit():
            dept = AcademicUnit.objects.filter(pk=int(dept_id)).first()

        if dept is None:
            dept = (
                AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT).first()
                or AcademicUnit.objects.first()
            )
        if dept is None:
            messages.error(request, "يرجى اختيار القسم الأكاديمي أو كتابة اسم قسم جديد.")
            return redirect("program_specs:dashboard")

        if AcademicProgram.objects.filter(
            academic_unit_id=dept, program_code__iexact=program_code
        ).exists():
            messages.error(
                request,
                f"يوجد برنامج مسجّل مسبقاً بالرمز ({program_code}) في هذا القسم. اختر رمزاً آخر أو افتحه من القائمة.",
            )
            return redirect("program_specs:dashboard")

        program = AcademicProgram.objects.create(
            academic_unit_id=dept,
            program_code=program_code,
            program_name=program_name[:150],
            degree_awarded=degree_label,
            duration_years=duration_years,
            created_by=request.user,
            updated_by=request.user,
        )
        new_spec = ProgramSpecification.objects.create(
            academic_program_id=program,
            version_number=1,
            academic_year=academic_year,
            status=ApprovalStatus.DRAFT,
            is_active=True,
            degree_type=degree_type,
            program_type="",
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
            responsible_unit="",
            duration_semesters=duration_semesters,
            study_duration="",
            target_credit_hours=target_ch,
            language_of_instruction="",
            place_implementation="",
            created_by=request.user,
            updated_by=request.user,
        )

    messages.success(
        request,
        f"تم تسجيل البرنامج ({program.program_name}) وفتح مسودة التوصيف (الإصدار 1).",
    )
    return redirect("program_specs:wizard_step", spec_id=new_spec.pk, step=1)


@login_required
@require_POST
def delete_draft_spec_view(request, spec_id: int):
    """حذف مسودة وثيقة توصيف معزولة داخل program_specs فقط (يُمنع حذف الإصدارات المرسلة أو المعتمدة)."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        messages.warning(request, "حذف المسودات متاح لموصّف البرنامج فقط.")
        return redirect(role_prof["home_url"])

    spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بالوصول إلى وثيقة برنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:dashboard")
    if spec.status != ApprovalStatus.DRAFT:
        messages.warning(
            request,
            "لا يمكن حذف إلا المسودات الجديدة غير المرسلة للمراجعة؛ الوثائق المُرجَعة أو المرسلة أو المعتمدة محمية للحفاظ على سجل المراجعة.",
        )
        return redirect("program_specs:dashboard")
    if AcadStudyPlan.objects.filter(program_specification=spec).exists():
        messages.error(
            request,
            "لا يمكن حذف هذه الوثيقة لارتباطها بخطة دراسية رسمية معتمدة؛ يمكنك إنشاء إصدار جديد بدلاً من ذلك.",
        )
        return redirect("program_specs:dashboard")

    prog_name = spec.academic_program_id.program_name if spec.academic_program_id else ""
    ver = spec.version_number

    try:
        with transaction.atomic():
            MappingPILOsWithCourse.objects.filter(
                models.Q(courses_linking_id__program_specification_id=spec)
                | models.Q(learning_outcomes_linking_id__program_specification_id=spec)
            ).delete()
            CoursesLinking.objects.filter(program_specification_id=spec).update(
                parent_elective_course=None, pre_request=None, course_request=None
            )
            CoursesLinking.objects.filter(program_specification_id=spec).delete()
            GraduateSpecification.objects.filter(program_specification_id=spec).delete()
            PILOStrategyAlignment.objects.filter(program_specification=spec).delete()
            ObjectivesLinkingMapping.objects.filter(program_specification_id=spec).delete()
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).delete()
            RefCourse.objects.filter(reference_program_id__program_specification_id=spec).delete()
            LearningOutcomes.objects.filter(reference_program_id__program_specification_id=spec).delete()
            ReferenceObjective.objects.filter(reference_program_id__program_specification_id=spec).delete()
            ReferenceProgram.objects.filter(program_specification_id=spec).delete()
            SpecDomain.objects.filter(program_specification=spec).delete()
            ProjectAssessmentItem.objects.filter(program_specification=spec).delete()
            SpecTeachingStrategy.objects.filter(program_specification=spec).delete()
            SpecAssessmentStrategy.objects.filter(program_specification=spec).delete()
            SpecProgramPolicy.objects.filter(program_specification=spec).delete()
            SpecGradingScale.objects.filter(program_specification=spec).delete()
            SpecFacilityRequired.objects.filter(program_specification=spec).delete()
            SpecProgramAssessment.objects.filter(program_specification=spec).delete()
            spec.delete()
    except ProtectedError:
        messages.error(
            request,
            "تعذّر حذف الوثيقة لارتباطها بسجلات أكاديمية محمية؛ يمكنك إنشاء إصدار جديد بدلاً من ذلك.",
        )
        return redirect("program_specs:dashboard")

    messages.success(request, f"تم حذف مسودة وثيقة التوصيف ({prog_name} — الإصدار v{ver}) بنجاح.")
    return redirect("program_specs:dashboard")


@login_required
@require_POST
def create_spec_version_view(request, program_id: int):
    """
    إنشاء وثيقة توصيف جديدة داخل program_specs فقط:
    - خيار clone: يستنسخ الإصدار السابق من داخل program_specs فقط.
    - خيار blank (أو عند إنشاء v1 لأول مرة): يبدأ إصداراً فارغاً 100% دون استيراد أي بيانات من academic_structure.
    """
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        messages.warning(request, "إنشاء إصدارات التوصيف متاح لموصّف البرنامج فقط.")
        return redirect(role_prof["home_url"])

    program = get_object_or_404(
        AcademicProgram.objects.select_related("academic_unit_id"), pk=program_id
    )
    if not can_access_program(request.user, program):
        messages.error(request, "غير مصرح لك بإنشاء إصدار لبرنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:dashboard")
    latest_spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-version_number", "-pk")
        .first()
    )
    has_active = ProgramSpecification.objects.filter(
        academic_program_id=program, is_active=True
    ).exists()
    inst = InstitutionProfile.get_active()
    default_year = inst.active_academic_year if (inst and inst.active_academic_year) else ""
    next_version = (latest_spec.version_number + 1) if latest_spec else 1
    clone_mode = (request.POST.get("clone_mode") or "blank").strip().lower()

    with transaction.atomic():
        if clone_mode == "clone" and latest_spec is not None:
            new_spec = clone_program_specification(
                latest_spec,
                next_version,
                academic_year=latest_spec.academic_year or default_year,
                is_active=not has_active,
                user=request.user,
            )
            msg = (
                f"تم إنشاء الإصدار (v{new_spec.version_number}) لبرنامج ({program.program_name}) "
                f"باستنساخ الإصدار السابق (v{latest_spec.version_number})."
            )
        else:
            new_spec = ProgramSpecification.objects.create(
                academic_program_id=program,
                version_number=next_version,
                academic_year=default_year,
                status=ApprovalStatus.DRAFT,
                is_active=not has_active,
                degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                program_type="",
                study_system=ProgramSpecification.StudySystems.SEMESTER,
                attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
                responsible_unit="",
                duration_semesters=None,
                study_duration="",
                language_of_instruction="",
                place_implementation="",
                created_by=request.user,
                updated_by=request.user,
            )
            msg = (
                f"تم إنشاء مسودة توصيف جديدة لبرنامج ({program.program_name} — الإصدار v{new_spec.version_number})."
            )

    messages.success(request, msg)
    return redirect("program_specs:wizard_step", spec_id=new_spec.pk, step=1)


# ==============================================================================
# 2. معالجات الخطوات الـ 6 داخل المعالج التفاعلي
# ==============================================================================


def _handle_step1_post(request, spec: ProgramSpecification, program: AcademicProgram):
    action = (request.POST.get("action") or "save_identity").strip()

    if action == "quick_add_staff":
        full_name = (request.POST.get("staff_full_name") or "").strip()
        if not full_name:
            messages.warning(request, "يرجى كتابة الاسم الكامل لعضو لجنة التوصيف.")
            return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 1])}#committee-section")

        member = AcademicStaff.objects.create(
            full_name=full_name,
            academic_rank=(request.POST.get("staff_academic_rank") or "").strip() or None,
            qualification=(request.POST.get("staff_qualification") or "").strip() or None,
            specialization=(request.POST.get("staff_specialization") or "").strip() or None,
            phone=(request.POST.get("staff_phone") or "").strip() or None,
            academic_unit=program.academic_unit_id if program else None,
            created_by=request.user,
            updated_by=request.user,
        )
        spec.preparation_team.add(member)
        messages.success(
            request, f"تمت إضافة عضو اللجنة ({member.full_name}) بنجاح."
        )
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 1])}#committee-section")

    with transaction.atomic():
        spec.academic_year = (request.POST.get("academic_year") or "").strip()
        if request.POST.get("degree_type"):
            spec.degree_type = request.POST.get("degree_type")
        spec.program_type = (request.POST.get("program_type") or "").strip()
        if request.POST.get("study_system"):
            spec.study_system = request.POST.get("study_system")
        if request.POST.get("attendance_system"):
            spec.attendance_system = request.POST.get("attendance_system")

        dur_sem = (request.POST.get("duration_semesters") or "").strip()
        if dur_sem.isdigit() and int(dur_sem) > 0:
            spec.duration_semesters = min(int(dur_sem), 20)
        elif "duration_semesters" in request.POST and not dur_sem:
            spec.duration_semesters = None

        spec.study_duration = (request.POST.get("study_duration") or "").strip()
        if "target_credit_hours" in request.POST:
            spec.target_credit_hours = _parse_decimal_or_none(request.POST.get("target_credit_hours"))
        if "passing_grade" in request.POST:
            spec.passing_grade = _parse_decimal_or_none(request.POST.get("passing_grade"))

        spec.language_of_instruction = (request.POST.get("language_of_instruction") or "").strip()
        spec.beginning_of_study_year = _parse_date_or_none(request.POST.get("beginning_of_study_year"))
        spec.responsible_unit = (request.POST.get("responsible_unit") or "").strip()
        spec.place_implementation = (request.POST.get("place_implementation") or "").strip()
        spec.participators = (request.POST.get("participators") or "").strip()

        spec.introduction = (request.POST.get("introduction") or "").strip()
        spec.mission = (request.POST.get("mission") or "").strip()
        if "specification_text" in request.POST:
            spec.specification_text = (request.POST.get("specification_text") or "").strip()
        spec.admission_qualifications = (request.POST.get("admission_qualifications") or "").strip()
        spec.graduation_requirements = (request.POST.get("graduation_requirements") or "").strip()
        spec.promising_jobs = (request.POST.get("promising_jobs") or "").strip()
        spec.training_assessment = (request.POST.get("training_assessment") or "").strip()
        spec.prepared_by = (request.POST.get("prepared_by") or "").strip()
        spec.updated_by = request.user
        spec.save()

        team_ids = [
            int(v) for v in request.POST.getlist("preparation_team") if str(v).isdigit()
        ]
        allowed_team_qs = get_scoped_preparation_team_qs(spec)
        spec.preparation_team.set(allowed_team_qs.filter(pk__in=team_ids))

        titles = request.POST.getlist("proj_item_title")
        marks = request.POST.getlist("proj_item_marks")
        submitted_proj_rows: list[tuple[str, int]] = []
        for raw_t, raw_m in zip(titles, marks):
            t_clean = (raw_t or "").strip()[:255]
            m_str = (raw_m or "").strip()
            if not t_clean:
                continue
            try:
                m_val = max(0, min(100, int(float(m_str or 0))))
            except ValueError:
                m_val = 0
            submitted_proj_rows.append((t_clean, m_val))

        existing_proj_items = list(
            ProjectAssessmentItem.objects.filter(program_specification=spec).order_by(
                "display_order", "pk"
            )
        )
        # تحديث بنود تقييم مشروع التخرج في مكانها (In-Place Upsert) للحفاظ على ملاحظات المراجع المرتبطة بها
        unused_by_title: dict[str, list[ProjectAssessmentItem]] = {}
        for item in existing_proj_items:
            unused_by_title.setdefault(item.item_title.strip(), []).append(item)

        matched_items: list[ProjectAssessmentItem | None] = [None] * len(submitted_proj_rows)
        used_pks: set[int] = set()
        for idx, (t_clean, _m_val) in enumerate(submitted_proj_rows):
            bucket = unused_by_title.get(t_clean)
            if bucket:
                chosen = bucket.pop(0)
                matched_items[idx] = chosen
                used_pks.add(chosen.pk)

        leftover_existing = [it for it in existing_proj_items if it.pk not in used_pks]
        for idx, (t_clean, m_val) in enumerate(submitted_proj_rows):
            target_item = matched_items[idx]
            if target_item is None and leftover_existing:
                target_item = leftover_existing.pop(0)
                used_pks.add(target_item.pk)
            if target_item is not None:
                target_item.item_title = t_clean
                target_item.marks_distribution = m_val
                target_item.display_order = idx + 1
                target_item.updated_by = request.user
                target_item.save(
                    update_fields=[
                        "item_title",
                        "marks_distribution",
                        "display_order",
                        "updated_by",
                        "updated",
                    ]
                )
            else:
                ProjectAssessmentItem.objects.create(
                    program_specification=spec,
                    item_title=t_clean,
                    marks_distribution=m_val,
                    display_order=idx + 1,
                    created_by=request.user,
                    updated_by=request.user,
                )

        for stale_item in leftover_existing:
            cleanup_reviewer_notes_for_instance(stale_item, spec=spec)
            stale_item.delete()

    wf = _evaluate_workflow_progress(spec)
    if request.POST.get("go_next") == "1":
        if wf["steps"][2]["unlocked"]:
            messages.success(request, "تم حفظ بيانات الهوية بنجاح والانتقال إلى المرحلة الثانية.")
            return redirect("program_specs:wizard_step", spec_id=spec.pk, step=2)
        missing_txt = "، ".join(wf["steps"][1]["missing"])
        messages.warning(
            request,
            f"تم حفظ البيانات، ولكن لا يمكن الانتقال للمرحلة الثانية قبل استكمال: {missing_txt}.",
        )
        return redirect("program_specs:wizard_step", spec_id=spec.pk, step=1)

    messages.success(request, "تم حفظ بيانات الهوية بنجاح.")
    return redirect("program_specs:wizard_step", spec_id=spec.pk, step=1)


def _handle_step2_setup_post(request, spec: ProgramSpecification):
    """الخطوة 2: التأسيس القبلي للمجالات العلمية، طرق التدريس والتقييم، السياسات، سلم التقديرات، المرافق، وخطة التقييم."""
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "domains").strip()
    if subtab not in ("domains", "strategies", "policies", "facilities"):
        subtab = "domains"
    base_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 2])}?tab={subtab}"

    # --- 2.1 المجالات العلمية (0–9، حد أقصى 10 مجالات) ---
    if action == "save_spec_domain":
        dom_id = (request.POST.get("domain_id") or "").strip()
        theme_code = (request.POST.get("theme_code") or "").strip()
        domain_name = (request.POST.get("domain_name") or "").strip()
        raw_order = (request.POST.get("order") or "").strip()

        if not domain_name:
            messages.warning(request, "يرجى كتابة اسم المجال العلمي.")
            return redirect(base_url)

        old_theme_code = None
        if dom_id.isdigit():
            dom = get_object_or_404(SpecDomain, pk=int(dom_id), program_specification=spec)
            old_theme_code = dom.theme_code
            if theme_code in {str(i) for i in range(10)}:
                dom.theme_code = theme_code
            dom.domain_name = domain_name[:150]
            if raw_order:
                dom.order = _parse_int(raw_order, default=dom.order or 1, min_v=1, max_v=10)
            dom.updated_by = request.user
        else:
            used_codes = set(
                SpecDomain.objects.filter(program_specification=spec).values_list("theme_code", flat=True)
            )
            if not theme_code or theme_code not in {str(i) for i in range(10)}:
                free_codes = [str(i) for i in range(10) if str(i) not in used_codes]
                theme_code = free_codes[0] if free_codes else "0"
            default_ord = min(max(len(used_codes) + 1, 1), 10)
            dom = SpecDomain(
                program_specification=spec,
                theme_code=theme_code,
                domain_name=domain_name[:150],
                order=_parse_int(raw_order, default=default_ord, min_v=1, max_v=10) if raw_order else default_ord,
                created_by=request.user,
                updated_by=request.user,
            )
        try:
            with transaction.atomic():
                dom.full_clean()
                dom.save()
                if old_theme_code is not None and dom.theme_code != old_theme_code:
                    for cl in CoursesLinking.objects.filter(
                        program_specification_id=spec, domain_id=dom
                    ).select_related("domain_id"):
                        new_code = cl.build_course_code()
                        if new_code != cl.course_code:
                            cl.course_code = new_code
                            cl.updated_by = request.user
                            cl.save(update_fields=["course_code", "updated_by", "updated"])
            messages.success(request, f"تم حفظ المجال العلمي ({dom}) بنجاح.")
        except ValidationError as exc:
            err_msg = "؛ ".join(exc.messages)
            messages.error(request, err_msg)
        return redirect(base_url)

    if action == "delete_spec_domain":
        dom_id_raw = (request.POST.get("domain_id") or "").strip()
        if not dom_id_raw.isdigit():
            messages.error(request, "معرّف المجال العلمي غير صالح.")
            return redirect(base_url)
        dom = get_object_or_404(
            SpecDomain, pk=int(dom_id_raw), program_specification=spec
        )
        lbl = str(dom)
        affected_courses = list(
            CoursesLinking.objects.filter(program_specification_id=spec, domain_id=dom)
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(dom, spec=spec)
            dom.delete()
            for cl in affected_courses:
                cl.domain_id = None
                new_code = cl.build_course_code()
                if new_code != cl.course_code:
                    cl.course_code = new_code
                    cl.updated_by = request.user
                    cl.save(update_fields=["course_code", "updated_by", "updated"])
        messages.info(request, f"تم حذف المجال العلمي ({lbl}).")
        return redirect(base_url)

    # --- 2.2 طرق التدريس وطرق التقييم ---
    if action == "add_spec_strategy":
        kind = (request.POST.get("strategy_kind") or "teaching").strip()
        name = (request.POST.get("strategy_name") or "").strip()
        desc = (request.POST.get("strategy_description") or "").strip() or None
        bulk = (request.POST.get("bulk_strategies") or "").strip()

        added = 0
        lines = _clean_pasted_lines(bulk) if bulk else ([name] if name else [])
        if not lines:
            messages.warning(request, "يرجى كتابة اسم الاستراتيجية أو لصق قائمة بها.")
            return redirect(base_url)

        for ln in lines:
            title_part, desc_part = (ln.split(":", 1) + [desc])[:2] if ":" in ln else (ln, desc)
            title_clean = title_part.strip()[:150]
            desc_clean = (desc_part or "").strip() or None
            if not title_clean:
                continue
            if kind == "assessment":
                SpecAssessmentStrategy.objects.create(
                    program_specification=spec,
                    strategy_name=title_clean,
                    description=desc_clean,
                    created_by=request.user,
                    updated_by=request.user,
                )
            else:
                SpecTeachingStrategy.objects.create(
                    program_specification=spec,
                    strategy_name=title_clean,
                    description=desc_clean,
                    created_by=request.user,
                    updated_by=request.user,
                )
            added += 1

        lbl_kind = "التقييم" if kind == "assessment" else "التدريس"
        messages.success(request, f"تمت إضافة ({added}) من طرق {lbl_kind} بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_strategy":
        kind = (request.POST.get("strategy_kind") or "teaching").strip()
        model_cls = SpecAssessmentStrategy if kind == "assessment" else SpecTeachingStrategy
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(model_cls, pk=int(item_id_raw), program_specification=spec)
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(obj, spec=spec)
            obj.delete()
        messages.info(request, "تم حذف الطريقة بنجاح.")
        return redirect(base_url)

    # --- 2.3 السياسات وسلم التقديرات ---
    if action == "add_spec_policy":
        title = (request.POST.get("policy_title") or "").strip()
        text = (request.POST.get("policy_text") or "").strip()
        if not title or not text:
            messages.warning(request, "يرجى إدخال عنوان السياسة ونصها.")
            return redirect(base_url)
        SpecProgramPolicy.objects.create(
            program_specification=spec,
            policy_title=title[:150],
            policy_text=text,
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, f"تمت إضافة السياسة ({title}) بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_policy":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecProgramPolicy, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(obj, spec=spec)
            obj.delete()
        messages.info(request, "تم حذف السياسة.")
        return redirect(base_url)

    if action == "add_spec_grading":
        grade_ar = (request.POST.get("grade_ar") or "").strip()
        grade_en = (request.POST.get("grade_en") or "").strip()
        min_s = _parse_decimal_or_none(request.POST.get("min_score"))
        max_s = _parse_decimal_or_none(request.POST.get("max_score"))
        is_passing = request.POST.get("is_passing") == "1"
        if not grade_ar or min_s is None or max_s is None:
            messages.warning(request, "يرجى إدخال التقدير والنطاق الرقمي.")
            return redirect(base_url)
        gs = SpecGradingScale(
            program_specification=spec,
            grade_ar=grade_ar[:80],
            grade_en=grade_en[:80],
            min_score=min_s,
            max_score=max_s,
            is_passing=is_passing,
            created_by=request.user,
            updated_by=request.user,
        )
        try:
            gs.full_clean()
            gs.save()
            messages.success(request, f"تمت إضافة بند التقدير ({gs}) بنجاح.")
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
        return redirect(base_url)

    if action == "delete_spec_grading":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecGradingScale, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(obj, spec=spec)
            obj.delete()
        messages.info(request, "تم حذف بند التقدير.")
        return redirect(base_url)

    # --- 2.4 المرافق والتجهيزات وخطة تقييم البرنامج ---
    if action == "add_spec_facility":
        fname = (request.POST.get("facility_name") or "").strip()
        ftype = (request.POST.get("facility_type") or "").strip()
        if not fname:
            messages.warning(request, "يرجى إدخال اسم ومواصفات المرفق.")
            return redirect(base_url)
        SpecFacilityRequired.objects.create(
            program_specification=spec,
            facility_name=fname[:150],
            facility_type=ftype[:100],
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, f"تمت إضافة المرفق ({fname}) بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_facility":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecFacilityRequired, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(obj, spec=spec)
            obj.delete()
        messages.info(request, "تم حذف المرفق.")
        return redirect(base_url)

    if action == "add_spec_assessment":
        atype = (request.POST.get("assessment_type") or "").strip()
        instruments = (request.POST.get("instruments_used") or "").strip()
        sample = (request.POST.get("sample") or "").strip()
        if not atype:
            messages.warning(request, "يرجى إدخال الجهة المقيمة.")
            return redirect(base_url)
        SpecProgramAssessment.objects.create(
            program_specification=spec,
            assessment_type=atype[:150],
            instruments_used=instruments or None,
            sample=sample[:100],
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, "تمت إضافة بند خطة تقييم البرنامج بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_assessment":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecProgramAssessment, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(obj, spec=spec)
            obj.delete()
        messages.info(request, "تم حذف بند التقييم.")
        return redirect(base_url)

    if action in ("seed_default_strategies", "seed_default_grading"):
        messages.error(request, "غير مسموح بإضافة بيانات مسبقة؛ يرجى إدخال البيانات يدوياً.")
        return redirect(base_url)

    return redirect(base_url)


def _handle_step3_references_post(request, spec: ProgramSpecification):
    """الخطوة 3: البرامج والهيئات المرجعية المقارنة + محرر ملحق (1) النصي الغني."""
    action = (request.POST.get("action") or "").strip()
    active_tab = (request.POST.get("ref_tab") or "programs").strip()
    if active_tab not in ("programs", "nars", "bodies"):
        active_tab = "programs"

    base_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab={active_tab}"

    if action == "save_annex1_rich":
        raw_html = request.POST.get("annex1_rich_content") or ""
        spec.annex1_rich_content = sanitize_rich_html(raw_html)
        spec.updated_by = request.user
        spec.save(update_fields=["annex1_rich_content", "updated_by", "updated"])
        messages.success(request, "تم حفظ محتوى التقرير المرجعي بنجاح.")
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab=bodies#annex1-editor-card")

    if action == "init_annex1_from_bodies":
        messages.error(request, "غير مسموح بالتعبئة التلقائية؛ يرجى إدخال المحتوى يدوياً.")
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab=bodies")

    if action == "add_reference":
        ref_type = (request.POST.get("reference_type") or active_tab).strip()
        if ref_type not in ("programs", "nars", "bodies"):
            ref_type = "programs"
        uni_name = (request.POST.get("university_name") or "").strip()
        prog_name_in = (request.POST.get("program_name") or "").strip()
        body_name = (request.POST.get("program_accrediting_body") or "").strip()
        if not uni_name and not body_name:
            messages.warning(request, "يرجى إدخال اسم الجامعة أو اسم الهيئة/المعيار المرجعي.")
            return redirect(base_url)

        ch_raw = (request.POST.get("total_credit_hours") or "").strip()
        ch_val = int(ch_raw) if ch_raw.isdigit() else None
        dept_val = (request.POST.get("department") or "").strip() or None

        ref = ReferenceProgram.objects.create(
            program_specification_id=spec,
            reference_type=ref_type,
            degree_type=(
                request.POST.get("degree_type")
                or spec.degree_type
                or ReferenceProgram.DegreeTypes.BACHELORS_DEGREE
            ),
            university_name=uni_name or body_name,
            program_name=prog_name_in or dept_val or None,
            program_accrediting_body=body_name or None,
            faculty=(request.POST.get("faculty") or "").strip() or None,
            department=dept_val,
            country=(request.POST.get("country") or "").strip() or None,
            url=(request.POST.get("url") or "").strip() or None,
            total_credit_hours=ch_val,
            study_duration=(request.POST.get("study_duration") or "").strip() or None,
            study_system=(request.POST.get("study_system") or "").strip() or None,
            program_takeaways=(request.POST.get("program_takeaways") or "").strip() or None,
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(
            request, f"تمت إضافة المرجع ({ref}) بنجاح. يمكنك الآن إضافة أهدافه ومخرجاته ومقرراته."
        )
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab={ref_type}#ref-{ref.pk}")

    if action == "update_reference":
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        ref.university_name = (request.POST.get("university_name") or "").strip() or ref.university_name
        if "program_name" in request.POST:
            ref.program_name = (request.POST.get("program_name") or "").strip() or None
        if "program_accrediting_body" in request.POST:
            ref.program_accrediting_body = (
                (request.POST.get("program_accrediting_body") or "").strip() or None
            )
        if "faculty" in request.POST:
            ref.faculty = (request.POST.get("faculty") or "").strip() or None
        if "department" in request.POST:
            ref.department = (request.POST.get("department") or "").strip() or None
        if "country" in request.POST:
            ref.country = (request.POST.get("country") or "").strip() or None
        if "url" in request.POST:
            ref.url = (request.POST.get("url") or "").strip() or None
        if "total_credit_hours" in request.POST:
            ch_raw = (request.POST.get("total_credit_hours") or "").strip()
            ref.total_credit_hours = int(ch_raw) if ch_raw.isdigit() else None
        if "study_duration" in request.POST:
            ref.study_duration = (request.POST.get("study_duration") or "").strip() or None
        if "study_system" in request.POST:
            ref.study_system = (request.POST.get("study_system") or "").strip() or None
        if "program_takeaways" in request.POST:
            ref.program_takeaways = (request.POST.get("program_takeaways") or "").strip() or None
        if request.POST.get("degree_type") in dict(ReferenceProgram.DegreeTypes.choices):
            ref.degree_type = request.POST.get("degree_type")
        ref.updated_by = request.user
        ref.save()
        messages.success(request, f"تم تحديث بيانات المرجع ({ref}) بنجاح.")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_reference":
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        title = str(ref)
        with transaction.atomic():
            ReferenceObjective.objects.filter(reference_program_id=ref).delete()
            LearningOutcomes.objects.filter(reference_program_id=ref).delete()
            RefCourse.objects.filter(reference_program_id=ref).delete()
            cleanup_reviewer_notes_for_instance(ref, spec=spec)
            ref.delete()
        messages.success(request, f"تم حذف المرجع ({title}) وكافة بنوده المرتبطة.")
        return redirect(base_url)

    if action in ("add_ref_objectives", "bulk_paste_ref_objectives"):
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        raw_input = request.POST.get("objectives_text") or request.POST.get("objective_text") or ""
        lines = _clean_pasted_lines(raw_input)
        if not lines:
            messages.warning(request, "يرجى كتابة أو لصق هدف مرجعي واحد على الأقل.")
            return redirect(f"{base_url}#ref-{ref.pk}")

        existing_texts = set(
            ReferenceObjective.objects.filter(reference_program_id=ref).values_list(
                "objective_text", flat=True
            )
        )
        next_order = (
            ReferenceObjective.objects.filter(reference_program_id=ref).aggregate(
                m=models.Max("objective_order")
            )["m"]
            or 0
        ) + 1
        added = 0
        for ln in lines:
            if ln in existing_texts:
                continue
            ReferenceObjective.objects.create(
                reference_program_id=ref,
                objective_text=ln,
                objective_order=next_order,
                created_by=request.user,
                updated_by=request.user,
            )
            existing_texts.add(ln)
            next_order += 1
            added += 1
        messages.success(request, f"تمت إضافة ({added}) هدف مرجعي إلى ({ref}).")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_ref_objective":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        ro = get_object_or_404(
            ReferenceObjective,
            pk=int(item_id_raw),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = ro.reference_program_id_id
        ro.delete()
        messages.info(request, "تم حذف الهدف المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    if action in ("add_ref_outcomes", "bulk_paste_ref_outcomes"):
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        domain = (request.POST.get("pilos_type") or "A").strip()
        if domain not in ("A", "B", "C", "D"):
            domain = "A"

        single_code = (request.POST.get("outcome_code") or "").strip()
        single_text = (request.POST.get("outcome_text") or "").strip()
        bulk_text = (request.POST.get("outcomes_bulk_text") or "").strip()

        added = 0
        existing_cnt = LearningOutcomes.objects.filter(
            reference_program_id=ref, pilos_type=domain
        ).count()

        if bulk_text:
            for idx, raw_ln in enumerate(
                [l for l in bulk_text.splitlines() if l.strip()], start=existing_cnt + 1
            ):
                code, detected_dom, txt = _parse_outcome_line(raw_ln, domain, idx)
                if not txt:
                    continue
                LearningOutcomes.objects.create(
                    reference_program_id=ref,
                    outcome_code=code,
                    pilos_type=detected_dom,
                    outcome_text=txt,
                    created_by=request.user,
                    updated_by=request.user,
                )
                added += 1
        elif single_text:
            code = single_code or f"{domain}{existing_cnt + 1}"
            LearningOutcomes.objects.create(
                reference_program_id=ref,
                outcome_code=code[:20],
                pilos_type=domain,
                outcome_text=single_text,
                created_by=request.user,
                updated_by=request.user,
            )
            added = 1

        if added:
            messages.success(request, f"تمت إضافة ({added}) مخرج/معيار مرجعي إلى ({ref}).")
        else:
            messages.warning(request, "يرجى إدخال نص المخرج أو لصق قائمة المخرجات.")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_ref_outcome":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        lo = get_object_or_404(
            LearningOutcomes,
            pk=int(item_id_raw),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = lo.reference_program_id_id
        lo.delete()
        messages.info(request, "تم حذف المخرج المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    if action in ("add_ref_courses", "bulk_paste_ref_courses"):
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        single_name = (request.POST.get("course_name") or "").strip()
        bulk_courses = (request.POST.get("courses_bulk_text") or "").strip()
        added = 0

        if bulk_courses:
            for raw_ln in [l for l in bulk_courses.splitlines() if l.strip()]:
                cname, th, pr, ctype = _parse_course_line(raw_ln)
                if not cname:
                    continue
                RefCourse.objects.create(
                    reference_program_id=ref,
                    course_name=cname,
                    theory_hours=th,
                    practical_hours=pr,
                    training_hours=0,
                    courses_types=ctype,
                    created_by=request.user,
                    updated_by=request.user,
                )
                added += 1
        elif single_name:
            th_str = (request.POST.get("theory_hours") or "0").strip()
            pr_str = (request.POST.get("practical_hours") or "0").strip()
            ctype = request.POST.get("courses_types") or RefCourse.CourseTypes.MANDATORY
            RefCourse.objects.create(
                reference_program_id=ref,
                course_name=single_name[:150],
                theory_hours=int(th_str) if th_str.isdigit() else 0,
                practical_hours=int(pr_str) if pr_str.isdigit() else 0,
                training_hours=0,
                courses_types=ctype,
                created_by=request.user,
                updated_by=request.user,
            )
            added = 1

        if added:
            messages.success(request, f"تمت إضافة ({added}) مقرر مرجعي إلى ({ref}).")
        else:
            messages.warning(request, "يرجى إدخال اسم المقرر أو لصق قائمة المقررات.")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_ref_course":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        rc = get_object_or_404(
            RefCourse,
            pk=int(item_id_raw),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = rc.reference_program_id_id
        rc.delete()
        messages.info(request, "تم حذف المقرر المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    return redirect(base_url)


def _handle_step4_outcomes_post(request, spec: ProgramSpecification):
    """الخطوة 4: المواءمة أولاً ← ثم الصياغة النهائية لـ POs و PILOs + المصفوفات والاستراتيجيات و GAs داخل program_specs."""
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "pos").strip()
    if subtab not in ("pos", "pilos", "matrix", "strategies", "gas"):
        subtab = "pos"

    tab_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 4])}?tab={subtab}"

    if action == "save_po":
        mapping_id = (request.POST.get("mapping_id") or "").strip()
        code = (request.POST.get("objective_code") or "").strip()
        text = (request.POST.get("final_objective_version") or "").strip()
        if not text:
            messages.warning(request, "يرجى كتابة الصياغة النهائية لهدف البرنامج.")
            return redirect(tab_url)

        with transaction.atomic():
            if mapping_id.isdigit():
                olm = get_object_or_404(
                    ObjectivesLinkingMapping, pk=int(mapping_id), program_specification_id=spec
                )
                if code:
                    olm.objective_code = code[:30]
                olm.final_objective_version = text
                olm.updated_by = request.user
                olm.save()
            else:
                if not code:
                    idx = (
                        ObjectivesLinkingMapping.objects.filter(
                            program_specification_id=spec
                        ).count()
                        + 1
                    )
                    while ObjectivesLinkingMapping.objects.filter(
                        program_specification_id=spec, objective_code=f"PO{idx}"
                    ).exists():
                        idx += 1
                    code = f"PO{idx}"
                olm = ObjectivesLinkingMapping.objects.create(
                    program_specification_id=spec,
                    objective_code=code[:30],
                    final_objective_version=text,
                    created_by=request.user,
                    updated_by=request.user,
                )

            if "sync_ref_checkboxes" in request.POST or not mapping_id.isdigit():
                ref_ids = [
                    int(v) for v in request.POST.getlist("ref_objective_ids") if str(v).isdigit()
                ]
                if "sync_ref_checkboxes" in request.POST or ref_ids:
                    valid_refs = ReferenceObjective.objects.filter(
                        pk__in=ref_ids, reference_program_id__program_specification_id=spec
                    )
                    olm.reference_Objective_id.set(valid_refs)

        linked_cnt = olm.reference_Objective_id.count()
        messages.success(
            request,
            f"تم اعتماد وحفظ صياغة هدف البرنامج ({olm.objective_code}) مع ({linked_cnt}) أهداف مرجعية "
            f"— تم إخفاء الأهداف المرجعية المستخدمة تلقائياً من القائمة التالية.",
        )
        return redirect(f"{tab_url}#po-{olm.pk}")

    if action == "delete_po":
        map_id_raw = (request.POST.get("mapping_id") or "").strip()
        if not map_id_raw.isdigit():
            return redirect(tab_url)
        olm = get_object_or_404(
            ObjectivesLinkingMapping, pk=int(map_id_raw), program_specification_id=spec
        )
        code = olm.objective_code
        linked_objs = list(olm.reference_Objective_id.all())
        with transaction.atomic():
            olm.reference_Objective_id.clear()
            ReviewerNote.objects.filter(
                program_specification=spec,
                content_type=ContentType.objects.get_for_model(ObjectivesLinkingMapping),
                object_id=olm.pk,
            ).delete()
            olm.delete()
        used_map = get_consumed_reference_maps(spec)["used_ref_obj_map"]
        released_cnt = sum(1 for ro in linked_objs if ro.pk not in used_map)
        still_used = [ro for ro in linked_objs if ro.pk in used_map]
        if still_used:
            messages.info(
                request,
                f"تم حذف الهدف ({code}) — تحرر ({released_cnt}) هدف مرجعي، بينما لا تزال ({len(still_used)}) أهداف مرجعية مرتبطة بأهداف أخرى.",
            )
        else:
            messages.info(
                request,
                f"تم حذف الهدف ({code}) من هذا الإصدار وعادت أهدافه المرجعية ({released_cnt}) تلقائياً إلى قائمة الخيارات المتاحة.",
            )
        return redirect(tab_url)

    if action == "save_pilo":
        mapping_id = (request.POST.get("mapping_id") or "").strip()
        domain = (request.POST.get("pilos_type") or "A").strip().upper()
        if domain not in ("A", "B", "C", "D"):
            domain = "A"
        code = (request.POST.get("plo_code") or "").strip().upper()
        text = (request.POST.get("final_version") or "").strip()
        if not text:
            messages.warning(request, "يرجى كتابة الصياغة النهائية لمخرج التعلم (PILO).")
            return redirect(tab_url)

        if code and code[:1] in ("A", "B", "C", "D"):
            domain = code[:1]

        with transaction.atomic():
            if mapping_id.isdigit():
                lol = get_object_or_404(
                    LearningOutcomesLinkingMapping,
                    pk=int(mapping_id),
                    program_specification_id=spec,
                )
                if code:
                    lol.plo_code = code[:20]
                lol.pilos_type = domain
                lol.final_version = text
                lol.updated_by = request.user
                lol.save()
            else:
                if not code:
                    idx = (
                        LearningOutcomesLinkingMapping.objects.filter(
                            program_specification_id=spec, pilos_type=domain
                        ).count()
                        + 1
                    )
                    while LearningOutcomesLinkingMapping.objects.filter(
                        program_specification_id=spec, plo_code=f"{domain}{idx}"
                    ).exists():
                        idx += 1
                    code = f"{domain}{idx}"
                lol = LearningOutcomesLinkingMapping.objects.create(
                    program_specification_id=spec,
                    plo_code=code[:20],
                    pilos_type=domain,
                    final_version=text,
                    created_by=request.user,
                    updated_by=request.user,
                )

            PILOStrategyAlignment.objects.get_or_create(
                program_specification=spec,
                pilo_linking=lol,
                defaults={
                    "created_by": request.user,
                    "updated_by": request.user,
                },
            )

            if "sync_ref_checkboxes" in request.POST or not mapping_id.isdigit():
                ref_lo_ids = [
                    int(v) for v in request.POST.getlist("ref_outcome_ids") if str(v).isdigit()
                ]
                if "sync_ref_checkboxes" in request.POST or ref_lo_ids:
                    valid_los = LearningOutcomes.objects.filter(
                        pk__in=ref_lo_ids, reference_program_id__program_specification_id=spec
                    )
                    lol.course_id.set(valid_los)

        linked_cnt = lol.course_id.count()
        messages.success(
            request,
            f"تم اعتماد وحفظ مخرج التعلم ({lol.plo_code}) مع ({linked_cnt}) مخرجات مرجعية "
            f"— تم إخفاء العناصر المرجعية المستخدمة تلقائياً من القائمة التالية.",
        )
        return redirect(f"{tab_url}#pilo-{lol.pk}")

    if action == "delete_pilo":
        map_id_raw = (request.POST.get("mapping_id") or "").strip()
        if not map_id_raw.isdigit():
            return redirect(tab_url)
        lol = get_object_or_404(
            LearningOutcomesLinkingMapping,
            pk=int(map_id_raw),
            program_specification_id=spec,
        )
        code = lol.plo_code
        linked_los = list(lol.course_id.all())
        with transaction.atomic():
            lol.course_id.clear()
            MappingPILOsWithCourse.objects.filter(learning_outcomes_linking_id=lol).delete()
            ReviewerNote.objects.filter(
                program_specification=spec,
                content_type=ContentType.objects.get_for_model(LearningOutcomesLinkingMapping),
                object_id=lol.pk,
            ).delete()
            lol.delete()
        used_map = get_consumed_reference_maps(spec)["used_ref_lo_map"]
        released_cnt = sum(1 for lo in linked_los if lo.pk not in used_map)
        still_used = [lo for lo in linked_los if lo.pk in used_map]
        if still_used:
            messages.info(
                request,
                f"تم حذف المخرج ({code}) — تحرر ({released_cnt}) مخرج مرجعي، بينما لا تزال ({len(still_used)}) مخرجات مرتبطة بمخرجات أخرى.",
            )
        else:
            messages.info(
                request,
                f"تم حذف المخرج ({code}) وعادت مخرجاته المرجعية ({released_cnt}) تلقائياً إلى قائمة الخيارات المتاحة.",
            )
        return redirect(tab_url)

    if action == "quick_add_strategy":
        stype = (request.POST.get("strategy_kind") or "teaching").strip()
        sname = (request.POST.get("strategy_name") or "").strip()
        sdesc = (request.POST.get("strategy_description") or "").strip() or None
        if not sname:
            messages.warning(request, "يرجى كتابة اسم الاستراتيجية.")
            return redirect(tab_url)

        if stype == "assessment":
            SpecAssessmentStrategy.objects.create(
                program_specification=spec,
                strategy_name=sname[:150],
                description=sdesc,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة طريقة التقييم ({sname}) داخل هذا الإصدار بنجاح.")
        else:
            SpecTeachingStrategy.objects.create(
                program_specification=spec,
                strategy_name=sname[:150],
                description=sdesc,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة طريقة التدريس ({sname}) داخل هذا الإصدار بنجاح.")
        return redirect(tab_url)

    if action == "save_ga":
        gs_id = (request.POST.get("gs_id") or "").strip()
        code = (request.POST.get("attribute_code") or "").strip().upper()
        title = (request.POST.get("title") or "").strip()
        desc = (request.POST.get("description") or "").strip()
        if not title:
            messages.warning(request, "يرجى إدخال عنوان سمة/مواصفة الخريج.")
            return redirect(tab_url)

        if gs_id.isdigit():
            gs = get_object_or_404(
                GraduateSpecification, pk=int(gs_id), program_specification_id=spec
            )
            if code:
                gs.attribute_code = code[:20]
            gs.title = title[:150]
            gs.description = desc
            gs.updated_by = request.user
            gs.save()
        else:
            if not code:
                idx = GraduateSpecification.objects.filter(program_specification_id=spec).count() + 1
                while GraduateSpecification.objects.filter(
                    program_specification_id=spec, attribute_code=f"GA{idx}"
                ).exists():
                    idx += 1
                code = f"GA{idx}"
            gs = GraduateSpecification.objects.create(
                program_specification_id=spec,
                attribute_code=code[:20],
                title=title[:150],
                description=desc,
                created_by=request.user,
                updated_by=request.user,
            )

        messages.success(request, f"تم حفظ سمة الخريج ({gs.attribute_code} — {gs.title}) بنجاح.")
        return redirect(tab_url)

    if action == "delete_ga":
        gs_id_raw = (request.POST.get("gs_id") or "").strip()
        if not gs_id_raw.isdigit():
            return redirect(tab_url)
        gs = get_object_or_404(
            GraduateSpecification, pk=int(gs_id_raw), program_specification_id=spec
        )
        title = gs.title
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(gs, spec=spec)
            gs.delete()
        messages.info(request, f"تم حذف سمة الخريج ({title}).")
        return redirect(tab_url)

    return redirect(tab_url)


def _handle_step5_curriculum_post(request, spec: ProgramSpecification):
    """الخطوة 5: مواءمة مقررات الجامعات المرجعية أولاً ← صياغة بطاقة المقرر النهائي الكاملة + خريطة المنهج."""
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "courses").strip()
    if subtab not in ("courses", "plan", "cmap"):
        subtab = "courses"

    tab_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 5])}?tab={subtab}"

    if action == "save_course_name_alignment":
        cl_id = (request.POST.get("cl_id") or "").strip()
        final_name = (request.POST.get("final_course_name") or "").strip()
        if not final_name:
            messages.warning(request, "يرجى كتابة الاسم النهائي للمقرر الدراسي.")
            return redirect(tab_url)

        has_prefix_field = "course_prefix" in request.POST
        raw_prefix = (request.POST.get("course_prefix") or "").strip()
        raw_code = (request.POST.get("course_code") or "").strip()[:40]

        if cl_id.isdigit():
            cl = get_object_or_404(CoursesLinking, pk=int(cl_id), program_specification_id=spec)
            cl.final_course_name = final_name[:150]
            if "english_name" in request.POST:
                cl.english_name = (request.POST.get("english_name") or "").strip()[:150]
            if has_prefix_field:
                cl.course_code = cl.build_course_code(raw_prefix or None)
            elif raw_code:
                cl.course_code = raw_code
            cl.updated_by = request.user
        else:
            occupied_slots = set(
                CoursesLinking.objects.filter(
                    program_specification_id=spec,
                    domain_id__isnull=True,
                )
                .exclude(elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT)
                .values_list("level_number", "semester_number", "order_in_domain")
            )
            chosen_lvl, chosen_sem, chosen_ord = 1, 1, 1
            found_free = False
            for lvl_cand in range(1, 7):
                for sem_cand in (1, 2):
                    for ord_cand in range(1, 10):
                        if (lvl_cand, sem_cand, ord_cand) not in occupied_slots:
                            chosen_lvl, chosen_sem, chosen_ord = lvl_cand, sem_cand, ord_cand
                            found_free = True
                            break
                    if found_free:
                        break
                if found_free:
                    break
            cl = CoursesLinking(
                program_specification_id=spec,
                final_course_name=final_name[:150],
                english_name=(request.POST.get("english_name") or "").strip()[:150],
                course_code=raw_code,
                level_number=chosen_lvl,
                semester_number=chosen_sem,
                order_in_domain=chosen_ord,
                created_by=request.user,
                updated_by=request.user,
            )
            if has_prefix_field or not raw_code:
                cl.course_code = cl.build_course_code(raw_prefix or None)

        try:
            with transaction.atomic():
                cl.full_clean()
                cl.save()
                if "sync_ref_checkboxes" in request.POST or not cl_id.isdigit():
                    ref_course_ids = [
                        int(v) for v in request.POST.getlist("ref_course_ids") if str(v).isdigit()
                    ]
                    valid_rc = RefCourse.objects.filter(
                        pk__in=ref_course_ids,
                        reference_program_id__program_specification_id=spec,
                    )
                    cl.course_id.set(valid_rc)
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
            return redirect(tab_url)

        messages.success(
            request,
            f"تم حفظ مواءمة المقرر ({cl.course_code} — {cl.final_course_name}) بنجاح؛ يمكنك ضبط ساعاته ومستواه وتفاصيله من تبويب الخطة الدراسية.",
        )
        return redirect(f"{tab_url}#cl-{cl.pk}")

    if action == "save_study_plan_bulk":
        cl_ids = [int(v) for v in request.POST.getlist("plan_cl_ids") if str(v).isdigit()]
        if not cl_ids:
            messages.warning(request, "لا توجد مقررات لتحديث خطتها الدراسية.")
            return redirect(tab_url)

        courses_map = {
            c.pk: c for c in CoursesLinking.objects.filter(pk__in=cl_ids, program_specification_id=spec)
        }
        updated_cnt = 0

        # التحقق المجمّع لحد الـ 9 مقررات لكل مجال علمي على الحالة المستهدفة كاملةً (وليس صفاً بصف)
        all_spec_domains = {
            d.pk: d for d in SpecDomain.objects.filter(program_specification=spec)
        }
        target_domain_counts: dict[int, int] = {}
        for existing_cl in CoursesLinking.objects.filter(program_specification_id=spec):
            if existing_cl.pk in courses_map:
                pref_chk = f"c_{existing_cl.pk}_"
                dom_raw_chk = (request.POST.get(f"{pref_chk}domain_id") or "").strip()
                tgt_dom_id = int(dom_raw_chk) if (dom_raw_chk.isdigit() and int(dom_raw_chk) in all_spec_domains) else None
                tgt_emode = (request.POST.get(f"{pref_chk}elective_mode") or existing_cl.elective_mode).strip()
                if tgt_emode not in dict(CoursesLinking.ElectiveMode.choices):
                    tgt_emode = existing_cl.elective_mode
            else:
                tgt_dom_id = existing_cl.domain_id_id
                tgt_emode = existing_cl.elective_mode
            if tgt_dom_id and tgt_emode != CoursesLinking.ElectiveMode.PLAN_SLOT:
                target_domain_counts[tgt_dom_id] = target_domain_counts.get(tgt_dom_id, 0) + 1

        for dom_pk, cnt in target_domain_counts.items():
            if cnt > 9:
                dom_lbl = str(all_spec_domains.get(dom_pk) or dom_pk)
                messages.error(
                    request,
                    f"وصل المجال العلمي ({dom_lbl}) للحد الأقصى المسموح به (9 مقررات كحد أقصى لكل مجال؛ العدد المطلوب: {cnt}).",
                )
                return redirect(tab_url)

        def _apply_bulk_row(cl: CoursesLinking, *, resolve_parent: bool):
            prefix = f"c_{cl.pk}_"
            prev_contact_sum = (
                (cl.lecture_hours or 0)
                + (cl.practical_hours or 0)
                + (cl.tutorial_hours or 0)
                + (cl.training_hours or 0)
            )
            if f"{prefix}final_course_name" in request.POST:
                nm = (request.POST.get(f"{prefix}final_course_name") or "").strip()
                if nm:
                    cl.final_course_name = nm[:150]
            if f"{prefix}english_name" in request.POST:
                cl.english_name = (request.POST.get(f"{prefix}english_name") or "").strip()[:150]
            if f"{prefix}description" in request.POST:
                cl.description = (request.POST.get(f"{prefix}description") or "").strip()

            dom_raw = (request.POST.get(f"{prefix}domain_id") or "").strip()
            cl.domain_id = (
                all_spec_domains.get(int(dom_raw))
                if dom_raw.isdigit()
                else None
            )
            cl.level_number = _parse_int(request.POST.get(f"{prefix}level_number"), default=cl.level_number or 1, min_v=1, max_v=6)
            cl.semester_number = _parse_int(request.POST.get(f"{prefix}semester_number"), default=cl.semester_number or 1, min_v=1, max_v=2)
            cl.order_in_domain = _parse_int(request.POST.get(f"{prefix}order_in_domain"), default=cl.order_in_domain or 1, min_v=1, max_v=9)
            cl.lecture_hours = _parse_int(request.POST.get(f"{prefix}lecture_hours"), default=0, min_v=0, max_v=30)
            cl.practical_hours = _parse_int(request.POST.get(f"{prefix}practical_hours"), default=0, min_v=0, max_v=30)
            cl.tutorial_hours = _parse_int(request.POST.get(f"{prefix}tutorial_hours"), default=0, min_v=0, max_v=30)
            cl.training_hours = _parse_int(request.POST.get(f"{prefix}training_hours"), default=0, min_v=0, max_v=60)
            new_contact_sum = (
                cl.lecture_hours + cl.practical_hours + cl.tutorial_hours + cl.training_hours
            )
            if new_contact_sum == 0:
                if f"{prefix}credit_hours" in request.POST:
                    manual_ch_bulk = _parse_decimal_or_none(request.POST.get(f"{prefix}credit_hours"))
                    cl.credit_hours = manual_ch_bulk if manual_ch_bulk is not None else Decimal("0.00")
                elif prev_contact_sum > 0:
                    cl.credit_hours = Decimal("0.00")

            c_src = (request.POST.get(f"{prefix}course_source") or cl.course_source).strip()
            if c_src in dict(CoursesLinking.CourseSource.choices):
                cl.course_source = c_src
            c_nat = (request.POST.get(f"{prefix}course_nature") or cl.course_nature).strip()
            if c_nat in dict(CoursesLinking.CourseNature.choices):
                cl.course_nature = c_nat
            e_mode = (request.POST.get(f"{prefix}elective_mode") or cl.elective_mode).strip()
            if e_mode in dict(CoursesLinking.ElectiveMode.choices):
                cl.elective_mode = e_mode
            c_type = (request.POST.get(f"{prefix}course_type") or cl.course_type).strip()
            if cl.elective_mode in (
                CoursesLinking.ElectiveMode.PLAN_SLOT,
                CoursesLinking.ElectiveMode.ELECTIVE_OPTION,
            ):
                cl.course_type = CoursesLinking.CourseType.ELECTIVE
            elif c_type in dict(CoursesLinking.CourseType.choices):
                cl.course_type = c_type

            # تركيب الرمز: حروف إنجليزية مرنة + الجزء الرقمي الثابت المحسوب تلقائياً من الإحداثيات
            if f"{prefix}course_prefix" in request.POST:
                raw_pref = (request.POST.get(f"{prefix}course_prefix") or "").strip()
                cl.course_code = cl.build_course_code(raw_pref or None)
            elif f"{prefix}course_code" in request.POST:
                code_val = (request.POST.get(f"{prefix}course_code") or "").strip()[:40]
                cl.course_code = code_val if code_val else cl.build_course_code()

            if resolve_parent:
                parent_raw = (request.POST.get(f"{prefix}parent_elective_course") or "").strip()
                cl.parent_elective_course = (
                    CoursesLinking.objects.filter(
                        pk=int(parent_raw),
                        program_specification_id=spec,
                        elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
                    ).first()
                    if (parent_raw.isdigit() and cl.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION)
                    else None
                )
            else:
                if cl.elective_mode != CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
                    cl.parent_elective_course = None

            prereq_raw = (request.POST.get(f"{prefix}pre_request") or "").strip()
            prereq_obj = (
                CoursesLinking.objects.filter(pk=int(prereq_raw), program_specification_id=spec).first()
                if prereq_raw.isdigit()
                else None
            )
            cl.pre_request = prereq_obj if (prereq_obj and prereq_obj.pk != cl.pk) else None

            if f"{prefix}course_request" in request.POST:
                coreq_raw = (request.POST.get(f"{prefix}course_request") or "").strip()
                coreq_obj = (
                    CoursesLinking.objects.filter(pk=int(coreq_raw), program_specification_id=spec).first()
                    if coreq_raw.isdigit()
                    else None
                )
                cl.course_request = coreq_obj if (coreq_obj and coreq_obj.pk != cl.pk) else None

            cl.updated_by = request.user
            cl._skip_domain_cap_check = True
            cl.full_clean()
            cl.save()

        try:
            with transaction.atomic():
                # التمريرة 1: المقررات العادية وخانات الاختياري (PLAN_SLOT) أولاً
                pass1_ids = []
                pass2_ids = []
                for cid in cl_ids:
                    if cid not in courses_map:
                        continue
                    emode_post = (
                        request.POST.get(f"c_{cid}_elective_mode") or courses_map[cid].elective_mode
                    ).strip()
                    if emode_post == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
                        pass2_ids.append(cid)
                    else:
                        pass1_ids.append(cid)

                for cid in pass1_ids:
                    _apply_bulk_row(courses_map[cid], resolve_parent=False)
                    updated_cnt += 1
                for cid in pass2_ids:
                    _apply_bulk_row(courses_map[cid], resolve_parent=True)
                    updated_cnt += 1
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
            return redirect(tab_url)

        messages.success(request, f"تم حفظ توزيع الخطة الدراسية وكافة بيانات ({updated_cnt}) مقررات بنجاح.")
        return redirect(tab_url)

    if action == "save_spec_course":
        cl_id = (request.POST.get("cl_id") or "").strip()
        final_name = (request.POST.get("final_course_name") or "").strip()
        if not final_name:
            messages.warning(request, "يرجى كتابة اسم المقرر الدراسي بالعربية.")
            return redirect(tab_url)

        dom_raw = (request.POST.get("domain_id") or "").strip()
        domain_obj = (
            SpecDomain.objects.filter(pk=int(dom_raw), program_specification=spec).first()
            if dom_raw.isdigit()
            else None
        )
        parent_elec_raw = (request.POST.get("parent_elective_course") or "").strip()
        parent_elec_obj = (
            CoursesLinking.objects.filter(
                pk=int(parent_elec_raw),
                program_specification_id=spec,
                elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
            ).first()
            if parent_elec_raw.isdigit()
            else None
        )
        prereq_raw = (request.POST.get("pre_request") or "").strip()
        prereq_obj = (
            CoursesLinking.objects.filter(pk=int(prereq_raw), program_specification_id=spec).first()
            if prereq_raw.isdigit()
            else None
        )
        coreq_raw = (request.POST.get("course_request") or "").strip()
        coreq_obj = (
            CoursesLinking.objects.filter(pk=int(coreq_raw), program_specification_id=spec).first()
            if coreq_raw.isdigit()
            else None
        )

        elective_mode = (request.POST.get("elective_mode") or CoursesLinking.ElectiveMode.NOT_ELECTIVE).strip()
        if elective_mode not in dict(CoursesLinking.ElectiveMode.choices):
            elective_mode = CoursesLinking.ElectiveMode.NOT_ELECTIVE

        course_type = (request.POST.get("course_type") or CoursesLinking.CourseType.MANDATORY).strip()
        if elective_mode in (CoursesLinking.ElectiveMode.PLAN_SLOT, CoursesLinking.ElectiveMode.ELECTIVE_OPTION):
            course_type = CoursesLinking.CourseType.ELECTIVE

        course_source = (request.POST.get("course_source") or CoursesLinking.CourseSource.PROGRAM).strip()
        course_nature = (request.POST.get("course_nature") or CoursesLinking.CourseNature.COURSE).strip()

        lec_h = _parse_int(request.POST.get("lecture_hours"), default=0, min_v=0, max_v=30)
        prac_h = _parse_int(request.POST.get("practical_hours"), default=0, min_v=0, max_v=30)
        tut_h = _parse_int(request.POST.get("tutorial_hours"), default=0, min_v=0, max_v=30)
        trn_h = _parse_int(request.POST.get("training_hours"), default=0, min_v=0, max_v=60)
        manual_ch = _parse_decimal_or_none(request.POST.get("credit_hours"))

        lvl_num = _parse_int(request.POST.get("level_number"), default=1, min_v=1, max_v=6)
        sem_num = _parse_int(request.POST.get("semester_number"), default=1, min_v=1, max_v=2)
        ord_dom = _parse_int(request.POST.get("order_in_domain"), default=1, min_v=1, max_v=9)

        if cl_id.isdigit():
            cl = get_object_or_404(CoursesLinking, pk=int(cl_id), program_specification_id=spec)
        else:
            cl = CoursesLinking(
                program_specification_id=spec,
                created_by=request.user,
            )

        cl.domain_id = domain_obj
        cl.course_code = (request.POST.get("course_code") or "").strip()[:40]
        cl.final_course_name = final_name[:150]
        cl.english_name = (request.POST.get("english_name") or "").strip()[:150]
        cl.description = (request.POST.get("description") or "").strip()
        cl.course_type = course_type
        cl.course_source = course_source
        cl.course_nature = course_nature
        cl.elective_mode = elective_mode
        cl.parent_elective_course = (
            parent_elec_obj if elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION else None
        )
        prev_contact_sum_single = (
            (cl.lecture_hours or 0)
            + (cl.practical_hours or 0)
            + (cl.tutorial_hours or 0)
            + (cl.training_hours or 0)
        ) if cl.pk else 0
        cl.lecture_hours = lec_h
        cl.practical_hours = prac_h
        cl.tutorial_hours = tut_h
        cl.training_hours = trn_h
        if (lec_h + prac_h + tut_h + trn_h) == 0:
            if manual_ch is not None:
                cl.credit_hours = manual_ch
            elif prev_contact_sum_single > 0:
                cl.credit_hours = Decimal("0.00")
        cl.level_number = lvl_num
        cl.semester_number = sem_num
        cl.order_in_domain = ord_dom
        cl.pre_request = prereq_obj if (not cl.pk or (prereq_obj and prereq_obj.pk != cl.pk)) else None
        cl.course_request = coreq_obj if (not cl.pk or (coreq_obj and coreq_obj.pk != cl.pk)) else None
        cl.course_spec_url = (request.POST.get("course_spec_url") or "").strip()[:500] or None
        if request.FILES.get("course_spec_file"):
            cl.course_spec_file = request.FILES["course_spec_file"]
        cl.updated_by = request.user

        try:
            with transaction.atomic():
                cl.full_clean()
                cl.save()
                if "sync_ref_checkboxes" in request.POST or not cl_id.isdigit():
                    ref_course_ids = [
                        int(v) for v in request.POST.getlist("ref_course_ids") if str(v).isdigit()
                    ]
                    if "sync_ref_checkboxes" in request.POST or ref_course_ids:
                        valid_rc = RefCourse.objects.filter(
                            pk__in=ref_course_ids,
                            reference_program_id__program_specification_id=spec,
                        )
                        cl.course_id.set(valid_rc)
        except ValidationError as exc:
            err_text = "؛ ".join(exc.messages)
            messages.error(request, err_text)
            return redirect(tab_url)

        messages.success(
            request,
            f"تم حفظ وصياغة المقرر ({cl.course_code} — {cl.final_course_name}) بنجاح "
            f"مع ({cl.course_id.count()}) مقررات مرجعية.",
        )
        return redirect(f"{tab_url}#cl-{cl.pk}")

    if action == "delete_spec_course":
        cl_id_raw = (request.POST.get("cl_id") or "").strip()
        if not cl_id_raw.isdigit():
            return redirect(tab_url)
        cl = get_object_or_404(
            CoursesLinking, pk=int(cl_id_raw), program_specification_id=spec
        )
        label = str(cl)
        linked_rcs = list(cl.course_id.all())
        with transaction.atomic():
            # عند حذف خانة اختياري (PLAN_SLOT)، تُفك تبعية خياراتها وتُحوّل لوضع عادي لمنع تعليق الحفظ الجماعي
            demoted_children = list(
                CoursesLinking.objects.filter(
                    program_specification_id=spec,
                    parent_elective_course=cl,
                )
            )
            for child in demoted_children:
                child.parent_elective_course = None
                if child.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
                    child.elective_mode = CoursesLinking.ElectiveMode.NOT_ELECTIVE
                child.updated_by = request.user
                child.save(
                    update_fields=[
                        "parent_elective_course",
                        "elective_mode",
                        "updated_by",
                        "updated",
                    ]
                )
            cl.course_id.clear()
            MappingPILOsWithCourse.objects.filter(courses_linking_id=cl).delete()
            cleanup_reviewer_notes_for_instance(cl, spec=spec)
            cl.delete()
        used_map = get_consumed_reference_maps(spec)["used_ref_course_map"]
        released_names = [rc.course_name for rc in linked_rcs if rc.pk not in used_map]
        still_used_parts = [
            f"«{rc.course_name}» (مرتبط بـ: {', '.join(used_map[rc.pk])})"
            for rc in linked_rcs
            if rc.pk in used_map
        ]
        if released_names and still_used_parts:
            messages.info(
                request,
                f"تم حذف المقرر ({label}) — أصبحت متاحة فوراً: ({'، '.join(released_names[:4])})؛ "
                f"بينما ما زالت مستخدمة في مقررات أخرى: {' ؛ '.join(still_used_parts[:3])}.",
            )
        elif released_names:
            messages.success(
                request,
                f"تم حذف المقرر ({label}) وعادت مقرراته المرجعية ({len(released_names)}) متاحة فوراً في القائمة: {'، '.join(released_names[:5])}.",
            )
        elif still_used_parts:
            messages.warning(
                request,
                f"تم حذف المقرر ({label})، لكن مقرراته المرجعية ما زالت مرتبطة بمقررات أخرى في الخطة: {' ؛ '.join(still_used_parts[:4])}.",
            )
        else:
            messages.info(request, f"تم حذف المقرر ({label}) بنجاح.")
        return redirect(tab_url)

    if action == "save_course_linking":
        cl_id_raw = (request.POST.get("cl_id") or "").strip()
        if not cl_id_raw.isdigit():
            return redirect(tab_url)
        cl = get_object_or_404(
            CoursesLinking, pk=int(cl_id_raw), program_specification_id=spec
        )
        ref_course_ids = [
            int(v) for v in request.POST.getlist("ref_course_ids") if str(v).isdigit()
        ]
        valid_rc = RefCourse.objects.filter(
            pk__in=ref_course_ids, reference_program_id__program_specification_id=spec
        )
        cl.course_id.set(valid_rc)
        messages.success(request, f"تم تحديث مواءمة المقرر ({cl.course_code}) مع الجامعات المرجعية.")
        return redirect(f"{tab_url}#cl-{cl.pk}")

    return redirect(tab_url)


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


def _handle_step6_review_post(request, spec: ProgramSpecification):
    """
    الخطوة 6: الحوكمة وسير العمل الرسمي:
    - الموصّف: يرسل التوصيف للمراجع الأكاديمي (SUBMITTED_TO_HOD) بعد استيفاء البوابات الخمس وإغلاق الملاحظات المفتوحة.
    - ضابط الجودة (أو المدير): يعتمد الإصدار ويرحّل البيانات النهائية تلقائياً إلى academic_structure.
    """
    action = (request.POST.get("action") or "").strip()
    step6_url = reverse("program_specs:wizard_step", args=[spec.pk, 6])
    role_prof = get_user_role_profile(request.user)

    if action == "submit_to_reviewer":
        if not can_edit_spec(request.user, spec):
            messages.warning(request, "الوثيقة مقفلة حالياً أو غير متاحة للإرسال في هذه المرحلة.")
            return redirect(step6_url)

        errors = validate_program_specification(spec)
        if errors:
            messages.error(
                request,
                f"لا يمكن إرسال التوصيف للمراجع قبل استيفاء بوابات الجودة الخمس ({len(errors)}): {' ؛ '.join(errors[:3])}",
            )
            return redirect(step6_url)

        rev_summary = get_spec_review_summary(spec)
        if rev_summary["open_issues_count"] > 0:
            messages.error(
                request,
                f"لا يمكن إعادة إرسال الوثيقة للمراجع قبل معالجة وتأكيد إغلاق كافة الملاحظات المفتوحة ({rev_summary['open_issues_count']}).",
            )
            return redirect(step6_url)

        prev_status = spec.status
        with transaction.atomic():
            spec.status = ApprovalStatus.SUBMITTED_TO_HOD
            spec.updated_by = request.user
            spec.save(update_fields=["status", "updated_by", "updated"])

            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.SUBMITTED_TO_HOD,
                action_label="إرسال وثيقة التوصيف إلى المراجع الأكاديمي",
                notes=f"الإصدار v{spec.version_number} مستوفٍ لبوابات الجودة الخمس وأُرسل للمراجعة.",
                created_by=request.user,
                updated_by=request.user,
            )
            for rec in get_unit_role_recipients(spec, [AcademicStaff.Role.HEAD_OF_DEPARTMENT]):
                WorkflowNotification.objects.create(
                    recipient=rec,
                    sender=role_prof["staff"],
                    program_spec=spec,
                    category=WorkflowNotification.Category.SUBMISSION,
                    title=f"توصيف جاهز للمراجعة: {spec.academic_program_id.program_code} (v{spec.version_number})",
                    message="أنهى الموصّف إعداد وثيقة توصيف البرنامج وأرسلها للمراجعة الأكاديمية.",
                    action_url=reverse("program_specs:reviewer_spec_detail", args=[spec.pk]),
                    created_by=request.user,
                    updated_by=request.user,
                )

        messages.success(
            request,
            "تم إرسال وثيقة التوصيف إلى المراجع الأكاديمي بنجاح؛ الوثيقة مقفلة حالياً لحين انتهاء المراجعة.",
        )
        return redirect(step6_url)

    if action in ("approve_specification", "promote_specification"):
        if not role_prof["can_qa"]:
            messages.error(
                request,
                "اعتماد البرنامج وترحيله إلى الهيكل الأكاديمي من صلاحية ضابط الجودة فقط؛ يرجى إرسال الوثيقة للمراجع الأكاديمي أولاً.",
            )
            return redirect(step6_url)

        if spec.status not in (
            ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
            ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ):
            messages.error(
                request,
                "لا يمكن اعتماد الوثيقة في حالتها الحالية؛ يجب إرسالها للمراجع الأكاديمي وإحالتها إلى ضابط الجودة أولاً.",
            )
            return redirect(step6_url)

        errors = validate_program_specification(spec)
        if errors:
            messages.error(
                request,
                f"لا يمكن اعتماد الإصدار قبل استكمال بوابات الجودة التالية ({len(errors)}): {' ؛ '.join(errors[:3])}",
            )
            return redirect(step6_url)

        rev_summary = get_spec_review_summary(spec)
        if not rev_summary["can_approve_review_to_qa"]:
            messages.error(
                request,
                f"لا يمكن الاعتماد لوجود ({rev_summary['open_negative_count']}) ملاحظات سلبية غير معالجة.",
            )
            return redirect(step6_url)

        prev_status = spec.status
        with transaction.atomic():
            counts = approve_and_promote_program_specification(spec, actor_user=request.user)
            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.APPROVED,
                action_label="اعتماد إصدار وثيقة توصيف البرنامج والترحيل التلقائي إلى الهيكل الأكاديمي",
                notes=(
                    f"تم اعتماد وترحيل الإصدار v{spec.version_number} "
                    f"(الأهداف: {counts['objectives']} | المخرجات: {counts['pilos']} | "
                    f"المقررات: {counts['courses']} | خريطة المنهج: {counts['curriculum_cells']})."
                ),
                created_by=request.user,
                updated_by=request.user,
            )
        messages.success(
            request,
            f"تم اعتماد الإصدار (v{spec.version_number}) وترحيل بياناته تلقائياً إلى الهيكل الأكاديمي "
            f"(الأهداف: {counts['objectives']} | المخرجات: {counts['pilos']} | المقررات: {counts['courses']}).",
        )
        return redirect(step6_url)

    if action == "reopen_as_draft":
        if not role_prof["is_manager"]:
            messages.error(request, "إعادة فتح الإصدار المعتمد كمسودة متاحة لمدير النظام فقط؛ يُنصح بإنشاء إصدار تحديث جديد.")
            return redirect(step6_url)
        if spec.status != ApprovalStatus.APPROVED:
            messages.error(
                request,
                "لا يمكن إعادة فتح الوثيقة في حالتها الحالية (الإصدارات المؤرشفة محمية ضد التعديل؛ يرجى إنشاء إصدار جديد بدلاً من ذلك).",
            )
            return redirect(step6_url)
        prev_status = spec.status
        with transaction.atomic():
            spec.status = ApprovalStatus.DRAFT
            spec.updated_by = request.user
            spec.save(update_fields=["status", "updated_by", "updated"])
            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.DRAFT,
                action_label="إعادة فتح إصدار وثيقة التوصيف كمسودة للتحديث",
                created_by=request.user,
                updated_by=request.user,
            )
        messages.info(request, "تمت إعادة فتح هذا الإصدار في وضع المسودة لإجراء التعديلات المطلوبة.")
        return redirect(step6_url)

    return redirect(step6_url)


@login_required
def wizard_view(request, spec_id: int, step: int = 1):
    if step not in (1, 2, 3, 4, 5, 6):
        step = 1

    spec = get_object_or_404(
        ProgramSpecification.objects.select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        ),
        pk=spec_id,
    )
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        if role_prof["can_qa"]:
            return redirect("program_specs:qa_spec_detail", spec_id=spec.pk)
        if role_prof["can_reviewer"]:
            return redirect("program_specs:reviewer_spec_detail", spec_id=spec.pk)
        return redirect(role_prof["home_url"])

    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بالوصول إلى وثيقة برنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:dashboard")

    program = spec.academic_program_id
    spec_editable = can_edit_spec(request.user, spec)
    review_summary = get_spec_review_summary(spec)

    # فرض سير العمل الإلزامي المتسلسل على المسودات فقط؛ الوثائق المعتمدة/المؤرشفة متاحة للعرض والتصدير
    audit = audit_program_validation_gates(spec)
    workflow = _evaluate_workflow_progress(spec, audit)
    is_readonly_final = spec.status in (ApprovalStatus.APPROVED, ApprovalStatus.ARCHIVED)
    if not is_readonly_final and not workflow["steps"][step]["unlocked"]:
        messages.warning(request, workflow["steps"][step]["lock_reason"])
        return redirect(
            "program_specs:wizard_step",
            spec_id=spec.pk,
            step=workflow["max_unlocked_step"],
        )

    if request.method == "POST":
        if step in (1, 2, 3, 4, 5) and not spec_editable:
            messages.warning(
                request,
                "هذه الوثيقة مقفلة حالياً في مرحلة المراجعة أو الاعتماد ولا يمكن تعديلها.",
            )
            return redirect("program_specs:wizard_step", spec_id=spec.pk, step=step)
        if step == 1:
            return _handle_step1_post(request, spec, program)
        if step == 2:
            return _handle_step2_setup_post(request, spec)
        if step == 3:
            return _handle_step3_references_post(request, spec)
        if step == 4:
            return _handle_step4_outcomes_post(request, spec)
        if step == 5:
            return _handle_step5_curriculum_post(request, spec)
        if step == 6:
            return _handle_step6_review_post(request, spec)

    steps_meta = _build_wizard_steps_meta(spec, audit, step, workflow=workflow)
    current_step_meta = workflow["steps"][step]
    next_step_meta = workflow["steps"].get(step + 1)
    prev_step_meta = workflow["steps"].get(step - 1)
    max_levels = min(6, max(4, ((spec.duration_semesters or 8) + 1) // 2))

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "program_specs",
            "spec": spec,
            "program": program,
            "current_step": step,
            "steps_meta": steps_meta,
            "workflow": workflow,
            "current_step_meta": current_step_meta,
            "next_step_meta": next_step_meta,
            "prev_step_meta": prev_step_meta,
            "level_range": list(range(1, max_levels + 1)),
            "audit": audit,
            "spec_total_credits": spec.compute_total_credit_hours(),
            "spec_editable": spec_editable,
            "review_summary": review_summary,
            "role_prof": role_prof,
        }
    )
    enrich_program_spec_context(context, spec)
    _attach_reviewer_notes_to_context(spec, context, review_summary)

    if step == 1:
        return render(request, "program_specs/portal/step1_identity.html", context)

    if step == 2:
        subtab = (request.GET.get("tab") or "domains").strip()
        if subtab not in ("domains", "strategies", "policies", "facilities"):
            subtab = "domains"
        used_dom_codes = {d.theme_code for d in context["spec_domains"]}
        context["subtab"] = subtab
        context["used_domain_codes"] = used_dom_codes
        context["available_domain_codes"] = [str(i) for i in range(10) if str(i) not in used_dom_codes]
        return render(request, "program_specs/portal/step2_setup.html", context)

    if step == 3:
        ref_tab = (request.GET.get("tab") or "programs").strip()
        if ref_tab not in ("programs", "nars", "bodies"):
            ref_tab = "programs"
        context["ref_tab"] = ref_tab
        context["ref_course_type_choices"] = RefCourse.CourseTypes.choices
        context["annex1_rich_html"] = sanitize_rich_html(spec.annex1_rich_content)
        return render(request, "program_specs/portal/step3_references.html", context)

    if step == 4:
        subtab = (request.GET.get("tab") or "pos").strip()
        if subtab not in ("pos", "pilos", "matrix", "strategies", "gas"):
            subtab = "pos"
        context["subtab"] = subtab

        obj_al_list = context.get("obj_alignments", [])
        pilo_al_list = context.get("pilo_alignments", [])
        context["draft_po_pilo_rows"] = context["pilo_po_matrix"]
        context["draft_pilo_strategy_rows"] = context["pilo_strategy_rows"]
        context["draft_ga_pilo_rows"] = context["ga_pilo_matrix"]
        context["draft_gs_count"] = len(context.get("grad_specifications", []))

        domain_buckets = []
        for d_code, d_label in SpecPILOsType.choices:
            items = [it for it in pilo_al_list if it.domain_code == d_code]
            domain_buckets.append(
                {"code": d_code, "label": d_label, "items": items, "count": len(items)}
            )
        context["pilo_domain_buckets"] = domain_buckets

        ref_obj_groups = context.get("ref_objectives_grouped", [])
        for olm in obj_al_list:
            linked_objs = list(olm.reference_Objective_id.all())
            olm.linked_ref_obj_ids = {ro.pk for ro in linked_objs}
            objs_by_ref: dict[int, list] = {}
            for ro in linked_objs:
                objs_by_ref.setdefault(ro.reference_program_id_id, []).append(ro)
            olm.ref_cells = [objs_by_ref.get(grp["ref"].pk, []) for grp in ref_obj_groups]

        ref_lo_groups = context.get("ref_outcomes_grouped", [])
        for lol in pilo_al_list:
            linked_los = list(lol.course_id.all())
            lol.linked_ref_lo_ids = {lo.pk for lo in linked_los}
            los_by_ref: dict[int, list] = {}
            for lo in linked_los:
                los_by_ref.setdefault(lo.reference_program_id_id, []).append(lo)
            lol.ref_cells = [los_by_ref.get(grp["ref"].pk, []) for grp in ref_lo_groups]

        return render(request, "program_specs/portal/step4_outcomes.html", context)

    if step == 5:
        subtab = (request.GET.get("tab") or "courses").strip()
        if subtab not in ("courses", "plan", "cmap"):
            subtab = "courses"
        context["subtab"] = subtab
        context["draft_curriculum_rows"] = context["curriculum_matrix_rows"]
        context["draft_pilo_summary"] = context["curriculum_pilo_summary"]
        context["elective_plan_slots"] = [
            cl
            for cl in context.get("course_alignments", [])
            if cl.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT
        ]
        ref_crs_groups = context.get("ref_courses_grouped", [])
        for cl in context.get("course_alignments", []):
            linked_rcs = list(cl.course_id.all())
            cl.linked_ref_course_ids = {rc.pk for rc in linked_rcs}
            rcs_by_ref: dict[int, list] = {}
            for rc in linked_rcs:
                rcs_by_ref.setdefault(rc.reference_program_id_id, []).append(rc)
            cl.ref_cells = [rcs_by_ref.get(grp["ref"].pk, []) for grp in ref_crs_groups]
        return render(request, "program_specs/portal/step5_curriculum.html", context)

    # المرحلة 6: المراجعة والاعتماد والتصدير
    annexes_list = [
        {
            "index_num": f"{idx:02d}",
            "key": key,
            "title_ar": re.sub(r"^ملحق\s*\([^)]+\)\s*:\s*", "", title_ar).strip(),
            "title_en": re.sub(r"^Annex\s*\([^)]+\)\s*:\s*", "", title_en, flags=re.IGNORECASE).strip(),
            "filename": filename,
            "is_landscape": is_land,
            "preview_url": f"{reverse('print_program_annexes', args=[spec.pk])}?annex={key}",
            "docx_url": reverse("export_single_annex", args=[spec.pk, key]),
        }
        for idx, (key, title_ar, title_en, filename, is_land) in enumerate(ANNEX_CATALOG_META, start=1)
    ]
    context["annexes_list"] = annexes_list
    context["audit_logs"] = list(
        WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id=spec.pk,
        ).select_related("actor")[:10]
    )
    return render(request, "program_specs/portal/step6_review_export.html", context)


# ==============================================================================
# 3. نقاط الحفظ الفوري بالخلفية (AJAX JSON Endpoints — معزولة 100% داخل program_specs)
# ==============================================================================


def _parse_json_body(request) -> dict:
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return request.POST.dict()


def _require_step_unlocked_json(request, spec: ProgramSpecification, required_step: int):
    if not can_edit_spec(request.user, spec):
        return JsonResponse(
            {"ok": False, "error": "الوثيقة مقفلة حالياً ولا يمكن تعديلها في هذه المرحلة."},
            status=403,
        )
    wf = _evaluate_workflow_progress(spec)
    if not wf["steps"][required_step]["unlocked"]:
        return JsonResponse(
            {"ok": False, "error": wf["steps"][required_step]["lock_reason"]},
            status=403,
        )
    return None


@login_required
@require_POST
def api_resolve_reviewer_note(request, spec_id: int):
    """تأكيد الموصّف لمعالجة ملاحظة المراجع (AJAX toggle is_resolved)."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    if not can_edit_spec(request.user, spec):
        return JsonResponse(
            {"ok": False, "error": "لا يمكن تعديل حالة الملاحظات والوثيقة مقفلة."},
            status=403,
        )

    payload = _parse_json_body(request)
    note_id = _parse_positive_int_or_none(payload.get("note_id"))
    if note_id is None:
        return JsonResponse({"ok": False, "error": "معرّف الملاحظة غير صالح."}, status=400)

    note = ReviewerNote.objects.filter(pk=note_id, program_specification=spec).first()
    if note is None:
        return JsonResponse({"ok": False, "error": "الملاحظة غير موجودة في هذه الوثيقة."}, status=404)

    if "resolved" in payload:
        new_state = bool(payload.get("resolved"))
    else:
        new_state = not note.is_resolved

    note.is_resolved = new_state
    note.resolved_by = request.user if new_state else None
    note.resolved_at = timezone.now() if new_state else None
    note.updated_by = request.user
    note.save(update_fields=["is_resolved", "resolved_by", "resolved_at", "updated_by", "updated"])

    summary = get_spec_review_summary(spec)
    return JsonResponse(
        {
            "ok": True,
            "note_id": note.pk,
            "is_resolved": note.is_resolved,
            "open_issues_count": summary["open_issues_count"],
            "open_negative_count": summary["open_negative_count"],
            "resolved_count": summary["resolved_count"],
            "can_submit_to_reviewer": summary["open_issues_count"] == 0,
        }
    )


def _workflow_unlock_payload(spec: ProgramSpecification, current_step: int, audit: dict | None = None) -> dict:
    wf = _evaluate_workflow_progress(spec, audit)
    nxt = wf["steps"].get(current_step + 1)
    return {
        "current_step_done": wf["steps"][current_step]["done"],
        "workflow_next_unlocked": bool(nxt and nxt["unlocked"]),
        "workflow_next_step": nxt["num"] if nxt else None,
        "workflow_next_url": nxt["url"] if nxt else "",
        "workflow_next_lock_reason": nxt["lock_reason"] if nxt else "",
        "workflow_completed_count": wf["completed_count"],
        "step4_tabs_done": wf["step4_tabs_done"],
        "step5_tabs_done": wf["step5_tabs_done"],
    }


@login_required
@require_POST
def api_cycle_curriculum_cell(request, spec_id: int):
    """تبديل خلية خريطة المنهج (فارغ -> I -> P -> M/A) داخل إصدار التوصيف."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 5)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    cl_id = _parse_positive_int_or_none(payload.get("course_linking_id") or payload.get("course_id"))
    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    if cl_id is None or lol_id is None:
        return JsonResponse({"ok": False, "error": "معرّف المقرر أو مخرج التعلم غير صالح."}, status=400)

    cl = CoursesLinking.objects.filter(pk=cl_id, program_specification_id=spec).first()
    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not cl or not lol:
        return JsonResponse(
            {"ok": False, "error": "المقرر أو مخرج التعلم غير موجود في هذا الإصدار"}, status=404
        )

    existing_cells = list(
        MappingPILOsWithCourse.objects.filter(
            courses_linking_id=cl, learning_outcomes_linking_id=lol
        ).order_by("pk")
    )
    current_code = normalize_coverage_code(existing_cells[0].level) if existing_cells else ""
    requested_level = (payload.get("level") or "").strip().upper()
    if "level" in payload:
        if requested_level in ("I", "P", "M/A"):
            next_code = requested_level
        elif requested_level == "M":
            next_code = "P"
        elif requested_level in ("A", "MA"):
            next_code = "M/A"
        else:
            next_code = ""
    else:
        cycle_order = {"": "I", "I": "P", "P": "M/A", "M/A": ""}
        next_code = cycle_order.get(current_code, "I")

    with transaction.atomic():
        if not next_code:
            MappingPILOsWithCourse.objects.filter(
                courses_linking_id=cl, learning_outcomes_linking_id=lol
            ).delete()
        else:
            db_level = COVERAGE_INPUT_MAP[next_code]
            if existing_cells:
                primary = existing_cells[0]
                if len(existing_cells) > 1:
                    MappingPILOsWithCourse.objects.filter(
                        pk__in=[c.pk for c in existing_cells[1:]]
                    ).delete()
                primary.level = db_level
                primary.updated_by = request.user
                primary.save(update_fields=["level", "updated_by", "updated"])
            else:
                MappingPILOsWithCourse.objects.create(
                    courses_linking_id=cl,
                    learning_outcomes_linking_id=lol,
                    course=None,
                    pilo=None,
                    level=db_level,
                    created_by=request.user,
                    updated_by=request.user,
                )

    lol_cells = list(
        MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id=lol,
            courses_linking_id__program_specification_id=spec,
        )
    )
    counts = {"I": 0, "P": 0, "MA": 0, "M": 0, "A": 0}
    for m in lol_cells:
        c = normalize_coverage_code(m.level)
        if c == "I":
            counts["I"] += 1
        elif c == "P":
            counts["P"] += 1
            counts["M"] += 1
        elif c == "M/A":
            counts["MA"] += 1
            counts["A"] += 1

    audit = audit_program_validation_gates(spec)
    gate4 = next((g for g in audit["gates"] if g["id"] == 4), None)

    return JsonResponse(
        {
            "ok": True,
            "course_id": cl.pk,
            "course_linking_id": cl.pk,
            "pilo_id": lol.pk,
            "lol_id": lol.pk,
            "pilo_code": lol.plo_code,
            "code": next_code,
            "pilo_counts": counts,
            "has_advanced": counts["MA"] > 0,
            "gate4_passed": gate4["passed"] if gate4 else False,
            "gates_passed_count": audit["summary"]["passed_count"],
            "completion_percent": audit["summary"]["completion_percent"],
            **_workflow_unlock_payload(spec, 5, audit),
        }
    )


@login_required
@require_POST
def api_toggle_po_pilo(request, spec_id: int):
    """تبديل ارتباط هدف البرنامج (PO) بمخرج التعلم (PILO)."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 4)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    olm_id = _parse_positive_int_or_none(payload.get("olm_id") or payload.get("po_id"))
    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    if olm_id is None or lol_id is None:
        return JsonResponse({"ok": False, "error": "معرّف الهدف أو مخرج التعلم غير صالح."}, status=400)

    olm = ObjectivesLinkingMapping.objects.filter(pk=olm_id, program_specification_id=spec).first()
    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not olm or not lol:
        return JsonResponse({"ok": False, "error": "العنصر غير موجود في هذا الإصدار"}, status=404)

    if olm.learning_outcomes_linking_id.filter(pk=lol.pk).exists():
        olm.learning_outcomes_linking_id.remove(lol)
        mapped = False
    else:
        olm.learning_outcomes_linking_id.add(lol)
        mapped = True

    audit = audit_program_validation_gates(spec)
    gate3 = next((g for g in audit["gates"] if g["id"] == 3), None)

    return JsonResponse(
        {
            "ok": True,
            "olm_id": olm.pk,
            "lol_id": lol.pk,
            "mapped": mapped,
            "po_covered": olm.learning_outcomes_linking_id.exists(),
            "gate3_passed": gate3["passed"] if gate3 else False,
            "gates_passed_count": audit["summary"]["passed_count"],
            "completion_percent": audit["summary"]["completion_percent"],
            **_workflow_unlock_payload(spec, 4, audit),
        }
    )


@login_required
@require_POST
def api_toggle_pilo_strategy(request, spec_id: int):
    """تبديل ربط طريقة تدريس أو تقييم بمخرج التعلم."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 4)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    strat_id = _parse_positive_int_or_none(payload.get("strategy_id"))
    if lol_id is None or strat_id is None:
        return JsonResponse({"ok": False, "error": "معرّف المخرج أو الاستراتيجية غير صالح."}, status=400)

    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not lol:
        return JsonResponse({"ok": False, "error": "المخرج غير موجود في هذا الإصدار"}, status=404)

    kind = (payload.get("kind") or "teaching").strip()

    alignment, _ = PILOStrategyAlignment.objects.get_or_create(
        program_specification=spec,
        pilo_linking=lol,
        defaults={"created_by": request.user, "updated_by": request.user},
    )

    if kind == "assessment":
        strat = SpecAssessmentStrategy.objects.filter(
            pk=strat_id, program_specification=spec
        ).first()
        if strat is None:
            return JsonResponse({"ok": False, "error": "استراتيجية التقييم غير موجودة في هذا الإصدار."}, status=404)
        if alignment.spec_assessment_strategies.filter(pk=strat.pk).exists():
            alignment.spec_assessment_strategies.remove(strat)
            checked = False
        else:
            alignment.spec_assessment_strategies.add(strat)
            checked = True
    else:
        strat = SpecTeachingStrategy.objects.filter(
            pk=strat_id, program_specification=spec
        ).first()
        if strat is None:
            return JsonResponse({"ok": False, "error": "استراتيجية التدريس غير موجودة في هذا الإصدار."}, status=404)
        if alignment.spec_teaching_strategies.filter(pk=strat.pk).exists():
            alignment.spec_teaching_strategies.remove(strat)
            checked = False
        else:
            alignment.spec_teaching_strategies.add(strat)
            checked = True

    return JsonResponse(
        {
            "ok": True,
            "lol_id": lol.pk,
            "kind": kind,
            "strategy_id": strat.pk,
            "checked": checked,
            **_workflow_unlock_payload(spec, 4),
        }
    )


@login_required
@require_POST
def api_toggle_ga_pilo(request, spec_id: int):
    """تبديل ربط سمة الخريج بمخرج التعلم."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 4)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    gs_id = _parse_positive_int_or_none(payload.get("gs_id") or payload.get("ga_id"))
    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    if gs_id is None or lol_id is None:
        return JsonResponse({"ok": False, "error": "معرّف سمة الخريج أو مخرج التعلم غير صالح."}, status=400)

    gs = GraduateSpecification.objects.filter(pk=gs_id, program_specification_id=spec).first()
    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not gs or not lol:
        return JsonResponse({"ok": False, "error": "العنصر غير موجود في هذا الإصدار"}, status=404)

    if gs.learning_outcomes_linking_id.filter(pk=lol.pk).exists():
        gs.learning_outcomes_linking_id.remove(lol)
        mapped = False
    else:
        gs.learning_outcomes_linking_id.add(lol)
        mapped = True

    return JsonResponse(
        {
            "ok": True,
            "gs_id": gs.pk,
            "lol_id": lol.pk,
            "mapped": mapped,
            **_workflow_unlock_payload(spec, 4),
        }
    )


@login_required
@require_POST
def api_toggle_ref_link(request, spec_id: int):
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    payload = _parse_json_body(request)
    kind = (payload.get("kind") or "").strip()
    mapping_id = _parse_positive_int_or_none(payload.get("mapping_id"))
    ref_item_id = _parse_positive_int_or_none(payload.get("ref_item_id"))
    if kind not in ("po_ref", "pilo_ref", "course_ref"):
        return JsonResponse({"ok": False, "error": "نوع ربط غير معروف"}, status=400)
    if mapping_id is None or ref_item_id is None:
        return JsonResponse({"ok": False, "error": "معرّفات الربط غير صالحة."}, status=400)

    if kind == "po_ref":
        blocked = _require_step_unlocked_json(request, spec, 4)
        if blocked:
            return blocked
        olm = ObjectivesLinkingMapping.objects.filter(
            pk=mapping_id, program_specification_id=spec
        ).first()
        ro = ReferenceObjective.objects.filter(
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        ).first()
        if olm is None or ro is None:
            return JsonResponse({"ok": False, "error": "الهدف أو الهدف المرجعي غير موجود في هذا الإصدار."}, status=404)
        if olm.reference_Objective_id.filter(pk=ro.pk).exists():
            olm.reference_Objective_id.remove(ro)
            checked = False
        else:
            olm.reference_Objective_id.add(ro)
            checked = True
        used_map = get_consumed_reference_maps(spec)["used_ref_obj_map"]
        total_pool = ReferenceObjective.objects.filter(
            reference_program_id__program_specification_id=spec
        ).count()
        used_in = used_map.get(ro.pk, [])
        return JsonResponse(
            {
                "ok": True,
                "checked": checked,
                "linked_count": olm.reference_Objective_id.count(),
                "ref_item_id": ro.pk,
                "is_consumed": bool(used_in),
                "used_in": used_in,
                "pool_used": len(used_map),
                "pool_available": max(0, total_pool - len(used_map)),
            }
        )

    if kind == "pilo_ref":
        blocked = _require_step_unlocked_json(request, spec, 4)
        if blocked:
            return blocked
        lol = LearningOutcomesLinkingMapping.objects.filter(
            pk=mapping_id, program_specification_id=spec
        ).first()
        lo = LearningOutcomes.objects.filter(
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        ).first()
        if lol is None or lo is None:
            return JsonResponse({"ok": False, "error": "المخرج أو المخرج المرجعي غير موجود في هذا الإصدار."}, status=404)
        if lol.course_id.filter(pk=lo.pk).exists():
            lol.course_id.remove(lo)
            checked = False
        else:
            lol.course_id.add(lo)
            checked = True
        used_map = get_consumed_reference_maps(spec)["used_ref_lo_map"]
        total_pool = LearningOutcomes.objects.filter(
            reference_program_id__program_specification_id=spec
        ).count()
        used_in = used_map.get(lo.pk, [])
        return JsonResponse(
            {
                "ok": True,
                "checked": checked,
                "linked_count": lol.course_id.count(),
                "ref_item_id": lo.pk,
                "is_consumed": bool(used_in),
                "used_in": used_in,
                "pool_used": len(used_map),
                "pool_available": max(0, total_pool - len(used_map)),
            }
        )

    if kind == "course_ref":
        blocked = _require_step_unlocked_json(request, spec, 5)
        if blocked:
            return blocked
        cl = CoursesLinking.objects.filter(
            pk=mapping_id, program_specification_id=spec
        ).first()
        rc = RefCourse.objects.filter(
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        ).first()
        if cl is None or rc is None:
            return JsonResponse({"ok": False, "error": "المقرر أو المقرر المرجعي غير موجود في هذا الإصدار."}, status=404)
        if cl.course_id.filter(pk=rc.pk).exists():
            cl.course_id.remove(rc)
            checked = False
        else:
            cl.course_id.add(rc)
            checked = True
        used_map = get_consumed_reference_maps(spec)["used_ref_course_map"]
        total_pool = RefCourse.objects.filter(
            reference_program_id__program_specification_id=spec
        ).count()
        used_in = used_map.get(rc.pk, [])
        return JsonResponse(
            {
                "ok": True,
                "checked": checked,
                "linked_count": cl.course_id.count(),
                "ref_item_id": rc.pk,
                "is_consumed": bool(used_in),
                "used_in": used_in,
                "pool_used": len(used_map),
                "pool_available": max(0, total_pool - len(used_map)),
            }
        )

    return JsonResponse({"ok": False, "error": "نوع ربط غير معروف"}, status=400)


@login_required
@require_POST
def api_upload_annex_image(request, spec_id: int):
    """رفع صورة من المحرر النصي للتقرير المرجعي وحفظها محلياً."""
    import io
    from pathlib import Path
    import uuid
    from django.conf import settings
    from PIL import Image

    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 3)
    if blocked:
        return blocked
    uploaded = request.FILES.get("image")
    if not uploaded:
        return JsonResponse({"ok": False, "error": "لم يتم إرفاق ملف صورة"}, status=400)
    if uploaded.size > 10 * 1024 * 1024:
        return JsonResponse(
            {"ok": False, "error": "حجم الصورة يتجاوز الحد المسموح (10 ميجابايت)"}, status=400
        )

    try:
        raw = uploaded.read()
        with Image.open(io.BytesIO(raw)) as img:
            fmt = img.format if img.format in ("PNG", "JPEG") else "PNG"
            ext = "jpg" if fmt == "JPEG" else "png"
            out_img = img
            if fmt == "JPEG" and img.mode != "RGB":
                out_img = img.convert("RGB")
            elif fmt == "PNG" and img.mode not in ("RGB", "RGBA", "L", "P"):
                out_img = img.convert("RGBA")

            target_dir = Path(settings.MEDIA_ROOT) / "annexes"
            target_dir.mkdir(parents=True, exist_ok=True)
            fname = f"spec{spec_id}_{uuid.uuid4().hex[:12]}.{ext}"
            out_img.save(target_dir / fname, format=fmt)
    except Exception:
        return JsonResponse({"ok": False, "error": "الملف المرفوع ليس صورة صالحة"}, status=400)

    media_prefix = "/" + settings.MEDIA_URL.strip("/") + "/"
    return JsonResponse({"ok": True, "url": f"{media_prefix}annexes/{fname}"})
