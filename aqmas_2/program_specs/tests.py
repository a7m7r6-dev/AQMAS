import base64
from decimal import Decimal
import io
import json

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from academic_structure.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AssessmentStrategy as AcadAssessmentStrategy,
    Course as AcadCourse,
    CourseOffering as AcadCourseOffering,
    Domain as AcadDomain,
    FacilityRequired as AcadFacilityRequired,
    GraduateAttribute as AcadGraduateAttribute,
    ProgramAssessment as AcadProgramAssessment,
    ProgramGradingScale as AcadProgramGradingScale,
    ProgramObjective as AcadProgramObjective,
    ProgramPILOs as AcadProgramPILOs,
    ProgramPolicy as AcadProgramPolicy,
    PromisingJob as AcadPromisingJob,
    StudyPlan as AcadStudyPlan,
    TeachingStrategy as AcadTeachingStrategy,
)
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    InstitutionProfile,
    WorkflowAuditLog,
    WorkflowNotification,
)
from core.services import (
    approve_and_promote_program_specification,
    approve_program_specification_version,
    audit_program_validation_gates,
    validate_program_specification,
)
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceObjective,
    ReferenceProgram,
    ReviewerNote,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecPILOsType,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)
from program_specs.services.annexes_docx import generate_program_annexes_docx
from program_specs.services.program_spec_docx import generate_spec_version_docx

User = get_user_model()


