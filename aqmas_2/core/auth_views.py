"""
واجهات تسجيل الدخول والخروج الرسمية الموحدة بهوية المؤسسة (SSOT).
"""

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.context_processors import get_ssot_context
from core.models import WorkflowNotification
from core.permissions import get_user_role_profile


def _default_home_for_user(user) -> str:
    try:
        return get_user_role_profile(user)["home_url"]
    except Exception:
        return reverse("program_specs:dashboard")


def aqmas_login_view(request):
    """شاشة تسجيل دخول أكاديمية عربية مبسطة تحمل هوية الجامعة المركزية."""
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if next_url and not url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = ""

    if request.user.is_authenticated:
        return redirect(next_url or _default_home_for_user(request.user))

    error_message = ""
    username_val = ""

    if request.method == "POST":
        username_val = (request.POST.get("username") or "").strip()
        password_val = request.POST.get("password") or ""
        if not username_val or not password_val:
            error_message = "يرجى إدخال اسم المستخدم وكلمة المرور."
        else:
            user = authenticate(request, username=username_val, password=password_val)
            if user is not None and user.is_active:
                login(request, user)
                return redirect(next_url or _default_home_for_user(user))
            error_message = "بيانات الدخول غير صحيحة، يرجى التأكد من اسم المستخدم وكلمة المرور."

    context = get_ssot_context()
    context.update(
        {
            "error_message": error_message,
            "username_val": username_val,
            "next": next_url,
        }
    )
    return render(request, "core/login.html", context)


@require_POST
def aqmas_logout_view(request):
    """تسجيل الخروج الآمن عبر POST فقط والعودة لشاشة الدخول الرسمية."""
    logout(request)
    return redirect("aqmas_login")


@login_required
def notification_read_redirect_view(request, notif_id: int):
    """تعليم إشعار المستخدم الحالي كمقروء عند الضغط عليه ثم توجيهه إلى رابط الإجراء."""
    role_prof = get_user_role_profile(request.user)
    fallback_url = role_prof["home_url"]
    staff = role_prof.get("staff")
    if staff is None:
        return redirect(fallback_url)

    notif = WorkflowNotification.objects.filter(pk=notif_id, recipient=staff).first()
    if notif is None:
        return redirect(fallback_url)

    notif.mark_read()
    target_url = (notif.action_url or "").strip()
    if target_url and url_has_allowed_host_and_scheme(
        url=target_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(target_url)
    return redirect(fallback_url)
