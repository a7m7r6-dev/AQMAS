"""
خدمة تصدير وثيقة توصيف البرنامج الأكاديمي بصيغة Word (.docx) من السجل الرسمي (`academic_structure`):
تفوّض التصدير مباشرةً إلى المحرك الموحد `program_specs.services.program_spec_docx.generate_spec_version_docx`
عند وجود إصدار توصيف معتمد، مع الإبقاء على ملخص بديل مبسّط فقط عند عدم وجود توصيف بعد.
"""

import io
import docx

from core.context_processors import resolve_active_university
from core.docx_styler import (
    add_document_header,
    add_section_heading,
    add_signatures_footer,
    apply_header_row_style,
    finalize_docx_table_runs,
    set_rtl,
    style_table_cell,
    set_table_rtl,
)
from core.models import ApprovalStatus
from core.services import resolve_spec_signatories
from academic_structure.models import (
    AcademicProgram,
    ProgramObjective,
    ProgramPILOs,
)
from program_specs.models import ProgramSpecification
from program_specs.services.program_spec_docx import generate_spec_version_docx


def generate_program_specification_docx(program_id=None, spec_id=None):
    """
    إنشاء وثيقة Word (.docx) رسمية لتوصيف البرنامج الأكاديمي:
    تُحيل مباشرة إلى المحرك الموحد `generate_spec_version_docx` للإصدار المعتمد أو المحدد.
    """
    if spec_id:
        spec = ProgramSpecification.objects.filter(pk=spec_id).first()
        if spec is not None:
            return generate_spec_version_docx(spec.pk)

    program = (
        AcademicProgram.objects.filter(pk=program_id).first()
        if program_id
        else AcademicProgram.objects.order_by("order", "pk").first()
    )
    if not program:
        doc = docx.Document()
        doc.add_heading("لا توجد بيانات برنامج أكاديمي للتصدير حالياً", 0)
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out

    approved_spec = (
        ProgramSpecification.objects.filter(
            academic_program_id=program,
            status=ApprovalStatus.APPROVED,
        )
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )
    if approved_spec is not None:
        return generate_spec_version_docx(approved_spec.pk)

    # مسار بديل مبسّط في حال عدم وجود أي إصدار توصيف معتمد لهذا البرنامج
    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    doc = docx.Document()
    add_document_header(
        doc,
        f"وثيقة توصيف {program.program_name}",
        f"{program.program_name} — مسودة أولية",
        university_name=univ.arabic_name if univ else None,
        faculty_name=faculty.arabic_name if faculty else "",
        dept_name=dept.arabic_name if dept else "",
        faculty_name_en=(faculty.english_name or "") if faculty else "",
        dept_name_en=(dept.english_name or "") if dept else "",
    )

    add_section_heading(doc, "1- معلومات وتعريف البرنامج الأكاديمي")
    t1 = doc.add_table(rows=1, cols=2)
    set_table_rtl(t1)
    apply_header_row_style(t1.rows[0])
    t1.rows[0].cells[0].paragraphs[0].text = "البيان"
    t1.rows[0].cells[1].paragraphs[0].text = "التفاصيل"
    for lbl, val in [
        ("البرنامج والمؤهل", f"{program.program_name} ({program.degree_awarded})"),
        ("الكلية", faculty.arabic_name if faculty else "—"),
        ("القسم", dept.arabic_name if dept else "—"),
        ("الرسالة", program.mission or "—"),
    ]:
        r = t1.add_row()
        r.cells[0].paragraphs[0].text = lbl
        r.cells[1].paragraphs[0].text = str(val)
        style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9.5)
        style_table_cell(r.cells[1], font_size=9.5)

    p_objs = list(ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "pk"))
    if p_objs:
        add_section_heading(doc, "2- أهداف البرنامج الأكاديمي (POs)")
        for po in p_objs:
            p = doc.add_paragraph()
            set_rtl(p)
            p.add_run(f"• {po.objective_id}: {po.objective_text}")

    pilos = list(ProgramPILOs.objects.filter(academic_program_id=program).order_by("pilos_type", "order", "pk"))
    if pilos:
        add_section_heading(doc, "3- مخرجات التعلم المقصودة للبرنامج (PILOs)")
        for pilo in pilos:
            p = doc.add_paragraph()
            set_rtl(p)
            p.add_run(f"• {pilo.plo_code}: {pilo.pilos_text}")

    sigs = resolve_spec_signatories(program=program)
    add_signatures_footer(
        doc,
        prepared_by=sigs["signature_prepared_by"],
        dept_name=dept.arabic_name if dept else "",
        faculty_name=faculty.arabic_name if faculty else "",
        reviewer_name=sigs["reviewer_name"],
        faculty_dean_name=sigs["faculty_dean_name"],
        approver_name=sigs["approver_name"],
        review_date=sigs["review_date"],
        approval_date=sigs["approval_date"],
    )
    finalize_docx_table_runs(doc)

    output = io.BytesIO()
    doc.save(output)
    output.seek(0)
    return output
