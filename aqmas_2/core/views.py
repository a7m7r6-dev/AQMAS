import json
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from app1.models import (
    AcademicProgram, AcademicUnit, Course, CurriculumMap,
    GraduateAttribute, ProgramObjective, ProgramPILOs
)
from app2.models import ProgramSpecification
from app3.models import CourseOutcomes, CourseSpecification, TheoreticalTopic
from app4.models import Question, QuestionMark, SingleAssessment, Student
from core.models import AcademicStaff, ApprovalStatus, WorkflowAuditLog
from core.permissions import (
    get_actor_home_url_name,
    record_workflow_transition,
    role_required,
)
from core.services import (
    promote_program_specification,
    validate_assessment,
    validate_course_specification,
    validate_program_specification,
)


def root_entry_view(request):
    """
    نقطة الدخول الرئيسية للنظام (/):
    - غير المسجلين يتم توجيههم فوراً إلى شاشة تسجيل الدخول (/login/).
    - المسجلون يتم توجيههم حصرياً إلى بوابة دورهم الأكاديمي المعزولة.
    """
    if not request.user.is_authenticated:
        return redirect("aqmas_login")
    return redirect(get_actor_home_url_name(request.user))


def aqmas_login_view(request):
    """
    بوابة المصادقة الأكاديمية الموحدة (تسجيل الدخول وإنشاء الحساب بلمسة إبداعية).
    """
    if request.user.is_authenticated:
        return redirect(get_actor_home_url_name(request.user))

    User = get_user_model()
    error_message = None
    active_tab = request.GET.get("tab", "login")
    all_units = list(AcademicUnit.objects.all().order_by("order", "pk"))
    roles = [
        (AcademicStaff.Role.COURSE_INSTRUCTOR, "أستاذ مقرر"),
        (AcademicStaff.Role.PROGRAM_SPECIFIER, "موصّف برنامج"),
        (AcademicStaff.Role.HEAD_OF_DEPARTMENT, "رئيس قسم"),
        (AcademicStaff.Role.QA_OFFICER, "ضابط جودة"),
    ]

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "register":
            active_tab = "register"
            username = request.POST.get("username", "").strip()
            password = request.POST.get("password", "").strip()
            password_confirm = request.POST.get("password_confirm", "").strip()
            full_name = request.POST.get("full_name", "").strip()
            email = request.POST.get("email", "").strip()
            role = request.POST.get("role", "").strip()
            unit_id = request.POST.get("academic_unit")

            if not (username and password and password_confirm and full_name and role):
                error_message = "يرجى تعبئة كافة الحقول الإلزامية."
            elif password != password_confirm:
                error_message = "كلمتا المرور غير متطابقتين."
            elif len(password) < 6:
                error_message = "كلمة المرور يجب ألا تقل عن 6 خانات."
            elif User.objects.filter(username=username).exists():
                error_message = f"اسم المستخدم ({username}) مسجل مسبقاً، اختر اسماً آخر."
            else:
                unit_obj = AcademicUnit.objects.filter(pk=unit_id).first() if unit_id else None
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=username,
                        email=email or f"{username}@aqmas.edu.ye",
                        password=password,
                        first_name=full_name[:30],
                        last_name="",
                        is_active=True,
                    )
                    staff = AcademicStaff.objects.create(
                        user=user,
                        name=full_name,
                        full_name=full_name,
                        role=role,
                        academic_unit=unit_obj,
                        registration_status=AcademicStaff.RegistrationStatus.PENDING,
                        created_by=user,
                    )
                    record_workflow_transition(
                        doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                        doc_id=staff.id,
                        doc_title=f"طلب حساب: {staff.full_name} ({staff.get_role_display()})",
                        actor=staff,
                        from_status=ApprovalStatus.DRAFT,
                        to_status=ApprovalStatus.STAFF_PENDING,
                        action_label="تقديم طلب إنشاء الحساب",
                        notes=f"القسم/الكلية: {unit_obj.name if unit_obj else 'غير محدد'}",
                    )
                    messages.success(
                        request,
                        "تم إرسال طلب إنشاء الحساب بنجاح، وبانتظار موافقة صاحب الصلاحية.",
                    )
                    return redirect("aqmas_login")

        else:
            active_tab = "login"
            username = request.POST.get("username", "").strip()
            password = request.POST.get("password", "").strip()
            user = authenticate(request, username=username, password=password)
            if user is not None:
                staff = getattr(user, "academic_staff", None)
                if user.is_superuser:
                    if not staff:
                        staff, _ = AcademicStaff.objects.get_or_create(
                            user=user,
                            defaults={
                                "name": user.get_full_name() or user.username,
                                "full_name": user.get_full_name() or user.username,
                                "role": AcademicStaff.Role.QA_DEAN,
                                "registration_status": AcademicStaff.RegistrationStatus.APPROVED,
                            },
                        )
                    login(request, user)
                    return redirect(get_actor_home_url_name(user))
                elif staff:
                    if staff.registration_status == AcademicStaff.RegistrationStatus.PENDING:
                        error_message = "طلب إنشاء الحساب قيد المراجعة والموافقة من صاحب الصلاحية."
                    elif staff.registration_status == AcademicStaff.RegistrationStatus.REJECTED:
                        reason = staff.rejection_notes or "يرجى مراجعة إدارة القسم."
                        error_message = f"تم رفض طلب الحساب: {reason}"
                    else:
                        login(request, user)
                        return redirect(get_actor_home_url_name(user))
                else:
                    login(request, user)
                    return redirect(get_actor_home_url_name(user))
            else:
                error_message = "اسم المستخدم أو كلمة المرور غير صحيحة."

    return render(
        request,
        "core/login.html",
        {
            "error_message": error_message,
            "active_tab": active_tab,
            "all_units": all_units,
            "roles": roles,
        },
    )


def aqmas_logout_view(request):
    """تسجيل الخروج والعودة لشاشة الدخول الأكاديمي."""
    logout(request)
    return redirect("aqmas_login")


