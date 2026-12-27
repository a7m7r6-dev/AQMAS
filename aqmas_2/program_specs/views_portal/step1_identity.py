"""
الخطوة 1: الهوية وبيانات البرنامج وبنود تقييم مشروع التخرج (`program_specs/views_portal/step1_identity.py`).
"""

from __future__ import annotations

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse

from academic_structure.models import AcademicProgram
from program_specs.models import (
    ProgramSpecification,
    ProjectAssessmentItem,
    cleanup_reviewer_notes_for_instance,
)
from program_specs.services.alignment_helpers import get_scoped_preparation_team_qs
from program_specs.views_portal.helpers import _parse_date_or_none, _parse_decimal_or_none
from program_specs.views_portal.workflow import _evaluate_workflow_progress


def _handle_step1_post(request, spec: ProgramSpecification, program: AcademicProgram):
    action = (request.POST.get("action") or "save_identity").strip()

    if action == "quick_add_staff":
        messages.warning(
            request,
            "تُدار قائمة الكوادر الأكاديمية مركزياً من بوابة إدارة النظام والهيكل (/manage/) فقط.",
        )
        return redirect(f"{reverse('program_specs:wizard_step', args=[spec.pk, 1])}#committee-section")

    with transaction.atomic():
        spec.academic_year = (request.POST.get("academic_year") or "").strip()
        if request.POST.get("degree_type"):
            spec.degree_type = request.POST.get("degree_type")
        spec.program_type = (request.POST.get("program_type") or "").strip()
        if request.POST.get("study_system"):
            spec.study_system = request.POST.get("study_system")
        if request.POST.get("attendance_system"):
            spec.attendance_system = request.POST.get("attendance_system")

        dur_sem = (request.POST.get("duration_semesters") or "").strip()
        if dur_sem.isdigit() and int(dur_sem) > 0:
            spec.duration_semesters = min(int(dur_sem), 20)
        elif "duration_semesters" in request.POST and not dur_sem:
            spec.duration_semesters = None

        spec.study_duration = (request.POST.get("study_duration") or "").strip()
        if "target_credit_hours" in request.POST:
            spec.target_credit_hours = _parse_decimal_or_none(request.POST.get("target_credit_hours"))
        if "passing_grade" in request.POST:
            spec.passing_grade = _parse_decimal_or_none(request.POST.get("passing_grade"))

        spec.language_of_instruction = (request.POST.get("language_of_instruction") or "").strip()
        spec.beginning_of_study_year = _parse_date_or_none(request.POST.get("beginning_of_study_year"))
        spec.responsible_unit = (request.POST.get("responsible_unit") or "").strip()
        spec.place_implementation = (request.POST.get("place_implementation") or "").strip()
        spec.participators = (request.POST.get("participators") or "").strip()

        spec.introduction = (request.POST.get("introduction") or "").strip()
        spec.mission = (request.POST.get("mission") or "").strip()
        if "specification_text" in request.POST:
            spec.specification_text = (request.POST.get("specification_text") or "").strip()
        spec.admission_qualifications = (request.POST.get("admission_qualifications") or "").strip()
        spec.graduation_requirements = (request.POST.get("graduation_requirements") or "").strip()
        spec.promising_jobs = (request.POST.get("promising_jobs") or "").strip()
        spec.training_assessment = (request.POST.get("training_assessment") or "").strip()

        team_ids = [
            int(v) for v in request.POST.getlist("preparation_team") if str(v).isdigit()
        ]
        allowed_team_qs = get_scoped_preparation_team_qs(spec)
        selected_team = list(allowed_team_qs.filter(pk__in=team_ids).order_by("pk"))
        spec.preparation_team.set(selected_team)
        if selected_team:
            spec.prepared_by = "\n".join(m.full_name for m in selected_team)

        spec.updated_by = request.user
        spec.save()

        titles = request.POST.getlist("proj_item_title")
        marks = request.POST.getlist("proj_item_marks")
        submitted_proj_rows: list[tuple[str, int]] = []
        for raw_t, raw_m in zip(titles, marks):
            t_clean = (raw_t or "").strip()[:255]
            m_str = (raw_m or "").strip()
            if not t_clean:
                continue
            try:
                m_val = max(0, min(100, int(float(m_str or 0))))
            except ValueError:
                m_val = 0
            submitted_proj_rows.append((t_clean, m_val))

        existing_proj_items = list(
            ProjectAssessmentItem.objects.filter(program_specification=spec).order_by(
                "display_order", "pk"
            )
        )
        unused_by_title: dict[str, list[ProjectAssessmentItem]] = {}
        for item in existing_proj_items:
            unused_by_title.setdefault(item.item_title.strip(), []).append(item)

        matched_items: list[ProjectAssessmentItem | None] = [None] * len(submitted_proj_rows)
        used_pks: set[int] = set()
        for idx, (t_clean, _m_val) in enumerate(submitted_proj_rows):
            bucket = unused_by_title.get(t_clean)
            if bucket:
                chosen = bucket.pop(0)
                matched_items[idx] = chosen
                used_pks.add(chosen.pk)

        leftover_existing = [it for it in existing_proj_items if it.pk not in used_pks]
        for idx, (t_clean, m_val) in enumerate(submitted_proj_rows):
            target_item = matched_items[idx]
            if target_item is None and leftover_existing:
                target_item = leftover_existing.pop(0)
                used_pks.add(target_item.pk)
            if target_item is not None:
                target_item.item_title = t_clean
                target_item.marks_distribution = m_val
                target_item.display_order = idx + 1
                target_item.updated_by = request.user
                target_item.save(
                    update_fields=[
                        "item_title",
                        "marks_distribution",
                        "display_order",
                        "updated_by",
                        "updated",
                    ]
                )
            else:
                ProjectAssessmentItem.objects.create(
                    program_specification=spec,
                    item_title=t_clean,
                    marks_distribution=m_val,
                    display_order=idx + 1,
                    created_by=request.user,
                    updated_by=request.user,
                )

        for stale_item in leftover_existing:
            cleanup_reviewer_notes_for_instance(
                stale_item,
                spec=spec,
                actor_user=request.user,
                item_label=stale_item.item_title,
            )
            stale_item.delete()

    wf = _evaluate_workflow_progress(spec)
    if request.POST.get("go_next") == "1":
        if wf["steps"][2]["unlocked"]:
            messages.success(request, "تم حفظ بيانات الهوية بنجاح والانتقال إلى المرحلة الثانية.")
            return redirect("program_specs:wizard_step", spec_id=spec.pk, step=2)
        missing_txt = "، ".join(wf["steps"][1]["missing"])
        messages.warning(
            request,
            f"تم حفظ البيانات، ولكن لا يمكن الانتقال للمرحلة الثانية قبل استكمال: {missing_txt}.",
        )
        return redirect("program_specs:wizard_step", spec_id=spec.pk, step=1)

    messages.success(request, "تم حفظ بيانات الهوية بنجاح.")
    return redirect("program_specs:wizard_step", spec_id=spec.pk, step=1)
