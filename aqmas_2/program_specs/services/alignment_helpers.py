import json
from collections import defaultdict
from decimal import Decimal
from types import SimpleNamespace

from django.db import models, transaction

from academic_structure.models import (
    AcademicLevel,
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
from program_specs.models import (
    CoursesLinking,
    Domain as RefDomain,
    GraduateSpecification,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceProgram,
)
from core.models import AcademicStaff


COVERAGE_DISPLAY_MAP = {
    MappingPILOsWithCourse.Level.INTRODUCTORY: "I",
    MappingPILOsWithCourse.Level.INTERMEDIATE: "M",
    MappingPILOsWithCourse.Level.ADVANCED: "A",
}

COVERAGE_INPUT_MAP = {
    "I": MappingPILOsWithCourse.Level.INTRODUCTORY,
    "INTRODUCTORY": MappingPILOsWithCourse.Level.INTRODUCTORY,
    "M": MappingPILOsWithCourse.Level.INTERMEDIATE,
    "INTERMEDIATE": MappingPILOsWithCourse.Level.INTERMEDIATE,
    "P": MappingPILOsWithCourse.Level.INTERMEDIATE,
    "A": MappingPILOsWithCourse.Level.ADVANCED,
    "ADVANCED": MappingPILOsWithCourse.Level.ADVANCED,
}

PILO_DOMAIN_LABELS = dict(ProgramPILOs.PILOsType.choices)


def normalize_coverage_code(raw_level):
    """Map stored or submitted level values strictly to 'I', 'M', 'A', or ''."""
    if not raw_level:
        return ""
    key = str(raw_level).strip()
    if key in COVERAGE_DISPLAY_MAP:
        return COVERAGE_DISPLAY_MAP[key]
    upper = key.upper()
    if upper in ("I", "M", "A"):
        return upper
    if upper == "P":
        return "M"
    mapped = COVERAGE_INPUT_MAP.get(upper)
    return COVERAGE_DISPLAY_MAP.get(mapped, "")


def _expand_plan_and_option_offerings(active_plan, raw_offerings):
    """
    يفصل عروض الخطة الفعلية (شاملة plan_slot بدون تكرار الساعات) عن القائمة الموسعة
    الشاملة للخيارات الفرعية التابعة للمقررات الاختيارية (elective_option) لأغراض خريطة المنهج ووصف المقررات.
    """
    plan_offerings = [
        off for off in raw_offerings if getattr(off.course, "elective_mode", "") != "elective_option"
    ]
    expanded_offerings = []
    program_courses = []
    seen = set()

    for off in plan_offerings:
        c = off.course
        if c.pk not in seen:
            seen.add(c.pk)
            program_courses.append(c)
        expanded_offerings.append(off)

        if getattr(c, "elective_mode", "") == "plan_slot":
            opts = list(
                Course.objects.filter(
                    elective_mode="elective_option",
                    parent_elective_course=c,
                )
                .select_related("domain", "pre_request", "course_request", "parent_elective_course")
                .order_by("order_in_domain", "course_code", "pk")
            )
            for opt in opts:
                if opt.pk in seen:
                    continue
                seen.add(opt.pk)
                program_courses.append(opt)
                expanded_offerings.append(
                    SimpleNamespace(
                        pk=None,
                        id=None,
                        study_plan=active_plan,
                        course=opt,
                        course_id=opt.pk,
                        academic_level=off.academic_level,
                        semester_number=off.semester_number,
                        domain=opt.domain or off.domain,
                        is_elective_option=True,
                        parent_slot=c,
                    )
                )

    return plan_offerings, expanded_offerings, program_courses


def get_program_study_plan_data(program, spec=None):
    """Return active StudyPlan context, offerings, and Course objects strictly for one program."""
    active_plan = (
        StudyPlan.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-pk")
        .first()
    )
    if not active_plan:
        return None, None, [], []

    study_plan_ctx = build_study_plan_context(program)
    raw_offerings = list(study_plan_ctx.get("offerings") or [])
    if not raw_offerings:
        raw_offerings = list(
            CourseOffering.objects.filter(study_plan=active_plan)
            .select_related("course", "academic_level", "domain")
            .order_by("academic_level__level_number", "semester_number", "course__course_code")
        )
    plan_offerings, expanded_offerings, program_courses = _expand_plan_and_option_offerings(
        active_plan, raw_offerings
    )
    if isinstance(study_plan_ctx, dict):
        study_plan_ctx["offerings"] = plan_offerings
        study_plan_ctx["all_plan_and_option_offerings"] = expanded_offerings
        study_plan_ctx["all_plan_and_option_courses"] = program_courses
    return active_plan, study_plan_ctx, plan_offerings, program_courses


def _format_ref_label(ref):
    title = ref.university_name or ref.program_accrediting_body or f"مرجع #{ref.pk}"
    type_label = (
        ref.get_reference_type_display()
        if hasattr(ref, "get_reference_type_display")
        else ref.reference_type
    )
    return f"{title} ({type_label})"


def get_grouped_reference_options(spec):
    """Build single-spec ReferenceProgram groups and cascading JSON for UI dropdowns."""
    refs = list(
        ReferenceProgram.objects.filter(program_specification_id=spec)
        .prefetch_related(
            "reference_objective",
            "learning_outcomes",
            "course_reference_program",
        )
        .order_by("reference_type", "pk")
    )

    ref_objectives_grouped = []
    ref_outcomes_grouped = []
    ref_courses_grouped = []
    cascade_payload = {}

    for ref in refs:
        label = _format_ref_label(ref)
        ref.display_label = label

        objs = list(ref.reference_objective.all().order_by("objective_order", "pk"))
        los = list(ref.learning_outcomes.all().order_by("pilos_type", "outcome_code", "pk"))
        rcourses = list(ref.course_reference_program.all().order_by("course_name", "pk"))

        if objs:
            ref_objectives_grouped.append({"ref": ref, "label": label, "items": objs})
        if los:
            ref_outcomes_grouped.append({"ref": ref, "label": label, "items": los})
        if rcourses:
            ref_courses_grouped.append({"ref": ref, "label": label, "items": rcourses})

        cascade_payload[str(ref.pk)] = {
            "id": ref.pk,
            "label": label,
            "reference_type": ref.reference_type,
            "objectives": [
                {"id": o.pk, "order": o.objective_order, "text": o.objective_text}
                for o in objs
            ],
            "outcomes": [
                {
                    "id": lo.pk,
                    "code": lo.outcome_code or "",
                    "pilos_type": lo.pilos_type,
                    "text": lo.outcome_text,
                }
                for lo in los
            ],
            "courses": [
                {
                    "id": rc.pk,
                    "name": rc.course_name,
                    "type": rc.courses_types,
                    "hours": rc.theory_hours + rc.practical_hours + rc.training_hours,
                }
                for rc in rcourses
            ],
        }

    return {
        "ref_programs": refs,
        "uni_refs": [r for r in refs if r.reference_type == ReferenceProgram.ReferenceTypes.PROGRAMS],
        "nars_refs": [r for r in refs if r.reference_type == ReferenceProgram.ReferenceTypes.NARS],
        "bodies_refs": [r for r in refs if r.reference_type == ReferenceProgram.ReferenceTypes.BODIES],
        "ref_objectives_grouped": ref_objectives_grouped,
        "ref_outcomes_grouped": ref_outcomes_grouped,
        "ref_courses_grouped": ref_courses_grouped,
        "ref_cascade_json": json.dumps(cascade_payload, ensure_ascii=False),
    }


def build_pilo_po_matrix(program, pilos=None, prog_objs=None):
    """Build PILO x PO matrix rows scoped strictly to one AcademicProgram."""
    if pilos is None:
        pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program)
            .prefetch_related("objectives")
            .order_by("pilos_type", "plo_code", "pk")
        )
    if prog_objs is None:
        prog_objs = list(
            ProgramObjective.objects.filter(academic_program_id=program).order_by(
                "order", "objective_id", "pk"
            )
        )

    rows = []
    for p in pilos:
        linked_ids = {po.pk for po in p.objectives.all()}
        cells = [
            {"po": po, "po_id": po.pk, "mapped": po.pk in linked_ids, "checked": po.pk in linked_ids}
            for po in prog_objs
        ]
        rows.append(
            {
                "pilo": p,
                "linked_po_ids": linked_ids,
                "linked_pos": [po for po in prog_objs if po.pk in linked_ids],
                "cells": cells,
            }
        )
    return rows


