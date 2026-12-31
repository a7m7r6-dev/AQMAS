"""
واجهات ومسارات:
1. المراجع الأكاديمي (Reviewer Portal — قراءة فقط + تقييم ثلاثي + ملاحظات عبر ReviewerNote).
2. ضابط الجودة (Quality Officer Portal — المراجعة النهائية + الاعتماد والترحيل التلقائي إلى academic_structure).
"""

from __future__ import annotations

import json
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from academic_structure.models import AcademicUnit
from core.context_processors import get_ssot_context
from core.models import AcademicStaff, ApprovalStatus, WorkflowAuditLog, WorkflowNotification
from core.permissions import (
    can_access_spec,
    get_accessible_specs_qs,
    get_accessible_unit_ids,
    get_unit_role_recipients,
    get_user_role_profile,
)
from core.services import (
    approve_and_promote_program_specification,
    audit_program_validation_gates,
)
from program_specs.models import ProgramSpecification, ReviewerNote
from program_specs.services.annexes_docx import ANNEX_CATALOG_META
from program_specs.services.dashboard_metrics import build_batched_specs_metrics
from program_specs.services.workflow_permissions import (
    build_reviewable_sections,
    get_spec_review_summary,
    resolve_reviewable_target,
)


def _notify_role_actors(
    spec: ProgramSpecification,
    target_roles: list[str],
    *,
    sender_staff: AcademicStaff | None,
    category: str,
    title: str,
    message: str,
    action_url: str,
    actor_user=None,
):
    recipients = get_unit_role_recipients(spec, target_roles)
    for rec in recipients:
        if sender_staff and rec.pk == sender_staff.pk:
            continue
        WorkflowNotification.objects.create(
            recipient=rec,
            sender=sender_staff,
            program_spec=spec,
            category=category,
            title=title[:200],
            message=message,
            action_url=action_url[:300],
            created_by=actor_user,
            updated_by=actor_user,
        )


# ==============================================================================
# 1. بوابة المراجع الأكاديمي (Reviewer Portal — Read-Only + ReviewerNote)
# ==============================================================================


def _build_review_dashboard_filters(request, base_qs):
    """بناء فلاتر الجامعة/الكلية/القسم/السنة/الحالة الموحّدة للوحات المراجعة والجودة."""
    faculty_id = (request.GET.get("faculty") or "").strip()
    department_id = (request.GET.get("department") or "").strip()
    status_filter = (request.GET.get("status") or "").strip()
    year_filter = (request.GET.get("academic_year") or "").strip()
    search_q = (request.GET.get("q") or "").strip()

    filtered_qs = base_qs
    if faculty_id.isdigit():
        fid = int(faculty_id)
        filtered_qs = filtered_qs.filter(
            Q(academic_program_id__academic_unit_id_id=fid)
            | Q(academic_program_id__academic_unit_id__parent_unit_id_id=fid)
        )
    if department_id.isdigit():
        filtered_qs = filtered_qs.filter(academic_program_id__academic_unit_id_id=int(department_id))
    if status_filter:
        filtered_qs = filtered_qs.filter(status=status_filter)
    if year_filter:
        filtered_qs = filtered_qs.filter(academic_year=year_filter)
    if search_q:
        filtered_qs = filtered_qs.filter(
            Q(academic_program_id__program_code__icontains=search_q)
            | Q(academic_program_id__program_name__icontains=search_q)
            | Q(academic_year__icontains=search_q)
        )

    accessible_unit_ids = get_accessible_unit_ids(request.user)
    if accessible_unit_ids is None:
        faculties = list(
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY).order_by("order", "pk")
        )
        departments_qs = AcademicUnit.objects.filter(
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT
        ).select_related("parent_unit_id")
    else:
        departments_qs = AcademicUnit.objects.filter(
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            pk__in=accessible_unit_ids,
        ).select_related("parent_unit_id")
        fac_ids = set(accessible_unit_ids) | set(
            departments_qs.exclude(parent_unit_id_id__isnull=True).values_list("parent_unit_id_id", flat=True)
        )
        faculties = list(
            AcademicUnit.objects.filter(
                unit_type_2=AcademicUnit.UnitType2.FACULTY,
                pk__in=fac_ids,
            ).order_by("order", "pk")
        )
    if faculty_id.isdigit():
        departments_qs = departments_qs.filter(parent_unit_id_id=int(faculty_id))
    departments = list(departments_qs.order_by("order", "pk"))

    academic_years = list(
        base_qs.exclude(academic_year="")
        .values_list("academic_year", flat=True)
        .distinct()
        .order_by("-academic_year")
    )

    params = request.GET.copy()
    params.pop("page", None)
    query_prefix = params.urlencode()

    return filtered_qs, {
        "faculties": faculties,
        "departments": departments,
        "academic_years": academic_years,
        "status_choices": ApprovalStatus.active_choices(),
        "filters": {
            "faculty": faculty_id,
            "department": department_id,
            "status": status_filter,
            "academic_year": year_filter,
            "q": search_q,
        },
        "query_prefix": query_prefix,
    }


