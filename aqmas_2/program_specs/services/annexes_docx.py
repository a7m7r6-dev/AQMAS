"""
محرك التوليد والتصدير الاحترافي لكافة ملاحق البرنامج الأكاديمي بصيغة Word (.docx) وحزمة (.zip).
يولّد الملاحق المعتمدة وفق هيكل وتنظيم مجلد (AQMAS/docs) ومجلس الاعتماد الأكاديمي (CAQA)،
اعتماداً كلياً وديناميكياً 100% على مدخلات النظام في (app1, app2, app3, core) وبهوية بصرية موحدة.
"""

from collections import defaultdict
import io
import re
import zipfile

import docx
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, RGBColor

from academic_structure.models import AcademicProgram, Domain
from academic_structure.services.study_plan_helpers import is_course_elective
from program_specs.models import PILOStrategyAlignment, ProgramSpecification
from program_specs.services.alignment_helpers import enrich_program_spec_context
from core.docx_styler import (
    PRIMARY_COLOR,
    add_document_header,
    add_section_heading,
    add_signatures_footer,
    add_sub_heading,
    apply_header_row_style,
    finalize_docx_table_runs,
    repeat_header_row,
    set_ltr,
    set_rtl,
    set_table_rtl,
    style_table_cell,
)

try:
    from course_specs.models import CourseSpecification
except ImportError:
    CourseSpecification = None


# فهرس الملاحق المعتمد (مطابق لهيكل وتسميات مجلد AQMAS/docs + الملاحق 16 و18 و19)
ANNEX_CATALOG_META = [
    (
        "1",
        "ملحق (1): معايير المحتوى العلمي لهيئة اعتماد دولية",
        "Annex (1): International Accrediting Body Curriculum Guidelines",
        "01. ملحق (1) معايير المحتوى العلمي لهيئة اعتماد دولية.docx",
        False,
    ),
    (
        "2",
        "ملحق (2): مسح أسماء البرامج المرجعية المماثلة للبرنامج الحالي",
        "Annex (2): Survey of Names of Similar Accredited Programs at International Universities (Benchmarks)",
        "02. ملحق (2) أسماء البرامج المرجعية المماثلة.docx",
        True,
    ),
    (
        "3",
        "ملحق (3): مواءمة مخرجات التعلم للبرنامج الحالي مع مخرجات البرامج المماثلة",
        "Annex (3): Alignment of Program Intended Learning Outcomes with Similar Accredited Programs",
        "03. ملحق (3) مواءمة مخرجات التعلم للبرنامج الحالي مع مخرجات البرامج المماثلة.docx",
        True,
    ),
    (
        "4",
        "ملحق (4): مسح الساعات المعتمدة للبرامج المماثلة للبرنامج الحالي",
        "Annex (4): Survey of Credit Hours of Similar Accredited Programs",
        "04. ملحق (4) مسح الساعات المعتمدة.docx",
        False,
    ),
    (
        "5",
        "ملحق (5): مسح المقررات الدراسية في البرامج المماثلة للبرنامج الحالي",
        "Annex (5): Survey of Courses for Similar Accredited Programs at International Universities",
        "05. ملحق (5) مسح المقررات الدراسية في البرامج المماثلة للبرنامج الحالي.docx",
        True,
    ),
    (
        "6",
        "ملحق (6): مواءمة أهداف البرنامج الحالي مع أهداف البرامج المماثلة",
        "Annex (6): Alignment of Current Program Objectives with Similar Programs' Objectives",
        "06. ملحق (6) مواءمة أهداف البرنامج الحالي مع أهداف البرامج المماثلة.docx",
        True,
    ),
    (
        "7",
        "ملحق (7): مواءمة أهداف البرنامج مع مخرجات التعلم المقصودة للبرنامج",
        "Annex (7): Alignment of Program Objectives with Program Intended Learning Outcomes (POs × PILOs)",
        "07. ملحق (7) مواءمة أهداف البرنامج مع مخرجات التعلم.docx",
        False,
    ),
    (
        "-",
        "ملحق (-): مخرجات التعلم المقصودة للبرنامج واستراتيجيات التدريس والتقييم",
        "Annex (-): Program Intended Learning Outcomes (PILOs) & Teaching/Assessment Strategies",
        "07ب. ملحق (-) مخرجات التعلم المقصودة للبرنامج.docx",
        False,
    ),
    (
        "8",
        "ملحق (8): مواصفات المتخرج من البرنامج",
        "Annex (8): Specification of the Graduate Student (Graduate Attributes)",
        "08. ملحق (8) مواصفات المتخرج من البرنامج.docx",
        False,
    ),
    (
        "9",
        "ملحق (9): مواءمة مخرجات التعلم مع مواصفات المتخرج من البرنامج",
        "Annex (9): Alignment of Graduate Specifications with Program Intended Learning Outcomes",
        "09. ملحق (9) مواءمة مخرجات التعلم مع مواصفات المتخرج من البرنامج.docx",
        True,
    ),
    (
        "10",
        "ملحق (10): مواءمة مخرجات التعلم ومواصفات المتخرج من البرنامج مع المعايير الوطنية (NARS)",
        "Annex (10): Alignment of PILOs and Graduate Attributes with National Academic Reference Standards (NARS)",
        "10. ملحق (10) مواءمة مخرجات التعلم ومواصفات المتخرج من البرنامج مع المعايير الوطنية (NARS).docx",
        True,
    ),
    (
        "11",
        "ملحق (11): مواءمة مخرجات التعلم المقصودة للبرنامج مع المعايير المرجعية الدولية للمحتوى",
        "Annex (11): Alignment of PILOs with International Accreditation Criteria (ABET / ACM-IEEE)",
        "11. ملحق (11) مواءمة مخرجات التعلم المقصودة للبرنامج مع المعايير المرجعية الدولية للمحتوى.docx",
        True,
    ),
    (
        "12",
        "ملحق (12): المجالات الرئيسة للمحتوى العلمي للبرنامج وأوزانها النسبية",
        "Annex (12): Main Knowledge Domains/Themes and their Relative Weights",
        "12. ملحق (12) مجالات المحتوى العلمي للبرنامج وأوزانها النسبية.docx",
        False,
    ),
    (
        "13",
        "ملحق (13): ترميز المقررات الدراسية للبرنامج",
        "Annex (13): Course Coding Mechanism & Semester Course Codes",
        "13. ملحق (13) ترميز المقررات الدراسية للبرنامج.docx",
        False,
    ),
    (
        "14",
        "ملحق (14): مصفوفة مواءمة المقررات الدراسية مع مخرجات البرنامج (خارطة المنهاج)",
        "Annex (14): Matrix of Mapping Program PILOs with Courses (Curriculum Map [I / M / A])",
        "14. ملحق (14) مصفوفة مواءمة المقررات الدراسية مع مخرجات البرنامج (خارطة المنهاج).docx",
        True,
    ),
    (
        "15",
        "ملحق (15): الخطة الدراسية للبرنامج",
        "Annex (15): Program Study Plan (Paired Semesters & Elective Courses)",
        "15. ملحق (15) الخطة الدراسية للبرنامج.docx",
        True,
    ),
    (
        "16",
        "ملحق (16): هيكل متطلبات البرنامج وتوزيع الساعات المعتمدة على الفصول الدراسية",
        "Annex (16): Program Structure & Credit Hours Distribution across Semesters",
        "16. ملحق (16) هيكل البرنامج وتوزيع الساعات المعتمدة على الفصول.docx",
        True,
    ),
    (
        "17",
        "ملحق (17): وصف مقررات الخطة الدراسية للبرنامج",
        "Annex (17): Brief Catalog Description of the Study Plan Courses",
        "17. ملحق (17) وصف مقررات الخطة الدراسية للبرنامج.docx",
        False,
    ),
    (
        "18",
        "ملحق (18): سجل وثائق توصيف وخطط المقررات الدراسية المعتمدة",
        "Annex (18): Approved Course Specifications Registry",
        "18. ملحق (18) سجل وثائق توصيف المقررات المعتمدة.docx",
        False,
    ),
    (
        "19",
        "ملحق (19): بيان وأعضاء لجنة إعداد ومراجعة وثيقة توصيف البرنامج",
        "Annex (19): Program Specification Preparation & Review Committee",
        "19. ملحق (19) السير الذاتية لفريق إعداد وثيقة توصيف البرنامج.docx",
        False,
    ),
]

ANNEX_META_BY_KEY = {item[0]: item for item in ANNEX_CATALOG_META}
ANNEX_TITLES = {
    (int(k) if k.isdigit() else k): title_ar
    for k, title_ar, _en, _fn, _land in ANNEX_CATALOG_META
}

