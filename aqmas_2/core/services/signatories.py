"""
محرك استخراج أسماء التوقيعات والاعتمادات الحقيقية للوثائق (`core/services/signatories.py`):
يستخدم السلسلة التنظيمية الحقيقية للبرنامج (`program.get_hierarchy_chain()`) لمنع أي تداخل بين الكليات والأقسام.
"""

from __future__ import annotations

from django.db.models import Q

from academic_structure.models import AcademicProgram, AcademicUnit
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile, WorkflowAuditLog
from program_specs.models import ProgramSpecification, ReviewerNote


def _format_actor_display(staff=None, user=None) -> str:
    """تنسيق الاسم الحقيقي للعضو الأكاديمي أو المستخدم دون تكرار الدرجة العلمية."""
    if staff is not None:
        name = (getattr(staff, "full_name", "") or "").strip()
        if name:
            return name
    if user is not None:
        linked_staff = getattr(user, "academic_staff", None)
        if linked_staff is not None and (linked_staff.full_name or "").strip():
            return linked_staff.full_name.strip()
        full = (user.get_full_name() or "").strip()
        if full:
            return full
        return (user.username or "").strip()
    return ""


def resolve_spec_signatories(
    spec: ProgramSpecification | None = None,
    program: AcademicProgram | None = None,
) -> dict:
    """
    استخراج الأسماء والتواريخ الحقيقية لتوقيعات أسفل كافة وثائق التوصيف والملاحق:
    1. الموصّف / فريق الإعداد (من preparation_team / prepared_by + سجل الرفع الفعلي).
    2. المراجع الأكاديمي / رئيس القسم (فقط للوثائق المجتازة للمراجعة الأكاديمية؛ وإلا يُخفى بوضوح).
    3. عميد الكلية (من head_name للكلية الفعلية فقط دون خلط مع رئيس القسم أو كلية أخرى).
    4. المُعتمِد النهائي / ضابط الجودة وعميد مركز الجودة (فقط للوثائق المعتمدة دون تسريب بين الكليات).
    """
    if spec is None and program is not None:
        spec = (
            ProgramSpecification.objects.filter(
                academic_program_id=program,
                status=ApprovalStatus.APPROVED,
            )
            .select_related(
                "academic_program_id",
                "academic_program_id__academic_unit_id",
                "academic_program_id__academic_unit_id__parent_unit_id",
            )
            .order_by("-is_active", "-version_number", "-pk")
            .first()
        )
    if program is None and spec is not None:
        program = spec.academic_program_id

    dept, faculty, _univ = (
        program.get_hierarchy_chain() if program is not None else (None, None, None)
    )
    inst = InstitutionProfile.get_active()

    submitted_actor = ""
    submitted_date = ""
    reviewer_actor = ""
    review_date = ""
    approver_actor = ""
    approval_date = ""

    is_review_endorsed = spec is not None and spec.status in (
        ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
        ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ApprovalStatus.APPROVED,
        ApprovalStatus.ARCHIVED,
    )
    is_spec_approved = spec is not None and spec.status in (
        ApprovalStatus.APPROVED,
        ApprovalStatus.ARCHIVED,
    )

    if spec is not None:
        logs = list(
            WorkflowAuditLog.objects.filter(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
            )
            .select_related("actor", "created_by", "created_by__academic_staff")
            .order_by("-created", "-pk")
        )
        return_statuses = {
            ApprovalStatus.RETURNED_BY_HOD,
            ApprovalStatus.RETURNED_BY_QA_OFFICER,
            ApprovalStatus.RETURNED_BY_QA_DEAN,
        }
        review_cycle_broken = False
        for lg in logs:
            if not submitted_actor and lg.to_status == ApprovalStatus.SUBMITTED_TO_HOD:
                submitted_actor = _format_actor_display(lg.actor, lg.created_by)
                if lg.created:
                    submitted_date = lg.created.strftime("%Y-%m-%d")

            if is_review_endorsed and not reviewer_actor and not review_cycle_broken:
                if lg.to_status in return_statuses:
                    review_cycle_broken = True
                elif lg.to_status in (
                    ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
                    ApprovalStatus.SUBMITTED_TO_QA_DEAN,
                ):
                    reviewer_actor = _format_actor_display(lg.actor, lg.created_by)
                    if lg.created:
                        review_date = lg.created.strftime("%Y-%m-%d")

            if is_spec_approved and not approver_actor and lg.to_status == ApprovalStatus.APPROVED:
                approver_actor = _format_actor_display(lg.actor, lg.created_by)
                if lg.created:
                    approval_date = lg.created.strftime("%Y-%m-%d")

        if is_spec_approved and not approval_date and spec.last_approval_date:
            approval_date = spec.last_approval_date.strftime("%Y-%m-%d")

    # 1. فريق الإعداد / الموصّف الفعلي
    prep_names: list[str] = []
    if spec is not None:
        for m in spec.preparation_team.all():
            nm = _format_actor_display(staff=m)
            if nm and nm not in prep_names:
                prep_names.append(nm)
        if not prep_names and (spec.prepared_by or "").strip():
            for ln in (spec.prepared_by or "").splitlines():
                clean_ln = ln.strip()
                if clean_ln and clean_ln not in prep_names:
                    prep_names.append(clean_ln)
        if submitted_actor and submitted_actor not in prep_names:
            prep_names.append(submitted_actor)
        if not prep_names:
            creator_nm = _format_actor_display(user=spec.created_by)
            if creator_nm:
                prep_names.append(creator_nm)
    if not prep_names and program is not None:
        for sp_st in program.specifiers.all():
            nm = _format_actor_display(staff=sp_st)
            if nm and nm not in prep_names:
                prep_names.append(nm)
    prepared_by_name = "\n".join(prep_names) if prep_names else "—"

    # 2. المراجع الأكاديمي / رئيس القسم الفعلي (يظهر فقط بعد اجتياز المراجعة في الدورة الحالية)
    if is_review_endorsed:
        resolved_reviewer = reviewer_actor
        if not resolved_reviewer and spec is not None:
            rn = (
                ReviewerNote.objects.filter(program_specification=spec)
                .select_related("reviewer_staff", "reviewer", "reviewer__academic_staff")
                .order_by("-updated", "-pk")
                .first()
            )
            if rn:
                resolved_reviewer = _format_actor_display(rn.reviewer_staff, rn.reviewer)
        if not resolved_reviewer:
            for unit_cand in (dept, faculty):
                if unit_cand is None:
                    continue
                hod_staff = (
                    AcademicStaff.objects.filter(
                        role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                        academic_unit=unit_cand,
                        registration_status=AcademicStaff.RegistrationStatus.APPROVED,
                    )
                    .order_by("order", "pk")
                    .first()
                )
                if hod_staff:
                    resolved_reviewer = _format_actor_display(staff=hod_staff)
                    break
        if not resolved_reviewer and dept is not None and (dept.head_name or "").strip():
            resolved_reviewer = dept.head_name.strip()
        if not resolved_reviewer:
            resolved_reviewer = "— (بانتظار المراجعة)"
    else:
        resolved_reviewer = "— (بانتظار المراجعة)"
        review_date = ""

    # 3. عميد الكلية الحقيقي (من head_name للكلية الفعلية فقط — دون خلط مع رئيس القسم أو كلية أخرى)
    resolved_dean = ""
    if faculty is not None and (faculty.head_name or "").strip():
        resolved_dean = faculty.head_name.strip()
    if not resolved_dean:
        resolved_dean = "—"

    # 4. المُعتمِد النهائي (يظهر فقط على الوثائق المعتمدة ودون أي سحب عشوائي من كليات أخرى)
    if is_spec_approved:
        resolved_approver = approver_actor
        if not resolved_approver:
            for unit_cand in (dept, faculty):
                if unit_cand is None:
                    continue
                qa_unit_staff = (
                    AcademicStaff.objects.filter(
                        role=AcademicStaff.Role.QA_OFFICER,
                        academic_unit=unit_cand,
                        registration_status=AcademicStaff.RegistrationStatus.APPROVED,
                    )
                    .order_by("order", "pk")
                    .first()
                )
                if qa_unit_staff:
                    resolved_approver = _format_actor_display(staff=qa_unit_staff)
                    break
        if not resolved_approver and inst is not None and (inst.qa_dean_name or "").strip():
            resolved_approver = inst.qa_dean_name.strip()
        if not resolved_approver:
            central_qa = (
                AcademicStaff.objects.filter(
                    role__in=[AcademicStaff.Role.QA_OFFICER, AcademicStaff.Role.QA_DEAN],
                    registration_status=AcademicStaff.RegistrationStatus.APPROVED,
                )
                .filter(
                    Q(academic_unit__isnull=True)
                    | Q(academic_unit__unit_type_2=AcademicUnit.UnitType2.UNIVERSITY)
                )
                .order_by("order", "pk")
                .first()
            )
            if central_qa:
                resolved_approver = _format_actor_display(staff=central_qa)
        if not resolved_approver:
            resolved_approver = "— (بانتظار الاعتماد)"
    else:
        resolved_approver = "— (بانتظار الاعتماد)"
        approval_date = ""

    return {
        "signature_prepared_by": prepared_by_name,
        "prepared_by_names": prep_names,
        "specifier_name": submitted_actor or (prep_names[0] if prep_names else "—"),
        "reviewer_name": resolved_reviewer,
        "department_head_name": resolved_reviewer,
        "faculty_dean_name": resolved_dean,
        "approver_name": resolved_approver,
        "qa_dean_name": resolved_approver,
        "submitted_date": submitted_date,
        "review_date": review_date,
        "approval_date": approval_date,
    }
