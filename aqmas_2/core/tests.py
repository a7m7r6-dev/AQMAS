from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from academic_structure.models import (
    AcademicProgram,
    AcademicUnit,
)
from core.models import ApprovalStatus, InstitutionProfile
from core.services import audit_program_validation_gates
from program_specs.models import (
    CoursesLinking,
    Domain as SpecDomain,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
    ReferenceProgram,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecPILOsType,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)

User = get_user_model()


class AdminOnlyArchitectureTests(TestCase):
    """اختبارات واجهة Django Admin الرسمية الموحدة وبوابات التحقق المعزولة داخل program_specs."""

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
        )
        self.spec = ProgramSpecification.objects.create(
            academic_program_id=self.program,
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
            responsible_unit=self.dept.arabic_name,
            study_duration="4 سنوات",
            duration_semesters=8,
            target_credit_hours=Decimal("3.00"),
            academic_year="2025/2026",
            mission="رسالة البرنامج",
            introduction="مقدمة البرنامج",
            status=ApprovalStatus.DRAFT,
            is_active=True,
            version_number=1,
        )

        self.po = ObjectivesLinkingMapping.objects.create(
            program_specification_id=self.spec,
            objective_code="PO1",
            final_objective_version="إعداد خريجين مؤهلين لسوق العمل",
        )
        self.pilos = []
        for code, ptype, txt in [
            ("A1", SpecPILOsType.A, "يشرح أساسيات الحوسبة وتقنية المعلومات"),
            ("B1", SpecPILOsType.B, "يحلل المشكلات الحاسوبية بكفاءة"),
            ("C1", SpecPILOsType.C, "يطوّر الأنظمة والبرمجيات الحديثة"),
            ("D1", SpecPILOsType.D, "يعمل بفعالية ضمن فرق العمل المهنية"),
        ]:
            lol = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=self.spec,
                plo_code=code,
                pilos_type=ptype,
                final_version=txt,
            )
            self.po.learning_outcomes_linking_id.add(lol)
            self.pilos.append(lol)

        self.domain = SpecDomain.objects.create(
            program_specification=self.spec,
            domain_name="أساسيات تقنية المعلومات",
            theme_code="0",
        )
        self.course = CoursesLinking.objects.create(
            program_specification_id=self.spec,
            course_code="IT1101",
            final_course_name="مدخل إلى تقنية المعلومات",
            english_name="Intro to IT",
            lecture_hours=2,
            practical_hours=2,
            level_number=1,
            semester_number=1,
            domain_id=self.domain,
            order_in_domain=1,
        )
        for lol in self.pilos:
            MappingPILOsWithCourse.objects.create(
                courses_linking_id=self.course,
                learning_outcomes_linking_id=lol,
                level=MappingPILOsWithCourse.Level.ADVANCED,
            )

        SpecTeachingStrategy.objects.create(
            program_specification=self.spec, strategy_name="المحاضرات", order=1
        )
        SpecAssessmentStrategy.objects.create(
            program_specification=self.spec, strategy_name="الاختبارات", order=1
        )
        SpecProgramPolicy.objects.create(
            program_specification=self.spec, policy_title="سياسة الحضور", policy_text="75%", order=1
        )
        SpecFacilityRequired.objects.create(
            program_specification=self.spec, facility_type="مختبر", facility_name="معمل الحاسب", order=1
        )
        SpecProgramAssessment.objects.create(
            program_specification=self.spec, assessment_type="الطلبة", sample="100%", instruments_used="استبيان", order=1
        )
        SpecGradingScale.objects.create(
            program_specification=self.spec, grade_ar="راسب", grade_en="F", min_score=0, max_score=Decimal("49.99"), is_passing=False, order=1
        )
        SpecGradingScale.objects.create(
            program_specification=self.spec, grade_ar="ممتاز", grade_en="A", min_score=50, max_score=100, is_passing=True, order=2
        )
        ReferenceProgram.objects.create(
            program_specification_id=self.spec,
            reference_type="programs",
            university_name="جامعة مرجعية",
            program_name="IT Ref",
        )

        self.admin_user = User.objects.create_superuser(
            "admin", "admin@test.local", "Pass12345"
        )
        self.client = Client()

    def test_root_redirects_to_official_django_admin_without_permission_tables(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("program_specs:dashboard"))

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
        self.assertNotContains(admin_resp, "WorkflowAuditLog")
        self.assertNotContains(admin_resp, "WorkflowNotification")

    def test_validation_audit_gates(self):
        audit = audit_program_validation_gates(self.spec)
        self.assertEqual(audit["summary"]["total_gates"], 5)
        self.assertEqual(audit["summary"]["passed_count"], 5)
        self.assertTrue(audit["summary"]["is_all_passed"])

    def test_empty_ministry_logo_omitted_without_blank_gap_in_docs(self):
        import io
        import docx as py_docx
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.context_processors import get_ssot_context

        # بدون شعار دولة: لا يُرجع fallback ولا يترك فقرة فارغة في الهيدر أو القوالب
        ssot = get_ssot_context()
        self.assertFalse(ssot["has_ministry_logo"])
        self.assertEqual(ssot["ssot_calligraphy_b64"], "")

        self.client.force_login(self.admin_user)
        for url in (
            reverse("system_admin:dashboard") + "?tab=ssot",
            reverse("program_specs:spec_caqa_ar", args=[self.spec.pk]),
            reverse("program_specs:spec_caqa_en", args=[self.spec.pk]),
            reverse("print_program_specification", args=[self.spec.pk]),
            reverse("print_program_annexes", args=[self.spec.pk]) + "?annex=all",
            reverse("academic_structure:program_specification_ar_detail", args=[self.program.pk]),
            reverse("academic_structure:print_academic_program", args=[self.program.pk]),
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn("republic_calligraphy", resp.content.decode("utf-8"))

        docx_resp = self.client.get(reverse("program_specs:spec_export_docx", args=[self.spec.pk]))
        self.assertEqual(docx_resp.status_code, 200)
        d = py_docx.Document(io.BytesIO(docx_resp.content))
        center_cell = d.tables[0].rows[0].cells[1]
        p_pics = [sum(len(r._element.xpath(".//pic:pic")) for r in p.runs) for p in center_cell.paragraphs]
        self.assertEqual(p_pics, [1])

        # اختبار خيار حذف شعار الدولة من لوحة SSOT (/manage/?tab=ssot)
        png_1x1 = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc```\xf8\x0f\x00"
            b"\x01\x04\x01\x00\x18\xdd\x8d\xb1\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        self.inst.ministry_logo = SimpleUploadedFile("min_test.png", png_1x1, content_type="image/png")
        self.inst.save()
        self.assertTrue(get_ssot_context()["has_ministry_logo"])
        post_resp = self.client.post(
            reverse("system_admin:dashboard") + "?tab=ssot",
            {
                "action": "save_ssot",
                "tab": "ssot",
                "university_code": "UNIV_T",
                "university_name_ar": "جامعة الاختبار",
                "university_name_en": "Test University",
                "clear_ministry_logo": "1",
            },
        )
        self.assertEqual(post_resp.status_code, 302)
        self.inst.refresh_from_db()
        self.assertFalse(bool(self.inst.ministry_logo))
        self.assertEqual(get_ssot_context()["ssot_calligraphy_b64"], "")


class CentralizedGovernanceAndDeduplicationTests(TestCase):
    """
    اختبارات الحوكمة المركزية الموحّدة عبر سائر النظام وإزالة التكرارات:
    1. النطاق الصريح الصارم (Strict Explicit Scope) عبر التطبيقات الأربعة (App1..App4).
    2. مركزية الإسناد في /manage/?tab=staff وإلغاء الإسناد المكرر في tab=programs.
    3. إلغاء quick_add_staff واشتقاق prepared_by تلقائياً من preparation_team.
    4. حماية الجداول المُرحّلة للقراءة فقط في /admin/ وقصر دخول الإدارة على المدير.
    5. إزالة ProgramReviewNote وتوحيد الدوال المساعدة في core.academic_domain.
    """

    def setUp(self):
        from academic_structure.models import AcademicLevel, Course, CourseOffering, StudyPlan
        from assessments.models import AcademicTerm, AcademicYear, ExamModel
        from core.models import AcademicStaff
        from course_specs.models import ActivitiesAndAssessmentMethod, CourseSpecification

        self.univ = AcademicUnit.objects.create(
            code="UNIV_G",
            arabic_name="جامعة الحوكمة",
            english_name="Gov University",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
        )
        self.fac = AcademicUnit.objects.create(
            code="FAC_G",
            arabic_name="كلية الحاسبات",
            english_name="Computing Faculty",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=self.univ,
        )
        self.dept = AcademicUnit.objects.create(
            code="DEPT_G",
            arabic_name="قسم تقنية المعلومات",
            english_name="IT Dept",
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=self.fac,
        )
        InstitutionProfile.objects.create(
            root_university=self.univ,
            university_code="UNIV_G",
            university_name_ar="جامعة الحوكمة",
            university_name_en="Gov University",
            active_academic_year="2026/2027",
            is_initialized=True,
        )
        self.prog1 = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BS_IT_G",
            program_name="تقنية المعلومات",
            degree_awarded="بكالوريوس",
            duration_years=4,
        )
        self.prog2 = AcademicProgram.objects.create(
            academic_unit_id=self.dept,
            program_code="BS_CS_G",
            program_name="علوم الحاسوب",
            degree_awarded="بكالوريوس",
            duration_years=4,
        )
        self.spec1 = ProgramSpecification.objects.create(
            academic_program_id=self.prog1,
            version_number=1,
            academic_year="2026/2027",
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
            duration_semesters=8,
            mission="رسالة 1",
            introduction="مقدمة 1",
            status=ApprovalStatus.DRAFT,
            is_active=True,
        )
        self.spec2 = ProgramSpecification.objects.create(
            academic_program_id=self.prog2,
            version_number=1,
            academic_year="2026/2027",
            degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
            study_system=ProgramSpecification.StudySystems.SEMESTER,
            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
            duration_semesters=8,
            mission="رسالة 2",
            introduction="مقدمة 2",
            status=ApprovalStatus.DRAFT,
            is_active=True,
        )
        self.plan1 = StudyPlan.objects.create(
            academic_program_id=self.prog1,
            study_name="خطة تقنية المعلومات",
            start_year=2026,
            is_active=True,
        )
        self.c1 = Course.objects.create(
            course_code="IT1101G",
            arabic_name="برمجة 1",
            english_name="Programming 1",
            lecture_hours=2,
            practical_hours=2,
        )
        self.c2 = Course.objects.create(
            course_code="IT1202G",
            arabic_name="هياكل بيانات",
            english_name="Data Structures",
            lecture_hours=3,
        )
        lvl1_s1 = AcademicLevel.objects.create(
            level_code="L1-S1", level_number="1", semester_number="1", academic_year_name="الأولى", semester_name="الأول"
        )
        lvl1_s2 = AcademicLevel.objects.create(
            level_code="L1-S2", level_number="1", semester_number="2", academic_year_name="الأولى", semester_name="الثاني"
        )
        CourseOffering.objects.create(course=self.c1, study_plan=self.plan1, academic_level=lvl1_s1, semester_number=1)
        CourseOffering.objects.create(course=self.c2, study_plan=self.plan1, academic_level=lvl1_s2, semester_number=2)

        self.cs1 = CourseSpecification.objects.create(
            course_id=self.c1, version_number=1, academic_year="2026/2027", is_active=True
        )
        self.cs2 = CourseSpecification.objects.create(
            course_id=self.c2, version_number=1, academic_year="2026/2027", is_active=True
        )
        act1 = ActivitiesAndAssessmentMethod.objects.create(
            course_id=self.c1, course_specification=self.cs1, assessment_method_name="اختبار", mark=Decimal("50")
        )
        act2 = ActivitiesAndAssessmentMethod.objects.create(
            course_id=self.c2, course_specification=self.cs2, assessment_method_name="اختبار", mark=Decimal("50")
        )
        yr = AcademicYear.objects.create(year_title="2026/2027")
        term = AcademicTerm.objects.create(term_code="T1", term_name="الأول", term_type=AcademicTerm.TermType.TERM1)
        self.ass1 = ExamModel.objects.create(
            assessment_method=act1,
            academic_term=term,
            academic_year=yr,
            exam_title="نصفي برمجة 1",
            number_of_questions=4,
        )
        self.ass2 = ExamModel.objects.create(
            assessment_method=act2,
            academic_term=term,
            academic_year=yr,
            exam_title="نصفي هياكل بيانات",
            number_of_questions=4,
        )

        self.mgr_user = User.objects.create_superuser("gov_mgr", "mgr@gov.edu", "Pass@12345")

        self.spec_user = User.objects.create_user("gov_spec", "spec@gov.edu", "Pass@12345")
        self.spec_staff = AcademicStaff.objects.create(
            user=self.spec_user,
            full_name="د. موصّف مقيد",
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.rev_user = User.objects.create_user("gov_rev", "rev@gov.edu", "Pass@12345")
        self.rev_staff = AcademicStaff.objects.create(
            user=self.rev_user,
            full_name="أ.د. مراجع القسم",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.inst_user = User.objects.create_user("gov_inst", "inst@gov.edu", "Pass@12345")
        self.inst_staff = AcademicStaff.objects.create(
            user=self.inst_user,
            full_name="د. أستاذ مقرر",
            role=AcademicStaff.Role.COURSE_INSTRUCTOR,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        self.inst_staff.assigned_courses.add(self.c1)

    def test_strict_explicit_scope_across_all_four_apps(self):
        from core.permissions import (
            get_accessible_courses_qs,
            get_accessible_programs_qs,
            get_accessible_specs_qs,
        )

        # 1. الموصّف بدون assigned_programs محجوب 100% رغم ارتباطه بالقسم
        self.assertEqual(get_accessible_programs_qs(self.spec_user).count(), 0)
        self.assertEqual(get_accessible_specs_qs(self.spec_user).count(), 0)
        self.assertEqual(get_accessible_courses_qs(self.spec_user).count(), 0)

        c_spec = Client()
        c_spec.force_login(self.spec_user)
        self.assertEqual(c_spec.get(reverse("program_specs:wizard_step", args=[self.spec1.pk, 1])).status_code, 302)
        self.assertEqual(c_spec.get(reverse("print_course_specification", args=[self.cs1.pk])).status_code, 403)
        self.assertEqual(c_spec.get(reverse("attainment_report_course", args=[self.c1.pk])).status_code, 403)

        # 2. المراجع الأكاديمي: يرى برنامجي القسم افتراضياً، ثم عند تضييق assigned_programs يرى prog1 فقط
        self.assertEqual(set(get_accessible_programs_qs(self.rev_user).values_list("pk", flat=True)), {self.prog1.pk, self.prog2.pk})
        self.rev_staff.assigned_programs.add(self.prog1)
        self.assertEqual(list(get_accessible_programs_qs(self.rev_user)), [self.prog1])

        # 3. أستاذ المقرر: يرى مقرره المسند (c1) والبرنامج الحاضن (prog1) فقط عبر App1/App3/App4
        self.assertEqual(list(get_accessible_courses_qs(self.inst_user)), [self.c1])
        self.assertEqual(list(get_accessible_programs_qs(self.inst_user)), [self.prog1])

        c_inst = Client()
        c_inst.force_login(self.inst_user)
        # c1 مسموح في App3 و App4
        self.assertEqual(c_inst.get(reverse("print_course_specification", args=[self.cs1.pk])).status_code, 200)
        self.assertEqual(c_inst.get(reverse("export_course_specification", args=[self.cs1.pk])).status_code, 200)
        self.assertEqual(c_inst.get(reverse("assessments:exam_spec_setup", args=[self.ass1.pk])).status_code, 200)
        self.assertEqual(c_inst.get(reverse("attainment_report_course", args=[self.c1.pk])).status_code, 200)
        # c2 في نفس البرنامج غير مسند للأستاذ -> محجوب (إعادة توجيه في التقييم / 403 في التقارير)
        self.assertEqual(c_inst.get(reverse("print_course_specification", args=[self.cs2.pk])).status_code, 403)
        self.assertEqual(c_inst.get(reverse("export_course_specification", args=[self.cs2.pk])).status_code, 403)
        self.assertEqual(c_inst.get(reverse("assessments:exam_spec_setup", args=[self.ass2.pk])).status_code, 302)
        self.assertEqual(c_inst.get(reverse("attainment_report_course", args=[self.c2.pk])).status_code, 403)

    def test_centralized_assignment_in_manage_staff_tab_and_committee_ssot(self):
        from core.models import AcademicStaff, WorkflowNotification

        c_mgr = Client()
        c_mgr.force_login(self.mgr_user)

        # إسناد المقررات والبرامج من /manage/?tab=staff فقط مع إشعارات الإسناد
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=staff",
            {
                "action": "save_staff_user",
                "tab": "staff",
                "staff_id": str(self.spec_staff.pk),
                "username": self.spec_user.username,
                "full_name": self.spec_staff.full_name,
                "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "academic_unit_id": str(self.dept.pk),
                "sync_assigned_programs": "1",
                "assigned_program_ids": [str(self.prog1.pk)],
                "sync_assigned_courses": "1",
                "assigned_course_ids": [str(self.c2.pk)],
            },
        )
        self.assertEqual(list(self.spec_staff.assigned_programs.all()), [self.prog1])
        self.assertEqual(list(self.spec_staff.assigned_courses.all()), [self.c2])
        self.assertEqual(
            WorkflowNotification.objects.filter(
                recipient=self.spec_staff, category=WorkflowNotification.Category.ASSIGNMENT
            ).count(),
            2,
        )

        # تبويب البرامج لا يعدّل الإسناد
        c_mgr.post(
            f"{reverse('system_admin:dashboard')}?tab=programs",
            {
                "action": "assign_program_specifiers",
                "tab": "programs",
                "program_id": str(self.prog2.pk),
                "specifier_ids": [str(self.spec_staff.pk)],
            },
        )
        self.assertNotIn(self.prog2, self.spec_staff.assigned_programs.all())

        # خطوة 1: quick_add_staff لم يعد ينشئ AcademicStaff، وprepared_by يُشتق تلقائياً من preparation_team
        staff_before = AcademicStaff.objects.count()
        c_spec = Client()
        c_spec.force_login(self.spec_user)
        c_spec.post(
            reverse("program_specs:wizard_step", args=[self.spec1.pk, 1]),
            {"action": "quick_add_staff", "staff_full_name": "دخيل"},
        )
        self.assertEqual(AcademicStaff.objects.count(), staff_before)

        c_spec.post(
            reverse("program_specs:wizard_step", args=[self.spec1.pk, 1]),
            {
                "action": "save_identity",
                "academic_year": "2026/2027",
                "duration_semesters": "8",
                "mission": "رسالة محدثة",
                "introduction": "مقدمة محدثة",
                "preparation_team": [str(self.spec_staff.pk), str(self.rev_staff.pk)],
                "prepared_by": "نص مزوّر يجب تجاهله",
            },
        )
        self.spec1.refresh_from_db()
        self.assertNotIn("نص مزوّر", self.spec1.prepared_by or "")
        self.assertIn(self.spec_staff.full_name, self.spec1.prepared_by or "")
        self.assertIn(self.rev_staff.full_name, self.spec1.prepared_by or "")

    def test_readonly_promoted_admin_ensure_accounts_and_deduplication(self):
        from django.contrib import admin
        from django.core.management import call_command
        from django.test import RequestFactory
        from academic_structure.models import (
            Course,
            CourseOffering,
            ProgramObjective,
            ProgramPILOs,
            ProgramPolicy,
            StudyPlan,
        )
        from core import models as core_models
        from core.academic_domain import compute_course_credit_hours, parse_promising_jobs

        # 1. الجداول المُرحّلة في academic_structure مقفلة للقراءة فقط في Django Admin حتى للمدير
        req = RequestFactory().get("/admin/")
        req.user = self.mgr_user
        for model_cls in (
            ProgramObjective,
            ProgramPILOs,
            Course,
            StudyPlan,
            CourseOffering,
            ProgramPolicy,
        ):
            ma = admin.site._registry[model_cls]
            self.assertFalse(ma.has_add_permission(req), f"{model_cls.__name__} add must be False")
            self.assertFalse(ma.has_change_permission(req), f"{model_cls.__name__} change must be False")
            self.assertFalse(ma.has_delete_permission(req), f"{model_cls.__name__} delete must be False")

        # 2. ensure_role_accounts يجعل qa_officer بدون is_staff ويسند برامج الوحدة للموصّف
        call_command("ensure_role_accounts")
        qa_u = User.objects.get(username="qa_officer")
        spec_u = User.objects.get(username="specifier")
        self.assertFalse(qa_u.is_staff)
        self.assertTrue(spec_u.academic_staff.assigned_programs.exists())

        # 3. إزالة ProgramReviewNote وتوحيد الدوال في core.academic_domain
        self.assertFalse(hasattr(core_models, "ProgramReviewNote"))
        self.assertEqual(compute_course_credit_hours(2, 2, 0, 0), Decimal("3.00"))
        parsed = parse_promising_jobs("1. مطور نظم: بناء البرمجيات\n- محلل بيانات - تحليل الأعمال")
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0]["title"], "مطور نظم")