@login_required
def reviewer_dashboard_view(request):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_reviewer"]:
        messages.warning(request, "هذه اللوحة مخصصة للمراجع الأكاديمي فقط.")
        return redirect(role_prof["home_url"])

    base_qs = (
        get_accessible_specs_qs(request.user)
        .exclude(status=ApprovalStatus.DRAFT)
        .select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        )
        .order_by("-updated", "-pk")
    )

    status_counts = {
        row["status"]: row["cnt"]
        for row in base_qs.values("status").annotate(cnt=Count("pk"))
    }
    pending_total = (
        status_counts.get(ApprovalStatus.SUBMITTED_TO_HOD, 0)
        + status_counts.get(ApprovalStatus.UNDER_REVIEW, 0)
    )
    total_non_draft = sum(status_counts.values())
    history_total = max(0, total_non_draft - pending_total)

    filtered_qs, filter_ctx = _build_review_dashboard_filters(request, base_qs)
    paginator = Paginator(filtered_qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    page_specs = list(page_obj.object_list)
    metrics_by_spec = build_batched_specs_metrics(page_specs)

    pending_cards = []
    history_cards = []
    for sp in page_specs:
        m = metrics_by_spec.get(sp.pk, {})
        dept = sp.academic_program_id.academic_unit_id if sp.academic_program_id else None
        faculty = dept.parent_unit_id if dept else None
        card = {
            "spec": sp,
            "program": sp.academic_program_id,
            "department": dept,
            "faculty": faculty,
            "audit": m.get("audit", {"summary": {"passed_count": 0, "total_gates": 5, "completion_percent": 0, "is_all_passed": False}}),
            "review": m.get("review_summary", {"total_evaluated": 0, "open_issues_count": 0, "open_negative_count": 0, "resolved_count": 0, "can_approve_review_to_qa": True}),
            "courses_count": m.get("spec_courses_count", 0),
            "credits": m.get("spec_credits", 0),
        }
        if sp.status in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW):
            pending_cards.append(card)
        else:
            history_cards.append(card)

    context = get_ssot_context()
    context.update(filter_ctx)
    context.update(
        {
            "portal_stage": "reviewer",
            "page_obj": page_obj,
            "pending_cards": pending_cards,
            "history_cards": history_cards,
            "stats": {
                "pending_count": pending_total,
                "history_count": history_total,
                "filtered_count": paginator.count,
            },
        }
    )
    return render(request, "program_specs/portal/reviewer_dashboard.html", context)


@login_required
def reviewer_spec_detail_view(request, spec_id: int):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_reviewer"]:
        messages.warning(request, "هذه الصفحة مخصصة للمراجع الأكاديمي فقط.")
        return redirect(role_prof["home_url"])

    spec = get_object_or_404(
        ProgramSpecification.objects.select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        ),
        pk=spec_id,
    )
    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بمراجعة وثيقة برنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:reviewer_dashboard")
    if spec.status == ApprovalStatus.DRAFT and not role_prof["is_manager"]:
        messages.warning(
            request,
            "هذه الوثيقة لا تزال في مرحلة المسودة ولم تُرفع للمراجعة الأكاديمية بعد.",
        )
        return redirect("program_specs:reviewer_dashboard")
    program = spec.academic_program_id
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None

    audit = audit_program_validation_gates(spec)
    review_summary = get_spec_review_summary(spec)
    sections = build_reviewable_sections(spec, review_summary)

    active_sec = (request.GET.get("sec") or "").strip()
    valid_sec_keys = {"all"} | {s["key"] for s in sections}
    if not active_sec or active_sec not in valid_sec_keys:
        active_sec = sections[0]["key"] if sections else "all"

    can_review_now = spec.status in (
        ApprovalStatus.SUBMITTED_TO_HOD,
        ApprovalStatus.UNDER_REVIEW,
    )

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "reviewer",
            "spec": spec,
            "program": program,
            "dept": dept,
            "faculty": faculty,
            "spec_total_credits": spec.compute_total_credit_hours(),
            "audit": audit,
            "review_summary": review_summary,
            "sections": sections,
            "active_sec": active_sec,
            "can_review_now": can_review_now,
            "clarity_choices": ReviewerNote.ClarityChoice.choices,
            "appropriateness_choices": ReviewerNote.AppropriatenessChoice.choices,
            "measurability_choices": ReviewerNote.MeasurabilityChoice.choices,
            "audit_logs": list(
                WorkflowAuditLog.objects.filter(
                    document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                    document_id=spec.pk,
                ).select_related("actor")[:12]
            ),
        }
    )
    return render(request, "program_specs/portal/reviewer_spec_detail.html", context)


