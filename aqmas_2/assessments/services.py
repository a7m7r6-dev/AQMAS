"""
الخدمات البرمجية وحساب جدول مواصفات نموذج الاختبار (APP4 - assessments):
- استخدام مخرجات تعلم المقرر الحقيقية من APP3 (مثل A1, B1, B2, C1, C2, D1)
- أوزان المجالات المعتمدة وفق توجيه الدكتور: A=1, B=2, C=3, D=2
- التدوير لأقرب رقم صحيح لعدد الأسئلة والدرجة مع ضمان تطابق المجاميع 100%
"""

from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction

from academic_structure.models import ProgramPILOs
from assessments.models import ExamModel, Question, QuestionEstimation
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
        topic_cilos = [
            c
            for c in topic.theoretical_topic_mapping_course_outcomes.all().order_by(
                "cilo_domain", "order", "learning_outcome_code"
            )
            if c.pk in method_cilo_ids
        ]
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
        .select_related("topic", "course_outcome", "estimation")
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
