import json
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from app1.models import (
    AcademicProgram, AcademicUnit, Course, CourseOffering,
    GraduateAttribute, ProgramGradingScale, ProgramObjective, ProgramPILOs, StudyPlan
)
from app2.models import ProgramSpecification, MappingPILOsWithCourse, ReferenceProgram
from app3.models import CourseOutcomes, CourseSpecification, TheoreticalTopic
from app4.models import Question, QuestionMark, SingleAssessment, Student
from core.hierarchy import (
    build_hierarchy_dashboard_context,
    get_actor_scope,
    get_unit_tree_choices,
    hierarchy_query_params,
    is_course_in_scope,
    is_program_in_scope,
    resolve_program_lineage,
    resolve_unit_lineage,
    validate_role_unit_binding,
)
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    InstitutionProfile,
    ProgramReviewNote,
    WorkflowAuditLog,
    WorkflowNotification,
)
from core.notifications import (
    ACTIVE_STAGE_ROLES,
    find_program_stakeholders,
    notify_program_workflow_event,
    notify_staff_members,
    post_program_review_note,
)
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

    error_message = None

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "register":
            error_message = (
                "التسجيل الذاتي معطّل وفق سياسة المؤسسة. "
                "يرجى التواصل مع إدارة مركز التطوير وضمان الجودة لتفعيل حسابك."
            )
        else:
            username = request.POST.get("username", "").strip()
            password = request.POST.get("password", "").strip()
            user = authenticate(request, username=username, password=password)
            if user is None:
                error_message = "اسم المستخدم أو كلمة المرور غير صحيحة."
            else:
                staff = getattr(user, "academic_staff", None)
                if user.is_superuser and not staff:
                    staff, _ = AcademicStaff.objects.get_or_create(
                        user=user,
                        defaults={
                            "full_name": user.get_full_name() or user.username,
                            "role": AcademicStaff.Role.QA_DEAN,
                            "registration_status": AcademicStaff.RegistrationStatus.APPROVED,
                        },
                    )

                if staff and staff.registration_status == AcademicStaff.RegistrationStatus.PENDING:
                    error_message = "طلب إنشاء الحساب قيد المراجعة والموافقة من صاحب الصلاحية."
                elif staff and staff.registration_status == AcademicStaff.RegistrationStatus.REJECTED:
                    reason = staff.rejection_notes or "يرجى مراجعة إدارة القسم."
                    error_message = f"تم رفض طلب الحساب: {reason}"
                else:
                    login(request, user)
                    return redirect(get_actor_home_url_name(user))

    return render(
        request,
        "core/login.html",
        {
            "error_message": error_message,
        },
    )


def aqmas_logout_view(request):
    """تسجيل الخروج والعودة لشاشة الدخول الأكاديمي."""
    logout(request)
    return redirect("aqmas_login")


@login_required
def quality_portal_view(request):
    """
    دليل وثائق وتقارير الجامعة الشامل ومستكشف الهيكل الهرمي الأكاديمي:
    يدعم التدرج الهرمي (الجامعة ⟵ الكليات ⟵ الأقسام ⟵ البرامج ⟵ المقررات والملاحق)
    مع حصر تلقائي ضمن نطاق صلاحيات الكادر الأكاديمي المعتمد.
    """
    staff = getattr(request.user, "academic_staff", None)
    if (
        staff
        and staff.registration_status != AcademicStaff.RegistrationStatus.APPROVED
        and not request.user.is_superuser
    ):
        return redirect("pending_registration_status")

    ctx = build_hierarchy_dashboard_context(
        request,
        staff,
        active_tab="portal",
        base_url=reverse("quality_portal"),
    )

    program_specs = ctx["program_specs"]
    course_specs = ctx["course_specs"]
    assessments = ctx["assessments"]
    focused_progs = ctx["focused_programs"]
    focused_prog_ids = [p.pk for p in focused_progs]
    focused_course_ids = [c.pk for c in ctx["all_courses"]]

    req_spec_id = request.GET.get("spec_id")
    selected_annex_spec = None
    if req_spec_id:
        selected_annex_spec = next(
            (ps for ps in program_specs if str(ps.pk) == str(req_spec_id)), None
        )
    if not selected_annex_spec and program_specs:
        selected_annex_spec = program_specs[0]

    annex_cards = [
        {"id": "1", "code": "ملحق (1)", "title": "إرشادات الهيئات الدولية والجمعيات العلمية (ABET / ACM-IEEE IT)"},
        {"id": "2", "code": "ملحق (2)", "title": "البرامج الأكاديمية المرجعية المقارنة (الجامعات المرجعية)"},
        {"id": "3", "code": "ملحق (3)", "title": "مصفوفة مواءمة مخرجات تعلم البرنامج (PILOs) مع المرجعيات"},
        {"id": "4", "code": "ملحق (4)", "title": "مسح ومقارنة الساعات المعتمدة للبرامج المرجعية مع البرنامج الحالي"},
        {"id": "5", "code": "ملحق (5)", "title": "مسح ومقارنة المقررات الدراسية مع البرامج المرجعية"},
        {"id": "6", "code": "ملحق (6)", "title": "مصفوفة مواءمة أهداف البرنامج (POs) مع الجامعات المرجعية"},
        {"id": "7", "code": "ملحق (7)", "title": "مصفوفة مواءمة مخرجات التعلم (PILOs) مع أهداف البرنامج (POs)"},
        {"id": "-", "code": "ملحق (-)", "title": "مخرجات التعلم المقصودة للبرنامج مصنفة حسب المجالات واستراتيجياتها"},
        {"id": "8", "code": "ملحق (8)", "title": "مواصفات وسمات الخريج (Graduate Attributes)"},
        {"id": "9", "code": "ملحق (9)", "title": "مصفوفة مواءمة سمات الخريج مع مخرجات التعلم (PILOs)"},
        {"id": "10", "code": "ملحق (10)", "title": "مواءمة مخرجات التعلم وسمات الخريج مع المعايير الوطنية (NARS)"},
        {"id": "11", "code": "ملحق (11)", "title": "مصفوفة مواءمة مخرجات البرنامج (PILOs) مع معايير ABET"},
        {"id": "12", "code": "ملحق (12)", "title": "محاور ومجالات المحتوى المعرفي للبرنامج والأوزان النسبية"},
        {"id": "13", "code": "ملحق (13)", "title": "آلية ترميز المقررات الدراسية وتوزيعها على الفصول الدراسية"},
        {"id": "14", "code": "ملحق (14)", "title": "خريطة المنهج الشاملة وتسكين المقررات (Curriculum Map: I / M / A)"},
        {"id": "15", "code": "ملحق (15)", "title": "الخطة الدراسية الفصلية المتقابلة (فصل أول × فصل ثانٍ)"},
        {"id": "16", "code": "ملحق (16)", "title": "هيكل البرنامج وتوزيع المقررات حسب فئات المتطلبات"},
        {"id": "17", "code": "ملحق (17)", "title": "دليل توصيفات المقررات المختصر (Course Catalog Descriptions)"},
        {"id": "18", "code": "ملحق (18)", "title": "سجل وثائق توصيف وخطط المقررات الدراسية في البرنامج"},
        {"id": "19", "code": "ملحق (19)", "title": "السير الذاتية لفريق إعداد ومراجعة وثيقة توصيف البرنامج"},
    ]

    stats = {
        "programs_count": len(focused_progs),
        "objectives_count": ProgramObjective.objects.filter(academic_program_id_id__in=focused_prog_ids).count(),
        "pilos_count": ProgramPILOs.objects.filter(academic_program_id_id__in=focused_prog_ids).count(),
        "courses_count": len(focused_course_ids),
        "plans_count": StudyPlan.objects.filter(academic_program_id_id__in=focused_prog_ids).count(),
        "cmap_count": MappingPILOsWithCourse.objects.filter(
            Q(course_id__in=focused_course_ids) | Q(pilo__academic_program_id_id__in=focused_prog_ids)
        ).distinct().count(),
        "specs_count": len(program_specs),
        "approved_specs_count": sum(1 for ps in program_specs if ps.status == ApprovalStatus.APPROVED),
        "refs_count": ReferenceProgram.objects.filter(
            program_specification_id__in=[ps.pk for ps in program_specs]
        ).count(),
    }

    ctx.update({
        "active_nav": "portal",
        "default_prog_spec": selected_annex_spec,
        "annex_cards": annex_cards,
        "stats": stats,
    })
    return render(request, "core/quality_portal.html", ctx)