DOMAIN_META = [
    (
        "A",
        "أ. المعرفة والفهم (A. Knowledge and Understanding)",
        "Upon successful completion of this undergraduate program, graduates will be able to:",
    ),
    (
        "B",
        "ب. المهارات الذهنية والفكرية (B. Cognitive / Intellectual Skills)",
        "Upon successful completion of this undergraduate program, graduates will be able to:",
    ),
    (
        "C",
        "ج. المهارات المهنية والعملية (C. Practical and Professional Skills)",
        "Upon successful completion of this undergraduate program, graduates will be able to:",
    ),
    (
        "D",
        "د. المهارات العامة والقابلة للنقل (D. General and Transferable Skills)",
        "Upon successful completion of this undergraduate program, graduates will be able to:",
    ),
]

ORDINAL_AR_EN = [
    ("الأول", "1st"),
    ("الثاني", "2nd"),
    ("الثالث", "3rd"),
    ("الرابع", "4th"),
    ("الخامس", "5th"),
    ("السادس", "6th"),
    ("السابع", "7th"),
    ("الثامن", "8th"),
]


def _normalize_annex_key(annex_num) -> str:
    s = str(annex_num or "").strip().lower()
    if s in ("-", "0", "pilos", "ilo"):
        return "-"
    if s in ANNEX_META_BY_KEY:
        return s
    if s.isdigit() and str(int(s)) in ANNEX_META_BY_KEY:
        return str(int(s))
    return "1"


def _fmt_num(val):
    f = float(val or 0)
    return int(f) if f.is_integer() else round(f, 2)


def _apply_section_orientation(section, landscape: bool):
    if landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width = Inches(11.69)
        section.page_height = Inches(8.27)
        section.top_margin = Inches(0.45)
        section.bottom_margin = Inches(0.45)
        section.left_margin = Inches(0.45)
        section.right_margin = Inches(0.45)
    else:
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width = Inches(8.27)
        section.page_height = Inches(11.69)
        section.top_margin = Inches(0.55)
        section.bottom_margin = Inches(0.55)
        section.left_margin = Inches(0.55)
        section.right_margin = Inches(0.55)


def _add_note_paragraph(doc, text: str, ltr: bool = False):
    p = doc.add_paragraph()
    if ltr:
        set_ltr(p)
    else:
        set_rtl(p)
    r = p.add_run(text)
    r.font.name = "Arial"
    return p


def _create_table(doc, headers, font_size=9.0, fill_hex="1E3A8A"):
    table = doc.add_table(rows=1, cols=len(headers))
    set_table_rtl(table)
    for idx, heading in enumerate(headers):
        table.rows[0].cells[idx].paragraphs[0].text = str(heading)
    apply_header_row_style(table.rows[0], fill_hex=fill_hex, font_size=font_size)
    return table


def _fill_row(
    row,
    values,
    *,
    center_cols=(),
    ltr_cols=(),
    bold_cols=(),
    shaded_cols=(),
    row_fill=None,
    font_size=8.5,
    check_cols=(),
):
    green_rgb = RGBColor(21, 128, 61)
    for idx, val in enumerate(values):
        cell = row.cells[idx]
        txt = str(val if (val is not None and str(val) != "") else "—")
        cell.paragraphs[0].text = txt
        is_ltr = idx in ltr_cols
        if idx in center_cols:
            align = WD_ALIGN_PARAGRAPH.CENTER
        elif is_ltr:
            align = WD_ALIGN_PARAGRAPH.LEFT
        else:
            align = WD_ALIGN_PARAGRAPH.RIGHT

        is_check = idx in check_cols and txt not in ("—", "", "-")
        fill = "ECFDF5" if is_check else (row_fill or ("F8FAFC" if idx in shaded_cols else None))
        color = green_rgb if is_check else (PRIMARY_COLOR if idx in bold_cols and not row_fill else None)
        style_table_cell(
            cell,
            fill_hex=fill,
            text_color=color,
            bold=(idx in bold_cols or is_check or bool(row_fill)),
            font_size=font_size,
            align=align,
            ltr=is_ltr,
        )


def _add_domain_banner_row(table, ncols: int, label: str, font_size: float = 8.5):
    row = table.add_row()
    merged = row.cells[0]
    for c_idx in range(1, ncols):
        merged = merged.merge(row.cells[c_idx])
    merged.paragraphs[0].text = label
    style_table_cell(
        merged,
        fill_hex="EFF6FF",
        text_color=PRIMARY_COLOR,
        bold=True,
        font_size=font_size,
        align=WD_ALIGN_PARAGRAPH.RIGHT,
    )


def _pilo_mapping_lookup(ctx):
    by_id = {}
    by_code = {}
    for m in ctx.get("pilo_alignments", []):
        if m.program_pilo_id:
            by_id[m.program_pilo_id] = m
        if m.plo_code:
            by_code[m.plo_code] = m
    return by_id, by_code


def _prog_ordinal_label(idx0: int, uni_name: str = "") -> str:
    if idx0 < len(ORDINAL_AR_EN):
        ar_ord, en_ord = ORDINAL_AR_EN[idx0]
    else:
        ar_ord, en_ord = f"({idx0 + 1})", f"#{idx0 + 1}"
    short_u = (uni_name or "").strip()
    if short_u:
        return f"البرنامج {ar_ord} ({en_ord})\n{short_u}"
    return f"البرنامج {ar_ord} ({en_ord})"


