"""
الخدمات البرمجية وحساب جدول مواصفات نموذج الاختبار (APP4 - assessments):
- استخدام مخرجات تعلم المقرر الحقيقية من APP3 (مثل A1, B1, B2, C1, C2, D1)
- أوزان المجالات المعتمدة وفق توجيه الدكتور: A=1, B=2, C=3, D=2
- التدوير لأقرب رقم صحيح لعدد الأسئلة والدرجة مع ضمان تطابق المجاميع 100%
"""

from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction

from academic_structure.models import ProgramPILOs
from assessments.models import (
    ExamModel,
    ExamStudent,
    Question,
    QuestionEstimation,
    StudentQuestionMark,
)
from course_specs.models import CourseOutcomes


# الأوزان المعتمدة لمجالات مخرجات التعلم وفق توجيه الدكتور: A=1, B=2, C=3, D=2
CILO_DOMAIN_WEIGHTS = {
    ProgramPILOs.PILOsType.A: Decimal("1"),
    ProgramPILOs.PILOsType.B: Decimal("2"),
    ProgramPILOs.PILOsType.C: Decimal("3"),
    ProgramPILOs.PILOsType.D: Decimal("2"),
}

DOMAIN_SHORT_LABELS = {
    "A": "المعرفة والفهم",
    "B": "المهارات الذهنية",
    "C": "المهارات المهنية والعملية",
    "D": "المهارات العامة",
}

CILO_DOMAIN_DESCRIPTIONS = {
    "A": "المعرفة والفهم (وزن 1)",
    "B": "المهارات الذهنية (وزن 2)",
    "C": "المهارات المهنية والعملية (وزن 3)",
    "D": "المهارات العامة (وزن 2)",
}

CILO_PHRASING_GUIDES: dict[str, dict[str, str]] = {
    "A": {
        "title": "صياغة معرفية (استرجاع وفهم)",
        "guidance": "ركّز على المفاهيم والحقائق والتعريفات؛ صِغ السؤال بأفعال مثل: عرّف، اذكر، عدّد، وضّح، اشرح، بيّن.",
    },
    "B": {
        "title": "صياغة تحليلية (تفكير واستنتاج)",
        "guidance": "ركّز على التحليل والمقارنة والتعليل وحل المشكلات منطقياً؛ صِغ السؤال بأفعال مثل: حلّل، قارن، علّل، استنتج، ناقش، فسّر.",
    },
    "C": {
        "title": "صياغة تطبيقية (مهارة وتنفيذ عملي)",
        "guidance": "ركّز على التطبيق العملي والتنفيذ والتصميم وحساب الحالات؛ صِغ السؤال بأفعال مثل: طبّق، صمّم، نفّذ، احسب، برمج، حل مسألة.",
    },
    "D": {
        "title": "صياغة عامة (تواصل وتقييم واتخاذ قرار)",
        "guidance": "ركّز على التلخيص والتقييم والعرض والالتزام المهني؛ صِغ السؤال بأفعال مثل: لخّص، قيّم، اقترح خطة، برّر القرار.",
    },
}

LINK_TYPE_LABELS_AR: dict[str, str] = {
    "introductory": "تمهيدي (Introductory)",
    "intermediate": "متوسط (Intermediate)",
    "advanced": "متقدم (Advanced)",
}


def get_cilo_phrasing_guide(cilo_domain: str | None) -> dict[str, str]:
    """إرجاع إرشادات صياغة السؤال المناسبة لمجال مخرج التعلم (A/B/C/D)."""
    code = (cilo_domain or "A").strip().upper()[:1]
    return CILO_PHRASING_GUIDES.get(
        code,
        {
            "title": "إرشاد صياغة السؤال",
            "guidance": "صِغ السؤال بما يقيس نص المخرج بوضوح وضمن محاور الموضوع المحدد.",
        },
    )


def get_cilo_weight(cilo: CourseOutcomes) -> Decimal:
    """إرجاع وزن مخرج التعلم بناءً على مجاله (A=1, B=2, C=3, D=2)."""
    return CILO_DOMAIN_WEIGHTS.get(cilo.cilo_domain, Decimal("1"))


def get_method_cilos(exam_model: ExamModel) -> list[CourseOutcomes]:
    """
    إرجاع مخرجات تعلم المقرر المرتبطة بطريقة التقييم في APP3 (كلاس 07)؛
    وفي حال عدم ربط الطريقة بمخرجات بعد، يُرجع كامل مخرجات المقرر احتياطياً.
    """
    if exam_model.assessment_method_id:
        method_cilos = list(
            exam_model.assessment_method.activities_assessment_mapping.all().order_by(
                "cilo_domain", "order", "learning_outcome_code"
            )
        )
        if method_cilos:
            return method_cilos
    return list(
        CourseOutcomes.objects.filter(course_id=exam_model.course).order_by(
            "cilo_domain", "order", "learning_outcome_code"
        )
    )


