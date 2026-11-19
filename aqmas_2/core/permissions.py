from functools import wraps
from django.shortcuts import redirect, render
from django.urls import reverse

from core.models import AcademicStaff, InstitutionProfile, WorkflowAuditLog

ROLE_HOME_URL_NAMES = {
    AcademicStaff.Role.COURSE_INSTRUCTOR: "actor_instructor_home",
    AcademicStaff.Role.PROGRAM_SPECIFIER: "actor_specifier_home",
    AcademicStaff.Role.HEAD_OF_DEPARTMENT: "actor_hod_home",
    AcademicStaff.Role.QA_OFFICER: "actor_qa_officer_home",
    AcademicStaff.Role.QA_DEAN: "actor_qa_dean_home",
}


def is_system_initialized() -> bool:
    inst = InstitutionProfile.get_active()
    return bool(inst and inst.is_initialized)


def get_actor_home_url_name(user) -> str:
    """إرجاع اسم المسار الرئيسي المعزول الخاص بدور المستخدم الحالي."""
    if not user or not user.is_authenticated:
        return "aqmas_login"
    staff = getattr(user, "academic_staff", None)
    initialized = is_system_initialized()

    if getattr(user, "is_superuser", False):
        if not initialized:
            return "qa_dean_system_setup"
        if staff and staff.role in ROLE_HOME_URL_NAMES:
            return ROLE_HOME_URL_NAMES[staff.role]
        return "qa_dean_system_setup"

    if staff:
        if staff.registration_status != AcademicStaff.RegistrationStatus.APPROVED:
            return "pending_registration_status"
        if staff.role == AcademicStaff.Role.QA_DEAN and not initialized:
            return "qa_dean_system_setup"
        if staff.role in ROLE_HOME_URL_NAMES:
            return ROLE_HOME_URL_NAMES[staff.role]
    return "aqmas_login"


def role_required(*allowed_roles, allow_before_init: bool = False):
    """
    حارس صلاحيات صارم (Strict RBAC Guard):
    1. يمنع غير المسجلين ويوجههم لصفحة تسجيل الدخول (/login/).
    2. يفرض حارس التهيئة المؤسسية الأولى (SSOT First-Run Guard) قبل إتاحة بقية البوابات.
    3. يمنع أصحاب الحسابات المعلقة/المرفوضة ويوجههم لصفحة متابعة حالة الطلب الأكاديمي.
    4. يعزل كل مستخدم داخل بوابته ومساراته الخاصة؛ وأي محاولة لدخول مسار يخص دوراً آخر
       تُرفض بكود HTTP 403 Forbidden مع توجيه واضح لبوابته الأصلية.
    """

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                login_url = reverse("aqmas_login")
                return redirect(f"{login_url}?next={request.path}")

            staff = getattr(request.user, "academic_staff", None)

            # التحقق من حالة الاعتماد الأكاديمي
            if (
                staff
                and staff.registration_status != AcademicStaff.RegistrationStatus.APPROVED
                and not request.user.is_superuser
            ):
                return redirect("pending_registration_status")

            user_role = staff.role if staff else None

            if allowed_roles and user_role not in allowed_roles and not request.user.is_superuser:
                home_url_name = get_actor_home_url_name(request.user)
                return render(
                    request,
                    "core/403_forbidden.html",
                    {
                        "staff": staff,
                        "allowed_roles": allowed_roles,
                        "actor_home_url": reverse(home_url_name),
                    },
                    status=403,
                )

            if not allow_before_init and not is_system_initialized():
                if request.user.is_superuser or user_role == AcademicStaff.Role.QA_DEAN:
                    return redirect("qa_dean_system_setup")
                return render(
                    request,
                    "core/system_not_initialized.html",
                    {"staff": staff},
                    status=403,
                )

            return view_func(request, *args, **kwargs)

        return _wrapped_view

    return decorator


def record_workflow_transition(
    *,
    doc_type: str,
    doc_id: int,
    doc_title: str,
    actor: AcademicStaff | None,
    from_status: str,
    to_status: str,
    action_label: str,
    notes: str = "",
) -> WorkflowAuditLog:
    """تسجيل انتقال الوثيقة في سجل التدقيق والتتبع (WorkflowAuditLog)."""
    return WorkflowAuditLog.objects.create(
        document_type=doc_type,
        document_id=doc_id,
        document_title=doc_title,
        actor=actor,
        from_status=from_status,
        to_status=to_status,
        action_label=action_label,
        notes=notes,
        created_by=actor.user if (actor and actor.user) else None,
    )

