"""
واجهات بوابة أستاذ المقرر (Teacher - APP4)، وورقة مواصفات نموذج الاختبار والاحتساب الآلي.
"""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from academic_structure.models import Course, CourseOffering
from assessments.models import (
    AcademicTerm,
    AcademicYear,
    CourseTeachingAssignment,
    ExamModel,
    ExamStudent,
    Question,
    StudentQuestionMark,
)
from assessments.services import (
    LINK_TYPE_LABELS_AR,
    build_exam_outcomes_measurement_context,
    build_exam_spec_sheet_context,
    build_grading_sheet_context,
    check_exam_questions_warnings,
    format_clean_number,
    generate_exam_specification,
    generate_virtual_students_for_exam,
    get_cilo_phrasing_guide,
    get_method_cilos,
    sync_exam_questions_from_estimations,
)
from core import context_processors as core_ctx
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile
from core.services import (
    calculate_course_cilos_attainment,
    calculate_program_pilos_attainment,
)
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseSpecification,
    TheoreticalTopic,
)
from django.core.exceptions import PermissionDenied
from core.permissions import (
    can_access_course,
    can_access_program,
    get_accessible_courses_qs,
    get_accessible_programs_qs,
    get_accessible_unit_ids,
    get_user_role_profile,
)


def _require_assessments_access(request):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_assessments"]:
        messages.error(request, "هذه البوابة مخصصة لأستاذ المقرر أو رئيس القسم أو مدير النظام فقط.")
        return None, redirect(role_prof["home_url"])
    return role_prof, None


def _is_lock_override_user(role_prof: dict) -> bool:
    """المدير أو رئيس القسم (المراجع) يملكان صلاحية تعديل الدرجات المقفلة وفك القفل عند التظلم/المراجعة."""
    return bool(role_prof.get("is_manager") or role_prof.get("is_reviewer"))


def _get_assigned_course_ids(staff: AcademicStaff | None) -> set[int]:
    if staff is None:
        return set()
    ids = set(
        CourseTeachingAssignment.objects.filter(professor=staff, is_active=True)
        .values_list("course_id", flat=True)
    )
    ids.update(staff.assigned_courses.values_list("pk", flat=True))
    return ids


def _get_reviewer_course_ids(user, staff: AcademicStaff | None) -> set[int]:
    """استرجاع المقررات التابعة لبرامج وحدة رئيس القسم (بالإضافة لأي مقررات مسندة له شخصياً)."""
    ids = _get_assigned_course_ids(staff)
    progs = get_accessible_programs_qs(user)
    offering_course_ids = set(
        CourseOffering.objects.filter(study_plan__academic_program_id__in=progs)
        .values_list("course_id", flat=True)
    )
    ids.update(offering_course_ids)
    ids.update(
        Course.objects.filter(
            Q(domain__academic_program_id__in=progs)
            | Q(parent_elective_course_id__in=offering_course_ids)
        ).values_list("pk", flat=True)
    )
    return ids


def _user_can_access_exam(role_prof: dict, exam_model: ExamModel, user=None) -> bool:
    if role_prof["is_manager"]:
        return True
    staff = role_prof.get("staff")
    if not staff:
        return False
    if exam_model.professor_id == staff.pk:
        return True
    if role_prof.get("is_reviewer"):
        target_user = user or getattr(staff, "user", None)
        if target_user is not None:
            return exam_model.assessment_method.course_id_id in _get_reviewer_course_ids(
                target_user, staff
            )
    return exam_model.assessment_method.course_id_id in _get_assigned_course_ids(staff)


def _user_can_view_course_or_exam_report(user, role_prof: dict, course, program=None, exam_model: ExamModel | None = None) -> bool:
    """التحقق من صلاحية عرض تقارير المقرر أو أوراق المواصفات والقياس ضمن نطاق الوحدة/المقرر."""
    if role_prof.get("is_manager"):
        return True
    if not (role_prof.get("can_assessments") or role_prof.get("can_qa") or role_prof.get("can_reviewer")):
        return False
    if role_prof.get("is_qa_officer"):
        if program is not None:
            return can_access_program(user, program)
        return get_accessible_unit_ids(user) is None
    if role_prof.get("is_reviewer"):
        if course.pk in _get_reviewer_course_ids(user, role_prof.get("staff")):
            return True
        return bool(program is not None and can_access_program(user, program))
    if exam_model is not None:
        return _user_can_access_exam(role_prof, exam_model, user)
    return course.pk in _get_assigned_course_ids(role_prof.get("staff"))


def _resolve_course_offering_and_program(course):
    """
    استرجاع تسكين المقرر في الخطة وسلسلة الوحدات الأكاديمية؛
    وإذا كان المقرر خياراً فرعياً (elective_option) بلا تسكين مباشر، يُستنتج عبر المقرر الاختياري الأب في الخطة.
    """
    offering_qs = CourseOffering.objects.select_related(
        "study_plan__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        "academic_level",
        "domain",
    )
    offering = offering_qs.filter(course=course).first()
    if not offering and getattr(course, "parent_elective_course_id", None):
        offering = offering_qs.filter(course=course.parent_elective_course).first()

    program = (
        offering.study_plan.academic_program_id
        if offering
        else (course.domain.academic_program_id if getattr(course, "domain_id", None) else None)
    )
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or core_ctx.resolve_active_university()
    return offering, program, dept, faculty, univ


