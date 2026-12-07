"""
السجل الأكاديمي الرسمي المعتمد ومركز الوثائق (academic_structure — 100% Read-Only Official Registry).

الحوكمة المعتمدة في AQMAS (Single Source of Truth):
- إدارة المؤسسة والوحدات الأكاديمية وتأسيس البرامج وتعيين الأعضاء تتم حصراً من بوابة مدير النظام (/manage/).
- إعداد وتعديل ومراجعة واعتماد توصيف البرامج يتم حصراً في ورشة توصيف البرامج (/program-specs/).
- عند الاعتماد النهائي من ضابط الجودة تُرحَّل الصيغة المعتمدة تلقائياً إلى academic_structure، وتعرض هذه البوابة
  السجل الرسمي المعتمد للقراءة والمعاينة وتصدير الوثائق الرسمية فقط ضمن النطاق التنظيمي لكل مستخدم.
"""

from __future__ import annotations

import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from academic_structure.models import (
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    CourseOffering,
    Domain,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)
from academic_structure.services.study_plan_helpers import build_study_plan_context
from academic_structure.views import (
    _build_caqa_10_row_structure,
    _parse_training_assessment_rows,
)
from core.context_processors import get_ssot_context, resolve_active_university
from core.models import ApprovalStatus
from core.services import audit_program_validation_gates, resolve_spec_signatories
from program_specs.models import (
    GraduateSpecification,
    MappingPILOsWithCourse,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
)
from program_specs.services.alignment_helpers import normalize_coverage_code
from program_specs.services.annexes_docx import ANNEX_CATALOG_META
from program_specs.services.workflow_permissions import (
    can_access_program,
    get_accessible_programs_qs,
    get_accessible_unit_ids,
    get_user_role_profile,
)


_LEVEL_TITLES = {
    1: "المستوى الأول (السنة الأولى)",
    2: "المستوى الثاني (السنة الثانية)",
    3: "المستوى الثالث (السنة الثالثة)",
    4: "المستوى الرابع (السنة الرابعة)",
    5: "المستوى الخامس (السنة الخامسة)",
    6: "المستوى السادس (السنة السادسة)",
}

_TAB_ALIASES = {
    "identity": "identity",
    "overview": "identity",
    "policies": "identity",
    "outcomes": "outcomes",
    "registry": "outcomes",
    "plan": "plan",
    "documents": "documents",
}

_READONLY_GOVERNANCE_MSG = (
    "السجل الرسمي المعتمد (/structure/) مخصص للقراءة والمعاينة وتصدير الوثائق المعتمدة فقط. "
    "لإعداد أو تحديث توصيف البرنامج والمخرجات والخطة، استخدم ورشة توصيف البرامج (/program-specs/)؛ "
    "ولإدارة الهيكل التنظيمي أو إنشاء برامج جديدة، استخدم بوابة إدارة النظام (/manage/)."
)


def _get_approved_spec_for_program(program: AcademicProgram) -> ProgramSpecification | None:
    return (
        ProgramSpecification.objects.filter(
            academic_program_id=program,
            status=ApprovalStatus.APPROVED,
        )
        .prefetch_related("preparation_team")
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )


def _build_annexes_catalog(spec: ProgramSpecification | None) -> list[dict]:
    if spec is None:
        return []
    return [
        {
            "index_num": f"{idx:02d}",
            "key": key,
            "title_ar": re.sub(r"^ملحق\s*\([^)]+\)\s*:\s*", "", title_ar).strip(),
            "title_en": re.sub(r"^Annex\s*\([^)]+\)\s*:\s*", "", title_en, flags=re.IGNORECASE).strip(),
            "is_landscape": is_land,
            "preview_url": f"{reverse('print_program_annexes', args=[spec.pk])}?annex={key}",
            "docx_url": reverse("export_single_annex", args=[spec.pk, key]),
        }
        for idx, (key, title_ar, title_en, _fn, is_land) in enumerate(ANNEX_CATALOG_META, start=1)
    ]


# ==============================================================================
# 1. بوابة السجل الأكاديمي الرسمي المعتمد (/structure/)
# ==============================================================================


