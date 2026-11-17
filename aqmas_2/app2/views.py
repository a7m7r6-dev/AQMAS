import types
from django.shortcuts import render, get_object_or_404
from django.http import Http404, HttpResponse
from collections import defaultdict
from app1.models import (
    AcademicUnit, AcademicUnitObjective, AcademicProgram, ProgramObjective,
    ProgramPILOs, TeachingStrategy, AssessmentStrategy, ProgramPolicy,
    GraduateAttribute, ProgramAssessment, FacilityRequired, StudyPlan,
    Course, AcademicLevel, Domain, CourseOffering, PromisingJob
)
from app2.models import (
    ProgramSpecification, ReferenceProgram, ReferenceObjective,
    GraduateSpecification, LearningOutcomes, LearningOutcomesLinkingMapping,
    ObjectivesLinkingMapping, CoursesLinking, MappingPILOsWithCourse
)
from app3.models import CourseSpecification


def _build_program_spec_context(spec):
    program = spec.academic_program_id
    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = faculty.parent_unit_id if faculty else None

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
    study_plan = StudyPlan.objects.filter(academic_program_id=program).first()
    offerings = (
        CourseOffering.objects.filter(study_plan=study_plan)
        .select_related("course", "course__pre_request", "course__course_request", "academic_level", "domain")
        .order_by("academic_level__level_number", "academic_level__semester_number", "order")
        if study_plan else []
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
        cr_val = float(c.credit_hours or 0)
        return {
            "no": counter,
            "term": term_label,
            "code": c.course_code,
            "name_en": c.english_name or c.course_name,
            "name_ar": c.arabic_name or c.course_name,
            "ch": int(cr_val) if cr_val.is_integer() else cr_val,
            "l": c.lecture_hours,
            "t": c.tutorial_hours,
            "p": c.lab_hours + c.practical_hours,
            "prereq": prereq_str,
            "elective_group": getattr(c, "elective_group", 1) or 1,
            "is_elective": bool(c.is_elective or c.course_type_1 == Course.CourseType1.OPTIONAL),
        }

    univ_req_list = []
    fac_req_list = []
    prog_comp_list = []
    prog_elec_list = []
    field_training_list = []
    project_courses_list = []

    for off in offerings:
        c = off.course
        cat = c.category_type_2 or ""
        ctype = c.course_type_1 or ""
        cname_lower = (c.english_name or c.course_name or "").lower()
        carabic = c.arabic_name or ""

        if cat == Course.CategoryType2.UNIVERSITY or "جامعة" in ctype or "university" in str(cat).lower():
            univ_req_list.append(format_course_item(off, len(univ_req_list) + 1))
        elif cat == Course.CategoryType2.FACULTY or "كلية" in ctype or "faculty" in str(cat).lower():
            fac_req_list.append(format_course_item(off, len(fac_req_list) + 1))
        elif c.is_elective or ctype == Course.CourseType1.OPTIONAL or "اختياري" in ctype:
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

    # Group elective courses by elective_group for Table 16-4 and study plan
    elective_groups_dict = defaultdict(list)
    for c_item in prog_elec_list:
        grp_num = c_item.get("elective_group") or 1
        elective_groups_dict[grp_num].append(c_item)

    elective_groups = []
    for grp_num in sorted(elective_groups_dict.keys()):
        courses_in_grp = elective_groups_dict[grp_num]
        sample_cr = courses_in_grp[0]["ch"] if courses_in_grp else 3
        sample_l = courses_in_grp[0]["l"] if courses_in_grp else 2
        sample_t = courses_in_grp[0]["t"] if courses_in_grp else 0
        sample_p = courses_in_grp[0]["p"] if courses_in_grp else 2
        elective_groups.append({
            "group_number": grp_num,
            "title_ar": f"المجموعة الاختيارية ({grp_num}) - اختياري {grp_num}",
            "title_en": f"Elective Group ({grp_num}) - Elective {grp_num}",
            "instruction_ar": f"يختار الطالب مقرراً واحداً من هذه المجموعة ({sample_cr} ساعات معتمدة)",
            "instruction_en": f"Student selects one course from this group ({sample_cr} Credit Hours)",
            "courses": courses_in_grp,
            "required_credits": sample_cr,
            "required_l": sample_l,
            "required_t": sample_t,
            "required_p": sample_p,
        })

    if elective_groups:
        req_ch = sum(g["required_credits"] for g in elective_groups)
        req_l = sum(g["required_l"] for g in elective_groups)
        req_t = sum(g["required_t"] for g in elective_groups)
        req_p = sum(g["required_p"] for g in elective_groups)
        prog_elec_total = {
            "ch": int(req_ch) if float(req_ch).is_integer() else req_ch,
            "l": req_l,
            "t": req_t,
            "p": req_p,
        }
    else:
        prog_elec_total = calc_totals(prog_elec_list)

    field_training_total = calc_totals(field_training_list)
    project_courses_total = calc_totals(project_courses_list)

    # Combined Training and Projects totals
    training_and_projects_total = {
        "ch": field_training_total["ch"] + project_courses_total["ch"],
        "l": field_training_total["l"] + project_courses_total["l"],
        "t": field_training_total["t"] + project_courses_total["t"],
        "p": field_training_total["p"] + project_courses_total["p"],
    }

    # Dynamic summary rows for Program Structure Table (strictly aggregated from actual DB courses)
    req_groups = defaultdict(list)
    for off in offerings:
        c = off.course
        ctype = c.course_type_1 or ""
        cat = c.category_type_2 or ""
        ar = c.arabic_name or ""
        en = (c.english_name or "").lower()

        if c.is_elective or "اختياري" in ctype:
            req_name = "متطلبات التخصص الاختيارية"
            req_type = "اختياري"
        elif "جامعة" in ctype or "جامعة" in cat or "university" in cat.lower():
            req_name = "متطلبات الجامعة"
            req_type = "إجباري"
        elif "كلية" in ctype or "كلية" in cat or "faculty" in cat.lower():
            req_name = "متطلبات الكلية"
            req_type = "إجباري"
        elif "تدريب" in ar or "training" in en or "تدريب" in cat:
            req_name = "التدريب الميداني"
            req_type = "إجباري"
        elif "مشروع" in ar or "project" in en or "مشروع" in cat:
            req_name = "مشاريع التخرج والبحث"
            req_type = "إجباري"
        else:
            req_name = "متطلبات التخصص الإجبارية"
            req_type = "إجباري"

        req_groups[(req_name, req_type)].append(c)

    cat_order = [
        "متطلبات الجامعة",
        "متطلبات الكلية",
        "متطلبات التخصص الإجبارية",
        "متطلبات التخصص الاختيارية",
        "التدريب الميداني",
        "مشاريع التخرج والبحث",
    ]
    sorted_cat_keys = sorted(req_groups.keys(), key=lambda k: cat_order.index(k[0]) if k[0] in cat_order else 99)

    elec_req_count = len(elective_groups) if elective_groups else len(prog_elec_list)
    program_structure_rows = []
    for (r_name, r_type) in sorted_cat_keys:
        c_list = req_groups[(r_name, r_type)]
        if r_type == "اختياري":
            c_count = elec_req_count
            c_credits = prog_elec_total["ch"]
        else:
            c_count = len(c_list)
            c_ch = sum(float(c.credit_hours or 0) for c in c_list)
            c_credits = int(c_ch) if c_ch.is_integer() else c_ch
        program_structure_rows.append({
            "no": len(program_structure_rows) + 1,
            "req_name": r_name,
            "req_type": r_type,
            "count": c_count,
            "credits": c_credits,
            # For backward compatibility if any template references old keys:
            "req_ar": r_name,
            "req_en": "",
            "type_ar": r_type,
            "type_en": "",
        })

    all_totals_courses = sum(r["count"] for r in program_structure_rows)
    all_totals_ch = sum(r["credits"] for r in program_structure_rows)
    total_prog_credits = float(all_totals_ch or program.total_credit_hours or 0)

    for r in program_structure_rows:
        credits_val = r["credits"]
        if total_prog_credits > 0 and credits_val > 0:
            r["weight"] = f"{(credits_val / total_prog_credits * 100):.2f} %"
        else:
            r["weight"] = "0.00 %"

    # Study Plan (Section 17 - Semester breakdown)
    levels_data = defaultdict(lambda: defaultdict(list))
    seen_elective_groups = defaultdict(lambda: defaultdict(set))
    for off in offerings:
        lvl_num = str(off.academic_level.level_number if off.academic_level else "1")
        sem_num = str(off.academic_level.semester_number if off.academic_level else "1")
        c = off.course
        is_elec = bool(c.is_elective or c.course_type_1 == Course.CourseType1.OPTIONAL)

        if is_elec:
            grp_num = getattr(c, "elective_group", 1) or 1
            if grp_num in seen_elective_groups[lvl_num][sem_num]:
                continue
            seen_elective_groups[lvl_num][sem_num].add(grp_num)
            elec_ch = float(c.credit_hours or 3)
            # Create a clean collapsed elective item representation
            elec_item = types.SimpleNamespace(
                pk=off.pk,
                id=off.pk,
                name=f"مقرر اختياري ({grp_num})",
                academic_level=off.academic_level,
                domain=off.domain,
                course=types.SimpleNamespace(
                    pk=c.pk,
                    id=c.pk,
                    name=f"مقرر اختياري ({grp_num})",
                    course_code=f"IT{lvl_num}{sem_num}E{grp_num}",
                    english_name=f"Elective Course ({grp_num})",
                    arabic_name=f"مقرر اختياري ({grp_num})",
                    credit_hours=int(elec_ch) if elec_ch.is_integer() else elec_ch,
                    lecture_hours=c.lecture_hours or 2,
                    tutorial_hours=c.tutorial_hours or 0,
                    practical_hours=(c.practical_hours or 0) or (c.lab_hours or 0) or 2,
                    lab_hours=0,
                    pre_request=None,
                    course_request=None,
                ),
                prerequisite="—",
                is_elective=True,
                elective_group=grp_num,
            )
            levels_data[lvl_num][sem_num].append(elec_item)
        else:
            if c.pre_request:
                off.prerequisite = f"{c.pre_request.course_code} - {c.pre_request.english_name or c.pre_request.course_name}"
            else:
                off.prerequisite = "—"
            # Ensure practical_hours is populated consistently
            if not off.course.practical_hours and getattr(off.course, 'lab_hours', 0):
                off.course.practical_hours = off.course.lab_hours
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
            total_practicals = sum(item.course.practical_hours for item in items)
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
            "semesters": semesters
        })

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

    # Official CAQA-T3 Section 21 (Table 51): University Grading System
    grading_scale = [
        {
            "range": "90 – 100",
            "grade_ar": "ممتاز",
            "grade_en": "Excellent",
            "symbol": "A",
            "status": "ناجح (Pass)",
        },
        {
            "range": "80 – 89",
            "grade_ar": "جيد جداً",
            "grade_en": "Very Good",
            "symbol": "B",
            "status": "ناجح (Pass)",
        },
        {
            "range": "65 – 79",
            "grade_ar": "جيد",
            "grade_en": "Good",
            "symbol": "C",
            "status": "ناجح (Pass)",
        },
        {
            "range": "50 – 64",
            "grade_ar": "مقبول",
            "grade_en": "Pass",
            "symbol": "D",
            "status": "ناجح (Pass)",
        },
        {
            "range": "< 50",
            "grade_ar": "ضعيف / راسب",
            "grade_en": "Poor / Fail",
            "symbol": "F",
            "status": "راسب (Fail)",
        },
    ]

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
        "study_plan": study_plan,
        "offerings": offerings,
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
        "elective_groups": elective_groups,
        "field_training_list": field_training_list,
        "field_training_total": field_training_total,
        "project_courses_list": project_courses_list,
        "project_courses_total": project_courses_total,
        "pilos_alignment_matrix": pilos_alignment_matrix,
        "curriculum_map_rows": curriculum_map_rows,
        "grading_scale": grading_scale,
        "references": references,
    }
    return context


