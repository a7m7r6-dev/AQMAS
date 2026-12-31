"""
واجهات معاينة وطباعة وتصدير وثيقة توصيف المقرر الدراسي وخطة الطالب (app3).
تدعم:
- `?mode=all|spec|plan` : الوثيقة الشاملة / توصيف المقرر فقط (الأقسام 1–10) / خطة المقرر للطالب (Syllabus)
- `?lang=ar|en`         : القالب العربي (RTL) أو القالب الإنجليزي الرسمي (LTR) المطابق لنموذج CAQA
- `?format=pdf`         : توليد وتحميل ملف PDF حقيقي عبر محرك النظام الموحد
"""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string

from academic_structure.services.pdf_generator import render_html_to_pdf
from core.permissions import can_access_course_spec, get_accessible_courses_qs
from course_specs.models import CourseSpecification
from course_specs.portal_views import course_specs_dashboard_view
from course_specs.services.course_context import (
    build_course_specification_context,
    resolve_course_offering_and_hierarchy,
)

__all__ = [
    "course_specs_dashboard_view",
    "export_course_specification_docx",
    "print_course_specification",
    "resolve_course_offering_and_hierarchy",
]


def _get_course_spec_for_request(user, spec_id=None) -> CourseSpecification:
    spec_qs = CourseSpecification.objects.select_related(
        "course_id",
        "course_id__parent_elective_course",
        "course_id__pre_request",
        "course_id__course_request",
        "course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        "instructor",
        "instructor__user",
        "reviewed_by",
    )
    if spec_id:
        spec = get_object_or_404(spec_qs, pk=spec_id)
        if not can_access_course_spec(user, spec):
            raise PermissionDenied("غير مصرح لك بالوصول إلى توصيف مقرر خارج نطاق صلاحيتك.")
        return spec

    spec = (
        spec_qs.filter(course_id__in=get_accessible_courses_qs(user))
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )
    if not spec:
        raise Http404("لا يوجد توصيف مقرر متاح للطباعة ضمن نطاق صلاحيتك.")
    return spec


@login_required
def print_course_specification(request, spec_id=None):
    spec = _get_course_spec_for_request(request.user, spec_id=spec_id)
    mode = request.GET.get("mode", "all").strip().lower()
    if mode not in ("all", "spec", "plan"):
        mode = "all"

    lang = request.GET.get("lang", "ar").strip().lower()
    if lang not in ("ar", "en"):
        lang = "ar"

    output_format = request.GET.get("format", "html").strip().lower()
    is_pdf = output_format == "pdf"

    context = build_course_specification_context(
        spec,
        lang=lang,
        mode=mode,
        include_attainment=True,
    )
    context["is_pdf"] = is_pdf

    template_name = (
        "course_specs/course_specification_en.html"
        if lang == "en"
        else "course_specs/course_specification_pdf.html"
    )

    if is_pdf:
        html_str = render_to_string(template_name, context, request=request)
        pdf_bytes = render_html_to_pdf(html_str)
        code = spec.course_id.course_code if spec.course_id else "Course"
        suffix = f"_{mode}" if mode != "all" else ""
        lang_suffix = f"_{lang}"
        file_name = f"Course_Specification_{code}{suffix}{lang_suffix}.pdf"
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{file_name}"'
        return response

    return render(request, template_name, context)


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
            .order_by("-is_active", "-version_number", "-pk")
            .first()
        )
        if not spec:
            raise Http404("لا يوجد توصيف مقرر متاح للتصدير ضمن نطاق صلاحيتك.")

    mode = request.GET.get("mode", "all").strip().lower()
    if mode not in ("all", "spec", "plan"):
        mode = "all"

    docx_buffer = generate_course_specification_docx(
        spec_id=spec.pk if spec else None,
        mode=mode,
    )
    suffix = f"_{mode}" if mode != "all" else ""
    file_name = f"Course_Specification{suffix}.docx"
    if spec and spec.course_id:
        file_name = f"Course_Specification_{spec.course_id.course_code}{suffix}.docx"

    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response
