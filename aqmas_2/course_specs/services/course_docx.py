"""
خدمة توليد وتصدير وثيقة توصيف المقرر الدراسي وخطة الطالب بصيغة Word (.docx)
المسندة إلى تطبيق course_specs (app3) وفق الهوية المؤسسية الموحدة (SSOT)
وبمطابقة كاملة لهيكل نموذج مجلس الاعتماد الأكاديمي (الأقسام 1–10 + خطة المقرر Syllabus).
"""

from __future__ import annotations

import io

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Pt, RGBColor

from core.docx_styler import (
    DARK_TEXT,
    PRIMARY_COLOR,
    add_document_header,
    add_section_heading,
    add_signatures_footer,
    add_sub_heading,
    apply_header_row_style,
    finalize_docx_table_runs,
    set_ltr,
    set_rtl,
    set_table_rtl,
    style_table_cell,
)
from course_specs.models import CourseSpecification
from course_specs.services.course_context import build_course_specification_context


def _add_cover_summary_box(doc, ctx: dict):
    """إضافة بطاقة غلاف أنيقة مطابقة لصفحة الغلاف الرسمية."""
    course = ctx["course"]
    program = ctx["program"]
    dept = ctx["dept"]
    faculty = ctx["faculty"]

    tbl = doc.add_table(rows=1, cols=1)
    set_table_rtl(tbl)
    cell = tbl.rows[0].cells[0]
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="F8FAFC"/>'))
    tcPr.append(
        parse_xml(
            f"<w:tcBorders {nsdecls('w')}>"
            '<w:top w:val="single" w:sz="12" w:space="0" w:color="1E3A8A"/>'
            '<w:left w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
            '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="1E3A8A"/>'
            '<w:right w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
            "</w:tcBorders>"
        )
    )
    tcPr.append(
        parse_xml(
            f"<w:tcMar {nsdecls('w')}>"
            '<w:top w:w="140" w:type="dxa"/>'
            '<w:bottom w:w="140" w:type="dxa"/>'
            '<w:left w:w="180" w:type="dxa"/>'
            '<w:right w:w="180" w:type="dxa"/>'
            "</w:tcMar>"
        )
    )

    lines = [
        ("الكلية / القسم / البرنامج", f"{faculty.arabic_name if faculty else '—'} — {dept.arabic_name if dept else '—'} — {program.program_name if program else '—'}"),
        ("المقرر الدراسي والرمز", f"{course.english_name or course.arabic_name} ({course.course_code})"),
        ("السنة / الفصل الدراسي", f"السنة {ctx['level_num']} — الفصل {ctx['sem_num']}"),
        ("إعداد (Prepared By)", ctx["prepared_by_display"]),
        ("مراجعة (Reviewed By)", ctx["reviewed_by_display"]),
        ("العام الجامعي / الإصدار", f"{ctx['effective_academic_year'] or '—'} (v{ctx['spec'].version_number})"),
    ]
    p0 = cell.paragraphs[0]
    for i, (lbl, val) in enumerate(lines):
        p = p0 if i == 0 else cell.add_paragraph()
        set_rtl(p)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after = Pt(2)
        r_lbl = p.add_run(f"{lbl}: ")
        r_lbl.font.name = "Arial"
        r_lbl.font.size = Pt(10)
        r_lbl.bold = True
        r_lbl.font.color.rgb = PRIMARY_COLOR
        r_val = p.add_run(str(val))
        r_val.font.name = "Arial"
        r_val.font.size = Pt(10)
        r_val.font.color.rgb = DARK_TEXT


