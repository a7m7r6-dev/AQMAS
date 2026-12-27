"""
الخطوة 3: البرامج والهيئات المرجعية المقارنة + محرر ملحق (1) النصي الغني (`program_specs/views_portal/step3_references.py`).
"""

from __future__ import annotations

from django.contrib import messages
from django.db import models, transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from program_specs.models import (
    Course as RefCourse,
    LearningOutcomes,
    ProgramSpecification,
    ReferenceObjective,
    ReferenceProgram,
    cleanup_reviewer_notes_for_instance,
)
from program_specs.services.rich_text_docx import sanitize_rich_html
from program_specs.views_portal.helpers import (
    _clean_pasted_lines,
    _parse_course_line,
    _parse_outcome_line,
)


def _handle_step3_references_post(request, spec: ProgramSpecification):
    """الخطوة 3: البرامج والهيئات المرجعية المقارنة + محرر ملحق (1) النصي الغني."""
    action = (request.POST.get("action") or "").strip()
    active_tab = (request.POST.get("ref_tab") or "programs").strip()
    if active_tab not in ("programs", "nars", "bodies"):
        active_tab = "programs"

    base_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab={active_tab}"

    if action == "save_annex1_rich":
        raw_html = request.POST.get("annex1_rich_content") or ""
        spec.annex1_rich_content = sanitize_rich_html(raw_html)
        spec.updated_by = request.user
        spec.save(update_fields=["annex1_rich_content", "updated_by", "updated"])
        messages.success(request, "تم حفظ محتوى التقرير المرجعي بنجاح.")
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab=bodies#annex1-editor-card")

    if action == "init_annex1_from_bodies":
        messages.error(request, "غير مسموح بالتعبئة التلقائية؛ يرجى إدخال المحتوى يدوياً.")
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab=bodies")

    if action == "add_reference":
        ref_type = (request.POST.get("reference_type") or active_tab).strip()
        if ref_type not in ("programs", "nars", "bodies"):
            ref_type = "programs"
        uni_name = (request.POST.get("university_name") or "").strip()
        prog_name_in = (request.POST.get("program_name") or "").strip()
        body_name = (request.POST.get("program_accrediting_body") or "").strip()
        if not uni_name and not body_name:
            messages.warning(request, "يرجى إدخال اسم الجامعة أو اسم الهيئة/المعيار المرجعي.")
            return redirect(base_url)

        ch_raw = (request.POST.get("total_credit_hours") or "").strip()
        ch_val = int(ch_raw) if ch_raw.isdigit() else None
        dept_val = (request.POST.get("department") or "").strip() or None

        ref = ReferenceProgram.objects.create(
            program_specification_id=spec,
            reference_type=ref_type,
            degree_type=(
                request.POST.get("degree_type")
                or spec.degree_type
                or ReferenceProgram.DegreeTypes.BACHELORS_DEGREE
            ),
            university_name=uni_name or body_name,
            program_name=prog_name_in or dept_val or None,
            program_accrediting_body=body_name or None,
            faculty=(request.POST.get("faculty") or "").strip() or None,
            department=dept_val,
            country=(request.POST.get("country") or "").strip() or None,
            url=(request.POST.get("url") or "").strip() or None,
            total_credit_hours=ch_val,
            study_duration=(request.POST.get("study_duration") or "").strip() or None,
            study_system=(request.POST.get("study_system") or "").strip() or None,
            program_takeaways=(request.POST.get("program_takeaways") or "").strip() or None,
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(
            request, f"تمت إضافة المرجع ({ref}) بنجاح. يمكنك الآن إضافة أهدافه ومخرجاته ومقرراته."
        )
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab={ref_type}#ref-{ref.pk}")

    if action == "update_reference":
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        ref.university_name = (request.POST.get("university_name") or "").strip() or ref.university_name
        if "program_name" in request.POST:
            ref.program_name = (request.POST.get("program_name") or "").strip() or None
        if "program_accrediting_body" in request.POST:
            ref.program_accrediting_body = (
                (request.POST.get("program_accrediting_body") or "").strip() or None
            )
        if "faculty" in request.POST:
            ref.faculty = (request.POST.get("faculty") or "").strip() or None
        if "department" in request.POST:
            ref.department = (request.POST.get("department") or "").strip() or None
        if "country" in request.POST:
            ref.country = (request.POST.get("country") or "").strip() or None
        if "url" in request.POST:
            ref.url = (request.POST.get("url") or "").strip() or None
        if "total_credit_hours" in request.POST:
            ch_raw = (request.POST.get("total_credit_hours") or "").strip()
            ref.total_credit_hours = int(ch_raw) if ch_raw.isdigit() else None
        if "study_duration" in request.POST:
            ref.study_duration = (request.POST.get("study_duration") or "").strip() or None
        if "study_system" in request.POST:
            ref.study_system = (request.POST.get("study_system") or "").strip() or None
        if "program_takeaways" in request.POST:
            ref.program_takeaways = (request.POST.get("program_takeaways") or "").strip() or None
        if request.POST.get("degree_type") in dict(ReferenceProgram.DegreeTypes.choices):
            ref.degree_type = request.POST.get("degree_type")
        ref.updated_by = request.user
        ref.save()
        messages.success(request, f"تم تحديث بيانات المرجع ({ref}) بنجاح.")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_reference":
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        title = str(ref)
        with transaction.atomic():
            ReferenceObjective.objects.filter(reference_program_id=ref).delete()
            LearningOutcomes.objects.filter(reference_program_id=ref).delete()
            RefCourse.objects.filter(reference_program_id=ref).delete()
            cleanup_reviewer_notes_for_instance(
                ref, spec=spec, actor_user=request.user, item_label=title
            )
            ref.delete()
        messages.success(request, f"تم حذف المرجع ({title}) وكافة بنوده المرتبطة.")
        return redirect(base_url)

    if action in ("add_ref_objectives", "bulk_paste_ref_objectives"):
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        raw_input = request.POST.get("objectives_text") or request.POST.get("objective_text") or ""
        lines = _clean_pasted_lines(raw_input)
        if not lines:
            messages.warning(request, "يرجى كتابة أو لصق هدف مرجعي واحد على الأقل.")
            return redirect(f"{base_url}#ref-{ref.pk}")

        existing_texts = set(
            ReferenceObjective.objects.filter(reference_program_id=ref).values_list(
                "objective_text", flat=True
            )
        )
        next_order = (
            ReferenceObjective.objects.filter(reference_program_id=ref).aggregate(
                m=models.Max("objective_order")
            )["m"]
            or 0
        ) + 1
        added = 0
        for ln in lines:
            if ln in existing_texts:
                continue
            ReferenceObjective.objects.create(
                reference_program_id=ref,
                objective_text=ln,
                objective_order=next_order,
                created_by=request.user,
                updated_by=request.user,
            )
            existing_texts.add(ln)
            next_order += 1
            added += 1
        messages.success(request, f"تمت إضافة ({added}) هدف مرجعي إلى ({ref}).")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_ref_objective":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        ro = get_object_or_404(
            ReferenceObjective,
            pk=int(item_id_raw),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = ro.reference_program_id_id
        ro.delete()
        messages.info(request, "تم حذف الهدف المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    if action in ("add_ref_outcomes", "bulk_paste_ref_outcomes"):
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        domain = (request.POST.get("pilos_type") or "A").strip()
        if domain not in ("A", "B", "C", "D"):
            domain = "A"

        single_code = (request.POST.get("outcome_code") or "").strip()
        single_text = (request.POST.get("outcome_text") or "").strip()
        bulk_text = (request.POST.get("outcomes_bulk_text") or "").strip()

        added = 0
        existing_cnt = LearningOutcomes.objects.filter(
            reference_program_id=ref, pilos_type=domain
        ).count()

        if bulk_text:
            for idx, raw_ln in enumerate(
                [l for l in bulk_text.splitlines() if l.strip()], start=existing_cnt + 1
            ):
                code, detected_dom, txt = _parse_outcome_line(raw_ln, domain, idx)
                if not txt:
                    continue
                LearningOutcomes.objects.create(
                    reference_program_id=ref,
                    outcome_code=code,
                    pilos_type=detected_dom,
                    outcome_text=txt,
                    created_by=request.user,
                    updated_by=request.user,
                )
                added += 1
        elif single_text:
            code = single_code or f"{domain}{existing_cnt + 1}"
            LearningOutcomes.objects.create(
                reference_program_id=ref,
                outcome_code=code[:20],
                pilos_type=domain,
                outcome_text=single_text,
                created_by=request.user,
                updated_by=request.user,
            )
            added = 1

        if added:
            messages.success(request, f"تمت إضافة ({added}) مخرج/معيار مرجعي إلى ({ref}).")
        else:
            messages.warning(request, "يرجى إدخال نص المخرج أو لصق قائمة المخرجات.")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_ref_outcome":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        lo = get_object_or_404(
            LearningOutcomes,
            pk=int(item_id_raw),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = lo.reference_program_id_id
        lo.delete()
        messages.info(request, "تم حذف المخرج المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    if action in ("add_ref_courses", "bulk_paste_ref_courses"):
        ref_id_raw = (request.POST.get("ref_id") or "").strip()
        if not ref_id_raw.isdigit():
            return redirect(base_url)
        ref = get_object_or_404(
            ReferenceProgram, pk=int(ref_id_raw), program_specification_id=spec
        )
        single_name = (request.POST.get("course_name") or "").strip()
        bulk_courses = (request.POST.get("courses_bulk_text") or "").strip()
        added = 0

        if bulk_courses:
            for raw_ln in [l for l in bulk_courses.splitlines() if l.strip()]:
                cname, th, pr, ctype = _parse_course_line(raw_ln)
                if not cname:
                    continue
                RefCourse.objects.create(
                    reference_program_id=ref,
                    course_name=cname,
                    theory_hours=th,
                    practical_hours=pr,
                    training_hours=0,
                    courses_types=ctype,
                    created_by=request.user,
                    updated_by=request.user,
                )
                added += 1
        elif single_name:
            th_str = (request.POST.get("theory_hours") or "0").strip()
            pr_str = (request.POST.get("practical_hours") or "0").strip()
            ctype = request.POST.get("courses_types") or RefCourse.CourseTypes.MANDATORY
            RefCourse.objects.create(
                reference_program_id=ref,
                course_name=single_name[:150],
                theory_hours=int(th_str) if th_str.isdigit() else 0,
                practical_hours=int(pr_str) if pr_str.isdigit() else 0,
                training_hours=0,
                courses_types=ctype,
                created_by=request.user,
                updated_by=request.user,
            )
            added = 1

        if added:
            messages.success(request, f"تمت إضافة ({added}) مقرر مرجعي إلى ({ref}).")
        else:
            messages.warning(request, "يرجى إدخال اسم المقرر أو لصق قائمة المقررات.")
        return redirect(f"{base_url}#ref-{ref.pk}")

    if action == "delete_ref_course":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        rc = get_object_or_404(
            RefCourse,
            pk=int(item_id_raw),
            reference_program_id__program_specification_id=spec,
        )
        ref_pk = rc.reference_program_id_id
        rc.delete()
        messages.info(request, "تم حذف المقرر المرجعي.")
        return redirect(f"{base_url}#ref-{ref_pk}")

    return redirect(base_url)
