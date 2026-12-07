"""
خدمات مساعدة مشتركة لبناء بيانات الخطة الدراسية وحساب الساعات المعتمدة
وتجميع المقررات الاختيارية حسب مقررات الخطة الاختيارية (plan_slot -> elective_options).
"""

from collections import defaultdict
from decimal import Decimal
import re

from academic_structure.models import Course, CourseOffering, StudyPlan


def is_course_elective(course) -> bool:
    """تحديد ما إذا كان المقرر اختيارياً استناداً إلى الحقول المعتمدة الجديدة."""
    if not course:
        return False
    return bool(
        course.course_type == Course.CourseType.ELECTIVE
        or course.elective_mode
        in (Course.ElectiveMode.PLAN_SLOT, Course.ElectiveMode.ELECTIVE_OPTION)
    )


def classify_course_requirement(course) -> str:
    """تصنيف المقرر بدقة حسب طبيعته (course_nature) ومصدره (course_source) ونوعه (course_type)."""
    if not course:
        return "compulsory"

    if course.course_nature == Course.CourseNature.TRAINING:
        return "training"
    if course.course_nature == Course.CourseNature.PROJECT:
        return "project"

    if course.course_source == Course.CourseSource.UNIVERSITY:
        return "university"
    if course.course_source == Course.CourseSource.FACULTY:
        return "faculty"
    if course.course_source == Course.CourseSource.DEPARTMENT:
        return "department"

    if is_course_elective(course):
        return "elective"
    return "compulsory"


def calculate_study_plan_credit_hours(study_plan) -> Decimal:
    """
    حساب إجمالي الساعات المعتمدة لخطة دراسية:
    - تُستبعد أي مقررات بوضع elective_option من الجمع المباشر (حتى لو سُكّنت بالخطأ).
    - تُجمع ساعات المقررات المسكنة في الخطة شاملةً مقررات plan_slot مرة واحدة لكل مقرر.
    """
    if not study_plan:
        return Decimal("0.00")

    offerings = (
        CourseOffering.objects.filter(study_plan=study_plan)
        .select_related("course")
        .order_by("order", "pk")
    )
    total = Decimal("0.00")
    seen_course_ids = set()
    for off in offerings:
        c = off.course
        if not c or c.pk in seen_course_ids:
            continue
        if c.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION:
            continue
        seen_course_ids.add(c.pk)
        total += c.credit_hours or Decimal("0.00")
    return total


def _course_code_prefix(course, program=None) -> str:
    match = re.match(r"^([A-Za-z]+)", (course.course_code or "").strip())
    if match:
        return match.group(1).upper()
    if program and program.program_code:
        letters = [
            ch.upper()
            for ch in program.program_code
            if ch.isascii() and ch.isalpha()
        ]
        if len(letters) >= 2:
            return "".join(letters[:2])
    return "C"


def _format_num(val):
    f_val = float(val or 0)
    return int(f_val) if f_val.is_integer() else f_val


def _calc_totals(items):
    total_ch = sum(float(i["ch"]) for i in items)
    return {
        "ch": int(total_ch) if total_ch.is_integer() else round(total_ch, 2),
        "l": sum(i["l"] for i in items),
        "t": sum(i["t"] for i in items),
        "p": sum(i["p"] for i in items),
        "tr": sum(i.get("tr", 0) for i in items),
    }


def _format_prereq(course) -> str:
    prereqs = []
    if course.pre_request:
        prereqs.append(
            f"{course.pre_request.course_code} - "
            f"{course.pre_request.english_name or course.pre_request.course_name}"
        )
    if course.course_request:
        prereqs.append(f"مصاحب: {course.course_request.course_code}")
    return " | ".join(prereqs) if prereqs else "—"