class QualityValidationGatesDetailedTests(TestCase):
    """
    اختبارات معزولة وتفصيلية لبوابات الجودة الخمس داخل program_specs فقط:
    تتحقق أيضاً من أن بيانات academic_structure لا تؤثر إطلاقاً على بوابات program_specs.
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
            mission="رسالة موجودة في academic_structure فقط لا يجب أن تُقرأ في program_specs",
        )
        self.spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
            responsible_unit="قسم نظم المعلومات",
            study_duration="4 سنوات",
            duration_semesters=8,
            academic_year="2025/2026",
            mission="رسالة توصيف برنامج نظم المعلومات",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            version_number=1,
        )
        self.domain = SpecDomain.objects.create(
            program_specification=self.spec,
            domain_name="قواعد البيانات والتحليل",
            theme_code="1",
        )
        self.course = CoursesLinking.objects.create(
            program_specification_id=self.spec,
            course_code="IS1111",
            final_course_name="مقدمة نظم المعلومات",
            english_name="Intro to IS",
            lecture_hours=2,
            practical_hours=2,
            level_number=1,
            semester_number=1,
            domain_id=self.domain,
            order_in_domain=1,
        )

    def _ensure_step2_step3_foundation(self):
        update_fields = []
        if not ((self.spec.introduction or "").strip() or (self.spec.specification_text or "").strip()):
            self.spec.introduction = "مقدمة توصيف برنامج نظم المعلومات."
            update_fields.append("introduction")
        if update_fields:
            self.spec.save(update_fields=update_fields)
        if not self.spec.spec_teaching_strategies.exists():
            SpecTeachingStrategy.objects.create(
                program_specification=self.spec, strategy_name="المحاضرات", order=1
            )
        if not self.spec.spec_assessment_strategies.exists():
            SpecAssessmentStrategy.objects.create(
                program_specification=self.spec, strategy_name="الاختبارات", order=1
            )
        if not self.spec.spec_policies.exists():
            SpecProgramPolicy.objects.create(
                program_specification=self.spec, policy_title="سياسة الحضور", policy_text="75%", order=1
            )
        if not self.spec.spec_facilities.exists():
            SpecFacilityRequired.objects.create(
                program_specification=self.spec, facility_type="مختبر", facility_name="معمل نظم المعلومات", order=1
            )
        if not self.spec.spec_program_assessments.exists():
            SpecProgramAssessment.objects.create(
                program_specification=self.spec, assessment_type="الطلبة", sample="100%", instruments_used="استبيان", order=1
            )
        if not self.spec.spec_grading_scales.exists():
            SpecGradingScale.objects.create(
                program_specification=self.spec,
                grade_ar="راسب",
                grade_en="F",
                min_score=Decimal("0.00"),
                max_score=Decimal("49.99"),
                is_passing=False,
                order=1,
            )
            SpecGradingScale.objects.create(
                program_specification=self.spec,
                grade_ar="ناجح",
                grade_en="P",
                min_score=Decimal("50.00"),
                max_score=Decimal("100.00"),
                is_passing=True,
                order=2,
            )
        if not self.spec.reference_program.exists():
            ReferenceProgram.objects.create(
                program_specification_id=self.spec,
                reference_type="programs",
                university_name="جامعة مرجعية",
                program_name="Ref IS",
            )

    def _setup_fully_compliant_quality_state(self):
        self._ensure_step2_step3_foundation()
        self.spec.target_credit_hours = Decimal("3.00")
        self.spec.save(update_fields=["target_credit_hours"])

        self.po1 = ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            objective_code="PO1",
            final_objective_version="تطبيق مبادئ نظم المعلومات في بيئات الأعمال",
        )
        self.po2 = ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            objective_code="PO2",
            final_objective_version="تحليل وتصميم قواعد البيانات وحلول البرمجيات",
        )

        self.pilos = []
        for code, ptype, txt in [
            ("A1", SpecPILOsType.A, "يشرح المفاهيم الأساسية لنظم المعلومات"),
            ("B1", SpecPILOsType.B, "يحلل متطلبات الأعمال التقنية"),
            ("C1", SpecPILOsType.C, "ينفذ حلول قواعد البيانات والأنظمة"),
            ("D1", SpecPILOsType.D, "يتواصل بفعالية ويعمل ضمن فرق المشاريع"),
        ]:
            p = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=self.spec,
                plo_code=code,
                pilos_type=ptype,
                final_version=txt,
            )
            self.po1.learning_outcomes_linking_id.add(p)
            self.po2.learning_outcomes_linking_id.add(p)
            MappingPILOsWithCourse.objects.create(
                courses_linking_id=self.course,
                learning_outcomes_linking_id=p,
                level=MappingPILOsWithCourse.Level.ADVANCED,
            )
            self.pilos.append(p)

    def test_gate_1_mission_and_program_objectives_strictly_isolated(self):
        """البوابة 1 تقرأ فقط من program_specs ولا تعتمد على بيانات academic_structure."""
        # حتى مع وجود أهداف ورسالة في academic_structure، تظل البوابة 1 غير مستوفاة ما دامت spec فارغة
        AcadProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="ACAD_PO1",
            objective_text="هدف داخل academic_structure فقط",
        )
        self.spec.mission = ""
        self.spec.save()

        audit = audit_program_validation_gates(self.spec)
        gate1 = audit["gates"][0]
        self.assertFalse(gate1["passed"])
        self.assertTrue(any("رسالة" in err for err in gate1["errors"]))
        self.assertTrue(any("أهداف" in err for err in gate1["errors"]))

        self.spec.mission = "رسالة الإصدار داخل program_specs."
        self.spec.save()
        self._ensure_step2_step3_foundation()
        ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            objective_code="PO1",
            final_objective_version="هدف موصّف داخل program_specs",
        )
        audit = audit_program_validation_gates(self.spec)
        self.assertTrue(audit["gates"][0]["passed"])

    def test_gate_2_four_learning_domains(self):
        audit = audit_program_validation_gates(self.spec)
        self.assertFalse(audit["gates"][1]["passed"])

        for code, ptype in [("A1", "A"), ("B1", "B"), ("C1", "C")]:
            LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=self.spec,
                plo_code=code,
                pilos_type=ptype,
                final_version=f"نص {code}",
            )
        audit = audit_program_validation_gates(self.spec)
        self.assertFalse(audit["gates"][1]["passed"])
        self.assertTrue(any("D" in err for err in audit["gates"][1]["errors"]))

        LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            plo_code="D1",
            pilos_type="D",
            final_version="المهارات العامة",
        )
        self.assertTrue(audit_program_validation_gates(self.spec)["gates"][1]["passed"])

    def test_gate_3_alignment_matrix_pos_to_pilos(self):
        po1 = ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec, objective_code="PO1", final_objective_version="الهدف الأول"
        )
        po2 = ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec, objective_code="PO2", final_objective_version="هدف غير مربوط"
        )
        pilo1 = LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=self.spec, plo_code="A1", pilos_type="A", final_version="مخرج التعلم"
        )
        po1.learning_outcomes_linking_id.add(pilo1)

        audit = audit_program_validation_gates(self.spec)
        self.assertFalse(audit["gates"][2]["passed"])
        self.assertTrue(any("PO2" in err for err in audit["gates"][2]["errors"]))

        po2.learning_outcomes_linking_id.add(pilo1)
        self.assertTrue(audit_program_validation_gates(self.spec)["gates"][2]["passed"])

    def test_gate_4_curriculum_map_to_advanced_level(self):
        pilo = LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=self.spec, plo_code="A1", pilos_type="A", final_version="مخرج تجريبي"
        )
        self.assertFalse(audit_program_validation_gates(self.spec)["gates"][3]["passed"])

        cm = MappingPILOsWithCourse.objects.create(
            courses_linking_id=self.course,
            learning_outcomes_linking_id=pilo,
            level=MappingPILOsWithCourse.Level.INTRODUCTORY,
        )
        audit = audit_program_validation_gates(self.spec)
        self.assertFalse(audit["gates"][3]["passed"])
        self.assertTrue(any("الإتقان" in err or "M/A" in err for err in audit["gates"][3]["errors"]))

        cm.level = MappingPILOsWithCourse.Level.ADVANCED
        cm.save()
        self.assertTrue(audit_program_validation_gates(self.spec)["gates"][3]["passed"])

    def test_gate_5_spec_courses_credit_hours_and_domain_limit(self):
        # مطابقة الساعات المستهدفة
        self.spec.target_credit_hours = Decimal("120.00")
        self.spec.save()
        audit = audit_program_validation_gates(self.spec)
        self.assertFalse(audit["gates"][4]["passed"])
        self.assertTrue(any("لا يطابق" in err for err in audit["gates"][4]["errors"]))

        self.spec.target_credit_hours = Decimal("3.00")
        self.spec.save()
        self.assertTrue(audit_program_validation_gates(self.spec)["gates"][4]["passed"])

        # اختبار قيد حد الـ 9 مقررات لكل مجال علمي داخل program_specs
        for i in range(2, 10):
            CoursesLinking.objects.create(
                program_specification_id=self.spec,
                final_course_name=f"مقرر {i}",
                domain_id=self.domain,
                order_in_domain=i,
                lecture_hours=3,
            )
        cl_10 = CoursesLinking(
            program_specification_id=self.spec,
            final_course_name="مقرر عاشر مخالف",
            domain_id=self.domain,
            order_in_domain=9,
            lecture_hours=3,
        )
        with self.assertRaises(ValidationError):
            cl_10.full_clean()

        # مقرر بدون مجال (اختياري) يُسمح به دون خطأ
        cl_no_dom = CoursesLinking(
            program_specification_id=self.spec,
            final_course_name="ثقافة إسلامية بدون مجال",
            domain_id=None,
            lecture_hours=2,
        )
        cl_no_dom.full_clean()
        cl_no_dom.save()
        self.assertIsNone(cl_no_dom.domain_id)

    def test_all_five_gates_pass_summary_100_percent(self):
        self._setup_fully_compliant_quality_state()
        audit = audit_program_validation_gates(self.spec)
        self.assertEqual(audit["summary"]["passed_count"], 5)
        self.assertTrue(audit["summary"]["is_all_passed"])
        self.assertEqual(validate_program_specification(self.spec), [])


class StandaloneIsolationAndCloningTests(TestCase):
    """
    اختبارات العزل الصارم 100% بين program_specs و academic_structure:
    - إنشاء إصدار جديد يبدأ فارغاً تماماً دون استيراد أي بيانات من academic_structure.
    - اعتماد الإصدار في الخطوة 6 أو Admin لا يرحّل ولا يكتب أي سجل في academic_structure.
    - استنساخ إصدار v2 من v1 يتم حصراً داخل program_specs.
    """

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_ISO",
            arabic_name="جامعة العزل",
            english_name="Isolation University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_ISO",
            arabic_name="قسم الذكاء الاصطناعي",
            english_name="AI Department",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.univ,
        )
        InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_ISO",
            university_name_ar="جامعة العزل",
            university_name_en="Isolation University",
            active_academic_year="2025/2026",
            is_initialized=True,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BAI_ISO",
            program_name="بكالوريوس الذكاء الاصطناعي",
            degree_awarded="بكالوريوس",
            duration_years=4,
            mission="رسالة أصلية في academic_structure",
        )
        # بيانات غنية داخل academic_structure للتأكد من عدم استيرادها أو تعديلها أبداً
        self.acad_po = AcadProgramObjective.objects.create(
            academic_program_id=self.program,
            objective_id="ACAD_PO1",
            objective_text="هدف موجود في academic_structure فقط",
        )
        self.acad_pilo = AcadProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="A1",
            pilos_type="A",
            pilos_text="مخرج موجود في academic_structure فقط",
        )
        self.acad_ts = AcadTeachingStrategy.objects.create(
            academic_program_id=self.program,
            teaching_strategy_name="استراتيجية في academic_structure فقط",
        )
        self.acad_dom = AcadDomain.objects.create(
            academic_program_id=self.program,
            domain_name="مجال في academic_structure فقط",
            theme_code="1",
        )
        self.acad_course = AcadCourse.objects.create(
            course_code="AI1111",
            arabic_name="مقرر في academic_structure فقط",
            english_name="Acad Course",
            lecture_hours=3,
            level_number=1,
            semester_number=1,
            domain=self.acad_dom,
        )
        lvl = AcadStudyPlan.objects.create(
            academic_program_id=self.program, study_name="خطة acad", start_year=2025, is_active=True
        )
        alvl = AcademicLevel.objects.create(level_code="L1_ISO", level_number="1", semester_number="1")
        AcadCourseOffering.objects.create(study_plan=lvl, course=self.acad_course, academic_level=alvl)

        self.user = User.objects.create_superuser("iso_admin", "iso@test.local", "Pass12345")
        self.client = Client()
        self.client.force_login(self.user)

    def test_new_spec_starts_100_percent_empty_and_approval_never_writes_to_academic_structure(self):
        # 1. إنشاء v1 جديد — يجب أن يبدأ فارغاً 100% دون استيراد أي سجل من academic_structure
        resp = self.client.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk]),
            {"clone_mode": "blank"},
        )
        self.assertEqual(resp.status_code, 302)
        spec = ProgramSpecification.objects.get(academic_program_id=self.program, version_number=1)

        self.assertEqual(spec.mission or "", "")
        self.assertEqual(spec.spec_domains.count(), 0)
        self.assertEqual(spec.spec_teaching_strategies.count(), 0)
        self.assertEqual(spec.derived_objectives.count(), 0)
        self.assertEqual(spec.derived_pilos.count(), 0)
        self.assertEqual(spec.derived_courses.count(), 0)

        # 2. تعبئة الإصدار داخل program_specs واعتماده
        spec.mission = "رسالة جديدة خاصة بإصدار v1 داخل program_specs"
        spec.save()
        dom = SpecDomain.objects.create(program_specification=spec, theme_code="2", domain_name="تعلم الآلة")
        ts = SpecTeachingStrategy.objects.create(program_specification=spec, strategy_name="مختبرات AI")
        as_ = SpecAssessmentStrategy.objects.create(program_specification=spec, strategy_name="مشروع تطبيقي")
        po = ObjectivesLinkingMapping.objects.create(
            program_specification_id=spec, objective_code="PO1", final_objective_version="هدف خاص بـ v1"
        )
        cl = CoursesLinking.objects.create(
            program_specification_id=spec,
            final_course_name="تعلم الآلة التطبيقي",
            english_name="Applied ML",
            domain_id=dom,
            lecture_hours=3,
            level_number=3,
            semester_number=1,
            order_in_domain=1,
        )
        for code in ("A1", "B1", "C1", "D1"):
            lol = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=spec, plo_code=code, pilos_type=code[0], final_version=f"مخرج {code}"
            )
            po.learning_outcomes_linking_id.add(lol)
            MappingPILOsWithCourse.objects.create(
                courses_linking_id=cl,
                learning_outcomes_linking_id=lol,
                level=MappingPILOsWithCourse.Level.ADVANCED,
            )

        # قبل الاعتماد (في مرحلة المسودة): academic_structure لم يتغير بحرف أو سجل واحد!
        self.program.refresh_from_db()
        self.assertEqual(self.program.mission, "رسالة أصلية في academic_structure")
        self.assertIsNone(self.program.approval_date)
        self.assertEqual(AcadProgramObjective.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadProgramPILOs.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadCourse.objects.count(), 1)

        # عند الاعتماد الرسمي: تترحّل الصياغات النهائية تلقائياً إلى academic_structure (Smart Upsert)
        stats = approve_program_specification_version(spec)
        spec.refresh_from_db()
        self.program.refresh_from_db()

        self.assertEqual(spec.status, ApprovalStatus.APPROVED)
        self.assertTrue(spec.is_active)
        self.assertEqual(self.program.mission, "رسالة جديدة خاصة بإصدار v1 داخل program_specs")
        self.assertIsNotNone(self.program.approval_date)
        self.assertGreaterEqual(stats["objectives"], 1)
        self.assertEqual(stats["pilos"], 4)
        self.assertEqual(stats["courses"], 1)
        self.assertTrue(
            AcadProgramObjective.objects.filter(
                academic_program_id=self.program, objective_id="PO1"
            ).exists()
        )
        self.assertEqual(AcadProgramPILOs.objects.filter(academic_program_id=self.program).count(), 4)
        self.assertEqual(AcadStudyPlan.objects.filter(academic_program_id=self.program, is_active=True).count(), 1)

        # 3. استنساخ v2 من v1 داخل program_specs فقط
        self.client.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk]),
            {"clone_mode": "clone"},
        )
        spec_v2 = ProgramSpecification.objects.get(academic_program_id=self.program, version_number=2)
        self.assertEqual(spec_v2.mission, spec.mission)
        self.assertEqual(spec_v2.spec_domains.count(), 1)
        self.assertEqual(spec_v2.spec_teaching_strategies.count(), 1)
        self.assertEqual(spec_v2.spec_assessment_strategies.count(), 1)
        self.assertEqual(spec_v2.derived_objectives.count(), 1)
        self.assertEqual(spec_v2.derived_pilos.count(), 4)
        self.assertEqual(spec_v2.derived_courses.count(), 1)
        self.assertEqual(
            MappingPILOsWithCourse.objects.filter(
                courses_linking_id__program_specification_id=spec_v2
            ).count(),
            4,
        )

        # 4. إنشاء v3 فارغ تماماً
        self.client.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk]),
            {"clone_mode": "blank"},
        )
        spec_v3 = ProgramSpecification.objects.get(academic_program_id=self.program, version_number=3)
        self.assertEqual(spec_v3.derived_courses.count(), 0)
        self.assertEqual(spec_v3.derived_pilos.count(), 0)


class NineteenAnnexesGenerationTests(TestCase):
    """اختبارات توليد الملاحق الـ 19 ووثيقة CAQA المعزولة (Word .docx و PDF/HTML) من program_specs فقط."""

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
        )
        self.spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
            responsible_unit="قسم هندسة البرمجيات",
            study_duration="4 سنوات",
            duration_semesters=8,
            academic_year="2025/2026",
            mission="رسالة التوصيف",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            version_number=1,
        )
        self.domain = SpecDomain.objects.create(
            program_specification=self.spec,
            domain_name="هندسة البرمجيات المتقدمة",
            theme_code="3",
        )
        self.course = CoursesLinking.objects.create(
            program_specification_id=self.spec,
            course_code="SW1131",
            final_course_name="مقدمة هندسة البرمجيات",
            english_name="Intro to SE",
            lecture_hours=2,
            practical_hours=2,
            level_number=1,
            semester_number=1,
            domain_id=self.domain,
            order_in_domain=1,
            course_spec_url="https://example.edu/specs/SW1131.pdf",
        )

        self.user = User.objects.create_superuser(username="admin_anx", password="pass_anx_12345")
        self.client = Client()
        self.client.force_login(self.user)

    def test_export_all_19_annexes_and_isolated_caqa_docx(self):
        buffer = generate_program_annexes_docx(self.spec.pk)
        content = buffer.getvalue()
        self.assertGreater(len(content), 1000)
        self.assertTrue(content.startswith(b"PK\x03\x04"))

        main_doc = generate_spec_version_docx(self.spec.pk).getvalue()
        self.assertGreater(len(main_doc), 1000)
        self.assertTrue(main_doc.startswith(b"PK\x03\x04"))

        # التحقق من مسارات CAQA المعزولة لإصدار الوثيقة
        self.assertEqual(self.client.get(reverse("program_specs:spec_caqa_ar", args=[self.spec.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("program_specs:spec_caqa_en", args=[self.spec.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("program_specs:spec_export_docx", args=[self.spec.pk])).status_code, 200)

    def test_isolated_caqa_alignment_matrices_render(self):
        """التحقق من عرض مصفوفات GA×PILO وPO×PILO وPILO×Strategies وخارطة المنهاج في CAQA المعزول (عربي وإنجليزي)."""
        import re

        po = ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            objective_code="PO1",
            final_objective_version="تأهيل خريجين متميزين في هندسة البرمجيات.",
        )
        pilo_a1 = LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            pilos_type=LearningOutcomesLinkingMapping.PILOsType.A,
            plo_code="A1",
            final_version="إظهار معرفة واسعة بمفاهيم هندسة البرمجيات.",
        )
        po.learning_outcomes_linking_id.add(pilo_a1)

        pilo_b1 = LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            pilos_type=LearningOutcomesLinkingMapping.PILOsType.B,
            plo_code="B1",
            final_version="تحليل وتصميم أنظمة برمجية معقدة.",
        )

        ga1 = GraduateSpecification.objects.create(
            program_specification_id=self.spec,
            attribute_code="GA1",
            title="Knowledgeable (واسع الاطلاع)",
            description="يمتلك قاعدة معرفية رصينة.",
            order=1,
        )
        ga1.learning_outcomes_linking_id.add(pilo_a1)

        ts = SpecTeachingStrategy.objects.create(
            program_specification=self.spec,
            strategy_name="المحاضرات التفاعلية",
            description="شرح المفاهيم الأساسية.",
            order=1,
        )
        ast = SpecAssessmentStrategy.objects.create(
            program_specification=self.spec,
            strategy_name="الاختبارات الفصلية",
            description="قياس الاستيعاب.",
            order=1,
        )
        psa = PILOStrategyAlignment.objects.create(
            program_specification=self.spec,
            pilo_linking=pilo_a1,
        )
        psa.spec_teaching_strategies.add(ts)
        psa.spec_assessment_strategies.add(ast)

        MappingPILOsWithCourse.objects.create(
            courses_linking_id=self.course,
            learning_outcomes_linking_id=pilo_a1,
            level="I",
        )
        MappingPILOsWithCourse.objects.create(
            courses_linking_id=self.course,
            learning_outcomes_linking_id=pilo_b1,
            level="P",
        )

        for url_name in ("program_specs:spec_caqa_ar", "program_specs:spec_caqa_en"):
            resp = self.client.get(reverse(url_name, args=[self.spec.pk]))
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode("utf-8")

            # GA × PILO
            ga_m = re.search(r"(?:GA × PILO|Graduate Attributes × PILOs).*?</table>", html, re.S)
            self.assertIsNotNone(ga_m, f"GA×PILO table missing in {url_name}")
            ga_html = ga_m.group(0)
            self.assertIn("GA1", ga_html)
            self.assertIn("Knowledgeable (واسع الاطلاع)", ga_html)
            self.assertEqual(len(re.findall(r"✓|✔", ga_html)), 1)

            # PO × PILO
            po_m = re.search(
                r"(?:مصفوفة مواءمة أهداف البرنامج|Program Objectives \(POs\) × PILOs).*?</table>",
                html,
                re.S,
            )
            self.assertIsNotNone(po_m, f"PO×PILO table missing in {url_name}")
            po_html = po_m.group(0)
            self.assertIn("PO1", po_html)
            self.assertIn("A1", po_html)
            self.assertEqual(len(re.findall(r"✓|✔", po_html)), 1)

            # PILO × Strategies
            st_m = re.search(
                r"(?:PILO × Strategies|Alignment of PILOs with Teaching).*?</table>",
                html,
                re.S,
            )
            self.assertIsNotNone(st_m, f"PILO×Strategies table missing in {url_name}")
            st_html = st_m.group(0)
            self.assertIn("المحاضرات التفاعلية", st_html)
            self.assertIn("الاختبارات الفصلية", st_html)
            self.assertNotIn("لا توجد مواءمة مسجلة", st_html)
            self.assertNotIn("No PILO-strategy alignments recorded", st_html)

            # Curriculum Map
            cm_m = re.search(r"(?:خارطة المنهاج|Curriculum Map).*?</table>", html, re.S)
            self.assertIsNotNone(cm_m, f"Curriculum Map table missing in {url_name}")
            cm_html = cm_m.group(0)
            self.assertIn("SW1131", cm_html)
            self.assertEqual(len(re.findall(r">(?:I|P|M/A)<", cm_html)), 2)

    def test_export_individual_annexes_docx(self):
        for annex_num in [1, 7, 12, 14, 15, 18, 19]:
            buf = generate_program_annexes_docx(self.spec.pk, annex_num=annex_num)
            self.assertTrue(buf.getvalue().startswith(b"PK\x03\x04"))

    def test_custom_11_annex_export_modifications_docx_and_html(self):
        """التحقق من التعديلات الـ 11 على الملاحق (1، 2، 3، 6، 7، 11، 12، 13، 14، 15، 18) بالكامل من program_specs."""
        import docx as py_docx
        from PIL import Image

        img_buf = io.BytesIO()
        Image.new("RGB", (60, 40), color=(30, 58, 138)).save(img_buf, format="PNG")
        b64_png = base64.b64encode(img_buf.getvalue()).decode("ascii")
        self.spec.annex1_rich_content = (
            '<h2>معايير دولية منسقة</h2>'
            '<p>فقرة اختبار غنية بالتنسيق <strong>عريض</strong>.</p>'
            f'<p><img src="data:image/png;base64,{b64_png}" width="50%"></p>'
        )
        self.spec.save()

        uni_ref = ReferenceProgram.objects.create(
            program_specification_id=self.spec,
            reference_type="programs",
            degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
            university_name="King Fahd University",
            program_name="BS in Computer & IT",
            faculty="College of Computing",
            department="IT Dept",
            country="Saudi Arabia",
            program_accrediting_body="ABET-CAC",
            url="https://kfupm.edu.sa",
            total_credit_hours=132,
            study_duration="4 Years",
            study_system="Semester",
            program_takeaways="ملاحظة استرشادية لا يجوز ظهورها في ملحق 2",
        )
        ro1 = ReferenceObjective.objects.create(
            reference_program_id=uni_ref, objective_order=1, objective_text="Prepare computing leaders."
        )
        ro2 = ReferenceObjective.objects.create(
            reference_program_id=uni_ref, objective_order=2, objective_text="Promote lifelong research."
        )
        lo_u1 = LearningOutcomes.objects.create(
            reference_program_id=uni_ref, outcome_code="SO1", outcome_text="Analyze complex problems.", pilos_type="A"
        )
        lo_u2 = LearningOutcomes.objects.create(
            reference_program_id=uni_ref, outcome_code="SO2", outcome_text="Design computing solutions.", pilos_type="A"
        )

        body_ref = ReferenceProgram.objects.create(
            program_specification_id=self.spec,
            reference_type="bodies",
            degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
            university_name="ABET CAC",
            program_accrediting_body="ABET IT ILOS",
        )
        abet_i = LearningOutcomes.objects.create(
            reference_program_id=body_ref, outcome_code="i", outcome_text="Use current techniques.", pilos_type="A"
        )
        abet_j = LearningOutcomes.objects.create(
            reference_program_id=body_ref, outcome_code="j", outcome_text="Apply core IT practices.", pilos_type="A"
        )

        olm = ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            objective_code="PO1",
            final_objective_version="تأهيل خريجين متميزين في هندسة وتكنولوجيا المعلومات.",
        )
        olm.reference_Objective_id.add(ro1, ro2)

        lol = LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            plo_code="A1",
            pilos_type="A",
            final_version="Demonstrate strong knowledge of IT principles.",
        )
        lol.course_id.add(lo_u1, lo_u2, abet_i, abet_j)
        olm.learning_outcomes_linking_id.add(lol)

        MappingPILOsWithCourse.objects.create(
            courses_linking_id=self.course,
            learning_outcomes_linking_id=lol,
            level=MappingPILOsWithCourse.Level.ADVANCED,
        )

        def _all_tables_txt(doc_obj):
            body_tbls = [
                t
                for t in doc_obj.tables[2:]
                if "التوقيع:" not in "\n".join(c.text for r in t.rows for c in r.cells)
                and "الموصّف / فريق الإعداد" not in "\n".join(c.text for r in t.rows for c in r.cells)
                and len(t.columns) >= 2
            ]
            return body_tbls, "\n".join(c.text for tbl in body_tbls for row in tbl.rows for c in row.cells)

        d1 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=1))
        self.assertIn("معايير دولية منسقة", "\n".join(p.text for p in d1.paragraphs))
        self.assertGreaterEqual(len(d1.inline_shapes), 1)

        d2 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=2))
        d2_tbls, d2_txt = _all_tables_txt(d2)
        self.assertEqual(len(d2_tbls[0].columns), 7)
        self.assertIn("BS in Computer & IT", d2_txt)
        self.assertIn("ABET-CAC", d2_txt)
        self.assertNotIn("ملاحظة استرشادية لا يجوز ظهورها", d2_txt)

        d3 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=3))
        _, d3_txt = _all_tables_txt(d3)
        self.assertIn("Analyze complex problems.", d3_txt)
        self.assertIn("Design computing solutions.", d3_txt)

        d6 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=6))
        _, d6_txt = _all_tables_txt(d6)
        self.assertIn("Prepare computing leaders.", d6_txt)
        self.assertIn("Promote lifelong research.", d6_txt)

        d7 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=7))
        d7_tbls, _ = _all_tables_txt(d7)
        self.assertEqual(len(d7_tbls), 2)

        d11 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=11))
        d11_tbls, d11_txt = _all_tables_txt(d11)
        self.assertEqual(len(d11_tbls[0].columns), 4)
        self.assertIn("i, j", d11_txt)

        d13 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=13))
        d13_tbls, _ = _all_tables_txt(d13)
        self.assertEqual(len(d13_tbls[-1].columns), 5)

        d14 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=14))
        _, d14_txt = _all_tables_txt(d14)
        self.assertIn("M/A", d14_txt)

        d15 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=15))
        d15_tbls, _ = _all_tables_txt(d15)
        self.assertEqual(len(d15_tbls[0].columns), 10)

        d18 = py_docx.Document(generate_program_annexes_docx(self.spec.pk, annex_num=18))
        d18_tbls, d18_txt = _all_tables_txt(d18)
        self.assertEqual(len(d18_tbls[0].columns), 4)
        self.assertIn("SW1131", d18_txt)

        resp = self.client.get(f"{reverse('print_program_annexes', args=[self.spec.pk])}?annex=all")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("https://example.edu/specs/SW1131.pdf", html)


class SixStepsInteractivePortalTests(TestCase):
    """
    محاكاة رحلة الدكتور الموصّف الكاملة عبر الخطوات الـ 6 داخل program_specs:
    - التأسيس القبلي في الخطوة 2 (المجالات + طرق التدريس والتقييم + السياسات + سلم التقديرات + المرافق + التقييم)
    - المرجعيات وملحق 1 في الخطوة 3
    - المواءمة أولاً ← الصياغة النهائية ← إخفاء العناصر المستخدمة تلقائياً في الخطوتين 4 و 5
    - إرسال الإصدار للمراجع ثم الاعتماد النهائي من ضابط الجودة والترحيل إلى academic_structure
    """

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_P6",
            arabic_name="الجامعة النموذجية",
            english_name="Model University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.faculty = AcademicUnit.objects.create(
            code="FAC_P6",
            arabic_name="كلية الحاسبات",
            english_name="Faculty of Computing",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_P6",
            arabic_name="قسم تقنية المعلومات",
            english_name="IT Department",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.faculty,
        )
        InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_P6",
            university_name_ar="الجامعة النموذجية",
            university_name_en="Model University",
            active_academic_year="2025/2026",
            is_initialized=True,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BIT_P6",
            program_name="بكالوريوس تكنولوجيا المعلومات",
            degree_awarded="بكالوريوس",
            duration_years=4,
            mission="",
        )
        self.user = User.objects.create_superuser("prof6", "prof6@univ.edu.ye", "SafePass123")
        self.client = Client()
        self.client.force_login(self.user)

    def test_full_6_step_align_first_synthesize_and_hide_consumed_journey(self):
        # إنشاء v1 فارغ 100%
        self.client.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk]),
            {"clone_mode": "blank"},
        )
        spec = ProgramSpecification.objects.get(academic_program_id=self.program, version_number=1)

        # --- الخطوة 1: الهوية والرسالة والساعات المستهدفة ---
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 1])).status_code, 200)
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            {
                "action": "save_identity",
                "degree_type": ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                "study_system": ProgramSpecification.StudySystems.SEMESTER,
                "attendance_system": ProgramSpecification.AttendanceSystems.COMPULSORY,
                "academic_year": "2025/2026",
                "duration_semesters": "8",
                "target_credit_hours": "3",
                "passing_grade": "50",
                "mission": "إعداد خريجين أكفاء في تقنية المعلومات.",
                "introduction": "مقدمة البرنامج.",
                "proj_item_title": ["التحليل", "التنفيذ"],
                "proj_item_marks": ["40", "60"],
            },
        )
        spec.refresh_from_db()
        self.assertEqual(spec.target_credit_hours, Decimal("3.00"))

        # --- الخطوة 2: التأسيس القبلي (المجالات + طرق التدريس والتقييم + السياسات + سلم التقديرات + المرافق + التقييم) ---
        for t2 in ("domains", "strategies", "policies", "facilities"):
            self.assertEqual(
                self.client.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 2])}?tab={t2}").status_code,
                200,
            )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "save_spec_domain", "subtab": "domains", "theme_code": "1", "domain_name": "البرمجة والنظم"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {
                "action": "add_spec_strategy",
                "subtab": "strategies",
                "strategy_kind": "teaching",
                "bulk_strategies": "المحاضرات التفاعلية\nالتطبيق العملي\nالتعلم القائم على المشاريع",
            },
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {
                "action": "add_spec_strategy",
                "subtab": "strategies",
                "strategy_kind": "assessment",
                "bulk_strategies": "الاختبارات التحريرية\nالاختبارات العملية",
            },
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_policy", "subtab": "policies", "policy_title": "سياسة الحضور", "policy_text": "75% كحد أدنى"},
        )
        for grade_ar, grade_en, mn, mx, ps in [
            ("ممتاز", "Excellent", "90", "100", "1"),
            ("ناجح", "Pass", "50", "89", "1"),
            ("راسب", "Fail", "0", "49", "0"),
        ]:
            self.client.post(
                reverse("program_specs:wizard_step", args=[spec.pk, 2]),
                {
                    "action": "add_spec_grading",
                    "subtab": "policies",
                    "grade_ar": grade_ar,
                    "grade_en": grade_en,
                    "min_score": mn,
                    "max_score": mx,
                    "is_passing": ps,
                },
            )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_facility", "subtab": "facilities", "facility_type": "معمل", "facility_name": "معمل البرمجة 1"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_assessment", "subtab": "facilities", "assessment_type": "الخريجون", "instruments_used": "استبيان", "sample": "الكل"},
        )
        self.assertEqual(spec.spec_domains.count(), 1)
        self.assertEqual(spec.spec_teaching_strategies.count(), 3)
        self.assertEqual(spec.spec_assessment_strategies.count(), 2)
        self.assertEqual(spec.spec_policies.count(), 1)
        self.assertEqual(spec.spec_grading_scales.count(), 3)
        self.assertEqual(spec.spec_facilities.count(), 1)
        self.assertEqual(spec.spec_program_assessments.count(), 1)

        # --- الخطوة 3: إضافة جامعة مرجعية + أهداف + مخرجات + مقررات ---
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {
                "action": "add_reference",
                "ref_tab": "programs",
                "reference_type": "programs",
                "university_name": "الجامعة الأردنية",
                "program_name": "بكالوريوس تقنية المعلومات",
                "program_accrediting_body": "ABET",
                "degree_type": ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            },
        )
        ref = ReferenceProgram.objects.get(program_specification_id=spec, university_name="الجامعة الأردنية")
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "bulk_paste_ref_objectives", "ref_tab": "programs", "ref_id": ref.pk, "objectives_text": "1. هدف مرجعي أول\n2. هدف مرجعي ثانٍ"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "bulk_paste_ref_outcomes", "ref_tab": "programs", "ref_id": ref.pk, "pilos_type": "A", "outcomes_bulk_text": "A1: Explain IT fundamentals\nB1: Analyze systems"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "bulk_paste_ref_courses", "ref_tab": "programs", "ref_id": ref.pk, "courses_bulk_text": "Programming 1 | 2 | 2\nDatabases | 3 | 0"},
        )

        ro1, ro2 = list(ref.reference_objective.order_by("objective_order"))
        lo1, lo2 = list(ref.learning_outcomes.order_by("pk"))
        rc1, rc2 = list(ref.course_reference_program.order_by("pk"))

        # --- الخطوة 4: المواءمة أولاً ← صياغة PO1 ثم التحقق من إخفاء ro1 وبقاء ro2 متاحاً ---
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 4]),
            {
                "action": "save_po",
                "subtab": "pos",
                "sync_ref_checkboxes": "1",
                "ref_objective_ids": [str(ro1.pk)],
                "objective_code": "PO1",
                "final_objective_version": "صياغة نهائية للهدف الأول",
            },
        )
        olm = ObjectivesLinkingMapping.objects.get(program_specification_id=spec, objective_code="PO1")
        self.assertIn(ro1, olm.reference_Objective_id.all())

        # التحقق من أن ro1 أصبح مخفياً (data-consumed="1" و is-consumed-hidden) بينما ro2 متاح
        r_s4_pos = self.client.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 4])}?tab=pos")
        self.assertEqual(r_s4_pos.status_code, 200)
        self.assertContains(r_s4_pos, "متاح للمواءمة: 1")
        self.assertContains(r_s4_pos, "تمت مواءمتها (مخفية): 1")
        self.assertContains(r_s4_pos, "is-consumed-hidden")

        # صياغة 4 مخرجات (A1 مرتبط بـ lo1، و B1/C1/D1)
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 4]),
            {
                "action": "save_pilo",
                "subtab": "pilos",
                "sync_ref_checkboxes": "1",
                "ref_outcome_ids": [str(lo1.pk)],
                "pilos_type": "A",
                "plo_code": "A1",
                "final_version": "يشرح أساسيات تقنية المعلومات",
            },
        )
        r_s4_pilos = self.client.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 4])}?tab=pilos")
        self.assertContains(r_s4_pilos, "مواءَمة سابقاً (مخفية): 1")

        for dom_c, txt in [("B", "يحلل النظم"), ("C", "يبني الأنظمة"), ("D", "يعمل ضمن فريق")]:
            self.client.post(
                reverse("program_specs:wizard_step", args=[spec.pk, 4]),
                {"action": "save_pilo", "subtab": "pilos", "pilos_type": dom_c, "plo_code": f"{dom_c}1", "final_version": txt},
            )
        lols = list(LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).order_by("plo_code"))

        # مصفوفة PO×PILO + استراتيجيات + GA
        po_pilo_resp = self.client.post(
            reverse("program_specs:api_toggle_po_pilo", args=[spec.pk]),
            data='{"olm_id":%d,"lol_id":%d}' % (olm.pk, lols[0].pk),
            content_type="application/json",
        )
        self.assertTrue(po_pilo_resp.json()["gate3_passed"])

        ts = spec.spec_teaching_strategies.first()
        strat_resp = self.client.post(
            reverse("program_specs:api_toggle_pilo_strategy", args=[spec.pk]),
            data='{"lol_id":%d,"kind":"teaching","strategy_id":%d}' % (lols[0].pk, ts.pk),
            content_type="application/json",
        )
        self.assertTrue(strat_resp.json()["checked"])

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 4]),
            {"action": "save_ga", "subtab": "gas", "title": "الكفاءة التقنية"},
        )
        gs = GraduateSpecification.objects.get(program_specification_id=spec)
        self.assertEqual(gs.attribute_code, "GA1")

        # --- الخطوة 5: مواءمة مقررات المرجع أولاً ← صياغة بطاقة المقرر النهائي ← إخفاء rc1 ---
        dom1 = spec.spec_domains.first()
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {
                "action": "save_spec_course",
                "subtab": "courses",
                "sync_ref_checkboxes": "1",
                "ref_course_ids": [str(rc1.pk)],
                "final_course_name": "برمجة الحاسوب (1)",
                "english_name": "Computer Programming I",
                "domain_id": str(dom1.pk),
                "level_number": "1",
                "semester_number": "1",
                "order_in_domain": "1",
                "lecture_hours": "2",
                "practical_hours": "2",
                "tutorial_hours": "0",
                "training_hours": "0",
                "course_type": "mandatory",
                "course_source": "program",
                "course_nature": "course",
                "elective_mode": "not_elective",
            },
        )
        cl = CoursesLinking.objects.get(program_specification_id=spec)
        self.assertEqual(cl.credit_hours, Decimal("3.00"))
        self.assertEqual(cl.course_code, "CO1111")
        self.assertIn(rc1, cl.course_id.all())

        r_s5_crs = self.client.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 5])}?tab=courses")
        self.assertContains(r_s5_crs, "مرجعي متاح: 1")
        self.assertContains(r_s5_crs, "مواءَم سابقاً (مخفي): 1")
        self.assertEqual(self.client.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 5])}?tab=plan").status_code, 200)
        self.assertEqual(self.client.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 5])}?tab=cmap").status_code, 200)

        # خريطة المنهج بالنقرة الواحدة (I -> P -> M/A)
        for lol_obj in lols:
            for exp in ("I", "P", "M/A"):
                r_cm = self.client.post(
                    reverse("program_specs:api_cycle_curriculum_cell", args=[spec.pk]),
                    data='{"course_linking_id":%d,"lol_id":%d}' % (cl.pk, lol_obj.pk),
                    content_type="application/json",
                )
                self.assertEqual(r_cm.json()["code"], exp)

        # قبل الاعتماد: academic_structure معزول 100% وفارغ تماماً!
        self.program.refresh_from_db()
        self.assertEqual(self.program.mission, "")
        self.assertEqual(AcadProgramObjective.objects.filter(academic_program_id=self.program).count(), 0)
        self.assertEqual(AcadProgramPILOs.objects.filter(academic_program_id=self.program).count(), 0)
        self.assertEqual(AcadCourse.objects.count(), 0)

        # --- الخطوة 6: اكتمال البوابات الـ 5 (100%) ثم دورة الاعتماد عبر المراجع وضابط الجودة ---
        r_s6 = self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 6]))
        self.assertEqual(r_s6.status_code, 200)
        self.assertContains(r_s6, "100%")

        # لا يُسمح بالاعتماد المباشر من مسودة حتى للمدير قبل المرور بالمراجع الأكاديمي
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 6]),
            {"action": "approve_specification"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.DRAFT)

        # تنفيذ مسار الحوكمة الكامل: إرسال للمراجع -> إحالة لضابط الجودة -> اعتماد وترحيل
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 6]),
            {"action": "submit_to_reviewer"},
        )
        self.client.post(
            reverse("program_specs:reviewer_submit_decision", args=[spec.pk]),
            {"decision": "approve_review_to_qa"},
        )
        r_app = self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 6]),
            {"action": "approve_specification"},
        )
        self.assertEqual(r_app.status_code, 302)
        spec.refresh_from_db()
        self.program.refresh_from_db()

        self.assertEqual(spec.status, ApprovalStatus.APPROVED)
        # بعد الاعتماد: ترحّلت كافة الصياغات النهائية تلقائياً إلى academic_structure!
        self.assertEqual(self.program.mission, "إعداد خريجين أكفاء في تقنية المعلومات.")
        self.assertEqual(AcadProgramObjective.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadProgramPILOs.objects.filter(academic_program_id=self.program).count(), 4)
        self.assertEqual(AcadCourse.objects.count(), 1)
        self.assertTrue(
            AcadStudyPlan.objects.filter(academic_program_id=self.program, is_active=True).exists()
        )
        self.assertTrue(
            WorkflowAuditLog.objects.filter(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                to_status=ApprovalStatus.APPROVED,
            ).exists()
        )

    def test_create_program_and_spec_directly_and_delete_draft(self):
        """التحقق من إغلاق الإنشاء المكرر في program_specs وحصر الإنشاء في /manage/، مع بقاء حذف المسودة."""
        r_dash = self.client.get(reverse("program_specs:dashboard"))
        self.assertEqual(r_dash.status_code, 200)
        self.assertNotContains(r_dash, "1. الهيكل الأكاديمي")

        # المسار المكرر /program-specs/programs/create/ أُزيل نهائياً
        r_old_create = self.client.post("/program-specs/programs/create/", {"program_code": "BS_OLD"})
        self.assertEqual(r_old_create.status_code, 404)

        # الإنشاء الرسمي للبرنامج والمسودة الأولى يتم حصراً عبر /manage/?tab=programs
        r_create = self.client.post(
            f"{reverse('system_admin:dashboard')}?tab=programs",
            {
                "action": "save_program",
                "tab": "programs",
                "academic_unit_id": str(self.dept.pk),
                "program_name": "بكالوريوس الأمن السيبراني",
                "program_code": "BS_CYB",
                "degree_type": ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                "target_credit_hours": "132",
                "duration_years": "4",
                "academic_year": "2026/2027",
                "open_initial_spec": "1",
            },
        )
        self.assertEqual(r_create.status_code, 302)
        cyb_prog = AcademicProgram.objects.get(program_code="BS_CYB")
        cyb_spec = ProgramSpecification.objects.get(academic_program_id=cyb_prog)
        self.assertEqual(cyb_spec.version_number, 1)
        self.assertEqual(cyb_spec.target_credit_hours, Decimal("132.00"))
        self.assertEqual(cyb_spec.derived_courses.count(), 0)
        self.assertEqual(cyb_spec.spec_domains.count(), 0)
        self.assertEqual(AcadCourse.objects.count(), 0)

        # حذف المسودة بنجاح
        r_del = self.client.post(reverse("program_specs:delete_draft_spec", args=[cyb_spec.pk]))
        self.assertEqual(r_del.status_code, 302)
        self.assertFalse(ProgramSpecification.objects.filter(pk=cyb_spec.pk).exists())


class StrictWorkflowAndZeroPresetsTests(TestCase):
    """
    اختبارات صارمة لمتطلبات:
    1. منع البيانات المسبقة أو أزرار التعبئة التلقائية تماماً.
    2. فرض سير العمل الإلزامي المتسلسل (1 -> 2 -> 3 -> 4 -> 5 -> 6) في GET و POST و AJAX.
    3. شمولية النظام لكافة كليات وتخصصات الجامعة دون تحيّز لتخصص تقنية المعلومات أو نصوص الملاحق المبالغ فيها.
    """

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_MED",
            arabic_name="الجامعة الوطنية",
            english_name="National University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.faculty = AcademicUnit.objects.create(
            code="FAC_MED",
            arabic_name="كلية الطب والعلوم الصحية",
            english_name="Faculty of Medicine",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_MED",
            arabic_name="قسم الطب البشري",
            english_name="General Medicine Department",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.faculty,
        )
        InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_MED",
            university_name_ar="الجامعة الوطنية",
            university_name_en="National University",
            active_academic_year="2026/2027",
            is_initialized=True,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="MED_DOC",
            program_name="بكالوريوس الطب والجراحة",
            degree_awarded="بكالوريوس",
            duration_years=6,
        )
        self.user = User.objects.create_superuser("dean_med", "dean@univ.edu", "SecurePass123")
        self.client = Client()
        self.client.force_login(self.user)

    def test_zero_preset_data_and_blank_spec_creation(self):
        """التحقق من غياب أي بيانات مسبقة أو أزرار تعبئة تلقائية في البوابة."""
        self.client.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk]),
            {"clone_mode": "blank"},
        )
        spec = ProgramSpecification.objects.get(academic_program_id=self.program, version_number=1)

        # حقول الوثيقة الجديدة فارغة بدون قيم ثابتة مسبقة
        self.assertEqual(spec.program_type, "")
        self.assertEqual(spec.study_duration, "")
        self.assertEqual(spec.language_of_instruction, "")
        self.assertEqual(spec.place_implementation, "")
        self.assertEqual(spec.responsible_unit, "")
        self.assertIsNone(spec.duration_semesters)
        self.assertEqual(spec.project_assessment_items.count(), 0)

        # التحقق من أن شاشة المرحلة 1 لا تحتوي على بنود مشروع تخرج مقترحة مسبقاً
        r1 = self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 1]))
        self.assertEqual(r1.status_code, 200)
        self.assertNotContains(r1, "التنفيذ البرمجي")
        self.assertNotContains(r1, "aq-guide-banner")
        self.assertContains(r1, "aq-info-tip")

        # إكمال المرحلة 1 للوصول إلى المرحلة 2 ثم محاولة إرسال أفعال التعبئة المسبقة المحذوفة
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            {
                "action": "save_identity",
                "academic_year": "2026/2027",
                "duration_semesters": "12",
                "mission": "إعداد أطباء أكفاء وفق المعايير الطبية العالمية.",
                "introduction": "برنامج الطب البشري والجراحة العامة.",
            },
        )
        r2_strat = self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "seed_default_strategies", "subtab": "strategies"},
        )
        self.assertEqual(r2_strat.status_code, 302)
        self.assertEqual(spec.spec_teaching_strategies.count(), 0)
        self.assertEqual(spec.spec_assessment_strategies.count(), 0)

        r2_grade = self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "seed_default_grading", "subtab": "policies"},
        )
        self.assertEqual(r2_grade.status_code, 302)
        self.assertEqual(spec.spec_grading_scales.count(), 0)

        # التحقق من خلو شاشات المرحلة 2 من أزرار التعبئة المسبقة
        for t in ("domains", "strategies", "policies", "facilities"):
            r2 = self.client.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 2])}?tab={t}")
            self.assertEqual(r2.status_code, 200)
            self.assertNotContains(r2, "seed_default_strategies")
            self.assertNotContains(r2, "seed_default_grading")

        # التحقق من توليد رمز مقرر عربي في برنامج طب بدون التحيز لرمز IT
        cl = CoursesLinking.objects.create(
            program_specification_id=spec,
            final_course_name="التشريح السريري",
            lecture_hours=3,
            level_number=5,
            semester_number=1,
            order_in_domain=1,
        )
        self.assertTrue(cl.course_code.startswith("ME51"))
        self.assertFalse(cl.course_code.startswith("IT"))

    def test_strict_sequential_workflow_locking_across_all_six_stages_and_ajax(self):
        """لا يُسمح بالانتقال إلى أي مرحلة قبل استكمال المرحلة السابقة في GET و POST و AJAX."""
        self.client.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk]),
            {"clone_mode": "blank"},
        )
        spec = ProgramSpecification.objects.get(academic_program_id=self.program, version_number=1)

        # قبل إكمال المرحلة 1: المراحل 2..6 كلها مقفلة وتعيد التوجيه للمرحلة 1
        for locked_step in (2, 3, 4, 5, 6):
            r_get = self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, locked_step]))
            self.assertEqual(r_get.status_code, 302)
            self.assertEqual(r_get["Location"], reverse("program_specs:wizard_step", args=[spec.pk, 1]))
            r_post = self.client.post(
                reverse("program_specs:wizard_step", args=[spec.pk, locked_step]),
                {"action": "save_spec_domain", "domain_name": "محاولة تجاوز"},
            )
            self.assertEqual(r_post.status_code, 302)
            self.assertEqual(r_post["Location"], reverse("program_specs:wizard_step", args=[spec.pk, 1]))
        self.assertEqual(spec.spec_domains.count(), 0)

        # نقاط AJAX مقفلة برمز 403 قبل فتح مراحلها
        for url_name, body in [
            ("program_specs:api_toggle_po_pilo", '{"olm_id":1,"lol_id":1}'),
            ("program_specs:api_toggle_pilo_strategy", '{"lol_id":1,"kind":"teaching","strategy_id":1}'),
            ("program_specs:api_toggle_ga_pilo", '{"gs_id":1,"lol_id":1}'),
            ("program_specs:api_cycle_curriculum_cell", '{"course_linking_id":1,"lol_id":1}'),
        ]:
            resp_ajax = self.client.post(
                reverse(url_name, args=[spec.pk]),
                data=body,
                content_type="application/json",
            )
            self.assertEqual(resp_ajax.status_code, 403)

        # محاولة المتابعة من المرحلة 1 بمجموع درجات مشروع تخرج غير مكتمل (80 != 100)
        r1_bad = self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            {
                "action": "save_identity",
                "academic_year": "2026/2027",
                "duration_semesters": "12",
                "target_credit_hours": "3",
                "mission": "رسالة برنامج الطب.",
                "introduction": "مقدمة برنامج الطب.",
                "proj_item_title": ["البحث السريري"],
                "proj_item_marks": ["80"],
                "go_next": "1",
            },
        )
        self.assertEqual(r1_bad["Location"], reverse("program_specs:wizard_step", args=[spec.pk, 1]))
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 2])).status_code, 302)

        # إكمال المرحلة 1 بشكل صحيح (مجموع 100) -> تفتح المرحلة 2 فقط وتبقى 3 مقفلة
        r1_ok = self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            {
                "action": "save_identity",
                "academic_year": "2026/2027",
                "duration_semesters": "12",
                "target_credit_hours": "3",
                "mission": "رسالة برنامج الطب.",
                "introduction": "مقدمة برنامج الطب.",
                "proj_item_title": ["البحث السريري", "المناقشة"],
                "proj_item_marks": ["70", "30"],
                "go_next": "1",
            },
        )
        self.assertEqual(r1_ok["Location"], reverse("program_specs:wizard_step", args=[spec.pk, 2]))
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 2])).status_code, 200)
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 3])).status_code, 302)

        # تعبئة جزئية للمرحلة 2 -> تبقى المرحلة 3 مقفلة حتى اكتمال كل المكونات السبعة
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "save_spec_domain", "subtab": "domains", "theme_code": "1", "domain_name": "العلوم السريرية"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_strategy", "subtab": "strategies", "strategy_kind": "teaching", "bulk_strategies": "التدريب السريري"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_strategy", "subtab": "strategies", "strategy_kind": "assessment", "bulk_strategies": "اختبار OSCE السريري"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_policy", "subtab": "policies", "policy_title": "ضوابط التدريب السريري", "policy_text": "حضور 90%"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_grading", "subtab": "policies", "grade_ar": "ممتاز", "min_score": "90", "max_score": "100", "is_passing": "1"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_facility", "subtab": "facilities", "facility_type": "عيادة سريرية", "facility_name": "مركز المحاكاة الطبية"},
        )
        # لا تزال خطة التقييم ناقصة -> المرحلة 3 مقفلة
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 3])).status_code, 302)

        # إضافة خطة التقييم -> تفتح المرحلة 3 وتبقى 4 مقفلة
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "add_spec_assessment", "subtab": "facilities", "assessment_type": "لجنة الاعتماد الطبي", "instruments_used": "زيارة ميدانية", "sample": "عينة طبقية"},
        )
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 3])).status_code, 200)
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 4])).status_code, 302)

        # رفض فعل التعبئة التلقائية المحذوف في المرحلة 3
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "init_annex1_from_bodies", "ref_tab": "bodies"},
        )
        spec.refresh_from_db()
        self.assertFalse(bool(spec.annex1_rich_content))

        # إضافة مرجعية مقارنة وأهداف ومخرجات ومقررات في المرحلة 3
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "add_reference", "ref_tab": "programs", "reference_type": "programs", "university_name": "جامعة القاهرة", "program_name": "الطب البشري"},
        )
        ref = ReferenceProgram.objects.get(program_specification_id=spec)
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "bulk_paste_ref_objectives", "ref_tab": "programs", "ref_id": ref.pk, "objectives_text": "تخريج أطباء مؤهلين سريرياً"},
        )
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "bulk_paste_ref_outcomes", "ref_tab": "programs", "ref_id": ref.pk, "pilos_type": "A", "outcomes_bulk_text": "A1: يصف وظائف الأعضاء"},
        )
        # لا تزال المقررات المرجعية ناقصة -> المرحلة 4 مقفلة
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 4])).status_code, 302)

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            {"action": "bulk_paste_ref_courses", "ref_tab": "programs", "ref_id": ref.pk, "courses_bulk_text": "التشريح البشري | 3 | 2"},
        )
        # تفتح المرحلة 4 وتبقى 5 مقفلة
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 4])).status_code, 200)
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 5])).status_code, 302)

        # إكمال المرحلة 4 (PO + 4 PILOs A/B/C/D + مصفوفة PO×PILO + استراتيجية + GA)
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 4]),
            {"action": "save_po", "subtab": "pos", "objective_code": "PO1", "final_objective_version": "تقديم رعاية طبية مبنية على الدليل"},
        )
        for d in ("A", "B", "C", "D"):
            self.client.post(
                reverse("program_specs:wizard_step", args=[spec.pk, 4]),
                {"action": "save_pilo", "subtab": "pilos", "pilos_type": d, "plo_code": f"{d}1", "final_version": f"مخرج طبي {d}"},
            )
        olm = ObjectivesLinkingMapping.objects.get(program_specification_id=spec)
        lols = list(LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).order_by("plo_code"))
        ts = spec.spec_teaching_strategies.first()

        self.client.post(
            reverse("program_specs:api_toggle_po_pilo", args=[spec.pk]),
            data='{"olm_id":%d,"lol_id":%d}' % (olm.pk, lols[0].pk),
            content_type="application/json",
        )
        self.client.post(
            reverse("program_specs:api_toggle_pilo_strategy", args=[spec.pk]),
            data='{"lol_id":%d,"kind":"teaching","strategy_id":%d}' % (lols[0].pk, ts.pk),
            content_type="application/json",
        )
        # لا تزال سمات الخريج ناقصة -> المرحلة 5 مقفلة
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 5])).status_code, 302)

        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 4]),
            {"action": "save_ga", "subtab": "gas", "title": "الممارسة الطبية الأخلاقية"},
        )
        # تفتح المرحلة 5 وتبقى 6 مقفلة
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 5])).status_code, 200)
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 6])).status_code, 302)

        # إكمال المرحلة 5 (مقرر يطابق 3 ساعات + تغطية جميع PILOs إلى M/A)
        dom = spec.spec_domains.first()
        self.client.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {
                "action": "save_spec_course",
                "subtab": "courses",
                "final_course_name": "الطب الباطني السريري",
                "english_name": "Clinical Internal Medicine",
                "domain_id": str(dom.pk),
                "level_number": "5",
                "semester_number": "1",
                "order_in_domain": "1",
                "lecture_hours": "2",
                "practical_hours": "2",
            },
        )
        cl = CoursesLinking.objects.get(program_specification_id=spec)
        # خريطة المنهج لم تكتمل بعد -> المرحلة 6 مقفلة
        self.assertEqual(self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 6])).status_code, 302)

        last_resp = None
        for lol_obj in lols:
            last_resp = self.client.post(
                reverse("program_specs:api_cycle_curriculum_cell", args=[spec.pk]),
                data='{"course_linking_id":%d,"lol_id":%d,"level":"M/A"}' % (cl.pk, lol_obj.pk),
                content_type="application/json",
            )
        self.assertTrue(last_resp.json()["workflow_next_unlocked"])
        # الآن تفتح المرحلة 6 بنجاح!
        r6 = self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 6]))
        self.assertEqual(r6.status_code, 200)

        # التحقق من خلو جميع شاشات البوابة (1–6 + اللوحة) من حشو الملاحق والمصطلحات التقنية
        forbidden_ui_phrases = [
            "aq-guide-banner",
            "program_specs",
            "academic_structure",
            "ملحق (",
            "ملحق 1",
            "القسم 13",
            "تكنولوجيا المعلومات",
            "التنفيذ البرمجي",
            "seed_default_strategies",
            "seed_default_grading",
        ]
        for url in [
            reverse("program_specs:dashboard"),
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            reverse("program_specs:wizard_step", args=[spec.pk, 3]),
            reverse("program_specs:wizard_step", args=[spec.pk, 4]),
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            reverse("program_specs:wizard_step", args=[spec.pk, 6]),
        ]:
            page_html = self.client.get(url).content.decode("utf-8")
            for phrase in forbidden_ui_phrases:
                self.assertNotIn(phrase, page_html, f"Found forbidden phrase '{phrase}' in {url}")

        # اختبار إعادة الإقفال الديناميكي: عند مسح رسالة البرنامج في المرحلة 1 تعود المرحلة 6 مقفلة فوراً
        spec.mission = ""
        spec.save(update_fields=["mission"])
        r6_relocked = self.client.get(reverse("program_specs:wizard_step", args=[spec.pk, 6]))
        self.assertEqual(r6_relocked.status_code, 302)
        self.assertEqual(r6_relocked["Location"], reverse("program_specs:wizard_step", args=[spec.pk, 1]))



class ReviewerNoteAndPromotionWorkflowTests(TestCase):
    """
    اختبارات شاملة لنظام الحوكمة ثلاثي الأدوار (الموصّف ➔ المراجع الأكاديمي ➔ ضابط الجودة):
    1. نموذج ReviewerNote مع GenericForeignKey والتقييم الثلاثي والقيم الافتراضية و null.
    2. سياسة القراءة فقط للمراجع وإقفال التعديل على الموصّف بعد الإرسال.
    3. بوابة المراجع الصارمة (منع الإحالة لضابط الجودة بوجود تقييم سلبي) ودورة الإرجاع ومعالجة الملاحظات.
    4. الاعتماد والترحيل التلقائي الذكي (Smart Upsert) إلى academic_structure في v1 و v2 دون تكرار أو كسر للعلاقات.
    """

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_GOV",
            arabic_name="جامعة الحوكمة الأكاديمية",
            english_name="Governance University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.faculty = AcademicUnit.objects.create(
            code="FAC_ENG",
            arabic_name="كلية الهندسة",
            english_name="Faculty of Engineering",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_CE",
            arabic_name="قسم هندسة الحاسوب",
            english_name="Computer Engineering Dept",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.faculty,
        )
        InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_GOV",
            university_name_ar="جامعة الحوكمة الأكاديمية",
            university_name_en="Governance University",
            active_academic_year="2026/2027",
            is_initialized=True,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BCE",
            program_name="بكالوريوس هندسة الحاسوب",
            degree_awarded="بكالوريوس",
            duration_years=4,
            mission="",
        )

        # 3 حسابات أدوار منفصلة (ليست superuser)
        self.specifier_user = User.objects.create_user("spec_u", "spec@test.edu", "Pass@12345")
        self.specifier_staff = AcademicStaff.objects.create(
            user=self.specifier_user,
            full_name="د. موصّف البرنامج",
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            academic_unit=self.dept,
        )
        self.specifier_staff.assigned_programs.add(self.program)
        self.reviewer_user = User.objects.create_user("rev_u", "rev@test.edu", "Pass@12345")
        self.reviewer_staff = AcademicStaff.objects.create(
            user=self.reviewer_user,
            full_name="أ.د. المراجع الأكاديمي",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=self.dept,
        )
        self.qa_user = User.objects.create_user("qa_u", "qa@test.edu", "Pass@12345", is_staff=True)
        self.qa_staff = AcademicStaff.objects.create(
            user=self.qa_user,
            full_name="د. ضابط الجودة",
            role=AcademicStaff.Role.QA_OFFICER,
            academic_unit=self.faculty,
        )

    def _build_complete_draft_spec(self):
        spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            version_number=1,
            academic_year="2026/2027",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
            duration_semesters=8,
            target_credit_hours=Decimal("6.00"),
            passing_grade=Decimal("50.00"),
            mission="إعداد مهندسي حاسوب مؤهلين للبحث والتطوير.",
            introduction="برنامج هندسي متكامل.",
            promising_jobs="مهندس نظم مدمجة: تصميم الأنظمة الذكية\nمهندس شبكات: إدارة البنية التحتية",
            created_by=self.specifier_user,
            updated_by=self.specifier_user,
        )
        ProjectAssessmentItem.objects.create(
            program_specification=spec, item_title="المناقشة والتنفيذ", marks_distribution=100, display_order=1
        )
        dom = SpecDomain.objects.create(
            program_specification=spec, theme_code="1", domain_name="هندسة الأنظمة والعتاد", order=1
        )
        ts = SpecTeachingStrategy.objects.create(
            program_specification=spec, strategy_name="المحاضرات التفاعلية", description="شرح ومناقشة", order=1
        )
        as_ = SpecAssessmentStrategy.objects.create(
            program_specification=spec, strategy_name="اختبارات عملية", description="تطبيق مخبري", order=1
        )
        SpecProgramPolicy.objects.create(
            program_specification=spec, policy_title="سياسة الحضور", policy_text="الحد الأدنى 75%", order=1
        )
        SpecGradingScale.objects.create(
            program_specification=spec, grade_ar="راسب", grade_en="Fail", min_score=0, max_score=Decimal("49.99"), is_passing=False, order=1
        )
        SpecGradingScale.objects.create(
            program_specification=spec, grade_ar="ناجح", grade_en="Pass", min_score=50, max_score=100, is_passing=True, order=2
        )
        SpecFacilityRequired.objects.create(
            program_specification=spec, facility_type="مختبر", facility_name="مختبر النظم الرقمية", order=1
        )
        SpecProgramAssessment.objects.create(
            program_specification=spec, assessment_type="الطلبة", sample="100%", instruments_used="استبيان فصلي", order=1
        )
        ref = ReferenceProgram.objects.create(
            program_specification_id=spec,
            reference_type="programs",
            university_name="جامعة مرجعية",
            program_name="هندسة الحاسوب",
        )
        ro = ReferenceObjective.objects.create(reference_program_id=ref, objective_order=1, objective_text="هدف مرجعي")
        lo = LearningOutcomes.objects.create(
            reference_program_id=ref, outcome_code="SO1", pilos_type="A", outcome_text="مخرج مرجعي"
        )
        rc = RefCourse.objects.create(reference_program_id=ref, course_name="مقرر مرجعي", theory_hours=3)

        po = ObjectivesLinkingMapping.objects.create(
            program_specification_id=spec,
            objective_code="PO1",
            final_objective_version="تصميم الأنظمة الرقمية بكفاءة عالية",
        )
        po.reference_Objective_id.add(ro)

        c1 = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="CE1111",
            final_course_name="المنطق الرقمي",
            english_name="Digital Logic",
            domain_id=dom,
            lecture_hours=2,
            practical_hours=2,
            level_number=1,
            semester_number=1,
            order_in_domain=1,
        )
        c1.course_id.add(rc)
        c2 = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="CE2112",
            final_course_name="عمارة الحاسوب",
            english_name="Computer Architecture",
            domain_id=dom,
            lecture_hours=3,
            practical_hours=0,
            level_number=2,
            semester_number=1,
            order_in_domain=2,
            pre_request=c1,
        )

        lols = []
        for code, dom_letter in [("A1", "A"), ("B1", "B"), ("C1", "C"), ("D1", "D")]:
            lol = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=spec,
                plo_code=code,
                pilos_type=dom_letter,
                final_version=f"مخرج هندسي {code}",
            )
            lol.course_id.add(lo)
            po.learning_outcomes_linking_id.add(lol)
            align = PILOStrategyAlignment.objects.create(program_specification=spec, pilo_linking=lol)
            align.spec_teaching_strategies.add(ts)
            align.spec_assessment_strategies.add(as_)
            MappingPILOsWithCourse.objects.create(
                courses_linking_id=c1, learning_outcomes_linking_id=lol, level=MappingPILOsWithCourse.Level.INTRODUCTORY
            )
            MappingPILOsWithCourse.objects.create(
                courses_linking_id=c2, learning_outcomes_linking_id=lol, level=MappingPILOsWithCourse.Level.ADVANCED
            )
            lols.append(lol)

        ga = GraduateSpecification.objects.create(
            program_specification_id=spec,
            attribute_code="GA1",
            title="الابتكار الهندسي",
            description="قدرة على تصميم حلول مبتكرة",
        )
        ga.learning_outcomes_linking_id.set(lols)
        return spec, po, lols, c1, c2

    def test_reviewer_note_defaults_null_and_generic_foreign_key(self):
        """التحقق من القيم الافتراضية الثلاثية و null والربط بـ ContentTypes / GenericForeignKey الصافي بدون هاشتاجات."""
        spec, po, _lols, c1, _c2 = self._build_complete_draft_spec()
        ct_po = ContentType.objects.get_for_model(ObjectivesLinkingMapping)
        ct_cl = ContentType.objects.get_for_model(CoursesLinking)

        note = ReviewerNote.objects.create(
            program_specification=spec,
            reviewer=self.reviewer_user,
            reviewer_staff=self.reviewer_staff,
            content_type=ct_po,
            object_id=po.pk,
        )
        # القيم الافتراضية لأول خيار من المعايير الثلاثة
        self.assertEqual(note.clarity, ReviewerNote.ClarityChoice.CLEAR)
        self.assertEqual(note.appropriateness, ReviewerNote.AppropriatenessChoice.APPROPRIATE)
        self.assertEqual(note.measurability, ReviewerNote.MeasurabilityChoice.REALISTIC)
        self.assertFalse(note.has_negative_criterion)
        self.assertEqual(note.negative_criteria_labels, [])
        self.assertEqual(note.content_object, po)
        self.assertFalse(hasattr(note, "tags"))

        # تعيين تقييم سلبي + null + ملاحظة نصية
        note.clarity = ReviewerNote.ClarityChoice.UNCLEAR
        note.appropriateness = None
        note.measurability = ReviewerNote.MeasurabilityChoice.UNREALISTIC
        note.note_text = "ينقصه معيار قياس واضح"
        note.save()
        self.assertTrue(note.has_negative_criterion)
        self.assertEqual(note.negative_criteria_labels, ["غير واضح", "غير واقعي"])

        # ربط ملاحظة ثانية بكلاس مختلف (CoursesLinking) بنفس نموذج ReviewerNote
        course_note = ReviewerNote.objects.create(
            program_specification=spec,
            reviewer=self.reviewer_user,
            content_type=ct_cl,
            object_id=c1.pk,
            appropriateness=ReviewerNote.AppropriatenessChoice.INAPPROPRIATE,
        )
        self.assertEqual(course_note.content_object, c1)
        self.assertEqual(course_note.negative_criteria_labels, ["غير مناسب"])

        # تصحيح التقييم إلى إيجابي يزيل الحالة السلبية
        note.clarity = ReviewerNote.ClarityChoice.CLEAR
        note.measurability = ReviewerNote.MeasurabilityChoice.REALISTIC
        note.save()
        self.assertFalse(note.has_negative_criterion)
        self.assertEqual(note.negative_criteria_labels, [])

    def test_step5_course_name_alignment_and_study_plan_split_without_course_spec_fields(self):
        """التحقق من فصل تبويب مواءمة أسماء المقررات عن تبويب الخطة الدراسية وخلوهما من حقول course_specs."""
        spec, _po, _lols, c1, _c2 = self._build_complete_draft_spec()
        c_spec = Client()
        c_spec.force_login(self.specifier_user)

        # عرض تبويب 1 (مواءمة أسماء المقررات) وتبويب 2 (الخطة الدراسية): خالٍ تماماً من حقول توصيف المقرر
        r_crs = c_spec.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 5])}?tab=courses")
        self.assertEqual(r_crs.status_code, 200)
        self.assertContains(r_crs, "aq-course-align-table")
        self.assertNotContains(r_crs, 'name="course_spec_url"')
        self.assertNotContains(r_crs, 'name="course_spec_file"')
        self.assertNotContains(r_crs, 'name="description"')

        r_plan = c_spec.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 5])}?tab=plan")
        self.assertEqual(r_plan.status_code, 200)
        self.assertContains(r_plan, "save_study_plan_bulk")
        self.assertNotContains(r_plan, 'name="course_spec_url"')
        self.assertNotContains(r_plan, 'name="course_spec_file"')

        # اشتقاق اسم مقرر جديد من تبويب 1 فقط ثم ضبط ساعاته ومستواه من تبويب 2
        rc = RefCourse.objects.filter(reference_program_id__program_specification_id=spec).first()
        r_add = c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {
                "action": "save_course_name_alignment",
                "subtab": "courses",
                "sync_ref_checkboxes": "1",
                "ref_course_ids": [str(rc.pk)],
                "final_course_name": "نظم التشغيل الموزعة",
                "english_name": "Distributed OS",
            },
        )
        self.assertEqual(r_add.status_code, 302)
        new_cl = CoursesLinking.objects.get(
            program_specification_id=spec, final_course_name="نظم التشغيل الموزعة"
        )
        self.assertIn(rc, new_cl.course_id.all())

        dom = spec.spec_domains.first()
        r_bulk = c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {
                "action": "save_study_plan_bulk",
                "subtab": "plan",
                "plan_cl_ids": [str(new_cl.pk)],
                f"c_{new_cl.pk}_course_code": "CE3213",
                f"c_{new_cl.pk}_level_number": "3",
                f"c_{new_cl.pk}_semester_number": "2",
                f"c_{new_cl.pk}_domain_id": str(dom.pk),
                f"c_{new_cl.pk}_order_in_domain": "3",
                f"c_{new_cl.pk}_lecture_hours": "2",
                f"c_{new_cl.pk}_practical_hours": "2",
                f"c_{new_cl.pk}_tutorial_hours": "0",
                f"c_{new_cl.pk}_training_hours": "0",
                f"c_{new_cl.pk}_course_source": "program",
                f"c_{new_cl.pk}_course_nature": "course",
                f"c_{new_cl.pk}_elective_mode": "not_elective",
                f"c_{new_cl.pk}_pre_request": str(c1.pk),
            },
        )
        self.assertEqual(r_bulk.status_code, 302)
        new_cl.refresh_from_db()
        self.assertEqual(new_cl.course_code, "CE3213")
        self.assertEqual(new_cl.level_number, 3)
        self.assertEqual(new_cl.semester_number, 2)
        self.assertEqual(new_cl.credit_hours, Decimal("3.00"))
        self.assertEqual(new_cl.pre_request_id, c1.pk)

    def test_full_three_role_governance_review_loop_and_smart_v2_promotion(self):
        """اختبار دورة الحياة الكاملة: موصّف ➔ مراجع (ملاحظات + إرجاع) ➔ موصّف (معالجة) ➔ مراجع ➔ ضابط الجودة ➔ ترحيل v1 و v2."""
        from course_specs.models import CourseSpecification

        spec, po, lols, c1, c2 = self._build_complete_draft_spec()
        ct_po = ContentType.objects.get_for_model(ObjectivesLinkingMapping)

        # 1. قبل الإرسال والاعتماد: academic_structure فارغ تماماً
        self.assertEqual(AcadProgramObjective.objects.filter(academic_program_id=self.program).count(), 0)
        self.assertEqual(AcadProgramPILOs.objects.filter(academic_program_id=self.program).count(), 0)
        self.assertEqual(AcadCourse.objects.count(), 0)
        self.assertEqual(AcadStudyPlan.objects.filter(academic_program_id=self.program).count(), 0)

        # 2. دخول الموصّف: لا يستطيع دخول لوحة المراجع أو ضابط الجودة ولا الاعتماد المباشر
        c_spec = Client()
        c_spec.force_login(self.specifier_user)
        # التأكد من عرض الساعات ودرجة النجاح بصيغة رقمية صالحة داخل input type=number (غير معرّبة بفاصلة)
        r_s1 = c_spec.get(reverse("program_specs:wizard_step", args=[spec.pk, 1]))
        self.assertContains(r_s1, 'name="target_credit_hours" value="6.00"')
        self.assertContains(r_s1, 'name="passing_grade" value="50.00"')
        self.assertEqual(c_spec.get(reverse("program_specs:reviewer_dashboard")).status_code, 302)
        self.assertEqual(c_spec.get(reverse("program_specs:qa_dashboard")).status_code, 302)
        c_spec.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "approve_specification"})
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.DRAFT)

        # الموصّف يرسل الوثيقة للمراجع الأكاديمي
        r_sub = c_spec.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "submit_to_reviewer"})
        self.assertEqual(r_sub.status_code, 302)
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.SUBMITTED_TO_HOD)
        self.assertTrue(WorkflowNotification.objects.filter(recipient=self.reviewer_staff, program_spec=spec).exists())

        # بعد الإرسال: الموصّف مقفل تماماً عن التعديل في POST و AJAX وحذف المسودة
        r_lock_ajax = c_spec.post(
            reverse("program_specs:api_toggle_po_pilo", args=[spec.pk]),
            data='{"olm_id":%d,"lol_id":%d}' % (po.pk, lols[0].pk),
            content_type="application/json",
        )
        self.assertEqual(r_lock_ajax.status_code, 403)
        c_spec.post(reverse("program_specs:delete_draft_spec", args=[spec.pk]))
        self.assertTrue(ProgramSpecification.objects.filter(pk=spec.pk).exists())

        # 3. دخول المراجع الأكاديمي (للقراءة فقط): لا يعدّل التوصيف ويقيّم البنود بـ ReviewerNote
        c_rev = Client()
        c_rev.force_login(self.reviewer_user)
        self.assertEqual(c_rev.get(reverse("program_specs:reviewer_dashboard")).status_code, 200)
        self.assertEqual(c_rev.get(reverse("program_specs:reviewer_spec_detail", args=[spec.pk])).status_code, 200)
        # المراجع ممنوع من تعديل المصفوفات عبر AJAX (403) ومن الدخول للوحة ضابط الجودة
        self.assertEqual(
            c_rev.post(
                reverse("program_specs:api_toggle_po_pilo", args=[spec.pk]),
                data='{"olm_id":%d,"lol_id":%d}' % (po.pk, lols[0].pk),
                content_type="application/json",
            ).status_code,
            403,
        )
        self.assertEqual(c_rev.get(reverse("program_specs:qa_dashboard")).status_code, 302)

        # المراجع يسجل ملاحظة سلبية على الهدف PO1 عبر AJAX
        r_note = c_rev.post(
            reverse("program_specs:api_save_reviewer_note", args=[spec.pk]),
            data=(
                '{"content_type_id":%d,"object_id":%d,"clarity":"unclear",'
                '"appropriateness":"appropriate","measurability":"unrealistic",'
                '"note_text":"استخدم فعلاً قياسياً محدداً"}'
            ) % (ct_po.pk, po.pk),
            content_type="application/json",
        )
        self.assertEqual(r_note.status_code, 200)
        note_json = r_note.json()
        self.assertTrue(note_json["ok"])
        self.assertFalse(note_json["can_approve_review_to_qa"])
        self.assertEqual(note_json["open_negative_count"], 1)
        self.assertEqual(note_json["unclear_count"], 1)
        self.assertEqual(note_json["unrealistic_count"], 1)
        self.assertEqual(note_json["with_note_count"], 1)
        note_id = note_json["note_id"]

        # محاولة إحالة الوثيقة لضابط الجودة مع وجود تقييم سلبي -> مرفوضة!
        c_rev.post(
            reverse("program_specs:reviewer_submit_decision", args=[spec.pk]),
            {"decision": "approve_review_to_qa"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # المراجع يُرجِع الوثيقة للموصّف للتعديل
        c_rev.post(
            reverse("program_specs:reviewer_submit_decision", args=[spec.pk]),
            {"decision": "return_to_specifier", "decision_notes": "يرجى تعديل صياغة الهدف الأول"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.RETURNED_BY_HOD)

        # 4. الموصّف يعالج الملاحظة: إعادة الإرسال ممنوعة قبل تأكيد المعالجة
        r_s4 = c_spec.get(f"{reverse('program_specs:wizard_step', args=[spec.pk, 4])}?tab=pos")
        self.assertContains(r_s4, "استخدم فعلاً قياسياً محدداً")
        c_spec.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "submit_to_reviewer"})
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.RETURNED_BY_HOD)

        # تعديل الهدف + تأكيد معالجة الملاحظة عبر AJAX + إعادة الإرسال
        c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 4]),
            {
                "action": "save_po",
                "subtab": "pos",
                "mapping_id": str(po.pk),
                "objective_code": "PO1",
                "final_objective_version": "يصمّم ويختبر الأنظمة الرقمية وفق معايير الجودة الهندسية",
            },
        )
        r_res = c_spec.post(
            reverse("program_specs:api_resolve_reviewer_note", args=[spec.pk]),
            data='{"note_id":%d,"resolved":true}' % note_id,
            content_type="application/json",
        )
        self.assertEqual(r_res.status_code, 200)
        self.assertTrue(r_res.json()["can_submit_to_reviewer"])

        c_spec.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "submit_to_reviewer"})
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # 5. المراجع يراجع الصياغة المعدلة: لا يزال ممنوعاً من الإحالة قبل تعديل التقييم السلبي إلى إيجابي!
        c_rev.post(
            reverse("program_specs:reviewer_submit_decision", args=[spec.pk]),
            {"decision": "approve_review_to_qa"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # المراجع يحدّث التقييم إلى إيجابي ثم يحيلها لضابط الجودة
        r_note_ok = c_rev.post(
            reverse("program_specs:api_save_reviewer_note", args=[spec.pk]),
            data=(
                '{"content_type_id":%d,"object_id":%d,"clarity":"clear",'
                '"appropriateness":"appropriate","measurability":"realistic",'
                '"note_text":"ممتاز بعد التعديل","tags":"معتمد_مراجعة"}'
            ) % (ct_po.pk, po.pk),
            content_type="application/json",
        )
        self.assertTrue(r_note_ok.json()["can_approve_review_to_qa"])
        c_rev.post(
            reverse("program_specs:reviewer_submit_decision", args=[spec.pk]),
            {"decision": "approve_review_to_qa", "decision_notes": "تمت المراجعة الأكاديمية بالكامل"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.SUBMITTED_TO_QA_OFFICER)
        # لا يزال academic_structure فارغاً قبل اعتماد ضابط الجودة!
        self.assertEqual(AcadCourse.objects.count(), 0)

        # 6. ضابط الجودة يعتمد ويرحّل تلقائياً بضغطة زر إلى academic_structure!
        c_qa = Client()
        c_qa.force_login(self.qa_user)
        self.assertEqual(c_qa.get(reverse("program_specs:qa_dashboard")).status_code, 200)
        self.assertEqual(c_qa.get(reverse("program_specs:qa_spec_detail", args=[spec.pk])).status_code, 200)
        r_prom = c_qa.post(
            reverse("program_specs:qa_submit_decision", args=[spec.pk]),
            {"decision": "approve_and_promote", "decision_notes": "اعتماد رسمي للدفعة الأولى"},
        )
        self.assertEqual(r_prom.status_code, 302)

        spec.refresh_from_db()
        self.program.refresh_from_db()
        po.refresh_from_db()
        c1.refresh_from_db()
        c2.refresh_from_db()

        self.assertEqual(spec.status, ApprovalStatus.APPROVED)
        self.assertTrue(spec.is_active)
        # التأكد أن قرار ضابط الجودة لا يمسح ملخص المراجع الأكاديمي
        self.assertEqual(spec.review_notes, "تمت المراجعة الأكاديمية بالكامل")
        self.assertEqual(self.program.mission, spec.mission)
        self.assertEqual(self.program.passing_grade, Decimal("50.00"))
        self.assertIsNotNone(self.program.approval_date)

        # التحقق الشامل من تفريغ جميع كلاسات academic_structure والروابط المرجعية
        self.assertEqual(AcadDomain.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadProgramObjective.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(
            AcadProgramObjective.objects.get(academic_program_id=self.program, objective_id="PO1").objective_text,
            "يصمّم ويختبر الأنظمة الرقمية وفق معايير الجودة الهندسية",
        )
        self.assertEqual(AcadProgramPILOs.objects.filter(academic_program_id=self.program).count(), 4)
        self.assertEqual(AcadTeachingStrategy.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadAssessmentStrategy.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadProgramPolicy.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadProgramGradingScale.objects.filter(academic_program_id=self.program).count(), 2)
        self.assertEqual(AcadFacilityRequired.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadProgramAssessment.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadGraduateAttribute.objects.filter(academic_program_id=self.program).count(), 1)
        self.assertEqual(AcadPromisingJob.objects.filter(academic_program_id=self.program).count(), 2)
        self.assertEqual(AcadCourse.objects.count(), 2)
        acad_c1 = AcadCourse.objects.get(course_code="CE1111")
        acad_c2 = AcadCourse.objects.get(course_code="CE2112")
        self.assertEqual(acad_c2.pre_request_id, acad_c1.pk)
        self.assertEqual(po.program_objective_id, AcadProgramObjective.objects.get(objective_id="PO1").pk)
        self.assertEqual(c1.program_course_id, acad_c1.pk)
        self.assertEqual(c2.program_course_id, acad_c2.pk)
        plan_v1 = AcadStudyPlan.objects.get(academic_program_id=self.program, is_active=True)
        self.assertEqual(AcadCourseOffering.objects.filter(study_plan=plan_v1).count(), 2)

        # 7. اختبار Smart Upsert عند اعتماد إصدار ثانٍ (v2) مع وجود CourseSpecification محمي بـ PROTECT!
        cspec = CourseSpecification.objects.create(
            course_id=acad_c1,
            version_number=1,
            academic_year="2026/2027",
            status=ApprovalStatus.DRAFT,
            is_active=True,
        )
        c_spec.post(
            reverse("program_specs:create_spec_version", args=[self.program.pk]),
            {"clone_mode": "clone"},
        )
        spec_v2 = ProgramSpecification.objects.get(academic_program_id=self.program, version_number=2)
        spec_v2.mission = "رسالة محدثة للإصدار الثاني v2."
        spec_v2.target_credit_hours = Decimal("9.00")
        spec_v2.save()
        v2_dom = spec_v2.spec_domains.first()
        CoursesLinking.objects.create(
            program_specification_id=spec_v2,
            course_code="CE3113",
            final_course_name="النظم المدمجة",
            english_name="Embedded Systems",
            domain_id=v2_dom,
            lecture_hours=3,
            level_number=3,
            semester_number=1,
            order_in_domain=3,
        )

        stats_v2 = approve_and_promote_program_specification(spec_v2, actor_user=self.qa_user)
        spec.refresh_from_db()
        spec_v2.refresh_from_db()
        plan_v1.refresh_from_db()
        self.program.refresh_from_db()

        self.assertEqual(spec.status, ApprovalStatus.ARCHIVED)
        self.assertFalse(spec.is_active)
        self.assertEqual(spec_v2.status, ApprovalStatus.APPROVED)
        self.assertTrue(spec_v2.is_active)
        self.assertFalse(plan_v1.is_active)
        plan_v2 = AcadStudyPlan.objects.get(academic_program_id=self.program, is_active=True)
        self.assertNotEqual(plan_v2.pk, plan_v1.pk)
        self.assertEqual(AcadCourseOffering.objects.filter(study_plan=plan_v2).count(), 3)
        self.assertEqual(AcadCourse.objects.count(), 3)  # لا تكرار للمقررات!
        self.assertEqual(self.program.mission, "رسالة محدثة للإصدار الثاني v2.")
        self.assertTrue(CourseSpecification.objects.filter(pk=cspec.pk, course_id=acad_c1).exists())
        self.assertEqual(stats_v2["courses"], 3)

    def test_delete_course_and_untoggle_ref_releases_reference_courses(self):
        """التحقق من تحرير المقررات المرجعية فوراً عند حذف المقرر أو فك الارتباط عبر AJAX."""
        from program_specs.services.alignment_helpers import get_grouped_reference_options

        spec, _po, _lols, c1, c2 = self._build_complete_draft_spec()
        ref = ReferenceProgram.objects.filter(program_specification_id=spec).first()
        rc_a = RefCourse.objects.create(reference_program_id=ref, course_name="Exclusive Ref Course", theory_hours=3)
        rc_b = RefCourse.objects.create(reference_program_id=ref, course_name="Shared Ref Course", theory_hours=3)
        c1.course_id.set([rc_a, rc_b])
        c2.course_id.add(rc_b)

        c_spec = Client()
        c_spec.force_login(self.specifier_user)

        # 1. قبل الحذف: كلا المقررين المرجعيين مستخدمان
        opts_before = get_grouped_reference_options(spec)
        self.assertIn(rc_a.pk, opts_before["used_ref_course_map"])
        self.assertIn(rc_b.pk, opts_before["used_ref_course_map"])

        # 2. حذف c1 -> يتحرر rc_a فوراً بينما يبقى rc_b مرتبطاً بـ c2 مع رسالة دقيقة
        r_del = c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {"action": "delete_spec_course", "subtab": "courses", "cl_id": str(c1.pk)},
            follow=True,
        )
        self.assertEqual(r_del.status_code, 200)
        opts_after = get_grouped_reference_options(spec)
        self.assertNotIn(rc_a.pk, opts_after["used_ref_course_map"])
        self.assertIn(rc_b.pk, opts_after["used_ref_course_map"])
        self.assertContains(r_del, "Exclusive Ref Course")
        self.assertContains(r_del, "Shared Ref Course")

        # 3. فك ربط rc_b من c2 عبر AJAX -> يتحرر rc_b فوراً وترجع JSON بيانات الاستهلاك المحدّثة
        r_ajax = c_spec.post(
            reverse("program_specs:api_toggle_ref_link", args=[spec.pk]),
            data=json.dumps({"kind": "course_ref", "mapping_id": c2.pk, "ref_item_id": rc_b.pk}),
            content_type="application/json",
        )
        self.assertEqual(r_ajax.status_code, 200)
        payload = r_ajax.json()
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["checked"])
        self.assertFalse(payload["is_consumed"])
        self.assertEqual(payload["ref_item_id"], rc_b.pk)
        self.assertGreaterEqual(payload["pool_available"], 2)

    def test_flexible_prefix_fixed_numeric_course_code_and_full_course_schema(self):
        """التحقق من مرونة الحروف الإنجليزية وثبات الجزء الرقمي ومطابقة كامل حقول academic_structure.Course."""
        from academic_structure.models import Course as AcadCourse

        spec, _po, _lols, c1, c2 = self._build_complete_draft_spec()
        dom = spec.spec_domains.first()  # theme_code = "1"
        c_spec = Client()
        c_spec.force_login(self.specifier_user)

        # 1. إنشاء مقرر من تبويب 1 ببادئة مرنة "mat-99!" -> تُنظَّف إلى MAT + 1101
        r_add = c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {
                "action": "save_course_name_alignment",
                "subtab": "courses",
                "course_prefix": "mat-99!",
                "final_course_name": "الرياضيات الهندسية",
                "english_name": "Engineering Math",
            },
        )
        self.assertEqual(r_add.status_code, 302)
        c_math = CoursesLinking.objects.get(program_specification_id=spec, final_course_name="الرياضيات الهندسية")
        self.assertEqual(c_math.course_code, "MAT1101")

        # 2. إنشاء خانة اختياري وخيار اختياري وتعديل كامل حقول الخطة دفعة واحدة
        slot = CoursesLinking.objects.create(
            program_specification_id=spec,
            final_course_name="مقرر اختياري 1",
            english_name="Elective 1",
            level_number=4,
            semester_number=1,
            order_in_domain=1,
        )
        opt = CoursesLinking.objects.create(
            program_specification_id=spec,
            final_course_name="تعلم الآلة",
            english_name="Machine Learning",
            level_number=4,
            semester_number=1,
            order_in_domain=5,
        )

        r_bulk = c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 5]),
            {
                "action": "save_study_plan_bulk",
                "subtab": "plan",
                "plan_cl_ids": [str(c_math.pk), str(slot.pk), str(opt.pk)],
                # c_math: MAT + lvl=2, sem=2, dom=1, ord=4 => MAT2214 + description + co-req
                f"c_{c_math.pk}_course_prefix": "MAT",
                f"c_{c_math.pk}_level_number": "2",
                f"c_{c_math.pk}_semester_number": "2",
                f"c_{c_math.pk}_domain_id": str(dom.pk),
                f"c_{c_math.pk}_order_in_domain": "4",
                f"c_{c_math.pk}_lecture_hours": "3",
                f"c_{c_math.pk}_practical_hours": "0",
                f"c_{c_math.pk}_tutorial_hours": "0",
                f"c_{c_math.pk}_training_hours": "0",
                f"c_{c_math.pk}_course_source": "faculty",
                f"c_{c_math.pk}_course_type": "mandatory",
                f"c_{c_math.pk}_course_nature": "course",
                f"c_{c_math.pk}_elective_mode": "not_elective",
                f"c_{c_math.pk}_pre_request": str(c1.pk),
                f"c_{c_math.pk}_course_request": str(c2.pk),
                f"c_{c_math.pk}_description": "مقرر يغطي الجبر الخطي والمعادلات التفاضلية.",
                # slot: IT + 41E1
                f"c_{slot.pk}_course_prefix": "IT",
                f"c_{slot.pk}_level_number": "4",
                f"c_{slot.pk}_semester_number": "1",
                f"c_{slot.pk}_domain_id": "",
                f"c_{slot.pk}_order_in_domain": "1",
                f"c_{slot.pk}_lecture_hours": "2",
                f"c_{slot.pk}_practical_hours": "2",
                f"c_{slot.pk}_tutorial_hours": "0",
                f"c_{slot.pk}_training_hours": "0",
                f"c_{slot.pk}_course_source": "program",
                f"c_{slot.pk}_course_type": "elective",
                f"c_{slot.pk}_course_nature": "course",
                f"c_{slot.pk}_elective_mode": "plan_slot",
                # opt: CS + 4115 linked to slot
                f"c_{opt.pk}_course_prefix": "CS",
                f"c_{opt.pk}_level_number": "4",
                f"c_{opt.pk}_semester_number": "1",
                f"c_{opt.pk}_domain_id": str(dom.pk),
                f"c_{opt.pk}_order_in_domain": "5",
                f"c_{opt.pk}_lecture_hours": "2",
                f"c_{opt.pk}_practical_hours": "2",
                f"c_{opt.pk}_tutorial_hours": "0",
                f"c_{opt.pk}_training_hours": "0",
                f"c_{opt.pk}_course_source": "program",
                f"c_{opt.pk}_course_type": "elective",
                f"c_{opt.pk}_course_nature": "course",
                f"c_{opt.pk}_elective_mode": "elective_option",
                f"c_{opt.pk}_parent_elective_course": str(slot.pk),
            },
        )
        self.assertEqual(r_bulk.status_code, 302)
        c_math.refresh_from_db()
        slot.refresh_from_db()
        opt.refresh_from_db()
        self.assertEqual(c_math.course_code, "MAT2214")
        self.assertEqual(c_math.description, "مقرر يغطي الجبر الخطي والمعادلات التفاضلية.")
        self.assertEqual(c_math.pre_request_id, c1.pk)
        self.assertEqual(c_math.course_request_id, c2.pk)
        self.assertEqual(slot.course_code, "IT41E1")
        self.assertEqual(opt.course_code, "CS4115")
        self.assertEqual(opt.parent_elective_course_id, slot.pk)

        # الترحيل إلى academic_structure.Course يحافظ على كل الحقول
        spec.target_credit_hours = spec.compute_total_credit_hours()
        spec.save(update_fields=["target_credit_hours"])
        approve_and_promote_program_specification(spec, actor_user=self.qa_user)
        acad_math = AcadCourse.objects.get(course_code="MAT2214")
        self.assertEqual(acad_math.description, "مقرر يغطي الجبر الخطي والمعادلات التفاضلية.")
        self.assertEqual(acad_math.course_request.course_code, "CE2112")
        acad_opt = AcadCourse.objects.get(course_code="CS4115")
        self.assertEqual(acad_opt.parent_elective_course.course_code, "IT41E1")

    def test_system_admin_portal_crud_ssot_units_programs_and_staff(self):
        """التحقق من بوابة مدير النظام (/manage/) لإنشاء SSOT والكليات والأقسام والبرامج والمستخدمين وحجبها عن غير المدير."""
        admin_user = User.objects.create_superuser("sys_mgr", "mgr@test.edu", "Mgr@12345")

        # غير المدير يُمنع من الوصول إلى /manage/
        c_spec = Client()
        c_spec.force_login(self.specifier_user)
        r_denied = c_spec.get(reverse("system_admin:dashboard"))
        self.assertEqual(r_denied.status_code, 302)

        # مدير النظام يدخل كافة التبويبات الـ 4
        c_mgr = Client()
        c_mgr.force_login(admin_user)
        for tb in ("ssot", "hierarchy", "programs", "staff"):
            r = c_mgr.get(f"{reverse('system_admin:dashboard')}?tab={tb}")
            self.assertEqual(r.status_code, 200)

        # 1. حفظ SSOT مع اسم عميد مركز الجودة
        r_ssot = c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=ssot",
            {
                "action": "save_ssot",
                "tab": "ssot",
                "university_code": "UNIV_X",
                "university_name_ar": "الجامعة الوطنية للعلوم",
                "university_name_en": "National Science University",
                "qa_center_name_ar": "مركز التطوير وضمان الجودة",
                "qa_dean_name": "أ.د. عبدالملك الصبري",
                "active_academic_year": "2026/2027",
            },
        )
        self.assertEqual(r_ssot.status_code, 302)
        inst = InstitutionProfile.get_active()
        self.assertEqual(inst.qa_dean_name, "أ.د. عبدالملك الصبري")

        # 2. إنشاء كلية جديدة وقسم جديد وأهداف وحدة
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=hierarchy",
            {
                "action": "save_unit",
                "tab": "hierarchy",
                "unit_type_2": "faculty",
                "parent_unit_id": str(self.univ.pk),
                "code": "FAC_MED",
                "arabic_name": "كلية الطب والعلوم الصحية",
                "english_name": "Faculty of Medicine",
                "head_name": "أ.د. طارق العميد الطبي",
            },
        )
        fac_med = AcademicUnit.objects.get(code="FAC_MED")
        self.assertEqual(fac_med.head_name, "أ.د. طارق العميد الطبي")

        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=hierarchy",
            {
                "action": "save_unit",
                "tab": "hierarchy",
                "unit_type_2": "department",
                "parent_unit_id": str(fac_med.pk),
                "code": "DEPT_PHARM",
                "arabic_name": "قسم الصيدلة",
                "english_name": "Department of Pharmacy",
                "head_name": "د. هدى رئيسة الصيدلة",
            },
        )
        dept_pharm = AcademicUnit.objects.get(code="DEPT_PHARM")

        # 3. إنشاء مستخدم موصّف لقسم الصيدلة + إنشاء برنامج صيدلة وإسناده له
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=staff",
            {
                "action": "save_staff_user",
                "tab": "staff",
                "username": "pharm_spec",
                "password": "Pharm@2026",
                "full_name": "د. مازن موصّف الصيدلة",
                "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "academic_unit_id": str(dept_pharm.pk),
            },
        )
        pharm_staff = AcademicStaff.objects.get(user__username="pharm_spec")
        self.assertEqual(pharm_staff.academic_unit_id, dept_pharm.pk)

        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=programs",
            {
                "action": "save_program",
                "tab": "programs",
                "academic_unit_id": str(dept_pharm.pk),
                "program_code": "BS_PHARM",
                "program_name": "بكالوريوس الصيدلة",
                "degree_awarded": "بكالوريوس",
                "duration_years": "5",
                "passing_grade": "60",
                "target_credit_hours": "165",
                "open_initial_spec": "1",
            },
        )
        pharm_prog = AcademicProgram.objects.get(program_code="BS_PHARM")
        self.assertTrue(ProgramSpecification.objects.filter(academic_program_id=pharm_prog).exists())

        # محاولة الإسناد من تبويب البرامج لا تغيّر الإسناد (تم حصر الإسناد في تبويب المستخدمين فقط)
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=programs",
            {
                "action": "assign_program_specifiers",
                "tab": "programs",
                "program_id": str(pharm_prog.pk),
                "specifier_ids": [str(pharm_staff.pk)],
            },
        )
        self.assertNotIn(pharm_prog, pharm_staff.assigned_programs.all())

        # إسناد البرنامج للموصّف يتم حصراً من تبويب المستخدمين (/manage/?tab=staff)
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=staff",
            {
                "action": "save_staff_user",
                "tab": "staff",
                "staff_id": str(pharm_staff.pk),
                "username": "pharm_spec",
                "full_name": "د. مازن موصّف الصيدلة",
                "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "academic_unit_id": str(dept_pharm.pk),
                "sync_assigned_programs": "1",
                "assigned_program_ids": [str(pharm_prog.pk)],
            },
        )
        self.assertIn(pharm_prog, pharm_staff.assigned_programs.all())

    def test_strict_multi_faculty_multi_department_isolation(self):
        """التحقق من العزل الصارم بين كليتين وقسمين: موصّف ومراجع القسم أ لا يصلان لبيانات القسم ب نهائياً."""
        spec_a, _po, _lols, _c1, _c2 = self._build_complete_draft_spec()

        # إنشاء كلية ب + قسم ب + برنامج ب + وثيقة ب + موصّف ب + مراجع ب
        fac_b = AcademicUnit.objects.create(
            code="FAC_BUS_ISO",
            arabic_name="كلية العلوم الإدارية",
            english_name="Faculty of Business",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        dept_b = AcademicUnit.objects.create(
            code="DEPT_ACC_ISO",
            arabic_name="قسم المحاسبة",
            english_name="Department of Accounting",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=fac_b,
        )
        prog_b = AcademicProgram.objects.create(
            academic_unit_id=dept_b,
            program_code="BS_ACC",
            program_name="بكالوريوس المحاسبة",
            degree_awarded="بكالوريوس",
            duration_years=4,
        )
        spec_b = ProgramSpecification.objects.create(
            academic_program_id=prog_b,
            version_number=1,
            academic_year="2026/2027",
            status=ApprovalStatus.SUBMITTED_TO_HOD,
            is_active=True,
            mission="رسالة برنامج المحاسبة.",
        )
        spec_b_user = User.objects.create_user("spec_acc", "acc@test.edu", "Pass@12345")
        spec_b_staff = AcademicStaff.objects.create(
            user=spec_b_user,
            full_name="د. موصّف المحاسبة",
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            academic_unit=dept_b,
        )
        spec_b_staff.assigned_programs.add(prog_b)
        rev_b_user = User.objects.create_user("rev_acc", "rev_acc@test.edu", "Pass@12345")
        AcademicStaff.objects.create(
            user=rev_b_user,
            full_name="د. مراجع المحاسبة",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=dept_b,
        )

        # 1. موصّف القسم (أ) يرى برنامجه فقط ولا يرى BS_ACC ولا يفتح معالجه ولا يصدّره
        c_spec_a = Client()
        c_spec_a.force_login(self.specifier_user)
        r_dash_a = c_spec_a.get(reverse("program_specs:dashboard"))
        self.assertContains(r_dash_a, self.program.program_code)
        self.assertNotContains(r_dash_a, "BS_ACC")
        self.assertEqual(
            c_spec_a.get(reverse("program_specs:wizard_step", args=[spec_b.pk, 1])).status_code,
            302,
        )
        self.assertEqual(
            c_spec_a.get(reverse("program_specs:spec_caqa_ar", args=[spec_b.pk])).status_code,
            403,
        )
        self.assertEqual(
            c_spec_a.get(reverse("program_specs:spec_export_docx", args=[spec_b.pk])).status_code,
            403,
        )
        # مسار إنشاء البرامج المكرر داخل program_specs أُغلق بالكامل (404)
        r_create_blocked = c_spec_a.post(
            "/program-specs/programs/create/",
            {"program_name": "اختراق", "program_code": "HACK"},
        )
        self.assertEqual(r_create_blocked.status_code, 404)
        self.assertFalse(AcademicProgram.objects.filter(program_code="HACK").exists())

        # 2. مراجع القسم (أ) لا يرى وثيقة المحاسبة (ب) المرفوعة للمراجعة ولا يقيّمها
        c_rev_a = Client()
        c_rev_a.force_login(self.reviewer_user)
        r_rev_dash = c_rev_a.get(reverse("program_specs:reviewer_dashboard"))
        self.assertNotContains(r_rev_dash, "BS_ACC")
        self.assertEqual(r_rev_dash.context["aq_pending_review_count"], 0)
        self.assertEqual(
            c_rev_a.get(reverse("program_specs:reviewer_spec_detail", args=[spec_b.pk])).status_code,
            302,
        )
        r_rev_ajax = c_rev_a.post(
            reverse("program_specs:api_save_reviewer_note", args=[spec_b.pk]),
            data=json.dumps({
                "content_type_id": ContentType.objects.get_for_model(ProgramSpecification).pk,
                "object_id": spec_b.pk,
                "clarity": "unclear",
            }),
            content_type="application/json",
        )
        self.assertEqual(r_rev_ajax.status_code, 403)

        # 3. بينما مراجع المحاسبة (ب) يراها ويقيّمها بشكل طبيعي
        c_rev_b = Client()
        c_rev_b.force_login(rev_b_user)
        r_rev_b_dash = c_rev_b.get(reverse("program_specs:reviewer_dashboard"))
        self.assertContains(r_rev_b_dash, "BS_ACC")
        self.assertEqual(r_rev_b_dash.context["aq_pending_review_count"], 1)
        self.assertEqual(
            c_rev_b.get(reverse("program_specs:reviewer_spec_detail", args=[spec_b.pk])).status_code,
            200,
        )

    def test_real_dynamic_signatories_in_html_pdf_and_docx_exports(self):
        """التحقق من ظهور الأسماء الحقيقية لمن وصّف وراجع واعتمد وعميد الكلية في كل الوثائق وغياب النصوص الوهمية."""
        from docx import Document

        self.faculty.head_name = "أ.د. عبدالكريم عميد الهندسة"
        self.faculty.save(update_fields=["head_name"])

        spec, _po, _lols, _c1, _c2 = self._build_complete_draft_spec()
        spec.prepared_by = "د. عبدالرحمن الهادي"
        spec.save(update_fields=["prepared_by"])

        # تنفيذ دورة العمل الكاملة عبر الأدوار الحقيقية لتسجيل AuditLog
        c_spec = Client()
        c_spec.force_login(self.specifier_user)
        c_spec.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "submit_to_reviewer"})

        c_rev = Client()
        c_rev.force_login(self.reviewer_user)
        c_rev.post(
            reverse("program_specs:reviewer_submit_decision", args=[spec.pk]),
            {"decision": "approve_review_to_qa", "decision_notes": "مراجعة كاملة."},
        )

        c_qa = Client()
        c_qa.force_login(self.qa_user)
        c_qa.post(
            reverse("program_specs:qa_submit_decision", args=[spec.pk]),
            {"decision": "approve_and_promote", "decision_notes": "اعتماد رسمي."},
        )

        # 1. التحقق من قالب CAQA العربي وتقرير المواءمات الشامل (HTML)
        for url in (
            reverse("program_specs:spec_caqa_ar", args=[spec.pk]),
            reverse("print_program_specification", args=[spec.pk]),
        ):
            r = c_qa.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "د. عبدالرحمن الهادي")
            self.assertContains(r, "د. موصّف البرنامج")
            self.assertContains(r, "أ.د. المراجع الأكاديمي")
            self.assertContains(r, "أ.د. عبدالكريم عميد الهندسة")
            self.assertContains(r, "د. ضابط الجودة")
            self.assertNotContains(r, "رئيس القسم المختص")
            self.assertNotContains(r, "أ.د. عميد الكلية")
            self.assertNotContains(r, "أ.د. عميد ضمان الجودة")

        # 2. التحقق من ملف Word الرسمي (.docx)
        r_docx = c_qa.get(reverse("program_specs:spec_export_docx", args=[spec.pk]))
        self.assertEqual(r_docx.status_code, 200)
        doc = Document(io.BytesIO(r_docx.content))
        sig_text = "\n".join(
            cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells
        )
        self.assertIn("د. عبدالرحمن الهادي", sig_text)
        self.assertIn("أ.د. المراجع الأكاديمي", sig_text)
        self.assertIn("أ.د. عبدالكريم عميد الهندسة", sig_text)
        self.assertIn("د. ضابط الجودة", sig_text)
        self.assertNotIn("لجنة إعداد وتطوير البرنامج", sig_text)
        self.assertNotIn("التوقيع: ...........................", sig_text)


class BackendAuditRegressionTests(TestCase):
    """اختبارات انحدار شاملة لجميع إصلاحات P0/P1/P2 في core و program_specs."""

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_REG",
            arabic_name="جامعة الاختبارات",
            english_name="Regression University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.fac_a = AcademicUnit.objects.create(
            code="FAC_REGA",
            arabic_name="كلية أ",
            english_name="Faculty A",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.fac_b = AcademicUnit.objects.create(
            code="FAC_REGB",
            arabic_name="كلية ب",
            english_name="Faculty B",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept_a = AcademicUnit.objects.create(
            code="DEPT_REGA",
            arabic_name="قسم أ",
            english_name="Department A",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.fac_a,
        )
        self.dept_b = AcademicUnit.objects.create(
            code="DEPT_REGB",
            arabic_name="قسم ب",
            english_name="Department B",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.fac_b,
        )
        InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_REG",
            university_name_ar="جامعة الاختبارات",
            university_name_en="Regression University",
            active_academic_year="2026/2027",
            is_initialized=True,
        )
        self.prog = AcademicProgram.objects.create(
            academic_unit_id=self.dept_a,
            program_code="REG100",
            program_name="برنامج اختباري",
            degree_awarded="بكالوريوس العلوم",
            duration_years=4,
        )
        self.mgr_user = User.objects.create_superuser("reg_mgr", "mgr@reg.edu", "Pass@12345")
        self.spec_user = User.objects.create_user("reg_spec", "spec@reg.edu", "Pass@12345")
        self.spec_staff = AcademicStaff.objects.create(
            user=self.spec_user,
            full_name="موصّف أ",
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            academic_unit=self.dept_a,
        )
        self.spec_staff.assigned_programs.add(self.prog)
        self.rev_user = User.objects.create_user("reg_rev", "rev@reg.edu", "Pass@12345")
        self.rev_staff = AcademicStaff.objects.create(
            user=self.rev_user,
            full_name="مراجع أ",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=self.dept_a,
        )
        self.qa_user = User.objects.create_user("reg_qa", "qa@reg.edu", "Pass@12345")
        self.qa_staff = AcademicStaff.objects.create(
            user=self.qa_user,
            full_name="ضابط جودة أ",
            role=AcademicStaff.Role.QA_OFFICER,
            academic_unit=self.fac_a,
        )

    def _create_complete_spec(self, *, status=ApprovalStatus.DRAFT):
        spec = ProgramSpecification.objects.create(
            academic_program_id=self.prog,
            version_number=1,
            academic_year="2026/2027",
            status=status,
            is_active=True,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
            duration_semesters=8,
            target_credit_hours=Decimal("3.00"),
            passing_grade=Decimal("50.00"),
            mission="رسالة اختبارية.",
            introduction="مقدمة اختبارية.",
            created_by=self.spec_user,
            updated_by=self.spec_user,
        )
        ProjectAssessmentItem.objects.create(
            program_specification=spec, item_title="المشروع", marks_distribution=100, display_order=1
        )
        dom = SpecDomain.objects.create(
            program_specification=spec, theme_code="1", domain_name="مجال 1", order=1
        )
        ts = SpecTeachingStrategy.objects.create(program_specification=spec, strategy_name="محاضرات")
        as_ = SpecAssessmentStrategy.objects.create(program_specification=spec, strategy_name="اختبار")
        SpecProgramPolicy.objects.create(program_specification=spec, policy_title="سياسة", policy_text="نص")
        SpecGradingScale.objects.create(
            program_specification=spec, grade_ar="راسب", grade_en="F", min_score=0, max_score=Decimal("49.99"), is_passing=False, order=1
        )
        SpecGradingScale.objects.create(
            program_specification=spec, grade_ar="ممتاز", grade_en="A", min_score=50, max_score=100, is_passing=True, order=2
        )
        SpecFacilityRequired.objects.create(program_specification=spec, facility_type="معمل", facility_name="معمل 1")
        SpecProgramAssessment.objects.create(
            program_specification=spec, assessment_type="الخريجون", sample="الكل", instruments_used="استبيان"
        )
        ref = ReferenceProgram.objects.create(
            program_specification_id=spec, reference_type="programs", university_name="مرجع", program_name="P"
        )
        ReferenceObjective.objects.create(reference_program_id=ref, objective_order=1, objective_text="هدف")
        LearningOutcomes.objects.create(reference_program_id=ref, outcome_code="O1", pilos_type="A", outcome_text="مخرج")
        RefCourse.objects.create(reference_program_id=ref, course_name="مقرر مرجعي", theory_hours=3)
        po = ObjectivesLinkingMapping.objects.create(
            program_specification_id=spec, objective_code="PO1", final_objective_version="هدف برنامج"
        )
        cl = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="RG1111",
            final_course_name="مقرر أساسي",
            english_name="Core Course",
            domain_id=dom,
            lecture_hours=3,
            level_number=1,
            semester_number=1,
            order_in_domain=1,
        )
        for code in ("A1", "B1", "C1", "D1"):
            lol = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=spec, plo_code=code, pilos_type=code[0], final_version=f"مخرج {code}"
            )
            po.learning_outcomes_linking_id.add(lol)
            al = PILOStrategyAlignment.objects.create(program_specification=spec, pilo_linking=lol)
            al.spec_teaching_strategies.add(ts)
            al.spec_assessment_strategies.add(as_)
            MappingPILOsWithCourse.objects.create(
                courses_linking_id=cl, learning_outcomes_linking_id=lol, level=MappingPILOsWithCourse.Level.ADVANCED
            )
        GraduateSpecification.objects.create(
            program_specification_id=spec, attribute_code="GA1", title="سمة", description="وصف"
        )
        return spec

    def test_fail_closed_rbac_for_instructor_unapproved_and_staffless_users(self):
        from academic_structure.models import Course, CourseOffering, StudyPlan
        from core.permissions import (
            get_accessible_courses_qs,
            get_accessible_programs_qs,
            get_unit_role_recipients,
            get_user_role_profile,
        )

        # 1. أستاذ مقرر معتمد: محصور صراحةً في assigned_courses فقط (بلا مقررات مسندة -> 0 برامج و0 مقررات)
        inst_user = User.objects.create_user("inst_u", "inst@reg.edu", "Pass@12345")
        inst_staff = AcademicStaff.objects.create(
            user=inst_user,
            full_name="أستاذ المقرر",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept_a,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        prof_inst = get_user_role_profile(inst_user)
        self.assertEqual(prof_inst["role_key"], "instructor")
        self.assertFalse(prof_inst["can_specifier"])
        self.assertFalse(prof_inst["can_reviewer"])
        self.assertFalse(prof_inst["can_qa"])
        self.assertEqual(list(get_accessible_programs_qs(inst_user)), [])
        self.assertEqual(list(get_accessible_courses_qs(inst_user)), [])

        # عند إسناد مقرر ضمن البرنامج لأستاذ المقرر، يظهر له ذلك المقرر والبرنامج الحاضن فقط
        from academic_structure.models import AcademicLevel

        lvl = AcademicLevel.objects.create(
            level_code="L1-S1", level_number="1", semester_number="1", academic_year_name="الأولى", semester_name="الأول"
        )
        plan = StudyPlan.objects.create(academic_program_id=self.prog, study_name="خطة أ", start_year=2026, is_active=True)
        crs = Course.objects.create(course_code="INST101", arabic_name="مقرر اختباري", english_name="Inst Course", lecture_hours=3)
        CourseOffering.objects.create(course=crs, study_plan=plan, academic_level=lvl, semester_number=1)
        inst_staff.assigned_courses.add(crs)
        self.assertEqual(list(get_accessible_courses_qs(inst_user)), [crs])
        self.assertEqual(list(get_accessible_programs_qs(inst_user)), [self.prog])

        c_inst = Client()
        c_inst.force_login(inst_user)
        self.assertEqual(c_inst.get(reverse("program_specs:dashboard")).status_code, 302)
        self.assertEqual(c_inst.get(reverse("program_specs:reviewer_dashboard")).status_code, 302)
        self.assertEqual(c_inst.get(reverse("program_specs:qa_dashboard")).status_code, 302)

        # 2. موصّف قيد الانتظار (غير معتمد) ومستخدم بدون ملف AcademicStaff: محجوبان بالكامل (Fail-Closed)
        pending_user = User.objects.create_user("pend_u", "pend@reg.edu", "Pass@12345")
        AcademicStaff.objects.create(
            user=pending_user,
            full_name="موصّف معلق",
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            academic_unit=self.dept_a,
            registration_status=AcademicStaff.RegistrationStatus.PENDING,
        )
        prof_pend = get_user_role_profile(pending_user)
        self.assertFalse(prof_pend["can_specifier"])
        self.assertEqual(get_accessible_programs_qs(pending_user).count(), 0)

        staffless_user = User.objects.create_user("plain_u", "plain@reg.edu", "Pass@12345")
        prof_plain = get_user_role_profile(staffless_user)
        self.assertFalse(prof_plain["can_specifier"])
        self.assertEqual(get_accessible_programs_qs(staffless_user).count(), 0)

        # 3. ضابط الجودة المحلي يتلقى إشعارات كليته أولاً دون إزعاج ضابط الجودة المركزي، مع فولباك للمركزي عند عدم وجود ضابط محلي
        self.fac_a.parent_unit_id = None
        self.fac_a.save(update_fields=["parent_unit_id"])
        univ_qa = AcademicStaff.objects.create(
            full_name="ضابط جودة جامعي",
            role=AcademicStaff.Role.QA_OFFICER,
            academic_unit=self.univ,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        spec = self._create_complete_spec()
        recs = get_unit_role_recipients(spec, [AcademicStaff.Role.QA_OFFICER])
        self.assertIn(self.qa_staff, recs)
        self.assertNotIn(univ_qa, recs)

        prog_b = AcademicProgram.objects.create(
            academic_unit_id=self.dept_b,
            program_code="REGB1",
            program_name="برنامج كلية ب",
            degree_awarded="بكالوريوس",
            duration_years=4,
        )
        spec_b = ProgramSpecification.objects.create(
            academic_program_id=prog_b,
            version_number=1,
            academic_year="2026/2027",
            status=ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
        )
        recs_b = get_unit_role_recipients(spec_b, [AcademicStaff.Role.QA_OFFICER])
        self.assertIn(univ_qa, recs_b)

    def test_reviewer_note_cleanup_in_place_upsert_and_reflagging(self):
        from program_specs.services.workflow_permissions import get_spec_review_summary

        spec = self._create_complete_spec(status=ApprovalStatus.SUBMITTED_TO_HOD)
        proj_item = spec.project_assessment_items.first()
        dom = spec.spec_domains.first()
        ct_proj = ContentType.objects.get_for_model(ProjectAssessmentItem)
        ct_dom = ContentType.objects.get_for_model(SpecDomain)

        note_proj = ReviewerNote.objects.create(
            program_specification=spec,
            reviewer=self.rev_user,
            content_type=ct_proj,
            object_id=proj_item.pk,
            clarity=ReviewerNote.ClarityChoice.UNCLEAR,
            note_text="توضيح البند",
        )
        ReviewerNote.objects.create(
            program_specification=spec,
            reviewer=self.rev_user,
            content_type=ct_dom,
            object_id=dom.pk,
            clarity=ReviewerNote.ClarityChoice.UNCLEAR,
            note_text="ملاحظة مجال",
        )
        # ملاحظة يتيمة تشير لسجل غير موجود لا تدخل في الحساب
        ReviewerNote.objects.create(
            program_specification=spec,
            reviewer=self.rev_user,
            content_type=ct_dom,
            object_id=999999,
            clarity=ReviewerNote.ClarityChoice.UNCLEAR,
        )
        summary = get_spec_review_summary(spec)
        self.assertEqual(summary["total_evaluated"], 2)

        # إعادة تقييم بملاحظة نصية جديدة تعيد فتح الملاحظة (is_resolved=False) وتُرجع resolved_count
        note_proj.is_resolved = True
        note_proj.clarity = ReviewerNote.ClarityChoice.CLEAR
        note_proj.save()
        c_rev = Client()
        c_rev.force_login(self.rev_user)
        r_save = c_rev.post(
            reverse("program_specs:api_save_reviewer_note", args=[spec.pk]),
            data=json.dumps(
                {
                    "content_type_id": ct_proj.pk,
                    "object_id": proj_item.pk,
                    "clarity": "clear",
                    "appropriateness": "appropriate",
                    "measurability": "realistic",
                    "note_text": "ملاحظة جديدة بعد الحل",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(r_save.status_code, 200)
        payload = r_save.json()
        self.assertFalse(payload["is_resolved"])
        self.assertIn("resolved_count", payload)
        self.assertEqual(payload["resolved_count"], 0)

        # عند إرجاع الوثيقة للموصّف وحفظ الخطوة 1، يتم تحديث ProjectAssessmentItem في مكانه فتبقى الملاحظة
        spec.status = ApprovalStatus.RETURNED_BY_HOD
        spec.save(update_fields=["status"])
        c_spec = Client()
        c_spec.force_login(self.spec_user)
        c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 1]),
            {
                "action": "save_identity",
                "academic_year": "2026/2027",
                "duration_semesters": "8",
                "mission": spec.mission,
                "introduction": spec.introduction,
                "proj_item_title": [proj_item.item_title],
                "proj_item_marks": ["100"],
            },
        )
        self.assertTrue(ProjectAssessmentItem.objects.filter(pk=proj_item.pk).exists())
        self.assertTrue(ReviewerNote.objects.filter(pk=note_proj.pk).exists())

        # حذف المجال ينظف ReviewerNote تلقائياً عبر post_delete ويدوياً
        c_spec.post(
            reverse("program_specs:wizard_step", args=[spec.pk, 2]),
            {"action": "delete_spec_domain", "subtab": "domains", "domain_id": str(dom.pk)},
        )
        self.assertFalse(ReviewerNote.objects.filter(content_type=ct_dom, object_id=dom.pk).exists())

    def test_state_machine_guards_and_post_logout(self):
        # تسجيل الخروج POST فقط
        c_spec = Client()
        c_spec.force_login(self.spec_user)
        self.assertEqual(c_spec.get(reverse("aqmas_logout")).status_code, 405)
        self.assertEqual(c_spec.post(reverse("aqmas_logout")).status_code, 302)

        spec = self._create_complete_spec(status=ApprovalStatus.DRAFT)
        # المراجع لا يطلع على المسودات غير المرسلة
        c_rev = Client()
        c_rev.force_login(self.rev_user)
        self.assertEqual(c_rev.get(reverse("program_specs:reviewer_spec_detail", args=[spec.pk])).status_code, 302)

        # المدير لا يعتمد وثيقة مسودة مباشرة من الخطوة 6
        c_mgr = Client()
        c_mgr.force_login(self.mgr_user)
        c_mgr.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "approve_specification"})
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.DRAFT)

        # التدرج الصحيح إلى الاعتماد
        spec.status = ApprovalStatus.SUBMITTED_TO_QA_OFFICER
        spec.save(update_fields=["status"])
        c_qa = Client()
        c_qa.force_login(self.qa_user)
        c_qa.post(
            reverse("program_specs:qa_submit_decision", args=[spec.pk]),
            {"decision": "approve_and_promote", "decision_notes": "اعتماد"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.APPROVED)

        # ضابط الجودة لا يستطيع إرجاع وثيقة APPROVED أو ARCHIVED، ولا يُعاد فتح المعتمد كمسودة
        c_mgr.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "reopen_as_draft"})
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.APPROVED)
        c_qa.post(
            reverse("program_specs:qa_submit_decision", args=[spec.pk]),
            {"decision": "return_to_specifier", "decision_notes": "محاولة تراجع"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.APPROVED)

        spec.status = ApprovalStatus.ARCHIVED
        spec.is_active = False
        spec.save(update_fields=["status", "is_active"])
        c_qa.post(
            reverse("program_specs:qa_submit_decision", args=[spec.pk]),
            {"decision": "return_to_reviewer", "decision_notes": "محاولة تراجع"},
        )
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.ARCHIVED)

        # لا يمكن إعادة فتح وثيقة ARCHIVED كمسودة
        c_mgr.post(reverse("program_specs:wizard_step", args=[spec.pk, 6]), {"action": "reopen_as_draft"})
        spec.refresh_from_db()
        self.assertEqual(spec.status, ApprovalStatus.ARCHIVED)

        # الوثيقة المؤرشفة تظل متاحة للعرض في الخطوة 6 حتى لو أُزيلت بعض حقول الخطوات السابقة
        spec.mission = ""
        spec.save(update_fields=["mission"])
        self.assertEqual(c_mgr.get(reverse("program_specs:wizard_step", args=[spec.pk, 6])).status_code, 200)

        # منع حذف الوثيقة المُرجَعة (غير DRAFT)
        spec_ret = ProgramSpecification.objects.create(
            academic_program_id=self.prog,
            version_number=2,
            status=ApprovalStatus.RETURNED_BY_HOD,
            is_active=True,
        )
        c_spec.force_login(self.spec_user)
        c_spec.post(reverse("program_specs:delete_draft_spec", args=[spec_ret.pk]))
        self.assertTrue(ProgramSpecification.objects.filter(pk=spec_ret.pk).exists())

        # لوحة الموصّف تحسب next_version_number من أحدث إصدار وليس من النشط فقط
        r_dash = c_spec.get(reverse("program_specs:dashboard"))
        self.assertEqual(r_dash.context["program_cards"][0]["next_version_number"], 3)

    def test_system_admin_preserves_staff_unit_fields_and_blocks_cycles(self):
        c_mgr = Client()
        c_mgr.force_login(self.mgr_user)

        # تعطيل الحساب وإضافة بيانات سيرة ذاتية
        self.spec_user.is_active = False
        self.spec_user.email = "keep@reg.edu"
        self.spec_user.save(update_fields=["is_active", "email"])
        self.spec_staff.qualification = "دكتوراه"
        self.spec_staff.specialization = "ذكاء اصطناعي"
        self.spec_staff.phone = "777000111"
        self.spec_staff.office_location = "مبنى 2"
        self.spec_staff.save()

        # تعديل الموصّف مع حذف الحقول الاختيارية من POST (محاكاة نموذج جزئي) -> لا تُمحى البيانات ولا يُفعّل الحساب
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=staff",
            {
                "action": "save_staff_user",
                "tab": "staff",
                "staff_id": str(self.spec_staff.pk),
                "username": self.spec_user.username,
                "full_name": "موصّف أ المحدّث",
                "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "academic_unit_id": str(self.dept_a.pk),
            },
        )
        self.spec_user.refresh_from_db()
        self.spec_staff.refresh_from_db()
        self.assertFalse(self.spec_user.is_active)
        self.assertEqual(self.spec_user.email, "keep@reg.edu")
        self.assertEqual(self.spec_staff.qualification, "دكتوراه")
        self.assertEqual(self.spec_staff.phone, "777000111")

        # منع الدورة متعددة المستويات: محاولة جعل fac_a أباً للجامعة univ التي هي أصل fac_a
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=hierarchy",
            {
                "action": "save_unit",
                "tab": "hierarchy",
                "unit_id": str(self.univ.pk),
                "code": self.univ.code,
                "arabic_name": self.univ.arabic_name,
                "unit_type_2": AcademicUnit.UnitType2.UNIVERSITY,
                "parent_unit_id": str(self.dept_a.pk),
            },
        )
        self.univ.refresh_from_db()
        self.assertIsNone(self.univ.parent_unit_id)

        # حفظ القيم vision/values في الكلية عند تعديلها بدون إرسالها
        self.fac_a.vision = "رؤية الكلية"
        self.fac_a.values = "قيم الكلية"
        self.fac_a.save(update_fields=["vision", "values"])
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=hierarchy",
            {
                "action": "save_unit",
                "tab": "hierarchy",
                "unit_id": str(self.fac_a.pk),
                "code": self.fac_a.code,
                "arabic_name": "كلية أ المحدثة",
                "unit_type_2": AcademicUnit.UnitType2.FACULTY,
                "parent_unit_id": str(self.univ.pk),
            },
        )
        self.fac_a.refresh_from_db()
        self.assertEqual(self.fac_a.vision, "رؤية الكلية")
        self.assertEqual(self.fac_a.values, "قيم الكلية")

        # إنشاء برنامج مع اختيار درجة الماجستير، ثم إسناده من تبويب المستخدمين مع عدم تكرار الإشعار
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=programs",
            {
                "action": "save_program",
                "tab": "programs",
                "academic_unit_id": str(self.dept_a.pk),
                "program_code": "MS_REG",
                "program_name": "ماجستير اختباري",
                "degree_type": ProgramSpecification.DegreeTypes.MASTERS,
                "open_initial_spec": "1",
            },
        )
        ms_prog = AcademicProgram.objects.get(program_code="MS_REG")
        ms_spec = ProgramSpecification.objects.get(academic_program_id=ms_prog, version_number=1)
        self.assertEqual(ms_spec.degree_type, ProgramSpecification.DegreeTypes.MASTERS)

        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=staff",
            {
                "action": "save_staff_user",
                "tab": "staff",
                "staff_id": str(self.spec_staff.pk),
                "username": self.spec_user.username,
                "full_name": "موصّف أ المحدّث",
                "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "academic_unit_id": str(self.dept_a.pk),
                "sync_assigned_programs": "1",
                "assigned_program_ids": [str(self.prog.pk), str(ms_prog.pk)],
            },
        )
        first_notif_cnt = WorkflowNotification.objects.filter(recipient=self.spec_staff).count()
        self.assertEqual(first_notif_cnt, 1)

        # إعادة الحفظ بنفس البرامج لا يرسل إشعاراً مكرراً
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=staff",
            {
                "action": "save_staff_user",
                "tab": "staff",
                "staff_id": str(self.spec_staff.pk),
                "username": self.spec_user.username,
                "full_name": "موصّف أ المحدّث",
                "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "academic_unit_id": str(self.dept_a.pk),
                "sync_assigned_programs": "1",
                "assigned_program_ids": [str(self.prog.pk), str(ms_prog.pk)],
            },
        )
        self.assertEqual(
            WorkflowNotification.objects.filter(recipient=self.spec_staff).count(),
            first_notif_cnt,
        )

    def test_courses_linking_validation_bulk_swap_cloner_annexes_and_rich_text(self):
        from core.services import approve_and_promote_program_specification
        from program_specs.services.annexes_docx import (
            _normalize_annex_key,
            build_annex12_rows_and_totals,
        )
        from program_specs.services.rich_text_docx import _DomNode, _contains_img, render_rich_html_to_docx
        from program_specs.services.spec_cloner import clone_program_specification
        import docx as py_docx

        spec1 = self._create_complete_spec(status=ApprovalStatus.SUBMITTED_TO_QA_OFFICER)
        spec1.specification_text = "نص توصيف محفوظ"
        spec1.save(update_fields=["specification_text"])

        # Step 1 لا يمسح specification_text عند غيابه من POST
        spec1_draft = ProgramSpecification.objects.create(
            academic_program_id=self.prog,
            version_number=2,
            status=ApprovalStatus.DRAFT,
            is_active=False,
            specification_text="نص مهم لا يُمسح",
        )
        c_spec = Client()
        c_spec.force_login(self.spec_user)
        c_spec.post(
            reverse("program_specs:wizard_step", args=[spec1_draft.pk, 1]),
            {
                "action": "save_identity",
                "academic_year": "2026/2027",
                "duration_semesters": "8",
                "mission": "رسالة",
                "introduction": "مقدمة",
            },
        )
        spec1_draft.refresh_from_db()
        self.assertEqual(spec1_draft.specification_text, "نص مهم لا يُمسح")

        # CoursesLinking.clean() يمنع الربط بين وثائق مختلفة أو المتطلب الذاتي
        dom_other = SpecDomain.objects.create(
            program_specification=spec1_draft, theme_code="2", domain_name="مجال آخر"
        )
        c1 = spec1.derived_courses.first()
        bad_cl = CoursesLinking(
            program_specification_id=spec1,
            final_course_name="مقرر مخالف",
            domain_id=dom_other,
            pre_request=c1,
        )
        with self.assertRaises(ValidationError):
            bad_cl.full_clean()

        self_prereq = CoursesLinking(
            pk=c1.pk,
            program_specification_id=spec1,
            final_course_name=c1.final_course_name,
            pre_request=c1,
        )
        with self.assertRaises(ValidationError):
            self_prereq.full_clean()

        # الترحيل ثم الاستنساخ يحافظ على روابط التتبع FKs ويعطّل الإصدار النشط السابق عند is_active=True
        approve_and_promote_program_specification(spec1, actor_user=self.qa_user)
        spec1.refresh_from_db()
        cloned = clone_program_specification(spec1, 3, is_active=True, user=self.spec_user)
        spec1.refresh_from_db()
        self.assertFalse(spec1.is_active)
        self.assertTrue(cloned.is_active)
        self.assertIsNotNone(cloned.derived_objectives.first().program_objective_id)
        self.assertIsNotNone(cloned.derived_pilos.first().program_pilo_id)
        self.assertIsNotNone(cloned.derived_courses.first().program_course_id)

        # نقاط AJAX ترجع JSON 400/404 على المعرفات غير الصالحة بدلاً من 500/HTML 404
        r_bad_ajax = c_spec.post(
            reverse("program_specs:api_toggle_po_pilo", args=[cloned.pk]),
            data='{"olm_id":"abc","lol_id":1}',
            content_type="application/json",
        )
        self.assertEqual(r_bad_ajax.status_code, 400)
        self.assertFalse(r_bad_ajax.json()["ok"])
        r_missing_ajax = c_spec.post(
            reverse("program_specs:api_toggle_pilo_strategy", args=[cloned.pk]),
            data='{"lol_id":%d,"kind":"teaching","strategy_id":999999}' % cloned.derived_pilos.first().pk,
            content_type="application/json",
        )
        self.assertEqual(r_missing_ajax.status_code, 404)
        self.assertFalse(r_missing_ajax.json()["ok"])

        # التحقق من خصائص VersionedDocument و BaseModel.save() لترقيم order لكل وثيقة
        self.assertTrue(spec1.is_approved)
        self.assertFalse(cloned.is_approved)
        for code_i in (0, 1, 3, 4, 5, 6, 7, 8, 9):
            SpecDomain.objects.create(
                program_specification=spec1_draft,
                theme_code=str(code_i),
                domain_name=f"مجال {code_i}",
                order=0,
            )
        self.assertEqual(
            SpecDomain.objects.filter(program_specification=spec1_draft).order_by("-order").first().order,
            10,
        )

        # _normalize_annex_key ترجع None للمفاتيح غير الصالحة و HTTP 404
        self.assertIsNone(_normalize_annex_key("nonexistent"))
        c_qa = Client()
        c_qa.force_login(self.qa_user)
        self.assertEqual(
            c_qa.get(reverse("export_single_annex", args=[spec1.pk, "invalid99"])).status_code,
            404,
        )

        # Annex 12 يضم المجموعات الاختيارية والاختياريات المستقلة معاً
        slot_c = CoursesLinking.objects.create(
            program_specification_id=cloned,
            course_code="RG41E1",
            final_course_name="خانة اختياري",
            elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
            course_type=CoursesLinking.CourseType.ELECTIVE,
            lecture_hours=3,
            level_number=4,
            semester_number=1,
        )
        CoursesLinking.objects.create(
            program_specification_id=cloned,
            course_code="RG4112",
            final_course_name="خيار 1",
            elective_mode=CoursesLinking.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot_c,
            course_type=CoursesLinking.CourseType.ELECTIVE,
            lecture_hours=3,
            level_number=4,
            semester_number=1,
        )
        CoursesLinking.objects.create(
            program_specification_id=cloned,
            course_code="RG4203",
            final_course_name="اختياري مستقل",
            elective_mode=CoursesLinking.ElectiveMode.NOT_ELECTIVE,
            course_type=CoursesLinking.CourseType.ELECTIVE,
            lecture_hours=2,
            level_number=4,
            semester_number=2,
        )
        from program_specs.services.alignment_helpers import build_spec_study_plan_context

        sp_ctx = build_spec_study_plan_context(cloned)
        a12 = build_annex12_rows_and_totals(
            cloned,
            sp_ctx["offerings"],
            elective_groups=sp_ctx["elective_groups"],
            domains=list(cloned.spec_domains.all()),
        )
        self.assertEqual(a12["grand_ch"], 8)
        self.assertEqual(sum(r["credit_hours"] for r in a12["rows"]), 8)

        # rich_text_docx: فحص الصور المتداخلة داخل <span>
        b64_1x1 = (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
            "+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        doc = py_docx.Document()
        ok = render_rich_html_to_docx(
            doc,
            f'<p><span><img src="data:image/png;base64,{b64_1x1}"></span></p>',
        )
        self.assertTrue(ok)
        self.assertGreaterEqual(len(doc.inline_shapes), 1)
        nested = _DomNode("p")
        sp = _DomNode("span")
        sp.children.append(_DomNode("img"))
        nested.children.append(sp)
        self.assertTrue(_contains_img(nested))

        # print_program_specification يتضمن project_start_idx و duration_years الصحيح لفصل واحد
        cloned.duration_semesters = 1
        cloned.save(update_fields=["duration_semesters"])
        r_pdf_html = c_qa.get(reverse("print_program_specification", args=[cloned.pk]))
        self.assertEqual(r_pdf_html.status_code, 200)
        self.assertEqual(r_pdf_html.context["spec_duration_years"], 1)
        self.assertIn("project_start_idx", r_pdf_html.context)

        # context processor exposes static_ver and scoped unread notifications
        self.assertEqual(r_pdf_html.context["static_ver"], "20261208")
        r_home = c_qa.get(reverse("program_specs:qa_dashboard"))
        self.assertEqual(r_home.context["static_ver"], "20261208")
        self.assertIn("aq_unread_notifications_count", r_home.context)
        self.assertIn("aq_unread_notifications", r_home.context)


# ==============================================================================
# حزم الاختبارات المخصصة لخطة الترقية الجامعية الشاملة (المراحل 1–3)
# ==============================================================================


def _seed_valid_spec_for_prog(
    program: AcademicProgram,
    actor_user,
    *,
    code_prefix: str = "CS",
    status: str = ApprovalStatus.DRAFT,
    credit_hours: int = 3,
):
    """منشئ مختصر لوثيقة توصيف مكتملة البوابات الخمس لاختبارات الخطة الشاملة."""
    spec = ProgramSpecification.objects.create(
        academic_program_id=program,
        version_number=1,
        academic_year="2026/2027",
        status=status,
        is_active=True,
        degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
        study_system=ProgramSpecification.StudySystems.SEMESTER,
        attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
        duration_semesters=8,
        target_credit_hours=Decimal(f"{credit_hours}.00"),
        passing_grade=Decimal("50.00"),
        mission=f"رسالة برنامج {program.program_code}.",
        introduction=f"مقدمة برنامج {program.program_code}.",
        created_by=actor_user,
        updated_by=actor_user,
    )
    ProjectAssessmentItem.objects.create(
        program_specification=spec, item_title="مناقشة المشروع", marks_distribution=100, display_order=1
    )
    dom = SpecDomain.objects.create(
        program_specification=spec, theme_code="1", domain_name="المجال الأساسي", order=1
    )
    ts = SpecTeachingStrategy.objects.create(
        program_specification=spec, strategy_name="المحاضرات التفاعلية", order=1
    )
    as_ = SpecAssessmentStrategy.objects.create(
        program_specification=spec, strategy_name="الاختبارات التحريرية", order=1
    )
    SpecProgramPolicy.objects.create(
        program_specification=spec, policy_title="سياسة الحضور", policy_text="75% حد أدنى", order=1
    )
    SpecGradingScale.objects.create(
        program_specification=spec,
        grade_ar="راسب",
        grade_en="F",
        min_score=0,
        max_score=Decimal("49.99"),
        is_passing=False,
        order=1,
    )
    SpecGradingScale.objects.create(
        program_specification=spec,
        grade_ar="ممتاز",
        grade_en="A",
        min_score=50,
        max_score=100,
        is_passing=True,
        order=2,
    )
    SpecFacilityRequired.objects.create(
        program_specification=spec, facility_type="مختبر", facility_name="معمل الحوسبة", order=1
    )
    SpecProgramAssessment.objects.create(
        program_specification=spec, assessment_type="الطلبة", sample="100%", instruments_used="استبيان", order=1
    )
    ReferenceProgram.objects.create(
        program_specification_id=spec,
        reference_type="programs",
        university_name="جامعة مرجعية",
        program_name="Ref Prog",
    )
    po = ObjectivesLinkingMapping.objects.create(
        program_specification_id=spec, objective_code="PO1", final_objective_version="هدف البرنامج الأول"
    )
    cl = CoursesLinking.objects.create(
        program_specification_id=spec,
        course_code=f"{code_prefix}1101",
        final_course_name=f"مقرر {code_prefix}",
        english_name=f"{code_prefix} Course",
        domain_id=dom,
        lecture_hours=credit_hours,
        level_number=1,
        semester_number=1,
        order_in_domain=1,
    )
    lols = []
    for code in ("A1", "B1", "C1", "D1"):
        lol = LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=spec, plo_code=code, pilos_type=code[0], final_version=f"مخرج {code}"
        )
        po.learning_outcomes_linking_id.add(lol)
        al = PILOStrategyAlignment.objects.create(program_specification=spec, pilo_linking=lol)
        al.spec_teaching_strategies.add(ts)
        al.spec_assessment_strategies.add(as_)
        MappingPILOsWithCourse.objects.create(
            courses_linking_id=cl,
            learning_outcomes_linking_id=lol,
            level=MappingPILOsWithCourse.Level.ADVANCED,
        )
        lols.append(lol)
    ga = GraduateSpecification.objects.create(
        program_specification_id=spec, attribute_code="GA1", title="خريج متميز", description="وصف"
    )
    ga.learning_outcomes_linking_id.add(lols[0])
    return spec, cl, lols


class UniversityHierarchyAndDecouplingTests(TestCase):
    """اختبارات الهرمية الجامعية والترحيل للجداول الرسمية وفك الارتباط في السجل الرسمي."""

    def test_university_hierarchy_and_decoupling(self):
        from academic_structure.models import (
            AcademicLevel,
            AssessmentStrategy as AcadAssessmentStrategy,
            Course as AcadCourse,
            CourseOffering as AcadCourseOffering,
            CurriculumMap,
            GraduateAttribute as AcadGraduateAttribute,
            ProgramPILOs as AcadProgramPILOs,
            ProgramProjectAssessment,
            StudyPlan as AcadStudyPlan,
            TeachingStrategy as AcadTeachingStrategy,
        )
        from academic_structure.views import get_bilingual_caqa_context

        univ = AcademicUnit.objects.create(
            code="UNIV_HIER",
            arabic_name="جامعة الاختبار الكبرى",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        fac1 = AcademicUnit.objects.create(
            code="FAC_1",
            arabic_name="كلية الهندسة",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=univ,
        )
        fac2 = AcademicUnit.objects.create(
            code="FAC_2",
            arabic_name="كلية العلوم",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=univ,
        )
        dept1 = AcademicUnit.objects.create(
            code="DEP_1",
            arabic_name="قسم البرمجيات",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=fac1,
        )
        dept2 = AcademicUnit.objects.create(
            code="DEP_2",
            arabic_name="قسم الرياضيات",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=fac2,
        )

        # 1. التحقق من AcademicUnit.clean() ومنع إسناد كلية تحت قسم أو إنشاء دورة هرمية
        bad_fac = AcademicUnit(
            code="BAD_FAC",
            arabic_name="كلية مخالفة",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=dept1,
        )
        with self.assertRaises(ValidationError):
            bad_fac.full_clean()

        univ.parent_unit_id = fac1
        with self.assertRaises(ValidationError):
            univ.full_clean()
        univ.parent_unit_id = None

        # 2. التحقق من AcademicProgram.clean(): قسم علمي فقط + تفرد الرمز على مستوى الجامعة بدون حساسية حالة الأحرف
        prog_on_fac = AcademicProgram(
            academic_unit_id=fac1, program_code="BAD_P", program_name="مخالف", duration_years=4
        )
        with self.assertRaises(ValidationError):
            prog_on_fac.full_clean()

        prog1 = AcademicProgram.objects.create(
            academic_unit_id=dept1, program_code="SE_BS", program_name="هندسة البرمجيات", duration_years=4
        )
        self.assertEqual(prog1.get_hierarchy_chain(), (dept1, fac1, univ))

        dup_ci = AcademicProgram(
            academic_unit_id=dept2, program_code="se_bs", program_name="مكرر في كلية أخرى", duration_years=4
        )
        with self.assertRaises(ValidationError):
            dup_ci.full_clean()

        # 3. ترحيل وثيقة معتمدة يتحقق من الجداول الخمسة الجديدة في academic_structure
        user = User.objects.create_superuser("hier_admin", "h@test.edu", "Pass@12345")
        spec, cl, _lols = _seed_valid_spec_for_prog(prog1, user, code_prefix="SE")
        approve_and_promote_program_specification(spec, actor_user=user)

        self.assertEqual(CurriculumMap.objects.filter(pilo__academic_program_id=prog1).count(), 4)
        self.assertEqual(ProgramProjectAssessment.objects.filter(academic_program_id=prog1).count(), 1)
        self.assertEqual(AcadGraduateAttribute.objects.get(academic_program_id=prog1).pilos.count(), 1)
        pilo_a1 = AcadProgramPILOs.objects.get(academic_program_id=prog1, plo_code="A1")
        self.assertEqual(pilo_a1.teaching_strategies.count(), 1)
        self.assertEqual(pilo_a1.assessment_strategies.count(), 1)

        acad_c = AcadCourse.objects.get(course_code="SE1101")
        self.assertEqual(acad_c.owning_unit, dept1)

        # 4. CourseOffering overrides + effective_* properties
        plan = AcadStudyPlan.objects.get(academic_program_id=prog1, is_active=True)
        lvl2 = AcademicLevel.objects.create(
            level_code="L2S2",
            level_number="2",
            semester_number="2",
            academic_year_name="السنة الثانية",
            semester_name="الفصل الثاني",
        )
        off = AcadCourseOffering.objects.get(study_plan=plan, course=acad_c)
        self.assertEqual(off.effective_course_type, acad_c.course_type)
        self.assertEqual(off.effective_course_source, acad_c.course_source)
        off.course_type_override = AcadCourse.CourseType.ELECTIVE
        off.course_source_override = AcadCourse.CourseSource.FACULTY
        off.academic_level = lvl2
        off.semester_number = 2
        off.save()
        self.assertEqual(off.effective_course_type, AcadCourse.CourseType.ELECTIVE)
        self.assertEqual(off.effective_course_source, AcadCourse.CourseSource.FACULTY)
        self.assertEqual(off.academic_level_id, lvl2.pk)
        self.assertEqual(off.semester_number, 2)

        # 5. السجل الرسمي المعتمد معزول 100% عن مسودة v2 غير المعتمدة
        ProgramSpecification.objects.create(
            academic_program_id=prog1,
            version_number=2,
            academic_year="2027/2028",
            status=ApprovalStatus.DRAFT,
            is_active=False,
            mission="رسالة مسودة v2 يجب ألا تسرب للسجل الرسمي",
        )
        ctx = get_bilingual_caqa_context(prog1.pk)
        self.assertEqual(ctx["program"].mission, spec.mission)
        self.assertNotIn("مسودة v2", ctx["program"].mission)
        self.assertEqual(len(ctx["curriculum_map_rows"]), 1)
        self.assertEqual(len(ctx["pilo_strategy_matrix"]), 4)


class AcademicValidationRulesTests(TestCase):
    """اختبارات قواعد المجال الأكاديمي الصارمة (التقديرات، المتطلبات السابقة، الاختياري، Gate 4 M/A)."""

    def test_academic_validation_rules(self):
        from academic_structure.models import (
            Course as AcadCourse,
            CurriculumMap,
            Domain as AcadDomain,
            ProgramPILOs as AcadProgramPILOs,
        )
        from core.academic_domain import (
            validate_course_prerequisites_graph,
            validate_elective_slot_credits,
            validate_grading_scale_entries,
        )
        from core.services import calculate_course_cilos_attainment
        from course_specs.models import CourseOutcomes, CourseSpecification, TargetLevel

        # 1. تحقق سلم التقديرات (فجوات، تداخل، وغياب حد النجاح)
        gap_errs, gap_warns = validate_grading_scale_entries(
            [
                ("F", Decimal("0"), Decimal("40"), False),
                ("P", Decimal("60"), Decimal("100"), True),
            ],
            passing_grade=Decimal("50"),
        )
        self.assertTrue(len(gap_errs) + len(gap_warns) >= 1)

        overlap_errs, _ = validate_grading_scale_entries(
            [
                ("F", Decimal("0"), Decimal("60"), False),
                ("P", Decimal("50"), Decimal("100"), True),
            ],
            passing_grade=Decimal("50"),
        )
        self.assertTrue(len(overlap_errs) >= 1)

        ok_errs, ok_warns = validate_grading_scale_entries(
            [
                ("F", Decimal("0"), Decimal("49.99"), False),
                ("P", Decimal("50"), Decimal("100"), True),
            ],
            passing_grade=Decimal("50"),
        )
        self.assertEqual(ok_errs, [])
        self.assertEqual(ok_warns, [])

        # 2. تحقق رسم المتطلبات السابقة والاعتماد المتبادل والفصل المماثل
        univ = AcademicUnit.objects.create(
            code="UNIV_VAL", arabic_name="جامعة التحقق", unit_type_1="academic", unit_type_2="university"
        )
        fac = AcademicUnit.objects.create(
            code="FAC_VAL", arabic_name="كلية العلوم", unit_type_1="academic", unit_type_2="faculty", parent_unit_id=univ
        )
        dept = AcademicUnit.objects.create(
            code="DEP_VAL", arabic_name="قسم الفيزياء", unit_type_1="academic", unit_type_2="department", parent_unit_id=fac
        )
        prog = AcademicProgram.objects.create(
            academic_unit_id=dept, program_code="PHYS1", program_name="الفيزياء", duration_years=4
        )
        user = User.objects.create_user("val_u", "val@test.edu", "Pass@12345")
        spec, cl1, lols = _seed_valid_spec_for_prog(prog, user, code_prefix="PH", credit_hours=3)
        dom = spec.spec_domains.first()

        cl_same_sem = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="PH1102",
            final_course_name="مختبر فيزياء",
            domain_id=dom,
            lecture_hours=1,
            level_number=1,
            semester_number=1,
            order_in_domain=2,
            pre_request=cl1,
        )
        prereq_errs = validate_course_prerequisites_graph([cl1, cl_same_sem])
        self.assertTrue(len(prereq_errs) >= 1)

        # إزالة المتطلب من نفس الفصل + إضافة متطلب دوري A->B->A
        cl_same_sem.level_number = 2
        cl_same_sem.save(update_fields=["level_number"])
        cl1.pre_request = cl_same_sem
        cl1.save(update_fields=["pre_request"])
        cycle_errs = validate_course_prerequisites_graph([cl1, cl_same_sem])
        self.assertTrue(len(cycle_errs) >= 1)
        cl1.pre_request = None
        cl1.save(update_fields=["pre_request"])
        cl_same_sem.delete()

        # 3. تحقق تطابق ساعات الاختياري (خيار بساعات مخالفة للخانة)
        slot = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="PH21E1",
            final_course_name="اختياري 1",
            elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
            course_type=CoursesLinking.CourseType.ELECTIVE,
            lecture_hours=3,
            level_number=2,
            semester_number=1,
        )
        opt_bad = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="PH2102",
            final_course_name="خيار بساعتين",
            elective_mode=CoursesLinking.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot,
            course_type=CoursesLinking.CourseType.ELECTIVE,
            lecture_hours=2,
            level_number=2,
            semester_number=1,
        )
        elec_errs = validate_elective_slot_credits([cl1, slot, opt_bad])
        self.assertTrue(len(elec_errs) >= 1)
        opt_bad.lecture_hours = 3
        opt_bad.save(update_fields=["lecture_hours"])
        self.assertEqual(validate_elective_slot_credits([cl1, slot, opt_bad]), [])

        # 4. قاعدة Gate 4 الصارمة: خيار اختياري واحد M/A لا يكفي؛ كل خيارات الخانة M/A يمرر؛ الإجباري يمرر
        opt_2 = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="PH2103",
            final_course_name="خيار ثانٍ",
            elective_mode=CoursesLinking.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot,
            course_type=CoursesLinking.CourseType.ELECTIVE,
            lecture_hours=3,
            level_number=2,
            semester_number=1,
        )
        spec.target_credit_hours = Decimal("6.00")
        spec.save(update_fields=["target_credit_hours"])
        pilo_a1 = lols[0]
        # إزالة M/A عن المقرر الإجباري ووضعه على خيار اختياري واحد فقط -> تفشل Gate 4
        MappingPILOsWithCourse.objects.filter(courses_linking_id=cl1, learning_outcomes_linking_id=pilo_a1).delete()
        MappingPILOsWithCourse.objects.create(
            courses_linking_id=opt_bad,
            learning_outcomes_linking_id=pilo_a1,
            level=MappingPILOsWithCourse.Level.ADVANCED,
        )
        audit_half = audit_program_validation_gates(spec)
        self.assertFalse(audit_half["gates"][3]["passed"])

        # تغطية الخيار الثاني أيضاً بـ M/A -> تنجح Gate 4 لأن كافة خيارات الخانة تغطي M/A
        MappingPILOsWithCourse.objects.create(
            courses_linking_id=opt_2,
            learning_outcomes_linking_id=pilo_a1,
            level=MappingPILOsWithCourse.Level.ADVANCED,
        )
        audit_all_opts = audit_program_validation_gates(spec)
        self.assertTrue(audit_all_opts["gates"][3]["passed"])

        # إعادة تغطية المقرر الإجباري واعتماد التوصيف للتحقق من CurriculumMap + calculate_course_cilos_attainment
        MappingPILOsWithCourse.objects.create(
            courses_linking_id=cl1,
            learning_outcomes_linking_id=pilo_a1,
            level=MappingPILOsWithCourse.Level.ADVANCED,
        )
        approve_and_promote_program_specification(spec, actor_user=user)
        acad_c1 = AcadCourse.objects.get(course_code="PH1101")
        acad_pilo_a1 = AcadProgramPILOs.objects.get(academic_program_id=prog, plo_code="A1")
        cmap = CurriculumMap.objects.get(course=acad_c1, pilo=acad_pilo_a1)
        cs = CourseSpecification.objects.create(
            course_id=acad_c1, version_number=1, is_active=True, academic_year="2026/2027"
        )
        co = CourseOutcomes.objects.create(
            course_id=acad_c1,
            course_specification=cs,
            learning_outcome_code="CLO1",
            learning_outcome_text="يشرح ميكانيكا الكم",
            curriculum_map_entry=cmap,
        )
        self.assertEqual(co.curriculum_map_id, cmap.pk)
        self.assertEqual(co.curriculum_map.pilo.pk, acad_pilo_a1.pk)
        res = calculate_course_cilos_attainment(acad_c1, program=prog)
        self.assertIsNotNone(res)


class GovernanceAndMultiFacultyRBACTests(TestCase):
    """اختبارات الحوكمة الصارمة، إشعارات الكليات المتعددة، resolution_note، وسجل حذف الملاحظات."""

    def test_governance_and_multi_faculty_rbac(self):
        from django.contrib.admin.sites import AdminSite
        from django.test import RequestFactory
        from core.permissions import get_unit_role_recipients
        from program_specs.admin import ProgramSpecificationAdmin
        from program_specs.models import cleanup_reviewer_notes_for_instance

        univ = AcademicUnit.objects.create(
            code="UNIV_GOV", arabic_name="جامعة الحوكمة", unit_type_1="academic", unit_type_2="university"
        )
        fac_a = AcademicUnit.objects.create(
            code="FAC_GA", arabic_name="كلية أ", unit_type_1="academic", unit_type_2="faculty", parent_unit_id=univ
        )
        fac_b = AcademicUnit.objects.create(
            code="FAC_GB", arabic_name="كلية ب", unit_type_1="academic", unit_type_2="faculty", parent_unit_id=univ
        )
        dept_a = AcademicUnit.objects.create(
            code="DEP_GA", arabic_name="قسم أ", unit_type_1="academic", unit_type_2="department", parent_unit_id=fac_a
        )
        dept_b = AcademicUnit.objects.create(
            code="DEP_GB", arabic_name="قسم ب", unit_type_1="academic", unit_type_2="department", parent_unit_id=fac_b
        )
        prog_a = AcademicProgram.objects.create(
            academic_unit_id=dept_a, program_code="GOVA", program_name="برنامج أ", duration_years=4
        )
        prog_b = AcademicProgram.objects.create(
            academic_unit_id=dept_b, program_code="GOVB", program_name="برنامج ب", duration_years=4
        )

        mgr = User.objects.create_superuser("gov_mgr", "mgr@gov.edu", "Pass@12345")
        spec_u = User.objects.create_user("gov_spec", "s@gov.edu", "Pass@12345")
        spec_st = AcademicStaff.objects.create(
            user=spec_u, full_name="موصّف", role=AcademicStaff.Role.PROGRAM_SPECIFIER, academic_unit=dept_a
        )
        spec_st.assigned_programs.add(prog_a, prog_b)

        qa_local_u = User.objects.create_user("gov_qa_a", "qa_a@gov.edu", "Pass@12345")
        qa_local = AcademicStaff.objects.create(
            user=qa_local_u, full_name="ضابط كلية أ", role=AcademicStaff.Role.QA_OFFICER, academic_unit=fac_a
        )
        qa_central_u = User.objects.create_user("gov_qa_u", "qa_u@gov.edu", "Pass@12345")
        qa_central = AcademicStaff.objects.create(
            user=qa_central_u, full_name="ضابط مركزي", role=AcademicStaff.Role.QA_OFFICER, academic_unit=univ
        )

        spec_a, cl_a, _ = _seed_valid_spec_for_prog(prog_a, spec_u, code_prefix="GA")
        spec_b, _, _ = _seed_valid_spec_for_prog(prog_b, spec_u, code_prefix="GB")

        # 1. توجيه إشعارات ضابط الجودة للكلية أولاً مع Fallback للمركزي
        recs_a = get_unit_role_recipients(spec_a, [AcademicStaff.Role.QA_OFFICER])
        self.assertEqual(set(recs_a), {qa_local})
        recs_b = get_unit_role_recipients(spec_b, [AcademicStaff.Role.QA_OFFICER])
        self.assertEqual(set(recs_b), {qa_central})

        # 2. persistence للـ resolution_note + AuditLog عند حذف سجل عليه ملاحظة
        spec_a.status = ApprovalStatus.RETURNED_BY_HOD
        spec_a.save(update_fields=["status"])
        ct_dom = ContentType.objects.get_for_model(SpecDomain)
        dom = spec_a.spec_domains.first()
        rev_u = User.objects.create_user("gov_rev", "r@gov.edu", "Pass@12345")
        note = ReviewerNote.objects.create(
            program_specification=spec_a,
            reviewer=rev_u,
            content_type=ct_dom,
            object_id=dom.pk,
            clarity=ReviewerNote.ClarityChoice.UNCLEAR,
            note_text="عدّل اسم المجال",
        )
        c_spec = Client()
        c_spec.force_login(spec_u)
        r_res = c_spec.post(
            reverse("program_specs:api_resolve_reviewer_note", args=[spec_a.pk]),
            data=json.dumps(
                {
                    "note_id": note.pk,
                    "resolved": True,
                    "resolution_note": "تم توضيح مسمى المجال وتدقيقه.",
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(r_res.status_code, 200)
        note.refresh_from_db()
        self.assertTrue(note.is_resolved)
        self.assertEqual(note.resolution_note, "تم توضيح مسمى المجال وتدقيقه.")

        cleanup_reviewer_notes_for_instance(dom, spec=spec_a, actor_user=spec_u, item_label="المجال التجريبي")
        self.assertFalse(ReviewerNote.objects.filter(pk=note.pk).exists())
        self.assertTrue(
            WorkflowAuditLog.objects.filter(
                document_id=spec_a.pk,
                notes__icontains="المجال التجريبي",
            ).filter(notes__icontains="عدّل اسم المجال").exists()
        )

        # 3. تجميد الإصدار المعتمد والمؤرشف في Django Admin + رفض action_approve_versions من المسودة
        rf = RequestFactory()
        req = rf.get("/")
        req.user = mgr
        admin_inst = ProgramSpecificationAdmin(ProgramSpecification, AdminSite())

        # مسودة قابلة للتعديل
        spec_a.status = ApprovalStatus.DRAFT
        spec_a.save(update_fields=["status"])
        self.assertTrue(admin_inst.has_change_permission(req, spec_a))

        # إحالة واعتماد
        approve_and_promote_program_specification(spec_a, actor_user=qa_local_u)
        spec_a.refresh_from_db()
        self.assertEqual(spec_a.status, ApprovalStatus.APPROVED)
        self.assertFalse(admin_inst.has_change_permission(req, spec_a))
        self.assertFalse(admin_inst.has_delete_permission(req, spec_a))

        spec_a.status = ApprovalStatus.ARCHIVED
        spec_a.save(update_fields=["status"])
        self.assertFalse(admin_inst.has_change_permission(req, spec_a))
        self.assertFalse(admin_inst.has_delete_permission(req, spec_a))

        # محاولة اعتماد مسودة من غير مخول أو قبل الإحالة تُرفض
        c_mgr = Client()
        c_mgr.force_login(mgr)
        from django.contrib.messages.storage.fallback import FallbackStorage

        post_req = rf.post("/")
        post_req.user = spec_u
        post_req.session = {}
        setattr(post_req, "_messages", FallbackStorage(post_req))
        admin_inst.action_approve_versions(post_req, ProgramSpecification.objects.filter(pk=spec_b.pk))
        spec_b.refresh_from_db()
        self.assertEqual(spec_b.status, ApprovalStatus.DRAFT)


class UniversityScalePerformanceTests(TestCase):
    """اختبارات الأداء على مستوى الجامعة (O(1) استعلامات ثابتة في اللوحات والترقيم والفلاتر)."""

    def test_university_scale_performance(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        univ = AcademicUnit.objects.create(
            code="UNIV_PERF", arabic_name="جامعة الأداء", unit_type_1="academic", unit_type_2="university"
        )
        fac1 = AcademicUnit.objects.create(
            code="FAC_P1", arabic_name="كلية الطب", unit_type_1="academic", unit_type_2="faculty", parent_unit_id=univ
        )
        fac2 = AcademicUnit.objects.create(
            code="FAC_P2", arabic_name="كلية الحاسب", unit_type_1="academic", unit_type_2="faculty", parent_unit_id=univ
        )
        dept1 = AcademicUnit.objects.create(
            code="DEP_P1", arabic_name="قسم الطب", unit_type_1="academic", unit_type_2="department", parent_unit_id=fac1
        )
        dept2 = AcademicUnit.objects.create(
            code="DEP_P2", arabic_name="قسم النظم", unit_type_1="academic", unit_type_2="department", parent_unit_id=fac2
        )

        mgr = User.objects.create_superuser("perf_mgr", "p@perf.edu", "Pass@12345")
        for i in range(1, 3):
            p = AcademicProgram.objects.create(
                academic_unit_id=dept1 if i % 2 else dept2,
                program_code=f"PRF{i}",
                program_name=f"برنامج قياس {i}",
                duration_years=4,
            )
            _seed_valid_spec_for_prog(
                p, mgr, code_prefix=f"P{i}", status=ApprovalStatus.SUBMITTED_TO_HOD
            )

        client = Client()
        client.force_login(mgr)
        urls = [
            reverse("program_specs:dashboard"),
            reverse("academic_structure:programs_hub"),
            reverse("program_specs:reviewer_dashboard"),
            reverse("program_specs:qa_dashboard"),
        ]

        q_counts_small = {}
        for u in urls:
            with CaptureQueriesContext(connection) as ctx:
                r = client.get(u)
                self.assertEqual(r.status_code, 200)
            q_counts_small[u] = len(ctx)

        # إضافة 6 برامج إضافية عبر الكليتين والتأكد أن عدد الاستعلامات لا يتضاعف خطياً
        for i in range(3, 9):
            p = AcademicProgram.objects.create(
                academic_unit_id=dept1 if i % 2 else dept2,
                program_code=f"PRF{i}",
                program_name=f"برنامج قياس {i}",
                duration_years=4,
            )
            _seed_valid_spec_for_prog(
                p, mgr, code_prefix=f"P{i}", status=ApprovalStatus.SUBMITTED_TO_QA_OFFICER
            )

        for u in urls:
            with CaptureQueriesContext(connection) as ctx:
                r = client.get(u)
                self.assertEqual(r.status_code, 200)
            # عدد الاستعلامات يجب أن يبقى ثابتاً O(1) لا يزيد بأكثر من استعلامين عند 4x زيادة في البرامج
            self.assertLessEqual(
                len(ctx) - q_counts_small[u],
                2,
                f"Query growth on {u}: small={q_counts_small[u]} large={len(ctx)}",
            )

        # فحص الفلاتر المترابطة والترقيم
        r_fac1 = client.get(f"{reverse('program_specs:dashboard')}?faculty={fac1.pk}")
        self.assertEqual(r_fac1.status_code, 200)
        self.assertContains(r_fac1, "PRF1")
        self.assertNotContains(r_fac1, "PRF2")

        r_hub_f2 = client.get(f"{reverse('academic_structure:programs_hub')}?faculty={fac2.pk}")
        self.assertEqual(r_hub_f2.status_code, 200)
        self.assertContains(r_hub_f2, "PRF2")
        self.assertNotContains(r_hub_f2, "PRF1")

        r_rev_q = client.get(f"{reverse('program_specs:reviewer_dashboard')}?q=PRF1")
        self.assertEqual(r_rev_q.status_code, 200)
        self.assertContains(r_rev_q, "PRF1")
        self.assertNotContains(r_rev_q, "PRF2")

