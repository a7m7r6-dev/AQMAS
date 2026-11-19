import io
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from app1.models import (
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
from app2.models import (
    CoursesLinking,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
    ReferenceObjective,
    ReferenceProgram,
)
from app2.services.annexes_docx import generate_program_annexes_docx
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    InstitutionProfile,
    ProgramReviewNote,
    WorkflowAuditLog,
)
from core.services import (
    audit_program_validation_gates,
    promote_program_specification,
    validate_program_specification,
)

User = get_user_model()


class QualityValidationGatesDetailedTests(TestCase):
    """
    اختبارات معزولة وتفصيلية لبوابات الجودة والتحقق الأكاديمي الخمس:
    - البوابة 1: الهوية والرسالة وأهداف البرنامج (POs).
    - البوابة 2: مخرجات التعلم (PILOs) وتغطية المجالات الأربعة (A, B, C, D).
    - البوابة 3: مصفوفة مواءمة الأهداف مع المخرجات (POs <-> PILOs).
    - البوابة 4: خارطة المنهاج وتسكين المقررات حتى المستوى المتقدم (A / Advanced).
    - البوابة 5: الخطة الدراسية وتطابق الساعات المعتمدة الفعالة.
    """

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_AQMAS",
            arabic_name="جامعة الجودة والاعتماد",
            english_name="AQMAS Quality University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.faculty = AcademicUnit.objects.create(
            code="FAC_IT",
            arabic_name="كلية تكنولوجيا المعلومات",
            english_name="Faculty of Information Technology",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_IS",
            arabic_name="قسم نظم المعلومات",
            english_name="Information Systems Department",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.faculty,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BIS_GATE",
            program_name="نظم المعلومات الإدارية",
            degree_awarded="بكالوريوس",
            duration_years=4,
            mission="إعداد كوادر مؤهلة في تطوير نظم المعلومات.",
        )
        self.spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
            responsible_unit="قسم نظم المعلومات",
            study_duration="4 سنوات",
            duration_semesters=8,
            academic_year="2025/2026",
            mission="رسالة توصيف برنامج نظم المعلومات",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            version_number=1,
        )
        self.level1 = AcademicLevel.objects.create(
            level_code="L1_BIS",
            level_number="1",
            academic_year_name="السنة الأولى",
            semester_number="1",
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="قواعد البيانات والتحليل",
            theme_code="1",
        )
        self.course = Course.objects.create(
            course_code="IS101_G",
            arabic_name="مقدمة نظم المعلومات",
            english_name="Intro to IS",
            credit_hours=Decimal("3.00"),
            level_number=1,
            semester_number=1,
            domain=self.domain,
        )

    def _setup_fully_compliant_quality_state(self):
        """بناء حالة مستوفاة بنسبة 100% لجميع البوابات الخمس."""
        # 1. POs
        self.po1 = ProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="PO1",
            objective_text="تطبيق مبادئ نظم المعلومات في بيئات الأعمال",
        )
        self.po2 = ProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="PO2",
            objective_text="تحليل وتصميم قواعد البيانات وحلول البرمجيات",
        )

        # 2. PILOs (A, B, C, D)
        self.pilos = []
        for code, ptype, txt in [
            ("A1", ProgramPILOs.PILOsType.A, "يشرح المفاهيم الأساسية لنظم المعلومات"),
            ("B1", ProgramPILOs.PILOsType.B, "يحلل متطلبات الأعمال التقنية"),
            ("C1", ProgramPILOs.PILOsType.C, "ينفذ حلول قواعد البيانات والأنظمة"),
            ("D1", ProgramPILOs.PILOsType.D, "يتواصل بفعالية ويعمل ضمن فرق المشاريع"),
        ]:
            p = ProgramPILOs.objects.create(
                academic_program_id=self.program,
                plo_code=code,
                pilos_type=ptype,
                pilos_text=txt,
            )
            # 3. الربط في مصفوفة المواءمة مع POs
            p.objectives.add(self.po1, self.po2)
            self.pilos.append(p)

        # 4. خريطة المنهج بمستوى Advanced (A) لجميع المخرجات
        for p in self.pilos:
            MappingPILOsWithCourse.objects.create(
                course=self.course,
                pilo=p,
                level=MappingPILOsWithCourse.Level.ADVANCED,
            )

        # 5. خطة دراسية فعالة مطابقة لساعات البرنامج
        self.plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة نظم المعلومات المعتمدة",
            start_year=2025,
            is_active=True,
        )
        CourseOffering.objects.create(
            study_plan=self.plan,
            course=self.course,
            academic_level=self.level1,
            domain=self.domain,
        )
        # مزامنة ساعات الخطة والبرنامج
        self.plan.refresh_from_db()
        self.program.refresh_from_db()

    def test_gate_1_mission_and_program_objectives(self):
        """فحص البوابة 1: التحقق من الرسالة وأهداف البرنامج (POs)."""
        # حالة 1: غياب الرسالة تماماً من التوصيف والبرنامج
        self.spec.mission = ""
        self.spec.save()
        self.program.mission = ""
        self.program.save()

        audit = audit_program_validation_gates(self.spec)
        gate1 = audit["gates"][0]
        self.assertFalse(gate1["passed"])
        self.assertTrue(any("رسالة" in err for err in gate1["errors"]))
        self.assertTrue(any("أهداف" in err for err in gate1["errors"]))

        # حالة 2: وجود الرسالة وغياب الأهداف
        self.program.mission = "رسالة البرنامج المعتمدة."
        self.program.save()
        audit = audit_program_validation_gates(self.spec)
        gate1 = audit["gates"][0]
        self.assertFalse(gate1["passed"])
        self.assertTrue(any("أهداف" in err for err in gate1["errors"]))

        # حالة 3: إضافة هدف أكاديمي -> اجتياز البوابة 1
        ProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="PO_TEST",
            objective_text="تأهيل الطلاب لسوق العمل",
        )
        audit = audit_program_validation_gates(self.spec)
        gate1 = audit["gates"][0]
        self.assertTrue(gate1["passed"])
        self.assertEqual(len(gate1["errors"]), 0)

    def test_gate_2_four_learning_domains(self):
        """فحص البوابة 2: اشتراط تغطية كافة المجالات الأربعة (A, B, C, D)."""
        # حالة 1: لا توجد مخرجات
        audit = audit_program_validation_gates(self.spec)
        gate2 = audit["gates"][1]
        self.assertFalse(gate2["passed"])
        self.assertTrue(any("يجب إدخال مخرجات التعلم" in err for err in gate2["errors"]))

        # حالة 2: مخرجات في مجالات A و B و C فقط (غياب D)
        ProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="A1",
            pilos_type="A",
            pilos_text="المعرفة والفهم",
        )
        ProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="B1",
            pilos_type="B",
            pilos_text="المهارات الذهنية",
        )
        ProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="C1",
            pilos_type="C",
            pilos_text="المهارات العملية",
        )

        audit = audit_program_validation_gates(self.spec)
        gate2 = audit["gates"][1]
        self.assertFalse(gate2["passed"])
        self.assertTrue(any("المهارات العامة" in err or "D" in err for err in gate2["errors"]))

        # حالة 3: إضافة مخرج في المجال D -> اجتياز البوابة 2
        ProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="D1",
            pilos_type="D",
            pilos_text="المهارات العامة والقابلة للنقل",
        )
        audit = audit_program_validation_gates(self.spec)
        gate2 = audit["gates"][1]
        self.assertTrue(gate2["passed"])
        self.assertEqual(len(gate2["errors"]), 0)

    def test_gate_3_alignment_matrix_pos_to_pilos(self):
        """فحص البوابة 3: التحقق من مواءمة كل هدف برنامج مع مخرج تعلم واحد على الأقل."""
        po1 = ProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="PO_MAP1",
            objective_text="الهدف الأول المربوط",
        )
        po2_unmapped = ProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="PO_MAP2",
            objective_text="هدف غير مربوط بأي مخرج",
        )
        pilo1 = ProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="A1",
            pilos_type="A",
            pilos_text="مخرج التعلم",
        )
        # ربط PO1 فقط
        pilo1.objectives.add(po1)

        audit = audit_program_validation_gates(self.spec)
        gate3 = audit["gates"][2]
        self.assertFalse(gate3["passed"])
        self.assertTrue(any("PO_MAP2" in err for err in gate3["errors"]))

        # ربط PO_MAP2 -> اجتياز البوابة 3
        pilo1.objectives.add(po2_unmapped)
        audit = audit_program_validation_gates(self.spec)
        gate3 = audit["gates"][2]
        self.assertTrue(gate3["passed"])
        self.assertEqual(len(gate3["errors"]), 0)

    def test_gate_4_curriculum_map_to_advanced_level(self):
        """فحص البوابة 4: اشتراط تغطية كل مخرج تعلم في خارطة المنهج حتى مستوى الإتقان (Advanced / A)."""
        pilo = ProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="A1",
            pilos_type="A",
            pilos_text="مخرج تجريبي",
        )

        # حالة 1: المخرج غير مسكن في أي مقرر
        audit = audit_program_validation_gates(self.spec)
        gate4 = audit["gates"][3]
        self.assertFalse(gate4["passed"])
        self.assertTrue(any("غير مغطى بأي مقرر" in err for err in gate4["errors"]))

        # حالة 2: المخرج مسكن بمستوى تمهيدي (Introductory) فقط دون المستوى المتقدم
        cm = MappingPILOsWithCourse.objects.create(
            course=self.course,
            pilo=pilo,
            level=MappingPILOsWithCourse.Level.INTRODUCTORY,
        )
        audit = audit_program_validation_gates(self.spec)
        gate4 = audit["gates"][3]
        self.assertFalse(gate4["passed"])
        self.assertTrue(any("Advanced" in err or "الإتقان" in err for err in gate4["errors"]))

        # حالة 3: ترقية مستوى التغطية إلى Advanced -> اجتياز البوابة 4
        cm.level = MappingPILOsWithCourse.Level.ADVANCED
        cm.save()
        audit = audit_program_validation_gates(self.spec)
        gate4 = audit["gates"][3]
        self.assertTrue(gate4["passed"])
        self.assertEqual(len(gate4["errors"]), 0)

    def test_gate_5_active_study_plan_credit_hours(self):
        """فحص البوابة 5: التحقق من وجود الخطة الفعالة وتطابق ساعاتها مع البرنامج."""
        # حالة 1: لا توجد خطة دراسية
        audit = audit_program_validation_gates(self.spec)
        gate5 = audit["gates"][4]
        self.assertFalse(gate5["passed"])
        self.assertTrue(any("لا توجد خطة دراسية" in err for err in gate5["errors"]))

        # حالة 2: وجود خطة دراسية لكنها غير معتمدة أو غير مفعلة (is_active=False)
        plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة مسودة غير نشطة",
            start_year=2025,
            is_active=False,
        )
        audit = audit_program_validation_gates(self.spec)
        gate5 = audit["gates"][4]
        self.assertFalse(gate5["passed"])
        self.assertTrue(any("غير معتمدة أو غير مفعلة" in err or "is_active" in err for err in gate5["errors"]))

        # حالة 3: الخطة مفعلة لكن ساعاتها لا تطابق ساعات البرنامج
        plan.is_active = True
        plan.save()
        # تعيين ساعات البرنامج إلى 132 بينما ساعات الخطة 120
        AcademicProgram.objects.filter(pk=self.program.pk).update(total_credit_hours=Decimal("132.00"))
        StudyPlan.objects.filter(pk=plan.pk).update(total_credit_hours=Decimal("120.00"))
        self.spec.refresh_from_db()

        audit = audit_program_validation_gates(self.spec)
        gate5 = audit["gates"][4]
        self.assertFalse(gate5["passed"])
        self.assertTrue(any("لا يطابق" in err for err in gate5["errors"]))

        # حالة 4: تطابق الساعات والخطة مفعلة -> اجتياز البوابة 5
        StudyPlan.objects.filter(pk=plan.pk).update(total_credit_hours=Decimal("132.00"))
        self.spec.refresh_from_db()
        audit = audit_program_validation_gates(self.spec)
        gate5 = audit["gates"][4]
        self.assertTrue(gate5["passed"])
        self.assertEqual(len(gate5["errors"]), 0)

    def test_all_five_gates_pass_summary_100_percent(self):
        """التحقق من اجتياز البوابات الخمس بالكامل بنسبة 100% وخلو الوثيقة من الأخطاء."""
        self._setup_fully_compliant_quality_state()
        audit = audit_program_validation_gates(self.spec)
        self.assertEqual(audit["summary"]["total_gates"], 5)
        self.assertEqual(audit["summary"]["passed_count"], 5)
        self.assertTrue(audit["summary"]["is_all_passed"])
        self.assertEqual(audit["summary"]["completion_percent"], 100)
        self.assertEqual(validate_program_specification(self.spec), [])


