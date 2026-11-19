from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from core.models import AcademicStaff, InstitutionProfile
from app1.models import AcademicUnit, AcademicProgram
from core.context_processors import resolve_active_university

User = get_user_model()


class Command(BaseCommand):
    help = "إنشاء أو تحديث حسابات الفاعلين الأربعة الأساسيين (Manager, Reviewer, Quality Officer, Specifier) لـ app1 & app2"

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            type=str,
            default="aqmas12345",
            help="كلمة المرور الافتراضية للحسابات الأربعة (الافتراضي: aqmas12345)",
        )

    def handle(self, *args, **options):
        password = options["password"]
        self.stdout.write(self.style.MIGRATE_HEADING("🚀 بدء إعداد وتهيئة حسابات الفاعلين الأربعة في AQMAS..."))

        # 1. البحث عن الجامعة والوحدات الأكاديمية
        univ = resolve_active_university()
        if not univ:
            univ = AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY).first()
        if not univ:
            univ = AcademicUnit.objects.create(
                code="YEM_UNIV",
                arabic_name="الجامعة اليمنية",
                unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
                unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
                vision="الريادة والتميز في التعليم العالي والبحث العلمي وخدمة المجتمع.",
                mission="تقديم برامج تعليمية متميزة تسهم في بناء مجتمع المعرفة وفق أعلى معايير الجودة.",
            )

        # التأكد من وجود المؤسسة (InstitutionProfile)
        inst_profile = InstitutionProfile.get_active()
        if not inst_profile:
            inst_profile, _ = InstitutionProfile.objects.get_or_create(singleton_key=1)
        if not inst_profile.is_initialized or not inst_profile.root_university:
            inst_profile.root_university = univ
            inst_profile.university_name_ar = "الجامعة اليمنية"
            inst_profile.system_name_ar = "نظام AQMAS لإدارة الجودة والاعتماد الأكاديمي"
            inst_profile.is_initialized = True
            inst_profile.save()

        faculty = AcademicUnit.objects.filter(
            parent_unit_id=univ, unit_type_2=AcademicUnit.UnitType2.FACULTY
        ).first()
        if not faculty:
            faculty = AcademicUnit.objects.create(
                code="FAC_ENG_IT",
                arabic_name="كلية الهندسة وتكنولوجيا المعلومات",
                unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
                unit_type_2=AcademicUnit.UnitType2.FACULTY,
                parent_unit_id=univ,
                mission="إعداد كوادر هندسية وتقنية مؤهلة تلبي متطلبات التنمية الوطنية والدولية.",
            )

        department = AcademicUnit.objects.filter(
            parent_unit_id=faculty, unit_type_2=AcademicUnit.UnitType2.DEPARTMENT
        ).first()
        if not department:
            department = AcademicUnit.objects.create(
                code="DEPT_IT",
                arabic_name="قسم تكنولوجيا المعلومات",
                unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
                unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
                parent_unit_id=faculty,
                mission="تخريج متخصصين في تكنولوجيا المعلومات يمتلكون المهارات المعرفية والعملية المنافسة.",
            )

        program = AcademicProgram.objects.filter(academic_unit_id=department).first()
        if not program:
            program = AcademicProgram.objects.create(
                program_code="IT2025",
                program_name="بكالوريوس تكنولوجيا المعلومات",
                academic_unit_id=department,
                degree_awarded="بكالوريوس في تكنولوجيا المعلومات",
                study_system=AcademicProgram.StudySystem.SEMESTER,
                attendance_type=AcademicProgram.AttendanceType.FULL_TIME,
                program_type=AcademicProgram.ProgramType.MAJOR,
                total_credit_hours=132,
                study_duration_years=4,
                mission="تقديم برنامج تكنولوجي متميز يواكب التطورات المتسارعة في مجالات الحوسبة وتكنولوجيا المعلومات.",
            )

        all_programs = list(AcademicProgram.objects.all())

        # تعريف الفاعلين الأربعة
        actors_data = [
            {
                "username": "manager",
                "email": "manager@aqmas.edu",
                "role": AcademicStaff.Role.QA_DEAN,
                "full_name": "د. عبد الرحمن الحمادي (المدير المؤسسي / Manager)",
                "unit": univ,
                "programs": [],
                "is_staff": True,
                "is_superuser": True,
            },
            {
                "username": "reviewer",
                "email": "reviewer@aqmas.edu",
                "role": AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                "full_name": "د. طارق المنصوري (المراجع الأكاديمي / Reviewer)",
                "unit": department,
                "programs": [program],
                "is_staff": False,
                "is_superuser": False,
            },
            {
                "username": "qa_officer",
                "email": "qa_officer@aqmas.edu",
                "role": AcademicStaff.Role.QA_OFFICER,
                "full_name": "أ.د. ماجد القدسي (ضابط الجودة / Quality Officer)",
                "unit": faculty,
                "programs": all_programs,
                "is_staff": False,
                "is_superuser": False,
            },
            {
                "username": "specifier",
                "email": "specifier@aqmas.edu",
                "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "full_name": "د. سمير الخالد (موصّف البرنامج / Descriptor)",
                "unit": department,
                "programs": [program],
                "is_staff": False,
                "is_superuser": False,
            },
        ]

        created_info = []

        for item in actors_data:
            user, created = User.objects.get_or_create(username=item["username"])
            user.email = item["email"]
            user.is_staff = item["is_staff"]
            user.is_superuser = item["is_superuser"]
            user.set_password(password)
            user.save()

            staff, s_created = AcademicStaff.objects.get_or_create(user=user)
            staff.full_name = item["full_name"]
            staff.role = item["role"]
            staff.academic_unit = item["unit"]
            staff.registration_status = AcademicStaff.RegistrationStatus.APPROVED
            staff.save()

            if item["programs"]:
                staff.assigned_programs.set(item["programs"])

            created_info.append({
                "username": item["username"],
                "role": staff.get_role_display(),
                "unit": item["unit"].arabic_name if item["unit"] else "—",
                "programs_count": staff.assigned_programs.count(),
            })

        self.stdout.write(self.style.SUCCESS("✅ تم إعداد وتحديث حسابات الفاعلين الأربعة بنجاح!\n"))
        self.stdout.write("=" * 80)
        self.stdout.write(f"{'اسم المستخدم':<14} | {'الدور الأكاديمي':<40} | {'النطاق / الوحدة':<20}")
        self.stdout.write("-" * 80)
        for inf in created_info:
            self.stdout.write(f"{inf['username']:<14} | {inf['role']:<40} | {inf['unit']:<20}")
        self.stdout.write("=" * 80)
        self.stdout.write(f"🔑 كلمة المرور الموحدة لجميع الحسابات: {password}\n")
        self.stdout.write("📌 روابط تسجيل الدخول المباشرة:")
        self.stdout.write("   - صفحة الدخول: http://127.0.0.1:8000/login/")
        self.stdout.write("   - المدير (Manager): http://127.0.0.1:8000/actors/qa-dean/")
        self.stdout.write("   - المراجع (Reviewer): http://127.0.0.1:8000/actors/hod/")
        self.stdout.write("   - ضابط الجودة (QA Officer): http://127.0.0.1:8000/actors/qa-officer/")
        self.stdout.write("   - الموصّف (Descriptor): http://127.0.0.1:8000/actors/specifier/\n")
