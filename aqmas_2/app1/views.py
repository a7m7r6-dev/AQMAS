"""
واجهات عرض وخدمات تصدير وثيقة توصيف البرنامج الأكاديمي (app1)
وفق المنهجية المعيارية المعتمدة لنظام AQMAS.
"""

from collections import defaultdict
from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse, Http404

from app1.models import (
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    CourseOffering,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    StudyPlan,
    TeachingStrategy,
)
from app2.models import ProgramSpecification
from app2.views import _build_program_spec_context
from app1.services.program_docx import generate_program_specification_docx


def print_program_specification(request, spec_id=None):
    """
    معاينة وطباعة وثيقة توصيف البرنامج الأكاديمي الكاملة بتنسيق جاهز للطباعة وتصدير PDF.
    """
    if spec_id:
        spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    else:
        spec = ProgramSpecification.objects.select_related("academic_program_id").first()
        if not spec:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا يوجد توصيف برنامج متاح للطباعة حالياً",
                    "empty_message": "يرجى إضافة برنامج وتوصيفه أولاً لعرض وثيقة التوصيف الشاملة.",
                },
            )

    context = _build_program_spec_context(spec)
    return render(request, "app2/program_specification_pdf.html", context)


def export_program_specification_docx(request, spec_id=None):
    """
    تصدير وتحميل وثيقة توصيف البرنامج الأكاديمي الكاملة بصيغة Word (.docx)
    مطابقة تماماً لوثيقة 'توصيف تكنولوجيا معلومات- 2025.docx'.
    """
    program = None
    if spec_id:
        spec = ProgramSpecification.objects.filter(pk=spec_id).first()
        if spec:
            program = spec.academic_program_id
    if not program:
        program = AcademicProgram.objects.first()

    docx_buffer = generate_program_specification_docx(program.id if program else None)
    file_name = f"Program_Specification_{program.program_code if program else 'IT'}_2025.docx"

    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response


