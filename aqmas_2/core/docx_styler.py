"""
محرك تنسيق وإخراج وثائق Word (.docx) الأكاديمية الاحترافية لنظام AQMAS
يوفر دعماً كاملاً للكتابة باللغة العربية (RTL)، الجداول المظللة، الحدود الأنيقة،
والترويسات الرسمية المعتمدة لدى مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA).
"""

from pathlib import Path

import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn


PRIMARY_COLOR = RGBColor(30, 58, 138)     # #1e3a8a
SECONDARY_COLOR = RGBColor(15, 118, 110)  # #0f766e
DARK_TEXT = RGBColor(15, 23, 42)          # #0f172a
GRAY_TEXT = RGBColor(71, 85, 105)         # #475569


def set_rtl(paragraph):
    """تفعيل اتجاه الكتابة من اليمين إلى اليسار للفقرة"""
    pPr = paragraph._p.get_or_add_pPr()
    pPr.append(parse_xml(r'<w:bidi {}/>'.format(nsdecls('w'))))
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def set_table_rtl(table):
    """تفعيل الاتجاه العربي للجداول من اليمين إلى اليسار ومحاذاة الجدول للوسط"""
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    tblPr = table._tbl.tblPr
    tblPr.append(parse_xml(r'<w:bidiVisual {}/>'.format(nsdecls('w'))))


def style_table_cell(cell, fill_hex=None, text_color=None, bold=False, font_size=9.5, align=WD_ALIGN_PARAGRAPH.RIGHT):
    """تنسيق وتلوين خلية الجدول مع ضبط الهوامش الداخلية والخط"""
    tcPr = cell._tc.get_or_add_tcPr()

    # خلفية الخلية
    if fill_hex:
        tcPr.append(parse_xml(r'<w:shd {} w:fill="{}"/>'.format(nsdecls('w'), fill_hex)))

    # حدود الخلية الدقيقة
    borders_xml = parse_xml(
        r'<w:tcBorders {}>'
        r'<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        r'<w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        r'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        r'<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        r'</w:tcBorders>'.format(nsdecls('w'))
    )
    tcPr.append(borders_xml)

    # ضبط نصوص الفقرات داخل الخلية
    for p in cell.paragraphs:
        set_rtl(p)
        p.alignment = align
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        p.paragraph_format.line_spacing = 1.15
        for run in p.runs:
            run.font.name = "Arial"
            run.font.size = Pt(font_size)
            run.bold = bold
            if text_color:
                run.font.color.rgb = text_color


def apply_header_row_style(row, fill_hex="1E3A8A"):
    """تطبيق النمط القياسي لصف الترويسة في جداول الاعتماد"""
    for cell in row.cells:
        style_table_cell(
            cell,
            fill_hex=fill_hex,
            text_color=RGBColor(255, 255, 255),
            bold=True,
            font_size=10,
            align=WD_ALIGN_PARAGRAPH.CENTER,
        )


