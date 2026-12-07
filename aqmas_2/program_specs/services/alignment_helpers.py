"""
خدمات ومساعدات المواءمة وبناء السياق لوثيقة توصيف البرنامج داخل تطبيق program_specs فقط.
معزولة بنسبة 100% عن academic_structure — لا تقرأ ولا تسحب ولا ترحّل أي بيانات منها.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
import json
from types import SimpleNamespace

from core.models import AcademicStaff
from program_specs.models import (
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceProgram,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecPILOsType,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)


COVERAGE_DISPLAY_MAP = {
    MappingPILOsWithCourse.Level.INTRODUCTORY: "I",
    MappingPILOsWithCourse.Level.INTERMEDIATE: "P",
    MappingPILOsWithCourse.Level.ADVANCED: "M/A",
}

COVERAGE_INPUT_MAP = {
    "I": MappingPILOsWithCourse.Level.INTRODUCTORY,
    "INTRODUCTORY": MappingPILOsWithCourse.Level.INTRODUCTORY,
    "P": MappingPILOsWithCourse.Level.INTERMEDIATE,
    "M": MappingPILOsWithCourse.Level.INTERMEDIATE,
    "INTERMEDIATE": MappingPILOsWithCourse.Level.INTERMEDIATE,
    "M/A": MappingPILOsWithCourse.Level.ADVANCED,
    "MA": MappingPILOsWithCourse.Level.ADVANCED,
    "A": MappingPILOsWithCourse.Level.ADVANCED,
    "ADVANCED": MappingPILOsWithCourse.Level.ADVANCED,
}

PILO_DOMAIN_LABELS = dict(SpecPILOsType.choices)


def normalize_coverage_code(raw_level):
    """Map stored or submitted level values strictly to 'I', 'P', 'M/A', or ''."""
    if not raw_level:
        return ""
    key = str(raw_level).strip()
    if key in COVERAGE_DISPLAY_MAP:
        return COVERAGE_DISPLAY_MAP[key]
    upper = key.upper()
    if upper in ("I", "P", "M/A"):
        return upper
    if upper == "M":
        return "P"
    if upper in ("A", "MA"):
        return "M/A"
    mapped = COVERAGE_INPUT_MAP.get(upper)
    return COVERAGE_DISPLAY_MAP.get(mapped, "")


def is_spec_course_elective(cl) -> bool:
    if not cl:
        return False
    return bool(
        getattr(cl, "course_type", "") == CoursesLinking.CourseType.ELECTIVE
        or getattr(cl, "elective_mode", "")
        in (CoursesLinking.ElectiveMode.PLAN_SLOT, CoursesLinking.ElectiveMode.ELECTIVE_OPTION)
    )


def _format_num(val):
    f_val = float(val or 0)
    return int(f_val) if f_val.is_integer() else round(f_val, 2)


def _calc_totals(items):
    total_ch = sum(float(i["ch"]) for i in items)
    return {
        "ch": int(total_ch) if total_ch.is_integer() else round(total_ch, 2),
        "l": sum(i["l"] for i in items),
        "t": sum(i["t"] for i in items),
        "p": sum(i["p"] for i in items),
        "tr": sum(i.get("tr", 0) for i in items),
    }


def _format_prereq(cl) -> str:
    prereqs = []
    if getattr(cl, "pre_request_id", None) and cl.pre_request:
        prereqs.append(
            f"{cl.pre_request.course_code} - "
            f"{cl.pre_request.english_name or cl.pre_request.final_course_name}"
        )
    if getattr(cl, "course_request_id", None) and cl.course_request:
        prereqs.append(f"مصاحب: {cl.course_request.course_code}")
    return " | ".join(prereqs) if prereqs else "—"


def _format_course_dict(cl, counter: int, term_label: str | None = None, group_num: int | None = None):
    if not term_label:
        term_label = f"{cl.level_number or 1}-{cl.semester_number or 1}"
    prac_or_train = (cl.practical_hours or 0) + (cl.training_hours or 0)
    return {
        "no": counter,
        "course": cl,
        "term": term_label,
        "code": cl.course_code or "",
        "name_en": cl.english_name or cl.final_course_name or cl.course_code or "",
        "name_ar": cl.final_course_name or cl.english_name or cl.course_code or "",
        "ch": _format_num(cl.credit_hours),
        "l": cl.lecture_hours or 0,
        "t": cl.tutorial_hours or 0,
        "p": prac_or_train,
        "practical_hours": cl.practical_hours or 0,
        "tr": cl.training_hours or 0,
        "training_hours": cl.training_hours or 0,
        "prereq": _format_prereq(cl),
        "elective_group": group_num,
        "is_elective": is_spec_course_elective(cl),
    }


def _make_offering_proxy(cl, *, is_elective_option=False, parent_slot=None):
    lvl_num = str(cl.level_number or 1)
    sem_num = str(cl.semester_number or 1)
    return SimpleNamespace(
        pk=cl.pk,
        id=cl.pk,
        course=cl,
        course_id=cl.pk,
        academic_level=SimpleNamespace(
            level_number=lvl_num,
            semester_number=sem_num,
            level_code=f"L{lvl_num}-S{sem_num}",
        ),
        semester_number=cl.semester_number or 1,
        domain=cl.domain_id,
        is_elective=is_spec_course_elective(cl),
        is_elective_option=is_elective_option,
        parent_slot=parent_slot,
        p_hours=(cl.practical_hours or 0) + (cl.training_hours or 0),
        prerequisite=_format_prereq(cl),
        is_elective_slot=(cl.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT),
        elective_group=None,
    )


def build_spec_study_plan_context(spec: ProgramSpecification, include_empty_req_rows: bool = False) -> dict:
    """
    بناء السياق الكامل للخطة الدراسية وهيكل البرنامج والمقررات الاختيارية
    اعتماداً كلياً 100% على CoursesLinking داخل program_specs فقط.
    """
    all_cls = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id", "pre_request", "course_request", "parent_elective_course")
        .prefetch_related("course_id__reference_program_id")
        .order_by("level_number", "semester_number", "order", "course_code", "pk")
    )

    plan_cls = [c for c in all_cls if c.elective_mode != CoursesLinking.ElectiveMode.ELECTIVE_OPTION]
    options_by_parent_id: dict[int, list[CoursesLinking]] = defaultdict(list)
    orphan_options: list[CoursesLinking] = []
    for c in all_cls:
        if c.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
            if c.parent_elective_course_id:
                options_by_parent_id[c.parent_elective_course_id].append(c)
            else:
                orphan_options.append(c)

    offerings = [_make_offering_proxy(c) for c in plan_cls]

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
    slot_group_map: dict[int, int] = {}

    for off in offerings:
        c = off.course
        term_label = f"{c.level_number or 1}-{c.semester_number or 1}"
        elec = is_spec_course_elective(c)

        if c.course_nature == CoursesLinking.CourseNature.TRAINING:
            field_training_list.append(_format_course_dict(c, len(field_training_list) + 1, term_label))
            continue

        if c.course_nature == CoursesLinking.CourseNature.PROJECT:
            project_courses_list.append(_format_course_dict(c, len(project_courses_list) + 1, term_label))
            continue

        if c.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT:
            grp_num = len(elective_groups) + 1
            slot_group_map[c.pk] = grp_num
            opts = sorted(
                options_by_parent_id.get(c.pk, []),
                key=lambda x: (x.order_in_domain or 1, x.course_code or "", x.pk),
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
            slot_ar = c.final_course_name or f"مقرر اختياري ({grp_num})"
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

        if c.course_source == CoursesLinking.CourseSource.UNIVERSITY:
            target = univ_elec_list if elec else univ_req_list
            target.append(_format_course_dict(c, len(target) + 1, term_label))
        elif c.course_source == CoursesLinking.CourseSource.FACULTY:
            target = fac_elec_list if elec else fac_req_list
            target.append(_format_course_dict(c, len(target) + 1, term_label))
        elif c.course_source == CoursesLinking.CourseSource.DEPARTMENT:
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
                if c.elective_mode != CoursesLinking.ElectiveMode.PLAN_SLOT:
                    prog_elec_list.append({**slot_dict, "no": len(prog_elec_list) + 1})
            else:
                prog_comp_list.append(_format_course_dict(c, len(prog_comp_list) + 1, term_label))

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

    training_and_projects_total = {
        "ch": _format_num(float(field_training_total["ch"]) + float(project_courses_total["ch"])),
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
    total_prog_credits = float(all_totals_ch or spec.target_credit_hours or 0)

    for r in program_structure_rows:
        credits_val = float(r["credits"] or 0)
        if total_prog_credits > 0 and credits_val > 0:
            r["weight"] = f"{(credits_val / total_prog_credits * 100):.2f} %"
        else:
            r["weight"] = "0.00 %"

    # توزيع المقررات على المستويات والفصول وبناء القائمة الموسّعة لخريطة المنهج وملحق 13 و 17
    levels_data = defaultdict(lambda: defaultdict(list))
    expanded_offerings = []
    all_plan_and_option_courses = []
    seen_all_ids: set[int] = set()
    options_by_slot_id = {grp["slot_course"].pk: grp["option_courses"] for grp in elective_groups}

    for off in offerings:
        c = off.course
        if c.pk not in seen_all_ids:
            seen_all_ids.add(c.pk)
            all_plan_and_option_courses.append(c)
        expanded_offerings.append(off)

        for opt_c in options_by_slot_id.get(c.pk, []):
            if opt_c.pk not in seen_all_ids:
                seen_all_ids.add(opt_c.pk)
                all_plan_and_option_courses.append(opt_c)
                expanded_offerings.append(
                    _make_offering_proxy(opt_c, is_elective_option=True, parent_slot=c)
                )

        if c.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT:
            grp_num = slot_group_map.get(c.pk, 1)
            off.prerequisite = (
                _format_prereq(c)
                if (c.pre_request_id or c.course_request_id)
                else f"يختار الطالب مقرراً واحداً من ({c.final_course_name or f'اختياري {grp_num}'})"
            )
            off.is_elective_slot = True
            off.elective_group = grp_num

        levels_data[str(c.level_number or 1)][str(c.semester_number or 1)].append(off)

    for orph in orphan_options:
        if orph.pk not in seen_all_ids:
            seen_all_ids.add(orph.pk)
            all_plan_and_option_courses.append(orph)
            expanded_offerings.append(_make_offering_proxy(orph, is_elective_option=True))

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
    for lvl_idx in sorted(levels_data.keys()):
        semesters = []
        for sem_idx in sorted(levels_data[lvl_idx].keys()):
            items = levels_data[lvl_idx][sem_idx]
            total_credits_val = sum(float(item.course.credit_hours or 0) for item in items)
            total_credits = (
                int(total_credits_val) if total_credits_val.is_integer() else round(total_credits_val, 2)
            )
            semesters.append(
                {
                    "semester_number": sem_idx,
                    "semester_name": sem_names_ar.get(str(sem_idx), f"الفصل {sem_idx}"),
                    "items": items,
                    "total_credits": total_credits,
                    "total_lectures": sum(item.course.lecture_hours or 0 for item in items),
                    "total_tutorials": sum(item.course.tutorial_hours or 0 for item in items),
                    "total_practicals": sum(item.p_hours for item in items),
                    "total_trainings": sum(item.course.training_hours or 0 for item in items),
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
        "study_plan": SimpleNamespace(
            study_name=f"الخطة الدراسية — الإصدار v{spec.version_number}",
            start_year=spec.academic_year or "",
            total_credit_hours=spec.compute_total_credit_hours(),
            is_active=spec.is_active,
        ),
        "offerings": offerings,
        "all_plan_and_option_offerings": expanded_offerings,
        "plan_courses": plan_cls,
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
        "field_training_list": field_training_list,
        "field_training_total": field_training_total,
        "project_courses_list": project_courses_list,
        "project_courses_total": project_courses_total,
    }


def _format_ref_label(ref):
    title = ref.university_name or ref.program_accrediting_body or f"مرجع #{ref.pk}"
    type_label = (
        ref.get_reference_type_display()
        if hasattr(ref, "get_reference_type_display")
        else ref.reference_type
    )
    return f"{title} ({type_label})"


def get_consumed_reference_maps(spec: ProgramSpecification) -> dict:
    """
    حصر العناصر المرجعية التي سبق استخدامها في صياغة الأهداف أو المخرجات أو المقررات لهذا الإصدار،
    ليتم إخفاؤها تلقائياً من قائمة الخيارات عند إنشاء العنصر التالي (مع إمكانية إظهارها اختيارياً).
    """
    used_obj_map: dict[int, list[str]] = defaultdict(list)
    for olm in ObjectivesLinkingMapping.objects.filter(
        program_specification_id=spec
    ).prefetch_related("reference_Objective_id"):
        lbl = olm.objective_code or f"PO#{olm.pk}"
        for ro in olm.reference_Objective_id.all():
            used_obj_map[ro.pk].append(lbl)

    used_lo_map: dict[int, list[str]] = defaultdict(list)
    for lol in LearningOutcomesLinkingMapping.objects.filter(
        program_specification_id=spec
    ).prefetch_related("course_id"):
        lbl = lol.plo_code or f"PILO#{lol.pk}"
        for lo in lol.course_id.all():
            used_lo_map[lo.pk].append(lbl)

    used_course_map: dict[int, list[str]] = defaultdict(list)
    for cl in CoursesLinking.objects.filter(
        program_specification_id=spec
    ).prefetch_related("course_id"):
        lbl = cl.course_code or cl.final_course_name or f"C#{cl.pk}"
        for rc in cl.course_id.all():
            used_course_map[rc.pk].append(lbl)

    return {
        "used_ref_obj_map": dict(used_obj_map),
        "used_ref_lo_map": dict(used_lo_map),
        "used_ref_course_map": dict(used_course_map),
    }


def get_grouped_reference_options(spec: ProgramSpecification) -> dict:
    """Build single-spec ReferenceProgram groups with consumed-item annotations."""
    consumed = get_consumed_reference_maps(spec)
    used_obj_map = consumed["used_ref_obj_map"]
    used_lo_map = consumed["used_ref_lo_map"]
    used_course_map = consumed["used_ref_course_map"]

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

    total_ref_objs = 0
    used_ref_objs_count = 0
    total_ref_los = 0
    used_ref_los_count = 0
    total_ref_courses = 0
    used_ref_courses_count = 0

    for ref in refs:
        label = _format_ref_label(ref)
        ref.display_label = label

        objs = list(ref.reference_objective.all().order_by("objective_order", "pk"))
        los = list(ref.learning_outcomes.all().order_by("pilos_type", "outcome_code", "pk"))
        rcourses = list(ref.course_reference_program.all().order_by("course_name", "pk"))

        for o in objs:
            o.used_in = used_obj_map.get(o.pk, [])
            o.is_consumed = bool(o.used_in)
            total_ref_objs += 1
            if o.is_consumed:
                used_ref_objs_count += 1

        for lo in los:
            lo.used_in = used_lo_map.get(lo.pk, [])
            lo.is_consumed = bool(lo.used_in)
            total_ref_los += 1
            if lo.is_consumed:
                used_ref_los_count += 1

        for rc in rcourses:
            rc.used_in = used_course_map.get(rc.pk, [])
            rc.is_consumed = bool(rc.used_in)
            total_ref_courses += 1
            if rc.is_consumed:
                used_ref_courses_count += 1

        if objs:
            avail_cnt = sum(1 for o in objs if not o.is_consumed)
            ref_objectives_grouped.append(
                {
                    "ref": ref,
                    "label": label,
                    "items": objs,
                    "available_count": avail_cnt,
                    "used_count": len(objs) - avail_cnt,
                }
            )
        if los:
            avail_cnt = sum(1 for lo in los if not lo.is_consumed)
            ref_outcomes_grouped.append(
                {
                    "ref": ref,
                    "label": label,
                    "items": los,
                    "available_count": avail_cnt,
                    "used_count": len(los) - avail_cnt,
                }
            )
        if rcourses:
            avail_cnt = sum(1 for rc in rcourses if not rc.is_consumed)
            ref_courses_grouped.append(
                {
                    "ref": ref,
                    "label": label,
                    "items": rcourses,
                    "available_count": avail_cnt,
                    "used_count": len(rcourses) - avail_cnt,
                }
            )

        cascade_payload[str(ref.pk)] = {
            "id": ref.pk,
            "label": label,
            "reference_type": ref.reference_type,
            "objectives": [
                {"id": o.pk, "order": o.objective_order, "text": o.objective_text, "consumed": o.is_consumed}
                for o in objs
            ],
            "outcomes": [
                {
                    "id": lo.pk,
                    "code": lo.outcome_code or "",
                    "pilos_type": lo.pilos_type,
                    "text": lo.outcome_text,
                    "consumed": lo.is_consumed,
                }
                for lo in los
            ],
            "courses": [
                {
                    "id": rc.pk,
                    "name": rc.course_name,
                    "type": rc.courses_types,
                    "hours": rc.theory_hours + rc.practical_hours + rc.training_hours,
                    "consumed": rc.is_consumed,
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
        "ref_pool_stats": {
            "obj_total": total_ref_objs,
            "obj_used": used_ref_objs_count,
            "obj_available": total_ref_objs - used_ref_objs_count,
            "lo_total": total_ref_los,
            "lo_used": used_ref_los_count,
            "lo_available": total_ref_los - used_ref_los_count,
            "course_total": total_ref_courses,
            "course_used": used_ref_courses_count,
            "course_available": total_ref_courses - used_ref_courses_count,
        },
        **consumed,
    }


def build_pilo_po_matrix(spec: ProgramSpecification, pilos=None, prog_objs=None):
    """Build PILO x PO matrix strictly from program_specs models."""
    if pilos is None:
        pilos = list(
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).order_by(
                "pilos_type", "plo_code", "pk"
            )
        )
    if prog_objs is None:
        prog_objs = list(
            ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
            .prefetch_related("learning_outcomes_linking_id")
            .order_by("order", "objective_code", "pk")
        )

    olm_lol_map = {
        po.pk: {l.pk for l in po.learning_outcomes_linking_id.all()} for po in prog_objs
    }

    rows = []
    for p in pilos:
        linked_po_ids = {po.pk for po in prog_objs if p.pk in olm_lol_map.get(po.pk, set())}
        cells = [
            {
                "po": po,
                "po_id": po.pk,
                "olm": po,
                "olm_id": po.pk,
                "mapped": po.pk in linked_po_ids,
                "checked": po.pk in linked_po_ids,
            }
            for po in prog_objs
        ]
        rows.append(
            {
                "pilo": p,
                "lol": p,
                "linked_po_ids": linked_po_ids,
                "linked_pos": [po for po in prog_objs if po.pk in linked_po_ids],
                "cells": cells,
            }
        )
    return rows


def build_ga_pilo_matrix(spec: ProgramSpecification, grad_specs=None, pilos=None):
    """Build GA x PILO matrix strictly from GraduateSpecification & LearningOutcomesLinkingMapping."""
    if grad_specs is None:
        grad_specs = list(
            GraduateSpecification.objects.filter(program_specification_id=spec)
            .prefetch_related("learning_outcomes_linking_id")
            .order_by("order", "attribute_code", "pk")
        )
    if pilos is None:
        pilos = list(
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).order_by(
                "pilos_type", "plo_code", "pk"
            )
        )

    rows = []
    for idx, gs in enumerate(grad_specs, start=1):
        code_lbl = gs.attribute_code or f"GA{idx}"
        linked_ids = {l.pk for l in gs.learning_outcomes_linking_id.all()}
        ga_proxy = SimpleNamespace(
            pk=gs.pk,
            id=gs.pk,
            attribute_code=code_lbl,
            attribute_name=gs.title,
            description=gs.description or "",
        )
        cells = [
            {
                "pilo": p,
                "lol": p,
                "pilo_id": p.pk,
                "lol_id": p.pk,
                "pilo_code": p.plo_code,
                "mapped": p.pk in linked_ids,
                "checked": p.pk in linked_ids,
            }
            for p in pilos
        ]
        rows.append(
            {
                "ga": ga_proxy,
                "gs": gs,
                "code": code_lbl,
                "linked_pilo_ids": linked_ids,
                "linked_pilos": [p for p in pilos if p.pk in linked_ids],
                "cells": cells,
            }
        )
    return rows


def build_pilo_strategy_matrix(spec: ProgramSpecification, pilos=None):
    """Build PILO x (SpecTeachingStrategy, SpecAssessmentStrategy) strictly inside program_specs."""
    if pilos is None:
        pilos = list(
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).order_by(
                "pilos_type", "plo_code", "pk"
            )
        )
    teaching_strategies = list(
        SpecTeachingStrategy.objects.filter(program_specification=spec).order_by("order", "pk")
    )
    assessment_strategies = list(
        SpecAssessmentStrategy.objects.filter(program_specification=spec).order_by("order", "pk")
    )
    alignments = {
        a.pilo_linking_id: a
        for a in PILOStrategyAlignment.objects.filter(
            program_specification=spec, pilo_linking__isnull=False
        ).prefetch_related("spec_teaching_strategies", "spec_assessment_strategies")
    }

    rows = []
    by_domain = defaultdict(lambda: {"pilos": [], "teaching": {}, "assessment": {}})
    for p in pilos:
        al = alignments.get(p.pk)
        t_list = list(al.spec_teaching_strategies.all()) if al else []
        a_list = list(al.spec_assessment_strategies.all()) if al else []
        t_ids = {t.pk for t in t_list}
        a_ids = {a.pk for a in a_list}

        rows.append(
            {
                "pilo": p,
                "lol": p,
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

        dom_bucket = by_domain[p.domain_code]
        dom_bucket["pilos"].append(p)
        for ts in t_list:
            dom_bucket["teaching"][ts.pk] = ts
        for as_ in a_list:
            dom_bucket["assessment"][as_.pk] = as_

    domain_groups = []
    for dtype, dlabel in SpecPILOsType.choices:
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


def build_curriculum_map_matrix(spec: ProgramSpecification, offerings, pilos):
    """Build normalized I / P / M/A Curriculum Map strictly from CoursesLinking & LearningOutcomesLinkingMapping."""
    cl_ids = [off.course_id for off in offerings if off.course_id]
    lol_ids = [p.pk for p in pilos]
    mappings = list(
        MappingPILOsWithCourse.objects.filter(
            courses_linking_id_id__in=cl_ids,
            learning_outcomes_linking_id_id__in=lol_ids,
        )
    )

    cell_lookup: dict[tuple[int, int], str] = {}
    pilo_counts = {
        p.pk: {
            "pilo": p,
            "lol": p,
            "I": 0,
            "P": 0,
            "MA": 0,
            "M/A": 0,
            "M": 0,
            "A": 0,
            "total": 0,
            "has_advanced": False,
        }
        for p in pilos
    }
    for mp in mappings:
        code = normalize_coverage_code(mp.level)
        if not code:
            continue
        cell_lookup[(mp.courses_linking_id_id, mp.learning_outcomes_linking_id_id)] = code
        bucket = pilo_counts.get(mp.learning_outcomes_linking_id_id)
        if bucket:
            bucket["total"] += 1
            if code == "I":
                bucket["I"] += 1
            elif code == "P":
                bucket["P"] += 1
                bucket["M"] += 1
            elif code == "M/A":
                bucket["MA"] += 1
                bucket["M/A"] += 1
                bucket["A"] += 1
                bucket["has_advanced"] = True

    rows = []
    for off in offerings:
        cells = []
        mapping_dict = {}
        for p in pilos:
            code = cell_lookup.get((off.course_id, p.pk), "")
            mapping_dict[p.pk] = code
            cells.append(
                {
                    "pilo": p,
                    "lol": p,
                    "pilo_id": p.pk,
                    "lol_id": p.pk,
                    "domain_code": p.domain_code,
                    "code": code,
                }
            )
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


def _classify_course_category_label(cl) -> str:
    nature = (getattr(cl, "course_nature", "course") or "course").strip()
    if nature == "training":
        return "التدريب الميداني"
    if nature == "project":
        return "مشاريع التخرج والبحث"

    source = (getattr(cl, "course_source", "program") or "program").strip()
    if source == "university":
        return "متطلبات الجامعة"
    if source == "faculty":
        return "متطلبات الكلية"
    if source == "department":
        return "متطلبات القسم"

    return "متطلبات التخصص (اختياري)" if is_spec_course_elective(cl) else "متطلبات التخصص (إجباري)"


def build_credit_distribution_matrix(study_plan_ctx):
    """Build dynamic semester Credit Hours distribution by Course category (supports Levels 1..6)."""
    level_ar_names = {
        1: "المستوى الأول",
        2: "المستوى الثاني",
        3: "المستوى الثالث",
        4: "المستوى الرابع",
        5: "المستوى الخامس",
        6: "المستوى السادس",
    }

    if not study_plan_ctx:
        default_levels = [
            {"level_number": lvl_i, "label": level_ar_names[lvl_i]} for lvl_i in range(1, 5)
        ]
        default_sem_headers = [f"م{lvl_i}-ف{sem_i}" for lvl_i in range(1, 5) for sem_i in (1, 2)]
        return {
            "rows": [],
            "sem_totals": [0] * 8,
            "grand_total": 0,
            "max_level": 4,
            "num_slots": 8,
            "level_headers": default_levels,
            "semester_headers": default_sem_headers,
        }

    max_level = 4
    for lvl in study_plan_ctx.get("structured_levels", []):
        try:
            lnum = int(lvl["level_number"])
            if lnum > max_level:
                max_level = lnum
        except (TypeError, ValueError):
            pass
    max_level = min(6, max(4, max_level))
    num_slots = max(8, max_level * 2)

    sem_slots = []
    for lvl in study_plan_ctx.get("structured_levels", []):
        try:
            lnum = int(lvl["level_number"])
        except (TypeError, ValueError):
            continue
        for s in lvl.get("semesters", []):
            try:
                snum = int(s["semester_number"])
            except (TypeError, ValueError):
                continue
            slot_idx = (lnum - 1) * 2 + (snum - 1)
            if 0 <= slot_idx < num_slots:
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
    matrix = {cat: [Decimal("0")] * num_slots for cat in categories_order}

    for slot_idx, sem_data in sem_slots:
        for item in sem_data.get("items", []):
            c = getattr(item, "course", None)
            if c is None or getattr(c, "elective_mode", "") == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
                continue
            cat = _classify_course_category_label(c)
            if cat not in matrix:
                matrix[cat] = [Decimal("0")] * num_slots
                categories_order.append(cat)
            ch = Decimal(str(getattr(c, "credit_hours", 0) or 0))
            matrix[cat][slot_idx] += ch

    grand_total = sum((sum(vals) for vals in matrix.values()), Decimal("0"))
    rows = []
    sem_totals = [Decimal("0")] * num_slots
    for cat in categories_order:
        vals = matrix[cat]
        row_total = sum(vals, Decimal("0"))
        if row_total == 0:
            continue
        for i in range(num_slots):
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

    level_headers = [
        {"level_number": lvl_i, "label": level_ar_names.get(lvl_i, f"المستوى {lvl_i}")}
        for lvl_i in range(1, max_level + 1)
    ]
    semester_headers = [
        f"م{lvl_i}-ف{sem_i}"
        for lvl_i in range(1, max_level + 1)
        for sem_i in (1, 2)
    ]

    return {
        "rows": rows,
        "sem_totals": [int(v) if v == int(v) else float(v) for v in sem_totals],
        "grand_total": int(grand_total) if grand_total == int(grand_total) else float(grand_total),
        "max_level": max_level,
        "num_slots": num_slots,
        "level_headers": level_headers,
        "semester_headers": semester_headers,
    }


def get_scoped_preparation_team_qs(spec: ProgramSpecification):
    """حصر أعضاء لجنة التوصيف المتاحين ضمن نطاق كلية/قسم البرنامج (+ المختارين مسبقاً)."""
    from django.db.models import Q

    from academic_structure.models import AcademicUnit
    from program_specs.services.workflow_permissions import get_unit_subtree_ids

    program = spec.academic_program_id
    unit = getattr(program, "academic_unit_id", None) if program else None
    faculty = (
        unit.parent_unit_id
        if (
            unit
            and unit.parent_unit_id_id
            and unit.parent_unit_id.unit_type_2 == AcademicUnit.UnitType2.FACULTY
        )
        else None
    )
    scope_root = faculty or unit
    selected_ids = list(spec.preparation_team.values_list("pk", flat=True))

    if scope_root is None:
        if selected_ids:
            return (
                AcademicStaff.objects.filter(pk__in=selected_ids)
                .select_related("academic_unit")
                .order_by("full_name")
            )
        return AcademicStaff.objects.none()

    allowed_unit_ids = get_unit_subtree_ids(scope_root)
    q = Q(
        academic_unit_id__in=allowed_unit_ids,
        registration_status=AcademicStaff.RegistrationStatus.APPROVED,
    )
    if selected_ids:
        q |= Q(pk__in=selected_ids)
    return (
        AcademicStaff.objects.filter(q)
        .select_related("academic_unit")
        .distinct()
        .order_by("full_name")
    )


def enrich_program_spec_context(context: dict, spec: ProgramSpecification) -> dict:
    """
    بناء السياق الموحّد لإصدار وثيقة التوصيف (100% من جداول program_specs فقط؛
    لا يستورد أي أهداف أو مخرجات أو مقررات أو مجالات أو استراتيجيات أو سياسات من academic_structure).
    """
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

    study_plan_ctx = build_spec_study_plan_context(spec)
    offerings = study_plan_ctx["offerings"]
    expanded_offerings = study_plan_ctx["all_plan_and_option_offerings"]
    program_courses = study_plan_ctx["all_plan_and_option_courses"]

    context.update(study_plan_ctx)
    context["active_plan"] = study_plan_ctx["study_plan"]
    context["program_courses"] = program_courses
    context["annex17_courses"] = program_courses

    obj_alignments = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .prefetch_related(
            "reference_Objective_id__reference_program_id",
            "learning_outcomes_linking_id",
        )
        .order_by("order", "objective_code", "pk")
    )
    pilo_alignments = list(
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        .prefetch_related("course_id__reference_program_id")
        .order_by("pilos_type", "plo_code", "pk")
    )
    course_alignments = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id", "pre_request", "course_request", "parent_elective_course")
        .prefetch_related("course_id__reference_program_id")
        .order_by("level_number", "semester_number", "order", "course_code", "pk")
    )
    grad_specs = list(
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "attribute_code", "pk")
    )
    spec_domains = list(
        SpecDomain.objects.filter(program_specification=spec).order_by("order", "theme_code", "pk")
    )

    # حساب عدد المقررات المسكنة في كل مجال علمي (لعرض X/9 في الواجهة)
    dom_course_counts: dict[int, int] = defaultdict(int)
    for cl in course_alignments:
        if cl.domain_id_id and cl.elective_mode != CoursesLinking.ElectiveMode.PLAN_SLOT:
            dom_course_counts[cl.domain_id_id] += 1
    for dom in spec_domains:
        dom.courses_count = dom_course_counts.get(dom.pk, 0)
        dom.is_full = dom.courses_count >= 9

    context["obj_alignments"] = obj_alignments
    context["pilo_alignments"] = pilo_alignments
    context["course_alignments"] = course_alignments
    context["grad_specifications"] = grad_specs

    # أسماء توافقية للقوالب والوثائق — كلها تقرأ من program_specs فقط!
    context["prog_objectives"] = obj_alignments
    context["pilos"] = pilo_alignments
    context["grad_attributes"] = [
        SimpleNamespace(
            pk=gs.pk,
            id=gs.pk,
            attribute_code=gs.attribute_code or f"GA{idx}",
            attribute_name=gs.title,
            description=gs.description or "",
        )
        for idx, gs in enumerate(grad_specs, start=1)
    ]
    context["program_domains"] = spec_domains
    context["spec_domains"] = spec_domains
    context["ref_domains"] = spec_domains

    context["program_grading_scales"] = list(
        SpecGradingScale.objects.filter(program_specification=spec).order_by(
            "-min_score", "order", "pk"
        )
    )
    context["program_policies"] = list(
        SpecProgramPolicy.objects.filter(program_specification=spec).order_by("order", "pk")
    )
    context["facilities_required"] = list(
        SpecFacilityRequired.objects.filter(program_specification=spec).order_by("order", "pk")
    )
    context["program_assessments"] = list(
        SpecProgramAssessment.objects.filter(program_specification=spec).order_by("order", "pk")
    )
    context["effective_passing_grade"] = spec.get_effective_passing_grade()

    context.update(get_grouped_reference_options(spec))

    context["pilo_po_matrix"] = build_pilo_po_matrix(spec, pilo_alignments, obj_alignments)
    context["ga_pilo_matrix"] = build_ga_pilo_matrix(spec, grad_specs, pilo_alignments)
    context.update(build_pilo_strategy_matrix(spec, pilo_alignments))
    context.update(build_curriculum_map_matrix(spec, expanded_offerings, pilo_alignments))
    context["credit_distribution"] = build_credit_distribution_matrix(study_plan_ctx)

    project_items = list(
        ProjectAssessmentItem.objects.filter(program_specification=spec).order_by(
            "display_order", "pk"
        )
    )
    context["project_assessment_items"] = project_items
    context["project_total_marks"] = sum(i.marks_distribution for i in project_items)

    context["facility_type_choices"] = SpecFacilityRequired.FacilityType.choices
    context["assessment_type_choices"] = SpecProgramAssessment.AssessmentType.choices
    context["assessment_sample_choices"] = SpecProgramAssessment.SampleType.choices
    context["course_type_choices"] = CoursesLinking.CourseType.choices
    context["course_source_choices"] = CoursesLinking.CourseSource.choices
    context["course_nature_choices"] = CoursesLinking.CourseNature.choices
    context["elective_mode_choices"] = CoursesLinking.ElectiveMode.choices
    context["domain_code_choices"] = SpecDomain.DOMAIN_CODE_CHOICES
    context["pilo_domain_choices"] = SpecPILOsType.choices

    context["all_staff_members"] = list(get_scoped_preparation_team_qs(spec))
    context["prep_team_ids"] = set(spec.preparation_team.values_list("pk", flat=True))
    context["spec_degree_choices"] = ProgramSpecification.DegreeTypes.choices
    context["spec_study_system_choices"] = ProgramSpecification.StudySystems.choices
    context["spec_attendance_system_choices"] = ProgramSpecification.AttendanceSystems.choices
    return context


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
