"""
أمر إداري لتجهيز حسابات الأدوار الثلاثة الرسمية لتشغيل سير العمل والحوكمة:
- specifier   (موصّف البرنامج)
- reviewer    (المراجع الأكاديمي)
- qa_officer  (ضابط الجودة)
ملاحظة: لا ينشئ هذا الأمر أي بيانات توصيف أو مقررات أو برامج جاهزة إطلاقاً.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from academic_structure.models import AcademicProgram, AcademicUnit
from core.models import AcademicStaff

ROLE_SPECS = [
    {
        "username": "specifier",
        "password": "Spec@2026",
        "first_name": "موصّف",
        "last_name": "البرنامج",
        "full_name": "د. أحمد الموصّف الأكاديمي",
        "email": "specifier@aqmas.edu",
        "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
        "academic_rank": "أستاذ مساعد",
        "qualification": "دكتوراه",
        "is_staff": False,
    },
    {
        "username": "reviewer",
        "password": "Rev@2026",
        "first_name": "المراجع",
        "last_name": "الأكاديمي",
        "full_name": "أ.د. خالد المراجع الأكاديمي",
        "email": "reviewer@aqmas.edu",
        "role": AcademicStaff.Role.HEAD_OF_DEPARTMENT,
        "academic_rank": "أستاذ دكتور",
        "qualification": "دكتوراه",
        "is_staff": False,
    },
    {
        "username": "qa_officer",
        "password": "Qa@2026",
        "first_name": "ضابط",
        "last_name": "الجودة",
        "full_name": "د. سارة ضابط الجودة",
        "email": "qa_officer@aqmas.edu",
        "role": AcademicStaff.Role.QA_OFFICER,
        "academic_rank": "أستاذ مشارك",
        "qualification": "دكتوراه",
        "is_staff": False,
    },
]


class Command(BaseCommand):
    help = "إنشاء أو تحديث حسابات الأدوار الثلاثة (الموصّف، المراجع الأكاديمي، ضابط الجودة) بدون إضافة أي بيانات برامج."

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        default_unit = (
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT).first()
            or AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY).first()
            or AcademicUnit.objects.first()
        )

        self.stdout.write(self.style.MIGRATE_HEADING("تجهيز حسابات الأدوار الرسمية لـ AQMAS:"))
        for cfg in ROLE_SPECS:
            user, u_created = User.objects.get_or_create(
                username=cfg["username"],
                defaults={
                    "first_name": cfg["first_name"],
                    "last_name": cfg["last_name"],
                    "email": cfg["email"],
                    "is_active": True,
                    "is_staff": cfg["is_staff"],
                },
            )
            user.first_name = cfg["first_name"]
            user.last_name = cfg["last_name"]
            user.email = cfg["email"]
            user.is_active = True
            user.is_staff = cfg["is_staff"]
            user.set_password(cfg["password"])
            user.save()

            staff, _ = AcademicStaff.objects.update_or_create(
                user=user,
                defaults={
                    "full_name": cfg["full_name"],
                    "role": cfg["role"],
                    "academic_rank": cfg["academic_rank"],
                    "qualification": cfg["qualification"],
                    "academic_unit": default_unit,
                    "registration_status": AcademicStaff.RegistrationStatus.APPROVED,
                },
            )
            if (
                staff.role == AcademicStaff.Role.PROGRAM_SPECIFIER
                and default_unit is not None
                and not staff.assigned_programs.exists()
            ):
                unit_progs = list(AcademicProgram.objects.filter(academic_unit_id=default_unit))
                if unit_progs:
                    staff.assigned_programs.set(unit_progs)
            status_lbl = "أُنشئ" if u_created else "حُدِّث"
            self.stdout.write(
                self.style.SUCCESS(
                    f"  ✓ [{status_lbl}] {cfg['username']} / {cfg['password']}  ➔  {staff.get_role_display()}"
                )
            )
