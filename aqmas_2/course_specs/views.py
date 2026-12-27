"""
واجهات معاينة وطباعة وتصدير وثيقة توصيف المقرر الدراسي (app3).
"""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render

from academic_structure.models import CourseOffering
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    TheoreticalTopic,
)
from core import context_processors as core_ctx
from core.models import InstitutionProfile
from core.permissions import can_access_course_spec, get_accessible_courses_qs
from core.services import calculate_course_cilos_attainment


def _resolve_course_offering_and_hierarchy(course):
    """
    استرجاع تسكين المقرر في الخطة الدراسية وسلسلة الوحدات الأكاديمية؛
    وإن كان المقرر خياراً فرعياً (elective_option) بلا تسكين مباشر، يُستنتج عبر المقرر الاختياري الأب في الخطة.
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
def print_course_specification(request, spec_id=None):
    spec_qs = CourseSpecification.objects.select_related(
        "course_id",
        "course_id__parent_elective_course",
        "course_id__pre_request",
        "course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        "instructor",
        "instructor__user",
    )
    if spec_id:
        spec = get_object_or_404(spec_qs, pk=spec_id)
        if not can_access_course_spec(request.user, spec):
            raise PermissionDenied("غير مصرح لك بالوصول إلى توصيف مقرر خارج نطاق صلاحيتك.")
    else:
        spec = spec_qs.filter(course_id__in=get_accessible_courses_qs(request.user)).first()
        if not spec:
            raise Http404("لا يوجد توصيف مقرر متاح للطباعة ضمن نطاق صلاحيتك.")

    course = spec.course_id
    offering, program, dept, faculty, univ = _resolve_course_offering_and_hierarchy(course)

    cilos = (
        CourseOutcomes.objects.filter(course_id=course)
        .select_related("pilo", "target_level")
        .prefetch_related(
            "theoretical_topic_id",
            "practical_task_id",
            "teaching_strategy_id",
            "assessment_strategy_id",
            "activities_assessment_id",
        )
        .order_by("order", "learning_outcome_code")
    )
    topics = list(
        TheoreticalTopic.objects.filter(course_id=course)
        .prefetch_related("sub_topic", "theoretical_topic_mapping_course_outcomes")
        .order_by("topic_order")
    )
    for t in topics:
        t.cilo_codes = ", ".join(
            sorted(
                c.learning_outcome_code
                for c in t.theoretical_topic_mapping_course_outcomes.all()
            )
        )

    practical_tasks = list(
        PracticalTask.objects.filter(course_id=course)
        .prefetch_related("practical_task_mapping")
        .order_by("task_order")
    )
    for pt in practical_tasks:
        pt.cilo_codes = pt.cilos or ", ".join(
            sorted(
                c.learning_outcome_code
                for c in pt.practical_task_mapping.all()
                if c.learning_outcome_code
            )
        )
    assessments = ActivitiesAndAssessmentMethod.objects.filter(
        course_id=course
    ).order_by("order", "week_due")
    resources = LearningResource.objects.filter(course_id=course).order_by("order")
    policies = CoursePolicy.objects.filter(course_id=course).order_by("order")

    total_topic_weeks = sum(t.number_of_weeks for t in topics)
    total_topic_hours = sum(t.contact_hours for t in topics)
    total_task_weeks = sum(t.number_of_weeks for t in practical_tasks)
    total_task_hours = sum(t.contact_hours for t in practical_tasks)
    total_marks = sum(a.mark for a in assessments)
    total_pct = sum(a.percentage or 0 for a in assessments)

    attainment_report = calculate_course_cilos_attainment(course)
    mode = request.GET.get("mode", "all").strip().lower()
    if mode not in ("all", "spec", "plan"):
        mode = "all"

    inst = InstitutionProfile.get_active()
    effective_academic_year = spec.academic_year or (
        inst.active_academic_year if inst else ""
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
            "spec": spec,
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
            "cilos": cilos,
            "topics": topics,
            "practical_tasks": practical_tasks,
            "assessments": assessments,
            "resources": resources,
            "policies": policies,
            "total_topic_weeks": total_topic_weeks,
            "total_topic_hours": total_topic_hours,
            "total_task_weeks": total_task_weeks,
            "total_task_hours": total_task_hours,
            "total_marks": total_marks,
            "total_pct": total_pct,
            "attainment_report": attainment_report,
            "mode": mode,
        }
    )
    return render(request, "course_specs/course_specification_pdf.html", context)


@login_required
def export_course_specification_docx(request, spec_id=None):
    """تصدير وتحميل وثيقة توصيف المقرر الدراسي بصيغة Word (.docx)."""
    from course_specs.services.course_docx import generate_course_specification_docx

    if spec_id:
        spec = get_object_or_404(
            CourseSpecification.objects.select_related("course_id"), pk=spec_id
        )
        if not can_access_course_spec(request.user, spec):
            raise PermissionDenied("غير مصرح لك بتصدير توصيف مقرر خارج نطاق صلاحيتك.")
    else:
        spec = (
            CourseSpecification.objects.select_related("course_id")
            .filter(course_id__in=get_accessible_courses_qs(request.user))
            .first()
        )
        if not spec:
            raise Http404("لا يوجد توصيف مقرر متاح للتصدير ضمن نطاق صلاحيتك.")

    docx_buffer = generate_course_specification_docx(spec_id=spec.pk if spec else None)
    file_name = "Course_Specification.docx"
    if spec and spec.course_id:
        file_name = f"Course_Specification_{spec.course_id.course_code}.docx"

    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response