@login_required
def quality_portal_view(request):
    """
    دليل وثائق وتقارير الجامعة الشامل ومركز الاعتماد الأكاديمي:
    متاح لجميع الكوادر الأكاديمية المعتمدة للاطلاع على البرامج والمقررات والملاحق الـ 19،
    مع توجيه غير المعتمدين لصفحة متابعة حالة التسجيل.
    """
    staff = getattr(request.user, "academic_staff", None)
    if (
        staff
        and staff.registration_status != AcademicStaff.RegistrationStatus.APPROVED
        and not request.user.is_superuser
    ):
        return redirect("pending_registration_status")
    program_specs = list(
        ProgramSpecification.objects.select_related(
            "academic_program_id__academic_unit_id"
        ).order_by("pk")
    )
    course_specs = list(
        CourseSpecification.objects.select_related(
            "course_id", "instructor"
        ).order_by("course_id__course_code")
    )
    assessments = list(
        SingleAssessment.objects.select_related(
            "course_id", "academic_year_id", "academic_term_id", "professor_id"
        ).order_by("pk")
    )

    default_prog_spec = program_specs[0] if program_specs else None

    annex_cards = [
        {"id": "1", "code": "ملحق (1)", "title": "إرشادات الهيئات الدولية والجمعيات العلمية (ABET / ACM-IEEE IT 2008)"},
        {"id": "2", "code": "ملحق (2)", "title": "البرامج الأكاديمية المرجعية المقارنة (6 جامعات إقليمية ودولية)"},
        {"id": "3", "code": "ملحق (3)", "title": "مصفوفة مواءمة مخرجات تعلم البرنامج (PILOs) مع الجامعات الـ 6 المرجعية"},
        {"id": "4", "code": "ملحق (4)", "title": "مسح ومقارنة الساعات المعتمدة للبرامج المرجعية الـ 6 مع البرنامج الحالي"},
        {"id": "5", "code": "ملحق (5)", "title": "مسح ومقارنة المقررات الدراسية مع الجامعات الـ 6 المرجعية"},
        {"id": "6", "code": "ملحق (6)", "title": "مصفوفة مواءمة أهداف البرنامج (POs 1–4) مع الجامعات الـ 6 المرجعية"},
        {"id": "7", "code": "ملحق (7)", "title": "مصفوفة مواءمة مخرجات التعلم (PILOs A1–D2) مع أهداف البرنامج (POs 1–4)"},
        {"id": "-", "code": "ملحق (-)", "title": "مخرجات التعلم المقصودة للبرنامج مصنفة حسب المجالات واستراتيجياتها"},
        {"id": "8", "code": "ملحق (8)", "title": "مواصفات وسمات الخريج (Graduate Attributes G1–G10)"},
        {"id": "9", "code": "ملحق (9)", "title": "مصفوفة مواءمة سمات الخريج (G1–G10) مع مخرجات التعلم (PILOs A1–D2)"},
        {"id": "10", "code": "ملحق (10)", "title": "مواءمة مخرجات التعلم وسمات الخريج مع المعايير الوطنية المرجعية (NARS)"},
        {"id": "11", "code": "ملحق (11)", "title": "مصفوفة مواءمة مخرجات البرنامج (PILOs) مع معايير الاعتماد الدولي ABET (a–m)"},
        {"id": "12", "code": "ملحق (12)", "title": "محاور ومجالات المحتوى المعرفي للبرنامج والأوزان النسبية"},
        {"id": "13", "code": "ملحق (13)", "title": "آلية ترميز المقررات الدراسية وتوزيعها على الفصول الدراسية"},
        {"id": "14", "code": "ملحق (14)", "title": "خريطة المنهج الشاملة وتسكين المقررات (Curriculum Map: 46 Courses × PILOs)"},
        {"id": "15", "code": "ملحق (15)", "title": "الخطة الدراسية الفصلية المتقابلة (فصل أول × فصل ثانٍ — 141 ساعة)"},
        {"id": "16", "code": "ملحق (16)", "title": "هيكل البرنامج وتوزيع المقررات حسب فئات المتطلبات"},
        {"id": "17", "code": "ملحق (17)", "title": "دليل توصيفات المقررات المختصر (Course Catalog Descriptions — 46 Courses)"},
        {"id": "18", "code": "ملحق (18)", "title": "سجل وثائق توصيف وخطط المقررات الدراسية المعتمدة في البرنامج"},
        {"id": "19", "code": "ملحق (19)", "title": "السير الذاتية لفريق إعداد ومراجعة وثيقة توصيف البرنامج"},
    ]

    stats = {
        "programs_count": AcademicProgram.objects.count(),
        "pilos_count": ProgramPILOs.objects.count(),
        "courses_count": Course.objects.count(),
        "cmap_count": CurriculumMap.objects.count(),
        "cilos_count": CourseOutcomes.objects.count(),
        "students_count": Student.objects.count(),
        "questions_count": Question.objects.count(),
        "marks_count": QuestionMark.objects.count(),
    }

    context = {
        "active_nav": "portal",
        "program_specs": program_specs,
        "default_prog_spec": default_prog_spec,
        "course_specs": course_specs,
        "assessments": assessments,
        "annex_cards": annex_cards,
        "stats": stats,
    }
    return render(request, "core/quality_portal.html", context)


