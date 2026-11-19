import json
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404

from app1.models import (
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
from app1.services.study_plan_helpers import build_study_plan_context
from app2.models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as RefDomain,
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
from core.models import AcademicStaff, ApprovalStatus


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
    offerings = list(study_plan_ctx.get("offerings") or [])
    if not offerings:
        offerings = list(
            CourseOffering.objects.filter(study_plan=active_plan)
            .select_related("course", "academic_level", "domain")
            .order_by("academic_level__level_number", "semester_number", "course__course_code")
        )
    seen = set()
    program_courses = []
    for off in offerings:
        if off.course_id not in seen:
            seen.add(off.course_id)
            program_courses.append(off.course)
    return active_plan, study_plan_ctx, offerings, program_courses


def _format_ref_label(ref):
    title = ref.university_name or ref.program_accrediting_body or f"مرجع #{ref.pk}"
    type_label = ref.get_reference_type_display() if hasattr(ref, "get_reference_type_display") else ref.reference_type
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
            linked_pilo_ids.update(p.pk for p in gs.pilos.all() if p.academic_program_id_id == program.pk)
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
        for a in PILOStrategyAlignment.objects.filter(program_specification=spec).prefetch_related(
            "teaching_strategies", "assessment_strategies"
        )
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

    categories_order = [label for _, label in Course.CategoryType2.choices]
    matrix = {cat: [Decimal("0")] * 8 for cat in categories_order}

    for slot_idx, sem_data in sem_slots:
        for item in sem_data.get("items", []):
            c = getattr(item, "course", None)
            if c is None:
                continue
            cat = getattr(c, "category_type_2", None) or Course.CategoryType2.SPECIALTY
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
    if study_plan_ctx:
        context["structured_levels"] = study_plan_ctx["structured_levels"]
        context["elective_groups"] = study_plan_ctx["elective_groups"]
        context["total_prog_credits"] = study_plan_ctx["total_prog_credits"]
    context["active_plan"] = active_plan
    context["offerings"] = offerings
    context["program_courses"] = program_courses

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
        ProgramGradingScale.objects.filter(academic_program_id=program).order_by("-min_score", "order", "pk")
    )
    context["program_policies"] = list(
        ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
    )
    context["effective_passing_grade"] = program.get_effective_passing_grade()

    # Reference groups + cascading JSON
    context.update(get_grouped_reference_options(spec))

    # Core interactive matrices
    context["pilo_po_matrix"] = build_pilo_po_matrix(program, pilos, prog_objs)
    context["ga_pilo_matrix"] = build_ga_pilo_matrix(spec, program, grad_attrs, pilos)
    context.update(build_pilo_strategy_matrix(spec, program, pilos))
    context.update(build_curriculum_map_matrix(program, offerings, program_courses, pilos))
    context["credit_distribution"] = build_credit_distribution_matrix(study_plan_ctx)

    # Linking tables (Objectives, PILOs, Courses) & Project Assessment Items (Section 13)
    context["obj_alignments"] = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_objective")
        .prefetch_related("reference_Objective_id__reference_program_id", "learning_outcomes_linking_id")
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

    # app1 full program management data (facilities, evaluations, jobs, plans, courses, metadata choices)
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
        PromisingJob.objects.filter(academic_program_id=program).order_by("job_order", "job_title", "pk")
    )
    context["all_study_plans"] = list(
        StudyPlan.objects.filter(academic_program_id=program).order_by("-is_active", "-start_year", "pk")
    )
    context["academic_levels"] = list(
        AcademicLevel.objects.all().order_by("level_number", "semester_number", "order")
    )
    context["course_type1_choices"] = Course.CourseType1.choices
    context["category_type2_choices"] = Course.CategoryType2.choices
    context["elective_group_choices"] = [
        (1, "اختياري 1 (Elective 1)"),
        (2, "اختياري 2 (Elective 2)"),
        (3, "اختياري 3 (Elective 3)"),
        (4, "اختياري 4 (Elective 4)"),
    ]
    prog_course_ids = [c.pk for c in program_courses]
    context["catalog_courses"] = list(
        Course.objects.exclude(pk__in=prog_course_ids).order_by("course_code")[:250]
    )
    context["all_staff_members"] = list(
        AcademicStaff.objects.select_related("academic_unit").order_by("full_name")
    )
    context["prep_team_ids"] = set(
        spec.preparation_team.values_list("pk", flat=True)
    )
    context["spec_degree_choices"] = ProgramSpecification.DegreeTypes.choices
    context["spec_study_system_choices"] = ProgramSpecification.StudySystems.choices
    context["spec_attendance_system_choices"] = ProgramSpecification.AttendanceSystems.choices
    return context


# ==============================================================================
# Workspace POST Handlers (Strictly Scoped to spec & spec.academic_program_id)
# ==============================================================================