def add_document_header(
    doc,
    title_ar,
    subtitle_ar="",
    university_name=None,
    issue_date=None,
    *,
    faculty_name="",
    dept_name="",
    faculty_name_en="",
    dept_name_en="",
):
    """إضافة الترويسة الرسمية المطابقة لوثائق الاعتماد الأكاديمي (CAQA) من المصدر الوحيد للحقيقة."""
    from django.conf import settings
    from core.context_processors import resolve_active_university
    from core.models import InstitutionProfile

    section = doc.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)

    inst = InstitutionProfile.get_active()
    if university_name is None:
        if inst and inst.university_name_ar:
            university_name = inst.university_name_ar
        else:
            univ_unit = resolve_active_university()
            university_name = univ_unit.arabic_name if univ_unit else ""

    country_ar = inst.country_name_ar if (inst and inst.country_name_ar) else "الجمهورية اليمنية"
    country_en = inst.country_name_en if (inst and inst.country_name_en) else "Republic of Yemen"
    ministry_ar = (
        inst.ministry_name_ar
        if (inst and inst.ministry_name_ar)
        else "وزارة التعليم العالي والبحث العلمي"
    )
    ministry_en = (
        inst.ministry_name_en
        if (inst and inst.ministry_name_en)
        else "Ministry of Higher Education & Scientific Research"
    )
    council_ar = (
        inst.accreditation_council_ar
        if (inst and inst.accreditation_council_ar)
        else "مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)"
    )
    council_en = (
        inst.accreditation_council_en
        if (inst and inst.accreditation_council_en)
        else "Council for Accreditation & Quality Assurance"
    )
    qa_center_ar = (
        inst.qa_center_name_ar
        if (inst and inst.qa_center_name_ar)
        else "مركز التطوير وضمان الجودة"
    )
    university_en = (
        inst.university_name_en
        if (inst and inst.university_name_en)
        else university_name
    )

    if not issue_date:
        from django.utils import timezone

        issue_date = timezone.localdate().strftime("%Y-%m-%d")

    # جدول الترويسة الرسمي ثلاثي الأعمدة (يمين عربي | وسط الشعارات | يسار إنجليزي)
    header_table = doc.add_table(rows=1, cols=3)
    set_table_rtl(header_table)
    header_table.autofit = False

    col_widths = [Inches(2.6), Inches(1.7), Inches(2.6)]
    for idx, w in enumerate(col_widths):
        header_table.rows[0].cells[idx].width = w

    # الطرف الأيمن: الترويسة العربية الرسمية
    right_cell = header_table.rows[0].cells[0]
    p_r = right_cell.paragraphs[0]
    set_rtl(p_r)
    p_r.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    ar_lines = [country_ar, ministry_ar, council_ar]
    if university_name:
        ar_lines.append(university_name)
    if faculty_name:
        ar_lines.append(faculty_name)
    if dept_name:
        ar_lines.append(dept_name)
    ar_lines.append(qa_center_ar)
    r1 = p_r.add_run("\n".join(ar_lines))
    r1.font.name = "Arial"
    r1.font.size = Pt(8.5)
    r1.font.color.rgb = DARK_TEXT
    r1.bold = True

    # المنتصف: الشعارات الرسمية (شعار الجامعة من SSOT فقط + الشعار الوطني)
    center_cell = header_table.rows[0].cells[1]
    p_c = center_cell.paragraphs[0]
    p_c.alignment = WD_ALIGN_PARAGRAPH.CENTER

    logo_paths = []
    if inst and inst.university_logo:
        try:
            u_path = Path(inst.university_logo.path)
            if u_path.is_file():
                logo_paths.append(u_path)
        except Exception:
            pass
    if inst and inst.ministry_logo:
        try:
            m_path = Path(inst.ministry_logo.path)
            if m_path.is_file():
                logo_paths.append(m_path)
        except Exception:
            pass
    else:
        default_emblem = Path(settings.BASE_DIR) / "static" / "images" / "image3.jpeg"
        if default_emblem.is_file():
            logo_paths.append(default_emblem)

    for idx, lp in enumerate(logo_paths):
        try:
            if idx > 0:
                p_c.add_run("  ")
            p_c.add_run().add_picture(str(lp), height=Inches(0.55))
        except Exception:
            pass

    # الطرف الأيسر: الترويسة الإنجليزية وتاريخ الإصدار
    left_cell = header_table.rows[0].cells[2]
    p_l = left_cell.paragraphs[0]
    p_l.alignment = WD_ALIGN_PARAGRAPH.LEFT
    en_lines = [country_en, ministry_en, council_en]
    if university_en:
        en_lines.append(university_en)
    if faculty_name_en:
        en_lines.append(faculty_name_en)
    if dept_name_en:
        en_lines.append(dept_name_en)
    en_lines.append(f"Date: {issue_date}")
    r2 = p_l.add_run("\n".join(en_lines))
    r2.font.name = "Arial"
    r2.font.size = Pt(8.5)
    r2.font.color.rgb = GRAY_TEXT
    r2.bold = True

    # إخفاء حدود جدول الترويسة
    for c in header_table.rows[0].cells:
        tcPr = c._tc.get_or_add_tcPr()
        tcPr.append(parse_xml(r'<w:tcBorders {}><w:top w:val="none"/><w:left w:val="none"/><w:bottom w:val="none"/><w:right w:val="none"/></w:tcBorders>'.format(nsdecls('w'))))

    doc.add_paragraph()

    # العنوان الرئيسي
    p_title = doc.add_paragraph()
    set_rtl(p_title)
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_t = p_title.add_run(title_ar)
    r_t.font.name = "Arial"
    r_t.font.size = Pt(17)
    r_t.bold = True
    r_t.font.color.rgb = PRIMARY_COLOR

    if subtitle_ar:
        p_sub = doc.add_paragraph()
        set_rtl(p_sub)
        p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r_s = p_sub.add_run(subtitle_ar)
        r_s.font.name = "Arial"
        r_s.font.size = Pt(11)
        r_s.font.color.rgb = GRAY_TEXT
        p_sub.paragraph_format.space_after = Pt(14)


def add_section_heading(doc, heading_text):
    """إضافة ترويسة قسم رئيسية منسقة"""
    p = doc.add_paragraph()
    set_rtl(p)
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    r = p.add_run(heading_text)
    r.font.name = "Arial"
    r.font.size = Pt(13)
    r.bold = True
    r.font.color.rgb = PRIMARY_COLOR
