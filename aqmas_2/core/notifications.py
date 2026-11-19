"""
محرك الإشعارات والتواصل المنظم بين الفاعلين الأربعة (app1 & app2):
- المدير المؤسسي (qa_dean)
- موصّف البرنامج (program_specifier)
- المراجع الأكاديمي (head_of_department)
- ضابط الجودة (qa_officer)
"""

from __future__ import annotations

from django.db.models import Q
from django.urls import reverse

from app1.models import AcademicProgram, AcademicUnit
from core.models import AcademicStaff, ProgramReviewNote, WorkflowNotification


ACTIVE_STAGE_ROLES = (
    AcademicStaff.Role.QA_DEAN,
    AcademicStaff.Role.PROGRAM_SPECIFIER,
    AcademicStaff.Role.HEAD_OF_DEPARTMENT,
    AcademicStaff.Role.QA_OFFICER,
)


def _get_ancestor_unit_ids(unit: AcademicUnit | None) -> set[int]:
    """استرجاع معرّف الوحدة وكل الوحدات الأعلى منها (القسم ➔ الكلية ➔ الجامعة)."""
    ids: set[int] = set()
    curr = unit
    visited: set[int] = set()
    while curr and curr.pk not in visited:
        visited.add(curr.pk)
        ids.add(curr.pk)
        curr = curr.parent_unit_id
    return ids


def find_program_stakeholders(
    program: AcademicProgram | None,
    *,
    roles: tuple[str, ...] | list[str] = ACTIVE_STAGE_ROLES,
    exclude_staff: AcademicStaff | None = None,
) -> list[AcademicStaff]:
    """
    تحديد الكوادر المختصة ببرنامج أكاديمي معيّن وفق التسلسل الهرمي (البرنامج ➔ القسم ➔ الكلية ➔ الجامعة).
    """
    if not program or not roles:
        return []

    ancestor_ids = _get_ancestor_unit_ids(program.academic_unit_id)
    base_qs = AcademicStaff.objects.filter(
        registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        user__is_active=True,
        role__in=roles,
    ).select_related("user", "academic_unit")

    if exclude_staff and exclude_staff.pk:
        base_qs = base_qs.exclude(pk=exclude_staff.pk)

    matched: list[AcademicStaff] = []
    seen: set[int] = set()

    for member in base_qs.prefetch_related("assigned_programs"):
        if member.pk in seen:
            continue
        in_scope = False
        if member.role == AcademicStaff.Role.QA_DEAN:
            in_scope = True
        elif member.role == AcademicStaff.Role.PROGRAM_SPECIFIER:
            assigned_ids = {p.pk for p in member.assigned_programs.all()}
            if assigned_ids:
                in_scope = program.pk in assigned_ids
            elif member.academic_unit_id and member.academic_unit_id in ancestor_ids:
                in_scope = True
        elif member.role in (AcademicStaff.Role.HEAD_OF_DEPARTMENT, AcademicStaff.Role.QA_OFFICER):
            assigned_ids = {p.pk for p in member.assigned_programs.all()}
            if program.pk in assigned_ids:
                in_scope = True
            elif member.academic_unit_id and member.academic_unit_id in ancestor_ids:
                in_scope = True
            elif not member.academic_unit_id and member.role == AcademicStaff.Role.QA_OFFICER:
                in_scope = True

        if in_scope:
            seen.add(member.pk)
            matched.append(member)

    return matched


def notify_staff_members(
    recipients: list[AcademicStaff],
    *,
    sender: AcademicStaff | None = None,
    program_spec=None,
    category: str = WorkflowNotification.Category.NOTE,
    title: str,
    message: str,
    action_url: str = "",
) -> list[WorkflowNotification]:
    """إنشاء إشعارات رسمية لقائمة من الكوادر دفعة واحدة بدون تكرار أو إرسال ذاتي."""
    seen: set[int] = set()
    sender_id = sender.pk if sender else None
    created_by_user = sender.user if (sender and sender.user_id) else None

    notifications = []
    for rec in recipients:
        if not rec or not rec.pk or rec.pk == sender_id or rec.pk in seen:
            continue
        seen.add(rec.pk)
        notifications.append(
            WorkflowNotification(
                recipient=rec,
                sender=sender,
                program_spec=program_spec,
                category=category,
                title=title[:200],
                message=message,
                action_url=action_url[:300],
                created_by=created_by_user,
                updated_by=created_by_user,
            )
        )
    if notifications:
        return list(WorkflowNotification.objects.bulk_create(notifications))
    return []


