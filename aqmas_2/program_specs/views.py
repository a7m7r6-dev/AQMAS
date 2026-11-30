"""
واجهات معاينة وطباعة وتصدير وثائق توصيف البرامج وملاحقها الـ 19 (app2).
تُدار كافة البيانات والموائمات مباشرة عبر لوحة تحكم Django Admin الرسمية.
"""

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render

from academic_structure.models import (
    AcademicUnitObjective,
    AssessmentStrategy,
    Domain,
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
from academic_structure.services.study_plan_helpers import build_study_plan_context
from program_specs.models import (
    CoursesLinking,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
    ReferenceProgram,
)
from course_specs.models import CourseSpecification
from core.context_processors import resolve_active_university


def _build_program_spec_context(spec):
    program = spec.academic_program_id
    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    univ_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=univ) if univ else []
    fac_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=faculty) if faculty else []
    dept_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=dept) if dept else []
    prog_objectives = ProgramObjective.objects.filter(academic_program_id=program)

    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by("order", "plo_code")

    def split_lines_or_list(val, sep="\n"):
        if not val:
            return []
        if isinstance(val, (list, tuple)):
            return [str(v).strip() for v in val if str(v).strip()]
        text = str(val).strip()
        if sep in text:
            return [line.strip() for line in text.split(sep) if line.strip()]
        return [text] if text else []

    db_jobs = PromisingJob.objects.filter(academic_program_id=program).order_by("job_order", "job_title")
    if db_jobs.exists():
        cleaned_jobs = [
            {"title": job.job_title, "description": job.job_description or ""}
            for job in db_jobs
        ]
    else:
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

    teaching_strategies = TeachingStrategy.objects.filter(academic_program_id=program)
    assessment_strategies = AssessmentStrategy.objects.filter(academic_program_id=program)
    policies = ProgramPolicy.objects.filter(academic_program_id=program)
    grad_attributes = GraduateAttribute.objects.filter(academic_program_id=program).order_by(
        "order", "attribute_code"
    )
    facilities = FacilityRequired.objects.filter(academic_program_id=program)
    assessments = ProgramAssessment.objects.filter(academic_program_id=program)

    plan_context = build_study_plan_context(program, include_empty_req_rows=False)
    offerings = plan_context["offerings"]

    pilos_alignment_matrix = []
    prog_objs = list(prog_objectives)
    for p in pilos:
        linked_obj_ids = {o.pk for o in p.objectives.all()} if hasattr(p, "objectives") else set()
        pilos_alignment_matrix.append(
            {
                "code": p.plo_code,
                "domain": p.get_pilos_type_display(),
                "text": p.pilos_text,
                "matches": [obj.pk in linked_obj_ids for obj in prog_objs],
                "po1": (prog_objs[0].pk in linked_obj_ids) if len(prog_objs) >= 1 else False,
                "po2": (prog_objs[1].pk in linked_obj_ids) if len(prog_objs) >= 2 else False,
                "po3": (prog_objs[2].pk in linked_obj_ids) if len(prog_objs) >= 3 else False,
                "po4": (prog_objs[3].pk in linked_obj_ids) if len(prog_objs) >= 4 else False,
            }
        )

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
            "is_passing": gs.is_passing,
            "status": "ناجح (Pass)" if gs.is_passing else "راسب (Fail)",
        }
        for gs in grading_scale_rows
    ]
    effective_passing_grade = program.get_effective_passing_grade()

    references = ReferenceProgram.objects.filter(program_specification_id=spec).prefetch_related(
        "reference_objective"
    )

    pilo_list = list(pilos)
    cmap_lookup = {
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
            cm = cmap_lookup.get((c.pk, p.pk))
            cells.append(
                {
                    "pilo_code": p.plo_code,
                    "mapped": cm is not None,
                    "level": cm.coverage_level if cm else "",
                }
            )
        curriculum_map_rows.append(
            {
                "no": idx,
                "term": term_str,
                "code": c.course_code,
                "name_en": c.english_name or c.course_name,
                "name_ar": c.arabic_name or c.course_name,
                "ch": c.credit_hours,
                "cells": cells,
            }
        )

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
        "references": references,
    }
    from program_specs.services.alignment_helpers import enrich_program_spec_context

    enrich_program_spec_context(context, spec)
    return context