@login_required
def programs_hub_view(request):
    """
    السجل الرسمي المعتمد للبرامج الأكاديمية (100% Read-Only):
    يعرض شجرة الجامعة والوحدات والبرامج المعتمدة ضمن النطاق التنظيمي المصرح للمستخدم فقط.
    """
    if request.method == "POST":
        messages.info(request, _READONLY_GOVERNANCE_MSG)
        return redirect("academic_structure:programs_hub")

    university = resolve_active_university()
    accessible_unit_ids = get_accessible_unit_ids(request.user)

    programs = list(
        get_accessible_programs_qs(request.user)
        .select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
        )
        .order_by("order", "program_code", "pk")
    )
    program_ids = [p.pk for p in programs]

    # عزل شجرة الكليات والأقسام بصرامة ضمن نطاق صلاحية المستخدم فقط
    if accessible_unit_ids is None:
        faculties = list(
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY)
            .select_related("parent_unit_id")
            .order_by("order", "pk")
        )
        departments = list(
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT)
            .select_related("parent_unit_id")
            .order_by("order", "pk")
        )
    else:
        prog_dept_ids = {p.academic_unit_id_id for p in programs if p.academic_unit_id_id}
        scoped_dept_ids = set(accessible_unit_ids) | prog_dept_ids
        departments = list(
            AcademicUnit.objects.filter(
                unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
                pk__in=scoped_dept_ids,
            )
            .select_related("parent_unit_id")
            .order_by("order", "pk")
        )
        scoped_fac_ids = set(accessible_unit_ids) | {
            d.parent_unit_id_id for d in departments if d.parent_unit_id_id
        }
        faculties = list(
            AcademicUnit.objects.filter(
                unit_type_2=AcademicUnit.UnitType2.FACULTY,
                pk__in=scoped_fac_ids,
            )
            .select_related("parent_unit_id")
            .order_by("order", "pk")
        )

    # تقييد الاستعلامات بالبرامج المصرح للمستخدم بالوصول إليها فقط
    latest_spec_by_prog: dict[int, ProgramSpecification] = {}
    approved_spec_by_prog: dict[int, ProgramSpecification] = {}
    if program_ids:
        for sp in ProgramSpecification.objects.filter(
            academic_program_id_id__in=program_ids
        ).order_by("-is_active", "-version_number", "-pk"):
            latest_spec_by_prog.setdefault(sp.academic_program_id_id, sp)
            if sp.status == ApprovalStatus.APPROVED:
                approved_spec_by_prog.setdefault(sp.academic_program_id_id, sp)

    plans_by_prog: dict[int, StudyPlan] = {}
    if program_ids:
        for pl in StudyPlan.objects.filter(
            academic_program_id_id__in=program_ids
        ).order_by("-is_active", "-pk"):
            plans_by_prog.setdefault(pl.academic_program_id_id, pl)

    cards = []
    approved_programs_count = 0
    for prog in programs:
        plan = plans_by_prog.get(prog.pk)
        offerings_cnt = (
            CourseOffering.objects.filter(study_plan=plan)
            .exclude(course__elective_mode=Course.ElectiveMode.ELECTIVE_OPTION)
            .count()
            if plan
            else 0
        )
        domains_cnt = Domain.objects.filter(academic_program_id=prog).count()
        scales_cnt = ProgramGradingScale.objects.filter(academic_program_id=prog).count()
        strats_cnt = TeachingStrategy.objects.filter(academic_program_id=prog).count()
        approved_pilos_cnt = ProgramPILOs.objects.filter(academic_program_id=prog).count()
        approved_pos_cnt = ProgramObjective.objects.filter(academic_program_id=prog).count()

        approved_spec = approved_spec_by_prog.get(prog.pk)
        primary_spec = latest_spec_by_prog.get(prog.pk)
        if approved_spec is not None:
            approved_programs_count += 1
        audit = audit_program_validation_gates(primary_spec) if primary_spec else None

        dept = prog.academic_unit_id
        fac = dept.parent_unit_id if dept else None

        cards.append(
            {
                "program": prog,
                "department": dept,
                "faculty": fac,
                "active_plan": plan,
                "offerings_count": offerings_cnt,
                "domains_count": domains_cnt,
                "scales_count": scales_cnt,
                "strategies_count": strats_cnt,
                "approved_pilos_count": approved_pilos_cnt,
                "approved_pos_count": approved_pos_cnt,
                "approved_spec": approved_spec,
                "primary_spec": primary_spec,
                "audit": audit,
            }
        )

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "academic_structure",
            "university_unit": university,
            "faculties": faculties,
            "departments": departments,
            "program_cards": cards,
            "approved_programs_count": approved_programs_count,
            "total_programs_count": len(cards),
        }
    )
    return render(request, "academic_structure/portal/programs_hub.html", context)


