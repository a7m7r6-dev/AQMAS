"""
محرك تنسيق وإخراج وثائق Word (.docx) الأكاديمية الاحترافية لنظام AQMAS
يوفر دعماً كاملاً للكتابة باللغة العربية (RTL)، الجداول المظللة، الحدود الأنيقة،
والترويسات الرسمية المعتمدة لدى مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA).
"""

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


def add_document_header(doc, title_ar, subtitle_ar=""):
    """إضافة الترويسة الرسمية للجمهورية والجامعة ومجلس الاعتماد"""
    section = doc.sections[0]
    section.top_margin = Inches(0.8)
    section.bottom_margin = Inches(0.8)
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)

    # جدول الترويسة الرسمي ثلاثي الأعمدة
    header_table = doc.add_table(rows=1, cols=2)
    set_table_rtl(header_table)
    header_table.autofit = False

    # الطرف الأيمن: الجهة الرسمية
    right_cell = header_table.rows[0].cells[0]
    p_r = right_cell.paragraphs[0]
    set_rtl(p_r)
    p_r.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r1 = p_r.add_run("الجمهورية اليمنية\nوزارة التعليم العالي والبحث العلمي\nمجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)\nالجامعة اليمنية — مركز التطوير وضمان الجودة")
    r1.font.name = "Arial"
    r1.font.size = Pt(9)
    r1.font.color.rgb = GRAY_TEXT
    r1.bold = True

    # الطرف الأيسر: الشعار والنظام
    left_cell = header_table.rows[0].cells[1]
    p_l = left_cell.paragraphs[0]
    set_rtl(p_l)
    p_l.alignment = WD_ALIGN_PARAGRAPH.LEFT
    r2 = p_l.add_run("نظام إدارة وضمان الجودة الأكاديمية\nAQMAS Academic Quality System\nوثيقة معتمدة رسمياً\nتاريخ الإصدار: 2025م")
    r2.font.name = "Arial"
    r2.font.size = Pt(9)
    r2.font.color.rgb = GRAY_TEXT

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