@login_required
@require_POST
def api_save_reviewer_note(request, spec_id: int):
    """حفظ تقييم وملاحظة المراجع على أي سجل في التوصيف عبر ContentTypes / GenericForeignKey (AJAX)."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_reviewer"]:
        return JsonResponse({"ok": False, "error": "غير مصرح لك بتقييم المراجعة."}, status=403)

    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    if not can_access_spec(request.user, spec):
        return JsonResponse(
            {"ok": False, "error": "غير مصرح لك بتقييم وثيقة خارج نطاق وحدتك الأكاديمية."},
            status=403,
        )
    if spec.status not in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW):
        return JsonResponse(
            {"ok": False, "error": "الوثيقة ليست في مرحلة المراجعة حالياً."},
            status=403,
        )

    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        data = request.POST.dict()

    try:
        ct_id = int(data.get("content_type_id") or 0)
        obj_id = int(data.get("object_id") or 0)
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "معرّف السجل غير صالح."}, status=400)

    ct, instance, _ = resolve_reviewable_target(spec, ct_id, obj_id)
    if ct is None or instance is None:
        return JsonResponse(
            {"ok": False, "error": "السجل المطلوب لا يتبع هذه الوثيقة أو غير قابل للتقييم."},
            status=404,
        )

    def _clean_choice(val, valid_values):
        s = ("" if val is None else str(val)).strip()
        if not s or s.lower() == "null":
            return None
        return s if s in valid_values else None

    clarity = _clean_choice(data.get("clarity"), {c[0] for c in ReviewerNote.ClarityChoice.choices})
    appropriateness = _clean_choice(
        data.get("appropriateness"), {c[0] for c in ReviewerNote.AppropriatenessChoice.choices}
    )
    measurability = _clean_choice(
        data.get("measurability"), {c[0] for c in ReviewerNote.MeasurabilityChoice.choices}
    )
    note_text = (data.get("note_text") or "").strip()

    with transaction.atomic():
        note, created = ReviewerNote.objects.get_or_create(
            program_specification=spec,
            content_type=ct,
            object_id=obj_id,
            defaults={
                "reviewer": request.user,
                "reviewer_staff": role_prof["staff"],
                "clarity": clarity,
                "appropriateness": appropriateness,
                "measurability": measurability,
                "note_text": note_text,
                "is_resolved": False,
                "created_by": request.user,
                "updated_by": request.user,
            },
        )
        if not created:
            prev_note_text = (note.note_text or "").strip()
            note.reviewer = request.user
            note.reviewer_staff = role_prof["staff"]
            note.clarity = clarity
            note.appropriateness = appropriateness
            note.measurability = measurability
            note.note_text = note_text
            if note.has_negative_criterion or (bool(note_text) and note_text != prev_note_text):
                note.is_resolved = False
                note.resolved_by = None
                note.resolved_at = None
            note.updated_by = request.user
            note.save()

    summary = get_spec_review_summary(spec)
    return JsonResponse(
        {
            "ok": True,
            "note_id": note.pk,
            "clarity": note.clarity,
            "appropriateness": note.appropriateness,
            "measurability": note.measurability,
            "note_text": note.note_text,
            "has_note_text": bool(note.note_text),
            "has_negative": note.has_negative_criterion,
            "has_open_issue": note.has_open_issue,
            "is_resolved": note.is_resolved,
            "total_evaluated": summary["total_evaluated"],
            "open_negative_count": summary["open_negative_count"],
            "open_issues_count": summary["open_issues_count"],
            "resolved_count": summary["resolved_count"],
            "unclear_count": summary["unclear_count"],
            "inappropriate_count": summary["inappropriate_count"],
            "unrealistic_count": summary["unrealistic_count"],
            "with_note_count": summary["with_note_count"],
            "can_approve_review_to_qa": summary["can_approve_review_to_qa"],
        }
    )


@login_required
@require_POST
def reviewer_submit_decision_view(request, spec_id: int):
    """قرار المراجع الأكاديمي: إرجاع للموصّف للتعديل أو تأكيد تمام المراجعة والإحالة لضابط الجودة."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_reviewer"]:
        messages.error(request, "غير مصرح لك باتخاذ قرار المراجعة.")
        return redirect(role_prof["home_url"])

    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك باتخاذ قرار على وثيقة خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:reviewer_dashboard")
    detail_url = reverse("program_specs:reviewer_spec_detail", args=[spec.pk])

    if spec.status not in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW):
        messages.warning(request, "هذه الوثيقة ليست في مرحلة المراجعة حالياً.")
        return redirect(detail_url)

    decision = (request.POST.get("decision") or "").strip()
    decision_notes = (request.POST.get("decision_notes") or "").strip()
    summary = get_spec_review_summary(spec)
    prev_status = spec.status

    if decision == "return_to_specifier":
        if summary["open_issues_count"] == 0 and not decision_notes:
            messages.warning(
                request,
                "يرجى تسجيل ملاحظة على أحد السجلات أو كتابة ملخص سبب الإرجاع قبل إعادة الوثيقة للموصّف.",
            )
            return redirect(detail_url)

        with transaction.atomic():
            spec.status = ApprovalStatus.RETURNED_BY_HOD
            if decision_notes:
                spec.review_notes = decision_notes
            spec.updated_by = request.user
            spec.save(update_fields=["status", "review_notes", "updated_by", "updated"])

            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.RETURNED_BY_HOD,
                action_label="إرجاع التوصيف من المراجع الأكاديمي للموصّف للتعديل",
                notes=decision_notes or f"عدد الملاحظات المفتوحة: {summary['open_issues_count']}",
                created_by=request.user,
                updated_by=request.user,
            )
            _notify_role_actors(
                spec,
                [AcademicStaff.Role.PROGRAM_SPECIFIER],
                sender_staff=role_prof["staff"],
                category=WorkflowNotification.Category.RETURNED,
                title=f"إرجاع وثيقة {spec.academic_program_id.program_code} للتعديل",
                message=decision_notes or f"توجد ({summary['open_issues_count']}) ملاحظات مفتوحة تحتاج معالجة.",
                action_url=reverse("program_specs:wizard_step", args=[spec.pk, 1]),
                actor_user=request.user,
            )

        messages.info(request, "تمت إعادة الوثيقة إلى الموصّف لمعالجة الملاحظات المسجلة.")
        return redirect("program_specs:reviewer_dashboard")

    if decision == "approve_review_to_qa":
        if not summary["can_approve_review_to_qa"]:
            messages.error(
                request,
                f"لا يمكن إحالة الوثيقة لضابط الجودة لوجود ({summary['open_negative_count']}) بند مقيّم بـ (غير واضح / غير مناسب / غير واقعي)؛ يرجى إرجاعها للموصّف أولاً.",
            )
            return redirect(detail_url)

        with transaction.atomic():
            spec.status = ApprovalStatus.SUBMITTED_TO_QA_OFFICER
            if decision_notes:
                spec.review_notes = decision_notes
            spec.updated_by = request.user
            spec.save(update_fields=["status", "review_notes", "updated_by", "updated"])

            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
                action_label="تأكيد تمام المراجعة وإحالة التوصيف لضابط الجودة",
                notes=decision_notes or "تمت المراجعة الأكاديمية الشاملة بنجاح.",
                created_by=request.user,
                updated_by=request.user,
            )
            _notify_role_actors(
                spec,
                [AcademicStaff.Role.QA_OFFICER, AcademicStaff.Role.QA_DEAN],
                sender_staff=role_prof["staff"],
                category=WorkflowNotification.Category.ENDORSEMENT,
                title=f"توصيف جاهز للاعتماد والترحيل: {spec.academic_program_id.program_code}",
                message=decision_notes or "تمت مراجعة الوثيقة وإحالتها لضابط الجودة للاعتماد النهائي.",
                action_url=reverse("program_specs:qa_spec_detail", args=[spec.pk]),
                actor_user=request.user,
            )

        messages.success(request, "تمت المراجعة بنجاح وإحالة الوثيقة إلى ضابط الجودة للاعتماد والترحيل.")
        return redirect("program_specs:reviewer_dashboard")

    return redirect(detail_url)


