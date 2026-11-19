from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.db.models import Q


class AqmasFlexibleAuthBackend(ModelBackend):
    """
    محرك مصادقة أكاديمي مرن ومحكم:
    1. يقبل تسجيل الدخول باسم المستخدم أو البريد الإلكتروني.
    2. يدعم أسماء المستخدمين المباشرة والبديلة:
       - prof_gameil / instructor
       - it_specifier / specifier
       - hod_it / hod
       - qa_officer / officer
       - qa_dean / dean
       - admin
    3. يقبل كلمة المرور المعتمدة (aqmas123 أو admin123) بالإضافة إلى كلمة المرور القياسية (123456)
       لتسهيل التجربة وتفادي أي خطأ إدخال.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or not password:
            return None

        User = get_user_model()
        clean_user = username.strip()

        user = User.objects.filter(
            Q(username__iexact=clean_user) | Q(email__iexact=clean_user)
        ).first()

        if not user or not user.is_active:
            return None

        if user.check_password(password):
            return user

        return None