def _quantize_2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def format_clean_number(val) -> str:
    """تنسيق الأرقام بنقطة عشرية قياسية، وإظهار الأعداد الصحيحة بدون (.00)."""
    if val is None:
        return "0"
    d = Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if d == d.to_integral_value():
        return str(int(d))
    return f"{d:.2f}"


def _round_cells_to_nearest_int(items: list[dict], raw_key: str, target_total: int, out_key: str):
    """
    تدوير القيم لأقرب عدد صحيح (ROUND_HALF_UP) مثل: 1.24 -> 1 و 2.88 -> 3،
    مع تسوية أي فارق ناتج عن التدوير على الخلايا الأقرب لحد النصف لضمان تطابق المجموع الكلي.
    """
    if not items:
        return
    one = Decimal("1")
    for c in items:
        c[out_key] = int(c[raw_key].quantize(one, rounding=ROUND_HALF_UP))

    current_sum = sum(c[out_key] for c in items)
    diff = target_total - current_sum
    if diff == 0:
        return

    if diff > 0:
        # نزيد +1 للخلايا التي دُوّرت للأسفل بأكبر كسر متبقٍ (raw - int)
        ordered = sorted(
            items,
            key=lambda c: (c[raw_key] - Decimal(c[out_key])),
            reverse=True,
        )
        for i in range(diff):
            ordered[i % len(ordered)][out_key] += 1
    else:
        # ننقص -1 من الخلايا (> 0) التي دُوّرت للأعلى بأكبر زيادة (int - raw)
        remaining = abs(diff)
        ordered = sorted(
            [c for c in items if c[out_key] > 0],
            key=lambda c: (Decimal(c[out_key]) - c[raw_key]),
            reverse=True,
        )
        idx = 0
        while remaining > 0 and any(c[out_key] > 0 for c in ordered):
            cell = ordered[idx % len(ordered)]
            if cell[out_key] > 0:
                cell[out_key] -= 1
                remaining -= 1
            idx += 1


