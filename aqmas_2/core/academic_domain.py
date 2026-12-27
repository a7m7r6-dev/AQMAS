"""
وحدة الثوابت والتصنيفات وقواعد الأعمال المشتركة بين تطبيقات AQMAS (`core/academic_domain.py`):
توحّد تعريفات المقررات، حساب الساعات المعتمدة، قواعد الترميز، تصنيفات المرافق والتقييم،
ودوال تحليل النصوص دون تكرار بين `core` و`academic_structure` و`program_specs`.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import re

from django.db import models

from core.models import ApprovalStatus


CANONICAL_PROGRAM_SPEC_STATUSES = (
    ApprovalStatus.DRAFT,
    ApprovalStatus.SUBMITTED_TO_HOD,
    ApprovalStatus.RETURNED_BY_HOD,
    ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
    ApprovalStatus.RETURNED_BY_QA_OFFICER,
    ApprovalStatus.APPROVED,
    ApprovalStatus.ARCHIVED,
)


class CourseTypeChoices(models.TextChoices):
    MANDATORY = "mandatory", "إجباري"
    ELECTIVE = "elective", "اختياري"


class CourseSourceChoices(models.TextChoices):
    UNIVERSITY = "university", "جامعة"
    FACULTY = "faculty", "كلية"
    DEPARTMENT = "department", "قسم"
    PROGRAM = "program", "برنامج"


class CourseNatureChoices(models.TextChoices):
    COURSE = "course", "مقرر"
    TRAINING = "training", "تدريب"
    PROJECT = "project", "مشروع"


class ElectiveModeChoices(models.TextChoices):
    NOT_ELECTIVE = "not_elective", "ليس اختياري"
    PLAN_SLOT = "plan_slot", "اختياري يظهر في الخطة الدراسية"
    ELECTIVE_OPTION = "elective_option", "أحد خيارات المقرر الاختياري"


class FacilityTypeChoices(models.TextChoices):
    # ━━━ معامل ومختبرات وورش ━━━
    PROGRAMMING_LAB = "معمل", "معمل / مختبر (Lab)"
    NETWORKS_LAB = "معمل شبكات", "معمل شبكات (Networks Lab)"
    COMPUTING_LAB = "معمل حاسوب", "معمل حاسوب (Computing Lab)"
    ELECTRONICS_LAB = "معمل إلكترونيات", "معمل إلكترونيات (Electronics Lab)"
    IOT_LAB = "معمل إنترنت الأشياء", "معمل إنترنت الأشياء (IoT Lab)"
    SECURITY_LAB = "معمل أمن معلومات", "معمل أمن معلومات (Security Lab)"
    AI_LAB = "معمل ذكاء اصطناعي", "معمل ذكاء اصطناعي (AI Lab)"
    WORKSHOP = "ورشة عمل", "ورشة عمل (Workshop)"
    CLINIC = "عيادة", "عيادة / مختبر سريري (Clinic / Clinical Lab)"
    # ━━━ قاعات ━━━
    CLASSROOM = "قاعة دراسية", "قاعة دراسية (Classroom)"
    SMART_CLASSROOM = "قاعة ذكية", "قاعة ذكية (Smart Classroom)"
    LECTURE_HALL = "قاعة محاضرات", "قاعة محاضرات (Lecture Hall)"
    SEMINAR_ROOM = "قاعة ندوات", "قاعة ندوات (Seminar Room)"
    # ━━━ مصادر تعلم وتجهيزات ومرافق ━━━
    LEARNING_RESOURCES = "مصادر تعلم", "مصادر تعلم (Learning Resources)"
    EQUIPMENT_AND_TOOLS = "تجهيزات وأدوات", "تجهيزات وأدوات (Equipment & Tools)"
    E_LIBRARY = "مكتبة إلكترونية", "مكتبة إلكترونية (E-Library)"
    LIBRARY = "مكتبة", "مكتبة (Library)"
    TRAINING_CENTER = "مركز تدريب", "مركز تدريب (Training Center)"
    SERVER_ROOM = "غرفة خوادم", "غرفة خوادم (Server Room)"
    MEDIA_CENTER = "مركز وسائط", "مركز وسائط (Media Center)"
    # ━━━ أخرى ━━━
    OTHER = "أخرى", "أخرى (Other)"


class AssessmentTargetChoices(models.TextChoices):
    DEAN_AND_PROFESSORS = (
        "Dean and Professors",
        "العميد وأعضاء هيئة التدريس (Dean & Professors)",
    )
    LABOR_MARKET_REPS = (
        "Representatives of the labor market",
        "ممثلو سوق العمل (Labor Market Reps)",
    )
    GRADUATES = "Graduates", "الخريجون (Graduates)"
    LAST_LEVEL_STUDENTS = (
        "Last level Students",
        "طلبة المستوى الأخير (Last Level Students)",
    )
    QA_CENTER_AND_DEPT = (
        "Quality Assurance Center and Academic Department",
        "مركز ضمان الجودة والقسم الأكاديمي (QA Center & Academic Department)",
    )
    ACADEMIC_STAFF = (
        "Academic Staff",
        "أعضاء هيئة التدريس (Academic Staff)",
    )
    EMPLOYERS = (
        "Employers and Stakeholders",
        "أرباب العمل وأصحاب المصلحة (Employers & Stakeholders)",
    )
    OTHER = (
        "Other Stakeholders",
        "جهات مقيمة أخرى (Other Stakeholders)",
    )


class AssessmentSampleChoices(models.TextChoices):
    ALL = "All", "الكل (All)"
    FIVE = "5", "5"
    TEN = "10", "10"
    FIFTEEN = "15", "15"
    TWENTY = "20", "20"
    TWENTY_FIVE = "25", "25"
    THIRTY = "30", "30"
    FIFTY = "50", "50"
    NOT_SPECIFIED = "—", "غير محدد (—)"
    RANDOM_SAMPLE = "Random Sample", "عينة عشوائية (Random Sample)"
    REPRESENTATIVE = (
        "Representative Sample",
        "عينة ممثلة (Representative Sample)",
    )


def compute_course_credit_hours(
    lecture_hours: int | None = 0,
    practical_hours: int | None = 0,
    tutorial_hours: int | None = 0,
    training_hours: int | None = 0,
) -> Decimal:
    """حساب الساعات المعتمدة تلقائياً: نظري + عملي/2 + تمارين/2 + تدريب/3."""
    lec = Decimal(lecture_hours or 0)
    prac = Decimal(practical_hours or 0) / Decimal(2)
    tut = Decimal(tutorial_hours or 0) / Decimal(2)
    trn = Decimal(training_hours or 0) / Decimal(3)
    total = lec + prac + tut + trn
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_credit_hours_display(val: Decimal | float | int | None) -> str:
    """تنسيق الساعات المعتمدة بدون أصفار عشرية زائدة."""
    normalized = Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def sanitize_course_prefix(raw_prefix: str | None) -> str:
    """تنظيف بادئة رمز المقرر لتقبل حروفاً إنجليزية مرنة (1–6 أحرف كبيرة)."""
    return re.sub(r"[^A-Za-z]", "", (raw_prefix or "").strip()).upper()[:6]


def infer_default_course_prefix(
    english_name: str | None = "",
    arabic_name: str | None = "",
    fallback_code: str | None = "IT",
) -> str:
    """استنتاج بادئة رمز المقرر تلقائياً من اسمه الإنجليزي أو العربي."""
    src = (english_name or "").strip()
    clean_letters = [c.upper() for c in src if c.isascii() and c.isalpha()]
    if len(clean_letters) >= 2:
        return "".join(clean_letters[:2])
    if len(clean_letters) == 1:
        return clean_letters[0] + "X"
    ar = (arabic_name or "").strip()
    if "إنجليز" in ar or "انجليز" in ar:
        return "EN"
    if "عرب" in ar:
        return "AR"
    if "رياض" in ar:
        return "MAT"
    if "إسلام" in ar or "اسلام" in ar:
        return "IS"
    if "إدار" in ar or "ادار" in ar:
        return "MAN"
    if "حاسوب" in ar:
        return "CS"
    fb_letters = [c.upper() for c in (fallback_code or "") if c.isascii() and c.isalpha()]
    return "".join(fb_letters[:2]) if len(fb_letters) >= 2 else "IT"


def extract_course_code_prefix(
    course_code: str | None,
    default_prefix: str,
) -> str:
    """استخراج البادئة الحرفية من رمز المقرر الحالي أو إرجاع البادئة الافتراضية."""
    raw = (course_code or "").strip()
    m = re.match(r"^([A-Za-z]{1,6})", raw)
    if m:
        return m.group(1).upper()
    return default_prefix


def build_course_numeric_suffix(
    level_number: int | None,
    semester_number: int | None,
    theme_code: str | int | None,
    order_in_domain: int | None,
    *,
    is_plan_elective_slot: bool = False,
) -> str:
    """الجزء الرقمي القياسي لرمز المقرر: [المستوى][الفصل][المجال أو 0 أو E][الترتيب]."""
    lvl = str(level_number or 1)
    term = str(semester_number or 1)
    if is_plan_elective_slot:
        dom = "E"
    elif theme_code is not None and str(theme_code) != "":
        dom = str(theme_code)
    else:
        dom = "0"
    ord_num = str(order_in_domain or 1)
    return f"{lvl}{term}{dom}{ord_num}"


def split_lines_or_list(val, sep: str = "\n") -> list[str]:
    """تحويل نص متعدد الأسطر أو قائمة إلى قائمة نصوص نظيفة."""
    if not val:
        return []
    if isinstance(val, (list, tuple)):
        return [str(v).strip() for v in val if str(v).strip()]
    text = str(val).strip()
    if sep in text:
        return [line.strip() for line in text.split(sep) if line.strip()]
    return [text] if text else []


def parse_promising_jobs(raw_text: str | None) -> list[dict[str, str]]:
    """تحليل نص الوظائف الواعدة للخريجين إلى قائمة قواميس [{"title": ..., "description": ...}]."""
    items: list[dict[str, str]] = []
    if not raw_text:
        return items
    for raw in str(raw_text).splitlines():
        line = re.sub(r"^[\s•●▪▫◦\-–—\*]+", "", raw.strip()).strip()
        line = re.sub(r"^\(?\d+[\.\)\-–:]\s*", "", line).strip()
        if not line:
            continue
        if ":" in line:
            title, desc = line.split(":", 1)
        elif " - " in line:
            title, desc = line.split(" - ", 1)
        else:
            title, desc = line, ""
        title_clean = title.strip()[:150]
        if title_clean:
            items.append({"title": title_clean, "description": desc.strip()})
    return items


def validate_grading_scale_entries(
    entries: list[tuple[str, Decimal | float | int, Decimal | float | int, bool]],
    passing_grade: Decimal | float | int | None = None,
) -> tuple[list[str], list[str]]:
    """
    التحقق الأكاديمي من بنود سلم التقديرات:
    - errors: min > max، تداخل نطاقين، أو تعارض مع passing_grade المحددة للبرنامج.
    - warnings: فجوات رقمية > 1 بين النطاقات أو عدم تغطية الحد الأعلى 100 أو الأدنى 0.
    """
    errors: list[str] = []
    warnings: list[str] = []
    normalized: list[tuple[str, float, float, bool]] = []

    for label, min_s, max_s, is_pass in entries:
        if min_s is None or max_s is None:
            continue
        f_min = float(min_s)
        f_max = float(max_s)
        lbl = str(label or "بند")
        if f_min > f_max:
            errors.append(
                f"بند التقدير ({lbl}): الحد الأدنى ({f_min:g}) أكبر من الحد الأعلى ({f_max:g})."
            )
            continue
        normalized.append((lbl, f_min, f_max, bool(is_pass)))

    if not normalized:
        return errors, warnings

    sorted_rows = sorted(normalized, key=lambda x: (x[1], x[2]))
    for idx in range(len(sorted_rows) - 1):
        lbl_a, min_a, max_a, _pass_a = sorted_rows[idx]
        lbl_b, min_b, max_b, _pass_b = sorted_rows[idx + 1]
        if min_b <= max_a + 1e-6:
            errors.append(
                f"تداخل رقمي في سلم التقديرات بين ({lbl_a}: {min_a:g}–{max_a:g}) "
                f"و({lbl_b}: {min_b:g}–{max_b:g})."
            )
        elif (min_b - max_a) > 1.0001:
            warnings.append(
                f"فجوة رقمية في سلم التقديرات بين ({lbl_a} حتى {max_a:g}) "
                f"و({lbl_b} من {min_b:g})."
            )

    if len(sorted_rows) >= 2:
        if sorted_rows[0][1] > 0:
            warnings.append(
                f"سلم التقديرات يبدأ من ({sorted_rows[0][1]:g}%) بدلاً من (0%)."
            )
        if sorted_rows[-1][2] < 100:
            warnings.append(
                f"سلم التقديرات ينتهي عند ({sorted_rows[-1][2]:g}%) ولا يصل إلى (100%)."
            )

    if passing_grade is not None:
        pg = float(passing_grade)
        passing_rows = [r for r in sorted_rows if r[3]]
        failing_rows = [r for r in sorted_rows if not r[3]]
        if passing_rows:
            min_pass_score = min(r[1] for r in passing_rows)
            if abs(min_pass_score - pg) > 0.01:
                errors.append(
                    f"أدنى درجة نجاح في سلم التقديرات ({min_pass_score:g}%) لا تطابق "
                    f"درجة النجاح الصغرى المحددة في هوية البرنامج ({pg:g}%)."
                )
        for lbl_f, _min_f, max_f, _ in failing_rows:
            if max_f >= pg:
                errors.append(
                    f"بند الرسوب ({lbl_f}: حتى {max_f:g}%) يتجاوز أو يساوي درجة النجاح الصغرى ({pg:g}%)."
                )

    return errors, warnings


def validate_course_prerequisites_graph(courses) -> list[str]:
    """
    فحص سلامة شجرة المتطلبات السابقة والمتزامنة للمقررات:
    1. منع الارتباط الذاتي والحلقات الدائرية (DFS Cycle Detection).
    2. المتطلب السابق يجب أن يسبق المقرر في المستوى/الفصل.
    3. المتطلب المصاحب لا يتأخر عن مستوى/فصل المقرر.
    4. المقرر الإجباري لا يعتمد على خيار اختياري (ELECTIVE_OPTION) كمتطلب سابق.
    """
    errors: list[str] = []
    by_pk = {getattr(c, "pk", None): c for c in courses if getattr(c, "pk", None) is not None}

    def _course_label(c) -> str:
        code = (getattr(c, "course_code", "") or "").strip()
        name = (
            getattr(c, "final_course_name", None)
            or getattr(c, "arabic_name", None)
            or getattr(c, "english_name", "")
            or f"#{getattr(c, 'pk', '')}"
        )
        return f"{code} — {name}".strip(" —")

    def _term_pos(c) -> tuple[int, int]:
        return (int(getattr(c, "level_number", 1) or 1), int(getattr(c, "semester_number", 1) or 1))

    adj: dict[int, list[int]] = {}
    for c in courses:
        cpk = getattr(c, "pk", None)
        pre = getattr(c, "pre_request", None)
        co = getattr(c, "course_request", None)
        c_lbl = _course_label(c)
        c_pos = _term_pos(c)
        c_emode = getattr(c, "elective_mode", ElectiveModeChoices.NOT_ELECTIVE)
        c_type = getattr(c, "course_type", CourseTypeChoices.MANDATORY)
        is_mandatory_plan = (
            c_emode == ElectiveModeChoices.NOT_ELECTIVE
            and c_type == CourseTypeChoices.MANDATORY
        )

        if pre is not None:
            if cpk is not None and getattr(pre, "pk", None) == cpk:
                errors.append(f"المقرر ({c_lbl}) لا يمكن أن يكون متطلباً سابقاً لنفسه.")
            else:
                if cpk is not None and getattr(pre, "pk", None) is not None:
                    adj.setdefault(cpk, []).append(pre.pk)
                if _term_pos(pre) >= c_pos:
                    errors.append(
                        f"المقرر ({c_lbl}) في (م{c_pos[0]}-ف{c_pos[1]}) يعتمد على متطلب سابق "
                        f"({_course_label(pre)}) في مستوى/فصل غير سابق (م{_term_pos(pre)[0]}-ف{_term_pos(pre)[1]})."
                    )
                if (
                    is_mandatory_plan
                    and getattr(pre, "elective_mode", "") == ElectiveModeChoices.ELECTIVE_OPTION
                ):
                    errors.append(
                        f"المقرر الإجباري ({c_lbl}) لا يجوز أن يعتمد على خيار اختياري فرعي "
                        f"({_course_label(pre)}) كمتطلب سابق."
                    )

        if co is not None:
            if cpk is not None and getattr(co, "pk", None) == cpk:
                errors.append(f"المقرر ({c_lbl}) لا يمكن أن يكون متطلباً مصاحباً لنفسه.")
            else:
                if cpk is not None and getattr(co, "pk", None) is not None:
                    adj.setdefault(cpk, []).append(co.pk)
                if _term_pos(co) > c_pos:
                    errors.append(
                        f"المقرر ({c_lbl}) في (م{c_pos[0]}-ف{c_pos[1]}) مرتبط بمتطلب مصاحب "
                        f"({_course_label(co)}) يقع في مستوى/فصل لاحق (م{_term_pos(co)[0]}-ف{_term_pos(co)[1]})."
                    )

    # كشف الحلقات الدائرية عبر DFS (0=unvisited, 1=visiting, 2=done)
    state: dict[int, int] = {}
    reported_cycles: set[frozenset[int]] = set()

    def _dfs(node: int, path: list[int]):
        state[node] = 1
        for nxt in adj.get(node, []):
            if nxt not in by_pk:
                continue
            if state.get(nxt, 0) == 1:
                cycle_start = path.index(nxt) if nxt in path else 0
                cyc_nodes = path[cycle_start:]
                cyc_key = frozenset(cyc_nodes)
                if cyc_key not in reported_cycles:
                    reported_cycles.add(cyc_key)
                    chain = " ← ".join(_course_label(by_pk[nid]) for nid in cyc_nodes + [nxt])
                    errors.append(f"توجد حلقة دائرية في المتطلبات بين المقررات: {chain}.")
            elif state.get(nxt, 0) == 0:
                _dfs(nxt, path + [nxt])
        state[node] = 2

    for cpk in by_pk:
        if state.get(cpk, 0) == 0:
            _dfs(cpk, [cpk])

    return errors


def validate_elective_slot_credits(courses) -> list[str]:
    """التحقق من تطابق الساعات المعتمدة لكل خيار اختياري مع خانته الأب في الخطة (PLAN_SLOT)."""
    errors: list[str] = []
    for c in courses:
        if getattr(c, "elective_mode", "") != ElectiveModeChoices.ELECTIVE_OPTION:
            continue
        parent = getattr(c, "parent_elective_course", None)
        if parent is None:
            continue
        opt_ch = Decimal(str(getattr(c, "credit_hours", None) or 0))
        slot_ch = Decimal(str(getattr(parent, "credit_hours", None) or 0))
        if opt_ch != slot_ch:
            opt_lbl = f"{getattr(c, 'course_code', '')} — {getattr(c, 'final_course_name', None) or getattr(c, 'arabic_name', '')}".strip(" —")
            slot_lbl = f"{getattr(parent, 'course_code', '')} — {getattr(parent, 'final_course_name', None) or getattr(parent, 'arabic_name', '')}".strip(" —")
            errors.append(
                f"تعارض ساعات الاختياري: الخيار ({opt_lbl}) بساعات ({format_credit_hours_display(opt_ch)}) "
                f"لا يطابق ساعات خانته في الخطة ({slot_lbl}: {format_credit_hours_display(slot_ch)})."
            )
    return errors
