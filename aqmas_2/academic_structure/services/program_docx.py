"""
خدمة توليد وتصدير وثيقة توصيف البرنامج الأكاديمي الشاملة بصيغة Word (.docx)
المسندة إلى تطبيق app1 ومطابقة لمعايير مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA).
"""

import io
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH

from core.context_processors import resolve_active_university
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
from core.models import ApprovalStatus
from core.services import resolve_spec_signatories
from academic_structure.models import (
    AcademicProgram,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    TeachingStrategy,
)
from academic_structure.services.study_plan_helpers import build_study_plan_context
from academic_structure.views import (
    _build_caqa_10_row_structure,
    _parse_training_assessment_rows,
)
from program_specs.models import (
    GraduateSpecification,
    MappingPILOsWithCourse,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceProgram,
)
from program_specs.services.alignment_helpers import normalize_coverage_code


def _set_cell(cell, text, *, fill_hex=None, bold=False, font_size=9.0, align=None):
    """كتابة النص وتنسيق الخلية بترتيب آمن يحفظ التنسيق (set text then style)."""
    cell.paragraphs[0].text = "" if text is None else str(text)
    style_table_cell(cell, fill_hex=fill_hex, bold=bold, font_size=font_size, align=align)


def generate_program_specification_docx(program_id=None, spec_id=None):
    """
    إنشاء وثيقة Word (.docx) رسمية وكاملة لتوصيف البرنامج الأكاديمي المعتمد.
    """
    spec = None
    if spec_id:
        spec = (
            ProgramSpecification.objects.filter(pk=spec_id)
            .select_related("academic_program_id")
            .prefetch_related("preparation_team")
            .first()
        )
        program = spec.academic_program_id if spec else None
    elif program_id:
        program = AcademicProgram.objects.filter(pk=program_id).first()
    else:
        program = AcademicProgram.objects.order_by("order", "pk").first()

    if not program:
        doc = docx.Document()
        doc.add_heading("لا توجد بيانات برنامج أكاديمي للتصدير حالياً", 0)
        out = io.BytesIO()
        doc.save(out)
        out.seek(0)
        return out

    if spec is None:
        spec = (
            ProgramSpecification.objects.filter(
                academic_program_id=program,
                status=ApprovalStatus.APPROVED,
            )
            .prefetch_related("preparation_team")
            .order_by("-is_active", "-version_number", "-pk")
            .first()
        )

    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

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
    sigs = resolve_spec_signatories(spec=spec, program=program)
    team_str = sigs["signature_prepared_by"] or "—"

    ch_val = program.total_credit_hours
    ch_str = f"{float(ch_val):g} ساعة معتمدة" if ch_val is not None else "—"

    t1_rows = [
        ("عنوان البرنامج والمؤهل الممنوح", f"{program.program_name} ({program.degree_awarded})"),
        ("الكلية المسؤولة عن منح الدرجة", faculty.arabic_name if faculty else "—"),
        ("القسم المسؤول عن تنفيذ البرنامج", dept.arabic_name if dept else "—"),
        ("طبيعة البرنامج", spec.program_type if spec and spec.program_type else "—"),
        ("لغة تدريس البرنامج", spec.language_of_instruction if spec and spec.language_of_instruction else "—"),
        ("نظام الدراسة", spec.get_study_system_display() if spec and spec.study_system else "—"),
        ("نظام الحضور", spec.get_attendance_system_display() if spec and spec.attendance_system else "—"),
        ("المدة المطلوبة للتخرج", f"{program.duration_years} سنوات{duration_semesters_str}" if program.duration_years else "—"),
        ("إجمالي الساعات المعتمدة", ch_str),
        ("مكان تنفيذ البرنامج", spec.place_implementation if spec and spec.place_implementation else "—"),
        ("سنة بدء البرنامج", spec.beginning_of_study_year.strftime("%Y") if spec and spec.beginning_of_study_year else "—"),
        ("شروط القبول والقيد", spec.admission_qualifications if spec and spec.admission_qualifications else "—"),
        ("متطلبات التخرج", spec.graduation_requirements if spec and spec.graduation_requirements else "—"),
        ("فريق إعداد وثيقة التوصيف", team_str),
    ]
    for label, val in t1_rows:
        row = t1.add_row()
        _set_cell(row.cells[0], label, fill_hex="F8FAFC", bold=True, font_size=9.5)
        _set_cell(row.cells[1], val, font_size=9.5)

    # ---------------------------------------------------------
    # 2. المقدمة والوظائف الواعدة (Introduction & Promising Jobs)
    # ---------------------------------------------------------
    add_section_heading(doc, "2- مقدمة البرنامج والوظائف الواعدة (Introduction & Promising Jobs)")
    p_intro = doc.add_paragraph()
    set_rtl(p_intro)
    intro_text = (spec.introduction or spec.specification_text) if spec else ""
    p_intro.add_run(intro_text or "—")

    jobs = list(PromisingJob.objects.filter(academic_program_id=program).order_by("job_order", "job_title", "pk"))
    if jobs:
        t_jobs = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_jobs)
        apply_header_row_style(t_jobs.rows[0])
        t_jobs.rows[0].cells[0].paragraphs[0].text = "م."
        t_jobs.rows[0].cells[1].paragraphs[0].text = "المسمى الوظيفي"
        t_jobs.rows[0].cells[2].paragraphs[0].text = "الوصف والمهام"
        for idx, job in enumerate(jobs, start=1):
            r = t_jobs.add_row()
            _set_cell(r.cells[0], idx, fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[1], job.job_title, bold=True, font_size=9)
            _set_cell(r.cells[2], job.job_description or "—", font_size=9)

    # ---------------------------------------------------------
    # 3. رؤية ورسالة وأهداف الجامعة
    # ---------------------------------------------------------
    if univ:
        add_section_heading(doc, "3- رؤية ورسالة وقيم وأهداف الجامعة (University VMO)")
        p_u = doc.add_paragraph()
        set_rtl(p_u)
        p_u.add_run(f"• الرؤية: {univ.vision or '—'}\n• الرسالة: {univ.mission or '—'}\n• القيم: {univ.values or '—'}")
        u_objs = AcademicUnitObjective.objects.filter(academic_unit_id=univ).order_by("order", "pk")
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
        f_objs = AcademicUnitObjective.objects.filter(academic_unit_id=faculty).order_by("order", "pk")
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
        d_objs = AcademicUnitObjective.objects.filter(academic_unit_id=dept).order_by("order", "pk")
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

    prog_objs = list(
        ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "objective_id", "pk")
    )
    if prog_objs:
        t_po = doc.add_table(rows=1, cols=2)
        set_table_rtl(t_po)
        apply_header_row_style(t_po.rows[0])
        t_po.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_po.rows[0].cells[1].paragraphs[0].text = "نص الهدف التعليمي للبرنامج (Program Objective)"
        for po in prog_objs:
            r = t_po.add_row()
            _set_cell(r.cells[0], po.objective_id or "", fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[1], po.objective_text, font_size=9.5)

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
    # 8. مواصفات المتخرج (Graduate Attributes) ومواءمتها مع PILOs
    # ---------------------------------------------------------
    grad_attrs = list(
        GraduateAttribute.objects.filter(academic_program_id=program).order_by("order", "attribute_code", "pk")
    )
    if grad_attrs:
        add_section_heading(doc, "8- مواصفات المتخرج من البرنامج (Graduate Attributes)")
        t_ga = doc.add_table(rows=1, cols=3)
        set_table_rtl(t_ga)
        apply_header_row_style(t_ga.rows[0])
        t_ga.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t_ga.rows[0].cells[1].paragraphs[0].text = "سمة المتخرج"
        t_ga.rows[0].cells[2].paragraphs[0].text = "الوصف التفصيلي للجدارة"
        for ga in grad_attrs:
            r = t_ga.add_row()
            _set_cell(r.cells[0], ga.attribute_code, fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[1], ga.attribute_name, bold=True, font_size=9.5)
            _set_cell(r.cells[2], ga.description or "—", font_size=9)

    # ---------------------------------------------------------
    # 9. مخرجات التعلم المقصودة للبرنامج (PILOs) + مصفوفات PO×PILO و GA×PILO
    # ---------------------------------------------------------
    pilos_qs = (
        ProgramPILOs.objects.filter(academic_program_id=program)
        .prefetch_related("objectives")
        .order_by("pilos_type", "order", "plo_code", "pk")
    )
    pilos = list(pilos_qs)
    if pilos:
        add_section_heading(doc, "9- مخرجات التعلم المقصودة للبرنامج (Program PILOs) والمواءمات")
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
            _set_cell(r.cells[0], p.plo_code, fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[1], getattr(p, "domain_name", domain_labels.get(p.pilos_type, p.pilos_type)), bold=True, font_size=8.5)
            _set_cell(r.cells[2], p.pilos_text, font_size=9)

        # مصفوفة PO × PILO
        if prog_objs:
            p_po_m = doc.add_paragraph()
            set_rtl(p_po_m)
            p_po_m.add_run("• مصفوفة مواءمة أهداف البرنامج مع مخرجات التعلم (PO × PILO):").bold = True
            t_pop = doc.add_table(rows=1, cols=len(prog_objs) + 2)
            set_table_rtl(t_pop)
            apply_header_row_style(t_pop.rows[0])
            t_pop.rows[0].cells[0].paragraphs[0].text = "المخرج"
            t_pop.rows[0].cells[1].paragraphs[0].text = "نص المخرج"
            for idx, po in enumerate(prog_objs):
                t_pop.rows[0].cells[idx + 2].paragraphs[0].text = po.objective_id or f"PO{idx+1}"
            for p in pilos:
                r = t_pop.add_row()
                _set_cell(r.cells[0], p.plo_code, fill_hex="F8FAFC", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[1], (p.pilos_text or "")[:120], font_size=8.5)
                linked_po_ids = {o.pk for o in p.objectives.all()}
                for idx, po in enumerate(prog_objs):
                    _set_cell(r.cells[idx + 2], "✓" if po.pk in linked_po_ids else "—", font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)

        # مصفوفة GA × PILO
        if grad_attrs and spec is not None:
            ga_pilo_map: dict[int, set[int]] = {}
            for gs in (
                GraduateSpecification.objects.filter(program_specification_id=spec)
                .prefetch_related("pilos")
            ):
                if gs.graduate_attribute_id:
                    ga_pilo_map[gs.graduate_attribute_id] = {p.pk for p in gs.pilos.all()}
            if ga_pilo_map:
                p_ga_m = doc.add_paragraph()
                set_rtl(p_ga_m)
                p_ga_m.add_run("• مصفوفة مواءمة سمات الخريج مع مخرجات التعلم (GA × PILO):").bold = True
                t_gap = doc.add_table(rows=1, cols=len(pilos) + 2)
                set_table_rtl(t_gap)
                apply_header_row_style(t_gap.rows[0])
                t_gap.rows[0].cells[0].paragraphs[0].text = "السمة"
                t_gap.rows[0].cells[1].paragraphs[0].text = "سمة الخريج"
                for idx, p in enumerate(pilos):
                    t_gap.rows[0].cells[idx + 2].paragraphs[0].text = p.plo_code
                for ga in grad_attrs:
                    r = t_gap.add_row()
                    _set_cell(r.cells[0], ga.attribute_code, fill_hex="F8FAFC", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell(r.cells[1], ga.attribute_name, font_size=8.5)
                    linked_p_ids = ga_pilo_map.get(ga.pk, set())
                    for idx, p in enumerate(pilos):
                        _set_cell(r.cells[idx + 2], "✓" if p.pk in linked_p_ids else "—", font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)

    # ---------------------------------------------------------
    # 10. استراتيجيات التدريس والتقييم ومواءمتها مع PILOs
    # ---------------------------------------------------------
    add_section_heading(doc, "10- استراتيجيات التعليم والتعلم والتقييم للبرنامج ومواءمتها")
    t_strat = doc.add_table(rows=1, cols=2)
    set_table_rtl(t_strat)
    apply_header_row_style(t_strat.rows[0])
    t_strat.rows[0].cells[0].paragraphs[0].text = "استراتيجيات التعليم والتعلم (Teaching Strategies)"
    t_strat.rows[0].cells[1].paragraphs[0].text = "استراتيجيات التقييم (Assessment Strategies)"

    t_strats = list(TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))
    a_strats = list(AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))
    max_s = max(len(t_strats), len(a_strats), 1)
    for i in range(max_s):
        r = t_strat.add_row()
        if i < len(t_strats):
            desc = (t_strats[i].teaching_strategy_description or "").strip()
            ts_text = f"• {t_strats[i].teaching_strategy_name}: {desc}" if desc else f"• {t_strats[i].teaching_strategy_name}"
        else:
            ts_text = "—"
        if i < len(a_strats):
            desc = (a_strats[i].assessment_strategy_description or "").strip()
            as_text = f"• {a_strats[i].assessment_strategy_name}: {desc}" if desc else f"• {a_strats[i].assessment_strategy_name}"
        else:
            as_text = "—"
        _set_cell(r.cells[0], ts_text, font_size=9)
        _set_cell(r.cells[1], as_text, font_size=9)

    if pilos and spec is not None:
        psa_by_pilo = {
            psa.pilo_id: psa
            for psa in PILOStrategyAlignment.objects.filter(program_specification=spec).prefetch_related(
                "teaching_strategies", "assessment_strategies"
            )
            if psa.pilo_id
        }
        if psa_by_pilo:
            p_ps_h = doc.add_paragraph()
            set_rtl(p_ps_h)
            p_ps_h.add_run("• مصفوفة مواءمة مخرجات التعلم مع استراتيجيات التدريس والتقييم (PILO × Strategies):").bold = True
            t_ps = doc.add_table(rows=1, cols=3)
            set_table_rtl(t_ps)
            apply_header_row_style(t_ps.rows[0])
            t_ps.rows[0].cells[0].paragraphs[0].text = "المخرج"
            t_ps.rows[0].cells[1].paragraphs[0].text = "استراتيجيات التدريس المرتبطة"
            t_ps.rows[0].cells[2].paragraphs[0].text = "استراتيجيات التقييم المرتبطة"
            for p in pilos:
                psa = psa_by_pilo.get(p.pk)
                r = t_ps.add_row()
                _set_cell(r.cells[0], p.plo_code, fill_hex="F8FAFC", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                ts_names = "، ".join(t.teaching_strategy_name for t in psa.teaching_strategies.all()) if psa else "—"
                as_names = "، ".join(a.assessment_strategy_name for a in psa.assessment_strategies.all()) if psa else "—"
                _set_cell(r.cells[1], ts_names or "—", font_size=8.5)
                _set_cell(r.cells[2], as_names or "—", font_size=8.5)

    # ---------------------------------------------------------
    # 11. تقييم مشروع التخرج والتدريب الميداني
    # ---------------------------------------------------------
    proj_items = (
        list(ProjectAssessmentItem.objects.filter(program_specification=spec).order_by("display_order", "pk"))
        if spec
        else []
    )
    trn_rows = _parse_training_assessment_rows(spec.training_assessment, is_arabic=True) if spec else []
    if proj_items or trn_rows:
        add_section_heading(doc, "11- نظام تقييم مشروع التخرج والتدريب الميداني")
        if proj_items:
            t_proj = doc.add_table(rows=1, cols=2)
            set_table_rtl(t_proj)
            apply_header_row_style(t_proj.rows[0])
            t_proj.rows[0].cells[0].paragraphs[0].text = "بند تقييم مشروع التخرج"
            t_proj.rows[0].cells[1].paragraphs[0].text = "الدرجة (%)"
            for pi in proj_items:
                r = t_proj.add_row()
                _set_cell(r.cells[0], pi.item_title, font_size=9)
                _set_cell(r.cells[1], f"{pi.marks_distribution}%", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r_tot = t_proj.add_row()
            _set_cell(r_tot.cells[0], "الإجمالي", fill_hex="F1F5F9", bold=True, font_size=9)
            _set_cell(r_tot.cells[1], f"{sum(pi.marks_distribution for pi in proj_items)}%", fill_hex="F1F5F9", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
        if trn_rows:
            t_trn = doc.add_table(rows=1, cols=2)
            set_table_rtl(t_trn)
            apply_header_row_style(t_trn.rows[0])
            t_trn.rows[0].cells[0].paragraphs[0].text = "بند تقييم التدريب الميداني"
            t_trn.rows[0].cells[1].paragraphs[0].text = "الوصف والمعايير"
            for tr in trn_rows:
                r = t_trn.add_row()
                _set_cell(r.cells[0], tr.training_course_assessment_title, bold=True, font_size=9)
                _set_cell(r.cells[1], tr.training_course_assessment_text, font_size=8.5)

    # ---------------------------------------------------------
    # 12. هيكل البرنامج والخطة الدراسية والمجموعات الاختيارية
    # ---------------------------------------------------------
    plan_ctx = build_study_plan_context(program, include_empty_req_rows=True)
    study_plan = plan_ctx["study_plan"]
    offerings = plan_ctx["offerings"]
    structured_levels = plan_ctx["structured_levels"]
    elective_groups = plan_ctx["elective_groups"]
    all_plan_and_option_courses = plan_ctx["all_plan_and_option_courses"]

    add_section_heading(doc, "12- هيكل البرنامج والخطة الدراسية وتوزيع المقررات (Study Plan)")
    caqa_rows, caqa_total_courses, caqa_total_hours = _build_caqa_10_row_structure(offerings, is_arabic=True)
    if caqa_rows:
        t_struct = doc.add_table(rows=1, cols=5)
        set_table_rtl(t_struct)
        apply_header_row_style(t_struct.rows[0])
        for idx, h in enumerate(["م.", "متطلبات البرنامج", "عدد المقررات", "الساعات المعتمدة", "الوزن النسبي (%)"]):
            t_struct.rows[0].cells[idx].paragraphs[0].text = h
        for row_s in caqa_rows:
            r = t_struct.add_row()
            _set_cell(r.cells[0], row_s.requirement_number, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[1], row_s.requirement_title, bold=True, font_size=8.5)
            _set_cell(r.cells[2], row_s.number_of_courses, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[3], row_s.credit_hours, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[4], row_s.rational_weight, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
        r_tot = t_struct.add_row()
        _set_cell(r_tot.cells[0], "", fill_hex="F1F5F9", font_size=8.5)
        _set_cell(r_tot.cells[1], "الإجمالي الكلي", fill_hex="F1F5F9", bold=True, font_size=8.5)
        _set_cell(r_tot.cells[2], caqa_total_courses, fill_hex="F1F5F9", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
        _set_cell(r_tot.cells[3], caqa_total_hours, fill_hex="F1F5F9", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
        _set_cell(r_tot.cells[4], "100%" if caqa_total_hours else "0%", fill_hex="F1F5F9", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)

    if structured_levels:
        t_plan = doc.add_table(rows=1, cols=9)
        set_table_rtl(t_plan)
        apply_header_row_style(t_plan.rows[0])
        headers = ["المستوى-الفصل", "رمز المقرر", "اسم المقرر باللغة العربية", "Course Name", "معتمدة", "نظري (L)", "تمارين (T)", "عملي (P)", "المتطلب السابق"]
        for idx, h in enumerate(headers):
            t_plan.rows[0].cells[idx].paragraphs[0].text = h

        for lvl in structured_levels:
            for sem in lvl["semesters"]:
                for item in sem["items"]:
                    c = item.course
                    r = t_plan.add_row()
                    _set_cell(r.cells[0], f"{lvl['level_number']}-{sem['semester_number']}", font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell(r.cells[1], c.course_code, bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell(r.cells[2], c.arabic_name or c.course_name, font_size=8.5)
                    _set_cell(r.cells[3], c.english_name or c.course_name, font_size=8.5)
                    _set_cell(r.cells[4], c.credit_hours_display, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell(r.cells[5], c.lecture_hours or 0, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell(r.cells[6], c.tutorial_hours or 0, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell(r.cells[7], getattr(item, "p_hours", c.practical_hours or 0), font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell(r.cells[8], item.prerequisite, font_size=8.5)

    if elective_groups:
        p_elec_h = doc.add_paragraph()
        set_rtl(p_elec_h)
        p_elec_h.add_run(f"• جدول المقررات الاختيارية للبرنامج ({len(elective_groups)} مجموعات اختيارية):").bold = True

        t_elec = doc.add_table(rows=1, cols=9)
        set_table_rtl(t_elec)
        apply_header_row_style(t_elec.rows[0])
        e_headers = ["المستوى-الفصل", "رمز المقرر", "اسم المقرر باللغة العربية", "Course Name", "معتمدة", "نظري (L)", "تمارين (T)", "عملي (P)", "المتطلب السابق"]
        for idx, h in enumerate(e_headers):
            t_elec.rows[0].cells[idx].paragraphs[0].text = h

        for grp in elective_groups:
            grp_row = t_elec.add_row()
            merged = grp_row.cells[0].merge(grp_row.cells[8])
            _set_cell(
                merged,
                f"{grp['slot_name_ar']} — {grp['title_ar']} ({grp['instruction_ar']})",
                fill_hex="DCFCE7",
                bold=True,
                font_size=9,
            )
            for c_item in grp["courses"]:
                r = t_elec.add_row()
                _set_cell(r.cells[0], c_item["term"], font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[1], c_item["code"], bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[2], c_item["name_ar"], font_size=8.5)
                _set_cell(r.cells[3], c_item["name_en"], font_size=8.5)
                _set_cell(r.cells[4], c_item["ch"], font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[5], c_item["l"], font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[6], c_item["t"], font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[7], c_item["p"], font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[8], c_item["prereq"], font_size=8.5)

    # ---------------------------------------------------------
    # 13. خارطة المنهاج المعتمدة (Curriculum Map — شاملةً الخيارات الاختيارية ومستويات I/P/M/A)
    # ---------------------------------------------------------
    add_section_heading(doc, "13- خارطة المنهاج ومصفوفة مواءمة المقررات مع مخرجات البرنامج (Curriculum Map)")
    if spec is not None and pilos and all_plan_and_option_courses:
        c_maps = MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id=spec,
            course_id__in=[c.pk for c in all_plan_and_option_courses],
            pilo_id__in=[p.pk for p in pilos],
            course__isnull=False,
            pilo__isnull=False,
        ).select_related("course", "pilo")
        if c_maps.exists():
            pilo_codes = [p.plo_code for p in pilos]
            t_cmap = doc.add_table(rows=1, cols=len(pilo_codes) + 2)
            set_table_rtl(t_cmap)
            apply_header_row_style(t_cmap.rows[0])
            t_cmap.rows[0].cells[0].paragraphs[0].text = "رمز المقرر"
            t_cmap.rows[0].cells[1].paragraphs[0].text = "اسم المقرر"
            for idx, p_code in enumerate(pilo_codes):
                t_cmap.rows[0].cells[idx + 2].paragraphs[0].text = p_code

            c_pilo_dict: dict[tuple[int, int], str] = {}
            for cm in c_maps:
                if cm.course_id and cm.pilo_id:
                    c_pilo_dict[(cm.course_id, cm.pilo_id)] = normalize_coverage_code(cm.level)

            for c in all_plan_and_option_courses:
                r = t_cmap.add_row()
                _set_cell(r.cells[0], c.course_code, fill_hex="F8FAFC", bold=True, font_size=8, align=WD_ALIGN_PARAGRAPH.CENTER)
                cname = c.arabic_name or c.course_name
                if c.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION:
                    cname = f"{cname} (خيار اختياري)"
                _set_cell(r.cells[1], cname, font_size=8)
                for idx, p in enumerate(pilos):
                    lvl_txt = c_pilo_dict.get((c.pk, p.pk), "")
                    _set_cell(r.cells[idx + 2], lvl_txt, bold=bool(lvl_txt), font_size=8, align=WD_ALIGN_PARAGRAPH.CENTER)

    # ---------------------------------------------------------
    # 14. التسهيلات وسياسات البرنامج ونظام التقديرات
    # ---------------------------------------------------------
    add_section_heading(doc, "14- التسهيلات والسياسات الأكاديمية ونظام التقديرات للبرنامج")
    policies = ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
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
                _set_cell(r.cells[0], f"{gs.range_display}%", font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[1], gs.grade_ar, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[2], gs.grade_en or "—", font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell(r.cells[3], "ناجح (Pass)" if gs.is_passing else "راسب (Fail)", font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)

    facilities = FacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk")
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
            _set_cell(r.cells[0], str(idx), font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[1], f.facility_name, font_size=9)
            _set_cell(r.cells[2], f.get_facility_type_display() or f.facility_type or "—", font_size=9)

    # ---------------------------------------------------------
    # 15. تقييم البرنامج الأكاديمي (Program Assessment)
    # ---------------------------------------------------------
    assessments = ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
    if assessments.exists():
        add_section_heading(doc, "15- تقييم البرنامج الأكاديمي (Program Assessment)")
        t_ass = doc.add_table(rows=1, cols=4)
        set_table_rtl(t_ass)
        apply_header_row_style(t_ass.rows[0])
        t_ass.rows[0].cells[0].paragraphs[0].text = "م."
        t_ass.rows[0].cells[1].paragraphs[0].text = "الجهة / الفئة المقيمة"
        t_ass.rows[0].cells[2].paragraphs[0].text = "الأدوات المستخدمة"
        t_ass.rows[0].cells[3].paragraphs[0].text = "العينة"
        for idx, a in enumerate(assessments, start=1):
            r = t_ass.add_row()
            _set_cell(r.cells[0], str(idx), font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            _set_cell(r.cells[1], a.assessment_type_ar, font_size=9)
            _set_cell(r.cells[2], a.instruments_display, font_size=9)
            _set_cell(r.cells[3], a.sample_ar, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)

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