@login_required
def teacher_dashboard_view(request):
    """الصفحة الأولى (APP4): لوحة نماذج التقييم للمدرس في جميع السنوات + إسناد المدرسين للمدير."""
    role_prof, denied = _require_assessments_access(request)
    if denied:
        return denied

    staff = role_prof.get("staff")
    is_manager = role_prof["is_manager"]
    is_reviewer = bool(role_prof.get("is_reviewer"))
    is_lock_override = _is_lock_override_user(role_prof)
    if is_manager:
        assigned_course_ids = set()
    elif is_reviewer:
        assigned_course_ids = _get_reviewer_course_ids(request.user, staff)
    else:
        assigned_course_ids = _get_assigned_course_ids(staff)

    base_exams_qs = ExamModel.objects.select_related(
        "assessment_method__course_id",
        "professor",
        "academic_term",
        "academic_year",
    ).annotate(
        estimations_count=Count("estimations", distinct=True),
        questions_entered=Count(
            "questions",
            filter=~Q(questions__question_text=""),
            distinct=True,
        ),
        students_count=Count("students", distinct=True),
        student_marks_count=Count("students__question_marks", distinct=True),
    )

    if not is_manager:
        base_exams_qs = base_exams_qs.filter(
            Q(professor=staff)
            | Q(assessment_method__course_id__in=assigned_course_ids)
        ).distinct()

    year_filter = (request.GET.get("year") or "").strip()
    course_filter = (request.GET.get("course") or "").strip()

    all_visible_exams = list(
        base_exams_qs.order_by(
            "-academic_year__year_title",
            "assessment_method__course_id__course_code",
            "order",
            "pk",
        )
    )

    exams_qs = all_visible_exams
    if year_filter.isdigit():
        yf = int(year_filter)
        exams_qs = [e for e in exams_qs if e.academic_year_id == yf]
    if course_filter.isdigit():
        cf = int(course_filter)
        exams_qs = [e for e in exams_qs if e.assessment_method.course_id_id == cf]

    approved_course_ids = set(
        CourseSpecification.objects.filter(
            status=ApprovalStatus.APPROVED, is_active=True
        ).values_list("course_id_id", flat=True)
    )

    if is_manager:
        all_accessible_course_ids = set(approved_course_ids)
        all_accessible_course_ids.update(
            CourseTeachingAssignment.objects.filter(is_active=True).values_list("course_id", flat=True)
        )
        all_accessible_course_ids.update(e.assessment_method.course_id_id for e in all_visible_exams)
    else:
        all_accessible_course_ids = set(assigned_course_ids)
        all_accessible_course_ids.update(e.assessment_method.course_id_id for e in all_visible_exams)

    if course_filter.isdigit():
        cf = int(course_filter)
        course_ids_to_show = {cf} if cf in all_accessible_course_ids else set()
    else:
        course_ids_to_show = set(all_accessible_course_ids)

    courses_qs = list(
        Course.objects.filter(pk__in=course_ids_to_show).order_by("course_code", "pk")
    )

    # جلب الإسنادات لعرض العام والمدرسين على كل بطاقة مقرر
    assignments_by_course: dict[int, list[CourseTeachingAssignment]] = {}
    for asgn in (
        CourseTeachingAssignment.objects.filter(course_id__in=course_ids_to_show, is_active=True)
        .select_related("professor", "academic_year")
        .order_by("-academic_year__year_title", "professor__full_name")
    ):
        assignments_by_course.setdefault(asgn.course_id, []).append(asgn)

    exams_by_course: dict[int, list[ExamModel]] = {}
    for em in exams_qs:
        em.has_specs_flag = em.estimations_count > 0
        em.has_questions_flag = em.questions_entered > 0
        em.has_students_flag = em.students_count > 0
        em.has_marks_flag = em.student_marks_count > 0
        em.is_structure_locked_flag = bool(em.grades_locked or em.has_marks_flag)
        exams_by_course.setdefault(em.assessment_method.course_id_id, []).append(em)

    course_cards = []
    for c in courses_qs:
        c_exams = exams_by_course.get(c.pk, [])
        if year_filter.isdigit() and not c_exams:
            continue
        course_cards.append(
            {
                "course": c,
                "is_spec_approved": c.pk in approved_course_ids,
                "assignments": assignments_by_course.get(c.pk, []),
                "exams": c_exams,
                "exams_count": len(c_exams),
            }
        )

    stats = {
        "courses_count": len(all_accessible_course_ids),
        "exams_count": len(all_visible_exams),
        "specs_ready_count": sum(1 for e in all_visible_exams if e.estimations_count > 0),
        "questions_ready_count": sum(1 for e in all_visible_exams if e.questions_entered > 0),
        "outcomes_ready_count": sum(1 for e in all_visible_exams if e.student_marks_count > 0),
    }

    inst = InstitutionProfile.get_active()
    active_year_title = inst.active_academic_year if inst else ""
    all_years = list(AcademicYear.objects.order_by("-year_title"))
    default_year_obj = next(
        (y for y in all_years if active_year_title and y.year_title == active_year_title),
        all_years[0] if all_years else None,
    )

    context = {
        "portal_stage": "assessments",
        "is_lock_override": is_lock_override,
        "course_cards": course_cards,
        "stats": stats,
        "all_years": all_years,
        "all_visible_courses": list(
            Course.objects.filter(pk__in=all_accessible_course_ids).order_by("course_code", "pk")
        ),
        "year_filter": int(year_filter) if year_filter.isdigit() else None,
        "course_filter": int(course_filter) if course_filter.isdigit() else None,
        "active_year_title": active_year_title,
        "default_year_obj": default_year_obj,
    }

    if is_manager:
        context.update(
            {
                "manager_courses": list(Course.objects.order_by("course_code", "pk")),
                "manager_instructors": list(
                    AcademicStaff.objects.filter(
                        registration_status=AcademicStaff.RegistrationStatus.APPROVED
                    ).order_by("full_name")
                ),
                "teaching_assignments": list(
                    CourseTeachingAssignment.objects.select_related(
                        "course", "professor", "academic_year"
                    ).order_by("-academic_year__year_title", "course__course_code", "professor__full_name")
                ),
            }
        )

    return render(request, "assessments/portal/teacher_dashboard.html", context)


@login_required
@require_POST
def assign_course_instructor_view(request):
    """صلاحية المدير: إضافة / تفعيل إسناد مدرس لمقرر في عام دراسي."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["is_manager"]:
        messages.error(request, "هذه العملية مخصصة لمدير النظام فقط.")
        return redirect("assessments:teacher_dashboard")

    course_id = (request.POST.get("course_id") or "").strip()
    professor_id = (request.POST.get("professor_id") or "").strip()
    year_id = (request.POST.get("academic_year_id") or "").strip()

    if not (course_id.isdigit() and professor_id.isdigit() and year_id.isdigit()):
        messages.warning(request, "يرجى تحديد المقرر وأستاذ المقرر والعام الدراسي.")
        return redirect("assessments:teacher_dashboard")

    course = get_object_or_404(Course, pk=int(course_id))
    professor = get_object_or_404(AcademicStaff, pk=int(professor_id))
    academic_year = get_object_or_404(AcademicYear, pk=int(year_id))

    assignment, created = CourseTeachingAssignment.objects.get_or_create(
        course=course,
        professor=professor,
        academic_year=academic_year,
        defaults={"is_active": True, "created_by": request.user, "updated_by": request.user},
    )
    if not created:
        assignment.is_active = True
        assignment.updated_by = request.user
        assignment.save()
        messages.info(
            request,
            f"تم تفعيل إسناد المقرر ({course.course_code}) للأستاذ ({professor.full_name}) للعام ({academic_year.year_title}).",
        )
    else:
        messages.success(
            request,
            f"تم إسناد المقرر ({course.course_code}) للأستاذ ({professor.full_name}) للعام ({academic_year.year_title}) بنجاح.",
        )
    return redirect("assessments:teacher_dashboard")


@login_required
@require_POST
def toggle_teaching_assignment_view(request, assignment_id):
    """تفعيل أو تعطيل إسناد مدرس لمقرر في عام دراسي (صلاحية المدير)."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["is_manager"]:
        messages.error(request, "هذه العملية مخصصة لمدير النظام فقط.")
        return redirect("assessments:teacher_dashboard")

    assignment = get_object_or_404(CourseTeachingAssignment, pk=assignment_id)
    assignment.is_active = not assignment.is_active
    assignment.updated_by = request.user
    assignment.save()
    state_label = "تفعيل" if assignment.is_active else "تعطيل"
    messages.success(
        request,
        f"تم {state_label} إسناد ({assignment.course.course_code} — {assignment.professor.full_name}).",
    )
    return redirect("assessments:teacher_dashboard")


