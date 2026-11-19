import types
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404
from django.http import Http404, HttpResponse
from collections import defaultdict
from app1.models import (
    AcademicUnit, AcademicUnitObjective, AcademicProgram, ProgramObjective,
    ProgramPILOs, TeachingStrategy, AssessmentStrategy, ProgramPolicy,
    GraduateAttribute, ProgramAssessment, FacilityRequired, StudyPlan,
    Course, AcademicLevel, Domain, CourseOffering, PromisingJob,
    ProgramGradingScale
)
from app1.services.study_plan_helpers import build_study_plan_context
from app2.models import (
    ProgramSpecification, ReferenceProgram, ReferenceObjective,
    GraduateSpecification, LearningOutcomes, LearningOutcomesLinkingMapping,
    ObjectivesLinkingMapping, CoursesLinking, MappingPILOsWithCourse
)
from app3.models import CourseSpecification
from core.context_processors import resolve_active_university
from core.hierarchy import assert_program_access, get_actor_scope


def _build_program_spec_context(spec):
    program = spec.academic_program_id
    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    # Objectives
    univ_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=univ) if univ else []
    fac_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=faculty) if faculty else []
    dept_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=dept) if dept else []
    prog_objectives = ProgramObjective.objects.filter(academic_program_id=program)

    # PILOs
    pilos = (
        ProgramPILOs.objects.filter(academic_program_id=program)
        .order_by("order", "plo_code")
    )

    def split_lines_or_list(val, sep="\n"):
        if not val:
            return []
        if isinstance(val, (list, tuple)):
            return [str(v).strip() for v in val if str(v).strip()]
        text = str(val).strip()
        if sep in text:
            return [line.strip() for line in text.split(sep) if line.strip()]
        return [text] if text else []

    # الوظائف الواعدة — تُقرأ من نموذج PromisingJob أولاً، وإن لم توجد تُقرأ من الحقل القديم (TextField)
    db_jobs = PromisingJob.objects.filter(academic_program_id=program).order_by("job_order", "job_title")
    if db_jobs.exists():
        cleaned_jobs = [
            {"title": job.job_title, "description": job.job_description or ""}
            for job in db_jobs
        ]
    else:
        # fallback: الحقل القديم (نص عادي) في ProgramSpecification
        cleaned_jobs = []
        for item in split_lines_or_list(spec.promising_jobs):
            if ":" in item:
                title, desc = item.split(":", 1)
                cleaned_jobs.append({"title": title.strip(), "description": desc.strip()})
            elif " - " in item:
                title, desc = item.split(" - ", 1)
                cleaned_jobs.append({"title": title.strip(), "description": desc.strip()})
            else:
                cleaned_jobs.append({"title": item.strip(), "description": ""})

    # Convert text/char fields into display lists for template loops
    spec.language_of_instruction = [
        s.strip()
        for s in str(spec.language_of_instruction or "")
        .replace(" and ", ",")
        .replace("،", ",")
        .split(",")
        if s.strip()
    ]
    spec.admission_qualifications = split_lines_or_list(spec.admission_qualifications)
    if spec.preparation_team.exists():
        spec.prepared_by = [member.full_name for member in spec.preparation_team.all()]
    else:
        spec.prepared_by = split_lines_or_list(spec.prepared_by)

    # Strategies and Policies
    teaching_strategies = TeachingStrategy.objects.filter(academic_program_id=program)
    assessment_strategies = AssessmentStrategy.objects.filter(academic_program_id=program)
    policies = ProgramPolicy.objects.filter(academic_program_id=program)
    grad_attributes = (
        GraduateAttribute.objects.filter(academic_program_id=program)
        .order_by("order", "attribute_code")
    )
    facilities = FacilityRequired.objects.filter(academic_program_id=program)
    assessments = ProgramAssessment.objects.filter(academic_program_id=program)

    # ==========================================
    # SECTION 16 & 17: DYNAMIC STUDY PLAN & COURSES FROM DATABASE
    # ==========================================
    plan_context = build_study_plan_context(program, include_empty_req_rows=False)
    study_plan = plan_context["study_plan"]
    offerings = plan_context["offerings"]

    # PILOs Alignment Matrix dynamically built from ProgramPILOs × ProgramObjective M2M in DB
    pilos_alignment_matrix = []
    prog_objs = list(prog_objectives)
    for p in pilos:
        linked_obj_ids = {o.pk for o in p.objectives.all()} if hasattr(p, "objectives") else set()
        pilos_alignment_matrix.append({
            "code": p.plo_code,
            "domain": p.get_pilos_type_display(),
            "text": p.pilos_text,
            "matches": [obj.pk in linked_obj_ids for obj in prog_objs],
            "po1": (prog_objs[0].pk in linked_obj_ids) if len(prog_objs) >= 1 else False,
            "po2": (prog_objs[1].pk in linked_obj_ids) if len(prog_objs) >= 2 else False,
            "po3": (prog_objs[2].pk in linked_obj_ids) if len(prog_objs) >= 3 else False,
            "po4": (prog_objs[3].pk in linked_obj_ids) if len(prog_objs) >= 4 else False,
        })

    # نظام التقديرات ودرجة النجاح الخاص بهذا البرنامج من قاعدة البيانات
    grading_scale_rows = list(
        ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
            "-min_score", "order", "pk"
        )
    )
    grading_scale = [
        {
            "id": gs.pk,
            "range": gs.range_display,
            "grade_ar": gs.grade_ar,
            "grade_en": gs.grade_en or "—",
            "symbol": gs.symbol,
            "gpa_points": gs.gpa_points,
            "is_passing": gs.is_passing,
            "status": "ناجح (Pass)" if gs.is_passing else "راسب (Fail)",
        }
        for gs in grading_scale_rows
    ]
    effective_passing_grade = program.get_effective_passing_grade()

    # Reference Programs with all fields and objectives
    references = ReferenceProgram.objects.filter(program_specification_id=spec).prefetch_related('reference_objective')

    # Curriculum Map Matrix (Course × PILO A1..D2)
    pilo_list = list(pilos)
    cmap_Lookup = {
        (cm.course_id, cm.pilo_id): cm
        for cm in MappingPILOsWithCourse.objects.filter(pilo__in=pilo_list)
    }
    curriculum_map_rows = []
    for idx, off in enumerate(offerings, start=1):
        c = off.course
        lvl = off.academic_level
        term_str = f"{lvl.level_number}-{lvl.semester_number}" if lvl else "—"
        cells = []
        for p in pilo_list:
            cm = cmap_Lookup.get((c.pk, p.pk))
            cells.append({
                "pilo_code": p.plo_code,
                "mapped": cm is not None,
                "level": cm.coverage_level if cm else "",
            })
        curriculum_map_rows.append({
            "no": idx,
            "term": term_str,
            "code": c.course_code,
            "name_en": c.english_name or c.course_name,
            "name_ar": c.arabic_name or c.course_name,
            "ch": c.credit_hours,
            "cells": cells,
        })

    context = {
        "spec": spec,
        "program": program,
        "dept": dept,
        "faculty": faculty,
        "univ": univ,
        "univ_objectives": univ_objectives,
        "fac_objectives": fac_objectives,
        "dept_objectives": dept_objectives,
        "prog_objectives": prog_objectives,
        "pilos": pilos,
        "cleaned_jobs": cleaned_jobs,
        "teaching_strategies": teaching_strategies,
        "assessment_strategies": assessment_strategies,
        "policies": policies,
        "grad_attributes": grad_attributes,
        "facilities": facilities,
        "assessments": assessments,
        **plan_context,
        "pilos_alignment_matrix": pilos_alignment_matrix,
        "curriculum_map_rows": curriculum_map_rows,
        "grading_scale": grading_scale,
        "effective_passing_grade": effective_passing_grade,
        "has_grading_gpa": any(g["gpa_points"] is not None for g in grading_scale),
        "references": references,
    }
    from app2.services.alignment_helpers import enrich_program_spec_context

    enrich_program_spec_context(context, spec)
    return context