def print_app1_program(request, program_id=None):
    """
    Renders an official, printable academic document containing
    ALL outputs and specifications belonging strictly to APP1
    (Program, Objectives, PILOs, Attributes, Strategies, Policies,
    Facilities, Assessments, and Study Plan/Courses) without any dependency
    on APP2 (ProgramSpecification / ReferencePrograms).
    """
    if program_id:
        program = get_object_or_404(AcademicProgram, pk=program_id)
    else:
        program = AcademicProgram.objects.first()
        if not program:
            raise Http404("No Academic Program found.")

    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = faculty.parent_unit_id if faculty else None

    # Institutional & Program Objectives
    univ_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=univ) if univ else []
    fac_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=faculty) if faculty else []
    dept_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=dept) if dept else []
    prog_objectives = ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "objective_id")

    # Program Intended Learning Outcomes (PILOs)
    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by("pilos_type", "order")

    def flatten_list(val):
        res = []
        if isinstance(val, (list, tuple)):
            for v in val:
                res.extend(flatten_list(v))
        elif isinstance(val, str):
            res.append(val)
        elif isinstance(val, dict):
            t = val.get("title") or val.get("name") or str(val)
            res.append(t)
        elif val:
            res.append(str(val))
        return res

    # PILOs Alignment Matrix dynamically built from ProgramPILOs in DB
    pilos_alignment_matrix = []
    prog_objs = list(prog_objectives)
    for p in pilos:
        codes = flatten_list(p.plo_code) if p.plo_code else [str(p.id)]
        aligned_obj_ids = set(p.program_objectives.values_list("id", flat=True))
        for c in codes:
            pilos_alignment_matrix.append({
                "code": c,
                "domain": p.get_pilos_type_display(),
                "text": p.pilos_text,
                "matches": [obj.id in aligned_obj_ids for obj in prog_objs],
            })

    # Graduate Attributes, Strategies, Policies, Facilities & Assessments
    grad_attributes = GraduateAttribute.objects.filter(academic_program_id=program).order_by("order", "attribute_code")
    teaching_strategies = TeachingStrategy.objects.filter(academic_program_id=program).order_by("order")
    assessment_strategies = AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order")
    policies = ProgramPolicy.objects.filter(academic_program_id=program).order_by("order")
    facilities = FacilityRequired.objects.filter(academic_program_id=program).order_by("order")
    assessments = ProgramAssessment.objects.filter(academic_program_id=program).order_by("order")

    # Study Plan and Courses
    study_plan = StudyPlan.objects.filter(academic_program_id=program).first()
    offerings = (
        CourseOffering.objects.filter(study_plan=study_plan)
        .select_related("course", "course__pre_request", "course__course_request", "academic_level", "domain")
        .order_by("academic_level__level_number", "academic_level__semester_number", "order")
        if study_plan
        else []
    )

    def format_course_item(off, counter):
        c = off.course
        lvl = off.academic_level
        term_label = f"{lvl.level_number}-{lvl.semester_number}" if lvl else "—"
        prereqs = []
        if c.pre_request:
            prereqs.append(f"{c.pre_request.course_code} - {c.pre_request.english_name or c.pre_request.course_name}")
        if c.course_request:
            prereqs.append(f"مصاحب: {c.course_request.course_code}")
        prereq_str = " | ".join(prereqs) if prereqs else "—"
        return {
            "no": counter,
            "term": term_label,
            "code": c.course_code,
            "name_en": c.english_name or c.course_name,
            "name_ar": c.arabic_name or c.course_name,
            "ch": float(c.credit_hours or 0),
            "l": c.lecture_hours,
            "t": c.tutorial_hours,
            "p": c.lab_hours + c.practical_hours,
            "prereq": prereq_str,
        }

    univ_req_list = []
    fac_req_list = []
    prog_comp_list = []
    prog_elec_list = []
    field_training_list = []
    project_courses_list = []

    for off in offerings:
        c = off.course
        cat = c.category_type_2
        ctype = c.course_type_1
        cname_lower = (c.english_name or c.course_name or "").lower()
        carabic = c.arabic_name or ""

        if cat == Course.CategoryType2.UNIVERSITY:
            univ_req_list.append(format_course_item(off, len(univ_req_list) + 1))
        elif cat == Course.CategoryType2.FACULTY:
            fac_req_list.append(format_course_item(off, len(fac_req_list) + 1))
        elif off.is_elective or ctype == Course.CourseType1.OPTIONAL:
            prog_elec_list.append(format_course_item(off, len(prog_elec_list) + 1))
        elif "training" in cname_lower or "تدريب" in carabic:
            field_training_list.append(format_course_item(off, len(field_training_list) + 1))
        elif "project" in cname_lower or "مشروع" in carabic:
            project_courses_list.append(format_course_item(off, len(project_courses_list) + 1))
        else:
            prog_comp_list.append(format_course_item(off, len(prog_comp_list) + 1))

    def calc_totals(items):
        return {
            "ch": int(sum(i["ch"] for i in items)) if sum(i["ch"] for i in items).is_integer() else sum(i["ch"] for i in items),
            "l": sum(i["l"] for i in items),
            "t": sum(i["t"] for i in items),
            "p": sum(i["p"] for i in items),
        }

    univ_req_total = calc_totals(univ_req_list)
    fac_req_total = calc_totals(fac_req_list)
    prog_comp_total = calc_totals(prog_comp_list)
    prog_elec_total = calc_totals(prog_elec_list)
    field_training_total = calc_totals(field_training_list)
    project_courses_total = calc_totals(project_courses_list)

    training_and_projects_total = {
        "ch": field_training_total["ch"] + project_courses_total["ch"],
        "l": field_training_total["l"] + project_courses_total["l"],
        "t": field_training_total["t"] + project_courses_total["t"],
        "p": field_training_total["p"] + project_courses_total["p"],
    }

    all_totals_courses = len(offerings)
    all_totals_ch = sum(t["ch"] for t in [univ_req_total, fac_req_total, prog_comp_total, prog_elec_total, field_training_total, project_courses_total])
    total_prog_credits = float(program.total_credit_hours or all_totals_ch or 0)

    def calc_weight(credits_val):
        if total_prog_credits > 0 and credits_val > 0:
            return f"{(credits_val / total_prog_credits * 100):.2f}%"
        return "0.00%"

    program_structure_rows = [
        {"no": 1, "req_ar": "متطلبات الجامعة", "req_en": "University Requirements", "type_ar": "إجباري", "type_en": "Compulsory", "count": len(univ_req_list), "credits": univ_req_total["ch"], "weight": calc_weight(univ_req_total["ch"])},
        {"no": 2, "req_ar": "متطلبات الجامعة", "req_en": "University Requirements", "type_ar": "اختياري", "type_en": "Elective", "count": 0, "credits": 0, "weight": "0.00%"},
        {"no": 3, "req_ar": "متطلبات الكلية", "req_en": "Faculty Requirements", "type_ar": "إجباري", "type_en": "Compulsory", "count": len(fac_req_list), "credits": fac_req_total["ch"], "weight": calc_weight(fac_req_total["ch"])},
        {"no": 4, "req_ar": "متطلبات الكلية", "req_en": "Faculty Requirements", "type_ar": "اختياري", "type_en": "Elective", "count": 0, "credits": 0, "weight": "0.00%"},
        {"no": 5, "req_ar": "متطلبات التخصص الإجبارية", "req_en": "Program Compulsory Requirements", "type_ar": "إجباري", "type_en": "Compulsory", "count": len(prog_comp_list), "credits": prog_comp_total["ch"], "weight": calc_weight(prog_comp_total["ch"])},
        {"no": 6, "req_ar": "متطلبات التخصص الاختيارية", "req_en": "Program Elective Requirements", "type_ar": "اختياري", "type_en": "Elective", "count": len(prog_elec_list), "credits": prog_elec_total["ch"], "weight": calc_weight(prog_elec_total["ch"])},
        {"no": 7, "req_ar": "التدريب الميداني", "req_en": "Field Training", "type_ar": "إجباري", "type_en": "Compulsory", "count": len(field_training_list), "credits": field_training_total["ch"], "weight": calc_weight(field_training_total["ch"])},
        {"no": 8, "req_ar": "مشاريع التخرج والبحث", "req_en": "Graduation Research Projects", "type_ar": "إجباري", "type_en": "Compulsory", "count": len(project_courses_list), "credits": project_courses_total["ch"], "weight": calc_weight(project_courses_total["ch"])},
    ]

    # Semester breakdown
    levels_data = defaultdict(lambda: defaultdict(list))
    for off in offerings:
        lvl_num = off.academic_level.level_number if off.academic_level else "1"
        sem_num = off.academic_level.semester_number if off.academic_level else "1"
        c = off.course
        if c.pre_request:
            off.prerequisite = f"{c.pre_request.course_code} - {c.pre_request.english_name or c.pre_request.course_name}"
        else:
            off.prerequisite = "—"
        levels_data[lvl_num][sem_num].append(off)

    level_names_ar = {
        "1": "المستوى الأول (First Year)",
        "2": "المستوى الثاني (Second Year)",
        "3": "المستوى الثالث (Third Year)",
        "4": "المستوى الرابع (Fourth Year)",
    }
    sem_names_ar = {
        "1": "الفصل الدراسي الأول (First Semester)",
        "2": "الفصل الدراسي الثاني (Second Semester)",
    }

    structured_levels = []
    for lvl_idx in sorted(levels_data.keys()):
        semesters = []
        for sem_idx in sorted(levels_data[lvl_idx].keys()):
            items = levels_data[lvl_idx][sem_idx]
            total_credits = sum(item.course.credit_hours for item in items)
            total_lectures = sum(item.course.lecture_hours for item in items)
            total_tutorials = sum(item.course.tutorial_hours for item in items)
            total_practicals = sum(item.course.practical_hours + item.course.lab_hours for item in items)
            semesters.append({
                "semester_number": sem_idx,
                "semester_name": sem_names_ar.get(str(sem_idx), f"الفصل {sem_idx}"),
                "items": items,
                "total_credits": total_credits,
                "total_lectures": total_lectures,
                "total_tutorials": total_tutorials,
                "total_practicals": total_practicals,
            })
        structured_levels.append({
            "level_number": lvl_idx,
            "level_name": level_names_ar.get(str(lvl_idx), f"المستوى {lvl_idx}"),
            "semesters": semesters,
        })

    context = {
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
        "facilities": facilities,
        "assessments": assessments,
        "study_plan": study_plan,
        "structured_levels": structured_levels,
        "program_structure_rows": program_structure_rows,
        "all_totals_courses": all_totals_courses,
        "all_totals_ch": all_totals_ch,
        "total_prog_credits": total_prog_credits,
        "training_and_projects_total": training_and_projects_total,
        "univ_req_list": univ_req_list,
        "univ_req_total": univ_req_total,
        "fac_req_list": fac_req_list,
        "fac_req_total": fac_req_total,
        "prog_comp_list": prog_comp_list,
        "prog_comp_total": prog_comp_total,
        "prog_elec_list": prog_elec_list,
        "prog_elec_total": prog_elec_total,
        "field_training_list": field_training_list,
        "field_training_total": field_training_total,
        "project_courses_list": project_courses_list,
        "project_courses_total": project_courses_total,
    }
    return render(request, "app1/program_outcomes_pdf.html", context)