def _add_course_identification_table(doc, ctx: dict):
    course = ctx["course"]
    program = ctx["program"]
    dept = ctx["dept"]
    faculty = ctx["faculty"]
    spec = ctx["spec"]

    add_section_heading(
        doc,
        "1- التعريف بالمقرر والمعلومات العامة (Course Identification and General Information)",
    )
    t1 = doc.add_table(rows=1, cols=2)
    set_table_rtl(t1)
    apply_header_row_style(t1.rows[0])
    t1.rows[0].cells[0].paragraphs[0].text = "البيان الأكاديمي (Item)"
    t1.rows[0].cells[1].paragraphs[0].text = "المعلومات المعتمدة (Details)"

    prereq_str = (
        f"{course.pre_request.course_code} — {course.pre_request.english_name or course.pre_request.arabic_name}"
        if course.pre_request
        else "لا يوجد (None)"
    )
    coreq_str = (
        f"{course.course_request.course_code} — {course.course_request.english_name or course.course_request.arabic_name}"
        if course.course_request
        else "لا يوجد (None)"
    )
    level_str = (
        f"السنة {ctx['level_num']} — الفصل الدراسي {ctx['sem_num']}"
        if ctx["level_num"] and ctx["sem_num"]
        else "—"
    )
    classification_parts = [
        f"النوع: {course.get_course_type_display()}",
        f"المصدر: {course.get_course_source_display()}",
        f"الطبيعة: {course.get_course_nature_display()}",
    ]
    if getattr(course, "elective_mode", "not_elective") != "not_elective":
        classification_parts.append(f"وضع الاختياري: {course.get_elective_mode_display()}")

    rows = [
        ("1. اسم المقرر (Course Title)", f"{course.english_name or '—'} ({course.arabic_name or '—'})"),
        ("2. رمز ورقم المقرر (Course Number & Code)", course.course_code),
        ("3. الساعات المعتمدة (Credit Hours)", f"{ctx['credit_hours_display']} ساعات معتمدة (نظري: {course.lecture_hours} | عملي: {course.practical_hours} | تمارين: {course.tutorial_hours} | تدريب: {course.training_hours})"),
        ("4. المستوى والفصل الدراسي (Study Level / Semester)", level_str),
        ("5. المتطلب السابق (Pre-requisite)", prereq_str),
        ("6. المتطلب المصاحب (Co-requisite)", coreq_str),
        ("7. البرنامج الأكاديمي (Program)", program.program_name if program else "—"),
        ("8. القسم والكلية (Department / Faculty)", f"{dept.arabic_name if dept else '—'} — {faculty.arabic_name if faculty else '—'}"),
        ("9. لغة تدريس المقرر (Language of Teaching)", ctx["effective_language"]),
        ("10. مكان تدريس المقرر (Location of Teaching)", ctx["effective_location"]),
        ("11. تصنيف المقرر (Classification)", " | ".join(classification_parts)),
        ("12. إعداد (Prepared By)", ctx["prepared_by_display"]),
        ("13. مراجعة (Reviewed By)", ctx["reviewed_by_display"]),
        ("14. جهات الاعتماد (Approved By)", " / ".join(ctx["approved_by_list"])),
        ("15. العام الجامعي والإصدار وحالة الاعتماد", f"{ctx['effective_academic_year'] or '—'} | الإصدار v{spec.version_number} | {spec.get_status_display()}"),
    ]
    if getattr(course, "elective_mode", "") == "elective_option" and course.parent_elective_course:
        parent_c = course.parent_elective_course
        rows.insert(
            11,
            (
                "المقرر الاختياري التابع له في الخطة",
                f"{parent_c.course_code} — {parent_c.arabic_name or parent_c.english_name}",
            ),
        )
    for label, val in rows:
        r = t1.add_row()
        style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9)
        style_table_cell(r.cells[1], font_size=9)
        r.cells[0].paragraphs[0].text = label
        r.cells[1].paragraphs[0].text = str(val)


def _add_description_section(doc, ctx: dict):
    spec = ctx["spec"]
    course = ctx["course"]
    add_section_heading(doc, "2- وصف المقرر وأهدافه (Course Description)")
    p = doc.add_paragraph()
    set_ltr(p)
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.2
    desc_text = (spec.general_description or course.description or "—").strip()
    r = p.add_run(desc_text)
    r.font.name = "Arial"
    r.font.size = Pt(9.5)
    r.font.color.rgb = DARK_TEXT

    if (spec.course_aims or "").strip():
        add_sub_heading(doc, "Course Aims / أهداف المقرر:", ltr=False)
        p_aim = doc.add_paragraph()
        set_ltr(p_aim)
        r_a = p_aim.add_run(spec.course_aims.strip())
        r_a.font.name = "Arial"
        r_a.font.size = Pt(9.5)