@login_required
def print_program_specification(request, spec_id=None):
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if spec_id:
        spec = get_object_or_404(ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id)
    else:
        qs = ProgramSpecification.objects.select_related("academic_program_id")
        if not scope["is_unrestricted"]:
            qs = qs.filter(academic_program_id__in=scope["allowed_programs_qs"])
        spec = qs.first()
        if not spec:
            denied = assert_program_access(request, None)
            if denied:
                return denied
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا توجد وثيقة برنامج أكاديمي متاحة للطباعة",
                    "empty_message": "يرجى إضافة وثيقة برنامج أكاديمي أولاً لعرض التوصيف الرسمي والطباعة.",
                },
            )
    denied = assert_program_access(request, spec.academic_program_id)
    if denied:
        return denied
    context = _build_program_spec_context(spec)
    return render(request, "app2/program_specification_pdf.html", context)


@login_required
def print_program_annexes(request, spec_id=None):
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if spec_id:
        spec = get_object_or_404(ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id)
    else:
        qs = ProgramSpecification.objects.select_related("academic_program_id")
        if not scope["is_unrestricted"]:
            qs = qs.filter(academic_program_id__in=scope["allowed_programs_qs"])
        spec = qs.first()
        if not spec:
            denied = assert_program_access(request, None)
            if denied:
                return denied
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا توجد ملاحق متاحة للطباعة",
                    "empty_message": "يرجى إضافة وثيقة برنامج أكاديمي أولاً لعرض كتيب الملاحق الـ 19.",
                },
            )

    denied = assert_program_access(request, spec.academic_program_id)
    if denied:
        return denied

    context = _build_program_spec_context(spec)
    program = context["program"]
    pilos = list(context["pilos"])
    prog_objs = list(context["prog_objectives"])
    offerings = list(context["offerings"])
    selected_annex = request.GET.get("annex", "all").strip()

    # Annex 1 & 11: International Body (ABET / ACM-IEEE IT)
    bodies_refs = list(
        ReferenceProgram.objects.filter(
            program_specification_id=spec, reference_type="bodies"
        ).prefetch_related("learning_outcomes", "reference_objective")
    )
    # Annex 2, 3, 4, 5, 6: The 6 Reference Universities
    uni_refs = list(
        ReferenceProgram.objects.filter(
            program_specification_id=spec, reference_type="programs"
        )
        .prefetch_related("learning_outcomes", "reference_objective", "course_reference_program")
        .order_by("pk")
    )
    # Annex 10: NARS Reference
    nars_refs = list(
        ReferenceProgram.objects.filter(
            program_specification_id=spec, reference_type="nars"
        ).prefetch_related("learning_outcomes", "reference_objective")
    )

    # Annex 3 Matrix: PILOs × Reference Universities
    lo_mappings = list(
        LearningOutcomesLinkingMapping.objects.filter(
            program_specification_id=spec
        )
        .select_related("program_pilo")
        .prefetch_related("course_id__reference_program_id")
    )
    lo_map_by_pilo_id = {m.program_pilo_id: m for m in lo_mappings if m.program_pilo_id}
    lo_map_by_code = {m.plo_code: m for m in lo_mappings if m.plo_code}
    annex3_rows = []
    for p in pilos:
        m = lo_map_by_pilo_id.get(p.pk) or lo_map_by_code.get(p.plo_code)
        linked_los = list(m.course_id.all()) if m else []
        uni_cells = []
        for u in uni_refs:
            matched = [lo for lo in linked_los if lo.reference_program_id_id == u.pk]
            uni_cells.append({
                "uni_name": u.university_name,
                "matched": bool(matched),
                "texts": [lo.outcome_text for lo in matched],
            })
        annex3_rows.append({
            "pilo": p,
            "uni_cells": uni_cells,
        })

    # Annex 5 Matrix: Courses Survey across Reference Universities
    course_linkings = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id", "program_course", "program_domain")
        .prefetch_related("course_id__reference_program_id")
        .order_by("course_code", "pk")
    )
    annex5_rows = []
    for idx, cl in enumerate(course_linkings, start=1):
        ref_courses = list(cl.course_id.all())
        uni_cells = []
        for u in uni_refs:
            matched_c = [rc for rc in ref_courses if rc.reference_program_id_id == u.pk]
            uni_cells.append({
                "uni_name": u.university_name,
                "matched": bool(matched_c),
                "course_names": [rc.course_name for rc in matched_c],
                "hours": [rc.theory_hours + rc.practical_hours for rc in matched_c],
            })
        annex5_rows.append({
            "no": idx,
            "course_linking": cl,
            "uni_cells": uni_cells,
        })

    # Annex 6 Matrix: Program Objectives × Reference Universities
    obj_mappings = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_objective")
        .prefetch_related("reference_Objective_id__reference_program_id")
        .order_by("order", "pk")
    )
    obj_map_by_po_id = {m.program_objective_id: m for m in obj_mappings if m.program_objective_id}
    obj_map_by_code = {m.objective_code: m for m in obj_mappings if m.objective_code}
    annex6_rows = []
    for po in prog_objs:
        m = obj_map_by_po_id.get(po.pk) or obj_map_by_code.get(po.objective_id)
        linked_ro = list(m.reference_Objective_id.all()) if m else []
        uni_cells = []
        for u in uni_refs:
            matched_ro = [ro for ro in linked_ro if ro.reference_program_id_id == u.pk]
            uni_cells.append({
                "uni_name": u.university_name,
                "matched": bool(matched_ro),
                "texts": [ro.objective_text for ro in matched_ro],
            })
        annex6_rows.append({
            "po": po,
            "uni_cells": uni_cells,
        })

    # Annex 9 Matrix: Graduate Attributes × PILOs (from GraduateSpecification)
    grad_attrs = list(context["grad_attributes"])
    annex9_rows = [
        {"ga": row["ga"], "cells": row["cells"]}
        for row in context.get("ga_pilo_matrix", [])
    ]

    # Annex 10 Matrix: PILOs × NARS Learning Outcomes
    nars_los = []
    for nr in nars_refs:
        nars_los.extend(list(nr.learning_outcomes.all().order_by("outcome_code", "pk")))
    annex10_rows = []
    for p in pilos:
        m = lo_map_by_pilo_id.get(p.pk) or lo_map_by_code.get(p.plo_code)
        linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
        matched_nars = [lo for lo in nars_los if lo.pk in linked_ids]
        annex10_rows.append({
            "pilo": p,
            "matched_nars": matched_nars,
            "cells": [{"nars_lo": nlo, "mapped": nlo.pk in linked_ids} for nlo in nars_los],
        })

    # Annex 11 Matrix: PILOs × ABET Criteria
    abet_los = []
    for br in bodies_refs:
        abet_los.extend(list(br.learning_outcomes.all().order_by("outcome_code", "pk")))
    annex11_rows = []
    for p in pilos:
        m = lo_map_by_pilo_id.get(p.pk) or lo_map_by_code.get(p.plo_code)
        linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
        annex11_rows.append({
            "pilo": p,
            "cells": [{"abet_lo": alo, "mapped": alo.pk in linked_ids} for alo in abet_los],
        })

    # Annex 12: Content Domains / Knowledge Areas & Relative Weights (Scoped strictly to program)
    domains = list(Domain.objects.filter(academic_program_id=program).order_by("order", "pk"))
    annex12_rows = []
    for idx, dom in enumerate(domains, start=1):
        dom_offs = [off for off in offerings if off.domain_id == dom.pk]
        dom_ch = sum(float(off.course.credit_hours or 0) for off in dom_offs)
        computed_pct = round((dom_ch / context["total_prog_credits"] * 100.0), 2) if context["total_prog_credits"] else 0.0
        annex12_rows.append({
            "no": idx,
            "domain": dom,
            "courses_count": len(dom_offs),
            "credit_hours": dom_ch,
            "weight_pct": getattr(dom, "weight_percentage", None) if getattr(dom, "weight_percentage", None) is not None else computed_pct,
            "courses": [off.course for off in dom_offs],
        })

    # Annex 15: Side-by-Side Semester Study Plan (Level 1..4, Sem 1 vs Sem 2)
    annex15_levels = []
    for lvl in context["structured_levels"]:
        sem1 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "1"), None)
        sem2 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "2"), None)
        sem1_items = sem1["items"] if sem1 else []
        sem2_items = sem2["items"] if sem2 else []
        max_rows = max(len(sem1_items), len(sem2_items), 1)
        paired_rows = []
        for i in range(max_rows):
            paired_rows.append({
                "s1": sem1_items[i] if i < len(sem1_items) else None,
                "s2": sem2_items[i] if i < len(sem2_items) else None,
            })
        annex15_levels.append({
            "level_number": lvl["level_number"],
            "level_name": lvl["level_name"],
            "sem1": sem1,
            "sem2": sem2,
            "paired_rows": paired_rows,
        })

    # Annex 18: Approved Course Specifications in this Program
    course_ids = [off.course_id for off in offerings]
    course_specs = list(
        CourseSpecification.objects.filter(course_id__in=course_ids)
        .select_related("course_id", "instructor")
        .order_by("course_id__course_code")
    )

    # Annex 19: Preparation Team CVs
    prep_team = list(spec.preparation_team.all().order_by("pk"))

    uni_refs_count = len(uni_refs)
    annex_catalog = [
        {"id": "1", "title": "ملحق (1): إرشادات الهيئات الدولية والجمعيات العلمية المحكمة"},
        {"id": "2", "title": f"ملحق (2): البرامج المرجعية المقارنة ({uni_refs_count} برنامجاً)"},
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
        {"id": "14", "title": f"ملحق (14): خريطة المنهج الشاملة (Curriculum Map: {len(offerings)} Courses × {len(pilos)} PILOs)"},
        {"id": "15", "title": "ملحق (15): الخطة الدراسية الفصلية المتقابلة (فصل أول × فصل ثانٍ)"},
        {"id": "16", "title": "ملحق (16): هيكل البرنامج وتصنيف المقررات حسب المتطلبات"},
        {"id": "17", "title": f"ملحق (17): دليل توصيفات المقررات المختصر ({len(offerings)} Courses)"},
        {"id": "18", "title": "ملحق (18): سجل وثائق توصيف وخطط المقررات الدراسية المعتمدة"},
        {"id": "19", "title": "ملحق (19): السير الذاتية لفريق إعداد وثيقة توصيف البرنامج"},
    ]

    context.update({
        "selected_annex": selected_annex,
        "annex_catalog": annex_catalog,
        "bodies_refs": bodies_refs,
        "uni_refs": uni_refs,
        "nars_refs": nars_refs,
        "annex3_rows": annex3_rows,
        "annex5_rows": annex5_rows,
        "annex6_rows": annex6_rows,
        "annex9_rows": annex9_rows,
        "nars_los": nars_los,
        "annex10_rows": annex10_rows,
        "abet_los": abet_los,
        "annex11_rows": annex11_rows,
        "annex12_rows": annex12_rows,
        "annex15_levels": annex15_levels,
        "course_specs": course_specs,
        "prep_team": prep_team,
    })
    return render(request, "app2/program_annexes_pdf.html", context)


