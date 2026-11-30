from decimal import Decimal
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.test import TestCase

from academic_structure.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    Course,
    CourseOffering,
    Domain,
    ProgramGradingScale,
    StudyPlan,
)
from academic_structure.services.study_plan_helpers import (
    build_study_plan_context,
    calculate_study_plan_credit_hours,
    classify_course_requirement,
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
        self.assertIn(self.faculty, self.univ.children.all())
        self.assertIn(self.dept, self.faculty.children.all())
        self.assertEqual(str(self.univ), "UNIV_TEST - Test Academic University")

    def test_academic_unit_unique_code_constraint(self):
        """التحقق من فرادة كود الوحدة الأكاديمية وعدم تكراره."""
        with self.assertRaises(IntegrityError):
            AcademicUnit.objects.create(
                code="UNIV_TEST",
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
                objective_code="OBJ_01",
                objective_text="هدف مكرر",
            )


class AcademicProgramTest(TestCase):
    """اختبارات البرنامج الأكاديمي، ساعات التخرج التلقائية، ودرجة النجاح وسلم التقديرات اللفظي."""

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
                program_code="BSE",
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

        self.assertIsNone(self.program.get_effective_passing_grade())

        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="مقبول",
            grade_en="Pass",
            min_score=Decimal("50.00"),
            max_score=Decimal("64.99"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="راسب",
            grade_en="Fail",
            min_score=Decimal("0.00"),
            max_score=Decimal("49.99"),
            is_passing=False,
        )
        self.assertEqual(self.program.get_effective_passing_grade(), 50.0)

    def test_evaluate_percentage_with_verbal_grading_scale(self):
        """التحقق من تقييم النسبة المئوية استناداً إلى التقدير اللفظي grade_ar بدون symbol."""
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="ممتاز مرتفع",
            grade_en="Excellent Plus",
            min_score=Decimal("90.00"),
            max_score=Decimal("100.00"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="جيد جداً",
            grade_en="Very Good",
            min_score=Decimal("75.00"),
            max_score=Decimal("89.99"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="جيد",
            grade_en="Good",
            min_score=Decimal("60.00"),
            max_score=Decimal("74.99"),
            is_passing=True,
        )
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="راسب",
            grade_en="Fail",
            min_score=Decimal("0.00"),
            max_score=Decimal("59.99"),
            is_passing=False,
        )

        res_95 = self.program.evaluate_percentage(95.0)
        self.assertNotIn("symbol", res_95)
        self.assertEqual(res_95["grade_ar"], "ممتاز مرتفع")
        self.assertEqual(res_95["grade_en"], "Excellent Plus")
        self.assertTrue(res_95["is_passing"])

        res_80 = self.program.evaluate_percentage(80.0)
        self.assertEqual(res_80["grade_ar"], "جيد جداً")
        self.assertTrue(res_80["is_passing"])

        res_60 = self.program.evaluate_percentage(60.0)
        self.assertEqual(res_60["grade_ar"], "جيد")
        self.assertTrue(res_60["is_passing"])

        res_45 = self.program.evaluate_percentage(45.0)
        self.assertEqual(res_45["grade_ar"], "راسب")
        self.assertFalse(res_45["is_passing"])


class CourseModelTest(TestCase):
    """اختبارات نموذج المقرر والقوائم الـ 4 ومعادلة الساعات التلقائية وتوليد الرمز."""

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

    def test_obsolete_fields_removed_from_course_and_grading_scale(self):
        """التأكد الصارم من حذف الحقول الملغاة من Course و ProgramGradingScale."""
        course_fields = {f.name for f in Course._meta.get_fields()}
        for removed in (
            "passing_score",
            "lab_hours",
            "term_type_3",
            "course_type_1",
            "category_type_2",
            "is_elective",
            "elective_group",
            "prepared_by",
            "approved_by",
        ):
            self.assertNotIn(removed, course_fields)

        scale_fields = {f.name for f in ProgramGradingScale._meta.get_fields()}
        self.assertNotIn("symbol", scale_fields)
        self.assertNotIn("gpa_points", scale_fields)

    def test_four_dropdowns_defaults_and_choices(self):
        """التحقق من القوائم الـ 4 الجديدة للمقرر وقيمها الافتراضية المعتمدة."""
        course = Course.objects.create(
            course_code="IT1100",
            arabic_name="مقرر افتراضي",
            english_name="Default Course",
            lecture_hours=3,
        )
        self.assertEqual(course.course_type, Course.CourseType.MANDATORY)
        self.assertEqual(course.get_course_type_display(), "إجباري")
        self.assertEqual(course.course_source, Course.CourseSource.PROGRAM)
        self.assertEqual(course.get_course_source_display(), "برنامج")
        self.assertEqual(course.course_nature, Course.CourseNature.COURSE)
        self.assertEqual(course.get_course_nature_display(), "مقرر")
        self.assertEqual(course.elective_mode, Course.ElectiveMode.NOT_ELECTIVE)
        self.assertEqual(course.get_elective_mode_display(), "ليس اختياري")
        self.assertIsNone(course.parent_elective_course)

    def test_independence_of_course_type_and_elective_mode(self):
        """التحقق من الاستقلالية التامة بين course_type و elective_mode دون تغيير تلقائي."""
        c1 = Course.objects.create(
            course_code="IND_1",
            arabic_name="إجباري بوضع خانة خطة",
            course_type=Course.CourseType.MANDATORY,
            elective_mode=Course.ElectiveMode.PLAN_SLOT,
            lecture_hours=3,
        )
        c1.full_clean()
        c1.save()
        c1.refresh_from_db()
        self.assertEqual(c1.course_type, Course.CourseType.MANDATORY)
        self.assertEqual(c1.elective_mode, Course.ElectiveMode.PLAN_SLOT)

        c2 = Course.objects.create(
            course_code="IND_2",
            arabic_name="اختياري بوضع ليس اختياري",
            course_type=Course.CourseType.ELECTIVE,
            elective_mode=Course.ElectiveMode.NOT_ELECTIVE,
            lecture_hours=2,
        )
        c2.full_clean()
        c2.save()
        c2.refresh_from_db()
        self.assertEqual(c2.course_type, Course.CourseType.ELECTIVE)
        self.assertEqual(c2.elective_mode, Course.ElectiveMode.NOT_ELECTIVE)

    def test_parent_elective_course_validation_for_elective_option(self):
        """التحقق من اشتراط parent_elective_course من نوع plan_slot فقط عند اختيار elective_option."""
        slot_course = Course.objects.create(
            course_code="IT41E1_T",
            arabic_name="مقرر اختياري (1)",
            english_name="Elective Course (1)",
            course_type=Course.CourseType.ELECTIVE,
            elective_mode=Course.ElectiveMode.PLAN_SLOT,
            lecture_hours=2,
            practical_hours=2,
        )
        regular_course = Course.objects.create(
            course_code="IT1110_T",
            arabic_name="مقرر عادي",
            english_name="Regular Course",
            course_type=Course.CourseType.MANDATORY,
            elective_mode=Course.ElectiveMode.NOT_ELECTIVE,
            lecture_hours=3,
        )

        # 1. خيار اختياري بدون مقرر أب -> خطأ تحقق
        opt_missing_parent = Course(
            course_code="OPT_ERR1",
            arabic_name="خيار بدون أب",
            course_type=Course.CourseType.ELECTIVE,
            elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=None,
            lecture_hours=3,
        )
        with self.assertRaises(ValidationError) as ctx1:
            opt_missing_parent.clean()
        self.assertIn("parent_elective_course", ctx1.exception.message_dict)

        # 2. خيار اختياري مربوط بمقرر ليس plan_slot -> خطأ تحقق
        opt_wrong_parent = Course(
            course_code="OPT_ERR2",
            arabic_name="خيار بأب غير صالح",
            course_type=Course.CourseType.ELECTIVE,
            elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=regular_course,
            lecture_hours=3,
        )
        with self.assertRaises(ValidationError) as ctx2:
            opt_wrong_parent.clean()
        self.assertIn("parent_elective_course", ctx2.exception.message_dict)

        # 3. خيار اختياري مربوط بمقرر plan_slot -> ينجح ويُحفظ
        opt_valid = Course(
            course_code="OPT_OK",
            arabic_name="أمن سحابي",
            english_name="Cloud Security",
            course_type=Course.CourseType.ELECTIVE,
            elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot_course,
            lecture_hours=2,
            practical_hours=2,
        )
        opt_valid.full_clean()
        opt_valid.save()
        self.assertEqual(opt_valid.parent_elective_course, slot_course)
        self.assertTrue(opt_valid.is_elective_option)
        self.assertTrue(slot_course.is_plan_elective_slot)

        # 4. عند تحويل الوضع من elective_option إلى not_elective يُفرّغ parent_elective_course تلقائياً
        opt_valid.elective_mode = Course.ElectiveMode.NOT_ELECTIVE
        opt_valid.save()
        opt_valid.refresh_from_db()
        self.assertIsNone(opt_valid.parent_elective_course)

    def test_automatic_credit_hours_formula_and_non_overridable(self):
        """
        التحقق من معادلة حساب credit_hours التلقائية:
        lecture + practical/2 + tutorial/2 + training/3
        للأعداد الصحيحة والكسور، وعدم إمكانية تجاوزها يدوياً.
        """
        # حالة عدد صحيح: 2 نظري + 2 عملي = 3.00
        c_int = Course.objects.create(
            course_code="CH_INT",
            arabic_name="ساعات صحيحة",
            lecture_hours=2,
            practical_hours=2,
            tutorial_hours=0,
            training_hours=0,
            credit_hours=Decimal("99.00"),  # محاولة تجاوز يدوي
        )
        self.assertEqual(c_int.credit_hours, Decimal("3.00"))
        self.assertEqual(c_int.credit_hours_display, "3")

        # محاولة تعديل يدوي بعد الإنشاء
        c_int.credit_hours = Decimal("15.00")
        c_int.save()
        c_int.refresh_from_db()
        self.assertEqual(c_int.credit_hours, Decimal("3.00"))

        # حالة تدريب ميداني: 9 تدريب / 3 = 3.00
        c_trn = Course.objects.create(
            course_code="CH_TRN",
            arabic_name="تدريب ميداني",
            course_nature=Course.CourseNature.TRAINING,
            lecture_hours=0,
            practical_hours=0,
            tutorial_hours=0,
            training_hours=9,
        )
        self.assertEqual(c_trn.credit_hours, Decimal("3.00"))
        self.assertEqual(c_trn.credit_hours_display, "3")

        # حالة كسر نصفي: 2 نظري + 1 تمارين = 2.50
        c_half = Course.objects.create(
            course_code="CH_HALF",
            arabic_name="ساعات نصفية",
            lecture_hours=2,
            practical_hours=0,
            tutorial_hours=1,
            training_hours=0,
        )
        self.assertEqual(c_half.credit_hours, Decimal("2.50"))
        self.assertEqual(c_half.credit_hours_display, "2.5")

        # حالة كسر ثلثي: 1 نظري + 1 تدريب = 1.33 ، و 1 نظري + 1 عملي + 1 تمارين + 2 تدريب = 2.67
        c_third = Course.objects.create(
            course_code="CH_THIRD",
            arabic_name="ساعات ثلثية",
            lecture_hours=1,
            training_hours=1,
        )
        self.assertEqual(c_third.credit_hours, Decimal("1.33"))
        self.assertEqual(c_third.credit_hours_display, "1.33")

        c_mixed = Course.objects.create(
            course_code="CH_MIX",
            arabic_name="ساعات مختلطة",
            lecture_hours=1,
            practical_hours=1,
            tutorial_hours=1,
            training_hours=2,
        )
        self.assertEqual(c_mixed.credit_hours, Decimal("2.67"))
        self.assertEqual(c_mixed.credit_hours_display, "2.67")

        # التأكد من أن credit_hours للقراءة فقط في لوحة التحكم CourseAdmin
        course_admin = admin.site._registry[Course]
        self.assertIn("credit_hours", course_admin.readonly_fields)

    def test_course_code_generation(self):
        """فحص توليد كود المقرر الإجباري وخانة الخطة الاختيارية (plan_slot)."""
        course = Course.objects.create(
            course_code="TEMP_01",
            arabic_name="برمجة 1",
            english_name="Computer Science 1",
            lecture_hours=3,
            level_number=1,
            semester_number=1,
            domain=self.domain,
            order_in_domain=1,
            course_type=Course.CourseType.MANDATORY,
        )
        self.assertEqual(course.generate_course_code(), "CO1111")

        course_ar = Course.objects.create(
            course_code="TEMP_AR",
            arabic_name="لغة إنجليزية عامة",
            english_name="",
            lecture_hours=2,
            level_number=1,
            semester_number=1,
            domain=self.domain,
            order_in_domain=2,
        )
        self.assertEqual(course_ar.generate_course_code(), "EN1112")

        slot_elec = Course.objects.create(
            course_code="TEMP_SLOT",
            arabic_name="مقرر اختياري (1)",
            english_name="Information Technology Elective",
            lecture_hours=2,
            practical_hours=2,
            level_number=4,
            semester_number=1,
            domain=self.domain,
            order_in_domain=1,
            course_type=Course.CourseType.ELECTIVE,
            elective_mode=Course.ElectiveMode.PLAN_SLOT,
        )
        self.assertEqual(slot_elec.generate_course_code(), "IN41E1")


class StudyPlanAndOfferingTest(TestCase):
    """اختبارات الخطة الدراسية، تسكين المقررات، وحساب الساعات مع plan_slot و elective_option دون ازدواجية."""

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
        self.level4 = AcademicLevel.objects.create(
            level_code="L4S1",
            level_number="4",
            academic_year_name="السنة الرابعة",
            semester_number="1",
        )
        self.domain = Domain.objects.create(
            academic_program_id=self.program,
            domain_name="الأنظمة وقواعد البيانات",
            theme_code="2",
        )

    def test_unique_active_study_plan_per_program(self):
        with self.assertRaises(IntegrityError):
            StudyPlan.objects.create(
                academic_program_id=self.program,
                study_name="خطة نشطة ثانية مكررة",
                start_year=2026,
                is_active=True,
            )

    def test_unique_course_in_study_plan_constraint(self):
        course = Course.objects.create(
            course_code="IS101",
            arabic_name="أساسيات نظم المعلومات",
            lecture_hours=3,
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
                course=course,
                academic_level=self.level1,
                domain=self.domain,
            )

    def test_plan_slot_and_elective_options_credit_calculation_without_duplication(self):
        """
        التحقق الصارم من حساب ساعات الخطة الدراسية وهيكل البرنامج:
        - مقرر جامعة إجباري (2 ساعة) + مقرر تخصص إجباري (3 ساعات) + تدريب ميداني 9 ساعات عملية -> (3 ساعات) = 8 ساعات.
        - مقرر اختياري (1) بوضع plan_slot (3 ساعات) يتبعه خياران بوضع elective_option (3 ساعات لكل منهما).
        - مقرر اختياري (2) بوضع plan_slot (3 ساعات) يتبعه خياران بوضع elective_option (3 ساعات لكل منهما).
        الإجمالي المعتمد يجب أن يساوي 8 + 3 + 3 = 14.00 ساعة بالضبط دون مضاعفة ساعات الخيارات الفرعية!
        """
        c_univ = Course.objects.create(
            course_code="UNIV101",
            arabic_name="ثقافة وطنية",
            course_type=Course.CourseType.MANDATORY,
            course_source=Course.CourseSource.UNIVERSITY,
            course_nature=Course.CourseNature.COURSE,
            lecture_hours=2,
            domain=self.domain,
        )
        c_prog = Course.objects.create(
            course_code="IS201",
            arabic_name="تحليل نظم",
            course_type=Course.CourseType.MANDATORY,
            course_source=Course.CourseSource.PROGRAM,
            course_nature=Course.CourseNature.COURSE,
            lecture_hours=2,
            practical_hours=2,
            domain=self.domain,
        )
        c_train = Course.objects.create(
            course_code="IS399",
            arabic_name="التدريب الميداني",
            course_type=Course.CourseType.MANDATORY,
            course_source=Course.CourseSource.PROGRAM,
            course_nature=Course.CourseNature.TRAINING,
            training_hours=9,
            domain=self.domain,
        )

        slot1 = Course.objects.create(
            course_code="IS41E1",
            arabic_name="مقرر اختياري (1)",
            english_name="Elective Course (1)",
            course_type=Course.CourseType.ELECTIVE,
            course_source=Course.CourseSource.PROGRAM,
            elective_mode=Course.ElectiveMode.PLAN_SLOT,
            lecture_hours=2,
            practical_hours=2,
            level_number=4,
            semester_number=1,
            domain=self.domain,
        )
        slot2 = Course.objects.create(
            course_code="IS42E2",
            arabic_name="مقرر اختياري (2)",
            english_name="Elective Course (2)",
            course_type=Course.CourseType.ELECTIVE,
            course_source=Course.CourseSource.PROGRAM,
            elective_mode=Course.ElectiveMode.PLAN_SLOT,
            lecture_hours=2,
            practical_hours=2,
            level_number=4,
            semester_number=2,
            domain=self.domain,
        )

        opt1_a = Course.objects.create(
            course_code="IS4151",
            arabic_name="تنقيب البيانات",
            english_name="Data Mining",
            course_type=Course.CourseType.ELECTIVE,
            course_source=Course.CourseSource.PROGRAM,
            elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot1,
            lecture_hours=2,
            practical_hours=2,
            domain=self.domain,
        )
        opt1_b = Course.objects.create(
            course_code="IS4152",
            arabic_name="ذكاء الأعمال",
            english_name="Business Intelligence",
            course_type=Course.CourseType.ELECTIVE,
            course_source=Course.CourseSource.PROGRAM,
            elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot1,
            lecture_hours=2,
            practical_hours=2,
            domain=self.domain,
        )
        opt2_a = Course.objects.create(
            course_code="IS4261",
            arabic_name="أمن المعلومات",
            english_name="Information Security",
            course_type=Course.CourseType.ELECTIVE,
            course_source=Course.CourseSource.PROGRAM,
            elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot2,
            lecture_hours=2,
            practical_hours=2,
            domain=self.domain,
        )

        self.assertEqual(classify_course_requirement(c_univ), "university")
        self.assertEqual(classify_course_requirement(c_train), "training")
        self.assertTrue(is_course_elective(slot1))
        self.assertTrue(is_course_elective(opt1_a))

        # تسكين مقررات الخطة المعتمدة + حتى لو سُكّن خيار فرعي بالخطأ يجب استبعاده من جمع الساعات وجدول الفصول!
        for crs, lvl in [
            (c_univ, self.level1),
            (c_prog, self.level1),
            (c_train, self.level1),
            (slot1, self.level4),
            (slot2, self.level4),
            (opt1_a, self.level4),
        ]:
            CourseOffering.objects.create(
                study_plan=self.plan,
                course=crs,
                academic_level=lvl,
                domain=self.domain,
            )

        calculated_hours = calculate_study_plan_credit_hours(self.plan)
        self.assertEqual(calculated_hours, Decimal("14.00"))

        self.plan.refresh_from_db()
        self.program.refresh_from_db()
        self.assertEqual(self.plan.total_credit_hours, Decimal("14.00"))
        self.assertEqual(self.program.total_credit_hours, Decimal("14.00"))

        ctx = build_study_plan_context(self.program, self.plan)
        self.assertEqual(ctx["all_totals_ch"], 14)
        self.assertIn(slot1, ctx["plan_courses"])
        self.assertIn(slot2, ctx["plan_courses"])
        self.assertNotIn(opt1_a, ctx["plan_courses"])
        self.assertIn(opt1_a, ctx["all_plan_and_option_courses"])
        self.assertIn(opt1_b, ctx["all_plan_and_option_courses"])
        self.assertIn(opt2_a, ctx["all_plan_and_option_courses"])
        self.assertEqual(len(ctx["elective_groups"]), 2)
        self.assertEqual(ctx["elective_groups"][0]["count"], 2)


class ProgramGradingScaleTest(TestCase):
    """اختبارات بنود سلم التقديرات اللفظي (بدون symbol و gpa_points)."""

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
        scale = ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="ممتاز",
            grade_en="Excellent",
            min_score=Decimal("85.00"),
            max_score=Decimal("94.99"),
            is_passing=True,
        )
        self.assertEqual(scale.range_display, "85 – 94.99")
        self.assertIn("MATH | ممتاز (85 – 94.99%)", str(scale))

    def test_grading_scale_unique_grade_ar_per_program(self):
        ProgramGradingScale.objects.create(
            academic_program_id=self.program,
            grade_ar="جيد جداً",
            min_score=Decimal("75.00"),
            max_score=Decimal("84.99"),
        )
        with self.assertRaises(IntegrityError):
            ProgramGradingScale.objects.create(
                academic_program_id=self.program,
                grade_ar="جيد جداً",
                min_score=Decimal("80.00"),
                max_score=Decimal("84.99"),
            )

    def test_grading_scale_clean_validation(self):
        scale = ProgramGradingScale(
            academic_program_id=self.program,
            grade_ar="غير صالح",
            min_score=Decimal("90.00"),
            max_score=Decimal("80.00"),
        )
        with self.assertRaises(ValidationError):
            scale.clean()