def notify_program_workflow_event(
    *,
    spec,
    sender: AcademicStaff | None,
    event: str,
    notes: str = "",
) -> list[WorkflowNotification]:
    """
    إرسال إشعارات آلية دقيقة عند كل انتقال في مسار الاعتماد (app1 & app2):
    - submit_to_hod      -> إشعار المراجع الأكاديمي (+ نسخة متابعة للمدير إن وجد)
    - endorse_to_qa      -> إشعار ضابط الجودة + الموصّف
    - return_by_hod      -> إشعار الموصّف بملاحظات الإرجاع
    - return_by_qa       -> إشعار الموصّف والمراجع بملاحظات الإرجاع
    - final_approve      -> إشعار الموصّف والمراجع والمدير بالاعتماد النهائي
    - reopen_for_revision -> إشعار الموصّف والمراجع بإعادة فتح التحديث
    """
    program = spec.academic_program_id
    prog_label = f"{program.program_name} ({program.program_code}) — v{spec.version_number}"
    workspace_step6 = f"{reverse('program_workspace', args=[spec.pk])}?step=6"
    workspace_step1 = f"{reverse('program_workspace', args=[spec.pk])}?step=1"
    note_suffix = f"\nالملاحظة: {notes}" if notes else ""

    if event == "submit_to_hod":
        reviewers = find_program_stakeholders(
            program, roles=(AcademicStaff.Role.HEAD_OF_DEPARTMENT,), exclude_staff=sender
        )
        return notify_staff_members(
            reviewers,
            sender=sender,
            program_spec=spec,
            category=WorkflowNotification.Category.SUBMISSION,
            title=f"وثيقة برنامج جديدة بانتظار مراجعتك: {program.program_code}",
            message=f"قام الموصّف برفع وثيقة {prog_label} للمراجعة الأكاديمية.{note_suffix}",
            action_url=workspace_step6,
        )

    if event == "endorse_to_qa":
        qa_officers = find_program_stakeholders(
            program, roles=(AcademicStaff.Role.QA_OFFICER,), exclude_staff=sender
        )
        descriptors = find_program_stakeholders(
            program, roles=(AcademicStaff.Role.PROGRAM_SPECIFIER,), exclude_staff=sender
        )
        res = notify_staff_members(
            qa_officers,
            sender=sender,
            program_spec=spec,
            category=WorkflowNotification.Category.ENDORSEMENT,
            title=f"وثيقة محالة للاعتماد النهائي: {program.program_code}",
            message=f"أنهى المراجع الأكاديمي مراجعة {prog_label} وأحالها إليك للاعتماد النهائي.{note_suffix}",
            action_url=workspace_step6,
        )
        res += notify_staff_members(
            descriptors,
            sender=sender,
            program_spec=spec,
            category=WorkflowNotification.Category.ENDORSEMENT,
            title=f"تم تأييد وثيقة {program.program_code} وإحالتها لضابط الجودة",
            message=f"أحيلت وثيقة {prog_label} من المراجع إلى ضابط الجودة للاعتماد النهائي.{note_suffix}",
            action_url=workspace_step6,
        )
        return res

    if event == "return_by_hod":
        descriptors = find_program_stakeholders(
            program, roles=(AcademicStaff.Role.PROGRAM_SPECIFIER,), exclude_staff=sender
        )
        return notify_staff_members(
            descriptors,
            sender=sender,
            program_spec=spec,
            category=WorkflowNotification.Category.RETURNED,
            title=f"إرجاع وثيقة {program.program_code} من المراجع للتعديل",
            message=f"أعاد المراجع الأكاديمي وثيقة {prog_label} لاستيفاء الملاحظات المطلوبة.{note_suffix}",
            action_url=workspace_step1,
        )

    if event == "return_by_qa":
        targets = find_program_stakeholders(
            program,
            roles=(AcademicStaff.Role.PROGRAM_SPECIFIER, AcademicStaff.Role.HEAD_OF_DEPARTMENT),
            exclude_staff=sender,
        )
        return notify_staff_members(
            targets,
            sender=sender,
            program_spec=spec,
            category=WorkflowNotification.Category.RETURNED,
            title=f"إرجاع وثيقة {program.program_code} من ضابط الجودة للتصحيح",
            message=f"أعاد ضابط الجودة وثيقة {prog_label} للموصّف لاستيفاء ملاحظات الجودة.{note_suffix}",
            action_url=workspace_step1,
        )

    if event == "final_approve":
        targets = find_program_stakeholders(
            program,
            roles=(
                AcademicStaff.Role.PROGRAM_SPECIFIER,
                AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                AcademicStaff.Role.QA_DEAN,
            ),
            exclude_staff=sender,
        )
        return notify_staff_members(
            targets,
            sender=sender,
            program_spec=spec,
            category=WorkflowNotification.Category.APPROVED,
            title=f"اعتماد نهائي لوثيقة البرنامج: {program.program_code}",
            message=f"اعتمد ضابط الجودة وثيقة {prog_label} نهائياً وتمت ترقية خريطة المنهج.{note_suffix}",
            action_url=workspace_step6,
        )

    if event == "reopen_for_revision":
        targets = find_program_stakeholders(
            program,
            roles=(AcademicStaff.Role.PROGRAM_SPECIFIER, AcademicStaff.Role.HEAD_OF_DEPARTMENT),
            exclude_staff=sender,
        )
        return notify_staff_members(
            targets,
            sender=sender,
            program_spec=spec,
            category=WorkflowNotification.Category.REOPENED,
            title=f"فتح دورة تحديث لوثيقة {program.program_code}",
            message=f"فتح ضابط الجودة وثيقة {prog_label} كمسودة لتحديثها وإعادة رفعها.{note_suffix}",
            action_url=workspace_step1,
        )

    return []


