"""
البوابة التفاعلية المبسطة لإعداد ومواءمة وثائق توصيف البرامج الأكاديمية (app2).
تطبق سياسة العزل الأكاديمي النظيف:
- تسحب الهيكل والخطة الدراسية والاستراتيجيات من app1.
- تُحفظ كافة صياغات ومواءمات (POs، PILOs، GAs، وخريطة المنهج I/M/A) كمسودة داخل app2.
- لا تُرحّل الصيغة النهائية إلى السجل الأكاديمي الرسمي للبرنامج إلا عند الاعتماد الرسمي في الخطوة 5.
"""

from __future__ import annotations

import datetime
import json
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import models, transaction
from django.db.models import ProtectedError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from academic_structure.models import (
    AcademicProgram,
    AssessmentStrategy,
    Course as ProgramCourse,
    Domain as ProgramDomain,
    ProgramObjective,
    ProgramPILOs,
    StudyPlan,
    TeachingStrategy,
)
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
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
)
from program_specs.services.alignment_helpers import (
    COVERAGE_INPUT_MAP,
    enrich_program_spec_context,
    normalize_coverage_code,
    sync_program_spec_alignments,
)
from program_specs.services.annexes_docx import ANNEX_CATALOG_META
from core.context_processors import get_ssot_context
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile, WorkflowAuditLog
from core.services import (
    audit_program_validation_gates,
    promote_program_specification,
    validate_program_specification,
)


# ==============================================================================
# دوال مساعدة لتنظيف اللصق الجماعي وبناء مصفوفات المسودة المعزولة في app2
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
    theory = 3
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


def _resolve_actor_staff(user) -> AcademicStaff | None:
    if not user or not user.is_authenticated:
        return None
    return getattr(user, "academic_staff", None)


def _domain_code_for_lol(lol: LearningOutcomesLinkingMapping) -> str:
    val = (lol.pilos_type or "").strip().upper()
    if val in ("A", "B", "C", "D"):
        return val
    if lol.plo_code and lol.plo_code[:1].upper() in ("A", "B", "C", "D"):
        return lol.plo_code[:1].upper()
    return "A"