def _render_annex_section(doc, key: str, spec, ctx):
    """بناء محتوى وجداول ومصفوفات كل ملحق وفق هيكل مجلد AQMAS/docs من قاعدة البيانات مباشرة."""
    program = spec.academic_program_id if spec else AcademicProgram.objects.first()
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    pilos = list(ctx.get("pilos", []))
    prog_objs = list(ctx.get("prog_objectives", []))
    uni_refs = list(ctx.get("uni_refs", []))
    nars_refs = list(ctx.get("nars_refs", []))
    bodies_refs = list(ctx.get("bodies_refs", []))
    offerings = list(ctx.get("offerings", []))

    # =========================================================================
    # ملحق (1): معايير المحتوى العلمي لهيئة اعتماد دولية (ACM/IEEE & ABET)
    # =========================================================================
    if key == "1":
        _add_note_paragraph(
            doc,
            f"يستعرض هذا الملحق المعايير والإرشادات المرجعية الدولية للمحتوى العلمي ومخرجات التعلم المعتمدة لبرنامج ({program.program_name if program else '—'}):",
        )
        if bodies_refs:
            t_sum = _create_table(
                doc,
                [
                    "م",
                    "المعيار / الهيئة الدولية المرجعية",
                    "الجهة المانحة",
                    "الدولة / النطاق",
                    "عدد المخرجات المرجعية",
                    "الرابط الرسمي وأوجه الاستفادة",
                ],
                font_size=9,
            )
            for idx, br in enumerate(bodies_refs, start=1):
                los_list = list(br.learning_outcomes.all().order_by("outcome_code", "pk"))
                _fill_row(
                    t_sum.add_row(),
                    [
                        idx,
                        br.university_name or br.program_accrediting_body,
                        br.program_accrediting_body or br.faculty or "—",
                        br.country or "دولي",
                        len(los_list),
                        f"{br.program_takeaways or ''}\n{br.url or ''}".strip() or "—",
                    ],
                    center_cols=(0, 3, 4),
                    ltr_cols=(1,),
                    bold_cols=(0, 1),
                    shaded_cols=(0,),
                )

            for br in bodies_refs:
                title_str = br.university_name or br.program_accrediting_body or "International Standard"
                add_sub_heading(doc, f"• التفاصيل والمعايير المرجعية المعتمدة لدى: {title_str}")
                ros = list(br.reference_objective.all().order_by("objective_order", "pk"))
                if ros:
                    t_ro = _create_table(doc, ["#", "نص الهدف / المحور المرجعي الدولي (Reference Objective)"], font_size=8.5)
                    for ro in ros:
                        _fill_row(
                            t_ro.add_row(),
                            [ro.objective_order, ro.objective_text],
                            center_cols=(0,),
                            ltr_cols=(1,),
                            bold_cols=(0,),
                            shaded_cols=(0,),
                        )
                los = list(br.learning_outcomes.all().order_by("outcome_code", "pk"))
                if los:
                    t_lo = _create_table(
                        doc,
                        ["رمز المعيار (Code)", "المجال الأكاديمي (Domain)", "نص المعيار / المخرج الدولي (Standard Statement)"],
                        font_size=8.5,
                    )
                    for lo in los:
                        _fill_row(
                            t_lo.add_row(),
                            [lo.outcome_code or "—", lo.get_pilos_type_display(), lo.outcome_text or "—"],
                            center_cols=(0,),
                            ltr_cols=(2,),
                            bold_cols=(0,),
                            shaded_cols=(0,),
                        )
        else:
            _add_note_paragraph(doc, "لا توجد هيئات أو معايير دولية مسجلة في قاعدة البيانات حالياً.")

    # =========================================================================
    # ملحق (2): مسح أسماء البرامج المرجعية المماثلة (9 أعمدة مطابقة لملف ملحق 2)
    # =========================================================================
    elif key == "2":
        headers = [
            "#\nالبرنامج المرجعي",
            "اسم البرنامج المماثل\nThe Academic Program",
            "الجامعة\nThe University",
            "الكلية\nThe Faculty",
            "القسم\nThe Department",
            "الدولة\nThe Country",
            "جهة الاعتماد\nAccrediting Body",
            "الدرجة الممنوحة\nDegree Award",
            "الموقع الإلكتروني\nUniv. Website",
        ]
        t = _create_table(doc, headers, font_size=8.5)
        for idx, u in enumerate(uni_refs):
            ord_label = _prog_ordinal_label(idx)
            _fill_row(
                t.add_row(),
                [
                    ord_label,
                    u.department or (program.program_name if program else "—"),
                    u.university_name or "—",
                    u.faculty or "—",
                    u.department or "—",
                    u.country or "—",
                    u.program_accrediting_body or "—",
                    u.get_degree_type_display() if u.degree_type else "—",
                    u.url or "—",
                ],
                center_cols=(0, 5, 6, 7),
                ltr_cols=(1, 2, 3, 4, 8),
                bold_cols=(0, 2),
                shaded_cols=(0,),
                font_size=8,
            )

    # =========================================================================
    # ملحق (3): مواءمة مخرجات التعلم للبرنامج الحالي مع مخرجات البرامج المماثلة
    # =========================================================================
    elif key == "3":
        headers = [
            "الرمز\nCode",
            "مخرجات البرنامج الحالي\nCurrent Program PILOs",
        ] + [_prog_ordinal_label(idx, u.university_name) for idx, u in enumerate(uni_refs)]
        t = _create_table(doc, headers, font_size=8)
        by_id, by_code = _pilo_mapping_lookup(ctx)

        for dom_code, dom_title, _intro in DOMAIN_META:
            dom_pilos = [p for p in pilos if p.domain_code == dom_code]
            if not dom_pilos:
                continue
            _add_domain_banner_row(t, len(headers), dom_title, font_size=8.5)
            for p in dom_pilos:
                m = by_id.get(p.pk) or by_code.get(p.plo_code)
                linked = list(m.course_id.all()) if m else []
                vals = [p.plo_code, p.pilos_text]
                for u in uni_refs:
                    matched = [
                        (lo.outcome_code or "✓")
                        for lo in linked
                        if lo.reference_program_id_id == u.pk
                    ]
                    vals.append(", ".join(matched) if matched else "—")
                _fill_row(
                    t.add_row(),
                    vals,
                    center_cols=tuple([0] + list(range(2, len(headers)))),
                    ltr_cols=(1,),
                    bold_cols=(0,),
                    shaded_cols=(0,),
                    check_cols=tuple(range(2, len(headers))),
                    font_size=8,
                )

        # الجزء الثاني (مطابق لملف ملحق 3): دليل نصوص مخرجات البرامج المماثلة المعتمدة
        if any(u.learning_outcomes.exists() for u in uni_refs):
            add_sub_heading(doc, "ثانياً: البيان المرجعي لنصوص مخرجات التعلم في البرامج الجامعية المماثلة (Intended Outcomes for Similar Programs):")
            for idx, u in enumerate(uni_refs):
                u_los = list(u.learning_outcomes.all().order_by("outcome_code", "pk"))
                if not u_los:
                    continue
                add_sub_heading(doc, f"{idx + 1}. {u.university_name} ({u.country or '—'})")
                t_u = _create_table(doc, ["الرمز (Code)", "المجال", "نص مخرج التعلم المرجعي (Reference Outcome Statement)"], font_size=8)
                for lo in u_los:
                    _fill_row(
                        t_u.add_row(),
                        [lo.outcome_code or "—", lo.get_pilos_type_display(), lo.outcome_text or "—"],
                        center_cols=(0,),
                        ltr_cols=(2,),
                        bold_cols=(0,),
                        shaded_cols=(0,),
                        font_size=8,
                    )

    # =========================================================================
    # ملحق (4): مسح الساعات المعتمدة للبرامج المماثلة للبرنامج الحالي
    # =========================================================================
    elif key == "4":
        add_sub_heading(doc, "أولاً: الجدول المقارن لإجمالي الساعات المعتمدة ونظام الدراسة:")
        t = _create_table(
            doc,
            [
                "م",
                "الجامعة / البرنامج الأكاديمي المقارن",
                "الكلية والقسم",
                "الدولة",
                "نظام الدراسة",
                "مدة الدراسة",
                "إجمالي الساعات المعتمدة",
            ],
            font_size=8.5,
        )
        for idx, u in enumerate(uni_refs, start=1):
            _fill_row(
                t.add_row(),
                [
                    idx,
                    u.university_name or "—",
                    f"{u.faculty or '—'} / {u.department or '—'}",
                    u.country or "—",
                    u.study_system or "—",
                    u.study_duration or "—",
                    u.total_credit_hours or "—",
                ],
                center_cols=(0, 3, 4, 5, 6),
                ltr_cols=(1, 2),
                bold_cols=(0, 1, 6),
                shaded_cols=(0,),
            )
        prog_ch = _fmt_num(ctx.get("total_prog_credits") or (program.total_credit_hours if program else 0))
        _fill_row(
            t.add_row(),
            [
                "★",
                f"البرنامج الحالي: {program.program_name if program else '—'}",
                f"{faculty.arabic_name if faculty else '—'} / {dept.arabic_name if dept else '—'}",
                "اليمن",
                spec.get_study_system_display() if (spec and spec.study_system) else "فصلي",
                (spec.study_duration or f"{program.duration_years} سنوات") if (spec and program) else "4 سنوات",
                f"{prog_ch} ساعة معتمدة",
            ],
            center_cols=(0, 3, 4, 5, 6),
            bold_cols=(0, 1, 6),
            row_fill="EFF6FF",
        )

        # ثانياً: مسح المقررات والساعات المسجلة لكل برنامج مرجعي في قاعدة البيانات
        refs_with_courses = [u for u in uni_refs if u.course_reference_program.exists()]
        if refs_with_courses:
            add_sub_heading(doc, "ثانياً: المسح التفصيلي لمقررات وساعات البرامج المرجعية المقارنة:")
            for u in refs_with_courses:
                rcs = list(u.course_reference_program.all().order_by("courses_types", "pk"))
                add_sub_heading(doc, f"• {u.university_name} — إجمالي الساعات المرجعية: ({u.total_credit_hours or '—'} ساعة)")
                tu = _create_table(
                    doc,
                    ["م", "اسم المقرر المرجعي (Course Title)", "طبيعة المقرر", "نظري", "عملي", "تدريب"],
                    font_size=8,
                )
                for c_idx, rc in enumerate(rcs, start=1):
                    _fill_row(
                        tu.add_row(),
                        [
                            c_idx,
                            rc.course_name,
                            rc.get_courses_types_display(),
                            rc.theory_hours,
                            rc.practical_hours,
                            rc.training_hours,
                        ],
                        center_cols=(0, 2, 3, 4, 5),
                        ltr_cols=(1,),
                        bold_cols=(0,),
                        shaded_cols=(0,),
                        font_size=8,
                    )

    # =========================================================================
    # ملحق (5): مسح المقررات الدراسية في البرامج المماثلة للبرنامج الحالي
    # =========================================================================
    elif key == "5":
        headers = (
            ["م\nNo", "اسم المقرر الدراسي\nThe Course Title"]
            + [_prog_ordinal_label(idx, u.university_name) for idx, u in enumerate(uni_refs)]
            + ["البرنامج الحالي\nOur Program"]
        )
        t = _create_table(doc, headers, font_size=8)
        uni_match_counts = [0] * len(uni_refs)
        course_alignments = list(ctx.get("course_alignments", []))

        for idx, cl in enumerate(course_alignments, start=1):
            rcs = list(cl.course_id.all())
            pc = cl.program_course
            title_cell = (
                f"{pc.english_name}\n({pc.arabic_name})"
                if (pc and pc.english_name and pc.arabic_name)
                else cl.final_course_name
            )
            our_cell = (
                f"{pc.course_code} ({_fmt_num(pc.credit_hours)} س.م)"
                if pc
                else (cl.course_code or "✓")
            )
            vals = [idx, title_cell]
            for u_idx, u in enumerate(uni_refs):
                matched = [rc.course_name for rc in rcs if rc.reference_program_id_id == u.pk]
                if matched:
                    uni_match_counts[u_idx] += 1
                    vals.append(" / ".join(matched))
                else:
                    vals.append("—")
            vals.append(our_cell)
            _fill_row(
                t.add_row(),
                vals,
                center_cols=tuple([0] + list(range(2, len(headers)))),
                ltr_cols=(1,),
                bold_cols=(0, len(headers) - 1),
                shaded_cols=(0,),
                check_cols=tuple(range(2, len(headers) - 1)),
                font_size=7.5,
            )

        if course_alignments:
            totals_row = ["Σ", "إجمالي المقررات المناظرة المسجلة"] + uni_match_counts + [len(course_alignments)]
            _fill_row(
                t.add_row(),
                totals_row,
                center_cols=tuple([0] + list(range(2, len(headers)))),
                row_fill="F1F5F9",
                font_size=8,
            )

    # =========================================================================
    # ملحق (6): مواءمة أهداف البرنامج الحالي مع أهداف البرامج المماثلة
    # =========================================================================
    elif key == "6":
        headers = [
            "#",
            "أهداف البرنامج الحالي\nCurrent Program Objectives",
        ] + [_prog_ordinal_label(idx, u.university_name) for idx, u in enumerate(uni_refs)]
        t = _create_table(doc, headers, font_size=8)
        obj_map_id = {m.program_objective_id: m for m in ctx.get("obj_alignments", []) if m.program_objective_id}
        obj_map_code = {m.objective_code: m for m in ctx.get("obj_alignments", []) if m.objective_code}

        for po in prog_objs:
            m = obj_map_id.get(po.pk) or obj_map_code.get(po.objective_id)
            ros = list(m.reference_Objective_id.all()) if m else []
            vals = [po.objective_id, po.objective_text]
            for u in uni_refs:
                matched_texts = [
                    f"({ro.objective_order}) {ro.objective_text}"
                    for ro in ros
                    if ro.reference_program_id_id == u.pk
                ]
                vals.append("\n".join(matched_texts) if matched_texts else "—")
            _fill_row(
                t.add_row(),
                vals,
                center_cols=(0,),
                ltr_cols=tuple(range(1, len(headers))),
                bold_cols=(0,),
                shaded_cols=(0,),
                font_size=7.5,
            )

    # =========================================================================
    # ملحق (7): مواءمة أهداف البرنامج مع مخرجات التعلم المقصودة للبرنامج (POs × PILOs)
    # =========================================================================
    elif key == "7":
        add_sub_heading(doc, "أولاً: مصفوفة مواءمة أهداف البرنامج (Program Objectives) مع مخرجات التعلم المقصودة (PILOs):")
        headers = ["#", "رقم ونص هدف البرنامج\nProgram Objective"] + [p.plo_code for p in pilos]
        t = _create_table(doc, headers, font_size=8.5)

        # بناء خريطة التطابق (PO × PILO) من pilo_po_matrix
        po_pilo_set = set()
        for row in ctx.get("pilo_po_matrix", []):
            p_obj = row["pilo"]
            for cell in row["cells"]:
                if cell["mapped"]:
                    po_pilo_set.add((cell["po"].pk, p_obj.pk))

        for po in prog_objs:
            vals = [po.objective_id, po.objective_text] + [
                ("*" if (po.pk, p.pk) in po_pilo_set else "—") for p in pilos
            ]
            _fill_row(
                t.add_row(),
                vals,
                center_cols=tuple([0] + list(range(2, len(headers)))),
                ltr_cols=(1,),
                bold_cols=(0,),
                shaded_cols=(0,),
                check_cols=tuple(range(2, len(headers))),
                font_size=8.5,
            )

        add_sub_heading(doc, "ثانياً: البيان التفصيلي لمخرجات التعلم المقصودة للبرنامج (Program Intended Learning Outcomes - PILOs):")
        for dom_code, dom_title, intro_en in DOMAIN_META:
            dom_pilos = [p for p in pilos if p.domain_code == dom_code]
            if not dom_pilos:
                continue
            add_sub_heading(doc, dom_title)
            td = _create_table(doc, ["الرمز (Code)", intro_en], font_size=8.5)
            for p in dom_pilos:
                _fill_row(
                    td.add_row(),
                    [p.plo_code, p.pilos_text],
                    center_cols=(0,),
                    ltr_cols=(1,),
                    bold_cols=(0,),
                    shaded_cols=(0,),
                )

    # =========================================================================
    # ملحق (-): مخرجات التعلم المقصودة للبرنامج واستراتيجيات التدريس والتقييم
    # =========================================================================
    elif key == "-":
        strat_by_pilo = {}
        if spec:
            for sa in PILOStrategyAlignment.objects.filter(program_specification=spec).prefetch_related(
                "teaching_strategies", "assessment_strategies"
            ):
                strat_by_pilo[sa.pilo_id] = sa

        for dom_code, dom_title, _intro_en in DOMAIN_META:
            dom_pilos = [p for p in pilos if p.domain_code == dom_code]
            if not dom_pilos:
                continue
            add_sub_heading(doc, dom_title)
            t = _create_table(
                doc,
                [
                    "الرمز",
                    "نص مخرج التعلم المقصود (PILO Statement)",
                    "استراتيجيات التدريس المرتبطة",
                    "استراتيجيات وأساليب التقييم المرتبطة",
                ],
                font_size=8.5,
            )
            for p in dom_pilos:
                sa = strat_by_pilo.get(p.pk)
                t_strats = (
                    "\n".join(f"• {s.teaching_strategy_name}" for s in sa.teaching_strategies.all())
                    if sa
                    else ""
                )
                a_strats = (
                    "\n".join(f"• {s.assessment_strategy_name}" for s in sa.assessment_strategies.all())
                    if sa
                    else ""
                )
                _fill_row(
                    t.add_row(),
                    [p.plo_code, p.pilos_text, t_strats or "—", a_strats or "—"],
                    center_cols=(0,),
                    ltr_cols=(1, 2, 3),
                    bold_cols=(0,),
                    shaded_cols=(0,),
                    font_size=8,
                )

    # =========================================================================
    # ملحق (8): مواصفات المتخرج من البرنامج (Graduate Attributes)
    # =========================================================================
    elif key == "8":
        t = _create_table(
            doc,
            ["#", "رمز السمة", "سمة ومواصفة المتخرج (Graduate Attribute)", "الوصف التفصيلي للسمة (Attribute Description)"],
            font_size=9,
        )
        for idx, ga in enumerate(ctx.get("grad_attributes", []), start=1):
            _fill_row(
                t.add_row(),
                [idx, ga.attribute_code, ga.attribute_name, ga.description or "—"],
                center_cols=(0, 1),
                ltr_cols=(3,),
                bold_cols=(0, 1, 2),
                shaded_cols=(0, 1),
                font_size=8.5,
            )

    # =========================================================================
    # ملحق (9): مواءمة مخرجات التعلم مع مواصفات المتخرج من البرنامج
    # =========================================================================
    elif key == "9":
        headers = ["#", "مواصفات وسمات الخريج\nGraduate Specifications"] + [p.plo_code for p in pilos]
        t = _create_table(doc, headers, font_size=8.5)
        for idx, row in enumerate(ctx.get("ga_pilo_matrix", []), start=1):
            ga = row["ga"]
            ga_full = f"{ga.attribute_name}: {ga.description}" if ga.description else ga.attribute_name
            vals = [ga.attribute_code or idx, ga_full] + [
                ("*" if c["mapped"] else "—") for c in row["cells"]
            ]
            _fill_row(
                t.add_row(),
                vals,
                center_cols=tuple([0] + list(range(2, len(headers)))),
                ltr_cols=(1,),
                bold_cols=(0,),
                shaded_cols=(0,),
                check_cols=tuple(range(2, len(headers))),
                font_size=8,
            )

    # =========================================================================
    # ملحق (10): مواءمة مخرجات التعلم ومواصفات المتخرج مع المعايير الوطنية (NARS)
    # =========================================================================
    elif key == "10":
        nars_los = []
        nars_objs = []
        for nr in nars_refs:
            nars_los.extend(list(nr.learning_outcomes.all().order_by("pilos_type", "outcome_code", "pk")))
            nars_objs.extend(list(nr.reference_objective.all().order_by("objective_order", "pk")))

        by_id, by_code = _pilo_mapping_lookup(ctx)

        if nars_los:
            add_sub_heading(doc, "أولاً: مصفوفة مواءمة مخرجات تعلم البرنامج (PILOs) مع مخرجات المعايير الوطنية (NARS ILOs):")
            headers = [
                "الرمز",
                "مخرجات البرنامج الحالي (Current Program PILOs)",
            ] + [(nlo.outcome_code or f"N{i+1}") for i, nlo in enumerate(nars_los)]
            t = _create_table(doc, headers, font_size=7.5)

            for dom_code, dom_title, _intro in DOMAIN_META:
                dom_pilos = [p for p in pilos if p.domain_code == dom_code]
                if not dom_pilos:
                    continue
                _add_domain_banner_row(t, len(headers), dom_title, font_size=8)
                for p in dom_pilos:
                    m = by_id.get(p.pk) or by_code.get(p.plo_code)
                    linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
                    vals = [p.plo_code, p.pilos_text] + [
                        ("*" if nlo.pk in linked_ids else "") for nlo in nars_los
                    ]
                    _fill_row(
                        t.add_row(),
                        vals,
                        center_cols=tuple([0] + list(range(2, len(headers)))),
                        ltr_cols=(1,),
                        bold_cols=(0,),
                        shaded_cols=(0,),
                        check_cols=tuple(range(2, len(headers))),
                        font_size=7.5,
                    )

            # جدول مواصفات المتخرج مع معايير NARS (عبر المخرجات المشتركة أو أهداف NARS)
            ga_matrix = ctx.get("ga_pilo_matrix", [])
            if ga_matrix:
                add_sub_heading(doc, "ثانياً: مواءمة مواصفات المتخرج من البرنامج (Graduate Attributes) مع المعايير الوطنية (NARS):")
                if nars_objs:
                    ga_headers = ["#", "مواصفات الخريج (Graduate Attributes)"] + [
                        f"NARS ({ro.objective_order})" for ro in nars_objs
                    ]
                    t_ga = _create_table(doc, ga_headers, font_size=8)
                    obj_map_id = {
                        m.program_objective_id: m
                        for m in ctx.get("obj_alignments", [])
                        if m.program_objective_id
                    }
                    # استنتاج ارتباط السمة بهدف NARS عبر سلسلة المواءمة (GA -> PILO -> PO -> NARS Objective)
                    pilo_to_pos = defaultdict(set)
                    for r_po in ctx.get("pilo_po_matrix", []):
                        for c_po in r_po["cells"]:
                            if c_po["mapped"]:
                                pilo_to_pos[r_po["pilo"].pk].add(c_po["po"].pk)

                    for g_row in ga_matrix:
                        ga = g_row["ga"]
                        linked_pilo_ids = {
                            pilos[idx].pk for idx, c in enumerate(g_row["cells"]) if c["mapped"]
                        }
                        linked_po_ids = set()
                        for pid in linked_pilo_ids:
                            linked_po_ids.update(pilo_to_pos.get(pid, set()))
                        linked_nars_ro_ids = set()
                        for poid in linked_po_ids:
                            om = obj_map_id.get(poid)
                            if om:
                                linked_nars_ro_ids.update(om.reference_Objective_id.values_list("pk", flat=True))
                        vals = [ga.attribute_code, f"{ga.attribute_name}: {ga.description or ''}"] + [
                            ("*" if ro.pk in linked_nars_ro_ids else "") for ro in nars_objs
                        ]
                        _fill_row(
                            t_ga.add_row(),
                            vals,
                            center_cols=tuple([0] + list(range(2, len(ga_headers)))),
                            ltr_cols=(1,),
                            bold_cols=(0,),
                            shaded_cols=(0,),
                            check_cols=tuple(range(2, len(ga_headers))),
                            font_size=8,
                        )
                else:
                    ga_headers = ["#", "مواصفات الخريج (Graduate Attributes)", "رموز مخرجات NARS المتحققة"]
                    t_ga = _create_table(doc, ga_headers, font_size=8)
                    for g_row in ga_matrix:
                        ga = g_row["ga"]
                        nars_codes = []
                        for idx, c in enumerate(g_row["cells"]):
                            if c["mapped"]:
                                p = pilos[idx]
                                m = by_id.get(p.pk) or by_code.get(p.plo_code)
                                if m:
                                    for lo in m.course_id.all():
                                        if lo in nars_los and (lo.outcome_code or "") not in nars_codes:
                                            nars_codes.append(lo.outcome_code or "✓")
                        _fill_row(
                            t_ga.add_row(),
                            [ga.attribute_code, f"{ga.attribute_name}: {ga.description or ''}", ", ".join(nars_codes) or "—"],
                            center_cols=(0, 2),
                            ltr_cols=(1,),
                            bold_cols=(0,),
                            shaded_cols=(0,),
                            font_size=8,
                        )

            add_sub_heading(doc, "ثالثاً: الدليل المرجعي الكامل لنصوص المعايير الوطنية المعتمدة (NARS Reference Outcomes):")
            t_ref = _create_table(doc, ["الرمز (NARS Code)", "المجال (Domain)", "نص المعيار الوطني المرجعي (NARS Statement)"], font_size=8)
            for nlo in nars_los:
                _fill_row(
                    t_ref.add_row(),
                    [nlo.outcome_code or "—", nlo.get_pilos_type_display(), nlo.outcome_text or "—"],
                    center_cols=(0,),
                    ltr_cols=(2,),
                    bold_cols=(0,),
                    shaded_cols=(0,),
                    font_size=8,
                )
        else:
            _add_note_paragraph(doc, "لا توجد معايير وطنية (NARS) مسجلة لوثيقة التوصيف الحالية في قاعدة البيانات.")

    # =========================================================================
    # ملحق (11): مواءمة مخرجات التعلم المقصودة للبرنامج مع المعايير المرجعية الدولية للمحتوى
    # =========================================================================
    elif key == "11":
        intl_los = []
        for br in bodies_refs:
            intl_los.extend(list(br.learning_outcomes.all().order_by("outcome_code", "pk")))
        by_id, by_code = _pilo_mapping_lookup(ctx)

        if intl_los:
            add_sub_heading(doc, "أولاً: مصفوفة مواءمة مخرجات تعلم البرنامج (PILOs) مع معايير الاعتماد الدولي (ABET / ACM-IEEE):")
            headers = [
                "الرمز",
                "مخرجات البرنامج الحالي (Current Program PILOs)",
            ] + [(ilo.outcome_code or f"S{i+1}") for i, ilo in enumerate(intl_los)]
            t = _create_table(doc, headers, font_size=7.5)

            for dom_code, dom_title, _intro in DOMAIN_META:
                dom_pilos = [p for p in pilos if p.domain_code == dom_code]
                if not dom_pilos:
                    continue
                _add_domain_banner_row(t, len(headers), dom_title, font_size=8)
                for p in dom_pilos:
                    m = by_id.get(p.pk) or by_code.get(p.plo_code)
                    linked_ids = {lo.pk for lo in m.course_id.all()} if m else set()
                    vals = [p.plo_code, p.pilos_text] + [
                        ("*" if ilo.pk in linked_ids else "") for ilo in intl_los
                    ]
                    _fill_row(
                        t.add_row(),
                        vals,
                        center_cols=tuple([0] + list(range(2, len(headers)))),
                        ltr_cols=(1,),
                        bold_cols=(0,),
                        shaded_cols=(0,),
                        check_cols=tuple(range(2, len(headers))),
                        font_size=7.5,
                    )

            add_sub_heading(doc, "ثانياً: نصوص معايير ومخرجات هيئات الاعتماد الدولية المرجعية (Documented International Student Outcomes):")
            t_ref = _create_table(doc, ["الجهة / المعيار", "الرمز", "نص المعيار الدولي (International Outcome Statement)"], font_size=8)
            for ilo in intl_los:
                body_label = (
                    ilo.reference_program_id.program_accrediting_body
                    or ilo.reference_program_id.university_name
                    or "—"
                )
                _fill_row(
                    t_ref.add_row(),
                    [body_label, ilo.outcome_code or "—", ilo.outcome_text or "—"],
                    center_cols=(0, 1),
                    ltr_cols=(2,),
                    bold_cols=(1,),
                    shaded_cols=(0, 1),
                    font_size=8,
                )
        else:
            _add_note_paragraph(doc, "لا توجد مخرجات هيئات اعتماد دولية مسجلة حالياً.")

    # =========================================================================
    # ملحق (12): المجالات الرئيسة للمحتوى العلمي للبرنامج وأوزانها النسبية
    # =========================================================================
    elif key == "12":
        t = _create_table(
            doc,
            [
                "رمز المجال\nTheme Code",
                "المجال الرئيس للمحتوى العلمي\nKnowledge Domain / Theme",
                "عدد المقررات المعتمدة\nNo. of Courses",
                "الساعات المعتمدة\nCr. Hrs.",
                "الوزن النسبي (%)\nPercentage of Cr. Hrs.",
            ],
            font_size=9,
        )
        domains = list(Domain.objects.filter(academic_program_id=program).order_by("order", "pk"))

        # احتساب الساعات لكل مجال مع عدم تكرار ساعات المجموعة الاختيارية الواحدة أكثر من مرة
        seen_elec_groups_per_dom = set()
        dom_stats = []
        for d in domains:
            dom_offs = [off for off in offerings if off.domain_id == d.pk]
            cnt = 0
            ch_sum = 0.0
            for off in dom_offs:
                c = off.course
                if is_course_elective(c):
                    grp = getattr(c, "parent_elective_course_id", None) or getattr(c, "elective_group", None) or c.pk
                    if grp in seen_elec_groups_per_dom:
                        continue
                    seen_elec_groups_per_dom.add(grp)
                cnt += 1
                ch_sum += float(c.credit_hours or 0)
            dom_stats.append((d, cnt, _fmt_num(ch_sum)))

        # في حال وجود مجموعات اختيارية لم تُربط بمجال محدد أو سُجلت مستقلة
        unassigned_elec = {}
        for off in offerings:
            c = off.course
            if is_course_elective(c):
                grp = getattr(c, "parent_elective_course_id", None) or getattr(c, "elective_group", None) or c.pk
                if grp not in seen_elec_groups_per_dom and grp not in unassigned_elec:
                    unassigned_elec[grp] = float(c.credit_hours or 0)

        grand_courses = sum(x[1] for x in dom_stats) + len(unassigned_elec)
        grand_ch_float = sum(float(x[2]) for x in dom_stats) + sum(unassigned_elec.values())
        grand_ch = _fmt_num(grand_ch_float)
        denom = grand_ch_float if grand_ch_float > 0 else 1.0

        for d, cnt, ch in dom_stats:
            pct = f"{(float(ch) / denom * 100):.2f}%" if grand_ch_float > 0 else "0.00%"
            _fill_row(
                t.add_row(),
                [d.theme_code or "—", d.domain_name, cnt, ch, pct],
                center_cols=(0, 2, 3, 4),
                bold_cols=(0, 1),
                shaded_cols=(0,),
            )

        if unassigned_elec:
            elec_ch = _fmt_num(sum(unassigned_elec.values()))
            pct = f"{(float(elec_ch) / denom * 100):.2f}%"
            _fill_row(
                t.add_row(),
                ["E", "المقررات الاختيارية التخصصية (Elective Courses)", len(unassigned_elec), elec_ch, pct],
                center_cols=(0, 2, 3, 4),
                bold_cols=(0, 1),
                shaded_cols=(0,),
            )

        _fill_row(
            t.add_row(),
            ["Σ", "الإجمالي الكلي للبرنامج (Total)", grand_courses, grand_ch, "100%"],
            center_cols=(0, 2, 3, 4),
            row_fill="EFF6FF",
            font_size=9,
        )

    # =========================================================================
    # ملحق (13): ترميز المقررات الدراسية للبرنامج (مطابق لهيكل ملحق 13 في AQMAS/docs)
    # =========================================================================
    elif key == "13":
        add_sub_heading(doc, "أولاً: آلية ودلالة ترميز المقررات الدراسية في البرنامج:")
        _add_note_paragraph(
            doc,
            "يتكوّن رمز المقرر الدراسي من قسمين رئيسيين: القسم الأول عبارة عن حرفين لاتينيين كبيرين يرمزان لحقل المعرفة أو القسم العلمي، والقسم الثاني مكوّن من أربعة أرقام متسلسلة تحدد المستوى الدراسي، والفصل الدراسي، ورقم المجال المعرفي، وترتيب المقرر داخل المجال.",
        )

        # جدول تفكيك الكود ذو الخمسة أعمدة كما في 13 - ملحق (13).docx
        sample_course = offerings[0].course if offerings else None
        sample_code = (sample_course.course_code if sample_course else "IT1101") or "IT1101"
        m_code = re.match(r"^([A-Za-z]+)(\d)(\d)([0-9A-Za-z])(\d+)$", sample_code.strip())
        if m_code:
            c_pref, c_lvl, c_sem, c_dom, c_ord = m_code.groups()
        else:
            c_pref = (program.program_code[:2].upper() if program and program.program_code else "IT")
            c_lvl, c_sem, c_dom, c_ord = "1", "1", "1", "1"

        t_mech = _create_table(
            doc,
            [
                "القسم الأول:\nرمز التخصص / الحقل",
                "الخانة (1):\nالمستوى الدراسي",
                "الخانة (2):\nالفصل الدراسي",
                "الخانة (3):\nرقم المجال المعرفي",
                "الخانة (4):\nترتيب المقرر بالمجال",
            ],
            font_size=8.5,
        )
        _fill_row(
            t_mech.add_row(),
            [c_pref, c_lvl, c_sem, c_dom, c_ord],
            center_cols=(0, 1, 2, 3, 4),
            bold_cols=(0, 1, 2, 3, 4),
            row_fill="EFF6FF",
            font_size=10,
        )

        # جدول أرقام المجالات المعرفية
        domains = list(ctx.get("program_domains", []))
        if domains:
            add_sub_heading(doc, "جدول دلالات أرقام المجالات المعرفية المعتمدة في الترميز:")
            t_dom = _create_table(doc, ["رقم المجال في الرمز", "اسم المجال المعرفي (Knowledge Domain)"], font_size=8.5)
            for d in domains:
                _fill_row(
                    t_dom.add_row(),
                    [d.theme_code or "—", d.domain_name],
                    center_cols=(0,),
                    bold_cols=(0,),
                    shaded_cols=(0,),
                )

        # ثانياً: جداول ترميز المقررات لكل مستوى وفصل دراسي (Level X / Semester Y)
        add_sub_heading(doc, "ثانياً: جداول ترميز مقررات المستويات والفصول الدراسية:")
        for lvl in ctx.get("structured_levels", []):
            for sem in lvl.get("semesters", []):
                lvl_no = lvl["level_number"]
                sem_no = sem["semester_number"]
                add_sub_heading(doc, f"• المستوى {lvl_no} / الفصل الدراسي {sem_no} (Level {lvl_no} / Semester {sem_no}):")
                ts = _create_table(
                    doc,
                    ["#", "رمز المقرر (Course Code)", "اسم المقرر بالإنجليزية (Course Name)", "اسم المقرر بالعربية"],
                    font_size=8.5,
                )
                for idx, item in enumerate(sem.get("items", []), start=1):
                    c = getattr(item, "course", None)
                    if not c:
                        continue
                    _fill_row(
                        ts.add_row(),
                        [
                            idx,
                            c.course_code or "—",
                            c.english_name or c.course_name,
                            c.arabic_name or c.course_name,
                        ],
                        center_cols=(0, 1),
                        ltr_cols=(2,),
                        bold_cols=(1,),
                        shaded_cols=(0,),
                        font_size=8.5,
                    )

        electives = ctx.get("elective_groups", [])
        if electives:
            add_sub_heading(doc, "• ترميز قوائم المقررات الاختيارية التخصصية (Elective Groups):")
            te = _create_table(
                doc,
                ["المجموعة", "رمز المقرر (Course Code)", "اسم المقرر بالإنجليزية (Course Name)", "اسم المقرر بالعربية"],
                font_size=8.5,
            )
            for grp in electives:
                for c in grp.get("courses", []):
                    _fill_row(
                        te.add_row(),
                        [
                            grp.get("slot_name_ar") or f"اختياري ({grp.get('group_number')})",
                            c.get("code"),
                            c.get("name_en"),
                            c.get("name_ar"),
                        ],
                        center_cols=(0, 1),
                        ltr_cols=(2,),
                        bold_cols=(1,),
                        shaded_cols=(0,),
                        font_size=8.5,
                    )

    # =========================================================================
    # ملحق (14): مصفوفة مواءمة المقررات الدراسية مع مخرجات البرنامج (خارطة المنهاج)
    # =========================================================================
    elif key == "14":
        _add_note_paragraph(
            doc,
            "مستويات التغطية المعتمدة في خارطة المنهاج: (I = Introduced تمهيدي / تقديم) ، (M = Mastered / Reinforced ممارسة وتعزيز) ، (A = Assessed إتقان وتقييم متقدم).",
        )
        ncols = 3 + len(pilos)
        table = doc.add_table(rows=2, cols=ncols)
        set_table_rtl(table)

        # الصف الترويسي الأول المدمج حسب المجالات الأربعة (مطابق لـ 14 - ملحق 14.docx)
        r0 = table.rows[0]
        r1 = table.rows[1]
        r0.cells[0].paragraphs[0].text = "#"
        r0.cells[1].paragraphs[0].text = "رمز المقرر\nCourse Code"
        r0.cells[2].paragraphs[0].text = "اسم المقرر الدراسي\nThe Course Name"
        r1.cells[0].paragraphs[0].text = "#"
        r1.cells[1].paragraphs[0].text = "Code"
        r1.cells[2].paragraphs[0].text = "Course"

        dom_short = {
            "A": "المعرفة والفهم\nKnowledge",
            "B": "المهارات الذهنية\nCognitive",
            "C": "المهارات المهنية\nPractical",
            "D": "المهارات العامة\nTransferable",
        }
        col_cursor = 3
        for dom_code in ("A", "B", "C", "D"):
            dom_ps = [p for p in pilos if p.domain_code == dom_code]
            if not dom_ps:
                continue
            start_col = col_cursor
            for p in dom_ps:
                r1.cells[col_cursor].paragraphs[0].text = p.plo_code
                col_cursor += 1
            end_col = col_cursor - 1
            head_cell = r0.cells[start_col]
            for m_idx in range(start_col + 1, end_col + 1):
                head_cell = head_cell.merge(r0.cells[m_idx])
            head_cell.paragraphs[0].text = dom_short.get(dom_code, dom_code)

        # في حال بقيت مخرجات بترميز غير قياسي
        while col_cursor < ncols:
            p = pilos[col_cursor - 3]
            r0.cells[col_cursor].paragraphs[0].text = p.domain_code
            r1.cells[col_cursor].paragraphs[0].text = p.plo_code
            col_cursor += 1

        apply_header_row_style(r0, fill_hex="1E3A8A", font_size=8)
        apply_header_row_style(r1, fill_hex="1B3B6F", font_size=8)

        coverage_totals = [{"I": 0, "M": 0, "A": 0} for _ in pilos]
        for idx, row in enumerate(ctx.get("curriculum_matrix_rows", []), start=1):
            c = row["course"]
            name_txt = f"{c.english_name} — {c.arabic_name}" if (c.english_name and c.arabic_name) else (c.arabic_name or c.english_name)
            codes = []
            for p_idx, cell in enumerate(row["cells"]):
                cd = (cell["code"] or "").strip()
                codes.append(cd or "—")
                if cd in ("I", "M", "A"):
                    coverage_totals[p_idx][cd] += 1

            vals = [idx, c.course_code, name_txt] + codes
            _fill_row(
                table.add_row(),
                vals,
                center_cols=tuple([0, 1] + list(range(3, ncols))),
                ltr_cols=(2,),
                bold_cols=(0, 1),
                shaded_cols=(0, 1),
                check_cols=tuple(range(3, ncols)),
                font_size=7.5,
            )

        if pilos:
            summary_vals = ["Σ", "ملخص التغطية", "إجمالي (I / M / A) لكل مخرج"] + [
                f"I:{d['I']} M:{d['M']} A:{d['A']}" for d in coverage_totals
            ]
            _fill_row(
                table.add_row(),
                summary_vals,
                center_cols=tuple([0, 1] + list(range(3, ncols))),
                row_fill="EFF6FF",
                font_size=7,
            )

    # =========================================================================
    # ملحق (15): الخطة الدراسية للبرنامج (فصلان متقابلان لكل مستوى كما في ملحق 15)
    # =========================================================================
    elif key == "15":
        for lvl in ctx.get("structured_levels", []):
            lvl_no = lvl["level_number"]
            lvl_name = lvl["level_name"]
            sem1 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "1"), None)
            sem2 = next((s for s in lvl["semesters"] if str(s["semester_number"]) == "2"), None)
            s1_items = sem1["items"] if sem1 else []
            s2_items = sem2["items"] if sem2 else []
            max_len = max(len(s1_items), len(s2_items), 1)

            add_sub_heading(doc, f"• {lvl_name}:")
            headers = [
                "#",
                "رمز المقرر",
                f"المستوى {lvl_no} / الفصل الأول (عربي)",
                "س.م\nC.H.",
                "First Semester Subjects",
                "#",
                "رمز المقرر",
                f"المستوى {lvl_no} / الفصل الثاني (عربي)",
                "س.م\nC.H.",
                "Second Semester Subjects",
            ]
            t = _create_table(doc, headers, font_size=7.5)

            for i in range(max_len):
                vals = []
                for side_items in (s1_items, s2_items):
                    if i < len(side_items):
                        c = side_items[i].course
                        vals.extend(
                            [
                                i + 1,
                                c.course_code,
                                c.arabic_name or c.course_name,
                                _fmt_num(c.credit_hours),
                                c.english_name or c.course_name,
                            ]
                        )
                    else:
                        vals.extend(["—", "—", "—", "—", "—"])
                _fill_row(
                    t.add_row(),
                    vals,
                    center_cols=(0, 1, 3, 5, 6, 8),
                    ltr_cols=(4, 9),
                    bold_cols=(1, 3, 6, 8),
                    shaded_cols=(0, 5),
                    font_size=7.5,
                )

            _fill_row(
                t.add_row(),
                [
                    "Σ",
                    "—",
                    "مجموع ساعات الفصل الأول",
                    sem1["total_credits"] if sem1 else 0,
                    "Total Semester 1 Credits",
                    "Σ",
                    "—",
                    "مجموع ساعات الفصل الثاني",
                    sem2["total_credits"] if sem2 else 0,
                    "Total Semester 2 Credits",
                ],
                center_cols=(0, 1, 3, 5, 6, 8),
                ltr_cols=(4, 9),
                row_fill="EFF6FF",
                font_size=8,
            )

        electives = ctx.get("elective_groups", [])
        if electives:
            add_sub_heading(doc, "• قوائم المقررات الاختيارية المعتمدة في الخطة الدراسية (Elective Courses):")
            te = _create_table(
                doc,
                ["المجموعة الاختيارية", "الفصل", "رمز المقرر", "اسم المقرر بالعربية", "Course Title", "س.م (C.H.)"],
                font_size=8,
            )
            for grp in electives:
                for c in grp.get("courses", []):
                    _fill_row(
                        te.add_row(),
                        [
                            grp.get("slot_name_ar") or grp.get("title_ar"),
                            c.get("term", "—"),
                            c.get("code"),
                            c.get("name_ar"),
                            c.get("name_en"),
                            c.get("ch"),
                        ],
                        center_cols=(0, 1, 2, 5),
                        ltr_cols=(4,),
                        bold_cols=(2, 5),
                        shaded_cols=(0,),
                        font_size=8,
                    )

    # =========================================================================
    # ملحق (16): هيكل متطلبات البرنامج وتوزيع الساعات المعتمدة على الفصول الدراسية
    # =========================================================================
    elif key == "16":
        add_sub_heading(doc, "أولاً: هيكل متطلبات التخرج للبرنامج وتوزيع أوزانها النسبية:")
        t_st = _create_table(
            doc,
            ["م", "فئة المتطلب الأكاديمي", "طبيعة المتطلب", "عدد المقررات", "الساعات المعتمدة", "الوزن النسبي (%)"],
            font_size=8.5,
        )
        for r in ctx.get("program_structure_rows", []):
            _fill_row(
                t_st.add_row(),
                [r["no"], r["req_ar"], r["type_ar"], r["count"], r["credits"], r["weight"]],
                center_cols=(0, 2, 3, 4, 5),
                bold_cols=(0, 1, 4),
                shaded_cols=(0,),
            )
        _fill_row(
            t_st.add_row(),
            ["Σ", "الإجمالي الكلي للبرنامج", "—", ctx.get("all_totals_courses", 0), ctx.get("all_totals_ch", 0), "100%"],
            center_cols=(0, 2, 3, 4, 5),
            row_fill="EFF6FF",
        )

        dist = ctx.get("credit_distribution", {})
        if dist.get("rows"):
            add_sub_heading(doc, "ثانياً: مصفوفة توزيع الساعات المعتمدة للمتطلبات على الفصول الثمانية:")
            headers = ["فئة المتطلب الأكاديمي", "ف1", "ف2", "ف3", "ف4", "ف5", "ف6", "ف7", "ف8", "المجموع", "النسبة %"]
            td = _create_table(doc, headers, font_size=8)
            for row in dist["rows"]:
                vals = [row["category"]] + [h or "—" for h in row["sem_hours"]] + [row["total"], f"{row['percentage']}%"]
                _fill_row(td.add_row(), vals, center_cols=tuple(range(1, 11)), bold_cols=(0, 9), shaded_cols=(0,), font_size=8)
            vals = ["المجموع الكلي للساعات"] + dist.get("sem_totals", []) + [dist.get("grand_total", 0), "100%"]
            _fill_row(td.add_row(), vals, center_cols=tuple(range(1, 11)), row_fill="EFF6FF", font_size=8)

    # =========================================================================
    # ملحق (17): وصف مقررات الخطة الدراسية للبرنامج (مطابق لـ 17 - ملحق 17.docx)
    # =========================================================================
    elif key == "17":
        t = _create_table(
            doc,
            [
                "#",
                "رمز المقرر\nCourse Code",
                "اسم المقرر الدراسي\nCourse Name",
                "الساعات\nCr. Hrs.",
                "وصف المقرر الدراسي\nCourse Description",
            ],
            font_size=8.5,
        )
        courses_ordered = [off.course for off in offerings] if offerings else list(ctx.get("program_courses", []))
        seen_ids = set()
        idx = 0
        for c in courses_ordered:
            if c.pk in seen_ids:
                continue
            seen_ids.add(c.pk)
            idx += 1
            c_title = (
                f"{c.english_name}\n({c.arabic_name})"
                if (c.english_name and c.arabic_name)
                else (c.english_name or c.arabic_name or c.course_code)
            )
            p_hrs = c.practical_hours or 0
            hrs_txt = f"{_fmt_num(c.credit_hours)} س.م\n({c.lecture_hours or 0}L+{c.tutorial_hours or 0}T+{p_hrs}P)"
            _fill_row(
                t.add_row(),
                [idx, c.course_code, c_title, hrs_txt, c.description or "—"],
                center_cols=(0, 1, 3),
                ltr_cols=(2, 4),
                bold_cols=(0, 1),
                shaded_cols=(0, 1),
                font_size=8,
            )

    # =========================================================================
    # ملحق (18): سجل وثائق توصيف وخطط المقررات الدراسية المعتمدة
    # =========================================================================
    elif key == "18":
        t = _create_table(
            doc,
            ["#", "رمز المقرر", "اسم المقرر الدراسي", "الإصدار والعام الجامعي", "أستاذ المقرر / المُعِدّ", "حالة الوثيقة"],
            font_size=8.5,
        )
        course_ids = [c.pk for c in ctx.get("program_courses", [])]
        cs_list = (
            list(
                CourseSpecification.objects.filter(course_id__in=course_ids)
                .select_related("course_id", "instructor")
                .order_by("course_id__course_code")
            )
            if CourseSpecification
            else []
        )
        if cs_list:
            for idx, cs in enumerate(cs_list, start=1):
                _fill_row(
                    t.add_row(),
                    [
                        idx,
                        cs.course_id.course_code,
                        f"{cs.course_id.arabic_name} ({cs.course_id.english_name})",
                        f"v{cs.version_number} — {cs.academic_year or '—'}",
                        cs.instructor.full_name if cs.instructor else "—",
                        cs.get_status_display() if hasattr(cs, "get_status_display") else cs.status,
                    ],
                    center_cols=(0, 1, 3, 5),
                    bold_cols=(0, 1),
                    shaded_cols=(0,),
                )
        else:
            _fill_row(t.add_row(), ["—", "—", "لم تُسجل وثائق توصيف مقررات بعد في قسم توصيف المقررات", "—", "—", "—"], center_cols=(0, 1, 3, 5))

    # =========================================================================
    # ملحق (19): السير الذاتية وبيانات فريق إعداد ومراجعة وثيقة توصيف البرنامج
    # =========================================================================
    elif key == "19":
        team = list(spec.preparation_team.select_related("academic_unit").all().order_by("pk")) if spec else []
        if team:
            t = _create_table(
                doc,
                ["م", "الاسم واللقب العلمي", "الرتبة الأكاديمية", "المؤهل العلمي", "التخصص الدقيق", "القسم / الوحدة"],
                font_size=8.5,
            )
            for idx, member in enumerate(team, start=1):
                _fill_row(
                    t.add_row(),
                    [
                        idx,
                        member.full_name,
                        member.get_academic_rank_display() if hasattr(member, "get_academic_rank_display") else (member.academic_rank or "—"),
                        member.qualification or "—",
                        member.specialization or "—",
                        str(member.academic_unit) if member.academic_unit else "—",
                    ],
                    center_cols=(0, 2),
                    bold_cols=(0, 1),
                    shaded_cols=(0,),
                )
        else:
            t = _create_table(doc, ["#", "أعضاء لجنة إعداد ومراجعة وثيقة التوصيف"], font_size=9)
            lines = [
                ln.strip(" •-*")
                for ln in (spec.prepared_by or "").replace("•", "\n").splitlines()
                if ln.strip(" •-*")
            ]
            if lines:
                for idx, name in enumerate(lines, start=1):
                    _fill_row(t.add_row(), [idx, name], center_cols=(0,), bold_cols=(0, 1), shaded_cols=(0,))
            else:
                _fill_row(t.add_row(), ["—", "لم تُسجل أسماء لجنة إعداد الوثيقة بعد."], center_cols=(0,))


