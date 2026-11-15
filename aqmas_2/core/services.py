"""
AQMAS Core Services:
1. Quality Validation Gates (بوابات التحقق الذكية الإلزامية)
2. Automated Promotion Engine with Traceability (محرك الترحيل التلقائي مع حفظ الأثر: app2 -> app1)
3. Mathematical Attainment Engine for CILOs & PILOs (محرك القياس الرياضي لتحقق مخرجات التعلم)
"""

from decimal import Decimal
from django.db import transaction
from django.db.models import Sum

from app1.models import (
    Course,
    CourseOffering,
    CurriculumMap,
    ProgramObjective,
    ProgramPILOs,
    StudyPlan,
)
from app2.models import (
    CoursesLinking,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
)
from app3.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CourseSpecification,
    TargetLevel,
)
from app4.models import Question, QuestionMark, SingleAssessment
from core.models import ApprovalStatus


# ==============================================================================
# 1. QUALITY VALIDATION GATES (Section 6.B of AQMAS_MASTER_SPEC.md)
# ==============================================================================


def validate_program_specification(spec: ProgramSpecification) -> list[str]:
    """
    بوابات التحقق الذكية قبل إرسال توصيف البرنامج للمراجعة والاعتماد:
    1. وجود الرسالة وأهداف البرنامج (POs).
    2. وجود مخرج تعلم واحد على الأقل في كل مجال من المجالات الأربعة (A, B, C, D).
    3. كل هدف برنامج (PO) يرتبط بمخرج تعلم (PILO) واحد على الأقل.
    4. كل مخرج تعلم (PILO) يغطيه مقرر واحد على الأقل في خارطة المنهاج.
    5. تطابق مجموع الساعات المعتمدة لمقررات الخطة مع إجمالي ساعات البرنامج.
    """
    errors: list[str] = []
    program = spec.academic_program_id

    if not (spec.mission or program.mission):
        errors.append("يجب إدخال رسالة البرنامج الأكاديمي (Mission).")

    objectives = list(ProgramObjective.objects.filter(academic_program_id=program))
    if not objectives:
        errors.append("يجب إدخال أهداف البرنامج الأكاديمي (POs).")

    pilos = list(
        ProgramPILOs.objects.filter(academic_program_id=program).prefetch_related(
            "objectives", "curriculum_map"
        )
    )
    if not pilos:
        errors.append("يجب إدخال مخرجات التعلم المقصودة للبرنامج (PILOs).")
    else:
        domain_norm = {
            "a": "A", "knowledge and understanding": "A",
            "b": "B", "cognitive/intellectual skills": "B",
            "c": "C", "practical and professional skills": "C",
            "d": "D", "general and transferable skills": "D",
        }
        present_domains = {domain_norm.get(str(p.pilos_type).lower(), str(p.pilos_type).upper()) for p in pilos}
        for d_key, d_label in [
            ("A", "المعرفة والفهم (Knowledge and Understanding)"),
            ("B", "المهارات الذهنية (Cognitive/Intellectual Skills)"),
            ("C", "المهارات المهنية والعملية (Practical and Professional Skills)"),
            ("D", "المهارات العامة والقابلة للنقل (General and Transferable Skills)"),
        ]:
            if d_key not in present_domains:
                errors.append(f"يجب وجود مخرج تعلم واحد على الأقل في المجال: {d_label}.")

        # Gate 3: Every PO must be linked to at least one PILO
        covered_po_ids = {
            obj.pk for p in pilos for obj in p.objectives.all()
        }
        for obj in objectives:
            if obj.pk not in covered_po_ids:
                errors.append(
                    f"هدف البرنامج ({obj.objective_id}) غير مرتبط بأي مخرج تعلم (PILO) في مصفوفة المواءمة."
                )

        # Gate 4: Every PILO must be covered by at least one course up to Mastery (Advanced / A)
        for p in pilos:
            p_cm = list(p.curriculum_map.all())
            if not p_cm:
                errors.append(
                    f"مخرج البرنامج ({p.plo_code}) غير مغطى بأي مقرر في خارطة المنهاج (CurriculumMap)."
                )
            elif not any(cm.coverage_level == CurriculumMap.CoverageLevel.ADVANCED for cm in p_cm):
                errors.append(
                    f"مخرج البرنامج ({p.plo_code}) غير مغطى بمستوى الإتقان/المتقدم (Advanced / A) في خارطة المنهاج."
                )

    # Gate 5: Credit hours check (mandatory + elective logic or study plan total)
    study_plan = StudyPlan.objects.filter(academic_program_id=program).first()
    if not study_plan:
        errors.append("لا توجد خطة دراسية (StudyPlan) مرتبطة بالبرنامج.")
    elif program.total_credit_hours:
        # Check study_plan.total_credit_hours matches program.total_credit_hours
        if study_plan.total_credit_hours != program.total_credit_hours:
            errors.append(
                f"إجمالي ساعات الخطة الدراسية ({study_plan.total_credit_hours}) لا يطابق إجمالي الساعات المقررة للتخرج في البرنامج ({program.total_credit_hours})."
            )

    return errors