def _add_cilos_and_pilos_table(doc, ctx: dict, *, flat: bool = False):
    cilos = ctx["cilos"]
    if not flat:
        add_section_heading(
            doc,
            "3- مخرجات التعلم المقصودة للمقرر ومواءمتها مع مخرجات البرنامج (Intended Learning Outcomes - ILOs)",
        )
        t = doc.add_table(rows=1, cols=2)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "مخرجات تعلم البرنامج (PILOs)"
        t.rows[0].cells[1].paragraphs[0].text = "مخرجات تعلم المقرر (CILOs)"

        for dg in ctx["cilo_domain_groups"]:
            r_dom = t.add_row()
            merged = r_dom.cells[0].merge(r_dom.cells[1])
            merged.paragraphs[0].text = dg["title_ar"]
            style_table_cell(
                merged,
                fill_hex="E0E7FF",
                text_color=PRIMARY_COLOR,
                bold=True,
                font_size=9.5,
                align=WD_ALIGN_PARAGRAPH.RIGHT,
            )
            for pb in dg["pilo_rows"]:
                r = t.add_row()
                pilo_text = f"({pb['pilo_code']}) {pb['pilo_text']}" if pb["pilo_code"] != "—" else "—"
                r.cells[0].paragraphs[0].text = pilo_text
                style_table_cell(r.cells[0], fill_hex="F8FAFC", font_size=8.8, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)

                c_cell = r.cells[1]
                for idx, co in enumerate(pb["cilos"]):
                    p = c_cell.paragraphs[0] if idx == 0 else c_cell.add_paragraph()
                    set_ltr(p)
                    p.paragraph_format.space_before = Pt(2)
                    p.paragraph_format.space_after = Pt(2)
                    rc = p.add_run(f"{co.learning_outcome_code} - ")
                    rc.bold = True
                    rv = p.add_run(f"{co.verb_word} ")
                    rv.bold = True
                    p.add_run(co.rest_text)
                style_table_cell(c_cell, font_size=8.8, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)
    else:
        add_sub_heading(doc, "مخرجات تعلم المقرر (Course Intended Learning Outcomes - CILOs)")
        t = doc.add_table(rows=1, cols=2)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "الرمز (Code)"
        t.rows[0].cells[1].paragraphs[0].text = "نص مخرج تعلم المقرر (CILO Statement)"
        for co in cilos:
            r = t.add_row()
            r.cells[0].paragraphs[0].text = co.learning_outcome_code
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            p = r.cells[1].paragraphs[0]
            rv = p.add_run(f"{co.verb_word} ")
            rv.bold = True
            p.add_run(co.rest_text)
            style_table_cell(r.cells[1], font_size=9, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)


def _add_alignment_strategies_table(doc, ctx: dict):
    add_section_heading(
        doc,
        "4- مواءمة مخرجات تعلم المقرر مع استراتيجيات التدريس وأساليب التقييم (Alignment CILOs)",
    )
    groups = ctx["cilo_alignment_groups"]
    if not groups:
        return
    t = doc.add_table(rows=1, cols=3)
    set_table_rtl(t)
    apply_header_row_style(t.rows[0])
    t.rows[0].cells[0].paragraphs[0].text = "مخرجات تعلم المقرر (CILOs)"
    t.rows[0].cells[1].paragraphs[0].text = "استراتيجيات التدريس (Teaching Strategies)"
    t.rows[0].cells[2].paragraphs[0].text = "أساليب التقييم (Methods of Assessment)"

    for grp in groups:
        r = t.add_row()
        c0 = r.cells[0]
        for idx, co in enumerate(grp["cilos"]):
            p = c0.paragraphs[0] if idx == 0 else c0.add_paragraph()
            rc = p.add_run(f"{co.learning_outcome_code} - ")
            rc.bold = True
            rv = p.add_run(f"{co.verb_word} ")
            rv.bold = True
            p.add_run(co.rest_text)
        style_table_cell(c0, font_size=8.6, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)

        c1 = r.cells[1]
        for idx, name in enumerate(grp["teaching_strategies"] or ["—"]):
            p = c1.paragraphs[0] if idx == 0 else c1.add_paragraph()
            p.text = f"• {name}"
        style_table_cell(c1, font_size=8.6, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)

        c2 = r.cells[2]
        for idx, name in enumerate(grp["assessment_methods"] or ["—"]):
            p = c2.paragraphs[0] if idx == 0 else c2.add_paragraph()
            p.text = f"• {name}"
        style_table_cell(c2, font_size=8.6, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)