def _get_spec_or_404(spec_id=None):
    if spec_id:
        return get_object_or_404(
            ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id
        )
    spec = ProgramSpecification.objects.select_related("academic_program_id").first()
    if not spec:
        raise Http404("لا توجد وثيقة توصيف برنامج مسجلة حالياً.")
    return spec


@login_required
def print_program_specification(request, spec_id=None):
    spec = _get_spec_or_404(spec_id)
    context = _build_program_spec_context(spec)
    return render(request, "program_specs/program_specification_pdf.html", context)


@login_required
def print_program_annexes(request, spec_id=None):
    spec = _get_spec_or_404(spec_id)
    context = _build_program_spec_context(spec)
    program = context["program"]
    pilos = list(context["pilos"])
    prog_objs = list(context["prog_objectives"])
    offerings = list(context["offerings"])
    selected_annex = request.GET.get("annex", "all").strip()

    bodies_refs = list(
        ReferenceProgram.objects.filter(
            program_specification_id=spec, reference_type="bodies"
        ).prefetch_related("learning_outcomes", "reference_objective")
    )
    uni_refs = list(
        ReferenceProgram.objects.filter(
            program_specification_id=spec, reference_type="programs"
        )
        .prefetch_related("learning_outcomes", "reference_objective", "course_reference_program")
        .order_by("pk")
    )
    nars_refs = list(
        ReferenceProgram.objects.filter(
            program_specification_id=spec, reference_type="nars"
        ).prefetch_related("learning_outcomes", "reference_objective")
    )

    lo_mappings = list(
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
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
            uni_cells.append(
                {
                    "uni_name": u.university_name,
                    "matched": bool(matched),
                    "texts": [lo.outcome_text for lo in matched],
                }
            )
        annex3_rows.append({"pilo": p, "uni_cells": uni_cells})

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
            uni_cells.append(
                {
                    "uni_name": u.university_name,
                    "matched": bool(matched_c),
                    "course_names": [rc.course_name for rc in matched_c],
                    "hours": [rc.theory_hours + rc.practical_hours for rc in matched_c],
                }
            )
        annex5_rows.append({"no": idx, "course_linking": cl, "uni_cells": uni_cells})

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
        m = lo_map_by_pilo_id.get(p.pk) or lo_map_by_code.get(p.plo_code)
        linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
        matched_nars = [lo for lo in nars_los if lo.pk in linked_ids]
        annex10_rows.append(
            {
                "pilo": p,
                "matched_nars": matched_nars,
                "cells": [{"nars_lo": nlo, "mapped": nlo.pk in linked_ids} for nlo in nars_los],
            }
        )

    abet_los = []
    for br in bodies_refs:
        abet_los.extend(list(br.learning_outcomes.all().order_by("outcome_code", "pk")))
    annex11_rows = []
    for p in pilos:
        m = lo_map_by_pilo_id.get(p.pk) or lo_map_by_code.get(p.plo_code)
        linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
        annex11_rows.append(
            {
                "pilo": p,
                "cells": [{"abet_lo": alo, "mapped": alo.pk in linked_ids} for alo in abet_los],
            }
        )

    domains = list(Domain.objects.filter(academic_program_id=program).order_by("order", "pk"))
    annex12_rows = []
    for idx, dom in enumerate(domains, start=1):
        dom_offs = [off for off in offerings if off.domain_id == dom.pk]
        dom_ch = sum(float(off.course.credit_hours or 0) for off in dom_offs)
        computed_pct = (
            round((dom_ch / context["total_prog_credits"] * 100.0), 2)
            if context["total_prog_credits"]
            else 0.0
        )
        annex12_rows.append(
            {
                "no": idx,
                "domain": dom,
                "courses_count": len(dom_offs),
                "credit_hours": dom_ch,
                "weight_pct": (
                    getattr(dom, "weight_percentage", None)
                    if getattr(dom, "weight_percentage", None) is not None
                    else computed_pct
                ),
                "courses": [off.course for off in dom_offs],
            }
        )

    annex15_levels = []
    for lvl in context["structured_levels"]:
        sem1 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "1"), None)
        sem2 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "2"), None)
        sem1_items = sem1["items"] if sem1 else []
        sem2_items = sem2["items"] if sem2 else []
        max_rows = max(len(sem1_items), len(sem2_items), 1)
        paired_rows = [
            {
                "s1": sem1_items[i] if i < len(sem1_items) else None,
                "s2": sem2_items[i] if i < len(sem2_items) else None,
            }
            for i in range(max_rows)
        ]
        annex15_levels.append(
            {
                "level_number": lvl["level_number"],
                "level_name": lvl["level_name"],
                "sem1": sem1,
                "sem2": sem2,
                "paired_rows": paired_rows,
            }
        )

    course_ids = [off.course_id for off in offerings]
    course_specs = list(
        CourseSpecification.objects.filter(course_id__in=course_ids)
        .select_related("course_id", "instructor")
        .order_by("course_id__course_code")
    )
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
        }
    )
    return render(request, "program_specs/program_annexes_pdf.html", context)