def _execute_workflow_decision(request, staff):
    """
    آلة الحالة المتسلسلة (4-Stage Sequential Workflow State Machine):
    - المحطة 2 (رئيس القسم): SUBMITTED_TO_HOD -> SUBMITTED_TO_QA_OFFICER أو RETURNED_BY_HOD
    - المحطة 3 (ضابط الجودة): SUBMITTED_TO_QA_OFFICER -> SUBMITTED_TO_QA_DEAN أو RETURNED_BY_QA_OFFICER
    - المحطة 4 (عميد الجودة): SUBMITTED_TO_QA_DEAN -> APPROVED (+ ترقية الخريطة) أو RETURNED_BY_QA_DEAN
    """
    doc_type = request.POST.get("doc_type")
    doc_id = request.POST.get("doc_id")
    decision = request.POST.get("decision")
    review_notes = request.POST.get("review_notes", "").strip()

    if not doc_id or not decision:
        return
    try:
        doc_id = int(doc_id)
    except (ValueError, TypeError):
        return

    user = request.user
    is_admin = user.is_superuser
    staff_role = staff.role if staff else None

    # Role permission matrix
    allowed_roles_per_decision = {
        "endorse_to_qa": [AcademicStaff.Role.HEAD_OF_DEPARTMENT, AcademicStaff.Role.QA_DEAN],
        "clear_to_dean": [AcademicStaff.Role.QA_OFFICER, AcademicStaff.Role.QA_DEAN],
        "approve": [AcademicStaff.Role.QA_DEAN],
        "final_approve": [AcademicStaff.Role.QA_DEAN],
        "return_by_hod": [AcademicStaff.Role.HEAD_OF_DEPARTMENT, AcademicStaff.Role.QA_DEAN],
        "return_by_qa": [AcademicStaff.Role.QA_OFFICER, AcademicStaff.Role.QA_DEAN],
        "return_by_dean": [AcademicStaff.Role.QA_DEAN],
        "return": [AcademicStaff.Role.HEAD_OF_DEPARTMENT, AcademicStaff.Role.QA_OFFICER, AcademicStaff.Role.QA_DEAN],
        "reopen_for_revision": [AcademicStaff.Role.QA_DEAN, AcademicStaff.Role.HEAD_OF_DEPARTMENT],
    }

    if not is_admin:
        allowed_roles = allowed_roles_per_decision.get(decision)
        if allowed_roles and staff_role not in allowed_roles:
            messages.error(
                request,
                f"غير مصرح لك بتنفيذ هذا القرار الأكاديمي ({decision}) وفق مصفوفة صلاحيات الحوكمة."
            )
            return

    if doc_type == "program":
        spec = get_object_or_404(ProgramSpecification, pk=doc_id)
        old_status = spec.status
        doc_title = f"وثيقة برنامج {spec.academic_program_id.program_name} (v{spec.version_number})"
        errors = validate_program_specification(spec)

        if decision == "endorse_to_qa":
            if old_status not in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW) and not is_admin:
                messages.error(
                    request,
                    f"لا يمكن تأييد وثيقة البرنامج لأنها في حالة ({spec.get_status_display()}) وليست مرفوعة لرئيس القسم."
                )
                return
            if errors:
                messages.error(request, f"❌ لا يمكن تأييد وثيقة البرنامج لوجود {len(errors)} ملاحظات في بوابة الجودة.")
                return
            spec.status = ApprovalStatus.SUBMITTED_TO_QA_OFFICER
            spec.review_notes = review_notes or "تمت مراجعة وتأييد مجلس القسم العلمي ورفعها لضابط الجودة بالكلية."
            spec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                doc_id=spec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=spec.status,
                action_label="تأييد رئيس القسم والرفع لضابط الجودة بالكلية",
                notes=spec.review_notes,
            )
            messages.success(request, "✅ تم تأييد وثيقة البرنامج من القسم العلمي ورفعها إلى ضابط الجودة بالكلية.")

        elif decision == "clear_to_dean":
            if old_status != ApprovalStatus.SUBMITTED_TO_QA_OFFICER and not is_admin:
                messages.error(
                    request,
                    f"لا يمكن إجازة وثيقة البرنامج لأنها في حالة ({spec.get_status_display()}) وليست مرفوعة لضابط الجودة."
                )
                return
            if errors:
                messages.error(request, f"❌ لا يمكن تمرير الوثيقة لعميد الجودة لوجود {len(errors)} أخطاء في بوابة الجودة.")
                return
            spec.status = ApprovalStatus.SUBMITTED_TO_QA_DEAN
            spec.review_notes = review_notes or "تم التدقيق الفني ومطابقة المصفوفات والمعايير والرفع لعميد مركز الجودة."
            spec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                doc_id=spec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=spec.status,
                action_label="إجازة التدقيق الفني من ضابط الجودة والرفع لعميد المركز",
                notes=spec.review_notes,
            )
            messages.success(request, "✅ تم إجازة التدقيق الفني لوثيقة البرنامج ورفعها إلى عميد مركز الجودة للاعتماد النهائي.")

        elif decision in ("approve", "final_approve"):
            if old_status != ApprovalStatus.SUBMITTED_TO_QA_DEAN and not is_admin:
                messages.error(
                    request,
                    f"لا يمكن الاعتماد النهائي لوثيقة البرنامج لأنها في حالة ({spec.get_status_display()}) وليست مرفوعة لعميد الجودة."
                )
                return
            if errors:
                messages.error(request, f"❌ لا يمكن الاعتماد النهائي لوجود {len(errors)} أخطاء في بوابة الجودة.")
                return
            spec.status = ApprovalStatus.APPROVED
            spec.is_active = True
            spec.review_notes = review_notes or "تم الاعتماد الأكاديمي النهائي وترقية خريطة المنهج من عمادة مركز الجودة."
            spec.save()
            promote_program_specification(spec)
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                doc_id=spec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=spec.status,
                action_label="الاعتماد الأكاديمي النهائي وترقية خريطة المنهج (CAQA Approved)",
                notes=spec.review_notes,
            )
            messages.success(request, f"🏛️ تم الاعتماد النهائي لوثيقة برنامج ({spec.academic_program_id.program_name}) وترقية خريطة المنهج بنجاح!")

        elif decision in ("return", "return_by_hod", "return_by_qa", "return_by_dean"):
            if not review_notes:
                messages.error(
                    request,
                    "❌ لا يمكن إرجاع الوثيقة دون تدوين الملاحظات والتوجيهات الإلزامية للموصّف (Gate 4: Mandatory Feedback Gate)."
                )
                return
            return_map = {
                "return_by_hod": (ApprovalStatus.RETURNED_BY_HOD, "إرجاع الوثيقة من رئيس القسم لاستكمال الملاحظات"),
                "return_by_qa": (ApprovalStatus.RETURNED_BY_QA_OFFICER, "إرجاع الوثيقة من ضابط الجودة لتصحيح المواءمة"),
                "return_by_dean": (ApprovalStatus.RETURNED_BY_QA_DEAN, "إرجاع الوثيقة من عميد مركز الجودة"),
            }
            new_st, lbl = return_map.get(decision, (ApprovalStatus.RETURNED, "إرجاع الوثيقة للموصّف مع الملاحظات"))
            spec.status = new_st
            spec.review_notes = review_notes
            spec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                doc_id=spec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=new_st,
                action_label=lbl,
                notes=spec.review_notes,
            )
            messages.warning(request, "🔄 تم إرجاع وثيقة البرنامج إلى الموصّف مع فتح القفل لتنفيذ الملاحظات.")

        elif decision == "reopen_for_revision":
            spec.status = ApprovalStatus.DRAFT
            spec.review_notes = review_notes or "تم فتح دورة تحديث جديدة لوثيقة البرنامج."
            spec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                doc_id=spec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=ApprovalStatus.DRAFT,
                action_label="فتح دورة تحديث جديدة للمسودة",
                notes=spec.review_notes,
            )
            messages.success(request, "🔓 تم فتح دورة تحديث جديدة لوثيقة البرنامج.")

    elif doc_type == "course":
        cspec = get_object_or_404(CourseSpecification, pk=doc_id)
        old_status = cspec.status
        doc_title = f"توصيف مقرر {cspec.course_id.course_code} - {cspec.course_id.english_name}"
        errors = validate_course_specification(cspec)

        if decision == "endorse_to_qa":
            if old_status not in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW) and not is_admin:
                messages.error(
                    request,
                    f"لا يمكن تأييد توصيف المقرر لأنه في حالة ({cspec.get_status_display()}) وليس مرفوعاً لرئيس القسم."
                )
                return
            if errors:
                messages.error(request, f"❌ لا يمكن تأييد توصيف المقرر لوجود {len(errors)} ملاحظات في بوابة الجودة.")
                return
            cspec.status = ApprovalStatus.SUBMITTED_TO_QA_OFFICER
            cspec.review_notes = review_notes or "تم تأييد توصيف المقرر من رئاسة القسم العلمي ورفعه لضابط الجودة."
            cspec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                doc_id=cspec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=cspec.status,
                action_label="تأييد رئيس القسم والرفع لضابط الجودة بالكلية",
                notes=cspec.review_notes,
            )
            messages.success(request, "✅ تم تأييد توصيف المقرر من القسم العلمي ورفعه إلى ضابط الجودة بالكلية.")

        elif decision == "clear_to_dean":
            if old_status != ApprovalStatus.SUBMITTED_TO_QA_OFFICER and not is_admin:
                messages.error(
                    request,
                    f"لا يمكن إجازة توصيف المقرر لأنه في حالة ({cspec.get_status_display()}) وليس مرفوعاً لضابط الجودة."
                )
                return
            if errors:
                messages.error(request, f"❌ لا يمكن تمرير توصيف المقرر لعميد الجودة لوجود {len(errors)} أخطاء.")
                return
            cspec.status = ApprovalStatus.SUBMITTED_TO_QA_DEAN
            cspec.review_notes = review_notes or "تم التدقيق الفني لتوصيف المقرر ومطابقته لمعايير الجودة والرفع لعميد المركز."
            cspec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                doc_id=cspec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=cspec.status,
                action_label="إجازة التدقيق الفني من ضابط الجودة والرفع لعميد المركز",
                notes=cspec.review_notes,
            )
            messages.success(request, "✅ تم إجازة التدقيق الفني لتوصيف المقرر ورفعه إلى عميد مركز الجودة.")

        elif decision in ("approve", "final_approve"):
            if old_status != ApprovalStatus.SUBMITTED_TO_QA_DEAN and not is_admin:
                messages.error(
                    request,
                    f"لا يمكن الاعتماد النهائي لتوصيف المقرر لأنه في حالة ({cspec.get_status_display()}) وليس مرفوعاً لعميد الجودة."
                )
                return
            if errors:
                messages.error(request, f"❌ لا يمكن الاعتماد النهائي لتوصيف المقرر لوجود {len(errors)} أخطاء.")
                return
            cspec.status = ApprovalStatus.APPROVED
            cspec.is_active = True
            cspec.review_notes = review_notes or "تم الاعتماد الأكاديمي النهائي لتوصيف وخطة المقرر."
            cspec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                doc_id=cspec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=cspec.status,
                action_label="الاعتماد الأكاديمي النهائي لتوصيف المقرر",
                notes=cspec.review_notes,
            )
            messages.success(request, f"🏛️ تم الاعتماد النهائي لتوصيف مقرر ({cspec.course_id.english_name}) بنجاح!")

        elif decision in ("return", "return_by_hod", "return_by_qa", "return_by_dean"):
            if not review_notes:
                messages.error(
                    request,
                    "❌ لا يمكن إرجاع توصيف المقرر دون تدوين الملاحظات والتوجيهات الإلزامية للأستاذ (Gate 4: Mandatory Feedback Gate)."
                )
                return
            return_map = {
                "return_by_hod": (ApprovalStatus.RETURNED_BY_HOD, "إرجاع توصيف المقرر من رئيس القسم"),
                "return_by_qa": (ApprovalStatus.RETURNED_BY_QA_OFFICER, "إرجاع توصيف المقرر من ضابط الجودة"),
                "return_by_dean": (ApprovalStatus.RETURNED_BY_QA_DEAN, "إرجاع توصيف المقرر من عميد الجودة"),
            }
            new_st, lbl = return_map.get(decision, (ApprovalStatus.RETURNED, "إرجاع توصيف المقرر للأستاذ"))
            cspec.status = new_st
            cspec.review_notes = review_notes
            cspec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                doc_id=cspec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=new_st,
                action_label=lbl,
                notes=cspec.review_notes,
            )
            messages.warning(request, "🔄 تم إرجاع توصيف المقرر إلى أستاذ المقرر مع فتح القفل للتعديل.")

        elif decision == "reopen_for_revision":
            cspec.status = ApprovalStatus.DRAFT
            cspec.review_notes = review_notes or "فتح دورة تحديث جديدة لتوصيف المقرر."
            cspec.save()
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                doc_id=cspec.pk,
                doc_title=doc_title,
                actor=staff,
                from_status=old_status,
                to_status=ApprovalStatus.DRAFT,
                action_label="فتح دورة تحديث جديدة لتوصيف المقرر",
                notes=cspec.review_notes,
            )
            messages.success(request, "🔓 تم فتح دورة تحديث جديدة لتوصيف المقرر.")


