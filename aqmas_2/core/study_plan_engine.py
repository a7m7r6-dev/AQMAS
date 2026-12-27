"""
محرك الخطة الدراسية الموحّد (`core/study_plan_engine.py`):
المصدر الوحيد لبناء جدول هيكل البرنامج ذي الـ 10 صفوف، حساب الأوزان النسبية،
تجميع المجموعات الاختيارية، وتوزيع المقررات على المستويات والفصول (1–6 × 1–2)
لكلٍ من `academic_structure` و`program_specs` بدون تكرار.
"""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace
from typing import Any, Callable

from core.academic_domain import (
    CourseNatureChoices,
    CourseSourceChoices,
    CourseTypeChoices,
    ElectiveModeChoices,
)


def format_num(val) -> int | float:
    f_val = float(val or 0)
    return int(f_val) if f_val.is_integer() else round(f_val, 2)


def is_elective_course_like(c, off=None) -> bool:
    if not c:
        return False
    ctype = (
        getattr(off, "effective_course_type", None)
        or getattr(c, "course_type", "")
    )
    emode = getattr(c, "elective_mode", "")
    return bool(
        ctype == CourseTypeChoices.ELECTIVE
        or emode in (ElectiveModeChoices.PLAN_SLOT, ElectiveModeChoices.ELECTIVE_OPTION)
    )


def calc_category_totals(items: list[dict]) -> dict[str, int | float]:
    total_ch = sum(float(i["ch"]) for i in items)
    return {
        "ch": int(total_ch) if total_ch.is_integer() else round(total_ch, 2),
        "l": sum(i["l"] for i in items),
        "t": sum(i["t"] for i in items),
        "p": sum(i["p"] for i in items),
        "tr": sum(i.get("tr", 0) for i in items),
    }


def _default_name_ar(c) -> str:
    return (
        getattr(c, "arabic_name", None)
        or getattr(c, "final_course_name", None)
        or getattr(c, "english_name", None)
        or getattr(c, "course_code", "")
        or ""
    )


def _default_name_en(c) -> str:
    return (
        getattr(c, "english_name", None)
        or getattr(c, "final_course_name", None)
        or getattr(c, "arabic_name", None)
        or getattr(c, "course_code", "")
        or ""
    )


def format_prereq_text(c, name_en_fn: Callable[[Any], str] = _default_name_en) -> str:
    prereqs = []
    pre = getattr(c, "pre_request", None)
    if getattr(c, "pre_request_id", None) and pre is not None:
        prereqs.append(f"{pre.course_code} - {name_en_fn(pre)}")
    co = getattr(c, "course_request", None)
    if getattr(c, "course_request_id", None) and co is not None:
        prereqs.append(f"مصاحب: {co.course_code}")
    return " | ".join(prereqs) if prereqs else "—"


def format_course_entry(
    c,
    counter: int,
    term_label: str | None = None,
    group_num: int | None = None,
    *,
    off=None,
    name_ar_fn: Callable[[Any], str] = _default_name_ar,
    name_en_fn: Callable[[Any], str] = _default_name_en,
) -> dict[str, Any]:
    if not term_label:
        term_label = f"{getattr(c, 'level_number', 1) or 1}-{getattr(c, 'semester_number', 1) or 1}"
    prac_or_train = (getattr(c, "practical_hours", 0) or 0) + (getattr(c, "training_hours", 0) or 0)
    return {
        "no": counter,
        "course": c,
        "term": term_label,
        "code": getattr(c, "course_code", "") or "",
        "name_en": name_en_fn(c),
        "name_ar": name_ar_fn(c),
        "ch": format_num(getattr(c, "credit_hours", 0)),
        "l": getattr(c, "lecture_hours", 0) or 0,
        "t": getattr(c, "tutorial_hours", 0) or 0,
        "p": prac_or_train,
        "practical_hours": getattr(c, "practical_hours", 0) or 0,
        "tr": getattr(c, "training_hours", 0) or 0,
        "training_hours": getattr(c, "training_hours", 0) or 0,
        "prereq": format_prereq_text(c, name_en_fn=name_en_fn),
        "elective_group": group_num,
        "is_elective": is_elective_course_like(c, off),
    }


