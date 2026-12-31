"""
المعالج الرئيسي للخطوات الـ 6 في توصيف البرامج (`program_specs/views_portal/wizard.py`).
"""

from __future__ import annotations

import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from core.context_processors import get_ssot_context
from core.models import ApprovalStatus, WorkflowAuditLog
from core.permissions import can_access_spec, can_edit_spec, get_user_role_profile
from core.services import audit_program_validation_gates
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    ProgramSpecification,
    SpecPILOsType,
)
from program_specs.services.alignment_helpers import enrich_program_spec_context
from program_specs.services.annexes_docx import ANNEX_CATALOG_META
from program_specs.services.rich_text_docx import sanitize_rich_html
from program_specs.services.workflow_permissions import get_spec_review_summary
from program_specs.views_portal.helpers import _attach_reviewer_notes_to_context
from program_specs.views_portal.step1_identity import _handle_step1_post
from program_specs.views_portal.step2_setup import _handle_step2_setup_post
from program_specs.views_portal.step3_references import _handle_step3_references_post
from program_specs.views_portal.step4_outcomes import _handle_step4_outcomes_post
from program_specs.views_portal.step5_curriculum import (
    _handle_step5_curriculum_post,
    get_shared_catalog_courses_for_spec,
)
from program_specs.views_portal.step6_review import _handle_step6_review_post
from program_specs.views_portal.workflow import (
    _build_wizard_steps_meta,
    _evaluate_workflow_progress,
)