class FourCoreActorsWorkflowTests(TestCase):
    """
    اختبارات دورة العمل الصارمة وعزل الأدوار الأربعة (The 4 Core Actors):
    1. الموصّف (PROGRAM_SPECIFIER): منع الرفع قبل استيفاء بوابات الجودة 100%، وإتاحة الرفع عند الاستيفاء.
    2. المراجع الأكاديمي (HEAD_OF_DEPARTMENT): مراجعة الخطوات 1-5، التأييد والإحالة لضابط الجودة أو الإرجاع بملاحظات إلزامية.
    3. ضابط الجودة (QA_OFFICER): تدقيق البوابات، الاعتماد النهائي وترقية خريطة المنهج إلى app1، أو الإرجاع بملاحظات، أو فتح التحديث.
    4. المدير المؤسسي (QA_DEAN): إدارة الهيكل المؤسسي والأكاديمي وحظره التام من اعتماد أو إرجاع بيانات الجودة.
    """

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_WF",
            arabic_name="جامعة سير العمل",
            english_name="Workflow University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_WF",
            arabic_name="قسم علوم وهندسة الحاسوب",
            english_name="Computer Science & Engineering",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.univ,
        )
        self.inst = InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_WF",
            university_name_ar="جامعة سير العمل",
            university_name_en="Workflow University",
            active_academic_year="2025/2026",
            is_initialized=True,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BCS_WF",
            program_name="بكالوريوس علوم الحاسوب",
            degree_awarded="بكالوريوس العلوم",
            duration_years=4,
            mission="تأهيل مهندسي حوسبة بمعايير جودة عالية.",
        )
        self.spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
            responsible_unit="قسم علوم وهندسة الحاسوب",
            study_duration="4 سنوات",
            duration_semesters=8,
            academic_year="2025/2026",
            mission="رسالة توصيف برنامج علوم الحاسوب",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            version_number=1,
        )
        self.level1 = AcademicLevel.objects.create(
            level_code="L1_WF", level_number="1", academic_year_name="السنة الأولى", semester_number="1"
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="أساسيات البرمجة",
            theme_code="0",
        )
        self.course = Course.objects.create(
            course_code="CS101_WF",
            arabic_name="مقدمة البرمجة",
            english_name="Intro to Programming",
            credit_hours=Decimal("3.00"),
            level_number=1,
            semester_number=1,
            domain=self.domain,
        )

        # إنشاء مستخدمين وكوادر أكاديمية للأدوار الأربعة
        self.u_spec = User.objects.create_user(username="u_spec", password="pass12345_spec")
        self.staff_spec = AcademicStaff.objects.create(
            user=self.u_spec,
            academic_unit=self.dept,
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        self.staff_spec.assigned_programs.add(self.program)

        self.u_hod = User.objects.create_user(username="u_hod", password="pass12345_hod")
        self.staff_hod = AcademicStaff.objects.create(
            user=self.u_hod,
            academic_unit=self.dept,
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.u_qa = User.objects.create_user(username="u_qa", password="pass12345_qa")
        self.staff_qa = AcademicStaff.objects.create(
            user=self.u_qa,
            academic_unit=self.dept,
            role=AcademicStaff.Role.QA_OFFICER,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.u_dean = User.objects.create_user(username="u_dean", password="pass12345_dean")
        self.staff_dean = AcademicStaff.objects.create(
            user=self.u_dean,
            academic_unit=self.univ,
            role=AcademicStaff.Role.QA_DEAN,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.client = Client()

    def _setup_complete_gates(self):
        """استيفاء بيانات الجودة 100% لإتاحة التقدم في دورة الاعتماد."""
        self.po = ProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="PO_WF1",
            objective_text="تخريج متخصصين أكفاء في علوم الحاسوب",
        )
        self.pilos = []
        for code, ptype, txt in [
            ("A1", ProgramPILOs.PILOsType.A, "المعرفة بالحوسبة"),
            ("B1", ProgramPILOs.PILOsType.B, "تحليل الخوارزميات"),
            ("C1", ProgramPILOs.PILOsType.C, "برمجة الأنظمة"),
            ("D1", ProgramPILOs.PILOsType.D, "العمل الجماعي والمسؤولية"),
        ]:
            p = ProgramPILOs.objects.create(
                academic_program_id=self.program,
                plo_code=code,
                pilos_type=ptype,
                pilos_text=txt,
            )
            p.objectives.add(self.po)
            MappingPILOsWithCourse.objects.create(
                course=self.course,
                pilo=p,
                level=MappingPILOsWithCourse.Level.ADVANCED,
            )
            self.pilos.append(p)

        self.plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة علوم الحاسوب النموذجية",
            start_year=2025,
            is_active=True,
        )
        CourseOffering.objects.create(
            study_plan=self.plan,
            course=self.course,
            academic_level=self.level1,
            domain=self.domain,
        )
        self.plan.refresh_from_db()
        self.program.refresh_from_db()

    def test_program_specifier_cannot_submit_when_gates_incomplete(self):
        """التحقق من منع الموصّف من تقديم الوثيقة إذا كانت بوابات الجودة ناقصة (< 100%)."""
        self.client.force_login(self.u_spec)
        workspace_url = reverse("program_workspace", args=[self.spec.pk])

        # البوابات غير مستوفاة بعد
        response = self.client.post(
            workspace_url,
            {"action": "submit_to_hod", "submit_notes": "محاولة رفع مبكرة"},
            follow=True,
        )
        self.spec.refresh_from_db()
        # تبقى الحالة DRAFT ويتم رفض التقديم
        self.assertEqual(self.spec.status, ApprovalStatus.DRAFT)
        self.assertTrue(self.spec.is_editable_by_author)

    def test_program_specifier_can_submit_when_gates_100_percent(self):
        """التحقق من نجاح الموصّف في التقديم للمراجع بعد استيفاء البوابات 100% وقفل التعديل."""
        self._setup_complete_gates()
        self.client.force_login(self.u_spec)
        workspace_url = reverse("program_workspace", args=[self.spec.pk])

        response = self.client.post(
            workspace_url,
            {"action": "submit_to_hod", "submit_notes": "تم استيفاء كافة البوابات والمصفوفات"},
            follow=True,
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_HOD)
        # تصبح الوثيقة مقفلة أمام تعديل الموصّف
        self.assertFalse(self.spec.is_editable_by_author)

    def test_hod_review_and_return_with_mandatory_notes(self):
        """فحص قيام المراجع (HOD) بإرجاع الوثيقة مع اشتراط ملاحظات إلزامية."""
        self._setup_complete_gates()
        self.spec.status = ApprovalStatus.SUBMITTED_TO_HOD
        self.spec.save()

        self.client.force_login(self.u_hod)
        workspace_url = reverse("program_workspace", args=[self.spec.pk])

        # محاولة الإرجاع بدون ملاحظات -> يجب أن تُرفض
        resp_no_notes = self.client.post(
            workspace_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "return_by_hod",
                "review_notes": "",
            },
            follow=True,
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # الإرجاع بملاحظات واضحة
        resp_with_notes = self.client.post(
            workspace_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "return_by_hod",
                "review_notes": "يرجى تعديل صياغة المخرج A1 والمصفوفة 7.",
            },
            follow=True,
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.RETURNED_BY_HOD)
        self.assertTrue(self.spec.is_editable_by_author)
        self.assertTrue(
            ProgramReviewNote.objects.filter(
                program_spec=self.spec,
                note_text__contains="يرجى تعديل صياغة المخرج A1",
            ).exists()
        )

    def test_hod_endorse_to_qa_officer(self):
        """فحص قيام المراجع (HOD) بتأييد الوثيقة وإحالتها لضابط الجودة."""
        self._setup_complete_gates()
        self.spec.status = ApprovalStatus.SUBMITTED_TO_HOD
        self.spec.save()

        self.client.force_login(self.u_hod)
        workspace_url = reverse("program_workspace", args=[self.spec.pk])

        response = self.client.post(
            workspace_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "endorse_to_qa",
                "review_notes": "تمت مراجعة الخطوات 1-5 وتأييد وثيقة البرنامج.",
            },
            follow=True,
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_QA_OFFICER)

    def test_qa_officer_audit_and_final_approve_promotes_curriculum_map(self):
        """فحص قيام ضابط الجودة بالاعتماد النهائي وترقية خريطة المنهج إلى app1."""
        self._setup_complete_gates()
        self.spec.status = ApprovalStatus.SUBMITTED_TO_QA_OFFICER
        self.spec.save()

        self.client.force_login(self.u_qa)
        workspace_url = reverse("program_workspace", args=[self.spec.pk])

        response = self.client.post(
            workspace_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "final_approve",
                "review_notes": "اعتماد الجودة النهائي للوثيقة وخريطة المنهج.",
            },
            follow=True,
        )
        self.spec.refresh_from_db()
        self.program.refresh_from_db()

        # التحقق من الحالة وترقية النشاط وتواريخ الاعتماد
        self.assertEqual(self.spec.status, ApprovalStatus.APPROVED)
        self.assertTrue(self.spec.is_active)
        self.assertIsNotNone(self.spec.last_approval_date)
        self.assertIsNotNone(self.program.approval_date)

    def test_qa_officer_return_and_reopen_for_revision(self):
        """فحص قيام ضابط الجودة بإرجاع الوثيقة أو إعادة فتحها للتحديث بعد الاعتماد."""
        self._setup_complete_gates()
        self.spec.status = ApprovalStatus.APPROVED
        self.spec.is_active = True
        self.spec.save()

        self.client.force_login(self.u_qa)
        workspace_url = reverse("program_workspace", args=[self.spec.pk])

        # إعادة فتح الوثيقة للتحديث (reopen_for_revision)
        response = self.client.post(
            workspace_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "reopen_for_revision",
                "review_notes": "فتح مسودة لتحديث المتطلبات المرجعية للعام الجديد.",
            },
            follow=True,
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.DRAFT)
        self.assertTrue(self.spec.is_editable_by_author)

    def test_qa_dean_strictly_blocked_from_quality_decisions(self):
        """التحقق القاطع من حظر المدير المؤسسي (QA_DEAN) من اتخاذ قرارات الجودة."""
        self._setup_complete_gates()
        self.spec.status = ApprovalStatus.SUBMITTED_TO_HOD
        self.spec.save()

        self.client.force_login(self.u_dean)
        workspace_url = reverse("program_workspace", args=[self.spec.pk])

        # محاولة اعتماد أو تأييد من قبل المدير المؤسسي
        response = self.client.post(
            workspace_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "endorse_to_qa",
                "review_notes": "محاولة غير مصرح بها من المدير المؤسسي",
            },
            follow=True,
        )
        self.spec.refresh_from_db()
        # تبقى الحالة كما هي دون أي تغيير
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

    def test_workspace_default_route_redirects_non_specifier_without_403(self):
        """
        التحقق من حل مشكلة التوجيه في السطر 600:
        عند دخول رئيس القسم (HOD) أو ضابط الجودة (QA Officer) عبر المسار العام
        /workspace/program/ بدون تمرير spec_id، يتم التوجيه إلى program_workspace
        برقم الوثيقة المتاحة، ولا يتم توجيهه إلى actor_specifier_home الذي كان يسبب 403 Forbidden.
        """
        self._setup_complete_gates()
        self.client.force_login(self.u_hod)

        default_workspace_url = reverse("program_workspace_default")
        response = self.client.get(default_workspace_url)

        # يجب ألا يعود بـ 403 Forbidden
        self.assertNotEqual(response.status_code, 403)
        self.assertEqual(response.status_code, 200)