def _get_governance_context(active_tab="inbox"):
    program_specs = []
    for ps in ProgramSpecification.objects.select_related("academic_program_id").order_by("pk"):
        ps.validation_errors = validate_program_specification(ps)
        program_specs.append(ps)

    course_specs = []
    for cs in CourseSpecification.objects.select_related("course_id", "instructor").order_by("pk"):
        cs.validation_errors = validate_course_specification(cs)
        course_specs.append(cs)

    assessments = []
    for asmt in SingleAssessment.objects.select_related("course_id", "professor_id").order_by("pk"):
        asmt.validation_errors = validate_assessment(asmt)
        assessments.append(asmt)

    audit_logs = list(WorkflowAuditLog.objects.select_related("actor").all()[:40])
    instructors = list(
        AcademicStaff.objects.filter(
            role__in=(
                AcademicStaff.Role.COURSE_INSTRUCTOR,
                AcademicStaff.Role.PROGRAM_SPECIFIER,
                AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            )
        ).order_by("full_name")
    )
    all_courses = list(Course.objects.all().order_by("course_code"))

    return {
        "active_tab": active_tab,
        "program_specs": program_specs,
        "course_specs": course_specs,
        "assessments": assessments,
        "audit_logs": audit_logs,
        "instructors": instructors,
        "all_courses": all_courses,
    }


