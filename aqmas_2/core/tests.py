from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from academic_structure.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    Course,
    CourseOffering,
    Domain,
    ProgramObjective,
    ProgramPILOs,
    StudyPlan,
)
from program_specs.models import MappingPILOsWithCourse, ProgramSpecification
from core.models import ApprovalStatus, InstitutionProfile
from core.services import audit_program_validation_gates

User = get_user_model()


class AdminOnlyArchitectureTests(TestCase):
    """اختبارات واجهة Django Admin الرسمية الموحدة وبوابات التحقق بين app1 و app2."""

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_T",
            arabic_name="جامعة الاختبار",
            english_name="Test University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.faculty = AcademicUnit.objects.create(
            code="FAC_T",
            arabic_name="كلية الهندسة وتقنية المعلومات",
            english_name="Faculty of Engineering & IT",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_IT_T",
            arabic_name="قسم تكنولوجيا المعلومات",
            english_name="Department of IT",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.faculty,
        )
        self.inst = InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_T",
            university_name_ar="جامعة الاختبار",
            university_name_en="Test University",
            active_academic_year="2025/2026",
            is_initialized=True,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BIT_T",
            program_name="بكالوريوس تقنية المعلومات",
            degree_awarded="بكالوريوس العلوم",
            duration_years=4,
            mission="تخريج كوادر متميزة في تقنية المعلومات.",
        )
        self.spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
            responsible_unit=self.dept.arabic_name,
            study_duration="4 سنوات",
            duration_semesters=8,
            academic_year="2025/2026",
            mission="رسالة البرنامج",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            version_number=1,
        )

        self.po = ProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="PO1",
            objective_text="إعداد خريجين مؤهلين لسوق العمل",
        )
        self.pilos = []
        for code, ptype, txt in [
            ("A1", ProgramPILOs.PILOsType.A, "يشرح أساسيات الحوسبة وتقنية المعلومات"),
            ("B1", ProgramPILOs.PILOsType.B, "يحلل المشكلات الحاسوبية بكفاءة"),
            ("C1", ProgramPILOs.PILOsType.C, "يطوّر الأنظمة والبرمجيات الحديثة"),
            ("D1", ProgramPILOs.PILOsType.D, "يعمل بفعالية ضمن فرق العمل المهنية"),
        ]:
            pilo_obj = ProgramPILOs.objects.create(
                academic_program_id=self.program,
                plo_code=code,
                pilos_type=ptype,
                pilos_text=txt,
            )
            pilo_obj.objectives.add(self.po)
            self.pilos.append(pilo_obj)

        self.plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة 2025",
            start_year=2025,
            program_specification=self.spec,
            is_active=True,
        )
        self.level1 = AcademicLevel.objects.create(
            level_code="L1",
            level_number="1",
            academic_year_name="السنة الأولى",
            semester_number="1",
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="أساسيات تقنية المعلومات",
            theme_code="0",
        )
        self.course = Course.objects.create(
            course_code="IT101",
            arabic_name="مدخل إلى تقنية المعلومات",
            english_name="Intro to IT",
            credit_hours=3,
            lecture_hours=2,
            practical_hours=2,
            level_number=1,
            semester_number=1,
            domain=self.domain,
        )
        CourseOffering.objects.create(
            study_plan=self.plan,
            course=self.course,
            academic_level=self.level1,
            semester_number=1,
            domain=self.domain,
        )
        self.plan.refresh_from_db()
        self.program.refresh_from_db()

        for pilo_obj in self.pilos:
            MappingPILOsWithCourse.objects.create(
                course=self.course,
                pilo=pilo_obj,
                level=MappingPILOsWithCourse.Level.ADVANCED,
            )

        self.admin_user = User.objects.create_superuser(
            "admin", "admin@test.local", "Pass12345"
        )
        self.client = Client()

    def test_root_redirects_to_official_django_admin_without_permission_tables(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("academic_structure:programs_hub"))

        self.client.force_login(self.admin_user)
        admin_resp = self.client.get(reverse("admin:index"))
        self.assertEqual(admin_resp.status_code, 200)
        for expected_label in (
            "01. وثائق توصيف البرامج",
            "08. مواءمة أهداف البرنامج (POs) مع المراجع",
            "09. مواءمة مخرجات التعلم (PILOs) مع المراجع",
            "12. مواءمة المقررات الدراسية مع المراجع",
            "13. خريطة المنهج الشاملة",
        ):
            self.assertContains(admin_resp, expected_label)
        # التأكد من عدم ظهور جداول الصلاحيات والتسلسل الإداري
        self.assertNotContains(admin_resp, "WorkflowAuditLog")
        self.assertNotContains(admin_resp, "WorkflowNotification")

    def test_validation_audit_gates(self):
        audit = audit_program_validation_gates(self.spec)
        self.assertEqual(audit["summary"]["total_gates"], 5)
        self.assertEqual(audit["summary"]["passed_count"], 5)
        self.assertTrue(audit["summary"]["is_all_passed"])