@transaction.atomic
def generate_exam_specification(exam_model: ExamModel) -> dict:
    """
    الدالة الآلية لحساب وتعبئة جدول (تقدير عدد ودرجة الأسئلة) لنموذج الاختبار:
    - تنسخ إجمالي الدرجة من طريقة التقييم المرتبطة في APP3
    - تستخدم مخرجات التعلم المرتبطة بالمواضيع في APP3 (A1, B1, B2, C1, C2, D1)
    - تطبق الأوزان المعتمدة (A=1, B=2, C=3, D=2)
    - تدور عدد الأسئلة والدرجة لكل خلية لأقرب رقم صحيح مع تطابق المجاميع 100%
    """
    if not exam_model.pk:
        return {
            "ok": False,
            "errors": ["يجب حفظ نموذج الاختبار أولاً قبل احتساب جدول المواصفات."],
            "created_count": 0,
        }

    # نسخ إجمالي الدرجة من طريقة التقييم في APP3
    if exam_model.assessment_method_id:
        expected_mark = exam_model.assessment_method.mark
        if exam_model.total_marks != expected_mark:
            exam_model.total_marks = expected_mark
            ExamModel.objects.filter(pk=exam_model.pk).update(total_marks=expected_mark)

    topics = list(
        exam_model.included_topics.prefetch_related(
            "theoretical_topic_mapping_course_outcomes"
        ).order_by("topic_order", "pk")
    )
    if not topics:
        QuestionEstimation.objects.filter(exam_model=exam_model).delete()
        return {
            "ok": False,
            "errors": ["لم يتم اختيار أي مواضيع داخلة في التقييم لهذا الاختبار."],
            "created_count": 0,
        }

    topic_lectures = []
    for t in topics:
        lec = Decimal(t.contact_hours or t.number_of_weeks or 0)
        topic_lectures.append((t, lec))

    total_lectures = sum((lec for _, lec in topic_lectures), Decimal("0"))
    if total_lectures <= 0:
        return {
            "ok": False,
            "errors": ["مجموع عدد المحاضرات للمواضيع المختارة يساوي صفراً، تعذر الاحتساب."],
            "created_count": 0,
        }

    total_marks = Decimal(exam_model.total_marks or 0)
    total_questions = Decimal(exam_model.number_of_questions or 0)
    if total_marks <= 0 or total_questions <= 0:
        return {
            "ok": False,
            "errors": ["يجب أن يكون إجمالي الدرجة وعدد الأسئلة أكبر من صفر."],
            "created_count": 0,
        }

    method_cilos = get_method_cilos(exam_model)
    if not method_cilos:
        return {
            "ok": False,
            "errors": ["لا توجد مخرجات تعلم (CILOs) مسجلة لهذا المقرر في APP3."],
            "created_count": 0,
        }

    method_cilo_ids = {c.pk for c in method_cilos}
    raw_cells = []
    for topic, lec in topic_lectures:
        if lec <= 0:
            continue
        topic_cilos = sorted(
            [
                c
                for c in topic.theoretical_topic_mapping_course_outcomes.all()
                if c.pk in method_cilo_ids
            ],
            key=lambda c: (c.cilo_domain or "", c.order or 0, c.learning_outcome_code or ""),
        )
        active_cilos = topic_cilos if topic_cilos else method_cilos
        cilo_weights_sum = sum((get_cilo_weight(c) for c in active_cilos), Decimal("0"))
        if cilo_weights_sum <= 0:
            continue

        topic_rel_weight = lec / total_lectures
        for cilo in active_cilos:
            w = get_cilo_weight(cilo)
            cell_share = topic_rel_weight * (w / cilo_weights_sum)
            raw_cells.append(
                {
                    "topic": topic,
                    "course_outcome": cilo,
                    "raw_q": total_questions * cell_share,
                    "raw_m": total_marks * cell_share,
                }
            )

    if not raw_cells:
        return {
            "ok": False,
            "errors": ["تعذر تكوين خلايا جدول المواصفات."],
            "created_count": 0,
        }

    target_q_int = int(total_questions.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    target_m_int = int(total_marks.quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    _round_cells_to_nearest_int(raw_cells, "raw_q", target_q_int, "q_int")
    # تصفير درجة أي خلية عدد أسئلتها 0 وتوزيع الدرجة فقط على الخلايا التي تحتوي أسئلة (q_int > 0)
    active_mark_cells = [c for c in raw_cells if c.get("q_int", 0) > 0]
    for c in raw_cells:
        if c.get("q_int", 0) <= 0:
            c["m_int"] = 0
    if active_mark_cells:
        _round_cells_to_nearest_int(active_mark_cells, "raw_m", target_m_int, "m_int")
    else:
        _round_cells_to_nearest_int(raw_cells, "raw_m", target_m_int, "m_int")

    QuestionEstimation.objects.filter(exam_model=exam_model).delete()
    new_objs = [
        QuestionEstimation(
            exam_model=exam_model,
            topic=cell["topic"],
            course_outcome=cell["course_outcome"],
            questions_count=Decimal(cell["q_int"]),
            marks=Decimal(cell["m_int"]),
            order=idx,
        )
        for idx, cell in enumerate(raw_cells, start=1)
    ]
    QuestionEstimation.objects.bulk_create(new_objs)

    return {
        "ok": True,
        "errors": [],
        "created_count": len(new_objs),
        "total_marks": Decimal(target_m_int),
        "total_questions": Decimal(target_q_int),
    }


def build_exam_spec_sheet_context(exam_model: ExamModel) -> dict:
    """
    تجهيز مصفوفة «ورقة مواصفات نموذج الاختبار» بتصميم مطابق لملف الإكسل
    وبأعمدة مخرجات التعلم الحقيقية من APP3 (A1, B1, B2, C1, C2, D1) وبأرقام صحيحة مدوّرة:
    - الأعمدة: كل مخرج تعلم (CILO) مع مجاله ووزنه (A=1, B=2, C=3, D=2)
    - الصفوف: كل موضوع داخل في الاختبار بسطرين (عدد الأسئلة / الدرجة)
    """
    estimations = list(
        QuestionEstimation.objects.filter(exam_model=exam_model)
        .select_related("topic", "course_outcome__pilo")
        .order_by("topic__topic_order", "course_outcome__cilo_domain", "course_outcome__order")
    )

    topics = list(exam_model.included_topics.all().order_by("topic_order", "pk"))
    total_lectures = sum((t.contact_hours or t.number_of_weeks or 0) for t in topics)

    # إظهار كافة مخرجات تعلم المقرر من APP3 في ترويسة الجدول بأوزانها (A=1, B=2, C=3, D=2)،
    # بينما تأخذ المخرجات المقاسة بطريقة التقييم والمتقاطعة مع المواضيع قيمها، وتظهر (—) تحت غير المختار
    all_course_cilos = list(
        CourseOutcomes.objects.filter(course_id=exam_model.course).order_by(
            "cilo_domain", "order", "learning_outcome_code"
        )
    )
    cilo_map: dict[int, CourseOutcomes] = {c.pk: c for c in all_course_cilos}
    cell_lookup: dict[tuple[int, int], QuestionEstimation] = {}
    for est in estimations:
        cilo_map[est.course_outcome_id] = est.course_outcome
        cell_lookup[(est.topic_id, est.course_outcome_id)] = est

    cilo_columns = sorted(
        cilo_map.values(),
        key=lambda c: (c.cilo_domain, c.order or 0, c.learning_outcome_code),
    )

    col_totals = {
        c.pk: {"questions": Decimal("0"), "marks": Decimal("0")}
        for c in cilo_columns
    }

    topic_rows = []
    for t in topics:
        lec = t.contact_hours or t.number_of_weeks or 0
        rel_weight_pct = (
            _quantize_2(Decimal(lec) / Decimal(total_lectures) * Decimal("100"))
            if total_lectures > 0
            else Decimal("0")
        )

        q_cells = []
        m_cells = []
        row_q_sum = Decimal("0")
        row_m_sum = Decimal("0")

        for c in cilo_columns:
            est = cell_lookup.get((t.pk, c.pk))
            if est:
                q_val = est.questions_count
                m_val = est.marks
                row_q_sum += q_val
                row_m_sum += m_val
                col_totals[c.pk]["questions"] += q_val
                col_totals[c.pk]["marks"] += m_val
                q_cells.append({"display": format_clean_number(q_val), "has_value": True})
                m_cells.append({"display": format_clean_number(m_val), "has_value": True})
            else:
                q_cells.append({"display": "—", "has_value": False})
                m_cells.append({"display": "—", "has_value": False})

        topic_rows.append(
            {
                "topic": t,
                "lectures": lec,
                "relative_weight_pct": format_clean_number(rel_weight_pct),
                "q_cells": q_cells,
                "m_cells": m_cells,
                "total_questions": format_clean_number(row_q_sum),
                "total_marks": format_clean_number(row_m_sum),
            }
        )

    grand_questions = sum((col_totals[c.pk]["questions"] for c in cilo_columns), Decimal("0"))
    grand_marks = sum((col_totals[c.pk]["marks"] for c in cilo_columns), Decimal("0"))

    cilo_headers = []
    for c in cilo_columns:
        col_m = col_totals[c.pk]["marks"]
        col_pct = (
            _quantize_2((col_m / grand_marks) * Decimal("100"))
            if grand_marks > 0
            else Decimal("0")
        )
        cilo_headers.append(
            {
                "cilo": c,
                "code": c.learning_outcome_code,
                "domain": c.cilo_domain,
                "domain_short": DOMAIN_SHORT_LABELS.get(c.cilo_domain, c.cilo_domain),
                "domain_desc": CILO_DOMAIN_DESCRIPTIONS.get(c.cilo_domain, c.cilo_domain),
                "weight": int(get_cilo_weight(c)),
                "total_questions": format_clean_number(col_totals[c.pk]["questions"]),
                "total_marks": format_clean_number(col_m),
                "relative_pct": format_clean_number(col_pct),
            }
        )

    # ملخص توزيع الأسئلة والدرجات على المجالات السلوكية (A=1, B=2, C=3, D=2)
    domain_summary = []
    for d_key, d_label in ProgramPILOs.PILOsType.choices:
        d_q = sum(
            (est.questions_count for est in estimations if est.course_outcome.cilo_domain == d_key),
            Decimal("0"),
        )
        d_m = sum(
            (est.marks for est in estimations if est.course_outcome.cilo_domain == d_key),
            Decimal("0"),
        )
        pct = _quantize_2((d_m / grand_marks) * Decimal("100")) if grand_marks > 0 else Decimal("0")
        domain_summary.append(
            {
                "domain_key": d_key,
                "domain_label": d_label,
                "weight": int(CILO_DOMAIN_WEIGHTS.get(d_key, 1)),
                "questions_count": format_clean_number(d_q),
                "marks": format_clean_number(d_m),
                "percentage": format_clean_number(pct),
            }
        )

    return {
        "exam_model": exam_model,
        "course": exam_model.course,
        "estimations": estimations,
        "has_estimations": len(estimations) > 0,
        "cilo_headers": cilo_headers,
        "topic_rows": topic_rows,
        "domain_summary": domain_summary,
        "course_cilos": cilo_columns,
        "total_lectures": total_lectures,
        "exam_total_marks_display": format_clean_number(exam_model.total_marks),
        "exam_total_questions_display": str(exam_model.number_of_questions),
        "grand_questions": format_clean_number(grand_questions),
        "grand_marks": format_clean_number(grand_marks),
    }


def _split_mark_evenly(total_mark: Decimal, count: int) -> list[Decimal]:
    """توزيع درجة الخلية مبدئياً على عدد أسئلتها بحيث يساوي المجموع الدرجة المطلوبة."""
    if count <= 0:
        return []
    total = Decimal(total_mark or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    base = (total / Decimal(count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    marks = [base] * count
    diff = total - sum(marks, Decimal("0"))
    marks[-1] = (marks[-1] + diff).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return marks


@transaction.atomic
def sync_exam_questions_from_estimations(exam_model: ExamModel) -> list[Question]:
    """
    توليد ومزامنة صفوف الأسئلة تلقائياً من خلايا جدول المواصفات (QuestionEstimation):
    - يحافظ على نصوص ودرجات الأسئلة المكتوبة مسبقاً لنفس (الموضوع، المخرج).
    - يضيف الصفوف الناقصة بدرجات مقترحة، ويحذف الصفوف الزائدة إذا تغيّرت المواصفات.
    """
    estimations = list(
        QuestionEstimation.objects.filter(exam_model=exam_model)
        .select_related("topic", "course_outcome")
        .order_by(
            "topic__topic_order",
            "course_outcome__cilo_domain",
            "course_outcome__order",
            "course_outcome__learning_outcome_code",
            "pk",
        )
    )
    if not estimations:
        return []

    existing = list(
        Question.objects.filter(exam_model=exam_model).order_by(
            "order", "question_number", "pk"
        )
    )
    buckets: dict[tuple[int, int], list[Question]] = {}
    for q in existing:
        buckets.setdefault((q.topic_id, q.course_outcome_id), []).append(q)

    ordered_questions: list[Question] = []
    to_create: list[Question] = []
    to_update: list[Question] = []
    seq = 1

    for est in estimations:
        q_cnt = int(est.questions_count.to_integral_value(rounding=ROUND_HALF_UP))
        if q_cnt <= 0:
            continue
        key = (est.topic_id, est.course_outcome_id)
        pool = buckets.get(key, [])
        suggested_marks = _split_mark_evenly(est.marks, q_cnt)

        for idx in range(q_cnt):
            if pool:
                q_obj = pool.pop(0)
                changed = False
                if q_obj.estimation_id != est.pk:
                    q_obj.estimation = est
                    changed = True
                if q_obj.question_number != seq:
                    q_obj.question_number = seq
                    changed = True
                if q_obj.order != seq:
                    q_obj.order = seq
                    changed = True
                if changed:
                    to_update.append(q_obj)
                ordered_questions.append(q_obj)
            else:
                q_obj = Question(
                    exam_model=exam_model,
                    estimation=est,
                    topic=est.topic,
                    course_outcome=est.course_outcome,
                    question_number=seq,
                    question_text="",
                    mark=suggested_marks[idx],
                    order=seq,
                )
                to_create.append(q_obj)
                ordered_questions.append(q_obj)
            seq += 1

    leftover_ids = [q.pk for rem in buckets.values() for q in rem if q.pk]
    if leftover_ids:
        Question.objects.filter(pk__in=leftover_ids).delete()
    if to_update:
        Question.objects.bulk_update(
            to_update, ["estimation", "question_number", "order"]
        )
    if to_create:
        Question.objects.bulk_create(to_create)

    return list(
        Question.objects.filter(exam_model=exam_model)
        .select_related("topic", "course_outcome", "course_outcome__pilo", "estimation")
        .prefetch_related(
            "topic__sub_topic",
            "course_outcome__assessment_strategy_id",
            "course_outcome__teaching_strategy_id",
        )
        .order_by("order", "question_number", "pk")
    )


def check_exam_questions_warnings(exam_model: ExamModel) -> list[str]:
    """فحص تطابق درجات الأسئلة مع جدول المواصفات والدرجة الكلية وإرجاع تنبيهات غير مانعة للحفظ."""
    warnings_list: list[str] = []
    questions = list(
        Question.objects.filter(exam_model=exam_model).select_related(
            "topic", "course_outcome"
        )
    )
    if not questions:
        return warnings_list

    empty_count = sum(1 for q in questions if not (q.question_text or "").strip())
    if empty_count > 0:
        warnings_list.append(
            f"توجد ({empty_count}) أسئلة بدون نص سؤال حتى الآن."
        )

    total_entered = sum((Decimal(q.mark or 0) for q in questions), Decimal("0"))
    expected_total = Decimal(exam_model.total_marks or 0)
    if total_entered != expected_total:
        warnings_list.append(
            f"مجموع درجات الأسئلة المدخلة ({format_clean_number(total_entered)}) "
            f"لا يساوي الدرجة الكلية للاختبار ({format_clean_number(expected_total)})."
        )

    estimations = list(
        QuestionEstimation.objects.filter(exam_model=exam_model).select_related(
            "topic", "course_outcome"
        )
    )
    sum_by_cell: dict[tuple[int, int], Decimal] = {}
    for q in questions:
        k = (q.topic_id, q.course_outcome_id)
        sum_by_cell[k] = sum_by_cell.get(k, Decimal("0")) + Decimal(q.mark or 0)

    cell_mismatches = []
    for est in estimations:
        if est.questions_count <= 0 and est.marks <= 0:
            continue
        k = (est.topic_id, est.course_outcome_id)
        entered_cell = sum_by_cell.get(k, Decimal("0"))
        if entered_cell != Decimal(est.marks or 0):
            cell_mismatches.append(
                f"موضوع {est.topic.topic_order} - {est.course_outcome.learning_outcome_code}: "
                f"المدخل {format_clean_number(entered_cell)} / المطلوب {format_clean_number(est.marks)}"
            )
    if cell_mismatches:
        warnings_list.append(
            "تنبيه اختلاف درجات بعض الخلايا عن جدول المواصفات: "
            + " ؛ ".join(cell_mismatches[:5])
            + ("..." if len(cell_mismatches) > 5 else "")
        )

    return warnings_list


@transaction.atomic
def generate_virtual_students_for_exam(
    exam_model: ExamModel, count: int, user=None
) -> list[ExamStudent]:
    """
    توليد طلبة افتراضيين كممتحنين لنموذج الاختبار المحدد:
    - يحافظ على الطلبة ودرجاتهم الحالية عند زيادة العدد.
    - إذا تم تقليل العدد، يحذف الطلبة الزائدين من آخر القائمة.
    """
    if count < 1:
        raise ValueError("يجب أن يكون عدد الطلاب 1 على الأقل.")

    existing = list(
        ExamStudent.objects.filter(exam_model=exam_model).order_by(
            "order", "student_number", "pk"
        )
    )
    current_len = len(existing)

    if current_len < count:
        max_num = max((s.student_number for s in existing), default=0)
        to_create = []
        for idx in range(current_len + 1, count + 1):
            num = max_num + (idx - current_len)
            to_create.append(
                ExamStudent(
                    exam_model=exam_model,
                    student_number=num,
                    student_name=f"طالب {num}",
                    order=idx,
                    created_by=user,
                    updated_by=user,
                )
            )
        ExamStudent.objects.bulk_create(to_create)
    elif current_len > count:
        excess_ids = [s.pk for s in existing[count:]]
        if excess_ids:
            if StudentQuestionMark.objects.filter(student_id__in=excess_ids).exists():
                raise ValueError(
                    "لا يمكن تقليل عدد الطلبة لوجود درجات مرصودة للطلبة المراد حذفهم في نهاية القائمة؛ "
                    "يرجى إفراغ درجاتهم أولاً أو الإبقاء على العدد الحالي."
                )
            ExamStudent.objects.filter(pk__in=excess_ids).delete()

    return list(
        ExamStudent.objects.filter(exam_model=exam_model).order_by(
            "order", "student_number", "pk"
        )
    )


def get_excel_letter_grade(percentage: Decimal | float) -> dict[str, str | bool]:
    """
    سلم التقديرات المطابق تماماً لمعادلة شيت «قياس النواتج» في الإكسل:
    >100 خطأ | >=95 أ+ | >=90 أ | >=85 ب+ | >=80 ب | >=75 ج+ | >=70 ج | >=65 د+ | >=60 د | >=0 ه
    """
    pct = Decimal(str(percentage or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if pct > Decimal("100.00"):
        return {"label": "خطأ", "is_error": True, "is_pass": False}
    if pct >= Decimal("95.00"):
        return {"label": "أ+", "is_error": False, "is_pass": True}
    if pct >= Decimal("90.00"):
        return {"label": "أ", "is_error": False, "is_pass": True}
    if pct >= Decimal("85.00"):
        return {"label": "ب+", "is_error": False, "is_pass": True}
    if pct >= Decimal("80.00"):
        return {"label": "ب", "is_error": False, "is_pass": True}
    if pct >= Decimal("75.00"):
        return {"label": "ج+", "is_error": False, "is_pass": True}
    if pct >= Decimal("70.00"):
        return {"label": "ج", "is_error": False, "is_pass": True}
    if pct >= Decimal("65.00"):
        return {"label": "د+", "is_error": False, "is_pass": True}
    if pct >= Decimal("60.00"):
        return {"label": "د", "is_error": False, "is_pass": True}
    return {"label": "ه", "is_error": False, "is_pass": False}


def build_grading_sheet_context(exam_model: ExamModel) -> dict:
    """
    تجهيز سياق صفحة «رصد الدرجات» المطابقة تماماً لشيت الإكسل (رصد الدرجات):
    - عنصر التقييم، رقم السؤال، رمز المخرج، درجة السؤال، مخرج التعلم (من النموذج مباشرة)
    - جدول المصفوفة: عدد | الرقم الجامعي | الاسم | مجموع الدرجات | درجة كل فقرة لكل طالب
    """
    questions = list(
        Question.objects.filter(exam_model=exam_model)
        .select_related("topic", "course_outcome")
        .order_by("order", "question_number", "pk")
    )
    students = list(
        ExamStudent.objects.filter(exam_model=exam_model).order_by(
            "order", "student_number", "pk"
        )
    )
    marks_qs = StudentQuestionMark.objects.filter(student__exam_model=exam_model)
    marks_map: dict[tuple[int, int], Decimal] = {
        (m.student_id, m.question_id): Decimal(m.mark) for m in marks_qs
    }

    question_headers = [
        {
            "pk": q.pk,
            "number": q.question_number,
            "cilo_code": q.course_outcome.learning_outcome_code,
            "cilo_short": f"مخرج {q.course_outcome.learning_outcome_code}",
            "cilo_text": q.course_outcome.learning_outcome_text,
            "max_mark": Decimal(q.mark or 0),
            "max_mark_display": format_clean_number(q.mark),
        }
        for q in questions
    ]
    total_exam_marks = sum((qh["max_mark"] for qh in question_headers), Decimal("0"))

    student_rows = []
    for idx, st in enumerate(students, start=1):
        cells = []
        row_sum = Decimal("0")
        has_any = False
        for q in questions:
            val = marks_map.get((st.pk, q.pk))
            if val is not None:
                has_any = True
                row_sum += val
                val_display = format_clean_number(val)
            else:
                val_display = ""
            cells.append(
                {
                    "question_id": q.pk,
                    "question_number": q.question_number,
                    "max_mark": format_clean_number(q.mark),
                    "value": val,
                    "value_display": val_display,
                }
            )
        student_rows.append(
            {
                "row_num": idx,
                "student": st,
                "cells": cells,
                "total_mark": row_sum,
                "total_display": format_clean_number(row_sum) if has_any else "0",
            }
        )

    return {
        "questions": questions,
        "question_headers": question_headers,
        "students": students,
        "students_count": len(students),
        "student_rows": student_rows,
        "total_exam_marks": total_exam_marks,
        "total_exam_marks_display": format_clean_number(total_exam_marks),
        "has_saved_marks": bool(marks_map),
    }


def build_exam_outcomes_measurement_context(exam_model: ExamModel) -> dict:
    """
    تجهيز سياق صفحة «قياس النواتج» المطابقة تماماً لشيت الإكسل (قياس النواتج):
    1) رأس المخرجات: رمز المخرج، نص المخرج، عدد عناصر التقييم المرتبطة، الدرجة المقدرة
    2) مؤشر الدرجة ومؤشر الطلبة: النسب المستهدفة، الدرجة المستهدفة، المتوسط، نسبة المتوسط،
       عدد ونسبة الطلبة المحققين وغير المحققين للمستهدف، وهل تحقق المستهدف (نعم / لا)
    3) مصفوفة درجات الطلبة مجمّعة حسب المخرجات + المجموع + التقدير
    """
    course = exam_model.course
    questions = list(
        Question.objects.filter(exam_model=exam_model)
        .select_related("course_outcome", "course_outcome__target_level")
        .order_by("order", "question_number", "pk")
    )
    cilos = list(
        CourseOutcomes.objects.filter(course_id=course)
        .select_related("target_level")
        .order_by("cilo_domain", "order", "learning_outcome_code", "pk")
    )
    students = list(
        ExamStudent.objects.filter(exam_model=exam_model).order_by(
            "order", "student_number", "pk"
        )
    )
    marks_qs = StudentQuestionMark.objects.filter(student__exam_model=exam_model)
    marks_map: dict[tuple[int, int], Decimal] = {
        (m.student_id, m.question_id): Decimal(m.mark) for m in marks_qs
    }

    questions_by_cilo: dict[int, list[Question]] = {}
    for q in questions:
        questions_by_cilo.setdefault(q.course_outcome_id, []).append(q)

    # بناء الـ 20 عموداً القياسية المطابقة لملف الإكسل (A1..A5, B1..B5, C1..C5, D1..D5)
    # مع إلحاق أي مخرج إضافي خارج A1..D5 إن وُجد في توصيف المقرر
    standard_slots = [
        f"{dom}{idx}" for dom in ("A", "B", "C", "D") for idx in range(1, 6)
    ]
    cilos_by_code: dict[str, CourseOutcomes] = {}
    extra_cilos: list[CourseOutcomes] = []
    standard_set = set(standard_slots)
    for c in cilos:
        code_norm = (c.learning_outcome_code or "").strip().upper()
        if code_norm in standard_set and code_norm not in cilos_by_code:
            cilos_by_code[code_norm] = c
        else:
            extra_cilos.append(c)

    slot_entries: list[tuple[str, CourseOutcomes | None]] = [
        (code, cilos_by_code.get(code)) for code in standard_slots
    ]
    for ec in extra_cilos:
        slot_entries.append((ec.learning_outcome_code, ec))

    students_count = len(students)
    total_allocated_marks = Decimal("0")
    cilo_columns = []

    for slot_code, c in slot_entries:
        is_defined = c is not None
        rel_qs = questions_by_cilo.get(c.pk, []) if is_defined else []
        q_count = len(rel_qs)
        allocated = sum((Decimal(q.mark or 0) for q in rel_qs), Decimal("0"))
        total_allocated_marks += allocated

        if is_defined:
            target_obj = getattr(c, "target_level", None)
            target_grade_pct = (
                Decimal(target_obj.grade_percentage) if target_obj else Decimal("50")
            )
            target_student_pct = (
                Decimal(target_obj.student_percentage) if target_obj else Decimal("60")
            )
            target_grade_ratio = target_grade_pct / Decimal("100")
            target_student_ratio = target_student_pct / Decimal("100")
        else:
            target_grade_pct = None
            target_student_pct = None
            target_grade_ratio = None
            target_student_ratio = None

        is_assessed = is_defined and q_count > 0 and allocated > 0
        if is_assessed:
            target_mark = (allocated * target_grade_ratio).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            target_mark_display = format_clean_number(target_mark)
        else:
            target_mark = None
            target_mark_display = ""

        cilo_sum_all = Decimal("0")
        achieved_count = 0
        not_achieved_count = 0
        if is_assessed and students_count > 0:
            for st in students:
                st_cilo_mark = sum(
                    (marks_map.get((st.pk, q.pk), Decimal("0")) for q in rel_qs),
                    Decimal("0"),
                )
                cilo_sum_all += st_cilo_mark
                if st_cilo_mark >= target_mark:
                    achieved_count += 1
                else:
                    not_achieved_count += 1

            avg_mark = (cilo_sum_all / Decimal(students_count)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            avg_pct = ((avg_mark / allocated) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            target_students_num = (Decimal(students_count) * target_student_ratio).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            achieved_pct = (
                (Decimal(achieved_count) / Decimal(students_count)) * Decimal("100")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            not_achieved_pct = (
                (Decimal(not_achieved_count) / Decimal(students_count)) * Decimal("100")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            is_attained = achieved_pct >= target_student_pct
        else:
            avg_mark = None
            avg_pct = None
            target_students_num = None
            achieved_pct = None
            not_achieved_pct = None
            is_attained = None

        cilo_columns.append(
            {
                "cilo": c,
                "is_defined": is_defined,
                "code": slot_code,
                "short_label": f"مخرج {slot_code}" if is_defined else "",
                "text": c.learning_outcome_text if is_defined else "",
                "domain_code": c.cilo_domain if is_defined else slot_code[:1],
                "rel_questions": rel_qs,
                "questions_count": q_count if is_defined else None,
                "allocated_marks": allocated,
                "allocated_marks_display": (
                    format_clean_number(allocated) if is_defined else ""
                ),
                "is_assessed": is_assessed,
                "target_grade_pct": target_grade_pct,
                "target_grade_pct_display": (
                    f"{format_clean_number(target_grade_pct)}%"
                    if target_grade_pct is not None
                    else ""
                ),
                "target_mark": target_mark,
                "target_mark_display": target_mark_display,
                "avg_mark": avg_mark,
                "avg_mark_display": format_clean_number(avg_mark) if avg_mark is not None else "",
                "avg_pct": avg_pct,
                "avg_pct_display": f"{format_clean_number(avg_pct)}%" if avg_pct is not None else "",
                "target_student_pct": target_student_pct,
                "target_student_pct_display": (
                    f"{format_clean_number(target_student_pct)}%"
                    if target_student_pct is not None
                    else ""
                ),
                "target_students_num": target_students_num,
                "target_students_num_display": (
                    format_clean_number(target_students_num)
                    if target_students_num is not None
                    else ""
                ),
                "achieved_count": achieved_count if (is_assessed and students_count > 0) else None,
                "achieved_pct": achieved_pct,
                "achieved_pct_display": (
                    f"{format_clean_number(achieved_pct)}%"
                    if achieved_pct is not None
                    else ""
                ),
                "not_achieved_count": (
                    not_achieved_count if (is_assessed and students_count > 0) else None
                ),
                "not_achieved_pct": not_achieved_pct,
                "not_achieved_pct_display": (
                    f"{format_clean_number(not_achieved_pct)}%"
                    if not_achieved_pct is not None
                    else ""
                ),
                "is_attained": is_attained,
            }
        )

    student_matrix_rows = []
    passed_exam_count = 0
    failed_exam_count = 0
    exam_ref_total = (
        total_allocated_marks if total_allocated_marks > 0 else Decimal(exam_model.total_marks or 0)
    )

    for idx, st in enumerate(students, start=1):
        cells = []
        st_total = Decimal("0")
        for col in cilo_columns:
            if col["is_assessed"]:
                val = sum(
                    (marks_map.get((st.pk, q.pk), Decimal("0")) for q in col["rel_questions"]),
                    Decimal("0"),
                )
                st_total += val
                passed_cell = val >= col["target_mark"]
                cells.append(
                    {
                        "is_assessed": True,
                        "value": val,
                        "value_display": format_clean_number(val),
                        "passed": passed_cell,
                    }
                )
            else:
                cells.append(
                    {
                        "is_assessed": False,
                        "value": None,
                        "value_display": "",
                        "passed": None,
                    }
                )

        if exam_ref_total > 0:
            st_pct = ((st_total / exam_ref_total) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            st_pct = Decimal("0.00")
        grade_info = get_excel_letter_grade(st_pct)
        if grade_info["is_pass"]:
            passed_exam_count += 1
        else:
            failed_exam_count += 1

        student_matrix_rows.append(
            {
                "row_num": idx,
                "student": st,
                "cells": cells,
                "total_mark": st_total,
                "total_display": format_clean_number(st_total),
                "total_pct": st_pct,
                "total_pct_display": format_clean_number(st_pct),
                "grade_label": grade_info["label"],
                "grade_is_pass": grade_info["is_pass"],
                "grade_is_error": grade_info["is_error"],
            }
        )

    defined_cilos_count = sum(1 for col in cilo_columns if col["is_defined"])
    assessed_cols = [col for col in cilo_columns if col["is_assessed"] and col["is_attained"] is not None]
    attained_cilos_count = sum(1 for col in assessed_cols if col["is_attained"])
    not_attained_cilos_count = sum(1 for col in assessed_cols if not col["is_attained"])

    return {
        "exam_model": exam_model,
        "course": course,
        "cilo_columns": cilo_columns,
        "cilo_count": defined_cilos_count,
        "cilo_slots_count": len(cilo_columns),
        "assessed_cilos_count": len(assessed_cols),
        "attained_cilos_count": attained_cilos_count,
        "not_attained_cilos_count": not_attained_cilos_count,
        "students_count": students_count,
        "student_matrix_rows": student_matrix_rows,
        "total_allocated_marks": total_allocated_marks,
        "total_allocated_marks_display": format_clean_number(total_allocated_marks),
        "passed_exam_count": passed_exam_count,
        "failed_exam_count": failed_exam_count,
        "total_questions_count": len(questions),
    }
