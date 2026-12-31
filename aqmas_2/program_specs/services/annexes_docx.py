"""
محرك التوليد والتصدير الاحترافي لكافة ملاحق البرنامج الأكاديمي بصيغة Word (.docx) وحزمة (.zip).
يولّد الملاحق المعتمدة وفق هيكل وتنظيم مجلس الاعتماد الأكاديمي (CAQA) والنماذج المرجعية المعتمدة،
اعتماداً كلياً وديناميكياً 100% على مدخلات النظام وبهوية بصرية موحدة.
"""

from collections import defaultdict
import io
import re
import zipfile

from django.db import models
import docx
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Inches, Pt, RGBColor

from core.context_processors import get_ssot_context, resolve_active_university
from core.docx_styler import (
    DARK_TEXT,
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
from program_specs.models import (
    CoursesLinking,
    Domain as SpecDomain,
    PILOStrategyAlignment,
    ProgramSpecification,
)
from program_specs.services.alignment_helpers import (
    enrich_program_spec_context,
    is_spec_course_elective,
)
from program_specs.services.rich_text_docx import (
    build_default_annex1_html,
    render_rich_html_to_docx,
)

try:
    from course_specs.models import CourseSpecification
except ImportError:
    CourseSpecification = None


# فهرس الملاحق المعتمد (ملحق 11 وملحق 15 باتجاه طولي Portrait مطابق للملفين المرجعيين)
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
        "Annex (7): Alignment of Program Objectives with Program Intended Learning Outcomes (PILOs × POs)",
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
        "Annex (11): Survey of Intended Learning Outcomes with International Accreditation Criteria",
        "11. ملحق (11) مواءمة مخرجات التعلم المقصودة للبرنامج مع المعايير المرجعية الدولية للمحتوى.docx",
        False,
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
        "Annex (13): Course Coding Mechanism & Domain Verification Table",
        "13. ملحق (13) ترميز المقررات الدراسية للبرنامج.docx",
        False,
    ),
    (
        "14",
        "ملحق (14): مصفوفة مواءمة المقررات الدراسية مع مخرجات البرنامج (خارطة المنهاج)",
        "Annex (14): Matrix of Mapping Program PILOs with Courses (Curriculum Map [I / P / M/A])",
        "14. ملحق (14) مصفوفة مواءمة المقررات الدراسية مع مخرجات البرنامج (خارطة المنهاج).docx",
        True,
    ),
    (
        "15",
        "ملحق (15): الخطة الدراسية للبرنامج",
        "Annex (15): Study Plan",
        "15. ملحق (15) الخطة الدراسية للبرنامج.docx",
        False,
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
    (
        "21",
        "ملحق (21): مواصفات المقررات والخطّة الدراسية للبرنامج",
        "Annex (21): Program Course Specifications and Study Plan",
        "21. ملحق (21) مواصفات المقررات والخطّة الدراسية للبرنامج.docx",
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
        "Upon successful completion of this undergraduate program, graduates should be able to:",
    ),
    (
        "B",
        "ب. المهارات الذهنية والفكرية (B. Cognitive / Intellectual Skills)",
        "Upon successful completion of this undergraduate program, graduates should be able to:",
    ),
    (
        "C",
        "ج. المهارات المهنية والعملية (C. Practical and Professional Skills)",
        "Upon successful completion of this undergraduate program, graduates should be able to:",
    ),
    (
        "D",
        "د. المهارات العامة والقابلة للنقل (D. General and Transferable Skills)",
        "Upon successful completion of this undergraduate program, graduates should be able to:",
    ),
]

DOMAIN_EN_SHORT = {
    "A": ("A.\n\nKnowledge and Understanding", "EEEAF2"),
    "B": ("B.\n\nCognitive/ Intellectual Skills", "FEEFE2"),
    "C": ("C.\n\nPractical and Professional Skills", "E5F8DC"),
    "D": ("D.\n\nGeneral and Transferable Skills", "FFFFCC"),
}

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

LEVEL_AR_LABELS = {
    1: "المستوى الأول",
    2: "المستوى الثاني",
    3: "المستوى الثالث",
    4: "المستوى الرابع",
    5: "المستوى الخامس",
    6: "المستوى السادس",
}


def _normalize_annex_key(annex_num) -> str | None:
    s = str(annex_num or "").strip().lower()
    if not s:
        return None
    if s in ("-", "0", "pilos", "ilo"):
        return "-"
    if s in ANNEX_META_BY_KEY:
        return s
    if s.isdigit() and str(int(s)) in ANNEX_META_BY_KEY:
        return str(int(s))
    return None


def _fmt_num(val):
    f = float(val or 0)
    return int(f) if f.is_integer() else round(f, 2)


def _set_cell_vmerge(cell, restart: bool = False):
    """دمج الخلايا عمودياً في جداول Word OpenXML."""
    tcPr = cell._tc.get_or_add_tcPr()
    existing = tcPr.find(qn("w:vMerge"))
    if existing is not None:
        tcPr.remove(existing)
    if restart:
        tcPr.append(parse_xml(f'<w:vMerge {nsdecls("w")} w:val="restart"/>'))
    else:
        tcPr.append(parse_xml(f'<w:vMerge {nsdecls("w")}/>'))


def _add_docx_hyperlink(paragraph, url: str, text: str, font_size: float = 8.5):
    """إدراج رابط تشعبي قابل للنقر داخل خلية أو فقرة Word."""
    clean_url = (url or "").strip()
    if clean_url.startswith("www."):
        clean_url = "https://" + clean_url
    part = paragraph.part
    r_id = part.relate_to(clean_url, RT.HYPERLINK, is_external=True)

    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    new_run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")

    rFonts = OxmlElement("w:rFonts")
    rFonts.set(qn("w:ascii"), "Arial")
    rFonts.set(qn("w:hAnsi"), "Arial")
    rFonts.set(qn("w:cs"), "Arial")
    rPr.append(rFonts)

    c = OxmlElement("w:color")
    c.set(qn("w:val"), "1D4ED8")
    rPr.append(c)

    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rPr.append(u)

    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(font_size * 2)))
    rPr.append(sz)
    szCs = OxmlElement("w:szCs")
    szCs.set(qn("w:val"), str(int(font_size * 2)))
    rPr.append(szCs)

    new_run.append(rPr)
    t_el = OxmlElement("w:t")
    t_el.text = text
    new_run.append(t_el)

    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