def _resolve_spec_and_context(spec_id=None):
    spec = (
        ProgramSpecification.objects.filter(pk=spec_id)
        .select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        )
        .first()
        if spec_id
        else ProgramSpecification.objects.select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        )
        .order_by("-is_active", "-pk")
        .first()
    )
    program = spec.academic_program_id if spec else AcademicProgram.objects.first()
    ctx = enrich_program_spec_context({}, spec) if spec else {}
    return spec, program, ctx


def _build_single_or_combined_docx(spec, program, ctx, annex_key: str | None = None) -> io.BytesIO:
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = faculty.parent_unit_id if faculty else None
    univ_name = univ.arabic_name if univ else None
    issue_label = getattr(spec, "academic_year", None) if spec else None
    prog_label = program.program_name if program else "البرنامج الأكاديمي"

    fac_ar = faculty.arabic_name if faculty else ""
    dept_ar = dept.arabic_name if dept else ""
    fac_en = (faculty.english_name or "") if faculty else ""
    dept_en = (dept.english_name or "") if dept else ""

    prepared_str = ""
    if spec:
        if spec.preparation_team.exists():
            prepared_str = " ، ".join(m.full_name for m in spec.preparation_team.all())
        elif spec.prepared_by:
            prepared_str = spec.prepared_by

    doc = docx.Document()

    if annex_key is not None:
        norm_key = _normalize_annex_key(annex_key)
        _k, title_ar, title_en, _fname, is_land = ANNEX_META_BY_KEY[norm_key]
        add_document_header(
            doc,
            title_ar,
            f"{title_en}\n{prog_label}",
            university_name=univ_name,
            issue_date=issue_label,
            faculty_name=fac_ar,
            dept_name=dept_ar,
            faculty_name_en=fac_en,
            dept_name_en=dept_en,
            badge_text="CAQA - Yemen Accredited Program Annex",
        )
        _apply_section_orientation(doc.sections[0], is_land)
        _render_annex_section(doc, norm_key, spec, ctx)
        add_signatures_footer(
            doc,
            prepared_by=prepared_str,
            dept_name=dept_ar,
            faculty_name=fac_ar,
        )
    else:
        add_document_header(
            doc,
            "مجلد الملاحق المرجعية لوثيقة توصيف البرنامج الأكاديمي",
            f"{prog_label} — كامل الملاحق المعتمدة (1 — 19)",
            university_name=univ_name,
            issue_date=issue_label,
            faculty_name=fac_ar,
            dept_name=dept_ar,
            faculty_name_en=fac_en,
            dept_name_en=dept_en,
            badge_text="CAQA - Yemen Accredited Program Annexes Book",
        )
        current_land = False
        _apply_section_orientation(doc.sections[0], current_land)

        for idx, (key_str, title_ar, title_en, _fname, is_land) in enumerate(ANNEX_CATALOG_META):
            if idx > 0:
                new_sec = doc.add_section(WD_SECTION.NEW_PAGE)
                _apply_section_orientation(new_sec, is_land)
            elif is_land != current_land:
                _apply_section_orientation(doc.sections[-1], is_land)
            current_land = is_land

            add_section_heading(doc, f"{title_ar}\n{title_en}")
            _render_annex_section(doc, key_str, spec, ctx)

        add_signatures_footer(
            doc,
            prepared_by=prepared_str,
            dept_name=dept_ar,
            faculty_name=fac_ar,
        )

    finalize_docx_table_runs(doc)
    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out


def generate_program_annexes_docx(spec_id=None, annex_num=None):
    """توليد ملف Word (.docx) للملحق المحدد (1..19 أو '-') أو لكافة الملاحق مجتمعة."""
    spec, program, ctx = _resolve_spec_and_context(spec_id=spec_id)
    annex_key = _normalize_annex_key(annex_num) if annex_num is not None else None
    return _build_single_or_combined_docx(spec, program, ctx, annex_key=annex_key)


def generate_program_annexes_zip(spec_id=None) -> io.BytesIO:
    """
    توليد حزمة مضغوطة (.zip) تحتوي جميع الملاحق كملفات Word (.docx) منفصلة ومرتبة
    بنفس هيكل وتسميات مجلد (AQMAS/docs) ومبنية 100% من مدخلات النظام.
    """
    spec, program, ctx = _resolve_spec_and_context(spec_id=spec_id)
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for key_str, _title_ar, _title_en, filename, _is_land in ANNEX_CATALOG_META:
            docx_buf = _build_single_or_combined_docx(spec, program, ctx, annex_key=key_str)
            zf.writestr(filename, docx_buf.getvalue())
    zip_buffer.seek(0)
    return zip_buffer