@role_required(AcademicStaff.Role.HEAD_OF_DEPARTMENT)
def actor_hod_view(request):
    """
    البوابة المعزولة لرئيس القسم الأكاديمي (Head of Department — المحطة الثانية):
    1. مراجعة وتأييد وثائق القسم.
    2. مراجعة وقبول طلبات انضمام الكوادر الأكاديمية بالقسم.
    3. إسناد المقررات للأساتذة.
    4. سجل قرارات ومتابعة القسم.
    """
    staff = getattr(request.user, "academic_staff", None)
    active_tab = request.GET.get("tab", "inbox")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "approve_staff_registration":
            target_staff_id = request.POST.get("target_staff_id")
            if not target_staff_id:
                messages.error(request, "لم يتم تحديد معرّف الكادر الأكاديمي.")
                return redirect(f"{reverse('actor_hod_home')}?tab=staff_requests")
            unit_filter = {"academic_unit": staff.academic_unit} if (staff and staff.academic_unit) else {}
            target_staff = get_object_or_404(AcademicStaff, pk=target_staff_id, **unit_filter)
            with transaction.atomic():
                target_staff.registration_status = AcademicStaff.RegistrationStatus.APPROVED
                target_staff.approved_by = staff
                target_staff.approved_at = timezone.now()
                target_staff.rejection_notes = ""
                target_staff.save()
                record_workflow_transition(
                    doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                    doc_id=target_staff.id,
                    doc_title=f"طلب حساب: {target_staff.full_name} ({target_staff.get_role_display()})",
                    actor=staff,
                    from_status=ApprovalStatus.STAFF_PENDING,
                    to_status=ApprovalStatus.STAFF_APPROVED,
                    action_label="قبول وتفعيل الحساب",
                    notes="تم قبول الحساب وتفعيله من رئيس القسم الأكاديمي.",
                )
                messages.success(request, f"تم قبول حساب ({target_staff.full_name}) وتفعيله بنجاح.")
            return redirect(f"{reverse('actor_hod_home')}?tab=staff_requests")

        if action == "reject_staff_registration":
            target_staff_id = request.POST.get("target_staff_id")
            if not target_staff_id:
                messages.error(request, "لم يتم تحديد معرّف الكادر الأكاديمي.")
                return redirect(f"{reverse('actor_hod_home')}?tab=staff_requests")
            rejection_notes = request.POST.get("rejection_notes", "").strip() or "تم رفض الطلب من قبل رئيس القسم."
            unit_filter = {"academic_unit": staff.academic_unit} if (staff and staff.academic_unit) else {}
            target_staff = get_object_or_404(AcademicStaff, pk=target_staff_id, **unit_filter)
            with transaction.atomic():
                target_staff.registration_status = AcademicStaff.RegistrationStatus.REJECTED
                target_staff.rejection_notes = rejection_notes
                target_staff.save()
                record_workflow_transition(
                    doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                    doc_id=target_staff.id,
                    doc_title=f"طلب حساب: {target_staff.full_name} ({target_staff.get_role_display()})",
                    actor=staff,
                    from_status=ApprovalStatus.STAFF_PENDING,
                    to_status=ApprovalStatus.STAFF_REJECTED,
                    action_label="رفض طلب الحساب",
                    notes=rejection_notes,
                )
                messages.warning(request, f"تم رفض طلب ({target_staff.full_name}).")
            return redirect(f"{reverse('actor_hod_home')}?tab=staff_requests")

        if action == "assign_course_instructor":
            course_id = request.POST.get("course_id")
            instructor_id = request.POST.get("instructor_id")
            if not course_id or not instructor_id:
                messages.error(request, "يرجى اختيار المقرر وعضو هيئة التدريس.")
                return redirect(f"{reverse('actor_hod_home')}?tab=assignments")
            acad_year = request.POST.get("academic_year", "2025/2026").strip()
            course_obj = get_object_or_404(Course, pk=course_id)
            inst_obj = get_object_or_404(AcademicStaff, pk=instructor_id)
            with transaction.atomic():
                inst_obj.assigned_courses.add(course_obj)
                cspec, created = CourseSpecification.objects.update_or_create(
                    course_id=course_obj,
                    version_number=1,
                    defaults={
                        "name": f"توصيف مقرر {course_obj.english_name} - {acad_year}",
                        "academic_year": acad_year,
                        "instructor": inst_obj,
                        "general_description": course_obj.description or f"Course specification for {course_obj.english_name}.",
                        "course_aims": f"Develop student competencies in {course_obj.english_name}.",
                        "office_hours": inst_obj.office_hours or "SAT-WED 10:00 AM - 12:00 PM",
                    },
                )
                if created:
                    cspec.status = ApprovalStatus.DRAFT
                    cspec.is_active = True
                    cspec.save()
                record_workflow_transition(
                    doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                    doc_id=cspec.pk,
                    doc_title=f"توصيف مقرر {course_obj.course_code} - {course_obj.english_name}",
                    actor=staff,
                    from_status=cspec.status,
                    to_status=cspec.status,
                    action_label=f"إسناد توصيف المقرر إلى: {inst_obj.full_name}",
                    notes="تكليف رسمي من رئاسة القسم العلمي.",
                )
                messages.success(
                    request,
                    f"✅ تم إسناد مقرر ({course_obj.course_code} — {course_obj.english_name}) إلى ({inst_obj.full_name}) بنجاح!",
                )
            return redirect(f"{reverse('actor_hod_home')}?tab=assignments")

        _execute_workflow_decision(request, staff)
        return redirect(f"{reverse('actor_hod_home')}?tab={active_tab}")

    ctx = _get_governance_context(active_tab=active_tab)
    ctx["active_nav"] = "hod"
    unit_filter = {"academic_unit": staff.academic_unit} if (staff and staff.academic_unit) else {}
    pending_staff_requests = list(
        AcademicStaff.objects.filter(
            role__in=[AcademicStaff.Role.COURSE_INSTRUCTOR, AcademicStaff.Role.PROGRAM_SPECIFIER],
            registration_status=AcademicStaff.RegistrationStatus.PENDING,
            **unit_filter,
        )
        .select_related("user", "academic_unit")
        .order_by("-created")
    )
    ctx["pending_staff_requests"] = pending_staff_requests
    ctx["pending_staff_count"] = len(pending_staff_requests)
    ctx["all_programs"] = list(AcademicProgram.objects.all().order_by("program_code"))
    return render(request, "actors/hod/dashboard.html", ctx)


@role_required(AcademicStaff.Role.QA_OFFICER)
def actor_qa_officer_view(request):
    """
    البوابة المعزولة لضابط الجودة في الكلية (QA Officer — المحطة الثالثة):
    1. صندوق التدقيق الفني للوثائق المؤيدة من الأقسام ورفعها لعميد الجودة (SUBMITTED_TO_QA_DEAN) أو إرجاعها.
    2. فحص بوابات الجودة الشامل (Validation Gates Audit).
    3. سجل التدقيق الفني.
    """
    staff = getattr(request.user, "academic_staff", None)
    active_tab = request.GET.get("tab", "inbox")
    if request.method == "POST":
        _execute_workflow_decision(request, staff)
        return redirect(f"{reverse('actor_qa_officer_home')}?tab={active_tab}")

    ctx = _get_governance_context(active_tab=active_tab)
    ctx["active_nav"] = "qa_officer"
    return render(request, "actors/qa_officer/dashboard.html", ctx)