def _get_program_course_or_404(program, course_pk):
    plan_ids = list(
        StudyPlan.objects.filter(academic_program_id=program).values_list("pk", flat=True)
    )
    in_plan = CourseOffering.objects.filter(
        study_plan_id__in=plan_ids, course_id=course_pk
    ).exists()
    if not in_plan:
        raise ValueError("المقرر المختار لا ينتمي للخطة الدراسية لهذا البرنامج.")
    return get_object_or_404(Course, pk=course_pk)


@transaction.atomic
def handle_workspace_alignment_post(request, spec, program):
    """Handle organized dropdown & alignment CRUD POST actions in program workspace."""
    action = request.POST.get("action", "").strip()

    if action == "reopen_for_edit":
        spec.status = ApprovalStatus.DRAFT
        spec.save(update_fields=["status", "updated"])
        return True, "✅ تم تحويل وثيقة التوصيف إلى وضع المسودة لإتاحة التعديل والموائمة.", None

    if action == "save_basic_metadata":
        spec.study_duration = request.POST.get("study_duration", "").strip() or spec.study_duration
        spec.training_assessment = (
            request.POST.get("training_assessment", "").strip() or spec.training_assessment
        )
        spec.graduation_requirements = (
            request.POST.get("graduation_requirements", "").strip()
            or spec.graduation_requirements
        )
        spec.save()
        return True, "✅ تم تحديث البيانات الإضافية للتوصيف.", None

    if action == "save_passing_grade":
        raw_pass = request.POST.get("passing_grade", "").strip()
        if not raw_pass:
            program.passing_grade = None
            program.save(update_fields=["passing_grade", "updated"])
            return True, "✅ تم مسح حد النجاح المخصص للبرنامج (سيُستنتج من سلم التقديرات إن وُجد).", None
        try:
            pass_val = Decimal(raw_pass)
        except Exception:
            return True, None, "يرجى إدخال قيمة رقمية صالحة لدرجة النجاح."
        if pass_val < 0 or pass_val > 100:
            return True, None, "درجة النجاح يجب أن تكون بين 0 و 100."
        program.passing_grade = pass_val
        program.save(update_fields=["passing_grade", "updated"])
        return True, f"✅ تم اعتماد درجة النجاح الصغرى ({pass_val}%) لبرنامج {program.program_code}.", None

    if action == "add_grading_scale":
        symbol = request.POST.get("symbol", "").strip()
        grade_ar = request.POST.get("grade_ar", "").strip()
        grade_en = request.POST.get("grade_en", "").strip()
        raw_min = request.POST.get("min_score", "").strip()
        raw_max = request.POST.get("max_score", "").strip()
        raw_gpa = request.POST.get("gpa_points", "").strip()
        is_passing = request.POST.get("is_passing") == "1"
        if not symbol or not grade_ar or not raw_min or not raw_max:
            return True, None, "يرجى تعبئة رمز التقدير، الوصف العربي، والحد الأدنى والأعلى للدرجة."
        try:
            min_s = Decimal(raw_min)
            max_s = Decimal(raw_max)
            gpa_p = Decimal(raw_gpa) if raw_gpa else None
        except Exception:
            return True, None, "القيم الرقمية للدرجات أو المعدل غير صحيحة."
        if min_s < 0 or max_s > 100 or min_s > max_s:
            return True, None, "يجب أن يكون الحد الأدنى ≤ الحد الأعلى وضمن النطاق (0 – 100)."
        ProgramGradingScale.objects.update_or_create(
            academic_program_id=program,
            symbol=symbol,
            defaults={
                "grade_ar": grade_ar,
                "grade_en": grade_en,
                "min_score": min_s,
                "max_score": max_s,
                "gpa_points": gpa_p,
                "is_passing": is_passing,
            },
        )
        return True, f"✅ تم حفظ تقدير ({symbol}) لبرنامج {program.program_code}.", None

    if action == "delete_grading_scale":
        gs_item = get_object_or_404(
            ProgramGradingScale,
            pk=request.POST.get("scale_id"),
            academic_program_id=program,
        )
        gs_item.delete()
        return True, "🗑️ تم حذف بند سلم التقدير.", None

    if action == "add_program_policy":
        p_title = request.POST.get("policy_title", "").strip()
        p_text = request.POST.get("policy_text", "").strip()
        if not p_title or not p_text:
            return True, None, "يرجى إدخال عنوان السياسة ونص الضوابط."
        ProgramPolicy.objects.update_or_create(
            academic_program_id=program,
            policy_title=p_title,
            defaults={"policy_text": p_text},
        )
        return True, f"✅ تم حفظ السياسة ({p_title}) للبرنامج.", None

    if action == "delete_program_policy":
        pol = get_object_or_404(
            ProgramPolicy,
            pk=request.POST.get("policy_id"),
            academic_program_id=program,
        )
        pol.delete()
        return True, "🗑️ تم حذف السياسة المحددة من البرنامج.", None

    if action == "add_project_assessment_item":
        title = request.POST.get("item_title", "").strip()
        marks = int(request.POST.get("marks_distribution") or 0)
        order = int(request.POST.get("display_order") or 1)
        if not title or marks <= 0:
            return True, None, "يرجى إدخال اسم بند التقييم والدرجة بشكل صحيح."
        ProjectAssessmentItem.objects.create(
            program_specification=spec,
            item_title=title,
            marks_distribution=marks,
            display_order=order,
        )
        return True, f"✅ تم إضافة بند تقييم المشروع ({title}).", None

    if action == "delete_project_assessment_item":
        item = get_object_or_404(
            ProjectAssessmentItem,
            pk=request.POST.get("item_id"),
            program_specification=spec,
        )
        item.delete()
        return True, "🗑️ تم حذف بند تقييم المشروع.", None

    if action == "add_teaching_strategy":
        name = request.POST.get("strategy_name", "").strip()
        desc = request.POST.get("strategy_description", "").strip()
        if not name:
            return True, None, "يرجى إدخال اسم استراتيجية التدريس."
        TeachingStrategy.objects.get_or_create(
            academic_program_id=program,
            teaching_strategy_name=name,
            defaults={"teaching_strategy_description": desc},
        )
        return True, f"✅ تم حفظ استراتيجية التدريس ({name}).", None

    if action == "add_assessment_strategy":
        name = request.POST.get("strategy_name", "").strip()
        desc = request.POST.get("strategy_description", "").strip()
        if not name:
            return True, None, "يرجى إدخال اسم استراتيجية التقييم."
        AssessmentStrategy.objects.get_or_create(
            academic_program_id=program,
            assessment_strategy_name=name,
            defaults={"assessment_strategy_description": desc},
        )
        return True, f"✅ تم حفظ استراتيجية التقييم ({name}).", None

    if action == "save_pilo_strategy_alignment":
        pilo_id = request.POST.get("pilo_id")
        if not pilo_id:
            return True, None, "يرجى اختيار مخرج التعلم (PILO)."
        pilo = get_object_or_404(ProgramPILOs, pk=pilo_id, academic_program_id=program)
        t_ids = request.POST.getlist("teaching_strategy_ids")
        a_ids = request.POST.getlist("assessment_strategy_ids")
        alignment, _ = PILOStrategyAlignment.objects.get_or_create(
            program_specification=spec, pilo=pilo
        )
        valid_t = TeachingStrategy.objects.filter(academic_program_id=program, pk__in=t_ids)
        valid_a = AssessmentStrategy.objects.filter(academic_program_id=program, pk__in=a_ids)
        alignment.teaching_strategies.set(valid_t)
        alignment.assessment_strategies.set(valid_a)
        return True, f"✅ تم حفظ مواءمة المخرج ({pilo.plo_code}) مع الاستراتيجيات بنجاح.", None

    if action == "add_graduate_attribute":
        code = request.POST.get("attribute_code", "").strip()
        name = request.POST.get("attribute_name", "").strip()
        desc = request.POST.get("description", "").strip()
        if not code or not name:
            return True, None, "يرجى إدخال رمز واسم سمة الخريج."
        ga, _ = GraduateAttribute.objects.update_or_create(
            academic_program_id=program,
            attribute_code=code,
            defaults={"attribute_name": name, "description": desc},
        )
        GraduateSpecification.objects.get_or_create(
            program_specification_id=spec,
            graduate_attribute=ga,
            defaults={"title": name, "description": desc},
        )
        return True, f"✅ تم حفظ سمة الخريج ({code}).", None

    if action == "add_reference_program":
        ref_type = request.POST.get("reference_type", ReferenceProgram.ReferenceTypes.PROGRAMS)
        deg_type = request.POST.get("degree_type", ReferenceProgram.DegreeTypes.BACHELORS_DEGREE)
        uni_name = request.POST.get("university_name", "").strip()
        body_name = request.POST.get("program_accrediting_body", "").strip()
        if not uni_name and not body_name:
            return True, None, "يرجى إدخال اسم الجامعة أو الهيئة المرجعية."
        ref = ReferenceProgram.objects.create(
            program_specification_id=spec,
            university_name=uni_name or None,
            faculty=request.POST.get("faculty", "").strip() or None,
            department=request.POST.get("department", "").strip() or None,
            country=request.POST.get("country", "").strip() or None,
            program_accrediting_body=body_name or None,
            url=request.POST.get("url", "").strip() or None,
            degree_type=deg_type,
            reference_type=ref_type,
            total_credit_hours=int(request.POST.get("total_credit_hours")) if request.POST.get("total_credit_hours") else None,
            study_duration=request.POST.get("ref_study_duration", "").strip() or None,
            study_system=request.POST.get("ref_study_system", "").strip() or None,
            program_takeaways=request.POST.get("program_takeaways", "").strip() or None,
        )
        return True, f"✅ تم إضافة المرجعية ({_format_ref_label(ref)}) بنجاح.", None

    if action == "delete_reference_program":
        ref = get_object_or_404(
            ReferenceProgram, pk=request.POST.get("ref_id"), program_specification_id=spec
        )
        ref.delete()
        return True, "🗑️ تم حذف المرجعية المحددة.", None

    if action == "add_reference_objective":
        ref = get_object_or_404(
            ReferenceProgram,
            pk=request.POST.get("reference_program_id"),
            program_specification_id=spec,
        )
        text = request.POST.get("objective_text", "").strip()
        if not text:
            return True, None, "يرجى إدخال نص الهدف المرجعي."
        order_val = int(request.POST.get("objective_order") or (ref.reference_objective.count() + 1))
        ReferenceObjective.objects.create(
            reference_program_id=ref, objective_text=text, objective_order=order_val
        )
        return True, "✅ تم إضافة الهدف المرجعي للجامعة/المرجعية المحددة.", None

    if action == "delete_reference_objective":
        ro = get_object_or_404(
            ReferenceObjective,
            pk=request.POST.get("ref_obj_id"),
            reference_program_id__program_specification_id=spec,
        )
        ro.delete()
        return True, "🗑️ تم حذف الهدف المرجعي.", None

    if action == "add_reference_outcome":
        ref = get_object_or_404(
            ReferenceProgram,
            pk=request.POST.get("reference_program_id"),
            program_specification_id=spec,
        )
        text = request.POST.get("outcome_text", "").strip()
        if not text:
            return True, None, "يرجى إدخال نص المخرج المرجعي."
        LearningOutcomes.objects.create(
            reference_program_id=ref,
            outcome_code=request.POST.get("outcome_code", "").strip() or None,
            pilos_type=request.POST.get("pilos_type", ProgramPILOs.PILOsType.A),
            outcome_text=text,
        )
        return True, "✅ تم إضافة مخرج التعلم المرجعي.", None

    if action == "delete_reference_outcome":
        lo = get_object_or_404(
            LearningOutcomes,
            pk=request.POST.get("ref_lo_id"),
            reference_program_id__program_specification_id=spec,
        )
        lo.delete()
        return True, "🗑️ تم حذف المخرج المرجعي.", None

    if action == "add_reference_course":
        ref = get_object_or_404(
            ReferenceProgram,
            pk=request.POST.get("reference_program_id"),
            program_specification_id=spec,
        )
        cname = request.POST.get("course_name", "").strip()
        if not cname:
            return True, None, "يرجى إدخال اسم المقرر المرجعي."
        RefCourse.objects.create(
            reference_program_id=ref,
            course_name=cname,
            theory_hours=int(request.POST.get("theory_hours") or 2),
            practical_hours=int(request.POST.get("practical_hours") or 1),
            training_hours=int(request.POST.get("training_hours") or 0),
            courses_types=request.POST.get("courses_types", RefCourse.CourseTypes.MANDATORY),
        )
        return True, f"✅ تم إضافة المقرر المرجعي ({cname}).", None

    if action == "delete_reference_course":
        rc = get_object_or_404(
            RefCourse,
            pk=request.POST.get("ref_course_id"),
            reference_program_id__program_specification_id=spec,
        )
        rc.delete()
        return True, "🗑️ تم حذف المقرر المرجعي.", None

    if action == "save_objective_alignment":
        po = get_object_or_404(
            ProgramObjective,
            pk=request.POST.get("program_objective_id"),
            academic_program_id=program,
        )
        ref_obj_ids = request.POST.getlist("reference_objective_ids")
        valid_ros = ReferenceObjective.objects.filter(
            reference_program_id__program_specification_id=spec, pk__in=ref_obj_ids
        )
        mapping = (
            ObjectivesLinkingMapping.objects.filter(
                program_specification_id=spec, program_objective=po
            ).first()
            or ObjectivesLinkingMapping.objects.filter(
                program_specification_id=spec, objective_code=po.objective_id
            ).first()
        )
        if mapping:
            mapping.program_objective = po
            mapping.objective_code = po.objective_id
            mapping.final_objective_version = po.objective_text
            mapping.save()
        else:
            mapping = ObjectivesLinkingMapping.objects.create(
                program_specification_id=spec,
                program_objective=po,
                objective_code=po.objective_id,
                final_objective_version=po.objective_text,
            )
        mapping.reference_Objective_id.set(valid_ros)
        return True, f"✅ تم مواءمة هدف البرنامج ({po.objective_id}) مع الأهداف المرجعية المحددة.", None

    if action == "delete_objective_alignment":
        mapping = get_object_or_404(
            ObjectivesLinkingMapping,
            pk=request.POST.get("alignment_id"),
            program_specification_id=spec,
        )
        mapping.reference_Objective_id.clear()
        return True, "🗑️ تم مسح روابط الأهداف المرجعية للهدف المحدد.", None

    if action == "save_pilo_alignment":
        pilo = get_object_or_404(
            ProgramPILOs, pk=request.POST.get("program_pilo_id"), academic_program_id=program
        )
        ref_lo_ids = request.POST.getlist("reference_outcome_ids")
        valid_los = LearningOutcomes.objects.filter(
            reference_program_id__program_specification_id=spec, pk__in=ref_lo_ids
        )
        mapping = (
            LearningOutcomesLinkingMapping.objects.filter(
                program_specification_id=spec, program_pilo=pilo
            ).first()
            or LearningOutcomesLinkingMapping.objects.filter(
                program_specification_id=spec, plo_code=pilo.plo_code
            ).first()
        )
        if mapping:
            mapping.program_pilo = pilo
            mapping.plo_code = pilo.plo_code
            mapping.pilos_type = pilo.pilos_type
            mapping.final_version = pilo.pilos_text
            mapping.save()
        else:
            mapping = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=spec,
                program_pilo=pilo,
                plo_code=pilo.plo_code,
                pilos_type=pilo.pilos_type,
                final_version=pilo.pilos_text,
            )
        mapping.course_id.set(valid_los)
        return True, f"✅ تم مواءمة المخرج ({pilo.plo_code}) مع المخرجات المرجعية المحددة.", None

    if action == "delete_pilo_alignment":
        mapping = get_object_or_404(
            LearningOutcomesLinkingMapping,
            pk=request.POST.get("alignment_id"),
            program_specification_id=spec,
        )
        mapping.course_id.clear()
        return True, "🗑️ تم مسح روابط المخرجات المرجعية للمخرج المحدد.", None

    if action == "save_course_alignment":
        try:
            course = _get_program_course_or_404(program, request.POST.get("program_course_id"))
        except ValueError as exc:
            return True, None, str(exc)
        dom_id = request.POST.get("program_domain_id")
        prog_dom = (
            get_object_or_404(Domain, pk=dom_id, academic_program_id=program)
            if dom_id
            else course.domain
        )
        ref_course_ids = request.POST.getlist("reference_course_ids")
        valid_rcs = RefCourse.objects.filter(
            reference_program_id__program_specification_id=spec, pk__in=ref_course_ids
        )
        mapping = (
            CoursesLinking.objects.filter(
                program_specification_id=spec, program_course=course
            ).first()
            or CoursesLinking.objects.filter(
                program_specification_id=spec, course_code=course.course_code
            ).first()
        )
        if mapping:
            mapping.program_course = course
            mapping.program_domain = prog_dom
            mapping.course_code = course.course_code
            mapping.final_course_name = course.arabic_name or course.english_name or course.course_code
            mapping.save()
        else:
            mapping = CoursesLinking.objects.create(
                program_specification_id=spec,
                program_course=course,
                program_domain=prog_dom,
                course_code=course.course_code,
                final_course_name=course.arabic_name or course.english_name or course.course_code,
            )
        mapping.course_id.set(valid_rcs)
        return True, f"✅ تم مواءمة المقرر ({course.course_code}) مع المقررات المرجعية بنجاح.", None

    if action == "delete_course_alignment":
        mapping = get_object_or_404(
            CoursesLinking, pk=request.POST.get("alignment_id"), program_specification_id=spec
        )
        mapping.delete()
        return True, "🗑️ تم حذف مواءمة المقرر المحددة.", None

    if action == "delete_program_objective":
        po = get_object_or_404(
            ProgramObjective, pk=request.POST.get("objective_pk"), academic_program_id=program
        )
        try:
            po.delete()
            return True, f"🗑️ تم حذف هدف البرنامج ({po.objective_id}).", None
        except ProtectedError:
            return True, None, f"تعذر حذف الهدف ({po.objective_id}) لارتباطه بمخرجات أو مواءمات."

    if action == "delete_pilo":
        pilo = get_object_or_404(
            ProgramPILOs, pk=request.POST.get("pilo_id"), academic_program_id=program
        )
        try:
            pilo.delete()
            return True, f"🗑️ تم حذف مخرج التعلم ({pilo.plo_code}).", None
        except ProtectedError:
            return True, None, f"تعذر حذف المخرج ({pilo.plo_code}) لارتباطه بخريطة المنهج أو مواءمات قائمة."

    if action == "delete_teaching_strategy":
        ts = get_object_or_404(
            TeachingStrategy, pk=request.POST.get("strategy_id"), academic_program_id=program
        )
        try:
            ts.delete()
            return True, "🗑️ تم حذف استراتيجية التدريس.", None
        except ProtectedError:
            return True, None, "تعذر حذف استراتيجية التدريس لارتباطها بسجلات مواءمة."

    if action == "delete_assessment_strategy":
        as_obj = get_object_or_404(
            AssessmentStrategy, pk=request.POST.get("strategy_id"), academic_program_id=program
        )
        try:
            as_obj.delete()
            return True, "🗑️ تم حذف استراتيجية التقييم.", None
        except ProtectedError:
            return True, None, "تعذر حذف استراتيجية التقييم لارتباطها بسجلات مواءمة."

    if action == "delete_graduate_attribute":
        ga = get_object_or_404(
            GraduateAttribute, pk=request.POST.get("attribute_id"), academic_program_id=program
        )
        try:
            GraduateSpecification.objects.filter(
                program_specification_id=spec, graduate_attribute=ga
            ).delete()
            ga.delete()
            return True, f"🗑️ تم حذف سمة الخريج ({ga.attribute_code}).", None
        except ProtectedError:
            return True, None, "تعذر حذف سمة الخريج لارتباطها بسجلات أخرى."

    if action == "add_facility_required":
        fname = request.POST.get("facility_name", "").strip()
        ftype = request.POST.get("facility_type", FacilityRequired.FacilityType.CLASSROOM)
        if not fname:
            return True, None, "يرجى إدخال اسم ومواصفات المرفق التعليمي."
        if ftype not in FacilityRequired.FacilityType.values:
            ftype = FacilityRequired.FacilityType.OTHER
        FacilityRequired.objects.create(
            academic_program_id=program,
            facility_name=fname,
            facility_type=ftype,
        )
        return True, f"✅ تم إضافة المرفق ({fname}) إلى متطلبات البرنامج.", None

    if action == "delete_facility_required":
        fac = get_object_or_404(
            FacilityRequired, pk=request.POST.get("facility_id"), academic_program_id=program
        )
        fac.delete()
        return True, "🗑️ تم حذف المرفق المحدد.", None

    if action == "add_program_assessment":
        atype = request.POST.get("assessment_type", ProgramAssessment.AssessmentType.DEAN_AND_PROFESSORS)
        instruments = request.POST.get("instruments_used", "").strip()
        sample = request.POST.get("sample", ProgramAssessment.SampleType.ALL)
        if atype not in ProgramAssessment.AssessmentType.values:
            atype = ProgramAssessment.AssessmentType.DEAN_AND_PROFESSORS
        if sample not in ProgramAssessment.SampleType.values:
            sample = ProgramAssessment.SampleType.ALL
        ProgramAssessment.objects.create(
            academic_program_id=program,
            assessment_type=atype,
            instruments_used=instruments,
            sample=sample,
        )
        return True, "✅ تم إضافة بند خطة تقييم البرنامج.", None

    if action == "delete_program_assessment":
        pa = get_object_or_404(
            ProgramAssessment, pk=request.POST.get("program_assessment_id"), academic_program_id=program
        )
        pa.delete()
        return True, "🗑️ تم حذف بند خطة تقييم البرنامج.", None

    if action == "add_promising_job":
        j_title = request.POST.get("job_title", "").strip()
        j_desc = request.POST.get("job_description", "").strip()
        try:
            j_order = int(request.POST.get("job_order") or 1)
        except ValueError:
            j_order = 1
        if not j_title:
            return True, None, "يرجى إدخال مسمى الوظيفة الواعدة."
        PromisingJob.objects.create(
            academic_program_id=program,
            job_title=j_title,
            job_description=j_desc,
            job_order=j_order,
        )
        return True, f"✅ تم إضافة الوظيفة الواعدة ({j_title}).", None

    if action == "delete_promising_job":
        pj = get_object_or_404(
            PromisingJob, pk=request.POST.get("job_id"), academic_program_id=program
        )
        pj.delete()
        return True, "🗑️ تم حذف الوظيفة الواعدة.", None

    if action == "add_domain":
        t_code = (request.POST.get("theme_code") or "0").strip()
        d_name = (request.POST.get("domain_name") or "").strip()
        if t_code not in {str(i) for i in range(10)}:
            return True, None, "رقم المجال المعرفي يجب أن يكون من 0 إلى 9."
        if not d_name:
            return True, None, "يرجى إدخال اسم المجال المعرفي."
        if Domain.objects.filter(academic_program_id=program).count() >= 10:
            return True, None, "الحد الأقصى للمجالات المعرفية في البرنامج الواحد هو 10 مجالات (0–9)."
        order_val = min(10, max(1, int(t_code) + 1))
        Domain.objects.update_or_create(
            academic_program_id=program,
            theme_code=t_code,
            defaults={"domain_name": d_name, "order": order_val},
        )
        return True, f"✅ تم حفظ المجال المعرفي ({t_code} - {d_name}).", None

    if action == "delete_domain":
        dom = get_object_or_404(
            Domain, pk=request.POST.get("domain_id"), academic_program_id=program
        )
        try:
            dom.delete()
            return True, "🗑️ تم حذف المجال المعرفي.", None
        except ProtectedError:
            return True, None, "تعذر حذف المجال لارتباطه بمقررات في الخطة الدراسية."

    if action == "create_study_plan":
        s_name = (request.POST.get("study_name") or "").strip() or f"خطة {program.program_name}"
        try:
            s_year = max(1, int(request.POST.get("start_year") or 2025))
        except ValueError:
            s_year = 2025
        make_active = request.POST.get("is_active") == "1" or not StudyPlan.objects.filter(academic_program_id=program).exists()
        if make_active:
            StudyPlan.objects.filter(academic_program_id=program, is_active=True).update(is_active=False)
        StudyPlan.objects.update_or_create(
            academic_program_id=program,
            study_name=s_name,
            start_year=s_year,
            defaults={"program_specification": spec, "is_active": make_active},
        )
        return True, f"✅ تم اعتماد الخطة الدراسية ({s_name} - {s_year}).", None

    if action == "activate_study_plan":
        plan = get_object_or_404(
            StudyPlan, pk=request.POST.get("study_plan_id"), academic_program_id=program
        )
        StudyPlan.objects.filter(academic_program_id=program, is_active=True).update(is_active=False)
        plan.is_active = True
        plan.save(update_fields=["is_active", "updated"])
        program.save()
        return True, f"✅ تم تفعيل الخطة ({plan.study_name} - {plan.start_year}).", None

    if action == "create_program_course":
        c_code = (request.POST.get("course_code") or "").strip().upper()[:40]
        ar_name = (request.POST.get("arabic_name") or "").strip()
        en_name = (request.POST.get("english_name") or "").strip()
        if not ar_name and not en_name:
            return True, None, "يجب إدخال اسم المقرر بالعربية أو الإنجليزية على الأقل."
        if c_code and Course.objects.filter(course_code=c_code).exists():
            return True, None, f"رمز المقرر ({c_code}) مستخدم مسبقاً؛ استخدم خيار ربط مقرر قائم أو أدخل رمزاً فريداً."

        try:
            credit_h = Decimal(request.POST.get("credit_hours") or "3")
            pass_s = Decimal(request.POST.get("passing_score") or str(program.get_effective_passing_grade() or 50))
        except InvalidOperation:
            return True, None, "قيمة الساعات المعتمدة أو درجة النجاح غير صالحة."

        def _uint(key, default=0):
            try:
                return max(0, int(request.POST.get(key) or default))
            except ValueError:
                return default

        lvl_num = min(4, max(1, _uint("level_number", 1)))
        sem_num = min(2, max(1, _uint("semester_number", 1)))
        ord_dom = min(9, max(1, _uint("order_in_domain", 1)))
        dom_id = request.POST.get("domain_id")
        dom_obj = Domain.objects.filter(pk=dom_id, academic_program_id=program).first() if dom_id else None
        pre_id = request.POST.get("pre_request_id")
        pre_obj = Course.objects.filter(pk=pre_id).first() if pre_id else None

        ctype1 = request.POST.get("course_type_1") or Course.CourseType1.MANDATORY
        cat2 = request.POST.get("category_type_2") or Course.CategoryType2.SPECIALTY
        is_elec = request.POST.get("is_elective") == "1"
        elec_grp = _uint("elective_group", 0) or None
        if is_elec and elec_grp not in (1, 2, 3, 4):
            elec_grp = 1
        if not is_elec:
            elec_grp = None

        course = Course(
            course_code=c_code,
            arabic_name=ar_name,
            english_name=en_name,
            description=(request.POST.get("description") or "").strip(),
            credit_hours=credit_h,
            lecture_hours=_uint("lecture_hours", 2),
            lab_hours=_uint("lab_hours", 0),
            practical_hours=_uint("practical_hours", 0),
            tutorial_hours=_uint("tutorial_hours", 0),
            training_hours=_uint("training_hours", 0),
            passing_score=pass_s,
            level_number=lvl_num,
            semester_number=sem_num,
            domain=dom_obj,
            order_in_domain=ord_dom,
            pre_request=pre_obj,
            course_type_1=ctype1 if ctype1 in Course.CourseType1.values else Course.CourseType1.MANDATORY,
            category_type_2=cat2 if cat2 in Course.CategoryType2.values else Course.CategoryType2.SPECIALTY,
            term_type_3="term1" if sem_num == 1 else "term2",
            is_elective=is_elec,
            elective_group=elec_grp,
        )
        if not course.course_code:
            base_code = course.generate_course_code()
            cand = base_code
            suffix = 2
            while Course.objects.filter(course_code=cand).exists():
                cand = f"{base_code[:35]}-{suffix}"
                suffix += 1
            course.course_code = cand
        course.save()

        active_plan = StudyPlan.objects.filter(academic_program_id=program).order_by("-is_active", "-pk").first()
        if not active_plan:
            active_plan = StudyPlan.objects.create(
                academic_program_id=program,
                study_name=f"الخطة الدراسية - {program.program_name}",
                start_year=2025,
                program_specification=spec,
                is_active=True,
            )

        acad_level, _ = AcademicLevel.objects.get_or_create(
            level_number=str(lvl_num),
            semester_number=str(sem_num),
            defaults={
                "level_code": f"L{lvl_num}S{sem_num}",
                "academic_year_name": f"السنة {lvl_num}",
                "semester_name": f"الفصل {sem_num}",
            },
        )
        CourseOffering.objects.update_or_create(
            course=course,
            study_plan=active_plan,
            defaults={
                "academic_level": acad_level,
                "domain": dom_obj,
                "semester_number": sem_num,
            },
        )
        return True, f"✅ تم إنشاء وتسكين المقرر ({course.course_code}) في الخطة النشطة.", None

    if action == "attach_existing_course":
        course = get_object_or_404(Course, pk=request.POST.get("course_id"))
        active_plan = StudyPlan.objects.filter(academic_program_id=program).order_by("-is_active", "-pk").first()
        if not active_plan:
            active_plan = StudyPlan.objects.create(
                academic_program_id=program,
                study_name=f"الخطة الدراسية - {program.program_name}",
                start_year=2025,
                program_specification=spec,
                is_active=True,
            )
        acad_level, _ = AcademicLevel.objects.get_or_create(
            level_number=str(course.level_number or 1),
            semester_number=str(course.semester_number or 1),
            defaults={
                "level_code": f"L{course.level_number or 1}S{course.semester_number or 1}",
                "academic_year_name": f"السنة {course.level_number or 1}",
                "semester_name": f"الفصل {course.semester_number or 1}",
            },
        )
        dom_id = request.POST.get("domain_id")
        dom_obj = Domain.objects.filter(pk=dom_id, academic_program_id=program).first() if dom_id else course.domain
        CourseOffering.objects.update_or_create(
            course=course,
            study_plan=active_plan,
            defaults={
                "academic_level": acad_level,
                "domain": dom_obj,
                "semester_number": course.semester_number or 1,
            },
        )
        return True, f"✅ تم ربط المقرر ({course.course_code}) بخطة البرنامج.", None

    if action == "update_program_course":
        course = _get_program_course_or_404(program, request.POST.get("course_id"))
        ar_name = (request.POST.get("arabic_name") or "").strip()
        en_name = (request.POST.get("english_name") or "").strip()
        if ar_name:
            course.arabic_name = ar_name
        if en_name:
            course.english_name = en_name
        try:
            course.credit_hours = Decimal(request.POST.get("credit_hours") or str(course.credit_hours))
        except InvalidOperation:
            pass
        try:
            course.level_number = min(4, max(1, int(request.POST.get("level_number") or course.level_number)))
            course.semester_number = min(2, max(1, int(request.POST.get("semester_number") or course.semester_number)))
        except ValueError:
            pass
        course.lecture_hours = max(0, int(request.POST.get("lecture_hours") or course.lecture_hours or 0))
        course.practical_hours = max(0, int(request.POST.get("practical_hours") or course.practical_hours or 0))
        course.tutorial_hours = max(0, int(request.POST.get("tutorial_hours") or course.tutorial_hours or 0))
        dom_id = request.POST.get("domain_id")
        if dom_id:
            dom_obj = Domain.objects.filter(pk=dom_id, academic_program_id=program).first()
            if dom_obj:
                course.domain = dom_obj
        course.save()
        active_plan = StudyPlan.objects.filter(academic_program_id=program).order_by("-is_active", "-pk").first()
        if active_plan:
            acad_level, _ = AcademicLevel.objects.get_or_create(
                level_number=str(course.level_number),
                semester_number=str(course.semester_number),
                defaults={
                    "level_code": f"L{course.level_number}S{course.semester_number}",
                    "academic_year_name": f"السنة {course.level_number}",
                    "semester_name": f"الفصل {course.semester_number}",
                },
            )
            CourseOffering.objects.filter(study_plan=active_plan, course=course).update(
                academic_level=acad_level,
                domain=course.domain,
                semester_number=course.semester_number,
            )
        return True, f"✅ تم تحديث بيانات المقرر ({course.course_code}).", None

    if action == "remove_course_offering":
        off = get_object_or_404(
            CourseOffering,
            pk=request.POST.get("offering_id"),
            study_plan__academic_program_id=program,
        )
        c_code = off.course.course_code
        off.delete()
        return True, f"🗑️ تم إزالة المقرر ({c_code}) من الخطة الدراسية لهذا البرنامج.", None

    return False, None, None