def _apply_workflow_transition(
    *,
    spec: ProgramSpecification,
    staff: AcademicStaff,
    user,
    old_status: str,
    new_status: str,
    action_label: str,
    note_text: str,
    target_role: str | None = None,
    event_name: str | None = None,
    is_resolved: bool = False,
    is_active: bool | None = None,
):
    """Clean execution helper for workflow status transition, audit log, review note, and notification."""
    spec.status = new_status
    spec.review_notes = note_text
    if is_active is not None:
        spec.is_active = is_active
    spec.save()

    doc_title = f"وثيقة برنامج {spec.academic_program_id.program_name} (v{spec.version_number})"
    record_workflow_transition(
        doc_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
        doc_id=spec.pk,
        doc_title=doc_title,
        actor=staff,
        from_status=old_status,
        to_status=new_status,
        action_label=action_label,
        notes=note_text,
    )

    note_kwargs = {
        "program_spec": spec,
        "author": staff,
        "section": ProgramReviewNote.SectionTag.DECISION,
        "note_text": note_text,
        "created_by": user,
        "updated_by": user,
    }
    if target_role:
        note_kwargs["target_role"] = target_role
    if is_resolved:
        note_kwargs["is_resolved"] = True
        note_kwargs["resolved_by"] = staff
        note_kwargs["resolved_at"] = timezone.now()

    ProgramReviewNote.objects.create(**note_kwargs)

    if event_name:
        notify_program_workflow_event(
            spec=spec, sender=staff, event=event_name, notes=note_text
        )


