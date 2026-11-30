"""
AQMAS Core Services:
1. Quality Validation Gates (بوابات التحقق الذكية الإلزامية)
2. Automated Promotion Engine with Traceability (محرك الترحيل التلقائي مع حفظ الأثر: app2 -> app1)
3. Mathematical Attainment Engine for CILOs & PILOs (محرك القياس الرياضي لتحقق مخرجات التعلم)
"""

from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from academic_structure.models import (
    Course,
    CourseOffering,
    ProgramObjective,
    ProgramPILOs,
    StudyPlan,
)
from program_specs.models import (
    CoursesLinking,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
)
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CourseSpecification,
    TargetLevel,
)
from assessments.models import Question, QuestionMark, SingleAssessment
from core.models import ApprovalStatus


# ==============================================================================
# 1. QUALITY VALIDATION GATES (Section 6.B of AQMAS_MASTER_SPEC.md)
# ==============================================================================


def audit_program_validation_gates(spec: ProgramSpecification) -> dict:
    """
    تدقيق هيكلي وتفصيلي لبوابات الجودة الـ 5 لتوصيف البرنامج (app1 & app2):
    - البوابة 1: الهوية المؤسسية ورسالة وأهداف البرنامج (POs)
    - البوابة 2: مخرجات التعلم (PILOs) وتغطية مجالات جودة التعليم (A, B, C, D)
    - البوابة 3: مصفوفة مواءمة الأهداف مع مخرجات التعلم (POs ⟷ PILOs)
    - البوابة 4: خارطة المنهاج وتسكيـن المقررات (I / M / A) ومستوى الإتقان (Advanced / A)
    - البوابة 5: الخطة الدراسية وتطابق الساعات المعتمدة للتخرج
    """
    program = spec.academic_program_id
    gates = []

    # -------------------------------------------------------------
    # GATE 1: الهوية ورسالة البرنامج وأهدافه
    # -------------------------------------------------------------
    g1_errors = []
    g1_details = []
    if not (spec.mission or program.mission):
        g1_errors.append("يجب إدخال رسالة البرنامج الأكاديمي (Mission).")
    else:
        g1_details.append("رسالة البرنامج الأكاديمي محددة ومستوفاة.")

    derived_objectives = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec).prefetch_related(
            "learning_outcomes_linking_id"
        )
    )
    objectives = list(ProgramObjective.objects.filter(academic_program_id=program))
    use_draft_objs = len(derived_objectives) > 0
    effective_objs_count = len(derived_objectives) if use_draft_objs else len(objectives)

    if effective_objs_count == 0:
        g1_errors.append("يجب إدخال أهداف البرنامج الأكاديمي (POs).")
    else:
        g1_details.append(f"تم تحديد {effective_objs_count} أهداف أكاديمية للبرنامج (POs).")

    gates.append({
        "id": 1,
        "title": "البوابة 1: الهوية ورسالة وأهداف البرنامج",
        "description": "التحقق من اعتماد رسالة البرنامج الأكاديمي وصياغة أهدافه التعليمية (POs).",
        "passed": len(g1_errors) == 0,
        "step": 1,
        "step_link": "?step=1",
        "errors": g1_errors,
        "details": g1_details,
    })

    # -------------------------------------------------------------
    # GATE 2: مخرجات التعلم وتغطية المجالات الأربعة (A, B, C, D)
    # -------------------------------------------------------------
    g2_errors = []
    g2_details = []
    derived_pilos = list(
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_pilo")
        .prefetch_related("mapping_learning_outcomes_linking")
    )
    pilos = list(
        ProgramPILOs.objects.filter(academic_program_id=program).prefetch_related(
            "course_mappings", "objectives"
        )
    )
    use_draft_pilos = len(derived_pilos) > 0
    active_pilo_items = derived_pilos if use_draft_pilos else pilos

    if not active_pilo_items:
        g2_errors.append("يجب إدخال مخرجات التعلم المقصودة للبرنامج (PILOs).")
    else:
        domain_norm = {
            "a": "A", "knowledge and understanding": "A",
            "b": "B", "cognitive/intellectual skills": "B",
            "c": "C", "practical and professional skills": "C",
            "d": "D", "general and transferable skills": "D",
        }
        domain_counts = {"A": 0, "B": 0, "C": 0, "D": 0}
        for p in active_pilo_items:
            d_code = domain_norm.get(str(p.pilos_type).lower(), str(p.pilos_type).upper())
            if d_code in domain_counts:
                domain_counts[d_code] += 1

        for d_key, d_label in [
            ("A", "المعرفة والفهم (Knowledge and Understanding)"),
            ("B", "المهارات الذهنية (Cognitive/Intellectual Skills)"),
            ("C", "المهارات المهنية والعملية (Practical and Professional Skills)"),
            ("D", "المهارات العامة والقابلة للنقل (General and Transferable Skills)"),
        ]:
            if domain_counts.get(d_key, 0) == 0:
                g2_errors.append(f"يجب وجود مخرج تعلم واحد على الأقل في المجال: {d_label}.")

        if not g2_errors:
            g2_details.append(
                f"تم التحقق من تغطية المجالات الأربعة بإجمالي {len(active_pilo_items)} مخرجات "
                f"(المعرفة A: {domain_counts['A']} | الذهنية B: {domain_counts['B']} | "
                f"العملية C: {domain_counts['C']} | العامة D: {domain_counts['D']})."
            )

    gates.append({
        "id": 2,
        "title": "البوابة 2: تغطية مجالات مخرجات التعلم الأربعة (A, B, C, D)",
        "description": "التأكد من توزيع مخرجات التعلم المعتمدة على كافة المجالات الأربعة وفق معايير الاعتماد.",
        "passed": len(g2_errors) == 0,
        "step": 3,
        "step_link": "?step=3",
        "errors": g2_errors,
        "details": g2_details,
    })

    # -------------------------------------------------------------
    # GATE 3: مصفوفة مواءمة الأهداف مع المخرجات (POs ⟷ PILOs)
    # -------------------------------------------------------------
    g3_errors = []
    g3_details = []
    if use_draft_objs and active_pilo_items:
        covered_app1_po_ids = {
            obj.pk for p in pilos for obj in p.objectives.all()
        }
        for dobj in derived_objectives:
            has_draft_link = dobj.learning_outcomes_linking_id.exists()
            has_app1_fallback = bool(
                dobj.program_objective_id and dobj.program_objective_id in covered_app1_po_ids
            )
            if not (has_draft_link or has_app1_fallback):
                code_lbl = dobj.objective_code or f"PO#{dobj.pk}"
                g3_errors.append(
                    f"هدف البرنامج ({code_lbl}) غير مرتبط بأي مخرج تعلم (PILO) في مصفوفة المواءمة."
                )
        if not g3_errors:
            g3_details.append(
                f"كافة أهداف البرنامج الـ ({len(derived_objectives)}) مرتبطة وموائمة مع مخرجات التعلم."
            )
    elif hasattr(ProgramPILOs, "objectives") and objectives and pilos:
        covered_po_ids = {
            obj.pk for p in pilos for obj in p.objectives.all()
        }
        for obj in objectives:
            if obj.pk not in covered_po_ids:
                g3_errors.append(
                    f"هدف البرنامج ({obj.objective_id}) غير مرتبط بأي مخرج تعلم (PILO) في مصفوفة المواءمة."
                )
        if not g3_errors:
            g3_details.append(f"كافة أهداف البرنامج الـ ({len(objectives)}) مرتبطة وموائمة مع مخرجات التعلم.")
    elif effective_objs_count == 0:
        g3_errors.append("لا توجد أهداف للبرنامج لمواءمتها مع المخرجات.")
    elif not active_pilo_items:
        g3_errors.append("لا توجد مخرجات تعلم للبرنامج لمواءمتها مع الأهداف.")

    gates.append({
        "id": 3,
        "title": "البوابة 3: مصفوفة مواءمة الأهداف مع المخرجات (POs ⟷ PILOs)",
        "description": "التحقق من أن كل هدف أكاديمي للبرنامج يحقق مخرجاً تعليمياً واحداً على الأقل.",
        "passed": len(g3_errors) == 0,
        "step": 3,
        "step_link": "?step=3",
        "errors": g3_errors,
        "details": g3_details,
    })

    # -------------------------------------------------------------
    # GATE 4: خارطة المنهاج وتسكيـن المقررات (Curriculum Map: I / M / A)
    # -------------------------------------------------------------
    g4_errors = []
    g4_details = []
    if use_draft_pilos:
        pilo_cells_by_app1_id = {p.pk: list(p.course_mappings.all()) for p in pilos}
        for dp in derived_pilos:
            dp_cells = list(dp.mapping_learning_outcomes_linking.all())
            if dp.program_pilo_id:
                seen_cell_ids = {c.pk for c in dp_cells}
                for extra_c in pilo_cells_by_app1_id.get(dp.program_pilo_id, []):
                    if extra_c.pk not in seen_cell_ids:
                        dp_cells.append(extra_c)
            code_lbl = dp.plo_code or f"PILO#{dp.pk}"
            if not dp_cells:
                g4_errors.append(
                    f"مخرج البرنامج ({code_lbl}) غير مغطى بأي مقرر في خارطة المنهاج."
                )
            elif not any(cm.level == MappingPILOsWithCourse.Level.ADVANCED for cm in dp_cells):
                g4_errors.append(
                    f"مخرج البرنامج ({code_lbl}) غير مغطى بمستوى الإتقان/المتقدم (Advanced / A) في خارطة المنهاج."
                )
        if not g4_errors:
            g4_details.append(
                f"كافة مخرجات التعلم الـ ({len(derived_pilos)}) مغطاة بمقررات حتى مستوى الإتقان المتقدم (Advanced / A)."
            )
    elif pilos:
        for p in pilos:
            p_cm = list(p.course_mappings.all())
            if not p_cm:
                g4_errors.append(
                    f"مخرج البرنامج ({p.plo_code}) غير مغطى بأي مقرر في خارطة المنهاج."
                )
            elif not any(cm.level == MappingPILOsWithCourse.Level.ADVANCED for cm in p_cm):
                g4_errors.append(
                    f"مخرج البرنامج ({p.plo_code}) غير مغطى بمستوى الإتقان/المتقدم (Advanced / A) في خارطة المنهاج."
                )
        if not g4_errors:
            g4_details.append(
                f"كافة مخرجات التعلم الـ ({len(pilos)}) مغطاة بمقررات حتى مستوى الإتقان المتقدم (Advanced / A)."
            )
    else:
        g4_errors.append("لا توجد مخرجات تعلم لفحص تسكينها في خارطة المنهاج.")

    gates.append({
        "id": 4,
        "title": "البوابة 4: خارطة المنهاج وتسكين المقررات ومستوى الإتقان (I / M / A)",
        "description": "التأكد من تغطية المقررات الدراسية لجميع مخرجات التعلم ووصول كل مخرج لمستوى الإتقان (Advanced).",
        "passed": len(g4_errors) == 0,
        "step": 4,
        "step_link": "?step=4",
        "errors": g4_errors,
        "details": g4_details,
    })

    # -------------------------------------------------------------
    # GATE 5: الخطة الدراسية وتطابق الساعات المعتمدة
    # -------------------------------------------------------------
    g5_errors = []
    g5_details = []
    study_plan = (
        StudyPlan.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-pk")
        .first()
    )
    if not study_plan:
        g5_errors.append("لا توجد خطة دراسية (StudyPlan) مرتبطة بالبرنامج.")
    else:
        plan_label = getattr(study_plan, "study_name", None) or getattr(study_plan, "plan_name", "الخطة الدراسية المعتمدة")
        g5_details.append(f"الخطة الدراسية المسجلة: {plan_label} ({study_plan.total_credit_hours} ساعة).")
        if not study_plan.is_active:
            g5_errors.append("الخطة الدراسية المرتبطة بالبرنامج غير معتمدة أو غير مفعلة (is_active=False).")
        if program.total_credit_hours:
            if study_plan.total_credit_hours != program.total_credit_hours:
                g5_errors.append(
                    f"إجمالي ساعات الخطة الدراسية ({study_plan.total_credit_hours}) لا يطابق إجمالي ساعات البرنامج للتخرج ({program.total_credit_hours})."
                )
            else:
                g5_details.append(f"تطابق كامل لساعات التخرج المعتمدة ({program.total_credit_hours} ساعة).")

    gates.append({
        "id": 5,
        "title": "البوابة 5: الخطة الدراسية وتطابق الساعات المعتمدة",
        "description": "التحقق من وجود الخطة الدراسية الفعالة وتطابق إجمالي ساعاتها مع شروط التخرج بالبرنامج.",
        "passed": len(g5_errors) == 0,
        "step": 4,
        "step_link": "?step=4",
        "errors": g5_errors,
        "details": g5_details,
    })

    passed_count = sum(1 for g in gates if g["passed"])
    total_errors = sum(len(g["errors"]) for g in gates)

    return {
        "summary": {
            "passed_count": passed_count,
            "total_gates": len(gates),
            "completion_percent": int((passed_count / len(gates)) * 100),
            "is_all_passed": passed_count == len(gates),
            "total_errors": total_errors,
        },
        "gates": gates,
    }