def _add_content_sections(doc, ctx: dict, *, include_cilo_col: bool = True):
    add_section_heading(doc, "5- محتوى المقرر الدراسي (Course Content)")

    add_sub_heading(doc, "أ) الجانب النظري (a – Theoretical Aspect):")
    topics = ctx["topics"]
    if topics:
        cols = 6 if include_cilo_col else 5
        t_th = doc.add_table(rows=1, cols=cols)
        set_table_rtl(t_th)
        apply_header_row_style(t_th.rows[0])
        headers = ["م", "الوحدة / الموضوع النظري", "المواضيع الفرعية التفصيلية", "عدد الأسابيع", "ساعات الاتصال"]
        if include_cilo_col:
            headers.append("مخرجات CILOs")
        for idx, h in enumerate(headers):
            t_th.rows[0].cells[idx].paragraphs[0].text = h

        for tt in topics:
            r = t_th.add_row()
            r.cells[0].paragraphs[0].text = str(tt.topic_order)
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[1].paragraphs[0].text = tt.topic_units or "—"
            style_table_cell(r.cells[1], bold=True, font_size=8.8, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)

            c_sub = r.cells[2]
            if tt.sub_topics_list:
                for idx, st in enumerate(tt.sub_topics_list):
                    p = c_sub.paragraphs[0] if idx == 0 else c_sub.add_paragraph()
                    rt = p.add_run(f"- {st.sub_title}")
                    rt.bold = bool((st.sub_text or "").strip())
                    if (st.sub_text or "").strip():
                        p.add_run(f": {st.sub_text.strip()}")
            else:
                c_sub.paragraphs[0].text = "—"
            style_table_cell(c_sub, font_size=8.4, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)

            r.cells[3].paragraphs[0].text = str(tt.number_of_weeks)
            style_table_cell(r.cells[3], font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[4].paragraphs[0].text = str(tt.contact_hours)
            style_table_cell(r.cells[4], bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
            if include_cilo_col:
                r.cells[5].paragraphs[0].text = tt.cilo_codes or "—"
                style_table_cell(r.cells[5], font_size=8.5, ltr=True, align=WD_ALIGN_PARAGRAPH.CENTER)

        r_tot = t_th.add_row()
        merged_tot = r_tot.cells[0].merge(r_tot.cells[2])
        merged_tot.paragraphs[0].text = "إجمالي الأسابيع وساعات الاتصال للجانب النظري"
        style_table_cell(merged_tot, fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
        r_tot.cells[3].paragraphs[0].text = str(ctx["total_topic_weeks"])
        style_table_cell(r_tot.cells[3], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
        r_tot.cells[4].paragraphs[0].text = str(ctx["total_topic_hours"])
        style_table_cell(r_tot.cells[4], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
        if include_cilo_col:
            r_tot.cells[5].paragraphs[0].text = ""
            style_table_cell(r_tot.cells[5], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9)

    practical_tasks = ctx["practical_tasks"]
    if practical_tasks:
        add_sub_heading(doc, "ب) الجانب العملي والمعمل (b – Practical Aspect):")
        cols = 5 if include_cilo_col else 4
        t_pr = doc.add_table(rows=1, cols=cols)
        set_table_rtl(t_pr)
        apply_header_row_style(t_pr.rows[0])
        headers = ["م", "المهمة / التجربة العملية", "عدد الأسابيع", "ساعات الاتصال"]
        if include_cilo_col:
            headers.append("مخرجات CILOs")
        for idx, h in enumerate(headers):
            t_pr.rows[0].cells[idx].paragraphs[0].text = h

        for pt in practical_tasks:
            r = t_pr.add_row()
            r.cells[0].paragraphs[0].text = str(pt.task_order)
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
            p_desc = r.cells[1].paragraphs[0]
            if pt.task_title:
                rt = p_desc.add_run(pt.task_title)
                rt.bold = True
                if pt.task_body:
                    p_desc.add_run(f"\n{pt.task_body}")
            else:
                p_desc.text = pt.task_body or pt.task_description or "—"
            style_table_cell(r.cells[1], font_size=8.7, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)
            r.cells[2].paragraphs[0].text = str(pt.number_of_weeks)
            style_table_cell(r.cells[2], font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[3].paragraphs[0].text = str(pt.contact_hours)
            style_table_cell(r.cells[3], bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
            if include_cilo_col:
                r.cells[4].paragraphs[0].text = pt.cilo_codes or "—"
                style_table_cell(r.cells[4], font_size=8.5, ltr=True, align=WD_ALIGN_PARAGRAPH.CENTER)

        r_tot = t_pr.add_row()
        merged_tot = r_tot.cells[0].merge(r_tot.cells[1])
        merged_tot.paragraphs[0].text = "إجمالي الأسابيع وساعات الاتصال للجانب العملي"
        style_table_cell(merged_tot, fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
        r_tot.cells[2].paragraphs[0].text = str(ctx["total_task_weeks"])
        style_table_cell(r_tot.cells[2], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
        r_tot.cells[3].paragraphs[0].text = str(ctx["total_task_hours"])
        style_table_cell(r_tot.cells[3], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
        if include_cilo_col:
            r_tot.cells[4].paragraphs[0].text = ""
            style_table_cell(r_tot.cells[4], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9)


def _add_strategies_lists(doc, ctx: dict):
    add_section_heading(doc, "6- استراتيجيات التدريس في المقرر (Teaching Strategies of the Course)")
    for ts in ctx["course_teaching_strategies"]:
        p = doc.add_paragraph()
        set_ltr(p)
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(1)
        r = p.add_run(f"• {ts.teaching_strategy_name}")
        r.font.name = "Arial"
        r.font.size = Pt(9.5)

    add_section_heading(doc, "7- أساليب وطرق التقييم في المقرر (Methods of Assessment of the Course)")
    for ast in ctx["course_assessment_strategies"]:
        p = doc.add_paragraph()
        set_ltr(p)
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(1)
        r = p.add_run(f"• {ast.assessment_strategy_name}")
        r.font.name = "Arial"
        r.font.size = Pt(9.5)


def _add_assessment_schedule(doc, ctx: dict):
    add_section_heading(doc, "8- أنشطة وأساليب التقييم وجدول توزيع الدرجات (Activities and Assessment Methods)")
    assessments = ctx["assessments"]
    if not assessments:
        return
    t = doc.add_table(rows=1, cols=6)
    set_table_rtl(t)
    apply_header_row_style(t.rows[0])
    for idx, h in enumerate(["م", "نشاط / أسلوب التقييم", "موعد التقييم", "الدرجة", "النسبة (%)", "مخرجات CILOs المقاسة"]):
        t.rows[0].cells[idx].paragraphs[0].text = h
    for idx, a in enumerate(assessments, 1):
        r = t.add_row()
        r.cells[0].paragraphs[0].text = str(idx)
        style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
        r.cells[1].paragraphs[0].text = a.assessment_method_name
        style_table_cell(r.cells[1], bold=True, font_size=8.8, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)
        r.cells[2].paragraphs[0].text = a.week_due_display_ar
        style_table_cell(r.cells[2], font_size=8.6, align=WD_ALIGN_PARAGRAPH.CENTER)
        r.cells[3].paragraphs[0].text = a.mark_display
        style_table_cell(r.cells[3], bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
        r.cells[4].paragraphs[0].text = f"{a.percentage_display}%"
        style_table_cell(r.cells[4], bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
        r.cells[5].paragraphs[0].text = a.aligned_cilo_codes or "—"
        style_table_cell(r.cells[5], font_size=8.3, ltr=True, align=WD_ALIGN_PARAGRAPH.CENTER)

    r_tot = t.add_row()
    merged = r_tot.cells[0].merge(r_tot.cells[2])
    merged.paragraphs[0].text = "المجموع الكلي (Total)"
    style_table_cell(merged, fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9.5, align=WD_ALIGN_PARAGRAPH.CENTER)
    r_tot.cells[3].paragraphs[0].text = ctx["total_marks"]
    style_table_cell(r_tot.cells[3], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9.5, align=WD_ALIGN_PARAGRAPH.CENTER)
    r_tot.cells[4].paragraphs[0].text = f"{ctx['total_pct']}%"
    style_table_cell(r_tot.cells[4], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9.5, align=WD_ALIGN_PARAGRAPH.CENTER)
    r_tot.cells[5].paragraphs[0].text = ""
    style_table_cell(r_tot.cells[5], fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9)


def _add_resources_section(doc, ctx: dict):
    add_section_heading(doc, "9- مراجع ومصادر التعلم (Learning Resources)")
    sections = [
        ("1- الكتب المقررة (Required Textbooks):", ctx["required_textbooks"], False),
        ("2- المراجع والقراءات الموصى بها (Recommended Readings and Reference Materials):", ctx["recommended_readings"], False),
        ("3- المواد الإلكترونية والمواقع (Electronic Materials and Web Sites):", ctx["electronic_resources"], True),
    ]
    for title, items, is_web in sections:
        if not items:
            continue
        add_sub_heading(doc, title)
        t = doc.add_table(rows=1, cols=2)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "م"
        t.rows[0].cells[1].paragraphs[0].text = "المرجع / التفاصيل"
        for idx, res in enumerate(items, 1):
            r = t.add_row()
            r.cells[0].paragraphs[0].text = str(idx)
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            p = r.cells[1].paragraphs[0]
            if is_web and res.resource_url:
                ru = p.add_run(f"{res.resource_url}\n")
                ru.bold = True
                ru.font.color.rgb = PRIMARY_COLOR
            rt = p.add_run(res.resource_title)
            rt.bold = True
            det = res.resource_detail_text if is_web else (res.resource_details or "")
            if det:
                p.add_run(f"\n{det}")
            style_table_cell(r.cells[1], font_size=8.9, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)


def _add_policies_section(doc, ctx: dict):
    add_section_heading(doc, "10- سياسات وضوابط المقرر الدراسي (Course Policies)")
    policies = ctx["policies"]
    if not policies:
        return
    t = doc.add_table(rows=1, cols=3)
    set_table_rtl(t)
    apply_header_row_style(t.rows[0])
    t.rows[0].cells[0].paragraphs[0].text = "م"
    t.rows[0].cells[1].paragraphs[0].text = "السياسة (Policy)"
    t.rows[0].cells[2].paragraphs[0].text = "الضوابط والتفاصيل (Description)"
    for idx, pol in enumerate(policies, 1):
        r = t.add_row()
        r.cells[0].paragraphs[0].text = str(idx)
        style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=8.8, align=WD_ALIGN_PARAGRAPH.CENTER)
        r.cells[1].paragraphs[0].text = pol.course_policy_title or "—"
        style_table_cell(r.cells[1], fill_hex="F8FAFC", bold=True, font_size=8.8, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)
        c2 = r.cells[2]
        if pol.policy_lines:
            for i_ln, ln in enumerate(pol.policy_lines):
                p = c2.paragraphs[0] if i_ln == 0 else c2.add_paragraph()
                p.text = f"- {ln}" if len(pol.policy_lines) > 1 else ln
        else:
            c2.paragraphs[0].text = "—"
        style_table_cell(c2, font_size=8.6, ltr=True, align=WD_ALIGN_PARAGRAPH.LEFT)


def generate_course_specification_docx(spec_id=None, mode: str = "all"):
    """
    توليد وثيقة Word (.docx) كاملة لتوصيف المقرر الدراسي (الأقسام 1–10)
    و/أو خطة المقرر الدراسي للطالب (Syllabus).
    """
    norm_mode = (mode or "all").strip().lower()
    if norm_mode not in ("all", "spec", "plan"):
        norm_mode = "all"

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
    spec = spec_qs.filter(pk=spec_id).first() if spec_id else spec_qs.first()

    if not spec:
        doc = docx.Document()
        doc.add_heading("لا توجد بيانات توصيف مقرر متاحة للتصدير حالياً", 0)
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out

    ctx = build_course_specification_context(spec, lang="ar", mode=norm_mode, include_attainment=False)
    course = ctx["course"]
    dept = ctx["dept"]
    faculty = ctx["faculty"]
    inst = ctx["institution"]

    course_ar = course.arabic_name or course.english_name or course.course_code
    course_en = course.english_name or course.arabic_name or course.course_code
    header_kwargs = {
        "issue_date": ctx["effective_academic_year"] or None,
        "faculty_name": faculty.arabic_name if faculty else "",
        "dept_name": dept.arabic_name if dept else "",
        "faculty_name_en": (faculty.english_name or "") if faculty else "",
        "dept_name_en": (dept.english_name or "") if dept else "",
    }
    if inst and inst.accreditation_council_ar:
        header_kwargs["badge_text"] = inst.accreditation_council_ar

    doc = docx.Document()

    # الجزء الأول: وثيقة توصيف المقرر الدراسي (Course Specification)
    if norm_mode in ("all", "spec"):
        add_document_header(
            doc,
            f"وثيقة توصيف مقرر: {course_ar} ({course.course_code})",
            f"Course Specification — {course_en} — الإصدار v{spec.version_number}",
            **header_kwargs,
        )
        _add_cover_summary_box(doc, ctx)
        _add_course_identification_table(doc, ctx)
        _add_description_section(doc, ctx)
        _add_cilos_and_pilos_table(doc, ctx, flat=False)
        _add_alignment_strategies_table(doc, ctx)
        _add_content_sections(doc, ctx, include_cilo_col=True)
        _add_strategies_lists(doc, ctx)
        _add_assessment_schedule(doc, ctx)
        _add_resources_section(doc, ctx)
        _add_policies_section(doc, ctx)

    # الجزء الثاني: خطة المقرر الدراسي للطالب (Course Plan / Syllabus)
    if norm_mode in ("all", "plan"):
        if norm_mode == "all":
            doc.add_page_break()
        add_document_header(
            doc,
            f"خطة المقرر الدراسي للطالب: {course_ar} ({course.course_code})",
            f"Course Plan (Syllabus) — {course_en} — الإصدار v{spec.version_number}",
            **header_kwargs,
        )
        _add_course_identification_table(doc, ctx)
        _add_description_section(doc, ctx)
        _add_cilos_and_pilos_table(doc, ctx, flat=True)
        _add_content_sections(doc, ctx, include_cilo_col=False)
        _add_strategies_lists(doc, ctx)
        _add_assessment_schedule(doc, ctx)
        _add_resources_section(doc, ctx)
        _add_policies_section(doc, ctx)

    add_signatures_footer(
        doc,
        prepared_by=ctx["prepared_by_display"],
        reviewer_name=ctx["reviewed_by_display"],
        faculty_dean_name=ctx["faculty_dean_name"],
        approver_name=ctx["qa_dean_name"],
        dept_name=dept.arabic_name if dept else "",
        faculty_name=faculty.arabic_name if faculty else "",
        qa_center_name=(inst.qa_center_name_ar if (inst and inst.qa_center_name_ar) else ""),
    )
    finalize_docx_table_runs(doc)

    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out
