"""
واجهات معاينة وطباعة وتصدير وثيقة توصيف البرنامج الأكاديمي (CAQA T3 ثنائي اللغة + Word + PDF) ومخرجات APP1.
"""

from collections import defaultdict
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
    CurriculumMap,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    ProgramProjectAssessment,
    PromisingJob,
    TeachingStrategy,
)
from academic_structure.services.pdf_generator import render_html_to_pdf
from academic_structure.services.study_plan_helpers import build_study_plan_context
from program_specs.models import (
    ProgramSpecification,
    ReferenceProgram,
)
from core.caqa_context import (
    CAQA_ATTENDANCE_SYSTEM_AR,
    CAQA_ATTENDANCE_SYSTEM_EN,
    CAQA_STUDY_SYSTEM_AR,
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
from core.context_processors import (
    _encode_file_as_data_uri,
    get_ssot_context,
    resolve_active_university,
)
from core.models import ApprovalStatus, InstitutionProfile
from core.permissions import can_access_program, get_accessible_programs_qs
from core.services import resolve_spec_signatories


def _get_accessible_program_or_404(user, program_id=None) -> AcademicProgram:
    """
    جلب البرنامج الأكاديمي ضمن نطاق صلاحيات المستخدم فقط:
    - يرفض الوصول لأي برنامج خارج نطاق وحدته الأكاديمية (Http404 لمنع تسريب وجود البرامج).
    - عند غياب program_id يبحث حصراً ضمن برامج المستخدم المصرح بها.
    """
    base_qs = AcademicProgram.objects.select_related(
        "academic_unit_id",
        "academic_unit_id__parent_unit_id",
        "academic_unit_id__parent_unit_id__parent_unit_id",
    )
    if program_id:
        program = get_object_or_404(base_qs, pk=program_id)
        if not can_access_program(user, program):
            raise Http404("غير مصرح لك بالوصول إلى هذا البرنامج الأكاديمي.")
        return program

    accessible_ids = get_accessible_programs_qs(user).values_list("pk", flat=True)
    program = base_qs.filter(pk__in=accessible_ids).order_by("order", "pk").first()
    if not program:
        raise Http404("لا يوجد برنامج أكاديمي متاح ضمن نطاق صلاحيتك.")
    return program


def get_bilingual_caqa_context(
    program_id=None, is_arabic=False, is_pdf=False, *, program: AcademicProgram | None = None
):
    """
    تجهيز السياق الكامل لقالب توصيف البرنامج الرسمي المعتمد (CAQA T3) باللغتين العربية والإنجليزية،
    مقصوراً على الإصدارات المعتمدة (status=APPROVED) وعزل بيانات كل برنامج وخطته النشطة.
    """
    if program is None:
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
        ProgramSpecification.objects.filter(
            academic_program_id=program,
            status=ApprovalStatus.APPROVED,
        )
        .prefetch_related("preparation_team")
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )

    department, faculty, university = program.get_hierarchy_chain()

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
        GraduateAttribute.objects.filter(academic_program_id=program)
        .prefetch_related("pilos")
        .order_by("order", "attribute_code")
    )

    en_domain_labels = {
        "A": "Knowledge and Understanding",
        "B": "Cognitive/Intellectual Skills",
        "C": "Practical and Professional Skills",
        "D": "General and Transferable Skills",
    }
    raw_pilos = list(
        ProgramPILOs.objects.filter(academic_program_id=program)
        .prefetch_related("objectives", "teaching_strategies", "assessment_strategies")
        .order_by("pilos_type", "order", "plo_code")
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
    assessments = [
        SimpleNamespace(
            id=a.pk,
            pk=a.pk,
            assessment_type=a.assessment_type_ar if is_arabic else a.assessment_type,
            instruments_used=a.instruments_display,
            sample=a.sample_ar if is_arabic else (a.sample or "—"),
        )
        for a in ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
    ]

    # تجهيز محوّل بيانات وثيقة التوصيف (app2.ProgramSpecification)
    team_names = [
        (member.full_name or str(member)).strip()
        for member in spec.preparation_team.all()
    ] if spec else []
    prepared_by_text = ""
    if spec and spec.prepared_by:
        prepared_by_text = spec.prepared_by
    elif team_names:
        prepared_by_text = "\n".join(team_names)

    resp_unit_str_ar = ""
    resp_unit_str_en = ""
    raw_resp_unit = program.responsible_unit or (spec.responsible_unit if spec else "")
    if raw_resp_unit:
        resp_unit_str_ar = raw_resp_unit
        resp_unit_str_en = raw_resp_unit
    elif faculty:
        resp_unit_str_ar = faculty.arabic_name or faculty.english_name or ""
        resp_unit_str_en = faculty.english_name or faculty.arabic_name or ""
    resp_unit_str = resp_unit_str_ar if is_arabic else resp_unit_str_en

    study_sys_en = CAQA_STUDY_SYSTEM_EN
    attend_sys_en = CAQA_ATTENDANCE_SYSTEM_EN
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

    promoted_proj_items = list(
        ProgramProjectAssessment.objects.filter(academic_program=program).order_by(
            "display_order", "pk"
        )
    )
    project_assessment = [
        SimpleNamespace(item=pi.item_title, marks_distribution=pi.marks_distribution)
        for pi in promoted_proj_items
    ]
    total_project_marks = (
        sum(pi.marks_distribution for pi in promoted_proj_items) if promoted_proj_items else 0
    )
    training_raw_text = program.training_assessment or (
        spec.training_assessment if spec else ""
    )
    training_assessment = _parse_training_assessment_rows(training_raw_text, is_arabic)

    if spec or promoted_proj_items or program.introduction or program.admission_qualifications:
        raw_study_sys = program.study_system or (spec.study_system if spec else "semester")
        raw_att_sys = program.attendance_system or (spec.attendance_system if spec else "compulsory")
        raw_deg = (spec.degree_type if spec else "")
        deg_label = (
            (spec.get_degree_type_display() if spec else program.degree_awarded)
            if is_arabic
            else degree_en.get(raw_deg, raw_deg or program.degree_awarded)
        )
        spec_proxy = SimpleNamespace(
            id=spec.pk if spec else None,
            pk=spec.pk if spec else None,
            degree_type=deg_label,
            responsible_unit=_ResponsibleUnitProxy(resp_unit_str),
            participators=program.participators or (spec.participators if spec else "") or "-",
            language_of_instruction=program.language_of_instruction
            or (spec.language_of_instruction if spec else "")
            or "English and Arabic",
            beginning_of_study_year=(
                spec.beginning_of_study_year.strftime("%Y-%m-%d")
                if (spec and spec.beginning_of_study_year)
                else ((spec.academic_year if spec else "") or active_year or "-")
            ),
            attendance_system=(
                CAQA_ATTENDANCE_SYSTEM_AR.get(raw_att_sys, raw_att_sys)
                if is_arabic
                else attend_sys_en.get(raw_att_sys, raw_att_sys or "Compulsory Attendance")
            ),
            place_implementation=program.place_implementation
            or (spec.place_implementation if spec else "")
            or ("الحرم الجامعي" if is_arabic else "University Campus"),
            study_system=(
                CAQA_STUDY_SYSTEM_AR.get(raw_study_sys, raw_study_sys)
                if is_arabic
                else study_sys_en.get(raw_study_sys, raw_study_sys or "Semesters")
            ),
            durationSemesters=(spec.duration_semesters if spec else None)
            or ((program.duration_years or 4) * 2),
            admission_qualifications=program.admission_qualifications
            or (spec.admission_qualifications if spec else "")
            or "-",
            prepared_by=prepared_by_text,
            last_date_approval=(
                spec.last_approval_date.strftime("%Y-%m-%d")
                if (spec and spec.last_approval_date)
                else (program.approval_date.strftime("%Y-%m-%d") if program.approval_date else "")
            ),
            introduction=_clean_intro_for_caqa_template(
                program.introduction
                or (spec.introduction or spec.specification_text if spec else "")
            ),
            mission=program.mission or (spec.mission if spec else "") or "",
        )
        reference_programs = (
            [
                _format_reference_for_caqa(r, is_arabic)
                for r in ReferenceProgram.objects.filter(program_specification_id=spec).order_by("order", "pk")
            ]
            if spec
            else []
        )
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

    if resp_unit_str_ar or resp_unit_str_en:
        spec_proxy.responsible_unit.arabic_name = resp_unit_str_ar or "-"
        spec_proxy.responsible_unit.english_name = resp_unit_str_en or "-"

    # مصفوفة PILO × استراتيجيات التدريس والتقييم + PO × PILO + GA × PILO مباشرة من academic_structure
    pilo_objs = list(raw_pilos)
    pilo_strategy_matrix = []
    for p_obj in pilo_objs:
        ts_names = [t.teaching_strategy_name for t in p_obj.teaching_strategies.all()]
        as_names = [a.assessment_strategy_name for a in p_obj.assessment_strategies.all()]
        pilo_strategy_matrix.append(
            {
                "plo_code": p_obj.plo_code,
                "pilos_text": p_obj.pilos_text,
                "teaching_strategies": ts_names,
                "assessment_strategies": as_names,
            }
        )

    po_pilo_matrix = []
    for p_obj in pilo_objs:
        linked_po_ids = {o.pk for o in p_obj.objectives.all()}
        po_pilo_matrix.append(
            {
                "plo_code": p_obj.plo_code,
                "pilos_text": p_obj.pilos_text,
                "flags": [po.pk in linked_po_ids for po in program_objs],
            }
        )

    ga_pilo_map: dict[int, set[int]] = {
        ga.pk: {p.pk for p in ga.pilos.all()} for ga in graduate_attrs
    }
    ga_pilo_matrix = [
        {
            "attribute_code": ga.attribute_code,
            "attribute_name": ga.attribute_name,
            "flags": [p_obj.pk in ga_pilo_map.get(ga.pk, set()) for p_obj in pilo_objs],
        }
        for ga in graduate_attrs
    ]

    # بناء هيكل البرنامج المعتمد (10 صفوف 1..6) والخطة الدراسية حصراً من الخطة النشطة لهذا البرنامج
    plan_ctx = build_study_plan_context(program, include_empty_req_rows=True)
    (
        program_structures,
        total_structure_courses,
        total_structure_hours,
    ) = _build_caqa_10_row_structure(plan_ctx["offerings"], is_arabic)

    plan_courses_by_sem = defaultdict(list)
    level_meta_by_sem = {}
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

    elective_groups = []
    for grp in plan_ctx["elective_groups"]:
        wrapped_opts = [_wrap_course_for_caqa_template(opt) for opt in grp.get("option_courses", [])]
        if wrapped_opts:
            c_slot = grp["slot_course"]
            elective_groups.append(
                {
                    "group_number": grp["group_number"],
                    "slot_course": c_slot,
                    "slot_code": c_slot.course_code,
                    "title": c_slot.arabic_name or f"مقرر اختياري ({grp['group_number']})",
                    "title_en": c_slot.english_name or f"Elective Course ({grp['group_number']})",
                    "level_semester": grp["level_semester"],
                    "courses": wrapped_opts,
                    "count": len(wrapped_opts),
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
    calligraphy_b64 = ssot_ctx.get("ssot_calligraphy_b64")
    if calligraphy_b64 is None:
        calligraphy_b64 = fallback_callig_b64
    qa_center_name = ssot_ctx.get("ssot_qa_center_ar") or (
        inst.qa_center_name_ar if (inst and inst.qa_center_name_ar) else "مركز التطوير وضمان الجودة"
    )
    grading_scales = list(
        ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
            "-min_score", "order", "pk"
        )
    )
    effective_passing_grade = program.get_effective_passing_grade()

    all_plan_courses_for_cmap = plan_ctx["all_plan_and_option_courses"]
    active_plan_obj = plan_ctx["study_plan"]
    cmap_lookup: dict[tuple[int, int], str] = {}
    if active_plan_obj is not None and pilo_objs and all_plan_courses_for_cmap:
        for cm in CurriculumMap.objects.filter(
            study_plan=active_plan_obj,
            course_id__in=[c.pk for c in all_plan_courses_for_cmap],
            pilo_id__in=[p.pk for p in pilo_objs],
        ):
            cmap_lookup[(cm.course_id, cm.pilo_id)] = cm.level
    curriculum_map_rows = [
        {
            "course_code": c.course_code,
            "course_name": (c.arabic_name or c.course_name) if is_arabic else (c.english_name or c.course_name),
            "is_option": c.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION,
            "cells": [cmap_lookup.get((c.pk, p.pk), "") for p in pilo_objs],
        }
        for c in all_plan_courses_for_cmap
    ]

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
        "pilo_strategy_matrix": pilo_strategy_matrix,
        "po_pilo_matrix": po_pilo_matrix,
        "ga_pilo_matrix": ga_pilo_matrix,
        "curriculum_map_rows": curriculum_map_rows,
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
        "elective_groups_total": plan_ctx["elective_groups_total"],
        "logo_b64": logo_b64,
        "calligraphy_b64": calligraphy_b64,
        **resolve_spec_signatories(spec=spec, program=program),
        "qa_center_name": qa_center_name,
        "is_arabic_template": is_arabic,
        "is_pdf": is_pdf,
    }


@login_required
def program_specification_view(request, program_id=None):
    """معاينة وثيقة توصيف البرنامج الأكاديمي (القالب الإنجليزي CAQA T3)."""
    program = _get_accessible_program_or_404(request.user, program_id)
    context = get_bilingual_caqa_context(
        program_id=program.pk, is_arabic=False, is_pdf=False, program=program
    )
    context["auto_print"] = request.GET.get("print") == "1"
    return render(request, "academic_structure/program_specification.html", context)


@login_required
def program_specification_ar_view(request, program_id=None):
    """معاينة وثيقة توصيف البرنامج الأكاديمي (القالب العربي CAQA T3)."""
    program = _get_accessible_program_or_404(request.user, program_id)
    context = get_bilingual_caqa_context(
        program_id=program.pk, is_arabic=True, is_pdf=False, program=program
    )
    context["auto_print"] = request.GET.get("print") == "1"
    return render(request, "academic_structure/program_specification_ar.html", context)


@login_required
def program_print_view(request, program_id=None):
    """فتح نافذة الطباعة المباشرة للقالب الإنجليزي CAQA T3."""
    program = _get_accessible_program_or_404(request.user, program_id)
    context = get_bilingual_caqa_context(
        program_id=program.pk, is_arabic=False, is_pdf=False, program=program
    )
    context["auto_print"] = True
    return render(request, "academic_structure/program_specification.html", context)


@login_required
def program_print_ar_view(request, program_id=None):
    """فتح نافذة الطباعة المباشرة للقالب العربي CAQA T3."""
    program = _get_accessible_program_or_404(request.user, program_id)
    context = get_bilingual_caqa_context(
        program_id=program.pk, is_arabic=True, is_pdf=False, program=program
    )
    context["auto_print"] = True
    return render(request, "academic_structure/program_specification_ar.html", context)


@login_required
def generate_program_pdf_view(request, program_id=None):
    """تصدير وتحميل ملف PDF مباشر لوثيقة توصيف البرنامج (القالب الإنجليزي CAQA T3)."""
    program = _get_accessible_program_or_404(request.user, program_id)
    context = get_bilingual_caqa_context(
        program_id=program.pk, is_arabic=False, is_pdf=True, program=program
    )
    html_string = render_to_string(
        "academic_structure/program_specification.html", context=context, request=request
    )
    pdf_bytes = render_html_to_pdf(html_string)
    code = program.program_code or "Program"
    disposition = "inline" if request.GET.get("inline") == "1" else "attachment"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'{disposition}; filename="Program_Specification_{code}.pdf"'
    return response


@login_required
def generate_program_ar_pdf_view(request, program_id=None):
    """تصدير وتحميل ملف PDF مباشر لوثيقة توصيف البرنامج (القالب العربي CAQA T3)."""
    program = _get_accessible_program_or_404(request.user, program_id)
    context = get_bilingual_caqa_context(
        program_id=program.pk, is_arabic=True, is_pdf=True, program=program
    )
    html_string = render_to_string(
        "academic_structure/program_specification_ar.html", context=context, request=request
    )
    pdf_bytes = render_html_to_pdf(html_string)
    code = program.program_code or "Program"
    disposition = "inline" if request.GET.get("inline") == "1" else "attachment"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'{disposition}; filename="Program_Specification_AR_{code}.pdf"'
    return response


@login_required
def print_academic_program(request, program_id=None):
    """معاينة وطباعة بطاقة ومخرجات وخطة البرنامج الأكاديمي المعتمدة (APP1)."""
    program = _get_accessible_program_or_404(request.user, program_id)
    approved_spec = (
        ProgramSpecification.objects.filter(
            academic_program_id=program,
            status=ApprovalStatus.APPROVED,
        )
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )

    dept, faculty, univ = program.get_hierarchy_chain()

    univ_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=univ).order_by("order", "pk") if univ else []
    fac_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=faculty).order_by("order", "pk") if faculty else []
    dept_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=dept).order_by("order", "pk") if dept else []
    prog_objectives = ProgramObjective.objects.filter(academic_program_id=program).order_by(
        "order", "objective_id"
    )

    pilos = list(
        ProgramPILOs.objects.filter(academic_program_id=program)
        .prefetch_related("objectives", "teaching_strategies", "assessment_strategies")
        .order_by("pilos_type", "order", "plo_code")
    )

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

    grad_attributes = list(
        GraduateAttribute.objects.filter(academic_program_id=program)
        .prefetch_related("pilos")
        .order_by("order", "attribute_code")
    )
    teaching_strategies = list(
        TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    assessment_strategies = list(
        AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    policies = list(
        ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    facilities = list(
        FacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    assessments = list(
        ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    promising_jobs = list(
        PromisingJob.objects.filter(academic_program_id=program).order_by("job_order", "job_title", "pk")
    )

    # GA × PILO و PILO × Strategies مباشرة من السجل الرسمي في academic_structure
    ga_pilo_matrix = [
        {
            "code": ga.attribute_code,
            "name": ga.attribute_name,
            "matches": [p.pk in {lp.pk for lp in ga.pilos.all()} for p in pilos],
        }
        for ga in grad_attributes
    ]
    pilo_strategy_matrix = [
        {
            "plo_code": p.plo_code,
            "domain": p.domain_name,
            "teaching": [t.teaching_strategy_name for t in p.teaching_strategies.all()],
            "assessment": [a.assessment_strategy_name for a in p.assessment_strategies.all()],
        }
        for p in pilos
    ]

    plan_context = build_study_plan_context(program, include_empty_req_rows=True)
    all_cmap_courses = plan_context["all_plan_and_option_courses"]
    active_plan_obj = plan_context["study_plan"]
    cmap_lookup: dict[tuple[int, int], str] = {}
    if active_plan_obj is not None and pilos and all_cmap_courses:
        for cm in CurriculumMap.objects.filter(
            study_plan=active_plan_obj,
            course_id__in=[c.pk for c in all_cmap_courses],
            pilo_id__in=[p.pk for p in pilos],
        ):
            cmap_lookup[(cm.course_id, cm.pilo_id)] = cm.level
    curriculum_map_rows = [
        {
            "course": c,
            "is_option": c.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION,
            "cells": [cmap_lookup.get((c.pk, p.pk), "") for p in pilos],
        }
        for c in all_cmap_courses
    ]

    ssot_ctx = _load_ssot_context()
    fallback_logo_b64, fallback_callig_b64 = _resolve_header_images_b64()
    logo_b64 = ssot_ctx.get("ssot_logo_b64") or fallback_logo_b64
    calligraphy_b64 = ssot_ctx.get("ssot_calligraphy_b64")
    if calligraphy_b64 is None:
        calligraphy_b64 = fallback_callig_b64

    context = {
        **ssot_ctx,
        "ssot_logo_b64": logo_b64,
        "ssot_calligraphy_b64": calligraphy_b64,
        "academic_year": (
            approved_spec.academic_year
            if approved_spec and approved_spec.academic_year
            else (ssot_ctx.get("ssot_active_academic_year") or "")
        ),
        "program": program,
        "approved_spec": approved_spec,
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
        "ga_pilo_matrix": ga_pilo_matrix,
        "teaching_strategies": teaching_strategies,
        "assessment_strategies": assessment_strategies,
        "pilo_strategy_matrix": pilo_strategy_matrix,
        "policies": policies,
        "grading_scales": ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
            "-min_score", "order", "pk"
        ),
        "effective_passing_grade": program.get_effective_passing_grade(),
        "facilities": facilities,
        "assessments": assessments,
        "promising_jobs": promising_jobs,
        "curriculum_map_rows": curriculum_map_rows,
        **plan_context,
        **resolve_spec_signatories(spec=approved_spec, program=program),
    }
    return render(request, "academic_structure/program_outcomes_pdf.html", context)
