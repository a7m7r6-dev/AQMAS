import base64
import mimetypes
from pathlib import Path

from django.conf import settings
from django.urls import reverse

from core.models import InstitutionProfile

STATIC_VER = "20261208"


def resolve_active_university():
    """استرجاع كائن الجامعة الفعلية من قاعدة البيانات وفق مصدر الحقيقة الواحد (SSOT)."""
    try:
        from academic_structure.models import AcademicUnit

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


def _encode_file_as_data_uri(file_path: Path | None) -> str:
    """ترميز ملف صورة محلي إلى Data URI بصيغة Base64 ليعمل في المتصفح وWeasyPrint معاً."""
    if not file_path or not file_path.exists() or not file_path.is_file():
        return ""
    try:
        mime_type, _ = mimetypes.guess_type(str(file_path))
        mime_type = mime_type or "image/png"
        encoded = base64.b64encode(file_path.read_bytes()).decode("ascii")
        return f"data:{mime_type};base64,{encoded}"
    except Exception:
        return ""


def _safe_file_url(file_field) -> str:
    """استخراج الرابط النسبي الصحيح للملف المرفوع مع ضمان بدئه بـ / ليعمل من أي مسار فرعي."""
    if not file_field:
        return ""
    try:
        url = file_field.url
        if not url:
            return ""
        if not url.startswith(("/", "http://", "https://", "data:")):
            return f"/{url}"
        return url
    except Exception:
        return ""


def _encode_field_or_fallback_b64(file_field, fallback_path: Path | None) -> str:
    """
    ترميز الشعار المرفوع في InstitutionProfile إلى Base64،
    مع الرجوع للشعار الافتراضي فقط في حال عدم رفع شعار في الإعدادات المركزية.
    """
    if file_field:
        try:
            cand = Path(file_field.path)
            if cand.is_file():
                return _encode_file_as_data_uri(cand)
        except Exception:
            pass

        try:
            file_field.open("rb")
            try:
                raw = file_field.read()
            finally:
                file_field.close()
            if raw:
                mime_type, _ = mimetypes.guess_type(getattr(file_field, "name", "") or "")
                mime_type = mime_type or "image/png"
                encoded = base64.b64encode(raw).decode("ascii")
                return f"data:{mime_type};base64,{encoded}"
        except Exception:
            pass

        return ""

    return _encode_file_as_data_uri(fallback_path)


def get_ssot_context() -> dict:
    """
    دالة مساعدة مركزية عامة تُرجع قاموس الهوية المؤسسية الموحدة (SSOT) كاملاً.
    قابلة للاستدعاء المباشر من أي View أو خدمة توليد PDF / Word / Excel بدون الحاجة لكائن request،
    وتمنح الأولوية القصوى دائماً لحقول InstitutionProfile.get_active().
    """
    try:
        admin_home_url = reverse("admin:index")
    except Exception:
        admin_home_url = "/admin/"

    aqmas_university = resolve_active_university()
    inst = InstitutionProfile.get_active()
    institution = inst or InstitutionProfile(
        university_name_ar=aqmas_university.arabic_name if aqmas_university else "",
        university_name_en=aqmas_university.english_name if aqmas_university else "",
        active_academic_year="2025/2026",
    )

    ssot_country_ar = (
        (institution.country_name_ar or "").strip()
        if institution
        else ""
    ) or "الجمهورية اليمنية"
    ssot_country_en = (
        (institution.country_name_en or "").strip()
        if institution
        else ""
    ) or "Republic of Yemen"

    ssot_ministry_ar = (
        (institution.ministry_name_ar or "").strip()
        if institution
        else ""
    ) or "وزارة التعليم العالي والبحث العلمي"
    ssot_ministry_en = (
        (institution.ministry_name_en or "").strip()
        if institution
        else ""
    ) or "Ministry of Higher Education & Scientific Research"

    ssot_university_ar = (institution.university_name_ar or "").strip() if institution else ""
    if not ssot_university_ar and institution and institution.root_university_id and institution.root_university:
        ssot_university_ar = (institution.root_university.arabic_name or "").strip()
    if not ssot_university_ar and aqmas_university:
        ssot_university_ar = (aqmas_university.arabic_name or "").strip()

    ssot_university_en = (institution.university_name_en or "").strip() if institution else ""
    if not ssot_university_en and institution and institution.root_university_id and institution.root_university:
        ssot_university_en = (institution.root_university.english_name or "").strip()
    if not ssot_university_en and aqmas_university:
        ssot_university_en = (aqmas_university.english_name or "").strip()

    ssot_qa_center_ar = (
        (institution.qa_center_name_ar or "").strip()
        if institution
        else ""
    ) or "مركز التطوير وضمان الجودة"
    ssot_qa_center_en = (
        (institution.qa_center_name_en or "").strip()
        if institution
        else ""
    ) or "Development and Quality Assurance Center"

    ssot_council_ar = (
        (institution.accreditation_council_ar or "").strip()
        if institution
        else ""
    ) or "مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)"
    ssot_council_en = (
        (institution.accreditation_council_en or "").strip()
        if institution
        else ""
    ) or "Council for Accreditation & Quality Assurance"

    ssot_campus_address = (institution.campus_address or "").strip() if institution else ""
    ssot_official_phone = (institution.official_phone or "").strip() if institution else ""
    ssot_website_url = (institution.website_url or "").strip() if institution else ""
    ssot_email_domain = (institution.email_domain or "").strip() if institution else ""
    ssot_active_academic_year = (institution.active_academic_year or "").strip() if institution else ""

    uni_logo_field = institution.university_logo if institution else None
    ministry_logo_field = institution.ministry_logo if institution else None

    uni_logo_url = _safe_file_url(uni_logo_field)
    ministry_logo_url = _safe_file_url(ministry_logo_field)

    static_images_dir = Path(settings.BASE_DIR) / "static" / "images"
    default_logo = static_images_dir / "al_yemenia.png"
    default_callig = static_images_dir / "republic_calligraphy.jpg"

    ssot_logo_b64 = _encode_field_or_fallback_b64(uni_logo_field, default_logo)
    callig_fallback = None if (institution and institution.pk) else default_callig
    ssot_calligraphy_b64 = _encode_field_or_fallback_b64(ministry_logo_field, callig_fallback)

    return {
        # المفاتيح الرسمية الموحدة للـ SSOT
        "institution": institution,
        "ssot_country_ar": ssot_country_ar,
        "ssot_country_en": ssot_country_en,
        "ssot_ministry_ar": ssot_ministry_ar,
        "ssot_ministry_en": ssot_ministry_en,
        "ssot_university_ar": ssot_university_ar,
        "ssot_university_en": ssot_university_en,
        "ssot_qa_center_ar": ssot_qa_center_ar,
        "ssot_qa_center_en": ssot_qa_center_en,
        "ssot_council_ar": ssot_council_ar,
        "ssot_council_en": ssot_council_en,
        "ssot_campus_address": ssot_campus_address,
        "ssot_official_phone": ssot_official_phone,
        "ssot_website_url": ssot_website_url,
        "ssot_email_domain": ssot_email_domain,
        "ssot_active_academic_year": ssot_active_academic_year,
        "ssot_logo_b64": ssot_logo_b64,
        "ssot_calligraphy_b64": ssot_calligraphy_b64,
        "has_university_logo": bool(uni_logo_field),
        "has_ministry_logo": bool(ministry_logo_field),
        "aqmas_university_logo_url": uni_logo_url,
        "aqmas_ministry_logo_url": ministry_logo_url,
        # مفاتيح التوافق مع القوالب السابقة
        "static_ver": STATIC_VER,
        "actor_home_url": admin_home_url,
        "aqmas_university": aqmas_university,
        "aqmas_university_name": ssot_university_ar,
        "aqmas_university_name_en": ssot_university_en,
        "aqmas_qa_center_name": ssot_qa_center_ar,
    }