def build_ga_pilo_matrix(spec, program, grad_attrs=None, pilos=None):
    """Build GA x PILO matrix using GraduateSpecification.pilos with fallback to derived PILOs."""
    if grad_attrs is None:
        grad_attrs = list(
            GraduateAttribute.objects.filter(academic_program_id=program).order_by(
                "order", "attribute_code", "pk"
            )
        )
    if pilos is None:
        pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program).order_by(
                "pilos_type", "plo_code", "pk"
            )
        )

    pilo_by_code = {p.plo_code: p for p in pilos}
    gs_list = list(
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .select_related("graduate_attribute")
        .prefetch_related("pilos", "learning_outcomes_linking_id__program_pilo")
        .order_by("order", "pk")
    )
    gs_by_ga_id = {gs.graduate_attribute_id: gs for gs in gs_list if gs.graduate_attribute_id}
    gs_by_title = {gs.title.strip(): gs for gs in gs_list if gs.title}

    rows = []
    for ga in grad_attrs:
        gs = gs_by_ga_id.get(ga.pk) or gs_by_title.get((ga.attribute_name or "").strip())
        linked_pilo_ids = set()
        if gs:
            linked_pilo_ids.update(
                p.pk for p in gs.pilos.all() if p.academic_program_id_id == program.pk
            )
            if not linked_pilo_ids:
                for dp in gs.learning_outcomes_linking_id.all():
                    if dp.program_pilo_id:
                        linked_pilo_ids.add(dp.program_pilo_id)
                    elif dp.plo_code and dp.plo_code in pilo_by_code:
                        linked_pilo_ids.add(pilo_by_code[dp.plo_code].pk)
        cells = [
            {
                "pilo": p,
                "pilo_id": p.pk,
                "pilo_code": p.plo_code,
                "mapped": p.pk in linked_pilo_ids,
                "checked": p.pk in linked_pilo_ids,
            }
            for p in pilos
        ]
        rows.append(
            {
                "ga": ga,
                "gs": gs,
                "linked_pilo_ids": linked_pilo_ids,
                "linked_pilos": [p for p in pilos if p.pk in linked_pilo_ids],
                "cells": cells,
            }
        )
    return rows