@role_required(AcademicStaff.Role.QA_DEAN)
def actor_qa_dean_view(request):
    """
    البوابة المعزولة لعميد مركز التطوير وضمان الجودة (QA Dean — المحطة الرابعة):
    1. صندوق الاعتماد النهائي وترقية خرائط المناهج (APPROVED).
    2. اعتماد طلبات تسجيل القيادات الأكاديمية (رؤساء الأقسام وضباط الجودة).
    3. دليل الوثائق المعتمدة والملاحق الـ 19 وتقارير قياس المخرجات.
    4. سجل الرقابة والتتبع الشامل للجامعة (Audit Trail).
    """
    staff = getattr(request.user, "academic_staff", None)
    active_tab = request.GET.get("tab", "inbox")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "approve_staff_registration":
            target_staff_id = request.POST.get("target_staff_id")
            if not target_staff_id:
                messages.error(request, "لم يتم تحديد معرّف الكادر الأكاديمي.")
                return redirect(f"{reverse('actor_qa_dean_home')}?tab=staff_requests")
            target_staff = get_object_or_404(AcademicStaff, pk=target_staff_id)
            with transaction.atomic():
                target_staff.registration_status = AcademicStaff.RegistrationStatus.APPROVED
                target_staff.approved_by = staff
                target_staff.approved_at = timezone.now()
                target_staff.rejection_notes = ""
                target_staff.save()
                record_workflow_transition(
                    doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                    doc_id=target_staff.id,
                    doc_title=f"طلب حساب: {target_staff.full_name} ({target_staff.get_role_display()})",
                    actor=staff,
                    from_status=ApprovalStatus.STAFF_PENDING,
                    to_status=ApprovalStatus.STAFF_APPROVED,
                    action_label="قبول وتفعيل الحساب",
                    notes="تم قبول الحساب وتفعيله من عميد مركز التطوير وضمان الجودة.",
                )
                messages.success(request, f"تم قبول حساب ({target_staff.full_name}) وتفعيله بنجاح.")
            return redirect(f"{reverse('actor_qa_dean_home')}?tab=staff_requests")

        if action == "reject_staff_registration":
            target_staff_id = request.POST.get("target_staff_id")
            if not target_staff_id:
                messages.error(request, "لم يتم تحديد معرّف الكادر الأكاديمي.")
                return redirect(f"{reverse('actor_qa_dean_home')}?tab=staff_requests")
            rejection_notes = request.POST.get("rejection_notes", "").strip() or "تم رفض الطلب من عمادة الجودة."
            target_staff = get_object_or_404(AcademicStaff, pk=target_staff_id)
            with transaction.atomic():
                target_staff.registration_status = AcademicStaff.RegistrationStatus.REJECTED
                target_staff.rejection_notes = rejection_notes
                target_staff.save()
                record_workflow_transition(
                    doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                    doc_id=target_staff.id,
                    doc_title=f"طلب حساب: {target_staff.full_name} ({target_staff.get_role_display()})",
                    actor=staff,
                    from_status=ApprovalStatus.STAFF_PENDING,
                    to_status=ApprovalStatus.STAFF_REJECTED,
                    action_label="رفض طلب الحساب",
                    notes=rejection_notes,
                )
                messages.warning(request, f"تم رفض طلب ({target_staff.full_name}).")
            return redirect(f"{reverse('actor_qa_dean_home')}?tab=staff_requests")

        _execute_workflow_decision(request, staff)
        return redirect(f"{reverse('actor_qa_dean_home')}?tab={active_tab}")

    ctx = _get_governance_context(active_tab=active_tab)
    ctx["active_nav"] = "qa_dean"
    pending_staff_requests = list(
        AcademicStaff.objects.filter(
            role__in=[AcademicStaff.Role.HEAD_OF_DEPARTMENT, AcademicStaff.Role.QA_OFFICER],
            registration_status=AcademicStaff.RegistrationStatus.PENDING,
        )
        .select_related("user", "academic_unit")
        .order_by("-created")
    )
    ctx["pending_staff_requests"] = pending_staff_requests
    ctx["pending_staff_count"] = len(pending_staff_requests)
    return render(request, "actors/qa_dean/dashboard.html", ctx)


@role_required(
    AcademicStaff.Role.QA_DEAN,
    AcademicStaff.Role.QA_OFFICER,
    AcademicStaff.Role.HEAD_OF_DEPARTMENT,
)
def governance_workspace_view(request):
    """مسار متوافق يوجه أو يعرض لوحة الحوكمة حسب دور المستخدم."""
    staff = getattr(request.user, "academic_staff", None)
    if request.method == "POST":
        _execute_workflow_decision(request, staff)
        return redirect("governance_workspace")
    ctx = _get_governance_context(active_tab="inbox")
    ctx["active_nav"] = "governance"
    return render(request, "core/governance_workspace.html", ctx)


@role_required(AcademicStaff.Role.QA_DEAN)
def faculty_onboarding_view(request):
    """
    بوابة التهيئة الذكية للكوادر الأكاديمية (Faculty Onboarding & Academic Staff Assignment):
    تتيح لعمادة مركز الجودة أو مدير النظام إضافة وتسكين الكوادر الأكاديمية،
    إنشاء حسابات الدخول، وتحديد الأدوار والوحدات والمقررات والبرامج المسندة بنقرة واحدة.
    """
    User = get_user_model()
    all_units = list(AcademicUnit.objects.all().order_by("order", "pk"))
    all_programs = list(AcademicProgram.objects.all().order_by("program_code"))
    all_courses = list(Course.objects.all().order_by("course_code"))
    existing_staff = list(
        AcademicStaff.objects.select_related("user", "academic_unit")
        .prefetch_related("assigned_programs", "assigned_courses")
        .order_by("pk")
    )

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create_faculty":
            username = request.POST.get("username", "").strip()
            password = request.POST.get("password", "").strip()
            full_name = request.POST.get("full_name", "").strip()
            email = request.POST.get("email", "").strip()
            rank = request.POST.get("academic_rank", "").strip()
            qual = request.POST.get("qualification", "").strip()
            spec = request.POST.get("specialization", "").strip()
            phone = request.POST.get("phone", "").strip()
            role = request.POST.get("role", AcademicStaff.Role.COURSE_INSTRUCTOR)
            unit_id = request.POST.get("academic_unit")
            prog_ids = request.POST.getlist("assigned_programs")
            course_ids = request.POST.getlist("assigned_courses")

            if not username or not full_name or not password:
                messages.error(request, "يرجى تعبئة كافة الحقول الإلزامية (اسم المستخدم، الاسم الكامل، وكلمة المرور).")
                return redirect("faculty_onboarding")

            with transaction.atomic():
                user, created = User.objects.update_or_create(
                    username=username,
                    defaults={
                        "email": email or f"{username}@aqmas.edu.ye",
                        "first_name": full_name[:30],
                        "is_staff": True,
                        "is_active": True,
                    },
                )
                user.set_password(password)
                user.save()

                unit_obj = AcademicUnit.objects.filter(pk=unit_id).first() if unit_id else None
                staff, _ = AcademicStaff.objects.update_or_create(
                    user=user,
                    defaults={
                        "name": full_name,
                        "full_name": full_name,
                        "academic_rank": rank,
                        "qualification": qual,
                        "specialization": spec,
                        "phone": phone,
                        "role": role,
                        "academic_unit": unit_obj,
                    },
                )
                if prog_ids:
                    staff.assigned_programs.set(AcademicProgram.objects.filter(pk__in=prog_ids))
                if course_ids:
                    staff.assigned_courses.set(Course.objects.filter(pk__in=course_ids))

                messages.success(request, f"✅ تم بنجاح إضافة وتسكين العضو الأكاديمي ({full_name}) وتعيين دوره: ({staff.get_role_display()})!")
            return redirect("faculty_onboarding")

    context = {
        "active_nav": "onboarding",
        "all_units": all_units,
        "all_programs": all_programs,
        "all_courses": all_courses,
        "roles": AcademicStaff.Role.choices,
        "existing_staff": existing_staff,
    }
    return render(request, "core/faculty_onboarding.html", context)