def _format_course_dict(course, counter: int, term_label: str | None = None, group_num: int | None = None):
    if not term_label:
        term_label = f"{course.level_number or 1}-{course.semester_number or 1}"
    prac_or_train = (course.practical_hours or 0) + (course.training_hours or 0)
    return {
        "no": counter,
        "course": course,
        "term": term_label,
        "code": course.course_code,
        "name_en": course.english_name or course.course_name,
        "name_ar": course.arabic_name or course.course_name,
        "ch": _format_num(course.credit_hours),
        "l": course.lecture_hours or 0,
        "t": course.tutorial_hours or 0,
        "p": prac_or_train,
        "practical_hours": course.practical_hours or 0,
        "tr": course.training_hours or 0,
        "training_hours": course.training_hours or 0,
        "prereq": _format_prereq(course),
        "elective_group": group_num,
        "is_elective": is_course_elective(course),
    }


def build_study_plan_context(program, study_plan=None, include_empty_req_rows=False):
    """
    بناء السياق الكامل للخطة الدراسية وهيكل البرنامج والمقررات الاختيارية
    اعتماداً كلياً على الحقول الجديدة (course_type, course_source, course_nature, elective_mode, parent_elective_course).
    """
    if study_plan is None and program is not None:
        study_plan = (
            StudyPlan.objects.filter(academic_program_id=program)
            .order_by("-is_active", "-pk")
            .first()
        )

    raw_offerings = (
        list(
            CourseOffering.objects.filter(study_plan=study_plan)
            .select_related(
                "course",
                "course__pre_request",
                "course__course_request",
                "course__parent_elective_course",
                "course__domain",
                "academic_level",
                "domain",
            )
            .order_by(
                "academic_level__level_number",
                "academic_level__semester_number",
                "order",
                "pk",
            )
        )
        if study_plan
        else []
    )

    # استبعاد أي مقرر بوضع elective_option من جدول الفصول وجمع الساعات
    offerings = []
    seen_plan_course_ids = set()
    for off in raw_offerings:
        if not off.course or off.course_id in seen_plan_course_ids:
            continue
        if off.course.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION:
            continue
        seen_plan_course_ids.add(off.course_id)
        offerings.append(off)

    univ_req_list = []
    univ_elec_list = []
    fac_req_list = []
    fac_elec_list = []
    dept_req_list = []
    dept_elec_list = []
    prog_comp_list = []
    prog_elec_slots_list = []
    field_training_list = []
    project_courses_list = []

    elective_groups = []
    elective_option_courses = []
    prog_elec_list = []
    slot_group_map = {}

    for off in offerings:
        c = off.course
        lvl = off.academic_level
        term_label = (
            f"{lvl.level_number}-{lvl.semester_number}"
            if (lvl and lvl.level_number and lvl.semester_number)
            else f"{c.level_number}-{c.semester_number}"
        )
        elec = is_course_elective(c)

        if c.course_nature == Course.CourseNature.TRAINING:
            field_training_list.append(
                _format_course_dict(c, len(field_training_list) + 1, term_label)
            )
            continue

        if c.course_nature == Course.CourseNature.PROJECT:
            project_courses_list.append(
                _format_course_dict(c, len(project_courses_list) + 1, term_label)
            )
            continue

        if c.elective_mode == Course.ElectiveMode.PLAN_SLOT:
            grp_num = len(elective_groups) + 1
            slot_group_map[c.pk] = grp_num
            opts = list(
                Course.objects.filter(
                    elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
                    parent_elective_course=c,
                )
                .select_related("pre_request", "course_request", "domain")
                .order_by("order_in_domain", "course_code")
            )
            opt_dicts = []
            for idx_opt, opt in enumerate(opts, start=1):
                opt_term = f"{opt.level_number or c.level_number}-{opt.semester_number or c.semester_number}"
                d_opt = _format_course_dict(opt, idx_opt, opt_term, group_num=grp_num)
                opt_dicts.append(d_opt)
                prog_elec_list.append({**d_opt, "no": len(prog_elec_list) + 1})
                if opt not in elective_option_courses:
                    elective_option_courses.append(opt)

            slot_ch = _format_num(c.credit_hours)
            slot_ar = c.arabic_name or f"مقرر اختياري ({grp_num})"
            slot_en = c.english_name or f"Elective Course ({grp_num})"
            slot_p = (c.practical_hours or 0) + (c.training_hours or 0)
            elective_groups.append(
                {
                    "group_number": grp_num,
                    "slot_course": c,
                    "slot_code": c.course_code,
                    "slot_name_ar": slot_ar,
                    "slot_name_en": slot_en,
                    "level_semester": term_label,
                    "title_ar": f"المجموعة الاختيارية ({grp_num}) - {slot_ar}",
                    "title_en": f"Elective Group ({grp_num}) - {slot_en}",
                    "instruction_ar": f"يختار الطالب مقرراً واحداً فقط من هذه المجموعة ({slot_ch} ساعات معتمدة)",
                    "instruction_en": f"Student selects one course from this group ({slot_ch} Credit Hours)",
                    "courses": opt_dicts,
                    "option_courses": opts,
                    "count": len(opt_dicts),
                    "required_credits": slot_ch,
                    "required_l": c.lecture_hours or 0,
                    "required_t": c.tutorial_hours or 0,
                    "required_p": slot_p,
                    "required_tr": c.training_hours or 0,
                }
            )

        if c.course_source == Course.CourseSource.UNIVERSITY:
            target = univ_elec_list if elec else univ_req_list
            target.append(_format_course_dict(c, len(target) + 1, term_label))
        elif c.course_source == Course.CourseSource.FACULTY:
            target = fac_elec_list if elec else fac_req_list
            target.append(_format_course_dict(c, len(target) + 1, term_label))
        elif c.course_source == Course.CourseSource.DEPARTMENT:
            target = dept_elec_list if elec else dept_req_list
            target.append(_format_course_dict(c, len(target) + 1, term_label))
        else:
            if elec:
                slot_dict = _format_course_dict(
                    c,
                    len(prog_elec_slots_list) + 1,
                    term_label,
                    group_num=slot_group_map.get(c.pk),
                )
                prog_elec_slots_list.append(slot_dict)
                if c.elective_mode != Course.ElectiveMode.PLAN_SLOT:
                    prog_elec_list.append({**slot_dict, "no": len(prog_elec_list) + 1})
            else:
                prog_comp_list.append(
                    _format_course_dict(c, len(prog_comp_list) + 1, term_label)
                )

    univ_req_total = _calc_totals(univ_req_list)
    univ_elec_total = _calc_totals(univ_elec_list)
    fac_req_total = _calc_totals(fac_req_list)
    fac_elec_total = _calc_totals(fac_elec_list)
    dept_req_total = _calc_totals(dept_req_list)
    dept_elec_total = _calc_totals(dept_elec_list)
    prog_comp_total = _calc_totals(prog_comp_list)
    prog_elec_total = _calc_totals(prog_elec_slots_list)
    field_training_total = _calc_totals(field_training_list)
    project_courses_total = _calc_totals(project_courses_list)

    elective_groups_ch = sum(float(g["required_credits"] or 0) for g in elective_groups)
    elective_groups_total = {
        "ch": int(elective_groups_ch) if elective_groups_ch.is_integer() else round(elective_groups_ch, 2),
        "l": sum(g["required_l"] for g in elective_groups),
        "t": sum(g["required_t"] for g in elective_groups),
        "p": sum(g["required_p"] for g in elective_groups),
        "tr": sum(g["required_tr"] for g in elective_groups),
    }

    training_and_projects_total = {
        "ch": _format_num(
            float(field_training_total["ch"]) + float(project_courses_total["ch"])
        ),
        "l": field_training_total["l"] + project_courses_total["l"],
        "t": field_training_total["t"] + project_courses_total["t"],
        "p": field_training_total["p"] + project_courses_total["p"],
        "tr": field_training_total["tr"] + project_courses_total["tr"],
    }

    elec_req_count = len(prog_elec_slots_list)

    raw_structure = [
        (
            "متطلبات الجامعة",
            "University Requirements",
            "إجباري",
            "Compulsory",
            len(univ_req_list),
            univ_req_total["ch"],
            True,
        ),
        (
            "متطلبات الجامعة",
            "University Requirements",
            "اختياري",
            "Elective",
            len(univ_elec_list),
            univ_elec_total["ch"],
            len(univ_elec_list) > 0,
        ),
        (
            "متطلبات الكلية",
            "Faculty Requirements",
            "إجباري",
            "Compulsory",
            len(fac_req_list),
            fac_req_total["ch"],
            True,
        ),
        (
            "متطلبات الكلية",
            "Faculty Requirements",
            "اختياري",
            "Elective",
            len(fac_elec_list),
            fac_elec_total["ch"],
            len(fac_elec_list) > 0,
        ),
        (
            "متطلبات القسم",
            "Department Requirements",
            "إجباري",
            "Compulsory",
            len(dept_req_list),
            dept_req_total["ch"],
            len(dept_req_list) > 0,
        ),
        (
            "متطلبات القسم",
            "Department Requirements",
            "اختياري",
            "Elective",
            len(dept_elec_list),
            dept_elec_total["ch"],
            len(dept_elec_list) > 0,
        ),
        (
            "متطلبات التخصص الإجبارية",
            "Program Compulsory Requirements",
            "إجباري",
            "Compulsory",
            len(prog_comp_list),
            prog_comp_total["ch"],
            True,
        ),
        (
            "متطلبات التخصص الاختيارية",
            "Program Elective Requirements",
            "اختياري",
            "Elective",
            elec_req_count,
            prog_elec_total["ch"],
            True,
        ),
        (
            "التدريب الميداني",
            "Field Training",
            "إجباري",
            "Compulsory",
            len(field_training_list),
            field_training_total["ch"],
            True,
        ),
        (
            "مشاريع التخرج والبحث",
            "Graduation Research Projects",
            "إجباري",
            "Compulsory",
            len(project_courses_list),
            project_courses_total["ch"],
            True,
        ),
    ]

    program_structure_rows = []
    for req_ar, req_en, type_ar, type_en, count, credits, has_default in raw_structure:
        if not include_empty_req_rows and (not has_default or count == 0):
            continue
        program_structure_rows.append(
            {
                "no": len(program_structure_rows) + 1,
                "req_name": req_ar,
                "req_type": type_ar,
                "req_ar": req_ar,
                "req_en": req_en,
                "type_ar": type_ar,
                "type_en": type_en,
                "count": count,
                "credits": credits,
            }
        )

    all_totals_courses = sum(r["count"] for r in program_structure_rows)
    all_totals_ch_val = sum(float(r["credits"]) for r in program_structure_rows)
    all_totals_ch = (
        int(all_totals_ch_val)
        if all_totals_ch_val.is_integer()
        else round(all_totals_ch_val, 2)
    )
    total_prog_credits = float(
        all_totals_ch or (program.total_credit_hours if program else 0) or 0
    )

    for r in program_structure_rows:
        credits_val = float(r["credits"] or 0)
        if total_prog_credits > 0 and credits_val > 0:
            r["weight"] = f"{(credits_val / total_prog_credits * 100):.2f} %"
        else:
            r["weight"] = "0.00 %"

    # توزيع المقررات المسكنة في الخطة على المستويات والفصول (شاملةً plan_slot ودون تكرار elective_option)
    levels_data = defaultdict(lambda: defaultdict(list))
    plan_courses = []
    all_plan_and_option_courses = []
    seen_all_ids = set()

    options_by_slot_id = {
        grp["slot_course"].pk: grp["option_courses"] for grp in elective_groups
    }

    for off in offerings:
        c = off.course
        plan_courses.append(c)
        if c.pk not in seen_all_ids:
            seen_all_ids.add(c.pk)
            all_plan_and_option_courses.append(c)
        for opt_c in options_by_slot_id.get(c.pk, []):
            if opt_c.pk not in seen_all_ids:
                seen_all_ids.add(opt_c.pk)
                all_plan_and_option_courses.append(opt_c)

        lvl_num = str(
            off.academic_level.level_number
            if (off.academic_level and off.academic_level.level_number)
            else (c.level_number or 1)
        )
        sem_num = str(
            off.academic_level.semester_number
            if (off.academic_level and off.academic_level.semester_number)
            else (c.semester_number or 1)
        )

        p_hrs = (c.practical_hours or 0) + (c.training_hours or 0)
        off.p_hours = p_hrs

        if c.elective_mode == Course.ElectiveMode.PLAN_SLOT:
            grp_num = slot_group_map.get(c.pk, 1)
            off.prerequisite = (
                _format_prereq(c)
                if (c.pre_request or c.course_request)
                else f"يختار الطالب مقرراً واحداً من ({c.arabic_name or f'اختياري {grp_num}'})"
            )
            off.is_elective_slot = True
            off.elective_group = grp_num
        else:
            off.prerequisite = _format_prereq(c)
            off.is_elective_slot = False
            off.elective_group = None

        levels_data[lvl_num][sem_num].append(off)

    level_names_ar = {
        "1": "المستوى الأول (First Year)",
        "2": "المستوى الثاني (Second Year)",
        "3": "المستوى الثالث (Third Year)",
        "4": "المستوى الرابع (Fourth Year)",
        "5": "المستوى الخامس (Fifth Year)",
        "6": "المستوى السادس (Sixth Year)",
    }
    sem_names_ar = {
        "1": "الفصل الدراسي الأول (First Semester)",
        "2": "الفصل الدراسي الثاني (Second Semester)",
    }

    structured_levels = []
    for lvl_idx in sorted(
        levels_data.keys(), key=lambda x: (int(x) if str(x).isdigit() else 99, str(x))
    ):
        semesters = []
        for sem_idx in sorted(
            levels_data[lvl_idx].keys(),
            key=lambda x: (int(x) if str(x).isdigit() else 99, str(x)),
        ):
            items = levels_data[lvl_idx][sem_idx]
            total_credits_val = sum(
                float(item.course.credit_hours or 0) for item in items
            )
            total_credits = (
                int(total_credits_val)
                if total_credits_val.is_integer()
                else round(total_credits_val, 2)
            )
            total_lectures = sum(item.course.lecture_hours or 0 for item in items)
            total_tutorials = sum(item.course.tutorial_hours or 0 for item in items)
            total_practicals = sum(
                getattr(item, "p_hours", None)
                if getattr(item, "p_hours", None) is not None
                else ((item.course.practical_hours or 0) + (item.course.training_hours or 0))
                for item in items
            )
            total_trainings = sum(item.course.training_hours or 0 for item in items)
            semesters.append(
                {
                    "semester_number": sem_idx,
                    "semester_name": sem_names_ar.get(
                        str(sem_idx), f"الفصل {sem_idx}"
                    ),
                    "items": items,
                    "total_credits": total_credits,
                    "total_lectures": total_lectures,
                    "total_tutorials": total_tutorials,
                    "total_practicals": total_practicals,
                    "total_trainings": total_trainings,
                }
            )
        structured_levels.append(
            {
                "level_number": lvl_idx,
                "level_name": level_names_ar.get(
                    str(lvl_idx), f"المستوى {lvl_idx}"
                ),
                "semesters": semesters,
            }
        )

    return {
        "study_plan": study_plan,
        "offerings": offerings,
        "plan_courses": plan_courses,
        "elective_option_courses": elective_option_courses,
        "all_plan_and_option_courses": all_plan_and_option_courses,
        "structured_levels": structured_levels,
        "program_structure_rows": program_structure_rows,
        "all_totals_courses": all_totals_courses,
        "all_totals_ch": all_totals_ch,
        "total_prog_credits": total_prog_credits,
        "training_and_projects_total": training_and_projects_total,
        "univ_req_list": univ_req_list,
        "univ_req_total": univ_req_total,
        "univ_elec_list": univ_elec_list,
        "univ_elec_total": univ_elec_total,
        "fac_req_list": fac_req_list,
        "fac_req_total": fac_req_total,
        "fac_elec_list": fac_elec_list,
        "fac_elec_total": fac_elec_total,
        "dept_req_list": dept_req_list,
        "dept_req_total": dept_req_total,
        "dept_elec_list": dept_elec_list,
        "dept_elec_total": dept_elec_total,
        "prog_comp_list": prog_comp_list,
        "prog_comp_total": prog_comp_total,
        "prog_elec_list": prog_elec_list,
        "prog_elec_slots_list": prog_elec_slots_list,
        "prog_elec_total": prog_elec_total,
        "elective_groups": elective_groups,
        "elective_groups_total": elective_groups_total,
        "field_training_list": field_training_list,
        "field_training_total": field_training_total,
        "project_courses_list": project_courses_list,
        "project_courses_total": project_courses_total,
    }