def print_program_specification(request, spec_id=None):
    if spec_id:
        spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    else:
        spec = ProgramSpecification.objects.first()
        if not spec:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا توجد وثيقة برنامج أكاديمي متاحة للطباعة",
                    "empty_message": "يرجى إضافة وثيقة برنامج أكاديمي أولاً لعرض التوصيف الرسمي والطباعة.",
                },
            )
    context = _build_program_spec_context(spec)
    return render(request, "app2/program_specification_pdf.html", context)


def print_program_annexes(request, spec_id=None):
    if spec_id:
        spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    else:
        spec = ProgramSpecification.objects.first()
        if not spec:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا توجد ملاحق متاحة للطباعة",
                    "empty_message": "يرجى إضافة وثيقة برنامج أكاديمي أولاً لعرض كتيب الملاحق الـ 19.",
                },
            )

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

    # Annex 3 Matrix: PILOs (A1..D2) × 6 Reference Universities
    lo_mappings = list(
        LearningOutcomesLinkingMapping.objects.filter(
            program_specification_id=spec
        ).prefetch_related("course_id__reference_program_id")
    )
    lo_map_by_code = {m.plo_code: m for m in lo_mappings}
    annex3_rows = []
    for p in pilos:
        m = lo_map_by_code.get(p.plo_code)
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

    # Annex 5 Matrix: Courses Survey across the 6 Reference Universities
    course_linkings = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id")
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

    # Annex 6 Matrix: Program Objectives (PO1..PO4) × 6 Reference Universities
    obj_mappings = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .prefetch_related("reference_Objective_id__reference_program_id")
        .order_by("pk")
    )
    annex6_rows = []
    for idx, po in enumerate(prog_objs[:4]):
        m = obj_mappings[idx] if idx < len(obj_mappings) else None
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

    # Annex 9 Matrix: Graduate Attributes (G1..G10) × PILOs (A1..D2)
    grad_attrs = list(context["grad_attributes"])
    annex9_rows = []
    for ga in grad_attrs:
        linked_pilo_ids = {p.pk for p in ga.pilos.all()} if hasattr(ga, "pilos") else set()
        cells = [{"pilo_code": p.plo_code, "mapped": p.pk in linked_pilo_ids} for p in pilos]
        annex9_rows.append({
            "ga": ga,
            "cells": cells,
        })

    # Annex 10 Matrix: PILOs (A1..D2) × NARS Learning Outcomes
    nars_los = []
    for nr in nars_refs:
        nars_los.extend(list(nr.learning_outcomes.all().order_by("outcome_code", "pk")))
    annex10_rows = []
    for p in pilos:
        m = lo_map_by_code.get(p.plo_code)
        linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
        matched_nars = [lo for lo in nars_los if lo.pk in linked_ids]
        annex10_rows.append({
            "pilo": p,
            "matched_nars": matched_nars,
            "cells": [{"nars_lo": nlo, "mapped": nlo.pk in linked_ids} for nlo in nars_los],
        })

    # Annex 11 Matrix: PILOs (A1..D2) × ABET IT Criteria (a..m)
    abet_los = []
    for br in bodies_refs:
        abet_los.extend(list(br.learning_outcomes.all().order_by("outcome_code", "pk")))
    annex11_rows = []
    for p in pilos:
        m = lo_map_by_code.get(p.plo_code)
        linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
        annex11_rows.append({
            "pilo": p,
            "cells": [{"abet_lo": alo, "mapped": alo.pk in linked_ids} for alo in abet_los],
        })

    # Annex 12: Content Domains / Knowledge Areas & Relative Weights
    domains = list(Domain.objects.all().order_by("order", "pk"))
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

    annex_catalog = [
        {"id": "1", "title": "ملحق (1): إرشادات الهيئات الدولية والجمعيات العلمية (ABET / ACM-IEEE IT)"},
        {"id": "2", "title": "ملحق (2): البرامج المرجعية المقارنة (6 جامعات إقليمية ودولية)"},
        {"id": "3", "title": "ملحق (3): مصفوفة مواءمة مخرجات تعلم البرنامج PILOs مع الجامعات الـ 6 المرجعية"},
        {"id": "4", "title": "ملحق (4): مسح ومقارنة الساعات المعتمدة للبرامج المرجعية الـ 6 مع البرنامج الحالي"},
        {"id": "5", "title": "ملحق (5): مسح ومقارنة المقررات الدراسية مع الجامعات الـ 6 المرجعية"},
        {"id": "6", "title": "ملحق (6): مصفوفة مواءمة أهداف البرنامج POs مع أهداف الجامعات الـ 6 المرجعية"},
        {"id": "7", "title": "ملحق (7): مصفوفة مواءمة مخرجات التعلم PILOs (A1–D2) مع أهداف البرنامج POs (1–4)"},
        {"id": "-", "title": "ملحق (-): مخرجات التعلم المقصودة للبرنامج مصنفة حسب المجالات واستراتيجياتها"},
        {"id": "8", "title": "ملحق (8): مواصفات وسمات الخريج (Graduate Attributes)"},
        {"id": "9", "title": "ملحق (9): مصفوفة مواءمة سمات الخريج (G1–G10) مع مخرجات التعلم PILOs (A1–D2)"},
        {"id": "10", "title": "ملحق (10): مواءمة مخرجات التعلم وسمات الخريج مع المعايير الوطنية المرجعية (NARS)"},
        {"id": "11", "title": "ملحق (11): مصفوفة مواءمة مخرجات البرنامج PILOs مع معايير الاعتماد الدولي ABET (a–m)"},
        {"id": "12", "title": "ملحق (12): محاور ومجالات المحتوى المعرفي للبرنامج والأوزان النسبية"},
        {"id": "13", "title": "ملحق (13): آلية ترميز المقررات الدراسية وتوزيعها على الفصول"},
        {"id": "14", "title": "ملحق (14): خريطة المنهج الشاملة (Curriculum Map: Courses × PILOs A1–D2)"},
        {"id": "15", "title": "ملحق (15): الخطة الدراسية الفصلية المتقابلة (فصل أول × فصل ثانٍ)"},
        {"id": "16", "title": "ملحق (16): هيكل البرنامج وتصنيف المقررات حسب المتطلبات"},
        {"id": "17", "title": "ملحق (17): دليل توصيفات المقررات المختصر (Course Catalog Descriptions)"},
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
from core.models import AcademicStaff, ApprovalStatus, WorkflowAuditLog
from core.permissions import record_workflow_transition, role_required
from core.services import validate_program_specification


@role_required(AcademicStaff.Role.PROGRAM_SPECIFIER, AcademicStaff.Role.HEAD_OF_DEPARTMENT)
def program_workspace_view(request, spec_id=None):
    """
    بوابة موصّف البرنامج الأكاديمي المعزولة (Guided 6-Step Wizard Workspace):
    - مقسمة إلى 6 خطوات واضحة ومنفصلة لمنع أي تشويش بصري.
    - مقيدة بصلاحيات موصّف البرنامج وحصر البرامج المسندة إليه.
    - تفرض قفل التعديل التلقائي بمجرد رفع الوثيقة لرئيس القسم (State Machine).
    """
    staff = getattr(request.user, "academic_staff", None)
    scoped_qs = ProgramSpecification.objects.select_related(
        "academic_program_id__academic_unit_id"
    )
    if staff and not request.user.is_superuser:
        assigned_progs = staff.assigned_programs.all()
        if assigned_progs.exists():
            scoped_qs = scoped_qs.filter(academic_program_id__in=assigned_progs)
        elif staff.academic_unit:
            scoped_qs = scoped_qs.filter(
                academic_program_id__academic_unit_id=staff.academic_unit
            )

    if spec_id:
        spec = get_object_or_404(scoped_qs, pk=spec_id)
    else:
        spec = scoped_qs.first() or ProgramSpecification.objects.first()
        if not spec:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "actor_badge": "SPEC",
                    "portal_name": "بوابة موصّف البرنامج الأكاديمي",
                    "empty_title": "لا توجد وثيقة برنامج أكاديمي مسجلة حالياً",
                    "empty_message": "يمكنك إضافة وثيقة برنامج أكاديمي جديدة يدوياً عبر لوحة الإدارة للبدء بصياغة معايير البرنامج ومخرجاته والملاحق الـ 19.",
                    "action_url": reverse("admin:app2_programspecification_add"),
                    "action_label": "إضافة وثيقة برنامج جديدة يدوياً",
                },
            )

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

    if request.method == "POST":
        action = request.POST.get("action")
        target_step = request.POST.get("next_step", current_step)

        # السماح بفتح دورة تحديث جديدة إذا كانت الوثيقة معتمدة وأراد الموصّف بدء تحديثها
        if action == "reopen_draft":
            old_status = spec.status
            spec.status = ApprovalStatus.DRAFT
            spec.save(update_fields=["status"])
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                doc_id=spec.pk,
                doc_title=f"وثيقة برنامج {program.program_name} (v{spec.version_number})",
                actor=staff,
                from_status=old_status,
                to_status=ApprovalStatus.DRAFT,
                action_label="فتح مسودة التوصيف للتعديل والتحديث",
                notes="بدء دورة مراجعة/تحديث من موصّف البرنامج.",
            )
            messages.success(request, "🔓 تم فتح مسودة وثيقة البرنامج للتعديل بنجاح.")
            return redirect(f"{reverse('actor_specifier_home')}?step={target_step}")

        # التحقق من أن الوثيقة متاحة للتعديل قبل أي عملية حفظ أو رفع
        if not spec.is_editable_by_author:
            messages.error(
                request,
                f"🔒 لا يمكن تعديل الوثيقة حالياً لأنها في حالة ({spec.get_status_display()}).",
            )
            return redirect(f"{reverse('actor_specifier_home')}?step={current_step}")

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
                spec.save()
                messages.success(request, "✅ تم حفظ الهوية ورسالة البرنامج بنجاح.")

            elif action == "add_program_objective":
                obj_code = request.POST.get("objective_id", "").strip()
                obj_text = request.POST.get("objective_text", "").strip()
                if obj_code and obj_text:
                    ProgramObjective.objects.update_or_create(
                        academic_program_id=program,
                        objective_id=obj_code,
                        defaults={
                            "name": obj_code,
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
                            "name": plo_code,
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
                for ga in grad_attrs:
                    selected_pilo_ids = [
                        p.pk
                        for p in pilos
                        if request.POST.get(f"ga_pilo_{ga.pk}_{p.pk}") == "1"
                    ]
                    if hasattr(ga, "pilos"):
                        ga.pilos.set(selected_pilo_ids)
                messages.success(request, "✅ تم تحديث مصفوفة مواءمة سمات الخريج مع المخرجات (GA × PILOs).")

            elif action == "update_curriculum_cell":
                course_id = request.POST.get("course_id")
                pilo_id = request.POST.get("pilo_id")
                level_val = request.POST.get("level", "I")
                if course_id and pilo_id:
                    course_obj = get_object_or_404(Course, pk=course_id)
                    pilo_obj = get_object_or_404(ProgramPILOs, pk=pilo_id, academic_program_id=program)
                    level_mapping = {
                        "I": MappingPILOsWithCourse.Level.INTRODUCTORY,
                        "introductory": MappingPILOsWithCourse.Level.INTRODUCTORY,
                        "P": MappingPILOsWithCourse.Level.INTERMEDIATE,
                        "intermediate": MappingPILOsWithCourse.Level.INTERMEDIATE,
                        "M": MappingPILOsWithCourse.Level.ADVANCED,
                        "advanced": MappingPILOsWithCourse.Level.ADVANCED,
                        "A": MappingPILOsWithCourse.Level.ADVANCED,
                    }
                    cov_level = level_mapping.get(level_val, MappingPILOsWithCourse.Level.INTRODUCTORY)
                    MappingPILOsWithCourse.objects.update_or_create(
                        course=course_obj,
                        pilo=pilo_obj,
                        defaults={
                            "level": cov_level,
                        },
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
                        action_label="رفع وثيقة توصيف البرنامج لرئيس القسم العلمي",
                        notes=submit_notes or "تم استيفاء فحص بوابة الجودة ورفع الوثيقة لمراجعة القسم.",
                    )
                    messages.success(
                        request,
                        "🚀 تم رفع وثيقة توصيف البرنامج إلى رئيس القسم العلمي وقفل التعديل المباشر بنجاح!",
                    )
                    target_step = "6"

        return redirect(f"{reverse('actor_specifier_home')}?step={target_step}")

    context = _build_program_spec_context(spec)
    pilo_po_interactive = []
    for p in pilos:
        linked_ids = {o.pk for o in p.objectives.all()} if hasattr(p, "objectives") else set()
        pilo_po_interactive.append({
            "pilo": p,
            "cells": [{"po": po, "mapped": po.pk in linked_ids} for po in prog_objs],
        })

    ga_pilo_interactive = []
    for ga in grad_attrs:
        linked_ids = {p.pk for p in ga.pilos.all()} if hasattr(ga, "pilos") else set()
        ga_pilo_interactive.append({
            "ga": ga,
            "cells": [{"pilo": p, "mapped": p.pk in linked_ids} for p in pilos],
        })

    audit_logs = list(
        WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id=spec.pk,
        ).select_related("actor")
    )

    annex_cards = [
        {"id": "1", "code": "ملحق (1)", "title": "إرشادات الهيئات الدولية (ABET / ACM-IEEE IT)"},
        {"id": "2", "code": "ملحق (2)", "title": "البرامج المرجعية المقارنة (6 جامعات)"},
        {"id": "3", "code": "ملحق (3)", "title": "مواءمة PILOs مع الجامعات الـ 6"},
        {"id": "4", "code": "ملحق (4)", "title": "مقارنة الساعات المعتمدة للجامعات الـ 6"},
        {"id": "5", "code": "ملحق (5)", "title": "مقارنة المقررات مع الجامعات الـ 6"},
        {"id": "6", "code": "ملحق (6)", "title": "مواءمة أهداف البرنامج POs مع الجامعات الـ 6"},
        {"id": "7", "code": "ملحق (7)", "title": "مصفوفة مواءمة PILOs مع الأهداف POs"},
        {"id": "8", "code": "ملحق (8)", "title": "مواصفات وسمات الخريج (G1–G10)"},
        {"id": "9", "code": "ملحق (9)", "title": "مصفوفة مواءمة سمات الخريج مع PILOs"},
        {"id": "10", "code": "ملحق (10)", "title": "المواءمة مع المعايير الوطنية (NARS)"},
        {"id": "11", "code": "ملحق (11)", "title": "المواءمة مع معايير ABET (a–m)"},
        {"id": "12", "code": "ملحق (12)", "title": "محاور المحتوى المعرفي والأوزان النسبية"},
        {"id": "13", "code": "ملحق (13)", "title": "آلية ترميز المقررات الدراسية"},
        {"id": "14", "code": "ملحق (14)", "title": "خريطة المنهج الشاملة (46 مقرراً × PILOs)"},
        {"id": "15", "code": "ملحق (15)", "title": "الخطة الدراسية الفصلية المتقابلة"},
        {"id": "16", "code": "ملحق (16)", "title": "هيكل البرنامج وتوزيع المتطلبات"},
        {"id": "17", "code": "ملحق (17)", "title": "دليل توصيفات المقررات المختصر"},
        {"id": "18", "code": "ملحق (18)", "title": "سجل وثائق توصيف المقررات المعتمدة"},
        {"id": "19", "code": "ملحق (19)", "title": "السير الذاتية لفريق إعداد التوصيف"},
    ]

    offerings = context.get("offerings", [])
    cmap_qs = MappingPILOsWithCourse.objects.filter(pilo__in=pilos).select_related("course", "pilo")
    cmap_lookup = {(cm.course_id, cm.pilo_id): cm for cm in cmap_qs}
    curriculum_matrix = []
    for off in offerings:
        c = off.course
        cells = []
        for p in pilos:
            cm = cmap_lookup.get((c.pk, p.pk))
            if cm:
                lvl = "I" if cm.level == MappingPILOsWithCourse.Level.INTRODUCTORY else (
                    "P" if cm.level == MappingPILOsWithCourse.Level.INTERMEDIATE else "M"
                )
                cells.append({"level": lvl, "weight": cm.weight})
            else:
                cells.append(None)
        curriculum_matrix.append({
            "course": c,
            "offering": off,
            "cells": cells,
        })

    context.update({
        "active_nav": "program_workspace",
        "current_step": current_step,
        "pilo_po_interactive": pilo_po_interactive,
        "ga_pilo_interactive": ga_pilo_interactive,
        "curriculum_matrix": curriculum_matrix,
        "validation_errors": validate_program_specification(spec),
        "audit_logs": audit_logs,
        "annex_cards": annex_cards,
        "plo_categories": ProgramPILOs.PILOsType.choices,
    })
    return render(request, "app2/program_workspace.html", context)


def export_program_annexes_docx(request, spec_id=None):
    """
    تصدير وتحميل كامل الملحقات الـ 19 في ملف Word (.docx) واحد شامل ومبوب
    """
    from app2.services.annexes_docx import generate_program_annexes_docx
    docx_buffer = generate_program_annexes_docx(spec_id=spec_id, annex_num=None)
    file_name = "Program_Annexes_Complete_1_to_19.docx"
    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response


def export_single_annex_docx(request, spec_id=None, annex_num=1):
    """
    تصدير وتحميل ملحق فردي محدد (من 1 إلى 19) في ملف Word (.docx) مستقل
    """
    from app2.services.annexes_docx import generate_program_annexes_docx
    docx_buffer = generate_program_annexes_docx(spec_id=spec_id, annex_num=annex_num)
    file_name = f"Program_Annex_{annex_num}.docx"
    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response