def _build_draft_step3_matrices(spec: ProgramSpecification, program: AcademicProgram, obj_alignments, pilo_alignments):
    """بناء مصفوفات الخطوة 3 اعتماداً على سجلات مسودة التوصيف في app2 دون المساس بـ app1."""
    # 1. مصفوفة PO x PILO داخل مسودة app2
    olm_lol_map: dict[int, set[int]] = {}
    app1_po_pilos_fallback: dict[int, set[int]] = {}
    for olm in obj_alignments:
        linked_ids = {l.pk for l in olm.learning_outcomes_linking_id.all()}
        olm_lol_map[olm.pk] = linked_ids
        if not linked_ids and olm.program_objective_id:
            app1_po_pilos_fallback[olm.pk] = set(
                olm.program_objective.pilos.values_list("pk", flat=True)
            )

    draft_po_pilo_rows = []
    for lol in pilo_alignments:
        cells = []
        for olm in obj_alignments:
            checked = lol.pk in olm_lol_map.get(olm.pk, set())
            if not checked and lol.program_pilo_id and olm.pk in app1_po_pilos_fallback:
                checked = lol.program_pilo_id in app1_po_pilos_fallback[olm.pk]
            cells.append(
                {
                    "olm": olm,
                    "olm_id": olm.pk,
                    "checked": checked,
                }
            )
        draft_po_pilo_rows.append({"lol": lol, "cells": cells})

    # 2. استراتيجيات التدريس والتقييم لكل مخرج في مسودة app2
    teaching_strategies = list(
        TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    assessment_strategies = list(
        AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    strat_als = list(
        PILOStrategyAlignment.objects.filter(program_specification=spec).prefetch_related(
            "teaching_strategies", "assessment_strategies"
        )
    )
    al_by_lol_id = {a.pilo_linking_id: a for a in strat_als if a.pilo_linking_id}
    al_by_pilo_id = {a.pilo_id: a for a in strat_als if a.pilo_id}

    draft_pilo_strategy_rows = []
    for lol in pilo_alignments:
        al = al_by_lol_id.get(lol.pk) or (
            al_by_pilo_id.get(lol.program_pilo_id) if lol.program_pilo_id else None
        )
        t_ids = {t.pk for t in al.teaching_strategies.all()} if al else set()
        a_ids = {a.pk for a in al.assessment_strategies.all()} if al else set()
        draft_pilo_strategy_rows.append(
            {
                "lol": lol,
                "teaching_cells": [
                    {"strategy": ts, "checked": ts.pk in t_ids} for ts in teaching_strategies
                ],
                "assessment_cells": [
                    {"strategy": as_, "checked": as_.pk in a_ids} for as_ in assessment_strategies
                ],
            }
        )

    # 3. مواصفات الخريج (GraduateSpecification) ومصفوفة ارتباطها بمخرجات مسودة app2
    gs_list = list(
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .select_related("graduate_attribute")
        .prefetch_related("learning_outcomes_linking_id", "pilos")
        .order_by("order", "pk")
    )
    draft_ga_pilo_rows = []
    for idx, gs in enumerate(gs_list, start=1):
        linked_lol_ids = {l.pk for l in gs.learning_outcomes_linking_id.all()}
        linked_app1_pilo_ids = (
            {p.pk for p in gs.pilos.all()} if not linked_lol_ids else set()
        )
        code_lbl = (
            gs.graduate_attribute.attribute_code
            if gs.graduate_attribute_id and gs.graduate_attribute
            else f"GA{idx}"
        )
        cells = []
        for lol in pilo_alignments:
            checked = lol.pk in linked_lol_ids or (
                bool(lol.program_pilo_id) and lol.program_pilo_id in linked_app1_pilo_ids
            )
            cells.append({"lol": lol, "lol_id": lol.pk, "checked": checked})
        draft_ga_pilo_rows.append(
            {
                "gs": gs,
                "code": code_lbl,
                "cells": cells,
            }
        )

    return {
        "draft_po_pilo_rows": draft_po_pilo_rows,
        "draft_pilo_strategy_rows": draft_pilo_strategy_rows,
        "draft_ga_pilo_rows": draft_ga_pilo_rows,
        "draft_gs_count": len(gs_list),
    }


def _build_draft_curriculum_matrix(spec: ProgramSpecification, expanded_offerings, pilo_alignments):
    """بناء خريطة المنهج في الخطوة 4 اعتماداً على مخرجات مسودة التوصيف في app2."""
    lol_ids = [lol.pk for lol in pilo_alignments]
    app1_pilo_ids = [lol.program_pilo_id for lol in pilo_alignments if lol.program_pilo_id]
    course_ids = [off.course_id for off in expanded_offerings if off.course_id]

    all_cells = list(
        MappingPILOsWithCourse.objects.filter(course_id__in=course_ids)
        .filter(
            models.Q(learning_outcomes_linking_id__in=lol_ids)
            | (
                models.Q(
                    pilo_id__in=app1_pilo_ids,
                    learning_outcomes_linking_id__isnull=True,
                )
                if app1_pilo_ids
                else models.Q(pk__in=[])
            )
        )
        .select_related("courses_linking_id")
    )

    by_course_lol: dict[tuple[int, int], str] = {}
    by_course_pilo_fallback: dict[tuple[int, int], str] = {}
    for cell in all_cells:
        code = normalize_coverage_code(cell.level)
        if not code:
            continue
        if cell.learning_outcomes_linking_id_id:
            by_course_lol[(cell.course_id, cell.learning_outcomes_linking_id_id)] = code
        elif cell.pilo_id:
            by_course_pilo_fallback[(cell.course_id, cell.pilo_id)] = code

    summary_by_lol = {
        lol.pk: {"lol": lol, "I": 0, "M": 0, "A": 0, "total": 0, "has_advanced": False}
        for lol in pilo_alignments
    }

    rows = []
    for off in expanded_offerings:
        cells = []
        for lol in pilo_alignments:
            code = by_course_lol.get((off.course_id, lol.pk), "")
            if not code and lol.program_pilo_id:
                code = by_course_pilo_fallback.get((off.course_id, lol.program_pilo_id), "")
            if code in ("I", "M", "A"):
                bucket = summary_by_lol[lol.pk]
                bucket[code] += 1
                bucket["total"] += 1
                if code == "A":
                    bucket["has_advanced"] = True
            cells.append(
                {
                    "lol": lol,
                    "lol_id": lol.pk,
                    "domain_code": _domain_code_for_lol(lol),
                    "code": code,
                }
            )
        rows.append({"offering": off, "course": off.course, "cells": cells})

    return {
        "draft_curriculum_rows": rows,
        "draft_pilo_summary": list(summary_by_lol.values()),
    }


def _build_wizard_steps_meta(spec: ProgramSpecification, audit: dict, current_step: int) -> list[dict]:
    gates_by_id = {g["id"]: g for g in audit.get("gates", [])}
    has_identity = bool(
        (spec.mission or spec.academic_program_id.mission)
        and (spec.introduction or spec.specification_text)
    )
    refs_count = ReferenceProgram.objects.filter(program_specification_id=spec).count()
    g1_ok = gates_by_id.get(1, {}).get("passed", False)
    g2_ok = gates_by_id.get(2, {}).get("passed", False)
    g3_ok = gates_by_id.get(3, {}).get("passed", False)
    g4_ok = gates_by_id.get(4, {}).get("passed", False)
    all_ok = audit["summary"]["is_all_passed"]

    return [
        {
            "num": 1,
            "title": "بيانات الوثيقة والمتطلبات",
            "subtitle": "الهوية، الرسالة، المشروع، واللجنة",
            "done": has_identity,
            "active": current_step == 1,
            "url": reverse("program_specs:wizard_step", args=[spec.pk, 1]),
        },
        {
            "num": 2,
            "title": "المرجعيات المقارنة",
            "subtitle": f"الجامعات، NARS، وABET ({refs_count})",
            "done": refs_count > 0,
            "active": current_step == 2,
            "url": reverse("program_specs:wizard_step", args=[spec.pk, 2]),
        },
        {
            "num": 3,
            "title": "الأهداف والمخرجات والسمات",
            "subtitle": "POs، PILOs، الاستراتيجيات، وGAs",
            "done": bool(g1_ok and g2_ok and g3_ok),
            "active": current_step == 3,
            "url": reverse("program_specs:wizard_step", args=[spec.pk, 3]),
        },
        {
            "num": 4,
            "title": "خريطة المنهج والمقررات",
            "subtitle": "تسكين I / M / A ومقارنة المقررات",
            "done": bool(g4_ok),
            "active": current_step == 4,
            "url": reverse("program_specs:wizard_step", args=[spec.pk, 4]),
        },
        {
            "num": 5,
            "title": "بوابات الجودة والملاحق",
            "subtitle": "الاعتماد والترحيل للسجل الأكاديمي والطباعة",
            "done": bool(all_ok and spec.status == ApprovalStatus.APPROVED),
            "active": current_step == 5,
            "url": reverse("program_specs:wizard_step", args=[spec.pk, 5]),
        },
    ]


# ==============================================================================
# 1. بوابة وثائق توصيف البرامج (app2 Dashboard) وإنشاء إصدار جديد
# ==============================================================================


@login_required
def dashboard_view(request):
    programs = list(
        AcademicProgram.objects.select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
        ).order_by("order", "program_code", "pk")
    )

    specs_by_prog: dict[int, list[ProgramSpecification]] = {}
    for sp in (
        ProgramSpecification.objects.select_related("academic_program_id")
        .order_by("-is_active", "-version_number", "-pk")
    ):
        specs_by_prog.setdefault(sp.academic_program_id_id, []).append(sp)

    plans_by_prog: dict[int, StudyPlan] = {}
    for pl in StudyPlan.objects.order_by("-is_active", "-pk"):
        plans_by_prog.setdefault(pl.academic_program_id_id, pl)

    program_cards = []
    total_specs = 0
    approved_specs = 0

    for prog in programs:
        prog_specs = specs_by_prog.get(prog.pk, [])
        total_specs += len(prog_specs)
        primary_spec = prog_specs[0] if prog_specs else None
        audit = audit_program_validation_gates(primary_spec) if primary_spec else None
        if primary_spec and primary_spec.status == ApprovalStatus.APPROVED:
            approved_specs += 1

        dept = prog.academic_unit_id
        faculty = dept.parent_unit_id if dept else None
        program_cards.append(
            {
                "program": prog,
                "department": dept,
                "faculty": faculty,
                "active_plan": plans_by_prog.get(prog.pk),
                "primary_spec": primary_spec,
                "all_specs": prog_specs,
                "audit": audit,
            }
        )

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "program_specs",
            "program_cards": program_cards,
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
def create_spec_version_view(request, program_id: int):
    """إنشاء وثيقة توصيف جديدة أو إصدار تحديث مسودة مستقل دون المساس بسجل app1 المعتمد."""
    program = get_object_or_404(
        AcademicProgram.objects.select_related("academic_unit_id"), pk=program_id
    )
    latest_spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-version_number", "-pk")
        .first()
    )
    has_active = ProgramSpecification.objects.filter(
        academic_program_id=program, is_active=True
    ).exists()
    inst = InstitutionProfile.get_active()
    default_year = (
        (inst.active_academic_year if inst and inst.active_academic_year else "")
        or "2025/2026"
    )
    next_version = (latest_spec.version_number + 1) if latest_spec else 1

    with transaction.atomic():
        new_spec = ProgramSpecification.objects.create(
            academic_program_id=program,
            version_number=next_version,
            academic_year=(latest_spec.academic_year if latest_spec else default_year) or default_year,
            status=ApprovalStatus.DRAFT,
            is_active=not has_active,
            degree_type=(
                latest_spec.degree_type
                if latest_spec
                else ProgramSpecification.DegreeTypes.BACHELORS_DEGREE
            ),
            program_type=(latest_spec.program_type if latest_spec else "Single / Independent"),
            study_system=(
                latest_spec.study_system
                if latest_spec
                else ProgramSpecification.StudySystems.SEMESTER
            ),
            attendance_system=(
                latest_spec.attendance_system
                if latest_spec
                else ProgramSpecification.AttendanceSystems.COMPLUSORY
            ),
            responsible_unit=(
                latest_spec.responsible_unit
                if latest_spec and latest_spec.responsible_unit
                else (program.academic_unit_id.arabic_name if program.academic_unit_id else "")
            ),
            duration_semesters=(
                latest_spec.duration_semesters
                if latest_spec and latest_spec.duration_semesters
                else (program.duration_years or 4) * 2
            ),
            study_duration=(
                latest_spec.study_duration
                if latest_spec and latest_spec.study_duration
                else f"{program.duration_years or 4} سنوات"
            ),
            language_of_instruction=(
                latest_spec.language_of_instruction
                if latest_spec and latest_spec.language_of_instruction
                else "اللغة العربية واللغة الإنجليزية"
            ),
            place_implementation=(
                latest_spec.place_implementation
                if latest_spec and latest_spec.place_implementation
                else "الحرم الجامعي"
            ),
            introduction=latest_spec.introduction if latest_spec else "",
            mission=(
                latest_spec.mission
                if latest_spec and latest_spec.mission
                else (program.mission or "")
            ),
            promising_jobs=latest_spec.promising_jobs if latest_spec else "",
            admission_qualifications=latest_spec.admission_qualifications if latest_spec else "",
            graduation_requirements=latest_spec.graduation_requirements if latest_spec else "",
            training_assessment=latest_spec.training_assessment if latest_spec else "",
            specification_text=latest_spec.specification_text if latest_spec else "",
            prepared_by=latest_spec.prepared_by if latest_spec else "",
            created_by=request.user,
            updated_by=request.user,
        )
        if latest_spec and latest_spec.preparation_team.exists():
            new_spec.preparation_team.set(latest_spec.preparation_team.all())
        if latest_spec:
            for pi in latest_spec.project_assessment_items.all():
                ProjectAssessmentItem.objects.create(
                    program_specification=new_spec,
                    item_title=pi.item_title,
                    marks_distribution=pi.marks_distribution,
                    display_order=pi.display_order,
                    created_by=request.user,
                    updated_by=request.user,
                )

        sync_program_spec_alignments(new_spec, user=request.user)

    messages.success(
        request,
        f"تم إنشاء مسودة توصيف البرنامج ({program.program_name} — الإصدار v{new_spec.version_number}) وسحب بيانات الهيكل والخطة الدراسية بنجاح.",
    )
    return redirect("program_specs:wizard_step", spec_id=new_spec.pk, step=1)


