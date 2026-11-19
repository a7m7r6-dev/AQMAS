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
from app2.models import MappingPILOsWithCourse, ProgramSpecification
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    InstitutionProfile,
    ProgramReviewNote,
    WorkflowNotification,
)

User = get_user_model()


class FourActorsWorkflowAndNotificationsTests(TestCase):
    """اختبارات شاملة لسير العمل الصارم للأدوار الأربعة ونظام الإشعارات والملاحظات على app1 و app2."""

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

        # بناء حد أدنى مستوفٍ لبوابة التحقق (أهداف، مخرجات، مقرر، خطة، خريطة منهج بمستوى A)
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
        self.pilo = self.pilos[0]

        self.plan = StudyPlan.objects.create(
            academic_program_id=self.program,
            study_name="خطة 2025",
            start_year=2025,
            program_specification=self.spec,
            is_active=True,
        )
        self.level1 = AcademicLevel.objects.create(
            level_code="L1", level_number="1", academic_year_name="السنة الأولى", semester_number="1"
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
        for pilo_obj in self.pilos:
            MappingPILOsWithCourse.objects.create(
                course=self.course,
                pilo=pilo_obj,
                level=MappingPILOsWithCourse.Level.ADVANCED,
            )

        # إنشاء الفاعلين الأربعة
        self.manager_user = User.objects.create_user("mgr", "mgr@test.local", "Pass12345")
        self.manager = AcademicStaff.objects.create(
            user=self.manager_user,
            full_name="مدير الجودة",
            role=AcademicStaff.Role.QA_DEAN,
            academic_unit=self.univ,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.spec_user = User.objects.create_user("desc", "desc@test.local", "Pass12345")
        self.descriptor = AcademicStaff.objects.create(
            user=self.spec_user,
            full_name="موصّف البرنامج",
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        self.descriptor.assigned_programs.add(self.program)

        self.rev_user = User.objects.create_user("rev", "rev@test.local", "Pass12345")
        self.reviewer = AcademicStaff.objects.create(
            user=self.rev_user,
            full_name="المراجع الأكاديمي",
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            academic_unit=self.dept,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.qa_user = User.objects.create_user("qao", "qao@test.local", "Pass12345")
        self.qa_officer = AcademicStaff.objects.create(
            user=self.qa_user,
            full_name="ضابط الجودة",
            role=AcademicStaff.Role.QA_OFFICER,
            academic_unit=self.faculty,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )

        self.client = Client()

    def test_each_actor_lands_on_isolated_dashboard_with_own_layout(self):
        cases = [
            (self.manager_user, reverse("actor_qa_dean_home"), "بوابة مدير الجودة"),
            (self.spec_user, reverse("actor_specifier_home"), "البرامج الأكاديمية المسندة للتوصيف"),
            (self.rev_user, reverse("actor_hod_home"), "بوابة المراجع الأكاديمي"),
            (self.qa_user, reverse("actor_qa_officer_home"), "بوابة ضابط الجودة"),
        ]
        for user, expected_url, expected_text in cases:
            self.client.force_login(user)
            resp = self.client.get("/", follow=True)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.redirect_chain[-1][0], expected_url)
            self.assertContains(resp, expected_text)

        # تأكيد أن فتح workspace يعرض شريط الدور الصحيح وليس شريط الموصّف
        self.client.force_login(self.rev_user)
        r = self.client.get(reverse("program_workspace", args=[self.spec.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "بوابة المراجع الأكاديمي")

        self.client.force_login(self.qa_user)
        r = self.client.get(reverse("program_workspace", args=[self.spec.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "بوابة ضابط الجودة")

    def test_full_end_to_end_workflow_locks_and_notifications(self):
        ws_url = reverse("program_workspace", args=[self.spec.pk])

        # 1. الموصّف يرفع الوثيقة للمراجع
        self.client.force_login(self.spec_user)
        resp = self.client.post(
            ws_url,
            {"action": "submit_to_hod", "submit_notes": "الوثيقة جاهزة للمراجعة", "next_step": "6"},
        )
        self.assertEqual(resp.status_code, 302)
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_HOD)
        # وصول إشعار للمراجع
        self.assertTrue(
            WorkflowNotification.objects.filter(
                recipient=self.reviewer, category=WorkflowNotification.Category.SUBMISSION
            ).exists()
        )

        # 2. منع الموصّف من فك قفل الوثيقة المرفوعة أو تعديلها
        self.client.post(ws_url, {"action": "reopen_for_edit", "next_step": "1"})
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # 3. المراجع يُرجع الوثيقة للموصّف مع ملاحظات إلزامية
        self.client.force_login(self.rev_user)
        # محاولة الإرجاع بدون ملاحظات تُرفض
        self.client.post(
            reverse("actor_hod_home"),
            {"doc_type": "program", "doc_id": self.spec.pk, "decision": "return_by_hod", "review_notes": ""},
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # الإرجاع مع ملاحظة ينجح ويرسل إشعاراً للموصّف
        self.client.post(
            reverse("actor_hod_home"),
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "return_by_hod",
                "review_notes": "يرجى تدقيق صياغة الهدف الأول",
            },
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.RETURNED_BY_HOD)
        self.assertTrue(
            WorkflowNotification.objects.filter(
                recipient=self.descriptor, category=WorkflowNotification.Category.RETURNED
            ).exists()
        )

        # 4. الموصّف يرى صندوق الملاحظة الحمراء في لوحته وفي الوثيقة ويعيد الرفع
        self.client.force_login(self.spec_user)
        dash = self.client.get(reverse("actor_specifier_home"))
        self.assertContains(dash, "يرجى تدقيق صياغة الهدف الأول")
        ws_page = self.client.get(ws_url)
        self.assertContains(ws_page, "يرجى تدقيق صياغة الهدف الأول")

        self.client.post(ws_url, {"action": "submit_to_hod", "submit_notes": "تم التعديل المطلوب", "next_step": "6"})
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_HOD)

        # 5. المراجع يؤيد ويحيل إلى ضابط الجودة
        self.client.force_login(self.rev_user)
        self.client.post(
            ws_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "endorse_to_qa",
                "review_notes": "مستوفية وموصى باعتمادها",
            },
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_QA_OFFICER)
        self.assertTrue(
            WorkflowNotification.objects.filter(
                recipient=self.qa_officer, category=WorkflowNotification.Category.ENDORSEMENT
            ).exists()
        )

        # 6. مدير الجودة لا يملك صلاحية الاعتماد أو الإرجاع
        self.client.force_login(self.manager_user)
        self.client.post(
            ws_url,
            {"doc_type": "program", "doc_id": self.spec.pk, "decision": "final_approve", "review_notes": "محاولة"},
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.SUBMITTED_TO_QA_OFFICER)

        # 7. ضابط الجودة يعتمد نهائياً ويرسل إشعاراً للموصّف والمراجع والمدير
        self.client.force_login(self.qa_user)
        self.client.post(
            reverse("actor_qa_officer_home"),
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "final_approve",
                "review_notes": "معتمد نهائياً لـ 2025/2026",
            },
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.APPROVED)
        for member in (self.descriptor, self.reviewer, self.manager):
            self.assertTrue(
                WorkflowNotification.objects.filter(
                    recipient=member, category=WorkflowNotification.Category.APPROVED
                ).exists()
            )

        # 8. ضابط الجودة يملك إعادة الفتح للتحديث
        self.client.post(
            ws_url,
            {
                "doc_type": "program",
                "doc_id": self.spec.pk,
                "decision": "reopen_for_revision",
                "review_notes": "فتح لتحديث الخطة للعام القادم",
            },
        )
        self.spec.refresh_from_db()
        self.assertEqual(self.spec.status, ApprovalStatus.DRAFT)

    def test_direct_notes_and_notifications_center(self):
        ws_url = reverse("program_workspace", args=[self.spec.pk])

        # المراجع يكتب ملاحظة على خطوة 2 موجّهة للموصّف
        self.client.force_login(self.rev_user)
        resp = self.client.post(
            ws_url,
            {
                "action": "add_review_note",
                "section": ProgramReviewNote.SectionTag.STEP_2,
                "target_role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                "note_text": "يرجى إضافة مخرج معرفي ثانٍ في خطوة 2",
                "next_step": "2",
            },
        )
        self.assertEqual(resp.status_code, 302)
        note = ProgramReviewNote.objects.filter(program_spec=self.spec).first()
        self.assertIsNotNone(note)
        self.assertFalse(note.is_resolved)

        notif = WorkflowNotification.objects.filter(
            recipient=self.descriptor, category=WorkflowNotification.Category.NOTE
        ).first()
        self.assertIsNotNone(notif)
        self.assertFalse(notif.is_read)

        # الموصّف يفتح مركز الإشعارات ويقرأ الإشعار ثم يغلق الملاحظة كمعالجة
        self.client.force_login(self.spec_user)
        center = self.client.get(reverse("notifications_center"))
        self.assertEqual(center.status_code, 200)
        self.assertContains(center, "يرجى إضافة مخرج معرفي ثانٍ في خطوة 2")

        self.client.post(
            reverse("notifications_center"),
            {"action": "mark_read", "notification_id": notif.pk},
        )
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)

        self.client.post(
            ws_url,
            {"action": "toggle_note_resolved", "note_id": note.pk, "next_step": "2"},
        )
        note.refresh_from_db()
        self.assertTrue(note.is_resolved)

        # إرسال ملاحظة مباشرة من مركز الإشعارات من الموصّف إلى ضابط الجودة
        self.client.post(
            reverse("notifications_center"),
            {
                "action": "send_direct_note",
                "program_spec_id": self.spec.pk,
                "recipient_id": self.qa_officer.pk,
                "title": "استفسار حول الملحق 14",
                "message": "هل نعتمد توزيع الساعات المحدث؟",
            },
        )
        self.assertTrue(
            WorkflowNotification.objects.filter(
                recipient=self.qa_officer, sender=self.descriptor, title="استفسار حول الملحق 14"
            ).exists()
        )

    def test_validation_audit_gates_and_setup_four_actors_command(self):
        from django.core.management import call_command
        from core.services import audit_program_validation_gates

        # 1. فحص بوابات الجودة الـ 5 التفصيلية للوثيقة المستوفاة
        audit = audit_program_validation_gates(self.spec)
        self.assertEqual(audit["summary"]["total_gates"], 5)
        self.assertEqual(audit["summary"]["passed_count"], 5)
        self.assertTrue(audit["summary"]["is_all_passed"])
        self.assertEqual(audit["summary"]["completion_percent"], 100)

        # 2. فحص استجابة البوابة 2 عند حذف مخرج من أحد المجالات
        pilo_d = ProgramPILOs.objects.filter(academic_program_id=self.program, pilos_type="D").first()
        if pilo_d:
            pilo_d.delete()
            audit_after = audit_program_validation_gates(self.spec)
            self.assertFalse(audit_after["summary"]["is_all_passed"])
            gate2 = next(g for g in audit_after["gates"] if g["id"] == 2)
            self.assertFalse(gate2["passed"])
            self.assertTrue(any("المهارات العامة" in err for err in gate2["errors"]))

        # 3. فحص أمر إدارة تهيئة الفاعلين الأربعة setup_four_actors
        call_command("setup_four_actors", password="testpass12345")
        mgr_user = User.objects.get(username="manager")
        self.assertTrue(mgr_user.check_password("testpass12345"))
        self.assertEqual(mgr_user.academic_staff.role, AcademicStaff.Role.QA_DEAN)

        rev_user = User.objects.get(username="reviewer")
        self.assertEqual(rev_user.academic_staff.role, AcademicStaff.Role.HEAD_OF_DEPARTMENT)

        qa_user = User.objects.get(username="qa_officer")
        self.assertEqual(qa_user.academic_staff.role, AcademicStaff.Role.QA_OFFICER)

        spec_user = User.objects.get(username="specifier")
        self.assertEqual(spec_user.academic_staff.role, AcademicStaff.Role.PROGRAM_SPECIFIER)
        self.assertTrue(spec_user.academic_staff.assigned_programs.exists())