def _make_option_offering_proxy(opt_c, parent_slot=None, *, name_en_fn=_default_name_en):
    lvl_num = str(getattr(opt_c, "level_number", 1) or 1)
    sem_num = str(getattr(opt_c, "semester_number", 1) or 1)
    return SimpleNamespace(
        pk=opt_c.pk,
        id=opt_c.pk,
        course=opt_c,
        course_id=opt_c.pk,
        academic_level=SimpleNamespace(
            level_number=lvl_num,
            semester_number=sem_num,
            level_code=f"L{lvl_num}-S{sem_num}",
        ),
        semester_number=getattr(opt_c, "semester_number", 1) or 1,
        domain=getattr(opt_c, "domain_id", None) or getattr(opt_c, "domain", None),
        is_elective=True,
        is_elective_option=True,
        parent_slot=parent_slot,
        p_hours=(getattr(opt_c, "practical_hours", 0) or 0) + (getattr(opt_c, "training_hours", 0) or 0),
        prerequisite=format_prereq_text(opt_c, name_en_fn=name_en_fn),
        is_elective_slot=False,
        elective_group=None,
    )


def build_unified_study_plan_context(
    *,
    offerings: list[Any],
    options_by_parent_id: dict[int, list[Any]],
    study_plan: Any = None,
    fallback_target_credits: float | int | None = 0,
    include_empty_req_rows: bool = False,
    orphan_options: list[Any] | None = None,
    name_ar_fn: Callable[[Any], str] = _default_name_ar,
    name_en_fn: Callable[[Any], str] = _default_name_en,
) -> dict[str, Any]:
    """بناء كافة مصفوفات وجداول الخطة الدراسية بشكل موحّد دون أي استعلامات DB إضافية."""
    univ_req_list: list[dict] = []
    univ_elec_list: list[dict] = []
    fac_req_list: list[dict] = []
    fac_elec_list: list[dict] = []
    dept_req_list: list[dict] = []
    dept_elec_list: list[dict] = []
    prog_comp_list: list[dict] = []
    prog_elec_slots_list: list[dict] = []
    field_training_list: list[dict] = []
    project_courses_list: list[dict] = []

    elective_groups: list[dict] = []
    elective_option_courses: list[Any] = []
    prog_elec_list: list[dict] = []
    slot_group_map: dict[int, int] = {}

    for off in offerings:
        c = off.course
        lvl = getattr(off, "academic_level", None)
        term_label = (
            f"{lvl.level_number}-{lvl.semester_number}"
            if (lvl and getattr(lvl, "level_number", None) and getattr(lvl, "semester_number", None))
            else f"{getattr(c, 'level_number', 1) or 1}-{getattr(c, 'semester_number', 1) or 1}"
        )
        elec = is_elective_course_like(c, off)
        nature = getattr(c, "course_nature", CourseNatureChoices.COURSE)

        if nature == CourseNatureChoices.TRAINING:
            field_training_list.append(
                format_course_entry(
                    c, len(field_training_list) + 1, term_label, off=off, name_ar_fn=name_ar_fn, name_en_fn=name_en_fn
                )
            )
            continue

        if nature == CourseNatureChoices.PROJECT:
            project_courses_list.append(
                format_course_entry(
                    c, len(project_courses_list) + 1, term_label, off=off, name_ar_fn=name_ar_fn, name_en_fn=name_en_fn
                )
            )
            continue

        if getattr(c, "elective_mode", "") == ElectiveModeChoices.PLAN_SLOT:
            grp_num = len(elective_groups) + 1
            slot_group_map[c.pk] = grp_num
            opts = sorted(
                options_by_parent_id.get(c.pk, []),
                key=lambda x: (getattr(x, "order_in_domain", 1) or 1, getattr(x, "course_code", "") or "", x.pk),
            )
            opt_dicts = []
            seen_opt_set = set(x.pk for x in elective_option_courses)
            for idx_opt, opt in enumerate(opts, start=1):
                opt_term = f"{getattr(opt, 'level_number', None) or getattr(c, 'level_number', 1)}-{getattr(opt, 'semester_number', None) or getattr(c, 'semester_number', 1)}"
                d_opt = format_course_entry(
                    opt, idx_opt, opt_term, group_num=grp_num, name_ar_fn=name_ar_fn, name_en_fn=name_en_fn
                )
                opt_dicts.append(d_opt)
                prog_elec_list.append({**d_opt, "no": len(prog_elec_list) + 1})
                if opt.pk not in seen_opt_set:
                    seen_opt_set.add(opt.pk)
                    elective_option_courses.append(opt)

            slot_ch = format_num(getattr(c, "credit_hours", 0))
            slot_ar = name_ar_fn(c) or f"مقرر اختياري ({grp_num})"
            slot_en = name_en_fn(c) or f"Elective Course ({grp_num})"
            slot_p = (getattr(c, "practical_hours", 0) or 0) + (getattr(c, "training_hours", 0) or 0)
            elective_groups.append(
                {
                    "group_number": grp_num,
                    "slot_course": c,
                    "slot_code": getattr(c, "course_code", "") or "",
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
                    "required_l": getattr(c, "lecture_hours", 0) or 0,
                    "required_t": getattr(c, "tutorial_hours", 0) or 0,
                    "required_p": slot_p,
                    "required_tr": getattr(c, "training_hours", 0) or 0,
                }
            )

        csource = getattr(off, "effective_course_source", None) or getattr(
            c, "course_source", CourseSourceChoices.PROGRAM
        )
        if csource == CourseSourceChoices.UNIVERSITY:
            target = univ_elec_list if elec else univ_req_list
            target.append(
                format_course_entry(c, len(target) + 1, term_label, off=off, name_ar_fn=name_ar_fn, name_en_fn=name_en_fn)
            )
        elif csource == CourseSourceChoices.FACULTY:
            target = fac_elec_list if elec else fac_req_list
            target.append(
                format_course_entry(c, len(target) + 1, term_label, off=off, name_ar_fn=name_ar_fn, name_en_fn=name_en_fn)
            )
        elif csource == CourseSourceChoices.DEPARTMENT:
            target = dept_elec_list if elec else dept_req_list
            target.append(
                format_course_entry(c, len(target) + 1, term_label, off=off, name_ar_fn=name_ar_fn, name_en_fn=name_en_fn)
            )
        else:
            if elec:
                slot_dict = format_course_entry(
                    c,
                    len(prog_elec_slots_list) + 1,
                    term_label,
                    group_num=slot_group_map.get(c.pk),
                    off=off,
                    name_ar_fn=name_ar_fn,
                    name_en_fn=name_en_fn,
                )
                prog_elec_slots_list.append(slot_dict)
                if getattr(c, "elective_mode", "") != ElectiveModeChoices.PLAN_SLOT:
                    prog_elec_list.append({**slot_dict, "no": len(prog_elec_list) + 1})
            else:
                prog_comp_list.append(
                    format_course_entry(
                        c, len(prog_comp_list) + 1, term_label, off=off, name_ar_fn=name_ar_fn, name_en_fn=name_en_fn
                    )
                )

    univ_req_total = calc_category_totals(univ_req_list)
    univ_elec_total = calc_category_totals(univ_elec_list)
    fac_req_total = calc_category_totals(fac_req_list)
    fac_elec_total = calc_category_totals(fac_elec_list)
    dept_req_total = calc_category_totals(dept_req_list)
    dept_elec_total = calc_category_totals(dept_elec_list)
    prog_comp_total = calc_category_totals(prog_comp_list)
    prog_elec_total = calc_category_totals(prog_elec_slots_list)
    field_training_total = calc_category_totals(field_training_list)
    project_courses_total = calc_category_totals(project_courses_list)

    elective_groups_ch = sum(float(g["required_credits"] or 0) for g in elective_groups)
    elective_groups_total = {
        "ch": int(elective_groups_ch) if elective_groups_ch.is_integer() else round(elective_groups_ch, 2),
        "l": sum(g["required_l"] for g in elective_groups),
        "t": sum(g["required_t"] for g in elective_groups),
        "p": sum(g["required_p"] for g in elective_groups),
        "tr": sum(g["required_tr"] for g in elective_groups),
    }

    training_and_projects_total = {
        "ch": format_num(float(field_training_total["ch"]) + float(project_courses_total["ch"])),
        "l": field_training_total["l"] + project_courses_total["l"],
        "t": field_training_total["t"] + project_courses_total["t"],
        "p": field_training_total["p"] + project_courses_total["p"],
        "tr": field_training_total["tr"] + project_courses_total["tr"],
    }

    raw_structure = [
        ("متطلبات الجامعة", "University Requirements", "إجباري", "Compulsory", len(univ_req_list), univ_req_total["ch"], True),
        ("متطلبات الجامعة", "University Requirements", "اختياري", "Elective", len(univ_elec_list), univ_elec_total["ch"], len(univ_elec_list) > 0),
        ("متطلبات الكلية", "Faculty Requirements", "إجباري", "Compulsory", len(fac_req_list), fac_req_total["ch"], True),
        ("متطلبات الكلية", "Faculty Requirements", "اختياري", "Elective", len(fac_elec_list), fac_elec_total["ch"], len(fac_elec_list) > 0),
        ("متطلبات القسم", "Department Requirements", "إجباري", "Compulsory", len(dept_req_list), dept_req_total["ch"], len(dept_req_list) > 0),
        ("متطلبات القسم", "Department Requirements", "اختياري", "Elective", len(dept_elec_list), dept_elec_total["ch"], len(dept_elec_list) > 0),
        ("متطلبات التخصص الإجبارية", "Program Compulsory Requirements", "إجباري", "Compulsory", len(prog_comp_list), prog_comp_total["ch"], True),
        ("متطلبات التخصص الاختيارية", "Program Elective Requirements", "اختياري", "Elective", len(prog_elec_slots_list), prog_elec_total["ch"], True),
        ("التدريب الميداني", "Field Training", "إجباري", "Compulsory", len(field_training_list), field_training_total["ch"], True),
        ("مشاريع التخرج والبحث", "Graduation Research Projects", "إجباري", "Compulsory", len(project_courses_list), project_courses_total["ch"], True),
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
    all_totals_ch = int(all_totals_ch_val) if all_totals_ch_val.is_integer() else round(all_totals_ch_val, 2)
    total_prog_credits = float(all_totals_ch or fallback_target_credits or 0)

    for r in program_structure_rows:
        credits_val = float(r["credits"] or 0)
        if total_prog_credits > 0 and credits_val > 0:
            r["weight"] = f"{(credits_val / total_prog_credits * 100):.2f} %"
        else:
            r["weight"] = "0.00 %"

    levels_data: dict[str, dict[str, list[Any]]] = defaultdict(lambda: defaultdict(list))
    plan_courses: list[Any] = []
    expanded_offerings: list[Any] = []
    all_plan_and_option_courses: list[Any] = []
    seen_all_ids: set[int] = set()
    options_by_slot_id = {grp["slot_course"].pk: grp["option_courses"] for grp in elective_groups}

    for off in offerings:
        c = off.course
        plan_courses.append(c)
        if c.pk not in seen_all_ids:
            seen_all_ids.add(c.pk)
            all_plan_and_option_courses.append(c)
        expanded_offerings.append(off)

        for opt_c in options_by_slot_id.get(c.pk, []):
            if opt_c.pk not in seen_all_ids:
                seen_all_ids.add(opt_c.pk)
                all_plan_and_option_courses.append(opt_c)
                expanded_offerings.append(
                    _make_option_offering_proxy(opt_c, parent_slot=c, name_en_fn=name_en_fn)
                )

        lvl_obj = getattr(off, "academic_level", None)
        lvl_num = str(
            lvl_obj.level_number
            if (lvl_obj and getattr(lvl_obj, "level_number", None))
            else (getattr(c, "level_number", 1) or 1)
        )
        sem_num = str(
            lvl_obj.semester_number
            if (lvl_obj and getattr(lvl_obj, "semester_number", None))
            else (getattr(c, "semester_number", 1) or 1)
        )

        p_hrs = (getattr(c, "practical_hours", 0) or 0) + (getattr(c, "training_hours", 0) or 0)
        off.p_hours = p_hrs

        if getattr(c, "elective_mode", "") == ElectiveModeChoices.PLAN_SLOT:
            grp_num = slot_group_map.get(c.pk, 1)
            off.prerequisite = (
                format_prereq_text(c, name_en_fn=name_en_fn)
                if (getattr(c, "pre_request_id", None) or getattr(c, "course_request_id", None))
                else f"يختار الطالب مقرراً واحداً من ({name_ar_fn(c) or f'اختياري {grp_num}'})"
            )
            off.is_elective_slot = True
            off.elective_group = grp_num
        else:
            off.prerequisite = format_prereq_text(c, name_en_fn=name_en_fn)
            off.is_elective_slot = False
            off.elective_group = None

        levels_data[lvl_num][sem_num].append(off)

    for orph in (orphan_options or []):
        if orph.pk not in seen_all_ids:
            seen_all_ids.add(orph.pk)
            all_plan_and_option_courses.append(orph)
            expanded_offerings.append(
                _make_option_offering_proxy(orph, name_en_fn=name_en_fn)
            )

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
            total_credits_val = sum(float(getattr(item.course, "credit_hours", 0) or 0) for item in items)
            total_credits = (
                int(total_credits_val) if total_credits_val.is_integer() else round(total_credits_val, 2)
            )
            semesters.append(
                {
                    "semester_number": sem_idx,
                    "semester_name": sem_names_ar.get(str(sem_idx), f"الفصل {sem_idx}"),
                    "items": items,
                    "total_credits": total_credits,
                    "total_lectures": sum(getattr(item.course, "lecture_hours", 0) or 0 for item in items),
                    "total_tutorials": sum(getattr(item.course, "tutorial_hours", 0) or 0 for item in items),
                    "total_practicals": sum(getattr(item, "p_hours", 0) or 0 for item in items),
                    "total_trainings": sum(getattr(item.course, "training_hours", 0) or 0 for item in items),
                }
            )
        structured_levels.append(
            {
                "level_number": lvl_idx,
                "level_name": level_names_ar.get(str(lvl_idx), f"المستوى {lvl_idx}"),
                "semesters": semesters,
            }
        )

    return {
        "study_plan": study_plan,
        "offerings": offerings,
        "all_plan_and_option_offerings": expanded_offerings,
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