# ==============================================================================
# 2. المعالج التفاعلي المرن (الخطوات 1 إلى 5) مع عزل المسودة قبل الترحيل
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
            academic_unit=program.academic_unit_id,
            created_by=request.user,
            updated_by=request.user,
        )
        spec.preparation_team.add(member)
        messages.success(
            request, f"تمت إضافة عضو اللجنة ({member.full_name}) وإدراجه في ملحق (19) بنجاح."
        )
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 1])}#committee-section")

    with transaction.atomic():
        spec.academic_year = (request.POST.get("academic_year") or "").strip() or spec.academic_year
        if request.POST.get("degree_type"):
            spec.degree_type = request.POST.get("degree_type")
        spec.program_type = (request.POST.get("program_type") or "").strip() or "Single / Independent"
        if request.POST.get("study_system"):
            spec.study_system = request.POST.get("study_system")
        if request.POST.get("attendance_system"):
            spec.attendance_system = request.POST.get("attendance_system")

        dur_sem = (request.POST.get("duration_semesters") or "").strip()
        if dur_sem.isdigit():
            spec.duration_semesters = int(dur_sem)

        spec.study_duration = (request.POST.get("study_duration") or "").strip()
        spec.language_of_instruction = (request.POST.get("language_of_instruction") or "").strip()
        spec.beginning_of_study_year = _parse_date_or_none(request.POST.get("beginning_of_study_year"))
        spec.responsible_unit = (request.POST.get("responsible_unit") or "").strip()
        spec.place_implementation = (request.POST.get("place_implementation") or "").strip()
        spec.participators = (request.POST.get("participators") or "").strip()

        spec.introduction = (request.POST.get("introduction") or "").strip()
        spec.mission = (request.POST.get("mission") or "").strip()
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
        spec.preparation_team.set(AcademicStaff.objects.filter(pk__in=team_ids))

        titles = request.POST.getlist("proj_item_title")
        marks = request.POST.getlist("proj_item_marks")
        ProjectAssessmentItem.objects.filter(program_specification=spec).delete()
        order_idx = 1
        for raw_t, raw_m in zip(titles, marks):
            t_clean = (raw_t or "").strip()
            m_str = (raw_m or "").strip()
            if not t_clean:
                continue
            try:
                m_val = max(0, min(100, int(float(m_str or 0))))
            except ValueError:
                m_val = 0
            ProjectAssessmentItem.objects.create(
                program_specification=spec,
                item_title=t_clean[:255],
                marks_distribution=m_val,
                display_order=order_idx,
                created_by=request.user,
                updated_by=request.user,
            )
            order_idx += 1

    messages.success(request, "تم حفظ بيانات مسودة الوثيقة ومشروع التخرج ولجنة الإعداد بنجاح.")
    if request.POST.get("go_next") == "1":
        return redirect("program_specs:wizard_step", spec_id=spec.pk, step=2)
    return redirect("program_specs:wizard_step", spec_id=spec.pk, step=1)


