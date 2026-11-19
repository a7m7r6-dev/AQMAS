"""
خدمة توليد وتصدير ملحقات البرنامج الأكاديمي (كامل الملحقات الـ 19 أو كل ملحق على حدة)
بصيغة Word (.docx) المعتمدة وفق قوالب مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA).
"""

import io
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH

from app1.models import (
    AcademicProgram,
    Domain,
    ProgramPILOs,
)
from app2.models import ProgramSpecification
from app2.services.alignment_helpers import enrich_program_spec_context
from core.docx_styler import (
    add_document_header,
    add_section_heading,
    apply_header_row_style,
    set_rtl,
    set_table_rtl,
    style_table_cell,
)

try:
    from app3.models import CourseSpecification
except ImportError:
    CourseSpecification = None


ANNEX_TITLES = {
    1: "ملحق (1): معايير المحتوى العلمي والاعتماد الدولي المرجعية",
    2: "ملحق (2): توصيف البرامج الأكاديمية المرجعية المماثلة (Reference Programs)",
    3: "ملحق (3): مصفوفة مواءمة مخرجات التعلم للبرنامج مع البرامج المرجعية",
    4: "ملحق (4): مسح ومقارنة الساعات المعتمدة للبرامج المرجعية مع البرنامج الحالي",
    5: "ملحق (5): مسح ومقارنة المقررات الدراسية مع البرامج المرجعية",
    6: "ملحق (6): مواءمة أهداف البرنامج الحالي مع أهداف البرامج المرجعية",
    7: "ملحق (7): مصفوفة مواءمة أهداف البرنامج مع مخرجات التعلم (PILOs × POs)",
    8: "ملحق (8): مواصفات وسمات المتخرج من البرنامج (Graduate Attributes)",
    9: "ملحق (9): مصفوفة مواءمة سمات المتخرج مع مخرجات التعلم (GA × PILOs)",
    10: "ملحق (10): مواءمة مخرجات التعلم مع المعايير الأكاديمية الوطنية (NARS)",
    11: "ملحق (11): مواءمة مخرجات التعلم مع معايير الهيئات والاعتماد الدولي",
    12: "ملحق (12): محاور ومجالات المحتوى المعرفي للبرنامج وأوزانها النسبية",
    13: "ملحق (13): آلية ودليل ترميز المقررات الدراسية للبرنامج",
    14: "ملحق (14): خريطة المنهج الشاملة (Curriculum Map: Courses × PILOs [I/M/A])",
    15: "ملحق (15): الخطة الدراسية الفصلية التفصيلية والمقررات الاختيارية",
    16: "ملحق (16): توزيع الساعات المعتمدة على المتطلبات والفصول الدراسية",
    17: "ملحق (17): دليل التوصيف الموجز لمقررات الخطة الدراسية",
    18: "ملحق (18): سجل وثائق توصيف المقررات المعتمدة في النظام",
    19: "ملحق (19): السير الذاتية لفريق إعداد ومراجعة وثيقة توصيف البرنامج",
}


def _create_rtl_table(doc, headers):
    table = doc.add_table(rows=1, cols=len(headers))
    set_table_rtl(table)
    apply_header_row_style(table.rows[0])
    for idx, heading in enumerate(headers):
        table.rows[0].cells[idx].paragraphs[0].text = heading
    return table


def _fill_row(row, values, center_cols=(), bold_cols=(), font_size=8.5):
    for idx, val in enumerate(values):
        align = WD_ALIGN_PARAGRAPH.CENTER if idx in center_cols else None
        fill = "F8FAFC" if idx in bold_cols else None
        style_table_cell(
            row.cells[idx],
            fill_hex=fill,
            bold=(idx in bold_cols),
            font_size=font_size,
            align=align,
        )
        row.cells[idx].paragraphs[0].text = str(val if val is not None else "—")


def _pilo_mapping_lookup(ctx):
    by_id = {}
    by_code = {}
    for m in ctx.get("pilo_alignments", []):
        if m.program_pilo_id:
            by_id[m.program_pilo_id] = m
        if m.plo_code:
            by_code[m.plo_code] = m
    return by_id, by_code