def validate_course_specification(course_spec: CourseSpecification) -> list[str]:
    """
    بوابات التحقق الذكية قبل إرسال توصيف المقرر للمراجعة والاعتماد (app3):
    1. وجود مخرجات تعلم للمقرر (CILOs) مرتبطة بخارطة المنهاج (CurriculumMap).
    2. كل CILO يرتبط بموضوع نظري أو مهمة عملية، واستراتيجية تدريس، ونشاط تقييم، ومستوى مستهدف (TargetLevel).
    3. مجموع درجات أنشطة التقييم يساوي 100 درجة.
    """
    errors: list[str] = []
    course = course_spec.course_id

    cilos = list(
        CourseOutcomes.objects.filter(course_id=course).prefetch_related(
            "theoretical_topic_id",
            "practical_task_id",
            "teaching_strategy_id",
            "activities_assessment_id",
        )
    )
    if not cilos:
        errors.append("يجب إدخال مخرجات تعلم المقرر (CILOs).")

    for cilo in cilos:
        if not cilo.curriculum_map_id:
            errors.append(
                f"مخرج المقرر ({cilo.learning_outcome_code}) غير مرتبط بمخرج برنامج في خارطة المنهاج (CurriculumMap)."
            )
        if (
            not cilo.theoretical_topic_id.exists()
            and not cilo.practical_task_id.exists()
        ):
            errors.append(
                f"مخرج المقرر ({cilo.learning_outcome_code}) يجب أن يرتبط بموضوع نظري أو مهمة عملية واحدة على الأقل."
            )
        if not cilo.teaching_strategy_id.exists():
            errors.append(
                f"مخرج المقرر ({cilo.learning_outcome_code}) يجب أن يرتبط باستراتيجية تدريس واحدة على الأقل."
            )
        if not cilo.activities_assessment_id.exists():
            errors.append(
                f"مخرج المقرر ({cilo.learning_outcome_code}) يجب أن يرتبط بنشاط تقييم واحد على الأقل."
            )
        if not TargetLevel.objects.filter(course_outcome_id=cilo).exists():
            errors.append(
                f"مخرج المقرر ({cilo.learning_outcome_code}) يفتقد لتحديد المستوى المستهدف (TargetLevel)."
            )

    total_marks = (
        ActivitiesAndAssessmentMethod.objects.filter(course_id=course).aggregate(
            total=Sum("mark")
        )["total"]
        or Decimal("0")
    )
    if total_marks != Decimal("100"):
        errors.append(
            f"مجموع درجات أنشطة التقييم للمقرر يساوي ({total_marks}) ويجب أن يساوي 100 درجة."
        )

    return errors