@login_required
def export_program_annexes_docx(request, spec_id=None):
    """تصدير وتحميل كامل الملحقات الـ 19 في ملف Word (.docx) واحد شامل ومبوب."""
    from program_specs.services.annexes_docx import generate_program_annexes_docx

    spec = _get_spec_or_404(spec_id) if spec_id else ProgramSpecification.objects.first()
    docx_buffer = generate_program_annexes_docx(spec_id=spec.pk if spec else None, annex_num=None)
    file_name = "Program_Annexes_Complete_1_to_19.docx"
    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response


@login_required
def export_single_annex_docx(request, spec_id=None, annex_num="1"):
    """تصدير وتحميل ملحق فردي محدد (من 1 إلى 19 أو '-') في ملف Word (.docx) مستقل باسمه الرسمي الكامل."""
    import urllib.parse
    from program_specs.services.annexes_docx import ANNEX_META_BY_KEY, generate_program_annexes_docx

    spec = _get_spec_or_404(spec_id) if spec_id else ProgramSpecification.objects.first()
    docx_buffer = generate_program_annexes_docx(
        spec_id=spec.pk if spec else None, annex_num=annex_num
    )
    safe_key = str(annex_num).strip()
    meta = ANNEX_META_BY_KEY.get(safe_key)
    prog_code = spec.academic_program_id.program_code if spec else "Program"
    if meta and len(meta) > 3 and meta[3]:
        file_name = meta[3]
    else:
        file_name = f"Program_{prog_code}_Annex_{safe_key}.docx"

    encoded_filename = urllib.parse.quote(file_name)
    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="Program_{prog_code}_Annex_{safe_key}.docx"; filename*=UTF-8\'\'{encoded_filename}'
    )
    return response


@login_required
def export_program_annexes_zip(request, spec_id=None):
    """تصدير وتحميل مجلد مضغوط (.zip) يضم جميع الملاحق كملفات Word (.docx) منفصلة ومرتبة كما في AQMAS/docs."""
    from program_specs.services.annexes_docx import generate_program_annexes_zip

    spec = _get_spec_or_404(spec_id) if spec_id else ProgramSpecification.objects.first()
    zip_buffer = generate_program_annexes_zip(spec_id=spec.pk if spec else None)
    prog_code = spec.academic_program_id.program_code if spec else "Program"
    file_name = f"Program_Annexes_{prog_code}_Docs.zip"
    response = HttpResponse(zip_buffer.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response