def _ensure_default_terms_and_active_year():
    """
    ضمان توفر الفصول الدراسية الثلاثة (أول، ثاني، تكميلي) والعام الدراسي النشط من إعدادات المؤسسة.
    """
    inst = InstitutionProfile.get_active()
    active_year_title = (inst.active_academic_year or "").strip() if inst else ""
    if active_year_title:
        AcademicYear.objects.get_or_create(year_title=active_year_title)

    default_terms = (
        (AcademicTerm.TermType.TERM1, "T1", "الفصل الأول", 1),
        (AcademicTerm.TermType.TERM2, "T2", "الفصل الثاني", 2),
        (AcademicTerm.TermType.OPTIONAL, "T3", "الفصل الثالث (التكميلي)", 3),
    )
    for t_type, t_code, t_name, t_order in default_terms:
        if not AcademicTerm.objects.filter(term_type=t_type).exists():
            AcademicTerm.objects.create(
                term_code=t_code,
                term_name=t_name,
                term_type=t_type,
                order=t_order,
            )

    years = list(AcademicYear.objects.order_by("-year_title"))
    active_year_obj = next(
        (y for y in years if active_year_title and y.year_title == active_year_title),
        years[0] if years else None,
    )
    terms = list(AcademicTerm.objects.order_by("order", "pk"))
    return years, active_year_obj, terms


@login_required
def exam_spec_setup_view(request, exam_id=None):
    """الصفحة الثانية: إعداد مواصفات نموذج التقييم (العام النشط تلقائياً، طريقة التقييم، الفصل، المواضيع، عدد الأسئلة)."""
    role_prof, denied = _require_assessments_access(request)
    if denied:
        return denied

    is_manager = role_prof["is_manager"]
    is_reviewer = bool(role_prof.get("is_reviewer"))
    staff = role_prof.get("staff")
    if is_manager:
        assigned_course_ids = set()
    elif is_reviewer:
        assigned_course_ids = _get_reviewer_course_ids(request.user, staff)
    else:
        assigned_course_ids = _get_assigned_course_ids(staff)

    exam_model = None
    if exam_id:
        exam_model = get_object_or_404(
            ExamModel.objects.select_related(
                "assessment_method__course_id",
                "academic_year",
                "academic_term",
                "professor",
            ).prefetch_related("included_topics"),
            pk=exam_id,
        )
        if not _user_can_access_exam(role_prof, exam_model, request.user):
            messages.error(request, "ليس لديك صلاحية للوصول إلى هذا النموذج.")
            return redirect("assessments:teacher_dashboard")
        if exam_model.is_structure_locked and not _is_lock_override_user(role_prof):
            messages.warning(
                request,
                "تم إقفال تعديل مواصفات هذا النموذج بعد رصد درجات الطلبة؛ يقتصر التعديل على المدير أو رئيس القسم.",
            )
            return redirect("assessments:teacher_dashboard")

    years, active_year_obj, terms = _ensure_default_terms_and_active_year()

    approved_course_ids = set(
        CourseSpecification.objects.filter(
            status=ApprovalStatus.APPROVED, is_active=True
        ).values_list("course_id_id", flat=True)
    )
    if is_manager:
        allowed_course_ids = approved_course_ids
    else:
        allowed_course_ids = approved_course_ids & assigned_course_ids

    if exam_model and exam_model.course:
        allowed_course_ids = allowed_course_ids | {exam_model.course.pk}

    allowed_courses = list(
        Course.objects.filter(pk__in=allowed_course_ids).order_by("course_code", "pk")
    )
    if not allowed_courses:
        messages.warning(
            request,
            "لا توجد مقررات معتمدة التوصيف في APP3 ومسندة إليك حالياً لإنشاء نموذج تقييم.",
        )
        return redirect("assessments:teacher_dashboard")

    # بناء كتالوج المقررات (طرق التقييم + المواضيع) لتحميلها وتبديلها ديناميكياً في الصفحة
    course_catalog = {}
    methods_qs = ActivitiesAndAssessmentMethod.objects.filter(
        course_id_id__in=allowed_course_ids
    ).order_by("course_id_id", "order", "week_due", "pk")
    topics_qs = TheoreticalTopic.objects.filter(
        course_id_id__in=allowed_course_ids
    ).order_by("course_id_id", "topic_order", "pk")

    for crs in allowed_courses:
        course_catalog[str(crs.pk)] = {"methods": [], "topics": []}
    for m in methods_qs:
        course_catalog[str(m.course_id_id)]["methods"].append(
            {
                "id": m.pk,
                "name": m.assessment_method_name,
                "mark": f"{m.mark:.2f}".rstrip("0").rstrip("."),
            }
        )
    for t in topics_qs:
        course_catalog[str(t.course_id_id)]["topics"].append(
            {
                "id": t.pk,
                "order": t.topic_order,
                "title": t.topic_units or f"موضوع {t.topic_order}",
                "lectures": t.contact_hours or t.number_of_weeks or 0,
            }
        )

    # تحديد القيم الابتدائية (في الإنشاء أو التعديل أو إعادة العرض عند خطأ)
    if exam_model:
        selected_course_id = exam_model.course.pk
        selected_year_id = exam_model.academic_year_id
        selected_term_id = exam_model.academic_term_id
        selected_method_id = exam_model.assessment_method_id
        selected_topic_ids = list(exam_model.included_topics.values_list("pk", flat=True))
        number_of_questions_val = exam_model.number_of_questions
        exam_title_val = exam_model.exam_title
    else:
        req_course = (request.GET.get("course") or "").strip()
        if req_course.isdigit() and int(req_course) in allowed_course_ids:
            selected_course_id = int(req_course)
        else:
            selected_course_id = allowed_courses[0].pk
        selected_year_id = active_year_obj.pk if active_year_obj else (years[0].pk if years else None)
        selected_term_id = terms[0].pk if terms else None
        first_methods = course_catalog[str(selected_course_id)]["methods"]
        selected_method_id = first_methods[0]["id"] if first_methods else None
        selected_topic_ids = []
        number_of_questions_val = 20
        exam_title_val = ""

    if request.method == "POST":
        post_course_raw = (request.POST.get("course_id") or "").strip()
        post_year_raw = (request.POST.get("academic_year_id") or "").strip()
        post_term_raw = (request.POST.get("academic_term_id") or "").strip()
        post_method_raw = (request.POST.get("assessment_method_id") or "").strip()
        post_nq_raw = (request.POST.get("number_of_questions") or "").strip()
        post_title = (request.POST.get("exam_title") or "").strip()[:200]
        post_topic_ids = [
            int(v) for v in request.POST.getlist("included_topics") if str(v).isdigit()
        ]

        if exam_model:
            selected_course_id = exam_model.course.pk
        elif post_course_raw.isdigit() and int(post_course_raw) in allowed_course_ids:
            selected_course_id = int(post_course_raw)

        selected_year_id = int(post_year_raw) if post_year_raw.isdigit() else selected_year_id
        selected_term_id = int(post_term_raw) if post_term_raw.isdigit() else selected_term_id
        selected_method_id = int(post_method_raw) if post_method_raw.isdigit() else None
        selected_topic_ids = post_topic_ids
        number_of_questions_val = post_nq_raw
        exam_title_val = post_title

        errors = []
        year_obj = AcademicYear.objects.filter(pk=selected_year_id).first() if selected_year_id else None
        term_obj = AcademicTerm.objects.filter(pk=selected_term_id).first() if selected_term_id else None
        course_obj = Course.objects.filter(pk=selected_course_id).first() if selected_course_id else None
        method_obj = (
            ActivitiesAndAssessmentMethod.objects.filter(
                pk=selected_method_id, course_id=course_obj
            ).first()
            if (selected_method_id and course_obj)
            else None
        )
        topic_objs = (
            list(
                TheoreticalTopic.objects.filter(
                    pk__in=post_topic_ids, course_id=course_obj
                ).order_by("topic_order", "pk")
            )
            if (post_topic_ids and course_obj)
            else []
        )

        if not year_obj:
            errors.append("يرجى اختيار العام الدراسي.")
        if not term_obj:
            errors.append("يرجى اختيار الفصل الدراسي.")
        if not course_obj or course_obj.pk not in allowed_course_ids:
            errors.append("المقرر الدراسي المختار غير متاح أو غير مسند إليك.")
        if course_obj and course_obj.pk not in approved_course_ids:
            errors.append("لا يمكن إنشاء نموذج تقييم قبل اعتماد توصيف المقرر في APP3.")
        if not method_obj:
            errors.append("يرجى اختيار طريقة تقييم صحيحة تابعة للمقرر من APP3.")
        if not topic_objs:
            errors.append("يرجى نقل موضوع واحد على الأقل إلى قائمة «المواضيع المختارة».")
        try:
            nq_int = int(post_nq_raw)
            if nq_int < 1 or nq_int > 500:
                raise ValueError
        except (TypeError, ValueError):
            nq_int = 0
            errors.append("يجب أن يكون عدد الأسئلة رقماً صحيحاً بين 1 و 500.")

        if errors:
            for err in errors:
                messages.error(request, err)
        else:
            if exam_model is None:
                exam_model = ExamModel(
                    assessment_method=method_obj,
                    professor=staff,
                    academic_year=year_obj,
                    academic_term=term_obj,
                    number_of_questions=nq_int,
                    exam_title=post_title,
                    created_by=request.user,
                    updated_by=request.user,
                )
            else:
                old_method = exam_model.assessment_method
                auto_old_title = (
                    f"{old_method.assessment_method_name} — {old_method.course_id.course_code}"
                    if old_method
                    else ""
                )
                exam_model.assessment_method = method_obj
                exam_model.academic_year = year_obj
                exam_model.academic_term = term_obj
                exam_model.number_of_questions = nq_int
                if post_title and (post_title != exam_model.exam_title or method_obj.pk == old_method.pk):
                    exam_model.exam_title = post_title
                elif not post_title or exam_model.exam_title == auto_old_title:
                    exam_model.exam_title = f"{method_obj.assessment_method_name} — {method_obj.course_id.course_code}"
                exam_model.updated_by = request.user
            exam_model.save()
            exam_model.included_topics.set(topic_objs)

            res = generate_exam_specification(exam_model)
            if res["ok"]:
                # تنبيه توضيحي لطيف إذا كان أحد المواضيع بدون تقاطع مع مخرجات طريقة التقييم
                method_cilo_ids = {c.pk for c in get_method_cilos(exam_model)}
                unaligned_topics = [
                    t.topic_order
                    for t in topic_objs
                    if not set(
                        t.theoretical_topic_mapping_course_outcomes.values_list("pk", flat=True)
                    ).intersection(method_cilo_ids)
                ]
                if unaligned_topics:
                    messages.warning(
                        request,
                        f"تنبيه: المواضيع رقم ({', '.join(str(x) for x in unaligned_topics)}) لا تملك مخرجات متقاطعة مع طريقة التقييم في APP3، فتم توزيع نصيبها احتياطياً على مخرجات الطريقة.",
                    )
                messages.success(
                    request,
                    f"تم إنشاء وحفظ جدول مواصفات الاختبار بنجاح ({res['created_count']} خلية — {res['total_questions']} سؤال / {res['total_marks']} درجة).",
                )
                return redirect("assessments:exam_spec_sheet", exam_id=exam_model.pk)
            else:
                for err in res["errors"]:
                    messages.warning(request, err)

    selected_topic_set = set(selected_topic_ids)
    current_catalog = course_catalog.get(str(selected_course_id), {"methods": [], "topics": []})
    available_topics = [t for t in current_catalog["topics"] if t["id"] not in selected_topic_set]
    selected_topics = [t for t in current_catalog["topics"] if t["id"] in selected_topic_set]

    context = {
        "portal_stage": "assessments",
        "breadcrumb_current": (
            f"تعديل مواصفات: {exam_model.exam_title or exam_model.assessment_method.assessment_method_name}"
            if exam_model
            else "إعداد مواصفات نموذج التقييم"
        ),
        "exam_model": exam_model,
        "is_edit": exam_model is not None,
        "years": years,
        "active_year_obj": active_year_obj,
        "terms": terms,
        "allowed_courses": allowed_courses,
        "selected_course_id": selected_course_id,
        "selected_year_id": selected_year_id,
        "selected_term_id": selected_term_id,
        "selected_method_id": selected_method_id,
        "current_methods": current_catalog["methods"],
        "available_topics": available_topics,
        "selected_topics": selected_topics,
        "number_of_questions_val": number_of_questions_val,
        "exam_title_val": exam_title_val,
        "course_catalog": course_catalog,
    }
    return render(request, "assessments/portal/exam_spec_setup.html", context)


