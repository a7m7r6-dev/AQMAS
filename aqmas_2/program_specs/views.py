"""
واجهات معاينة وطباعة وتصدير وثائق توصيف البرامج (CAQA عربي/إنجليزي/PDF/Word) وملاحقها الـ 19.
تقرأ كافة البيانات بنسبة 100% من إصدار وثيقة التوصيف داخل تطبيق program_specs فقط
(باستثناء بيانات الغلاف والترويسة: اسم البرنامج/القسم/الكلية/الجامعة).
"""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import models
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string

from academic_structure.models import AcademicUnitObjective
from academic_structure.services.pdf_generator import render_html_to_pdf
from core.academic_domain import parse_promising_jobs, split_lines_or_list
from core.context_processors import get_ssot_context, resolve_active_university
from core.services import resolve_spec_signatories
from course_specs.models import CourseSpecification
from program_specs.models import (
    CoursesLinking,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceProgram,
)
from program_specs.services.alignment_helpers import (
    enrich_program_spec_context,
    normalize_coverage_code,
)


def _split_lines_or_list(val, sep="\n"):
    return split_lines_or_list(val, sep=sep)


def _parse_promising_jobs_from_text(raw_text: str | None) -> list[dict]:
    return parse_promising_jobs(raw_text)


def _build_program_spec_context(spec: ProgramSpecification) -> dict:
    """بناء سياق شامل لإصدار وثيقة التوصيف يقرأ 100% من جداول program_specs فقط."""
    program = spec.academic_program_id
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    # أهداف الوحدات الإدارية للغلاف والترويسة المؤسسية فقط
    univ_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=univ) if univ else []
    fac_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=faculty) if faculty else []
    dept_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=dept) if dept else []

    context = get_ssot_context()
    context.update(
        {
            "spec": spec,
            "program": program,
            "dept": dept,
            "faculty": faculty,
            "univ": univ,
            "univ_objectives": univ_objectives,
            "fac_objectives": fac_objectives,
            "dept_objectives": dept_objectives,
            "cleaned_jobs": _parse_promising_jobs_from_text(spec.promising_jobs),
            "language_of_instruction_list": [
                s.strip()
                for s in str(spec.language_of_instruction or "")
                .replace(" and ", ",")
                .replace("،", ",")
                .split(",")
                if s.strip()
            ],
            "admission_qualifications_list": _split_lines_or_list(spec.admission_qualifications),
            "prepared_by_list": (
                [member.full_name for member in spec.preparation_team.all()]
                if spec.preparation_team.exists()
                else _split_lines_or_list(spec.prepared_by)
            ),
        }
    )
    enrich_program_spec_context(context, spec)

    # أسماء توافقية متوقعة في قوالب program_specification_pdf.html و program_annexes_pdf.html
    prog_objs = context["obj_alignments"]
    pilos = context["pilo_alignments"]
    offerings = context["offerings"]

    context["policies"] = context["program_policies"]
    context["facilities"] = context["facilities_required"]
    context["assessments"] = context["program_assessments"]
    context["references"] = context["ref_programs"]

    # مصفوفة PILO x PO لـ program_specification_pdf.html
    pilos_alignment_matrix = []
    for row in context.get("pilo_po_matrix", []):
        p = row["pilo"]
        matches = [c["mapped"] for c in row["cells"]]
        pilos_alignment_matrix.append(
            {
                "code": p.plo_code,
                "domain": p.get_pilos_type_display(),
                "text": p.final_version or "",
                "matches": matches,
                "po1": matches[0] if len(matches) >= 1 else False,
                "po2": matches[1] if len(matches) >= 2 else False,
                "po3": matches[2] if len(matches) >= 3 else False,
                "po4": matches[3] if len(matches) >= 4 else False,
            }
        )
    context["pilos_alignment_matrix"] = pilos_alignment_matrix

    # سلم التقديرات من SpecGradingScale
    context["grading_scale"] = [
        {
            "id": gs.pk,
            "range": gs.range_display,
            "grade_ar": gs.grade_ar,
            "grade_en": gs.grade_en or "—",
            "is_passing": gs.is_passing,
            "status": "ناجح (Pass)" if gs.is_passing else "راسب (Fail)",
        }
        for gs in context.get("program_grading_scales", [])
    ]

    # خريطة المنهج المبنية على CoursesLinking x LearningOutcomesLinkingMapping
    cmap_lookup = {
        (cm.courses_linking_id_id, cm.learning_outcomes_linking_id_id): cm
        for cm in MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id=spec,
            courses_linking_id__program_specification_id=spec,
        )
    }
    curriculum_map_rows = []
    for idx, off in enumerate(offerings, start=1):
        c = off.course
        term_str = f"{c.level_number}-{c.semester_number}"
        cells = []
        for p in pilos:
            cm = cmap_lookup.get((c.pk, p.pk))
            cells.append(
                {
                    "pilo_code": p.plo_code,
                    "mapped": cm is not None,
                    "level": normalize_coverage_code(cm.level) if cm else "",
                }
            )
        curriculum_map_rows.append(
            {
                "no": idx,
                "term": term_str,
                "code": c.course_code or "",
                "name_en": c.english_name or c.final_course_name or "",
                "name_ar": c.final_course_name or "",
                "ch": c.credit_hours_display,
                "cells": cells,
            }
        )
    context["curriculum_map_rows"] = curriculum_map_rows

    # خصائص مهيّأة للطباعة في program_specification_pdf.html دون تعديل كائن DB نفسه
    spec_display = SimpleNamespace(
        pk=spec.pk,
        id=spec.pk,
        version_number=spec.version_number,
        academic_year=spec.academic_year,
        status=spec.status,
        get_status_display=spec.get_status_display,
        degree_type=spec.degree_type,
        get_degree_type_display=spec.get_degree_type_display,
        program_type=spec.program_type,
        specification_text=spec.specification_text,
        place_implementation=spec.place_implementation,
        participators=spec.participators,
        study_system=spec.study_system,
        get_study_system_display=spec.get_study_system_display,
        responsible_unit=spec.responsible_unit,
        duration_semesters=spec.duration_semesters,
        study_duration=spec.study_duration,
        target_credit_hours=spec.target_credit_hours,
        beginning_of_study_year=spec.beginning_of_study_year,
        language_of_instruction=context["language_of_instruction_list"],
        attendance_system=spec.attendance_system,
        get_attendance_system_display=spec.get_attendance_system_display,
        prepared_by=context["prepared_by_list"],
        preparation_team=spec.preparation_team,
        admission_qualifications=context["admission_qualifications_list"],
        graduation_requirements=spec.graduation_requirements,
        training_assessment=spec.training_assessment,
        last_approval_date=spec.last_approval_date,
        introduction=spec.introduction,
        mission=spec.mission,
        annex1_rich_content=spec.annex1_rich_content,
        academic_program_id=spec.academic_program_id,
    )
    context["spec_raw"] = spec
    context["spec"] = spec_display
    context["spec_total_credits"] = spec.compute_total_credit_hours()
    context["spec_duration_years"] = max(1, ((spec.duration_semesters or 8) + 1) // 2)
    context["project_start_idx"] = len(context.get("field_training_list", []))
    context.update(resolve_spec_signatories(spec=spec, program=program))
    return context


def _get_spec_or_404(spec_id=None, *, user=None) -> ProgramSpecification:
    from core.permissions import can_access_spec, get_accessible_specs_qs

    qs = ProgramSpecification.objects.select_related(
        "academic_program_id",
        "academic_program_id__academic_unit_id",
        "academic_program_id__academic_unit_id__parent_unit_id",
        "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
    )
    if spec_id:
        spec = get_object_or_404(qs, pk=spec_id)
        if user is not None and not can_access_spec(user, spec):
            raise PermissionDenied("غير مصرح لك بالوصول إلى وثيقة برنامج خارج نطاق وحدتك الأكاديمية.")
        return spec
    if user is not None:
        qs = qs.filter(pk__in=get_accessible_specs_qs(user).values_list("pk", flat=True))
    spec = qs.order_by("-is_active", "-version_number", "-pk").first()
    if not spec:
        raise Http404("لا توجد وثيقة توصيف برنامج مسجلة حالياً ضمن نطاق صلاحيتك.")
    return spec


@login_required
def print_program_specification(request, spec_id=None):
    spec = _get_spec_or_404(spec_id, user=request.user)
    context = _build_program_spec_context(spec)
    return render(request, "program_specs/program_specification_pdf.html", context)


def _build_isolated_caqa_context(spec: ProgramSpecification, *, is_arabic: bool) -> dict:
    """
    بناء سياق قالب CAQA T3 الرسمي (عربي أو إنجليزي) بنسبة 100% من إصدار ProgramSpecification
    داخل program_specs فقط — دون سحب أي بيانات توصيف من academic_structure.
    """
    from core.caqa_context import (
        CAQA_ATTENDANCE_SYSTEM_EN,
        CAQA_STUDY_SYSTEM_EN,
        _LevelDisplayProxy,
        _ResponsibleUnitProxy,
        _build_caqa_10_row_structure,
        _clean_intro_for_caqa_template,
        _format_facility_for_caqa,
        _format_num,
        _format_reference_for_caqa,
        _load_ssot_context,
        _parse_training_assessment_rows,
        _resolve_header_images_b64,
        _wrap_course_for_caqa_template,
    )

    ctx_base = enrich_program_spec_context({}, spec)
    program = spec.academic_program_id
    dept = ctx_base.get("dept")
    faculty = ctx_base.get("faculty")
    univ = ctx_base.get("univ") or resolve_active_university()

    univ_objectives = list(AcademicUnitObjective.objects.filter(academic_unit_id=univ).order_by("order")) if univ else []
    fac_objectives = list(AcademicUnitObjective.objects.filter(academic_unit_id=faculty).order_by("order")) if faculty else []
    dept_objectives = list(AcademicUnitObjective.objects.filter(academic_unit_id=dept).order_by("order")) if dept else []

    prog_objectives = [
        SimpleNamespace(
            id=o.pk,
            pk=o.pk,
            objective_id=o.objective_code or f"PO{idx}",
            objective_code=o.objective_code or f"PO{idx}",
            objective_text=o.final_objective_version or "",
            final_objective_version=o.final_objective_version or "",
        )
        for idx, o in enumerate(ctx_base["obj_alignments"], start=1)
    ]
    promising_jobs = [
        SimpleNamespace(
            job_order=idx,
            job_title=j["title"],
            job_description=j["description"],
        )
        for idx, j in enumerate(_parse_promising_jobs_from_text(spec.promising_jobs), start=1)
    ]
    graduate_attrs = [
        SimpleNamespace(
            id=ga.pk,
            pk=ga.pk,
            attribute_code=getattr(ga, "attribute_code", "") or f"GA{idx}",
            attribute_name=getattr(ga, "attribute_name", None) or getattr(ga, "title", "") or "",
            title=getattr(ga, "title", None) or getattr(ga, "attribute_name", "") or "",
            description=getattr(ga, "description", "") or "",
        )
        for idx, ga in enumerate(ctx_base["grad_attributes"], start=1)
    ]

    en_domain_labels = {
        "A": "Knowledge and Understanding",
        "B": "Cognitive/Intellectual Skills",
        "C": "Practical and Professional Skills",
        "D": "General and Transferable Skills",
    }
    pilos = [
        SimpleNamespace(
            id=p.pk,
            pk=p.pk,
            plo_code=p.plo_code or "",
            pilos_text=p.final_version or "",
            pilos_type=(
                p.get_pilos_type_display()
                if is_arabic
                else en_domain_labels.get(p.domain_code, p.pilos_type)
            ),
        )
        for p in ctx_base["pilo_alignments"]
    ]

    teaching_strats = ctx_base["teaching_strategies"]
    assessment_strats = ctx_base["assessment_strategies"]
    policies = ctx_base["program_policies"]
    facilities = [_format_facility_for_caqa(f, is_arabic) for f in ctx_base["facilities_required"]]
    assessments = ctx_base["program_assessments"]

    team_names = [member.full_name for member in spec.preparation_team.all()]
    prepared_by_text = spec.prepared_by or ("\n".join(team_names) if team_names else "")
    resp_unit_str = spec.responsible_unit or (
        ((faculty.arabic_name if is_arabic else faculty.english_name) or "") if faculty else ""
    )

    study_sys_en = {"semester": "Semesters", "annual": "Annual", "block": "Blocks / Modules", "bluck": "Blocks / Modules"}
    attend_sys_en = {"compulsory": "Compulsory Attendance", "complusory": "Compulsory Attendance", "optional": "Optional"}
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

    deg_label = (
        spec.get_degree_type_display()
        if is_arabic
        else degree_en.get(spec.degree_type, spec.degree_type or (program.degree_awarded if program else ""))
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
        durationSemesters=spec.duration_semesters or 8,
        admission_qualifications=spec.admission_qualifications or "-",
        prepared_by=prepared_by_text,
        last_date_approval=spec.last_approval_date.strftime("%Y-%m-%d") if spec.last_approval_date else "",
        introduction=_clean_intro_for_caqa_template(spec.introduction or spec.specification_text),
        mission=spec.mission or "",
    )

    reference_programs = [
        _format_reference_for_caqa(r, is_arabic) for r in ctx_base["ref_programs"]
    ]
    proj_items = ctx_base["project_assessment_items"]
    project_assessment = [
        SimpleNamespace(item=pi.item_title, marks_distribution=pi.marks_distribution)
        for pi in proj_items
    ]
    total_project_marks = sum(pi.marks_distribution for pi in proj_items) if proj_items else 0
    training_assessment = _parse_training_assessment_rows(spec.training_assessment, is_arabic)

    program_structures, total_structure_courses, total_structure_hours = _build_caqa_10_row_structure(
        ctx_base["offerings"], is_arabic
    )

    plan_courses_by_sem = defaultdict(list)
    level_meta_by_sem = {}
    for off in ctx_base["offerings"]:
        c = off.course
        lvl_num = str(c.level_number or 1)
        sem_num = str(c.semester_number or 1)
        key = (int(lvl_num), int(sem_num), lvl_num, sem_num)
        plan_courses_by_sem[key].append(_wrap_course_for_caqa_template(c))
        if key not in level_meta_by_sem:
            level_meta_by_sem[key] = _LevelDisplayProxy(lvl_num, sem_num, f"{lvl_num}-{sem_num}")

    semesters_data = []
    for key in sorted(plan_courses_by_sem.keys()):
        courses_list = plan_courses_by_sem[key]
        semesters_data.append(
            {
                "level": level_meta_by_sem[key],
                "courses": courses_list,
                "total_credit_hours": _format_num(sum(float(item.credit_hours or 0) for item in courses_list)),
            }
        )

    elective_groups = []
    for grp in ctx_base["elective_groups"]:
        wrapped_opts = [_wrap_course_for_caqa_template(opt) for opt in grp.get("option_courses", [])]
        if wrapped_opts:
            elective_groups.append(
                {
                    "group_number": grp["group_number"],
                    "slot_course": grp["slot_course"],
                    "slot_code": grp["slot_code"],
                    "title": grp["slot_name_ar"],
                    "title_en": grp["slot_name_en"],
                    "level_semester": grp["level_semester"],
                    "courses": wrapped_opts,
                    "count": len(wrapped_opts),
                }
            )

    fallback_logo_b64, fallback_callig_b64 = _resolve_header_images_b64()
    logo_b64 = ssot_ctx.get("ssot_logo_b64") or fallback_logo_b64
    calligraphy_b64 = ssot_ctx.get("ssot_calligraphy_b64")
    if calligraphy_b64 is None:
        calligraphy_b64 = fallback_callig_b64
    qa_center_name = ssot_ctx.get("ssot_qa_center_ar") or (
        inst.qa_center_name_ar if (inst and inst.qa_center_name_ar) else "مركز التطوير وضمان الجودة"
    )
    grading_scales = ctx_base["program_grading_scales"]
    effective_passing_grade = ctx_base["effective_passing_grade"]
    total_spec_ch = spec.compute_total_credit_hours()

    program_proxy = SimpleNamespace(
        pk=program.pk if program else spec.pk,
        id=program.pk if program else spec.pk,
        program_code=program.program_code if program else "",
        program_name=program.program_name if program else "",
        degree_awarded=spec.get_degree_type_display() if is_arabic else deg_label,
        total_credit_hours=total_spec_ch,
        duration_years=max(1, ((spec.duration_semesters or 8) + 1) // 2),
        mission=spec.mission or "",
        approval_date=spec.last_approval_date,
        academic_unit_id=dept,
    )

    po_pilo_matrix = [
        {
            "plo_code": row["pilo"].plo_code or "",
            "pilos_text": row["pilo"].final_version or "",
            "flags": [bool(cell["mapped"]) for cell in row["cells"]],
        }
        for row in ctx_base["pilo_po_matrix"]
    ]
    pilo_strategy_matrix = [
        {
            "plo_code": row["pilo"].plo_code or "",
            "pilos_text": row["pilo"].final_version or "",
            "teaching_strategies": [
                ts.teaching_strategy_name for ts in row["teaching_strategies"]
            ],
            "assessment_strategies": [
                as_.assessment_strategy_name for as_ in row["assessment_strategies"]
            ],
        }
        for row in ctx_base["pilo_strategy_rows"]
    ]
    curriculum_map_rows = [
        {
            "course_code": row["course"].course_code or "",
            "course_name": (
                (row["course"].final_course_name or row["course"].english_name or "")
                if is_arabic
                else (row["course"].english_name or row["course"].final_course_name or "")
            ),
            "is_option": getattr(row["course"], "elective_mode", "") == "elective_option",
            "cells": [cell["code"] for cell in row["cells"]],
        }
        for row in ctx_base["curriculum_matrix_rows"]
    ]

    sigs = resolve_spec_signatories(spec=spec, program=program)
    return {
        **ssot_ctx,
        **sigs,
        "ssot_logo_b64": logo_b64,
        "ssot_calligraphy_b64": calligraphy_b64,
        "program": program_proxy,
        "program_spec": spec_proxy,
        "program_specification": spec_proxy,
        "spec": spec,
        "spec_raw": spec,
        "academic_year": spec.academic_year or active_year,
        "university": univ,
        "faculty": faculty,
        "department": dept,
        "univ_objs": univ_objectives,
        "faculty_objs": fac_objectives,
        "dept_objs": dept_objectives,
        "program_objs": prog_objectives,
        "univ_objectives": univ_objectives,
        "faculty_objectives": fac_objectives,
        "dept_objectives": dept_objectives,
        "prog_objectives": prog_objectives,
        "promising_jobs": promising_jobs,
        "graduate_attrs": graduate_attrs,
        "pilos": pilos,
        "teaching_strats": teaching_strats,
        "assessment_strats": assessment_strats,
        "policies": policies,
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
        "grading_scales": grading_scales,
        "effective_passing_grade": effective_passing_grade,
        "logo_b64": logo_b64,
        "calligraphy_b64": calligraphy_b64,
        "qa_center_name": qa_center_name,
        "is_arabic_template": is_arabic,
        "is_pdf": False,
        "po_pilo_matrix": po_pilo_matrix,
        "pilo_po_matrix": ctx_base["pilo_po_matrix"],
        "ga_pilo_matrix": ctx_base["ga_pilo_matrix"],
        "pilo_strategy_matrix": pilo_strategy_matrix,
        "pilo_strategy_rows": ctx_base["pilo_strategy_rows"],
        "pilo_domain_strategy_groups": ctx_base["pilo_domain_strategy_groups"],
        "curriculum_map_rows": curriculum_map_rows,
        "curriculum_matrix_rows": ctx_base["curriculum_matrix_rows"],
        "curriculum_pilo_summary": ctx_base["curriculum_pilo_summary"],
        "credit_distribution": ctx_base["credit_distribution"],
        "is_isolated_spec_view": True,
    }


@login_required
def spec_caqa_ar_view(request, spec_id):
    spec = _get_spec_or_404(spec_id, user=request.user)
    context = _build_isolated_caqa_context(spec, is_arabic=True)
    context["auto_print"] = request.GET.get("print") == "1"
    return render(request, "academic_structure/program_specification_ar.html", context)


@login_required
def spec_caqa_en_view(request, spec_id):
    spec = _get_spec_or_404(spec_id, user=request.user)
    context = _build_isolated_caqa_context(spec, is_arabic=False)
    context["auto_print"] = request.GET.get("print") == "1"
    return render(request, "academic_structure/program_specification.html", context)


@login_required
def spec_caqa_ar_pdf_view(request, spec_id):
    spec = _get_spec_or_404(spec_id, user=request.user)
    context = _build_isolated_caqa_context(spec, is_arabic=True)
    context["is_pdf"] = True
    context["is_pdf_export"] = True
    html_string = render_to_string(
        "academic_structure/program_specification_ar.html", context, request=request
    )
    pdf_bytes = render_html_to_pdf(html_string)
    if pdf_bytes is None:
        return HttpResponse(
            "تعذّر توليد ملف PDF حالياً. يمكنك استخدام الطباعة المباشرة من صفحة المعاينة.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )
    prog_code = spec.academic_program_id.program_code if spec.academic_program_id else f"spec_{spec.pk}"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="CAQA_{prog_code}_v{spec.version_number}.pdf"'
    return response


@login_required
def export_spec_version_docx_view(request, spec_id=None):
    from program_specs.services.program_spec_docx import generate_spec_version_docx

    spec = _get_spec_or_404(spec_id, user=request.user)
    docx_io = generate_spec_version_docx(spec.pk)
    prog_code = spec.academic_program_id.program_code if spec.academic_program_id else f"spec_{spec.pk}"
    filename = f"Program_Specification_{prog_code}_v{spec.version_number}.docx"
    response = HttpResponse(
        docx_io.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def print_program_annexes(request, spec_id=None):
    from django.urls import reverse

    spec = _get_spec_or_404(spec_id, user=request.user)
    context = _build_program_spec_context(spec)
    program = context["program"]
    pilos = list(context["pilo_alignments"])
    prog_objs = list(context["obj_alignments"])
    offerings = list(context["offerings"])
    selected_annex = request.GET.get("annex", "all").strip()

    bodies_refs = list(context["bodies_refs"])
    uni_refs = list(context["uni_refs"])
    nars_refs = list(context["nars_refs"])

    lo_map_by_id = {m.pk: m for m in pilos}
    lo_map_by_code = {m.plo_code: m for m in pilos if m.plo_code}
    annex3_rows = []
    for p in pilos:
        linked_los = list(p.course_id.all())
        uni_cells = []
        for u in uni_refs:
            matched = [lo for lo in linked_los if lo.reference_program_id_id == u.pk]
            formatted_texts = [
                (
                    f"({lo.outcome_code}) {lo.outcome_text}"
                    if (lo.outcome_code and lo.outcome_text)
                    else (lo.outcome_text or lo.outcome_code or "")
                ).strip()
                for lo in matched
            ]
            formatted_texts = [t for t in formatted_texts if t]
            uni_cells.append(
                {
                    "uni_name": u.university_name,
                    "matched": bool(formatted_texts),
                    "texts": formatted_texts,
                }
            )
        annex3_rows.append({"pilo": p, "uni_cells": uni_cells})

    course_linkings = list(context["course_alignments"])
    annex5_rows = []
    for idx, cl in enumerate(course_linkings, start=1):
        ref_courses = list(cl.course_id.all())
        uni_cells = []
        for u in uni_refs:
            matched_c = [rc for rc in ref_courses if rc.reference_program_id_id == u.pk]
            uni_cells.append(
                {
                    "uni_name": u.university_name,
                    "matched": bool(matched_c),
                    "course_names": [rc.course_name for rc in matched_c],
                    "hours": [
                        (rc.theory_hours or 0) + (rc.practical_hours or 0) + (rc.training_hours or 0)
                        for rc in matched_c
                    ],
                }
            )
        annex5_rows.append({"no": idx, "course_linking": cl, "uni_cells": uni_cells})

    annex6_rows = []
    for po in prog_objs:
        linked_ro = list(po.reference_Objective_id.all())
        uni_cells = []
        for u in uni_refs:
            matched_ro = [ro for ro in linked_ro if ro.reference_program_id_id == u.pk]
            uni_cells.append(
                {
                    "uni_name": u.university_name,
                    "matched": bool(matched_ro),
                    "texts": [ro.objective_text for ro in matched_ro],
                }
            )
        annex6_rows.append({"po": po, "uni_cells": uni_cells})

    annex9_rows = [
        {"ga": row["ga"], "cells": row["cells"]}
        for row in context.get("ga_pilo_matrix", [])
    ]

    nars_los = []
    for nr in nars_refs:
        nars_los.extend(list(nr.learning_outcomes.all().order_by("outcome_code", "pk")))
    annex10_rows = []
    for p in pilos:
        linked_ids = {lo.pk for lo in p.course_id.all()}
        matched_nars = [lo for lo in nars_los if lo.pk in linked_ids]
        annex10_rows.append(
            {
                "pilo": p,
                "matched_nars": matched_nars,
                "cells": [{"nars_lo": nlo, "mapped": nlo.pk in linked_ids} for nlo in nars_los],
            }
        )

    from program_specs.services.annexes_docx import (
        DOMAIN_EN_SHORT,
        DOMAIN_META,
        LEVEL_AR_LABELS,
        build_annex12_rows_and_totals,
        build_annex13_coding_rows,
    )
    from program_specs.services.rich_text_docx import (
        build_default_annex1_html,
        sanitize_rich_html,
    )

    annex1_rich_html = sanitize_rich_html(spec.annex1_rich_content)
    if not annex1_rich_html:
        annex1_rich_html = build_default_annex1_html(program, bodies_refs)

    bodies_with_outcomes = [
        br for br in bodies_refs if br.learning_outcomes.exists()
    ]
    abet_los = []
    for br in bodies_with_outcomes:
        for alo in br.learning_outcomes.all().order_by("outcome_code", "pk"):
            abet_los.append(alo)

    annex11_rows = []
    for p in pilos:
        linked_ids = {lo.pk for lo in p.course_id.all()}
        matched_codes = [alo.outcome_code for alo in abet_los if alo.pk in linked_ids and alo.outcome_code]
        annex11_rows.append(
            {
                "pilo": p,
                "matched_codes_str": ", ".join(matched_codes) if matched_codes else "—",
                "cells": [{"abet_lo": alo, "mapped": alo.pk in linked_ids} for alo in abet_los],
            }
        )

    annex11_domains = []
    for dom_code, _dom_title_ar, intro_en in DOMAIN_META:
        dom_rows = [r for r in annex11_rows if r["pilo"].domain_code == dom_code]
        if not dom_rows:
            continue
        dom_en_label, dom_bg = DOMAIN_EN_SHORT.get(dom_code, (dom_code, "F8FAFC"))
        annex11_domains.append(
            {
                "code": dom_code,
                "label_en": dom_en_label,
                "intro_en": intro_en,
                "bg_hex": dom_bg,
                "rows": dom_rows,
                "rowspan": len(dom_rows) + 1,
            }
        )
    if bodies_with_outcomes:
        annex11_body_label = (
            bodies_with_outcomes[0].university_name
            or bodies_with_outcomes[0].program_accrediting_body
            or "International Standards"
        )
    elif bodies_refs:
        annex11_body_label = (
            bodies_refs[0].program_accrediting_body
            or bodies_refs[0].university_name
            or "International Standards"
        )
    else:
        annex11_body_label = "International Standards"

    uni_ch_vals = [float(u.total_credit_hours) for u in uni_refs if u.total_credit_hours]
    uni_avg_ch = (
        f"{sum(uni_ch_vals) / len(uni_ch_vals):.1f}".rstrip("0").rstrip(".")
        if uni_ch_vals
        else None
    )

    annex12_data = build_annex12_rows_and_totals(
        spec,
        offerings,
        elective_groups=context.get("elective_groups", []),
        domains=context.get("spec_domains"),
    )
    annex12_rows = annex12_data["rows"]

    expanded_offs = context.get("all_plan_and_option_offerings") or offerings
    annex13_coding_rows = build_annex13_coding_rows(expanded_offs)

    annex15_levels = []
    for idx_lvl, lvl in enumerate(context["structured_levels"]):
        lvl_no = int(lvl.get("level_number") or (idx_lvl + 1))
        lvl_ar = LEVEL_AR_LABELS.get(lvl_no, f"المستوى {lvl_no}")
        sem1 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "1"), None)
        sem2 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "2"), None)
        sem1_items = sem1["items"] if sem1 else []
        sem2_items = sem2["items"] if sem2 else []
        max_rows = max(len(sem1_items), len(sem2_items), 1)
        paired_rows = [
            {
                "idx": i + 1,
                "s1": sem1_items[i] if i < len(sem1_items) else None,
                "s2": sem2_items[i] if i < len(sem2_items) else None,
            }
            for i in range(max_rows)
        ]
        annex15_levels.append(
            {
                "level_number": lvl_no,
                "level_name": lvl["level_name"],
                "s1_label": f"{lvl_ar}/ الفصل الأول",
                "s2_label": f"{lvl_ar}/ الفصل الثاني",
                "rowspan": max_rows + 2,
                "sem1": sem1,
                "sem2": sem2,
                "paired_rows": paired_rows,
            }
        )

    # ملحق 18: روابط/ملفات التوصيف المُدخلة في program_specs + مطابقة محصورة ببرنامج الوثيقة من course_specs
    spec_courses = list(context.get("program_courses", []))
    codes_needed = [c.course_code for c in spec_courses if c.course_code]
    linked_course_ids = [c.program_course_id for c in spec_courses if getattr(c, "program_course_id", None)]
    cs_by_code = {}
    cs_by_course_id = {}
    if codes_needed or linked_course_ids:
        prog_scope_q = models.Q(course_id__app2_linkings__program_specification_id=spec)
        if program is not None:
            prog_scope_q |= (
                models.Q(course_id__course_offering__study_plan__academic_program_id=program)
                | models.Q(course_id__domain__academic_program_id=program)
                | models.Q(
                    course_id__parent_elective_course__course_offering__study_plan__academic_program_id=program
                )
            )
        if linked_course_ids:
            prog_scope_q |= models.Q(course_id_id__in=linked_course_ids)
        cs_qs = CourseSpecification.objects.filter(prog_scope_q)
        if codes_needed and linked_course_ids:
            cs_qs = cs_qs.filter(
                models.Q(course_id__course_code__in=codes_needed)
                | models.Q(course_id_id__in=linked_course_ids)
            )
        elif codes_needed:
            cs_qs = cs_qs.filter(course_id__course_code__in=codes_needed)
        for cs in (
            cs_qs.select_related("course_id")
            .distinct()
            .order_by("-is_active", "-version_number", "-pk")
        ):
            cs_by_course_id.setdefault(cs.course_id_id, cs)
            if cs.course_id and cs.course_id.course_code:
                cs_by_code.setdefault(cs.course_id.course_code, cs)

    annex18_rows = []
    for cl in spec_courses:
        dl_url = ""
        dl_label = f"تحميل توصيف ({cl.course_code})"
        matched_cs = (
            cs_by_course_id.get(cl.program_course_id)
            if getattr(cl, "program_course_id", None)
            else None
        ) or (cs_by_code.get(cl.course_code) if cl.course_code else None)
        if cl.course_spec_file:
            dl_url = cl.course_spec_file.url
        elif (cl.course_spec_url or "").strip():
            dl_url = cl.course_spec_url.strip()
        elif matched_cs is not None:
            dl_url = f"/export-course-specification/{matched_cs.pk}/"
            dl_label = f"تحميل توصيف ({cl.course_code}) Word"
        if dl_url:
            annex18_rows.append(
                {
                    "course_code": cl.course_code or "—",
                    "arabic_name": cl.final_course_name or "",
                    "english_name": cl.english_name or "",
                    "download_url": dl_url,
                    "download_label": dl_label,
                }
            )

    prep_team = list(spec.preparation_team.all().order_by("pk"))

    uni_refs_count = len(uni_refs)
    cmap_count = len(context.get("curriculum_matrix_rows", [])) or len(offerings)
    annex_catalog = [
        {"id": "1", "title": "ملحق (1): معايير المحتوى العلمي لهيئة اعتماد دولية"},
        {"id": "2", "title": f"ملحق (2): مسح أسماء البرامج المرجعية المماثلة ({uni_refs_count} برنامجاً)"},
        {"id": "3", "title": f"ملحق (3): مصفوفة مواءمة مخرجات تعلم البرنامج PILOs مع البرامج المرجعية ({uni_refs_count})"},
        {"id": "4", "title": f"ملحق (4): مسح ومقارنة الساعات المعتمدة للبرامج المرجعية ({uni_refs_count}) مع البرنامج الحالي"},
        {"id": "5", "title": f"ملحق (5): مسح ومقارنة المقررات الدراسية مع البرامج المرجعية ({uni_refs_count})"},
        {"id": "6", "title": f"ملحق (6): مصفوفة مواءمة أهداف البرنامج POs مع أهداف البرامج المرجعية ({uni_refs_count})"},
        {"id": "7", "title": "ملحق (7): مصفوفة مواءمة مخرجات التعلم PILOs مع أهداف البرنامج POs"},
        {"id": "-", "title": "ملحق (-): مخرجات التعلم المقصودة للبرنامج مصنفة حسب المجالات واستراتيجياتها"},
        {"id": "8", "title": "ملحق (8): مواصفات وسمات الخريج (Graduate Attributes)"},
        {"id": "9", "title": "ملحق (9): مصفوفة مواءمة سمات الخريج (GA) مع مخرجات التعلم (PILOs)"},
        {"id": "10", "title": "ملحق (10): مواءمة مخرجات التعلم وسمات الخريج مع المعايير الوطنية المرجعية (NARS)"},
        {"id": "11", "title": "ملحق (11): مصفوفة مواءمة مخرجات البرنامج PILOs مع معايير الاعتماد الدولي"},
        {"id": "12", "title": "ملحق (12): محاور ومجالات المحتوى المعرفي للبرنامج والأوزان النسبية"},
        {"id": "13", "title": "ملحق (13): آلية ترميز المقررات الدراسية وتوزيعها على الفصول"},
        {"id": "14", "title": f"ملحق (14): خريطة المنهج الشاملة (Curriculum Map: {cmap_count} Courses × {len(pilos)} PILOs)"},
        {"id": "15", "title": "ملحق (15): الخطة الدراسية الفصلية المتقابلة (فصل أول × فصل ثانٍ)"},
        {"id": "16", "title": "ملحق (16): هيكل البرنامج وتصنيف المقررات حسب المتطلبات"},
        {"id": "17", "title": f"ملحق (17): دليل توصيفات المقررات المختصر ({len(spec_courses)} Courses)"},
        {"id": "18", "title": "ملحق (18): سجل وثائق توصيف وخطط المقررات الدراسية المعتمدة"},
        {"id": "19", "title": "ملحق (19): السير الذاتية لفريق إعداد وثيقة توصيف البرنامج"},
        {"id": "21", "title": "ملحق (21): مواصفات المقررات والخطّة الدراسية للبرنامج"},
    ]

    selected_annex_title = ""
    for it in annex_catalog:
        if it["id"] == selected_annex:
            selected_annex_title = it["title"]
            break

    context.update(
        {
            "selected_annex": selected_annex,
            "selected_annex_title": selected_annex_title,
            "annex_catalog": annex_catalog,
            "bodies_refs": bodies_refs,
            "bodies_with_outcomes": bodies_with_outcomes,
            "uni_refs": uni_refs,
            "uni_avg_ch": uni_avg_ch,
            "nars_refs": nars_refs,
            "annex3_rows": annex3_rows,
            "annex5_rows": annex5_rows,
            "annex6_rows": annex6_rows,
            "annex9_rows": annex9_rows,
            "nars_los": nars_los,
            "annex10_rows": annex10_rows,
            "abet_los": abet_los,
            "annex1_rich_html": annex1_rich_html,
            "annex11_rows": annex11_rows,
            "annex11_domains": annex11_domains,
            "annex11_body_label": annex11_body_label,
            "annex12_data": annex12_data,
            "annex12_rows": annex12_rows,
            "annex12_grand_courses": annex12_data["grand_courses"],
            "annex12_grand_ch": annex12_data["grand_ch"],
            "annex13_coding_rows": annex13_coding_rows,
            "annex15_levels": annex15_levels,
            "annex17_offerings": expanded_offs,
            "annex18_rows": annex18_rows,
            "course_specs": annex18_rows,
            "prep_team": prep_team,
            "annex21_course_specs_url": (
                f"{reverse('course_specs:dashboard')}?program={program.pk}"
                if program
                else reverse("course_specs:dashboard")
            ),
            "lo_map_by_id": lo_map_by_id,
            "lo_map_by_code": lo_map_by_code,
        }
    )
    return render(request, "program_specs/program_annexes_pdf.html", context)


