"""
خدمات مساعدة مشتركة لبناء بيانات الخطة الدراسية وحساب الساعات المعتمدة
وتجميع المقررات الاختيارية حسب مجموعاتها (اختياري 1، اختياري 2، ...).
"""

from collections import defaultdict
from decimal import Decimal
import re
import types

from app1.models import Course, CourseOffering, StudyPlan


def is_course_elective(course) -> bool:
    """تحديد ما إذا كان المقرر اختيارياً عبر حقل is_elective أو حقل course_type_1."""
    if not course:
        return False
    ctype = (course.course_type_1 or "").strip()
    return bool(
        course.is_elective
        or "اختياري" in ctype
        or ctype.lower() == "optional"
    )


def classify_course_requirement(course) -> str:
    """تصنيف المقرر إلى فئة المتطلب الأكاديمي المعتمدة في هيكل البرنامج."""
    cat = (course.category_type_2 or "").strip()
    ctype = (course.course_type_1 or "").strip()
    ar = course.arabic_name or ""
    en = (course.english_name or course.course_name or "").lower()

    if cat == Course.CategoryType2.UNIVERSITY or "جامعة" in ctype or "جامعة" in cat or "university" in cat.lower():
        return "university"
    if cat == Course.CategoryType2.FACULTY or "كلية" in ctype or "كلية" in cat or "faculty" in cat.lower():
        return "faculty"
    if is_course_elective(course):
        return "elective"
    if cat == Course.CategoryType2.TRAINING or "training" in en or "تدريب" in ar or "تدريب" in cat:
        return "training"
    if cat == Course.CategoryType2.PROJECT or "project" in en or "مشروع" in ar or "مشروع" in cat:
        return "project"
    return "compulsory"


def calculate_study_plan_credit_hours(study_plan) -> Decimal:
    """
    حساب إجمالي الساعات المعتمدة لخطة دراسية:
    - تُجمع ساعات المقررات الإجبارية بالكامل.
    - كل مجموعة اختيارية (اختياري 1، اختياري 2، ...) تُحتسب ساعاتها مرة واحدة فقط.
    """
    if not study_plan:
        return Decimal("0.00")

    offerings = (
        CourseOffering.objects
        .filter(study_plan=study_plan)
        .select_related("course")
        .order_by("order", "pk")
    )
    total = Decimal("0.00")
    seen_elective_groups = set()
    for off in offerings:
        c = off.course
        ch = c.credit_hours or Decimal("0.00")
        if is_course_elective(c):
            grp = c.elective_group or 1
            if grp in seen_elective_groups:
                continue
            seen_elective_groups.add(grp)
        total += ch
    return total


def _course_code_prefix(course, program=None) -> str:
    match = re.match(r"^([A-Za-z]+)", (course.course_code or "").strip())
    if match:
        return match.group(1).upper()
    if program and program.program_code:
        letters = [ch.upper() for ch in program.program_code if ch.isascii() and ch.isalpha()]
        if len(letters) >= 2:
            return "".join(letters[:2])
    return "C"


def _format_num(val):
    f_val = float(val or 0)
    return int(f_val) if f_val.is_integer() else f_val


def _calc_totals(items):
    total_ch = sum(float(i["ch"]) for i in items)
    return {
        "ch": int(total_ch) if total_ch.is_integer() else total_ch,
        "l": sum(i["l"] for i in items),
        "t": sum(i["t"] for i in items),
        "p": sum(i["p"] for i in items),
    }


