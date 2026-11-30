"""
خدمة توليد وتصدير وثيقة توصيف البرنامج الأكاديمي الشاملة بصيغة Word (.docx)
المسندة إلى تطبيق app1 ومطابقة لمعايير مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA).
"""

import io
import docx
from docx.shared import Inches, Pt, RGBColor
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
    PRIMARY_COLOR,
    SECONDARY_COLOR,
    DARK_TEXT,
)
from academic_structure.models import (
    AcademicProgram,
    AcademicUnitObjective,
    ProgramObjective,
    ProgramPILOs,
    TeachingStrategy,
    AssessmentStrategy,
    ProgramPolicy,
    GraduateAttribute,
    FacilityRequired,
    ProgramAssessment,
    ProgramGradingScale,
)
from academic_structure.services.study_plan_helpers import build_study_plan_context
from program_specs.models import ProgramSpecification, MappingPILOsWithCourse, ReferenceProgram


def generate_program_specification_docx(program_id=None):
    """
    إنشاء وثيقة Word (.docx) رسمية وكاملة لتوصيف البرنامج الأكاديمي
    """
    if program_id:
        program = AcademicProgram.objects.filter(pk=program_id).first()
    else:
        program = AcademicProgram.objects.first()

    if not program:
        doc = docx.Document()
        doc.add_heading("لا توجد بيانات برنامج أكاديمي للتصدير حالياً", 0)
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out

    spec = ProgramSpecification.objects.filter(academic_program_id=program).first()
    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = faculty.parent_unit_id if faculty else None

    doc = docx.Document()

    # 1. الترويسة والعنوان الرئيسي
    version_label = f"v{spec.version_number}" if spec else "مسودة أولية"
    issue_label = (
        spec.last_approval_date.strftime("%Y-%m-%d")
        if spec and spec.last_approval_date
        else (getattr(spec, "academic_year", None) if spec else None)
    )
    add_document_header(
        doc,
        f"وثيقة توصيف {program.program_name}",
        f"{program.program_name} — الإصدار {version_label}",
        university_name=univ.arabic_name if univ else None,
        issue_date=issue_label,
        faculty_name=faculty.arabic_name if faculty else "",
        dept_name=dept.arabic_name if dept else "",
        faculty_name_en=(faculty.english_name or "") if faculty else "",
        dept_name_en=(dept.english_name or "") if dept else "",
    )

    # ---------------------------------------------------------
    # 1. معلومات وتعريف البرنامج (Program Identification)
    # ---------------------------------------------------------
    add_section_heading(doc, "1- معلومات وتعريف البرنامج الأكاديمي (Program Identification)")
    t1 = doc.add_table(rows=1, cols=2)
    set_table_rtl(t1)
    apply_header_row_style(t1.rows[0])
    t1.rows[0].cells[0].paragraphs[0].text = "البيان / العنصر الأكاديمي"
    t1.rows[0].cells[1].paragraphs[0].text = "التفاصيل والمواصفات المعتمدة"

    duration_semesters_str = (
        f" ({spec.duration_semesters} فصول دراسية)"
        if spec and spec.duration_semesters
        else ""
    )
    team_str = "—"
    if spec:
        if spec.preparation_team.exists():
            team_str = "، ".join(m.full_name for m in spec.preparation_team.all())
        elif spec.prepared_by:
            team_str = spec.prepared_by

    t1_rows = [
        ("عنوان البرنامج والمؤهل الممنوح", f"{program.program_name} ({program.degree_awarded})"),
        ("الكلية المسؤولة عن منح الدرجة", faculty.arabic_name if faculty else "—"),
        ("القسم المسؤول عن تنفيذ البرنامج", dept.arabic_name if dept else "—"),
        ("طبيعة البرنامج", spec.program_type if spec and spec.program_type else "—"),
        ("لغة تدريس البرنامج", spec.language_of_instruction if spec and spec.language_of_instruction else "—"),
        ("نظام الدراسة", spec.get_study_system_display() if spec and spec.study_system else "—"),
        ("نظام الحضور", spec.get_attendance_system_display() if spec and spec.attendance_system else "—"),
        ("المدة المطلوبة للتخرج", f"{program.duration_years} سنوات{duration_semesters_str}" if program.duration_years else "—"),
        ("إجمالي الساعات المعتمدة", f"{program.total_credit_hours} ساعة معتمدة" if program.total_credit_hours else "—"),
        ("مكان تنفيذ البرنامج", spec.place_implementation if spec and spec.place_implementation else "—"),
        ("سنة بدء البرنامج", spec.beginning_of_study_year.strftime("%Y") if spec and spec.beginning_of_study_year else "—"),
        ("شروط القبول والقيد", spec.admission_qualifications if spec and spec.admission_qualifications else "—"),
        ("متطلبات التخرج", spec.graduation_requirements if spec and spec.graduation_requirements else "—"),
        ("فريق إعداد وثيقة التوصيف", team_str),
    ]
    for label, val in t1_rows:
        row = t1.add_row()
        style_table_cell(row.cells[0], fill_hex="F8FAFC", bold=True, font_size=9.5)
        style_table_cell(row.cells[1], font_size=9.5)
        row.cells[0].paragraphs[0].text = label
        row.cells[1].paragraphs[0].text = str(val)

    # ---------------------------------------------------------
    # 2. المقدمة (Introduction)
    # ---------------------------------------------------------
    add_section_heading(doc, "2- مقدمة البرنامج (Introduction)")
    p_intro = doc.add_paragraph()
    set_rtl(p_intro)
    intro_text = spec.introduction if spec and spec.introduction else "—"
    p_intro.add_run(intro_text)

    # ---------------------------------------------------------
    # 3. رؤية ورسالة وأهداف الجامعة
    # ---------------------------------------------------------
    if univ:
        add_section_heading(doc, "3- رؤية ورسالة وقيم وأهداف الجامعة (University VMO)")
        p_u = doc.add_paragraph()
        set_rtl(p_u)
        p_u.add_run(f"• الرؤية: {univ.vision or '—'}\n• الرسالة: {univ.mission or '—'}\n• القيم: {univ.values or '—'}")
        u_objs = AcademicUnitObjective.objects.filter(academic_unit_id=univ).order_by("order")
        if u_objs.exists():
            p_uo = doc.add_paragraph()
            set_rtl(p_uo)
            p_uo.add_run("الأهداف الاستراتيجية للجامعة:\n" + "\n".join([f"  {o.objective_code}: {o.objective_text}" for o in u_objs]))

    # ---------------------------------------------------------
    # 4. رؤية ورسالة وأهداف الكلية
    # ---------------------------------------------------------
    if faculty:
        add_section_heading(doc, "4- رؤية ورسالة وأهداف الكلية (Faculty VMO)")
        p_f = doc.add_paragraph()
        set_rtl(p_f)
        p_f.add_run(f"• الرؤية: {faculty.vision or '—'}\n• الرسالة: {faculty.mission or '—'}\n• القيم: {faculty.values or '—'}")
        f_objs = AcademicUnitObjective.objects.filter(academic_unit_id=faculty).order_by("order")
        if f_objs.exists():
            p_fo = doc.add_paragraph()
            set_rtl(p_fo)
            p_fo.add_run("أهداف الكلية:\n" + "\n".join([f"  {o.objective_code}: {o.objective_text}" for o in f_objs]))

    # ---------------------------------------------------------
    # 5. رؤية ورسالة وأهداف القسم
    # ---------------------------------------------------------
    if dept:
        add_section_heading(doc, "5- رؤية ورسالة وأهداف القسم (Department VMO)")
        p_d = doc.add_paragraph()
        set_rtl(p_d)
        p_d.add_run(f"• الرؤية: {dept.vision or '—'}\n• الرسالة: {dept.mission or '—'}")
        d_objs = AcademicUnitObjective.objects.filter(academic_unit_id=dept).order_by("order")
        if d_objs.exists():
            p_do = doc.add_paragraph()
            set_rtl(p_do)
            p_do.add_run("أهداف القسم:\n" + "\n".join([f"  {o.objective_code}: {o.objective_text}" for o in d_objs]))

    # ---------------------------------------------------------
    # 6. رسالة وأهداف البرنامج (Program Mission & Objectives)
    # ---------------------------------------------------------
    add_section_heading(doc, "6- رسالة وأهداف البرنامج (Program Mission & Objectives)")
    p_pm = doc.add_paragraph()
    set_rtl(p_pm)
    p_pm.add_run(f"• رسالة البرنامج: {program.mission or '—'}")

    prog_objs = ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "objective_id")
    if prog_objs.exists():
        t_po = doc.add_table(rows=1, cols=2)
        set_table_rtl(t_po)
        apply_header_row_style(t_po.rows[0])
        t_po.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_po.rows[0].cells[1].paragraphs[0].text = "نص الهدف التعليمي للبرنامج (Program Objective)"
        for po in prog_objs:
            r = t_po.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9.5)
            r.cells[0].paragraphs[0].text = po.objective_id or ""
            r.cells[1].paragraphs[0].text = po.objective_text

    # ---------------------------------------------------------
    # 7. المرجعيات الأكاديمية للبرنامج (Program References)
    # ---------------------------------------------------------
    add_section_heading(doc, "7- المرجعيات الأكاديمية والمعايير القياسية (Program References)")
    refs = (
        list(ReferenceProgram.objects.filter(program_specification_id=spec).order_by("reference_type", "pk"))
        if spec
        else []
    )
    p_ref = doc.add_paragraph()
    set_rtl(p_ref)
    if refs:
        ref_lines = ["يستند البرنامج في بنائه وتوصيفه إلى المرجعيات المسجلة في قاعدة البيانات:"]
        for idx, ref in enumerate(refs, start=1):
            label = ref.university_name or ref.program_accrediting_body or "مرجع أكاديمي"
            country_part = f" ({ref.country})" if ref.country else ""
            body_part = f" — {ref.program_accrediting_body}" if ref.program_accrediting_body and ref.university_name else ""
            ref_lines.append(f"{idx}. {label}{country_part}{body_part}")
        p_ref.add_run("\n".join(ref_lines))
    else:
        p_ref.add_run("لا توجد مرجعيات أكاديمية مسجلة لهذا البرنامج في قاعدة البيانات حتى الآن.")

    # ---------------------------------------------------------
    # 8. مواصفات المتخرج (Graduate Attributes)
    # ---------------------------------------------------------
    grad_attrs = GraduateAttribute.objects.filter(academic_program_id=program).order_by("order", "attribute_code")
    if grad_attrs.exists():
        add_section_heading(doc, "8- مواصفات المتخرج من البرنامج (Graduate Attributes)")
        t_ga = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_ga)
        apply_header_row_style(t_ga.rows[0])
        t_ga.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_ga.rows[0].cells[1].paragraphs[0].text = "سمة المتخرج"
        t_ga.rows[0].cells[2].paragraphs[0].text = "الوصف التفصيلي للجدارة"
        for ga in grad_attrs:
            r = t_ga.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], bold=True, font_size=9.5)
            style_table_cell(r.cells[2], font_size=9)
            r.cells[0].paragraphs[0].text = ga.attribute_code
            r.cells[1].paragraphs[0].text = ga.attribute_name
            r.cells[2].paragraphs[0].text = ga.description

    # ---------------------------------------------------------
    # 9. مخرجات التعلم المقصودة للبرنامج (PILOs)
    # ---------------------------------------------------------
    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by("order", "plo_code")
    if pilos.exists():
        add_section_heading(doc, "9- مخرجات التعلم المقصودة للبرنامج (Program PILOs)")
        t_pilo = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_pilo)
        apply_header_row_style(t_pilo.rows[0])
        t_pilo.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_pilo.rows[0].cells[1].paragraphs[0].text = "المجال (Domain)"
        t_pilo.rows[0].cells[2].paragraphs[0].text = "نص مخرج التعلم المقصود (Intended Learning Outcome)"

        domain_labels = {
            "A": "المعرفة والفهم (Knowledge & Understanding)",
            "B": "المهارات الذهنية والفكرية (Intellectual Skills)",
            "C": "المهارات المهنية والعملية (Professional Skills)",
            "D": "المهارات العامة والقابلة للنقل (Transferable Skills)",
        }
        for p in pilos:
            r = t_pilo.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], bold=True, font_size=8.5)
            style_table_cell(r.cells[2], font_size=9)
            r.cells[0].paragraphs[0].text = p.plo_code
            r.cells[1].paragraphs[0].text = getattr(p, "domain_name", domain_labels.get(p.pilos_type, p.pilos_type))
            r.cells[2].paragraphs[0].text = p.pilos_text

    # ---------------------------------------------------------
    # 10. استراتيجيات التدريس والتقييم للبرنامج
    # ---------------------------------------------------------
    add_section_heading(doc, "10- استراتيجيات التعليم والتعلم والتقييم للبرنامج")
    t_strat = doc.add_table(rows=1, cols=2)
    set_table_rtl(t_strat)
    apply_header_row_style(t_strat.rows[0])
    t_strat.rows[0].cells[0].paragraphs[0].text = "استراتيجيات التعليم والتعلم (Teaching Strategies)"
    t_strat.rows[0].cells[1].paragraphs[0].text = "استراتيجيات التقييم (Assessment Strategies)"

    t_strats = list(TeachingStrategy.objects.filter(academic_program_id=program))
    a_strats = list(AssessmentStrategy.objects.filter(academic_program_id=program))
    max_s = max(len(t_strats), len(a_strats), 1)
    for i in range(max_s):
        r = t_strat.add_row()
        style_table_cell(r.cells[0], font_size=9)
        style_table_cell(r.cells[1], font_size=9)
        ts_text = f"• {t_strats[i].teaching_strategy_name}: {t_strats[i].teaching_strategy_description}" if i < len(t_strats) else "—"
        as_text = f"• {a_strats[i].assessment_strategy_name}: {a_strats[i].assessment_strategy_description}" if i < len(a_strats) else "—"
        r.cells[0].paragraphs[0].text = ts_text
        r.cells[1].paragraphs[0].text = as_text

    # ---------------------------------------------------------
    # 11. الخطة الدراسية الكاملة لـ 4 سنوات ومقررات البرنامج
    # ---------------------------------------------------------
    add_section_heading(doc, "11- الخطة الدراسية وتوزيع المقررات على المستويات (Study Plan)")
    plan_ctx = build_study_plan_context(program, include_empty_req_rows=True)
    study_plan = plan_ctx["study_plan"]
    offerings = plan_ctx["offerings"]
    structured_levels = plan_ctx["structured_levels"]
    elective_groups = plan_ctx["elective_groups"]

    if structured_levels:
        t_plan = doc.add_table(rows=1, cols=8)
        set_table_rtl(t_plan)
        apply_header_row_style(t_plan.rows[0])
        headers = ["المستوى-الفصل", "رمز المقرر", "اسم المقرر باللغة العربية", "Course Name", "معتمدة", "نظري", "عملي", "المتطلب السابق"]
        for idx, h in enumerate(headers):
            t_plan.rows[0].cells[idx].paragraphs[0].text = h

        for lvl in structured_levels:
            for sem in lvl["semesters"]:
                for item in sem["items"]:
                    c = item.course
                    r = t_plan.add_row()
                    for cell in r.cells:
                        style_table_cell(cell, font_size=8.5)
                    r.cells[0].paragraphs[0].text = f"{lvl['level_number']}-{sem['semester_number']}"
                    r.cells[1].paragraphs[0].text = c.course_code
                    r.cells[2].paragraphs[0].text = c.arabic_name or c.course_name
                    r.cells[3].paragraphs[0].text = c.english_name or c.course_name
                    r.cells[4].paragraphs[0].text = str(c.credit_hours)
                    r.cells[5].paragraphs[0].text = str(c.lecture_hours)
                    r.cells[6].paragraphs[0].text = str(getattr(item, "p_hours", c.practical_hours or 0))
                    r.cells[7].paragraphs[0].text = item.prerequisite

    if elective_groups:
        p_elec_h = doc.add_paragraph()
        set_rtl(p_elec_h)
        p_elec_h.add_run("• جدول المقررات الاختيارية للبرنامج (مقرر اختياري 1 ومقرر اختياري 2):").bold = True

        t_elec = doc.add_table(rows=1, cols=8)
        set_table_rtl(t_elec)
        apply_header_row_style(t_elec.rows[0])
        e_headers = ["المستوى-الفصل", "رمز المقرر", "اسم المقرر باللغة العربية", "Course Name", "معتمدة", "نظري", "عملي", "المتطلب السابق"]
        for idx, h in enumerate(e_headers):
            t_elec.rows[0].cells[idx].paragraphs[0].text = h

        for grp in elective_groups:
            grp_row = t_elec.add_row()
            merged = grp_row.cells[0].merge(grp_row.cells[7])
            style_table_cell(merged, fill_hex="DCFCE7", bold=True, font_size=9)
            merged.paragraphs[0].text = f"📌 {grp['slot_name_ar']} — {grp['title_ar']} ({grp['instruction_ar']})"
            for c_item in grp["courses"]:
                r = t_elec.add_row()
                for cell in r.cells:
                    style_table_cell(cell, font_size=8.5)
                r.cells[0].paragraphs[0].text = c_item["term"]
                r.cells[1].paragraphs[0].text = c_item["code"]
                r.cells[2].paragraphs[0].text = c_item["name_ar"]
                r.cells[3].paragraphs[0].text = c_item["name_en"]
                r.cells[4].paragraphs[0].text = str(c_item["ch"])
                r.cells[5].paragraphs[0].text = str(c_item["l"])
                r.cells[6].paragraphs[0].text = str(c_item["p"])
                r.cells[7].paragraphs[0].text = c_item["prereq"]

    # ---------------------------------------------------------
    # 12. خارطة المنهاج (Curriculum Map)
    # ---------------------------------------------------------
    add_section_heading(doc, "12- خارطة المنهاج ومصفوفة مواءمة المقررات مع مخرجات البرنامج (Curriculum Map)")
    c_maps = MappingPILOsWithCourse.objects.filter(course__course_offering__study_plan=study_plan).select_related("course", "pilo") if study_plan else MappingPILOsWithCourse.objects.none()
    if c_maps.exists():
        pilo_codes = list(pilos.values_list("plo_code", flat=True))
        t_cmap = doc.add_table(rows=1, cols=len(pilo_codes) + 2)
        set_table_rtl(t_cmap)
        apply_header_row_style(t_cmap.rows[0])
        t_cmap.rows[0].cells[0].paragraphs[0].text = "رمز المقرر"
        t_cmap.rows[0].cells[1].paragraphs[0].text = "اسم المقرر"
        for idx, p_code in enumerate(pilo_codes):
            t_cmap.rows[0].cells[idx + 2].paragraphs[0].text = p_code

        # تجميع الروابط
        c_pilo_dict = {}
        for cm in c_maps:
            c_pilo_dict.setdefault(cm.course.course_code, set()).add(cm.pilo.plo_code)

        for off in offerings:
            c = off.course
            r = t_cmap.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=8, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=8)
            r.cells[0].paragraphs[0].text = c.course_code
            r.cells[1].paragraphs[0].text = c.arabic_name or c.course_name
            linked_set = c_pilo_dict.get(c.course_code, set())
            for idx, p_code in enumerate(pilo_codes):
                style_table_cell(r.cells[idx + 2], font_size=8, align=WD_ALIGN_PARAGRAPH.CENTER)
                r.cells[idx + 2].paragraphs[0].text = "✓" if p_code in linked_set else ""

    # ---------------------------------------------------------
    # 13. التسهيلات وسياسات البرنامج ونظام التقديرات
    # ---------------------------------------------------------
    add_section_heading(doc, "13- التسهيلات والسياسات الأكاديمية ونظام التقديرات للبرنامج")
    policies = ProgramPolicy.objects.filter(academic_program_id=program)
    if policies.exists():
        for pol in policies:
            p_p = doc.add_paragraph()
            set_rtl(p_p)
            r_pt = p_p.add_run(f"• {pol.policy_title}: ")
            r_pt.bold = True
            p_p.add_run(pol.policy_text)

    effective_pass = program.get_effective_passing_grade()
    grading_scales = list(
        ProgramGradingScale.objects.filter(academic_program_id=program).order_by("-min_score", "order", "pk")
    )
    if effective_pass is not None or grading_scales:
        p_gs_h = doc.add_paragraph()
        set_rtl(p_gs_h)
        pass_label = f" (الحد الأدنى للنجاح: {effective_pass:g}%)" if effective_pass is not None else ""
        p_gs_h.add_run(f"• سلم التقديرات ودرجة النجاح المعتمدة للبرنامج{pass_label}:").bold = True
        if grading_scales:
            t_gs = doc.add_table(rows=1, cols=4)
            set_table_rtl(t_gs)
            apply_header_row_style(t_gs.rows[0])
            for idx, h in enumerate(["النسبة المئوية (%)", "التقدير بالعربية", "Grade (EN)", "الحالة"]):
                t_gs.rows[0].cells[idx].paragraphs[0].text = h
            for gs in grading_scales:
                r = t_gs.add_row()
                for cell in r.cells:
                    style_table_cell(cell, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
                r.cells[0].paragraphs[0].text = f"{gs.range_display}%"
                r.cells[1].paragraphs[0].text = gs.grade_ar
                r.cells[2].paragraphs[0].text = gs.grade_en or "—"
                r.cells[3].paragraphs[0].text = "ناجح (Pass)" if gs.is_passing else "راسب (Fail)"

    # التجهيزات والمرافق المطلوبة (Facilities Required)
    facilities = FacilityRequired.objects.filter(academic_program_id=program)
    if facilities.exists():
        p_fac_h = doc.add_paragraph()
        set_rtl(p_fac_h)
        p_fac_h.add_run("• التجهيزات والمرافق التعليمية المطلوبة للبرنامج (Facilities Required):").bold = True
        t_fac = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_fac)
        apply_header_row_style(t_fac.rows[0])
        t_fac.rows[0].cells[0].paragraphs[0].text = "م."
        t_fac.rows[0].cells[1].paragraphs[0].text = "اسم ومواصفات المرفق"
        t_fac.rows[0].cells[2].paragraphs[0].text = "نوع المرفق (Facility Type)"
        for idx, f in enumerate(facilities, start=1):
            r = t_fac.add_row()
            for cell in r.cells:
                style_table_cell(cell, font_size=9)
            r.cells[0].paragraphs[0].text = str(idx)
            r.cells[1].paragraphs[0].text = f.facility_name
            r.cells[2].paragraphs[0].text = f.facility_type

    # ---------------------------------------------------------
    # 14. تقييم البرنامج الأكاديمي (23- Program Assessment)
    # ---------------------------------------------------------
    assessments = ProgramAssessment.objects.filter(academic_program_id=program)
    if assessments.exists():
        add_section_heading(doc, "14- تقييم البرنامج الأكاديمي (23- Program Assessment)")
        t_ass = doc.add_table(rows=1, cols=4)
        set_table_rtl(t_ass)
        apply_header_row_style(t_ass.rows[0])
        t_ass.rows[0].cells[0].paragraphs[0].text = "م."
        t_ass.rows[0].cells[1].paragraphs[0].text = "Type of the Sample who Assess the program"
        t_ass.rows[0].cells[2].paragraphs[0].text = "Instruments used"
        t_ass.rows[0].cells[3].paragraphs[0].text = "Sample"
        for idx, a in enumerate(assessments, start=1):
            r = t_ass.add_row()
            for cell in r.cells:
                style_table_cell(cell, font_size=9)
            r.cells[0].paragraphs[0].text = str(idx)
            r.cells[1].paragraphs[0].text = a.assessment_type
            r.cells[2].paragraphs[0].text = a.instruments_display
            r.cells[3].paragraphs[0].text = a.sample

    add_signatures_footer(
        doc,
        prepared_by=team_str if team_str != "—" else "",
        dept_name=dept.arabic_name if dept else "",
        faculty_name=faculty.arabic_name if faculty else "",
    )
    finalize_docx_table_runs(doc)

    # حفظ الملف في ذاكرة الإخراج
    output = io.BytesIO()
    doc.save(output)
    output.seek(0)
    return output