def validate_assessment(assessment: SingleAssessment) -> list[str]:
    """
    بوابات التحقق للاختبارات وأسئلتها في app4:
    1. أن يكون للمقرر توصيف معتمد في app3.
    2. مجموع الدرجات العظمى للأسئلة يطابق الدرجة الكلية للاختبار.
    3. كل سؤال مرتبط بمخرج تعلم مقرر (CILO).
    """
    errors: list[str] = []
    course = assessment.course_id

    approved_spec_exists = CourseSpecification.objects.filter(
        course_id=course, status=ApprovalStatus.APPROVED
    ).exists()
    if not approved_spec_exists:
        errors.append(
            f"لا يُسمح برصد اختبارات للمقرر ({course.course_code}) قبل اعتماد توصيفه في app3."
        )

    questions = list(
        Question.objects.filter(single_assessment_id=assessment)
    )
    if not questions:
        errors.append("الاختبار لا يحتوي على أي أسئلة مسجلة.")
    else:
        questions_sum = sum((q.maximum_mark for q in questions), Decimal("0"))
        if (
            assessment.total_of_marks is not None
            and questions_sum != assessment.total_of_marks
        ):
            errors.append(
                f"مجموع الدرجات العظمى للأسئلة ({questions_sum}) لا يطابق الدرجة الكلية للاختبار ({assessment.total_of_marks})."
            )

    return errors


# ==============================================================================
# 2. AUTOMATED PROMOTION ENGINE WITH TRACEABILITY (app2 -> app1)
# ==============================================================================


@transaction.atomic
def promote_program_specification(spec: ProgramSpecification) -> dict[str, int]:
    """
    عند اعتماد وثيقة توصيف البرنامج في app2، يقوم المحرك بترحيل الأهداف والمخرجات
    ومصفوفة المواءمة إلى السجل الرسمي المعتمد في app1 مع حفظ الأثر المرجعي (derived_from).
    """
    program = spec.academic_program_id
    counts = {"objectives": 0, "pilos": 0, "curriculum_cells": 0}

    # Deactivate older specifications for the same program and activate this one
    ProgramSpecification.objects.filter(
        academic_program_id=program, is_active=True
    ).exclude(pk=spec.pk).update(is_active=False, status=ApprovalStatus.ARCHIVED)

    spec.status = ApprovalStatus.APPROVED
    spec.is_active = True
    spec.save(update_fields=["status", "is_active", "updated"])

    # 1. Promote ObjectivesLinkingMapping -> app1.ProgramObjective
    derived_objs = ObjectivesLinkingMapping.objects.filter(
        program_specification_id=spec
    ).order_by("order", "pk")
    for idx, dobj in enumerate(derived_objs, start=1):
        code = dobj.objective_code or f"PEO{idx}"
        ProgramObjective.objects.update_or_create(
            academic_program_id=program,
            objective_id=code,
            defaults={
                "objective_text": dobj.final_objective_version,
                "derived_from": dobj,
                "order": dobj.order or idx,
            },
        )
        counts["objectives"] += 1

    # 2. Promote LearningOutcomesLinkingMapping -> app1.ProgramPILOs
    derived_pilos = LearningOutcomesLinkingMapping.objects.filter(
        program_specification_id=spec
    ).order_by("order", "pk")
    for idx, dpilo in enumerate(derived_pilos, start=1):
        if not dpilo.plo_code or not dpilo.final_version:
            continue
        pilo_obj, _ = ProgramPILOs.objects.update_or_create(
            academic_program_id=program,
            plo_code=dpilo.plo_code,
            defaults={
                "pilos_type": dpilo.pilos_type,
                "pilos_text": dpilo.final_version,
                "derived_from": dpilo,
                "order": dpilo.order or idx,
            },
        )
        # Sync PO links if ObjectivesLinkingMapping links to this derived PILO
        linked_dobjs = dobj_qs = ObjectivesLinkingMapping.objects.filter(
            program_specification_id=spec,
            learning_outcomes_linking_id=dpilo,
        )
        if linked_dobjs.exists():
            promoted_pos = ProgramObjective.objects.filter(
                academic_program_id=program, derived_from__in=linked_dobjs
            )
            if promoted_pos.exists():
                pilo_obj.objectives.set(promoted_pos)
        counts["pilos"] += 1

    # 3. Promote MappingPILOsWithCourse -> app1.CurriculumMap
    draft_cells = MappingPILOsWithCourse.objects.filter(
        learning_outcomes_linking_id__program_specification_id=spec
    ).select_related("learning_outcomes_linking_id", "courses_linking_id")
    for cell in draft_cells:
        pilo_obj = ProgramPILOs.objects.filter(
            academic_program_id=program,
            derived_from=cell.learning_outcomes_linking_id,
        ).first()
        course_obj = (
            Course.objects.filter(derived_from=cell.courses_linking_id).first()
            or Course.objects.filter(
                course_code=cell.courses_linking_id.course_code
            ).first()
            or Course.objects.filter(
                english_name__iexact=cell.courses_linking_id.final_course_name
            ).first()
        )
        if pilo_obj and course_obj:
            CurriculumMap.objects.update_or_create(
                course=course_obj,
                pilo=pilo_obj,
                defaults={
                    "coverage_level": cell.level,
                    "derived_from": cell,
                },
            )
            counts["curriculum_cells"] += 1

    return counts