def aqmas_user_context(request=None):
    """يوفر بيانات الهوية المؤسسية المركزية (SSOT) وملف دور المستخدم وعدادات المراجعة والاعتماد."""
    ctx = get_ssot_context()
    user = getattr(request, "user", None) if request is not None else None
    if user is not None and getattr(user, "is_authenticated", False):
        try:
            from core.models import ApprovalStatus, WorkflowNotification
            from core.permissions import (
                get_accessible_specs_qs,
                get_user_role_profile,
            )

            role_prof = get_user_role_profile(user)
            ctx["aq_role"] = role_prof
            ctx["actor_home_url"] = role_prof["home_url"]
            accessible_specs = get_accessible_specs_qs(user)
            ctx["aq_pending_review_count"] = (
                accessible_specs.filter(
                    status__in=[ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW]
                ).count()
                if role_prof["can_reviewer"]
                else 0
            )
            ctx["aq_pending_qa_count"] = (
                accessible_specs.filter(
                    status__in=[
                        ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
                        ApprovalStatus.SUBMITTED_TO_QA_DEAN,
                    ]
                ).count()
                if role_prof["can_qa"]
                else 0
            )
            staff_obj = role_prof.get("staff")
            if staff_obj is not None:
                all_qs = WorkflowNotification.objects.filter(
                    recipient=staff_obj,
                ).select_related("sender", "program_spec").order_by("-created", "-pk")
                unread_qs = all_qs.filter(is_read=False)
                ctx["aq_unread_notifications_count"] = unread_qs.count()
                ctx["aq_unread_notifications"] = list(unread_qs[:5])
                ctx["aq_notifications"] = list(all_qs[:20])
            else:
                ctx["aq_unread_notifications_count"] = 0
                ctx["aq_unread_notifications"] = []
                ctx["aq_notifications"] = []
        except Exception:
            ctx["aq_role"] = None
            ctx["aq_pending_review_count"] = 0
            ctx["aq_pending_qa_count"] = 0
            ctx["aq_unread_notifications_count"] = 0
            ctx["aq_unread_notifications"] = []
            ctx["aq_notifications"] = []
    else:
        ctx["aq_role"] = None
        ctx["aq_pending_review_count"] = 0
        ctx["aq_pending_qa_count"] = 0
        ctx["aq_unread_notifications_count"] = 0
        ctx["aq_unread_notifications"] = []
        ctx["aq_notifications"] = []
    return ctx