def build_study_plan_context(program, study_plan=None, include_empty_req_rows=False):
    """
    بناء السياق الكامل للخطة الدراسية وهيكل البرنامج والمقررات الاختيارية مجمّعة حسب المجموعة.
    """
    if study_plan is None and program is not None:
        study_plan = (
            StudyPlan.objects
            .filter(academic_program_id=program)
            .order_by("-is_active", "pk")
            .first()
        )

    offerings = (
        list(
            CourseOffering.objects.filter(study_plan=study_plan)
            .select_related(
                "course",
                "course__pre_request",
                "course__course_request",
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

    def format_course_item(off, counter):
        c = off.course
        lvl = off.academic_level
        term_label = f"{lvl.level_number}-{lvl.semester_number}" if lvl else f"{c.level_number}-{c.semester_number}"
        prereqs = []
        if c.pre_request:
            prereqs.append(
                f"{c.pre_request.course_code} - {c.pre_request.english_name or c.pre_request.course_name}"
            )
        if c.course_request:
            prereqs.append(f"مصاحب: {c.course_request.course_code}")
        prereq_str = " | ".join(prereqs) if prereqs else "—"
        return {
            "no": counter,
            "term": term_label,
            "code": c.course_code,
            "name_en": c.english_name or c.course_name,
            "name_ar": c.arabic_name or c.course_name,
            "ch": _format_num(c.credit_hours),
            "l": c.lecture_hours,
            "t": c.tutorial_hours,
            "p": (c.lab_hours or 0) + (c.practical_hours or 0),
            "prereq": prereq_str,
            "elective_group": c.elective_group or 1,
            "is_elective": is_course_elective(c),
        }

    univ_req_list = []
    fac_req_list = []
    prog_comp_list = []
    prog_elec_list = []
    field_training_list = []
    project_courses_list = []

    buckets = {
        "university": univ_req_list,
        "faculty": fac_req_list,
        "elective": prog_elec_list,
        "training": field_training_list,
        "project": project_courses_list,
        "compulsory": prog_comp_list,
    }

    for off in offerings:
        kind = classify_course_requirement(off.course)
        target = buckets[kind]
        target.append(format_course_item(off, len(target) + 1))

    univ_req_total = _calc_totals(univ_req_list)
    fac_req_total = _calc_totals(fac_req_list)
    prog_comp_total = _calc_totals(prog_comp_list)
    field_training_total = _calc_totals(field_training_list)
    project_courses_total = _calc_totals(project_courses_list)

    training_and_projects_total = {
        "ch": field_training_total["ch"] + project_courses_total["ch"],
        "l": field_training_total["l"] + project_courses_total["l"],
        "t": field_training_total["t"] + project_courses_total["t"],
        "p": field_training_total["p"] + project_courses_total["p"],
    }

    # تجميع المقررات الاختيارية حسب رقم المجموعة (اختياري 1، اختياري 2، ...)
    elective_groups_dict = defaultdict(list)
    for c_item in prog_elec_list:
        grp_num = c_item.get("elective_group") or 1
        elective_groups_dict[grp_num].append(c_item)

    elective_groups = []
    for grp_num in sorted(elective_groups_dict.keys()):
        courses_in_grp = elective_groups_dict[grp_num]
        sample = courses_in_grp[0] if courses_in_grp else {}
        sample_cr = sample.get("ch", 3)
        sample_l = sample.get("l", 2)
        sample_t = sample.get("t", 0)
        sample_p = sample.get("p", 2)
        elective_groups.append({
            "group_number": grp_num,
            "slot_name_ar": f"مقرر اختياري ({grp_num})",
            "slot_name_en": f"Elective Course ({grp_num})",
            "title_ar": f"المجموعة الاختيارية ({grp_num}) - مقرر اختياري {grp_num}",
            "title_en": f"Elective Group ({grp_num}) - Elective {grp_num}",
            "instruction_ar": f"يختار الطالب مقرراً واحداً فقط من هذه المجموعة ({sample_cr} ساعات معتمدة)",
            "instruction_en": f"Student selects one course from this group ({sample_cr} Credit Hours)",
            "courses": courses_in_grp,
            "required_credits": sample_cr,
            "required_l": sample_l,
            "required_t": sample_t,
            "required_p": sample_p,
        })

    if elective_groups:
        req_ch = sum(float(g["required_credits"]) for g in elective_groups)
        prog_elec_total = {
            "ch": int(req_ch) if req_ch.is_integer() else req_ch,
            "l": sum(g["required_l"] for g in elective_groups),
            "t": sum(g["required_t"] for g in elective_groups),
            "p": sum(g["required_p"] for g in elective_groups),
        }
    else:
        prog_elec_total = _calc_totals(prog_elec_list)

    elec_req_count = len(elective_groups)

    raw_structure = [
        ("متطلبات الجامعة", "University Requirements", "إجباري", "Compulsory", len(univ_req_list), univ_req_total["ch"], True),
        ("متطلبات الجامعة", "University Requirements", "اختياري", "Elective", 0, 0, False),
        ("متطلبات الكلية", "Faculty Requirements", "إجباري", "Compulsory", len(fac_req_list), fac_req_total["ch"], True),
        ("متطلبات الكلية", "Faculty Requirements", "اختياري", "Elective", 0, 0, False),
        ("متطلبات التخصص الإجبارية", "Program Compulsory Requirements", "إجباري", "Compulsory", len(prog_comp_list), prog_comp_total["ch"], True),
        ("متطلبات التخصص الاختيارية", "Program Elective Requirements", "اختياري", "Elective", elec_req_count, prog_elec_total["ch"], True),
        ("التدريب الميداني", "Field Training", "إجباري", "Compulsory", len(field_training_list), field_training_total["ch"], True),
        ("مشاريع التخرج والبحث", "Graduation Research Projects", "إجباري", "Compulsory", len(project_courses_list), project_courses_total["ch"], True),
    ]

    program_structure_rows = []
    for req_ar, req_en, type_ar, type_en, count, credits, has_default in raw_structure:
        if not include_empty_req_rows and (not has_default or count == 0):
            continue
        program_structure_rows.append({
            "no": len(program_structure_rows) + 1,
            "req_name": req_ar,
            "req_type": type_ar,
            "req_ar": req_ar,
            "req_en": req_en,
            "type_ar": type_ar,
            "type_en": type_en,
            "count": count,
            "credits": credits,
        })

    all_totals_courses = sum(r["count"] for r in program_structure_rows)
    all_totals_ch_val = sum(float(r["credits"]) for r in program_structure_rows)
    all_totals_ch = int(all_totals_ch_val) if all_totals_ch_val.is_integer() else all_totals_ch_val
    total_prog_credits = float(all_totals_ch or (program.total_credit_hours if program else 0) or 0)

    for r in program_structure_rows:
        credits_val = float(r["credits"] or 0)
        if total_prog_credits > 0 and credits_val > 0:
            r["weight"] = f"{(credits_val / total_prog_credits * 100):.2f} %"
        else:
            r["weight"] = "0.00 %"

    # توزيع المقررات على المستويات والفصول (مع دمج كل مجموعة اختيارية في سطر واحد: مقرر اختياري (1)، مقرر اختياري (2)...)
    levels_data = defaultdict(lambda: defaultdict(list))
    seen_elective_groups = set()

    for off in offerings:
        c = off.course
        lvl_num = str(off.academic_level.level_number if off.academic_level else (c.level_number or 1))
        sem_num = str(off.academic_level.semester_number if off.academic_level else (c.semester_number or 1))

        if is_course_elective(c):
            grp_num = c.elective_group or 1
            if grp_num in seen_elective_groups:
                continue
            seen_elective_groups.add(grp_num)

            prefix = _course_code_prefix(c, program)
            elec_ch = _format_num(c.credit_hours or 3)
            p_hrs = (c.practical_hours or 0) + (c.lab_hours or 0)

            elec_item = types.SimpleNamespace(
                pk=off.pk,
                id=off.pk,
                academic_level=off.academic_level,
                domain=off.domain,
                course=types.SimpleNamespace(
                    pk=c.pk,
                    id=c.pk,
                    course_code=f"{prefix}{lvl_num}{sem_num}E{grp_num}",
                    english_name=f"Elective Course ({grp_num})",
                    arabic_name=f"مقرر اختياري ({grp_num})",
                    course_name=f"Elective Course ({grp_num})",
                    credit_hours=elec_ch,
                    lecture_hours=c.lecture_hours,
                    tutorial_hours=c.tutorial_hours,
                    practical_hours=p_hrs,
                    lab_hours=0,
                    p_hours=p_hrs,
                    pre_request=None,
                    course_request=None,
                ),
                prerequisite=f"يختار الطالب مقرراً واحداً من مجموعة (اختياري {grp_num})",
                p_hours=p_hrs,
                is_elective=True,
                is_elective_slot=True,
                elective_group=grp_num,
            )
            levels_data[lvl_num][sem_num].append(elec_item)
        else:
            if c.pre_request:
                off.prerequisite = (
                    f"{c.pre_request.course_code} - "
                    f"{c.pre_request.english_name or c.pre_request.course_name}"
                )
            else:
                off.prerequisite = "—"
            p_hrs = (c.practical_hours or 0) + (c.lab_hours or 0)
            off.p_hours = p_hrs
            off.is_elective_slot = False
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
            total_credits_val = sum(float(item.course.credit_hours or 0) for item in items)
            total_credits = (
                int(total_credits_val)
                if total_credits_val.is_integer()
                else total_credits_val
            )
            total_lectures = sum(item.course.lecture_hours or 0 for item in items)
            total_tutorials = sum(item.course.tutorial_hours or 0 for item in items)
            total_practicals = sum(
                getattr(item, "p_hours", None)
                if getattr(item, "p_hours", None) is not None
                else ((item.course.practical_hours or 0) + (item.course.lab_hours or 0))
                for item in items
            )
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

    return {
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
    }