@login_required
def exam_questions_setup_view(request, exam_id):
    """الصفحة الرابعة: إعداد أسئلة نموذج التقييم (الموضوع ثم المخرج ثم السؤال ثم الدرجة)."""
    role_prof, denied = _require_assessments_access(request)
    if denied:
        return denied

    exam_model = get_object_or_404(
        ExamModel.objects.select_related(
            "assessment_method__course_id",
            "academic_year",
            "academic_term",
            "professor",
        ),
        pk=exam_id,
    )
    if not _user_can_access_exam(role_prof, exam_model, request.user):
        messages.error(request, "ليس لديك صلاحية للوصول إلى هذا النموذج.")
        return redirect("assessments:teacher_dashboard")

    if exam_model.is_structure_locked and not _is_lock_override_user(role_prof):
        messages.warning(
            request,
            "تم إقفال تعديل أسئلة هذا النموذج بعد رصد درجات الطلبة؛ يقتصر التعديل على المدير أو رئيس القسم.",
        )
        return redirect("assessments:teacher_dashboard")

    if not exam_model.has_specifications:
        messages.warning(
            request,
            "لا يمكن البدء في إعداد الأسئلة إلا بعد إعداد مواصفات نموذج التقييم أولاً.",
        )
        return redirect("assessments:teacher_dashboard")

    questions = sync_exam_questions_from_estimations(exam_model)
    if not questions:
        messages.warning(
            request,
            "جدول المواصفات لا يحتوي على أسئلة محسوبة بعد؛ يرجى مراجعة إعداد المواصفات.",
        )
        return redirect("assessments:exam_spec_setup", exam_id=exam_model.pk)

    expected_total = Decimal(exam_model.total_marks or 0).quantize(Decimal("0.01"))
    submitted_texts: dict[int, str] = {}
    submitted_marks_raw: dict[int, str] = {}
    submitted_marks_dec: dict[int, Decimal] = {}
    has_validation_error = False

    if request.method == "POST":
        has_parse_error = False
        for q in questions:
            txt = (request.POST.get(f"question_text_{q.pk}") or "").strip()
            raw_mark = (request.POST.get(f"question_mark_{q.pk}") or "0").strip()
            submitted_texts[q.pk] = txt
            submitted_marks_raw[q.pk] = raw_mark
            try:
                m_val = Decimal(raw_mark)
                if m_val < 0:
                    raise InvalidOperation
            except (InvalidOperation, TypeError, ValueError):
                has_parse_error = True
                messages.error(
                    request,
                    f"درجة غير صالحة في السؤال رقم ({q.question_number}).",
                )
                break
            submitted_marks_dec[q.pk] = m_val.quantize(Decimal("0.01"))

        if not has_parse_error:
            entered_sum = sum(submitted_marks_dec.values(), Decimal("0.00")).quantize(
                Decimal("0.01")
            )
            if entered_sum > expected_total:
                has_validation_error = True
                diff_str = format_clean_number(entered_sum - expected_total)
                messages.error(
                    request,
                    f"لا يمكن حفظ النموذج: مجموع الدرجات المدخلة ({format_clean_number(entered_sum)}) "
                    f"تجاوز الدرجة الكلية المقررة للاختبار ({format_clean_number(expected_total)}) "
                    f"بزيادة قدرها ({diff_str}). يرجى تقليل الدرجات لتطابق الدرجة المقررة.",
                )
            elif entered_sum < expected_total:
                has_validation_error = True
                diff_str = format_clean_number(expected_total - entered_sum)
                messages.error(
                    request,
                    f"لا يمكن حفظ النموذج: مجموع الدرجات المدخلة ({format_clean_number(entered_sum)}) "
                    f"أقل من الدرجة الكلية المقررة للاختبار ({format_clean_number(expected_total)}) "
                    f"بنقص قدره ({diff_str}). يرجى توزيع الدرجات لتتطابق تماماً مع الدرجة المقررة.",
                )

        if not has_parse_error and not has_validation_error:
            for q in questions:
                q.question_text = submitted_texts[q.pk]
                q.mark = submitted_marks_dec[q.pk]
            Question.objects.bulk_update(questions, ["question_text", "mark"])
            for w in check_exam_questions_warnings(exam_model):
                messages.warning(request, w)
            messages.success(
                request,
                f"تم حفظ أسئلة نموذج الاختبار ({len(questions)} سؤال / {format_clean_number(expected_total)} درجة) بنجاح.",
            )
            return redirect("assessments:exam_questions_setup", exam_id=exam_model.pk)

        # في حال رفض الحفظ: نُبقي النصوص والدرجات المدخلة على الشاشة ليُعدّلها الأستاذ دون فقدان عمله
        for q in questions:
            if q.pk in submitted_texts:
                q.question_text = submitted_texts[q.pk]
            if q.pk in submitted_marks_dec:
                q.mark_display = format_clean_number(submitted_marks_dec[q.pk])
            elif q.pk in submitted_marks_raw:
                q.mark_display = submitted_marks_raw[q.pk]
            else:
                q.mark_display = format_clean_number(q.mark)
        total_entered = sum(
            (submitted_marks_dec.get(q.pk, Decimal(q.mark or 0)) for q in questions),
            Decimal("0"),
        )
    else:
        for q in questions:
            q.mark_display = format_clean_number(q.mark)
        total_entered = sum((Decimal(q.mark or 0) for q in questions), Decimal("0"))

    filled_count = sum(1 for q in questions if (q.question_text or "").strip())

    for q in questions:
        q.cell_expected_display = (
            format_clean_number(q.estimation.marks) if q.estimation_id else "—"
        )
        q.cell_q_count = (
            int(q.estimation.questions_count) if q.estimation_id else 0
        )
        q.sub_topics = list(q.topic.sub_topic.all())
        q.domain_label = q.course_outcome.get_cilo_domain_display()
        q.link_type_label = LINK_TYPE_LABELS_AR.get(
            (q.course_outcome.link_type or "").lower(),
            q.course_outcome.get_link_type_display(),
        )
        q.phrasing_guide = get_cilo_phrasing_guide(q.course_outcome.cilo_domain)
        q.assessment_strategies = [
            s.assessment_strategy_name
            for s in q.course_outcome.assessment_strategy_id.all()
        ]
        q.teaching_strategies = [
            s.teaching_strategy_name
            for s in q.course_outcome.teaching_strategy_id.all()
        ]

    context = {
        "portal_stage": "assessments",
        "breadcrumb_current": f"إعداد الأسئلة: {exam_model.exam_title or exam_model.assessment_method.assessment_method_name}",
        "exam_model": exam_model,
        "course": exam_model.course,
        "questions": questions,
        "total_questions_count": len(questions),
        "filled_count": filled_count,
        "total_entered": format_clean_number(total_entered),
        "expected_total_marks": format_clean_number(exam_model.total_marks),
        "has_questions": exam_model.has_questions,
        "warnings_now": check_exam_questions_warnings(exam_model) if request.method == "GET" else [],
    }
    return render(request, "assessments/portal/exam_questions_setup.html", context)


