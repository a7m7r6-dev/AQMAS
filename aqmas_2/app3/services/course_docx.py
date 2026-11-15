"""
خدمة توليد وتصدير وثيقة توصيف المقرر الدراسي بصيغة Word (.docx)
المسندة إلى تطبيق app3 ومطابقة لوثيقة توصيف المقرر المرجعي (Integrative Programming IT3225)
ولقوالب مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA).
"""

import io
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

from core.docx_styler import (
    add_document_header,
    add_section_heading,
    set_rtl,
    set_table_rtl,
    style_table_cell,
    apply_header_row_style,
    PRIMARY_COLOR,
    SECONDARY_COLOR,
    DARK_TEXT,
)
from app1.models import CourseOffering
from app3.models import (
    CourseSpecification,
    CourseOutcomes,
    TheoreticalTopic,
    PracticalTask,
    ActivitiesAndAssessmentMethod,
    LearningResource,
    CoursePolicy,
)


def generate_course_specification_docx(spec_id=None):
    """
    توليد وثيقة Word (.docx) كاملة لتوصيف المقرر الدراسي
    """
    if spec_id:
        spec = CourseSpecification.objects.filter(pk=spec_id).select_related("course_id", "instructor").first()
    else:
        spec = CourseSpecification.objects.select_related("course_id", "instructor").first()

    if not spec:
        doc = docx.Document()
        doc.add_heading("لا توجد بيانات توصيف مقرر متاحة للتصدير حالياً", 0)
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out

    course = spec.course_id
    offering = CourseOffering.objects.filter(course=course).select_related("academic_level", "study_plan__academic_program_id").first()
    program = offering.study_plan.academic_program_id if offering else None
    level = offering.academic_level if offering else None

    cilos = CourseOutcomes.objects.filter(course_id=course).order_by("order", "learning_outcome_code")
    theory_topics = TheoreticalTopic.objects.filter(course_id=course).order_by("topic_order")
    practical_tasks = PracticalTask.objects.filter(course_id=course).order_by("task_order")
    assessments = ActivitiesAndAssessmentMethod.objects.filter(course_id=course).order_by("order", "week_due")
    resources = LearningResource.objects.filter(course_id=course).order_by("order")
    policies = CoursePolicy.objects.filter(course_id=course).order_by("order")

    doc = docx.Document()

    # الترويسة والعنوان الرئيسي
    add_document_header(
        doc,
        f"وثيقة توصيف مقرر: {course.arabic_name or course.name} ({course.course_code})",
        f"Course Specification — {course.english_name or course.course_name} — الإصدار المعتمد {spec.version_number}",
    )

    # ---------------------------------------------------------
    # 1. التعريف بالمقرر والمعلومات العامة (Course Identification)
    # ---------------------------------------------------------
    add_section_heading(doc, "1- التعريف بالمقرر والمعلومات العامة (Course Identification & General Information)")
    t1 = doc.add_table(rows=1, cols=2)
    set_table_rtl(t1)
    apply_header_row_style(t1.rows[0])
    t1.rows[0].cells[0].paragraphs[0].text = "البيان الأكاديمي"
    t1.rows[0].cells[1].paragraphs[0].text = "المعلومات والمواصفات المعتمدة"

    t1_info = [
        ("اسم المقرر باللغة العربية", course.arabic_name or course.name),
        ("Course Title (English)", course.english_name or course.course_name),
        ("رمز ورقم المقرر (Course Code)", course.course_code),
        ("الساعات المعتمدة (Credit Hours)", f"{course.credit_hours} ساعات معتمدة"),
        ("توزيع الساعات التدريسية الأسبوعية", f"نظري: {course.lecture_hours} س | عملي/معمل: {course.practical_hours or course.lab_hours} س | تمارين: {course.tutorial_hours} س"),
        ("المستوى الدراسي والفصل", f"المستوى {level.level_number if level else '3'} — الفصل الدراسي {level.semester_number if level else '2'}"),
        ("المتطلب السابق للمقرر (Pre-requisite)", course.pre_request.course_code if course.pre_request else "لا يوجد"),
        ("البرنامج الأكاديمي الذي يُدرس فيه المقرر", program.name if program else "برنامج تكنولوجيا المعلومات"),
        ("لغة تدريس المقرر", "الإنجليزية والعربية"),
        ("أستاذ المقرر (Instructor)", spec.instructor.full_name if spec.instructor else (course.prepared_by or "د. جميل سعد حمزة")),
        ("الساعات المكتبية والتواصل", spec.office_hours or "الأحد والثلاثاء: 10:00 ص - 12:00 م (مكتب 312)"),
    ]
    for label, val in t1_info:
        r = t1.add_row()
        style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9.5)
        style_table_cell(r.cells[1], font_size=9.5)
        r.cells[0].paragraphs[0].text = label
        r.cells[1].paragraphs[0].text = str(val)

    # ---------------------------------------------------------
    # 2. وصف المقرر وأهدافه (Course Description & Aims)
    # ---------------------------------------------------------
    add_section_heading(doc, "2- وصف المقرر وأهدافه التعليمية (Course Description & Aims)")
    p_desc = doc.add_paragraph()
    set_rtl(p_desc)
    r_dh = p_desc.add_run("• وصف المقرر (Course Description):\n")
    r_dh.bold = True
    p_desc.add_run(spec.general_description or course.description)

    p_aims = doc.add_paragraph()
    set_rtl(p_aims)
    r_ah = p_aims.add_run("\n• أهداف المقرر (Course Aims):\n")
    r_ah.bold = True
    p_aims.add_run(spec.course_aims or "إكساب الطلبة المهارات والتقنيات اللازمة لبناء وتكامل النظم والبرمجيات غير المتجانسة.")

    # ---------------------------------------------------------
    # 3. مخرجات تعلم المقرر (CILOs)
    # ---------------------------------------------------------
    add_section_heading(doc, "3- مخرجات تعلم المقرر ومواءمتها مع مخرجات البرنامج (Course Intended Learning Outcomes - CILOs)")
    if cilos.exists():
        t_cilos = doc.add_table(rows=1, cols=4)
        set_table_rtl(t_cilos)
        apply_header_row_style(t_cilos.rows[0])
        t_cilos.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_cilos.rows[0].cells[1].paragraphs[0].text = "المجال المعرفي"
        t_cilos.rows[0].cells[2].paragraphs[0].text = "نص مخرج تعلم المقرر (CILO)"
        t_cilos.rows[0].cells[3].paragraphs[0].text = "مخرج البرنامج المقابل (PILO)"

        domain_names = {
            "A": "المعرفة والفهم (Knowledge)",
            "B": "المهارات الذهنية (Intellectual)",
            "C": "المهارات المهنية (Professional)",
            "D": "المهارات العامة (Transferable)",
        }
        for co in cilos:
            r = t_cilos.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], bold=True, font_size=8.5)
            style_table_cell(r.cells[2], font_size=9)
            style_table_cell(r.cells[3], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = co.learning_outcome_code
            r.cells[1].paragraphs[0].text = domain_names.get(co.cilo_domain, co.cilo_domain)
            r.cells[2].paragraphs[0].text = co.learning_outcome_text
            r.cells[3].paragraphs[0].text = co.link_type or "A1"

    # ---------------------------------------------------------
    # 4. محتوى المقرر النظري والعملي (Course Contents)
    # ---------------------------------------------------------
    add_section_heading(doc, "4- الموضوعات النظرية الأسبوعية للمقرر (Theoretical Topics)")
    if theory_topics.exists():
        t_th = doc.add_table(rows=1, cols=4)
        set_table_rtl(t_th)
        apply_header_row_style(t_th.rows[0])
        t_th.rows[0].cells[0].paragraphs[0].text = "الأسبوع"
        t_th.rows[0].cells[1].paragraphs[0].text = "الوحدات والموضوعات النظرية الأساسية والفرعية"
        t_th.rows[0].cells[2].paragraphs[0].text = "ساعات الاتصال"
        t_th.rows[0].cells[3].paragraphs[0].text = "مخرجات التعلم المرتبطة"
        for tt in theory_topics:
            r = t_th.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[3], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = f"الأسبوع {tt.topic_order}"
            r.cells[1].paragraphs[0].text = tt.topic_units
            r.cells[2].paragraphs[0].text = str(tt.contact_hours)
            r.cells[3].paragraphs[0].text = "A1, B1" if tt.topic_order <= 7 else "B2, C1, C2"

    add_section_heading(doc, "5- المهام والتطبيقات العملية المعملية (Practical / Laboratory Tasks)")
    if practical_tasks.exists():
        t_pr = doc.add_table(rows=1, cols=4)
        set_table_rtl(t_pr)
        apply_header_row_style(t_pr.rows[0])
        t_pr.rows[0].cells[0].paragraphs[0].text = "رقم المعمل"
        t_pr.rows[0].cells[1].paragraphs[0].text = "وصف المهمة العملية المعملية"
        t_pr.rows[0].cells[2].paragraphs[0].text = "ساعات الاتصال"
        t_pr.rows[0].cells[3].paragraphs[0].text = "المخرجات المغطاة"
        for pt in practical_tasks:
            r = t_pr.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[3], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = f"معمل {pt.task_order}"
            r.cells[1].paragraphs[0].text = pt.task_description
            r.cells[2].paragraphs[0].text = str(pt.contact_hours)
            r.cells[3].paragraphs[0].text = pt.cilos or "C1"

    # ---------------------------------------------------------
    # 6. مهام التقييم وجدول الدرجات (Assessment Schedule)
    # ---------------------------------------------------------
    add_section_heading(doc, "6- أنشطة ومهام التقييم وجدول الدرجات المعتمد (100 درجة)")
    if assessments.exists():
        t_ass = doc.add_table(rows=1, cols=5)
        set_table_rtl(t_ass)
        apply_header_row_style(t_ass.rows[0])
        for idx, h in enumerate(["م", "طريقة ونشاط التقييم", "أسبوع الاستحقاق", "الدرجة", "النسبة من الدرجة النهائية"]):
            t_ass.rows[0].cells[idx].paragraphs[0].text = h
        total_mark = 0
        total_pct = 0
        for idx, a in enumerate(assessments, 1):
            r = t_ass.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[3], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[4], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = str(idx)
            r.cells[1].paragraphs[0].text = a.assessment_method_name
            r.cells[2].paragraphs[0].text = f"الأسبوع {a.week_due}"
            r.cells[3].paragraphs[0].text = str(a.mark)
            r.cells[4].paragraphs[0].text = f"{a.percentage}%"
            total_mark += float(a.mark or 0)
            total_pct += float(a.percentage or 0)

        # صف المجموع النهائي
        r_tot = t_ass.add_row()
        for c in r_tot.cells:
            style_table_cell(c, fill_hex="1E3A8A", text_color=RGBColor(255, 255, 255), bold=True, font_size=9.5)
        r_tot.cells[0].paragraphs[0].text = "—"
        r_tot.cells[1].paragraphs[0].text = "إجمالي درجات التقييم للمقرر"
        r_tot.cells[2].paragraphs[0].text = "طوال الفصل"
        r_tot.cells[3].paragraphs[0].text = str(int(total_mark))
        r_tot.cells[4].paragraphs[0].text = f"{int(total_pct)}%"

    # ---------------------------------------------------------
    # 7. مصادر ومراجع التعلم
    # ---------------------------------------------------------
    add_section_heading(doc, "7- مراجع ومصادر التعلم (Learning Resources)")
    if resources.exists():
        t_res = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_res)
        apply_header_row_style(t_res.rows[0])
        t_res.rows[0].cells[0].paragraphs[0].text = "عنوان المرجع / الكتاب"
        t_res.rows[0].cells[1].paragraphs[0].text = "بيانات النشر والمؤلفون والروابط"
        t_res.rows[0].cells[2].paragraphs[0].text = "نوع المصدر"
        for res in resources:
            r = t_res.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = res.resource_title
            r.cells[1].paragraphs[0].text = res.resource_details
            r.cells[2].paragraphs[0].text = res.resource_type

    # ---------------------------------------------------------
    # 8. سياسات المقرر (Course Policies)
    # ---------------------------------------------------------
    add_section_heading(doc, "8- سياسات وضوابط المقرر (Course Policies)")
    if policies.exists():
        for pol in policies:
            p_pol = doc.add_paragraph()
            set_rtl(p_pol)
            r_pt = p_pol.add_run(f"• {pol.course_policy_title}: ")
            r_pt.bold = True
            p_pol.add_run(pol.description)

    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out