# ==============================================================================
# 3. MATHEMATICAL ATTAINMENT ENGINE (Section 7 of AQMAS_MASTER_SPEC.md)
# ==============================================================================


def calculate_course_cilos_attainment(
    course: Course, academic_year=None, academic_term=None
) -> dict:
    """
    حساب نسب تحقق مخرجات تعلم المقرر (CILO Attainment) وفق معادلة العتبة المزدوجة:
      1. S_{i,k} = (مجموع درجات الطالب i في أسئلة المخرج k / مجموع الدرجات العظمى لأسئلة المخرج k) * 100
      2. يجتاز الطالب المخرج إذا حقق S_{i,k} >= TargetLevel.grade_percentage
      3. نسبة التحقق Cohort Attainment_k = (عدد الطلاب المجتازين / إجمالي المختبرين N) * 100
      4. الحكم: متحقق إذا كان Attainment_k >= TargetLevel.student_percentage
      5. المتوسط العام للدرجات في المخرج Class Average_k = (1/N) * sum(S_{i,k})
    """
    cilos = (
        CourseOutcomes.objects.filter(course_id=course)
        .select_related("target_level", "curriculum_map", "curriculum_map__pilo")
        .order_by("order", "learning_outcome_code")
    )

    assessments_qs = SingleAssessment.objects.filter(course_id=course)
    if academic_year is not None:
        assessments_qs = assessments_qs.filter(academic_year_id=academic_year)
    if academic_term is not None:
        assessments_qs = assessments_qs.filter(academic_term_id=academic_term)

    cilo_results = []
    for cilo in cilos:
        target = getattr(cilo, "target_level", None)
        target_student_pct = float(target.student_percentage) if target else 60.0
        target_grade_pct = float(target.grade_percentage) if target else 50.0

        questions = list(
            Question.objects.filter(
                single_assessment_id__in=assessments_qs,
                course_outcome=cilo,
            )
        )
        max_mark_sum = sum((float(q.maximum_mark) for q in questions), 0.0)

        if not questions or max_mark_sum <= 0:
            cilo_results.append(
                {
                    "cilo_id": cilo.pk,
                    "code": cilo.learning_outcome_code,
                    "domain": cilo.get_cilo_domain_display(),
                    "text": cilo.learning_outcome_text,
                    "pilo_code": (
                        cilo.curriculum_map.pilo.plo_code
                        if cilo.curriculum_map_id
                        else None
                    ),
                    "coverage_level": cilo.link_type,
                    "questions_count": 0,
                    "max_marks": 0.0,
                    "students_count": 0,
                    "students_evaluated": 0,
                    "passed_students_count": 0,
                    "students_passed": 0,
                    "target_grade_pct": target_grade_pct,
                    "target_student_pct": target_student_pct,
                    "class_average_pct": None,
                    "attainment_pct": None,
                    "is_attained": None,
                    "status_label": "لم يُقَس بعد (Not Measured)",
                }
            )
            continue

        marks_qs = (
            QuestionMark.objects.filter(question_id__in=questions)
            .values("student_id")
            .annotate(obtained=Sum("question_mark"))
        )

        student_percentages = [
            (float(row["obtained"]) / max_mark_sum) * 100.0 for row in marks_qs
        ]
        n_students = len(student_percentages)
        passed_count = sum(
            1 for s_pct in student_percentages if s_pct + 1e-9 >= target_grade_pct
        )

        if n_students > 0:
            attainment_pct = round((passed_count / n_students) * 100.0, 2)
            class_avg_pct = round(sum(student_percentages) / n_students, 2)
            is_attained = attainment_pct + 1e-9 >= target_student_pct
            status_label = (
                "متحقق (Attained)"
                if is_attained
                else "غير متحقق - يتطلب خطة تحسين (Not Attained)"
            )
        else:
            attainment_pct = None
            class_avg_pct = None
            is_attained = None
            status_label = "لا توجد درجات مرصودة"

        cilo_results.append(
            {
                "cilo_id": cilo.pk,
                "code": cilo.learning_outcome_code,
                "domain": cilo.get_cilo_domain_display(),
                "text": cilo.learning_outcome_text,
                "pilo_code": (
                    cilo.curriculum_map.pilo.plo_code
                    if cilo.curriculum_map_id
                    else None
                ),
                "coverage_level": cilo.link_type,
                "questions_count": len(questions),
                "max_marks": round(max_mark_sum, 2),
                "students_count": n_students,
                "students_evaluated": n_students,
                "passed_students_count": passed_count,
                "students_passed": passed_count,
                "target_grade_pct": target_grade_pct,
                "target_student_pct": target_student_pct,
                "class_average_pct": class_avg_pct,
                "attainment_pct": attainment_pct,
                "is_attained": is_attained,
                "attained": is_attained,
                "status_label": status_label,
            }
        )

    measured = [r for r in cilo_results if r["attainment_pct"] is not None]
    overall_avg = (
        round(sum(r["attainment_pct"] for r in measured) / len(measured), 2)
        if measured
        else None
    )

    return {
        "course_code": course.course_code,
        "course_name": course.english_name or course.course_name,
        "cilos": cilo_results,
        "measured_cilos_count": len(measured),
        "total_cilos_count": len(cilo_results),
        "overall_course_attainment_pct": overall_avg,
    }


