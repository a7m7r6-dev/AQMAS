from django.urls import reverse
from core.models import AcademicStaff
from core.permissions import get_actor_home_url_name


def aqmas_user_context(request):
    """
    يوفر الكائن الأكاديمي `current_staff` ورابط بوابته المعزولة `actor_home_url` لجميع القوالب تلقائياً.
    """
    current_staff = None
    actor_home_url = "/"
    if getattr(request, "user", None) and request.user.is_authenticated:
        current_staff = (
            AcademicStaff.objects.select_related("academic_unit")
            .filter(user=request.user)
            .first()
        )
        try:
            home_name = get_actor_home_url_name(request.user)
            actor_home_url = reverse(home_name)
        except Exception:
            actor_home_url = "/"
    return {
        "current_staff": current_staff,
        "actor_home_url": actor_home_url,
    }