# ==============================================================================
# 2. صفحة السجل الرسمي المعتمد للبرنامج (/structure/programs/<id>/) — 4 تبويبات للقراءة فقط
# ==============================================================================


@login_required
def program_setup_view(request, program_id: int):
    """
    السجل الأكاديمي الرسمي المعتمد ومركز وثائق البرنامج (100% Read-Only):
    1) identity  : الهوية واللوائح والتجهيزات
    2) outcomes  : الأهداف والمخرجات والمواءمات (PO×PILO, GA×PILO, PILO×Strategies)
    3) plan      : الخطة الدراسية والمقررات وخريطة المنهج المعتمدة
    4) documents : الوثائق الرسمية المعتمدة (CAQA AR/EN/PDF/DOCX + الملاحق 1–19 + بطاقة المخرجات)
    """
    program = get_object_or_404(
        AcademicProgram.objects.select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
            "academic_unit_id__parent_unit_id__parent_unit_id",
        ),
        pk=program_id,
    )
    if not can_access_program(request.user, program):
        messages.error(request, "غير مصرح لك بالوصول إلى برنامج أكاديمي خارج نطاق وحدتك الأكاديمية.")
        return redirect(get_user_role_profile(request.user)["home_url"])

    raw_tab = (request.GET.get("tab") or "identity").strip().lower()
    active_tab = _TAB_ALIASES.get(raw_tab, "identity")
    tab_url = f"{reverse('academic_structure:program_setup', args=[program.pk])}?tab={active_tab}"

    if request.method == "POST":
        messages.info(request, _READONLY_GOVERNANCE_MSG)
        return redirect(tab_url)

    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    primary_spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )
    approved_spec = _get_approved_spec_for_program(program)

    plan_ctx = build_study_plan_context(program, include_empty_req_rows=True)
    active_plan = plan_ctx["study_plan"]

    # إحصاءات سريعة لعرضها على شريط التبويبات
    tab_counts = {
        "pilos": ProgramPILOs.objects.filter(academic_program_id=program).count(),
        "courses": len(plan_ctx["offerings"]),
        "annexes": len(ANNEX_CATALOG_META) if approved_spec else 0,
    }

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "academic_structure",
            "program": program,
            "dept": dept,
            "faculty": faculty,
            "univ": univ,
            "active_tab": active_tab,
            "primary_spec": primary_spec,
            "approved_spec": approved_spec,
            "active_plan": active_plan,
            "tab_counts": tab_counts,
            "effective_passing_grade": program.get_effective_passing_grade(),
        }
    )

    if active_tab == "identity":
        project_items = (
            list(
                ProjectAssessmentItem.objects.filter(
                    program_specification=approved_spec
                ).order_by("display_order", "pk")
            )
            if approved_spec
            else []
        )
        total_project_marks = sum(pi.marks_distribution for pi in project_items) if project_items else 0
        training_rows = (
            _parse_training_assessment_rows(approved_spec.training_assessment, is_arabic=True)
            if approved_spec
            else []
        )
        prep_team = list(approved_spec.preparation_team.all()) if approved_spec else []
        signatories = resolve_spec_signatories(spec=approved_spec, program=program)

        context.update(
            {
                "univ_objectives": (
                    list(AcademicUnitObjective.objects.filter(academic_unit_id=univ).order_by("order", "pk"))
                    if univ
                    else []
                ),
                "faculty_objectives": (
                    list(AcademicUnitObjective.objects.filter(academic_unit_id=faculty).order_by("order", "pk"))
                    if faculty
                    else []
                ),
                "dept_objectives": (
                    list(AcademicUnitObjective.objects.filter(academic_unit_id=dept).order_by("order", "pk"))
                    if dept
                    else []
                ),
                "policies": list(
                    ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "grading_scales": list(
                    ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
                        "-min_score", "order", "pk"
                    )
                ),
                "facilities": list(
                    FacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "program_assessments": list(
                    ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "project_items": project_items,
                "total_project_marks": total_project_marks,
                "training_rows": training_rows,
                "promising_jobs": list(
                    PromisingJob.objects.filter(academic_program_id=program).order_by(
                        "job_order", "job_title", "pk"
                    )
                ),
                "prep_team": prep_team,
                "signatories": signatories,
            }
        )

    elif active_tab == "outcomes":
        official_pos = list(
            ProgramObjective.objects.filter(academic_program_id=program).order_by(
                "order", "objective_id", "pk"
            )
        )
        official_pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program)
            .prefetch_related("objectives")
            .order_by("pilos_type", "order", "plo_code", "pk")
        )
        official_gas = list(
            GraduateAttribute.objects.filter(academic_program_id=program).order_by(
                "order", "attribute_code", "pk"
            )
        )
        teaching_strategies = list(
            TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
        )
        assessment_strategies = list(
            AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
        )

        # 1. مصفوفة PO × PILO من ProgramPILOs.objectives المُرَحّلة
        for p in official_pilos:
            linked_po_ids = {o.pk for o in p.objectives.all()}
            p.po_flags = [po.pk in linked_po_ids for po in official_pos]

        # 2. مصفوفة GA × PILO مقصورة حصراً على الإصدار المعتمد approved_spec
        ga_pilo_map: dict[int, set[int]] = {}
        if approved_spec is not None:
            for gs in (
                GraduateSpecification.objects.filter(program_specification_id=approved_spec)
                .prefetch_related("pilos")
            ):
                if gs.graduate_attribute_id:
                    ga_pilo_map[gs.graduate_attribute_id] = {
                        p.pk for p in gs.pilos.all()
                    }
        ga_pilo_rows = []
        for ga in official_gas:
            linked_p_ids = ga_pilo_map.get(ga.pk, set())
            ga_pilo_rows.append(
                {
                    "ga": ga,
                    "flags": [p.pk in linked_p_ids for p in official_pilos],
                }
            )

        # 3. مصفوفة PILO × استراتيجيات التدريس والتقييم مقصورة حصراً على approved_spec
        psa_by_pilo: dict[int, PILOStrategyAlignment] = {}
        if approved_spec is not None:
            for psa in (
                PILOStrategyAlignment.objects.filter(program_specification=approved_spec)
                .prefetch_related("teaching_strategies", "assessment_strategies")
            ):
                if psa.pilo_id:
                    psa_by_pilo[psa.pilo_id] = psa

        pilo_strategy_rows = []
        for p in official_pilos:
            psa = psa_by_pilo.get(p.pk)
            ts_ids = {t.pk for t in psa.teaching_strategies.all()} if psa else set()
            as_ids = {a.pk for a in psa.assessment_strategies.all()} if psa else set()
            pilo_strategy_rows.append(
                {
                    "pilo": p,
                    "ts_flags": [t.pk in ts_ids for t in teaching_strategies],
                    "as_flags": [a.pk in as_ids for a in assessment_strategies],
                    "ts_names": [t.teaching_strategy_name for t in teaching_strategies if t.pk in ts_ids],
                    "as_names": [a.assessment_strategy_name for a in assessment_strategies if a.pk in as_ids],
                }
            )

        context.update(
            {
                "official_pos": official_pos,
                "official_pilos": official_pilos,
                "official_gas": official_gas,
                "ga_pilo_rows": ga_pilo_rows,
                "teaching_strategies": teaching_strategies,
                "assessment_strategies": assessment_strategies,
                "pilo_strategy_rows": pilo_strategy_rows,
            }
        )

    elif active_tab == "plan":
        domains = list(
            Domain.objects.filter(academic_program_id=program).order_by("order", "theme_code", "pk")
        )
        offerings = plan_ctx["offerings"]
        elective_groups = plan_ctx["elective_groups"]
        all_plan_and_option_courses = plan_ctx["all_plan_and_option_courses"]
        caqa_rows, caqa_total_courses, caqa_total_hours = _build_caqa_10_row_structure(
            offerings, is_arabic=True
        )

        # حساب إحصاءات كل مجال معرفي بدقة من الخطة النشطة (فصل مقررات الخطة عن الخيارات الاختيارية)
        total_ch_float = float(caqa_total_hours or 0)
        option_courses = plan_ctx["elective_option_courses"]
        for d in domains:
            d_offs = [
                o
                for o in offerings
                if (o.domain_id == d.pk or o.course.domain_id == d.pk)
                and not o.course.is_plan_elective_slot
            ]
            d_opts = [opt for opt in option_courses if opt.domain_id == d.pk]
            d.plan_courses_cnt = len(d_offs)
            d.option_courses_cnt = len(d_opts)
            d.courses_cnt = d.plan_courses_cnt + d.option_courses_cnt
            d.credits_sum = sum(float(o.course.credit_hours or 0) for o in d_offs)
            d.weight_pct = (
                round((d.credits_sum / total_ch_float) * 100.0, 1) if total_ch_float > 0 else 0.0
            )

        # بناء شبكة المستويات ديناميكياً من 1 وحتى max(duration_years, max_offering_level, 4) (دعم المستويات 5 و 6)
        offs_by_slot: dict[tuple[int, int], list[CourseOffering]] = {}
        options_by_slot_pk = {
            grp["slot_course"].pk: grp["option_courses"] for grp in elective_groups
        }
        max_offering_level = 0
        for off in offerings:
            l_n = int(
                off.academic_level.level_number
                if (off.academic_level and str(off.academic_level.level_number).isdigit())
                else (off.course.level_number or 1)
            )
            s_n = int(
                off.academic_level.semester_number
                if (off.academic_level and str(off.academic_level.semester_number).isdigit())
                else (off.course.semester_number or 1)
            )
            if l_n > max_offering_level:
                max_offering_level = l_n
            off.slot_options = options_by_slot_pk.get(off.course_id, [])
            offs_by_slot.setdefault((l_n, s_n), []).append(off)

        max_level = max(int(program.duration_years or 4), max_offering_level, 4)
        visual_levels = []
        for l_num in range(1, max_level + 1):
            sem_pair = []
            for s_num in (1, 2):
                s_items = offs_by_slot.get((l_num, s_num), [])
                ch_sum = sum(float(it.course.credit_hours or 0) for it in s_items)
                sem_pair.append(
                    {
                        "level_number": l_num,
                        "semester_number": s_num,
                        "title": "الفصل الدراسي الأول" if s_num == 1 else "الفصل الدراسي الثاني",
                        "items": s_items,
                        "courses_count": len(s_items),
                        "total_credits": int(ch_sum) if ch_sum.is_integer() else round(ch_sum, 2),
                    }
                )
            visual_levels.append(
                {
                    "level_number": l_num,
                    "level_title": _LEVEL_TITLES.get(l_num, f"المستوى {l_num}"),
                    "semesters": sem_pair,
                }
            )

        # خريطة المنهج المعتمدة (مقصورة حصراً على approved_spec وشاملةً لمقررات الخطة + الخيارات الاختيارية)
        official_pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program).order_by(
                "pilos_type", "order", "plo_code", "pk"
            )
        )
        pilo_ids = [p.pk for p in official_pilos]
        all_course_ids = [c.pk for c in all_plan_and_option_courses]
        approved_cells: dict[tuple[int, int], str] = {}
        if approved_spec is not None and pilo_ids and all_course_ids:
            for m in MappingPILOsWithCourse.objects.filter(
                learning_outcomes_linking_id__program_specification_id=approved_spec,
                course_id__in=all_course_ids,
                pilo_id__in=pilo_ids,
                course__isnull=False,
                pilo__isnull=False,
            ):
                approved_cells[(m.course_id, m.pilo_id)] = normalize_coverage_code(m.level)

        official_cmap_rows = []
        for crs in all_plan_and_option_courses:
            row_cells = [approved_cells.get((crs.pk, p.pk), "") for p in official_pilos]
            official_cmap_rows.append(
                {
                    "course": crs,
                    "is_option": crs.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION,
                    "is_slot": crs.elective_mode == Course.ElectiveMode.PLAN_SLOT,
                    "cells": row_cells,
                }
            )

        context.update(
            {
                "domains": domains,
                "caqa_rows": caqa_rows,
                "caqa_total_courses": caqa_total_courses,
                "caqa_total_hours": caqa_total_hours,
                "visual_levels": visual_levels,
                "elective_groups": elective_groups,
                "elective_groups_total": plan_ctx["elective_groups_total"],
                "official_pilos": official_pilos,
                "official_cmap_rows": official_cmap_rows,
            }
        )

    else:
        # التبويب 4: مركز الوثائق الرسمية المعتمدة (CAQA AR/EN/PDF/DOCX + الملاحق 1–19 + بطاقة المخرجات)
        context.update(
            {
                "annexes_list": _build_annexes_catalog(approved_spec),
                "signatories": resolve_spec_signatories(spec=approved_spec, program=program),
            }
        )

    return render(request, "academic_structure/portal/program_workspace.html", context)