def faculty_register_view(request):
    """
    بوابة إنشاء حساب جديد وإرسال طلب الاعتماد لصاحب الصلاحية.
    """
    if request.user.is_authenticated:
        return redirect(get_actor_home_url_name(request.user))

    if request.method == "GET":
        return redirect(f"{reverse('aqmas_login')}?tab=register")

    User = get_user_model()
    all_units = list(AcademicUnit.objects.all().order_by("order", "pk"))
    error_message = None

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "").strip()
        password_confirm = request.POST.get("password_confirm", "").strip()
        full_name = request.POST.get("full_name", "").strip()
        email = request.POST.get("email", "").strip()
        role = request.POST.get("role", "").strip()
        unit_id = request.POST.get("academic_unit")

        if not (username and password and password_confirm and full_name and role):
            error_message = "يرجى تعبئة كافة الحقول الإلزامية."
        elif password != password_confirm:
            error_message = "كلمتا المرور غير متطابقتين."
        elif len(password) < 6:
            error_message = "كلمة المرور يجب ألا تقل عن 6 خانات."
        elif User.objects.filter(username=username).exists():
            error_message = f"اسم المستخدم ({username}) مسجل مسبقاً، اختر اسماً آخر."
        else:
            unit_obj = AcademicUnit.objects.filter(pk=unit_id).first() if unit_id else None
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    email=email or f"{username}@aqmas.edu.ye",
                    password=password,
                    first_name=full_name[:30],
                    last_name="",
                    is_active=True,
                )
                staff = AcademicStaff.objects.create(
                    user=user,
                    name=full_name,
                    full_name=full_name,
                    role=role,
                    academic_unit=unit_obj,
                    registration_status=AcademicStaff.RegistrationStatus.PENDING,
                    created_by=user,
                )
                record_workflow_transition(
                    doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                    doc_id=staff.id,
                    doc_title=f"طلب حساب: {staff.full_name} ({staff.get_role_display()})",
                    actor=staff,
                    from_status=ApprovalStatus.DRAFT,
                    to_status=ApprovalStatus.STAFF_PENDING,
                    action_label="تقديم طلب إنشاء الحساب",
                    notes=f"القسم/الكلية: {unit_obj.name if unit_obj else 'غير محدد'}",
                )
                messages.success(
                    request,
                    "تم إرسال طلب إنشاء الحساب بنجاح، وبانتظار موافقة صاحب الصلاحية.",
                )
                return redirect("aqmas_login")

    roles = [
        (AcademicStaff.Role.COURSE_INSTRUCTOR, "أستاذ مقرر"),
        (AcademicStaff.Role.PROGRAM_SPECIFIER, "موصّف برنامج"),
        (AcademicStaff.Role.HEAD_OF_DEPARTMENT, "رئيس قسم"),
        (AcademicStaff.Role.QA_OFFICER, "ضابط جودة"),
    ]

    return render(
        request,
        "core/login.html",
        {
            "error_message": error_message,
            "all_units": all_units,
            "roles": roles,
            "active_tab": "register",
        },
    )


def pending_registration_status_view(request):
    """
    بوابة متابعة حالة طلب التسجيل الأكاديمي الذاتي:
    - تعرض للمتقدم حالة طلبه والجهة المنوط بها الاعتماد (رئيس القسم / عميد الجودة).
    - تعرض الملاحظات التوجيهية في حال الرفض مع إمكانية تعديل البيانات وإعادة التقديم.
    - تعرض السجل التاريخي الكامل للإجراءات (Workflow Audit Trail) الخاصة بطلبه.
    """
    if not request.user.is_authenticated:
        return redirect("aqmas_login")

    staff = getattr(request.user, "academic_staff", None)
    if not staff:
        if request.user.is_superuser:
            return redirect("actor_qa_dean_home")
        messages.error(request, "لا يوجد ملف أكاديمي مرتبط بهذا الحساب.")
        return redirect("aqmas_login")

    # إذا كان الحساب معتمداً بالفعل، يتم توجيهه مباشرة لبوابته المعزولة
    if staff.is_approved:
        return redirect(get_actor_home_url_name(request.user))

    # معالجة إعادة التقديم في حال الرفض
    if request.method == "POST" and staff.is_rejected:
        action = request.POST.get("action")
        if action == "resubmit_registration":
            full_name = request.POST.get("full_name", "").strip()
            rank = request.POST.get("academic_rank", "").strip()
            qual = request.POST.get("qualification", "").strip()
            spec = request.POST.get("specialization", "").strip()
            phone = request.POST.get("phone", "").strip()
            office = request.POST.get("office_location", "").strip()
            unit_id = request.POST.get("academic_unit")
            role = request.POST.get("role", staff.role)

            if not full_name:
                messages.error(request, "يرجى تعبئة الاسم الكامل.")
            else:
                unit_obj = AcademicUnit.objects.filter(pk=unit_id).first() if unit_id else staff.academic_unit
                with transaction.atomic():
                    staff.full_name = full_name
                    staff.name = full_name
                    staff.academic_rank = rank
                    staff.qualification = qual
                    staff.specialization = spec
                    staff.phone = phone
                    staff.office_location = office
                    staff.academic_unit = unit_obj
                    staff.role = role
                    staff.registration_status = AcademicStaff.RegistrationStatus.PENDING
                    staff.submission_count += 1
                    staff.save()

                    record_workflow_transition(
                        doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                        doc_id=staff.id,
                        doc_title=f"طلب تسجيل: {staff.full_name} ({staff.get_role_display()})",
                        actor=staff,
                        from_status=ApprovalStatus.STAFF_REJECTED,
                        to_status=ApprovalStatus.STAFF_PENDING,
                        action_label=f"إعادة تقديم الطلب بعد استيفاء الملاحظات (المحاولة {staff.submission_count})",
                        notes="قام العضو بتعديل بياناته وإعادة رفع الطلب للاعتماد لدى صاحب الصلاحية.",
                    )
                    messages.success(request, "تم بنجاح تحديث بياناتكم وإعادة إرسال الطلب، وهو الآن قيد المراجعة والاعتماد مجدداً.")
                return redirect("pending_registration_status")

    # تحديد جهة المراجعة والاعتماد الأكاديمية
    reviewing_authority = None
    if staff.role in (AcademicStaff.Role.COURSE_INSTRUCTOR, AcademicStaff.Role.PROGRAM_SPECIFIER):
        hod = AcademicStaff.objects.filter(
            academic_unit=staff.academic_unit,
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        ).first()
        if hod:
            reviewing_authority = f"رئيس القسم الأكاديمي ({hod.full_name})"
        else:
            dept_title = staff.academic_unit.name if staff.academic_unit else "القسم الأكاديمي"
            reviewing_authority = f"رئاسة قسم {dept_title} / عمادة مركز التطوير وضمان الجودة"
    else:
        reviewing_authority = "عمادة مركز التطوير وضمان الجودة (QA Dean)"

    # جلب سجل التتبع للطلب
    audit_trail = WorkflowAuditLog.objects.filter(
        document_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
        document_id=staff.id,
    ).order_by("-created")

    all_units = list(AcademicUnit.objects.all().order_by("order", "pk"))
    roles = [
        (AcademicStaff.Role.COURSE_INSTRUCTOR, "أستاذ / موصّف مقرر (Course Instructor)"),
        (AcademicStaff.Role.PROGRAM_SPECIFIER, "عضو لجنة توصيف البرنامج (Program Specifier)"),
        (AcademicStaff.Role.HEAD_OF_DEPARTMENT, "رئيس قسم أكاديمي / منسق برنامج (Head of Department)"),
        (AcademicStaff.Role.QA_OFFICER, "ضابط جودة الكلية / مراجع فني (QA Officer)"),
    ]

    ranks = [
        "أستاذ دكتور (Prof.)",
        "أستاذ مشارك (Assoc. Prof.)",
        "أستاذ مساعد (Asst. Prof.)",
        "مدرس / محاضر (Lecturer)",
        "معيد (Teaching Assistant)",
    ]

    qualifications = [
        "دكتوراه (Ph.D.)",
        "ماجستير (M.Sc.)",
        "بكالوريوس (B.Sc.)",
        "دبلوم عالي",
    ]

    context = {
        "staff": staff,
        "reviewing_authority": reviewing_authority,
        "audit_trail": audit_trail,
        "all_units": all_units,
        "roles": roles,
        "ranks": ranks,
        "qualifications": qualifications,
    }
    return render(request, "core/registration_status.html", context)


