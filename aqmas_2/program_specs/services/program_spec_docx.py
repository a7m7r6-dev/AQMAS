"""
محرك توليد وتصدير وثيقة توصيف البرنامج الأكاديمي الشاملة بصيغة Word (.docx)
المعزول 100% داخل تطبيق program_specs — يقرأ كافة بيانات التوصيف من إصدار ProgramSpecification فقط
(دون استيراد أي أهداف أو مخرجات أو مقررات أو استراتيجيات أو سياسات من academic_structure).
"""

from __future__ import annotations

import io
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH

from core.docx_styler import (
    add_document_header,
    add_section_heading,
    add_signatures_footer,
    apply_header_row_style,
    finalize_docx_table_runs,
    set_rtl,
    set_table_rtl,
    style_table_cell,
)
from program_specs.models import ProgramSpecification
from program_specs.services.alignment_helpers import enrich_program_spec_context


def generate_spec_version_docx(spec_id: int | None = None) -> io.BytesIO:
    """إنشاء وثيقة Word (.docx) رسمية وكاملة لإصدار محدد من ProgramSpecification."""
    if spec_id:
        spec = (
            ProgramSpecification.objects.filter(pk=spec_id)
            .select_related(
                "academic_program_id",
                "academic_program_id__academic_unit_id",
                "academic_program_id__academic_unit_id__parent_unit_id",
                "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
            )
            .first()
        )
    else:
        spec = (
            ProgramSpecification.objects.select_related(
                "academic_program_id",
                "academic_program_id__academic_unit_id",
                "academic_program_id__academic_unit_id__parent_unit_id",
                "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
            )
            .order_by("-is_active", "-version_number", "-pk")
            .first()
        )

    if not spec:
        doc = docx.Document()
        doc.add_heading("لا توجد وثيقة توصيف برنامج للتصدير حالياً", 0)
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out

    ctx = enrich_program_spec_context({}, spec)
    program = spec.academic_program_id
    dept = ctx.get("dept")
    faculty = ctx.get("faculty")
    univ = ctx.get("univ")

    doc = docx.Document()

    version_label = f"v{spec.version_number}"
    issue_label = (
        spec.last_approval_date.strftime("%Y-%m-%d")
        if spec.last_approval_date
        else (spec.academic_year or None)
    )
    prog_name = program.program_name if program else "البرنامج الأكاديمي"
    add_document_header(
        doc,
        f"وثيقة توصيف {prog_name}",
        f"{prog_name} — الإصدار {version_label} ({spec.get_status_display()})",
        university_name=univ.arabic_name if univ else None,
        issue_date=issue_label,
        faculty_name=faculty.arabic_name if faculty else "",
        dept_name=dept.arabic_name if dept else "",
        faculty_name_en=(faculty.english_name or "") if faculty else "",
        dept_name_en=(dept.english_name or "") if dept else "",
    )

    # 1. معلومات وتعريف البرنامج
    add_section_heading(doc, "1- معلومات وتعريف البرنامج الأكاديمي (Program Identification)")
    t1 = doc.add_table(rows=1, cols=2)
    set_table_rtl(t1)
    t1.rows[0].cells[0].paragraphs[0].text = "البيان / العنصر الأكاديمي"
    t1.rows[0].cells[1].paragraphs[0].text = "التفاصيل والمواصفات في هذا الإصدار"
    apply_header_row_style(t1.rows[0])

    duration_semesters_str = f" ({spec.duration_semesters} فصول دراسية)" if spec.duration_semesters else ""
    team_str = "—"
    if spec.preparation_team.exists():
        team_str = "، ".join(m.full_name for m in spec.preparation_team.all())
    elif spec.prepared_by:
        team_str = spec.prepared_by

    total_ch = spec.compute_total_credit_hours()
    t1_rows = [
        ("عنوان البرنامج والمؤهل الممنوح", f"{prog_name} ({spec.get_degree_type_display()})"),
        ("الكلية المسؤولة عن منح الدرجة", faculty.arabic_name if faculty else "—"),
        ("القسم / الوحدة المسؤولة", spec.responsible_unit or (dept.arabic_name if dept else "—")),
        ("طبيعة البرنامج", spec.program_type or "—"),
        ("لغة تدريس البرنامج", spec.language_of_instruction or "—"),
        ("نظام الدراسة", spec.get_study_system_display() if spec.study_system else "—"),
        ("نظام الحضور", spec.get_attendance_system_display() if spec.attendance_system else "—"),
        ("المدة المطلوبة للتخرج", f"{spec.study_duration or '—'}{duration_semesters_str}"),
        ("إجمالي الساعات المعتمدة (في هذا الإصدار)", f"{total_ch:g} ساعة معتمدة"),
        ("مكان تنفيذ البرنامج", spec.place_implementation or "—"),
        ("سنة بدء البرنامج", spec.beginning_of_study_year.strftime("%Y") if spec.beginning_of_study_year else "—"),
        ("شروط القبول والقيد", spec.admission_qualifications or "—"),
        ("متطلبات التخرج", spec.graduation_requirements or "—"),
        ("فريق إعداد وثيقة التوصيف", team_str),
    ]
    for label, val in t1_rows:
        row = t1.add_row()
        row.cells[0].paragraphs[0].text = label
        row.cells[1].paragraphs[0].text = str(val)
        style_table_cell(row.cells[0], fill_hex="F8FAFC", bold=True, font_size=9.5)
        style_table_cell(row.cells[1], font_size=9.5)

    # 2. المقدمة
    add_section_heading(doc, "2- مقدمة البرنامج (Introduction)")
    p_intro = doc.add_paragraph()
    set_rtl(p_intro)
    p_intro.add_run(spec.introduction or spec.specification_text or "—")

    # 3. رسالة وأهداف البرنامج (من program_specs فقط)
    add_section_heading(doc, "3- رسالة وأهداف البرنامج (Program Mission & Objectives)")
    p_pm = doc.add_paragraph()
    set_rtl(p_pm)
    p_pm.add_run(f"• رسالة البرنامج: {spec.mission or '—'}")

    prog_objs = ctx.get("obj_alignments", [])
    if prog_objs:
        t_po = doc.add_table(rows=1, cols=2)
        set_table_rtl(t_po)
        t_po.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_po.rows[0].cells[1].paragraphs[0].text = "نص الهدف التعليمي للبرنامج (Program Objective)"
        apply_header_row_style(t_po.rows[0])
        for po in prog_objs:
            r = t_po.add_row()
            r.cells[0].paragraphs[0].text = po.objective_code or ""
            r.cells[1].paragraphs[0].text = po.final_objective_version or ""
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9.5)

    # 4. المرجعيات الأكاديمية
    add_section_heading(doc, "4- المرجعيات الأكاديمية والمعايير القياسية (Program References)")
    refs = ctx.get("ref_programs", [])
    p_ref = doc.add_paragraph()
    set_rtl(p_ref)
    if refs:
        ref_lines = ["يستند البرنامج في بنائه وتوصيفه إلى المرجعيات المسجلة في هذا الإصدار:"]
        for idx, ref in enumerate(refs, start=1):
            label = ref.university_name or ref.program_accrediting_body or "مرجع أكاديمي"
            country_part = f" ({ref.country})" if ref.country else ""
            body_part = f" — {ref.program_accrediting_body}" if ref.program_accrediting_body and ref.university_name else ""
            ref_lines.append(f"{idx}. {label}{country_part}{body_part}")
        p_ref.add_run("\n".join(ref_lines))
    else:
        p_ref.add_run("لم تُسجّل مرجعيات أكاديمية في هذا الإصدار بعد.")

    # 5. مواصفات المتخرج (من GraduateSpecification فقط)
    grad_attrs = ctx.get("grad_attributes", [])
    if grad_attrs:
        add_section_heading(doc, "5- مواصفات المتخرج من البرنامج (Graduate Attributes)")
        t_ga = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_ga)
        t_ga.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_ga.rows[0].cells[1].paragraphs[0].text = "سمة المتخرج"
        t_ga.rows[0].cells[2].paragraphs[0].text = "الوصف التفصيلي للجدارة"
        apply_header_row_style(t_ga.rows[0])
        for ga in grad_attrs:
            r = t_ga.add_row()
            r.cells[0].paragraphs[0].text = ga.attribute_code or ""
            r.cells[1].paragraphs[0].text = ga.attribute_name or ""
            r.cells[2].paragraphs[0].text = ga.description or "—"
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], bold=True, font_size=9.5)
            style_table_cell(r.cells[2], font_size=9)

    # 6. مخرجات التعلم المقصودة (من LearningOutcomesLinkingMapping فقط)
    pilos = ctx.get("pilo_alignments", [])
    if pilos:
        add_section_heading(doc, "6- مخرجات التعلم المقصودة للبرنامج (Program PILOs)")
        t_pilo = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_pilo)
        t_pilo.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_pilo.rows[0].cells[1].paragraphs[0].text = "المجال (Domain)"
        t_pilo.rows[0].cells[2].paragraphs[0].text = "نص مخرج التعلم المقصود (Intended Learning Outcome)"
        apply_header_row_style(t_pilo.rows[0])
        for p in pilos:
            r = t_pilo.add_row()
            r.cells[0].paragraphs[0].text = p.plo_code or ""
            r.cells[1].paragraphs[0].text = p.domain_name
            r.cells[2].paragraphs[0].text = p.final_version or ""
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], bold=True, font_size=8.5)
            style_table_cell(r.cells[2], font_size=9)

    # 7. طرق التدريس وطرق التقييم (من SpecTeachingStrategy & SpecAssessmentStrategy)
    add_section_heading(doc, "7- استراتيجيات التعليم والتعلم والتقييم للبرنامج")
    t_strats = ctx.get("teaching_strategies", [])
    a_strats = ctx.get("assessment_strategies", [])
    t_strat = doc.add_table(rows=1, cols=2)
    set_table_rtl(t_strat)
    t_strat.rows[0].cells[0].paragraphs[0].text = "طرق واستراتيجيات التدريس (Teaching Strategies)"
    t_strat.rows[0].cells[1].paragraphs[0].text = "طرق واستراتيجيات التقييم (Assessment Strategies)"
    apply_header_row_style(t_strat.rows[0])
    max_s = max(len(t_strats), len(a_strats), 1)
    for i in range(max_s):
        r = t_strat.add_row()
        ts_text = (
            f"• {t_strats[i].strategy_name}"
            + (f": {t_strats[i].description}" if t_strats[i].description else "")
            if i < len(t_strats)
            else "—"
        )
        as_text = (
            f"• {a_strats[i].strategy_name}"
            + (f": {a_strats[i].description}" if a_strats[i].description else "")
            if i < len(a_strats)
            else "—"
        )
        r.cells[0].paragraphs[0].text = ts_text
        r.cells[1].paragraphs[0].text = as_text
        style_table_cell(r.cells[0], font_size=9)
        style_table_cell(r.cells[1], font_size=9)

    # 8. الخطة الدراسية الكاملة (من CoursesLinking)
    add_section_heading(doc, "8- الخطة الدراسية وتوزيع المقررات على المستويات (Study Plan)")
    structured_levels = ctx.get("structured_levels", [])
    elective_groups = ctx.get("elective_groups", [])
    plan_headers = [
        "المستوى-الفصل",
        "رمز المقرر",
        "اسم المقرر بالعربية",
        "Course Name",
        "معتمدة",
        "نظري",
        "تمارين",
        "عملي",
        "المتطلب السابق",
    ]
    if structured_levels:
        t_plan = doc.add_table(rows=1, cols=9)
        set_table_rtl(t_plan)
        for idx, h in enumerate(plan_headers):
            t_plan.rows[0].cells[idx].paragraphs[0].text = h
        apply_header_row_style(t_plan.rows[0])
        for lvl in structured_levels:
            for sem in lvl["semesters"]:
                for item in sem["items"]:
                    c = item.course
                    r = t_plan.add_row()
                    r.cells[0].paragraphs[0].text = f"{lvl['level_number']}-{sem['semester_number']}"
                    r.cells[1].paragraphs[0].text = c.course_code or ""
                    r.cells[2].paragraphs[0].text = c.final_course_name or ""
                    r.cells[3].paragraphs[0].text = c.english_name or c.final_course_name or ""
                    r.cells[4].paragraphs[0].text = c.credit_hours_display
                    r.cells[5].paragraphs[0].text = str(c.lecture_hours or 0)
                    r.cells[6].paragraphs[0].text = str(c.tutorial_hours or 0)
                    r.cells[7].paragraphs[0].text = str(item.p_hours)
                    r.cells[8].paragraphs[0].text = item.prerequisite
                    for cell in r.cells:
                        style_table_cell(cell, font_size=8.5)

    if elective_groups:
        p_elec_h = doc.add_paragraph()
        set_rtl(p_elec_h)
        p_elec_h.add_run("• جدول المقررات الاختيارية للبرنامج:").bold = True
        t_elec = doc.add_table(rows=1, cols=9)
        set_table_rtl(t_elec)
        for idx, h in enumerate(plan_headers):
            t_elec.rows[0].cells[idx].paragraphs[0].text = h
        apply_header_row_style(t_elec.rows[0])
        for grp in elective_groups:
            grp_row = t_elec.add_row()
            merged = grp_row.cells[0].merge(grp_row.cells[8])
            merged.paragraphs[0].text = f"{grp['slot_name_ar']} — {grp['title_ar']} ({grp['instruction_ar']})"
            style_table_cell(merged, fill_hex="DCFCE7", bold=True, font_size=9)
            for c_item in grp["courses"]:
                r = t_elec.add_row()
                r.cells[0].paragraphs[0].text = c_item["term"]
                r.cells[1].paragraphs[0].text = c_item["code"]
                r.cells[2].paragraphs[0].text = c_item["name_ar"]
                r.cells[3].paragraphs[0].text = c_item["name_en"]
                r.cells[4].paragraphs[0].text = str(c_item["ch"])
                r.cells[5].paragraphs[0].text = str(c_item["l"])
                r.cells[6].paragraphs[0].text = str(c_item.get("t", 0))
                r.cells[7].paragraphs[0].text = str(c_item["p"])
                r.cells[8].paragraphs[0].text = c_item["prereq"]
                for cell in r.cells:
                    style_table_cell(cell, font_size=8.5)

    # 9. خريطة المنهج (I / P / M/A)
    cmap_rows = ctx.get("curriculum_matrix_rows", [])
    if cmap_rows and pilos:
        add_section_heading(doc, "9- خريطة المنهج ومستويات التغطية (I / P / M/A — Curriculum Map)")
        t_cmap = doc.add_table(rows=1, cols=len(pilos) + 2)
        set_table_rtl(t_cmap)
        t_cmap.rows[0].cells[0].paragraphs[0].text = "رمز المقرر"
        t_cmap.rows[0].cells[1].paragraphs[0].text = "اسم المقرر"
        for idx, p in enumerate(pilos):
            t_cmap.rows[0].cells[idx + 2].paragraphs[0].text = p.plo_code or ""
        apply_header_row_style(t_cmap.rows[0])
        for row in cmap_rows:
            c = row["course"]
            r = t_cmap.add_row()
            r.cells[0].paragraphs[0].text = c.course_code or ""
            r.cells[1].paragraphs[0].text = c.final_course_name or ""
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=8, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=8)
            for idx, cell_info in enumerate(row["cells"]):
                r.cells[idx + 2].paragraphs[0].text = cell_info["code"] or ""
                style_table_cell(r.cells[idx + 2], font_size=8, align=WD_ALIGN_PARAGRAPH.CENTER)

    # 10. السياسات، سلم التقديرات، المرافق، وخطة تقييم البرنامج
    add_section_heading(doc, "10- السياسات الأكاديمية، سلم التقديرات، التجهيزات، وخطة تقييم البرنامج")
    for pol in ctx.get("program_policies", []):
        p_p = doc.add_paragraph()
        set_rtl(p_p)
        p_p.add_run(f"• {pol.policy_title}: ").bold = True
        p_p.add_run(pol.policy_text)

    effective_pass = ctx.get("effective_passing_grade")
    grading_scales = ctx.get("program_grading_scales", [])
    if effective_pass is not None or grading_scales:
        p_gs_h = doc.add_paragraph()
        set_rtl(p_gs_h)
        pass_label = f" (الحد الأدنى للنجاح: {effective_pass:g}%)" if effective_pass is not None else ""
        p_gs_h.add_run(f"• سلم التقديرات ودرجة النجاح{pass_label}:").bold = True
        if grading_scales:
            t_gs = doc.add_table(rows=1, cols=4)
            set_table_rtl(t_gs)
            for idx, h in enumerate(["النسبة المئوية (%)", "التقدير بالعربية", "Grade (EN)", "الحالة"]):
                t_gs.rows[0].cells[idx].paragraphs[0].text = h
            apply_header_row_style(t_gs.rows[0])
            for gs in grading_scales:
                r = t_gs.add_row()
                r.cells[0].paragraphs[0].text = f"{gs.range_display}%"
                r.cells[1].paragraphs[0].text = gs.grade_ar
                r.cells[2].paragraphs[0].text = gs.grade_en or "—"
                r.cells[3].paragraphs[0].text = "ناجح (Pass)" if gs.is_passing else "راسب (Fail)"
                for cell in r.cells:
                    style_table_cell(cell, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)

    facilities = ctx.get("facilities_required", [])
    if facilities:
        p_fac_h = doc.add_paragraph()
        set_rtl(p_fac_h)
        p_fac_h.add_run("• التجهيزات والمرافق التعليمية المطلوبة للبرنامج:").bold = True
        t_fac = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_fac)
        for idx, h in enumerate(["م.", "اسم ومواصفات المرفق", "نوع المرفق"]):
            t_fac.rows[0].cells[idx].paragraphs[0].text = h
        apply_header_row_style(t_fac.rows[0])
        for idx, f in enumerate(facilities, start=1):
            r = t_fac.add_row()
            r.cells[0].paragraphs[0].text = str(idx)
            r.cells[1].paragraphs[0].text = f.facility_name
            r.cells[2].paragraphs[0].text = f.facility_type or "—"
            for cell in r.cells:
                style_table_cell(cell, font_size=9)

    assessments = ctx.get("program_assessments", [])
    if assessments:
        p_ass_h = doc.add_paragraph()
        set_rtl(p_ass_h)
        p_ass_h.add_run("• خطة تقييم البرنامج الأكاديمي:").bold = True
        t_ass = doc.add_table(rows=1, cols=4)
        set_table_rtl(t_ass)
        for idx, h in enumerate(["م.", "الجهة المقيمة", "أدوات التقييم", "حجم العينة"]):
            t_ass.rows[0].cells[idx].paragraphs[0].text = h
        apply_header_row_style(t_ass.rows[0])
        for idx, a in enumerate(assessments, start=1):
            r = t_ass.add_row()
            r.cells[0].paragraphs[0].text = str(idx)
            r.cells[1].paragraphs[0].text = a.assessment_type
            r.cells[2].paragraphs[0].text = a.instruments_display
            r.cells[3].paragraphs[0].text = a.sample or "—"
            for cell in r.cells:
                style_table_cell(cell, font_size=9)

    from core.services import resolve_spec_signatories

    sigs = resolve_spec_signatories(spec)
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
