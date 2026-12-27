"""
الخطوة 5: مواءمة المقررات + استيراد المقررات المشتركة للجامعة/الكلية + الخطة وخريطة المنهج (`program_specs/views_portal/step5_curriculum.py`).
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from academic_structure.models import AcademicUnit, Course as AcadCourse
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as SpecDomain,
    MappingPILOsWithCourse,
    ProgramSpecification,
    cleanup_reviewer_notes_for_instance,
)
from program_specs.services.alignment_helpers import get_consumed_reference_maps
from program_specs.views_portal.helpers import _parse_decimal_or_none, _parse_int


def get_shared_catalog_courses_for_spec(spec: ProgramSpecification) -> list[AcadCourse]:
    """
    إرجاع قائمة المقررات المشتركة المعتمدة المتاحة للاستيراد في الخطوة 5:
    - مقررات الجامعة (CourseSource.UNIVERSITY).
    - مقررات الكلية (CourseSource.FACULTY) التابعة لنفس كلية البرنامج.
    """
    program = spec.academic_program_id
    if not program:
        return []
    _dept, faculty, _univ = program.get_hierarchy_chain()

    existing_codes_upper = {
        (c or "").strip().upper()
        for c in CoursesLinking.objects.filter(program_specification_id=spec).values_list(
            "course_code", flat=True
        )
        if c
    }

    qs = AcadCourse.objects.filter(
        course_source=AcadCourse.CourseSource.UNIVERSITY
    ).exclude(elective_mode=AcadCourse.ElectiveMode.ELECTIVE_OPTION)

    if faculty is not None:
        from django.db.models import Q

        faculty_courses = AcadCourse.objects.filter(
            course_source=AcadCourse.CourseSource.FACULTY
        ).filter(
            Q(owning_unit=faculty)
            | Q(course_offering__study_plan__academic_program_id__academic_unit_id__parent_unit_id=faculty)
        )
        qs = (qs | faculty_courses).distinct()

    results = []
    for c in qs.select_related("owning_unit").order_by("course_source", "course_code", "pk"):
        if (c.course_code or "").strip().upper() in existing_codes_upper:
            continue
        results.append(c)
    return results


def _handle_step5_curriculum_post(request, spec: ProgramSpecification):
    """الخطوة 5: مواءمة مقررات الجامعات المرجعية أولاً ← صياغة المقرر + استيراد مقرر مشترك + الخطة."""
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "courses").strip()
    if subtab not in ("courses", "plan", "cmap"):
        subtab = "courses"

    tab_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 5])}?tab={subtab}"

    if action == "import_shared_course":
        shared_id_raw = (request.POST.get("shared_course_id") or "").strip()
        if not shared_id_raw.isdigit():
            messages.warning(request, "يرجى اختيار مقرر مشترك صحيح للاستيراد.")
            return redirect(tab_url)
        shared_c = get_object_or_404(AcadCourse, pk=int(shared_id_raw))
        allowed_ids = {c.pk for c in get_shared_catalog_courses_for_spec(spec)}
        if shared_c.pk not in allowed_ids:
            messages.error(request, "هذا المقرر ليس متاحاً ضمن كتالوج مقررات الجامعة أو نفس الكلية، أو تمت إضافته مسبقاً.")
            return redirect(tab_url)

        dom_raw = (request.POST.get("domain_id") or "").strip()
        domain_obj = (
            SpecDomain.objects.filter(pk=int(dom_raw), program_specification=spec).first()
            if dom_raw.isdigit()
            else None
        )
        lvl_num = _parse_int(request.POST.get("level_number"), default=shared_c.level_number or 1, min_v=1, max_v=6)
        sem_num = _parse_int(request.POST.get("semester_number"), default=shared_c.semester_number or 1, min_v=1, max_v=2)
        ord_dom = _parse_int(request.POST.get("order_in_domain"), default=shared_c.order_in_domain or 1, min_v=1, max_v=9)

        cl = CoursesLinking(
            program_specification_id=spec,
            program_course=shared_c,
            domain_id=domain_obj,
            course_code=shared_c.course_code,
            final_course_name=shared_c.arabic_name or shared_c.english_name or shared_c.course_code,
            english_name=shared_c.english_name or "",
            description=shared_c.description or "",
            course_type=shared_c.course_type,
            course_source=shared_c.course_source,
            course_nature=shared_c.course_nature,
            elective_mode=CoursesLinking.ElectiveMode.NOT_ELECTIVE,
            lecture_hours=shared_c.lecture_hours or 0,
            practical_hours=shared_c.practical_hours or 0,
            tutorial_hours=shared_c.tutorial_hours or 0,
            training_hours=shared_c.training_hours or 0,
            credit_hours=shared_c.credit_hours,
            level_number=lvl_num,
            semester_number=sem_num,
            order_in_domain=ord_dom,
            created_by=request.user,
            updated_by=request.user,
        )
        try:
            with transaction.atomic():
                cl.full_clean()
                cl.save()
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
            return redirect(tab_url)

        messages.success(
            request,
            f"تم استيراد المقرر المشترك ({cl.course_code} — {cl.final_course_name}) وربطه بكتالوج المؤسسة بنجاح.",
        )
        return redirect(f"{tab_url}#cl-{cl.pk}")

    if action == "save_course_name_alignment":
        cl_id = (request.POST.get("cl_id") or "").strip()
        final_name = (request.POST.get("final_course_name") or "").strip()
        if not final_name:
            messages.warning(request, "يرجى كتابة الاسم النهائي للمقرر الدراسي.")
            return redirect(tab_url)

        has_prefix_field = "course_prefix" in request.POST
        raw_prefix = (request.POST.get("course_prefix") or "").strip()
        raw_code = (request.POST.get("course_code") or "").strip()[:40]

        if cl_id.isdigit():
            cl = get_object_or_404(CoursesLinking, pk=int(cl_id), program_specification_id=spec)
            cl.final_course_name = final_name[:150]
            if "english_name" in request.POST:
                cl.english_name = (request.POST.get("english_name") or "").strip()[:150]
            if has_prefix_field:
                cl.course_code = cl.build_course_code(raw_prefix or None)
            elif raw_code:
                cl.course_code = raw_code
            cl.updated_by = request.user
        else:
            occupied_slots = set(
                CoursesLinking.objects.filter(
                    program_specification_id=spec,
                    domain_id__isnull=True,
                )
                .exclude(elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT)
                .values_list("level_number", "semester_number", "order_in_domain")
            )
            chosen_lvl, chosen_sem, chosen_ord = 1, 1, 1
            found_free = False
            for lvl_cand in range(1, 7):
                for sem_cand in (1, 2):
                    for ord_cand in range(1, 10):
                        if (lvl_cand, sem_cand, ord_cand) not in occupied_slots:
                            chosen_lvl, chosen_sem, chosen_ord = lvl_cand, sem_cand, ord_cand
                            found_free = True
                            break
                    if found_free:
                        break
                if found_free:
                    break
            cl = CoursesLinking(
                program_specification_id=spec,
                final_course_name=final_name[:150],
                english_name=(request.POST.get("english_name") or "").strip()[:150],
                course_code=raw_code,
                level_number=chosen_lvl,
                semester_number=chosen_sem,
                order_in_domain=chosen_ord,
                created_by=request.user,
                updated_by=request.user,
            )
            if has_prefix_field or not raw_code:
                cl.course_code = cl.build_course_code(raw_prefix or None)

        try:
            with transaction.atomic():
                cl.full_clean()
                cl.save()
                if "sync_ref_checkboxes" in request.POST or not cl_id.isdigit():
                    ref_course_ids = [
                        int(v) for v in request.POST.getlist("ref_course_ids") if str(v).isdigit()
                    ]
                    valid_rc = RefCourse.objects.filter(
                        pk__in=ref_course_ids,
                        reference_program_id__program_specification_id=spec,
                    )
                    cl.course_id.set(valid_rc)
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
            return redirect(tab_url)

        messages.success(
            request,
            f"تم حفظ مواءمة المقرر ({cl.course_code} — {cl.final_course_name}) بنجاح؛ يمكنك ضبط ساعاته ومستواه وتفاصيله من تبويب الخطة الدراسية.",
        )
        return redirect(f"{tab_url}#cl-{cl.pk}")

    if action == "save_study_plan_bulk":
        cl_ids = [int(v) for v in request.POST.getlist("plan_cl_ids") if str(v).isdigit()]
        if not cl_ids:
            messages.warning(request, "لا توجد مقررات لتحديث خطتها الدراسية.")
            return redirect(tab_url)

        courses_map = {
            c.pk: c for c in CoursesLinking.objects.filter(pk__in=cl_ids, program_specification_id=spec)
        }
        updated_cnt = 0

        all_spec_domains = {
            d.pk: d for d in SpecDomain.objects.filter(program_specification=spec)
        }
        target_domain_counts: dict[int, int] = {}
        for existing_cl in CoursesLinking.objects.filter(program_specification_id=spec):
            if existing_cl.pk in courses_map:
                pref_chk = f"c_{existing_cl.pk}_"
                dom_raw_chk = (request.POST.get(f"{pref_chk}domain_id") or "").strip()
                tgt_dom_id = int(dom_raw_chk) if (dom_raw_chk.isdigit() and int(dom_raw_chk) in all_spec_domains) else None
                tgt_emode = (request.POST.get(f"{pref_chk}elective_mode") or existing_cl.elective_mode).strip()
                if tgt_emode not in dict(CoursesLinking.ElectiveMode.choices):
                    tgt_emode = existing_cl.elective_mode
            else:
                tgt_dom_id = existing_cl.domain_id_id
                tgt_emode = existing_cl.elective_mode
            if tgt_dom_id and tgt_emode != CoursesLinking.ElectiveMode.PLAN_SLOT:
                target_domain_counts[tgt_dom_id] = target_domain_counts.get(tgt_dom_id, 0) + 1

        for dom_pk, cnt in target_domain_counts.items():
            if cnt > 9:
                dom_lbl = str(all_spec_domains.get(dom_pk) or dom_pk)
                messages.error(
                    request,
                    f"وصل المجال العلمي ({dom_lbl}) للحد الأقصى المسموح به (9 مقررات كحد أقصى لكل مجال؛ العدد المطلوب: {cnt}).",
                )
                return redirect(tab_url)

        def _apply_bulk_row(cl: CoursesLinking, *, resolve_parent: bool):
            prefix = f"c_{cl.pk}_"
            prev_contact_sum = (
                (cl.lecture_hours or 0)
                + (cl.practical_hours or 0)
                + (cl.tutorial_hours or 0)
                + (cl.training_hours or 0)
            )
            if f"{prefix}final_course_name" in request.POST:
                nm = (request.POST.get(f"{prefix}final_course_name") or "").strip()
                if nm:
                    cl.final_course_name = nm[:150]
            if f"{prefix}english_name" in request.POST:
                cl.english_name = (request.POST.get(f"{prefix}english_name") or "").strip()[:150]
            if f"{prefix}description" in request.POST:
                cl.description = (request.POST.get(f"{prefix}description") or "").strip()

            dom_raw = (request.POST.get(f"{prefix}domain_id") or "").strip()
            cl.domain_id = (
                all_spec_domains.get(int(dom_raw))
                if dom_raw.isdigit()
                else None
            )
            cl.level_number = _parse_int(request.POST.get(f"{prefix}level_number"), default=cl.level_number or 1, min_v=1, max_v=6)
            cl.semester_number = _parse_int(request.POST.get(f"{prefix}semester_number"), default=cl.semester_number or 1, min_v=1, max_v=2)
            cl.order_in_domain = _parse_int(request.POST.get(f"{prefix}order_in_domain"), default=cl.order_in_domain or 1, min_v=1, max_v=9)
            cl.lecture_hours = _parse_int(request.POST.get(f"{prefix}lecture_hours"), default=0, min_v=0, max_v=30)
            cl.practical_hours = _parse_int(request.POST.get(f"{prefix}practical_hours"), default=0, min_v=0, max_v=30)
            cl.tutorial_hours = _parse_int(request.POST.get(f"{prefix}tutorial_hours"), default=0, min_v=0, max_v=30)
            cl.training_hours = _parse_int(request.POST.get(f"{prefix}training_hours"), default=0, min_v=0, max_v=60)
            new_contact_sum = (
                cl.lecture_hours + cl.practical_hours + cl.tutorial_hours + cl.training_hours
            )
            if new_contact_sum == 0:
                if f"{prefix}credit_hours" in request.POST:
                    manual_ch_bulk = _parse_decimal_or_none(request.POST.get(f"{prefix}credit_hours"))
                    cl.credit_hours = manual_ch_bulk if manual_ch_bulk is not None else Decimal("0.00")
                elif prev_contact_sum > 0:
                    cl.credit_hours = Decimal("0.00")

            c_src = (request.POST.get(f"{prefix}course_source") or cl.course_source).strip()
            if c_src in dict(CoursesLinking.CourseSource.choices):
                cl.course_source = c_src
            c_nat = (request.POST.get(f"{prefix}course_nature") or cl.course_nature).strip()
            if c_nat in dict(CoursesLinking.CourseNature.choices):
                cl.course_nature = c_nat
            e_mode = (request.POST.get(f"{prefix}elective_mode") or cl.elective_mode).strip()
            if e_mode in dict(CoursesLinking.ElectiveMode.choices):
                cl.elective_mode = e_mode
            c_type = (request.POST.get(f"{prefix}course_type") or cl.course_type).strip()
            if cl.elective_mode in (
                CoursesLinking.ElectiveMode.PLAN_SLOT,
                CoursesLinking.ElectiveMode.ELECTIVE_OPTION,
            ):
                cl.course_type = CoursesLinking.CourseType.ELECTIVE
            elif c_type in dict(CoursesLinking.CourseType.choices):
                cl.course_type = c_type

            if f"{prefix}course_prefix" in request.POST:
                raw_pref = (request.POST.get(f"{prefix}course_prefix") or "").strip()
                cl.course_code = cl.build_course_code(raw_pref or None)
            elif f"{prefix}course_code" in request.POST:
                code_val = (request.POST.get(f"{prefix}course_code") or "").strip()[:40]
                cl.course_code = code_val if code_val else cl.build_course_code()

            if resolve_parent:
                parent_raw = (request.POST.get(f"{prefix}parent_elective_course") or "").strip()
                cl.parent_elective_course = (
                    CoursesLinking.objects.filter(
                        pk=int(parent_raw),
                        program_specification_id=spec,
                        elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
                    ).first()
                    if (parent_raw.isdigit() and cl.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION)
                    else None
                )
            else:
                if cl.elective_mode != CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
                    cl.parent_elective_course = None

            prereq_raw = (request.POST.get(f"{prefix}pre_request") or "").strip()
            prereq_obj = (
                CoursesLinking.objects.filter(pk=int(prereq_raw), program_specification_id=spec).first()
                if prereq_raw.isdigit()
                else None
            )
            cl.pre_request = prereq_obj if (prereq_obj and prereq_obj.pk != cl.pk) else None

            if f"{prefix}course_request" in request.POST:
                coreq_raw = (request.POST.get(f"{prefix}course_request") or "").strip()
                coreq_obj = (
                    CoursesLinking.objects.filter(pk=int(coreq_raw), program_specification_id=spec).first()
                    if coreq_raw.isdigit()
                    else None
                )
                cl.course_request = coreq_obj if (coreq_obj and coreq_obj.pk != cl.pk) else None

            cl.updated_by = request.user
            cl._skip_domain_cap_check = True
            cl.full_clean()
            cl.save()

        try:
            with transaction.atomic():
                pass1_ids = []
                pass2_ids = []
                for cid in cl_ids:
                    if cid not in courses_map:
                        continue
                    emode_post = (
                        request.POST.get(f"c_{cid}_elective_mode") or courses_map[cid].elective_mode
                    ).strip()
                    if emode_post == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
                        pass2_ids.append(cid)
                    else:
                        pass1_ids.append(cid)

                for cid in pass1_ids:
                    _apply_bulk_row(courses_map[cid], resolve_parent=False)
                    updated_cnt += 1
                for cid in pass2_ids:
                    _apply_bulk_row(courses_map[cid], resolve_parent=True)
                    updated_cnt += 1
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
            return redirect(tab_url)

        messages.success(request, f"تم حفظ توزيع الخطة الدراسية وكافة بيانات ({updated_cnt}) مقررات بنجاح.")
        return redirect(tab_url)

    if action == "save_spec_course":
        cl_id = (request.POST.get("cl_id") or "").strip()
        final_name = (request.POST.get("final_course_name") or "").strip()
        if not final_name:
            messages.warning(request, "يرجى كتابة اسم المقرر الدراسي بالعربية.")
            return redirect(tab_url)

        dom_raw = (request.POST.get("domain_id") or "").strip()
        domain_obj = (
            SpecDomain.objects.filter(pk=int(dom_raw), program_specification=spec).first()
            if dom_raw.isdigit()
            else None
        )
        parent_elec_raw = (request.POST.get("parent_elective_course") or "").strip()
        parent_elec_obj = (
            CoursesLinking.objects.filter(
                pk=int(parent_elec_raw),
                program_specification_id=spec,
                elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
            ).first()
            if parent_elec_raw.isdigit()
            else None
        )
        prereq_raw = (request.POST.get("pre_request") or "").strip()
        prereq_obj = (
            CoursesLinking.objects.filter(pk=int(prereq_raw), program_specification_id=spec).first()
            if prereq_raw.isdigit()
            else None
        )
        coreq_raw = (request.POST.get("course_request") or "").strip()
        coreq_obj = (
            CoursesLinking.objects.filter(pk=int(coreq_raw), program_specification_id=spec).first()
            if coreq_raw.isdigit()
            else None
        )

        elective_mode = (request.POST.get("elective_mode") or CoursesLinking.ElectiveMode.NOT_ELECTIVE).strip()
        if elective_mode not in dict(CoursesLinking.ElectiveMode.choices):
            elective_mode = CoursesLinking.ElectiveMode.NOT_ELECTIVE

        course_type = (request.POST.get("course_type") or CoursesLinking.CourseType.MANDATORY).strip()
        if elective_mode in (CoursesLinking.ElectiveMode.PLAN_SLOT, CoursesLinking.ElectiveMode.ELECTIVE_OPTION):
            course_type = CoursesLinking.CourseType.ELECTIVE

        course_source = (request.POST.get("course_source") or CoursesLinking.CourseSource.PROGRAM).strip()
        course_nature = (request.POST.get("course_nature") or CoursesLinking.CourseNature.COURSE).strip()

        lec_h = _parse_int(request.POST.get("lecture_hours"), default=0, min_v=0, max_v=30)
        prac_h = _parse_int(request.POST.get("practical_hours"), default=0, min_v=0, max_v=30)
        tut_h = _parse_int(request.POST.get("tutorial_hours"), default=0, min_v=0, max_v=30)
        trn_h = _parse_int(request.POST.get("training_hours"), default=0, min_v=0, max_v=60)
        manual_ch = _parse_decimal_or_none(request.POST.get("credit_hours"))

        lvl_num = _parse_int(request.POST.get("level_number"), default=1, min_v=1, max_v=6)
        sem_num = _parse_int(request.POST.get("semester_number"), default=1, min_v=1, max_v=2)
        ord_dom = _parse_int(request.POST.get("order_in_domain"), default=1, min_v=1, max_v=9)

        if cl_id.isdigit():
            cl = get_object_or_404(CoursesLinking, pk=int(cl_id), program_specification_id=spec)
        else:
            cl = CoursesLinking(
                program_specification_id=spec,
                created_by=request.user,
            )

        cl.domain_id = domain_obj
        cl.course_code = (request.POST.get("course_code") or "").strip()[:40]
        cl.final_course_name = final_name[:150]
        cl.english_name = (request.POST.get("english_name") or "").strip()[:150]
        cl.description = (request.POST.get("description") or "").strip()
        cl.course_type = course_type
        cl.course_source = course_source
        cl.course_nature = course_nature
        cl.elective_mode = elective_mode
        cl.parent_elective_course = (
            parent_elec_obj if elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION else None
        )
        prev_contact_sum_single = (
            (cl.lecture_hours or 0)
            + (cl.practical_hours or 0)
            + (cl.tutorial_hours or 0)
            + (cl.training_hours or 0)
        ) if cl.pk else 0
        cl.lecture_hours = lec_h
        cl.practical_hours = prac_h
        cl.tutorial_hours = tut_h
        cl.training_hours = trn_h
        if (lec_h + prac_h + tut_h + trn_h) == 0:
            if manual_ch is not None:
                cl.credit_hours = manual_ch
            elif prev_contact_sum_single > 0:
                cl.credit_hours = Decimal("0.00")
        cl.level_number = lvl_num
        cl.semester_number = sem_num
        cl.order_in_domain = ord_dom
        cl.pre_request = prereq_obj if (not cl.pk or (prereq_obj and prereq_obj.pk != cl.pk)) else None
        cl.course_request = coreq_obj if (not cl.pk or (coreq_obj and coreq_obj.pk != cl.pk)) else None
        cl.course_spec_url = (request.POST.get("course_spec_url") or "").strip()[:500] or None
        if request.FILES.get("course_spec_file"):
            cl.course_spec_file = request.FILES["course_spec_file"]
        cl.updated_by = request.user

        try:
            with transaction.atomic():
                cl.full_clean()
                cl.save()
                if "sync_ref_checkboxes" in request.POST or not cl_id.isdigit():
                    ref_course_ids = [
                        int(v) for v in request.POST.getlist("ref_course_ids") if str(v).isdigit()
                    ]
                    if "sync_ref_checkboxes" in request.POST or ref_course_ids:
                        valid_rc = RefCourse.objects.filter(
                            pk__in=ref_course_ids,
                            reference_program_id__program_specification_id=spec,
                        )
                        cl.course_id.set(valid_rc)
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
            return redirect(tab_url)

        messages.success(
            request,
            f"تم حفظ وصياغة المقرر ({cl.course_code} — {cl.final_course_name}) بنجاح "
            f"مع ({cl.course_id.count()}) مقررات مرجعية.",
        )
        return redirect(f"{tab_url}#cl-{cl.pk}")

    if action == "delete_spec_course":
        cl_id_raw = (request.POST.get("cl_id") or "").strip()
        if not cl_id_raw.isdigit():
            return redirect(tab_url)
        cl = get_object_or_404(
            CoursesLinking, pk=int(cl_id_raw), program_specification_id=spec
        )
        label = str(cl)
        linked_rcs = list(cl.course_id.all())
        with transaction.atomic():
            demoted_children = list(
                CoursesLinking.objects.filter(
                    program_specification_id=spec,
                    parent_elective_course=cl,
                )
            )
            for child in demoted_children:
                child.parent_elective_course = None
                if child.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
                    child.elective_mode = CoursesLinking.ElectiveMode.NOT_ELECTIVE
                child.updated_by = request.user
                child.save(
                    update_fields=[
                        "parent_elective_course",
                        "elective_mode",
                        "updated_by",
                        "updated",
                    ]
                )
            cl.course_id.clear()
            MappingPILOsWithCourse.objects.filter(courses_linking_id=cl).delete()
            cleanup_reviewer_notes_for_instance(
                cl, spec=spec, actor_user=request.user, item_label=label
            )
            cl.delete()
        used_map = get_consumed_reference_maps(spec)["used_ref_course_map"]
        released_names = [rc.course_name for rc in linked_rcs if rc.pk not in used_map]
        still_used_parts = [
            f"«{rc.course_name}» (مرتبط بـ: {', '.join(used_map[rc.pk])})"
            for rc in linked_rcs
            if rc.pk in used_map
        ]
        if released_names and still_used_parts:
            messages.info(
                request,
                f"تم حذف المقرر ({label}) — أصبحت متاحة فوراً: ({'، '.join(released_names[:4])})؛ "
                f"بينما ما زالت مستخدمة في مقررات أخرى: {' ؛ '.join(still_used_parts[:3])}.",
            )
        elif released_names:
            messages.success(
                request,
                f"تم حذف المقرر ({label}) وعادت مقرراته المرجعية ({len(released_names)}) متاحة فوراً في القائمة: {'، '.join(released_names[:5])}.",
            )
        elif still_used_parts:
            messages.warning(
                request,
                f"تم حذف المقرر ({label})، لكن مقرراته المرجعية ما زالت مرتبطة بمقررات أخرى في الخطة: {' ؛ '.join(still_used_parts[:4])}.",
            )
        else:
            messages.info(request, f"تم حذف المقرر ({label}) بنجاح.")
        return redirect(tab_url)

    if action == "save_course_linking":
        cl_id_raw = (request.POST.get("cl_id") or "").strip()
        if not cl_id_raw.isdigit():
            return redirect(tab_url)
        cl = get_object_or_404(
            CoursesLinking, pk=int(cl_id_raw), program_specification_id=spec
        )
        ref_course_ids = [
            int(v) for v in request.POST.getlist("ref_course_ids") if str(v).isdigit()
        ]
        valid_rc = RefCourse.objects.filter(
            pk__in=ref_course_ids, reference_program_id__program_specification_id=spec
        )
        cl.course_id.set(valid_rc)
        messages.success(request, f"تم تحديث مواءمة المقرر ({cl.course_code}) مع الجامعات المرجعية.")
        return redirect(f"{tab_url}#cl-{cl.pk}")

    return redirect(tab_url)