def _handle_step2_post(request, spec: ProgramSpecification):
    action = (request.POST.get("action") or "").strip()
    active_tab = (request.POST.get("ref_tab") or "programs").strip()
    if active_tab not in ("programs", "nars", "bodies"):
        active_tab = "programs"

    base_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 2])}?tab={active_tab}"

    if action == "add_reference":
        ref_type = (request.POST.get("reference_type") or active_tab).strip()
        if ref_type not in ("programs", "nars", "bodies"):
            ref_type = "programs"
        uni_name = (request.POST.get("university_name") or "").strip()
        body_name = (request.POST.get("program_accrediting_body") or "").strip()
        if not uni_name and not body_name:
            messages.warning(request, "يرجى إدخال اسم الجامعة أو اسم الهيئة/المعيار المرجعي.")
            return redirect(base_url)

        ch_raw = (request.POST.get("total_credit_hours") or "").strip()
        ch_val = int(ch_raw) if ch_raw.isdigit() else None

        ref = ReferenceProgram.objects.create(
            program_specification_id=spec,
            reference_type=ref_type,
            degree_type=(
                request.POST.get("degree_type")
                or spec.degree_type
                or ReferenceProgram.DegreeTypes.BACHELORS_DEGREE
            ),
            university_name=uni_name or body_name,
            program_accrediting_body=body_name or None,
            faculty=(request.POST.get("faculty") or "").strip() or None,
            department=(request.POST.get("department") or "").strip() or None,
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
            request, f"تمت إضافة المرجع ({ref}) بنجاح. يمكنك الآن إضافة أهدافه ومخرجاته."
        )
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 2])}?tab={ref_type}#ref-{ref.pk}")

    if action == "update_reference":
        ref = get_object_or_404(
            ReferenceProgram, pk=request.POST.get("ref_id"), program_specification_id=spec
        )
        ref.university_name = (request.POST.get("university_name") or "").strip() or ref.university_name
        ref.program_accrediting_body = (
            (request.POST.get("program_accrediting_body") or "").strip() or None
        )
        ref.faculty = (request.POST.get("faculty") or "").strip() or None
        ref.department = (request.POST.get("department") or "").strip() or None
        ref.country = (request.POST.get("country") or "").strip() or None
        ref.url = (request.POST.get("url") or "").strip() or None
        ch_raw = (request.POST.get("total_credit_hours") or "").strip()
        ref.total_credit_hours = int(ch_raw) if ch_raw.isdigit() else None
        ref.study_duration = (request.POST.get("study_duration") or "").strip() or None
        ref.study_system = (request.POST.get("study_system") or "").strip() or None
        ref.program_takeaways = (request.POST.get("program_takeaways") or "").strip() or None
        if request.POST.get("degree_type"):
            ref.degree_type = request.POST.get("degree_type")
        ref.updated_by = request.user
        ref.save()
        messages.success(request, f"تم تحديث بيانات المرجع ({ref}) بنجاح.")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_reference":
        ref = get_object_or_404(
            ReferenceProgram, pk=request.POST.get("ref_id"), program_specification_id=spec
        )
        title = str(ref)
        with transaction.atomic():
            ReferenceObjective.objects.filter(reference_program_id=ref).delete()
            LearningOutcomes.objects.filter(reference_program_id=ref).delete()
            RefCourse.objects.filter(reference_program_id=ref).delete()
            ref.delete()
        messages.success(request, f"تم حذف المرجع ({title}) وكافة بنوده المرتبطة.")
        return redirect(base_url)

    if action in ("add_ref_objectives", "bulk_paste_ref_objectives"):
        ref = get_object_or_404(
            ReferenceProgram, pk=request.POST.get("ref_id"), program_specification_id=spec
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
        ro = get_object_or_404(
            ReferenceObjective,
            pk=request.POST.get("item_id"),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = ro.reference_program_id_id
        ro.delete()
        messages.info(request, "تم حذف الهدف المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    if action in ("add_ref_outcomes", "bulk_paste_ref_outcomes"):
        ref = get_object_or_404(
            ReferenceProgram, pk=request.POST.get("ref_id"), program_specification_id=spec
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
        lo = get_object_or_404(
            LearningOutcomes,
            pk=request.POST.get("item_id"),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = lo.reference_program_id_id
        lo.delete()
        messages.info(request, "تم حذف المخرج المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    if action in ("add_ref_courses", "bulk_paste_ref_courses"):
        ref = get_object_or_404(
            ReferenceProgram, pk=request.POST.get("ref_id"), program_specification_id=spec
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
            th_str = (request.POST.get("theory_hours") or "3").strip()
            pr_str = (request.POST.get("practical_hours") or "0").strip()
            ctype = request.POST.get("courses_types") or RefCourse.CourseTypes.MANDATORY
            RefCourse.objects.create(
                reference_program_id=ref,
                course_name=single_name[:150],
                theory_hours=int(th_str) if th_str.isdigit() else 3,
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
        rc = get_object_or_404(
            RefCourse,
            pk=request.POST.get("item_id"),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = rc.reference_program_id_id
        rc.delete()
        messages.info(request, "تم حذف المقرر المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    return redirect(base_url)


def _handle_step3_post(request, spec: ProgramSpecification, program: AcademicProgram):
    """حفظ صياغات ومواءمات POs وPILOs وGAs في مسودة app2 فقط دون المساس بسجل app1 قبل الترحيل."""
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "pos").strip()
    if subtab not in ("pos", "pilos", "matrix", "strategies", "gas"):
        subtab = "pos"

    tab_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab={subtab}"

    if action == "save_po":
        mapping_id = (request.POST.get("mapping_id") or "").strip()
        code = (request.POST.get("objective_code") or "").strip()
        text = (request.POST.get("final_objective_version") or "").strip()
        if not text:
            messages.warning(request, "يرجى كتابة نص هدف البرنامج.")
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

            if "sync_ref_checkboxes" in request.POST:
                ref_ids = [
                    int(v) for v in request.POST.getlist("ref_objective_ids") if str(v).isdigit()
                ]
                valid_refs = ReferenceObjective.objects.filter(
                    pk__in=ref_ids, reference_program_id__program_specification_id=spec
                )
                olm.reference_Objective_id.set(valid_refs)

        messages.success(
            request,
            f"تم حفظ هدف البرنامج ({olm.objective_code}) في مسودة التوصيف (يُرحّل للسجل الأكاديمي عند الاعتماد في الخطوة 5).",
        )
        return redirect(f"{tab_url}#po-{olm.pk}")

    if action == "delete_po":
        olm = get_object_or_404(
            ObjectivesLinkingMapping, pk=request.POST.get("mapping_id"), program_specification_id=spec
        )
        code = olm.objective_code
        olm.delete()
        messages.info(request, f"تم حذف الهدف ({code}) من مسودة التوصيف.")
        return redirect(tab_url)

    if action == "save_pilo":
        mapping_id = (request.POST.get("mapping_id") or "").strip()
        domain = (request.POST.get("pilos_type") or "A").strip().upper()
        if domain not in ("A", "B", "C", "D"):
            domain = "A"
        code = (request.POST.get("plo_code") or "").strip().upper()
        text = (request.POST.get("final_version") or "").strip()
        if not text:
            messages.warning(request, "يرجى كتابة نص مخرج التعلم (PILO).")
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
                    "pilo": lol.program_pilo,
                    "created_by": request.user,
                    "updated_by": request.user,
                },
            )

            if "sync_ref_checkboxes" in request.POST:
                ref_lo_ids = [
                    int(v) for v in request.POST.getlist("ref_outcome_ids") if str(v).isdigit()
                ]
                valid_los = LearningOutcomes.objects.filter(
                    pk__in=ref_lo_ids, reference_program_id__program_specification_id=spec
                )
                lol.course_id.set(valid_los)

        messages.success(
            request,
            f"تم حفظ مخرج التعلم ({lol.plo_code}) في مسودة التوصيف (يُرحّل للسجل الأكاديمي عند الاعتماد في الخطوة 5).",
        )
        return redirect(f"{tab_url}#pilo-{lol.pk}")

    if action == "delete_pilo":
        lol = get_object_or_404(
            LearningOutcomesLinkingMapping,
            pk=request.POST.get("mapping_id"),
            program_specification_id=spec,
        )
        code = lol.plo_code
        try:
            with transaction.atomic():
                MappingPILOsWithCourse.objects.filter(learning_outcomes_linking_id=lol).delete()
                lol.delete()
            messages.info(request, f"تم حذف المخرج ({code}) من مسودة التوصيف.")
        except ProtectedError:
            messages.error(
                request,
                f"لا يمكن حذف المخرج ({code}) لارتباطه بمخرجات مقررات معتمدة.",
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
            AssessmentStrategy.objects.create(
                academic_program_id=program,
                assessment_strategy_name=sname[:150],
                assessment_strategy_description=sdesc,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة استراتيجية التقييم ({sname}) بنجاح.")
        else:
            TeachingStrategy.objects.create(
                academic_program_id=program,
                teaching_strategy_name=sname[:150],
                teaching_strategy_description=sdesc,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة استراتيجية التدريس ({sname}) بنجاح.")
        return redirect(tab_url)

    if action == "save_ga":
        gs_id = (request.POST.get("gs_id") or "").strip()
        title = (request.POST.get("title") or "").strip()
        desc = (request.POST.get("description") or "").strip()
        if not title:
            messages.warning(request, "يرجى إدخال عنوان سمة/مواصفة الخريج.")
            return redirect(tab_url)

        if gs_id.isdigit():
            gs = get_object_or_404(
                GraduateSpecification, pk=int(gs_id), program_specification_id=spec
            )
            gs.title = title[:150]
            gs.description = desc
            gs.updated_by = request.user
            gs.save()
        else:
            gs = GraduateSpecification.objects.create(
                program_specification_id=spec,
                title=title[:150],
                description=desc,
                created_by=request.user,
                updated_by=request.user,
            )

        messages.success(
            request,
            f"تم حفظ سمة الخريج ({gs.title}) في مسودة التوصيف (تُرحّل للسجل الأكاديمي عند الاعتماد في الخطوة 5).",
        )
        return redirect(tab_url)

    if action == "delete_ga":
        gs = get_object_or_404(
            GraduateSpecification, pk=request.POST.get("gs_id"), program_specification_id=spec
        )
        title = gs.title
        gs.delete()
        messages.info(request, f"تم حذف سمة الخريج ({title}) من مسودة التوصيف.")
        return redirect(tab_url)

    return redirect(tab_url)


def _handle_step4_post(request, spec: ProgramSpecification):
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "cmap").strip()
    if subtab not in ("cmap", "courses"):
        subtab = "cmap"

    tab_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 4])}?tab={subtab}"

    if action == "resync_study_plan_courses":
        stats = sync_program_spec_alignments(spec, user=request.user)
        messages.success(
            request,
            f"تم سحب وتحديث قائمة المقررات من الخطة الدراسية المعتمدة بنجاح (مقررات جديدة: {stats['course_linkings']}).",
        )
        return redirect(tab_url)

    if action == "save_course_linking":
        cl = get_object_or_404(
            CoursesLinking, pk=request.POST.get("cl_id"), program_specification_id=spec
        )
        ref_course_ids = [
            int(v) for v in request.POST.getlist("ref_course_ids") if str(v).isdigit()
        ]
        valid_rc = RefCourse.objects.filter(
            pk__in=ref_course_ids, reference_program_id__program_specification_id=spec
        )
        cl.course_id.set(valid_rc)
        dom_id = (request.POST.get("program_domain") or "").strip()
        if dom_id.isdigit():
            cl.program_domain = ProgramDomain.objects.filter(
                pk=int(dom_id), academic_program_id=spec.academic_program_id
            ).first()
            cl.save(update_fields=["program_domain", "updated"])
        messages.success(request, f"تم حفظ مواءمة المقرر ({cl.course_code}) مع الجامعات المرجعية.")
        return redirect(f"{tab_url}#cl-{cl.pk}")

    return redirect(tab_url)


def _handle_step5_post(request, spec: ProgramSpecification):
    action = (request.POST.get("action") or "").strip()
    step5_url = reverse("program_specs:wizard_step", args=[spec.pk, 5])

    if action == "promote_specification":
        errors = validate_program_specification(spec)
        if errors:
            messages.error(
                request,
                f"لا يمكن الاعتماد والترحيل قبل استكمال المتطلبات التالية ({len(errors)}): {' ؛ '.join(errors[:3])}",
            )
            return redirect(step5_url)

        prev_status = spec.status
        counts = promote_program_specification(spec)
        WorkflowAuditLog.objects.create(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id=spec.pk,
            document_title=str(spec),
            actor=_resolve_actor_staff(request.user),
            from_status=prev_status,
            to_status=ApprovalStatus.APPROVED,
            action_label="اعتماد وترحيل الصيغة النهائية إلى السجل الأكاديمي المعتمد",
            notes=(
                f"تم ترحيل الأهداف ({counts['objectives']}) والمخرجات ({counts['pilos']}) "
                f"وخريطة المنهج ({counts['curriculum_cells']})."
            ),
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(
            request,
            f"مبارك! تم اعتماد الوثيقة وترحيل الصيغة النهائية للأهداف ({counts['objectives']}) "
            f"والمخرجات ({counts['pilos']}) وخريطة المنهج ({counts['curriculum_cells']} خلية) رسمياً إلى السجل الأكاديمي المعتمد للبرنامج.",
        )
        return redirect(step5_url)

    if action == "reopen_as_draft":
        prev_status = spec.status
        spec.status = ApprovalStatus.DRAFT
        spec.updated_by = request.user
        spec.save(update_fields=["status", "updated_by", "updated"])
        WorkflowAuditLog.objects.create(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id=spec.pk,
            document_title=str(spec),
            actor=_resolve_actor_staff(request.user),
            from_status=prev_status,
            to_status=ApprovalStatus.DRAFT,
            action_label="إعادة فتح الوثيقة كمسودة للتحديث",
            created_by=request.user,
            updated_by=request.user,
        )
        messages.info(
            request,
            "تمت إعادة فتح الوثيقة في وضع المسودة؛ تعديلاتك الجديدة ستبقى في المسودة ولن تغيّر السجل الأكاديمي الرسمي للبرنامج إلا عند إعادة الاعتماد والترحيل.",
        )
        return redirect(step5_url)

    return redirect(step5_url)


@login_required
def wizard_view(request, spec_id: int, step: int = 1):
    if step not in (1, 2, 3, 4, 5):
        step = 1

    spec = get_object_or_404(
        ProgramSpecification.objects.select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        ),
        pk=spec_id,
    )
    program = spec.academic_program_id

    if request.method == "GET" and step in (3, 4):
        sync_program_spec_alignments(spec, user=request.user)

    if request.method == "POST":
        if step == 1:
            return _handle_step1_post(request, spec, program)
        if step == 2:
            return _handle_step2_post(request, spec)
        if step == 3:
            return _handle_step3_post(request, spec, program)
        if step == 4:
            return _handle_step4_post(request, spec)
        if step == 5:
            return _handle_step5_post(request, spec)

    audit = audit_program_validation_gates(spec)
    steps_meta = _build_wizard_steps_meta(spec, audit, step)

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "program_specs",
            "spec": spec,
            "program": program,
            "current_step": step,
            "steps_meta": steps_meta,
            "audit": audit,
        }
    )
    enrich_program_spec_context(context, spec)

    # فحص جاهزية البيانات التأسيسية المسحوبة من app1 لتنبيه الدكتور بلطف عند وجود نقص
    foundation_warnings = []
    if not context.get("active_plan") or not context.get("offerings"):
        foundation_warnings.append(
            {
                "text": "لم يتم تفعيل خطة دراسية أو إضافة مقررات لهذا البرنامج في قسم الهيكل والخطط الدراسية بعد.",
                "url": f"{reverse('academic_structure:program_setup', args=[program.pk])}?tab=plan",
                "btn": "إعداد الخطة والمقررات الدراسية",
            }
        )
    context["foundation_warnings"] = foundation_warnings

    if step == 1:
        if not context["project_assessment_items"]:
            context["suggested_project_items"] = [
                {"item_title": "التحليل وتحديد المتطلبات والجدوى", "marks_distribution": 20},
                {"item_title": "التصميم المعماري والنمذجة", "marks_distribution": 25},
                {"item_title": "التنفيذ البرمجي والاختبار العملي", "marks_distribution": 30},
                {"item_title": "التوثيق العلمي وجودة التقرير", "marks_distribution": 15},
                {"item_title": "العرض التقديمي والمناقشة النهائية", "marks_distribution": 10},
            ]
        return render(request, "program_specs/portal/step1_identity.html", context)

    if step == 2:
        ref_tab = (request.GET.get("tab") or "programs").strip()
        if ref_tab not in ("programs", "nars", "bodies"):
            ref_tab = "programs"
        context["ref_tab"] = ref_tab
        context["pilo_domain_choices"] = ProgramPILOs.PILOsType.choices
        context["ref_course_type_choices"] = RefCourse.CourseTypes.choices
        return render(request, "program_specs/portal/step2_references.html", context)

    if step == 3:
        subtab = (request.GET.get("tab") or "pos").strip()
        if subtab not in ("pos", "pilos", "matrix", "strategies", "gas"):
            subtab = "pos"
        context["subtab"] = subtab
        context["pilo_domain_choices"] = ProgramPILOs.PILOsType.choices

        obj_al_list = context.get("obj_alignments", [])
        pilo_al_list = context.get("pilo_alignments", [])
        context.update(_build_draft_step3_matrices(spec, program, obj_al_list, pilo_al_list))

        domain_buckets = []
        for d_code, d_label in ProgramPILOs.PILOsType.choices:
            items = [it for it in pilo_al_list if _domain_code_for_lol(it) == d_code]
            domain_buckets.append(
                {
                    "code": d_code,
                    "label": d_label,
                    "items": items,
                    "count": len(items),
                }
            )
        context["pilo_domain_buckets"] = domain_buckets

        for olm in obj_al_list:
            olm.linked_ref_obj_ids = {ro.pk for ro in olm.reference_Objective_id.all()}
        for lol in pilo_al_list:
            lol.linked_ref_lo_ids = {lo.pk for lo in lol.course_id.all()}

        return render(request, "program_specs/portal/step3_outcomes.html", context)

    if step == 4:
        subtab = (request.GET.get("tab") or "cmap").strip()
        if subtab not in ("cmap", "courses"):
            subtab = "cmap"
        context["subtab"] = subtab
        expanded_offs = context.get("all_plan_and_option_offerings") or context.get("offerings") or []
        pilo_al_list = context.get("pilo_alignments", [])
        context.update(_build_draft_curriculum_matrix(spec, expanded_offs, pilo_al_list))
        for cl in context.get("course_alignments", []):
            cl.linked_ref_course_ids = {rc.pk for rc in cl.course_id.all()}
        return render(request, "program_specs/portal/step4_curriculum.html", context)

    annexes_list = [
        {
            "key": key,
            "title_ar": title_ar,
            "title_en": title_en,
            "filename": filename,
            "is_landscape": is_land,
            "preview_url": f"{reverse('print_program_annexes', args=[spec.pk])}?annex={key}",
            "docx_url": reverse("export_single_annex", args=[spec.pk, key]),
        }
        for (key, title_ar, title_en, filename, is_land) in ANNEX_CATALOG_META
    ]
    context["annexes_list"] = annexes_list
    context["audit_logs"] = list(
        WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id=spec.pk,
        ).select_related("actor")[:10]
    )
    return render(request, "program_specs/portal/step5_review_export.html", context)


# ==============================================================================
# 3. نقاط الحفظ الفوري بالخلفية (AJAX JSON Endpoints — معزولة داخل مسودة app2)
# ==============================================================================


def _parse_json_body(request) -> dict:
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return request.POST.dict()


@login_required
@require_POST
def api_cycle_curriculum_cell(request, spec_id: int):
    """تبديل خلية خريطة المنهج (فارغ -> I -> M -> A) داخل مسودة app2 دون تعديل سجل app1 المعتمد."""
    spec = get_object_or_404(
        ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id
    )
    payload = _parse_json_body(request)

    course = get_object_or_404(ProgramCourse, pk=payload.get("course_id"))
    lol_id = payload.get("lol_id") or payload.get("pilo_id")
    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if lol is None and lol_id:
        lol = LearningOutcomesLinkingMapping.objects.filter(
            program_specification_id=spec, program_pilo_id=lol_id
        ).first()
    if lol is None:
        return JsonResponse({"ok": False, "error": "مخرج التعلم غير موجود في التوصيف"}, status=404)

    cl, _ = CoursesLinking.objects.get_or_create(
        program_specification_id=spec,
        program_course=course,
        defaults={
            "program_domain": course.domain,
            "course_code": course.course_code,
            "final_course_name": course.arabic_name or course.english_name or course.course_code,
            "created_by": request.user,
            "updated_by": request.user,
        },
    )

    existing_cells = list(
        MappingPILOsWithCourse.objects.filter(
            course=course, learning_outcomes_linking_id=lol
        ).order_by("pk")
    )
    if not existing_cells and lol.program_pilo_id:
        legacy_cell = MappingPILOsWithCourse.objects.filter(
            course=course,
            pilo_id=lol.program_pilo_id,
            learning_outcomes_linking_id__isnull=True,
        ).first()
        if legacy_cell:
            existing_cells = [legacy_cell]

    current_code = normalize_coverage_code(existing_cells[0].level) if existing_cells else ""
    requested_level = (payload.get("level") or "").strip().upper()
    if "level" in payload:
        next_code = requested_level if requested_level in ("I", "M", "A") else ""
    else:
        cycle_order = {"": "I", "I": "M", "M": "A", "A": ""}
        next_code = cycle_order.get(current_code, "I")

    with transaction.atomic():
        if not next_code:
            MappingPILOsWithCourse.objects.filter(
                course=course, learning_outcomes_linking_id=lol
            ).delete()
        else:
            db_level = COVERAGE_INPUT_MAP[next_code]
            if existing_cells and existing_cells[0].learning_outcomes_linking_id_id == lol.pk:
                primary = existing_cells[0]
                if len(existing_cells) > 1:
                    MappingPILOsWithCourse.objects.filter(
                        pk__in=[c.pk for c in existing_cells[1:]]
                    ).delete()
                primary.level = db_level
                primary.courses_linking_id = cl
                primary.updated_by = request.user
                primary.save(update_fields=["level", "courses_linking_id", "updated_by", "updated"])
            else:
                MappingPILOsWithCourse.objects.create(
                    course=course,
                    courses_linking_id=cl,
                    learning_outcomes_linking_id=lol,
                    pilo=None,
                    level=db_level,
                    created_by=request.user,
                    updated_by=request.user,
                )

    lol_cells = list(MappingPILOsWithCourse.objects.filter(learning_outcomes_linking_id=lol))
    counts = {"I": 0, "M": 0, "A": 0}
    for m in lol_cells:
        c = normalize_coverage_code(m.level)
        if c in counts:
            counts[c] += 1

    audit = audit_program_validation_gates(spec)
    gate4 = next((g for g in audit["gates"] if g["id"] == 4), None)

    return JsonResponse(
        {
            "ok": True,
            "course_id": course.pk,
            "pilo_id": lol.pk,
            "lol_id": lol.pk,
            "pilo_code": lol.plo_code,
            "code": next_code,
            "pilo_counts": counts,
            "has_advanced": counts["A"] > 0,
            "gate4_passed": gate4["passed"] if gate4 else False,
            "gates_passed_count": audit["summary"]["passed_count"],
            "completion_percent": audit["summary"]["completion_percent"],
        }
    )


@login_required
@require_POST
def api_toggle_po_pilo(request, spec_id: int):
    """تبديل ارتباط هدف البرنامج (PO) بمخرج التعلم (PILO) داخل مسودة app2 فقط."""
    spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    payload = _parse_json_body(request)

    olm_id = payload.get("olm_id") or payload.get("po_id")
    lol_id = payload.get("lol_id") or payload.get("pilo_id")

    olm = (
        ObjectivesLinkingMapping.objects.filter(pk=olm_id, program_specification_id=spec).first()
        or ObjectivesLinkingMapping.objects.filter(
            program_specification_id=spec, program_objective_id=olm_id
        ).first()
    )
    lol = (
        LearningOutcomesLinkingMapping.objects.filter(
            pk=lol_id, program_specification_id=spec
        ).first()
        or LearningOutcomesLinkingMapping.objects.filter(
            program_specification_id=spec, program_pilo_id=lol_id
        ).first()
    )
    if not olm or not lol:
        return JsonResponse({"ok": False, "error": "العنصر غير موجود في مسودة التوصيف"}, status=404)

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
        }
    )


@login_required
@require_POST
def api_toggle_pilo_strategy(request, spec_id: int):
    """تبديل ربط استراتيجية تدريس أو تقييم بمخرج التعلم داخل مسودة التوصيف."""
    spec = get_object_or_404(
        ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id
    )
    program = spec.academic_program_id
    payload = _parse_json_body(request)

    lol_id = payload.get("lol_id") or payload.get("pilo_id")
    lol = (
        LearningOutcomesLinkingMapping.objects.filter(
            pk=lol_id, program_specification_id=spec
        ).first()
        or LearningOutcomesLinkingMapping.objects.filter(
            program_specification_id=spec, program_pilo_id=lol_id
        ).first()
    )
    if not lol:
        return JsonResponse({"ok": False, "error": "المخرج غير موجود"}, status=404)

    kind = (payload.get("kind") or "teaching").strip()
    strat_id = payload.get("strategy_id")

    alignment = (
        PILOStrategyAlignment.objects.filter(
            program_specification=spec, pilo_linking=lol
        ).first()
        or (
            PILOStrategyAlignment.objects.filter(
                program_specification=spec, pilo_id=lol.program_pilo_id
            ).first()
            if lol.program_pilo_id
            else None
        )
    )
    if alignment is None:
        alignment = PILOStrategyAlignment.objects.create(
            program_specification=spec,
            pilo_linking=lol,
            pilo=lol.program_pilo,
            created_by=request.user,
            updated_by=request.user,
        )
    elif alignment.pilo_linking_id != lol.pk:
        alignment.pilo_linking = lol
        alignment.save(update_fields=["pilo_linking"])

    if kind == "assessment":
        strat = get_object_or_404(
            AssessmentStrategy, pk=strat_id, academic_program_id=program
        )
        if alignment.assessment_strategies.filter(pk=strat.pk).exists():
            alignment.assessment_strategies.remove(strat)
            checked = False
        else:
            alignment.assessment_strategies.add(strat)
            checked = True
    else:
        strat = get_object_or_404(
            TeachingStrategy, pk=strat_id, academic_program_id=program
        )
        if alignment.teaching_strategies.filter(pk=strat.pk).exists():
            alignment.teaching_strategies.remove(strat)
            checked = False
        else:
            alignment.teaching_strategies.add(strat)
            checked = True

    return JsonResponse(
        {
            "ok": True,
            "lol_id": lol.pk,
            "kind": kind,
            "strategy_id": strat.pk,
            "checked": checked,
        }
    )


@login_required
@require_POST
def api_toggle_ga_pilo(request, spec_id: int):
    """تبديل ربط سمة الخريج بمخرج التعلم داخل مسودة التوصيف في app2."""
    spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    payload = _parse_json_body(request)

    gs_id = payload.get("gs_id") or payload.get("ga_id")
    lol_id = payload.get("lol_id") or payload.get("pilo_id")

    gs = (
        GraduateSpecification.objects.filter(pk=gs_id, program_specification_id=spec).first()
        or GraduateSpecification.objects.filter(
            program_specification_id=spec, graduate_attribute_id=gs_id
        ).first()
    )
    lol = (
        LearningOutcomesLinkingMapping.objects.filter(
            pk=lol_id, program_specification_id=spec
        ).first()
        or LearningOutcomesLinkingMapping.objects.filter(
            program_specification_id=spec, program_pilo_id=lol_id
        ).first()
    )
    if not gs or not lol:
        return JsonResponse({"ok": False, "error": "العنصر غير موجود في المسودة"}, status=404)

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
        }
    )


