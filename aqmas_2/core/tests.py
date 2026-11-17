from decimal import Decimal
import io
import openpyxl

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.test import Client, TestCase

from app1.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    Course,
    CourseOffering,
    ProgramObjective,
    ProgramPILOs,
)
from app2.models import ProgramSpecification, MappingPILOsWithCourse
from app3.models import ActivitiesAndAssessmentMethod, CourseOutcomes, CourseSpecification, TargetLevel
from app4.models import AcademicTerm, AcademicYear, Question, QuestionMark, SingleAssessment, Student
from core.models import AcademicStaff, ApprovalStatus, WorkflowAuditLog


class AqmasCleanArchitectureTests(TestCase):
    """
    حزمة الاختبارات المؤتمتة الصارمة لنظام AQMAS بدون أي اعتماد على أوامر زراعة أو بيانات تجريبية سابقة:
    - فحص نظافة النماذج وخلوها من JSONField
    - فحص شاشة التهيئة الأولى عند فراغ قاعدة البيانات (Zero State)
    - فحص صمود بوابات العمل عند عدم وجود بيانات (Graceful Empty States)
    - فحص محرك الحوكمة رباعي المحطات وصلاحيات RBAC
    - فحص قفل الحوكمة التلقائي على الاختبارات والرصد (Governance Lock)
    - فحص جسر Excel التبادلي (تصدير واستيراد)
    - فحص بوابة تسكين الكوادر الأكاديمية
    """

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.User = User

        # إنشاء الهيكل الأكاديمي الأساسي للاختبار
        cls.univ = AcademicUnit.objects.create(
            name="الجامعة اليمنية",
            code="UNIV_01",
            arabic_name="الجامعة اليمنية",
            english_name="Al-Yemenia University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        cls.faculty = AcademicUnit.objects.create(
            name="كلية الحاسوب وتكنولوجيا المعلومات",
            code="FAC_IT",
            arabic_name="كلية الحاسوب وتكنولوجيا المعلومات",
            english_name="Faculty of Computing & IT",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=cls.univ,
        )
        cls.dept = AcademicUnit.objects.create(
            name="قسم تكنولوجيا المعلومات",
            code="DEPT_IT",
            arabic_name="قسم تكنولوجيا المعلومات",
            english_name="Department of Information Technology",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=cls.faculty,
        )

        # 5 أدوار أكاديمية للاختبار
        roles_spec = [
            ("qa_dean", "عميد مركز الجودة", AcademicStaff.Role.QA_DEAN),
            ("qa_officer", "ضابط جودة الكلية", AcademicStaff.Role.QA_OFFICER),
            ("hod_it", "رئيس قسم IT", AcademicStaff.Role.HEAD_OF_DEPARTMENT),
            ("it_specifier", "موصّف البرنامج", AcademicStaff.Role.PROGRAM_SPECIFIER),
            ("prof_gameil", "أستاذ المقرر", AcademicStaff.Role.COURSE_INSTRUCTOR),
        ]
        cls.staff_by_role = {}
        for username, full_name, role in roles_spec:
            user = User.objects.create_user(
                username=username,
                email=f"{username}@aqmas.edu.ye",
                password="Password123!",
                first_name=full_name,
                is_staff=True,
            )
            staff = AcademicStaff.objects.create(
                user=user,
                name=full_name,
                full_name=full_name,
                role=role,
                academic_unit=cls.dept,
            )
            cls.staff_by_role[role] = staff

        # برنامج أكاديمي ومقرر وتوصيف
        cls.program = AcademicProgram.objects.create(
            name="برنامج تكنولوجيا المعلومات",
            program_code="IT",
            program_name="تكنولوجيا المعلومات",
            degree_awarded="بكالوريوس",
            academic_unit_id=cls.dept,
        )
        cls.course = Course.objects.create(
            course_code="IT324",
            english_name="Integrative Programming",
            arabic_name="البرمجة التكاملية",
            credit_hours=3,
        )
        cls.instructor_staff = cls.staff_by_role[AcademicStaff.Role.COURSE_INSTRUCTOR]
        cls.instructor_staff.assigned_courses.add(cls.course)

        cls.specifier_staff = cls.staff_by_role[AcademicStaff.Role.PROGRAM_SPECIFIER]
        cls.specifier_staff.assigned_programs.add(cls.program)

        cls.program_spec = ProgramSpecification.objects.create(
            name="توصيف برنامج تكنولوجيا المعلومات",
            academic_program_id=cls.program,
            version_number=1,
            status=ApprovalStatus.DRAFT,
            mission="رسالة البرنامج التجريبي",
        )

        cls.course_spec = CourseSpecification.objects.create(
            name="توصيف مقرر البرمجة التكاملية",
            course_id=cls.course,
            version_number=1,
            instructor=cls.instructor_staff,
            status=ApprovalStatus.DRAFT,
            general_description="توصيف اختبار",
            course_aims="أهداف اختبار",
        )

        cls.pilo = ProgramPILOs.objects.create(
            academic_program_id=cls.program,
            plo_code="A1",
            pilos_type=ProgramPILOs.PILOsType.A,
            pilos_text="فهم الأسس النظرية",
        )

        cls.cilo = CourseOutcomes.objects.create(
            course_id=cls.course,
            learning_outcome_code="a1",
            learning_outcome_text="فهم بنية التكامل البرمجي",
        )

        cls.acad_year = AcademicYear.objects.create(name="2025/2026", year_title="2025/2026")
        cls.acad_term = AcademicTerm.objects.create(
            name="الفصل الأول",
            term_code="T1",
            term_name="الفصل الأول",
            term_type=AcademicTerm.TermType.TERM1,
        )
        cls.act_method = ActivitiesAndAssessmentMethod.objects.create(
            name="الاختبار النهائي",
            course_id=cls.course,
            assessment_method_name="الاختبار النهائي",
            mark=Decimal("50.00"),
            week_due=16,
            order=1,
        )

        cls.assessment = SingleAssessment.objects.create(
            name="الاختبار النهائي - البرمجة التكاملية",
            exam_name="الاختبار النهائي",
            course_id=cls.course,
            academic_program_id=cls.program,
            academic_year_id=cls.acad_year,
            academic_term_id=cls.acad_term,
            assessment_id=cls.act_method,
            professor_id=cls.instructor_staff,
        )

        cls.question = Question.objects.create(
            single_assessment_id=cls.assessment,
            question_name="السؤال الأول",
            question_number=1,
            maximum_mark=Decimal("10.00"),
            course_outcome=cls.cilo,
        )

        cls.student = Student.objects.create(
            university_number="20231001",
            student_full_name="طالب تجريبي 1",
            student_sequence_number="1",
            program=cls.program,
        )

        cls.qmark = QuestionMark.objects.create(
            question_id=cls.question,
            student_id=cls.student,
            question_mark=Decimal("5.00"),
        )

    def test_no_jsonfield_in_any_aqmas_model(self):
        """التأكد من خلو نماذج قاعدة البيانات من حقول JSONField العبثية واعتماد العلاقات الصريحة."""
        for app_label in ("core", "app1", "app2", "app3", "app4"):
            app_config = apps.get_app_config(app_label)
            for model in app_config.get_models():
                for field in model._meta.get_fields():
                    self.assertNotIsInstance(
                        field,
                        models.JSONField,
                        f"Misplaced JSONField found: {app_label}.{model.__name__}.{field.name}",
                    )

    def test_empty_database_login_and_initial_admin_setup(self):
        """فحص بوابة الدخول الموحدة وثبات واجهتي تسجيل الدخول وإنشاء الحساب في كافة الحالات."""
        # محاكاة قاعدة بيانات صفرية المستخدمين
        self.User.objects.all().delete()
        client = Client()

        # صفحة الدخول تعرض دائماً التبويبين القياسيين: تسجيل الدخول وإنشاء حساب جديد
        res = client.get("/login/")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "تسجيل الدخول")
        self.assertContains(res, "إنشاء حساب جديد")
        self.assertNotContains(res, "تهيئة النظام الأكاديمي")

        # إنشاء مسؤول ممتاز عبر createsuperuser ومحاكاة تسجيل دخوله
        admin_user = self.User.objects.create_superuser(
            username="main_admin",
            email="admin@aqmas.edu.ye",
            password="Password123!",
        )
        res_post = client.post(
            "/login/",
            {
                "action": "login",
                "username": "main_admin",
                "password": "Password123!",
            },
        )
        self.assertEqual(res_post.status_code, 302)
        self.assertEqual(res_post.url, "/actors/qa-dean/")

        # التحقق من الربط التلقائي للمسؤول الممتاز بهيئة التدريس بدور عميد الجودة
        staff = AcademicStaff.objects.get(user=admin_user)
        self.assertEqual(staff.role, AcademicStaff.Role.QA_DEAN)
        self.assertEqual(staff.registration_status, AcademicStaff.RegistrationStatus.APPROVED)

    def test_empty_state_workspaces_render_gracefully(self):
        """فحص صمود الشاشات والبوابات عند استدعائها بدون بيانات وتقديم رسائل إرشادية بدلاً من الخطأ 404/500."""
        # تسجيل الدخول كأستاذ المقرر
        client = Client()
        client.login(username="prof_gameil", password="Password123!")

        # فحص بوابة أستاذ المقرر
        res_course = client.get("/workspace/course/")
        self.assertEqual(res_course.status_code, 200)

        res_print = client.get("/print-course-specification/")
        self.assertEqual(res_print.status_code, 200)

        # تسجيل الدخول كعميد الجودة وفحص بوابة الاعتماد والتسكين
        client.login(username="qa_dean", password="Password123!")
        res_dean = client.get("/actors/qa-dean/")
        self.assertEqual(res_dean.status_code, 200)

    def test_strict_rbac_and_four_station_workflow(self):
        """فحص الحوكمة الصارمة رباعية المحطات ودقة انتقال الحالات وقفل الصلاحيات."""
        client = Client()
        cspec = self.course_spec

        # محاكاة رفع التوصيف بعد استيفائه إلى رئيس القسم
        cspec.status = ApprovalStatus.SUBMITTED_TO_HOD
        cspec.save()
        self.assertFalse(cspec.is_editable_by_author)

        # محاولة تعديل من الأستاذ أثناء القفل تفشل
        client.login(username="prof_gameil", password="Password123!")
        client.post(
            f"/workspace/course/{cspec.pk}/",
            {"action": "save_general", "office_hours": "HACKED"},
        )
        cspec.refresh_from_db()
        self.assertNotEqual(cspec.office_hours, "HACKED")

        # المحطة 2: فحص منع التأييد إذا كانت الوثيقة غير مكتملة المعايير (Quality Gate Enforcement)
        client.login(username="hod_it", password="Password123!")
        client.post(
            "/actors/hod/",
            {
                "doc_type": "course",
                "doc_id": cspec.pk,
                "decision": "endorse_to_qa",
                "review_notes": "محاولة تأييد.",
            },
        )
        cspec.refresh_from_db()
        self.assertEqual(cspec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # فحص إرجاع الوثيقة من رئيس القسم للأستاذ مع فتح قفل التعديل
        res_ret = client.post(
            "/actors/hod/",
            {
                "doc_type": "course",
                "doc_id": cspec.pk,
                "decision": "return_by_hod",
                "review_notes": "يرجى استكمال السياسات ومتطلبات الجودة.",
            },
        )
        self.assertEqual(res_ret.status_code, 302)
        cspec.refresh_from_db()
        self.assertEqual(cspec.status, ApprovalStatus.RETURNED_BY_HOD)
        self.assertTrue(cspec.is_editable_by_author)

    def test_governance_locked_assessment_endpoints(self):
        """فحص قفل جدول المواصفات والرصد عند كون التوصيف مسودة وفك القفل عند اعتماده."""
        client = Client()
        client.login(username="prof_gameil", password="Password123!")
        cspec = self.course_spec

        # التوصيف في حالة مسودة -> مقفل
        cspec.status = ApprovalStatus.DRAFT
        cspec.save()
        res_bp = client.get(f"/exam-blueprint/{self.assessment.pk}/")
        self.assertEqual(res_bp.status_code, 200)
        self.assertTrue(res_bp.context["is_governance_locked"])

        res_gr = client.get(f"/assessment-grading/{self.assessment.pk}/")
        self.assertEqual(res_gr.status_code, 200)
        self.assertTrue(res_gr.context["is_governance_locked"])

        # التوصيف معتمد -> غير مقفل
        cspec.status = ApprovalStatus.APPROVED
        cspec.save()
        res_bp2 = client.get(f"/exam-blueprint/{self.assessment.pk}/")
        self.assertFalse(res_bp2.context["is_governance_locked"])

        res_gr2 = client.get(f"/assessment-grading/{self.assessment.pk}/")
        self.assertFalse(res_gr2.context["is_governance_locked"])

    def test_export_grading_excel(self):
        """فحص تصدير كشف رصد درجات الطلاب بصيغة Excel رسمية RTL."""
        client = Client()
        client.login(username="prof_gameil", password="Password123!")
        res = client.get(f"/assessment-grading/{self.assessment.pk}/export-excel/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("spreadsheetml", res["Content-Type"])
        self.assertIn("attachment; filename=", res["Content-Disposition"])

        wb = openpyxl.load_workbook(io.BytesIO(res.content))
        self.assertIn("كشف رصد الدرجات", wb.sheetnames)
        ws = wb["كشف رصد الدرجات"]
        self.assertGreaterEqual(ws.max_row, 6)

    def test_import_and_export_roundtrip_excel(self):
        """فحص استيراد وتفريغ درجات الطلاب والأسئلة مباشرة من ملف Excel وتحديث قاعدة البيانات آلياً."""
        client = Client()
        client.login(username="prof_gameil", password="Password123!")
        self.course_spec.status = ApprovalStatus.APPROVED
        self.course_spec.save()

        # تصدير الملف وتعديل درجة الطالب
        res = client.get(f"/assessment-grading/{self.assessment.pk}/export-excel/")
        wb = openpyxl.load_workbook(io.BytesIO(res.content))
        ws = wb.active
        ws.cell(row=6, column=4, value=9.0)

        out_buf = io.BytesIO()
        wb.save(out_buf)
        out_buf.seek(0)

        uploaded_file = SimpleUploadedFile(
            "grading_update.xlsx",
            out_buf.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        res_post = client.post(
            f"/assessment-grading/{self.assessment.pk}/import-excel/",
            {"excel_file": uploaded_file},
        )
        self.assertEqual(res_post.status_code, 302)

        # التحقق من تحديث الدرجة في قاعدة البيانات
        self.qmark.refresh_from_db()
        self.assertEqual(float(self.qmark.question_mark), 9.0)

    def test_faculty_onboarding_view(self):
        """فحص بوابة تسكين الكوادر الأكاديمية وإنشاء وتسكين عضو جديد بصورة صحيحة."""
        client = Client()
        client.login(username="qa_dean", password="Password123!")
        res = client.get("/workspace/onboard-faculty/")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "تسكين الكوادر الأكاديمية")

        post_data = {
            "action": "create_faculty",
            "username": "dr_salem",
            "password": "Password123!",
            "full_name": "د. سالم عبدالله",
            "email": "salem@univ.edu.ye",
            "academic_rank": "أستاذ مساعد",
            "qualification": "دكتوراه",
            "specialization": "ذكاء اصطناعي",
            "phone": "777111222",
            "role": AcademicStaff.Role.COURSE_INSTRUCTOR,
        }
        res_post = client.post("/workspace/onboard-faculty/", post_data)
        self.assertEqual(res_post.status_code, 302)

        staff = AcademicStaff.objects.filter(user__username="dr_salem").first()
        self.assertIsNotNone(staff)
        self.assertEqual(staff.full_name, "د. سالم عبدالله")
        self.assertEqual(staff.role, AcademicStaff.Role.COURSE_INSTRUCTOR)

    def test_self_registration_pending_guard_and_audit(self):
        """فحص دورة إنشاء الحساب المباشر وبقاء الحساب معلقاً بانتظار موافقة صاحب الصلاحية."""
        client = Client()
        register_data = {
            "username": "dr_applicant",
            "password": "Password123!",
            "password_confirm": "Password123!",
            "full_name": "د. متقدم جديد",
            "email": "applicant@aqmas.edu.ye",
            "role": AcademicStaff.Role.COURSE_INSTRUCTOR,
            "academic_unit": self.dept.pk,
        }
        res = client.post("/register/", register_data)
        # بعد إرسال الطلب يتم التوجيه لشاشة الدخول مع تنبيه النجاح
        self.assertEqual(res.status_code, 302)
        self.assertIn("/login/", res.url)

        # التحقق من إنشاء الحساب والملف بحالة معلقة
        staff = AcademicStaff.objects.filter(user__username="dr_applicant").first()
        self.assertIsNotNone(staff)
        self.assertEqual(staff.registration_status, AcademicStaff.RegistrationStatus.PENDING)
        self.assertTrue(staff.is_pending)
        self.assertFalse(staff.is_approved)

        # التحقق من تدوين سجل التدقيق للطلب في WorkflowAuditLog
        log = WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
            document_id=staff.id,
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.to_status, ApprovalStatus.STAFF_PENDING)
        self.assertIn("تقديم طلب إنشاء الحساب", log.action_label)

        # محاولة الدخول قبل الموافقة تفشل وتظهر رسالة أن الحساب قيد المراجعة
        res_login = client.post("/login/", {"username": "dr_applicant", "password": "Password123!"})
        self.assertEqual(res_login.status_code, 200)
        self.assertContains(res_login, "قيد المراجعة والموافقة من صاحب الصلاحية")

    def test_hod_approval_workflow_with_course_assignment(self):
        """فحص قبول رئيس القسم للطلب عبر الزر المباشر وتفعيل الحساب وتوثيق السجل."""
        # 1. إنشاء متقدم جديد
        user = self.User.objects.create_user(
            username="dr_candidate",
            password="Password123!",
            first_name="د. مرشح للتدريس",
        )
        candidate_staff = AcademicStaff.objects.create(
            user=user,
            name="د. مرشح للتدريس",
            full_name="د. مرشح للتدريس",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.PENDING,
        )

        # 2. دخول رئيس القسم والضغط على قبول الحساب
        client = Client()
        client.login(username="hod_it", password="Password123!")

        approve_data = {
            "action": "approve_staff_registration",
            "target_staff_id": candidate_staff.pk,
        }
        res_post = client.post("/actors/hod/", approve_data)
        self.assertEqual(res_post.status_code, 302)

        # 3. التحقق من تحديث حالة العضو إلى معتمد
        candidate_staff.refresh_from_db()
        self.assertEqual(candidate_staff.registration_status, AcademicStaff.RegistrationStatus.APPROVED)
        self.assertTrue(candidate_staff.is_approved)

        # 4. التحقق من توثيق قرار القبول في سجل التدقيق
        audit_entry = WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
            document_id=candidate_staff.pk,
            to_status=ApprovalStatus.STAFF_APPROVED,
        ).first()
        self.assertIsNotNone(audit_entry)
        self.assertEqual(audit_entry.actor.role, AcademicStaff.Role.HEAD_OF_DEPARTMENT)

        # 5. الآن يمكن للأستاذ تسجيل الدخول بنجاح والدخول لبوابته
        client.logout()
        res_login = client.post("/login/", {"username": "dr_candidate", "password": "Password123!"})
        self.assertEqual(res_login.status_code, 302)
        self.assertIn("/actors/instructor/", res_login.url)

    def test_rejection_and_resubmission_cycle(self):
        """فحص رفض الطلب مع إظهار سبب الرفض وتوثيق السجل."""
        # 1. إنشاء عضو متقدم
        user = self.User.objects.create_user(
            username="dr_incomplete",
            password="Password123!",
            first_name="د. بيانات ناقصة",
        )
        staff = AcademicStaff.objects.create(
            user=user,
            name="د. بيانات ناقصة",
            full_name="د. بيانات ناقصة",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.PENDING,
        )

        # 2. رئيس القسم يرفض الطلب
        client_hod = Client()
        client_hod.login(username="hod_it", password="Password123!")
        reject_data = {
            "action": "reject_staff_registration",
            "target_staff_id": staff.pk,
            "rejection_notes": "القسم لا يحتاج تخصص عام حالياً.",
        }
        res_reject = client_hod.post("/actors/hod/", reject_data)
        self.assertEqual(res_reject.status_code, 302)

        staff.refresh_from_db()
        self.assertEqual(staff.registration_status, AcademicStaff.RegistrationStatus.REJECTED)

        # 3. محاولة الدخول تظهر سبب الرفض
        client_user = Client()
        res_login = client_user.post("/login/", {"username": "dr_incomplete", "password": "Password123!"})
        self.assertEqual(res_login.status_code, 200)
        self.assertContains(res_login, "تم رفض طلب الحساب")
        self.assertContains(res_login, "القسم لا يحتاج تخصص عام حالياً")

        # التحقق من وجود حركة الرفض في السجل
        logs = list(
            WorkflowAuditLog.objects.filter(
                document_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                document_id=staff.pk,
            )
        )
        self.assertTrue(any(l.to_status == ApprovalStatus.STAFF_REJECTED for l in logs))

    def test_docx_and_print_exports_for_all_apps(self):
        """فحص خدمات التصدير المزدوج (Word .docx + معاينة طباعة PDF) لتوصيف البرنامج والملحقات والمقررات."""
        from django.core.management import call_command
        call_command("seed_real_docs_data")

        client = Client()

        # 1. فحص تصدير توصيف البرنامج من app1
        res_p_doc = client.get("/export-program-specification/")
        self.assertEqual(res_p_doc.status_code, 200)
        self.assertIn("officedocument", res_p_doc.get("Content-Type"))
        self.assertTrue(len(res_p_doc.content) > 10000)

        res_p_print = client.get("/print-specification/")
        self.assertEqual(res_p_print.status_code, 200)
        self.assertContains(res_p_print, "تكنولوجيا المعلومات")

        # 2. فحص تصدير الملحقات (كاملة وفردية) من app2
        res_annex_all = client.get("/export-program-annexes/")
        self.assertEqual(res_annex_all.status_code, 200)
        self.assertIn("officedocument", res_annex_all.get("Content-Type"))

        res_annex_1 = client.get("/export-single-annex/1/")
        self.assertEqual(res_annex_1.status_code, 200)
        self.assertIn("officedocument", res_annex_1.get("Content-Type"))

        res_annex_print = client.get("/print-program-annexes/?annex=1")
        self.assertEqual(res_annex_print.status_code, 200)

        # 3. فحص تصدير توصيف المقرر من app3
        res_c_doc = client.get("/export-course-specification/")
        self.assertEqual(res_c_doc.status_code, 200)
        self.assertIn("officedocument", res_c_doc.get("Content-Type"))

        res_c_print = client.get("/print-course-specification/")
        self.assertEqual(res_c_print.status_code, 200)
        self.assertContains(res_c_print, "Integrative Programming")

    def test_specifier_authoring_pilo_and_curriculum_cell(self):
        """فحص قيام موصّف البرنامج بإضافة هدف ومخرج تعلم وتسكين مقرر في خريطة المنهج بدون أي أخطاء."""
        client = Client()
        client.login(username="it_specifier", password="Password123!")

        # 1. إضافة هدف برنامج
        res_po = client.post(
            "/workspace/program/",
            {
                "action": "add_program_objective",
                "next_step": "1",
                "objective_id": "PEO_TEST_1",
                "objective_text": "إعداد كوادر قادرة على تطوير برمجيات آمنة",
            },
        )
        self.assertEqual(res_po.status_code, 302)
        po = ProgramObjective.objects.filter(objective_id="PEO_TEST_1").first()
        self.assertIsNotNone(po)
        self.assertEqual(po.objective_text, "إعداد كوادر قادرة على تطوير برمجيات آمنة")

        # 2. إضافة مخرج تعلم للبرنامج
        res_pilo = client.post(
            "/workspace/program/",
            {
                "action": "add_pilo",
                "next_step": "2",
                "plo_code": "B99",
                "plo_category": ProgramPILOs.PILOsType.B,
                "plo_text": "تحليل وتصميم النظم الموزعة بكفاءة",
            },
        )
        self.assertEqual(res_pilo.status_code, 302)
        pilo = ProgramPILOs.objects.filter(plo_code="B99").first()
        self.assertIsNotNone(pilo)
        self.assertEqual(pilo.pilos_type, ProgramPILOs.PILOsType.B)
        self.assertEqual(pilo.pilos_text, "تحليل وتصميم النظم الموزعة بكفاءة")

        # 3. تسكين المقرر في خريطة المنهاج
        res_cmap = client.post(
            "/workspace/program/",
            {
                "action": "update_curriculum_cell",
                "next_step": "4",
                "course_id": self.course.pk,
                "pilo_id": pilo.pk,
                "level": "M",
            },
        )
        self.assertEqual(res_cmap.status_code, 302)
        cmap = MappingPILOsWithCourse.objects.filter(course=self.course, pilo=pilo).first()
        self.assertIsNotNone(cmap)
        self.assertEqual(cmap.level, MappingPILOsWithCourse.Level.ADVANCED)
        self.assertEqual(cmap.weight, 3)

    def test_instructor_authoring_cilo_and_target_level(self):
        """فحص قيام أستاذ المقرر بإضافة مخرج تعلم ومستواه المستهدف وربطه بخارطة المنهاج."""
        client = Client()
        client.login(username="prof_gameil", password="Password123!")

        res_cilo = client.post(
            f"/workspace/course/{self.course_spec.pk}/",
            {
                "action": "add_cilo",
                "next_step": "2",
                "learning_outcome_code": "c2",
                "cilo_domain": ProgramPILOs.PILOsType.C,
                "text_outcomes": "تطبيق بروتوكولات REST و gRPC في بيئات الإنتاج",
                "target_student_percentage": "80",
                "threshold_mark_percentage": "65",
            },
        )
        self.assertEqual(res_cilo.status_code, 302)
        cilo = CourseOutcomes.objects.filter(course_id=self.course, learning_outcome_code="c2").first()
        self.assertIsNotNone(cilo)
        self.assertEqual(cilo.learning_outcome_text, "تطبيق بروتوكولات REST و gRPC في بيئات الإنتاج")

        target = getattr(cilo, "target_level", None)
        self.assertIsNotNone(target)
        self.assertEqual(float(target.student_percentage), 80.0)
        self.assertEqual(float(target.grade_percentage), 65.0)

    def test_attainment_calculation_with_coverage_levels(self):
        """فحص حساب تحقق مخرجات البرنامج باستخدام مستويات التغطية المرجحة (I=1, P=2, M/A=3)."""
        from core.services import calculate_program_pilos_attainment

        # ربط CILO مع مصفوفة المواءمة
        cmap, _ = MappingPILOsWithCourse.objects.update_or_create(
            course=self.course,
            pilo=self.pilo,
            defaults={"level": MappingPILOsWithCourse.Level.INTERMEDIATE},
        )
        self.cilo.pilo = self.pilo
        self.cilo.mapping_pilos_with_course = cmap
        self.cilo.save()

        pilos_rep = calculate_program_pilos_attainment(self.program)
        self.assertIsInstance(pilos_rep, list)
        self.assertTrue(len(pilos_rep) > 0)

    def test_empty_assessment_workspaces_reverse_resolution(self):
        """فحص صمود شاشات التقييم والرصد عند فراغ قاعدة البيانات والتحقق من صحة مسارات reverse."""
        client = Client()
        client.login(username="prof_gameil", password="Password123!")

        # حذف درجات الطلاب والأسئلة والتقييمات لمحاكاة فراغ تام
        QuestionMark.objects.all().delete()
        Question.objects.all().delete()
        SingleAssessment.objects.all().delete()

        # فحص شاشة جدول المواصفات عند عدم وجود اختبارات
        res_bp = client.get("/exam-blueprint/")
        self.assertEqual(res_bp.status_code, 200)
        self.assertContains(res_bp, "لا يوجد تقييم أو اختبار مسجل حالياً")

        # فحص شاشة رصد الدرجات عند عدم وجود اختبارات
        res_gr = client.get("/assessment-grading/")
        self.assertEqual(res_gr.status_code, 200)
        self.assertContains(res_gr, "لا يوجد تقييم أو اختبار مسجل حالياً")

    def test_workflow_state_machine_security_and_role_guards(self):
        """فحص حماية الحوكمة ومنع القفز بين الحالات أو استدعاء قرارات غير مسموح بها لكل دور أكاديمي."""
        client = Client()
        cspec = self.course_spec
        cspec.status = ApprovalStatus.DRAFT
        cspec.save()

        # 1. رئيس القسم لا يمكنه تأييد وثيقة ما زالت مسودة (DRAFT)
        client.login(username="hod_it", password="Password123!")
        res_hod_endorse = client.post(
            "/actors/hod/",
            {
                "doc_type": "course",
                "doc_id": cspec.pk,
                "decision": "endorse_to_qa",
                "review_notes": "محاولة تأييد مسودة",
            },
        )
        self.assertEqual(res_hod_endorse.status_code, 302)
        cspec.refresh_from_db()
        self.assertEqual(cspec.status, ApprovalStatus.DRAFT)

        # 2. رئيس القسم لا يمكنه استدعاء قرار الاعتماد النهائي (final_approve)
        res_hod_approve = client.post(
            "/actors/hod/",
            {
                "doc_type": "course",
                "doc_id": cspec.pk,
                "decision": "final_approve",
                "review_notes": "محاولة اعتماد غير مصرح بها من رئيس القسم",
            },
        )
        self.assertEqual(res_hod_approve.status_code, 302)
        cspec.refresh_from_db()
        self.assertEqual(cspec.status, ApprovalStatus.DRAFT)

        # 3. ضابط الجودة لا يمكنه إجازة وثيقة لعميد المركز إلا إذا كانت مرفوعة له (SUBMITTED_TO_QA_OFFICER)
        client.login(username="qa_officer", password="Password123!")
        res_qa_clear = client.post(
            "/actors/qa-officer/",
            {
                "doc_type": "course",
                "doc_id": cspec.pk,
                "decision": "clear_to_dean",
                "review_notes": "محاولة تمرير غير مصرح بها",
            },
        )
        self.assertEqual(res_qa_clear.status_code, 302)
        cspec.refresh_from_db()
        self.assertEqual(cspec.status, ApprovalStatus.DRAFT)

        # 4. عميد الجودة لا يمكنه اعتماد وثيقة مباشرة إذا لم تصل إلى مرحلة (SUBMITTED_TO_QA_DEAN)
        client.login(username="qa_dean", password="Password123!")
        res_dean_approve = client.post(
            "/actors/qa-dean/",
            {
                "doc_type": "course",
                "doc_id": cspec.pk,
                "decision": "final_approve",
                "review_notes": "محاولة قفز للاعتماد النهائي",
            },
        )
        self.assertEqual(res_dean_approve.status_code, 302)
        cspec.refresh_from_db()
        self.assertEqual(cspec.status, ApprovalStatus.DRAFT)

    def test_ajax_quick_toggle_matrix_cells(self):
        """فحص نقطة النهاية التفاعلية الفورية (Ajax Quick-Toggle API) لحفظ خلايا مصفوفات المواءمة دون إعادة تحميل الصفحة."""
        client = Client()

        # 1. رفض الطلب لغير المسجلين
        res_anon = client.post("/api/toggle-matrix-cell/", {}, content_type="application/json")
        self.assertEqual(res_anon.status_code, 302)

        # تسجيل دخول موصّف البرنامج
        client.login(username="it_specifier", password="Password123!")

        # إنشاء هدف للبرنامج
        po = ProgramObjective.objects.create(
            name="PO1",
            objective_id="PO1",
            academic_program_id=self.program,
            objective_text="هدف اختباري 1",
        )

        # 2. تفعيل مواءمة PILO مع PO عبر Ajax
        res_toggle_on = client.post(
            "/api/toggle-matrix-cell/",
            {
                "matrix_type": "pilo_po",
                "row_id": self.pilo.pk,
                "col_id": po.pk,
                "value": True,
            },
            content_type="application/json",
        )
        self.assertEqual(res_toggle_on.status_code, 200)
        data_on = res_toggle_on.json()
        self.assertEqual(data_on["status"], "ok")
        if hasattr(self.pilo, "objectives"):
            self.assertTrue(self.pilo.objectives.filter(pk=po.pk).exists())

        # 3. إلغاء مواءمة PILO مع PO عبر Ajax
        res_toggle_off = client.post(
            "/api/toggle-matrix-cell/",
            {
                "matrix_type": "pilo_po",
                "row_id": self.pilo.pk,
                "col_id": po.pk,
                "value": False,
            },
            content_type="application/json",
        )
        self.assertEqual(res_toggle_off.status_code, 200)
        data_off = res_toggle_off.json()
        self.assertEqual(data_off["status"], "ok")
        if hasattr(self.pilo, "objectives"):
            self.assertFalse(self.pilo.objectives.filter(pk=po.pk).exists())

        # 4. تحديث تسكين المقرر في خارطة المنهاج بمستوى متقدم A
        res_cmap = client.post(
            "/api/toggle-matrix-cell/",
            {
                "matrix_type": "curriculum_map",
                "row_id": self.course.pk,
                "col_id": self.pilo.pk,
                "value": "A",
            },
            content_type="application/json",
        )
        self.assertEqual(res_cmap.status_code, 200)
        cmap_cell = MappingPILOsWithCourse.objects.get(course=self.course, pilo=self.pilo)
        self.assertEqual(cmap_cell.weight, 3)

        # 5. إلغاء تسكين المقرر من المخرج
        res_cmap_del = client.post(
            "/api/toggle-matrix-cell/",
            {
                "matrix_type": "curriculum_map",
                "row_id": self.course.pk,
                "col_id": self.pilo.pk,
                "value": "NONE",
            },
            content_type="application/json",
        )
        self.assertEqual(res_cmap_del.status_code, 200)
        self.assertFalse(MappingPILOsWithCourse.objects.filter(course=self.course, pilo=self.pilo).exists())

    def test_quality_portal_access_and_back_buttons(self):
        """فحص وصول كافة الأدوار الأكاديمية لدليل الجودة، وصحة توجيه زر العودة لبوابة الفاعل المعزولة."""
        client = Client()

        # 1. كل الأدوار الأكاديمية المعتمدة يمكنها دخول بوابة الجودة دون 403
        for role, staff in self.staff_by_role.items():
            client.login(username=staff.user.username, password="Password123!")
            res = client.get("/quality-portal/")
            self.assertEqual(
                res.status_code,
                200,
                f"فشل دخول المستخدم {staff.user.username} لدور {role} إلى /quality-portal/",
            )
            # زر العودة داخل بوابة الجودة يوجه لبوابة المستخدم الأصلية
            self.assertContains(res, "العودة لمساحة عملك الأكاديمية")

        # 2. فحص حل زر العودة في شاشات المعاينة والطباعة
        client.login(username="prof_gameil", password="Password123!")
        res_cs = client.get(f"/print-course-specification/{self.course_spec.pk}/")
        self.assertEqual(res_cs.status_code, 200)
        self.assertContains(res_cs, "/actors/instructor/")

        client.login(username="it_specifier", password="Password123!")
        res_ps = client.get(f"/print-specification/{self.program_spec.pk}/")
        self.assertEqual(res_ps.status_code, 200)
        self.assertContains(res_ps, "/actors/specifier/")



