import io
from decimal import Decimal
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
from program_specs.models import (
    CoursesLinking,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
    ReferenceObjective,
    ReferenceProgram,
)
from program_specs.services.annexes_docx import generate_program_annexes_docx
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


class App2AdminAlignmentsAndWorkflowTests(TestCase):
    """
    اختبارات تنظيم موائمات app2 داخل Django Admin:
    1. التوليد والمزامنة التلقائية لسجلات المواءمات من app1 (sync_program_spec_alignments).
    2. تقسيم المخرجات المرجعية إلى 3 حقول مصنفة (جامعات / NARS / ABET) مع حفظها في حقل course_id الأصلي.
    3. التعبئة التلقائية للرموز والنصوص في نماذج المواءمة وتزامن خريطة المنهج (I / M / A).
    4. أوامر سير العمل وبوابات التحقق في ProgramSpecificationAdmin.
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
            level_code="L1_WF",
            level_number="1",
            academic_year_name="السنة الأولى",
            semester_number="1",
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
        self.admin_user = User.objects.create_superuser(
            username="admin_wf", email="admin@wf.local", password="pass12345_admin"
        )
        self.client = Client()
        self.client.force_login(self.admin_user)

    def _setup_complete_gates(self):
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

    def test_sync_alignments_action_populates_all_app2_tables(self):
        """التحقق من توليد سجلات المواءمة في app2 ومزامنة روابط خريطة المنهج تلقائياً."""
        self._setup_complete_gates()
        changelist_url = reverse("admin:program_specs_programspecification_changelist")
        resp = self.client.post(
            changelist_url,
            {"action": "action_sync_alignments", "_selected_action": [self.spec.pk]},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)

        self.assertEqual(
            ObjectivesLinkingMapping.objects.filter(program_specification_id=self.spec).count(),
            1,
        )
        self.assertEqual(
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=self.spec).count(),
            4,
        )
        self.assertEqual(
            CoursesLinking.objects.filter(program_specification_id=self.spec).count(),
            1,
        )
        # التأكد من ربط خلايا خريطة المنهج تلقائياً بسجلات CoursesLinking و LearningOutcomesLinkingMapping
        for cell in MappingPILOsWithCourse.objects.filter(course=self.course):
            self.assertIsNotNone(cell.courses_linking_id_id)
            self.assertIsNotNone(cell.learning_outcomes_linking_id_id)

    def test_categorized_pilo_alignment_form_merges_uni_nars_abet_into_course_id(self):
        """التحقق من حفظ الحقول المصنفة الثلاثة (جامعات / NARS / ABET) في الحقل الأصلي course_id وتعبئة النص تلقائياً."""
        from program_specs.models import LearningOutcomes

        self._setup_complete_gates()
        ref_uni = ReferenceProgram.objects.create(
            program_specification_id=self.spec,
            university_name="MIT",
            degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
            reference_type=ReferenceProgram.ReferenceTypes.PROGRAMS,
        )
        ref_nars = ReferenceProgram.objects.create(
            program_specification_id=self.spec,
            program_accrediting_body="NARS IT",
            degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
            reference_type=ReferenceProgram.ReferenceTypes.NARS,
        )
        ref_abet = ReferenceProgram.objects.create(
            program_specification_id=self.spec,
            program_accrediting_body="ABET CAC",
            degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
            reference_type=ReferenceProgram.ReferenceTypes.BODIES,
        )
        lo_uni = LearningOutcomes.objects.create(
            reference_program_id=ref_uni, outcome_code="U1", outcome_text="MIT Outcome"
        )
        lo_nars = LearningOutcomes.objects.create(
            reference_program_id=ref_nars, outcome_code="N1", outcome_text="NARS Outcome"
        )
        lo_abet = LearningOutcomes.objects.create(
            reference_program_id=ref_abet, outcome_code="SO1", outcome_text="ABET Outcome"
        )

        add_url = reverse("admin:program_specs_learningoutcomeslinkingmapping_add")
        pilo_a1 = self.pilos[0]
        resp = self.client.post(
            add_url,
            {
                "program_specification_id": self.spec.pk,
                "program_pilo": pilo_a1.pk,
                "pilos_type": pilo_a1.pilos_type,
                "plo_code": "",  # يُملأ تلقائياً من pilo_a1
                "final_version": "",  # يُملأ تلقائياً من pilo_a1
                "uni_reference_outcomes": [lo_uni.pk],
                "nars_reference_outcomes": [lo_nars.pk],
                "bodies_reference_outcomes": [lo_abet.pk],
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        created = LearningOutcomesLinkingMapping.objects.get(
            program_specification_id=self.spec, program_pilo=pilo_a1
        )
        self.assertEqual(created.plo_code, "A1")
        self.assertEqual(created.final_version, "المعرفة بالحوسبة")
        self.assertSetEqual(
            set(created.course_id.values_list("pk", flat=True)),
            {lo_uni.pk, lo_nars.pk, lo_abet.pk},
        )

    def test_admin_cannot_promote_when_gates_incomplete(self):
        """التحقق من منع الترحيل إلى app1 عبر Admin Action إذا كانت بوابات منطق البرنامج ناقصة."""
        changelist_url = reverse("admin:program_specs_programspecification_changelist")
        self.client.post(
            changelist_url,
            {"action": "action_promote_to_academic_structure", "_selected_action": [self.spec.pk]},
            follow=True,
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.DRAFT)

    def test_admin_promote_to_app1_when_gates_complete(self):
        """التحقق من نجاح ترحيل واعتماد مواءمات app2 إلى app1 بعد استيفاء المتطلبات 100%."""
        self._setup_complete_gates()
        changelist_url = reverse("admin:program_specs_programspecification_changelist")
        self.client.post(
            changelist_url,
            {"action": "action_promote_to_academic_structure", "_selected_action": [self.spec.pk]},
            follow=True,
        )
        self.spec.refresh_from_db()
        self.program.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.APPROVED)
        self.assertTrue(self.spec.is_active)
        self.assertIsNotNone(self.spec.last_approval_date)
        self.assertIsNotNone(self.program.approval_date)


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


class App2InteractivePortalTests(TestCase):
    """اختبارات شاملة لبوابة المعالج التفاعلي ذو الـ 5 خطوات ونقاط الحفظ الفوري في app2."""

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_P2",
            arabic_name="الجامعة النموذجية",
            english_name="Model University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.faculty = AcademicUnit.objects.create(
            code="FAC_P2",
            arabic_name="كلية الحاسبات",
            english_name="Faculty of Computing",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_P2",
            arabic_name="قسم تقنية المعلومات",
            english_name="IT Department",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.faculty,
        )
        self.inst = InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_P2",
            university_name_ar="الجامعة النموذجية",
            university_name_en="Model University",
            active_academic_year="2025/2026",
            is_initialized=True,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BIT_PORTAL",
            program_name="بكالوريوس تكنولوجيا المعلومات التفاعلي",
            degree_awarded="بكالوريوس",
            duration_years=4,
            mission="",
        )
        self.level1 = AcademicLevel.objects.create(
            level_code="L1_P2",
            level_number="1",
            academic_year_name="السنة الأولى",
            semester_number="1",
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="البرمجة والنظم",
            theme_code="1",
        )
        self.course = Course.objects.create(
            course_code="IT111_P2",
            arabic_name="برمجة الحاسوب 1",
            english_name="Computer Programming 1",
            lecture_hours=2,
            practical_hours=2,
            level_number=1,
            semester_number=1,
            domain=self.domain,
        )
        self.plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة البرنامج 2025",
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

        self.user = User.objects.create_superuser(
            username="prof_portal", email="prof@univ.edu.ye", password="SafePass123"
        )
        self.client = Client()

    def test_login_and_dashboard_and_create_spec_version(self):
        """التحقق من شاشة الدخول الرسمية وبوابة البرامج وإنشاء وثيقة التوصيف الأولى."""
        login_page = self.client.get(reverse("aqmas_login"))
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, "الجامعة النموذجية")

        # محاولة زيارة البوابة بدون تسجيل دخول تحول إلى /login/
        unauth_resp = self.client.get(reverse("program_specs:dashboard"))
        self.assertEqual(unauth_resp.status_code, 302)
        self.assertIn("/login/", unauth_resp["Location"])

        # تسجيل الدخول عبر النموذج الرسمي يوجّه لبوابة البرامج الموحدة (app1)
        post_login = self.client.post(
            reverse("aqmas_login"),
            {"username": "prof_portal", "password": "SafePass123"},
        )
        self.assertEqual(post_login.status_code, 302)
        self.assertEqual(post_login["Location"], reverse("academic_structure:programs_hub"))

        dash_resp = self.client.get(reverse("program_specs:dashboard"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, "بكالوريوس تكنولوجيا المعلومات التفاعلي")

        # إنشاء الإصدار الأول لوثيقة التوصيف
        create_resp = self.client.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk])
        )
        self.assertEqual(create_resp.status_code, 302)
        spec = ProgramSpecification.objects.get(academic_program_id=self.program)
        self.assertEqual(spec.version_number, 1)
        self.assertTrue(spec.is_active)
        self.assertTrue(
            CoursesLinking.objects.filter(
                program_specification_id=spec, program_course=self.course
            ).exists()
        )

    def test_full_5_steps_professor_journey_and_instant_apis(self):
        """محاكاة رحلة الدكتور الكاملة عبر الخطوات الـ 5 من المسودة حتى الاعتماد والترحيل بنسبة 100%."""
        self.client.force_login(self.user)
        self.client.post(reverse("program_specs:create_spec_version", args=[self.program.pk]))
        spec = ProgramSpecification.objects.get(academic_program_id=self.program)

        # --- الخطوة 1: الهوية + إضافة عضو لجنة + مشروع التخرج ---
        r_s1 = self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 1]))
        self.assertEqual(r_s1.status_code, 200)

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            {
                "action": "quick_add_staff",
                "staff_full_name": "أ.د. عبدالله الشامي",
                "staff_academic_rank": "أستاذ دكتور",
                "staff_specialization": "هندسة برمجيات",
            },
        )
        staff_member = AcademicStaff.objects.get(full_name="أ.د. عبدالله الشامي")
        self.assertIn(staff_member, spec.preparation_team.all())

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            {
                "action": "save_identity",
                "degree_type": ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                "study_system": ProgramSpecification.StudySystems.SEMESTER,
                "attendance_system": ProgramSpecification.AttendanceSystems.COMPLUSORY,
                "academic_year": "2025/2026",
                "duration_semesters": "8",
                "mission": "إعداد خريجين أكفاء في تقنية المعلومات لخدمة التنمية.",
                "introduction": "مقدمة شاملة حول البرنامج.",
                "preparation_team": [str(staff_member.pk)],
                "proj_item_title": ["التحليل والتصميم", "التنفيذ والمناقشة"],
                "proj_item_marks": ["40", "60"],
                "go_next": "1",
            },
        )
        spec.refresh_from_db()
        self.program.refresh_from_db()
        # التحقق من عزل المسودة: رسالة التوصيف محفوظة في مسودة app2 دون تغيير سجل app1 قبل الترحيل
        self.assertEqual(spec.mission, "إعداد خريجين أكفاء في تقنية المعلومات لخدمة التنمية.")
        self.assertEqual(self.program.mission, "")
        self.assertEqual(
            sum(i.marks_distribution for i in spec.project_assessment_items.all()), 100
        )

        # --- الخطوة 2: إضافة جامعة مرجعية + اللصق الجماعي من Word ---
        for tab_name in ("programs", "nars", "bodies"):
            self.assertEqual(
                self.client.get(
                    f"{reverse('program_specs:wizard_step', args=[spec.pk, 2])}?tab={tab_name}"
                ).status_code,
                200,
            )

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {
                "action": "add_reference",
                "ref_tab": "programs",
                "reference_type": "programs",
                "university_name": "الجامعة الأردنية",
                "country": "الأردن",
                "total_credit_hours": "132",
                "degree_type": ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            },
        )
        ref = ReferenceProgram.objects.get(
            program_specification_id=spec, university_name="الجامعة الأردنية"
        )

        # لصق جماعي للأهداف والمخرجات والمقررات من Word
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {
                "action": "bulk_paste_ref_objectives",
                "ref_tab": "programs",
                "ref_id": ref.pk,
                "objectives_text": "1. تأهيل الكوادر التقنية\n2. دعم البحث العلمي التطبيقي",
            },
        )
        self.assertEqual(ref.reference_objective.count(), 2)

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {
                "action": "bulk_paste_ref_outcomes",
                "ref_tab": "programs",
                "ref_id": ref.pk,
                "pilos_type": "A",
                "outcomes_bulk_text": "A1: Explain core computing concepts\nB1: Analyze complex IT problems",
            },
        )
        self.assertEqual(ref.learning_outcomes.count(), 2)

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {
                "action": "bulk_paste_ref_courses",
                "ref_tab": "programs",
                "ref_id": ref.pk,
                "courses_bulk_text": "Programming 1 | 3 | 1\nDatabases | 3 | 1",
            },
        )
        self.assertEqual(ref.course_reference_program.count(), 2)

        # --- الخطوة 3: الأهداف POs والمخرجات PILOs (A,B,C,D) والاستراتيجيات وسمات الخريج في المسودة ---
        for sub in ("pos", "pilos", "matrix", "strategies", "gas"):
            self.assertEqual(
                self.client.get(
                    f"{reverse('program_specs:wizard_step', args=[spec.pk, 3])}?tab={sub}"
                ).status_code,
                200,
            )

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {
                "action": "save_po",
                "subtab": "pos",
                "objective_code": "PO1",
                "final_objective_version": "إعداد مختصين متميزين في تكنولوجيا المعلومات",
            },
        )
        olm = ObjectivesLinkingMapping.objects.get(
            program_specification_id=spec, objective_code="PO1"
        )
        # لم يُرحّل إلى السجل الرسمي في app1 بعد
        self.assertEqual(ProgramObjective.objects.filter(academic_program_id=self.program).count(), 0)

        # ربط فوري لهدف البرنامج بالهدف المرجعي عبر AJAX JSON
        ref_obj = ref.reference_objective.first()
        api_ref_resp = self.client.post(
            reverse("program_specs:api_toggle_ref_link", args=[spec.pk]),
            data='{"kind":"po_ref","mapping_id":%d,"ref_item_id":%d}' % (olm.pk, ref_obj.pk),
            content_type="application/json",
        )
        self.assertEqual(api_ref_resp.json()["linked_count"], 1)

        # إضافة 4 مخرجات في المسودة تغطي المجالات الأربعة (A, B, C, D)
        for dom_code, txt in [
            ("A", "يشرح المبادئ النظرية للحوسبة"),
            ("B", "يحلل النظم البرمجية والشبكية"),
            ("C", "يبني تطبيقات عملية متكاملة"),
            ("D", "يتواصل بفعالية ضمن فرق العمل"),
        ]:
            self.client.post(
                reverse("program_specs:wizard_step", args=[spec.pk, 3]),
                {
                    "action": "save_pilo",
                    "subtab": "pilos",
                    "pilos_type": dom_code,
                    "plo_code": f"{dom_code}1",
                    "final_version": txt,
                },
            )

        draft_lols = list(
            LearningOutcomesLinkingMapping.objects.filter(
                program_specification_id=spec
            ).order_by("plo_code")
        )
        self.assertEqual(len(draft_lols), 4)
        # لم تُرحّل بعد إلى app1
        self.assertEqual(ProgramPILOs.objects.filter(academic_program_id=self.program).count(), 0)

        # مصفوفة PO x PILO بالنقر الفوري داخل المسودة (البوابة 3)
        po_pilo_resp = self.client.post(
            reverse("program_specs:api_toggle_po_pilo", args=[spec.pk]),
            data='{"po_id":%d,"pilo_id":%d}' % (olm.pk, draft_lols[0].pk),
            content_type="application/json",
        )
        self.assertTrue(po_pilo_resp.json()["gate3_passed"])

        # إضافة استراتيجية وربطها بالمخرج بالنقر الفوري
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {
                "action": "quick_add_strategy",
                "subtab": "strategies",
                "strategy_kind": "teaching",
                "strategy_name": "التعلم التطبيقي بالمعامل",
            },
        )
        ts = self.program.teaching_strategy.first()
        strat_resp = self.client.post(
            reverse("program_specs:api_toggle_pilo_strategy", args=[spec.pk]),
            data='{"pilo_id":%d,"kind":"teaching","strategy_id":%d}' % (draft_lols[0].pk, ts.pk),
            content_type="application/json",
        )
        self.assertTrue(strat_resp.json()["checked"])

        # إضافة سمة خريج في المسودة وربطها بالمخرج بالنقر الفوري
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {
                "action": "save_ga",
                "subtab": "gas",
                "title": "الكفاءة التقنية والمهنية",
            },
        )
        from program_specs.models import GraduateSpecification

        gs = GraduateSpecification.objects.get(program_specification_id=spec)
        ga_resp = self.client.post(
            reverse("program_specs:api_toggle_ga_pilo", args=[spec.pk]),
            data='{"ga_id":%d,"pilo_id":%d}' % (gs.pk, draft_lols[0].pk),
            content_type="application/json",
        )
        self.assertTrue(ga_resp.json()["mapped"])

        # --- الخطوة 4: خريطة المنهج بالنقر الواحد حتى مستوى الإتقان A (البوابة 4) ---
        for sub4 in ("cmap", "courses"):
            self.assertEqual(
                self.client.get(
                    f"{reverse('program_specs:wizard_step', args=[spec.pk, 4])}?tab={sub4}"
                ).status_code,
                200,
            )

        for lol_obj in draft_lols:
            for expected_code in ("I", "M", "A"):
                cmap_resp = self.client.post(
                    reverse("program_specs:api_cycle_curriculum_cell", args=[spec.pk]),
                    data='{"course_id":%d,"pilo_id":%d}' % (self.course.pk, lol_obj.pk),
                    content_type="application/json",
                )
                self.assertEqual(cmap_resp.json()["code"], expected_code)

        # قبل الضغط على الترحيل: سجل app1 الرسمي ما يزال معزولاً ونظيفاً
        self.assertEqual(ProgramPILOs.objects.filter(academic_program_id=self.program).count(), 0)

        # --- الخطوة 5: التحقق من اكتمال البوابات الـ 5 (100%) والاعتماد والترحيل الرسمي إلى app1 ---
        r_s5 = self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 5]))
        self.assertEqual(r_s5.status_code, 200)
        self.assertContains(r_s5, "100%")

        promote_resp = self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {"action": "promote_specification"},
        )
        self.assertEqual(promote_resp.status_code, 302)
        spec.refresh_from_db()
        self.program.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.APPROVED)
        # الآن بعد الاعتماد انتقلت الصيغة النهائية رسمياً إلى سجل app1!
        self.assertEqual(
            self.program.mission, "إعداد خريجين أكفاء في تقنية المعلومات لخدمة التنمية."
        )
        self.assertEqual(ProgramObjective.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(ProgramPILOs.objects.filter(academic_program_id=self.program).count(), 4)
        self.assertEqual(
            MappingPILOsWithCourse.objects.filter(
                pilo__academic_program_id=self.program
            ).count(),
            4,
        )
        self.assertTrue(
            WorkflowAuditLog.objects.filter(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                to_status=ApprovalStatus.APPROVED,
            ).exists()
        )