@login_required
def export_program_annexes_docx(request, spec_id=None):
    from program_specs.services.annexes_docx import (
        _normalize_annex_key,
        generate_program_annexes_docx,
    )

    spec = _get_spec_or_404(spec_id, user=request.user)
    raw_annex_num = request.GET.get("annex", "").strip() or None
    annex_num = None
    if raw_annex_num is not None:
        annex_num = _normalize_annex_key(raw_annex_num)
        if annex_num is None:
            raise Http404(f"الملحق المطلوب ({raw_annex_num}) غير موجود.")
    base_url = request.build_absolute_uri("/").rstrip("/")
    docx_io = generate_program_annexes_docx(spec.pk, annex_num=annex_num, base_url=base_url)

    prog_code = spec.academic_program_id.program_code if spec.academic_program_id else f"spec_{spec.pk}"
    suffix = f"_Annex_{annex_num}" if annex_num else "_All_19_Annexes"
    filename = f"Program_Annexes_{prog_code}_v{spec.version_number}{suffix}.docx"

    response = HttpResponse(
        docx_io.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def export_single_annex_docx(request, annex_num, spec_id=None):
    from program_specs.services.annexes_docx import (
        ANNEX_CATALOG_META,
        _normalize_annex_key,
        generate_program_annexes_docx,
    )

    spec = _get_spec_or_404(spec_id, user=request.user)
    key = _normalize_annex_key(annex_num)
    if key not in {m[0] for m in ANNEX_CATALOG_META}:
        raise Http404(f"الملحق المطلوب ({annex_num}) غير موجود.")

    base_url = request.build_absolute_uri("/").rstrip("/")
    docx_io = generate_program_annexes_docx(spec.pk, annex_num=key, base_url=base_url)
    prog_code = spec.academic_program_id.program_code if spec.academic_program_id else f"spec_{spec.pk}"
    safe_key = "07b" if key == "-" else key.zfill(2)
    filename = f"Annex_{safe_key}_{prog_code}_v{spec.version_number}.docx"

    response = HttpResponse(
        docx_io.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def export_program_annexes_zip(request, spec_id=None):
    from program_specs.services.annexes_docx import generate_program_annexes_zip

    spec = _get_spec_or_404(spec_id, user=request.user)
    base_url = request.build_absolute_uri("/").rstrip("/")
    zip_io = generate_program_annexes_zip(spec.pk, base_url=base_url)

    prog_code = spec.academic_program_id.program_code if spec.academic_program_id else f"spec_{spec.pk}"
    filename = f"Program_Annexes_1_to_19_{prog_code}_v{spec.version_number}.zip"

    response = HttpResponse(zip_io.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