# ==============================================================================
# 2. بوابة ضابط الجودة (QA Officer Portal — الاعتماد والترحيل التلقائي ➔ academic_structure)
# ==============================================================================


@login_required
def qa_dashboard_view(request):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_qa"]:
        messages.warning(request, "هذه اللوحة مخصصة لضابط الجودة فقط.")
        return redirect(role_prof["home_url"])

    base_qs = (
        get_accessible_specs_qs(request.user)
        .select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        )
        .order_by("-updated", "-pk")
    )

    status_counts = {
        row["status"]: row["cnt"]
        for row in base_qs.values("status").annotate(cnt=Count("pk"))
    }
    pending_qa_total = (
        status_counts.get(ApprovalStatus.SUBMITTED_TO_QA_OFFICER, 0)
        + status_counts.get(ApprovalStatus.SUBMITTED_TO_QA_DEAN, 0)
    )
    approved_total = status_counts.get(ApprovalStatus.APPROVED, 0)
    archived_total = status_counts.get(ApprovalStatus.ARCHIVED, 0)
    in_progress_total = max(
        0, sum(status_counts.values()) - pending_qa_total - approved_total - archived_total
    )

    filtered_qs, filter_ctx = _build_review_dashboard_filters(request, base_qs)
    paginator = Paginator(filtered_qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    page_specs = list(page_obj.object_list)
    metrics_by_spec = build_batched_specs_metrics(page_specs)

    pending_qa_cards = []
    approved_cards = []
    in_progress_cards = []
    archived_cards = []

    for sp in page_specs:
        m = metrics_by_spec.get(sp.pk, {})
        dept = sp.academic_program_id.academic_unit_id if sp.academic_program_id else None
        faculty = dept.parent_unit_id if dept else None
        card = {
            "spec": sp,
            "program": sp.academic_program_id,
            "department": dept,
            "faculty": faculty,
            "audit": m.get("audit", {"summary": {"passed_count": 0, "total_gates": 5, "completion_percent": 0, "is_all_passed": False}}),
            "review": m.get("review_summary", {"total_evaluated": 0, "open_issues_count": 0, "open_negative_count": 0, "resolved_count": 0, "can_approve_review_to_qa": True}),
            "courses_count": m.get("spec_courses_count", 0),
            "credits": m.get("spec_credits", 0),
        }
        if sp.status in (ApprovalStatus.SUBMITTED_TO_QA_OFFICER, ApprovalStatus.SUBMITTED_TO_QA_DEAN):
            pending_qa_cards.append(card)
        elif sp.status == ApprovalStatus.APPROVED:
            approved_cards.append(card)
        elif sp.status == ApprovalStatus.ARCHIVED:
            archived_cards.append(card)
        else:
            in_progress_cards.append(card)

    context = get_ssot_context()
    context.update(filter_ctx)
    context.update(
        {
            "portal_stage": "qa",
            "page_obj": page_obj,
            "pending_qa_cards": pending_qa_cards,
            "approved_cards": approved_cards,
            "in_progress_cards": in_progress_cards,
            "archived_cards": archived_cards,
            "stats": {
                "pending_qa_count": pending_qa_total,
                "approved_count": approved_total,
                "in_progress_count": in_progress_total,
                "archived_count": archived_total,
                "filtered_count": paginator.count,
            },
        }
    )
    return render(request, "program_specs/portal/qa_dashboard.html", context)


@login_required
def qa_spec_detail_view(request, spec_id: int):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_qa"]:
        messages.warning(request, "هذه الصفحة مخصصة لضابط الجودة فقط.")
        return redirect(role_prof["home_url"])

    spec = get_object_or_404(
        ProgramSpecification.objects.select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        ),
        pk=spec_id,
    )
    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بالاطلاع على وثيقة برنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:qa_dashboard")
    program = spec.academic_program_id
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None

    audit = audit_program_validation_gates(spec)
    review_summary = get_spec_review_summary(spec)
    sections = build_reviewable_sections(spec, review_summary)

    can_decide_now = spec.status in (
        ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
        ApprovalStatus.SUBMITTED_TO_QA_DEAN,
    )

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
            "is_landscape": is_land,
            "preview_url": (
                course_specs_url
                if key == "21"
                else f"{reverse('print_program_annexes', args=[spec.pk])}?annex={key}"
            ),
            "docx_url": reverse("export_single_annex", args=[spec.pk, key]),
        }
        for idx, (key, title_ar, title_en, _fn, is_land) in enumerate(ANNEX_CATALOG_META, start=1)
    ]

    # إحصاءات السجلات المُرحَّلة فعلياً إلى academic_structure لهذا البرنامج
    from academic_structure.models import (
        CourseOffering,
        Domain as AcadDomain,
        ProgramObjective,
        ProgramPILOs,
        StudyPlan,
    )

    active_plan = StudyPlan.objects.filter(
        academic_program_id=program, is_active=True
    ).first()
    promoted_snapshot = {
        "objectives": ProgramObjective.objects.filter(academic_program_id=program).count(),
        "pilos": ProgramPILOs.objects.filter(academic_program_id=program).count(),
        "domains": AcadDomain.objects.filter(academic_program_id=program).count(),
        "offerings": CourseOffering.objects.filter(study_plan=active_plan).count() if active_plan else 0,
        "study_plan": active_plan,
    }

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "qa",
            "spec": spec,
            "program": program,
            "dept": dept,
            "faculty": faculty,
            "spec_total_credits": spec.compute_total_credit_hours(),
            "audit": audit,
            "review_summary": review_summary,
            "sections": sections,
            "can_decide_now": can_decide_now,
            "annexes_list": annexes_list,
            "promoted_snapshot": promoted_snapshot,
            "audit_logs": list(
                WorkflowAuditLog.objects.filter(
                    document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                    document_id=spec.pk,
                ).select_related("actor")[:15]
            ),
        }
    )
    return render(request, "program_specs/portal/qa_spec_detail.html", context)


