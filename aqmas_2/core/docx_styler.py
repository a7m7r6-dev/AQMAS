"""
محرك تنسيق وإخراج وثائق Word (.docx) الأكاديمية الموحدة لنظام AQMAS.
يطبق نفس الهوية البصرية الرسمية للقالب المعتمد (Royal Blue #1E3A8A + الترويسة الثلاثية
بمخطوطة الجمهورية وشعار الجامعة + شريط العنوان الأزرق الملكي + أشرطة الأقسام المرقمة + شريط التواصل المؤسسي SSOT).
"""

import io
from pathlib import Path

import docx  # noqa: F401
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

PRIMARY_COLOR = RGBColor(30, 58, 138)     # #1E3A8A (Royal Blue)
SECONDARY_COLOR = RGBColor(37, 99, 235)   # #2563EB (Accent Royal Blue)
DARK_TEXT = RGBColor(15, 23, 42)          # #0F172A
GRAY_TEXT = RGBColor(71, 85, 105)         # #475569


def _replace_xml_child(parent, tag_name: str, new_elem):
    existing = parent.find(qn(tag_name))
    if existing is not None:
        parent.remove(existing)
    parent.append(new_elem)


def set_rtl(paragraph):
    """تفعيل اتجاه الكتابة من اليمين إلى اليسار للفقرة."""
    pPr = paragraph._p.get_or_add_pPr()
    if pPr.find(qn("w:bidi")) is None:
        pPr.append(parse_xml(f"<w:bidi {nsdecls('w')}/>"))
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def set_ltr(paragraph):
    """تفعيل اتجاه الكتابة من اليسار إلى اليمين للفقرة الإنجليزية."""
    pPr = paragraph._p.get_or_add_pPr()
    existing = pPr.find(qn("w:bidi"))
    if existing is not None:
        pPr.remove(existing)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT


def set_table_rtl(table):
    """تفعيل الاتجاه العربي للجداول من اليمين إلى اليسار ومحاذاة الجدول للوسط."""
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    tblPr = table._tbl.tblPr
    if tblPr.find(qn("w:bidiVisual")) is None:
        tblPr.append(parse_xml(f"<w:bidiVisual {nsdecls('w')}/>"))


def repeat_header_row(row):
    """تكرار صف ترويسة الجدول تلقائياً عند انتقال الجدول إلى صفحة جديدة في Word."""
    trPr = row._tr.get_or_add_trPr()
    if trPr.find(qn("w:tblHeader")) is None:
        trPr.append(parse_xml(f"<w:tblHeader {nsdecls('w')}/>"))


def style_table_cell(
    cell,
    fill_hex=None,
    text_color=None,
    bold=False,
    font_size=9.5,
    align=WD_ALIGN_PARAGRAPH.RIGHT,
    ltr=False,
):
    """تنسيق وتلوين خلية الجدول بهوية موحدة وحدود رمادية ناعمة (#CBD5E1)."""
    tcPr = cell._tc.get_or_add_tcPr()

    if fill_hex:
        _replace_xml_child(
            tcPr,
            "w:shd",
            parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>'),
        )

    borders_xml = parse_xml(
        f"<w:tcBorders {nsdecls('w')}>"
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        "</w:tcBorders>"
    )
    _replace_xml_child(tcPr, "w:tcBorders", borders_xml)

    margins_xml = parse_xml(
        f"<w:tcMar {nsdecls('w')}>"
        '<w:top w:w="70" w:type="dxa"/>'
        '<w:bottom w:w="70" w:type="dxa"/>'
        '<w:left w:w="100" w:type="dxa"/>'
        '<w:right w:w="100" w:type="dxa"/>'
        "</w:tcMar>"
    )
    _replace_xml_child(tcPr, "w:tcMar", margins_xml)

    for p in cell.paragraphs:
        if ltr:
            set_ltr(p)
        else:
            set_rtl(p)
        if align is not None:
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
            else:
                run.font.color.rgb = DARK_TEXT


