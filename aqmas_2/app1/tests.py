from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import TestCase

from app1.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    Course,
    CourseOffering,
    Domain,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    StudyPlan,
)
from app1.services.study_plan_helpers import (
    calculate_study_plan_credit_hours,
    is_course_elective,
)


class AcademicUnitTest(TestCase):
    """اختبارات شجرة الوحدات الأكاديمية والقيود الهيكلية وحماية الحذف."""

    def setUp(self):
        self.univ = AcademicUnit.objects.create(
            code="UNIV_TEST",
            arabic_name="جامعة الاختبار الأكاديمي",
            english_name="Test Academic University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.faculty = AcademicUnit.objects.create(
            code="FAC_ENG",
            arabic_name="كلية الهندسة والحوسبة",
            english_name="Faculty of Engineering & Computing",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_CS",
            arabic_name="قسم علوم الحاسوب",
            english_name="Department of Computer Science",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.faculty,
        )

    def test_academic_unit_hierarchy_and_properties(self):
        """فحص تسلسل الشجرة الأكاديمية: جامعة -> كلية -> قسم."""
        self.assertIsNone(self.univ.parent_unit_id)
        self.assertEqual(self.faculty.parent_unit_id, self.univ)
        self.assertEqual(self.dept.parent_unit_id, self.faculty)

        # التحقق من علاقة الأبناء (related_name="children")
        self.assertIn(self.faculty, self.univ.children.all())
        self.assertIn(self.dept, self.faculty.children.all())

        # تمثيل النص __str__
        self.assertEqual(str(self.univ), "UNIV_TEST - Test Academic University")

    def test_academic_unit_unique_code_constraint(self):
        """التحقق من فرادة كود الوحدة الأكاديمية وعدم تكراره."""
        with self.assertRaises(IntegrityError):
            AcademicUnit.objects.create(
                code="UNIV_TEST",  # نفس الرمز
                arabic_name="جامعة مكررة",
                english_name="Duplicate University",
            )

    def test_academic_unit_protect_on_delete(self):
        """التحقق من تفعيل الحماية models.PROTECT لمنع حذف وحدة أم لها أبناء."""
        with self.assertRaises(ProtectedError):
            self.univ.delete()

    def test_academic_unit_objective_creation_and_constraint(self):
        """التحقق من إنشاء أهداف الوحدة الأكاديمية وقيد فرادة الرمز ضمن الوحدة."""
        obj1 = AcademicUnitObjective.objects.create(
            academic_unit_id=self.dept,
            objective_code="OBJ_01",
            objective_text="تأهيل كوادر برمجية متخصصة",
        )
        self.assertEqual(str(obj1), f"{obj1.objective_code} - {obj1.objective_text}")

        with self.assertRaises(IntegrityError):
            AcademicUnitObjective.objects.create(
                academic_unit_id=self.dept,
                objective_code="OBJ_01",  # مكرر في نفس القسم
                objective_text="هدف مكرر",
            )