@login_required
@require_POST
def qa_submit_decision_view(request, spec_id: int):
    """قرار ضابط الجودة: اعتماد البرنامج وترحيل البيانات تلقائياً إلى academic_structure، أو الإرجاع للتصحيح."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_qa"]:
        messages.error(request, "غير مصرح لك باتخاذ قرار الاعتماد.")
        return redirect(role_prof["home_url"])

    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك باعتماد وثيقة خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:qa_dashboard")
    detail_url = reverse("program_specs:qa_spec_detail", args=[spec.pk])
    decision = (request.POST.get("decision") or "").strip()
    decision_notes = (request.POST.get("decision_notes") or "").strip()
    prev_status = spec.status

    if decision == "approve_and_promote":
        if spec.status not in (
            ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
            ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ):
            messages.error(
                request,
                "لا يمكن اعتماد الوثيقة في حالتها الحالية؛ الاعتماد متاح فقط للوثائق المحالة من المراجع الأكاديمي إلى ضابط الجودة.",
            )
            return redirect(detail_url)

        audit = audit_program_validation_gates(spec)
        if not audit["summary"]["is_all_passed"]:
            messages.error(
                request,
                f"لا يمكن الاعتماد والترحيل قبل استيفاء جميع معايير الجودة الخمسة ({audit['summary']['passed_count']}/5).",
            )
            return redirect(detail_url)

        rev_summary = get_spec_review_summary(spec)
        if not rev_summary["can_approve_review_to_qa"]:
            messages.error(
                request,
                f"توجد ({rev_summary['open_negative_count']}) ملاحظات سلبية غير معالجة؛ يرجى إرجاع الوثيقة أولاً.",
            )
            return redirect(detail_url)

        with transaction.atomic():
            stats = approve_and_promote_program_specification(spec, actor_user=request.user)

            summary_line = (
                f"ترحيل: {stats['objectives']} هدف، {stats['pilos']} مخرج تعلم، "
                f"{stats['courses']} مقرر، {stats['domains']} مجال، "
                f"{stats['teaching_strategies']}+{stats['assessment_strategies']} استراتيجية، "
                f"{stats['graduate_attributes']} سمة خريج، وخطة دراسية نشطة."
            )
            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.APPROVED,
                action_label="اعتماد البرنامج والترحيل التلقائي إلى الهيكل الأكاديمي",
                notes=f"{decision_notes} — {summary_line}".strip(" —"),
                created_by=request.user,
                updated_by=request.user,
            )
            _notify_role_actors(
                spec,
                [AcademicStaff.Role.PROGRAM_SPECIFIER, AcademicStaff.Role.HEAD_OF_DEPARTMENT],
                sender_staff=role_prof["staff"],
                category=WorkflowNotification.Category.APPROVED,
                title=f"تم اعتماد وترحيل برنامج {spec.academic_program_id.program_code} (v{spec.version_number})",
                message=summary_line,
                action_url=reverse("program_specs:wizard_step", args=[spec.pk, 6]),
                actor_user=request.user,
            )

        messages.success(
            request,
            f"تم اعتماد الإصدار (v{spec.version_number}) وترحيل كافة البيانات تلقائياً إلى الهيكل الأكاديمي — {summary_line}",
        )
        return redirect(detail_url)

    if decision == "return_to_specifier":
        if spec.status not in (
            ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
            ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ):
            messages.error(
                request,
                "لا يمكن إرجاع هذه الوثيقة في حالتها الحالية؛ الإرجاع متاح فقط للوثائق المحالة حالياً لضابط الجودة.",
            )
            return redirect(detail_url)
        if not decision_notes:
            messages.warning(request, "يرجى كتابة سبب الإرجاع للموصّف.")
            return redirect(detail_url)
        with transaction.atomic():
            spec.status = ApprovalStatus.RETURNED_BY_QA_OFFICER
            spec.review_notes = decision_notes
            spec.updated_by = request.user
            spec.save(update_fields=["status", "review_notes", "updated_by", "updated"])

            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.RETURNED_BY_QA_OFFICER,
                action_label="إرجاع التوصيف من ضابط الجودة إلى الموصّف للتصحيح",
                notes=decision_notes,
                created_by=request.user,
                updated_by=request.user,
            )
            _notify_role_actors(
                spec,
                [AcademicStaff.Role.PROGRAM_SPECIFIER],
                sender_staff=role_prof["staff"],
                category=WorkflowNotification.Category.RETURNED,
                title=f"إرجاع من ضابط الجودة: {spec.academic_program_id.program_code}",
                message=decision_notes,
                action_url=reverse("program_specs:wizard_step", args=[spec.pk, 1]),
                actor_user=request.user,
            )
        messages.info(request, "تمت إعادة الوثيقة إلى الموصّف للتصحيح.")
        return redirect("program_specs:qa_dashboard")

    if decision == "return_to_reviewer":
        if spec.status not in (
            ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
            ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ):
            messages.error(
                request,
                "لا يمكن إرجاع هذه الوثيقة في حالتها الحالية؛ الإرجاع متاح فقط للوثائق المحالة حالياً لضابط الجودة.",
            )
            return redirect(detail_url)
        if not decision_notes:
            messages.warning(request, "يرجى كتابة سبب الإرجاع للمراجع الأكاديمي.")
            return redirect(detail_url)
        with transaction.atomic():
            spec.status = ApprovalStatus.SUBMITTED_TO_HOD
            spec.review_notes = decision_notes
            spec.updated_by = request.user
            spec.save(update_fields=["status", "review_notes", "updated_by", "updated"])

            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.SUBMITTED_TO_HOD,
                action_label="إرجاع التوصيف من ضابط الجودة إلى المراجع الأكاديمي",
                notes=decision_notes,
                created_by=request.user,
                updated_by=request.user,
            )
            _notify_role_actors(
                spec,
                [AcademicStaff.Role.HEAD_OF_DEPARTMENT],
                sender_staff=role_prof["staff"],
                category=WorkflowNotification.Category.RETURNED,
                title=f"إعادة مراجعة مطلوبة: {spec.academic_program_id.program_code}",
                message=decision_notes,
                action_url=reverse("program_specs:reviewer_spec_detail", args=[spec.pk]),
                actor_user=request.user,
            )
        messages.info(request, "تمت إعادة الوثيقة إلى المراجع الأكاديمي لإعادة التدقيق.")
        return redirect("program_specs:qa_dashboard")

    return redirect(detail_url)