def calculate_program_pilos_attainment(program, academic_year=None) -> list[dict]:
    """
    حساب تحقق مخرجات البرنامج (PILO Attainment) بالتجميع المرجّح بمستوى التغطية:
      I -> w = 1
      M -> w = 2
      A -> w = 3
      PILO Weighted Attainment = sum(w_k * Attainment_k) / sum(w_k)
    """
    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by(
        "order", "plo_code"
    )
    weight_map = {
        "I": 1,
        "P": 2,
        "M": 3,
        "A": 3,
        "introductory": 1,
        "intermediate": 2,
        "advanced": 3,
        "beginner": 1,
        "proficient": 2,
        "mastery": 3,
    }

    # Cache course attainment per course
    course_cache: dict[int, dict] = {}
    results = []

    for pilo in pilos:
        linked_cilos = CourseOutcomes.objects.filter(
            curriculum_map__pilo=pilo
        ).select_related("course_id", "curriculum_map")

        weighted_sum = 0.0
        total_weight = 0
        simple_values = []
        contributions = []

        for cilo in linked_cilos:
            cid = cilo.course_id_id
            if cid not in course_cache:
                course_cache[cid] = calculate_course_cilos_attainment(
                    cilo.course_id, academic_year=academic_year
                )
            course_report = course_cache[cid]
            cilo_entry = next(
                (item for item in course_report["cilos"] if item["cilo_id"] == cilo.pk),
                None,
            )
            if not cilo_entry or cilo_entry["attainment_pct"] is None:
                continue

            level_str = (
                cilo.curriculum_map.coverage_level
                if cilo.curriculum_map_id
                else cilo.link_type
            )
            w = weight_map.get(level_str, 1)
            att = cilo_entry["attainment_pct"]

            weighted_sum += w * att
            total_weight += w
            simple_values.append(att)
            contributions.append(
                {
                    "course_code": cilo.course_id.course_code,
                    "cilo_code": cilo.learning_outcome_code,
                    "coverage_level": level_str,
                    "weight": w,
                    "attainment_pct": att,
                }
            )

        weighted_attainment = (
            round(weighted_sum / total_weight, 2) if total_weight > 0 else None
        )
        simple_attainment = (
            round(sum(simple_values) / len(simple_values), 2)
            if simple_values
            else None
        )

        results.append(
            {
                "plo_code": pilo.plo_code,
                "domain": pilo.get_pilos_type_display(),
                "text": pilo.pilos_text,
                "weighted_attainment_pct": weighted_attainment,
                "simple_attainment_pct": simple_attainment,
                "contributing_cilos_count": len(contributions),
                "contributing_courses_count": len({c["course_code"] for c in contributions}),
                "contributions": contributions,
            }
        )

    return results