def _render_annex_section(doc, num, spec, ctx):
    """بناء الجداول والنصوص التخصصية لكل ملحق (1..19) من بيانات البرنامج المحددة."""
    program = spec.academic_program_id if spec else AcademicProgram.objects.first()
    pilos = ctx.get("pilos", [])
    prog_objs = ctx.get("prog_objectives", [])
    uni_refs = ctx.get("uni_refs", [])
    nars_refs = ctx.get("nars_refs", [])
    bodies_refs = ctx.get("bodies_refs", [])
    offerings = ctx.get("offerings", [])

    if num == 1:
        p = doc.add_paragraph()
        set_rtl(p)
        p.add_run("المعايير الدولية والإرشادات العلمية التي استند إليها البرنامج:")
        t = _create_rtl_table(doc, ["الهيئة / المعيار الدولي", "الجهة المانحة", "عدد المعايير", "الرابط وأوجه الاستفادة"])
        if bodies_refs:
            for ref in bodies_refs:
                _fill_row(
                    t.add_row(),
                    [
                        ref.university_name or ref.program_accrediting_body,
                        ref.program_accrediting_body or "—",
                        ref.learning_outcomes.count(),
                        f"{ref.program_takeaways or '—'}\n{ref.url or ''}".strip(),
                    ],
                    center_cols=(2,),
                    bold_cols=(0,),
                )
        else:
            _fill_row(t.add_row(), ["—", "—", "0", "لا توجد معايير دولية مسجلة لهذا البرنامج في قاعدة البيانات"])

    elif num == 2:
        t = _create_rtl_table(doc, ["الجامعة المرجعية", "الكلية / القسم", "الدولة", "الساعات / المدة", "الاعتماد وأوجه الاستفادة"])
        for ref in uni_refs:
            hrs = f"{ref.total_credit_hours or '—'} س / {ref.study_duration or '—'}"
            _fill_row(
                t.add_row(),
                [
                    ref.university_name or "—",
                    f"{ref.faculty or '—'} / {ref.department or '—'}",
                    ref.country or "—",
                    hrs,
                    f"{ref.program_accrediting_body or '—'}: {ref.program_takeaways or '—'}",
                ],
                center_cols=(2, 3),
                bold_cols=(0,),
            )

    elif num == 3:
        headers = ["PILO", "نص مخرج البرنامج"] + [u.university_name or f"جامعة {i+1}" for i, u in enumerate(uni_refs)]
        t = _create_rtl_table(doc, headers)
        by_id, by_code = _pilo_mapping_lookup(ctx)
        for p in pilos:
            m = by_id.get(p.pk) or by_code.get(p.plo_code)
            linked = list(m.course_id.all()) if m else []
            cells = [p.plo_code, p.pilos_text]
            for u in uni_refs:
                matched = [lo.outcome_code or "✓" for lo in linked if lo.reference_program_id_id == u.pk]
                cells.append(", ".join(matched) if matched else "—")
            _fill_row(t.add_row(), cells, center_cols=tuple([0] + list(range(2, len(headers)))), bold_cols=(0,), font_size=8)

    elif num == 4:
        t = _create_rtl_table(doc, ["الجامعة / البرنامج", "الدولة", "نظام الدراسة", "مدة الدراسة", "إجمالي الساعات المعتمدة"])
        for u in uni_refs:
            _fill_row(
                t.add_row(),
                [u.university_name, u.country, u.study_system, u.study_duration, u.total_credit_hours],
                center_cols=(1, 2, 3, 4),
                bold_cols=(0,),
            )
        _fill_row(
            t.add_row(),
            [
                f"البرنامج الحالي: {program.program_name if program else '—'}",
                "—",
                spec.get_study_system_display() if spec and spec.study_system else "—",
                (spec.study_duration or (f"{program.duration_years} سنوات" if program else "—")) if spec else (f"{program.duration_years} سنوات" if program else "—"),
                ctx.get("total_prog_credits") or (program.total_credit_hours if program else "—"),
            ],
            center_cols=(1, 2, 3, 4),
            bold_cols=(0, 4),
        )

    elif num == 5:
        headers = ["رمز المقرر", "مقرر البرنامج"] + [u.university_name or f"جامعة {i+1}" for i, u in enumerate(uni_refs)]
        t = _create_rtl_table(doc, headers)
        for cl in ctx.get("course_alignments", []):
            rcs = list(cl.course_id.all())
            cells = [cl.course_code or "—", cl.final_course_name]
            for u in uni_refs:
                matched = [rc.course_name for rc in rcs if rc.reference_program_id_id == u.pk]
                cells.append(" / ".join(matched) if matched else "—")
            _fill_row(t.add_row(), cells, center_cols=(0,), bold_cols=(0,), font_size=8)

    elif num == 6:
        headers = ["الهدف", "هدف البرنامج"] + [u.university_name or f"مرجع {i+1}" for i, u in enumerate(uni_refs)]
        t = _create_rtl_table(doc, headers)
        obj_map_id = {m.program_objective_id: m for m in ctx.get("obj_alignments", []) if m.program_objective_id}
        obj_map_code = {m.objective_code: m for m in ctx.get("obj_alignments", []) if m.objective_code}
        for po in prog_objs:
            m = obj_map_id.get(po.pk) or obj_map_code.get(po.objective_id)
            ros = list(m.reference_Objective_id.all()) if m else []
            cells = [po.objective_id, po.objective_text]
            for u in uni_refs:
                matched = [f"Obj {ro.objective_order}" for ro in ros if ro.reference_program_id_id == u.pk]
                cells.append(", ".join(matched) if matched else "—")
            _fill_row(t.add_row(), cells, center_cols=tuple([0] + list(range(2, len(headers)))), bold_cols=(0,), font_size=8)

    elif num == 7:
        headers = ["الرمز", "مخرج التعلم المقصود (PILO)"] + [po.objective_id for po in prog_objs]
        t = _create_rtl_table(doc, headers)
        for row in ctx.get("pilo_po_matrix", []):
            p = row["pilo"]
            vals = [p.plo_code, p.pilos_text] + [("✓" if c["mapped"] else "—") for c in row["cells"]]
            _fill_row(t.add_row(), vals, center_cols=tuple([0] + list(range(2, len(headers)))), bold_cols=(0,))

    elif num == 8:
        t = _create_rtl_table(doc, ["الرمز", "سمة المتخرج (Graduate Attribute)", "الوصف التفصيلي"])
        for ga in ctx.get("grad_attributes", []):
            _fill_row(t.add_row(), [ga.attribute_code, ga.attribute_name, ga.description], center_cols=(0,), bold_cols=(0, 1))

    elif num == 9:
        headers = ["السمة", "نص السمة"] + [p.plo_code for p in pilos]
        t = _create_rtl_table(doc, headers)
        for row in ctx.get("ga_pilo_matrix", []):
            ga = row["ga"]
            vals = [ga.attribute_code, ga.attribute_name] + [("✓" if c["mapped"] else "—") for c in row["cells"]]
            _fill_row(t.add_row(), vals, center_cols=tuple([0] + list(range(2, len(headers)))), bold_cols=(0,), font_size=8)

    elif num == 10:
        t = _create_rtl_table(doc, ["PILO", "نص المخرج في البرنامج", "مخرجات NARS المرتبطة"])
        by_id, by_code = _pilo_mapping_lookup(ctx)
        nars_ids = {r.pk for r in nars_refs}
        for p in pilos:
            m = by_id.get(p.pk) or by_code.get(p.plo_code)
            matched = [f"{lo.outcome_code or ''}: {lo.outcome_text}" for lo in (m.course_id.all() if m else []) if lo.reference_program_id_id in nars_ids]
            _fill_row(t.add_row(), [p.plo_code, p.pilos_text, "\n".join(matched) if matched else "—"], center_cols=(0,), bold_cols=(0,))

    elif num == 11:
        t = _create_rtl_table(doc, ["PILO", "نص المخرج في البرنامج", "معايير الاعتماد الدولي المرتبطة"])
        by_id, by_code = _pilo_mapping_lookup(ctx)
        body_ids = {r.pk for r in bodies_refs}
        for p in pilos:
            m = by_id.get(p.pk) or by_code.get(p.plo_code)
            matched = [f"[{lo.outcome_code or '-'}] {lo.outcome_text}" for lo in (m.course_id.all() if m else []) if lo.reference_program_id_id in body_ids]
            _fill_row(t.add_row(), [p.plo_code, p.pilos_text, "\n".join(matched) if matched else "—"], center_cols=(0,), bold_cols=(0,))

    elif num == 12:
        t = _create_rtl_table(doc, ["الرمز", "مجال المحتوى العلمي", "عدد المقررات", "الساعات المعتمدة", "الوزن النسبي (%)"])
        domains = Domain.objects.filter(academic_program_id=program).order_by("order", "pk")
        total_ch = float(ctx.get("total_prog_credits") or program.total_credit_hours or 0)
        for d in domains:
            dom_offs = [off for off in offerings if off.domain_id == d.pk]
            dom_ch = sum(float(off.course.credit_hours or 0) for off in dom_offs)
            pct = round(dom_ch / total_ch * 100.0, 2) if total_ch else 0.0
            _fill_row(t.add_row(), [d.theme_code or "—", d.domain_name, len(dom_offs), dom_ch, f"{pct}%"], center_cols=(0, 2, 3, 4), bold_cols=(0,))

    elif num == 13:
        p_txt = doc.add_paragraph()
        set_rtl(p_txt)
        p_txt.add_run(f"نظام ترميز المقررات للبرنامج ({program.program_code}): يتكوّن رمز المقرر من بادئة التخصص متبوعة بأربعة أرقام تمثل: المستوى الدراسي، الفصل الدراسي، مجال المعرفة (Domain)، وتسلسل المقرر.")
        t = _create_rtl_table(doc, ["رقم/رمز المجال", "اسم مجال المعرفة (Domain)"])
        for d in ctx.get("program_domains", []):
            _fill_row(t.add_row(), [d.theme_code or "—", d.domain_name], center_cols=(0,), bold_cols=(0,))

    elif num == 14:
        headers = ["الرمز", "اسم المقرر"] + [p.plo_code for p in pilos]
        t = _create_rtl_table(doc, headers)
        for row in ctx.get("curriculum_matrix_rows", []):
            c = row["course"]
            vals = [c.course_code, c.arabic_name or c.english_name] + [(cell["code"] or "—") for cell in row["cells"]]
            _fill_row(t.add_row(), vals, center_cols=tuple([0] + list(range(2, len(headers)))), bold_cols=(0,), font_size=7.5)

    elif num == 15:
        t = _create_rtl_table(doc, ["المستوى والفصل", "رمز المقرر", "اسم المقرر بالعربية", "Course Title", "الساعات المعتمدة"])
        for lvl in ctx.get("structured_levels", []):
            for sem in lvl.get("semesters", []):
                for item in sem.get("items", []):
                    c = getattr(item, "course", None)
                    if not c:
                        continue
                    code_val = c.course_code or "—"
                    _fill_row(
                        t.add_row(),
                        [
                            f"م{lvl['level_number']}-ف{sem['semester_number']}",
                            code_val,
                            c.arabic_name or c.course_name,
                            c.english_name or c.course_name,
                            c.credit_hours,
                        ],
                        center_cols=(0, 1, 4),
                        bold_cols=(1,),
                    )
        electives = ctx.get("elective_groups", [])
        if electives:
            add_section_heading(doc, "جدول المقررات الاختيارية")
            te = _create_rtl_table(doc, ["المجموعة الاختيارية", "رمز المقرر", "اسم المقرر بالعربية", "Course Title", "الساعات المعتمدة"])
            for grp in electives:
                for c in grp.get("courses", []):
                    _fill_row(
                        te.add_row(),
                        [
                            grp.get("slot_name_ar") or grp.get("title_ar"),
                            c.get("code"),
                            c.get("name_ar"),
                            c.get("name_en"),
                            c.get("ch"),
                        ],
                        center_cols=(0, 1, 4),
                        bold_cols=(1,),
                    )

    elif num == 16:
        dist = ctx.get("credit_distribution", {})
        headers = ["فئة المتطلب", "ف1", "ف2", "ف3", "ف4", "ف5", "ف6", "ف7", "ف8", "المجموع", "النسبة %"]
        t = _create_rtl_table(doc, headers)
        for row in dist.get("rows", []):
            vals = [row["category"]] + [h or "—" for h in row["sem_hours"]] + [row["total"], f"{row['percentage']}%"]
            _fill_row(t.add_row(), vals, center_cols=tuple(range(1, 11)), bold_cols=(0, 9), font_size=8)
        if dist.get("rows"):
            vals = ["المجموع الكلي"] + dist.get("sem_totals", []) + [dist.get("grand_total", 0), "100%"]
            _fill_row(t.add_row(), vals, center_cols=tuple(range(1, 11)), bold_cols=tuple(range(0, 11)), font_size=8)

    elif num == 17:
        t = _create_rtl_table(doc, ["رمز المقرر", "اسم المقرر", "الساعات", "التوصيف الموجز للمقرر"])
        for c in ctx.get("program_courses", []):
            _fill_row(t.add_row(), [c.course_code, f"{c.arabic_name}\n{c.english_name}", c.credit_hours, c.description or "—"], center_cols=(0, 2), bold_cols=(0,))

    elif num == 18:
        t = _create_rtl_table(doc, ["رمز المقرر", "اسم المقرر", "الأستاذ المسؤول", "حالة التوصيف"])
        course_ids = [c.pk for c in ctx.get("program_courses", [])]
        cs_list = (
            CourseSpecification.objects.filter(course_id__in=course_ids).select_related("course_id", "instructor").order_by("course_id__course_code")
            if CourseSpecification
            else []
        )
        for cs in cs_list:
            _fill_row(
                t.add_row(),
                [
                    cs.course_id.course_code,
                    cs.course_id.arabic_name,
                    cs.instructor.full_name if cs.instructor else "—",
                    cs.get_status_display() if hasattr(cs, "get_status_display") else cs.status,
                ],
                center_cols=(0, 3),
                bold_cols=(0,),
            )

    elif num == 19:
        t = _create_rtl_table(doc, ["الاسم واللقب العلمي", "الرتبة الأكاديمية", "التخصص الدقيق", "الدور في الإعداد"])
        team = list(spec.preparation_team.all().order_by("pk")) if spec else []
        if team:
            for member in team:
                _fill_row(t.add_row(), [member.full_name, member.get_academic_rank_display() if hasattr(member, "get_academic_rank_display") else member.academic_rank, member.specialization or "—", member.get_role_display() if hasattr(member, "get_role_display") else member.role], bold_cols=(0,))
        else:
            p = doc.add_paragraph()
            set_rtl(p)
            p.add_run(spec.prepared_by if spec and spec.prepared_by else "لم تُسجل بيانات لجنة إعداد الوثيقة في قاعدة البيانات بعد.")


