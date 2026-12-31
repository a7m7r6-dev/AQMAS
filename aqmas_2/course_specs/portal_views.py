"""
بوابة توصيف وخطط المقررات الدراسية (`course_specs/portal_views.py`)
مبنية بنفس معمارية وتصميم السجل الرسمي (`academic_structure/portal_views.py`)
وورشة توصيف البرامج (`program_specs`):
- الصفحة الرئيسية (/course-specs/): تعرض المقررات التي لها توصيف فقط.
- صفحة الإنشاء (/course-specs/create/): تستدعي كافة بيانات المقرر المتاحة
  (الهوية، خريطة المنهج PILOs، استراتيجيات التدريس والتقييم، السياسات، التقييمات، المراجع)
  لاختيارها بسهولة وإنشاء التوصيف من نفس المكان دون لوحة الأدمن.
- مساحة عمل المقرر (/course-specs/<spec_id>/): 4 تبويبات مطابقة للسجل الرسمي،
  مع مصفوفات تفاعلية متطابقة مع مصفوفات البرنامج (AJAX):
  CILOs × PILOs | CILOs × Teaching/Assessment Strategies | Content × CILOs.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Max, ProtectedError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from academic_structure.models import (
    AssessmentStrategy,
    Course,
    CurriculumMap,
    ProgramPILOs,
    TeachingStrategy,
)
from core.context_processors import get_ssot_context
from core.models import ApprovalStatus, InstitutionProfile
from core.permissions import (
    can_access_course,
    can_access_course_spec,
    get_accessible_courses_qs,
    get_accessible_programs_qs,
    get_user_role_profile,
)
from core.services import validate_course_specification
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    SubTopic,
    TargetLevel,
    TheoreticalTopic,
)
from course_specs.services.course_builder import (
    build_course_create_preview,
    create_course_specification_from_registry,
    import_selected_items_into_spec,
    pull_cilos_from_curriculum_map,
    resolve_course_defaults,
)
from course_specs.services.course_context import build_course_specification_context

_TAB_ALIASES = {
    "identity": "identity",
    "overview": "identity",
    "policies": "identity",
    "outcomes": "outcomes",
    "cilos": "outcomes",
    "content": "content",
    "plan": "content",
    "documents": "documents",
    "export": "documents",
}


def _can_create_course_spec(user) -> bool:
    prof = get_user_role_profile(user)
    return bool(prof["is_manager"] or prof["can_specifier"] or prof["is_instructor"])


def _can_edit_course_spec(user, spec: CourseSpecification) -> bool:
    prof = get_user_role_profile(user)
    if not can_access_course_spec(user, spec):
        return False
    if not (prof["is_manager"] or prof["can_specifier"] or prof["is_instructor"]):
        return False
    return bool(spec.is_editable_by_author)


def _can_review_or_approve(user, spec: CourseSpecification) -> bool:
    prof = get_user_role_profile(user)
    if not can_access_course_spec(user, spec):
        return False
    return bool(prof["is_manager"] or prof["can_reviewer"] or prof["can_qa"])


def _parse_int(raw: str | None, default: int = 0, *, min_v: int = 0, max_v: int = 999) -> int:
    try:
        n = int(str(raw or "").strip())
    except (TypeError, ValueError):
        return default
    return max(min_v, min(max_v, n))


def _parse_int_list(values) -> list[int]:
    return [int(v) for v in values if str(v).strip().isdigit()]


def _parse_decimal(raw: str | None, default: Decimal = Decimal("0")) -> Decimal:
    try:
        return Decimal(str(raw or "").strip())
    except (InvalidOperation, ValueError):
        return default


def _parse_json_body(request) -> dict:
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return request.POST.dict()


_CMAP_LEVEL_TO_LINK_TYPE = {
    "I": CourseOutcomes.LinkType.INTRODUCTORY,
    "P": CourseOutcomes.LinkType.INTERMEDIATE,
    "M/A": CourseOutcomes.LinkType.ADVANCED,
}


def _get_course_cmap_info(course: Course, study_plan=None) -> tuple[list[ProgramPILOs], dict[int, dict], dict]:
    """
    استرجاع مخرجات البرنامج المرتبطة بهذا المقرر في خريطة المنهج المعتمدة،
    مع مستوى الربط التلقائي لكل مخرج ومستوى الربط الافتراضي للمقرر.
    """
    cmap_qs = CurriculumMap.objects.filter(course=course).select_related("pilo", "study_plan")
    if study_plan is not None:
        plan_qs = cmap_qs.filter(study_plan=study_plan)
        if plan_qs.exists():
            cmap_qs = plan_qs
    else:
        active_qs = cmap_qs.filter(study_plan__is_active=True)
        if active_qs.exists():
            cmap_qs = active_qs

    pilos_by_id: dict[int, ProgramPILOs] = {}
    level_by_pilo_id: dict[int, dict] = {}
    distinct_levels: list[str] = []

    for cm in cmap_qs:
        if cm.pilo_id and cm.pilo_id not in pilos_by_id:
            pilos_by_id[cm.pilo_id] = cm.pilo
            lt = _CMAP_LEVEL_TO_LINK_TYPE.get(cm.level, CourseOutcomes.LinkType.INTERMEDIATE)
            level_by_pilo_id[cm.pilo_id] = {
                "value": lt,
                "label": cm.level,
                "cmap_level": cm.level,
            }
            if cm.level not in distinct_levels:
                distinct_levels.append(cm.level)

    if len(distinct_levels) >= 1:
        raw_lvl = distinct_levels[0]
        lt = _CMAP_LEVEL_TO_LINK_TYPE.get(raw_lvl, CourseOutcomes.LinkType.INTERMEDIATE)
        default_link = {
            "value": lt,
            "label": raw_lvl,
            "cmap_level": raw_lvl,
        }
    else:
        lt = CourseOutcomes.LinkType.INTERMEDIATE
        default_link = {
            "value": lt,
            "label": "P",
            "cmap_level": "",
        }

    sorted_pilos = sorted(
        pilos_by_id.values(),
        key=lambda p: (p.pilos_type or "", p.order or 0, p.plo_code or ""),
    )
    return sorted_pilos, level_by_pilo_id, default_link


def _get_next_cilo_codes(course: Course) -> dict[str, str]:
    """حساب الرمز التسلسلي التلقائي التالي لكل مجال (a1, a2, ..., b1, ...)."""
    existing_codes = {
        (c or "").strip().lower()
        for c in CourseOutcomes.objects.filter(course_id=course).values_list(
            "learning_outcome_code", flat=True
        )
    }
    out: dict[str, str] = {}
    for dom in ("A", "B", "C", "D"):
        idx = 1
        while f"{dom.lower()}{idx}" in existing_codes:
            idx += 1
        out[dom] = f"{dom.lower()}{idx}"
    return out


def _attach_spec_counts(specs: list[CourseSpecification], *, include_assessments: bool = False) -> None:
    """
    حساب أعداد العناصر المرتبطة بكل توصيف باستعلامات مجمّعة مستقلة (GROUP BY)
    لتفادي الضرب الديكارتي الكارثي الناتج عن دمج عدة Count(..., distinct=True) في SQL واحد.
    """
    if not specs:
        return
    spec_ids = [sp.pk for sp in specs]

    def _count_map(model):
        return dict(
            model.objects.filter(course_specification_id__in=spec_ids)
            .values("course_specification_id")
            .annotate(n=Count("pk"))
            .values_list("course_specification_id", "n")
        )

    pol_map = _count_map(CoursePolicy)
    res_map = _count_map(LearningResource)
    topic_map = _count_map(TheoreticalTopic)
    task_map = _count_map(PracticalTask)
    if include_assessments:
        ass_map = _count_map(ActivitiesAndAssessmentMethod)
        for sp in specs:
            sp.topics_count = topic_map.get(sp.pk, 0)
            sp.tasks_count = task_map.get(sp.pk, 0)
            sp.policies_count = pol_map.get(sp.pk, 0)
            sp.assessments_count = ass_map.get(sp.pk, 0)
            sp.resources_count = res_map.get(sp.pk, 0)
    else:
        cilo_map = _count_map(CourseOutcomes)
        for sp in specs:
            sp.cilos_count = cilo_map.get(sp.pk, 0)
            sp.topics_count = topic_map.get(sp.pk, 0)
            sp.tasks_count = task_map.get(sp.pk, 0)
            sp.policies_count = pol_map.get(sp.pk, 0)
            sp.resources_count = res_map.get(sp.pk, 0)


# ==============================================================================
# 1. قائمة المقررات الموصّفة (/course-specs/) — المقررات التي لها توصيف فقط
# ==============================================================================


@login_required
def course_specs_dashboard_view(request):
    """يعرض المقررات التي لها توصيف فقط ضمن نطاق صلاحية المستخدم."""
    role_prof = get_user_role_profile(request.user)
    accessible_courses_qs = get_accessible_courses_qs(request.user)
    accessible_course_ids = list(accessible_courses_qs.values_list("pk", flat=True))

    accessible_programs = list(
        get_accessible_programs_qs(request.user).order_by("order", "program_code", "pk")
    )
    filter_program = (request.GET.get("program") or "").strip()
    filter_level = (request.GET.get("level") or "").strip()
    filter_status = (request.GET.get("spec_status") or "").strip()
    search_q = (request.GET.get("q") or "").strip()

    described_specs_qs = (
        CourseSpecification.objects.filter(course_id_id__in=accessible_course_ids)
        .select_related(
            "course_id",
            "course_id__domain__academic_program_id__academic_unit_id__parent_unit_id",
            "instructor",
            "reviewed_by",
        )
        .prefetch_related(
            "course_id__course_offering__study_plan__academic_program_id__academic_unit_id__parent_unit_id"
        )
        .order_by("-is_active", "-version_number", "-pk")
    )

    primary_by_course: dict[int, CourseSpecification] = {}
    for sp in described_specs_qs:
        primary_by_course.setdefault(sp.course_id_id, sp)
    all_primary_specs = list(primary_by_course.values())

    total_described = len(all_primary_specs)
    approved_count = sum(1 for sp in all_primary_specs if sp.status == ApprovalStatus.APPROVED)
    draft_or_review_count = total_described - approved_count

    filtered_specs = []
    for sp in all_primary_specs:
        c = sp.course_id
        if filter_program.isdigit():
            pid = int(filter_program)
            in_prog = (
                (c.domain_id and c.domain and c.domain.academic_program_id_id == pid)
                or any(
                    off.study_plan and off.study_plan.academic_program_id_id == pid
                    for off in c.course_offering.all()
                )
            )
            if not in_prog:
                continue
        if filter_level.isdigit() and c.level_number != int(filter_level):
            continue
        if filter_status == "approved" and sp.status != ApprovalStatus.APPROVED:
            continue
        if filter_status == "draft" and sp.status == ApprovalStatus.APPROVED:
            continue
        if search_q:
            q_low = search_q.lower()
            hay = " ".join(
                [
                    c.course_code or "",
                    c.arabic_name or "",
                    c.english_name or "",
                    sp.prepared_by_display or "",
                ]
            ).lower()
            if q_low not in hay:
                continue
        filtered_specs.append(sp)

    filtered_specs.sort(
        key=lambda sp: (
            0 if sp.status == ApprovalStatus.APPROVED else 1,
            sp.course_id.level_number or 99,
            sp.course_id.semester_number or 99,
            sp.course_id.course_code or "",
        )
    )

    paginator = Paginator(filtered_specs, 24)
    page_obj = paginator.get_page(request.GET.get("page"))

    page_specs = list(page_obj.object_list)
    _attach_spec_counts(page_specs, include_assessments=False)

    page_course_ids = [sp.course_id_id for sp in page_specs]
    marks_rows = (
        ActivitiesAndAssessmentMethod.objects.filter(course_id_id__in=page_course_ids)
        .values_list("course_id_id", "course_specification_id", "mark")
        if page_course_ids
        else []
    )
    marks_by_course: dict[int, list[tuple[int | None, Decimal | None]]] = {}
    for cid, spid, mk in marks_rows:
        marks_by_course.setdefault(cid, []).append((spid, mk))

    course_cards = []
    for sp in page_specs:
        c = sp.course_id
        program = None
        if c.domain_id and c.domain and c.domain.academic_program_id:
            program = c.domain.academic_program_id
        else:
            off = next(iter(c.course_offering.all()), None)
            if off and off.study_plan and off.study_plan.academic_program_id:
                program = off.study_plan.academic_program_id
        dept = program.academic_unit_id if program else None
        faculty = dept.parent_unit_id if dept else None
        errs = validate_course_specification(sp)
        total_marks = sum(
            (
                (mk or Decimal("0"))
                for spid, mk in marks_by_course.get(c.pk, ())
                if spid is None or spid == sp.pk
            ),
            Decimal("0"),
        )
        course_cards.append(
            {
                "course": c,
                "spec": sp,
                "program": program,
                "dept": dept,
                "faculty": faculty,
                "is_valid": len(errs) == 0,
                "validation_count": len(errs),
                "total_marks": int(total_marks) if total_marks == total_marks.to_integral_value() else total_marks,
            }
        )

    params = request.GET.copy()
    params.pop("page", None)

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "course_specs",
            "role_prof": role_prof,
            "can_create": _can_create_course_spec(request.user),
            "course_cards": course_cards,
            "page_obj": page_obj,
            "query_prefix": params.urlencode(),
            "programs": accessible_programs,
            "level_choices": [(i, f"المستوى {i}") for i in range(1, 7)],
            "filter_program": filter_program,
            "filter_level": filter_level,
            "filter_status": filter_status,
            "search_q": search_q,
            "stats": {
                "total_described": total_described,
                "approved_count": approved_count,
                "draft_or_review_count": draft_or_review_count,
            },
        }
    )
    return render(request, "course_specs/portal/dashboard.html", context)


# ==============================================================================
# 2. صفحة إنشاء توصيف مقرر مع استدعاء جميع البيانات واختيارها بسهولة (/course-specs/create/)
# ==============================================================================


@login_required
def create_course_spec_view(request):
    """
    - GET: عرض صفحة إنشاء تفاعلية تستدعي جميع البيانات المتاحة للمقرر المختار
      (الهوية، PILOs من خريطة المنهج، استراتيجيات التدريس والتقييم، والسياسات/التقييمات/المراجع
      من توصيف مرجعي مختار) ليختار المستخدم بسهولة عبر خانات اختيار.
    - POST: إنشاء التوصيف وتعبئة جميع العناصر المختارة والتوجيه لمساحة العمل.
    """
    if not _can_create_course_spec(request.user):
        messages.error(request, "غير مصرح لك بإنشاء توصيف مقرر جديد.")
        return redirect("course_specs:dashboard")

    accessible_courses_qs = get_accessible_courses_qs(request.user)
    accessible_course_ids = list(accessible_courses_qs.values_list("pk", flat=True))
    described_ids = set(
        CourseSpecification.objects.filter(course_id_id__in=accessible_course_ids).values_list(
            "course_id_id", flat=True
        )
    )
    available_courses = list(
        accessible_courses_qs.exclude(pk__in=described_ids)
        .select_related(
            "pre_request",
            "course_request",
            "domain__academic_program_id__academic_unit_id__parent_unit_id",
        )
        .order_by("level_number", "semester_number", "course_code", "pk")
    )

    if request.method == "POST":
        raw_course_id = (request.POST.get("course_id") or "").strip()
        if not raw_course_id.isdigit():
            messages.error(request, "يرجى اختيار المقرر الدراسي أولاً.")
            return redirect("course_specs:create_spec")

        course = get_object_or_404(Course, pk=int(raw_course_id))
        if not can_access_course(request.user, course):
            messages.error(request, "غير مصرح لك بإنشاء توصيف لمقرر خارج نطاق صلاحيتك.")
            return redirect("course_specs:dashboard")

        # الحفاظ على التوافق مع الإرسال المباشر (auto_pull_cilos)
        # أو الاختيار التفصيلي (selection_mode=1) مع إلغاء الاستدعاء من أي توصيف سابق عند الإنشاء
        is_selective = request.POST.get("selection_mode") == "1"
        selected_pilo_ids = _parse_int_list(request.POST.getlist("pilo_ids")) if is_selective else None
        selected_ts_ids = (
            _parse_int_list(request.POST.getlist("teaching_strategy_ids"))
            if (is_selective and request.POST.get("has_strategy_pickers") == "1")
            else None
        )
        selected_as_ids = (
            _parse_int_list(request.POST.getlist("assessment_strategy_ids"))
            if (is_selective and request.POST.get("has_strategy_pickers") == "1")
            else None
        )

        spec, created, stats = create_course_specification_from_registry(
            course,
            user=request.user,
            academic_year=request.POST.get("academic_year"),
            language_of_teaching=request.POST.get("language_of_teaching"),
            teaching_location=request.POST.get("teaching_location"),
            prepared_by_name=request.POST.get("prepared_by_name"),
            reviewed_by_name=request.POST.get("reviewed_by_name"),
            approved_by_bodies=request.POST.get("approved_by_bodies"),
            general_description=request.POST.get("general_description"),
            course_aims=request.POST.get("course_aims"),
            auto_pull_cilos=(request.POST.get("auto_pull_cilos") == "1") if not is_selective else False,
            selected_pilo_ids=selected_pilo_ids,
            selected_teaching_ids=selected_ts_ids,
            selected_assessment_ids=selected_as_ids,
            selected_topic_ids=None,
            selected_task_ids=None,
            copy_policies_from=None,
            selected_policy_ids=None,
            copy_assessments_from=None,
            selected_assess_activity_ids=None,
            copy_resources_from=None,
            selected_resource_ids=None,
        )

        if created:
            parts = [f"تم إنشاء توصيف المقرر ({course.course_code}) بنجاح."]
            if stats["cilos_created"]:
                parts.append(f"مخرجات التعلم: {stats['cilos_created']}.")
            messages.success(request, " ".join(parts))
        else:
            messages.info(request, f"يوجد توصيف مسجّل مسبقاً للمقرر ({course.course_code})؛ تم فتحه مباشرة.")

        return redirect(f"{reverse('course_specs:course_workspace', args=[spec.pk])}?tab=identity")

    # GET: عند فتح الصفحة يكون حقل المقرر الدراسي وبياناته فارغة حتى يختار المستخدم مقرراً
    raw_selected = (request.GET.get("course_id") or "").strip()
    selected_course = None
    if raw_selected.isdigit():
        selected_course = next((c for c in available_courses if c.pk == int(raw_selected)), None)

    inst = InstitutionProfile.get_active()
    actor_staff = get_user_role_profile(request.user).get("staff")
    default_academic_year = (inst.active_academic_year if inst else "") or ""
    default_prepared_by = (actor_staff.full_name if actor_staff else "") or ""

    courses_payload = []
    for crs in available_courses:
        d = resolve_course_defaults(crs, user=request.user)
        courses_payload.append(
            {
                "id": crs.pk,
                "course_code": crs.course_code or "",
                "arabic_name": crs.arabic_name or "",
                "english_name": crs.english_name or "",
                "level_number": crs.level_number,
                "semester_number": crs.semester_number,
                "credit_hours_display": crs.credit_hours_display,
                "lecture_hours": crs.lecture_hours,
                "practical_hours": crs.practical_hours,
                "tutorial_hours": crs.tutorial_hours,
                "training_hours": crs.training_hours,
                "program_name": d["program"].program_name if d["program"] else "",
                "dept_name": d["dept"].arabic_name if d["dept"] else "",
                "faculty_name": d["faculty"].arabic_name if d["faculty"] else "",
                "pre_request_code": crs.pre_request.course_code if crs.pre_request_id else "",
                "pre_request_name": (
                    (crs.pre_request.arabic_name or crs.pre_request.english_name or "")
                    if crs.pre_request_id
                    else ""
                ),
                "course_request_code": crs.course_request.course_code if crs.course_request_id else "",
                "course_request_name": (
                    (crs.course_request.arabic_name or crs.course_request.english_name or "")
                    if crs.course_request_id
                    else ""
                ),
                "course_type_display": crs.get_course_type_display(),
                "course_source_display": crs.get_course_source_display(),
                "course_nature_display": crs.get_course_nature_display(),
                "academic_year": d["academic_year"] or default_academic_year,
                "language_of_teaching": d["language_of_teaching"] or "",
                "teaching_location": d["teaching_location"] or "",
                "prepared_by_name": default_prepared_by,
                "reviewed_by_name": d["reviewer_staff"].full_name if d["reviewer_staff"] else "",
                "approved_by_bodies": d["approved_by_bodies"] or "",
                "general_description": d["description"] or "",
            }
        )

    preview = (
        build_course_create_preview(
            selected_course,
            source_spec=None,
            allowed_specs=[],
            user=request.user,
        )
        if selected_course
        else None
    )

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "course_specs",
            "breadcrumb_current": "إنشاء توصيف مقرر جديد",
            "available_courses": available_courses,
            "courses_payload": courses_payload,
            "selected_course": selected_course,
            "source_specs": [],
            "source_spec": None,
            "preview": preview,
            "default_academic_year": default_academic_year,
            "default_prepared_by": default_prepared_by,
        }
    )
    return render(request, "course_specs/portal/create_course_spec.html", context)


@login_required
@require_POST
def delete_draft_course_spec_view(request, spec_id: int):
    """حذف مسودة توصيف مقرر فقط (دون المساس بالمقررات المعتمدة أو المستخدمة في الاختبارات)."""
    spec = get_object_or_404(CourseSpecification.objects.select_related("course_id"), pk=spec_id)
    if not _can_edit_course_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بحذف هذا التوصيف.")
        return redirect("course_specs:course_workspace", spec_id=spec.pk)
    if spec.status != ApprovalStatus.DRAFT:
        messages.warning(request, "لا يمكن حذف إلا وثائق التوصيف في حالة مسودة فقط.")
        return redirect("course_specs:course_workspace", spec_id=spec.pk)

    course = spec.course_id
    code = course.course_code
    try:
        SubTopic.objects.filter(theoretical_topic_id__course_specification=spec).delete()
        TargetLevel.objects.filter(course_outcome_id__course_specification=spec).delete()
        CourseOutcomes.objects.filter(course_specification=spec).delete()
        TheoreticalTopic.objects.filter(course_specification=spec).delete()
        PracticalTask.objects.filter(course_specification=spec).delete()
        ActivitiesAndAssessmentMethod.objects.filter(course_specification=spec).delete()
        LearningResource.objects.filter(course_specification=spec).delete()
        CoursePolicy.objects.filter(course_specification=spec).delete()
        spec.delete()
        messages.success(request, f"تم حذف مسودة توصيف المقرر ({code}).")
        return redirect("course_specs:dashboard")
    except ProtectedError:
        messages.error(
            request,
            "تعذر حذف هذه المسودة لأن بعض مواضيعها أو أنشطة التقييم مرتبطة بنماذج اختبارات في نظام التقييم.",
        )
        return redirect("course_specs:course_workspace", spec_id=spec.pk)


# ==============================================================================
# 3. نقاط الحفظ الفوري للمصفوفات (AJAX JSON — نفس معمارية program_specs/ajax_api.py)
# ==============================================================================


@login_required
@require_POST
def api_toggle_cilo_pilo(request, spec_id: int):
    """ربط أو فك ربط مخرج المقرر (CILO) بمخرج البرنامج (PILO) في مصفوفة CILOs × PILOs."""
    spec = CourseSpecification.objects.filter(pk=spec_id).select_related("course_id").first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة توصيف المقرر غير موجودة."}, status=404)
    if not _can_edit_course_spec(request.user, spec):
        return JsonResponse({"ok": False, "error": "الوثيقة مقفلة أو خارج صلاحية التعديل."}, status=403)

    payload = _parse_json_body(request)
    cilo_id = _parse_int(payload.get("cilo_id"), 0)
    pilo_id = _parse_int(payload.get("pilo_id"), 0)
    co = CourseOutcomes.objects.filter(pk=cilo_id, course_id=spec.course_id).first()
    pilo = ProgramPILOs.objects.filter(pk=pilo_id).first()
    if not co or not pilo:
        return JsonResponse({"ok": False, "error": "المخرج غير موجود."}, status=404)

    if co.pilo_id or co.curriculum_map_entry_id:
        return JsonResponse(
            {"ok": False, "error": "المخرج مرتبط ومقفل بالفعل ولا يمكن تغييره."},
            status=400,
        )

    cilo_dom = (co.cilo_domain or "")[:1].upper()
    pilo_dom = (pilo.pilos_type or "")[:1].upper()
    if pilo_dom != cilo_dom:
        return JsonResponse(
            {"ok": False, "error": "لا يمكن ربط المخرج بمخرج برنامج من مجال مختلف."},
            status=400,
        )

    study_plan = resolve_course_defaults(spec.course_id, user=request.user)["study_plan"]
    mapped_pilos, _, _ = _get_course_cmap_info(spec.course_id, study_plan=study_plan)
    if not any(mp.pk == pilo.pk for mp in mapped_pilos):
        return JsonResponse(
            {"ok": False, "error": "مخرج البرنامج المختار غير مرتبط بهذا المقرر في خريطة المنهج المعتمدة."},
            status=400,
        )

    cm = (
        CurriculumMap.objects.filter(course=spec.course_id, pilo=pilo)
        .order_by("-study_plan__is_active", "pk")
        .first()
    )
    co.pilo = pilo
    co.curriculum_map_entry = cm
    update_fields = ["pilo", "curriculum_map_entry", "updated_by", "updated"]
    if cm and cm.level:
        co.link_type = _CMAP_LEVEL_TO_LINK_TYPE.get(cm.level, co.link_type)
        update_fields.append("link_type")
    checked = True
    co.updated_by = request.user
    co.save(update_fields=update_fields)

    errs = validate_course_specification(spec)
    program = resolve_course_defaults(spec.course_id)["program"]
    program_pilo_ids = (
        set(ProgramPILOs.objects.filter(academic_program_id=program).values_list("pk", flat=True))
        if program
        else set()
    )
    linked_pilo_ids = set()
    for item in CourseOutcomes.objects.filter(course_id=spec.course_id).select_related("curriculum_map_entry"):
        pid = item.pilo_id or (
            item.curriculum_map_entry.pilo_id
            if item.curriculum_map_entry_id and item.curriculum_map_entry
            else None
        )
        if pid and pid in program_pilo_ids:
            linked_pilo_ids.add(pid)
    return JsonResponse(
        {
            "ok": True,
            "checked": checked,
            "locked": True,
            "cilo_id": co.pk,
            "selected_pilo_id": co.pilo_id,
            "pilo_code": pilo.plo_code if checked else "",
            "linked_pilos_count": len(linked_pilo_ids),
            "program_pilos_count": len(program_pilo_ids),
            "is_valid": len(errs) == 0,
            "errors_count": len(errs),
        }
    )


@login_required
@require_POST
def api_toggle_cilo_strategy(request, spec_id: int):
    """ربط أو فك ربط مخرج المقرر (CILO) باستراتيجية تدريس أو أسلوب تقييم."""
    spec = CourseSpecification.objects.filter(pk=spec_id).select_related("course_id").first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة توصيف المقرر غير موجودة."}, status=404)
    if not _can_edit_course_spec(request.user, spec):
        return JsonResponse({"ok": False, "error": "الوثيقة مقفلة أو خارج صلاحية التعديل."}, status=403)

    payload = _parse_json_body(request)
    cilo_id = _parse_int(payload.get("cilo_id"), 0)
    kind = (payload.get("kind") or "").strip().lower()
    strategy_id = _parse_int(payload.get("strategy_id"), 0)

    co = CourseOutcomes.objects.filter(pk=cilo_id, course_id=spec.course_id).first()
    if not co or kind not in ("teaching", "assessment"):
        return JsonResponse({"ok": False, "error": "بيانات الربط غير صالحة."}, status=400)

    if kind == "teaching":
        strat = TeachingStrategy.objects.filter(pk=strategy_id).first()
        rel = co.teaching_strategy_id
    else:
        strat = AssessmentStrategy.objects.filter(pk=strategy_id).first()
        rel = co.assessment_strategy_id

    if not strat:
        return JsonResponse({"ok": False, "error": "الاستراتيجية غير موجودة."}, status=404)

    if rel.filter(pk=strat.pk).exists():
        rel.remove(strat)
        checked = False
    else:
        rel.add(strat)
        checked = True

    errs = validate_course_specification(spec)
    return JsonResponse(
        {
            "ok": True,
            "checked": checked,
            "cilo_id": co.pk,
            "kind": kind,
            "strategy_id": strat.pk,
            "is_valid": len(errs) == 0,
            "errors_count": len(errs),
        }
    )


@login_required
@require_POST
def api_toggle_cilo_link(request, spec_id: int):
    """مصفوفة تغطية المحتوى للعرض فقط — يُعدّل ارتباط المخرجات من داخل كل عنصر."""
    spec = CourseSpecification.objects.filter(pk=spec_id).select_related("course_id").first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة توصيف المقرر غير موجودة."}, status=404)
    if not _can_edit_course_spec(request.user, spec):
        return JsonResponse({"ok": False, "error": "الوثيقة مقفلة أو خارج صلاحية التعديل."}, status=403)
    return JsonResponse(
        {
            "ok": False,
            "error": "مصفوفة تغطية المحتوى للعرض فقط — يمكنك تعديل المخرجات المرتبطة من داخل نموذج كل موضوع أو مهمة أو تقييم.",
        },
        status=403,
    )


# ==============================================================================
# 4. مساحة عمل توصيف المقرر (/course-specs/<spec_id>/) — 4 تبويبات نفس السجل الرسمي
# ==============================================================================


def _handle_workspace_post(request, spec: CourseSpecification, active_tab: str):
    course = spec.course_id
    action = (request.POST.get("action") or "").strip()
    tab_url = f"{reverse('course_specs:course_workspace', args=[spec.pk])}?tab={active_tab}"
    role_prof = get_user_role_profile(request.user)
    can_edit = _can_edit_course_spec(request.user, spec)
    can_review = _can_review_or_approve(request.user, spec)

    # إجراءات دورة الاعتماد
    if action == "submit_spec":
        if not can_edit:
            messages.error(request, "غير مصرح لك بإرسال هذا التوصيف.")
            return redirect(tab_url)
        errs = validate_course_specification(spec)
        if errs:
            messages.warning(request, "استكمل المتطلبات قبل الإرسال للمراجعة: " + " ؛ ".join(errs))
            return redirect(tab_url)
        spec.status = ApprovalStatus.SUBMITTED_TO_HOD
        spec.updated_by = request.user
        spec.save(update_fields=["status", "updated_by", "updated"])
        messages.success(request, "تم إرسال وثيقة توصيف المقرر للمراجعة الأكاديمية.")
        return redirect(tab_url)

    if action == "approve_spec":
        if not can_review:
            messages.error(request, "غير مصرح لك باعتماد توصيف المقرر.")
            return redirect(tab_url)
        errs = validate_course_specification(spec)
        if errs:
            messages.error(request, "تعذر الاعتماد قبل استيفاء بوابات التحقق: " + " ؛ ".join(errs))
            return redirect(tab_url)
        CourseSpecification.objects.filter(course_id=course, is_active=True).exclude(pk=spec.pk).update(
            is_active=False, status=ApprovalStatus.ARCHIVED
        )
        spec.status = ApprovalStatus.APPROVED
        spec.is_active = True
        spec.updated_by = request.user
        spec.save(update_fields=["status", "is_active", "updated_by", "updated"])
        messages.success(request, f"تم اعتماد توصيف المقرر ({course.course_code}) وتفعيله رسمياً.")
        return redirect(tab_url)

    if action == "return_spec":
        if not can_review:
            messages.error(request, "غير مصرح لك بإرجاع توصيف المقرر.")
            return redirect(tab_url)
        notes = (request.POST.get("review_notes") or "").strip()
        if not notes:
            messages.warning(request, "يجب كتابة ملاحظات التوجيه عند إرجاع التوصيف للتعديل.")
            return redirect(tab_url)
        spec.status = ApprovalStatus.RETURNED_BY_HOD
        spec.review_notes = notes
        spec.updated_by = request.user
        spec.save(update_fields=["status", "review_notes", "updated_by", "updated"])
        messages.success(request, "تم إرجاع توصيف المقرر للتعديل مع حفظ الملاحظات.")
        return redirect(tab_url)

    if action == "reopen_spec":
        if not role_prof["is_manager"]:
            messages.error(request, "إعادة فتح توصيف معتمد للتعديل مقتصرة على مدير النظام.")
            return redirect(tab_url)
        spec.status = ApprovalStatus.DRAFT
        spec.updated_by = request.user
        spec.save(update_fields=["status", "updated_by", "updated"])
        messages.success(request, "تم فتح توصيف المقرر للتعديل (مسودة).")
        return redirect(tab_url)

    if not can_edit:
        messages.warning(request, "هذا التوصيف مقفل حالياً للقراءة فقط ولا يمكن تعديل بياناته.")
        return redirect(tab_url)

    # --- التبويب 1: الهوية والبيانات والسياسات ---
    if action == "save_identity":
        spec.academic_year = (request.POST.get("academic_year") or "").strip() or None
        spec.language_of_teaching = (request.POST.get("language_of_teaching") or "").strip() or None
        spec.teaching_location = (request.POST.get("teaching_location") or "").strip() or None
        if role_prof["is_manager"]:
            spec.prepared_by_name = (request.POST.get("prepared_by_name") or "").strip() or None
            spec.reviewed_by_name = (request.POST.get("reviewed_by_name") or "").strip() or None
        spec.approved_by_bodies = (request.POST.get("approved_by_bodies") or "").strip() or None
        spec.general_description = (request.POST.get("general_description") or "").strip() or None
        spec.course_aims = (request.POST.get("course_aims") or "").strip() or None
        spec.updated_by = request.user
        spec.save()
        messages.success(request, "تم حفظ بيانات هوية ووصف المقرر بنجاح.")
        return redirect(tab_url)

    if action == "save_signatories":
        if not role_prof["is_manager"]:
            messages.error(request, "تعديل فريق الإعداد والمراجعة والاعتمادات مقتصر على مدير النظام فقط.")
            return redirect(tab_url)
        new_prepared = (request.POST.get("prepared_by_name") or "").strip() or None
        new_reviewed = (request.POST.get("reviewed_by_name") or "").strip() or None
        new_dean = (request.POST.get("faculty_dean_name") or "").strip() or None
        new_qa = (request.POST.get("qa_dean_name") or "").strip() or None
        if (
            new_reviewed
            and spec.reviewed_by_id
            and spec.reviewed_by
            and new_reviewed != (spec.reviewed_by.full_name or "").strip()
        ):
            spec.reviewed_by = None
        spec.prepared_by_name = new_prepared
        spec.reviewed_by_name = new_reviewed
        spec.faculty_dean_name = new_dean
        spec.qa_dean_name = new_qa
        spec.updated_by = request.user
        spec.save()
        messages.success(request, "تم تحديث فريق الإعداد والمراجعة والاعتمادات بنجاح.")
        return redirect(tab_url)

    if action == "add_policy":
        title = (request.POST.get("course_policy_title") or "").strip()
        desc = (request.POST.get("description") or "").strip()
        if not title:
            messages.warning(request, "يرجى إدخال عنوان السياسة.")
        else:
            CoursePolicy.objects.create(
                course_id=course,
                course_specification=spec,
                course_policy_title=title,
                description=desc,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, "تمت إضافة سياسة المقرر.")
        return redirect(tab_url)

    if action == "update_policy":
        pk = _parse_int(request.POST.get("item_id"))
        pol = CoursePolicy.objects.filter(pk=pk, course_id=course).first()
        if pol:
            title = (request.POST.get("course_policy_title") or "").strip()
            desc = (request.POST.get("description") or "").strip()
            if not title:
                messages.warning(request, "يرجى إدخال عنوان السياسة.")
            else:
                pol.course_policy_title = title
                pol.description = desc
                pol.updated_by = request.user
                pol.save()
                messages.success(request, "تم تحديث سياسة المقرر.")
        return redirect(tab_url)

    if action == "delete_policy":
        CoursePolicy.objects.filter(pk=_parse_int(request.POST.get("item_id")), course_id=course).delete()
        messages.success(request, "تم حذف السياسة.")
        return redirect(tab_url)

    # --- التبويب 2: المخرجات والمواءمات (CILOs) ---
    if action == "pull_cilos":
        include_all = request.POST.get("include_all") == "1"
        cnt = pull_cilos_from_curriculum_map(
            spec,
            include_all_program_pilos=include_all,
            user=request.user,
        )
        if cnt:
            lbl = "جميع مخرجات البرنامج الناقصة" if include_all else "خريطة المنهج المعتمدة"
            messages.success(request, f"تم استدعاء ({cnt}) مخرجات تعلم جديدة من {lbl}.")
        else:
            messages.info(request, "جميع المخرجات مضافة بالفعل ولا توجد مخرجات إضافية ناقصة.")
        return redirect(tab_url)

    if action == "add_cilo":
        dom = (request.POST.get("cilo_domain") or "").strip()[:1].upper()
        text = (request.POST.get("learning_outcome_text") or "").strip()
        pilo_id = _parse_int(request.POST.get("pilo_id"))
        st_pct = _parse_decimal(request.POST.get("student_percentage"), Decimal("70"))
        gr_pct = _parse_decimal(request.POST.get("grade_percentage"), Decimal("50"))
        if dom not in ("A", "B", "C", "D"):
            messages.warning(request, "يرجى اختيار المجال أولاً.")
        elif not pilo_id:
            messages.warning(request, "يرجى اختيار مخرج البرنامج (PILO) أولاً.")
        elif not text:
            messages.warning(request, "يرجى إدخال نص مخرج التعلم.")
        else:
            study_plan = resolve_course_defaults(course, user=request.user)["study_plan"]
            mapped_pilos, level_by_pilo_id, default_link = _get_course_cmap_info(
                course, study_plan=study_plan
            )
            pilo_obj = None
            cm = None
            if pilo_id:
                pilo_obj = next((p for p in mapped_pilos if p.pk == pilo_id), None)
                if pilo_obj is None:
                    messages.warning(
                        request,
                        "مخرج البرنامج المختار غير مرتبط بهذا المقرر في خريطة المنهج المعتمدة.",
                    )
                    return redirect(tab_url)
                cm = (
                    CurriculumMap.objects.filter(course=course, pilo=pilo_obj)
                    .order_by("-study_plan__is_active", "pk")
                    .first()
                )
            code = _get_next_cilo_codes(course)[dom]
            if cm and cm.level:
                link_type = _CMAP_LEVEL_TO_LINK_TYPE.get(cm.level, default_link["value"])
            elif pilo_obj and pilo_obj.pk in level_by_pilo_id:
                link_type = level_by_pilo_id[pilo_obj.pk]["value"]
            else:
                link_type = default_link["value"]

            co = CourseOutcomes.objects.create(
                course_id=course,
                course_specification=spec,
                pilo=pilo_obj,
                curriculum_map_entry=cm,
                cilo_domain=dom,
                learning_outcome_code=code,
                learning_outcome_text=text,
                link_type=link_type,
                created_by=request.user,
                updated_by=request.user,
            )
            ts_ids = _parse_int_list(request.POST.getlist("teaching_strategy_ids"))
            as_ids = _parse_int_list(request.POST.getlist("assessment_strategy_ids"))
            if ts_ids:
                co.teaching_strategy_id.set(TeachingStrategy.objects.filter(pk__in=ts_ids))
            if as_ids:
                co.assessment_strategy_id.set(AssessmentStrategy.objects.filter(pk__in=as_ids))
            TargetLevel.objects.create(
                course_outcome_id=co,
                student_percentage=st_pct,
                grade_percentage=gr_pct,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة مخرج التعلم ({code}).")
        return redirect(tab_url)

    if action == "update_cilo":
        pk = _parse_int(request.POST.get("item_id"))
        co = CourseOutcomes.objects.filter(pk=pk, course_id=course).first()
        if co:
            dom = (request.POST.get("cilo_domain") or "").strip()[:1].upper()
            new_text = (request.POST.get("learning_outcome_text") or "").strip()
            pilo_id = _parse_int(request.POST.get("pilo_id"))
            if dom not in ("A", "B", "C", "D"):
                messages.warning(request, "يرجى اختيار المجال أولاً.")
                return redirect(tab_url)
            if not new_text:
                messages.warning(request, "يرجى إدخال نص مخرج التعلم.")
                return redirect(tab_url)

            study_plan = resolve_course_defaults(course, user=request.user)["study_plan"]
            mapped_pilos, level_by_pilo_id, default_link = _get_course_cmap_info(
                course, study_plan=study_plan
            )
            pilo_obj = None
            cm = None
            if pilo_id:
                pilo_obj = next((p for p in mapped_pilos if p.pk == pilo_id), None)
                if pilo_obj is None:
                    messages.warning(
                        request,
                        "مخرج البرنامج المختار غير مرتبط بهذا المقرر في خريطة المنهج المعتمدة.",
                    )
                    return redirect(tab_url)
                cm = (
                    CurriculumMap.objects.filter(course=course, pilo=pilo_obj)
                    .order_by("-study_plan__is_active", "pk")
                    .first()
                )

            if dom != (co.cilo_domain or "")[:1].upper():
                co.learning_outcome_code = _get_next_cilo_codes(course)[dom]
            co.cilo_domain = dom
            co.learning_outcome_text = new_text
            co.pilo = pilo_obj
            co.curriculum_map_entry = cm
            if cm and cm.level:
                co.link_type = _CMAP_LEVEL_TO_LINK_TYPE.get(cm.level, default_link["value"])
            elif pilo_obj and pilo_obj.pk in level_by_pilo_id:
                co.link_type = level_by_pilo_id[pilo_obj.pk]["value"]
            else:
                co.link_type = default_link["value"]

            co.updated_by = request.user
            co.save()
            st_pct = _parse_decimal(request.POST.get("student_percentage"), Decimal("70"))
            gr_pct = _parse_decimal(request.POST.get("grade_percentage"), Decimal("50"))
            TargetLevel.objects.update_or_create(
                course_outcome_id=co,
                defaults={"student_percentage": st_pct, "grade_percentage": gr_pct, "updated_by": request.user},
            )
            messages.success(request, f"تم تحديث المخرج ({co.learning_outcome_code}).")
        return redirect(tab_url)

    if action == "delete_cilo":
        pk = _parse_int(request.POST.get("item_id"))
        co = CourseOutcomes.objects.filter(pk=pk, course_id=course).first()
        if co:
            try:
                TargetLevel.objects.filter(course_outcome_id=co).delete()
                co.delete()
                messages.success(request, "تم حذف مخرج التعلم.")
            except ProtectedError:
                messages.error(request, "تعذر حذف هذا المخرج لارتباطه بأسئلة اختبارات في نظام التقييم.")
        return redirect(tab_url)

    # --- التبويب 3: المحتوى والتقييم والمراجع ---
    if action == "import_content_items":
        accessible_course_ids = list(get_accessible_courses_qs(request.user).values_list("pk", flat=True))
        allowed_course_ids = set(
            CourseSpecification.objects.filter(course_id_id__in=accessible_course_ids)
            .exclude(pk=spec.pk)
            .values_list("course_id_id", flat=True)
        )
        sel_topic_ids = list(
            TheoreticalTopic.objects.filter(
                pk__in=_parse_int_list(request.POST.getlist("topic_ids")),
                course_id_id__in=allowed_course_ids,
            ).values_list("pk", flat=True)
        )
        if (course.practical_hours or 0) > 0:
            sel_task_ids = list(
                PracticalTask.objects.filter(
                    pk__in=_parse_int_list(request.POST.getlist("task_ids")),
                    course_id_id__in=allowed_course_ids,
                ).values_list("pk", flat=True)
            )
        else:
            sel_task_ids = []
        sel_act_ids = list(
            ActivitiesAndAssessmentMethod.objects.filter(
                pk__in=_parse_int_list(request.POST.getlist("assessment_activity_ids")),
                course_id_id__in=allowed_course_ids,
            ).values_list("pk", flat=True)
        )
        sel_res_ids = list(
            LearningResource.objects.filter(
                pk__in=_parse_int_list(request.POST.getlist("resource_ids")),
                course_id_id__in=allowed_course_ids,
            ).values_list("pk", flat=True)
        )
        sel_pol_ids = list(
            CoursePolicy.objects.filter(
                pk__in=_parse_int_list(request.POST.getlist("policy_ids")),
                course_id_id__in=allowed_course_ids,
            ).values_list("pk", flat=True)
        )
        stats = import_selected_items_into_spec(
            spec,
            user=request.user,
            selected_topic_ids=sel_topic_ids,
            selected_task_ids=sel_task_ids,
            selected_assess_activity_ids=sel_act_ids,
            selected_resource_ids=sel_res_ids,
            selected_policy_ids=sel_pol_ids,
            skip_duplicates=True,
        )
        parts = []
        if stats["topics_copied"]:
            parts.append(f"مواضيع نظرية: {stats['topics_copied']} (فرعية: {stats['subtopics_copied']})")
        if stats["tasks_copied"]:
            parts.append(f"مهام عملية: {stats['tasks_copied']}")
        if stats["assessments_copied"]:
            parts.append(f"أنشطة تقييم: {stats['assessments_copied']}")
        if stats["resources_copied"]:
            parts.append(f"مراجع: {stats['resources_copied']}")
        if stats["policies_copied"]:
            parts.append(f"سياسات: {stats['policies_copied']}")
        if parts:
            messages.success(request, "تم استيراد العناصر المحددة بنجاح — " + " · ".join(parts) + ".")
        else:
            messages.info(request, "لم يتم تحديد عناصر جديدة للاستيراد (أو العناصر المختارة مضافة مسبقاً).")
        return redirect(tab_url)

    if action == "add_topic":
        title = (request.POST.get("topic_units") or "").strip()
        raw_weeks = (request.POST.get("number_of_weeks") or "").strip()
        if not title:
            messages.warning(request, "يرجى إدخال عنوان الموضوع النظري.")
        elif not raw_weeks.isdigit() or int(raw_weeks) < 1:
            messages.warning(request, "يرجى إدخال عدد الأسابيع (1 على الأقل).")
        else:
            weeks = min(int(raw_weeks), 30)
            t_order = (
                TheoreticalTopic.objects.filter(course_id=course).aggregate(m=Max("topic_order"))["m"] or 0
            ) + 1
            unit_hours = (course.practical_hours or 0) or (course.lecture_hours or 0)
            contact_hours = weeks * unit_hours
            topic = TheoreticalTopic.objects.create(
                course_id=course,
                course_specification=spec,
                topic_order=t_order,
                topic_units=title,
                number_of_weeks=weeks,
                contact_hours=contact_hours,
                order=t_order,
                created_by=request.user,
                updated_by=request.user,
            )
            cilo_ids = _parse_int_list(request.POST.getlist("cilo_ids"))
            if cilo_ids:
                topic.theoretical_topic_mapping_course_outcomes.set(
                    CourseOutcomes.objects.filter(pk__in=cilo_ids, course_id=course)
                )
            messages.success(request, f"تمت إضافة الموضوع النظري ({t_order}).")
        return redirect(tab_url)

    if action == "update_topic":
        pk = _parse_int(request.POST.get("item_id"))
        topic = TheoreticalTopic.objects.filter(pk=pk, course_id=course).first()
        if topic:
            title = (request.POST.get("topic_units") or "").strip()
            raw_weeks = (request.POST.get("number_of_weeks") or "").strip()
            if not title:
                messages.warning(request, "يرجى إدخال عنوان الموضوع النظري.")
            elif not raw_weeks.isdigit() or int(raw_weeks) < 1:
                messages.warning(request, "يرجى إدخال عدد الأسابيع (1 على الأقل).")
            else:
                weeks = min(int(raw_weeks), 30)
                topic.topic_units = title
                topic.number_of_weeks = weeks
                unit_hours = (course.practical_hours or 0) or (course.lecture_hours or 0)
                topic.contact_hours = weeks * unit_hours
                topic.updated_by = request.user
                topic.save()
                cilo_ids = _parse_int_list(request.POST.getlist("cilo_ids"))
                topic.theoretical_topic_mapping_course_outcomes.set(
                    CourseOutcomes.objects.filter(pk__in=cilo_ids, course_id=course)
                )
                messages.success(request, f"تم تحديث الموضوع النظري ({topic.topic_order}).")
        return redirect(tab_url)

    if action == "delete_topic":
        pk = _parse_int(request.POST.get("item_id"))
        topic = TheoreticalTopic.objects.filter(pk=pk, course_id=course).first()
        if topic:
            try:
                topic.sub_topic.all().delete()
                topic.delete()
                messages.success(request, "تم حذف الموضوع النظري.")
            except ProtectedError:
                messages.error(request, "تعذر حذف هذا الموضوع لارتباطه بنموذج اختبار في نظام التقييم.")
        return redirect(tab_url)

    if action == "add_subtopic":
        topic = TheoreticalTopic.objects.filter(pk=_parse_int(request.POST.get("topic_id")), course_id=course).first()
        sub_title = (request.POST.get("sub_title") or "").strip()
        if topic and sub_title:
            SubTopic.objects.update_or_create(
                theoretical_topic_id=topic,
                sub_title=sub_title,
                defaults={"sub_text": (request.POST.get("sub_text") or "").strip(), "updated_by": request.user},
            )
            messages.success(request, "تمت إضافة الموضوع الفرعي.")
        return redirect(tab_url)

    if action == "delete_subtopic":
        SubTopic.objects.filter(pk=_parse_int(request.POST.get("item_id")), theoretical_topic_id__course_id=course).delete()
        messages.success(request, "تم حذف الموضوع الفرعي.")
        return redirect(tab_url)

    if action == "add_task":
        if (course.practical_hours or 0) <= 0:
            messages.warning(request, "هذا المقرر ليس لديه ساعات عملي لإضافة مهام وتجارب عملية.")
            return redirect(tab_url)
        desc = (request.POST.get("task_description") or "").strip()
        raw_weeks = (request.POST.get("number_of_weeks") or "").strip()
        if not desc:
            messages.warning(request, "يرجى إدخال وصف المهمة العملية.")
        elif not raw_weeks.isdigit() or int(raw_weeks) < 1:
            messages.warning(request, "يرجى إدخال عدد الأسابيع (1 على الأقل).")
        else:
            weeks = min(int(raw_weeks), 30)
            pt_order = (
                PracticalTask.objects.filter(course_id=course).aggregate(m=Max("task_order"))["m"] or 0
            ) + 1
            contact_hours = weeks * (course.practical_hours or 0)
            cilo_ids = _parse_int_list(request.POST.getlist("cilo_ids"))
            sel_cilos = list(CourseOutcomes.objects.filter(pk__in=cilo_ids, course_id=course))
            task = PracticalTask.objects.create(
                course_id=course,
                course_specification=spec,
                task_order=pt_order,
                task_description=desc,
                number_of_weeks=weeks,
                contact_hours=contact_hours,
                cilos=", ".join(sorted(c.learning_outcome_code for c in sel_cilos)),
                order=pt_order,
                created_by=request.user,
                updated_by=request.user,
            )
            if sel_cilos:
                task.practical_task_mapping.set(sel_cilos)
            messages.success(request, f"تمت إضافة المهمة العملية ({pt_order}).")
        return redirect(tab_url)

    if action == "update_task":
        if (course.practical_hours or 0) <= 0:
            messages.warning(request, "هذا المقرر ليس لديه ساعات عملي لتعديل مهام عملية.")
            return redirect(tab_url)
        pk = _parse_int(request.POST.get("item_id"))
        task = PracticalTask.objects.filter(pk=pk, course_id=course).first()
        if task:
            desc = (request.POST.get("task_description") or "").strip()
            raw_weeks = (request.POST.get("number_of_weeks") or "").strip()
            if not desc:
                messages.warning(request, "يرجى إدخال وصف المهمة العملية.")
            elif not raw_weeks.isdigit() or int(raw_weeks) < 1:
                messages.warning(request, "يرجى إدخال عدد الأسابيع (1 على الأقل).")
            else:
                weeks = min(int(raw_weeks), 30)
                cilo_ids = _parse_int_list(request.POST.getlist("cilo_ids"))
                sel_cilos = list(CourseOutcomes.objects.filter(pk__in=cilo_ids, course_id=course))
                task.task_description = desc
                task.number_of_weeks = weeks
                task.contact_hours = weeks * (course.practical_hours or 0)
                task.cilos = ", ".join(sorted(c.learning_outcome_code for c in sel_cilos))
                task.updated_by = request.user
                task.save()
                task.practical_task_mapping.set(sel_cilos)
                messages.success(request, f"تم تحديث المهمة العملية ({task.task_order}).")
        return redirect(tab_url)

    if action == "delete_task":
        PracticalTask.objects.filter(pk=_parse_int(request.POST.get("item_id")), course_id=course).delete()
        messages.success(request, "تم حذف المهمة العملية.")
        return redirect(tab_url)

    if action == "add_assessment":
        name = (request.POST.get("assessment_method_name") or "").strip()
        raw_mark = (request.POST.get("mark") or "").strip()
        sel_weeks = sorted({
            int(str(w).strip())
            for w in request.POST.getlist("week_due_numbers")
            if str(w).strip().isdigit() and 1 <= int(str(w).strip()) <= 16
        })
        try:
            parsed_mark = Decimal(raw_mark) if raw_mark else None
        except InvalidOperation:
            parsed_mark = None
        if not name:
            messages.warning(request, "يرجى إدخال اسم نشاط التقييم.")
        elif parsed_mark is None or parsed_mark <= 0 or parsed_mark > 100:
            messages.warning(request, "يرجى إدخال الدرجة (أكبر من 0 وحتى 100).")
        elif not sel_weeks:
            messages.warning(request, "يرجى اختيار أسبوع واحد على الأقل من التقويم.")
        else:
            week_due = sel_weeks[0]
            week_due_label = (
                f"Week {sel_weeks[0]}"
                if len(sel_weeks) == 1
                else ", ".join(f"W{w}" for w in sel_weeks)
            )
            mark = parsed_mark
            pct = _parse_decimal(request.POST.get("percentage"), mark)
            act = ActivitiesAndAssessmentMethod.objects.create(
                course_id=course,
                course_specification=spec,
                assessment_method_name=name,
                week_due=week_due,
                week_due_label=week_due_label,
                mark=mark,
                percentage=pct,
                created_by=request.user,
                updated_by=request.user,
            )
            cilo_ids = _parse_int_list(request.POST.getlist("cilo_ids"))
            if cilo_ids:
                act.activities_assessment_mapping.set(
                    CourseOutcomes.objects.filter(pk__in=cilo_ids, course_id=course)
                )
            messages.success(request, f"تمت إضافة نشاط التقييم ({name}).")
        return redirect(tab_url)

    if action == "update_assessment":
        pk = _parse_int(request.POST.get("item_id"))
        act = ActivitiesAndAssessmentMethod.objects.filter(pk=pk, course_id=course).first()
        if act:
            name = (request.POST.get("assessment_method_name") or "").strip()
            raw_mark = (request.POST.get("mark") or "").strip()
            sel_weeks = sorted({
                int(str(w).strip())
                for w in request.POST.getlist("week_due_numbers")
                if str(w).strip().isdigit() and 1 <= int(str(w).strip()) <= 16
            })
            try:
                parsed_mark = Decimal(raw_mark) if raw_mark else None
            except InvalidOperation:
                parsed_mark = None
            if not name:
                messages.warning(request, "يرجى إدخال اسم نشاط التقييم.")
            elif parsed_mark is None or parsed_mark <= 0 or parsed_mark > 100:
                messages.warning(request, "يرجى إدخال الدرجة (أكبر من 0 وحتى 100).")
            elif not sel_weeks:
                messages.warning(request, "يرجى اختيار أسبوع واحد على الأقل من التقويم.")
            else:
                act.assessment_method_name = name[:150]
                act.week_due = sel_weeks[0]
                act.week_due_label = (
                    f"Week {sel_weeks[0]}"
                    if len(sel_weeks) == 1
                    else ", ".join(f"W{w}" for w in sel_weeks)
                )
                act.mark = parsed_mark
                act.percentage = _parse_decimal(request.POST.get("percentage"), parsed_mark)
                act.updated_by = request.user
                act.save()
                cilo_ids = _parse_int_list(request.POST.getlist("cilo_ids"))
                act.activities_assessment_mapping.set(
                    CourseOutcomes.objects.filter(pk__in=cilo_ids, course_id=course)
                )
                messages.success(request, f"تم تحديث نشاط التقييم ({act.assessment_method_name}).")
        return redirect(tab_url)

    if action == "delete_assessment":
        act = ActivitiesAndAssessmentMethod.objects.filter(pk=_parse_int(request.POST.get("item_id")), course_id=course).first()
        if act:
            try:
                act.delete()
                messages.success(request, "تم حذف نشاط التقييم.")
            except ProtectedError:
                messages.error(request, "تعذر حذف نشاط التقييم لارتباطه بنماذج اختبارات في نظام التقييم.")
        return redirect(tab_url)

    if action == "add_resource":
        title = (request.POST.get("resource_title") or "").strip()
        src_type = (request.POST.get("source_type") or LearningResource.SourcesTypes.ONE).strip()
        if not title:
            messages.warning(request, "يرجى إدخال عنوان المرجع.")
        else:
            LearningResource.objects.create(
                course_id=course,
                course_specification=spec,
                source_type=src_type,
                resource_title=title[:150],
                resource_details=(request.POST.get("resource_details") or "").strip(),
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, "تمت إضافة المرجع بنجاح.")
        return redirect(tab_url)

    if action == "update_resource":
        pk = _parse_int(request.POST.get("item_id"))
        res_obj = LearningResource.objects.filter(pk=pk, course_id=course).first()
        if res_obj:
            title = (request.POST.get("resource_title") or "").strip()
            src_type = (request.POST.get("source_type") or "").strip()
            valid_types = {v for v, _ in LearningResource.SourcesTypes.choices}
            if not title:
                messages.warning(request, "يرجى إدخال عنوان المرجع.")
            else:
                if src_type in valid_types:
                    res_obj.source_type = src_type
                res_obj.resource_title = title[:150]
                res_obj.resource_details = (request.POST.get("resource_details") or "").strip()
                res_obj.updated_by = request.user
                res_obj.save()
                messages.success(request, "تم تحديث المرجع بنجاح.")
        return redirect(tab_url)

    if action == "delete_resource":
        LearningResource.objects.filter(pk=_parse_int(request.POST.get("item_id")), course_id=course).delete()
        messages.success(request, "تم حذف المرجع.")
        return redirect(tab_url)

    messages.info(request, "لم يتم تنفيذ أي إجراء.")
    return redirect(tab_url)


@login_required
def course_workspace_view(request, spec_id: int):
    """مساحة عمل ومواصفات المقرر الدراسي (4 تبويبات مطابقة للسجل الرسمي + مصفوفات البرنامج)."""
    spec = get_object_or_404(
        CourseSpecification.objects.select_related(
            "course_id",
            "course_id__parent_elective_course",
            "course_id__pre_request",
            "course_id__course_request",
            "course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
            "instructor",
            "instructor__user",
            "reviewed_by",
        ),
        pk=spec_id,
    )
    if not can_access_course_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بالوصول إلى توصيف مقرر خارج نطاق صلاحيتك.")
        return redirect("course_specs:dashboard")

    raw_tab = (request.GET.get("tab") or "identity").strip().lower()
    active_tab = _TAB_ALIASES.get(raw_tab, "identity")

    if request.method == "POST":
        return _handle_workspace_post(request, spec, active_tab)

    context = build_course_specification_context(
        spec, lang="ar", mode="all", include_attainment=False
    )
    program = context["program"]
    cilos = context["cilos"]

    program_pilos = (
        list(
            ProgramPILOs.objects.filter(academic_program_id=program).order_by(
                "pilos_type", "order", "plo_code"
            )
        )
        if program
        else []
    )
    course_mapped_pilos, course_pilo_levels_raw, default_course_link_type = _get_course_cmap_info(
        spec.course_id, study_plan=context.get("study_plan")
    )
    course_pilo_levels = {str(k): v for k, v in course_pilo_levels_raw.items()}
    next_cilo_codes = _get_next_cilo_codes(spec.course_id)
    next_topic_order = (
        TheoreticalTopic.objects.filter(course_id=spec.course_id).aggregate(m=Max("topic_order"))["m"] or 0
    ) + 1
    next_task_order = (
        PracticalTask.objects.filter(course_id=spec.course_id).aggregate(m=Max("task_order"))["m"] or 0
    ) + 1
    topic_unit_hours = (spec.course_id.practical_hours or 0) or (spec.course_id.lecture_hours or 0)
    assessment_name_suggestions = [
        "Homework",
        "Quizzes",
        "Group Project",
        "Mid-term Exam (theoretical)",
        "Reports and projects evaluation (practical)",
        "Final-term Exam (theoretical)",
    ]
    program_teaching_strategies = (
        list(TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))
        if program
        else []
    )
    program_assessment_strategies = (
        list(AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))
        if program
        else []
    )

    # شريط تغطية المجالات الأربعة (مطابق لـ step4_outcomes.html)
    domain_counts = {"A": 0, "B": 0, "C": 0, "D": 0}
    for co in cilos:
        dk = (co.cilo_domain or "A")[:1].upper()
        if dk in domain_counts:
            domain_counts[dk] += 1
    cilo_domain_buckets = [{"code": k, "count": domain_counts[k]} for k in ("A", "B", "C", "D")]

    # مصفوفة 1: CILOs × PILOs (مطابقة لمصفوفة PO × PILO في البرامج)
    course_mapped_pilo_ids = {p.pk for p in course_mapped_pilos}
    cilo_pilo_matrix_rows = []
    for co in cilos:
        linked_pilo_id = co.pilo_id or (
            co.curriculum_map_entry.pilo_id
            if co.curriculum_map_entry_id and co.curriculum_map_entry
            else None
        )
        cilo_dom = (co.cilo_domain or "")[:1].upper()
        is_row_locked = bool(linked_pilo_id)
        lvl_info = (
            course_pilo_levels_raw.get(linked_pilo_id)
            if linked_pilo_id and linked_pilo_id in course_pilo_levels_raw
            else default_course_link_type
        )
        cilo_pilo_matrix_rows.append(
            {
                "cilo": co,
                "linked_pilo_id": linked_pilo_id,
                "is_locked": is_row_locked,
                "link_level_label": lvl_info["label"],
                "link_type_value": lvl_info["value"],
                "cells": [
                    {
                        "pilo": p,
                        "checked": (p.pk == linked_pilo_id),
                        "can_select": (
                            (not is_row_locked)
                            and (p.pk in course_mapped_pilo_ids)
                            and ((p.pilos_type or "")[:1].upper() == cilo_dom)
                        ),
                    }
                    for p in program_pilos
                ],
            }
        )

    # مصفوفة 2: CILOs × طرق التدريس والتقييم (مطابقة لـ aq-chip-toggle في البرامج)
    cilo_strategy_matrix_rows = []
    for co in cilos:
        ts_ids = {t.pk for t in co.teaching_strategy_id.all()}
        as_ids = {a.pk for a in co.assessment_strategy_id.all()}
        cilo_strategy_matrix_rows.append(
            {
                "cilo": co,
                "teaching_cells": [
                    {"strategy": ts, "checked": ts.pk in ts_ids}
                    for ts in program_teaching_strategies
                ],
                "assessment_cells": [
                    {"strategy": ast, "checked": ast.pk in as_ids}
                    for ast in program_assessment_strategies
                ],
                "ts_names": [ts.teaching_strategy_name for ts in program_teaching_strategies if ts.pk in ts_ids],
                "as_names": [ast.assessment_strategy_name for ast in program_assessment_strategies if ast.pk in as_ids],
            }
        )

    # مصفوفات تغطية المحتوى × CILOs (للتبويب 3)
    for t in context["topics"]:
        t.linked_cilo_ids = {
            co.pk for co in cilos if t.pk in {x.pk for x in co.theoretical_topic_id.all()}
        }
    topic_cilo_matrix_rows = [
        {
            "kind": "topic",
            "obj": t,
            "text": t.topic_units or "",
            "label": f"{t.topic_order}. {t.topic_units}",
            "cells": [
                {"cilo": co, "checked": t.pk in {x.pk for x in co.theoretical_topic_id.all()}}
                for co in cilos
            ],
        }
        for t in context["topics"]
    ]
    for pt in context["practical_tasks"]:
        pt.linked_cilo_ids = {
            co.pk for co in cilos if pt.pk in {x.pk for x in co.practical_task_id.all()}
        }
    task_cilo_matrix_rows = [
        {
            "kind": "task",
            "obj": pt,
            "text": pt.task_title or (pt.task_description or "")[:55],
            "label": f"{pt.task_order}. {pt.task_title or (pt.task_description or '')[:55]}",
            "cells": [
                {"cilo": co, "checked": pt.pk in {x.pk for x in co.practical_task_id.all()}}
                for co in cilos
            ],
        }
        for pt in context["practical_tasks"]
    ]
    for a in context["assessments"]:
        lbl = (a.week_due_label or "").strip()
        parsed_w = (
            sorted({int(n) for n in re.findall(r"\d+", lbl) if 1 <= int(n) <= 16})
            if lbl
            else []
        )
        if not parsed_w and a.week_due and 1 <= a.week_due <= 16:
            parsed_w = [a.week_due]
        a.selected_week_numbers = parsed_w
        a.linked_cilo_ids = {
            co.pk for co in cilos if a.pk in {x.pk for x in co.activities_assessment_id.all()}
        }
    assessment_cilo_matrix_rows = [
        {
            "kind": "assessment",
            "obj": a,
            "text": f"{a.assessment_method_name} ({a.mark_display})",
            "label": f"{a.assessment_method_name} ({a.mark_display})",
            "cells": [
                {"cilo": co, "checked": a.pk in {x.pk for x in co.activities_assessment_id.all()}}
                for co in cilos
            ],
        }
        for a in context["assessments"]
    ]

    program_pilo_ids = {p.pk for p in program_pilos}
    linked_pilo_ids = {
        row["linked_pilo_id"]
        for row in cilo_pilo_matrix_rows
        if row["linked_pilo_id"] and row["linked_pilo_id"] in program_pilo_ids
    }

    can_edit = _can_edit_course_spec(request.user, spec)
    role_prof = get_user_role_profile(request.user)
    can_edit_signatories = bool(can_edit and role_prof["is_manager"])
    context.update(
        {
            "portal_stage": "course_specs",
            "active_tab": active_tab,
            "role_prof": role_prof,
            "can_edit": can_edit,
            "can_edit_signatories": can_edit_signatories,
            "can_review": _can_review_or_approve(request.user, spec),
            "breadcrumb_current": f"{spec.course_id.course_code} — {spec.course_id.arabic_name or spec.course_id.english_name}",
            "tab_counts": {
                "cilos": len(cilos),
                "content": len(context["topics"]) + len(context["practical_tasks"]),
                "policies": len(context["policies"]),
            },
            "program_pilos": program_pilos,
            "course_mapped_pilos": course_mapped_pilos,
            "next_cilo_codes": next_cilo_codes,
            "next_topic_order": next_topic_order,
            "next_task_order": next_task_order,
            "topic_unit_hours": topic_unit_hours,
            "assessment_week_numbers": list(range(1, 17)),
            "assessment_name_suggestions": assessment_name_suggestions,
            "course_pilo_levels": course_pilo_levels,
            "default_course_link_type": default_course_link_type,
            "linked_pilos_count": len(linked_pilo_ids),
            "program_teaching_strategies": program_teaching_strategies,
            "program_assessment_strategies": program_assessment_strategies,
            "cilo_domain_buckets": cilo_domain_buckets,
            "cilo_pilo_matrix_rows": cilo_pilo_matrix_rows,
            "cilo_strategy_matrix_rows": cilo_strategy_matrix_rows,
            "topic_cilo_matrix_rows": topic_cilo_matrix_rows,
            "task_cilo_matrix_rows": task_cilo_matrix_rows,
            "assessment_cilo_matrix_rows": assessment_cilo_matrix_rows,
            "source_type_choices": LearningResource.SourcesTypes.choices,
            "domain_choices": ProgramPILOs.PILOsType.choices,
        }
    )
    return render(request, "course_specs/portal/course_workspace.html", context)