from decimal import Decimal
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from core.hierarchy import (
    build_specifier_hierarchy_portfolio,
    get_actor_scope,
    resolve_program_lineage,
)
from django.utils import timezone
from core.models import AcademicStaff, ApprovalStatus, ProgramReviewNote, WorkflowAuditLog, WorkflowNotification
from core.notifications import notify_program_workflow_event, post_program_review_note
from core.permissions import record_workflow_transition, role_required
from core.services import audit_program_validation_gates, validate_program_specification


@role_required(
    AcademicStaff.Role.PROGRAM_SPECIFIER,
    AcademicStaff.Role.HEAD_OF_DEPARTMENT,
    AcademicStaff.Role.QA_OFFICER,
    AcademicStaff.Role.QA_DEAN,
    AcademicStaff.Role.COURSE_INSTRUCTOR,
)
def program_workspace_view(request, spec_id=None):
    """
    مساحة العمل الشاملة لوثيقة البرنامج ومكونات app1 و app2:
    - الموصّف (Descriptor): تحرير كامل للمرجعيات، البرامج، التوصيفات، المقررات/الخطط، الأهداف، المخرجات، والمواءمات.
    - المراجع (Reviewer) وضابط الجودة (Quality Officer): عرض كامل للقراءة + لوحة اتخاذ قرار المراجعة أو الاعتماد.
    - المدير (Manager) والأستاذ (Instructor): عرض للقراءة فقط بدون صلاحية تعديل أو اعتماد جودة.
    """
    staff = getattr(request.user, "academic_staff", None)
    user_role = staff.role if staff else None
    is_descriptor = bool(user_role == AcademicStaff.Role.PROGRAM_SPECIFIER)
    is_reviewer = bool(user_role == AcademicStaff.Role.HEAD_OF_DEPARTMENT)
    is_quality_officer = bool(user_role == AcademicStaff.Role.QA_OFFICER)

    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    scoped_programs = list(
        scope["allowed_programs_qs"]
        .select_related("academic_unit_id__parent_unit_id")
        .order_by("program_code")
    )
    scoped_qs = ProgramSpecification.objects.select_related(
        "academic_program_id__academic_unit_id"
    )
    if not scope["is_unrestricted"]:
        scoped_qs = scoped_qs.filter(academic_program_id__in=scope["allowed_programs_qs"])

    if request.method == "POST" and request.POST.get("action") == "init_program_spec":
        if not is_descriptor:
            messages.error(request, "⛔ إنشاء وثيقة التوصيف مقتصر على الموصّف (Descriptor) فقط.")
            return redirect("actor_specifier_home")
        prog_id = request.POST.get("program_id")
        target_prog = get_object_or_404(scope["allowed_programs_qs"], pk=prog_id)
        existing_sp = ProgramSpecification.objects.filter(academic_program_id=target_prog).order_by("-is_active", "-pk").first()
        if not existing_sp:
            existing_sp = ProgramSpecification.objects.create(
                academic_program_id=target_prog,
                degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                study_system=ProgramSpecification.StudySystems.SEMESTER,
                attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
                responsible_unit=target_prog.academic_unit_id.arabic_name if target_prog.academic_unit_id else "",
                study_duration=f"{target_prog.duration_years} سنوات",
                mission=target_prog.mission or "",
                status=ApprovalStatus.DRAFT,
                is_active=True,
                version_number=1,
                created_by=request.user,
                updated_by=request.user,
            )
        return redirect("program_workspace", spec_id=existing_sp.pk)

    available_specs = list(scoped_qs.order_by("-is_active", "pk"))
    query_spec_id = spec_id or request.GET.get("spec_id")
    if query_spec_id:
        spec = get_object_or_404(scoped_qs, pk=query_spec_id)
    else:
        spec = available_specs[0] if available_specs else (
            ProgramSpecification.objects.first() if scope["is_unrestricted"] else None
        )
        if not spec:
            return render(
                request,
                "app2/empty_specifier_programs.html" if is_descriptor and scoped_programs else "components/empty_workspace.html",
                {
                    "actor_badge": "SPEC",
                    "portal_name": "بوابة موصّف البرنامج والمقررات (Descriptor)",
                    "scoped_programs": scoped_programs,
                    "empty_title": "لا توجد وثيقة برنامج أكاديمي مسندة إليك حالياً",
                    "empty_message": "يمكن للمدير إسناد برامجك أو فتح مسودة توصيف للبدء بصياغة المرجعيات والأهداف والمخرجات والمقررات.",
                    "action_url": reverse("quality_portal"),
                    "action_label": "العودة لدليل الجودة",
                },
            )

    workspace_url = (
        reverse("program_workspace", args=[spec.pk])
        if spec_id
        else f"{reverse('actor_specifier_home')}?spec_id={spec.pk}"
    )

    def _step_redirect(step):
        sep = "&" if "?" in workspace_url else "?"
        return redirect(f"{workspace_url}{sep}step={step}")

    current_step = request.GET.get("step", "1")
    if current_step not in ("1", "2", "3", "4", "5", "6"):
        current_step = "1"

    program = spec.academic_program_id
    pilos = list(
        ProgramPILOs.objects.filter(academic_program_id=program)
        .order_by("order", "plo_code")
    )
    prog_objs = list(ProgramObjective.objects.filter(academic_program_id=program))
    grad_attrs = list(
        GraduateAttribute.objects.filter(academic_program_id=program)
        .order_by("order", "attribute_code")
    )

    can_edit = bool(is_descriptor and spec.is_editable_by_author)

    if request.method == "POST":
        from app2.models import GraduateSpecification, LearningOutcomesLinkingMapping
        from app2.services.alignment_helpers import (
            COVERAGE_INPUT_MAP,
            get_program_study_plan_data,
            handle_workspace_alignment_post,
        )
        from core.views import _execute_workflow_decision

        action = request.POST.get("action")
        decision = request.POST.get("decision")
        target_step = request.POST.get("next_step", current_step)

        # معالجة قرارات المراجعة والاعتماد من المراجع (Reviewer) أو ضابط الجودة (Quality Officer)
        if decision:
            _execute_workflow_decision(request, staff)
            return _step_redirect("6")

        # معالجة إضافة أو إغلاق ملاحظات التواصل المنظمة بين الفاعلين الأربعة حول الوثيقة
        if action == "add_review_note":
            note_text = (request.POST.get("note_text") or "").strip()
            section = (request.POST.get("section") or f"step_{current_step}").strip()
            target_role = (request.POST.get("target_role") or "").strip()
            if not note_text:
                messages.error(request, "يرجى كتابة نص الملاحظة قبل الإرسال.")
            else:
                post_program_review_note(
                    spec=spec,
                    author=staff,
                    note_text=note_text,
                    section=section,
                    target_role=target_role,
                )
                messages.success(request, "✅ تم تسجيل الملاحظة وإرسال إشعار فوري للجهات المختصة.")
            return _step_redirect(target_step)

        if action == "toggle_note_resolved":
            note_id = request.POST.get("note_id")
            if note_id and str(note_id).isdigit():
                note_obj = get_object_or_404(ProgramReviewNote, pk=int(note_id), program_spec=spec)
                note_obj.is_resolved = not note_obj.is_resolved
                note_obj.resolved_by = staff if note_obj.is_resolved else None
                note_obj.resolved_at = timezone.now() if note_obj.is_resolved else None
                note_obj.save(update_fields=["is_resolved", "resolved_by", "resolved_at"])
                state_lbl = "تمت معالجة الملاحظة" if note_obj.is_resolved else "أُعيد فتح الملاحظة"
                messages.success(request, f"✅ {state_lbl}.")
            return _step_redirect(target_step)

        if not is_descriptor:
            messages.error(
                request,
                "⛔ تعديل بيانات البرنامج والمرجعيات والمقررات والمواءمات متاح لدور الموصّف (Descriptor) فقط.",
            )
            return _step_redirect(current_step)

        # قفل صارم: لا يملك الموصّف فك قفل وثيقة مرفوعة للمراجعة أو معتمدة نهائياً (الحق حصري لضابط الجودة أو عند الإرجاع)
        if action in ("reopen_draft", "reopen_for_edit"):
            messages.error(
                request,
                "🔒 لا يمكن فك قفل الوثيقة من طرف الموصّف أثناء المراجعة أو بعد الاعتماد النهائي. يُفتح التعديل تلقائياً عند الإرجاع من المراجع أو بإعادة فتح رسمية من ضابط الجودة.",
            )
            return _step_redirect(target_step)

        # التحقق من أن الوثيقة متاحة للتعديل قبل أي عملية حفظ أو رفع
        if not spec.is_editable_by_author:
            messages.error(
                request,
                f"🔒 لا يمكن تعديل الوثيقة حالياً لأنها في حالة ({spec.get_status_display()}).",
            )
            return _step_redirect(current_step)

        with transaction.atomic():
            if action == "save_general":
                spec.mission = request.POST.get("mission", spec.mission)
                spec.introduction = request.POST.get("introduction", spec.introduction)
                spec.admission_qualifications = request.POST.get(
                    "admission_qualifications", spec.admission_qualifications
                )
                spec.graduation_requirements = request.POST.get(
                    "graduation_requirements", spec.graduation_requirements
                )
                spec.promising_jobs = request.POST.get(
                    "promising_jobs", spec.promising_jobs
                )
                if "study_duration" in request.POST:
                    spec.study_duration = request.POST.get("study_duration", "").strip() or spec.study_duration
                if "training_assessment" in request.POST:
                    spec.training_assessment = request.POST.get("training_assessment", "").strip() or spec.training_assessment
                if "language_of_instruction" in request.POST:
                    spec.language_of_instruction = request.POST.get("language_of_instruction", "").strip() or spec.language_of_instruction
                if "responsible_unit" in request.POST:
                    spec.responsible_unit = request.POST.get("responsible_unit", "").strip() or spec.responsible_unit
                if "academic_year" in request.POST:
                    spec.academic_year = request.POST.get("academic_year", "").strip() or spec.academic_year
                if "degree_type" in request.POST and request.POST.get("degree_type") in ProgramSpecification.DegreeTypes.values:
                    spec.degree_type = request.POST.get("degree_type")
                if "study_system" in request.POST and request.POST.get("study_system") in ProgramSpecification.StudySystems.values:
                    spec.study_system = request.POST.get("study_system")
                if "attendance_system" in request.POST and request.POST.get("attendance_system") in ProgramSpecification.AttendanceSystems.values:
                    spec.attendance_system = request.POST.get("attendance_system")
                if "program_type" in request.POST:
                    spec.program_type = request.POST.get("program_type", "").strip() or spec.program_type
                if "place_implementation" in request.POST:
                    spec.place_implementation = request.POST.get("place_implementation", "").strip()
                if "participators" in request.POST:
                    spec.participators = request.POST.get("participators", "").strip()
                if "prepared_by" in request.POST:
                    spec.prepared_by = request.POST.get("prepared_by", "").strip()
                if "duration_semesters" in request.POST and request.POST.get("duration_semesters", "").strip().isdigit():
                    spec.duration_semesters = int(request.POST.get("duration_semesters"))
                spec.save()
                if "preparation_team_present" in request.POST:
                    team_ids = [int(x) for x in request.POST.getlist("preparation_team_ids") if x.isdigit()]
                    spec.preparation_team.set(AcademicStaff.objects.filter(pk__in=team_ids))
                if spec.mission and not program.mission:
                    program.mission = spec.mission
                    program.save(update_fields=["mission"])
                messages.success(request, "✅ تم حفظ الهوية وبيانات توصيف البرنامج بنجاح.")

            elif action == "add_program_objective":
                obj_code = request.POST.get("objective_id", "").strip()
                obj_text = request.POST.get("objective_text", "").strip()
                if obj_code and obj_text:
                    ProgramObjective.objects.update_or_create(
                        academic_program_id=program,
                        objective_id=obj_code,
                        defaults={
                            "objective_text": obj_text,
                        },
                    )
                    messages.success(request, f"✅ تم حفظ هدف البرنامج ({obj_code}) بنجاح.")

            elif action == "add_pilo":
                plo_code = request.POST.get("plo_code", "").strip()
                plo_cat = request.POST.get("plo_category", ProgramPILOs.PILOsType.A)
                plo_text = request.POST.get("plo_text", "").strip()
                if plo_code and plo_text:
                    valid_cats = {c[0] for c in ProgramPILOs.PILOsType.choices}
                    if plo_cat not in valid_cats:
                        plo_cat = ProgramPILOs.PILOsType.A
                    ProgramPILOs.objects.update_or_create(
                        academic_program_id=program,
                        plo_code=plo_code,
                        defaults={
                            "pilos_type": plo_cat,
                            "pilos_text": plo_text,
                        },
                    )
                    messages.success(request, f"✅ تم حفظ مخرج تعلم البرنامج ({plo_code}) بنجاح.")

            elif action == "save_pilo_po_matrix":
                for p in pilos:
                    selected_po_ids = [
                        po.pk
                        for po in prog_objs
                        if request.POST.get(f"pilo_po_{p.pk}_{po.pk}") == "1"
                    ]
                    if hasattr(p, "objectives"):
                        p.objectives.set(selected_po_ids)
                messages.success(request, "✅ تم تحديث مصفوفة مواءمة مخرجات البرنامج مع الأهداف (PILOs × POs).")

            elif action == "save_ga_pilo_matrix":
                pilo_linking_map = {
                    m.plo_code: m
                    for m in LearningOutcomesLinkingMapping.objects.filter(
                        program_specification_id=spec
                    )
                }
                for ga in grad_attrs:
                    selected_pilos = [
                        p
                        for p in pilos
                        if request.POST.get(f"ga_pilo_{ga.pk}_{p.pk}") == "1"
                    ]
                    gs = (
                        GraduateSpecification.objects.filter(
                            program_specification_id=spec, graduate_attribute=ga
                        ).first()
                        or GraduateSpecification.objects.filter(
                            program_specification_id=spec, title=ga.attribute_name
                        ).first()
                    )
                    if not gs:
                        gs = GraduateSpecification.objects.create(
                            program_specification_id=spec,
                            graduate_attribute=ga,
                            title=ga.attribute_name,
                            description=ga.description,
                        )
                    elif not gs.graduate_attribute_id:
                        gs.graduate_attribute = ga
                        gs.save(update_fields=["graduate_attribute"])
                    gs.pilos.set(selected_pilos)
                    gs.learning_outcomes_linking_id.set(
                        [pilo_linking_map[p.plo_code] for p in selected_pilos if p.plo_code in pilo_linking_map]
                    )
                messages.success(request, "✅ تم تحديث مصفوفة مواءمة سمات الخريج مع المخرجات (GA × PILOs).")

            elif action == "update_curriculum_cell":
                course_id = request.POST.get("course_id")
                pilo_id = request.POST.get("pilo_id")
                level_val = (request.POST.get("level") or "").strip().upper()
                _, _, _, allowed_courses = get_program_study_plan_data(program, spec)
                allowed_ids = {c.pk for c in allowed_courses}
                if course_id and pilo_id:
                    course_obj = get_object_or_404(Course, pk=course_id)
                    if allowed_ids and course_obj.pk not in allowed_ids:
                        messages.error(request, "❌ المقرر المحدد لا ينتمي للخطة الدراسية لهذا البرنامج.")
                    else:
                        pilo_obj = get_object_or_404(ProgramPILOs, pk=pilo_id, academic_program_id=program)
                        if level_val in ("", "NONE", "0"):
                            MappingPILOsWithCourse.objects.filter(course=course_obj, pilo=pilo_obj).delete()
                            messages.success(request, f"🗑️ تم إلغاء تسكين {course_obj.course_code} في مخرج {pilo_obj.plo_code}.")
                        else:
                            cov_level = COVERAGE_INPUT_MAP.get(
                                level_val, MappingPILOsWithCourse.Level.INTRODUCTORY
                            )
                            MappingPILOsWithCourse.objects.update_or_create(
                                course=course_obj,
                                pilo=pilo_obj,
                                defaults={"level": cov_level},
                            )
                            messages.success(request, "✅ تم تحديث تسكين المقرر في خريطة المنهج بنجاح.")

            elif action in ("submit_to_hod", "submit_for_review"):
                errors = validate_program_specification(spec)
                if errors:
                    messages.error(
                        request,
                        f"❌ لا يمكن رفع الوثيقة لرئيس القسم لوجود {len(errors)} ملاحظات في بوابة الجودة.",
                    )
                    target_step = "6"
                else:
                    old_status = spec.status
                    submit_notes = request.POST.get("submit_notes", "").strip()
                    spec.status = ApprovalStatus.SUBMITTED_TO_HOD
                    if submit_notes:
                        spec.review_notes = submit_notes
                    spec.save()
                    record_workflow_transition(
                        doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                        doc_id=spec.pk,
                        doc_title=f"وثيقة برنامج {program.program_name} (v{spec.version_number})",
                        actor=staff,
                        from_status=old_status,
                        to_status=ApprovalStatus.SUBMITTED_TO_HOD,
                        action_label="رفع وثيقة البرنامج من الموصّف إلى المراجع الأكاديمي (Reviewer)",
                        notes=submit_notes or "تم استيفاء فحص بوابة التحقق ورفع الوثيقة للمراجع.",
                    )
                    if submit_notes:
                        ProgramReviewNote.objects.create(
                            program_spec=spec,
                            author=staff,
                            target_role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                            section=ProgramReviewNote.SectionTag.DECISION,
                            note_text=f"رفع للمراجع الأكاديمي: {submit_notes}",
                            created_by=request.user,
                            updated_by=request.user,
                        )
                    notify_program_workflow_event(
                        spec=spec,
                        sender=staff,
                        event="submit_to_hod",
                        notes=submit_notes,
                    )
                    messages.success(
                        request,
                        "🚀 تم رفع وثيقة توصيف البرنامج إلى المراجع الأكاديمي (Reviewer) وقفل التعديل وإرسال إشعار فوري بنجاح!",
                    )
                    target_step = "6"

            else:
                handled, ok_msg, err_msg = handle_workspace_alignment_post(
                    request, spec, program
                )
                if handled:
                    if ok_msg:
                        messages.success(request, ok_msg)
                    if err_msg:
                        messages.error(request, err_msg)

        return _step_redirect(target_step)

    context = _build_program_spec_context(spec)
    pilo_po_interactive = context.get("pilo_po_matrix", [])
    ga_pilo_interactive = context.get("ga_pilo_matrix", [])

    audit_logs = list(
        WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id=spec.pk,
        ).select_related("actor")
    )

    uni_refs_count = len(context.get("uni_refs", []))
    annex_cards = [
        {"id": "1", "code": "ملحق (1)", "title": "إرشادات الهيئات الدولية والجمعيات العلمية"},
        {"id": "2", "code": "ملحق (2)", "title": f"البرامج المرجعية المقارنة ({uni_refs_count} برنامجاً)"},
        {"id": "3", "code": "ملحق (3)", "title": f"مواءمة PILOs مع البرامج المرجعية ({uni_refs_count})"},
        {"id": "4", "code": "ملحق (4)", "title": f"مقارنة الساعات المعتمدة مع البرامج المرجعية ({uni_refs_count})"},
        {"id": "5", "code": "ملحق (5)", "title": f"مقارنة المقررات مع البرامج المرجعية ({uni_refs_count})"},
        {"id": "6", "code": "ملحق (6)", "title": f"مواءمة أهداف البرنامج POs مع البرامج المرجعية ({uni_refs_count})"},
        {"id": "7", "code": "ملحق (7)", "title": "مصفوفة مواءمة PILOs مع الأهداف POs"},
        {"id": "8", "code": "ملحق (8)", "title": "مواصفات وسمات الخريج"},
        {"id": "9", "code": "ملحق (9)", "title": "مصفوفة مواءمة سمات الخريج مع PILOs"},
        {"id": "10", "code": "ملحق (10)", "title": "المواءمة مع المعايير الوطنية (NARS)"},
        {"id": "11", "code": "ملحق (11)", "title": "المواءمة مع معايير الاعتماد الدولي"},
        {"id": "12", "code": "ملحق (12)", "title": "محاور المحتوى المعرفي والأوزان النسبية"},
        {"id": "13", "code": "ملحق (13)", "title": "آلية ترميز المقررات الدراسية"},
        {"id": "14", "code": "ملحق (14)", "title": "خريطة المنهج الشاملة (I / M / A)"},
        {"id": "15", "code": "ملحق (15)", "title": "الخطة الدراسية الفصلية المتقابلة"},
        {"id": "16", "code": "ملحق (16)", "title": "هيكل البرنامج وتوزيع المتطلبات"},
        {"id": "17", "code": "ملحق (17)", "title": "دليل توصيفات المقررات المختصر"},
        {"id": "18", "code": "ملحق (18)", "title": "سجل وثائق توصيف المقررات المعتمدة"},
        {"id": "19", "code": "ملحق (19)", "title": "السير الذاتية لفريق إعداد التوصيف"},
    ]

    curriculum_matrix = []
    for row in context.get("curriculum_matrix_rows", []):
        cells = []
        for c in row["cells"]:
            if c["code"]:
                cells.append({"pilo": c["pilo"], "level": c["code"], "code": c["code"]})
            else:
                cells.append({"pilo": c["pilo"], "level": "", "code": ""})
        curriculum_matrix.append(
            {
                "course": row["course"],
                "offering": row["offering"],
                "cells": cells,
            }
        )

    from app2.models import ReferenceProgram

    spec_lineage = resolve_program_lineage(program)
    spec_portfolio = build_specifier_hierarchy_portfolio(
        available_specs, scoped_programs=scoped_programs, current_step=current_step
    )
    review_thread_notes = list(
        ProgramReviewNote.objects.filter(program_spec=spec)
        .select_related("author", "resolved_by")[:40]
    )
    open_notes_count = sum(1 for n in review_thread_notes if not n.is_resolved)
    is_returned_status = spec.status in (
        ApprovalStatus.RETURNED,
        ApprovalStatus.RETURNED_BY_HOD,
        ApprovalStatus.RETURNED_BY_QA_OFFICER,
        ApprovalStatus.RETURNED_BY_QA_DEAN,
    )
    note_target_roles = [
        ("", "جميع المعنيين بالبرنامج (إشعار عام للفريق)"),
        (AcademicStaff.Role.PROGRAM_SPECIFIER, "الموصّف (Descriptor)"),
        (AcademicStaff.Role.HEAD_OF_DEPARTMENT, "المراجع الأكاديمي (Reviewer)"),
        (AcademicStaff.Role.QA_OFFICER, "ضابط الجودة (Quality Officer)"),
        (AcademicStaff.Role.QA_DEAN, "مدير الجودة (Manager)"),
    ]

    validation_audit = audit_program_validation_gates(spec)
    validation_errors = [err for g in validation_audit["gates"] for err in g["errors"]]

    step_tag_map = {
        ProgramReviewNote.SectionTag.STEP_1: "1",
        ProgramReviewNote.SectionTag.STEP_2: "2",
        ProgramReviewNote.SectionTag.STEP_3: "3",
        ProgramReviewNote.SectionTag.STEP_4: "4",
        ProgramReviewNote.SectionTag.STEP_5: "5",
        ProgramReviewNote.SectionTag.DECISION: "6",
    }
    step_notes_counts = {str(i): 0 for i in range(1, 7)}
    for note in review_thread_notes:
        if not note.is_resolved and note.section in step_tag_map:
            step_notes_counts[step_tag_map[note.section]] += 1

    context.update({
        "active_nav": "program_workspace",
        "current_step": current_step,
        "workspace_url": workspace_url,
        "available_specs": available_specs,
        "spec_lineage": spec_lineage,
        "spec_portfolio": spec_portfolio,
        "can_edit": can_edit,
        "is_descriptor": is_descriptor,
        "is_reviewer": is_reviewer,
        "is_quality_officer": is_quality_officer,
        "is_manager": bool(user_role == AcademicStaff.Role.QA_DEAN),
        "is_returned_status": is_returned_status,
        "review_thread_notes": review_thread_notes,
        "open_notes_count": open_notes_count,
        "step_notes_counts": step_notes_counts,
        "note_section_choices": ProgramReviewNote.SectionTag.choices,
        "note_target_roles": note_target_roles,
        "pilo_po_interactive": pilo_po_interactive,
        "ga_pilo_interactive": ga_pilo_interactive,
        "curriculum_matrix": curriculum_matrix,
        "validation_audit": validation_audit,
        "validation_errors": validation_errors,
        "audit_logs": audit_logs,
        "annex_cards": annex_cards,
        "plo_categories": ProgramPILOs.PILOsType.choices,
        "ref_type_choices": ReferenceProgram.ReferenceTypes.choices,
        "ref_degree_choices": ReferenceProgram.DegreeTypes.choices,
    })
    return render(request, "app2/program_workspace.html", context)