def build_pilo_strategy_matrix(spec, program, pilos=None):
    """Build PILO x (TeachingStrategy, AssessmentStrategy) rows and domain-level summaries."""
    if pilos is None:
        pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program).order_by(
                "pilos_type", "plo_code", "pk"
            )
        )
    teaching_strategies = list(
        TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    assessment_strategies = list(
        AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    alignments = {
        a.pilo_id: a
        for a in PILOStrategyAlignment.objects.filter(
            program_specification=spec
        ).prefetch_related("teaching_strategies", "assessment_strategies")
    }

    rows = []
    by_domain = defaultdict(lambda: {"pilos": [], "teaching": {}, "assessment": {}})
    for p in pilos:
        al = alignments.get(p.pk)
        t_list = list(al.teaching_strategies.all()) if al else []
        a_list = list(al.assessment_strategies.all()) if al else []
        t_ids = {t.pk for t in t_list}
        a_ids = {a.pk for a in a_list}

        rows.append(
            {
                "pilo": p,
                "alignment": al,
                "teaching_ids": t_ids,
                "assessment_ids": a_ids,
                "teaching_strategies": t_list,
                "assessment_strategies": a_list,
                "teaching_cells": [
                    {"strategy": ts, "checked": ts.pk in t_ids} for ts in teaching_strategies
                ],
                "assessment_cells": [
                    {"strategy": as_, "checked": as_.pk in a_ids}
                    for as_ in assessment_strategies
                ],
            }
        )

        dom_bucket = by_domain[p.pilos_type]
        dom_bucket["pilos"].append(p)
        for ts in t_list:
            dom_bucket["teaching"][ts.pk] = ts
        for as_ in a_list:
            dom_bucket["assessment"][as_.pk] = as_

    domain_groups = []
    for dtype, dlabel in ProgramPILOs.PILOsType.choices:
        bucket = by_domain.get(dtype)
        if bucket and bucket["pilos"]:
            domain_groups.append(
                {
                    "domain_code": dtype,
                    "domain_label": dlabel,
                    "pilos": bucket["pilos"],
                    "teaching_strategies": list(bucket["teaching"].values()),
                    "assessment_strategies": list(bucket["assessment"].values()),
                }
            )

    return {
        "teaching_strategies": teaching_strategies,
        "assessment_strategies": assessment_strategies,
        "pilo_strategy_rows": rows,
        "pilo_domain_strategy_groups": domain_groups,
    }


def build_curriculum_map_matrix(program, offerings, courses, pilos):
    """Build normalized I/M/A Curriculum Map rows and per-PILO coverage summaries."""
    course_ids = [c.pk for c in courses]
    pilo_ids = [p.pk for p in pilos]
    mappings = list(
        MappingPILOsWithCourse.objects.filter(
            course_id__in=course_ids, pilo_id__in=pilo_ids
        ).select_related("course", "pilo")
    )

    cell_lookup = {}
    pilo_counts = {
        p.pk: {"pilo": p, "I": 0, "M": 0, "A": 0, "total": 0, "has_advanced": False}
        for p in pilos
    }
    for mp in mappings:
        code = normalize_coverage_code(mp.level)
        if not code:
            continue
        cell_lookup[(mp.course_id, mp.pilo_id)] = code
        bucket = pilo_counts.get(mp.pilo_id)
        if bucket:
            bucket[code] += 1
            bucket["total"] += 1
            if code == "A":
                bucket["has_advanced"] = True

    rows = []
    for off in offerings:
        cells = []
        mapping_dict = {}
        for p in pilos:
            code = cell_lookup.get((off.course_id, p.pk), "")
            mapping_dict[p.pk] = code
            cells.append({"pilo": p, "pilo_id": p.pk, "code": code})
        rows.append(
            {
                "offering": off,
                "course": off.course,
                "cells": cells,
                "mapping_by_pilo": mapping_dict,
            }
        )

    return {
        "curriculum_matrix_rows": rows,
        "curriculum_pilo_summary": list(pilo_counts.values()),
    }


def _classify_course_category_label(course) -> str:
    nature = (getattr(course, "course_nature", "course") or "course").strip()
    if nature == "training":
        return "التدريب الميداني"
    if nature == "project":
        return "مشاريع التخرج والبحث"

    source = (getattr(course, "course_source", "program") or "program").strip()
    if source == "university":
        return "متطلبات الجامعة"
    if source == "faculty":
        return "متطلبات الكلية"
    if source == "department":
        return "متطلبات القسم"

    is_elec = bool(
        getattr(course, "is_elective_course", False)
        or getattr(course, "course_type", "") == "elective"
        or getattr(course, "elective_mode", "") == "plan_slot"
    )
    return "متطلبات التخصص (اختياري)" if is_elec else "متطلبات التخصص (إجباري)"


def build_credit_distribution_matrix(study_plan_ctx):
    """Build 8-semester Credit Hours distribution by Course category (Section 18)."""
    if not study_plan_ctx:
        return {"rows": [], "sem_totals": [0] * 8, "grand_total": 0}

    sem_slots = []
    for lvl in study_plan_ctx.get("structured_levels", []):
        lnum = int(lvl["level_number"])
        for s in lvl.get("semesters", []):
            snum = int(s["semester_number"])
            slot_idx = (lnum - 1) * 2 + (snum - 1)
            if 0 <= slot_idx < 8:
                sem_slots.append((slot_idx, s))

    categories_order = [
        "متطلبات الجامعة",
        "متطلبات الكلية",
        "متطلبات القسم",
        "متطلبات التخصص (إجباري)",
        "متطلبات التخصص (اختياري)",
        "التدريب الميداني",
        "مشاريع التخرج والبحث",
    ]
    matrix = {cat: [Decimal("0")] * 8 for cat in categories_order}

    for slot_idx, sem_data in sem_slots:
        for item in sem_data.get("items", []):
            c = getattr(item, "course", None)
            if c is None or getattr(c, "elective_mode", "") == "elective_option":
                continue
            cat = _classify_course_category_label(c)
            if cat not in matrix:
                matrix[cat] = [Decimal("0")] * 8
                categories_order.append(cat)
            ch = Decimal(str(getattr(c, "credit_hours", 0) or 0))
            matrix[cat][slot_idx] += ch

    grand_total = sum((sum(vals) for vals in matrix.values()), Decimal("0"))
    rows = []
    sem_totals = [Decimal("0")] * 8
    for cat in categories_order:
        vals = matrix[cat]
        row_total = sum(vals, Decimal("0"))
        if row_total == 0:
            continue
        for i in range(8):
            sem_totals[i] += vals[i]
        pct = round(float(row_total / grand_total * Decimal("100")), 1) if grand_total else 0.0
        rows.append(
            {
                "category": cat,
                "sem_hours": [int(v) if v == int(v) else float(v) for v in vals],
                "total": int(row_total) if row_total == int(row_total) else float(row_total),
                "percentage": pct,
            }
        )

    return {
        "rows": rows,
        "sem_totals": [int(v) if v == int(v) else float(v) for v in sem_totals],
        "grand_total": int(grand_total) if grand_total == int(grand_total) else float(grand_total),
    }


def enrich_program_spec_context(context, spec):
    """Add single-program scoped alignments, strategies, and Section 13/18 tables to context."""
    program = spec.academic_program_id
    unit = getattr(program, "academic_unit_id", None)
    faculty = unit.parent_unit_id if unit else None
    univ = faculty.parent_unit_id if faculty else None
    if not context.get("dept"):
        context["dept"] = unit
    if not context.get("faculty"):
        context["faculty"] = faculty
    if not context.get("univ"):
        context["univ"] = univ
    active_plan, study_plan_ctx, offerings, program_courses = get_program_study_plan_data(
        program, spec
    )
    expanded_offerings = (
        study_plan_ctx.get("all_plan_and_option_offerings", offerings)
        if isinstance(study_plan_ctx, dict)
        else offerings
    )
    if study_plan_ctx:
        context["structured_levels"] = study_plan_ctx["structured_levels"]
        context["elective_groups"] = study_plan_ctx["elective_groups"]
        context["total_prog_credits"] = study_plan_ctx["total_prog_credits"]
        context["program_structure_rows"] = study_plan_ctx.get("program_structure_rows", [])
        context["all_totals_courses"] = study_plan_ctx.get("all_totals_courses", 0)
        context["all_totals_ch"] = study_plan_ctx.get("all_totals_ch", 0)
    context["active_plan"] = active_plan
    context["offerings"] = offerings
    context["all_plan_and_option_offerings"] = expanded_offerings
    context["program_courses"] = program_courses
    context["annex17_courses"] = program_courses

    prog_objs = list(
        ProgramObjective.objects.filter(academic_program_id=program).order_by(
            "order", "objective_id", "pk"
        )
    )
    pilos = list(
        ProgramPILOs.objects.filter(academic_program_id=program)
        .prefetch_related("objectives")
        .order_by("pilos_type", "plo_code", "pk")
    )
    grad_attrs = list(
        GraduateAttribute.objects.filter(academic_program_id=program).order_by(
            "order", "attribute_code", "pk"
        )
    )
    domains = list(
        Domain.objects.filter(academic_program_id=program).order_by("order", "pk")
    )

    context["prog_objectives"] = prog_objs
    context["pilos"] = pilos
    context["grad_attributes"] = grad_attrs
    context["program_domains"] = domains
    context["program_grading_scales"] = list(
        ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
            "-min_score", "order", "pk"
        )
    )
    context["program_policies"] = list(
        ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    context["effective_passing_grade"] = program.get_effective_passing_grade()

    context.update(get_grouped_reference_options(spec))

    context["pilo_po_matrix"] = build_pilo_po_matrix(program, pilos, prog_objs)
    context["ga_pilo_matrix"] = build_ga_pilo_matrix(spec, program, grad_attrs, pilos)
    context.update(build_pilo_strategy_matrix(spec, program, pilos))
    context.update(build_curriculum_map_matrix(program, expanded_offerings, program_courses, pilos))
    context["credit_distribution"] = build_credit_distribution_matrix(study_plan_ctx)

    context["obj_alignments"] = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_objective")
        .prefetch_related(
            "reference_Objective_id__reference_program_id", "learning_outcomes_linking_id"
        )
        .order_by("order", "objective_code", "pk")
    )
    context["pilo_alignments"] = list(
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_pilo")
        .prefetch_related("course_id__reference_program_id")
        .order_by("pilos_type", "plo_code", "pk")
    )
    context["course_alignments"] = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("program_course", "program_domain", "domain_id")
        .prefetch_related("course_id__reference_program_id")
        .order_by("course_code", "pk")
    )
    project_items = list(
        ProjectAssessmentItem.objects.filter(program_specification=spec).order_by(
            "display_order", "pk"
        )
    )
    context["project_assessment_items"] = project_items
    context["project_total_marks"] = sum(i.marks_distribution for i in project_items)
    context["ref_domains"] = list(RefDomain.objects.all().order_by("order", "pk"))

    context["facilities_required"] = list(
        FacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    context["facility_type_choices"] = FacilityRequired.FacilityType.choices
    context["program_assessments"] = list(
        ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    context["assessment_type_choices"] = ProgramAssessment.AssessmentType.choices
    context["assessment_sample_choices"] = ProgramAssessment.SampleType.choices
    context["promising_jobs_list"] = list(
        PromisingJob.objects.filter(academic_program_id=program).order_by(
            "job_order", "job_title", "pk"
        )
    )
    context["all_study_plans"] = list(
        StudyPlan.objects.filter(academic_program_id=program).order_by(
            "-is_active", "-start_year", "pk"
        )
    )
    context["academic_levels"] = list(
        AcademicLevel.objects.all().order_by("level_number", "semester_number", "order")
    )
    context["course_type_choices"] = Course.CourseType.choices
    context["course_source_choices"] = Course.CourseSource.choices
    context["course_nature_choices"] = Course.CourseNature.choices
    context["elective_mode_choices"] = Course.ElectiveMode.choices
    prog_course_ids = [c.pk for c in program_courses]
    context["catalog_courses"] = list(
        Course.objects.exclude(pk__in=prog_course_ids).order_by("course_code")[:250]
    )
    context["all_staff_members"] = list(
        AcademicStaff.objects.select_related("academic_unit").order_by("full_name")
    )
    context["prep_team_ids"] = set(spec.preparation_team.values_list("pk", flat=True))
    context["spec_degree_choices"] = ProgramSpecification.DegreeTypes.choices
    context["spec_study_system_choices"] = ProgramSpecification.StudySystems.choices
    context["spec_attendance_system_choices"] = ProgramSpecification.AttendanceSystems.choices
    return context


# ==============================================================================
# Admin Alignment Auto-Sync & Link Consistency Helpers (app1 <-> app2)
# ==============================================================================


def resolve_spec_for_program(program, preferred_spec=None):
    """إرجاع وثيقة توصيف البرنامج النشطة أو الأحدث لبرنامج أكاديمي محدد."""
    if preferred_spec is not None:
        return preferred_spec
    if not program:
        return None
    return (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )


def sync_curriculum_cell_links(
    cell: MappingPILOsWithCourse, spec: ProgramSpecification | None = None
) -> MappingPILOsWithCourse:
    """
    مزامنة وتوحيد الحقول الأربعة في خلية خريطة المنهج:
    (course <-> courses_linking_id) و (pilo <-> learning_outcomes_linking_id)
    دون تغيير منطق قاعدة البيانات، لضمان عمل التقارير والملاحق والترقية بسلاسة تامة.
    """
    updated_fields = []

    if not cell.course_id and cell.courses_linking_id_id:
        cl = cell.courses_linking_id
        if cl and cl.program_course_id:
            cell.course = cl.program_course
            updated_fields.append("course")
        elif cl and cl.course_code:
            found_c = Course.objects.filter(course_code=cl.course_code).first()
            if found_c:
                cell.course = found_c
                updated_fields.append("course")

    if not cell.pilo_id and cell.learning_outcomes_linking_id_id:
        lol = cell.learning_outcomes_linking_id
        if lol and lol.program_pilo_id:
            cell.pilo = lol.program_pilo
            updated_fields.append("pilo")
        elif lol and lol.plo_code and lol.program_specification_id_id:
            prog_id = lol.program_specification_id.academic_program_id_id
            found_p = ProgramPILOs.objects.filter(
                academic_program_id_id=prog_id, plo_code=lol.plo_code
            ).first()
            if found_p:
                cell.pilo = found_p
                updated_fields.append("pilo")

    target_spec = spec
    if target_spec is None:
        if cell.courses_linking_id_id and cell.courses_linking_id.program_specification_id_id:
            target_spec = cell.courses_linking_id.program_specification_id
        elif (
            cell.learning_outcomes_linking_id_id
            and cell.learning_outcomes_linking_id.program_specification_id_id
        ):
            target_spec = cell.learning_outcomes_linking_id.program_specification_id
        elif cell.pilo_id and cell.pilo.academic_program_id_id:
            target_spec = resolve_spec_for_program(cell.pilo.academic_program_id)

    if target_spec is not None:
        if cell.course_id and not cell.courses_linking_id_id:
            cl = (
                CoursesLinking.objects.filter(
                    program_specification_id=target_spec, program_course_id=cell.course_id
                ).first()
                or CoursesLinking.objects.filter(
                    program_specification_id=target_spec, course_code=cell.course.course_code
                ).first()
            )
            if cl:
                cell.courses_linking_id = cl
                updated_fields.append("courses_linking_id")

        if cell.pilo_id and not cell.learning_outcomes_linking_id_id:
            lol = (
                LearningOutcomesLinkingMapping.objects.filter(
                    program_specification_id=target_spec, program_pilo_id=cell.pilo_id
                ).first()
                or LearningOutcomesLinkingMapping.objects.filter(
                    program_specification_id=target_spec, plo_code=cell.pilo.plo_code
                ).first()
            )
            if lol:
                cell.learning_outcomes_linking_id = lol
                updated_fields.append("learning_outcomes_linking_id")

    if cell.pk and updated_fields:
        cell.save(update_fields=updated_fields)
    return cell


def sync_graduate_spec_outcome_links(gs: GraduateSpecification) -> None:
    """
    مزامنة مخرجات سمة الخريج بين حقل `pilos` (app1.ProgramPILOs)
    وحقل `learning_outcomes_linking_id` (app2.LearningOutcomesLinkingMapping) تلقائياً.
    """
    spec = gs.program_specification_id
    if not spec:
        return
    program = spec.academic_program_id
    selected_pilos = list(gs.pilos.filter(academic_program_id=program))
    selected_linkings = list(
        gs.learning_outcomes_linking_id.filter(program_specification_id=spec).select_related(
            "program_pilo"
        )
    )

    if selected_pilos:
        pilo_ids = {p.pk for p in selected_pilos}
        pilo_codes = {p.plo_code for p in selected_pilos if p.plo_code}
        matching_linkings = list(
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).filter(
                models.Q(program_pilo_id__in=pilo_ids) | models.Q(plo_code__in=pilo_codes)
            )
        )
        if matching_linkings:
            gs.learning_outcomes_linking_id.set(matching_linkings)
    elif selected_linkings:
        derived_pilos = []
        for lnk in selected_linkings:
            if lnk.program_pilo_id:
                derived_pilos.append(lnk.program_pilo)
            elif lnk.plo_code:
                found = ProgramPILOs.objects.filter(
                    academic_program_id=program, plo_code=lnk.plo_code
                ).first()
                if found:
                    derived_pilos.append(found)
        if derived_pilos:
            gs.pilos.set(derived_pilos)


@transaction.atomic
def sync_program_spec_alignments(spec: ProgramSpecification, user=None) -> dict[str, int]:
    """
    توليد ومزامنة سجلات المواءمة في `app2` تلقائياً انطلاقاً من عناصر البرنامج المسجلة في `app1`
    مع الحفاظ التام على أي روابط مرجعية أو صياغات مخصصة موجودة مسبقاً:
    1. مواءمات مخرجات التعلم (LearningOutcomesLinkingMapping)
    2. مواءمات أهداف البرنامج (ObjectivesLinkingMapping) + ربطها بمواءمات المخرجات المرتبطة
    3. مواءمات المخرجات مع استراتيجيات التدريس والتقييم (PILOStrategyAlignment)
    4. مواصفات وسمات الخريج (GraduateSpecification)
    5. مواءمات المقررات الدراسية من الخطة الفعالة (CoursesLinking)
    6. توحيد روابط خلايا خريطة المنهج (MappingPILOsWithCourse)
    """
    program = spec.academic_program_id
    stats = {
        "pilo_linkings": 0,
        "objective_linkings": 0,
        "strategy_alignments": 0,
        "graduate_specs": 0,
        "course_linkings": 0,
        "curriculum_cells_synced": 0,
    }

    pilos = list(
        ProgramPILOs.objects.filter(academic_program_id=program)
        .prefetch_related("objectives")
        .order_by("pilos_type", "order", "plo_code", "pk")
    )
    pilo_linking_by_pilo_id = {}

    # 1. LearningOutcomesLinkingMapping & 3. PILOStrategyAlignment
    for pilo in pilos:
        lol = (
            LearningOutcomesLinkingMapping.objects.filter(
                program_specification_id=spec, program_pilo=pilo
            ).first()
            or LearningOutcomesLinkingMapping.objects.filter(
                program_specification_id=spec, plo_code=pilo.plo_code
            ).first()
        )
        if lol is None:
            lol = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=spec,
                program_pilo=pilo,
                plo_code=pilo.plo_code,
                pilos_type=pilo.pilos_type,
                final_version=pilo.pilos_text,
                created_by=user,
                updated_by=user,
            )
            stats["pilo_linkings"] += 1
        else:
            changed = False
            if lol.program_pilo_id != pilo.pk:
                lol.program_pilo = pilo
                changed = True
            if not lol.plo_code and pilo.plo_code:
                lol.plo_code = pilo.plo_code
                changed = True
            if not lol.final_version and pilo.pilos_text:
                lol.final_version = pilo.pilos_text
                changed = True
            if lol.pilos_type != pilo.pilos_type and pilo.pilos_type:
                lol.pilos_type = pilo.pilos_type
                changed = True
            if changed:
                if user:
                    lol.updated_by = user
                lol.save()
        pilo_linking_by_pilo_id[pilo.pk] = lol

        strat_obj, created_strat = PILOStrategyAlignment.objects.get_or_create(
            program_specification=spec,
            pilo=pilo,
            defaults={
                "pilo_linking": lol,
                "created_by": user,
                "updated_by": user,
            },
        )
        if strat_obj.pilo_linking_id != lol.pk:
            strat_obj.pilo_linking = lol
            strat_obj.save(update_fields=["pilo_linking"])
        if created_strat:
            stats["strategy_alignments"] += 1

    # 2. ObjectivesLinkingMapping
    prog_objectives = list(
        ProgramObjective.objects.filter(academic_program_id=program).order_by(
            "order", "objective_id", "pk"
        )
    )
    for po in prog_objectives:
        olm = (
            ObjectivesLinkingMapping.objects.filter(
                program_specification_id=spec, program_objective=po
            ).first()
            or ObjectivesLinkingMapping.objects.filter(
                program_specification_id=spec, objective_code=po.objective_id
            ).first()
        )
        if olm is None:
            olm = ObjectivesLinkingMapping.objects.create(
                program_specification_id=spec,
                program_objective=po,
                objective_code=po.objective_id,
                final_objective_version=po.objective_text,
                created_by=user,
                updated_by=user,
            )
            stats["objective_linkings"] += 1
        else:
            changed = False
            if olm.program_objective_id != po.pk:
                olm.program_objective = po
                changed = True
            if not olm.objective_code and po.objective_id:
                olm.objective_code = po.objective_id
                changed = True
            if not olm.final_objective_version and po.objective_text:
                olm.final_objective_version = po.objective_text
                changed = True
            if changed:
                if user:
                    olm.updated_by = user
                olm.save()

        # Sync derived PILO linkings if PO <-> PILO M2M exists in app1 and olm has none yet
        if not olm.learning_outcomes_linking_id.exists():
            linked_lols = [
                pilo_linking_by_pilo_id[p.pk]
                for p in pilos
                if po.pk in {o.pk for o in p.objectives.all()} and p.pk in pilo_linking_by_pilo_id
            ]
            if linked_lols:
                olm.learning_outcomes_linking_id.set(linked_lols)

    # 4. GraduateSpecification
    grad_attrs = list(
        GraduateAttribute.objects.filter(academic_program_id=program).order_by(
            "order", "attribute_code", "pk"
        )
    )
    for ga in grad_attrs:
        gs = (
            GraduateSpecification.objects.filter(
                program_specification_id=spec, graduate_attribute=ga
            ).first()
            or GraduateSpecification.objects.filter(
                program_specification_id=spec, title=ga.attribute_name
            ).first()
        )
        if gs is None:
            gs = GraduateSpecification.objects.create(
                program_specification_id=spec,
                graduate_attribute=ga,
                title=ga.attribute_name,
                description=ga.description,
                created_by=user,
                updated_by=user,
            )
            stats["graduate_specs"] += 1
        else:
            changed = False
            if gs.graduate_attribute_id != ga.pk:
                gs.graduate_attribute = ga
                changed = True
            if not gs.title and ga.attribute_name:
                gs.title = ga.attribute_name
                changed = True
            if not gs.description and ga.description:
                gs.description = ga.description
                changed = True
            if changed:
                if user:
                    gs.updated_by = user
                gs.save()
        sync_graduate_spec_outcome_links(gs)

    # 5. CoursesLinking (from active StudyPlan offerings + elective options)
    _, study_plan_ctx, offerings, _ = get_program_study_plan_data(program, spec)
    all_offerings = (
        study_plan_ctx.get("all_plan_and_option_offerings", offerings)
        if isinstance(study_plan_ctx, dict)
        else offerings
    )
    seen_course_ids = set()
    for off in all_offerings:
        course = off.course
        if course.pk in seen_course_ids:
            continue
        seen_course_ids.add(course.pk)
        prog_dom = off.domain or course.domain
        cl = (
            CoursesLinking.objects.filter(
                program_specification_id=spec, program_course=course
            ).first()
            or CoursesLinking.objects.filter(
                program_specification_id=spec, course_code=course.course_code
            ).first()
        )
        default_name = course.arabic_name or course.english_name or course.course_code
        if cl is None:
            cl = CoursesLinking.objects.create(
                program_specification_id=spec,
                program_course=course,
                program_domain=prog_dom,
                course_code=course.course_code,
                final_course_name=default_name,
                created_by=user,
                updated_by=user,
            )
            stats["course_linkings"] += 1
        else:
            changed = False
            if cl.program_course_id != course.pk:
                cl.program_course = course
                changed = True
            if not cl.program_domain_id and prog_dom:
                cl.program_domain = prog_dom
                changed = True
            if not cl.course_code and course.course_code:
                cl.course_code = course.course_code
                changed = True
            if not cl.final_course_name and default_name:
                cl.final_course_name = default_name
                changed = True
            if changed:
                if user:
                    cl.updated_by = user
                cl.save()

    # 6. Sync Curriculum Map cells (MappingPILOsWithCourse)
    pilo_ids = [p.pk for p in pilos]
    cells = list(
        MappingPILOsWithCourse.objects.filter(
            models.Q(pilo_id__in=pilo_ids)
            | models.Q(course_id__in=seen_course_ids)
            | models.Q(courses_linking_id__program_specification_id=spec)
            | models.Q(learning_outcomes_linking_id__program_specification_id=spec)
        )
        .select_related(
            "course",
            "pilo",
            "courses_linking_id__program_specification_id",
            "learning_outcomes_linking_id__program_specification_id",
        )
        .distinct()
    )
    for cell in cells:
        before = (
            cell.course_id,
            cell.pilo_id,
            cell.courses_linking_id_id,
            cell.learning_outcomes_linking_id_id,
        )
        sync_curriculum_cell_links(cell, spec=spec)
        after = (
            cell.course_id,
            cell.pilo_id,
            cell.courses_linking_id_id,
            cell.learning_outcomes_linking_id_id,
        )
        if before != after:
            stats["curriculum_cells_synced"] += 1

    return stats