def _execute_workflow_decision(request, staff):
    """
    آلة الحالة التراتبية لوثائق البرامج (app1 & app2):
    - المدير (Manager / QA_DEAN): لا يعتمد ولا يُرجع بيانات الجودة إطلاقاً.
    - المراجع (Reviewer / HEAD_OF_DEPARTMENT): مراجعة SUBMITTED_TO_HOD -> إحالة لضابط الجودة (SUBMITTED_TO_QA_OFFICER) أو إرجاع للتصحيح (RETURNED_BY_HOD).
    - ضابط الجودة (Quality Officer / QA_OFFICER): الاعتماد النهائي (APPROVED + ترقية الخريطة) أو الإرجاع للتصحيح (RETURNED_BY_QA_OFFICER) أو فتح التحديث.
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
    staff_role = staff.role if staff else None

    # المدير المؤسسي (Manager) يختص بالتهيئة وبناء الهيكل ولا يعتمد/يرجع بيانات الجودة
    if staff_role == AcademicStaff.Role.QA_DEAN:
        messages.error(
            request,
            "⛔ المدير المؤسسي (Manager) يختص بتهيئة النظام وبناء الهيكل التنظيمي ولا يملك صلاحية اعتماد أو إرجاع بيانات الجودة.",
        )
        return

    if doc_type != "program":
        messages.warning(
            request,
            "تقتصر دورة المراجعة والاعتماد في هذه المرحلة على وثائق البرامج والمرجعيات (app1 & app2) فقط.",
        )
        return

    is_admin = bool(user.is_superuser and staff_role != AcademicStaff.Role.QA_DEAN)

    # Role permission matrix aligned strictly with the 6-role specification
    allowed_roles_per_decision = {
        "endorse_to_qa": [AcademicStaff.Role.HEAD_OF_DEPARTMENT],
        "return_by_hod": [AcademicStaff.Role.HEAD_OF_DEPARTMENT],
        "approve": [AcademicStaff.Role.QA_OFFICER],
        "final_approve": [AcademicStaff.Role.QA_OFFICER],
        "return_by_qa": [AcademicStaff.Role.QA_OFFICER],
        "return": [AcademicStaff.Role.HEAD_OF_DEPARTMENT, AcademicStaff.Role.QA_OFFICER],
        "reopen_for_revision": [AcademicStaff.Role.QA_OFFICER],
    }

    allowed_roles = allowed_roles_per_decision.get(decision)
    if not allowed_roles:
        messages.error(request, f"قرار حوكمة غير معتمد ({decision}).")
        return

    if not is_admin and staff_role not in allowed_roles:
        messages.error(
            request,
            f"⛔ غير مصرح لك بتنفيذ هذا القرار ({decision}) وفق مصفوفة صلاحيات الأدوار.",
        )
        return

    spec = get_object_or_404(ProgramSpecification, pk=doc_id)
    if not is_program_in_scope(staff, spec.academic_program_id, user):
        messages.error(
            request,
            "⛔ غير مصرح لك باتخاذ إجراء على وثيقة برنامج خارج وحدتك الأكاديمية أو نطاق صلاحيتك.",
        )
        return

    old_status = spec.status
    errors = validate_program_specification(spec)

    if decision == "endorse_to_qa":
        if old_status not in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW) and not is_admin:
            messages.error(
                request,
                f"لا يمكن إحالة وثيقة البرنامج لأنها في حالة ({spec.get_status_display()}) وليست بانتظار المراجع.",
            )
            return
        if errors:
            messages.error(
                request,
                f"❌ لا يمكن إحالة وثيقة البرنامج لضابط الجودة لوجود {len(errors)} ملاحظات في بوابة التحقق — استخدم خيار الإرجاع للموصّف.",
            )
            return
        notes = review_notes or "تمت المراجعة الأكاديمية والمواءمة بنجاح وأُحيلت لضابط الجودة للاعتماد."
        _apply_workflow_transition(
            spec=spec,
            staff=staff,
            user=user,
            old_status=old_status,
            new_status=ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
            action_label="مراجعة المراجع الأكاديمي والإحالة لضابط الجودة (Quality Officer)",
            note_text=f"تأييد وإحالة إلى ضابط الجودة: {notes}",
            target_role=AcademicStaff.Role.QA_OFFICER,
            event_name="endorse_to_qa",
        )
        messages.success(request, "✅ تم تأييد مراجعة وثيقة البرنامج وإحالتها إلى ضابط الجودة مع إرسال إشعار فوري.")

    elif decision in ("approve", "final_approve"):
        if (
            old_status not in (ApprovalStatus.SUBMITTED_TO_QA_OFFICER, ApprovalStatus.SUBMITTED_TO_QA_DEAN)
            and not is_admin
        ):
            messages.error(
                request,
                f"لا يمكن الاعتماد النهائي لوثيقة البرنامج لأنها في حالة ({spec.get_status_display()}) ولم تُحل إلى ضابط الجودة بعد.",
            )
            return
        if errors:
            messages.error(request, f"❌ لا يمكن الاعتماد النهائي لوجود {len(errors)} أخطاء في بوابة الجودة.")
            return
        notes = review_notes or "تم الاعتماد النهائي للوثيقة والبيانات وترقية خريطة المنهج من ضابط الجودة."
        promote_program_specification(spec)
        _apply_workflow_transition(
            spec=spec,
            staff=staff,
            user=user,
            old_status=old_status,
            new_status=ApprovalStatus.APPROVED,
            action_label="الاعتماد النهائي لضابط الجودة وترقية خريطة المنهج (Quality Officer Approved)",
            note_text=f"اعتماد نهائي وترقية خريطة المنهج: {notes}",
            event_name="final_approve",
            is_active=True,
            is_resolved=True,
        )
        messages.success(
            request,
            f"🏛️ تم الاعتماد النهائي لوثيقة برنامج ({spec.academic_program_id.program_name}) وترقية خريطة المنهج وإشعار الفريق!",
        )

    elif decision in ("return", "return_by_hod", "return_by_qa"):
        if not review_notes:
            messages.error(
                request,
                "❌ لا يمكن إرجاع الوثيقة دون تدوين الملاحظات والتوجيهات الإلزامية للموصّف للتصحيح.",
            )
            return
        if staff_role == AcademicStaff.Role.HEAD_OF_DEPARTMENT or decision == "return_by_hod":
            new_st = ApprovalStatus.RETURNED_BY_HOD
            lbl = "إرجاع الوثيقة من المراجع (Reviewer) للموصّف للتصحيح"
            ev_name = "return_by_hod"
            note_prefix = "إرجاع من المراجع للتعديل"
        else:
            new_st = ApprovalStatus.RETURNED_BY_QA_OFFICER
            lbl = "إرجاع الوثيقة من ضابط الجودة (Quality Officer) للموصّف للتصحيح"
            ev_name = "return_by_qa"
            note_prefix = "إرجاع من ضابط الجودة للتصحيح"
        _apply_workflow_transition(
            spec=spec,
            staff=staff,
            user=user,
            old_status=old_status,
            new_status=new_st,
            action_label=lbl,
            note_text=f"{note_prefix}: {review_notes}",
            target_role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            event_name=ev_name,
        )
        messages.warning(request, "🔄 تم إرجاع وثيقة البرنامج إلى الموصّف مع فتح القفل وإرسال إشعار بالملاحظات.")

    elif decision == "reopen_for_revision":
        notes = review_notes or "تم فتح دورة تحديث جديدة لوثيقة البرنامج من ضابط الجودة."
        _apply_workflow_transition(
            spec=spec,
            staff=staff,
            user=user,
            old_status=old_status,
            new_status=ApprovalStatus.DRAFT,
            action_label="فتح دورة تحديث جديدة للمسودة",
            note_text=f"فتح دورة تحديث جديدة: {notes}",
            target_role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            event_name="reopen_for_revision",
            is_active=False,
        )
        messages.success(request, "🔓 تم فتح دورة تحديث جديدة لوثيقة البرنامج وإشعار الموصّف والمراجع.")


def _redirect_preserving_hierarchy(route_name: str, request, default_tab: str = "inbox"):
    """إعادة التوجيه مع الحفاظ على مسار الكلية/القسم/البرنامج المختار في واجهة الحوكمة."""
    params = hierarchy_query_params(request, extra={"tab": request.GET.get("tab") or default_tab})
    qs = urlencode(params)
    url = reverse(route_name)
    return redirect(f"{url}?{qs}" if qs else url)


def _get_governance_context(request=None, staff=None, active_tab="inbox", base_url=""):
    if request is not None:
        return build_hierarchy_dashboard_context(
            request,
            staff,
            active_tab=active_tab,
            base_url=base_url,
        )
    program_specs = []
    for ps in ProgramSpecification.objects.select_related("academic_program_id").order_by("pk"):
        ps.validation_errors = validate_program_specification(ps)
        program_specs.append(ps)
    return {
        "active_tab": active_tab,
        "program_specs": program_specs,
        "course_specs": [],
        "assessments": [],
        "audit_logs": [],
        "instructors": [],
        "all_courses": [],
    }


def categorize_program_specs(specs: list) -> dict:
    """تصنيف وثائق البرامج بحسب حالة دورة الاعتماد لتفادي التكرار وتعدد الاستعلامات."""
    cats = {
        "pending_hod": [],
        "pending_qa": [],
        "returned": [],
        "approved": [],
        "draft": [],
    }
    returned_statuses = (
        ApprovalStatus.RETURNED_BY_HOD,
        ApprovalStatus.RETURNED_BY_QA_OFFICER,
        ApprovalStatus.RETURNED_BY_QA_DEAN,
        ApprovalStatus.RETURNED,
    )
    for ps in specs:
        st = ps.status
        if st in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW):
            cats["pending_hod"].append(ps)
        elif st in (ApprovalStatus.SUBMITTED_TO_QA_OFFICER, ApprovalStatus.SUBMITTED_TO_QA_DEAN):
            cats["pending_qa"].append(ps)
        elif st in returned_statuses:
            cats["returned"].append(ps)
        elif st == ApprovalStatus.APPROVED:
            cats["approved"].append(ps)
        else:
            cats["draft"].append(ps)
    return cats


@role_required(AcademicStaff.Role.HEAD_OF_DEPARTMENT)
def actor_hod_view(request):
    """
    البوابة المعزولة للمراجع الأكاديمي (Reviewer):
    1. استعراض هرمي للوحدات والبرامج ومواءماتها ضمن نطاق صلاحياته (app1 & app2).
    2. مراجعة بيانات البرامج والمرجعيات والخطط والمواءمات، وإرجاع الناقص للتصحيح أو إحالته لضابط الجودة.
    """
    staff = getattr(request.user, "academic_staff", None)
    active_tab = request.GET.get("tab", "inbox")
    if active_tab not in ("inbox", "history"):
        active_tab = "inbox"

    if request.method == "POST":
        _execute_workflow_decision(request, staff)
        return _redirect_preserving_hierarchy("actor_hod_home", request, active_tab)

    ctx = build_hierarchy_dashboard_context(
        request, staff, active_tab=active_tab, base_url=reverse("actor_hod_home")
    )
    specs = ctx["program_specs"]
    cats = categorize_program_specs(specs)
    pending_specs = cats["pending_hod"]
    pending_set = set(pending_specs)

    ctx.update({
        "active_nav": "hod",
        "pending_specs": pending_specs,
        "other_specs": [ps for ps in specs if ps not in pending_set],
        "role_summary": {
            "pending": len(pending_specs),
            "forwarded": len(cats["pending_qa"]),
            "returned": len(cats["returned"]),
            "approved": len(cats["approved"]),
            "draft": len(cats["draft"]),
            "total": len(specs),
        },
    })
    return render(request, "actors/hod/dashboard.html", ctx)


@role_required(AcademicStaff.Role.QA_OFFICER)
def actor_qa_officer_view(request):
    """
    البوابة المعزولة لضابط الجودة (Quality Officer):
    1. مراقبة جودة البرامج والوثائق وبوابات التحقق في app1 و app2.
    2. الاعتماد النهائي للوثائق والبيانات وترقية خرائط المنهج، أو إرجاعها للتصحيح.
    """
    staff = getattr(request.user, "academic_staff", None)
    active_tab = request.GET.get("tab", "inbox")
    if active_tab not in ("inbox", "gates", "accredited", "history"):
        active_tab = "inbox"
    if request.method == "POST":
        _execute_workflow_decision(request, staff)
        return _redirect_preserving_hierarchy("actor_qa_officer_home", request, active_tab)

    ctx = build_hierarchy_dashboard_context(
        request, staff, active_tab=active_tab, base_url=reverse("actor_qa_officer_home")
    )
    specs = ctx["program_specs"]
    cats = categorize_program_specs(specs)
    pending_specs = cats["pending_qa"]
    pending_set = set(pending_specs)

    ctx.update({
        "active_nav": "qa_officer",
        "pending_specs": pending_specs,
        "other_specs": [ps for ps in specs if ps not in pending_set],
        "approved_only_specs": cats["approved"],
        "role_summary": {
            "pending": len(pending_specs),
            "at_reviewer": len(cats["pending_hod"]),
            "returned": len(cats["returned"]),
            "approved": len(cats["approved"]),
            "total": len(specs),
        },
    })
    return render(request, "actors/qa_officer/dashboard.html", ctx)


@role_required(AcademicStaff.Role.QA_DEAN)
def actor_qa_dean_view(request):
    """
    البوابة المعزولة للمدير المؤسسي (Manager):
    - يختص بالتهيئة المركزية (SSOT)، بناء الهيكل الجامعي، تسكين الكوادر، ومتابعة مؤشرات البرامج.
    - لا يملك صلاحية اعتماد أو إرجاع بيانات الجودة (تُحال للمراجع ثم ضابط الجودة).
    """
    staff = getattr(request.user, "academic_staff", None)
    active_tab = request.GET.get("tab", "overview")
    if active_tab not in ("overview", "audit_log"):
        active_tab = "overview"

    if request.method == "POST":
        messages.error(
            request,
            "⛔ المدير المؤسسي (Manager) يختص بالتهيئة وإدارة الهيكل ولا يعتمد بيانات الجودة؛ تُعتمد الوثائق من ضابط الجودة (Quality Officer).",
        )
        return _redirect_preserving_hierarchy("actor_qa_dean_home", request, active_tab)

    ctx = build_hierarchy_dashboard_context(
        request, staff, active_tab=active_tab, base_url=reverse("actor_qa_dean_home")
    )
    specs = ctx["program_specs"]
    ctx.update({
        "active_nav": "qa_dean",
        "manager_summary": {
            "faculties": AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY).count(),
            "departments": AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT).count(),
            "programs": AcademicProgram.objects.count(),
            "staff_count": AcademicStaff.objects.filter(role__in=ACTIVE_STAGE_ROLES).count(),
            "in_review": sum(
                1 for ps in specs if ps.status in (
                    ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW,
                    ApprovalStatus.SUBMITTED_TO_QA_OFFICER, ApprovalStatus.SUBMITTED_TO_QA_DEAN
                )
            ),
            "approved": sum(1 for ps in specs if ps.status == ApprovalStatus.APPROVED),
            "draft_or_returned": sum(1 for ps in specs if ps.is_editable_by_author),
        },
    })
    return render(request, "actors/qa_dean/dashboard.html", ctx)


@role_required(AcademicStaff.Role.PROGRAM_SPECIFIER)
def actor_specifier_dashboard_view(request):
    """
    البوابة الرئيسية الرسمية المنظمة لموصّف البرنامج (Descriptor):
    - تعرض بطاقات إحصائية واضحة لحالة البرامج المسندة له.
    - تعرض قائمة البرامج المسندة بوضوح مع حالة الاعتماد، ملاحظات الإرجاع، ونسبة استيفاء البوابات.
    - تتيح فتح مسودة توصيف للبرنامج أو الدخول مباشرة لمساحة التوصيف والتحرير (6 خطوات).
    """
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    scoped_programs = list(
        scope["allowed_programs_qs"]
        .select_related("academic_unit_id__parent_unit_id")
        .order_by("program_code")
    )

    if request.method == "POST" and request.POST.get("action") == "init_program_spec":
        prog_id = request.POST.get("program_id")
        target_prog = get_object_or_404(scope["allowed_programs_qs"], pk=prog_id)
        existing_sp = (
            ProgramSpecification.objects.filter(academic_program_id=target_prog)
            .order_by("-is_active", "-pk")
            .first()
        )
        if not existing_sp:
            inst = InstitutionProfile.get_active()
            existing_sp = ProgramSpecification.objects.create(
                academic_program_id=target_prog,
                degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                study_system=ProgramSpecification.StudySystems.SEMESTER,
                attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
                responsible_unit=target_prog.academic_unit_id.arabic_name if target_prog.academic_unit_id else "",
                study_duration=f"{target_prog.duration_years} سنوات",
                duration_semesters=target_prog.duration_years * 2,
                academic_year=(inst.active_academic_year if inst else "") or None,
                mission=target_prog.mission or "",
                status=ApprovalStatus.DRAFT,
                is_active=True,
                version_number=1,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"✅ تم إنشاء مسودة توصيف برنامج ({target_prog.program_name}) بنجاح.")
        return redirect("program_workspace", spec_id=existing_sp.pk)

    unit_map = {u.pk: u for u in AcademicUnit.objects.all()}
    prog_ids = [p.pk for p in scoped_programs]
    specs_by_prog: dict[int, list[ProgramSpecification]] = {}
    for ps in ProgramSpecification.objects.filter(
        academic_program_id_id__in=prog_ids
    ).order_by("-is_active", "-pk"):
        specs_by_prog.setdefault(ps.academic_program_id_id, []).append(ps)

    returned_statuses = (
        ApprovalStatus.RETURNED_BY_HOD,
        ApprovalStatus.RETURNED_BY_QA_OFFICER,
        ApprovalStatus.RETURNED_BY_QA_DEAN,
        ApprovalStatus.RETURNED,
    )
    in_review_statuses = (
        ApprovalStatus.SUBMITTED_TO_HOD,
        ApprovalStatus.UNDER_REVIEW,
        ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
        ApprovalStatus.SUBMITTED_TO_QA_DEAN,
    )

    all_spec_pks = [ps.pk for specs in specs_by_prog.values() for ps in specs]

    # استعلامات تجميعية موحدة لمنع تكرار استعلامات قاعدة البيانات داخل الحلقة (N+1 Prevention)
    pilos_counts = dict(
        ProgramPILOs.objects.filter(academic_program_id_id__in=prog_ids)
        .values("academic_program_id_id")
        .annotate(cnt=Count("id"))
        .values_list("academic_program_id_id", "cnt")
    )
    po_counts = dict(
        ProgramObjective.objects.filter(academic_program_id_id__in=prog_ids)
        .values("academic_program_id_id")
        .annotate(cnt=Count("id"))
        .values_list("academic_program_id_id", "cnt")
    )
    courses_counts = dict(
        CourseOffering.objects.filter(study_plan__academic_program_id_id__in=prog_ids)
        .values("study_plan__academic_program_id_id")
        .annotate(cnt=Count("course_id", distinct=True))
        .values_list("study_plan__academic_program_id_id", "cnt")
    )
    refs_counts = dict(
        ReferenceProgram.objects.filter(program_specification_id__in=all_spec_pks)
        .values("program_specification_id")
        .annotate(cnt=Count("id"))
        .values_list("program_specification_id", "cnt")
    )
    open_notes_counts = dict(
        ProgramReviewNote.objects.filter(program_spec_id__in=all_spec_pks, is_resolved=False)
        .values("program_spec_id")
        .annotate(cnt=Count("id"))
        .values_list("program_spec_id", "cnt")
    )

    program_cards = []
    counts = {"total": len(scoped_programs), "draft": 0, "returned": 0, "in_review": 0, "approved": 0}
    spec_ids = []

    for prog in scoped_programs:
        p_specs = specs_by_prog.get(prog.pk, [])
        spec = p_specs[0] if p_specs else None
        val_errors = validate_program_specification(spec) if spec else []
        open_notes_count = 0
        if spec:
            spec_ids.append(spec.pk)
            open_notes_count = open_notes_counts.get(spec.pk, 0)
            if spec.status == ApprovalStatus.APPROVED:
                counts["approved"] += 1
            elif spec.status in returned_statuses:
                counts["returned"] += 1
            elif spec.status in in_review_statuses:
                counts["in_review"] += 1
            else:
                counts["draft"] += 1
        else:
            counts["draft"] += 1

        program_cards.append({
            "program": prog,
            "lineage": resolve_program_lineage(prog, unit_map=unit_map),
            "spec": spec,
            "all_specs": p_specs,
            "validation_errors": val_errors,
            "open_notes_count": open_notes_count,
            "is_returned": bool(spec and spec.status in returned_statuses),
            "is_in_review": bool(spec and spec.status in in_review_statuses),
            "is_approved": bool(spec and spec.status == ApprovalStatus.APPROVED),
            "pilos_count": pilos_counts.get(prog.pk, 0),
            "po_count": po_counts.get(prog.pk, 0),
            "courses_count": courses_counts.get(prog.pk, 0),
            "refs_count": refs_counts.get(spec.pk, 0) if spec else 0,
        })

    # وضع البرامج المُعادة في المقدمة لتسريع المعالجة
    program_cards.sort(key=lambda c: (0 if c["is_returned"] else (1 if not c["is_approved"] else 2), c["program"].program_code))

    recent_notes = list(
        ProgramReviewNote.objects.filter(program_spec_id__in=spec_ids)
        .select_related("author", "program_spec__academic_program_id")[:10]
    )

    return render(
        request,
        "actors/specifier/dashboard.html",
        {
            "active_nav": "specifier_home",
            "staff": staff,
            "actor_scope": scope,
            "program_cards": program_cards,
            "counts": counts,
            "recent_notes": recent_notes,
        },
    )


@login_required
def notifications_center_view(request):
    """
    مركز الإشعارات والتنبيهات والمراسلات الرسمية بين الفاعلين الأربعة:
    - استعراض جميع الإشعارات (غير المقروءة والمقروءة) مع تصفية حسب النوع.
    - إرسال ملاحظة/إشعار مباشر لفاعل معين أو لأصحاب العلاقة ببرنامج محدد.
    - تحديد إشعار كمقروء أو تحديد الكل كمقروء والانتقال المباشر للوثيقة.
    """
    staff = getattr(request.user, "academic_staff", None)
    if not staff and request.user.is_superuser:
        inst = InstitutionProfile.get_active()
        root_univ = inst.root_university if (inst and inst.root_university_id) else (
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY).first()
        )
        staff, _ = AcademicStaff.objects.get_or_create(
            user=request.user,
            defaults={
                "full_name": request.user.get_full_name() or request.user.username,
                "role": AcademicStaff.Role.QA_DEAN,
                "academic_unit": root_univ,
                "registration_status": AcademicStaff.RegistrationStatus.APPROVED,
            },
        )
    if not staff:
        messages.error(request, "لا يوجد ملف أكاديمي مرتبط بهذا الحساب.")
        return redirect("aqmas_login")

    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    scoped_specs = list(
        ProgramSpecification.objects.select_related("academic_program_id")
        .filter(
            academic_program_id__in=scope["allowed_programs_qs"]
        )
        .order_by("academic_program_id__program_code", "-version_number")
        if not scope["is_unrestricted"]
        else ProgramSpecification.objects.select_related("academic_program_id")
        .order_by("academic_program_id__program_code", "-version_number")
    )

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action == "mark_read":
            notif_id = request.POST.get("notification_id")
            notif = get_object_or_404(WorkflowNotification, pk=notif_id, recipient=staff)
            notif.mark_read()
            go_url = request.POST.get("go_to_action")
            if go_url == "1" and notif.action_url:
                return redirect(notif.action_url)
            return redirect("notifications_center")

        if action == "mark_all_read":
            WorkflowNotification.objects.filter(recipient=staff, is_read=False).update(
                is_read=True, read_at=timezone.now()
            )
            messages.success(request, "✅ تم تحديد جميع الإشعارات كمقروءة.")
            return redirect("notifications_center")

        if action == "send_direct_note":
            recipient_id = request.POST.get("recipient_id")
            spec_id = request.POST.get("program_spec_id")
            title = (request.POST.get("title") or "").strip()
            message_text = (request.POST.get("message") or "").strip()

            if not message_text:
                messages.error(request, "يرجى كتابة نص الملاحظة أو الإشعار قبل الإرسال.")
                return redirect("notifications_center")

            spec_obj = (
                ProgramSpecification.objects.select_related("academic_program_id")
                .filter(pk=spec_id)
                .first()
                if spec_id and str(spec_id).isdigit()
                else None
            )

            if spec_obj and not is_program_in_scope(staff, spec_obj.academic_program_id, request.user):
                messages.error(request, "⛔ البرنامج المختار خارج نطاق صلاحياتك.")
                return redirect("notifications_center")

            if recipient_id and str(recipient_id).isdigit():
                rec_staff = get_object_or_404(
                    AcademicStaff,
                    pk=int(recipient_id),
                    registration_status=AcademicStaff.RegistrationStatus.APPROVED,
                )
                recipients = [rec_staff]
            elif spec_obj:
                recipients = find_program_stakeholders(
                    spec_obj.academic_program_id,
                    roles=ACTIVE_STAGE_ROLES,
                    exclude_staff=staff,
                )
            else:
                messages.error(request, "يرجى اختيار المستلم أو تحديد برنامج أكاديمي لإرسال الملاحظة لفريقه.")
                return redirect("notifications_center")

            if not recipients:
                messages.warning(request, "لا يوجد مستلمون متاحون ضمن هذا النطاق حالياً.")
                return redirect("notifications_center")

            action_url = (
                f"{reverse('program_workspace', args=[spec_obj.pk])}?step=6#review-notes-panel"
                if spec_obj
                else reverse("notifications_center")
            )
            final_title = title or (
                f"ملاحظة حول برنامج {spec_obj.academic_program_id.program_code}"
                if spec_obj
                else f"رسالة من {staff.full_name}"
            )

            if spec_obj:
                ProgramReviewNote.objects.create(
                    program_spec=spec_obj,
                    author=staff,
                    target_role=recipients[0].role if len(recipients) == 1 else "",
                    section=ProgramReviewNote.SectionTag.GENERAL,
                    note_text=message_text,
                    created_by=request.user,
                    updated_by=request.user,
                )

            sent = notify_staff_members(
                recipients,
                sender=staff,
                program_spec=spec_obj,
                category=WorkflowNotification.Category.NOTE,
                title=final_title,
                message=message_text,
                action_url=action_url,
            )
            messages.success(request, f"✅ تم إرسال الإشعار والملاحظة بنجاح إلى {len(sent)} من الكوادر.")
            return redirect("notifications_center")

    filter_mode = (request.GET.get("filter") or "all").strip()
    qs = WorkflowNotification.objects.filter(recipient=staff).select_related(
        "sender", "program_spec__academic_program_id"
    )
    if filter_mode == "unread":
        qs = qs.filter(is_read=False)
    elif filter_mode in WorkflowNotification.Category.values:
        qs = qs.filter(category=filter_mode)

    notifications_list = list(qs[:100])
    sent_notifications = list(
        WorkflowNotification.objects.filter(sender=staff)
        .select_related("recipient", "program_spec__academic_program_id")[:30]
    )

    # الكوادر المتاحة للمراسلة ضمن الأدوار الأربعة النشطة
    available_recipients = list(
        AcademicStaff.objects.filter(
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
            user__is_active=True,
            role__in=ACTIVE_STAGE_ROLES,
        )
        .exclude(pk=staff.pk)
        .select_related("academic_unit")
        .order_by("role", "full_name")
    )

    return render(
        request,
        "core/notifications_center.html",
        {
            "active_nav": "notifications",
            "staff": staff,
            "filter_mode": filter_mode,
            "notifications_list": notifications_list,
            "sent_notifications": sent_notifications,
            "scoped_specs": scoped_specs,
            "available_recipients": available_recipients,
            "category_choices": WorkflowNotification.Category.choices,
        },
    )


@role_required(AcademicStaff.Role.COURSE_INSTRUCTOR)
def actor_instructor_view(request):
    """
    البوابة المعزولة لأستاذ المقرر (Instructor) — مرحلة app1 & app2:
    - عرض للقراءة فقط للمقررات المسندة، الخطط الدراسية، سلالم التقديرات، ومخرجات وتوصيفات البرامج المرتبطة.
    """
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    assigned_courses = list(
        scope["allowed_courses_qs"]
        .select_related("domain", "pre_request")
        .order_by("level_number", "semester_number", "course_code")
    )
    scoped_programs = list(
        scope["allowed_programs_qs"]
        .select_related("academic_unit_id__parent_unit_id")
        .order_by("program_code")
    )
    prog_ids = [p.pk for p in scoped_programs]
    specs_by_prog = {}
    for ps in ProgramSpecification.objects.filter(academic_program_id_id__in=prog_ids).order_by("-is_active", "-pk"):
        specs_by_prog.setdefault(ps.academic_program_id_id, []).append(ps)

    grading_by_prog = {}
    for gs in ProgramGradingScale.objects.filter(academic_program_id_id__in=prog_ids).order_by("-min_score", "order", "pk"):
        grading_by_prog.setdefault(gs.academic_program_id_id, []).append(gs)

    program_cards = []
    for prog in scoped_programs:
        p_specs = specs_by_prog.get(prog.pk, [])
        active_plan = StudyPlan.objects.filter(academic_program_id=prog).order_by("-is_active", "-pk").first()
        pilos_count = ProgramPILOs.objects.filter(academic_program_id=prog).count()
        program_cards.append({
            "program": prog,
            "lineage": resolve_program_lineage(prog),
            "spec": p_specs[0] if p_specs else None,
            "active_plan": active_plan,
            "pilos_count": pilos_count,
            "grading_scales": grading_by_prog.get(prog.pk, []),
        })

    return render(
        request,
        "actors/instructor/dashboard.html",
        {
            "active_nav": "instructor_home",
            "staff": staff,
            "actor_scope": scope,
            "assigned_courses": assigned_courses,
            "program_cards": program_cards,
        },
    )


@role_required(
    AcademicStaff.Role.QA_DEAN,
    AcademicStaff.Role.QA_OFFICER,
    AcademicStaff.Role.HEAD_OF_DEPARTMENT,
)
def governance_workspace_view(request):
    """مسار متوافق يعرض لوحة الحوكمة الهرمية حسب نطاق دور المستخدم."""
    staff = getattr(request.user, "academic_staff", None)
    active_tab = request.GET.get("tab", "inbox")
    if request.method == "POST":
        _execute_workflow_decision(request, staff)
        return _redirect_preserving_hierarchy("governance_workspace", request, active_tab)
    ctx = build_hierarchy_dashboard_context(
        request, staff, active_tab=active_tab, base_url=reverse("governance_workspace")
    )
    ctx["active_nav"] = "governance"
    return render(request, "core/governance_workspace.html", ctx)


@role_required(AcademicStaff.Role.QA_DEAN)
def faculty_onboarding_view(request):
    """
    بوابة التهيئة الذكية للكوادر الأكاديمية (Faculty Onboarding & Academic Staff Assignment):
    تتيح لعمادة مركز الجودة إضافة وتسكين الكوادر ضمن الهيكل الهرمي (جامعة ⟵ كلية ⟵ قسم ⟵ برنامج ⟵ مقرر).
    """
    User = get_user_model()
    all_units = list(AcademicUnit.objects.all().order_by("order", "pk"))
    unit_tree = get_unit_tree_choices()
    all_programs = list(
        AcademicProgram.objects.select_related("academic_unit_id__parent_unit_id").order_by("program_code")
    )
    all_courses = list(Course.objects.all().order_by("course_code"))

    # تجميع البرامج حسب القسم/الكلية، والمقررات حسب البرنامج لتنظيم نموذج التسكين
    programs_grouped = []
    unit_prog_map = {}
    for p in all_programs:
        lin = resolve_program_lineage(p)
        lbl = lin["label"]
        unit_prog_map.setdefault(lbl, []).append(p)
    for lbl, plist in unit_prog_map.items():
        programs_grouped.append({"unit_label": lbl, "programs": plist})

    course_prog_groups = {}
    assigned_course_ids = set()
    for off in CourseOffering.objects.select_related(
        "course", "study_plan__academic_program_id"
    ).order_by("study_plan__academic_program_id__program_code", "course__level_number", "course__course_code"):
        p = off.study_plan.academic_program_id if off.study_plan_id else None
        if p:
            key = p.pk
            if key not in course_prog_groups:
                course_prog_groups[key] = {"label": f"{p.program_code} — {p.program_name}", "courses": []}
            if off.course_id not in assigned_course_ids:
                course_prog_groups[key]["courses"].append(off.course)
                assigned_course_ids.add(off.course_id)
    unlinked_courses = [c for c in all_courses if c.pk not in assigned_course_ids]
    courses_grouped = list(course_prog_groups.values())
    if unlinked_courses:
        courses_grouped.append({"label": "مقررات أخرى غير مسكنة بخطة", "courses": unlinked_courses})

    existing_staff = list(
        AcademicStaff.objects.select_related("user", "academic_unit")
        .prefetch_related("assigned_programs", "assigned_courses")
        .order_by("pk")
    )
    for st in existing_staff:
        st.lineage = resolve_unit_lineage(st.academic_unit)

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

            unit_obj = AcademicUnit.objects.filter(pk=unit_id).first() if unit_id else None
            progs_list = list(AcademicProgram.objects.filter(pk__in=prog_ids)) if prog_ids else []
            is_valid, err_msg, resolved_unit = validate_role_unit_binding(
                role, unit_obj, assigned_programs=progs_list
            )
            if not is_valid:
                messages.error(request, err_msg)
                return redirect("faculty_onboarding")

            inst = InstitutionProfile.get_active()
            domain = (inst.email_domain or "").strip().lstrip("@") if inst else ""
            resolved_email = email or (f"{username}@{domain}" if domain else "")

            with transaction.atomic():
                user, created = User.objects.update_or_create(
                    username=username,
                    defaults={
                        "email": resolved_email,
                        "first_name": full_name[:30],
                        "is_staff": True,
                        "is_active": True,
                    },
                )
                user.set_password(password)
                user.save()

                staff, _ = AcademicStaff.objects.update_or_create(
                    user=user,
                    defaults={
                        "full_name": full_name,
                        "academic_rank": rank,
                        "qualification": qual,
                        "specialization": spec,
                        "phone": phone,
                        "role": role,
                        "academic_unit": resolved_unit,
                    },
                )
                if progs_list:
                    staff.assigned_programs.set(progs_list)
                if course_ids:
                    staff.assigned_courses.set(Course.objects.filter(pk__in=course_ids))

                messages.success(request, f"✅ تم بنجاح إضافة وتسكين العضو الأكاديمي ({full_name}) وتعيين دوره: ({staff.get_role_display()})!")
            return redirect("faculty_onboarding")

    context = {
        "active_nav": "onboarding",
        "all_units": all_units,
        "unit_tree": unit_tree,
        "all_programs": all_programs,
        "programs_grouped": programs_grouped,
        "all_courses": all_courses,
        "courses_grouped": courses_grouped,
        "roles": AcademicStaff.Role.choices,
        "existing_staff": existing_staff,
    }
    return render(request, "core/faculty_onboarding.html", context)


def faculty_register_view(request):
    """
    التسجيل الذاتي العام معطّل وفق سياسة المصدر الوحيد للحقيقة (SSOT).
    تُنشأ الحسابات مركزياً بواسطة إدارة مركز الجودة فقط.
    """
    if request.user.is_authenticated:
        return redirect(get_actor_home_url_name(request.user))

    messages.info(
        request,
        "التسجيل الذاتي معطّل وفق سياسة المؤسسة؛ يرجى التواصل مع إدارة مركز التطوير وضمان الجودة لتفعيل حسابك.",
    )
    return redirect("aqmas_login")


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
        "unit_tree": get_unit_tree_choices(),
        "roles": roles,
        "ranks": ranks,
        "qualifications": qualifications,
    }
    return render(request, "core/registration_status.html", context)


def _check_program_matrix_write_access(request, staff, program, spec=None):
    """التحقق من الصلاحية والنطاق وحالة القفل قبل تعديل أي خلية في مصفوفات البرنامج (للموصّف Descriptor فقط)."""
    from app2.models import ProgramSpecification

    if (
        not staff
        or not staff.is_approved
        or staff.role != AcademicStaff.Role.PROGRAM_SPECIFIER
    ):
        return JsonResponse(
            {"status": "error", "message": "تعديل مصفوفات البرنامج متاح لدور الموصّف (Descriptor) فقط."},
            status=403,
        )
    if not is_program_in_scope(staff, program, request.user):
        return JsonResponse(
            {"status": "error", "message": "البرنامج الأكاديمي خارج نطاق صلاحياتك."},
            status=403,
        )
    target_spec = (
        spec
        or ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-pk")
        .first()
    )
    if target_spec and not target_spec.is_editable_by_author:
        return JsonResponse(
            {
                "status": "error",
                "message": "وثيقة توصيف البرنامج مقفلة حالياً (قيد المراجعة أو معتمدة نهائياً).",
            },
            status=403,
        )
    return None


@login_required
@require_POST
def api_toggle_matrix_cell_view(request):
    """
    نقطة نهاية تفاعلية فورية (Ajax Quick-Toggle API) لحفظ خلايا مصفوفات المواءمة في الخلفية
    دون إعادة تحميل الصفحة وفق معايير RBAC وقفل الوثائق المعتمدة.
    """
    staff = getattr(request.user, "academic_staff", None)
    if not request.user.is_superuser and (not staff or not staff.is_approved):
        return JsonResponse(
            {"status": "error", "message": "الحساب غير معتمد أو غير مصرح له بالتعديل."},
            status=403,
        )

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
    spec_id = data.get("spec_id")

    from app1.models import AssessmentStrategy, CourseOffering, StudyPlan, TeachingStrategy
    from app2.models import (
        GraduateSpecification,
        LearningOutcomesLinkingMapping,
        PILOStrategyAlignment,
        ProgramSpecification,
    )

    scoped_spec = get_object_or_404(ProgramSpecification, pk=spec_id) if spec_id else None

    with transaction.atomic():
        if matrix_type == "pilo_po":
            if scoped_spec:
                pilo = get_object_or_404(
                    ProgramPILOs, pk=row_id, academic_program_id=scoped_spec.academic_program_id
                )
                po = get_object_or_404(
                    ProgramObjective, pk=col_id, academic_program_id=scoped_spec.academic_program_id
                )
            else:
                pilo = get_object_or_404(ProgramPILOs, pk=row_id)
                po = get_object_or_404(ProgramObjective, pk=col_id)
                if pilo.academic_program_id_id != po.academic_program_id_id:
                    return JsonResponse(
                        {"status": "error", "message": "لا يمكن ربط مخرج وهدف من برنامجين مختلفين."},
                        status=400,
                    )
            denied = _check_program_matrix_write_access(
                request, staff, pilo.academic_program_id, scoped_spec
            )
            if denied:
                return denied
            if hasattr(pilo, "objectives"):
                if is_checked:
                    pilo.objectives.add(po)
                else:
                    pilo.objectives.remove(po)
            msg = f"تم تحديث مواءمة {pilo.plo_code} مع {po.objective_id} بنجاح."
            return JsonResponse({"status": "ok", "checked": is_checked, "message": msg})

        elif matrix_type == "ga_pilo":
            if scoped_spec:
                ga = get_object_or_404(
                    GraduateAttribute, pk=row_id, academic_program_id=scoped_spec.academic_program_id
                )
                pilo = get_object_or_404(
                    ProgramPILOs, pk=col_id, academic_program_id=scoped_spec.academic_program_id
                )
            else:
                ga = get_object_or_404(GraduateAttribute, pk=row_id)
                pilo = get_object_or_404(ProgramPILOs, pk=col_id)
                if ga.academic_program_id_id != pilo.academic_program_id_id:
                    return JsonResponse(
                        {"status": "error", "message": "السمة والمخرج لا يتبعان نفس البرنامج الأكاديمي."},
                        status=400,
                    )
                scoped_spec = (
                    ProgramSpecification.objects.filter(
                        academic_program_id=ga.academic_program_id
                    )
                    .order_by("-is_active", "-pk")
                    .first()
                )
            if not scoped_spec:
                return JsonResponse(
                    {"status": "error", "message": "لم يتم تحديد وثيقة توصيف للبرنامج."},
                    status=400,
                )
            denied = _check_program_matrix_write_access(
                request, staff, scoped_spec.academic_program_id, scoped_spec
            )
            if denied:
                return denied
            gs = (
                GraduateSpecification.objects.filter(
                    program_specification_id=scoped_spec,
                    graduate_attribute=ga,
                ).first()
                or GraduateSpecification.objects.filter(
                    program_specification_id=scoped_spec,
                    title=ga.attribute_name,
                ).first()
            )
            if not gs:
                gs = GraduateSpecification.objects.create(
                    program_specification_id=scoped_spec,
                    graduate_attribute=ga,
                    title=ga.attribute_name,
                    description=ga.description,
                )
            elif not gs.graduate_attribute_id:
                gs.graduate_attribute = ga
                gs.save(update_fields=["graduate_attribute"])
            linking_lo = LearningOutcomesLinkingMapping.objects.filter(
                program_specification_id=scoped_spec, plo_code=pilo.plo_code
            ).first()
            if is_checked:
                gs.pilos.add(pilo)
                if linking_lo:
                    gs.learning_outcomes_linking_id.add(linking_lo)
            else:
                gs.pilos.remove(pilo)
                if linking_lo:
                    gs.learning_outcomes_linking_id.remove(linking_lo)
            msg = f"تم تحديث مواءمة السمة ({ga.attribute_code}) مع المخرج ({pilo.plo_code})."
            return JsonResponse({"status": "ok", "checked": is_checked, "message": msg})

        elif matrix_type in ("pilo_teaching", "pilo_assessment"):
            if not scoped_spec:
                return JsonResponse(
                    {"status": "error", "message": "يجب تحديد وثيقة التوصيف للمواءمة."},
                    status=400,
                )
            denied = _check_program_matrix_write_access(
                request, staff, scoped_spec.academic_program_id, scoped_spec
            )
            if denied:
                return denied
            pilo = get_object_or_404(
                ProgramPILOs, pk=row_id, academic_program_id=scoped_spec.academic_program_id
            )
            alignment, _ = PILOStrategyAlignment.objects.get_or_create(
                program_specification=scoped_spec, pilo=pilo
            )
            if matrix_type == "pilo_teaching":
                strat = get_object_or_404(
                    TeachingStrategy, pk=col_id, academic_program_id=scoped_spec.academic_program_id
                )
                if is_checked:
                    alignment.teaching_strategies.add(strat)
                else:
                    alignment.teaching_strategies.remove(strat)
                label = strat.teaching_strategy_name
            else:
                strat = get_object_or_404(
                    AssessmentStrategy, pk=col_id, academic_program_id=scoped_spec.academic_program_id
                )
                if is_checked:
                    alignment.assessment_strategies.add(strat)
                else:
                    alignment.assessment_strategies.remove(strat)
                label = strat.assessment_strategy_name
            msg = f"تم تحديث مواءمة المخرج ({pilo.plo_code}) مع ({label})."
            return JsonResponse({"status": "ok", "checked": is_checked, "message": msg})

        elif matrix_type == "cilo_topic":
            return JsonResponse(
                {"status": "error", "message": "مصفوفات توصيف المقرر (app3) متاحة في المرحلة القادمة؛ المرحلة الحالية مخصصة لـ app1 و app2 فقط."},
                status=403,
            )

        elif matrix_type == "curriculum_map":
            course = get_object_or_404(Course, pk=row_id)
            if scoped_spec:
                pilo = get_object_or_404(
                    ProgramPILOs, pk=col_id, academic_program_id=scoped_spec.academic_program_id
                )
                plan_ids = list(
                    StudyPlan.objects.filter(
                        academic_program_id=scoped_spec.academic_program_id
                    ).values_list("pk", flat=True)
                )
                in_program = CourseOffering.objects.filter(
                    study_plan_id__in=plan_ids, course=course
                ).exists()
                if not in_program:
                    return JsonResponse(
                        {"status": "error", "message": "المقرر المحدد لا ينتمي لخطة هذا البرنامج."},
                        status=400,
                    )
            else:
                pilo = get_object_or_404(ProgramPILOs, pk=col_id)
            denied = _check_program_matrix_write_access(
                request, staff, pilo.academic_program_id, scoped_spec
            )
            if denied:
                return denied
            val_str = str(raw_val).strip().upper() if raw_val is not None else ""
            if not val_str or val_str in ("NONE", "0", "FALSE", ""):
                MappingPILOsWithCourse.objects.filter(course=course, pilo=pilo).delete()
                return JsonResponse({
                    "status": "ok",
                    "level": None,
                    "message": f"تم إلغاء تسكين {course.course_code} في مخرج {pilo.plo_code}."
                })
            else:
                level_map = {
                    "I": MappingPILOsWithCourse.Level.INTRODUCTORY,
                    "M": MappingPILOsWithCourse.Level.INTERMEDIATE,
                    "A": MappingPILOsWithCourse.Level.ADVANCED,
                    "P": MappingPILOsWithCourse.Level.INTERMEDIATE,
                }
                cov = level_map.get(val_str, MappingPILOsWithCourse.Level.INTRODUCTORY)
                cm, _ = MappingPILOsWithCourse.objects.update_or_create(
                    course=course,
                    pilo=pilo,
                    defaults={"level": cov},
                )
                norm_code = (
                    "M"
                    if val_str == "P"
                    else (val_str if val_str in ("I", "M", "A") else "I")
                )
                return JsonResponse({
                    "status": "ok",
                    "level": norm_code,
                    "weight": getattr(cm, "weight", None),
                    "message": f"تم تسكين {course.course_code} في مخرج {pilo.plo_code} بمستوى ({norm_code}) بنجاح."
                })

    return JsonResponse({"status": "error", "message": "نوع المصفوفة غير معتمد."}, status=400)