@login_required
def export_program_annexes_docx(request, spec_id=None):
    """
    تصدير وتحميل كامل الملحقات الـ 19 في ملف Word (.docx) واحد شامل ومبوب
    """
    from app2.services.annexes_docx import generate_program_annexes_docx

    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if spec_id:
        spec = get_object_or_404(ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id)
    else:
        qs = ProgramSpecification.objects.select_related("academic_program_id")
        if not scope["is_unrestricted"]:
            qs = qs.filter(academic_program_id__in=scope["allowed_programs_qs"])
        spec = qs.first()

    denied = assert_program_access(request, spec.academic_program_id if spec else None)
    if denied:
        return denied

    docx_buffer = generate_program_annexes_docx(spec_id=spec.pk if spec else None, annex_num=None)
    file_name = "Program_Annexes_Complete_1_to_19.docx"
    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response


@login_required
def export_single_annex_docx(request, spec_id=None, annex_num=1):
    """
    تصدير وتحميل ملحق فردي محدد (من 1 إلى 19) في ملف Word (.docx) مستقل
    """
    from app2.services.annexes_docx import generate_program_annexes_docx

    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if spec_id:
        spec = get_object_or_404(ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id)
    else:
        qs = ProgramSpecification.objects.select_related("academic_program_id")
        if not scope["is_unrestricted"]:
            qs = qs.filter(academic_program_id__in=scope["allowed_programs_qs"])
        spec = qs.first()

    denied = assert_program_access(request, spec.academic_program_id if spec else None)
    if denied:
        return denied

    docx_buffer = generate_program_annexes_docx(spec_id=spec.pk if spec else None, annex_num=annex_num)
    file_name = f"Program_Annex_{annex_num}.docx"
    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response