@login_required
@require_POST
def delete_exam_model_view(request, exam_id):
    """حذف نموذج تقييم (للمدير أو الأستاذ المصرح له) مع ما يرتبط به من تقديرات وأسئلة."""
    role_prof, denied = _require_assessments_access(request)
    if denied:
        return denied

    exam_model = get_object_or_404(
        ExamModel.objects.select_related("assessment_method__course_id"),
        pk=exam_id,
    )
    if not _user_can_access_exam(role_prof, exam_model, request.user):
        messages.error(request, "ليس لديك صلاحية لحذف هذا النموذج.")
        return redirect("assessments:teacher_dashboard")

    if exam_model.is_structure_locked and not _is_lock_override_user(role_prof):
        messages.error(
            request,
            "لا يمكن حذف نموذج الاختبار بعد رصد درجات الطلبة أو تثبيتها؛ يقتصر ذلك على المدير أو رئيس القسم.",
        )
        return redirect("assessments:teacher_dashboard")

    label = str(exam_model)
    exam_model.delete()
    messages.success(request, f"تم حذف نموذج التقييم ({label}) بنجاح.")
    return redirect("assessments:teacher_dashboard")


@login_required
def exam_grading_setup_view(request, exam_id):
    """
    الصفحة السادسة: رصد درجات الطلبة (صفحة الإعداد والإدخال المطابقة لشيت «رصد الدرجات» في الإكسل):
    - تحديد عدد الطلاب الافتراضيين كممتحنين للنموذج المحدد
    - مصفوفة إدخال درجة كل فقرة/سؤال لكل طالب
    - حفظ مؤقت للرصد + اعتماد وتثبيت الدرجات النهائي (مع قفل التعديل على الأستاذ بعد الاعتماد)
    """
    role_prof, denied = _require_assessments_access(request)
    if denied:
        return denied

    exam_model = get_object_or_404(
        ExamModel.objects.select_related(
            "assessment_method__course_id",
            "academic_year",
            "academic_term",
            "professor",
        ),
        pk=exam_id,
    )
    if not _user_can_access_exam(role_prof, exam_model, request.user):
        messages.error(request, "ليس لديك صلاحية للوصول إلى هذا النموذج.")
        return redirect("assessments:teacher_dashboard")

    if not exam_model.has_specifications:
        messages.warning(
            request,
            "لا يمكن فتح رصد الدرجات قبل إعداد مواصفات نموذج التقييم أولاً.",
        )
        return redirect("assessments:teacher_dashboard")

    if not exam_model.has_questions:
        messages.warning(
            request,
            "لا يمكن فتح رصد الدرجات قبل إعداد وإدخال أسئلة النموذج أولاً.",
        )
        return redirect("assessments:teacher_dashboard")

    can_override = _is_lock_override_user(role_prof)
    is_read_only = bool(exam_model.grades_locked and not can_override)
    grading_ctx = build_grading_sheet_context(exam_model)

    if request.method == "POST":
        action = (request.POST.get("action") or "save_draft").strip()

        if action == "unlock_grades":
            if not can_override:
                messages.error(
                    request,
                    "فك قفل رصد الدرجات مخصص فقط لمدير النظام أو رئيس القسم.",
                )
                return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)
            exam_model.grades_locked = False
            exam_model.grades_locked_at = None
            exam_model.grades_locked_by = None
            exam_model.updated_by = request.user
            exam_model.save(
                update_fields=["grades_locked", "grades_locked_at", "grades_locked_by", "updated_by"]
            )
            messages.success(
                request,
                "تم فك قفل رصد الدرجات لهذا النموذج بنجاح (صلاحية المدير / رئيس القسم).",
            )
            return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)

        if is_read_only:
            messages.error(
                request,
                "تم اعتماد وتثبيت الدرجات لهذا النموذج؛ لا يمكن لأستاذ المقرر تعديل الدرجات بعد الاعتماد (التعديل متاح للمدير أو رئيس القسم فقط).",
            )
            return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)

        if action == "generate_students":
            raw_cnt = (request.POST.get("students_count") or "").strip()
            try:
                cnt_int = int(raw_cnt)
                if cnt_int < 1 or cnt_int > 500:
                    raise ValueError
            except (TypeError, ValueError):
                messages.error(
                    request,
                    "يرجى إدخال عدد طلاب صحيح بين 1 و 500.",
                )
                return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)

            try:
                generate_virtual_students_for_exam(exam_model, cnt_int, user=request.user)
            except ValueError as exc:
                messages.error(request, str(exc))
                return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)
            messages.success(
                request,
                f"تم تجهيز ({cnt_int}) طالب افتراضي لنموذج الاختبار المحدد بنجاح.",
            )
            return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)

        if action in ("save_draft", "save_and_lock"):
            students = grading_ctx["students"]
            questions = grading_ctx["questions"]
            if not students:
                messages.warning(
                    request,
                    "يرجى تحديد عدد الطلاب وتوليدهم أولاً قبل حفظ الدرجات.",
                )
                return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)

            is_final_lock = action == "save_and_lock"
            errors: list[str] = []
            parsed_names: dict[int, str] = {}
            parsed_nums: dict[int, int] = {}
            parsed_marks: dict[tuple[int, int], Decimal | None] = {}
            raw_inputs: dict[tuple[int, int], str] = {}

            seen_nums: set[int] = set()
            for st in students:
                s_name = (request.POST.get(f"student_name_{st.pk}") or "").strip()[:150]
                if not s_name:
                    s_name = st.student_name
                parsed_names[st.pk] = s_name

                raw_num = (request.POST.get(f"student_number_{st.pk}") or "").strip()
                try:
                    num_val = int(raw_num) if raw_num else st.student_number
                    if num_val < 1:
                        raise ValueError
                except (TypeError, ValueError):
                    errors.append(f"الرقم الجامعي غير صالح للطالب ({s_name}).")
                    num_val = st.student_number
                if num_val in seen_nums:
                    errors.append(f"تكرار الرقم الجامعي ({num_val}) بين الطلبة.")
                seen_nums.add(num_val)
                parsed_nums[st.pk] = num_val

                for q in questions:
                    raw_m = (request.POST.get(f"mark_{st.pk}_{q.pk}") or "").strip()
                    raw_inputs[(st.pk, q.pk)] = raw_m
                    if raw_m == "":
                        if is_final_lock:
                            errors.append(
                                f"درجة السؤال ({q.question_number}) للطالب ({s_name}) مطلوبة قبل الاعتماد النهائي."
                            )
                        parsed_marks[(st.pk, q.pk)] = None
                        continue
                    try:
                        m_val = Decimal(raw_m).quantize(Decimal("0.01"))
                    except (InvalidOperation, TypeError, ValueError):
                        errors.append(
                            f"درجة غير صالحة للطالب ({s_name}) في السؤال رقم ({q.question_number})."
                        )
                        parsed_marks[(st.pk, q.pk)] = None
                        continue
                    if m_val < Decimal("0") or m_val > Decimal(q.mark):
                        errors.append(
                            f"درجة الطالب ({s_name}) في السؤال ({q.question_number}) هي ({format_clean_number(m_val)}) ويجب أن تكون بين 0 و({format_clean_number(q.mark)})."
                        )
                        parsed_marks[(st.pk, q.pk)] = m_val
                        continue
                    parsed_marks[(st.pk, q.pk)] = m_val

            if errors:
                for err in errors[:6]:
                    messages.error(request, err)
                if len(errors) > 6:
                    messages.error(request, f"... وتوجد ({len(errors) - 6}) ملاحظات إضافية.")
                for row in grading_ctx["student_rows"]:
                    st_id = row["student"].pk
                    row["student"].student_name = parsed_names.get(st_id, row["student"].student_name)
                    row["student"].student_number = parsed_nums.get(st_id, row["student"].student_number)
                    row_sum = Decimal("0")
                    for cell in row["cells"]:
                        q_id = cell["question_id"]
                        cell["value_display"] = raw_inputs.get((st_id, q_id), "")
                        mv = parsed_marks.get((st_id, q_id))
                        if mv is not None and mv >= 0:
                            row_sum += mv
                    row["total_display"] = format_clean_number(row_sum)
            else:
                with transaction.atomic():
                    for st in students:
                        changed = False
                        if st.student_name != parsed_names[st.pk]:
                            st.student_name = parsed_names[st.pk]
                            changed = True
                        if st.student_number != parsed_nums[st.pk]:
                            st.student_number = parsed_nums[st.pk]
                            changed = True
                        if changed:
                            st.updated_by = request.user
                            st.save(update_fields=["student_name", "student_number", "updated_by"])

                    existing_marks = {
                        (m.student_id, m.question_id): m
                        for m in StudentQuestionMark.objects.filter(student__exam_model=exam_model)
                    }
                    to_create = []
                    to_update = []
                    to_delete_ids = []
                    for st in students:
                        for q in questions:
                            key = (st.pk, q.pk)
                            val = parsed_marks.get(key)
                            cur = existing_marks.get(key)
                            if val is None:
                                if cur is not None:
                                    to_delete_ids.append(cur.pk)
                            elif cur is None:
                                to_create.append(
                                    StudentQuestionMark(
                                        student=st,
                                        question=q,
                                        mark=val,
                                        created_by=request.user,
                                        updated_by=request.user,
                                    )
                                )
                            elif cur.mark != val:
                                cur.mark = val
                                cur.updated_by = request.user
                                to_update.append(cur)

                    if to_delete_ids:
                        StudentQuestionMark.objects.filter(pk__in=to_delete_ids).delete()
                    if to_update:
                        StudentQuestionMark.objects.bulk_update(to_update, ["mark", "updated_by"])
                    if to_create:
                        StudentQuestionMark.objects.bulk_create(to_create)

                    if is_final_lock:
                        exam_model.grades_locked = True
                        exam_model.grades_locked_at = timezone.now()
                        exam_model.grades_locked_by = request.user
                        exam_model.updated_by = request.user
                        exam_model.save(
                            update_fields=[
                                "grades_locked",
                                "grades_locked_at",
                                "grades_locked_by",
                                "updated_by",
                            ]
                        )

                if is_final_lock:
                    messages.success(
                        request,
                        f"تم اعتماد وتثبيت درجات الطلبة ({len(students)} طالب) بنجاح وإقفال التعديل على أستاذ المقرر.",
                    )
                else:
                    messages.success(
                        request,
                        f"تم الحفظ المؤقت لدرجات الطلبة ({len(students)} طالب) بنجاح؛ يمكنك المتابعة أو الاعتماد النهائي عند الجاهزية.",
                    )
                return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)

    context = {
        "portal_stage": "assessments",
        "breadcrumb_current": f"رصد الدرجات: {exam_model.exam_title or exam_model.assessment_method.assessment_method_name}",
        "exam_model": exam_model,
        "course": exam_model.course,
        "can_override": can_override,
        "is_read_only": is_read_only,
        **grading_ctx,
    }
    return render(request, "assessments/portal/exam_grading_setup.html", context)