def apply_header_row_style(row, fill_hex="1E3A8A", font_size=9.5):
    """تطبيق النمط القياسي الموحد لصف ترويسة الجداول باللون الأزرق الملكي (#1E3A8A)."""
    repeat_header_row(row)
    for cell in row.cells:
        style_table_cell(
            cell,
            fill_hex=fill_hex,
            text_color=RGBColor(255, 255, 255),
            bold=True,
            font_size=font_size,
            align=WD_ALIGN_PARAGRAPH.CENTER,
        )


def _resolve_picture_source(file_field, fallback_path: Path | None):
    """استرجاع مصدر الصورة (مسار ملف أو دفق بايتات) من حقل SSOT أولاً ثم الملف الافتراضي."""
    if file_field:
        try:
            cand = Path(file_field.path)
            if cand.is_file():
                return str(cand)
        except Exception:
            pass
        try:
            file_field.open("rb")
            try:
                raw = file_field.read()
            finally:
                file_field.close()
            if raw:
                return io.BytesIO(raw)
        except Exception:
            pass
    if fallback_path and fallback_path.is_file():
        return str(fallback_path)
    return None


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
    badge_text=None,
):
    """
    إضافة الترويسة الرسمية الموحدة وفق الهوية المؤسسية المركزية (SSOT - InstitutionProfile):
    1) جدول ثلاثي (يمين عربي | وسط: مخطوطة الجمهورية/الوزارة + شعار الجامعة | يسار إنجليزي) مع خط فاصل أزرق ملكي.
    2) شريط عنوان أزرق ملكي (#1E3A8A) يحمل العنوان الرئيسي والفرعي ووسم مجلس الاعتماد والعام الجامعي.
    """
    from django.conf import settings

    from core.context_processors import resolve_active_university
    from core.models import InstitutionProfile

    section = doc.sections[0]
    section.top_margin = Inches(0.55)
    section.bottom_margin = Inches(0.6)
    section.left_margin = Inches(0.55)
    section.right_margin = Inches(0.55)

    inst = InstitutionProfile.get_active()
    univ_unit = resolve_active_university()

    # الأولوية القصوى دائماً لحقول InstitutionProfile فوق أي قيمة ممررة من AcademicUnit
    if inst and (inst.university_name_ar or "").strip():
        resolved_univ_ar = inst.university_name_ar.strip()
    elif university_name and str(university_name).strip():
        resolved_univ_ar = str(university_name).strip()
    elif univ_unit and (univ_unit.arabic_name or "").strip():
        resolved_univ_ar = univ_unit.arabic_name.strip()
    else:
        resolved_univ_ar = ""

    if inst and (inst.university_name_en or "").strip():
        resolved_univ_en = inst.university_name_en.strip()
    elif univ_unit and (univ_unit.english_name or "").strip():
        resolved_univ_en = univ_unit.english_name.strip()
    else:
        resolved_univ_en = ""

    country_ar = (
        inst.country_name_ar.strip()
        if (inst and (inst.country_name_ar or "").strip())
        else "الجمهورية اليمنية"
    )
    country_en = (
        inst.country_name_en.strip()
        if (inst and (inst.country_name_en or "").strip())
        else "Republic of Yemen"
    )
    ministry_ar = (
        inst.ministry_name_ar.strip()
        if (inst and (inst.ministry_name_ar or "").strip())
        else "وزارة التعليم العالي والبحث العلمي"
    )
    ministry_en = (
        inst.ministry_name_en.strip()
        if (inst and (inst.ministry_name_en or "").strip())
        else "Ministry of Higher Education & Scientific Research"
    )

    if not (issue_date and str(issue_date).strip()):
        if inst and (inst.active_academic_year or "").strip():
            issue_date = inst.active_academic_year.strip()

    council_ar = (inst.accreditation_council_ar or "").strip() if inst else ""
    council_en = (inst.accreditation_council_en or "").strip() if inst else ""
    default_council_badge = (
        f"{council_ar} — {council_en}"
        if (council_ar and council_en and council_ar != council_en)
        else (council_ar or council_en or "مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)")
    )
    if badge_text is None or str(badge_text).strip().startswith("CAQA - Yemen Accredited"):
        badge_text = default_council_badge

    # جدول الترويسة الرسمي ثلاثي الأعمدة (يمين عربي | وسط الشعارات | يسار إنجليزي)
    header_table = doc.add_table(rows=1, cols=3)
    set_table_rtl(header_table)
    header_table.autofit = False

    col_widths = [Inches(2.55), Inches(2.0), Inches(2.55)]
    for idx, w in enumerate(col_widths):
        header_table.rows[0].cells[idx].width = w

    # الطرف الأيمن: البيانات العربية
    right_cell = header_table.rows[0].cells[0]
    p_r = right_cell.paragraphs[0]
    set_rtl(p_r)
    p_r.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p_r.paragraph_format.line_spacing = 1.25
    ar_lines = [country_ar, ministry_ar]
    if resolved_univ_ar:
        ar_lines.append(resolved_univ_ar)
    if faculty_name:
        ar_lines.append(faculty_name)
    if dept_name:
        ar_lines.append(dept_name)
    r1 = p_r.add_run("\n".join(ar_lines))
    r1.font.name = "Arial"
    r1.font.size = Pt(9.5)
    r1.font.color.rgb = DARK_TEXT
    r1.bold = True

    # المنتصف: مخطوطة الجمهورية / شعار الوزارة في الأعلى وتحتها شعار الجامعة من الـ SSOT
    center_cell = header_table.rows[0].cells[1]
    p_c = center_cell.paragraphs[0]
    p_c.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_c.paragraph_format.space_before = Pt(0)
    p_c.paragraph_format.space_after = Pt(2)

    static_imgs = Path(settings.BASE_DIR) / "static" / "images"
    callig_fallback = None if (inst and inst.pk) else (static_imgs / "republic_calligraphy.jpg")
    callig_src = _resolve_picture_source(
        inst.ministry_logo if inst else None,
        callig_fallback,
    )
    logo_src = _resolve_picture_source(
        inst.university_logo if inst else None,
        static_imgs / "al_yemenia.png",
    )

    if callig_src is not None:
        try:
            p_c.add_run().add_picture(callig_src, height=Inches(0.32))
        except Exception:
            pass

    if logo_src is not None:
        try:
            if callig_src is not None:
                p_logo = center_cell.add_paragraph()
                p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_logo.paragraph_format.space_before = Pt(2)
                p_logo.paragraph_format.space_after = Pt(0)
            else:
                p_logo = p_c
                p_logo.paragraph_format.space_before = Pt(0)
                p_logo.paragraph_format.space_after = Pt(0)
            p_logo.add_run().add_picture(logo_src, height=Inches(0.75))
        except Exception:
            pass

    # الطرف الأيسر: البيانات الإنجليزية (LTR)
    left_cell = header_table.rows[0].cells[2]
    p_l = left_cell.paragraphs[0]
    set_ltr(p_l)
    p_l.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_l.paragraph_format.line_spacing = 1.25
    en_lines = [country_en, ministry_en]
    if resolved_univ_en:
        en_lines.append(resolved_univ_en)
    if faculty_name_en:
        en_lines.append(faculty_name_en)
    if dept_name_en:
        en_lines.append(dept_name_en)
    r2 = p_l.add_run("\n".join(en_lines))
    r2.font.name = "Arial"
    r2.font.size = Pt(9)
    r2.font.color.rgb = DARK_TEXT
    r2.bold = True

    # خط فاصل أزرق ملكي (#1E3A8A) أسفل جدول الترويسة فقط
    for c in header_table.rows[0].cells:
        tcPr = c._tc.get_or_add_tcPr()
        _replace_xml_child(
            tcPr,
            "w:tcBorders",
            parse_xml(
                f"<w:tcBorders {nsdecls('w')}>"
                '<w:top w:val="none"/>'
                '<w:left w:val="none"/>'
                '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="1E3A8A"/>'
                '<w:right w:val="none"/>'
                "</w:tcBorders>"
            ),
        )

    p_gap = doc.add_paragraph()
    p_gap.paragraph_format.space_before = Pt(4)
    p_gap.paragraph_format.space_after = Pt(4)

    # شريط البانر الملكي (#1E3A8A) مطابق لـ .title-banner في القالب الرسمي
    banner_table = doc.add_table(rows=1, cols=1)
    set_table_rtl(banner_table)
    banner_cell = banner_table.rows[0].cells[0]
    banner_tcPr = banner_cell._tc.get_or_add_tcPr()
    _replace_xml_child(
        banner_tcPr,
        "w:shd",
        parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="1E3A8A"/>'),
    )
    _replace_xml_child(
        banner_tcPr,
        "w:tcBorders",
        parse_xml(
            f"<w:tcBorders {nsdecls('w')}>"
            '<w:top w:val="single" w:sz="6" w:space="0" w:color="1E3A8A"/>'
            '<w:left w:val="single" w:sz="6" w:space="0" w:color="1E3A8A"/>'
            '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="1E3A8A"/>'
            '<w:right w:val="single" w:sz="6" w:space="0" w:color="1E3A8A"/>'
            "</w:tcBorders>"
        ),
    )
    _replace_xml_child(
        banner_tcPr,
        "w:tcMar",
        parse_xml(
            f"<w:tcMar {nsdecls('w')}>"
            '<w:top w:w="140" w:type="dxa"/>'
            '<w:bottom w:w="140" w:type="dxa"/>'
            '<w:left w:w="180" w:type="dxa"/>'
            '<w:right w:w="180" w:type="dxa"/>'
            "</w:tcMar>"
        ),
    )

    p_title = banner_cell.paragraphs[0]
    set_rtl(p_title)
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_before = Pt(2)
    p_title.paragraph_format.space_after = Pt(3)
    r_t = p_title.add_run(title_ar)
    r_t.font.name = "Arial"
    r_t.font.size = Pt(14.5)
    r_t.bold = True
    r_t.font.color.rgb = RGBColor(255, 255, 255)

    if subtitle_ar:
        p_sub = banner_cell.add_paragraph()
        set_rtl(p_sub)
        p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_sub.paragraph_format.space_before = Pt(1)
        p_sub.paragraph_format.space_after = Pt(3)
        r_s = p_sub.add_run(subtitle_ar)
        r_s.font.name = "Arial"
        r_s.font.size = Pt(10.5)
        r_s.font.color.rgb = RGBColor(224, 231, 255)

    if badge_text:
        p_bdg = banner_cell.add_paragraph()
        set_rtl(p_bdg)
        p_bdg.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_bdg.paragraph_format.space_before = Pt(1)
        p_bdg.paragraph_format.space_after = Pt(1)
        badge_line = f"[ {badge_text} ]" + (f"  |  {issue_date}" if issue_date else "")
        r_b = p_bdg.add_run(badge_line)
        r_b.font.name = "Arial"
        r_b.font.size = Pt(8.5)
        r_b.bold = True
        r_b.font.color.rgb = RGBColor(255, 255, 255)

    p_after = doc.add_paragraph()
    p_after.paragraph_format.space_before = Pt(3)
    p_after.paragraph_format.space_after = Pt(4)