def build_annex12_rows_and_totals(spec, offerings, elective_groups=None, domains=None):
    """
    بناء بيانات ملحق (12) الموحدة بين Word و PDF/HTML (معزولة 100% داخل program_specs):
    - صفوف المجالات العلمية (المقررات الإجبارية المرتبطة بكل مجال مرتبة عمودياً).
    - صف اختياري للمقررات العامة غير المرتبطة بمجال تخصصي (إن وجدت).
    - صفوف المقررات الاختيارية تحت المجالات بنفس الجدول والصيغة تماماً.
    """
    if domains is None:
        domains = (
            list(
                SpecDomain.objects.filter(program_specification=spec).order_by(
                    "order", "theme_code", "pk"
                )
            )
            if isinstance(spec, ProgramSpecification)
            else []
        )
    else:
        domains = list(domains)
    comp_offerings = [off for off in offerings if off.course and not is_spec_course_elective(off.course)]
    elec_offerings = [off for off in offerings if off.course and is_spec_course_elective(off.course)]

    # حساب المقام الكلي للساعات المعتمدة في الخطة (كل مجموعة اختيارية تُحتسب مرة واحدة)
    seen_elec_slots = set()
    elec_slots_in_plan = []
    for off in elec_offerings:
        c = off.course
        grp_key = c.parent_elective_course_id or c.pk
        if grp_key in seen_elec_slots:
            continue
        seen_elec_slots.add(grp_key)
        elec_slots_in_plan.append(off)

    comp_total_ch = sum(float(off.course.credit_hours or 0) for off in comp_offerings)
    elec_total_ch = sum(float(off.course.credit_hours or 0) for off in elec_slots_in_plan)
    grand_ch_float = comp_total_ch + elec_total_ch
    denom = grand_ch_float if grand_ch_float > 0 else 1.0

    rows = []
    used_comp_course_ids = set()
    seq_no = 1

    for d in domains:
        d_offs = [
            off
            for off in comp_offerings
            if (
                getattr(off.course, "domain_id_id", None) == d.pk
                or (getattr(off, "domain", None) and off.domain.pk == d.pk)
            )
            and off.course_id not in used_comp_course_ids
        ]
        d_offs.sort(key=lambda o: (o.course.order_in_domain or 1, o.course.level_number or 1, o.course.course_code or ""))
        for o in d_offs:
            used_comp_course_ids.add(o.course_id)
        d_courses = [o.course for o in d_offs]
        ch_sum = sum(float(c.credit_hours or 0) for c in d_courses)
        pct = round((ch_sum / denom) * 100.0, 2) if grand_ch_float > 0 else 0.0
        rows.append(
            {
                "no": seq_no,
                "code": d.theme_code if d.theme_code is not None else str(seq_no),
                "title": d.domain_name,
                "courses": d_courses,
                "courses_count": len(d_courses),
                "credit_hours": _fmt_num(ch_sum),
                "weight_pct": f"{pct:.2f}%",
                "is_elective_row": False,
            }
        )
        seq_no += 1

    # المقررات الإجبارية التي أُضيفت بدون مجال محدد (لأن المجال اختياري)
    unassigned_comp = [off.course for off in comp_offerings if off.course_id not in used_comp_course_ids]
    if unassigned_comp:
        ch_sum = sum(float(c.credit_hours or 0) for c in unassigned_comp)
        pct = round((ch_sum / denom) * 100.0, 2) if grand_ch_float > 0 else 0.0
        rows.append(
            {
                "no": seq_no,
                "code": "0",
                "title": "متطلبات ومقررات عامة (بدون مجال تخصصي محدد)",
                "courses": unassigned_comp,
                "courses_count": len(unassigned_comp),
                "credit_hours": _fmt_num(ch_sum),
                "weight_pct": f"{pct:.2f}%",
                "is_elective_row": False,
            }
        )
        seq_no += 1

    # عرض المقررات الاختيارية تحت المجالات بنفس الجدول والصيغة (المجموعات + الاختياريات المستقلة)
    grouped_slot_ids: set[int] = set()
    if elective_groups:
        for grp in elective_groups:
            slot_c = grp.get("slot_course")
            if slot_c is not None:
                grouped_slot_ids.add(slot_c.pk)
            opt_courses = list(grp.get("option_courses") or [])
            display_courses = opt_courses if opt_courses else ([slot_c] if slot_c else [])
            ch_val = float(grp.get("required_credits") or (slot_c.credit_hours if slot_c else 0) or 0)
            pct = round((ch_val / denom) * 100.0, 2) if grand_ch_float > 0 else 0.0
            rows.append(
                {
                    "no": seq_no,
                    "code": slot_c.course_code if slot_c else f"E{grp.get('group_number', '')}",
                    "title": f"مقررات اختيارية: {grp.get('slot_name_ar') or 'مجموعة اختيارية'} (يختار الطالب مقرراً واحداً)",
                    "courses": display_courses,
                    "courses_count": 1,
                    "credit_hours": _fmt_num(ch_val),
                    "weight_pct": f"{pct:.2f}%",
                    "is_elective_row": True,
                }
            )
            seq_no += 1

    standalone_elec_slots = [
        off
        for off in elec_slots_in_plan
        if (off.course.parent_elective_course_id or off.course.pk) not in grouped_slot_ids
    ]
    if standalone_elec_slots:
        e_courses = [off.course for off in standalone_elec_slots]
        standalone_ch = sum(float(c.credit_hours or 0) for c in e_courses)
        pct = round((standalone_ch / denom) * 100.0, 2) if grand_ch_float > 0 else 0.0
        rows.append(
            {
                "no": seq_no,
                "code": "E",
                "title": "المقررات الاختيارية التخصصية (Elective Courses)",
                "courses": e_courses,
                "courses_count": len(e_courses),
                "credit_hours": _fmt_num(standalone_ch),
                "weight_pct": f"{pct:.2f}%",
                "is_elective_row": True,
            }
        )

    grand_courses = len(comp_offerings) + len(elec_slots_in_plan)
    return {
        "rows": rows,
        "grand_courses": grand_courses,
        "grand_ch": _fmt_num(grand_ch_float),
    }


def build_annex13_coding_rows(expanded_offerings):
    """
    بناء جدول التحقق الرقمي من الترميز لملحق (13) مرتباً بحسب المجال ثم الترتيب داخل المجال:
    الأعمدة: م. | المستوى/الفصل | المجال | الترتيب داخل المجال | الكود
    """
    seen_ids = set()
    raw_items = []

    for off in expanded_offerings:
        c = getattr(off, "course", None)
        if not c or c.pk in seen_ids:
            continue
        if c.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT:
            continue
        seen_ids.add(c.pk)

        lvl_no = (
            int(off.academic_level.level_number)
            if (getattr(off, "academic_level", None) and str(off.academic_level.level_number).isdigit())
            else (c.level_number or 1)
        )
        sem_no = (
            int(off.academic_level.semester_number)
            if (getattr(off, "academic_level", None) and str(off.academic_level.semester_number).isdigit())
            else (c.semester_number or 1)
        )

        dom_obj = c.domain or getattr(off, "domain", None)
        if dom_obj and dom_obj.theme_code is not None and str(dom_obj.theme_code).strip() != "":
            dom_str = str(dom_obj.theme_code).strip()
        else:
            m = re.match(r"^[A-Za-z]+(\d)(\d)([0-9])(\d+)$", (c.course_code or "").strip())
            dom_str = m.group(3) if m else "0"

        ord_num = int(c.order_in_domain or 1)
        dom_sort = int(dom_str) if dom_str.isdigit() else 99
        raw_items.append(
            {
                "dom_sort": dom_sort,
                "ord_sort": ord_num,
                "lvl": lvl_no,
                "sem": sem_no,
                "level_sem": f"{lvl_no} / {sem_no}",
                "domain_num": dom_str,
                "order_in_domain": ord_num,
                "code": c.course_code or "—",
                "course_name": getattr(c, "arabic_name", None) or getattr(c, "final_course_name", None) or getattr(c, "course_name", None) or "—",
                "english_name": getattr(c, "english_name", None) or "",
            }
        )

    raw_items.sort(key=lambda x: (x["dom_sort"], x["ord_sort"], x["lvl"], x["sem"], x["code"]))
    for idx, item in enumerate(raw_items, start=1):
        item["no"] = idx
    return raw_items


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