def post_program_review_note(
    *,
    spec,
    author: AcademicStaff | None,
    note_text: str,
    section: str = ProgramReviewNote.SectionTag.GENERAL,
    target_role: str = "",
) -> ProgramReviewNote:
    """
    حفظ ملاحظة في سجل التواصل الرسمي للوثيقة وإرسال إشعارات فورية للأطراف المعنية.
    """
    if section not in ProgramReviewNote.SectionTag.values:
        section = ProgramReviewNote.SectionTag.GENERAL

    note = ProgramReviewNote.objects.create(
        program_spec=spec,
        author=author,
        target_role=target_role,
        section=section,
        note_text=note_text.strip(),
        created_by=author.user if (author and author.user_id) else None,
        updated_by=author.user if (author and author.user_id) else None,
    )

    program = spec.academic_program_id
    if target_role and target_role in ACTIVE_STAGE_ROLES:
        notify_roles: tuple[str, ...] = (target_role,)
    else:
        notify_roles = ACTIVE_STAGE_ROLES

    recipients = find_program_stakeholders(
        program, roles=notify_roles, exclude_staff=author
    )
    author_name = author.full_name if author else "النظام"
    author_role = author.get_role_display() if author else ""
    step_num = section.replace("step_", "") if section.startswith("step_") else "6"
    action_url = f"{reverse('program_workspace', args=[spec.pk])}?step={step_num}#review-notes-panel"

    notify_staff_members(
        recipients,
        sender=author,
        program_spec=spec,
        category=WorkflowNotification.Category.NOTE,
        title=f"ملاحظة جديدة على {program.program_code} ({note.get_section_display()})",
        message=f"من {author_name} ({author_role}):\n{note.note_text}",
        action_url=action_url,
    )
    return note


def get_pending_action_count(staff: AcademicStaff | None) -> int:
    """عدد الوثائق التي تنتظر إجراءً مباشراً من المستخدم الحالي."""
    if not staff:
        return 0
    from app2.models import ProgramSpecification
    from core.hierarchy import get_actor_scope
    from core.models import ApprovalStatus

    scope = get_actor_scope(staff)
    qs = ProgramSpecification.objects.all()
    if not scope["is_unrestricted"]:
        qs = qs.filter(academic_program_id__in=scope["allowed_programs_qs"])

    if staff.role == AcademicStaff.Role.HEAD_OF_DEPARTMENT:
        return qs.filter(status__in=(ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW)).count()
    if staff.role == AcademicStaff.Role.QA_OFFICER:
        return qs.filter(status__in=(ApprovalStatus.SUBMITTED_TO_QA_OFFICER, ApprovalStatus.SUBMITTED_TO_QA_DEAN)).count()
    if staff.role == AcademicStaff.Role.PROGRAM_SPECIFIER:
        return qs.filter(
            status__in=(
                ApprovalStatus.RETURNED_BY_HOD,
                ApprovalStatus.RETURNED_BY_QA_OFFICER,
                ApprovalStatus.RETURNED_BY_QA_DEAN,
                ApprovalStatus.RETURNED,
            )
        ).count()
    return 0
