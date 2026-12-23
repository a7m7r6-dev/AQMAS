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
    ProgramPILOs,
    StudyPlan,
)
from assessments.models import (
    AcademicTerm,
    AcademicYear,
    CourseTeachingAssignment,
    ExamModel,
    ExamStudent,
    Question,
    QuestionEstimation,
    StudentQuestionMark,
)
from assessments.services import (
    build_exam_outcomes_measurement_context,
    generate_exam_specification,
)
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile
from core.services import (
    calculate_course_cilos_attainment,
    calculate_program_pilos_attainment,
    validate_assessment,
)
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CourseSpecification,
    SubTopic,
    TheoreticalTopic,
)

User = get_user_model()


class ExamSpecificationDesignTests(TestCase):
    """اختبارات APP4: مخرجات APP3 الفردية (بوزن D=2) + التدوير لأقرب رقم صحيح + تصميم الإكسل."""

    def setUp(self):
        self.user = User.objects.create_superuser("admin_t", "a@test.com", "pass1234")
        self.client = Client()
        self.client.force_login(self.user)

        self.dept = AcademicUnit.objects.create(
            code="DEPT_T",
            arabic_name="قسم تقنية المعلومات",
            english_name="IT Dept",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
        )
        self.program = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BS_IT_T",
            program_name="IT Program",
            degree_awarded="B.Sc.",
            total_credit_hours=132,
        )
        self.course = Course.objects.create(
            course_code="IT999",
            arabic_name="مقرر اختباري",
            english_name="Test Course",
            lecture_hours=2,
            credit_hours=2,
        )
        self.spec = CourseSpecification.objects.create(
            course_id=self.course,
            version_number=1,
            status=ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.cilo_a1 = CourseOutcomes.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            cilo_domain=ProgramPILOs.PILOsType.A,
            learning_outcome_code="A1",
            learning_outcome_text="Knowledge",
        )
        self.cilo_b1 = CourseOutcomes.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            cilo_domain=ProgramPILOs.PILOsType.B,
            learning_outcome_code="B1",
            learning_outcome_text="Cognitive",
        )
        self.cilo_c1 = CourseOutcomes.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            cilo_domain=ProgramPILOs.PILOsType.C,
            learning_outcome_code="C1",
            learning_outcome_text="Practical",
        )
        self.cilo_d1 = CourseOutcomes.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            cilo_domain=ProgramPILOs.PILOsType.D,
            learning_outcome_code="D1",
            learning_outcome_text="General",
        )

        self.topic1 = TheoreticalTopic.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            topic_order=1,
            topic_units="Topic 1",
            number_of_weeks=1,
            contact_hours=2,
        )
        self.topic2 = TheoreticalTopic.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            topic_order=2,
            topic_units="Topic 2",
            number_of_weeks=2,
            contact_hours=4,
        )
        # Topic 1 has A1 (weight 1) + D1 (weight 2)
        self.cilo_a1.theoretical_topic_id.add(self.topic1)
        self.cilo_d1.theoretical_topic_id.add(self.topic1)
        # Topic 2 has B1 (weight 2) + C1 (weight 3)
        self.cilo_b1.theoretical_topic_id.add(self.topic2)
        self.cilo_c1.theoretical_topic_id.add(self.topic2)

        self.method = ActivitiesAndAssessmentMethod.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            assessment_method_name="الامتحان النهائي",
            week_due=16,
            mark=Decimal("60.00"),
            percentage=Decimal("60.00"),
        )
        self.year = AcademicYear.objects.create(year_title="2025/2026")
        self.term = AcademicTerm.objects.create(
            term_code="2025-1",
            term_name="الفصل الأول",
            term_type=AcademicTerm.TermType.TERM1,
        )

    def test_cilos_with_d_weight_2_and_integer_rounding(self):
        exam = ExamModel.objects.create(
            assessment_method=self.method,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=25,
        )
        self.assertEqual(exam.total_marks, Decimal("60.00"))
        exam.included_topics.set([self.topic1, self.topic2])

        res = generate_exam_specification(exam)
        self.assertTrue(res["ok"])
        self.assertEqual(validate_assessment(exam), [])

        estimations = QuestionEstimation.objects.filter(exam_model=exam)
        # 2 cells in Topic 1 (A1, D1) + 2 cells in Topic 2 (B1, C1) = 4 cells
        self.assertEqual(estimations.count(), 4)

        # Verify all cells are whole integers
        for est in estimations:
            self.assertEqual(est.questions_count, est.questions_count.to_integral_value())
            self.assertEqual(est.marks, est.marks.to_integral_value())

        # D1 must exist with weight 2 (> 0)
        est_d1 = estimations.get(topic=self.topic1, course_outcome=self.cilo_d1)
        est_a1 = estimations.get(topic=self.topic1, course_outcome=self.cilo_a1)
        # Topic 1 has 20 marks split 1:2 between A1 (6.67->7) and D1 (13.33->13)
        self.assertEqual(est_a1.marks, Decimal("7"))
        self.assertEqual(est_d1.marks, Decimal("13"))

        self.assertEqual(sum(e.marks for e in estimations), Decimal("60"))
        self.assertEqual(sum(e.questions_count for e in estimations), Decimal("25"))

    def test_admin_and_spec_sheet_views(self):
        exam = ExamModel.objects.create(
            assessment_method=self.method,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=40,
        )
        exam.included_topics.set([self.topic1, self.topic2])

        calc_url = reverse("assessments:recalculate_exam_spec", args=[exam.pk])
        resp_calc = self.client.get(calc_url)
        self.assertEqual(resp_calc.status_code, 302)

        sheet_url = reverse("assessments:exam_spec_sheet", args=[exam.pk])
        resp_sheet = self.client.get(sheet_url)
        self.assertEqual(resp_sheet.status_code, 200)
        self.assertContains(resp_sheet, "A1")
        self.assertContains(resp_sheet, "D1")
        self.assertContains(resp_sheet, "D=2")

        self.assertEqual(
            self.client.get(reverse("admin:assessments_exammodel_changelist")).status_code,
            200,
        )
        add_resp = self.client.get(reverse("admin:assessments_exammodel_add"))
        self.assertEqual(add_resp.status_code, 200)
        self.assertNotContains(add_resp, 'id="add_id_assessment_method"')
        self.assertNotContains(add_resp, 'id="add_id_professor"')
        self.assertEqual(
            self.client.get(reverse("admin:assessments_questionestimation_changelist")).status_code,
            200,
        )

    def test_method_cilo_alignment_intersection_and_app3_admin(self):
        # ربط طريقة التقييم بمخرجات A1, B1, C1 فقط (استبعاد D1)
        midterm = ActivitiesAndAssessmentMethod.objects.create(
            course_id=self.course,
            course_specification=self.spec,
            assessment_method_name="الامتحان النصفي",
            week_due=8,
            mark=Decimal("20.00"),
            percentage=Decimal("20.00"),
        )
        midterm.activities_assessment_mapping.set([self.cilo_a1, self.cilo_b1, self.cilo_c1])

        exam = ExamModel.objects.create(
            assessment_method=midterm,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=20,
        )
        exam.included_topics.set([self.topic1, self.topic2])
        res = generate_exam_specification(exam)
        self.assertTrue(res["ok"])

        ests = QuestionEstimation.objects.filter(exam_model=exam)
        # Topic 1 (A1, D1) يتقاطع مع (A1, B1, C1) في A1 فقط؛ Topic 2 في B1, C1
        self.assertEqual(ests.count(), 3)
        self.assertFalse(ests.filter(course_outcome=self.cilo_d1).exists())
        self.assertEqual(sum(e.marks for e in ests), Decimal("20"))
        self.assertEqual(sum(e.questions_count for e in ests), Decimal("20"))

        resp_sheet = self.client.get(reverse("assessments:exam_spec_sheet", args=[exam.pk]))
        self.assertEqual(resp_sheet.status_code, 200)
        headers_by_code = {h["code"]: h for h in resp_sheet.context["cilo_headers"]}
        # يظهر عمود D1 بوزنه 2 دائماً في جدول المواصفات حتى لو لم يرتبط بالطريقة (وتظهر — تحته)
        self.assertEqual(list(headers_by_code.keys()), ["A1", "B1", "C1", "D1"])
        self.assertEqual(headers_by_code["D1"]["weight"], 2)
        self.assertEqual(headers_by_code["D1"]["total_questions"], "0")
        self.assertEqual(headers_by_code["D1"]["total_marks"], "0")

        # فحص واجهات الأدمن الجديدة في APP3 (كلاس 07 وكلاس 04 وكلاس 01)
        self.assertEqual(
            self.client.get(
                reverse("admin:course_specs_activitiesandassessmentmethod_changelist")
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("admin:course_specs_activitiesandassessmentmethod_change", args=[midterm.pk])
            ).status_code,
            200,
        )
        add_m_resp = self.client.get(
            reverse("admin:course_specs_activitiesandassessmentmethod_add")
        )
        self.assertEqual(add_m_resp.status_code, 200)
        self.assertContains(add_m_resp, "admin-autocomplete")
        # إنشاء نشاط جديد مع ترك Order فارغاً ليأخذ الترقيم التلقائي
        add_m_post = self.client.post(
            reverse("admin:course_specs_activitiesandassessmentmethod_add"),
            {
                "course_id": self.course.pk,
                "course_specification": self.spec.pk,
                "assessment_method_name": "نشاط تلقائي الترتيب",
                "week_due": 4,
                "mark": "10.00",
                "percentage": "10.00",
                "order": "",
                "course_outcomes": [self.cilo_a1.pk],
            },
        )
        self.assertEqual(add_m_post.status_code, 302)
        created_m = ActivitiesAndAssessmentMethod.objects.get(
            assessment_method_name="نشاط تلقائي الترتيب"
        )
        self.assertGreaterEqual(created_m.order, 1)
        self.assertEqual(
            self.client.get(
                reverse("admin:course_specs_theoreticaltopic_changelist")
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("admin:course_specs_theoreticaltopic_change", args=[self.topic1.pk])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("admin:course_specs_coursespecification_change", args=[self.spec.pk])
            ).status_code,
            200,
        )

        # حفظ تعديل الموائمة مباشرة من شاشة كلاس 07 في الأدمن
        post_resp = self.client.post(
            reverse("admin:course_specs_activitiesandassessmentmethod_change", args=[midterm.pk]),
            {
                "course_id": self.course.pk,
                "course_specification": self.spec.pk,
                "assessment_method_name": midterm.assessment_method_name,
                "week_due": 8,
                "mark": "20.00",
                "percentage": "20.00",
                "order": 1,
                "course_outcomes": [self.cilo_a1.pk, self.cilo_b1.pk],
            },
        )
        self.assertEqual(post_resp.status_code, 302)
        self.assertEqual(
            sorted(midterm.activities_assessment_mapping.values_list("learning_outcome_code", flat=True)),
            ["A1", "B1"],
        )

        # التحقق من منع الخلط بين المقررات في CourseOutcomesAdminForm
        other_course = Course.objects.create(
            course_code="IT888",
            arabic_name="مقرر آخر",
            english_name="Other Course",
            lecture_hours=2,
            credit_hours=2,
        )
        other_topic = TheoreticalTopic.objects.create(
            course_id=other_course,
            topic_order=1,
            topic_units="Other Topic",
            number_of_weeks=1,
            contact_hours=2,
        )
        from course_specs.admin import CourseOutcomesAdminForm

        bad_form = CourseOutcomesAdminForm(
            instance=self.cilo_a1,
            data={
                "course_id": self.course.pk,
                "course_specification": self.spec.pk,
                "cilo_domain": self.cilo_a1.cilo_domain,
                "learning_outcome_code": self.cilo_a1.learning_outcome_code,
                "learning_outcome_text": self.cilo_a1.learning_outcome_text,
                "link_type": self.cilo_a1.link_type,
                "theoretical_topic_id": [other_topic.pk],
            },
        )
        self.assertFalse(bad_form.is_valid())

    def test_teacher_dashboard_assignments_rbac_and_stage_locks(self):
        # إنشاء أستاذ مقرر + مقرر آخر غير مسند له
        inst_user = User.objects.create_user("inst_u", "inst@test.com", "Pass@12345")
        inst_staff = AcademicStaff.objects.create(
            user=inst_user,
            full_name="د. أحمد علي",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        other_course = Course.objects.create(
            course_code="IT777",
            arabic_name="مقرر غير مسند",
            english_name="Unassigned Course",
            lecture_hours=2,
            credit_hours=2,
        )
        other_spec = CourseSpecification.objects.create(
            course_id=other_course,
            version_number=1,
            status=ApprovalStatus.APPROVED,
            is_active=True,
        )
        other_method = ActivitiesAndAssessmentMethod.objects.create(
            course_id=other_course,
            course_specification=other_spec,
            assessment_method_name="اختبار آخر",
            week_due=8,
            mark=Decimal("30.00"),
            percentage=Decimal("30.00"),
        )
        other_exam = ExamModel.objects.create(
            assessment_method=other_method,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=10,
        )

        # المدير يسند المقرر IT999 للأستاذ في العام الدراسي عبر بوابة APP4
        assign_url = reverse("assessments:assign_course_instructor")
        resp_assign = self.client.post(
            assign_url,
            {
                "course_id": self.course.pk,
                "professor_id": inst_staff.pk,
                "academic_year_id": self.year.pk,
            },
        )
        self.assertEqual(resp_assign.status_code, 302)
        self.assertTrue(
            CourseTeachingAssignment.objects.filter(
                course=self.course, professor=inst_staff, academic_year=self.year, is_active=True
            ).exists()
        )
        self.assertTrue(inst_staff.assigned_courses.filter(pk=self.course.pk).exists())

        # نموذج في عام آخر (للتأكد من عرض جميع نماذج المدرس في جميع السنوات)
        year_prev = AcademicYear.objects.create(year_title="2023/2024")
        exam_draft = ExamModel.objects.create(
            assessment_method=self.method,
            academic_year=year_prev,
            academic_term=self.term,
            number_of_questions=15,
            exam_title="اختبار بدون مواصفات",
        )
        exam_with_specs = ExamModel.objects.create(
            assessment_method=self.method,
            professor=inst_staff,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=20,
            exam_title="اختبار بمواصفات جاهزة",
        )
        exam_with_specs.included_topics.set([self.topic1, self.topic2])
        generate_exam_specification(exam_with_specs)

        # دخول أستاذ المقرر
        c_inst = Client()
        c_inst.force_login(inst_user)
        dash_url = reverse("assessments:teacher_dashboard")
        resp_dash = c_inst.get(dash_url)
        self.assertEqual(resp_dash.status_code, 200)
        self.assertContains(resp_dash, "اختبار بدون مواصفات")
        self.assertContains(resp_dash, "اختبار بمواصفات جاهزة")
        self.assertNotContains(resp_dash, "IT777")
        self.assertNotContains(resp_dash, "aq-assign-instructor-modal")

        # محاولة فتح إعداد الأسئلة لنموذج بدون مواصفات -> يُمنع ويُعاد
        q_locked_resp = c_inst.get(
            reverse("assessments:exam_questions_setup", args=[exam_draft.pk]),
            follow=True,
        )
        self.assertContains(q_locked_resp, "لا يمكن البدء في إعداد الأسئلة إلا بعد إعداد مواصفات نموذج التقييم أولاً.")

        # محاولة أستاذ آخر الوصول لنموذج مقرر غير مسند -> يُمنع
        self.assertEqual(
            c_inst.get(reverse("assessments:exam_spec_sheet", args=[other_exam.pk])).status_code,
            302,
        )

        # بعد إضافة سؤال بنص، ينفتح عرض النموذج
        Question.objects.create(
            exam_model=exam_with_specs,
            topic=self.topic1,
            course_outcome=self.cilo_a1,
            question_number=1,
            question_text="عرّف البرمجة التكاملية.",
            mark=Decimal("5.00"),
        )
        self.assertTrue(exam_with_specs.has_questions)
        resp_dash2 = c_inst.get(dash_url)
        self.assertContains(
            resp_dash2,
            reverse("assessments:exam_model_preview", args=[exam_with_specs.pk]),
        )

        # مستخدم بدون صلاحية APP4 -> محجوب
        plain_user = User.objects.create_user("plain_a4", "p@test.com", "Pass@12345")
        c_plain = Client()
        c_plain.force_login(plain_user)
        self.assertEqual(c_plain.get(dash_url).status_code, 302)

    def test_page2_exam_spec_setup_create_edit_terms_and_page3_flow(self):
        # تهيئة العام النشط في المؤسسة وإسناد المقرر للأستاذ
        InstitutionProfile.objects.create(
            singleton_key=1,
            university_code="YEM",
            university_name_ar="الجامعة اليمنية",
            active_academic_year="2026/2027",
        )
        inst_user = User.objects.create_user("inst_p2", "p2@test.com", "Pass@12345")
        inst_staff = AcademicStaff.objects.create(
            user=inst_user,
            full_name="د. سارة محمد",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        CourseTeachingAssignment.objects.create(
            course=self.course,
            professor=inst_staff,
            academic_year=self.year,
            is_active=True,
        )
        # ربط طريقة التقييم بمخرجات A1, B1, C1 فقط
        self.method.activities_assessment_mapping.set([self.cilo_a1, self.cilo_b1, self.cilo_c1])

        c_inst = Client()
        c_inst.force_login(inst_user)

        create_url = reverse("assessments:exam_spec_create")
        resp_get = c_inst.get(create_url)
        self.assertEqual(resp_get.status_code, 200)
        # تأكد من وجود العام النشط تلقائياً والفصول الثلاثة وصندوقي المواضيع
        self.assertContains(resp_get, "2026/2027 (العام النشط)")
        self.assertContains(resp_get, "الفصل الأول")
        self.assertContains(resp_get, "الفصل الثاني")
        self.assertContains(resp_get, "الفصل الثالث (التكميلي)")
        self.assertContains(resp_get, "كل المواضيع")
        self.assertContains(resp_get, "المواضيع المختارة")

        active_year_obj = AcademicYear.objects.get(year_title="2026/2027")
        term2_obj = AcademicTerm.objects.filter(term_type=AcademicTerm.TermType.TERM2).first()

        # إرسال إنشاء المواصفات
        resp_post = c_inst.post(
            create_url,
            {
                "academic_year_id": active_year_obj.pk,
                "academic_term_id": term2_obj.pk,
                "course_id": self.course.pk,
                "assessment_method_id": self.method.pk,
                "included_topics": [self.topic1.pk, self.topic2.pk],
                "number_of_questions": 30,
                "exam_title": "النهائي التجريبي",
            },
        )
        created_exam = ExamModel.objects.get(exam_title="النهائي التجريبي")
        self.assertEqual(resp_post.status_code, 302)
        self.assertRedirects(resp_post, reverse("assessments:exam_spec_sheet", args=[created_exam.pk]))
        self.assertEqual(created_exam.professor_id, inst_staff.pk)
        self.assertEqual(created_exam.academic_year_id, active_year_obj.pk)
        self.assertEqual(created_exam.total_marks, Decimal("60.00"))
        self.assertEqual(created_exam.number_of_questions, 30)
        self.assertTrue(created_exam.has_specifications)

        # عرض ورقة المواصفات (الصفحة 3) وتوفر أزرار البوابة
        resp_sheet = c_inst.get(reverse("assessments:exam_spec_sheet", args=[created_exam.pk]))
        self.assertEqual(resp_sheet.status_code, 200)
        self.assertContains(resp_sheet, reverse("assessments:teacher_dashboard"))
        self.assertContains(resp_sheet, reverse("assessments:exam_spec_setup", args=[created_exam.pk]))
        self.assertContains(resp_sheet, reverse("assessments:exam_questions_setup", args=[created_exam.pk]))

        # تعديل المواصفات (عدد الأسئلة إلى 24 وموضوع واحد فقط)
        setup_url = reverse("assessments:exam_spec_setup", args=[created_exam.pk])
        resp_edit_get = c_inst.get(setup_url)
        self.assertEqual(resp_edit_get.status_code, 200)
        resp_edit_post = c_inst.post(
            setup_url,
            {
                "academic_year_id": active_year_obj.pk,
                "academic_term_id": term2_obj.pk,
                "course_id": self.course.pk,
                "assessment_method_id": self.method.pk,
                "included_topics": [self.topic2.pk],
                "number_of_questions": 24,
                "exam_title": "النهائي المعدل",
            },
        )
        self.assertEqual(resp_edit_post.status_code, 302)
        created_exam.refresh_from_db()
        self.assertEqual(created_exam.number_of_questions, 24)
        self.assertEqual(list(created_exam.included_topics.values_list("pk", flat=True)), [self.topic2.pk])
        self.assertEqual(
            sum(e.questions_count for e in QuestionEstimation.objects.filter(exam_model=created_exam)),
            Decimal("24"),
        )

    def test_page4_questions_setup_warnings_only_and_page5_preview(self):
        inst_user = User.objects.create_user("inst_p4", "p4@test.com", "Pass@12345")
        inst_staff = AcademicStaff.objects.create(
            user=inst_user,
            full_name="د. خالد عمر",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        CourseTeachingAssignment.objects.create(
            course=self.course,
            professor=inst_staff,
            academic_year=self.year,
            is_active=True,
        )
        self.method.activities_assessment_mapping.set([self.cilo_a1, self.cilo_b1, self.cilo_c1])
        exam = ExamModel.objects.create(
            assessment_method=self.method,
            professor=inst_staff,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=6,
            exam_title="اختبار صفحة الأسئلة",
        )
        exam.included_topics.set([self.topic1, self.topic2])
        generate_exam_specification(exam)

        c_inst = Client()
        c_inst.force_login(inst_user)

        q_url = reverse("assessments:exam_questions_setup", args=[exam.pk])
        preview_url = reverse("assessments:exam_model_preview", args=[exam.pk])

        # قبل إدخال نصوص الأسئلة: معاينة النموذج تعيد لصفحة إعداد الأسئلة مع تنبيه
        resp_prev_locked = c_inst.get(preview_url, follow=True)
        self.assertContains(resp_prev_locked, "لا يمكن عرض نموذج الاختبار قبل إعداد وإدخال الأسئلة أولاً.")

        # إضافة موضوع فرعي للتأكد من ظهوره في شرح عمود الموضوع بصفحة إعداد الأسئلة
        SubTopic.objects.create(
            theoretical_topic_id=self.topic1,
            sub_title="مقدمة ومفاهيم أساسية",
            sub_text="تعريف البنية التحتية للنظام وأهدافها.",
        )

        # فتح صفحة إعداد الأسئلة يولّد 6 صفوف تلقائياً بترتيب الموضوع ثم المخرج ثم السؤال ثم الدرجة
        resp_q_get = c_inst.get(q_url)
        self.assertEqual(resp_q_get.status_code, 200)
        qs = list(Question.objects.filter(exam_model=exam).order_by("order", "question_number"))
        self.assertEqual(len(qs), 6)
        # تحقق من حذف عمود # وترتيب الأعمدة الأربعة + وجود التفاصيل والإرشادات
        html = resp_q_get.content.decode("utf-8")
        self.assertNotIn(">#<", html)
        pos_topic = html.index(">الموضوع<")
        pos_cilo = html.index(">المخرج وإرشادات صياغة السؤال<")
        pos_question = html.index(">السؤال<")
        pos_mark = html.index(">الدرجة<")
        self.assertTrue(pos_topic < pos_cilo < pos_question < pos_mark)
        self.assertIn("مقدمة ومفاهيم أساسية", html)
        self.assertIn("تعريف البنية التحتية للنظام وأهدافها.", html)
        self.assertIn("نص المخرج:", html)
        self.assertIn("صياغة معرفية", html)

        # 1) محاولة الحفظ بدرجات تتجاوز الدرجة الكلية (12 × 6 = 72 > 60) -> تُرفض ولا تُحفظ في القاعدة
        over_data = {}
        for idx, q in enumerate(qs, start=1):
            over_data[f"question_text_{q.pk}"] = f"سؤال اختباري رقم {idx}"
            over_data[f"question_mark_{q.pk}"] = "12"
        resp_over = c_inst.post(q_url, over_data)
        self.assertEqual(resp_over.status_code, 200)
        self.assertContains(resp_over, "تجاوز الدرجة الكلية المقررة للاختبار")
        self.assertContains(resp_over, "سؤال اختباري رقم 1")  # يبقى النص على الشاشة للتعديل
        self.assertEqual(Question.objects.filter(exam_model=exam, question_text__gt="").count(), 0)

        # 2) محاولة الحفظ بدرجات أقل من الدرجة الكلية (5 × 6 = 30 < 60) -> تُرفض ولا تُحفظ في القاعدة
        under_data = {}
        for idx, q in enumerate(qs, start=1):
            under_data[f"question_text_{q.pk}"] = f"سؤال اختباري رقم {idx}"
            under_data[f"question_mark_{q.pk}"] = "5"
        resp_under = c_inst.post(q_url, under_data)
        self.assertEqual(resp_under.status_code, 200)
        self.assertContains(resp_under, "أقل من الدرجة الكلية المقررة للاختبار")
        self.assertEqual(Question.objects.filter(exam_model=exam, question_text__gt="").count(), 0)

        # 3) الحفظ بدرجات مطابقة للدرجة الكلية (10 × 6 = 60) -> ينجح ويُحفظ
        ok_data = {}
        for idx, q in enumerate(qs, start=1):
            ok_data[f"question_text_{q.pk}"] = f"سؤال اختباري رقم {idx}"
            ok_data[f"question_mark_{q.pk}"] = "10"
        resp_q_post = c_inst.post(q_url, ok_data, follow=True)
        self.assertEqual(resp_q_post.status_code, 200)
        self.assertContains(resp_q_post, "تم حفظ أسئلة نموذج الاختبار")
        self.assertEqual(Question.objects.filter(exam_model=exam, question_text__gt="").count(), 6)

        # الآن صفحة عرض النموذج (الصفحة 5) مفتوحة وتعرض كل الأسئلة
        resp_preview = c_inst.get(preview_url)
        self.assertEqual(resp_preview.status_code, 200)
        self.assertContains(resp_preview, "سؤال اختباري رقم 1")
        self.assertContains(resp_preview, "سؤال اختباري رقم 6")

        # نموذج بدون مواصفات: الضغط على عرض المواصفات يظهر التنبيه ويعود للوحة النماذج
        empty_exam = ExamModel.objects.create(
            assessment_method=self.method,
            professor=inst_staff,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=10,
            exam_title="نموذج بدون مواصفات بعد",
        )
        resp_empty_sheet = c_inst.get(
            reverse("assessments:exam_spec_sheet", args=[empty_exam.pk]),
            follow=True,
        )
        self.assertContains(
            resp_empty_sheet,
            "لا يمكن عرض ورقة المواصفات قبل إعداد مواصفات نموذج التقييم أولاً.",
        )

        # حذف نموذج التقييم من الصفحة الأولى
        del_resp = c_inst.post(
            reverse("assessments:delete_exam_model", args=[empty_exam.pk]),
            follow=True,
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(ExamModel.objects.filter(pk=empty_exam.pk).exists())

    def test_grading_matrix_outcomes_measurement_locks_and_hod_override(self):
        # ربط المقرر بخطة البرنامج + ربط المخرجات بمخرجات البرنامج للتحقق من تفعيل الدالة الكلية أيضاً
        pilo_a = ProgramPILOs.objects.create(
            academic_program_id=self.program,
            plo_code="PLO-A1",
            pilos_type=ProgramPILOs.PILOsType.A,
            pilos_text="برنامج معرفة",
        )
        self.cilo_a1.pilo = pilo_a
        self.cilo_a1.save(update_fields=["pilo"])
        acad_level = AcademicLevel.objects.create(
            level_code="L1S1",
            level_number="1",
            semester_number="1",
        )
        study_plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة 2025",
            is_active=True,
        )
        CourseOffering.objects.create(
            study_plan=study_plan,
            course=self.course,
            academic_level=acad_level,
        )

        inst_user = User.objects.create_user("inst_g", "g@test.com", "Pass@12345")
        inst_staff = AcademicStaff.objects.create(
            user=inst_user,
            full_name="د. منصور صالح",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        CourseTeachingAssignment.objects.create(
            course=self.course,
            professor=inst_staff,
            academic_year=self.year,
            is_active=True,
        )

        # رئيس القسم لنفس القسم + رئيس قسم آخر معزول
        hod_user = User.objects.create_user("hod_same", "hod@test.com", "Pass@12345")
        AcademicStaff.objects.create(
            user=hod_user,
            full_name="د. رئيس القسم",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        other_dept = AcademicUnit.objects.create(
            code="DEPT_OTHER",
            arabic_name="قسم آخر",
            english_name="Other Dept",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
        )
        other_hod_user = User.objects.create_user("hod_other", "hodo@test.com", "Pass@12345")
        AcademicStaff.objects.create(
            user=other_hod_user,
            full_name="د. رئيس قسم آخر",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=other_dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.method.activities_assessment_mapping.set([self.cilo_a1, self.cilo_b1, self.cilo_c1])
        exam = ExamModel.objects.create(
            assessment_method=self.method,
            professor=inst_staff,
            academic_year=self.year,
            academic_term=self.term,
            number_of_questions=6,
            exam_title="اختبار الرصد والقياس",
        )
        exam.included_topics.set([self.topic1, self.topic2])
        generate_exam_specification(exam)

        c_inst = Client()
        c_inst.force_login(inst_user)

        grading_url = reverse("assessments:exam_grading_setup", args=[exam.pk])
        outcomes_url = reverse("assessments:exam_outcomes_measurement", args=[exam.pk])

        # 1) قبل إدخال نصوص الأسئلة: رصد الدرجات مقفل
        resp_locked_g = c_inst.get(grading_url, follow=True)
        self.assertContains(resp_locked_g, "لا يمكن فتح رصد الدرجات قبل إعداد وإدخال أسئلة النموذج أولاً.")

        # إدخال الأسئلة بـ 10 درجات لكل سؤال (المجموع 60)
        c_inst.get(reverse("assessments:exam_questions_setup", args=[exam.pk]))
        qs = list(Question.objects.filter(exam_model=exam).order_by("order", "question_number"))
        q_payload = {}
        for idx, q in enumerate(qs, start=1):
            q_payload[f"question_text_{q.pk}"] = f"فقرة {idx}"
            q_payload[f"question_mark_{q.pk}"] = "10"
        c_inst.post(reverse("assessments:exam_questions_setup", args=[exam.pk]), q_payload)

        # 2) توليد 4 طلاب افتراضيين لهذا النموذج المحدد
        resp_gen = c_inst.post(
            grading_url,
            {"action": "generate_students", "students_count": "4"},
            follow=True,
        )
        self.assertContains(resp_gen, "تم تجهيز (4) طالب افتراضي")
        students = list(ExamStudent.objects.filter(exam_model=exam).order_by("student_number"))
        self.assertEqual(len(students), 4)
        self.assertEqual(students[0].student_name, "طالب 1")

        # 3) رفض درجة تتجاوز الدرجة القصوى للسؤال (11 > 10)
        bad_marks = {}
        for st in students:
            bad_marks[f"student_name_{st.pk}"] = st.student_name
            bad_marks[f"student_number_{st.pk}"] = str(st.student_number)
            for q in qs:
                bad_marks[f"mark_{st.pk}_{q.pk}"] = "11"
        bad_marks["action"] = "save_draft"
        resp_bad_m = c_inst.post(grading_url, bad_marks)
        self.assertContains(resp_bad_m, "ويجب أن تكون بين 0 و")
        self.assertFalse(StudentQuestionMark.objects.filter(student__exam_model=exam).exists())

        # 4) حفظ مؤقت للرصد ثم تثبيت الدرجات النهائي
        # نصنع درجات بحيث: A1 يتفوق فيه 3 من 4 (75% >= 60% -> نعم) وبقية المخرجات 1 من 4 (25% -> لا)
        a1_qs = [q for q in qs if q.course_outcome_id == self.cilo_a1.pk]
        other_qs = [q for q in qs if q.course_outcome_id != self.cilo_a1.pk]
        self.assertTrue(len(a1_qs) > 0)
        self.assertTrue(len(other_qs) > 0)

        def build_marks_post(action_name):
            data = {"action": action_name}
            for s_idx, st in enumerate(students):
                data[f"student_name_{st.pk}"] = st.student_name
                data[f"student_number_{st.pk}"] = str(st.student_number)
                for q in a1_qs:
                    # 3 طلاب يجيبون الدرجة كاملة (10 >= 50%) وطالب واحد يجيب 2
                    data[f"mark_{st.pk}_{q.pk}"] = "10" if s_idx < 3 else "2"
                for q in other_qs:
                    # طالب واحد فقط يجيب 10 والبقية 1
                    data[f"mark_{st.pk}_{q.pk}"] = "10" if s_idx == 0 else "1"
            return data

        resp_draft = c_inst.post(grading_url, build_marks_post("save_draft"), follow=True)
        self.assertContains(resp_draft, "تم الحفظ المؤقت لدرجات الطلبة")
        self.assertTrue(exam.has_student_marks)

        # بعد بدء الرصد: يُمنع الأستاذ من تعديل المواصفات أو الأسئلة أو حذف النموذج
        resp_lock_spec = c_inst.get(
            reverse("assessments:exam_spec_setup", args=[exam.pk]), follow=True
        )
        self.assertContains(resp_lock_spec, "تم إقفال تعديل مواصفات هذا النموذج")
        resp_lock_q = c_inst.get(
            reverse("assessments:exam_questions_setup", args=[exam.pk]), follow=True
        )
        self.assertContains(resp_lock_q, "تم إقفال تعديل أسئلة هذا النموذج")
        resp_lock_del = c_inst.post(
            reverse("assessments:delete_exam_model", args=[exam.pk]), follow=True
        )
        self.assertContains(resp_lock_del, "لا يمكن حذف نموذج الاختبار بعد رصد درجات الطلبة")
        self.assertTrue(ExamModel.objects.filter(pk=exam.pk).exists())

        # التثبيت النهائي للدرجات يقفل صفحة الرصد على الأستاذ أيضاً
        resp_lock = c_inst.post(grading_url, build_marks_post("save_and_lock"), follow=True)
        self.assertContains(resp_lock, "تم اعتماد وتثبيت درجات الطلبة")
        exam.refresh_from_db()
        self.assertTrue(exam.grades_locked)

        # محاولة الأستاذ تعديل الدرجات بعد الاعتماد -> مرفوضة
        resp_blocked_edit = c_inst.post(grading_url, build_marks_post("save_draft"), follow=True)
        self.assertContains(resp_blocked_edit, "لا يمكن لأستاذ المقرر تعديل الدرجات بعد الاعتماد")

        # 5) التحقق من صفحة «قياس النواتج» والحسابات + تفعيل الدالة الكلية في core.services
        resp_out = c_inst.get(outcomes_url)
        self.assertEqual(resp_out.status_code, 200)
        self.assertContains(resp_out, "قياس النواتج — تقرير قياس نواتج تعلم المقرر")
        self.assertContains(resp_out, "A5")
        self.assertContains(resp_out, "B5")
        self.assertContains(resp_out, "C5")
        self.assertContains(resp_out, "D5")
        self.assertContains(resp_out, "نعم ✓")
        self.assertContains(resp_out, "لا ✗")
        self.assertContains(resp_out, "75%")
        self.assertContains(resp_out, "25%")

        ctx_out = build_exam_outcomes_measurement_context(exam)
        self.assertGreaterEqual(ctx_out["cilo_slots_count"], 20)
        a1_col = next(c for c in ctx_out["cilo_columns"] if c["code"] == "A1")
        self.assertEqual(a1_col["achieved_count"], 3)
        self.assertEqual(a1_col["not_achieved_count"], 1)
        self.assertEqual(a1_col["achieved_pct"], Decimal("75.00"))
        self.assertTrue(a1_col["is_attained"])

        course_report = calculate_course_cilos_attainment(self.course)
        a1_rep = next(c for c in course_report["cilos"] if c["code"] == "A1")
        self.assertEqual(a1_rep["attainment_pct"], 75.0)
        self.assertTrue(a1_rep["is_attained"])
        self.assertIsNotNone(course_report["overall_course_attainment_pct"])

        pilo_report = calculate_program_pilos_attainment(self.program)
        pilo_a_rep = next(p for p in pilo_report if p["plo_code"] == "PLO-A1")
        self.assertEqual(pilo_a_rep["weighted_attainment_pct"], 75.0)

        # 6) صلاحية رئيس القسم في المراجعة وتعديل الدرجات المقفلة (مع العزل عن رئيس قسم آخر)
        c_other_hod = Client()
        c_other_hod.force_login(other_hod_user)
        self.assertEqual(c_other_hod.get(grading_url).status_code, 302)

        c_hod = Client()
        c_hod.force_login(hod_user)
        self.assertEqual(c_hod.get(grading_url).status_code, 200)
        # رئيس القسم يرفع درجة الطالب الرابع في A1 للتظلم حتى أثناء القفل
        appeal_data = build_marks_post("save_draft")
        for q in a1_qs:
            appeal_data[f"mark_{students[3].pk}_{q.pk}"] = "10"
        resp_hod_edit = c_hod.post(grading_url, appeal_data, follow=True)
        self.assertContains(resp_hod_edit, "تم الحفظ المؤقت لدرجات الطلبة")
        # الآن كل الـ 4 طلاب حققوا A1 (100%)
        ctx_out_after = build_exam_outcomes_measurement_context(exam)
        a1_col_after = next(c for c in ctx_out_after["cilo_columns"] if c["code"] == "A1")
        self.assertEqual(a1_col_after["achieved_pct"], Decimal("100.00"))

        # رئيس القسم يفك القفل
        resp_unlock = c_hod.post(grading_url, {"action": "unlock_grades"}, follow=True)
        self.assertContains(resp_unlock, "تم فك قفل رصد الدرجات")
        exam.refresh_from_db()
        self.assertFalse(exam.grades_locked)