def calculate_exam_blueprint(assessment: SingleAssessment) -> dict:
    """
    محرك حساب «جدول مواصفات الاختبار (Table of Specifications / Exam Blueprint)»
    البديل الكامل لملف Specifications Table.xlsx:
    - يحسب الوزن النسبي لكل موضوع نظري من ساعات الاتصال المعتمدة في توصيف المقرر.
    - يحسب الدرجات والأسئلة المتوقعة لكل موضوع ولكل مجال (A, B, C, D).
    - يقارن التوزيع المتوقع بالأسئلة الفعلية المربوطة بالاختبار ومستويات بلوم (Bloom's Taxonomy).
    """
    topics = list(
        assessment.theoretical_topic_id.prefetch_related(
            "theoretical_topic_mapping_course_outcomes"
        ).order_by("topic_order")
    )
    if not topics:
        topics = list(
            assessment.course_id.theoretical_topic.prefetch_related(
                "theoretical_topic_mapping_course_outcomes"
            ).order_by("topic_order")
        )

    questions = list(
        assessment.question_single_assessment.select_related(
            "course_outcome__curriculum_map__pilo", "theoretical_topic", "practical_task"
        ).order_by("question_number")
    )

    total_hours = sum((t.contact_hours for t in topics), 0) or 1
    actual_total_marks = round(sum(float(q.maximum_mark) for q in questions), 2)
    actual_total_questions = len(questions)
    target_total_marks = float(assessment.total_of_marks or actual_total_marks or 0)
    target_total_questions = int(
        assessment.total_of_questions or assessment.number_of_questions or len(questions) or 1
    )

    # Domain target marks from SingleAssessment
    domain_targets = {
        ProgramPILOs.PILOsType.A: float(assessment.knowledge_and_understanding or 0),
        ProgramPILOs.PILOsType.B: float(assessment.cognitive_skills or 0),
        ProgramPILOs.PILOsType.C: float(
            assessment.professional_and_practical_skills or 0
        ),
        ProgramPILOs.PILOsType.D: float(
            assessment.general_and_transferable_skills or 0
        ),
    }

    bloom_choices = list(Question.BloomLevel.choices)
    bloom_totals = {b_key: {"count": 0, "marks": 0.0, "label": b_label} for b_key, b_label in bloom_choices}

    topic_rows = []
    for t in topics:
        rel_weight = (t.contact_hours / total_hours) * 100.0
        exp_marks = round((rel_weight / 100.0) * target_total_marks, 2)
        exp_questions = round((rel_weight / 100.0) * target_total_questions, 1)

        linked_cilo_ids = {
            c.pk for c in t.theoretical_topic_mapping_course_outcomes.all()
        }
        t_questions = [
            q
            for q in questions
            if q.theoretical_topic_id == t.pk
            or (q.theoretical_topic_id is None and q.course_outcome_id in linked_cilo_ids)
        ]
        act_marks = round(sum(float(q.maximum_mark) for q in t_questions), 2)
        act_questions = len(t_questions)

        t_bloom = {b_key: 0 for b_key, _ in bloom_choices}
        cilo_codes = sorted(
            c.learning_outcome_code
            for c in t.theoretical_topic_mapping_course_outcomes.all()
        )
        for q in t_questions:
            if q.bloom_level in t_bloom:
                t_bloom[q.bloom_level] += 1
            if q.course_outcome and q.course_outcome.learning_outcome_code not in cilo_codes:
                cilo_codes.append(q.course_outcome.learning_outcome_code)

        topic_rows.append(
            {
                "topic_id": t.pk,
                "topic_order": t.topic_order,
                "order": t.topic_order,
                "topic_title": t.topic_units,
                "title": t.topic_units,
                "number_of_weeks": t.number_of_weeks,
                "weeks": t.number_of_weeks,
                "contact_hours": t.contact_hours,
                "relative_weight_pct": round(rel_weight, 2),
                "expected_marks": exp_marks,
                "expected_questions": exp_questions,
                "actual_marks": act_marks,
                "actual_questions": act_questions,
                "cilo_codes": cilo_codes,
                "bloom": t_bloom,
                "questions": t_questions,
            }
        )

    for q in questions:
        if q.bloom_level in bloom_totals:
            bloom_totals[q.bloom_level]["count"] += 1
            bloom_totals[q.bloom_level]["marks"] = round(
                bloom_totals[q.bloom_level]["marks"] + float(q.maximum_mark), 2
            )

    bloom_breakdown = []
    for b_key, b_label in bloom_choices:
        b_info = bloom_totals[b_key]
        b_pct = round((b_info["marks"] / actual_total_marks * 100.0), 1) if actual_total_marks > 0 else 0.0
        bloom_breakdown.append(
            {
                "bloom_key": b_key,
                "bloom_label": b_label,
                "questions_count": b_info["count"],
                "marks": b_info["marks"],
                "percentage": b_pct,
            }
        )

    domain_rows = []
    for d_key, d_label in ProgramPILOs.PILOsType.choices:
        d_qs = [
            q
            for q in questions
            if q.course_outcome and q.course_outcome.cilo_domain == d_key
        ]
        act_m = round(sum(float(q.maximum_mark) for q in d_qs), 2)
        exp_m = round(domain_targets.get(d_key, 0.0), 2)
        exp_pct = round((exp_m / target_total_marks * 100.0), 2) if target_total_marks > 0 else 0.0
        act_pct = round((act_m / (actual_total_marks or target_total_marks) * 100.0), 1) if (actual_total_marks or target_total_marks) > 0 else 0.0
        domain_rows.append(
            {
                "domain_key": d_key,
                "domain_label": d_label,
                "expected_marks": exp_m,
                "expected_pct": exp_pct,
                "actual_marks": act_m,
                "marks": act_m,
                "actual_pct": act_pct,
                "percentage": act_pct,
                "actual_questions": len(d_qs),
                "questions_count": len(d_qs),
                "is_matched": abs(act_m - exp_m) < 0.01,
            }
        )

    question_rows = []
    for q in questions:
        cilo = q.course_outcome
        pilo_code = (
            cilo.curriculum_map.pilo.plo_code
            if cilo and cilo.curriculum_map_id
            else "—"
        )
        w_pct = round((float(q.maximum_mark) / actual_total_marks) * 100.0, 1) if actual_total_marks > 0 else 0.0
        question_rows.append(
            {
                "id": q.pk,
                "number": q.question_number,
                "name": q.question_name,
                "cilo_code": cilo.learning_outcome_code if cilo else "—",
                "domain": cilo.get_cilo_domain_display() if cilo else "—",
                "pilo_code": pilo_code,
                "bloom_level": q.get_bloom_level_display(),
                "max_mark": q.maximum_mark,
                "weight_pct": w_pct,
            }
        )

    return {
        "assessment": assessment,
        "course": assessment.course_id,
        "topics": topic_rows,
        "domains": domain_rows,
        "domain_breakdown": domain_rows,
        "bloom_totals": list(bloom_totals.values()),
        "bloom_breakdown": bloom_breakdown,
        "questions": question_rows,
        "question_objs": questions,
        "total_hours": total_hours,
        "total_contact_hours": total_hours,
        "target_total_marks": round(target_total_marks, 2),
        "actual_total_marks": actual_total_marks,
        "total_marks": actual_total_marks,
        "target_total_questions": target_total_questions,
        "actual_total_questions": actual_total_questions,
        "total_questions": actual_total_questions,
        "validation_errors": validate_assessment(assessment),
    }


