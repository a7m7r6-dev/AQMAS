from decimal import Decimal
import io

import docx
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from academic_structure.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AssessmentStrategy,
    Course,
    CourseOffering,
    CurriculumMap,
    ProgramPILOs,
    StudyPlan,
    TeachingStrategy,
)
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile
from core.services import validate_course_specification
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    SubTopic,
    TheoreticalTopic,
)
from course_specs.services import (
    build_course_specification_context,
    generate_course_specification_docx,
)

User = get_user_model()


class CourseSpecificationIntegrativeProgrammingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.univ = AcademicUnit.objects.create(
            code="YU",
            arabic_name="الجامعة اليمنية",
            english_name="Al-Yemenia University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        cls.fac = AcademicUnit.objects.create(
            parent_unit_id=cls.univ,
            code="FAC_ENG",
            arabic_name="كلية الهندسة وعلوم الحاسوب",
            english_name="Faculty of Engineering and Computer Science",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
        )
        cls.dept = AcademicUnit.objects.create(
            parent_unit_id=cls.fac,
            code="DEPT_IT",
            arabic_name="قسم تكنولوجيا المعلومات",
            english_name="Department of Information Technology",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
        )
        InstitutionProfile.objects.create(
            root_university=cls.univ,
            university_code="YU",
            university_name_ar="الجامعة اليمنية",
            university_name_en="Al-Yemenia University",
            active_academic_year="2025/2026",
        )
        cls.program = AcademicProgram.objects.create(
            academic_unit_id=cls.dept,
            program_code="BS_IT",
            program_name="بكالوريوس تقنية المعلومات",
            degree_awarded="BSc",
            passing_grade=Decimal("50.00"),
        )
        cls.plan = StudyPlan.objects.create(
            academic_program_id=cls.program,
            study_name="BS_IT Plan",
            start_year=2025,
            is_active=True,
        )
        cls.lvl3_s2 = AcademicLevel.objects.create(
            level_code="L3-S2",
            level_number="3",
            semester_number="2",
            academic_year_name="المستوى الثالث",
            semester_name="الفصل الثاني",
        )
        cls.prereq = Course.objects.create(
            course_code="IT2223",
            arabic_name="برمجة هدفية",
            english_name="Object Oriented Programming",
            lecture_hours=2,
            practical_hours=2,
            level_number=2,
            semester_number=2,
        )
        cls.course = Course.objects.create(
            course_code="IT3225",
            arabic_name="برمجة تكاملية",
            english_name="Integrative Programming",
            lecture_hours=2,
            practical_hours=2,
            level_number=3,
            semester_number=2,
            pre_request=cls.prereq,
        )
        CourseOffering.objects.create(
            course=cls.course,
            study_plan=cls.plan,
            academic_level=cls.lvl3_s2,
            semester_number=2,
        )
        cls.other_course = Course.objects.create(
            course_code="IT1111",
            arabic_name="مقرر آخر",
            english_name="Other Course",
            lecture_hours=2,
        )
        for p_code, dom in (
            ("A1", "A"),
            ("A2", "A"),
            ("B1", "B"),
            ("B2", "B"),
            ("C1", "C"),
            ("C2", "C"),
            ("D1", "D"),
            ("D2", "D"),
        ):
            pilo = ProgramPILOs.objects.create(
                academic_program_id=cls.program,
                plo_code=p_code,
                pilos_type=dom,
                pilos_text=f"Sample PILO {p_code}",
            )
            CurriculumMap.objects.create(
                academic_program=cls.program,
                study_plan=cls.plan,
                course=cls.course,
                pilo=pilo,
                level=CurriculumMap.Level.MASTERED,
            )

        for name in (
            "Lectures",
            "Dialogue and discussion",
            "Presentations",
            "Self-learning",
            "Brain Storm",
            "Exercises and problems solving",
            "Training at computer labs",
            "Group or Individual projects",
        ):
            TeachingStrategy.objects.create(
                academic_program_id=cls.program,
                teaching_strategy_name=name,
            )
        for name in (
            "Midterm tests",
            "Final exam",
            "Home Work",
            "Quizzes",
            "Reports and projects evaluation.",
            "Interviews and evaluating the presentation",
            "Oral discussion.",
        ):
            AssessmentStrategy.objects.create(
                academic_program_id=cls.program,
                assessment_strategy_name=name,
            )

        cls.admin_user = User.objects.create_superuser("cs_admin", "admin@yu.edu", "Pass@12345")
        cls.rev_user = User.objects.create_user("cs_rev", "rev@yu.edu", "Pass@12345")
        cls.rev_staff = AcademicStaff.objects.create(
            user=cls.rev_user,
            full_name="د. عبدالحميد عبدالكريم علي اليدومي",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=cls.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        cls.unauth_inst_user = User.objects.create_user("cs_inst_other", "other@yu.edu", "Pass@12345")
        cls.unauth_inst = AcademicStaff.objects.create(
            user=cls.unauth_inst_user,
            full_name="د. مدرس مقرر آخر",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=cls.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        cls.unauth_inst.assigned_courses.add(cls.other_course)

        call_command("seed_integrative_programming_spec", stdout=io.StringIO())
        cls.spec = CourseSpecification.objects.get(course_id=cls.course, version_number=1)

    def test_seed_command_completeness_and_idempotency(self):
        # إعادة التشغيل للتأكد من عدم تكرار أي سجلات
        call_command("seed_integrative_programming_spec", stdout=io.StringIO())

        self.assertEqual(CourseSpecification.objects.filter(course_id=self.course).count(), 1)
        self.assertEqual(self.spec.status, ApprovalStatus.APPROVED)
        self.assertEqual(self.spec.prepared_by_display, "Dr. Gameil Saad Hamzh")
        self.assertEqual(self.spec.reviewed_by, self.rev_staff)
        self.assertEqual(self.spec.language_of_teaching, "English/Arabic")
        self.assertEqual(self.spec.teaching_location, "Main u building")
        self.assertEqual(
            self.spec.approved_by_list,
            ["Department council", "Faculty council", "University council"],
        )

        self.assertEqual(CourseOutcomes.objects.filter(course_id=self.course).count(), 11)
        self.assertEqual(TheoreticalTopic.objects.filter(course_id=self.course).count(), 11)
        self.assertEqual(SubTopic.objects.filter(theoretical_topic_id__course_id=self.course).count(), 34)
        self.assertEqual(PracticalTask.objects.filter(course_id=self.course).count(), 8)
        self.assertEqual(ActivitiesAndAssessmentMethod.objects.filter(course_id=self.course).count(), 5)
        self.assertEqual(LearningResource.objects.filter(course_id=self.course).count(), 7)
        self.assertEqual(CoursePolicy.objects.filter(course_id=self.course).count(), 7)
        self.assertEqual(validate_course_specification(self.spec), [])

    def test_context_builder_grouping_and_totals(self):
        ctx = build_course_specification_context(self.spec, lang="en", mode="all", include_attainment=False)
        self.assertEqual(ctx["total_topic_weeks"], 16)
        self.assertEqual(ctx["total_topic_hours"], 32)
        self.assertEqual(ctx["total_task_weeks"], 14)
        self.assertEqual(ctx["total_task_hours"], 28)
        self.assertEqual(ctx["total_marks"], "100")
        self.assertEqual(ctx["total_pct"], "100")
        self.assertEqual(len(ctx["cilo_domain_groups"]), 4)
        self.assertEqual(len(ctx["cilo_alignment_groups"]), 4)
        self.assertEqual(len(ctx["course_teaching_strategies"]), 8)
        self.assertEqual(len(ctx["course_assessment_strategies"]), 7)
        self.assertEqual(len(ctx["required_textbooks"]), 2)
        self.assertEqual(len(ctx["recommended_readings"]), 2)
        self.assertEqual(len(ctx["electronic_resources"]), 3)
        self.assertTrue(
            ctx["electronic_resources"][0].resource_url.startswith("https://www.enterpriseintegrationpatterns.com")
        )
        # التحقق من إزالة تكرار a2 في الموضوع 3 والمهمة 1
        topic3 = next(t for t in ctx["topics"] if t.topic_order == 3)
        self.assertEqual(topic3.cilo_codes, "a2, d1, d2")
        task1 = next(pt for pt in ctx["practical_tasks"] if pt.task_order == 1)
        self.assertEqual(task1.cilo_codes, "a2, d1, d2")

    def test_views_modes_languages_and_rbac(self):
        url = reverse("print_course_specification", args=[self.spec.pk])
        # غير مسجل -> إعادة توجيه لتسجيل الدخول
        self.assertEqual(Client().get(url).status_code, 302)

        # أستاذ غير مسند له المقرر -> 403
        c_unauth = Client()
        c_unauth.force_login(self.unauth_inst_user)
        self.assertEqual(c_unauth.get(url).status_code, 403)
        self.assertEqual(
            c_unauth.get(reverse("export_course_specification", args=[self.spec.pk])).status_code,
            403,
        )

        # المدير: جميع الأوضاع واللغتين
        c_admin = Client()
        c_admin.force_login(self.admin_user)
        for mode in ("all", "spec", "plan"):
            for lang in ("ar", "en"):
                resp = c_admin.get(f"{url}?mode={mode}&lang={lang}")
                self.assertEqual(resp.status_code, 200, f"Failed for mode={mode}, lang={lang}")
                body = resp.content.decode("utf-8")
                self.assertIn("IT3225", body)
                self.assertIn("Integrative Programming", body)
                self.assertNotIn("RequiredTextbook.", body)
                if lang == "en":
                    self.assertIn('dir="ltr"', body)
                else:
                    self.assertIn('dir="rtl"', body)
                if mode in ("all", "spec"):
                    self.assertIn("Enterprise Integration Patterns", body)
                    self.assertIn("Class Attendance", body)
                # التأكد من حذف جدول عضو هيئة التدريس والساعات المكتبية نهائياً
                self.assertNotIn("الساعات المكتبية", body)
                self.assertNotIn("Office Hours", body)
                self.assertNotIn("Faculty Member Responsible for the Course", body)
                self.assertNotIn(">SAT<", body)
                self.assertNotIn(">THU<", body)

        # التحقق من أزرار لوحة الإدارة
        self.assertEqual(
            c_admin.get(reverse("admin:course_specs_coursespecification_changelist")).status_code,
            200,
        )
        self.assertEqual(
            c_admin.get(
                reverse("admin:course_specs_coursespecification_change", args=[self.spec.pk])
            ).status_code,
            200,
        )

    def test_docx_export_all_modes(self):
        c_admin = Client()
        c_admin.force_login(self.admin_user)
        for mode in ("all", "spec", "plan"):
            resp = c_admin.get(
                f"{reverse('export_course_specification', args=[self.spec.pk])}?mode={mode}"
            )
            self.assertEqual(resp.status_code, 200)
            self.assertIn("wordprocessingml", resp["Content-Type"])
            parsed = docx.Document(io.BytesIO(resp.content))
            all_text = "\n".join(
                [p.text for p in parsed.paragraphs]
                + [cell.text for tbl in parsed.tables for row in tbl.rows for cell in row.cells]
            )
            self.assertIn("IT3225", all_text)
            self.assertIn("Integrative Programming", all_text)
            self.assertIn("Homework & Quizzes", all_text)
            self.assertIn("Class Attendance", all_text)
            self.assertNotIn("الساعات المكتبية", all_text)
            self.assertNotIn("Office Hours", all_text)
            self.assertNotIn("Faculty Member Responsible for the Course", all_text)
            if mode in ("all", "spec"):
                self.assertIn("Dr. Gameil Saad Hamzh", all_text)
        # استدعاء مباشر للدالة
        buf = generate_course_specification_docx(spec_id=self.spec.pk, mode="spec")
        self.assertGreater(len(buf.getvalue()), 1000)

    def test_course_specs_portal_dashboard_only_described_and_navbar(self):
        dash_url = reverse("course_specs:dashboard")
        # غير مسجل -> إعادة توجيه لتسجيل الدخول
        self.assertEqual(Client().get(dash_url).status_code, 302)

        # المدير يرى المقررات التي لها توصيف فقط (IT3225 فقط في البطاقات، بدون IT1111 أو IT2223)
        c_admin = Client()
        c_admin.force_login(self.admin_user)
        resp = c_admin.get(dash_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            [item["course"].course_code for item in resp.context["course_cards"]],
            ["IT3225"],
        )
        body = resp.content.decode("utf-8")
        self.assertIn("توصيف المقررات", body)
        self.assertIn("IT3225", body)
        self.assertIn(reverse("course_specs:course_workspace", args=[self.spec.pk]), body)
        self.assertIn(reverse("course_specs:create_spec"), body)

        # الفلاتر
        resp_app = c_admin.get(f"{dash_url}?spec_status=approved")
        self.assertEqual(len(resp_app.context["course_cards"]), 1)
        resp_draft = c_admin.get(f"{dash_url}?spec_status=draft")
        self.assertEqual(len(resp_draft.context["course_cards"]), 0)

        # أستاذ المقرر الآخر لا يرى IT3225 خارج نطاقه ولا يرى مقرراً بلا توصيف
        c_other = Client()
        c_other.force_login(self.unauth_inst_user)
        resp_other = c_other.get(dash_url)
        self.assertEqual(resp_other.status_code, 200)
        self.assertEqual(resp_other.context["course_cards"], [])

    def test_in_portal_create_auto_pull_workspace_tabs_and_crud(self):
        c_admin = Client()
        c_admin.force_login(self.admin_user)

        # إضافة خلايا خريطة منهج للمتطلب السابق IT2223 لاختبار الاستدعاء والاختيار
        pilo_a1 = ProgramPILOs.objects.get(academic_program_id=self.program, plo_code="A1")
        pilo_b1 = ProgramPILOs.objects.get(academic_program_id=self.program, plo_code="B1")
        CurriculumMap.objects.create(
            academic_program=self.program,
            study_plan=self.plan,
            course=self.prereq,
            pilo=pilo_a1,
            level=CurriculumMap.Level.INTRODUCTORY,
        )
        CurriculumMap.objects.create(
            academic_program=self.program,
            study_plan=self.plan,
            course=self.prereq,
            pilo=pilo_b1,
            level=CurriculumMap.Level.MASTERED,
        )

        # 1. التحقق من وضع «بدون استدعاء من توصيف آخر»: جميع البيانات موجودة كاملة وغير مشيّك عليها
        create_url = reverse("course_specs:create_spec")
        get_no_src = c_admin.get(f"{create_url}?course_id={self.prereq.pk}&source_spec=")
        self.assertEqual(get_no_src.status_code, 200)
        self.assertIsNone(get_no_src.context["source_spec"])
        preview_none = get_no_src.context["preview"]
        self.assertEqual(len(preview_none["pilo_choices"]), 8)
        self.assertFalse(any(x["default_checked"] for x in preview_none["pilo_choices"]))
        self.assertEqual(len(preview_none["teaching_choices"]), 8)
        self.assertFalse(any(x["checked"] for x in preview_none["teaching_choices"]))
        self.assertEqual(len(preview_none["assessment_choices"]), 7)
        self.assertFalse(any(x["checked"] for x in preview_none["assessment_choices"]))
        cat_none = preview_none["catalog"]
        self.assertEqual(len(cat_none["topics"]), 11)
        self.assertEqual(len(cat_none["tasks"]), 8)
        self.assertEqual(len(cat_none["assessments"]), 5)
        self.assertEqual(len(cat_none["resources"]), 7)
        self.assertEqual(len(cat_none["policies"]), 7)
        self.assertFalse(any(x["checked"] for x in cat_none["topics"]))
        self.assertFalse(any(x["checked"] for x in cat_none["tasks"]))
        self.assertFalse(any(x["checked"] for x in cat_none["assessments"]))
        self.assertFalse(any(x["checked"] for x in cat_none["resources"]))
        self.assertFalse(any(x["checked"] for x in cat_none["policies"]))

        # والتحقق من صفحة GET عند اختيار توصيف مرجعي واستدعاء كافة البيانات للاختيار
        get_create = c_admin.get(f"{create_url}?course_id={self.prereq.pk}&source_spec={self.spec.pk}")
        self.assertEqual(get_create.status_code, 200)
        self.assertEqual(get_create.context["source_spec"].pk, self.spec.pk)
        self.assertContains(get_create, "IT2223")
        self.assertContains(get_create, "A1")
        self.assertContains(get_create, "Lectures")
        self.assertContains(get_create, "Midterm tests")
        self.assertContains(get_create, "Class Attendance")
        self.assertContains(get_create, "Homework &amp; Quizzes")
        self.assertContains(get_create, "Enterprise Integration Patterns")
        self.assertContains(get_create, "Introduction to Integrative Programming")

        ts_lectures = TeachingStrategy.objects.get(
            academic_program_id=self.program, teaching_strategy_name="Lectures"
        )
        ts_brain = TeachingStrategy.objects.get(
            academic_program_id=self.program, teaching_strategy_name="Brain Storm"
        )
        as_mid = AssessmentStrategy.objects.get(
            academic_program_id=self.program, assessment_strategy_name="Midterm tests"
        )
        sel_topics = list(
            TheoreticalTopic.objects.filter(course_id=self.course)
            .order_by("topic_order")
            .values_list("pk", flat=True)[:2]
        )
        sel_tasks = list(
            PracticalTask.objects.filter(course_id=self.course)
            .order_by("task_order")
            .values_list("pk", flat=True)[:2]
        )
        sel_policies = list(
            CoursePolicy.objects.filter(course_id=self.course).values_list("pk", flat=True)[:3]
        )
        sel_assessments = list(
            ActivitiesAndAssessmentMethod.objects.filter(course_id=self.course).values_list("pk", flat=True)[:2]
        )
        sel_resources = list(
            LearningResource.objects.filter(course_id=self.course).values_list("pk", flat=True)[:1]
        )

        # إنشاء توصيف IT2223 مع اختيار محدد عبر خانات الاختيار (selection_mode=1)
        create_resp = c_admin.post(
            create_url,
            {
                "course_id": self.prereq.pk,
                "selection_mode": "1",
                "has_strategy_pickers": "1",
                "academic_year": "2025/2026",
                "language_of_teaching": "English/Arabic",
                "teaching_location": "Main Building",
                "prepared_by_name": "د. أستاذ التجربة",
                "pilo_ids": [pilo_a1.pk],
                "teaching_strategy_ids": [ts_lectures.pk],
                "assessment_strategy_ids": [as_mid.pk],
                "topic_ids": sel_topics,
                "task_ids": sel_tasks,
                "policy_ids": sel_policies,
                "assessment_activity_ids": sel_assessments,
                "resource_ids": sel_resources,
            },
        )
        new_spec = CourseSpecification.objects.get(course_id=self.prereq)
        self.assertRedirects(
            create_resp,
            f"{reverse('course_specs:course_workspace', args=[new_spec.pk])}?tab=outcomes",
        )
        self.assertEqual(new_spec.status, ApprovalStatus.DRAFT)
        self.assertEqual(new_spec.prepared_by_name, "د. أستاذ التجربة")
        self.assertEqual(CourseOutcomes.objects.filter(course_id=self.prereq).count(), 1)
        cilo_1 = CourseOutcomes.objects.get(course_id=self.prereq)
        self.assertEqual(list(cilo_1.teaching_strategy_id.values_list("pk", flat=True)), [ts_lectures.pk])
        self.assertEqual(list(cilo_1.assessment_strategy_id.values_list("pk", flat=True)), [as_mid.pk])
        self.assertEqual(TheoreticalTopic.objects.filter(course_id=self.prereq).count(), 2)
        self.assertGreater(
            SubTopic.objects.filter(theoretical_topic_id__course_id=self.prereq).count(), 0
        )
        self.assertEqual(PracticalTask.objects.filter(course_id=self.prereq).count(), 2)
        self.assertEqual(CoursePolicy.objects.filter(course_id=self.prereq).count(), 3)
        self.assertEqual(ActivitiesAndAssessmentMethod.objects.filter(course_id=self.prereq).count(), 2)
        self.assertEqual(LearningResource.objects.filter(course_id=self.prereq).count(), 1)

        # اختبار زر استدعاء جميع مخرجات البرنامج الناقصة (8 كاملة) من التبويب 2
        ws_url = reverse("course_specs:course_workspace", args=[new_spec.pk])
        c_admin.post(f"{ws_url}?tab=outcomes", {"action": "pull_cilos", "include_all": "1"})
        self.assertEqual(CourseOutcomes.objects.filter(course_id=self.prereq).count(), 8)

        # اختبار استيراد محتوى إضافي من داخل التبويب 3 مع منع تكرار المواضيع المضافة مسبقاً
        extra_topic_id = (
            TheoreticalTopic.objects.filter(course_id=self.course)
            .exclude(pk__in=sel_topics)
            .order_by("topic_order")
            .values_list("pk", flat=True)
            .first()
        )
        r_imp = c_admin.post(
            f"{ws_url}?tab=content",
            {
                "action": "import_content_items",
                "topic_ids": [sel_topics[0], extra_topic_id],
            },
        )
        self.assertEqual(r_imp.status_code, 302)
        self.assertEqual(TheoreticalTopic.objects.filter(course_id=self.prereq).count(), 3)

        # الآن يظهر IT2223 في القائمة لأنه أصبح له توصيف (وIT1111 لا يظهر)
        dash_resp = c_admin.get(reverse("course_specs:dashboard"))
        codes = [item["course"].course_code for item in dash_resp.context["course_cards"]]
        self.assertEqual(set(codes), {"IT3225", "IT2223"})
        self.assertNotIn("IT1111", codes)

        # 2. فتح التبويبات الأربعة والتحقق من المسار والمصفوفات وخلو الصفحات من الساعات المكتبية
        for tab in ("identity", "outcomes", "content", "documents"):
            r = c_admin.get(f"{ws_url}?tab={tab}")
            self.assertEqual(r.status_code, 200, f"Failed tab={tab}")
            self.assertContains(r, "توصيف المقررات")
            self.assertContains(r, "IT2223")
            self.assertNotContains(r, "الساعات المكتبية")
            self.assertNotContains(r, "Office Hours")
            if tab == "outcomes":
                self.assertContains(r, "aq-cilo-pilo-matrix")
                self.assertContains(r, "aq-cilo-strategies-wrap")
            if tab == "content":
                self.assertContains(r, "aq-import-catalog-panel")

        # 3. تعديل البيانات وإضافة موضوع ومهمة ومرجع وتحديث مخرج من داخل البوابة
        self.assertEqual(
            c_admin.post(
                f"{ws_url}?tab=identity",
                {
                    "action": "save_identity",
                    "academic_year": "2025/2026",
                    "language_of_teaching": "Arabic/English",
                    "teaching_location": "Lab 1",
                    "prepared_by_name": "د. أستاذ محدّث",
                    "general_description": "وصف مخصص لمقرر البرمجة الهدفية",
                    "oh_SAT": "10-12",
                },
            ).status_code,
            302,
        )
        new_spec.refresh_from_db()
        self.assertEqual(new_spec.teaching_location, "Lab 1")
        self.assertFalse(new_spec.office_hours_schedule)

        self.assertEqual(
            c_admin.post(
                f"{ws_url}?tab=outcomes",
                {
                    "action": "update_cilo",
                    "item_id": cilo_1.pk,
                    "learning_outcome_code": "a1",
                    "cilo_domain": "A",
                    "learning_outcome_text": "Define OOP concepts clearly.",
                    "pilo_id": pilo_a1.pk,
                    "student_percentage": "75",
                    "grade_percentage": "55",
                },
            ).status_code,
            302,
        )
        cilo_1.refresh_from_db()
        self.assertEqual(cilo_1.learning_outcome_text, "Define OOP concepts clearly.")

        self.assertEqual(
            c_admin.post(
                f"{ws_url}?tab=content",
                {
                    "action": "add_topic",
                    "topic_units": "Classes and Objects",
                    "number_of_weeks": "2",
                    "contact_hours": "4",
                },
            ).status_code,
            302,
        )
        topic = TheoreticalTopic.objects.get(course_id=self.prereq, topic_units="Classes and Objects")

        self.assertEqual(
            c_admin.post(
                f"{ws_url}?tab=content",
                {
                    "action": "add_task",
                    "task_description": "Lab 1\nCreate sample class",
                    "number_of_weeks": "1",
                    "contact_hours": "2",
                },
            ).status_code,
            302,
        )
        task = PracticalTask.objects.get(course_id=self.prereq, task_description="Lab 1\nCreate sample class")
        act = ActivitiesAndAssessmentMethod.objects.filter(course_id=self.prereq).first()

        # التحقق من ظهور مصفوفة تغطية المحتوى × CILOs في التبويب 3
        r_content = c_admin.get(f"{ws_url}?tab=content")
        self.assertContains(r_content, "aq-cilo-content-matrix")

        # 4. اختبار نقاط الحفظ الفوري للمصفوفات (AJAX JSON) + الصلاحيات
        import json as _json

        url_cp = reverse("course_specs:api_toggle_cilo_pilo", args=[new_spec.pk])
        url_st = reverse("course_specs:api_toggle_cilo_strategy", args=[new_spec.pk])
        url_lk = reverse("course_specs:api_toggle_cilo_link", args=[new_spec.pk])

        # تبديل PILO من A1 إلى B1 ثم إزالته
        r_cp1 = c_admin.post(
            url_cp,
            _json.dumps({"cilo_id": cilo_1.pk, "pilo_id": pilo_b1.pk}),
            content_type="application/json",
        )
        self.assertEqual(r_cp1.status_code, 200)
        self.assertEqual(r_cp1.json()["selected_pilo_id"], pilo_b1.pk)
        cilo_1.refresh_from_db()
        self.assertEqual(cilo_1.pilo_id, pilo_b1.pk)

        r_cp2 = c_admin.post(
            url_cp,
            _json.dumps({"cilo_id": cilo_1.pk, "pilo_id": pilo_b1.pk}),
            content_type="application/json",
        )
        self.assertEqual(r_cp2.status_code, 200)
        self.assertIsNone(r_cp2.json()["selected_pilo_id"])

        # ربط وفك ربط استراتيجية تدريس (Brain Storm)
        r_st1 = c_admin.post(
            url_st,
            _json.dumps({"cilo_id": cilo_1.pk, "kind": "teaching", "strategy_id": ts_brain.pk}),
            content_type="application/json",
        )
        self.assertTrue(r_st1.json()["checked"])
        self.assertTrue(cilo_1.teaching_strategy_id.filter(pk=ts_brain.pk).exists())
        r_st2 = c_admin.post(
            url_st,
            _json.dumps({"cilo_id": cilo_1.pk, "kind": "teaching", "strategy_id": ts_brain.pk}),
            content_type="application/json",
        )
        self.assertFalse(r_st2.json()["checked"])

        # ربط topic و task (مع مزامنة نص task.cilos) و assessment
        r_lk_t = c_admin.post(
            url_lk,
            _json.dumps({"kind": "topic", "target_id": topic.pk, "cilo_id": cilo_1.pk}),
            content_type="application/json",
        )
        self.assertTrue(r_lk_t.json()["checked"])
        self.assertTrue(cilo_1.theoretical_topic_id.filter(pk=topic.pk).exists())

        r_lk_pt = c_admin.post(
            url_lk,
            _json.dumps({"kind": "task", "target_id": task.pk, "cilo_id": cilo_1.pk}),
            content_type="application/json",
        )
        self.assertTrue(r_lk_pt.json()["checked"])
        task.refresh_from_db()
        self.assertEqual(task.cilos, "a1")

        # نشاط التقييم المستورد رُبط تلقائياً بـ a1 المطابق؛ أول toggle يفكه والثاني يعيد ربطه
        self.assertTrue(cilo_1.activities_assessment_id.filter(pk=act.pk).exists())
        r_lk_a = c_admin.post(
            url_lk,
            _json.dumps({"kind": "assessment", "target_id": act.pk, "cilo_id": cilo_1.pk}),
            content_type="application/json",
        )
        self.assertFalse(r_lk_a.json()["checked"])
        r_lk_a2 = c_admin.post(
            url_lk,
            _json.dumps({"kind": "assessment", "target_id": act.pk, "cilo_id": cilo_1.pk}),
            content_type="application/json",
        )
        self.assertTrue(r_lk_a2.json()["checked"])

        # التحقق من رفض التعديل (403) لأستاذ غير مخول وعلى وثيقة معتمدة مقفلة
        c_unauth = Client()
        c_unauth.force_login(self.unauth_inst_user)
        self.assertEqual(
            c_unauth.post(
                url_cp,
                _json.dumps({"cilo_id": cilo_1.pk, "pilo_id": pilo_a1.pk}),
                content_type="application/json",
            ).status_code,
            403,
        )
        self.assertEqual(
            c_admin.post(
                reverse("course_specs:api_toggle_cilo_pilo", args=[self.spec.pk]),
                _json.dumps({"cilo_id": 1, "pilo_id": pilo_a1.pk}),
                content_type="application/json",
            ).status_code,
            403,
        )

        self.assertEqual(
            c_admin.post(
                f"{ws_url}?tab=content",
                {
                    "action": "add_resource",
                    "source_type": LearningResource.SourcesTypes.ONE,
                    "resource_title": "OOP Textbook",
                    "resource_details": "Test details",
                },
            ).status_code,
            302,
        )
        self.assertEqual(LearningResource.objects.filter(course_id=self.prereq).count(), 2)

        # 5. حذف جميع أنشطة التقييم مؤقتاً للتأكد من أن لوحة /course-specs/ لا تنهار عند 0 درجة
        empty_spec = CourseSpecification.objects.create(
            course_id=self.other_course,
            version_number=1,
            status=ApprovalStatus.DRAFT,
            is_active=True,
        )
        r_empty_dash = c_admin.get(reverse("course_specs:dashboard"))
        self.assertEqual(r_empty_dash.status_code, 200)
        self.assertContains(r_empty_dash, "0 درجة")
        empty_spec.delete()

        # 6. حذف المسودة من داخل البوابة يعيد إخفاء المقرر من القائمة الرئيسية
        del_resp = c_admin.post(reverse("course_specs:delete_draft_spec", args=[new_spec.pk]))
        self.assertRedirects(del_resp, reverse("course_specs:dashboard"))
        self.assertFalse(CourseSpecification.objects.filter(pk=new_spec.pk).exists())
