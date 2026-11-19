from django.urls import reverse
from core.models import AcademicStaff, InstitutionProfile, WorkflowNotification
from core.notifications import get_pending_action_count
from core.permissions import get_actor_home_url_name


def resolve_active_university(staff=None):
    """استرجاع كائن الجامعة الفعلية من قاعدة البيانات وفق مصدر الحقيقة الواحد (SSOT)."""
    try:
        from app1.models import AcademicUnit

        unit = staff.academic_unit if staff and getattr(staff, "academic_unit_id", None) else None
        visited = set()
        while unit and unit.pk not in visited:
            visited.add(unit.pk)
            if unit.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY:
                return unit
            unit = unit.parent_unit_id

        inst = InstitutionProfile.get_active()
        if inst and inst.root_university_id:
            return inst.root_university

        return (
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY)
            .order_by("order", "pk")
            .first()
        )
    except Exception:
        return None


def aqmas_user_context(request):
    """
    يوفر الكائن الأكاديمي `current_staff` وبيانات الهوية المؤسسية المركزية `institution` لجميع القوالب.
    """
    current_staff = None
    actor_home_url = "/"
    if getattr(request, "user", None) and request.user.is_authenticated:
        current_staff = (
            AcademicStaff.objects.select_related("academic_unit")
            .filter(user=request.user)
            .first()
        )
        if not current_staff and getattr(request.user, "is_superuser", False):
            try:
                from app1.models import AcademicUnit
                inst_tmp = InstitutionProfile.get_active()
                root_u = inst_tmp.root_university if (inst_tmp and inst_tmp.root_university_id) else (
                    AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY).first()
                )
                current_staff, _ = AcademicStaff.objects.get_or_create(
                    user=request.user,
                    defaults={
                        "full_name": request.user.get_full_name() or request.user.username,
                        "role": AcademicStaff.Role.QA_DEAN,
                        "academic_unit": root_u,
                        "registration_status": AcademicStaff.RegistrationStatus.APPROVED,
                    },
                )
            except Exception:
                current_staff = None
        try:
            home_name = get_actor_home_url_name(request.user)
            actor_home_url = reverse(home_name)
        except Exception:
            actor_home_url = "/"

    aqmas_university = resolve_active_university(current_staff)
    institution = InstitutionProfile.get_active() or InstitutionProfile(
        university_name_ar=aqmas_university.arabic_name if aqmas_university else "",
        university_name_en=aqmas_university.english_name if aqmas_university else "",
        active_academic_year="2025/2026",
    )

    uni_name_ar = institution.university_name_ar if institution else ""
    if not uni_name_ar and aqmas_university:
        uni_name_ar = aqmas_university.arabic_name

    uni_name_en = institution.university_name_en if institution else ""
    if not uni_name_en and aqmas_university:
        uni_name_en = aqmas_university.english_name

    qa_center_ar = institution.qa_center_name_ar if (institution and institution.qa_center_name_ar) else "مركز التطوير وضمان الجودة"
    uni_logo_url = institution.university_logo.url if (institution and institution.university_logo) else ""
    ministry_logo_url = institution.ministry_logo.url if (institution and institution.ministry_logo) else ""

    unread_notifications_count = 0
    recent_notifications = []
    pending_action_count = 0
    actor_base_template = "layouts/base_app.html"

    if current_staff:
        role_base_map = {
            AcademicStaff.Role.QA_DEAN: "actors/qa_dean/base_qa_dean.html",
            AcademicStaff.Role.PROGRAM_SPECIFIER: "actors/specifier/base_specifier.html",
            AcademicStaff.Role.HEAD_OF_DEPARTMENT: "actors/hod/base_hod.html",
            AcademicStaff.Role.QA_OFFICER: "actors/qa_officer/base_qa_officer.html",
            AcademicStaff.Role.COURSE_INSTRUCTOR: "actors/instructor/base_instructor.html",
        }
        actor_base_template = role_base_map.get(current_staff.role, "layouts/base_app.html")
        try:
            unread_notifications_count = WorkflowNotification.objects.filter(
                recipient=current_staff, is_read=False
            ).count()
            recent_notifications = list(
                WorkflowNotification.objects.filter(recipient=current_staff)
                .select_related("sender", "program_spec__academic_program_id")[:6]
            )
            pending_action_count = get_pending_action_count(current_staff)
        except Exception:
            unread_notifications_count = 0
            recent_notifications = []
            pending_action_count = 0

    return {
        "current_staff": current_staff,
        "actor_home_url": actor_home_url,
        "actor_base_template": actor_base_template,
        "institution": institution,
        "aqmas_university": aqmas_university,
        "aqmas_university_name": uni_name_ar,
        "aqmas_university_name_en": uni_name_en,
        "aqmas_qa_center_name": qa_center_ar,
        "aqmas_university_logo_url": uni_logo_url,
        "aqmas_ministry_logo_url": ministry_logo_url,
        "system_is_initialized": bool(institution and institution.is_initialized),
        "unread_notifications_count": unread_notifications_count,
        "recent_notifications": recent_notifications,
        "pending_action_count": pending_action_count,
    }

