"""
الخطوة 6: الحوكمة وسير العمل الرسمي وتجميد الإصدار المعتمد (`program_specs/views_portal/step6_review.py`).
"""

from __future__ import annotations

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse

from core.models import AcademicStaff, ApprovalStatus, WorkflowAuditLog, WorkflowNotification
from core.permissions import can_edit_spec, get_unit_role_recipients, get_user_role_profile
from core.services import (
    approve_and_promote_program_specification,
    validate_program_specification,
)
from program_specs.models import ProgramSpecification
from program_specs.services.workflow_permissions import get_spec_review_summary


def _handle_step6_review_post(request, spec: ProgramSpecification):
    """
    الخطوة 6: الحوكمة وسير العمل الرسمي:
    - الموصّف: يرسل التوصيف للمراجع الأكاديمي (SUBMITTED_TO_HOD) بعد استيفاء البوابات الخمس وإغلاق الملاحظات المفتوحة.
    - ضابط الجودة (أو المدير): يعتمد الإصدار ويرحّل البيانات النهائية تلقائياً إلى academic_structure مع إرسال إشعار الاعتماد.
    - الإصدار المعتمد مجمّد نهائياً (لا يُعاد فتحه كمسودة؛ للتحديث يُنشأ إصدار مستنسخ v+1).
    """
    action = (request.POST.get("action") or "").strip()
    step6_url = reverse("program_specs:wizard_step", args=[spec.pk, 6])
    role_prof = get_user_role_profile(request.user)

    if action == "submit_to_reviewer":
        if not can_edit_spec(request.user, spec):
            messages.warning(request, "الوثيقة مقفلة حالياً أو غير متاحة للإرسال في هذه المرحلة.")
            return redirect(step6_url)

        errors = validate_program_specification(spec)
        if errors:
            messages.error(
                request,
                f"لا يمكن إرسال التوصيف للمراجع قبل استيفاء بوابات الجودة الخمس ({len(errors)}): {' ؛ '.join(errors[:3])}",
            )
            return redirect(step6_url)

        rev_summary = get_spec_review_summary(spec)
        if rev_summary["open_issues_count"] > 0:
            messages.error(
                request,
                f"لا يمكن إعادة إرسال الوثيقة للمراجع قبل معالجة وتأكيد إغلاق كافة الملاحظات المفتوحة ({rev_summary['open_issues_count']}).",
            )
            return redirect(step6_url)

        prev_status = spec.status
        with transaction.atomic():
            spec.status = ApprovalStatus.SUBMITTED_TO_HOD
            spec.updated_by = request.user
            spec.save(update_fields=["status", "updated_by", "updated"])

            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.SUBMITTED_TO_HOD,
                action_label="إرسال وثيقة التوصيف إلى المراجع الأكاديمي",
                notes=f"الإصدار v{spec.version_number} مستوفٍ لبوابات الجودة الخمس وأُرسل للمراجعة.",
                created_by=request.user,
                updated_by=request.user,
            )
            for rec in get_unit_role_recipients(spec, [AcademicStaff.Role.HEAD_OF_DEPARTMENT]):
                WorkflowNotification.objects.create(
                    recipient=rec,
                    sender=role_prof["staff"],
                    program_spec=spec,
                    category=WorkflowNotification.Category.SUBMISSION,
                    title=f"توصيف جاهز للمراجعة: {spec.academic_program_id.program_code} (v{spec.version_number})",
                    message="أنهى الموصّف إعداد وثيقة توصيف البرنامج وأرسلها للمراجعة الأكاديمية.",
                    action_url=reverse("program_specs:reviewer_spec_detail", args=[spec.pk]),
                    created_by=request.user,
                    updated_by=request.user,
                )

        messages.success(
            request,
            "تم إرسال وثيقة التوصيف إلى المراجع الأكاديمي بنجاح؛ الوثيقة مقفلة حالياً لحين انتهاء المراجعة.",
        )
        return redirect(step6_url)

    if action in ("approve_specification", "promote_specification"):
        if not role_prof["can_qa"]:
            messages.error(
                request,
                "اعتماد البرنامج وترحيله إلى الهيكل الأكاديمي من صلاحية ضابط الجودة فقط؛ يرجى إرسال الوثيقة للمراجع الأكاديمي أولاً.",
            )
            return redirect(step6_url)

        if spec.status not in (
            ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
            ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ):
            messages.error(
                request,
                "لا يمكن اعتماد الوثيقة في حالتها الحالية؛ يجب إرسالها للمراجع الأكاديمي وإحالتها إلى ضابط الجودة أولاً.",
            )
            return redirect(step6_url)

        errors = validate_program_specification(spec)
        if errors:
            messages.error(
                request,
                f"لا يمكن اعتماد الإصدار قبل استكمال بوابات الجودة التالية ({len(errors)}): {' ؛ '.join(errors[:3])}",
            )
            return redirect(step6_url)

        rev_summary = get_spec_review_summary(spec)
        if not rev_summary["can_approve_review_to_qa"]:
            messages.error(
                request,
                f"لا يمكن الاعتماد لوجود ({rev_summary['open_negative_count']}) ملاحظات سلبية غير معالجة.",
            )
            return redirect(step6_url)

        prev_status = spec.status
        with transaction.atomic():
            counts = approve_and_promote_program_specification(spec, actor_user=request.user)
            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec),
                actor=role_prof["staff"],
                from_status=prev_status,
                to_status=ApprovalStatus.APPROVED,
                action_label="اعتماد إصدار وثيقة توصيف البرنامج والترحيل التلقائي إلى الهيكل الأكاديمي",
                notes=(
                    f"تم اعتماد وترحيل الإصدار v{spec.version_number} "
                    f"(الأهداف: {counts['objectives']} | المخرجات: {counts['pilos']} | "
                    f"المقررات: {counts['courses']} | خريطة المنهج: {counts['curriculum_cells']})."
                ),
                created_by=request.user,
                updated_by=request.user,
            )
            sender_staff = role_prof["staff"]
            for rec in get_unit_role_recipients(
                spec,
                [AcademicStaff.Role.PROGRAM_SPECIFIER, AcademicStaff.Role.HEAD_OF_DEPARTMENT],
            ):
                if sender_staff and rec.pk == sender_staff.pk:
                    continue
                WorkflowNotification.objects.create(
                    recipient=rec,
                    sender=sender_staff,
                    program_spec=spec,
                    category=WorkflowNotification.Category.APPROVAL,
                    title=f"تم اعتماد ونشر التوصيف: {spec.academic_program_id.program_code} (v{spec.version_number})",
                    message="تم اعتماد إصدار توصيف البرنامج رسمياً وترحيل بياناته إلى السجل الأكاديمي.",
                    action_url=reverse(
                        "academic_structure:program_setup", args=[spec.academic_program_id_id]
                    ),
                    created_by=request.user,
                    updated_by=request.user,
                )
        messages.success(
            request,
            f"تم اعتماد الإصدار (v{spec.version_number}) وترحيل بياناته تلقائياً إلى الهيكل الأكاديمي "
            f"(الأهداف: {counts['objectives']} | المخرجات: {counts['pilos']} | المقررات: {counts['courses']}).",
        )
        return redirect(step6_url)

    if action == "reopen_as_draft":
        messages.error(
            request,
            "الإصدارات المعتمدة والمؤرشفة مجمّدة نهائياً للحفاظ على سلامة السجل الأكاديمي؛ "
            "لإجراء أي تحديث يُرجى إنشاء إصدار تحديث جديد مستنسخ (v+1).",
        )
        return redirect(step6_url)

    return redirect(step6_url)