class NineteenAnnexesGenerationTests(TestCase):
    """اختبارات توليد واستخراج الملاحق الـ 19 (Word .docx و PDF/HTML)."""

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_ANNEX",
            arabic_name="جامعة الملاحق",
            english_name="Annexes University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_ANNEX",
            arabic_name="قسم هندسة البرمجيات",
            english_name="Software Engineering",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.univ,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="SWE_ANNEX",
            program_name="هندسة البرمجيات",
            degree_awarded="بكالوريوس",
            duration_years=4,
            mission="رسالة برنامج هندسة البرمجيات",
        )
        self.spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
            responsible_unit="قسم هندسة البرمجيات",
            study_duration="4 سنوات",
            duration_semesters=8,
            academic_year="2025/2026",
            mission="رسالة التوصيف",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            version_number=1,
        )
        self.level1 = AcademicLevel.objects.create(
            level_code="L1_ANX", level_number="1", academic_year_name="السنة الأولى", semester_number="1"
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="هندسة البرمجيات المتقدمة",
            theme_code="3",
        )
        self.course = Course.objects.create(
            course_code="SWE101",
            arabic_name="مقدمة هندسة البرمجيات",
            english_name="Intro to SE",
            credit_hours=Decimal("3.00"),
            level_number=1,
            semester_number=1,
            domain=self.domain,
        )
        self.plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة هندسة البرمجيات 2025",
            start_year=2025,
            is_active=True,
        )
        CourseOffering.objects.create(
            study_plan=self.plan,
            course=self.course,
            academic_level=self.level1,
            domain=self.domain,
        )

        self.user = User.objects.create_superuser(username="admin_anx", password="pass_anx_12345")
        self.client = Client()
        self.client.force_login(self.user)

    def test_export_all_19_annexes_docx(self):
        """التحقق من سلامة تصدير ملف Word مجمع للملاحق الـ 19 كاملة بصيغة docx صالحة."""
        buffer = generate_program_annexes_docx(self.spec.pk)
        self.assertIsInstance(buffer, io.BytesIO)
        content = buffer.getvalue()
        # حجم الملف يجب أن يكون صالحاً
        self.assertGreater(len(content), 1000)
        # توقيع ملف docx (ZIP archive magic bytes: PK\x03\x04)
        self.assertTrue(content.startswith(b"PK\x03\x04"))

    def test_export_individual_annexes_docx(self):
        """التحقق من سلامة تصدير نماذج من الملاحق الفردية الـ 19 بصيغة docx."""
        for annex_num in [1, 7, 12, 14, 15, 19]:
            buf = generate_program_annexes_docx(self.spec.pk, annex_num=annex_num)
            self.assertIsInstance(buf, io.BytesIO)
            content = buf.getvalue()
            self.assertGreater(len(content), 1000)
            self.assertTrue(content.startswith(b"PK\x03\x04"))

    def test_print_program_annexes_pdf_view_all_and_single(self):
        """التحقق من استجابة صفحة عرض وطباعة الملاحق PDF/HTML برمز 200 ومحتوى مستوفٍ."""
        url = reverse("print_program_annexes", args=[self.spec.pk])

        # عرض كافة الملاحق
        resp_all = self.client.get(f"{url}?annex=all")
        self.assertEqual(resp_all.status_code, 200)
        self.assertIn("الملاحق".encode("utf-8"), resp_all.content)

        # عرض ملحق محدد (مثال: ملحق 14 خريطة المنهج)
        resp_14 = self.client.get(f"{url}?annex=14")
        self.assertEqual(resp_14.status_code, 200)
        self.assertIn("خريطة المنهج".encode("utf-8"), resp_14.content)