@login_required
@require_POST
def api_toggle_ref_link(request, spec_id: int):
    spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    payload = _parse_json_body(request)
    kind = (payload.get("kind") or "").strip()
    mapping_id = payload.get("mapping_id")
    ref_item_id = payload.get("ref_item_id")

    if kind == "po_ref":
        olm = get_object_or_404(
            ObjectivesLinkingMapping, pk=mapping_id, program_specification_id=spec
        )
        ro = get_object_or_404(
            ReferenceObjective,
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        )
        if olm.reference_Objective_id.filter(pk=ro.pk).exists():
            olm.reference_Objective_id.remove(ro)
            checked = False
        else:
            olm.reference_Objective_id.add(ro)
            checked = True
        return JsonResponse({"ok": True, "checked": checked, "linked_count": olm.reference_Objective_id.count()})

    if kind == "pilo_ref":
        lol = get_object_or_404(
            LearningOutcomesLinkingMapping, pk=mapping_id, program_specification_id=spec
        )
        lo = get_object_or_404(
            LearningOutcomes,
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        )
        if lol.course_id.filter(pk=lo.pk).exists():
            lol.course_id.remove(lo)
            checked = False
        else:
            lol.course_id.add(lo)
            checked = True
        return JsonResponse({"ok": True, "checked": checked, "linked_count": lol.course_id.count()})

    if kind == "course_ref":
        cl = get_object_or_404(
            CoursesLinking, pk=mapping_id, program_specification_id=spec
        )
        rc = get_object_or_404(
            RefCourse,
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        )
        if cl.course_id.filter(pk=rc.pk).exists():
            cl.course_id.remove(rc)
            checked = False
        else:
            cl.course_id.add(rc)
            checked = True
        return JsonResponse({"ok": True, "checked": checked, "linked_count": cl.course_id.count()})

    return JsonResponse({"ok": False, "error": "نوع ربط غير معروف"}, status=400)