class AcademicProgramTest(TestCase):
    """اختبارات البرنامج الأكاديمي، ساعات التخرج التلقائية، ودرجة النجاح."""

    def setUp(self):
        self.dept = AcademicUnit.objects.create(
            code="DEPT_SE",
            arabic_name="قسم هندسة البرمجيات",
            english_name="Software Engineering Department",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BSE",
            program_name="بكالوريوس هندسة البرمجيات",
            degree_awarded="بكالوريوس العلوم في هندسة البرمجيات",
            duration_years=4,
            passing_grade=Decimal("60.00"),
            mission="إعداد مهندسي برمجيات أكفاء ومبدعين.",
        )

    def test_program_basic_attributes_and_string(self):
        """فحص السمات الأساسية للبرنامج الأكاديمي."""
        self.assertEqual(self.program.program_code, "BSE")
        self.assertEqual(self.program.duration_years, 4)
        self.assertEqual(str(self.program), "BSE - بكالوريوس هندسة البرمجيات")

    def test_program_unique_code_per_unit_constraint(self):
        """التحقق من قيد فرادة رمز البرنامج داخل نفس القسم الأكاديمي."""
        with self.assertRaises(IntegrityError):
            AcademicProgram.objects.create(
                academic_unit_id=self.dept,
                program_code="BSE",  # مكرر في نفس القسم
                program_name="برنامج آخر مكرر",
                degree_awarded="بكالوريوس",
            )

    def test_effective_passing_grade_explicit(self):
        """التحقق من إرجاع درجة النجاح الصريحة المحددة في حقل البرنامج."""
        self.assertEqual(self.program.get_effective_passing_grade(), 60.0)

    def test_effective_passing_grade_fallback_to_grading_scale(self):
        """التحقق من استخدام أول درجة نجاح من سلم التقديرات عند غياب passing_grade."""
        self.program.passing_grade = None
        self.program.save()

        # بدون سلم تقديرات يعيد None
        self.assertIsNone(self.program.get_effective_passing_grade())

        # إضافة سلم تقديرات
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="D",
            grade_ar="مقبول",
            grade_en="Pass",
            min_score=Decimal("50.00"),
            max_score=Decimal("64.99"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="F",
            grade_ar="راسب",
            grade_en="Fail",
            min_score=Decimal("0.00"),
            max_score=Decimal("49.99"),
            is_passing=False,
        )
        self.assertEqual(self.program.get_effective_passing_grade(), 50.0)

    def test_evaluate_percentage_with_grading_scale(self):
        """التحقق من تقييم النسبة المئوية استناداً إلى سلم التقديرات."""
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="A+",
            grade_ar="ممتاز مرتفع",
            grade_en="Excellent Plus",
            min_score=Decimal("90.00"),
            max_score=Decimal("100.00"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="B",
            grade_ar="جيد جداً",
            grade_en="Very Good",
            min_score=Decimal("75.00"),
            max_score=Decimal("89.99"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="C",
            grade_ar="جيد",
            grade_en="Good",
            min_score=Decimal("60.00"),
            max_score=Decimal("74.99"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="F",
            grade_ar="راسب",
            grade_en="Fail",
            min_score=Decimal("0.00"),
            max_score=Decimal("59.99"),
            is_passing=False,
        )

        res_95 = self.program.evaluate_percentage(95.0)
        self.assertEqual(res_95["symbol"], "A+")
        self.assertTrue(res_95["is_passing"])

        res_80 = self.program.evaluate_percentage(80.0)
        self.assertEqual(res_80["symbol"], "B")
        self.assertTrue(res_80["is_passing"])

        res_60 = self.program.evaluate_percentage(60.0)
        self.assertEqual(res_60["symbol"], "C")
        self.assertTrue(res_60["is_passing"])

        res_45 = self.program.evaluate_percentage(45.0)
        self.assertEqual(res_45["symbol"], "F")
        self.assertFalse(res_45["is_passing"])


class CourseModelTest(TestCase):
    """اختبارات نموذج المقرر وتوليد الكود الآلي والمجموعات الاختيارية."""

    def setUp(self):
        self.dept = AcademicUnit.objects.create(
            code="DEPT_IT",
            arabic_name="قسم تكنولوجيا المعلومات",
            english_name="IT Department",
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BIT",
            program_name="تكنولوجيا المعلومات",
            degree_awarded="بكالوريوس",
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="الحوسبة والبرمجة",
            theme_code="1",
            order=1,
        )

    def test_course_code_generation_compulsory_english(self):
        """توليد كود مقرر إجباري باسم إنجليزي: CS1111."""
        course = Course.objects.create(
            course_code="TEMP_01",
            arabic_name="برمجة 1",
            english_name="Computer Science 1",
            credit_hours=Decimal("3.00"),
            level_number=1,
            semester_number=1,
            domain=self.domain,
            order_in_domain=1,
            course_type_1=Course.CourseType1.MANDATORY,
            is_elective=False,
        )
        generated_code = course.generate_course_code()
        # بادئة CS + مستوى 1 + فصل 1 + مجال 1 + تسلسل 1 -> CS1111
        self.assertEqual(generated_code, "CO1111")

    def test_course_code_generation_compulsory_arabic_fallback(self):
        """توليد كود مقرر إجباري مع غياب الاسم الإنجليزي بالاعتماد على الاسم العربي."""
        course = Course.objects.create(
            course_code="TEMP_AR",
            arabic_name="لغة إنجليزية عامة",
            english_name="",
            credit_hours=Decimal("2.00"),
            level_number=1,
            semester_number=1,
            domain=self.domain,
            order_in_domain=2,
            course_type_1=Course.CourseType1.MANDATORY,
            is_elective=False,
        )
        generated_code = course.generate_course_code()
        # إنجليزي في الاسم العربي -> EN + 1112
        self.assertEqual(generated_code, "EN1112")

    def test_course_code_generation_elective(self):
        """توليد كود مقرر اختياري مع وسم المجال بحرف E: IT41E1."""
        course = Course.objects.create(
            course_code="TEMP_ELEC",
            arabic_name="ذكاء اصطناعي تطبيقي",
            english_name="Information Technology AI",
            credit_hours=Decimal("3.00"),
            level_number=4,
            semester_number=1,
            domain=self.domain,
            order_in_domain=1,
            course_type_1=Course.CourseType1.OPTIONAL,
            is_elective=True,
            elective_group=1,
        )
        generated_code = course.generate_course_code()
        # بادئة IN + مستوى 4 + فصل 1 + E (اختياري) + تسلسل 1 -> IN41E1
        self.assertEqual(generated_code, "IN41E1")

    def test_elective_course_clean_validation(self):
        """التحقق من إطلاق ValidationError إذا حُدد المقرر كاختياري دون تحديد المجموعة."""
        course = Course(
            course_code="ELEC_ERR",
            arabic_name="مقرر اختياري بدون مجموعة",
            credit_hours=Decimal("3.00"),
            is_elective=True,
            elective_group=None,
        )
        with self.assertRaises(ValidationError) as ctx:
            course.clean()
        self.assertIn("elective_group", ctx.exception.message_dict)

    def test_auto_elective_assignment_on_save(self):
        """التحقق من إسناد is_elective و elective_group آلياً من course_type_1."""
        course = Course.objects.create(
            course_code="AUTO_E1",
            arabic_name="مقرر اختياري 1",
            credit_hours=Decimal("3.00"),
            course_type_1=Course.CourseType1.ELEC1,
        )
        self.assertTrue(course.is_elective)
        self.assertEqual(course.elective_group, 1)


class StudyPlanAndOfferingTest(TestCase):
    """اختبارات الخطة الدراسية، تسكين المقررات، وإلغاء تكرار احتساب المجموعات الاختيارية."""

    def setUp(self):
        self.dept = AcademicUnit.objects.create(
            code="DEPT_IS",
            arabic_name="قسم نظم المعلومات",
            english_name="Information Systems Department",
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BIS",
            program_name="بكالوريوس نظم المعلومات",
            degree_awarded="بكالوريوس",
        )
        self.plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="الخطة النموذجية 2026",
            start_year=2026,
            is_active=True,
        )
        self.level1 = AcademicLevel.objects.create(
            level_code="L1S1",
            level_number="1",
            academic_year_name="السنة الأولى",
            semester_number="1",
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="الأنظمة وقواعد البيانات",
            theme_code="2",
        )

    def test_unique_active_study_plan_per_program(self):
        """التحقق من عدم إمكانية إنشاء أكثر من خطة نشطة واحدة لنفس البرنامج."""
        with self.assertRaises(IntegrityError):
            StudyPlan.objects.create(
                academic_program_id=self.program,
                study_name="خطة نشطة ثانية مكررة",
                start_year=2026,
                is_active=True,  # قيد one_active_study_plan_per_program
            )

    def test_unique_course_in_study_plan_constraint(self):
        """التحقق من عدم إمكانية تسكين نفس المقرر مرتين في نفس الخطة الدراسية."""
        course = Course.objects.create(
            course_code="IS101",
            arabic_name="أساسيات نظم المعلومات",
            credit_hours=Decimal("3.00"),
            domain=self.domain,
        )
        CourseOffering.objects.create(
            study_plan=self.plan,
            course=course,
            academic_level=self.level1,
            domain=self.domain,
        )
        with self.assertRaises(IntegrityError):
            CourseOffering.objects.create(
                study_plan=self.plan,
                course=course,  # مكرر في نفس الخطة
                academic_level=self.level1,
                domain=self.domain,
            )

    def test_elective_group_deduplication_in_credit_calculation(self):
        """
        التحقق الصارم من منطق حساب ساعات الخطة:
        - 2 مقررات إجبارية: 3 ساعات + 3 ساعات = 6 ساعات.
        - المجموعة الاختيارية 1: مقرر A (3 ساعات) + مقرر B (3 ساعات) -> يُحتسب 3 فقط.
        - المجموعة الاختيارية 2: مقرر C (3 ساعات) + مقرر D (3 ساعات) -> يُحتسب 3 فقط.
        الإجمالي الصحيح: 6 + 3 + 3 = 12 ساعة معتمدة (وليس 18 ساعة).
        """
        # المقررات الإجبارية
        c_comp1 = Course.objects.create(
            course_code="COMP1",
            arabic_name="إجباري 1",
            credit_hours=Decimal("3.00"),
            is_elective=False,
            course_type_1=Course.CourseType1.MANDATORY,
            domain=self.domain,
        )
        c_comp2 = Course.objects.create(
            course_code="COMP2",
            arabic_name="إجباري 2",
            credit_hours=Decimal("3.00"),
            is_elective=False,
            course_type_1=Course.CourseType1.MANDATORY,
            domain=self.domain,
        )

        # مقررات المجموعة الاختيارية 1
        c_elec1_a = Course.objects.create(
            course_code="ELEC1_A",
            arabic_name="اختياري 1 - خيار أ",
            credit_hours=Decimal("3.00"),
            is_elective=True,
            elective_group=1,
            course_type_1=Course.CourseType1.ELEC1,
            domain=self.domain,
        )
        c_elec1_b = Course.objects.create(
            course_code="ELEC1_B",
            arabic_name="اختياري 1 - خيار ب",
            credit_hours=Decimal("3.00"),
            is_elective=True,
            elective_group=1,
            course_type_1=Course.CourseType1.ELEC1,
            domain=self.domain,
        )

        # مقررات المجموعة الاختيارية 2
        c_elec2_a = Course.objects.create(
            course_code="ELEC2_A",
            arabic_name="اختياري 2 - خيار أ",
            credit_hours=Decimal("3.00"),
            is_elective=True,
            elective_group=2,
            course_type_1=Course.CourseType1.ELEC2,
            domain=self.domain,
        )
        c_elec2_b = Course.objects.create(
            course_code="ELEC2_B",
            arabic_name="اختياري 2 - خيار ب",
            credit_hours=Decimal("3.00"),
            is_elective=True,
            elective_group=2,
            course_type_1=Course.CourseType1.ELEC2,
            domain=self.domain,
        )

        # تسكين جميع المقررات في الخطة
        for crs in [c_comp1, c_comp2, c_elec1_a, c_elec1_b, c_elec2_a, c_elec2_b]:
            CourseOffering.objects.create(
                study_plan=self.plan,
                course=crs,
                academic_level=self.level1,
                domain=self.domain,
            )

        # فحص نتيجة الدالة المساعدة مباشرة
        calculated_hours = calculate_study_plan_credit_hours(self.plan)
        self.assertEqual(calculated_hours, Decimal("12.00"))

        # فحص تحديث الحقول في الخطة والبرنامج بعد الحفظ التلقائي
        self.plan.refresh_from_db()
        self.program.refresh_from_db()
        self.assertEqual(self.plan.total_credit_hours, Decimal("12.00"))
        self.assertEqual(self.program.total_credit_hours, Decimal("12.00"))

        # حذف مقرر إجباري والتحقق من إعادة الحساب التلقائي
        CourseOffering.objects.get(study_plan=self.plan, course=c_comp1).delete()
        self.plan.refresh_from_db()
        self.program.refresh_from_db()
        self.assertEqual(self.plan.total_credit_hours, Decimal("9.00"))
        self.assertEqual(self.program.total_credit_hours, Decimal("9.00"))


class ProgramGradingScaleTest(TestCase):
    """اختبارات بنود سلم التقديرات ونقاط المعدل."""

    def setUp(self):
        self.dept = AcademicUnit.objects.create(
            code="DEPT_MATH",
            arabic_name="قسم الرياضيات والإحصاء",
            english_name="Mathematics Department",
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="MATH",
            program_name="رياضيات حاسوبية",
            degree_awarded="بكالوريوس",
        )

    def test_grading_scale_creation_and_string(self):
        """فحص إنشاء بند التقدير والتنسيق النصي."""
        scale = ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="A",
            grade_ar="ممتاز",
            grade_en="Excellent",
            min_score=Decimal("85.00"),
            max_score=Decimal("94.99"),
            gpa_points=Decimal("3.75"),
            is_passing=True,
        )
        self.assertEqual(scale.range_display, "85 – 94.99")
        self.assertIn("MATH | A (85 – 94.99%)", str(scale))

    def test_grading_scale_unique_symbol_per_program(self):
        """التحقق من فرادة رمز التقدير للبرنامج الواحد."""
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            symbol="B",
            grade_ar="جيد جداً",
            min_score=Decimal("75.00"),
            max_score=Decimal("84.99"),
        )
        with self.assertRaises(IntegrityError):
            ProgramGradingScale.objects.create(
                academic_program_id=self.program,
                symbol="B",  # رمز مكرر
                grade_ar="جيد جداً مرتفع",
                min_score=Decimal("80.00"),
                max_score=Decimal("84.99"),
            )

    def test_grading_scale_clean_validation(self):
        """التحقق من إطلاق ValidationError إذا كان الحد الأدنى أكبر من الحد الأعلى."""
        scale = ProgramGradingScale(
            academic_program_id=self.program,
            symbol="INV",
            grade_ar="غير صالح",
            min_score=Decimal("90.00"),
            max_score=Decimal("80.00"),  # min > max
        )
        with self.assertRaises(ValidationError):
            scale.clean()