@login_required
def exam_outcomes_measurement_view(request, exam_id):
    """
    الصفحة السابعة: عرض وطباعة تقرير «قياس النواتج» المطابق تماماً لشيت الإكسل (قياس النواتج).
    """
    exam_model = get_object_or_404(
        ExamModel.objects.select_related(
            "assessment_method__course_id__parent_elective_course",
            "assessment_method__course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
            "professor",
            "academic_term",
            "academic_year",
        ),
        pk=exam_id,
    )
    course = exam_model.course
    offering, program, dept, faculty, univ = _resolve_course_offering_and_program(course)
    role_prof = get_user_role_profile(request.user)
    if not _user_can_view_course_or_exam_report(
        request.user, role_prof, course, program=program, exam_model=exam_model
    ):
        messages.error(request, "ليس لديك صلاحية للوصول إلى قياس نواتج هذا النموذج.")
        return redirect(role_prof["home_url"])

    if not exam_model.has_specifications or not exam_model.has_questions:
        messages.warning(
            request,
            "يرجى استكمال إعداد المواصفات والأسئلة ورصد الدرجات أولاً قبل عرض قياس النواتج.",
        )
        return redirect("assessments:teacher_dashboard")

    if not exam_model.has_student_marks:
        messages.warning(
            request,
            "لا يمكن عرض تقرير قياس النواتج قبل رصد درجات الطلبة في صفحة رصد الدرجات أولاً.",
        )
        return redirect("assessments:exam_grading_setup", exam_id=exam_model.pk)

    outcomes_ctx = build_exam_outcomes_measurement_context(exam_model)

    inst = InstitutionProfile.get_active()
    effective_academic_year = (
        exam_model.academic_year.year_title
        if exam_model.academic_year_id
        else (inst.active_academic_year if inst else "")
    )
    council_ar = (
        inst.accreditation_council_ar
        if (inst and inst.accreditation_council_ar)
        else ""
    )
    badge_parts = [p for p in (council_ar, course.course_code, effective_academic_year) if p]
    doc_banner_badge = " | ".join(badge_parts)

    context = {}
    if hasattr(core_ctx, "get_ssot_context"):
        context.update(core_ctx.get_ssot_context())

    context.update(
        {
            "offering": offering,
            "program": program,
            "dept": dept,
            "department": dept,
            "faculty": faculty,
            "univ": univ,
            "university": univ,
            "effective_academic_year": effective_academic_year,
            "doc_banner_badge": doc_banner_badge,
            **outcomes_ctx,
        }
    )
    return render(request, "assessments/portal/exam_outcomes_measurement.html", context)