@login_required
def wizard_view(request, spec_id: int, step: int = 1):
    if step not in (1, 2, 3, 4, 5, 6):
        step = 1

    spec = get_object_or_404(
        ProgramSpecification.objects.select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        ),
        pk=spec_id,
    )
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        if role_prof["can_qa"]:
            return redirect("program_specs:qa_spec_detail", spec_id=spec.pk)
        if role_prof["can_reviewer"]:
            return redirect("program_specs:reviewer_spec_detail", spec_id=spec.pk)
        return redirect(role_prof["home_url"])

    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بالوصول إلى وثيقة برنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:dashboard")

    program = spec.academic_program_id
    spec_editable = can_edit_spec(request.user, spec)
    review_summary = get_spec_review_summary(spec)

    audit = audit_program_validation_gates(spec)
    workflow = _evaluate_workflow_progress(spec, audit)
    is_readonly_final = spec.status in (ApprovalStatus.APPROVED, ApprovalStatus.ARCHIVED)
    if not is_readonly_final and not workflow["steps"][step]["unlocked"]:
        messages.warning(request, workflow["steps"][step]["lock_reason"])
        return redirect(
            "program_specs:wizard_step",
            spec_id=spec.pk,
            step=workflow["max_unlocked_step"],
        )

    if request.method == "POST":
        if step in (1, 2, 3, 4, 5) and not spec_editable:
            messages.warning(
                request,
                "هذه الوثيقة مقفلة حالياً في مرحلة المراجعة أو الاعتماد ولا يمكن تعديلها.",
            )
            return redirect("program_specs:wizard_step", spec_id=spec.pk, step=step)
        if step == 1:
            return _handle_step1_post(request, spec, program)
        if step == 2:
            return _handle_step2_setup_post(request, spec)
        if step == 3:
            return _handle_step3_references_post(request, spec)
        if step == 4:
            return _handle_step4_outcomes_post(request, spec)
        if step == 5:
            return _handle_step5_curriculum_post(request, spec)
        if step == 6:
            return _handle_step6_review_post(request, spec)

    steps_meta = _build_wizard_steps_meta(spec, audit, step, workflow=workflow)
    current_step_meta = workflow["steps"][step]
    next_step_meta = workflow["steps"].get(step + 1)
    prev_step_meta = workflow["steps"].get(step - 1)
    max_levels = min(6, max(4, ((spec.duration_semesters or 8) + 1) // 2))

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "program_specs",
            "spec": spec,
            "program": program,
            "current_step": step,
            "steps_meta": steps_meta,
            "workflow": workflow,
            "current_step_meta": current_step_meta,
            "next_step_meta": next_step_meta,
            "prev_step_meta": prev_step_meta,
            "level_range": list(range(1, max_levels + 1)),
            "audit": audit,
            "spec_total_credits": spec.compute_total_credit_hours(),
            "spec_editable": spec_editable,
            "review_summary": review_summary,
            "role_prof": role_prof,
        }
    )
    enrich_program_spec_context(context, spec)
    _attach_reviewer_notes_to_context(spec, context, review_summary)

    if step == 1:
        return render(request, "program_specs/portal/step1_identity.html", context)

    if step == 2:
        subtab = (request.GET.get("tab") or "domains").strip()
        if subtab not in ("domains", "strategies", "policies", "facilities"):
            subtab = "domains"
        used_dom_codes = {d.theme_code for d in context["spec_domains"]}
        context["subtab"] = subtab
        context["used_domain_codes"] = used_dom_codes
        context["available_domain_codes"] = [str(i) for i in range(10) if str(i) not in used_dom_codes]
        return render(request, "program_specs/portal/step2_setup.html", context)

    if step == 3:
        ref_tab = (request.GET.get("tab") or "programs").strip()
        if ref_tab not in ("programs", "nars", "bodies"):
            ref_tab = "programs"
        context["ref_tab"] = ref_tab
        context["ref_course_type_choices"] = RefCourse.CourseTypes.choices
        context["annex1_rich_html"] = sanitize_rich_html(spec.annex1_rich_content)
        return render(request, "program_specs/portal/step3_references.html", context)

    if step == 4:
        subtab = (request.GET.get("tab") or "pos").strip()
        if subtab not in ("pos", "pilos", "matrix", "strategies", "gas"):
            subtab = "pos"
        context["subtab"] = subtab

        obj_al_list = context.get("obj_alignments", [])
        pilo_al_list = context.get("pilo_alignments", [])
        context["draft_po_pilo_rows"] = context["pilo_po_matrix"]
        context["draft_pilo_strategy_rows"] = context["pilo_strategy_rows"]
        context["draft_ga_pilo_rows"] = context["ga_pilo_matrix"]
        context["draft_gs_count"] = len(context.get("grad_specifications", []))

        domain_buckets = []
        for d_code, d_label in SpecPILOsType.choices:
            items = [it for it in pilo_al_list if it.domain_code == d_code]
            domain_buckets.append(
                {"code": d_code, "label": d_label, "items": items, "count": len(items)}
            )
        context["pilo_domain_buckets"] = domain_buckets

        ref_obj_groups = context.get("ref_objectives_grouped", [])
        for olm in obj_al_list:
            linked_objs = list(olm.reference_Objective_id.all())
            olm.linked_ref_obj_ids = {ro.pk for ro in linked_objs}
            objs_by_ref: dict[int, list] = {}
            for ro in linked_objs:
                objs_by_ref.setdefault(ro.reference_program_id_id, []).append(ro)
            olm.ref_cells = [objs_by_ref.get(grp["ref"].pk, []) for grp in ref_obj_groups]

        ref_lo_groups = context.get("ref_outcomes_grouped", [])
        for lol in pilo_al_list:
            linked_los = list(lol.course_id.all())
            lol.linked_ref_lo_ids = {lo.pk for lo in linked_los}
            los_by_ref: dict[int, list] = {}
            for lo in linked_los:
                los_by_ref.setdefault(lo.reference_program_id_id, []).append(lo)
            lol.ref_cells = [los_by_ref.get(grp["ref"].pk, []) for grp in ref_lo_groups]

        return render(request, "program_specs/portal/step4_outcomes.html", context)

    if step == 5:
        subtab = (request.GET.get("tab") or "courses").strip()
        if subtab not in ("courses", "plan", "cmap"):
            subtab = "courses"
        context["subtab"] = subtab
        context["draft_curriculum_rows"] = context["curriculum_matrix_rows"]
        context["draft_pilo_summary"] = context["curriculum_pilo_summary"]
        context["elective_plan_slots"] = [
            cl
            for cl in context.get("course_alignments", [])
            if cl.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT
        ]
        context["shared_catalog_courses"] = get_shared_catalog_courses_for_spec(spec)
        ref_crs_groups = context.get("ref_courses_grouped", [])
        for cl in context.get("course_alignments", []):
            linked_rcs = list(cl.course_id.all())
            cl.linked_ref_course_ids = {rc.pk for rc in linked_rcs}
            rcs_by_ref: dict[int, list] = {}
            for rc in linked_rcs:
                rcs_by_ref.setdefault(rc.reference_program_id_id, []).append(rc)
            cl.ref_cells = [rcs_by_ref.get(grp["ref"].pk, []) for grp in ref_crs_groups]
        return render(request, "program_specs/portal/step5_curriculum.html", context)

    from django.urls import reverse

    course_specs_url = (
        f"{reverse('course_specs:dashboard')}?program={spec.academic_program_id_id}"
        if spec.academic_program_id_id
        else reverse("course_specs:dashboard")
    )
    annexes_list = [
        {
            "index_num": f"{idx:02d}",
            "key": key,
            "title_ar": re.sub(r"^ملحق\s*\([^)]+\)\s*:\s*", "", title_ar).strip(),
            "title_en": re.sub(r"^Annex\s*\([^)]+\)\s*:\s*", "", title_en, flags=re.IGNORECASE).strip(),
            "filename": filename,
            "is_landscape": is_land,
            "preview_url": (
                course_specs_url
                if key == "21"
                else f"{reverse('print_program_annexes', args=[spec.pk])}?annex={key}"
            ),
            "docx_url": reverse("export_single_annex", args=[spec.pk, key]),
        }
        for idx, (key, title_ar, title_en, filename, is_land) in enumerate(ANNEX_CATALOG_META, start=1)
    ]
    context["annexes_list"] = annexes_list
    context["audit_logs"] = list(
        WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id=spec.pk,
        ).select_related("actor")[:10]
    )
    return render(request, "program_specs/portal/step6_review_export.html", context)