@login_required
@require_POST
def api_toggle_matrix_cell_view(request):
    """
    نقطة نهاية تفاعلية فورية (Ajax Quick-Toggle API) لحفظ خلايا مصفوفات المواءمة في الخلفية
    دون إعادة تحميل الصفحة وفق معايير /ui-ux-pro-max و /logic-lens.
    """
    try:
        if request.content_type == "application/json":
            data = json.loads(request.body.decode("utf-8"))
        else:
            data = request.POST
    except Exception as exc:
        return JsonResponse({"status": "error", "message": f"بيانات غير صالحة: {exc}"}, status=400)

    matrix_type = data.get("matrix_type")
    row_id = data.get("row_id")
    col_id = data.get("col_id")
    raw_val = data.get("value")

    if not matrix_type or not row_id or not col_id:
        return JsonResponse({"status": "error", "message": "المعاملات المطلوبة مفقودة."}, status=400)

    is_checked = raw_val in (True, 1, "1", "true", "True")

    with transaction.atomic():
        if matrix_type == "pilo_po":
            pilo = get_object_or_404(ProgramPILOs, pk=row_id)
            po = get_object_or_404(ProgramObjective, pk=col_id)
            if is_checked:
                pilo.objectives.add(po)
                msg = f"تم تفعيل مواءمة {pilo.plo_code} مع {po.name} بنجاح."
            else:
                pilo.objectives.remove(po)
                msg = f"تم إلغاء مواءمة {pilo.plo_code} مع {po.name}."
            return JsonResponse({"status": "ok", "checked": is_checked, "message": msg})

        elif matrix_type == "ga_pilo":
            ga = get_object_or_404(GraduateAttribute, pk=row_id)
            pilo = get_object_or_404(ProgramPILOs, pk=col_id)
            if is_checked:
                ga.pilos.add(pilo)
                msg = f"تم ربط السمة ({ga.attribute_code}) بالمخرج ({pilo.plo_code})."
            else:
                ga.pilos.remove(pilo)
                msg = f"تم فك ربط السمة ({ga.attribute_code}) بالمخرج ({pilo.plo_code})."
            return JsonResponse({"status": "ok", "checked": is_checked, "message": msg})

        elif matrix_type == "cilo_topic":
            cilo = get_object_or_404(CourseOutcomes, pk=row_id)
            topic = get_object_or_404(TheoreticalTopic, pk=col_id)
            if is_checked:
                cilo.theoretical_topic_id.add(topic)
                msg = f"تم ربط المخرج {cilo.learning_outcome_code} بالموضوع {topic.topic_order}."
            else:
                cilo.theoretical_topic_id.remove(topic)
                msg = f"تم فك ربط المخرج {cilo.learning_outcome_code} بالموضوع {topic.topic_order}."
            return JsonResponse({"status": "ok", "checked": is_checked, "message": msg})

        elif matrix_type == "curriculum_map":
            course = get_object_or_404(Course, pk=row_id)
            pilo = get_object_or_404(ProgramPILOs, pk=col_id)
            val_str = str(raw_val).strip().upper() if raw_val is not None else ""
            if not val_str or val_str in ("NONE", "0", "FALSE", ""):
                CurriculumMap.objects.filter(course=course, pilo=pilo).delete()
                return JsonResponse({
                    "status": "ok",
                    "level": None,
                    "message": f"تم إلغاء تسكين {course.course_code} في مخرج {pilo.plo_code}."
                })
            else:
                level_map = {
                    "I": CurriculumMap.CoverageLevel.INTRODUCTORY,
                    "M": CurriculumMap.CoverageLevel.INTERMEDIATE,
                    "A": CurriculumMap.CoverageLevel.ADVANCED,
                    "P": CurriculumMap.CoverageLevel.INTERMEDIATE,
                }
                cov = level_map.get(val_str, CurriculumMap.CoverageLevel.INTRODUCTORY)
                cm, _ = CurriculumMap.objects.update_or_create(
                    course=course,
                    pilo=pilo,
                    defaults={"coverage_level": cov, "name": f"{course.course_code}->{pilo.plo_code}"},
                )
                return JsonResponse({
                    "status": "ok",
                    "level": val_str,
                    "weight": cm.weight,
                    "message": f"تم تسكين {course.course_code} في مخرج {pilo.plo_code} بمستوى ({val_str}) بنجاح."
                })

    return JsonResponse({"status": "error", "message": "نوع المصفوفة غير معتمد."}, status=400)