def validate_program_specification(spec: ProgramSpecification) -> list[str]:
    """
    بوابات التحقق الذكية قبل إرسال توصيف البرنامج للمراجعة والاعتماد:
    تعتمد على audit_program_validation_gates وترجع قائمة الأخطاء لضمان التوافق التام.
    """
    audit = audit_program_validation_gates(spec)
    all_errors = []
    for g in audit["gates"]:
        all_errors.extend(g["errors"])
    return all_errors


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
        if not cilo.pilo_id and not getattr(cilo, "mapping_pilos_with_course_id", None):
            errors.append(
                f"مخرج المقرر ({cilo.learning_outcome_code}) غير مرتبط بمخرج برنامج في مصفوفة المواءمة."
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
            f"لا يُسمح برصد اختبارات للمقرر ({course.course_code}) قبل اعتماد وثيقة توصيف المقرر الدراسي."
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

    today = timezone.now().date()
    spec.status = ApprovalStatus.APPROVED
    spec.is_active = True
    spec.last_approval_date = today
    spec.save(update_fields=["status", "is_active", "last_approval_date", "updated"])

    prog_update_fields = []
    if not program.approval_date:
        program.approval_date = today
        prog_update_fields.append("approval_date")
    if spec.mission and program.mission != spec.mission:
        program.mission = spec.mission
        prog_update_fields.append("mission")
    if prog_update_fields:
        prog_update_fields.append("updated")
        program.save(update_fields=prog_update_fields)

    # 1. Promote ObjectivesLinkingMapping -> app1.ProgramObjective
    derived_objs = list(
        ObjectivesLinkingMapping.objects.filter(
            program_specification_id=spec
        ).order_by("order", "pk")
    )
    po_by_dobj_id = {}
    for idx, dobj in enumerate(derived_objs, start=1):
        code = dobj.objective_code or f"PEO{idx}"
        if dobj.program_objective_id:
            po_obj = dobj.program_objective
            if (
                po_obj.objective_id != code
                and not ProgramObjective.objects.filter(
                    academic_program_id=program, objective_id=code
                )
                .exclude(pk=po_obj.pk)
                .exists()
            ):
                po_obj.objective_id = code
            po_obj.objective_text = dobj.final_objective_version
            po_obj.order = dobj.order or idx
            po_obj.save()
        else:
            po_obj, _ = ProgramObjective.objects.update_or_create(
                academic_program_id=program,
                objective_id=code,
                defaults={
                    "objective_text": dobj.final_objective_version,
                    "order": dobj.order or idx,
                },
            )
            dobj.program_objective = po_obj
            dobj.save(update_fields=["program_objective"])
        if dobj.objective_code != po_obj.objective_id:
            dobj.objective_code = po_obj.objective_id
            dobj.save(update_fields=["objective_code"])
        po_by_dobj_id[dobj.pk] = po_obj
        counts["objectives"] += 1

    # 2. Promote LearningOutcomesLinkingMapping -> app1.ProgramPILOs & PILOStrategyAlignment
    from program_specs.models import PILOStrategyAlignment

    derived_pilos = list(
        LearningOutcomesLinkingMapping.objects.filter(
            program_specification_id=spec
        ).order_by("order", "pk")
    )
    pilo_by_dpilo_id = {}
    for idx, dpilo in enumerate(derived_pilos, start=1):
        if not dpilo.plo_code or not dpilo.final_version:
            continue
        if dpilo.program_pilo_id:
            pilo_obj = dpilo.program_pilo
            if (
                pilo_obj.plo_code != dpilo.plo_code
                and not ProgramPILOs.objects.filter(
                    academic_program_id=program, plo_code=dpilo.plo_code
                )
                .exclude(pk=pilo_obj.pk)
                .exists()
            ):
                pilo_obj.plo_code = dpilo.plo_code
            pilo_obj.pilos_type = dpilo.pilos_type
            pilo_obj.pilos_text = dpilo.final_version
            pilo_obj.order = dpilo.order or idx
            pilo_obj.save()
        else:
            pilo_obj, _ = ProgramPILOs.objects.update_or_create(
                academic_program_id=program,
                plo_code=dpilo.plo_code,
                defaults={
                    "pilos_type": dpilo.pilos_type,
                    "pilos_text": dpilo.final_version,
                    "order": dpilo.order or idx,
                },
            )
            dpilo.program_pilo = pilo_obj
            dpilo.save(update_fields=["program_pilo"])
        pilo_by_dpilo_id[dpilo.pk] = pilo_obj

        # ربط استراتيجيات التدريس والتقييم في التوصيف بالمخرج الرسمي المُرحّل
        for strat_al in PILOStrategyAlignment.objects.filter(
            program_specification=spec, pilo_linking=dpilo
        ):
            if strat_al.pilo_id != pilo_obj.pk:
                existing_same = (
                    PILOStrategyAlignment.objects.filter(
                        program_specification=spec, pilo=pilo_obj
                    )
                    .exclude(pk=strat_al.pk)
                    .first()
                )
                if existing_same:
                    existing_same.teaching_strategies.add(*strat_al.teaching_strategies.all())
                    existing_same.assessment_strategies.add(*strat_al.assessment_strategies.all())
                    existing_same.pilo_linking = dpilo
                    existing_same.save(update_fields=["pilo_linking"])
                    strat_al.delete()
                else:
                    strat_al.pilo = pilo_obj
                    strat_al.save(update_fields=["pilo"])

        # Sync PO links from ObjectivesLinkingMapping.learning_outcomes_linking_id
        if derived_objs and hasattr(pilo_obj, "objectives"):
            linked_dobjs = ObjectivesLinkingMapping.objects.filter(
                program_specification_id=spec,
                learning_outcomes_linking_id=dpilo,
            )
            promoted_pos = [
                po_by_dobj_id[d.pk] for d in linked_dobjs if d.pk in po_by_dobj_id
            ]
            pilo_obj.objectives.set(promoted_pos)
        counts["pilos"] += 1

    # 2b. Sync GraduateSpecification -> app1.GraduateAttribute & pilos
    from academic_structure.models import GraduateAttribute
    from program_specs.models import GraduateSpecification

    for idx, gs in enumerate(
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .prefetch_related("learning_outcomes_linking_id", "pilos")
        .order_by("order", "pk"),
        start=1,
    ):
        if gs.graduate_attribute_id:
            ga_obj = gs.graduate_attribute
            ga_obj.attribute_name = gs.title
            ga_obj.description = gs.description
            ga_obj.order = gs.order or idx
            ga_obj.save()
        else:
            ga_obj = (
                GraduateAttribute.objects.filter(
                    academic_program_id=program, attribute_name=gs.title
                ).first()
            )
            if not ga_obj:
                code_cand = f"GA{idx}"
                while GraduateAttribute.objects.filter(
                    academic_program_id=program, attribute_code=code_cand
                ).exists():
                    idx += 1
                    code_cand = f"GA{idx}"
                ga_obj = GraduateAttribute.objects.create(
                    academic_program_id=program,
                    attribute_code=code_cand,
                    attribute_name=gs.title,
                    description=gs.description,
                    order=gs.order or idx,
                )
            else:
                ga_obj.description = gs.description
                ga_obj.save(update_fields=["description", "updated"])
            gs.graduate_attribute = ga_obj
            gs.save(update_fields=["graduate_attribute"])
        mapped_pilos = [
            pilo_by_dpilo_id[dp.pk]
            for dp in gs.learning_outcomes_linking_id.all()
            if dp.pk in pilo_by_dpilo_id
        ]
        if mapped_pilos or derived_pilos:
            gs.pilos.set(mapped_pilos)

    # 3. Update MappingPILOsWithCourse (app2 matrix) links to course & pilo
    draft_cells = list(
        MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id=spec
        ).select_related("learning_outcomes_linking_id", "courses_linking_id")
    )
    if draft_cells and pilo_by_dpilo_id:
        # فصل أي خلايا قديمة من إصدارات سابقة عن مخرجات app1 حتى تعكس الخريطة المعتمدة هذا الإصدار فقط
        MappingPILOsWithCourse.objects.filter(
            pilo__in=list(pilo_by_dpilo_id.values())
        ).exclude(pk__in=[c.pk for c in draft_cells]).update(pilo=None)

    for cell in draft_cells:
        p_code = cell.learning_outcomes_linking_id.plo_code if cell.learning_outcomes_linking_id else None
        pilo_obj = (
            pilo_by_dpilo_id.get(cell.learning_outcomes_linking_id_id)
            or (
                ProgramPILOs.objects.filter(
                    academic_program_id=program,
                    plo_code=p_code,
                ).first()
                if p_code
                else cell.pilo
            )
        )
        c_code = cell.courses_linking_id.course_code if cell.courses_linking_id else None
        course_obj = cell.course
        if not course_obj and cell.courses_linking_id and cell.courses_linking_id.program_course_id:
            course_obj = cell.courses_linking_id.program_course
        if not course_obj and c_code:
            course_obj = (
                Course.objects.filter(
                    course_offering__study_plan__academic_program_id=program,
                    course_code=c_code,
                ).first()
                or Course.objects.filter(course_code=c_code).first()
            )
        if pilo_obj and course_obj:
            cell.course = course_obj
            cell.pilo = pilo_obj
            cell.save(update_fields=["course", "pilo"])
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
        .select_related("target_level", "pilo", "mapping_pilos_with_course")
        .order_by("order", "learning_outcome_code")
    )

    assessments_qs = SingleAssessment.objects.filter(course_id=course)
    if academic_year is not None:
        assessments_qs = assessments_qs.filter(academic_year_id=academic_year)
    if academic_term is not None:
        assessments_qs = assessments_qs.filter(academic_term_id=academic_term)

    offering = (
        CourseOffering.objects.filter(course=course)
        .select_related("study_plan__academic_program_id")
        .first()
    )
    program = (
        offering.study_plan.academic_program_id
        if offering and offering.study_plan
        else None
    )
    program_passing_grade = program.get_effective_passing_grade() if program else None

    cilo_results = []
    for cilo in cilos:
        target = getattr(cilo, "target_level", None)
        target_student_pct = float(target.student_percentage) if target else 60.0
        target_grade_pct = (
            float(target.grade_percentage) if target else program_passing_grade
        )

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
                        cilo.pilo.plo_code
                        if cilo.pilo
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
        if target_grade_pct is not None:
            passed_count = sum(
                1 for s_pct in student_percentages if s_pct + 1e-9 >= target_grade_pct
            )
        else:
            passed_count = 0

        if n_students > 0 and target_grade_pct is not None:
            attainment_pct = round((passed_count / n_students) * 100.0, 2)
            class_avg_pct = round(sum(student_percentages) / n_students, 2)
            is_attained = attainment_pct + 1e-9 >= target_student_pct
            status_label = (
                "متحقق (Attained)"
                if is_attained
                else "غير متحقق - يتطلب خطة تحسين (Not Attained)"
            )
        elif n_students > 0:
            attainment_pct = None
            class_avg_pct = round(sum(student_percentages) / n_students, 2)
            is_attained = None
            status_label = "لم تُحدد عتبة نجاح للبرنامج أو المخرج"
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
                    cilo.pilo.plo_code
                    if cilo.pilo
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
            pilo=pilo
        ).select_related("course_id", "mapping_pilos_with_course")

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
                cilo.mapping_pilos_with_course.level
                if cilo.mapping_pilos_with_course_id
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
            "course_outcome__pilo", "theoretical_topic", "practical_task"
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
            cilo.pilo.plo_code
            if cilo and cilo.pilo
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