def add_section_heading(doc, heading_text):
    """إضافة شريط قسم أزرق ملكي (#1E3A8A) مطابق لشريط .section-bar في القالب الرسمي."""
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(6)
    p_sp.paragraph_format.space_after = Pt(2)

    bar = doc.add_table(rows=1, cols=1)
    set_table_rtl(bar)
    cell = bar.rows[0].cells[0]
    tcPr = cell._tc.get_or_add_tcPr()
    _replace_xml_child(
        tcPr,
        "w:shd",
        parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="1E3A8A"/>'),
    )
    _replace_xml_child(
        tcPr,
        "w:tcBorders",
        parse_xml(
            f"<w:tcBorders {nsdecls('w')}>"
            '<w:top w:val="single" w:sz="4" w:space="0" w:color="1E3A8A"/>'
            '<w:left w:val="single" w:sz="4" w:space="0" w:color="1E3A8A"/>'
            '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="1E3A8A"/>'
            '<w:right w:val="single" w:sz="4" w:space="0" w:color="1E3A8A"/>'
            "</w:tcBorders>"
        ),
    )
    _replace_xml_child(
        tcPr,
        "w:tcMar",
        parse_xml(
            f"<w:tcMar {nsdecls('w')}>"
            '<w:top w:w="80" w:type="dxa"/>'
            '<w:bottom w:w="80" w:type="dxa"/>'
            '<w:left w:w="140" w:type="dxa"/>'
            '<w:right w:w="140" w:type="dxa"/>'
            "</w:tcMar>"
        ),
    )
    p = cell.paragraphs[0]
    set_rtl(p)
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    r = p.add_run(heading_text)
    r.font.name = "Arial"
    r.font.size = Pt(11)
    r.bold = True
    r.font.color.rgb = RGBColor(255, 255, 255)

    p_sp2 = doc.add_paragraph()
    p_sp2.paragraph_format.space_before = Pt(2)
    p_sp2.paragraph_format.space_after = Pt(2)