def _add_note_paragraph(doc, text: str, ltr: bool = False, bold: bool = False):
    p = doc.add_paragraph()
    if ltr:
        set_ltr(p)
    else:
        set_rtl(p)
    r = p.add_run(text)
    r.font.name = "Arial"
    r.font.size = Pt(9.5)
    r.bold = bold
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
        by_id[m.pk] = m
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


def _render_annex_section(doc, key: str, spec, ctx, base_url: str = "http://127.0.0.1:8000"):
    """بناء محتوى وجداول ومصفوفات كل ملحق من بيانات program_specs فقط وفق المواصفات المعتمدة."""
    program = spec.academic_program_id if spec else None
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    pilos = list(ctx.get("pilos", []))
    prog_objs = list(ctx.get("prog_objectives", []))
    uni_refs = list(ctx.get("uni_refs", []))
    nars_refs = list(ctx.get("nars_refs", []))
    bodies_refs = list(ctx.get("bodies_refs", []))
    offerings = list(ctx.get("offerings", []))
    expanded_offerings = list(ctx.get("all_plan_and_option_offerings") or offerings)

    # =========================================================================
    # ملحق (1): معايير المحتوى العلمي لهيئة اعتماد دولية (Rich Text + صور)
    # =========================================================================
    if key == "1":
        rich_html = (spec.annex1_rich_content or "").strip() if spec else ""
        if not rich_html:
            rich_html = build_default_annex1_html(program, bodies_refs)
        render_rich_html_to_docx(doc, rich_html)

    # =========================================================================
    # ملحق (2): مسح أسماء البرامج المرجعية المماثلة
    # (بدون الساعات والمدة والنظام والملاحظات — مع اسم البرنامج وجهة الاعتماد والرابط فقط)
    # =========================================================================
    elif key == "2":
        headers = [
            "م.",
            "اسم البرنامج المماثل\nThe Academic Program",
            "الجامعة المرجعية\nThe University",
            "الكلية والقسم\nFaculty & Department",
            "الدولة\nCountry",
            "جهة الاعتماد\nAccrediting Body",
            "الرابط الإلكتروني\nWebsite / URL",
        ]
        t = _create_table(doc, headers, font_size=8.5)
        for idx, u in enumerate(uni_refs, start=1):
            prog_title = u.program_name or u.department or (program.program_name if program else "—")
            fac_dept = " / ".join(filter(None, [u.faculty, u.department])) or "—"
            r = t.add_row()
            _fill_row(
                r,
                [
                    idx,
                    prog_title,
                    u.university_name or "—",
                    fac_dept,
                    u.country or "—",
                    u.program_accrediting_body or "—",
                    "" if u.url else "—",
                ],
                center_cols=(0, 4, 5),
                ltr_cols=(1, 2, 3, 6),
                bold_cols=(0, 1, 2),
                shaded_cols=(0,),
                font_size=8.5,
            )
            if u.url:
                url_cell = r.cells[6]
                url_cell.paragraphs[0].text = ""
                set_ltr(url_cell.paragraphs[0])
                _add_docx_hyperlink(url_cell.paragraphs[0], u.url, u.url, font_size=8.0)

    # =========================================================================
    # ملحق (3): مواءمة مخرجات التعلم للبرنامج الحالي مع مخرجات البرامج المماثلة
    # (وضع نصوص المخرجات المرجعية داخل المربع بدلاً من علامة صح — وقد تتعدد النصوص)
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
                    matched_items = [
                        (
                            f"({lo.outcome_code}) {lo.outcome_text}"
                            if (lo.outcome_code and lo.outcome_text)
                            else (lo.outcome_text or lo.outcome_code or "")
                        ).strip()
                        for lo in linked
                        if lo.reference_program_id_id == u.pk
                    ]
                    matched_items = [txt for txt in matched_items if txt]
                    if len(matched_items) > 1:
                        vals.append("\n".join(f"• {txt}" for txt in matched_items))
                    elif len(matched_items) == 1:
                        vals.append(matched_items[0])
                    else:
                        vals.append("—")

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
        prog_ch = _fmt_num(
            ctx.get("total_prog_credits")
            or (spec.compute_total_credit_hours() if spec else 0)
        )
        ssot_country_ar = get_ssot_context().get("ssot_country_ar") or "الجمهورية اليمنية"
        _fill_row(
            t.add_row(),
            [
                "★",
                f"البرنامج الحالي: {program.program_name if program else '—'}",
                f"{faculty.arabic_name if faculty else '—'} / {dept.arabic_name if dept else '—'}",
                ssot_country_ar,
                spec.get_study_system_display() if (spec and spec.study_system) else "فصلي",
                (spec.study_duration or f"{program.duration_years} سنوات") if (spec and program) else "4 سنوات",
                f"{prog_ch} ساعة معتمدة",
            ],
            center_cols=(0, 3, 4, 5, 6),
            bold_cols=(0, 1, 6),
            row_fill="EFF6FF",
        )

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
            title_cell = (
                f"{cl.english_name}\n({cl.final_course_name})"
                if (cl.english_name and cl.final_course_name)
                else (cl.final_course_name or cl.english_name or cl.course_code or "—")
            )
            our_cell = (
                f"{cl.course_code} ({_fmt_num(cl.credit_hours)} س.م)"
                if cl.course_code
                else f"{_fmt_num(cl.credit_hours)} س.م"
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
    # (وضع نص الهدف المرجعي داخل المربع بدلاً من علامة صح — وقد تتعدد النصوص)
    # =========================================================================
    elif key == "6":
        headers = [
            "#",
            "أهداف البرنامج الحالي\nCurrent Program Objectives",
        ] + [_prog_ordinal_label(idx, u.university_name) for idx, u in enumerate(uni_refs)]
        t = _create_table(doc, headers, font_size=8)
        obj_map_id = {m.pk: m for m in ctx.get("obj_alignments", [])}
        obj_map_code = {m.objective_code: m for m in ctx.get("obj_alignments", []) if m.objective_code}

        for po in prog_objs:
            m = obj_map_id.get(po.pk) or obj_map_code.get(po.objective_id)
            ros = list(m.reference_Objective_id.all()) if m else []
            vals = [po.objective_id, po.objective_text]
            for u in uni_refs:
                matched_texts = [
                    (ro.objective_text or "").strip()
                    for ro in ros
                    if ro.reference_program_id_id == u.pk and (ro.objective_text or "").strip()
                ]
                if len(matched_texts) > 1:
                    vals.append("\n".join(f"• {txt}" for txt in matched_texts))
                elif len(matched_texts) == 1:
                    vals.append(matched_texts[0])
                else:
                    vals.append("—")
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
    # ملحق (7): مصفوفة مواءمة مخرجات التعلم (PILOs) مع أهداف البرنامج (POs) بالأعلى
    # متبوعةً بجدول نصوص أهداف البرنامج (POs) بالأسفل لتسهيل فهم الرموز
    # =========================================================================
    elif key == "7":
        add_sub_heading(doc, "أولاً: مصفوفة مواءمة مخرجات التعلم المقصودة (PILOs) مع أهداف البرنامج (POs):")
        po_codes = [po.objective_id or f"PO{idx}" for idx, po in enumerate(prog_objs, start=1)]
        headers = ["رمز PILO", "المجال (Domain)", "نص مخرج تعلم البرنامج (PILO Description)"] + po_codes
        t = _create_table(doc, headers, font_size=8.5)

        po_pilo_set = set()
        for row in ctx.get("pilo_po_matrix", []):
            p_obj = row["pilo"]
            for cell in row["cells"]:
                if cell["mapped"]:
                    po_pilo_set.add((cell["po"].pk, p_obj.pk))

        for p in pilos:
            vals = [p.plo_code, p.get_pilos_type_display(), p.pilos_text] + [
                ("✔" if (po.pk, p.pk) in po_pilo_set else "—") for po in prog_objs
            ]
            _fill_row(
                t.add_row(),
                vals,
                center_cols=tuple([0] + list(range(3, len(headers)))),
                ltr_cols=(2,),
                bold_cols=(0, 1),
                shaded_cols=(0,),
                check_cols=tuple(range(3, len(headers))),
                font_size=8,
            )

        if prog_objs:
            add_sub_heading(doc, "ثانياً: بيان نصوص أهداف البرنامج الأكاديمي المعتمدة (Program Objectives — POs):")
            t_po = _create_table(
                doc,
                ["رمز الهدف (Code)", "نص هدف البرنامج الأكاديمي (Program Objective Statement)"],
                font_size=8.5,
            )
            for idx, po in enumerate(prog_objs, start=1):
                _fill_row(
                    t_po.add_row(),
                    [po.objective_id or f"PO{idx}", po.objective_text or "—"],
                    center_cols=(0,),
                    ltr_cols=(1,),
                    bold_cols=(0,),
                    shaded_cols=(0,),
                    font_size=8.5,
                )

    # =========================================================================
    # ملحق (-): مخرجات التعلم المقصودة للبرنامج واستراتيجيات التدريس والتقييم
    # =========================================================================
    elif key == "-":
        strat_by_pilo = {}
        if spec:
            for sa in PILOStrategyAlignment.objects.filter(
                program_specification=spec, pilo_linking__isnull=False
            ).prefetch_related("spec_teaching_strategies", "spec_assessment_strategies"):
                strat_by_pilo[sa.pilo_linking_id] = sa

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
                    "\n".join(f"• {s.strategy_name}" for s in sa.spec_teaching_strategies.all())
                    if sa
                    else ""
                )
                a_strats = (
                    "\n".join(f"• {s.strategy_name}" for s in sa.spec_assessment_strategies.all())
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

            ga_matrix = ctx.get("ga_pilo_matrix", [])
            if ga_matrix:
                add_sub_heading(doc, "ثانياً: مواءمة مواصفات المتخرج من البرنامج (Graduate Attributes) مع المعايير الوطنية (NARS):")
                if nars_objs:
                    ga_headers = ["#", "مواصفات الخريج (Graduate Attributes)"] + [
                        f"NARS ({ro.objective_order})" for ro in nars_objs
                    ]
                    t_ga = _create_table(doc, ga_headers, font_size=8)
                    obj_map_id = {
                        m.pk: m
                        for m in ctx.get("obj_alignments", [])
                    }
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
    # ملحق (11): مطابق تماماً للملف المرجعي (11. ملحق (11) ... .docx) ومثل ملحق 1 سابقاً:
    # 1) سرد نصوص المعايير/المخرجات الدولية المرجعية (Student Outcomes a..n)
    # 2) جدول المواءمة ذو الـ 4 أعمدة المدمجة بالألوان ورموز المعايير المقابلة (مثل i, j)
    # =========================================================================
    elif key == "11":
        intl_los = []
        intl_id_set = set()
        bodies_with_outcomes = []
        for br in bodies_refs:
            b_los = list(br.learning_outcomes.all().order_by("outcome_code", "pk"))
            if not b_los and not (br.program_takeaways or "").strip():
                continue
            if b_los:
                bodies_with_outcomes.append(br)
            b_title = br.university_name or br.program_accrediting_body or "International Accreditation Body"
            add_sub_heading(doc, f"• {b_title}")
            if br.program_takeaways:
                _add_note_paragraph(doc, br.program_takeaways)
            if b_los:
                _add_note_paragraph(
                    doc,
                    "Student Outcomes — The program must enable students to attain, by the time of graduation:",
                    ltr=True,
                    bold=True,
                )
                for lo in b_los:
                    intl_los.append(lo)
                    intl_id_set.add(lo.pk)
                    code_lbl = f"({lo.outcome_code}) " if lo.outcome_code else "• "
                    _add_note_paragraph(doc, f"{code_lbl}{lo.outcome_text or ''}", ltr=True)

        by_id, by_code = _pilo_mapping_lookup(ctx)
        if bodies_with_outcomes:
            body_col_label = (
                bodies_with_outcomes[0].university_name
                or bodies_with_outcomes[0].program_accrediting_body
                or "International Standards"
            )
        elif bodies_refs:
            body_col_label = (
                bodies_refs[0].program_accrediting_body
                or bodies_refs[0].university_name
                or "International Standards"
            )
        else:
            body_col_label = "International Standards"

        # جدول المواءمة الرباعي الأعمدة المطابق لـ 11. ملحق (11).docx
        tbl = doc.add_table(rows=1, cols=4)
        set_table_rtl(tbl)
        tbl.columns[0].width = Inches(1.55)
        tbl.columns[1].width = Inches(0.65)
        tbl.columns[2].width = Inches(3.85)
        tbl.columns[3].width = Inches(1.10)

        hr = tbl.rows[0]
        hr.cells[0].paragraphs[0].text = "Program Intended Outcomes\nمخرجات تعلم البرنامج"
        merged_curr = hr.cells[1].merge(hr.cells[2])
        merged_curr.paragraphs[0].text = "Current Program\nالبرنامج الحالي"
        hr.cells[3].paragraphs[0].text = f"{body_col_label}\nالمعايير الدولية"
        repeat_header_row(hr)
        for c_i in (0, 1, 3):
            style_table_cell(
                hr.cells[c_i],
                fill_hex="FDE9D9",
                text_color=DARK_TEXT,
                bold=True,
                font_size=9.0,
                align=WD_ALIGN_PARAGRAPH.CENTER,
                ltr=True,
            )

        for dom_code, _dom_title_ar, intro_en in DOMAIN_META:
            dom_pilos = [p for p in pilos if p.domain_code == dom_code]
            if not dom_pilos:
                continue
            dom_en_label, dom_bg = DOMAIN_EN_SHORT.get(dom_code, (dom_code, "F8FAFC"))

            # صف المقدمة للمجال
            r_intro = tbl.add_row()
            r_intro.cells[0].paragraphs[0].text = dom_en_label
            style_table_cell(
                r_intro.cells[0],
                fill_hex="FDE9D9",
                text_color=DARK_TEXT,
                bold=True,
                font_size=8.5,
                align=WD_ALIGN_PARAGRAPH.CENTER,
                ltr=True,
            )
            _set_cell_vmerge(r_intro.cells[0], restart=True)

            intro_merged = r_intro.cells[1].merge(r_intro.cells[2])
            intro_merged.paragraphs[0].text = intro_en
            style_table_cell(
                intro_merged,
                fill_hex=dom_bg,
                text_color=DARK_TEXT,
                bold=True,
                font_size=8.5,
                align=WD_ALIGN_PARAGRAPH.LEFT,
                ltr=True,
            )
            r_intro.cells[3].paragraphs[0].text = ""
            style_table_cell(r_intro.cells[3], fill_hex=dom_bg, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)

            # صفوف مخرجات المجال
            for p in dom_pilos:
                m = by_id.get(p.pk) or by_code.get(p.plo_code)
                linked_codes = []
                if m:
                    for lo in m.course_id.all():
                        if lo.pk in intl_id_set or (
                            lo.reference_program_id and lo.reference_program_id.reference_type == "bodies"
                        ):
                            cd = (lo.outcome_code or "").strip()
                            if cd and cd not in linked_codes:
                                linked_codes.append(cd)

                rp = tbl.add_row()
                rp.cells[0].paragraphs[0].text = ""
                style_table_cell(rp.cells[0], fill_hex="FDE9D9", font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)
                _set_cell_vmerge(rp.cells[0], restart=False)

                rp.cells[1].paragraphs[0].text = f"{p.plo_code}."
                style_table_cell(
                    rp.cells[1],
                    fill_hex="DBE5F1",
                    text_color=DARK_TEXT,
                    bold=True,
                    font_size=8.5,
                    align=WD_ALIGN_PARAGRAPH.CENTER,
                    ltr=True,
                )

                rp.cells[2].paragraphs[0].text = p.pilos_text or "—"
                style_table_cell(
                    rp.cells[2],
                    fill_hex=dom_bg,
                    text_color=DARK_TEXT,
                    font_size=8.5,
                    align=WD_ALIGN_PARAGRAPH.LEFT,
                    ltr=True,
                )

                rp.cells[3].paragraphs[0].text = ", ".join(linked_codes) if linked_codes else "—"
                style_table_cell(
                    rp.cells[3],
                    text_color=DARK_TEXT,
                    bold=True,
                    font_size=8.5,
                    align=WD_ALIGN_PARAGRAPH.CENTER,
                    ltr=True,
                )

    # =========================================================================
    # ملحق (12): المجالات الرئيسة للمحتوى العلمي وأوزانها النسبية
    # (عرض المقررات تحت بعضها كل مقرر في سطر + عرض المقررات الاختيارية تحت المجالات بنفس الجدول)
    # =========================================================================
    elif key == "12":
        annex12_data = build_annex12_rows_and_totals(
            spec,
            offerings,
            elective_groups=ctx.get("elective_groups", []),
            domains=ctx.get("spec_domains"),
        )
        t = _create_table(
            doc,
            [
                "م.",
                "رمز المجال\nTheme Code",
                "المجال الرئيس للمحتوى العلمي\nKnowledge Domain / Theme",
                "الوصف والمقررات المرتبطة\nLinked Courses (One per line)",
                "عدد المقررات\nNo. of Courses",
                "الساعات المعتمدة\nCr. Hrs.",
                "الوزن النسبي (%)\nWeight %",
            ],
            font_size=8.5,
        )
        for r in annex12_data["rows"]:
            courses_lines = [
                f"{idx_c}. [{c.course_code}] {c.arabic_name or c.course_name} ({_fmt_num(c.credit_hours)} س.م)"
                for idx_c, c in enumerate(r["courses"], start=1)
            ]
            courses_txt = "\n".join(courses_lines) if courses_lines else "—"
            _fill_row(
                t.add_row(),
                [
                    r["no"],
                    r["code"],
                    r["title"],
                    courses_txt,
                    r["courses_count"],
                    r["credit_hours"],
                    r["weight_pct"],
                ],
                center_cols=(0, 1, 4, 5, 6),
                bold_cols=(0, 1, 2, 5),
                shaded_cols=(0, 1),
                row_fill="FEFCE8" if r["is_elective_row"] else None,
                font_size=8,
            )

        _fill_row(
            t.add_row(),
            [
                "Σ",
                "—",
                "الإجمالي الكلي للبرنامج (Program Total)",
                "—",
                annex12_data["grand_courses"],
                annex12_data["grand_ch"],
                "100.00%",
            ],
            center_cols=(0, 1, 3, 4, 5, 6),
            row_fill="EFF6FF",
            font_size=8.5,
        )

    # =========================================================================
    # ملحق (13): ترميز المقررات الدراسية للبرنامج
    # الجدول بالأرقام مرتب بحسب المجال: م. | المستوى/الفصل | المجال | الترتيب داخل المجال | الكود
    # =========================================================================
    elif key == "13":
        add_sub_heading(doc, "أولاً: آلية ودلالة ترميز المقررات الدراسية في البرنامج:")
        _add_note_paragraph(
            doc,
            "يتكوّن رمز المقرر الدراسي من قسمين: القسم الأول حرفان أو ثلاثة أحرف لاتينية ترمز للقسم أو الحقل العلمي، والقسم الثاني أربعة أرقام تمثل على التوالي: المستوى الدراسي، والفصل الدراسي، ورقم المجال المعرفي (0–9)، وترتيب المقرر داخل المجال (1–9).",
        )

        domains = list(ctx.get("program_domains", []))
        if domains:
            add_sub_heading(doc, "جدول دلالات أرقام المجالات المعرفية المعتمدة:")
            t_dom = _create_table(doc, ["رقم المجال", "اسم المجال المعرفي (Knowledge Domain)"], font_size=8.5)
            for d in domains:
                _fill_row(
                    t_dom.add_row(),
                    [d.theme_code if d.theme_code is not None else "—", d.domain_name],
                    center_cols=(0,),
                    bold_cols=(0,),
                    shaded_cols=(0,),
                )

        add_sub_heading(doc, "ثانياً: جدول التحقق الرقمي من ترميز المقررات الدراسية (مرتب بحسب المجال):")
        coding_rows = build_annex13_coding_rows(expanded_offerings)
        ts = _create_table(
            doc,
            [
                "م.",
                "المستوى / الفصل",
                "المجال",
                "الترتيب داخل المجال",
                "الكود",
            ],
            font_size=9,
        )
        for cr in coding_rows:
            _fill_row(
                ts.add_row(),
                [
                    cr["no"],
                    cr["level_sem"],
                    cr["domain_num"],
                    cr["order_in_domain"],
                    cr["code"],
                ],
                center_cols=(0, 1, 2, 3, 4),
                ltr_cols=(4,),
                bold_cols=(0, 2, 3, 4),
                shaded_cols=(0,),
                font_size=8.5,
            )

    # =========================================================================
    # ملحق (14): مصفوفة مواءمة المقررات الدراسية مع مخرجات البرنامج (خارطة المنهاج)
    # الدرجات: I = مبتدئ ، P = وظيفي ، M/A = متقدم
    # =========================================================================
    elif key == "14":
        _add_note_paragraph(
            doc,
            "مستويات التغطية المعتمدة في خارطة المنهاج: (I = مبتدئ Introductory) ، (P = وظيفي Practiced / Functional) ، (M/A = متقدم Mastered / Advanced).",
        )
        ncols = 3 + len(pilos)
        table = doc.add_table(rows=2, cols=ncols)
        set_table_rtl(table)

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

        while col_cursor < ncols:
            p = pilos[col_cursor - 3]
            r0.cells[col_cursor].paragraphs[0].text = p.domain_code
            r1.cells[col_cursor].paragraphs[0].text = p.plo_code
            col_cursor += 1

        apply_header_row_style(r0, fill_hex="1E3A8A", font_size=8)
        apply_header_row_style(r1, fill_hex="1B3B6F", font_size=8)

        coverage_totals = [{"I": 0, "P": 0, "M/A": 0} for _ in pilos]
        for idx, row in enumerate(ctx.get("curriculum_matrix_rows", []), start=1):
            c = row["course"]
            name_txt = (
                f"{c.english_name} — {c.arabic_name}"
                if (c.english_name and c.arabic_name)
                else (c.arabic_name or c.english_name)
            )
            codes = []
            for p_idx, cell in enumerate(row["cells"]):
                cd = (cell["code"] or "").strip()
                if cd == "M":
                    cd = "P"
                elif cd == "A":
                    cd = "M/A"
                codes.append(cd or "—")
                if cd in coverage_totals[p_idx]:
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
            summary_vals = ["Σ", "ملخص التغطية", "إجمالي (I / P / M/A) لكل مخرج"] + [
                f"I:{d['I']} P:{d['P']} M/A:{d['M/A']}" for d in coverage_totals
            ]
            _fill_row(
                table.add_row(),
                summary_vals,
                center_cols=tuple([0, 1] + list(range(3, ncols))),
                row_fill="EFF6FF",
                font_size=7,
            )

    # =========================================================================
    # ملحق (15): الخطة الدراسية للبرنامج
    # مطابق تماماً لملف (15 - ملحق (15) الخطة الدراسية للبرنامج.docx):
    # جدول موحد متقابل للفصلين الأول والثاني لكل مستوى مع دمج عمودي لعمود المستوى/الفصل (#DEEAF6)
    # وترويسة رمادية (#BFBFBF): [المستوى/الفصل | م + المقررات التي تدرس في القسم | C.H. | Subjects]
    # =========================================================================
    elif key == "15":
        structured_levels = list(ctx.get("structured_levels", []))
        if structured_levels:
            tbl = doc.add_table(rows=0, cols=10)
            set_table_rtl(tbl)

            for lvl_idx, lvl in enumerate(structured_levels):
                lvl_no = int(lvl.get("level_number") or (lvl_idx + 1))
                lvl_ar = LEVEL_AR_LABELS.get(lvl_no, f"المستوى {lvl_no}")
                s1_label = f"{lvl_ar}/ الفصل الأول"
                s2_label = f"{lvl_ar}/ الفصل الثاني"

                sem1 = next((s for s in lvl.get("semesters", []) if str(s["semester_number"]) == "1"), None)
                sem2 = next((s for s in lvl.get("semesters", []) if str(s["semester_number"]) == "2"), None)
                s1_items = sem1["items"] if sem1 else []
                s2_items = sem2["items"] if sem2 else []
                max_len = max(len(s1_items), len(s2_items), 1)
                s1_total = _fmt_num(sem1["total_credits"]) if sem1 else 0
                s2_total = _fmt_num(sem2["total_credits"]) if sem2 else 0

                # صف ترويسة المستوى والفصلين
                rh = tbl.add_row()
                rh.cells[0].paragraphs[0].text = s1_label
                style_table_cell(rh.cells[0], fill_hex="DEEAF6", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell_vmerge(rh.cells[0], restart=True)

                m_s1 = rh.cells[1].merge(rh.cells[2])
                m_s1.paragraphs[0].text = "المقررات التي تدرس\nفي القسم"
                style_table_cell(m_s1, fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)

                rh.cells[3].paragraphs[0].text = "C.H."
                style_table_cell(rh.cells[3], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)

                rh.cells[4].paragraphs[0].text = "Subjects"
                style_table_cell(rh.cells[4], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)

                rh.cells[5].paragraphs[0].text = s2_label
                style_table_cell(rh.cells[5], fill_hex="DEEAF6", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell_vmerge(rh.cells[5], restart=True)

                m_s2 = rh.cells[6].merge(rh.cells[7])
                m_s2.paragraphs[0].text = "المقررات التي تدرس\nفي القسم"
                style_table_cell(m_s2, fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)

                rh.cells[8].paragraphs[0].text = "C.H."
                style_table_cell(rh.cells[8], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)

                rh.cells[9].paragraphs[0].text = "Subjects"
                style_table_cell(rh.cells[9], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)

                # صفوف المقررات المتقابلة للفصلين
                for i in range(max_len):
                    rc = tbl.add_row()
                    rc.cells[0].paragraphs[0].text = ""
                    style_table_cell(rc.cells[0], fill_hex="DEEAF6", font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell_vmerge(rc.cells[0], restart=False)

                    if i < len(s1_items):
                        c1 = s1_items[i].course
                        rc.cells[1].paragraphs[0].text = str(i + 1)
                        rc.cells[2].paragraphs[0].text = c1.arabic_name or c1.course_name
                        rc.cells[3].paragraphs[0].text = str(_fmt_num(c1.credit_hours))
                        rc.cells[4].paragraphs[0].text = c1.english_name or c1.course_name
                    else:
                        rc.cells[1].paragraphs[0].text = ""
                        rc.cells[2].paragraphs[0].text = ""
                        rc.cells[3].paragraphs[0].text = ""
                        rc.cells[4].paragraphs[0].text = ""

                    style_table_cell(rc.cells[1], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                    style_table_cell(rc.cells[2], font_size=8.0, align=WD_ALIGN_PARAGRAPH.RIGHT)
                    style_table_cell(rc.cells[3], bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                    style_table_cell(rc.cells[4], font_size=8.0, align=WD_ALIGN_PARAGRAPH.LEFT, ltr=True)

                    rc.cells[5].paragraphs[0].text = ""
                    style_table_cell(rc.cells[5], fill_hex="DEEAF6", font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                    _set_cell_vmerge(rc.cells[5], restart=False)

                    if i < len(s2_items):
                        c2 = s2_items[i].course
                        rc.cells[6].paragraphs[0].text = str(i + 1)
                        rc.cells[7].paragraphs[0].text = c2.arabic_name or c2.course_name
                        rc.cells[8].paragraphs[0].text = str(_fmt_num(c2.credit_hours))
                        rc.cells[9].paragraphs[0].text = c2.english_name or c2.course_name
                    else:
                        rc.cells[6].paragraphs[0].text = ""
                        rc.cells[7].paragraphs[0].text = ""
                        rc.cells[8].paragraphs[0].text = ""
                        rc.cells[9].paragraphs[0].text = ""

                    style_table_cell(rc.cells[6], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                    style_table_cell(rc.cells[7], font_size=8.0, align=WD_ALIGN_PARAGRAPH.RIGHT)
                    style_table_cell(rc.cells[8], bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                    style_table_cell(rc.cells[9], font_size=8.0, align=WD_ALIGN_PARAGRAPH.LEFT, ltr=True)

                # صف مجموع الساعات المعتمدة لكل فصل في نهاية المستوى
                rt = tbl.add_row()
                rt.cells[0].paragraphs[0].text = ""
                style_table_cell(rt.cells[0], fill_hex="DEEAF6", font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell_vmerge(rt.cells[0], restart=False)

                m_t1 = rt.cells[1].merge(rt.cells[2])
                m_t1.paragraphs[0].text = "مجموع الساعات المعتمدة"
                style_table_cell(m_t1, fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                rt.cells[3].paragraphs[0].text = str(s1_total)
                style_table_cell(rt.cells[3], fill_hex="BFBFBF", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                rt.cells[4].paragraphs[0].text = "Total C.H."
                style_table_cell(rt.cells[4], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)

                rt.cells[5].paragraphs[0].text = ""
                style_table_cell(rt.cells[5], fill_hex="DEEAF6", font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                _set_cell_vmerge(rt.cells[5], restart=False)

                m_t2 = rt.cells[6].merge(rt.cells[7])
                m_t2.paragraphs[0].text = "مجموع الساعات المعتمدة"
                style_table_cell(m_t2, fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER)
                rt.cells[8].paragraphs[0].text = str(s2_total)
                style_table_cell(rt.cells[8], fill_hex="BFBFBF", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                rt.cells[9].paragraphs[0].text = "Total C.H."
                style_table_cell(rt.cells[9], fill_hex="BFBFBF", bold=True, font_size=8.0, align=WD_ALIGN_PARAGRAPH.CENTER, ltr=True)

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
            num_slots = int(dist.get("num_slots") or len(dist.get("sem_totals", [])) or 8)
            sem_headers = [f"ف{i}" for i in range(1, num_slots + 1)]
            total_col_idx = num_slots + 1
            pct_col_idx = num_slots + 2
            add_sub_heading(
                doc,
                f"ثانياً: مصفوفة توزيع الساعات المعتمدة للمتطلبات على الفصول الدراسية ({num_slots} فصول):",
            )
            headers = ["فئة المتطلب الأكاديمي"] + sem_headers + ["المجموع", "النسبة %"]
            td = _create_table(doc, headers, font_size=8)
            for row in dist["rows"]:
                vals = [row["category"]] + [h or "—" for h in row["sem_hours"]] + [row["total"], f"{row['percentage']}%"]
                _fill_row(
                    td.add_row(),
                    vals,
                    center_cols=tuple(range(1, pct_col_idx + 1)),
                    bold_cols=(0, total_col_idx),
                    shaded_cols=(0,),
                    font_size=8,
                )
            vals = ["المجموع الكلي للساعات"] + dist.get("sem_totals", []) + [dist.get("grand_total", 0), "100%"]
            _fill_row(td.add_row(), vals, center_cols=tuple(range(1, pct_col_idx + 1)), row_fill="EFF6FF", font_size=8)

    # =========================================================================
    # ملحق (17): وصف مقررات الخطة الدراسية للبرنامج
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
        courses_ordered = (
            [off.course for off in expanded_offerings]
            if expanded_offerings
            else list(ctx.get("program_courses", []))
        )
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
            l_hrs = c.lecture_hours or 0
            t_hrs = c.tutorial_hours or 0
            p_hrs = c.practical_hours or 0
            tr_hrs = c.training_hours or 0
            hrs_parts = [f"{l_hrs}L", f"{t_hrs}T", f"{p_hrs}P"]
            if tr_hrs:
                hrs_parts.append(f"{tr_hrs}Tr")
            hrs_txt = f"{_fmt_num(c.credit_hours)} س.م\n({'+'.join(hrs_parts)})"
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
    # ملحق (18): سجل وثائق توصيف المقررات الدراسية المعتمدة
    # (الرمز والاسم ورابط تحميل التوصيف فقط — بدون الأستاذ والإصدار والحالة)
    # =========================================================================
    elif key == "18":
        t = _create_table(
            doc,
            ["م.", "رمز المقرر", "اسم المقرر الدراسي", "رابط تحميل توصيف المقرر"],
            font_size=8.5,
        )
        clean_base = (base_url or "http://127.0.0.1:8000").rstrip("/")
        spec_courses = list(ctx.get("program_courses", []))
        codes_needed = [c.course_code for c in spec_courses if c.course_code]
        linked_course_ids = [
            c.program_course_id for c in spec_courses if getattr(c, "program_course_id", None)
        ]
        cs_by_code = {}
        cs_by_course_id = {}
        if CourseSpecification and (codes_needed or linked_course_ids):
            prog_scope_q = models.Q()
            if spec is not None:
                prog_scope_q |= models.Q(course_id__app2_linkings__program_specification_id=spec)
            if program is not None:
                prog_scope_q |= (
                    models.Q(course_id__course_offering__study_plan__academic_program_id=program)
                    | models.Q(course_id__domain__academic_program_id=program)
                    | models.Q(
                        course_id__parent_elective_course__course_offering__study_plan__academic_program_id=program
                    )
                )
            if linked_course_ids:
                prog_scope_q |= models.Q(course_id_id__in=linked_course_ids)

            cs_qs = CourseSpecification.objects.filter(prog_scope_q) if prog_scope_q else CourseSpecification.objects.none()
            if codes_needed and linked_course_ids:
                cs_qs = cs_qs.filter(
                    models.Q(course_id__course_code__in=codes_needed)
                    | models.Q(course_id_id__in=linked_course_ids)
                )
            elif codes_needed:
                cs_qs = cs_qs.filter(course_id__course_code__in=codes_needed)

            for cs in (
                cs_qs.select_related("course_id")
                .distinct()
                .order_by("-is_active", "-version_number", "-pk")
            ):
                cs_by_course_id.setdefault(cs.course_id_id, cs)
                if cs.course_id and cs.course_id.course_code:
                    cs_by_code.setdefault(cs.course_id.course_code, cs)

        annex18_items = []
        for cl in spec_courses:
            dl_url = ""
            dl_label = f"تحميل توصيف ({cl.course_code})"
            matched_cs = (
                cs_by_course_id.get(cl.program_course_id)
                if getattr(cl, "program_course_id", None)
                else None
            ) or (cs_by_code.get(cl.course_code) if cl.course_code else None)
            if getattr(cl, "course_spec_file", None):
                dl_url = f"{clean_base}{cl.course_spec_file.url}"
            elif (getattr(cl, "course_spec_url", None) or "").strip():
                raw_u = cl.course_spec_url.strip()
                dl_url = raw_u if raw_u.startswith(("http://", "https://")) else f"{clean_base}/{raw_u.lstrip('/')}"
            elif matched_cs is not None:
                dl_url = f"{clean_base}/export-course-specification/{matched_cs.pk}/"
                dl_label = f"تحميل توصيف ({cl.course_code}) Word"
            if dl_url:
                annex18_items.append((cl, dl_url, dl_label))

        if annex18_items:
            for idx, (cl, dl_url, dl_label) in enumerate(annex18_items, start=1):
                title_str = (
                    f"{cl.final_course_name} ({cl.english_name})"
                    if cl.english_name
                    else cl.final_course_name
                )
                r = t.add_row()
                _fill_row(
                    r,
                    [idx, cl.course_code or "—", title_str, ""],
                    center_cols=(0, 1, 3),
                    bold_cols=(0, 1),
                    shaded_cols=(0,),
                    font_size=8.5,
                )
                link_cell = r.cells[3]
                link_cell.paragraphs[0].text = ""
                link_cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                _add_docx_hyperlink(link_cell.paragraphs[0], dl_url, dl_label, font_size=8.5)
        else:
            _fill_row(
                t.add_row(),
                ["—", "—", "لم تُضف روابط أو ملفات توصيف مقررات بعد لهذا الإصدار", "—"],
                center_cols=(0, 1, 3),
            )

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

    # =========================================================================
    # ملحق (21): مواصفات المقررات والخطّة الدراسية للبرنامج
    # =========================================================================
    elif key == "21":
        clean_base = (base_url or "http://127.0.0.1:8000").rstrip("/")
        portal_url = (
            f"{clean_base}/course-specs/?program={program.pk}"
            if program is not None
            else f"{clean_base}/course-specs/"
        )
        p_link = doc.add_paragraph()
        p_link.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        set_rtl(p_link)
        p_link.add_run("رابط بوابة مواصفات المقررات والخطّة الدراسية للبرنامج: ")
        _add_docx_hyperlink(p_link, portal_url, portal_url, font_size=9.5)

        t = _create_table(
            doc,
            ["م", "رمز المقرر", "اسم المقرر الدراسي", "الحالة", "الوثيقة الكاملة"],
            font_size=8.5,
        )
        prog_specs = []
        if CourseSpecification is not None and program is not None:
            prog_q = (
                models.Q(course_id__course_offering__study_plan__academic_program_id=program)
                | models.Q(course_id__domain__academic_program_id=program)
            )
            seen_courses = set()
            for cs in (
                CourseSpecification.objects.filter(prog_q)
                .select_related("course_id")
                .distinct()
                .order_by("course_id__course_code", "-is_active", "-version_number", "-pk")
            ):
                if cs.course_id_id in seen_courses:
                    continue
                seen_courses.add(cs.course_id_id)
                prog_specs.append(cs)
        if prog_specs:
            for idx, cs in enumerate(prog_specs, start=1):
                crs = cs.course_id
                name_str = crs.arabic_name or crs.english_name or "—"
                if crs.arabic_name and crs.english_name:
                    name_str = f"{crs.arabic_name} ({crs.english_name})"
                doc_url = f"{clean_base}/print-course-specification/{cs.pk}/?mode=all&lang=ar"
                r = t.add_row()
                _fill_row(
                    r,
                    [idx, crs.course_code or "—", name_str, cs.get_status_display(), ""],
                    center_cols=(0, 1, 3, 4),
                    bold_cols=(0, 1),
                    shaded_cols=(0,),
                    font_size=8.5,
                )
                lc = r.cells[4]
                lc.paragraphs[0].text = ""
                lc.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                _add_docx_hyperlink(lc.paragraphs[0], doc_url, "فتح الوثيقة", font_size=8.5)
        else:
            _fill_row(
                t.add_row(),
                ["—", "—", "لا توجد مقررات موصّفة لهذا البرنامج بعد.", "—", "—"],
                center_cols=(0, 1, 3, 4),
            )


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
    program = spec.academic_program_id if spec else None
    ctx = enrich_program_spec_context({}, spec) if spec else {}
    return spec, program, ctx


def _build_single_or_combined_docx(
    spec,
    program,
    ctx,
    annex_key: str | None = None,
    base_url: str = "http://127.0.0.1:8000",
) -> io.BytesIO:
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()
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
        if norm_key is None or norm_key not in ANNEX_META_BY_KEY:
            raise ValueError(f"Unknown annex key: {annex_key}")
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
            badge_text=None,
        )
        _apply_section_orientation(doc.sections[0], is_land)
        _render_annex_section(doc, norm_key, spec, ctx, base_url=base_url)
        from core.services import resolve_spec_signatories

        sigs = resolve_spec_signatories(spec)
        add_signatures_footer(
            doc,
            prepared_by=sigs["signature_prepared_by"],
            dept_name=dept_ar,
            faculty_name=fac_ar,
            reviewer_name=sigs["reviewer_name"],
            faculty_dean_name=sigs["faculty_dean_name"],
            approver_name=sigs["approver_name"],
            review_date=sigs["review_date"],
            approval_date=sigs["approval_date"],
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
            badge_text=None,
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
            _render_annex_section(doc, key_str, spec, ctx, base_url=base_url)

        from core.services import resolve_spec_signatories

        sigs = resolve_spec_signatories(spec)
        add_signatures_footer(
            doc,
            prepared_by=sigs["signature_prepared_by"],
            dept_name=dept_ar,
            faculty_name=fac_ar,
            reviewer_name=sigs["reviewer_name"],
            faculty_dean_name=sigs["faculty_dean_name"],
            approver_name=sigs["approver_name"],
            review_date=sigs["review_date"],
            approval_date=sigs["approval_date"],
        )

    finalize_docx_table_runs(doc)
    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out


def generate_program_annexes_docx(spec_id=None, annex_num=None, base_url: str = "http://127.0.0.1:8000"):
    """توليد ملف Word (.docx) للملحق المحدد (1..19 أو '-') أو لكافة الملاحق مجتمعة."""
    spec, program, ctx = _resolve_spec_and_context(spec_id=spec_id)
    annex_key = None
    if annex_num is not None:
        annex_key = _normalize_annex_key(annex_num)
        if annex_key is None:
            raise ValueError(f"Invalid annex_num: {annex_num}")
    return _build_single_or_combined_docx(spec, program, ctx, annex_key=annex_key, base_url=base_url)


def generate_program_annexes_zip(spec_id=None, base_url: str = "http://127.0.0.1:8000") -> io.BytesIO:
    """
    توليد حزمة مضغوطة (.zip) تحتوي جميع الملاحق كملفات Word (.docx) منفصلة ومرتبة
    ومبنية 100% من مدخلات النظام.
    """
    spec, program, ctx = _resolve_spec_and_context(spec_id=spec_id)
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for key_str, _title_ar, _title_en, filename, _is_land in ANNEX_CATALOG_META:
            docx_buf = _build_single_or_combined_docx(
                spec, program, ctx, annex_key=key_str, base_url=base_url
            )
            zf.writestr(filename, docx_buf.getvalue())
    zip_buffer.seek(0)
    return zip_buffer
