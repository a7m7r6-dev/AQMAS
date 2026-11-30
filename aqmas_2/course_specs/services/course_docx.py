"""
خدمة توليد وتصدير وثيقة توصيف المقرر الدراسي بصيغة Word (.docx)
المسندة إلى تطبيق app3 وفق الهوية المؤسسية الموحدة (SSOT).
"""

import io
import docx
from docx.shared import RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

from core.docx_styler import (
    add_document_header,
    add_section_heading,
    add_signatures_footer,
    finalize_docx_table_runs,
    set_rtl,
    set_table_rtl,
    style_table_cell,
    apply_header_row_style,
)
from core.models import InstitutionProfile
from academic_structure.models import CourseOffering
from program_specs.models import ProgramSpecification
from course_specs.models import (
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
    spec_qs = CourseSpecification.objects.select_related(
        "course_id",
        "course_id__parent_elective_course",
        "course_id__pre_request",
        "course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        "instructor",
    )
    if spec_id:
        spec = spec_qs.filter(pk=spec_id).first()
    else:
        spec = spec_qs.first()

    if not spec:
        doc = docx.Document()
        doc.add_heading("لا توجد بيانات توصيف مقرر متاحة للتصدير حالياً", 0)
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out

    course = spec.course_id
    offering_qs = CourseOffering.objects.select_related(
        "academic_level",
        "study_plan__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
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
    level = offering.academic_level if offering else None
    inst = InstitutionProfile.get_active()

    cilos = (
        CourseOutcomes.objects.filter(course_id=course)
        .select_related("pilo")
        .order_by("order", "learning_outcome_code")
    )
    theory_topics = (
        TheoreticalTopic.objects.filter(course_id=course)
        .prefetch_related("theoretical_topic_mapping_course_outcomes")
        .order_by("topic_order")
    )
    practical_tasks = (
        PracticalTask.objects.filter(course_id=course)
        .prefetch_related("practical_task_mapping")
        .order_by("task_order")
    )
    assessments = ActivitiesAndAssessmentMethod.objects.filter(course_id=course).order_by("order", "week_due")
    resources = LearningResource.objects.filter(course_id=course).order_by("order")
    policies = CoursePolicy.objects.filter(course_id=course).order_by("order")

    doc = docx.Document()

    # الترويسة والعنوان الرئيسي وفق مصدر الحقيقة الواحد (SSOT)
    course_ar = course.arabic_name or course.english_name or course.course_code
    course_en = course.english_name or course.arabic_name or course.course_code
    effective_year = spec.academic_year or (inst.active_academic_year if inst else None)

    header_kwargs = {
        "issue_date": effective_year,
        "faculty_name": faculty.arabic_name if faculty else "",
        "dept_name": dept.arabic_name if dept else "",
        "faculty_name_en": (faculty.english_name or "") if faculty else "",
        "dept_name_en": (dept.english_name or "") if dept else "",
    }
    if inst and inst.accreditation_council_ar:
        header_kwargs["badge_text"] = inst.accreditation_council_ar

    add_document_header(
        doc,
        f"وثيقة توصيف مقرر: {course_ar} ({course.course_code})",
        f"Course Specification — {course_en} — الإصدار v{spec.version_number}",
        **header_kwargs,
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

    prog_lang = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .values_list("language_of_instruction", flat=True)
        .first()
        if program
        else None
    )
    level_num = level.level_number if level else course.level_number
    sem_num = level.semester_number if level else course.semester_number
    level_str = (
        f"المستوى {level_num} — الفصل الدراسي {sem_num}"
        if level_num is not None and sem_num is not None
        else "—"
    )
    instructor_name = (
        spec.instructor.full_name
        if (spec.instructor and spec.instructor.full_name)
        else "—"
    )
    office_hours_str = (
        spec.office_hours
        or (spec.instructor.office_hours if spec.instructor and spec.instructor.office_hours else "")
        or "—"
    )

    course_type_disp = (
        course.get_course_type_display()
        if hasattr(course, "get_course_type_display")
        else "—"
    )
    course_source_disp = (
        course.get_course_source_display()
        if hasattr(course, "get_course_source_display")
        else "—"
    )
    course_nature_disp = (
        course.get_course_nature_display()
        if hasattr(course, "get_course_nature_display")
        else "—"
    )
    classification_parts = [
        f"النوع: {course_type_disp}",
        f"المصدر: {course_source_disp}",
        f"الطبيعة: {course_nature_disp}",
    ]
    if (
        getattr(course, "elective_mode", "not_elective") != "not_elective"
        and hasattr(course, "get_elective_mode_display")
    ):
        classification_parts.append(f"وضع الاختياري: {course.get_elective_mode_display()}")
    classification_str = " | ".join(classification_parts)

    t1_info = [
        ("اسم المقرر باللغة العربية", course.arabic_name or "—"),
        ("Course Title (English)", course.english_name or course.arabic_name or "—"),
        ("رمز ورقم المقرر (Course Code)", course.course_code),
        ("تصنيف المقرر (Course Classification)", classification_str),
    ]
    if getattr(course, "elective_mode", "") == "elective_option" and getattr(
        course, "parent_elective_course", None
    ):
        parent_c = course.parent_elective_course
        parent_label = f"{parent_c.course_code} — {parent_c.arabic_name or parent_c.english_name}"
        t1_info.append(("المقرر الاختياري التابع له في الخطة", parent_label))

    t1_info.extend(
        [
            ("الساعات المعتمدة (Credit Hours)", f"{course.credit_hours} ساعات معتمدة"),
            (
                "توزيع الساعات التدريسية الأسبوعية",
                f"نظري: {course.lecture_hours} | عملي: {course.practical_hours} | تمارين: {course.tutorial_hours} | تدريب: {course.training_hours}",
            ),
            ("المستوى الدراسي والفصل", level_str),
            ("المتطلب السابق للمقرر (Pre-requisite)", course.pre_request.course_code if course.pre_request else "لا يوجد"),
            ("البرنامج الأكاديمي الذي يُدرس فيه المقرر", program.program_name if program else "—"),
            ("القسم والكلية", f"{dept.arabic_name if dept else '—'} — {faculty.arabic_name if faculty else '—'}"),
            ("العام الجامعي", effective_year or "—"),
            ("لغة تدريس المقرر", prog_lang or "—"),
            ("أستاذ المقرر (Instructor)", instructor_name),
            ("الساعات المكتبية والتواصل", office_hours_str),
        ]
    )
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
    p_desc.add_run(spec.general_description or course.description or "—")

    p_aims = doc.add_paragraph()
    set_rtl(p_aims)
    r_ah = p_aims.add_run("\n• أهداف المقرر (Course Aims):\n")
    r_ah.bold = True
    p_aims.add_run(spec.course_aims or "—")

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
            r.cells[3].paragraphs[0].text = co.pilo.plo_code if co.pilo else "—"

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
            linked_cilos = ", ".join(
                sorted(
                    c.learning_outcome_code
                    for c in tt.theoretical_topic_mapping_course_outcomes.all()
                    if c.learning_outcome_code
                )
            )
            r.cells[3].paragraphs[0].text = linked_cilos or "—"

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
            pt_cilos = pt.cilos or ", ".join(
                sorted(
                    c.learning_outcome_code
                    for c in pt.practical_task_mapping.all()
                    if c.learning_outcome_code
                )
            )
            r.cells[3].paragraphs[0].text = pt_cilos or "—"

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

    add_signatures_footer(
        doc,
        prepared_by=instructor_name,
        dept_name=dept.arabic_name if dept else "",
        faculty_name=faculty.arabic_name if faculty else "",
        qa_center_name=(inst.qa_center_name_ar if (inst and inst.qa_center_name_ar) else ""),
    )
    finalize_docx_table_runs(doc)

    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out