@login_required
def exam_model_preview_view(request, exam_id):
    """الصفحة الخامسة: عرض وطباعة نموذج الاختبار النهائي بالأسئلة والدرجات."""
    role_prof, denied = _require_assessments_access(request)
    if denied:
        return denied

    exam_model = get_object_or_404(
        ExamModel.objects.select_related(
            "assessment_method__course_id__parent_elective_course",
            "assessment_method__course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
            "professor",
            "academic_term",
            "academic_year",
        ),
        pk=exam_id,
    )
    if not _user_can_access_exam(role_prof, exam_model, request.user):
        messages.error(request, "ليس لديك صلاحية للوصول إلى هذا النموذج.")
        return redirect("assessments:teacher_dashboard")

    if not exam_model.has_specifications:
        messages.warning(
            request,
            "لا يمكن عرض نموذج الاختبار قبل إعداد المواصفات وإدخال الأسئلة أولاً.",
        )
        return redirect("assessments:teacher_dashboard")

    if not exam_model.has_questions:
        messages.warning(
            request,
            "لا يمكن عرض نموذج الاختبار قبل إعداد وإدخال الأسئلة أولاً.",
        )
        return redirect("assessments:teacher_dashboard")

    course = exam_model.course
    offering, program, dept, faculty, univ = _resolve_course_offering_and_program(course)
    questions = list(
        exam_model.questions.select_related("topic", "course_outcome").order_by(
            "order", "question_number", "pk"
        )
    )
    for q in questions:
        q.mark_display = format_clean_number(q.mark)

    total_entered = sum((Decimal(q.mark or 0) for q in questions), Decimal("0"))
    inst = InstitutionProfile.get_active()
    effective_academic_year = (
        exam_model.academic_year.year_title
        if exam_model.academic_year_id
        else (inst.active_academic_year if inst else "")
    )
    council_ar = (
        inst.accreditation_council_ar
        if (inst and inst.accreditation_council_ar)
        else ""
    )
    badge_parts = [p for p in (council_ar, course.course_code, effective_academic_year) if p]
    doc_banner_badge = " | ".join(badge_parts)

    context = {}
    if hasattr(core_ctx, "get_ssot_context"):
        context.update(core_ctx.get_ssot_context())

    context.update(
        {
            "exam_model": exam_model,
            "is_lock_override": _is_lock_override_user(role_prof),
            "course": course,
            "offering": offering,
            "program": program,
            "dept": dept,
            "department": dept,
            "faculty": faculty,
            "univ": univ,
            "university": univ,
            "effective_academic_year": effective_academic_year,
            "doc_banner_badge": doc_banner_badge,
            "questions": questions,
            "total_marks_entered_display": format_clean_number(total_entered),
            "exam_total_marks_display": format_clean_number(exam_model.total_marks),
        }
    )
    return render(request, "assessments/portal/exam_model_preview.html", context)


