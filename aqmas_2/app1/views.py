"""
واجهات عرض وخدمات تصدير وثيقة توصيف البرنامج الأكاديمي (app1)
وفق المنهجية المعيارية المعتمدة لنظام AQMAS.
"""

from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse, Http404

from app1.models import AcademicProgram
from app2.models import ProgramSpecification
from app2.views import _build_program_spec_context
from app1.services.program_docx import generate_program_specification_docx


def print_program_specification(request, spec_id=None):
    """
    معاينة وطباعة وثيقة توصيف البرنامج الأكاديمي الكاملة بتنسيق جاهز للطباعة وتصدير PDF.
    """
    if spec_id:
        spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    else:
        spec = ProgramSpecification.objects.select_related("academic_program_id").first()
        if not spec:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا يوجد توصيف برنامج متاح للطباعة حالياً",
                    "empty_message": "يرجى إضافة برنامج وتوصيفه أولاً لعرض وثيقة التوصيف الشاملة.",
                },
            )

    context = _build_program_spec_context(spec)
    return render(request, "app2/program_specification_pdf.html", context)


def export_program_specification_docx(request, spec_id=None):
    """
    تصدير وتحميل وثيقة توصيف البرنامج الأكاديمي الكاملة بصيغة Word (.docx)
    مطابقة تماماً لوثيقة 'توصيف تكنولوجيا معلومات- 2025.docx'.
    """
    program = None
    if spec_id:
        spec = ProgramSpecification.objects.filter(pk=spec_id).first()
        if spec:
            program = spec.academic_program_id
    if not program:
        program = AcademicProgram.objects.first()

    docx_buffer = generate_program_specification_docx(program.id if program else None)
    file_name = f"Program_Specification_{program.program_code if program else 'IT'}_2025.docx"

    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response