def generate_program_annexes_docx(spec_id=None, annex_num=None):
    """توليد ملف Word (.docx) للملحق المحدد أو لكافة الملحقات الـ 19."""
    spec = (
        ProgramSpecification.objects.filter(pk=spec_id).select_related("academic_program_id").first()
        if spec_id
        else ProgramSpecification.objects.select_related("academic_program_id").first()
    )
    program = spec.academic_program_id if spec else AcademicProgram.objects.first()
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = faculty.parent_unit_id if faculty else None
    univ_name = univ.arabic_name if univ else None
    issue_label = getattr(spec, "academic_year", None) if spec else None
    ctx = enrich_program_spec_context({}, spec) if spec else {}

    doc = docx.Document()
    prog_label = program.program_name if program else "البرنامج الأكاديمي"

    fac_ar = faculty.arabic_name if faculty else ""
    dept_ar = dept.arabic_name if dept else ""
    fac_en = (faculty.english_name or "") if faculty else ""
    dept_en = (dept.english_name or "") if dept else ""

    if annex_num:
        target_num = int(annex_num)
        annex_title = ANNEX_TITLES.get(target_num, f"ملحق ({target_num})")
        add_document_header(
            doc,
            annex_title,
            f"{prog_label} — الملحقات المعتمدة",
            university_name=univ_name,
            issue_date=issue_label,
            faculty_name=fac_ar,
            dept_name=dept_ar,
            faculty_name_en=fac_en,
            dept_name_en=dept_en,
        )
        _render_annex_section(doc, target_num, spec, ctx)
    else:
        add_document_header(
            doc,
            "وثيقة ملحقات توصيف البرنامج الأكاديمي (كامل الملحقات 1 — 19)",
            f"{prog_label} — ملف الملحقات والمصفوفات الشامل المعتمد",
            university_name=univ_name,
            issue_date=issue_label,
            faculty_name=fac_ar,
            dept_name=dept_ar,
            faculty_name_en=fac_en,
            dept_name_en=dept_en,
        )
        for num in range(1, 20):
            add_section_heading(doc, ANNEX_TITLES.get(num, f"ملحق ({num})"))
            _render_annex_section(doc, num, spec, ctx)
            if num < 19:
                doc.add_page_break()

    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out