def add_sub_heading(doc, text_ar: str, ltr: bool = False):
    """عنوان فرعي أنيق باللون الأزرق الملكي."""
    p = doc.add_paragraph()
    if ltr:
        set_ltr(p)
    else:
        set_rtl(p)
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)
    r = p.add_run(text_ar)
    r.font.name = "Arial"
    r.font.size = Pt(10.5)
    r.bold = True
    r.font.color.rgb = PRIMARY_COLOR
    return p


def add_signatures_footer(
    doc,
    prepared_by: str = "",
    dept_name: str = "",
    faculty_name: str = "",
    qa_center_name: str = "",
    reviewer_name: str = "",
    faculty_dean_name: str = "",
    approver_name: str = "",
    review_date: str = "",
    approval_date: str = "",
):
    """
    جدول الاعتمادات والتوقيعات الرباعي الموحد بالأسماء الحقيقية لمن وصّف وراجع واعتمد،
    متبوعاً بشريط التذييل الرسمي لبيانات التواصل من الهوية المؤسسية المركزية (SSOT).
    """
    from core.models import InstitutionProfile

    inst = InstitutionProfile.get_active()
    resolved_qa_center = (qa_center_name or "").strip()
    if not resolved_qa_center:
        resolved_qa_center = (
            inst.qa_center_name_ar.strip()
            if (inst and (inst.qa_center_name_ar or "").strip())
            else "مركز التطوير وضمان الجودة"
        )

    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(14)
    p_sp.paragraph_format.space_after = Pt(4)

    sig_table = doc.add_table(rows=2, cols=4)
    set_table_rtl(sig_table)
    roles = [
        "الموصّف / فريق الإعداد",
        f"المراجع الأكاديمي\nرئيس {dept_name or 'القسم الأكاديمي'}",
        f"عميد {faculty_name or 'الكلية'}",
        f"الاعتماد النهائي\n{resolved_qa_center}",
    ]

    rev_line = (reviewer_name or "").strip() or "—"
    if review_date:
        rev_line = f"{rev_line}\n({review_date})"

    app_line = (approver_name or "").strip() or (
        inst.qa_dean_name.strip() if (inst and (inst.qa_dean_name or "").strip()) else "—"
    )
    if approval_date:
        app_line = f"{app_line}\n({approval_date})"

    names = [
        (prepared_by or "").strip() or "—",
        rev_line,
        (faculty_dean_name or "").strip() or "—",
        app_line,
    ]
    for idx, role in enumerate(roles):
        c_top = sig_table.rows[0].cells[idx]
        c_top.paragraphs[0].text = role
        style_table_cell(
            c_top,
            fill_hex="F1F5F9",
            text_color=PRIMARY_COLOR,
            bold=True,
            font_size=9,
            align=WD_ALIGN_PARAGRAPH.CENTER,
        )
        c_bot = sig_table.rows[1].cells[idx]
        c_bot.paragraphs[0].text = f"\n{names[idx]}\n"
        style_table_cell(
            c_bot,
            fill_hex="FFFFFF",
            text_color=PRIMARY_COLOR if names[idx] not in ("—", "") else GRAY_TEXT,
            bold=names[idx] not in ("—", ""),
            font_size=8.5,
            align=WD_ALIGN_PARAGRAPH.CENTER,
        )

    # شريط التذييل الرسمي لبيانات التواصل المؤسسي من الـ SSOT
    campus_address = (inst.campus_address or "").strip() if inst else ""
    official_phone = (inst.official_phone or "").strip() if inst else ""
    website_url = (inst.website_url or "").strip() if inst else ""
    email_domain = (inst.email_domain or "").strip() if inst else ""
    council_ar = (inst.accreditation_council_ar or "").strip() if inst else ""
    univ_ar = (inst.university_name_ar or "").strip() if inst else ""

    contact_parts = []
    if campus_address:
        contact_parts.append(f"العنوان الرسمي: {campus_address}")
    if official_phone:
        contact_parts.append(f"الهاتف: {official_phone}")
    if website_url:
        contact_parts.append(f"الموقع الإلكتروني: {website_url}")
    if email_domain:
        contact_parts.append(f"النطاق البريدي: {email_domain}")

    if contact_parts:
        p_fsp = doc.add_paragraph()
        p_fsp.paragraph_format.space_before = Pt(8)
        p_fsp.paragraph_format.space_after = Pt(2)

        footer_table = doc.add_table(rows=1, cols=1)
        set_table_rtl(footer_table)
        f_cell = footer_table.rows[0].cells[0]
        f_tcPr = f_cell._tc.get_or_add_tcPr()
        _replace_xml_child(
            f_tcPr,
            "w:shd",
            parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="F8FAFC"/>'),
        )
        _replace_xml_child(
            f_tcPr,
            "w:tcBorders",
            parse_xml(
                f"<w:tcBorders {nsdecls('w')}>"
                '<w:top w:val="single" w:sz="12" w:space="0" w:color="1E3A8A"/>'
                '<w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                '<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
                "</w:tcBorders>"
            ),
        )
        _replace_xml_child(
            f_tcPr,
            "w:tcMar",
            parse_xml(
                f"<w:tcMar {nsdecls('w')}>"
                '<w:top w:w="90" w:type="dxa"/>'
                '<w:bottom w:w="90" w:type="dxa"/>'
                '<w:left w:w="140" w:type="dxa"/>'
                '<w:right w:w="140" w:type="dxa"/>'
                "</w:tcMar>"
            ),
        )

        p_fc = f_cell.paragraphs[0]
        set_rtl(p_fc)
        p_fc.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_fc.paragraph_format.space_before = Pt(1)
        p_fc.paragraph_format.space_after = Pt(1)
        p_fc.paragraph_format.line_spacing = 1.25

        header_meta = " — ".join(x for x in (univ_ar, council_ar) if x)
        if header_meta:
            r_meta = p_fc.add_run(f"{header_meta}\n")
            r_meta.font.name = "Arial"
            r_meta.font.size = Pt(8.5)
            r_meta.bold = True
            r_meta.font.color.rgb = PRIMARY_COLOR

        r_contact = p_fc.add_run("  |  ".join(contact_parts))
        r_contact.font.name = "Arial"
        r_contact.font.size = Pt(8.5)
        r_contact.bold = False
        r_contact.font.color.rgb = GRAY_TEXT


def finalize_docx_table_runs(doc):
    """
    ضمان تطبيق تنسيق الخط الأبيض العريض على جميع خلايا الترويسات الداكنة (#1E3A8A)
    وتوحيد خط Arial في كافة جداول المستند قبل الحفظ حتى لو أُسنِد النص بعد التلوين.
    """
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                tcPr = cell._tc.find(qn("w:tcPr"))
                shd = tcPr.find(qn("w:shd")) if tcPr is not None else None
                fill = (shd.get(qn("w:fill")) or "").upper() if shd is not None else ""
                is_dark = fill in ("1E3A8A", "0F2942", "1B3B6F")
                is_tinted = fill in ("F8FAFC", "F1F5F9", "EFF6FF")
                for p in cell.paragraphs:
                    for run in p.runs:
                        if not run.font.name:
                            run.font.name = "Arial"
                        if is_dark:
                            run.bold = True
                            run.font.color.rgb = RGBColor(255, 255, 255)
                            if not run.font.size:
                                run.font.size = Pt(9.5)
                        elif is_tinted and run.bold is None:
                            run.bold = True
                            if not run.font.size:
                                run.font.size = Pt(9)
                        elif not run.font.size:
                            run.font.size = Pt(9)