class App1PortalAndStudyPlanBuilderTests(TestCase):
    """اختبارات بوابة التأسيس وباني الخطة المرئي بالفصول والقوالب القياسية في app1."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.test import Client

        User = get_user_model()
        self.univ = AcademicUnit.objects.create(
            code="UNIV_A1",
            arabic_name="جامعة البوابة التأسيسية",
            english_name="Foundation University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.fac = AcademicUnit.objects.create(
            code="FAC_A1",
            arabic_name="كلية الحاسوب",
            english_name="Faculty of Computing",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_A1",
            arabic_name="قسم الذكاء الاصطناعي",
            english_name="AI Department",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.fac,
        )
        self.user = User.objects.create_superuser("head_ai", "ai@univ.edu.ye", "PassAI123")
        self.client = Client()
        self.client.force_login(self.user)

    def test_create_program_and_visual_study_plan_builder_and_presets(self):
        from django.urls import reverse

        # 1. إنشاء برنامج أكاديمي جديد عبر بوابة app1
        hub_url = reverse("academic_structure:programs_hub")
        self.assertEqual(self.client.get(hub_url).status_code, 200)

        create_resp = self.client.post(
            hub_url,
            {
                "action": "create_program",
                "academic_unit_id": self.dept.pk,
                "program_code": "BS_AI",
                "program_name": "بكالوريوس الذكاء الاصطناعي",
                "degree_awarded": "بكالوريوس العلوم",
                "duration_years": "4",
                "passing_grade": "50",
            },
        )
        self.assertEqual(create_resp.status_code, 302)
        prog = AcademicProgram.objects.get(program_code="BS_AI")
        setup_url = reverse("academic_structure:program_setup", args=[prog.pk])

        # التحقق من استجابة التبويبات الأربعة (200 OK)
        for tab in ("overview", "plan", "policies", "registry"):
            self.assertEqual(self.client.get(f"{setup_url}?tab={tab}").status_code, 200)

        # 2. تفعيل سلم التقديرات القياسي بضغطة واحدة
        self.client.post(f"{setup_url}?tab=overview", {"action": "seed_standard_grading_scale"})
        self.assertEqual(prog.grading_scales.count(), 5)

        # 3. إضافة مقرر إجباري + مجموعة مقرر اختياري مع خيارين فرعيين في باني الخطة المرئي
        dom = prog.domains.first()
        self.client.post(
            f"{setup_url}?tab=plan",
            {
                "action": "add_semester_course",
                "level_number": "1",
                "semester_number": "1",
                "arabic_name": "مقدمة في الذكاء الاصطناعي",
                "english_name": "Intro to Artificial Intelligence",
                "domain_id": dom.pk,
                "course_source": "program",
                "course_nature": "course",
                "lecture_hours": "2",
                "practical_hours": "2",
                "tutorial_hours": "0",
                "training_hours": "0",
            },
        )
        self.client.post(
            f"{setup_url}?tab=plan",
            {
                "action": "add_elective_slot",
                "level_number": "4",
                "semester_number": "1",
                "arabic_name": "مقرر اختياري ذكاء اصطناعي (1)",
                "english_name": "AI Elective 1",
                "lecture_hours": "2",
                "practical_hours": "2",
            },
        )
        slot_course = Course.objects.get(
            elective_mode=Course.ElectiveMode.PLAN_SLOT,
            arabic_name="مقرر اختياري ذكاء اصطناعي (1)",
        )
        for opt_ar, opt_en in [
            ("الرؤية الحاسوبية", "Computer Vision"),
            ("معالجة اللغات الطبيعية", "Natural Language Processing"),
        ]:
            self.client.post(
                f"{setup_url}?tab=plan",
                {
                    "action": "add_elective_option",
                    "slot_course_id": slot_course.pk,
                    "arabic_name": opt_ar,
                    "english_name": opt_en,
                },
            )

        prog.refresh_from_db()
        # الساعات المعتمدة = 3 (مقرر إجباري) + 3 (المجموعة الاختيارية تُحسب مرة واحدة فقط) = 6.00
        self.assertEqual(prog.total_credit_hours, Decimal("6.00"))
        self.assertEqual(slot_course.elective_options.count(), 2)

        # 4. القوالب القياسية في تبويب السياسات والاستراتيجيات والتقييم
        self.client.post(f"{setup_url}?tab=policies", {"action": "seed_standard_strategies"})
        self.client.post(f"{setup_url}?tab=policies", {"action": "seed_standard_policies"})
        self.client.post(f"{setup_url}?tab=policies", {"action": "seed_standard_assessments"})
        self.assertGreaterEqual(prog.teaching_strategy.count(), 5)
        self.assertGreaterEqual(prog.assessment_strategy.count(), 5)
        self.assertGreaterEqual(prog.program_policy.count(), 4)
        self.assertEqual(prog.program_assessment.count(), 5)

