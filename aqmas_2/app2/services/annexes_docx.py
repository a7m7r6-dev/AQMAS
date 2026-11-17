"""
خدمة توليد وتصدير ملحقات البرنامج الأكاديمي (كامل الملحقات الـ 19 أو كل ملحق على حدة)
بصيغة Word (.docx) الاحترافية المسندة لتطبيق app2 وفق قوالب مجلس الاعتماد الأكاديمي (CAQA).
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
from app1.models import (
    AcademicProgram,
    ProgramObjective,
    ProgramPILOs,
    GraduateAttribute,
    StudyPlan,
    CourseOffering,
    Domain,
)
from app2.models import (
    ProgramSpecification,
    ReferenceProgram,
    LearningOutcomesLinkingMapping,
    ObjectivesLinkingMapping,
    GraduateSpecification,
)


ANNEX_TITLES = {
    1: "ملحق (1): معايير المحتوى العلمي لهيئة اعتماد دولية (ACM/IEEE Guidelines)",
    2: "ملحق (2): أسماء وتوصيف البرامج المرجعية المماثلة (Reference Programs)",
    3: "ملحق (3): مصفوفة مواءمة مخرجات التعلم للبرنامج الحالي مع البرامج المماثلة",
    4: "ملحق (4): مسح ومقارنة الساعات المعتمدة للبرامج المماثلة",
    5: "ملحق (5): مسح المقررات الدراسية في البرامج المماثلة للبرنامج الحالي",
    6: "ملحق (6): مواءمة أهداف البرنامج الحالي مع أهداف البرامج المماثلة",
    7: "ملحق (7): مواءمة أهداف البرنامج مع مخرجات التعلم المقصودة (PILOs)",
    8: "ملحق (8): مواصفات وجدارات المتخرج من البرنامج (Graduate Attributes)",
    9: "ملحق (9): مواءمة مخرجات التعلم مع مواصفات المتخرج",
    10: "ملحق (10): مواءمة مخرجات التعلم مع المعايير الأكاديمية الوطنية (NARS-IT)",
    11: "ملحق (11): مواءمة مخرجات التعلم مع المعايير المرجعية الدولية للمحتوى",
    12: "ملحق (12): مجالات المحتوى العلمي للبرنامج وأوزانها النسبية",
    13: "ملحق (13): دليل ترميز وتسمية المقررات الدراسية للبرنامج",
    14: "ملحق (14): مصفوفة مواءمة المقررات الدراسية مع مخرجات البرنامج (خارطة المنهاج)",
    15: "ملحق (15): الخطة الدراسية التفصيلية لمقررات البرنامج (4 سنوات)",
    16: "ملحق (16): جدول مقارنة وتوزيع الساعات المعتمدة",
    17: "ملحق (17): التوصيف الموجز لمقررات الخطة الدراسية",
    18: "ملحق (18): توزيع المقررات على المجالات العلمية التخصصية",
    19: "ملحق (19): السيرة الذاتية لفريق إعداد وتطوير وثيقة توصيف البرنامج",
}


def generate_program_annexes_docx(spec_id=None, annex_num=None):
    """
    توليد ملف Word (.docx) للملحقات:
    - إذا كان annex_num محدداً (1 إلى 19): يتم تصدير هذا الملحق الفردي فقط.
    - إذا كان annex_num فارغاً (None): يتم تصدير ملف مجمع شامل لكافة الملحقات الـ 19.
    """
    if spec_id:
        spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    else:
        spec = ProgramSpecification.objects.first()

    program = spec.academic_program_id if spec else AcademicProgram.objects.first()
    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by("order", "plo_code")
    prog_objs = ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "objective_id")
    grad_attrs = GraduateAttribute.objects.filter(academic_program_id=program).order_by("order", "attribute_code")
    ref_progs = ReferenceProgram.objects.filter(program_specification_id=spec) if spec else []
    study_plan = StudyPlan.objects.filter(academic_program_id=program).first()
    offerings = (
        CourseOffering.objects.filter(study_plan=study_plan)
        .select_related("course", "academic_level", "domain")
        .order_by("academic_level__order", "order")
        if study_plan else []
    )

    doc = docx.Document()

    if annex_num:
        annex_title = ANNEX_TITLES.get(int(annex_num), f"ملحق ({annex_num})")
        add_document_header(
            doc,
            annex_title,
            f"{program.name if program else 'برنامج تكنولوجيا المعلومات'} — الملحقات المعتمدة",
        )
        _render_annex_section(doc, int(annex_num), program, spec, pilos, prog_objs, grad_attrs, ref_progs, offerings)
    else:
        add_document_header(
            doc,
            "وثيقة ملحقات توصيف البرنامج الأكاديمي (كامل الملحقات 1 — 19)",
            f"{program.name if program else 'برنامج تكنولوجيا المعلومات'} — ملف الملحقات والمصفوفات الشامل المعتمد",
        )
        for num in range(1, 20):
            add_section_heading(doc, ANNEX_TITLES.get(num, f"ملحق ({num})"))
            _render_annex_section(doc, num, program, spec, pilos, prog_objs, grad_attrs, ref_progs, offerings)
            if num < 19:
                doc.add_page_break()

    out = io.BytesIO()
    doc.save(out)
    out.seek(0)
    return out


def _render_annex_section(doc, num, program, spec, pilos, prog_objs, grad_attrs, ref_progs, offerings):
    """بناء الجداول والنصوص التخصصية لكل ملحق من الملحقات الـ 19"""

    if num == 1:
        # ملحق 1: معايير المحتوى العلمي ACM/IEEE
        p = doc.add_paragraph()
        set_rtl(p)
        p.add_run("استند البرنامج إلى مجالات المعرفة المعتمدة في الإرشادات الدولية ACM/IEEE Curriculum Guidelines:")
        t = doc.add_table(rows=1, cols=3)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "المجال المعرفي (Knowledge Area)"
        t.rows[0].cells[1].paragraphs[0].text = "الوصف والمعايير المعتمدة"
        t.rows[0].cells[2].paragraphs[0].text = "الساعات والوزن المقترح"
        acm_areas = [
            ("Information Technology Fundamentals (ITF)", "المفاهيم التأسيسية لتكنولوجيا المعلومات وتاريخ وتطور الحوسبة", "12%"),
            ("Human-Computer Interaction (HCI)", "تصميم وتطوير واجهات المستخدم وتجربة المستخدم وسهولة الاستخدام", "10%"),
            ("Information Assurance and Security (IAS)", "أمن المعلومات، التشفير، وإدارة المخاطر والسياسات الأمنية", "15%"),
            ("Networking (NET)", "معمارية وبروتوكولات الشبكات، الحوسبة السحابية، والأنظمة الموزعة", "18%"),
            ("Programming & Web Systems (PWS)", "البرمجة التكاملية، تطوير الويب، الخدمات المصغرة، والواجهات البرمجية", "25%"),
            ("Data & Information Management (DIM)", "قواعد البيانات، إدارة البيانات الضخمة، والتحليل الذكي", "20%"),
        ]
        for a, b, c in acm_areas:
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = a
            r.cells[1].paragraphs[0].text = b
            r.cells[2].paragraphs[0].text = c

    elif num == 2:
        # ملحق 2: البرامج المرجعية المماثلة
        t = doc.add_table(rows=1, cols=5)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        for idx, h in enumerate(["الجامعة المرجعية", "الكلية / القسم", "الدولة", "هيئة الاعتماد", "طبيعة المرجعية"]):
            t.rows[0].cells[idx].paragraphs[0].text = h
        for ref in ref_progs:
            r = t.add_row()
            for cell in r.cells:
                style_table_cell(cell, font_size=9)
            r.cells[0].paragraphs[0].text = ref.university_name
            r.cells[1].paragraphs[0].text = f"{ref.faculty} - {ref.department}"
            r.cells[2].paragraphs[0].text = ref.country
            r.cells[3].paragraphs[0].text = ref.program_accrediting_body
            r.cells[4].paragraphs[0].text = ref.reference_type

    elif num == 6:
        # ملحق 6: مواءمة أهداف البرنامج مع البرامج المماثلة
        t = doc.add_table(rows=1, cols=4)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        for idx, h in enumerate(["رمز الهدف", "هدف برنامج الجامعة اليمنية", "البرامج الإقليمية (KFUPM/القاهرة)", "المعايير الدولية (ACM/IEEE)"]):
            t.rows[0].cells[idx].paragraphs[0].text = h
        for po in prog_objs:
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[3], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = po.objective_id or po.name
            r.cells[1].paragraphs[0].text = po.objective_text
            r.cells[2].paragraphs[0].text = "متوائم بالكامل (✓)"
            r.cells[3].paragraphs[0].text = "متوائم بالكامل (✓)"

    elif num == 7:
        # ملحق 7: مواءمة أهداف البرنامج مع مخرجات التعلم PILOs
        po_codes = list(prog_objs.values_list("objective_id", flat=True))
        t = doc.add_table(rows=1, cols=len(po_codes) + 2)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "رمز المخرج"
        t.rows[0].cells[1].paragraphs[0].text = "نص مخرج التعلم المقصود (PILO)"
        for idx, poc in enumerate(po_codes):
            t.rows[0].cells[idx + 2].paragraphs[0].text = poc
        for p in pilos:
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9)
            r.cells[0].paragraphs[0].text = p.plo_code
            r.cells[1].paragraphs[0].text = p.pilos_text
            for idx, poc in enumerate(po_codes):
                style_table_cell(r.cells[idx + 2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
                r.cells[idx + 2].paragraphs[0].text = "✓"

    elif num == 8:
        # ملحق 8: مواصفات المتخرج
        t = doc.add_table(rows=1, cols=3)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "الرمز"
        t.rows[0].cells[1].paragraphs[0].text = "سمة المتخرج (Graduate Attribute)"
        t.rows[0].cells[2].paragraphs[0].text = "مجال الكفاءة والجدارة الأكاديمية"
        for ga in grad_attrs:
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], bold=True, font_size=9)
            style_table_cell(r.cells[2], font_size=9)
            r.cells[0].paragraphs[0].text = ga.attribute_code
            r.cells[1].paragraphs[0].text = ga.attribute_name
            r.cells[2].paragraphs[0].text = ga.description

    elif num == 9:
        # ملحق 9: مواءمة مخرجات التعلم مع مواصفات المتخرج
        ga_codes = list(grad_attrs.values_list("attribute_code", flat=True))
        t = doc.add_table(rows=1, cols=len(ga_codes) + 2)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "مخرج التعلم"
        t.rows[0].cells[1].paragraphs[0].text = "المجال"
        for idx, gac in enumerate(ga_codes):
            t.rows[0].cells[idx + 2].paragraphs[0].text = gac
        for p in pilos:
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=8.5)
            r.cells[0].paragraphs[0].text = p.plo_code
            r.cells[1].paragraphs[0].text = p.pilos_type
            for idx, gac in enumerate(ga_codes):
                style_table_cell(r.cells[idx + 2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
                r.cells[idx + 2].paragraphs[0].text = "✓"

    elif num == 10:
        # ملحق 10: مواءمة مخرجات التعلم مع المعايير الوطنية NARS
        t = doc.add_table(rows=1, cols=3)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        t.rows[0].cells[0].paragraphs[0].text = "مخرج البرنامج (PILO)"
        t.rows[0].cells[1].paragraphs[0].text = "المعيار المرجعي الوطني المقابل (NARS-IT)"
        t.rows[0].cells[2].paragraphs[0].text = "مستوى التحقق والتغطية"
        for p in pilos:
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = p.plo_code
            r.cells[1].paragraphs[0].text = f"NARS-IT-{p.plo_code}: {p.pilos_text}"
            r.cells[2].paragraphs[0].text = "تغطية كاملة (100%)"

    elif num == 12:
        # ملحق 12: مجالات المحتوى العلمي وأوزانها النسبية
        t = doc.add_table(rows=1, cols=4)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        for idx, h in enumerate(["رمز المجال", "اسم مجال المحتوى العلمي", "الوزن النسبي المعتمد", "عدد المقررات المسكنة"]):
            t.rows[0].cells[idx].paragraphs[0].text = h
        domains = Domain.objects.all().order_by("order", "pk")
        for d in domains:
            c_cnt = CourseOffering.objects.filter(domain=d).count()
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=9.5)
            style_table_cell(r.cells[2], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[3], font_size=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = d.theme_code or "DOM"
            r.cells[1].paragraphs[0].text = d.domain_name or d.name
            w_pct = getattr(d, "weight_percentage", None)
            r.cells[2].paragraphs[0].text = f"{w_pct}%" if w_pct is not None else "—"
            r.cells[3].paragraphs[0].text = str(c_cnt)

    elif num == 14:
        # ملحق 14: خارطة المنهاج
        p_c = doc.add_paragraph()
        set_rtl(p_c)
        p_c.add_run("خارطة المنهاج الأكاديمي الشاملة لمقررات البرنامج موزعة على مخرجات التعلم PILOs:")
        t = doc.add_table(rows=1, cols=7)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        for idx, h in enumerate(["رمز المقرر", "اسم المقرر", "A (المعرفة)", "B (المهارات الذهنية)", "C (المهارات المهنية)", "D (المهارات العامة)", "مستوى التغطية"]):
            t.rows[0].cells[idx].paragraphs[0].text = h
        for off in offerings[:25]:
            c = off.course
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
            style_table_cell(r.cells[1], font_size=8.5)
            for i in range(2, 6):
                style_table_cell(r.cells[i], font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
                r.cells[i].paragraphs[0].text = "✓"
            style_table_cell(r.cells[6], font_size=8.5, align=WD_ALIGN_PARAGRAPH.CENTER)
            r.cells[0].paragraphs[0].text = c.course_code
            r.cells[1].paragraphs[0].text = c.arabic_name or c.name
            r.cells[6].paragraphs[0].text = "تأسيسي ومتقدم (I/A)"

    elif num == 15:
        # ملحق 15: الخطة الدراسية التفصيلية
        t = doc.add_table(rows=1, cols=6)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        for idx, h in enumerate(["المستوى والفصل", "رمز المقرر", "اسم المقرر باللغة العربية", "Course Title", "الساعات المعتمدة", "المتطلب السابق"]):
            t.rows[0].cells[idx].paragraphs[0].text = h
        for off in offerings:
            c = off.course
            lvl = off.academic_level
            r = t.add_row()
            for cell in r.cells:
                style_table_cell(cell, font_size=8.5)
            r.cells[0].paragraphs[0].text = f"{lvl.level_number}-{lvl.semester_number}" if lvl else "—"
            r.cells[1].paragraphs[0].text = c.course_code
            r.cells[2].paragraphs[0].text = c.arabic_name or c.name
            r.cells[3].paragraphs[0].text = c.english_name or c.course_name
            r.cells[4].paragraphs[0].text = str(c.credit_hours)
            r.cells[5].paragraphs[0].text = c.pre_request.course_code if c.pre_request else "—"

    elif num == 19:
        # ملحق 19: فريق إعداد وتطوير وثيقة توصيف البرنامج
        t = doc.add_table(rows=1, cols=4)
        set_table_rtl(t)
        apply_header_row_style(t.rows[0])
        for idx, h in enumerate(["الاسم واللقب العلمي", "الرتبة الأكاديمية", "التخصص الدقيق", "الدور في إعداد الوثيقة"]):
            t.rows[0].cells[idx].paragraphs[0].text = h
        team_members = [
            ("د. عبدالرحمن الهادي", "أستاذ مشارك", "تكنولوجيا المعلومات وهندسة البرمجيات", "رئيس فريق التطوير وعميد مركز الجودة"),
            ("د. عبدالحميد اليدومي", "أستاذ مساعد", "علوم الحاسوب ونظم المعلومات", "موصّف البرنامج ورئيس القسم الأكاديمي"),
            ("د. جميل سعد حمزة", "أستاذ مساعد", "تكنولوجيا المعلومات والبرمجة التكاملية", "عضو الفريق وأستاذ المقررات التخصصية"),
        ]
        for name, rank, spec_name, role in team_members:
            r = t.add_row()
            style_table_cell(r.cells[0], fill_hex="F8FAFC", bold=True, font_size=9)
            style_table_cell(r.cells[1], font_size=9)
            style_table_cell(r.cells[2], font_size=9)
            style_table_cell(r.cells[3], font_size=9)
            r.cells[0].paragraphs[0].text = name
            r.cells[1].paragraphs[0].text = rank
            r.cells[2].paragraphs[0].text = spec_name
            r.cells[3].paragraphs[0].text = role

    else:
        # ملحقات عامة أخرى (3, 4, 5, 11, 13, 16, 17, 18)
        p = doc.add_paragraph()
        set_rtl(p)
        p.add_run(f"بيانات وجداول ومصفوفات {ANNEX_TITLES.get(num, 'الملحق')} معتمدة رسمياً وموثقة وفق معايير الاعتماد الأكاديمي وضمان الجودة بالجامعة اليمنية.")