@login_required
def exam_specification_sheet_view(request, exam_id=None):
    """عرض وطباعة «ورقة مواصفات نموذج الاختبار» (Exam Blueprint / Table of Specifications)."""
    qs = ExamModel.objects.select_related(
        "assessment_method__course_id__parent_elective_course",
        "assessment_method__course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        "professor",
        "academic_term",
        "academic_year",
    )
    if exam_id:
        exam_model = get_object_or_404(qs, pk=exam_id)
    else:
        exam_model = qs.first()
        if not exam_model:
            raise Http404("لا يوجد نموذج اختبار مسجل حالياً لعرض ورقة المواصفات.")

    course = exam_model.course
    offering, program, dept, faculty, univ = _resolve_course_offering_and_program(course)
    role_prof = get_user_role_profile(request.user)
    if not _user_can_view_course_or_exam_report(
        request.user, role_prof, course, program=program, exam_model=exam_model
    ):
        messages.error(request, "ليس لديك صلاحية للوصول إلى ورقة مواصفات هذا النموذج.")
        return redirect(role_prof["home_url"])

    if exam_id and not exam_model.has_specifications:
        messages.warning(
            request,
            "لا يمكن عرض ورقة المواصفات قبل إعداد مواصفات نموذج التقييم أولاً.",
        )
        return redirect("assessments:teacher_dashboard")

    spec_ctx = build_exam_spec_sheet_context(exam_model)

    inst = InstitutionProfile.get_active()
    effective_academic_year = (
        exam_model.academic_year.year_title
        if exam_model.academic_year_id
        else (inst.active_academic_year if inst else "")
    )
    council_ar = (
        inst.accreditation_council_ar
        if (inst and inst.accreditation_council_ar)
        else ""
    )
    badge_parts = [p for p in (council_ar, course.course_code, effective_academic_year) if p]
    doc_banner_badge = " | ".join(badge_parts)

    context = {}
    if hasattr(core_ctx, "get_ssot_context"):
        context.update(core_ctx.get_ssot_context())

    context.update(
        {
            "offering": offering,
            "program": program,
            "dept": dept,
            "department": dept,
            "faculty": faculty,
            "univ": univ,
            "university": univ,
            "effective_academic_year": effective_academic_year,
            "doc_banner_badge": doc_banner_badge,
            "is_lock_override": _is_lock_override_user(role_prof),
            **spec_ctx,
        }
    )
    return render(request, "assessments/exam_specification_sheet.html", context)


@login_required
@require_POST
def recalculate_exam_specification_view(request, exam_id):
    """تنفيذ الحساب الآلي لجدول تقدير عدد ودرجة الأسئلة بضغطة زر (POST فقط) ثم العودة لورقة المواصفات."""
    role_prof, denied = _require_assessments_access(request)
    if denied:
        return denied
    exam_model = get_object_or_404(
        ExamModel.objects.select_related("assessment_method__course_id"),
        pk=exam_id,
    )
    if not _user_can_access_exam(role_prof, exam_model, request.user):
        messages.error(request, "ليس لديك صلاحية لإعادة احتساب هذا النموذج.")
        return redirect("assessments:teacher_dashboard")
    if exam_model.is_structure_locked and not _is_lock_override_user(role_prof):
        messages.warning(
            request,
            "لا يمكن إعادة احتساب مواصفات النموذج بعد البدء في رصد درجات الطلبة؛ يقتصر ذلك على المدير أو رئيس القسم.",
        )
        return redirect("assessments:teacher_dashboard")
    if exam_model.has_student_marks:
        messages.warning(
            request,
            "لا يمكن إعادة احتساب جدول المواصفات لوجود درجات طلبة مرصودة مرتبطة بالأسئلة الحالية.",
        )
        return redirect("assessments:exam_spec_sheet", exam_id=exam_model.pk)
    result = generate_exam_specification(exam_model)
    if result["ok"]:
        if exam_model.questions.exists():
            sync_exam_questions_from_estimations(exam_model)
        messages.success(
            request,
            f"تم احتساب وتعبئة جدول المواصفات بنجاح ({result['created_count']} خلية) "
            f"بإجمالي {result['total_questions']} سؤال و{result['total_marks']} درجة.",
        )
    else:
        messages.warning(
            request,
            "تعذر احتساب جدول المواصفات: " + " ؛ ".join(result["errors"]),
        )
    return redirect("assessments:exam_spec_sheet", exam_id=exam_model.pk)


@login_required
def attainment_report_view(request, course_id=None):
    """
    عرض تقرير حالة القياس للمقرر (CILOs & PILOs) وأوراق مواصفات الاختبارات المسجلة له.
    """
    role_prof = get_user_role_profile(request.user)
    if not (role_prof["can_assessments"] or role_prof["can_qa"] or role_prof["can_reviewer"]):
        raise PermissionDenied("ليس لديك صلاحية للوصول إلى تقارير القياس.")

    course_qs = Course.objects.select_related(
        "parent_elective_course",
        "domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
    )
    if course_id:
        course = get_object_or_404(course_qs, pk=course_id)
        if not can_access_course(request.user, course):
            raise PermissionDenied("غير مصرح لك بالاطلاع على تقرير قياس مقرر خارج نطاق صلاحيتك.")
    else:
        accessible_courses = get_accessible_courses_qs(request.user)
        first_exam = (
            ExamModel.objects.filter(assessment_method__course_id__in=accessible_courses)
            .select_related("assessment_method__course_id")
            .first()
        )
        course = (
            first_exam.course
            if first_exam
            else course_qs.filter(pk__in=accessible_courses.values_list("pk", flat=True)).first()
        )
        if not course:
            raise Http404("لا يوجد مقرر دراسي مسجل حالياً ضمن نطاق صلاحيتك.")

    offering, program, dept, faculty, univ = _resolve_course_offering_and_program(course)
    if not _user_can_view_course_or_exam_report(
        request.user, role_prof, course, program=program
    ):
        raise PermissionDenied("ليس لديك صلاحية للوصول إلى تقرير القياس لهذا المقرر.")

    exam_models = list(
        ExamModel.objects.filter(assessment_method__course_id=course)
        .select_related("assessment_method", "professor", "academic_year", "academic_term")
        .order_by("order", "pk")
    )
    primary_exam = exam_models[0] if exam_models else None

    course_report = calculate_course_cilos_attainment(course)
    program_report = (
        {"pilos": calculate_program_pilos_attainment(program)}
        if program
        else {"pilos": []}
    )

    inst = InstitutionProfile.get_active()
    effective_academic_year = (
        primary_exam.academic_year.year_title
        if (primary_exam and primary_exam.academic_year_id)
        else (inst.active_academic_year if inst else "")
    )
    council_ar = (
        inst.accreditation_council_ar
        if (inst and inst.accreditation_council_ar)
        else ""
    )
    badge_parts = [p for p in (council_ar, course.course_code, effective_academic_year) if p]
    doc_banner_badge = " | ".join(badge_parts)

    context = {}
    if hasattr(core_ctx, "get_ssot_context"):
        context.update(core_ctx.get_ssot_context())

    context.update(
        {
            "course": course,
            "offering": offering,
            "program": program,
            "dept": dept,
            "department": dept,
            "faculty": faculty,
            "univ": univ,
            "university": univ,
            "effective_academic_year": effective_academic_year,
            "doc_banner_badge": doc_banner_badge,
            "exam_models": exam_models,
            "primary_exam": primary_exam,
            "course_report": course_report,
            "program_report": program_report,
        }
    )
    return render(request, "assessments/attainment_report_pdf.html", context)
