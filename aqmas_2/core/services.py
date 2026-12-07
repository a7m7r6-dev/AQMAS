"""
AQMAS Core Services:
1. Quality Validation Gates (بوابات التحقق الذكية الإلزامية داخل program_specs)
2. Automated Smart Promotion Engine (محرك الاعتماد والترحيل التلقائي الذكي: program_specs ➔ academic_structure)
3. Mathematical Attainment Engine for CILOs & PILOs (محرك القياس الرياضي لتحقق مخرجات التعلم)
"""

from decimal import Decimal
import re
from django.db import transaction
from django.db.models import ProtectedError, Q, Sum
from django.utils import timezone

from academic_structure.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AssessmentStrategy,
    Course,
    CourseOffering,
    Domain as AcadDomain,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)
from program_specs.models import (
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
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
    تدقيق هيكلي وتفصيلي لبوابات الجودة الـ 5 لوثيقة توصيف البرنامج (معزول 100% داخل program_specs):
    - البوابة 1: الهوية المؤسسية ورسالة وأهداف البرنامج (POs)
    - البوابة 2: مخرجات التعلم (PILOs) وتغطية المجالات الأربعة (A, B, C, D)
    - البوابة 3: مصفوفة مواءمة الأهداف مع مخرجات التعلم (POs ⟷ PILOs)
    - البوابة 4: خارطة المنهاج وتسكين المقررات (I / P / M/A) ومستوى الإتقان المتقدم (M/A)
    - البوابة 5: الخطة الدراسية والمقررات الموصّفة وتطابق الساعات المعتمدة داخل الإصدار
    """
    gates = []

    # -------------------------------------------------------------
    # GATE 1: الهوية ورسالة البرنامج وأهدافه (داخل program_specs فقط)
    # -------------------------------------------------------------
    g1_errors = []
    g1_details = []
    g1_warnings = []
    if not (spec.mission or "").strip():
        g1_errors.append("يجب إدخال رسالة البرنامج الأكاديمي (Mission) في الخطوة 1.")
    else:
        g1_details.append("رسالة البرنامج الأكاديمي محددة ومستوفاة.")

    derived_objectives = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "objective_code", "pk")
    )
    if not derived_objectives:
        g1_errors.append("يجب صياغة أهداف البرنامج الأكاديمي (POs) في الخطوة 4.")
    else:
        g1_details.append(f"تمت صياغة {len(derived_objectives)} أهداف أكاديمية للبرنامج (POs).")
        seen_po_codes: dict[str, int] = {}
        dup_po_codes: list[str] = []
        for dobj in derived_objectives:
            c_norm = (dobj.objective_code or "").strip().upper()
            if not c_norm:
                continue
            seen_po_codes[c_norm] = seen_po_codes.get(c_norm, 0) + 1
            if seen_po_codes[c_norm] == 2:
                dup_po_codes.append(c_norm)
        if dup_po_codes:
            g1_errors.append(
                f"توجد رموز أهداف برنامج مكررة داخل الوثيقة ({'، '.join(dup_po_codes)})؛ يجب أن يكون لكل هدف رمز فريد."
            )

    gates.append({
        "id": 1,
        "title": "البوابة 1: الهوية ورسالة وأهداف البرنامج",
        "description": "التحقق من صياغة رسالة البرنامج الأكاديمي وأهدافه التعليمية (POs) داخل وثيقة التوصيف.",
        "passed": len(g1_errors) == 0,
        "step": 1 if not (spec.mission or "").strip() else 4,
        "step_link": "?step=1",
        "errors": g1_errors,
        "details": g1_details,
        "warnings": g1_warnings,
    })

    # -------------------------------------------------------------
    # GATE 2: مخرجات التعلم وتغطية المجالات الأربعة (A, B, C, D)
    # -------------------------------------------------------------
    g2_errors = []
    g2_details = []
    g2_warnings = []
    derived_pilos = list(
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        .prefetch_related("mapping_learning_outcomes_linking")
        .order_by("pilos_type", "plo_code", "pk")
    )

    if not derived_pilos:
        g2_errors.append("يجب صياغة مخرجات التعلم المقصودة للبرنامج (PILOs) في الخطوة 4.")
    else:
        domain_counts = {"A": 0, "B": 0, "C": 0, "D": 0}
        seen_pilo_codes: dict[str, int] = {}
        dup_pilo_codes: list[str] = []
        for p in derived_pilos:
            d_code = p.domain_code
            if d_code in domain_counts:
                domain_counts[d_code] += 1
            p_norm = (p.plo_code or "").strip().upper()
            if p_norm:
                seen_pilo_codes[p_norm] = seen_pilo_codes.get(p_norm, 0) + 1
                if seen_pilo_codes[p_norm] == 2:
                    dup_pilo_codes.append(p_norm)

        if dup_pilo_codes:
            g2_errors.append(
                f"توجد رموز مخرجات تعلم (PILOs) مكررة داخل الوثيقة ({'، '.join(dup_pilo_codes)})؛ يجب أن يكون لكل مخرج رمز فريد."
            )

        for d_key, d_label in [
            ("A", "المعرفة والفهم (Knowledge and Understanding)"),
            ("B", "المهارات الذهنية (Cognitive/Intellectual Skills)"),
            ("C", "المهارات المهنية والعملية (Practical and Professional Skills)"),
            ("D", "المهارات العامة والقابلة للنقل (General and Transferable Skills)"),
        ]:
            if domain_counts.get(d_key, 0) == 0:
                g2_errors.append(f"يجب وجود مخرج تعلم واحد على الأقل في المجال ({d_key}): {d_label}.")

        if not g2_errors:
            g2_details.append(
                f"تم التحقق من تغطية المجالات الأربعة بإجمالي {len(derived_pilos)} مخرجات "
                f"(المعرفة A: {domain_counts['A']} | الذهنية B: {domain_counts['B']} | "
                f"العملية C: {domain_counts['C']} | العامة D: {domain_counts['D']})."
            )

    # فحص تكرار رموز سمات الخريج (GAs) وتحذير مواءمة GA × PILO
    spec_gas = list(
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "attribute_code", "pk")
    )
    if spec_gas:
        seen_ga_codes: dict[str, int] = {}
        dup_ga_codes: list[str] = []
        valid_pilo_ids_for_ga = {dp.pk for dp in derived_pilos}
        unlinked_gas: list[str] = []
        for gs in spec_gas:
            g_norm = (gs.attribute_code or "").strip().upper()
            if g_norm:
                seen_ga_codes[g_norm] = seen_ga_codes.get(g_norm, 0) + 1
                if seen_ga_codes[g_norm] == 2:
                    dup_ga_codes.append(g_norm)
            ga_pilo_ids = {l.pk for l in gs.learning_outcomes_linking_id.all()}
            if valid_pilo_ids_for_ga and not (ga_pilo_ids & valid_pilo_ids_for_ga):
                unlinked_gas.append(gs.attribute_code or gs.title[:30])
        if dup_ga_codes:
            g2_errors.append(
                f"توجد رموز سمات خريج (GAs) مكررة داخل الوثيقة ({'، '.join(dup_ga_codes)})؛ يجب أن يكون لكل سمة رمز فريد."
            )
        if unlinked_gas:
            g2_warnings.append(
                f"تنبيه مواءمة: سمات الخريج ({'، '.join(unlinked_gas[:5])}) غير مرتبطة بأي مخرج تعلم (PILO) في مصفوفة GA × PILO."
            )

    gates.append({
        "id": 2,
        "title": "البوابة 2: تغطية مجالات مخرجات التعلم الأربعة (A, B, C, D)",
        "description": "التأكد من توزيع مخرجات التعلم المصاغة على كافة المجالات الأربعة وفق معايير الاعتماد.",
        "passed": len(g2_errors) == 0,
        "step": 4,
        "step_link": "?step=4",
        "errors": g2_errors,
        "details": g2_details,
        "warnings": g2_warnings,
    })

    # -------------------------------------------------------------
    # GATE 3: مصفوفة مواءمة الأهداف مع المخرجات (POs ⟷ PILOs)
    # -------------------------------------------------------------
    g3_errors = []
    g3_details = []
    g3_warnings = []
    if derived_objectives and derived_pilos:
        valid_lol_ids = {dp.pk for dp in derived_pilos}
        for dobj in derived_objectives:
            linked_ids = {l.pk for l in dobj.learning_outcomes_linking_id.all()}
            if not (linked_ids & valid_lol_ids):
                code_lbl = dobj.objective_code or f"PO#{dobj.pk}"
                g3_errors.append(
                    f"هدف البرنامج ({code_lbl}) غير مرتبط بأي مخرج تعلم (PILO) في مصفوفة المواءمة."
                )
        if not g3_errors:
            g3_details.append(
                f"كافة أهداف البرنامج الـ ({len(derived_objectives)}) مرتبطة ومواءَمة مع مخرجات التعلم."
            )

        # تنبيه غير حاصر (Warning) حول تغطية مصفوفة PILO × استراتيجيات التدريس والتقييم
        psa_by_lol = {
            psa.pilo_linking_id: psa
            for psa in PILOStrategyAlignment.objects.filter(program_specification=spec).prefetch_related(
                "spec_teaching_strategies", "spec_assessment_strategies"
            )
            if psa.pilo_linking_id
        }
        missing_ts_pilos = []
        missing_as_pilos = []
        for dp in derived_pilos:
            psa = psa_by_lol.get(dp.pk)
            lbl = dp.plo_code or f"PILO#{dp.pk}"
            if not psa or not psa.spec_teaching_strategies.all():
                missing_ts_pilos.append(lbl)
            if not psa or not psa.spec_assessment_strategies.all():
                missing_as_pilos.append(lbl)
        if missing_ts_pilos:
            g3_warnings.append(
                f"تنبيه استراتيجيات التدريس: المخرجات ({'، '.join(missing_ts_pilos[:6])}) غير مرتبطة باستراتيجيات تدريس في مصفوفة PILO × Strategies."
            )
        if missing_as_pilos:
            g3_warnings.append(
                f"تنبيه استراتيجيات التقييم: المخرجات ({'، '.join(missing_as_pilos[:6])}) غير مرتبطة باستراتيجيات تقييم في مصفوفة PILO × Strategies."
            )
    elif not derived_objectives:
        g3_errors.append("لا توجد أهداف للبرنامج لمواءمتها مع المخرجات.")
    elif not derived_pilos:
        g3_errors.append("لا توجد مخرجات تعلم للبرنامج لمواءمتها مع الأهداف.")

    gates.append({
        "id": 3,
        "title": "البوابة 3: مصفوفة مواءمة الأهداف مع المخرجات (POs ⟷ PILOs)",
        "description": "التحقق من أن كل هدف أكاديمي للبرنامج يحقق مخرجاً تعليمياً واحداً على الأقل.",
        "passed": len(g3_errors) == 0,
        "step": 4,
        "step_link": "?step=4",
        "errors": g3_errors,
        "details": g3_details,
        "warnings": g3_warnings,
    })

    # -------------------------------------------------------------
    # GATE 4: خارطة المنهاج وتسكين المقررات (I / P / M/A)
    # -------------------------------------------------------------
    g4_errors = []
    g4_details = []
    g4_warnings = []
    spec_course_ids = set(
        CoursesLinking.objects.filter(program_specification_id=spec).values_list("pk", flat=True)
    )
    if derived_pilos:
        cells_by_lol: dict[int, list[MappingPILOsWithCourse]] = {}
        for cm in MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id=spec,
            courses_linking_id_id__in=spec_course_ids,
        ):
            cells_by_lol.setdefault(cm.learning_outcomes_linking_id_id, []).append(cm)

        for dp in derived_pilos:
            dp_cells = cells_by_lol.get(dp.pk, [])
            code_lbl = dp.plo_code or f"PILO#{dp.pk}"
            if not dp_cells:
                g4_errors.append(
                    f"مخرج البرنامج ({code_lbl}) غير مغطى بأي مقرر في خارطة المنهاج."
                )
            elif not any(cm.level == MappingPILOsWithCourse.Level.ADVANCED for cm in dp_cells):
                g4_errors.append(
                    f"مخرج البرنامج ({code_lbl}) غير مغطى بمستوى الإتقان المتقدم (M/A) في خارطة المنهاج."
                )
        if not g4_errors:
            g4_details.append(
                f"كافة مخرجات التعلم الـ ({len(derived_pilos)}) مغطاة بمقررات حتى مستوى الإتقان المتقدم (M/A)."
            )
    else:
        g4_errors.append("لا توجد مخرجات تعلم لفحص تسكينها في خارطة المنهاج.")

    gates.append({
        "id": 4,
        "title": "البوابة 4: خارطة المنهاج وتسكين المقررات ومستوى الإتقان (I / P / M/A)",
        "description": "التأكد من تغطية المقررات الموصّفة لجميع مخرجات التعلم ووصول كل مخرج للمستوى المتقدم (M/A).",
        "passed": len(g4_errors) == 0,
        "step": 5,
        "step_link": "?step=5",
        "errors": g4_errors,
        "details": g4_details,
        "warnings": g4_warnings,
    })

    # -------------------------------------------------------------
    # GATE 5: المقررات الموصّفة والمجالات وتطابق الساعات المعتمدة داخل الإصدار
    # -------------------------------------------------------------
    g5_errors = []
    g5_details = []
    g5_warnings = []
    spec_courses = list(
        CoursesLinking.objects.filter(program_specification_id=spec).select_related("domain_id")
    )
    if not spec_courses:
        g5_errors.append("يجب صياغة وإضافة مقررات الخطة الدراسية في الخطوة 5.")
    else:
        total_ch = spec.compute_total_credit_hours()
        plan_courses_cnt = sum(
            1 for c in spec_courses if c.elective_mode != CoursesLinking.ElectiveMode.ELECTIVE_OPTION
        )
        g5_details.append(
            f"إجمالي المقررات الموصّفة في الإصدار: {len(spec_courses)} مقرراً ({plan_courses_cnt} ضمن الخطة بمجموع {total_ch:g} ساعة معتمدة)."
        )
        if total_ch <= Decimal("0"):
            g5_errors.append("إجمالي الساعات المعتمدة للمقررات الموصّفة يجب أن يكون أكبر من صفر.")
        if spec.target_credit_hours is not None and spec.target_credit_hours > Decimal("0"):
            if total_ch != spec.target_credit_hours:
                g5_errors.append(
                    f"إجمالي ساعات المقررات الموصّفة ({total_ch:g}) لا يطابق الساعات المستهدفة للتخرج في الوثيقة ({spec.target_credit_hours:g})."
                )
            else:
                g5_details.append(f"تطابق كامل مع ساعات التخرج المستهدفة ({spec.target_credit_hours:g} ساعة).")

        # فحص عدم تكرار رموز المقررات داخل الوثيقة الواحدة
        seen_course_codes: dict[str, int] = {}
        dup_course_codes: list[str] = []
        for c in spec_courses:
            cc_norm = (c.course_code or "").strip().upper()
            if cc_norm:
                seen_course_codes[cc_norm] = seen_course_codes.get(cc_norm, 0) + 1
                if seen_course_codes[cc_norm] == 2:
                    dup_course_codes.append(cc_norm)
        if dup_course_codes:
            g5_errors.append(
                f"توجد رموز مقررات مكررة داخل الوثيقة ({'، '.join(dup_course_codes[:8])})؛ يجب أن يكون لكل مقرر رمز فريد."
            )

        # فحص وجود خيار اختياري واحد على الأقل لكل خانة اختياري (PLAN_SLOT)
        option_parent_ids = {
            c.parent_elective_course_id
            for c in spec_courses
            if c.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION
            and c.parent_elective_course_id
        }
        for c in spec_courses:
            if (
                c.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT
                and c.pk not in option_parent_ids
            ):
                slot_lbl = c.course_code or c.final_course_name or f"#{c.pk}"
                g5_errors.append(
                    f"خانة المقرر الاختياري في الخطة ({slot_lbl}) لا تحتوي على أي خيارات اختيارية فرعية مرتبطة بها."
                )

        # التحقق من قاعدة حد الـ 9 مقررات كحد أقصى لكل مجال علمي
        dom_counts: dict[int, int] = {}
        dom_names: dict[int, str] = {}
        for c in spec_courses:
            if c.domain_id_id and c.elective_mode != CoursesLinking.ElectiveMode.PLAN_SLOT:
                dom_counts[c.domain_id_id] = dom_counts.get(c.domain_id_id, 0) + 1
                dom_names[c.domain_id_id] = str(c.domain_id)
        for did, cnt in dom_counts.items():
            if cnt > 9:
                g5_errors.append(
                    f"المجال العلمي ({dom_names[did]}) يحتوي على ({cnt}) مقررات، والحد الأقصى المسموح به هو 9 مقررات فقط."
                )

    gates.append({
        "id": 5,
        "title": "البوابة 5: الخطة الدراسية الموصّفة وتطابق الساعات المعتمدة",
        "description": "التحقق من اكتمال المقررات الموصّفة، وتطابق مجموع ساعاتها المعتمدة، والالتزام بحد الـ 9 مقررات لكل مجال.",
        "passed": len(g5_errors) == 0,
        "step": 5,
        "step_link": "?step=5",
        "errors": g5_errors,
        "details": g5_details,
        "warnings": g5_warnings,
    })

    passed_count = sum(1 for g in gates if g["passed"])
    total_errors = sum(len(g["errors"]) for g in gates)
    total_warnings = sum(len(g.get("warnings", [])) for g in gates)

    return {
        "summary": {
            "passed_count": passed_count,
            "total_gates": len(gates),
            "completion_percent": int((passed_count / len(gates)) * 100),
            "is_all_passed": passed_count == len(gates),
            "total_errors": total_errors,
            "total_warnings": total_warnings,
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
# 2. AUTOMATED SMART PROMOTION ENGINE (program_specs ➔ academic_structure)
# ==============================================================================

_LEVEL_AR_NAMES = {
    1: "المستوى الأول",
    2: "المستوى الثاني",
    3: "المستوى الثالث",
    4: "المستوى الرابع",
    5: "المستوى الخامس",
    6: "المستوى السادس",
}
_SEM_AR_NAMES = {1: "الفصل الأول", 2: "الفصل الثاني"}


def _parse_promising_job_lines(raw_text: str | None) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    if not raw_text:
        return items
    for raw in raw_text.splitlines():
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
        title = title.strip()[:150]
        if title:
            items.append((title, desc.strip()))
    return items


def _degree_awarded_matches_type(
    degree_awarded: str | None, degree_type: str | None
) -> bool:
    """التحقق مما إذا كان المسمى الحالي للدرجة العلمية يطابق درجة التوصيف (مثل الحفاظ على 'بكالوريوس العلوم')."""
    txt = (degree_awarded or "").strip().lower()
    dtype = (degree_type or "").strip().lower()
    if not txt or not dtype:
        return False
    if dtype == "bachelor's degree":
        return any(k in txt for k in ("بكالوريوس", "bachelor", "b.sc", "bsc", "b.s", "b.a"))
    if dtype == "master's":
        return any(k in txt for k in ("ماجستير", "master", "m.sc", "msc", "m.a"))
    if dtype == "doctorate":
        return any(k in txt for k in ("دكتوراه", "doctor", "ph.d", "phd"))
    if dtype == "higher diploma":
        return any(k in txt for k in ("دبلوم عال", "الدبلوم العال", "higher diploma", "postgraduate diploma"))
    if dtype == "diploma":
        if any(k in txt for k in ("دبلوم عال", "الدبلوم العال", "higher diploma")):
            return False
        return any(k in txt for k in ("دبلوم", "diploma"))
    return False


def _normalize_facility_type(raw: str | None) -> str:
    """مواءمة نوع المرفق المُرحّل إلى أحد اختيارات FacilityRequired.FacilityType المعتمدة."""
    val = (raw or "").strip()
    if not val:
        return FacilityRequired.FacilityType.OTHER
    if val in FacilityRequired.FacilityType.values:
        return val
    low = val.lower()
    mapping = {
        "learning resources": FacilityRequired.FacilityType.LEARNING_RESOURCES,
        "مصادر تعلم": FacilityRequired.FacilityType.LEARNING_RESOURCES,
        "مصادر التعلم": FacilityRequired.FacilityType.LEARNING_RESOURCES,
        "equipment & tools": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "equipment and tools": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "تجهيزات وأدوات": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "تجهيزات ومعدات": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "lab": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "laboratory": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "مختبر": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "معمل / مختبر": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "classroom": FacilityRequired.FacilityType.CLASSROOM,
        "lecture hall": FacilityRequired.FacilityType.LECTURE_HALL,
        "smart classroom": FacilityRequired.FacilityType.SMART_CLASSROOM,
        "seminar room": FacilityRequired.FacilityType.SEMINAR_ROOM,
        "library": FacilityRequired.FacilityType.LIBRARY,
        "e-library": FacilityRequired.FacilityType.E_LIBRARY,
        "workshop": FacilityRequired.FacilityType.WORKSHOP,
        "ورشة": FacilityRequired.FacilityType.WORKSHOP,
        "clinic": FacilityRequired.FacilityType.CLINIC,
        "عيادة / مختبر سريري": FacilityRequired.FacilityType.CLINIC,
        "training center": FacilityRequired.FacilityType.TRAINING_CENTER,
        "server room": FacilityRequired.FacilityType.SERVER_ROOM,
        "media center": FacilityRequired.FacilityType.MEDIA_CENTER,
        "other": FacilityRequired.FacilityType.OTHER,
    }
    if low in mapping:
        return mapping[low]
    if "مختبر" in val or "معمل" in val or "lab" in low:
        return FacilityRequired.FacilityType.PROGRAMMING_LAB
    if "مكتبة" in val or "library" in low or "مصادر" in val or "learning resource" in low:
        return FacilityRequired.FacilityType.LEARNING_RESOURCES
    if "تجهيز" in val or "أدوات" in val or "معدات" in val or "equipment" in low:
        return FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS
    if "قاعة" in val or "classroom" in low or "hall" in low:
        return FacilityRequired.FacilityType.CLASSROOM
    if "ورشة" in val or "workshop" in low:
        return FacilityRequired.FacilityType.WORKSHOP
    if "عيادة" in val or "سريري" in val or "clinic" in low:
        return FacilityRequired.FacilityType.CLINIC
    if "تدريب" in val or "training" in low:
        return FacilityRequired.FacilityType.TRAINING_CENTER
    return FacilityRequired.FacilityType.OTHER


def _normalize_assessment_type(raw: str | None) -> str:
    """مواءمة الجهة المقيمة المُرحّلة إلى أحد اختيارات ProgramAssessment.AssessmentType المعتمدة."""
    val = (raw or "").strip()
    if not val:
        return ProgramAssessment.AssessmentType.OTHER
    if val in ProgramAssessment.AssessmentType.values:
        return val
    low = val.lower()
    if "quality assurance" in low or "ضمان الجودة" in val or "مركز الجودة" in val:
        return ProgramAssessment.AssessmentType.QA_CENTER_AND_DEPT
    if "dean" in low or "العميد" in val:
        return ProgramAssessment.AssessmentType.DEAN_AND_PROFESSORS
    if "labor market" in low or "سوق العمل" in val:
        return ProgramAssessment.AssessmentType.LABOR_MARKET_REPS
    if "graduate" in low or "خريج" in val or "الخريجون" in val:
        return ProgramAssessment.AssessmentType.GRADUATES
    if "student" in low or "طلبة" in val or "الطلبة" in val or "طلاب" in val:
        return ProgramAssessment.AssessmentType.LAST_LEVEL_STUDENTS
    if "staff" in low or "professor" in low or "أعضاء هيئة التدريس" in val or "التدريس" in val:
        return ProgramAssessment.AssessmentType.ACADEMIC_STAFF
    if "employer" in low or "stakeholder" in low or "أرباب العمل" in val or "المصلحة" in val:
        return ProgramAssessment.AssessmentType.EMPLOYERS
    return ProgramAssessment.AssessmentType.OTHER


def _normalize_assessment_sample(raw: str | None) -> str:
    """مواءمة حجم/نوع العينة المُرحّل إلى أحد اختيارات ProgramAssessment.SampleType المعتمدة."""
    val = (raw or "").strip()
    if not val or val in ("-", "—", "–", "N/A", "none", "None"):
        return ProgramAssessment.SampleType.NOT_SPECIFIED
    if val in ProgramAssessment.SampleType.values:
        return val
    low = val.lower()
    if low in ("all", "100%", "100", "الكل", "جميع", "الجميع") or "الكل" in val:
        return ProgramAssessment.SampleType.ALL
    if "random" in low or "عشوائي" in val:
        return ProgramAssessment.SampleType.RANDOM_SAMPLE
    if "representative" in low or "ممثل" in val:
        return ProgramAssessment.SampleType.REPRESENTATIVE
    return ProgramAssessment.SampleType.REPRESENTATIVE


def _safe_prune_queryset(qs) -> int:
    """حذف السجلات المتقادمة بأمان مع احترام علاقات models.PROTECT دون كسر المعاملة."""
    pruned = 0
    for obj in list(qs):
        try:
            obj.delete()
            pruned += 1
        except ProtectedError:
            continue
    return pruned


@transaction.atomic
def approve_and_promote_program_specification(
    spec: ProgramSpecification, actor_user=None
) -> dict[str, int]:
    """
    اعتماد إصدار وثيقة توصيف البرنامج من قِبل ضابط الجودة وترحيل كافة صياغاته
    النهائية المعتمدة أوتوماتيكياً (Smart Upsert + حفظ الأثر + تنظيف المتقادم) إلى تطبيق academic_structure:
    - يُؤرشف الإصدارات السابقة النشطة لنفس البرنامج في program_specs ويُلغي تفعيل خططها القديمة.
    - يُرحّل الأهداف النهائية (final_objective_version)، المخرجات النهائية (final_version) مع علاقة
      M2M بالأهداف (ProgramPILOs.objectives)، المجالات العلمية، المقررات النهائية (CoursesLinking) مع
      الخطة الدراسية النشطة (StudyPlan) وتسكين المقررات (CourseOffering دون الخيارات الاختيارية)،
      وطرق التدريس والتقييم، السياسات، سلم التقديرات، المرافق، خطة التقييم، سمات الخريج، والوظائف الواعدة.
    - يحافظ على مفاتيح التتبع (Traceability FKs) بحيث لا يتكرر أي سجل عند اعتماد إصدار v2
      ولا تتعطل أي سجلات في course_specs أو assessments، ويُنظّف السجلات والخلايا المتقادمة بأمان.
    """
    program = spec.academic_program_id
    today = timezone.now().date()

    # 1. أرشفة الإصدارات السابقة واعتماد الإصدار الحالي
    ProgramSpecification.objects.filter(
        academic_program_id=program, is_active=True
    ).exclude(pk=spec.pk).update(is_active=False, status=ApprovalStatus.ARCHIVED)

    spec.status = ApprovalStatus.APPROVED
    spec.is_active = True
    spec.last_approval_date = today
    if actor_user is not None:
        spec.updated_by = actor_user
    spec.save(update_fields=["status", "is_active", "last_approval_date", "updated_by", "updated"])

    # 2. تحديث بيانات البرنامج الأساسية في academic_structure (مع الحفاظ على مسمى الدرجة الثري إن طابق)
    total_spec_ch = spec.compute_total_credit_hours()
    program.mission = (spec.mission or "").strip()
    if spec.degree_type and not _degree_awarded_matches_type(
        program.degree_awarded, spec.degree_type
    ):
        program.degree_awarded = spec.get_degree_type_display()
    if spec.duration_semesters:
        program.duration_years = max(1, int((spec.duration_semesters + 1) // 2))
    if spec.passing_grade is not None:
        program.passing_grade = spec.passing_grade
    program.approval_date = today
    program.total_credit_hours = total_spec_ch
    if actor_user is not None:
        program.updated_by = actor_user
    program.save()

    # 3. ترحيل المجالات العلمية (Domain)
    spec_domain_to_acad: dict[int, AcadDomain] = {}
    for idx, sd in enumerate(
        SpecDomain.objects.filter(program_specification=spec).order_by("theme_code", "order", "pk"),
        start=1,
    ):
        acad_dom, _ = AcadDomain.objects.update_or_create(
            academic_program_id=program,
            theme_code=str(sd.theme_code),
            defaults={
                "domain_name": sd.domain_name[:150],
                "order": min(10, max(1, idx)),
                "updated_by": actor_user,
            },
        )
        spec_domain_to_acad[sd.pk] = acad_dom
    promoted_domain_ids = {d.pk for d in spec_domain_to_acad.values()}

    # 4. ترحيل أهداف البرنامج النهائية (ObjectivesLinkingMapping.final_objective_version ➔ ProgramObjective)
    olm_to_po: dict[int, ProgramObjective] = {}
    promoted_objectives = 0
    spec_olms = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_objective")
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "pk")
    )
    for idx, olm in enumerate(spec_olms, start=1):
        final_txt = (olm.final_objective_version or "").strip()
        if not final_txt:
            continue
        code = (olm.objective_code or f"PO{idx}").strip()[:20]
        po = olm.program_objective
        if po and po.academic_program_id_id != program.pk:
            po = None
        if po is None:
            po = ProgramObjective.objects.filter(
                academic_program_id=program, objective_id=code
            ).first()
        if po is None:
            po = ProgramObjective.objects.create(
                academic_program_id=program,
                objective_id=code,
                objective_text=final_txt,
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            # تجنّب تعارض قيد الفرادة عند تغيير الرمز
            if po.objective_id != code and not ProgramObjective.objects.filter(
                academic_program_id=program, objective_id=code
            ).exclude(pk=po.pk).exists():
                po.objective_id = code
            po.objective_text = final_txt
            po.order = idx
            if actor_user is not None:
                po.updated_by = actor_user
            po.save()
        if olm.program_objective_id != po.pk:
            ObjectivesLinkingMapping.objects.filter(pk=olm.pk).update(program_objective=po)
        olm_to_po[olm.pk] = po
        promoted_objectives += 1
    promoted_po_ids = {po.pk for po in olm_to_po.values()}

    # بناء خريطة عكسية (PILO_linking_id -> قائمة ProgramObjective المعتمدة) لمزامنة علاقة M2M
    lol_to_pos: dict[int, list[ProgramObjective]] = {}
    for olm in spec_olms:
        po_obj = olm_to_po.get(olm.pk)
        if po_obj is None:
            continue
        for linked_lol in olm.learning_outcomes_linking_id.all():
            lol_to_pos.setdefault(linked_lol.pk, []).append(po_obj)

    # 5. ترحيل مخرجات التعلم النهائية (LearningOutcomesLinkingMapping.final_version ➔ ProgramPILOs) + مزامنة M2M بالأهداف
    lol_to_pilo: dict[int, ProgramPILOs] = {}
    for idx, lol in enumerate(
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_pilo")
        .order_by("pilos_type", "order", "pk"),
        start=1,
    ):
        final_txt = (lol.final_version or "").strip()
        if not final_txt:
            continue
        d_code = lol.domain_code if lol.domain_code in ("A", "B", "C", "D") else "A"
        code = (lol.plo_code or f"{d_code}{idx}").strip()[:20]
        pilo = lol.program_pilo
        if pilo and pilo.academic_program_id_id != program.pk:
            pilo = None
        if pilo is None:
            pilo = ProgramPILOs.objects.filter(
                academic_program_id=program, plo_code=code
            ).first()
        if pilo is None:
            pilo = ProgramPILOs.objects.create(
                academic_program_id=program,
                plo_code=code,
                pilos_type=d_code,
                pilos_text=final_txt,
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            if pilo.plo_code != code and not ProgramPILOs.objects.filter(
                academic_program_id=program, plo_code=code
            ).exclude(pk=pilo.pk).exists():
                pilo.plo_code = code
            pilo.pilos_type = d_code
            pilo.pilos_text = final_txt
            pilo.order = idx
            if actor_user is not None:
                pilo.updated_by = actor_user
            pilo.save()
        # مزامنة علاقة PO × PILO في academic_structure
        pilo.objectives.set(lol_to_pos.get(lol.pk, []))
        if lol.program_pilo_id != pilo.pk:
            LearningOutcomesLinkingMapping.objects.filter(pk=lol.pk).update(program_pilo=pilo)
        lol_to_pilo[lol.pk] = pilo
    promoted_pilo_ids = {p.pk for p in lol_to_pilo.values()}

    # 6. ترحيل طرق التدريس وطرق التقييم ومواءمتها مع PILOs
    spec_ts_to_acad: dict[int, TeachingStrategy] = {}
    for idx, sts in enumerate(
        SpecTeachingStrategy.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        ts_obj, _ = TeachingStrategy.objects.update_or_create(
            academic_program_id=program,
            teaching_strategy_name=sts.strategy_name[:150],
            defaults={
                "teaching_strategy_description": sts.description or "",
                "order": idx,
                "updated_by": actor_user,
            },
        )
        spec_ts_to_acad[sts.pk] = ts_obj
    promoted_ts_ids = {t.pk for t in spec_ts_to_acad.values()}

    spec_as_to_acad: dict[int, AssessmentStrategy] = {}
    for idx, sas in enumerate(
        SpecAssessmentStrategy.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        as_obj, _ = AssessmentStrategy.objects.update_or_create(
            academic_program_id=program,
            assessment_strategy_name=sas.strategy_name[:150],
            defaults={
                "assessment_strategy_description": sas.description or "",
                "order": idx,
                "updated_by": actor_user,
            },
        )
        spec_as_to_acad[sas.pk] = as_obj
    promoted_as_ids = {a.pk for a in spec_as_to_acad.values()}

    for psa in PILOStrategyAlignment.objects.filter(program_specification=spec).prefetch_related(
        "spec_teaching_strategies", "spec_assessment_strategies"
    ):
        linked_pilo = lol_to_pilo.get(psa.pilo_linking_id) if psa.pilo_linking_id else None
        if linked_pilo and psa.pilo_id != linked_pilo.pk:
            PILOStrategyAlignment.objects.filter(pk=psa.pk).update(pilo=linked_pilo)
        acad_ts_list = [
            spec_ts_to_acad[s.pk]
            for s in psa.spec_teaching_strategies.all()
            if s.pk in spec_ts_to_acad
        ]
        acad_as_list = [
            spec_as_to_acad[s.pk]
            for s in psa.spec_assessment_strategies.all()
            if s.pk in spec_as_to_acad
        ]
        psa.teaching_strategies.set(acad_ts_list)
        psa.assessment_strategies.set(acad_as_list)

    # 7. ترحيل السياسات، سلم التقديرات، المرافق، خطة التقييم، سمات الخريج، والوظائف الواعدة + تنظيف المتقادم
    promoted_policy_ids: set[int] = set()
    for idx, sp in enumerate(
        SpecProgramPolicy.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        pol_obj, _ = ProgramPolicy.objects.update_or_create(
            academic_program_id=program,
            policy_title=sp.policy_title[:150],
            defaults={"policy_text": sp.policy_text, "order": idx, "updated_by": actor_user},
        )
        promoted_policy_ids.add(pol_obj.pk)
    _safe_prune_queryset(
        ProgramPolicy.objects.filter(academic_program_id=program).exclude(pk__in=promoted_policy_ids)
    )
    promoted_policies = len(promoted_policy_ids)

    promoted_grading_ids: set[int] = set()
    for idx, sg in enumerate(
        SpecGradingScale.objects.filter(program_specification=spec).order_by("-min_score", "order", "pk"),
        start=1,
    ):
        gs_obj, _ = ProgramGradingScale.objects.update_or_create(
            academic_program_id=program,
            grade_ar=sg.grade_ar[:80],
            defaults={
                "grade_en": sg.grade_en[:80],
                "min_score": sg.min_score,
                "max_score": sg.max_score,
                "is_passing": sg.is_passing,
                "order": idx,
                "updated_by": actor_user,
            },
        )
        promoted_grading_ids.add(gs_obj.pk)
    _safe_prune_queryset(
        ProgramGradingScale.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_grading_ids
        )
    )
    promoted_grading = len(promoted_grading_ids)

    promoted_facility_ids: set[int] = set()
    for idx, sf in enumerate(
        SpecFacilityRequired.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        norm_ftype = _normalize_facility_type(sf.facility_type)
        fac_obj, _ = FacilityRequired.objects.update_or_create(
            academic_program_id=program,
            facility_name=sf.facility_name[:150],
            defaults={
                "facility_type": norm_ftype,
                "order": idx,
                "updated_by": actor_user,
            },
        )
        promoted_facility_ids.add(fac_obj.pk)
    _safe_prune_queryset(
        FacilityRequired.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_facility_ids
        )
    )
    promoted_facilities = len(promoted_facility_ids)

    promoted_assessment_ids: set[int] = set()
    for idx, spa in enumerate(
        SpecProgramAssessment.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        norm_atype = _normalize_assessment_type(spa.assessment_type)
        norm_sample = _normalize_assessment_sample(spa.sample)
        existing_pa = (
            ProgramAssessment.objects.filter(
                academic_program_id=program, assessment_type=norm_atype
            )
            .exclude(pk__in=promoted_assessment_ids)
            .order_by("order", "pk")
            .first()
        )
        if existing_pa is None:
            pa_obj = ProgramAssessment.objects.create(
                academic_program_id=program,
                assessment_type=norm_atype,
                instruments_used=spa.instruments_used or "",
                sample=norm_sample,
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            existing_pa.instruments_used = spa.instruments_used or ""
            existing_pa.sample = norm_sample
            existing_pa.order = idx
            if actor_user is not None:
                existing_pa.updated_by = actor_user
            existing_pa.save()
            pa_obj = existing_pa
        promoted_assessment_ids.add(pa_obj.pk)
    _safe_prune_queryset(
        ProgramAssessment.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_assessment_ids
        )
    )
    promoted_assessments = len(promoted_assessment_ids)

    promoted_ga_ids: set[int] = set()
    for idx, gs in enumerate(
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .select_related("graduate_attribute")
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "pk"),
        start=1,
    ):
        ga_code = (gs.attribute_code or f"GA{idx}").strip()[:20]
        ga = gs.graduate_attribute
        if ga and ga.academic_program_id_id != program.pk:
            ga = None
        if ga is None:
            ga = GraduateAttribute.objects.filter(
                academic_program_id=program, attribute_code=ga_code
            ).first()
        if ga is None:
            ga = GraduateAttribute.objects.create(
                academic_program_id=program,
                attribute_code=ga_code,
                attribute_name=gs.title[:150],
                description=gs.description or "",
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            if ga.attribute_code != ga_code and not GraduateAttribute.objects.filter(
                academic_program_id=program, attribute_code=ga_code
            ).exclude(pk=ga.pk).exists():
                ga.attribute_code = ga_code
            ga.attribute_name = gs.title[:150]
            ga.description = gs.description or ""
            ga.order = idx
            if actor_user is not None:
                ga.updated_by = actor_user
            ga.save()
        if gs.graduate_attribute_id != ga.pk:
            GraduateSpecification.objects.filter(pk=gs.pk).update(graduate_attribute=ga)
        linked_acad_pilos = [
            lol_to_pilo[l.pk]
            for l in gs.learning_outcomes_linking_id.all()
            if l.pk in lol_to_pilo
        ]
        gs.pilos.set(linked_acad_pilos)
        promoted_ga_ids.add(ga.pk)
    _safe_prune_queryset(
        GraduateAttribute.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_ga_ids
        )
    )
    promoted_gas = len(promoted_ga_ids)

    promoted_job_ids: set[int] = set()
    for idx, (j_title, j_desc) in enumerate(_parse_promising_job_lines(spec.promising_jobs), start=1):
        job_obj, _ = PromisingJob.objects.update_or_create(
            academic_program_id=program,
            job_title=j_title,
            defaults={"job_description": j_desc, "job_order": idx, "order": idx, "updated_by": actor_user},
        )
        promoted_job_ids.add(job_obj.pk)
    _safe_prune_queryset(
        PromisingJob.objects.filter(academic_program_id=program).exclude(pk__in=promoted_job_ids)
    )
    promoted_jobs = len(promoted_job_ids)

    # 8. ترحيل المقررات النهائية (CoursesLinking ➔ academic_structure.Course) على 3 تمريرات آمنة
    all_cls = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id", "program_course", "parent_elective_course", "pre_request", "course_request")
        .order_by("level_number", "semester_number", "order_in_domain", "order", "pk")
    )
    cl_to_acad_course: dict[int, Course] = {}
    shared_course_ids: set[int] = set()

    def _upsert_course_from_cl(cl: CoursesLinking, parent_course: Course | None = None) -> Course:
        acad_dom = spec_domain_to_acad.get(cl.domain_id_id) if cl.domain_id_id else None
        raw_code = (cl.course_code or f"{program.program_code[:4]}{cl.level_number}{cl.semester_number}{cl.order_in_domain}").strip()[:40]

        existing = cl.program_course
        is_shared_catalog = False
        if existing is not None:
            is_shared_catalog = CourseOffering.objects.filter(course=existing).exclude(
                study_plan__academic_program_id=program
            ).exists()
        else:
            cand = Course.objects.filter(course_code__iexact=raw_code).first()
            if cand is not None:
                # نتحقق إن كان المقرر يخص هذا البرنامج أو مقرر جامعة/كلية مشترك متطابق
                other_plan = CourseOffering.objects.filter(course=cand).exclude(
                    study_plan__academic_program_id=program
                ).exists()
                if not other_plan:
                    existing = cand
                elif (
                    cl.course_source in (Course.CourseSource.UNIVERSITY, Course.CourseSource.FACULTY)
                    and cand.course_source in (Course.CourseSource.UNIVERSITY, Course.CourseSource.FACULTY)
                    and (
                        (cand.arabic_name or "").strip() == (cl.final_course_name or "").strip()
                        or (
                            bool(cand.english_name and cl.english_name)
                            and cand.english_name.strip().lower() == cl.english_name.strip().lower()
                        )
                    )
                    and (cand.credit_hours or Decimal("0.00")) == (cl.credit_hours or Decimal("0.00"))
                ):
                    existing = cand
                    is_shared_catalog = True
                else:
                    suffix = 1
                    unique_code = f"{program.program_code[:8]}-{raw_code}"[:40]
                    while Course.objects.filter(course_code__iexact=unique_code).exists():
                        suffix += 1
                        unique_code = f"{program.program_code[:6]}-{raw_code}-{suffix}"[:40]
                    raw_code = unique_code

        lvl_clamped = min(6, max(1, int(cl.level_number or 1)))
        sem_clamped = 2 if int(cl.semester_number or 1) == 2 else 1
        ord_clamped = min(9, max(1, int(cl.order_in_domain or 1)))
        cl_credit = cl.credit_hours if cl.credit_hours is not None else Decimal("0.00")

        if existing is None:
            c_obj = Course(
                course_code=raw_code,
                arabic_name=(cl.final_course_name or raw_code)[:150],
                english_name=(cl.english_name or "")[:150],
                description=cl.description or "",
                course_type=cl.course_type or Course.CourseType.MANDATORY,
                course_source=cl.course_source or Course.CourseSource.PROGRAM,
                course_nature=cl.course_nature or Course.CourseNature.COURSE,
                elective_mode=cl.elective_mode or Course.ElectiveMode.NOT_ELECTIVE,
                parent_elective_course=parent_course,
                lecture_hours=cl.lecture_hours or 0,
                practical_hours=cl.practical_hours or 0,
                tutorial_hours=cl.tutorial_hours or 0,
                training_hours=cl.training_hours or 0,
                credit_hours=cl_credit,
                level_number=lvl_clamped,
                semester_number=sem_clamped,
                domain=acad_dom,
                order_in_domain=ord_clamped,
                created_by=actor_user,
                updated_by=actor_user,
            )
            c_obj.save()
        elif is_shared_catalog:
            # مقرر مشترك مع برنامج آخر: نُعيد استخدامه بأمان دون العبث برمزه أو مجال البرنامج الآخر
            shared_course_ids.add(existing.pk)
            changed = False
            if not existing.english_name and cl.english_name:
                existing.english_name = cl.english_name[:150]
                changed = True
            if not existing.description and cl.description:
                existing.description = cl.description
                changed = True
            if changed:
                if actor_user is not None:
                    existing.updated_by = actor_user
                existing.save()
            c_obj = existing
        else:
            if existing.course_code != raw_code and not Course.objects.filter(
                course_code__iexact=raw_code
            ).exclude(pk=existing.pk).exists():
                existing.course_code = raw_code
            existing.arabic_name = (cl.final_course_name or raw_code)[:150]
            existing.english_name = (cl.english_name or "")[:150]
            existing.description = cl.description or ""
            existing.course_type = cl.course_type or Course.CourseType.MANDATORY
            existing.course_source = cl.course_source or Course.CourseSource.PROGRAM
            existing.course_nature = cl.course_nature or Course.CourseNature.COURSE
            existing.elective_mode = cl.elective_mode or Course.ElectiveMode.NOT_ELECTIVE
            existing.parent_elective_course = parent_course
            existing.lecture_hours = cl.lecture_hours or 0
            existing.practical_hours = cl.practical_hours or 0
            existing.tutorial_hours = cl.tutorial_hours or 0
            existing.training_hours = cl.training_hours or 0
            existing.credit_hours = cl_credit
            existing.level_number = lvl_clamped
            existing.semester_number = sem_clamped
            existing.domain = acad_dom
            existing.order_in_domain = ord_clamped
            if actor_user is not None:
                existing.updated_by = actor_user
            existing.save()
            c_obj = existing

        CoursesLinking.objects.filter(pk=cl.pk).update(
            program_course=c_obj, program_domain=acad_dom
        )
        return c_obj

    # التمريرة 1: المقررات العادية وخانات الاختياري (PLAN_SLOT)
    for cl in all_cls:
        if cl.elective_mode != CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
            cl_to_acad_course[cl.pk] = _upsert_course_from_cl(cl, parent_course=None)

    # التمريرة 2: الخيارات الاختيارية (ELECTIVE_OPTION) المرتبطة بخانة أب
    active_options_by_slot: dict[int, set[int]] = {}
    for cl in all_cls:
        if cl.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
            p_course = cl_to_acad_course.get(cl.parent_elective_course_id)
            opt_c = _upsert_course_from_cl(cl, parent_course=p_course)
            cl_to_acad_course[cl.pk] = opt_c
            if p_course is not None:
                active_options_by_slot.setdefault(p_course.pk, set()).add(opt_c.pk)

    # فصل الخيارات الاختيارية القديمة التي أُزيلت من خانات الاختياري في الإصدار الجديد
    promoted_slot_ids = {
        c.pk
        for cl, c in ((cl_i, cl_to_acad_course.get(cl_i.pk)) for cl_i in all_cls)
        if c is not None and cl.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT
    }
    for slot_pk in promoted_slot_ids:
        keep_opt_ids = active_options_by_slot.get(slot_pk, set())
        Course.objects.filter(parent_elective_course_id=slot_pk).exclude(
            pk__in=keep_opt_ids
        ).update(
            parent_elective_course=None,
            elective_mode=Course.ElectiveMode.NOT_ELECTIVE,
        )

    # التمريرة 3: ربط المتطلبات السابقة والمتزامنة
    for cl in all_cls:
        c_obj = cl_to_acad_course.get(cl.pk)
        if not c_obj or c_obj.pk in shared_course_ids:
            continue
        pre_c = cl_to_acad_course.get(cl.pre_request_id) if cl.pre_request_id else None
        co_c = cl_to_acad_course.get(cl.course_request_id) if cl.course_request_id else None
        if c_obj.pre_request_id != (pre_c.pk if pre_c else None) or c_obj.course_request_id != (
            co_c.pk if co_c else None
        ):
            Course.objects.filter(pk=c_obj.pk).update(pre_request=pre_c, course_request=co_c)

    # 9. بناء وتفعيل الخطة الدراسية (StudyPlan + AcademicLevel + CourseOffering)
    StudyPlan.objects.filter(academic_program_id=program, is_active=True).exclude(
        program_specification=spec
    ).update(is_active=False)

    year_match = re.search(r"(\d{4})", spec.academic_year or "")
    start_year = int(year_match.group(1)) if year_match else (today.year or 1)
    study_name = f"الخطة الدراسية المعتمدة — {program.program_code} (v{spec.version_number})"[:150]

    study_plan = StudyPlan.objects.filter(
        academic_program_id=program, program_specification=spec
    ).first()
    if study_plan is None:
        study_plan = StudyPlan.objects.filter(
            academic_program_id=program, study_name=study_name, start_year=start_year
        ).first()
    if study_plan is None:
        study_plan = StudyPlan.objects.create(
            academic_program_id=program,
            program_specification=spec,
            study_name=study_name,
            start_year=start_year,
            total_credit_hours=total_spec_ch,
            is_active=True,
            created_by=actor_user,
            updated_by=actor_user,
        )
    else:
        study_plan.program_specification = spec
        study_plan.total_credit_hours = total_spec_ch
        study_plan.is_active = True
        if actor_user is not None:
            study_plan.updated_by = actor_user
        study_plan.save()

    # تسكين مقررات الخطة فقط (استبعاد ELECTIVE_OPTION تماماً من CourseOffering وتنظيف التسكينات القديمة)
    promoted_offerings = 0
    promoted_plan_course_ids: set[int] = set()
    for cl in all_cls:
        if cl.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
            continue
        c_obj = cl_to_acad_course.get(cl.pk)
        if not c_obj:
            continue
        lvl_int = min(6, max(1, int(cl.level_number or 1)))
        sem_int = 2 if int(cl.semester_number or 1) == 2 else 1
        lvl_str = str(lvl_int)
        sem_str = str(sem_int)
        acad_level, _ = AcademicLevel.objects.get_or_create(
            level_number=lvl_str,
            semester_number=sem_str,
            defaults={
                "level_code": f"L{lvl_str}-S{sem_str}",
                "academic_year_name": _LEVEL_AR_NAMES.get(lvl_int, f"المستوى {lvl_str}"),
                "semester_name": _SEM_AR_NAMES.get(sem_int, f"الفصل {sem_str}"),
            },
        )
        acad_dom = spec_domain_to_acad.get(cl.domain_id_id) if cl.domain_id_id else None
        CourseOffering.objects.update_or_create(
            study_plan=study_plan,
            course=c_obj,
            defaults={
                "academic_level": acad_level,
                "domain": acad_dom,
                "semester_number": sem_int,
                "updated_by": actor_user,
            },
        )
        promoted_plan_course_ids.add(c_obj.pk)
        promoted_offerings += 1

    # حذف أي تسكينات متقادمة أو خيارات اختيارية كانت مسكّنة بالخطأ في هذه الخطة
    CourseOffering.objects.filter(study_plan=study_plan).exclude(
        course_id__in=promoted_plan_course_ids
    ).delete()

    # إعادة حساب الساعات المعتمدة الرسمية على الخطة والبرنامج
    computed_plan_ch = study_plan.compute_total_credit_hours()
    StudyPlan.objects.filter(pk=study_plan.pk).update(total_credit_hours=computed_plan_ch)
    program.total_credit_hours = computed_plan_ch
    program.save(update_fields=["total_credit_hours", "updated"])

    # 10. ربط خلايا خريطة المنهج بالمقررات والمخرجات المُرحَّلة + تنظيف خلايا الإصدارات المؤرشفة غير المربوطة بـ CourseOutcomes
    promoted_cmap = 0
    for cm in MappingPILOsWithCourse.objects.filter(
        learning_outcomes_linking_id__program_specification_id=spec,
        courses_linking_id__program_specification_id=spec,
    ):
        p_c = cl_to_acad_course.get(cm.courses_linking_id_id)
        p_lo = lol_to_pilo.get(cm.learning_outcomes_linking_id_id)
        if p_c or p_lo:
            MappingPILOsWithCourse.objects.filter(pk=cm.pk).update(course=p_c, pilo=p_lo)
            promoted_cmap += 1

    referenced_cm_ids = set(
        CourseOutcomes.objects.filter(mapping_pilos_with_course__isnull=False).values_list(
            "mapping_pilos_with_course_id", flat=True
        )
    )
    (
        MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id__academic_program_id=program
        )
        .exclude(learning_outcomes_linking_id__program_specification_id=spec)
        .exclude(pk__in=referenced_cm_ids)
        .update(course=None, pilo=None)
    )

    # 11. تنظيف السجلات المتقادمة في المجالات والأهداف والمخرجات والاستراتيجيات (مع احترام ProtectedError)
    _safe_prune_queryset(
        AcadDomain.objects.filter(academic_program_id=program).exclude(pk__in=promoted_domain_ids)
    )
    _safe_prune_queryset(
        ProgramObjective.objects.filter(academic_program_id=program).exclude(pk__in=promoted_po_ids)
    )
    _safe_prune_queryset(
        ProgramPILOs.objects.filter(academic_program_id=program).exclude(pk__in=promoted_pilo_ids)
    )
    _safe_prune_queryset(
        TeachingStrategy.objects.filter(academic_program_id=program).exclude(pk__in=promoted_ts_ids)
    )
    _safe_prune_queryset(
        AssessmentStrategy.objects.filter(academic_program_id=program).exclude(pk__in=promoted_as_ids)
    )

    return {
        "domains": len(spec_domain_to_acad),
        "objectives": promoted_objectives,
        "pilos": len(lol_to_pilo),
        "teaching_strategies": len(spec_ts_to_acad),
        "assessment_strategies": len(spec_as_to_acad),
        "policies": promoted_policies,
        "grading_scales": promoted_grading,
        "facilities": promoted_facilities,
        "program_assessments": promoted_assessments,
        "graduate_attributes": promoted_gas,
        "promising_jobs": promoted_jobs,
        "courses": len(cl_to_acad_course),
        "offerings": promoted_offerings,
        "curriculum_cells": promoted_cmap,
        "study_plan_id": study_plan.pk,
    }


@transaction.atomic
def approve_program_specification_version(spec: ProgramSpecification, actor_user=None) -> dict[str, int]:
    """دالة توافقية تستدعي محرك الاعتماد والترحيل التلقائي إلى academic_structure."""
    return approve_and_promote_program_specification(spec, actor_user=actor_user)


@transaction.atomic
def promote_program_specification(spec: ProgramSpecification, actor_user=None) -> dict[str, int]:
    """دالة الترحيل التلقائي الرسمية (program_specs ➔ academic_structure)."""
    return approve_and_promote_program_specification(spec, actor_user=actor_user)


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


# ==============================================================================
# 4. استخراج أسماء التوقيعات والاعتمادات الحقيقية للوثائق (من وصّف / راجع / اعتمد)
# ==============================================================================


def _format_actor_display(staff=None, user=None) -> str:
    """تنسيق الاسم الحقيقي للعضو الأكاديمي أو المستخدم دون تكرار الدرجة العلمية."""
    if staff is not None:
        name = (getattr(staff, "full_name", "") or "").strip()
        if name:
            return name
    if user is not None:
        linked_staff = getattr(user, "academic_staff", None)
        if linked_staff is not None and (linked_staff.full_name or "").strip():
            return linked_staff.full_name.strip()
        full = (user.get_full_name() or "").strip()
        if full:
            return full
        return (user.username or "").strip()
    return ""


def resolve_spec_signatories(spec: ProgramSpecification | None = None, program: AcademicProgram | None = None) -> dict:
    """
    استخراج الأسماء والتواريخ الحقيقية لتوقيعات أسفل كافة وثائق التوصيف والملاحق:
    1. الموصّف / فريق الإعداد (من preparation_team / prepared_by + سجل الرفع الفعلي).
    2. المراجع الأكاديمي / رئيس القسم (فقط للوثائق المجتازة للمراجعة الأكاديمية؛ وإلا يُخفى بوضوح).
    3. عميد الكلية (من head_name للكلية فقط دون خلط مع رئيس القسم).
    4. المُعتمِد النهائي / ضابط الجودة وعميد مركز الجودة (فقط للوثائق المعتمدة دون تسريب بين الكليات).
    """
    from core.models import AcademicStaff, InstitutionProfile, WorkflowAuditLog
    from program_specs.models import ReviewerNote

    if spec is None and program is not None:
        spec = (
            ProgramSpecification.objects.filter(
                academic_program_id=program,
                status=ApprovalStatus.APPROVED,
            )
            .select_related(
                "academic_program_id",
                "academic_program_id__academic_unit_id",
                "academic_program_id__academic_unit_id__parent_unit_id",
            )
            .order_by("-is_active", "-version_number", "-pk")
            .first()
        )
    if program is None and spec is not None:
        program = spec.academic_program_id

    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    inst = InstitutionProfile.get_active()

    submitted_actor = ""
    submitted_date = ""
    reviewer_actor = ""
    review_date = ""
    approver_actor = ""
    approval_date = ""

    is_review_endorsed = spec is not None and spec.status in (
        ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
        ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ApprovalStatus.APPROVED,
        ApprovalStatus.ARCHIVED,
    )
    is_spec_approved = spec is not None and spec.status in (
        ApprovalStatus.APPROVED,
        ApprovalStatus.ARCHIVED,
    )

    if spec is not None:
        logs = list(
            WorkflowAuditLog.objects.filter(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
            )
            .select_related("actor", "created_by", "created_by__academic_staff")
            .order_by("-created", "-pk")
        )
        return_statuses = {
            ApprovalStatus.RETURNED_BY_HOD,
            ApprovalStatus.RETURNED_BY_QA_OFFICER,
            ApprovalStatus.RETURNED_BY_QA_DEAN,
        }
        review_cycle_broken = False
        for lg in logs:
            if not submitted_actor and lg.to_status == ApprovalStatus.SUBMITTED_TO_HOD:
                submitted_actor = _format_actor_display(lg.actor, lg.created_by)
                if lg.created:
                    submitted_date = lg.created.strftime("%Y-%m-%d")

            if is_review_endorsed and not reviewer_actor and not review_cycle_broken:
                if lg.to_status in return_statuses:
                    review_cycle_broken = True
                elif lg.to_status in (
                    ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
                    ApprovalStatus.SUBMITTED_TO_QA_DEAN,
                ):
                    reviewer_actor = _format_actor_display(lg.actor, lg.created_by)
                    if lg.created:
                        review_date = lg.created.strftime("%Y-%m-%d")

            if is_spec_approved and not approver_actor and lg.to_status == ApprovalStatus.APPROVED:
                approver_actor = _format_actor_display(lg.actor, lg.created_by)
                if lg.created:
                    approval_date = lg.created.strftime("%Y-%m-%d")

        if is_spec_approved and not approval_date and spec.last_approval_date:
            approval_date = spec.last_approval_date.strftime("%Y-%m-%d")

    # 1. فريق الإعداد / الموصّف الفعلي
    prep_names: list[str] = []
    if spec is not None:
        for m in spec.preparation_team.all():
            nm = _format_actor_display(staff=m)
            if nm and nm not in prep_names:
                prep_names.append(nm)
        if not prep_names and (spec.prepared_by or "").strip():
            for ln in (spec.prepared_by or "").splitlines():
                clean_ln = ln.strip()
                if clean_ln and clean_ln not in prep_names:
                    prep_names.append(clean_ln)
        if submitted_actor and submitted_actor not in prep_names:
            prep_names.append(submitted_actor)
        if not prep_names:
            creator_nm = _format_actor_display(user=spec.created_by)
            if creator_nm:
                prep_names.append(creator_nm)
    if not prep_names and program is not None:
        for sp_st in program.specifiers.all():
            nm = _format_actor_display(staff=sp_st)
            if nm and nm not in prep_names:
                prep_names.append(nm)
    prepared_by_name = "\n".join(prep_names) if prep_names else "—"

    # 2. المراجع الأكاديمي / رئيس القسم الفعلي (يظهر فقط بعد اجتياز المراجعة في الدورة الحالية)
    if is_review_endorsed:
        resolved_reviewer = reviewer_actor
        if not resolved_reviewer and spec is not None:
            rn = (
                ReviewerNote.objects.filter(program_specification=spec)
                .select_related("reviewer_staff", "reviewer", "reviewer__academic_staff")
                .order_by("-updated", "-pk")
                .first()
            )
            if rn:
                resolved_reviewer = _format_actor_display(rn.reviewer_staff, rn.reviewer)
        if not resolved_reviewer:
            for unit_cand in (dept, faculty):
                if unit_cand is None:
                    continue
                hod_staff = (
                    AcademicStaff.objects.filter(
                        role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                        academic_unit=unit_cand,
                    )
                    .order_by("order", "pk")
                    .first()
                )
                if hod_staff:
                    resolved_reviewer = _format_actor_display(staff=hod_staff)
                    break
        if not resolved_reviewer and dept is not None and (dept.head_name or "").strip():
            resolved_reviewer = dept.head_name.strip()
        if not resolved_reviewer:
            resolved_reviewer = "— (بانتظار المراجعة)"
    else:
        resolved_reviewer = "— (بانتظار المراجعة)"
        review_date = ""

    # 3. عميد الكلية الحقيقي (من head_name للكلية فقط — دون خلط مع رئيس القسم)
    resolved_dean = ""
    if faculty is not None and (faculty.head_name or "").strip():
        resolved_dean = faculty.head_name.strip()
    if not resolved_dean:
        resolved_dean = "—"

    # 4. المُعتمِد النهائي (يظهر فقط على الوثائق المعتمدة ودون أي سحب عشوائي من كليات أخرى)
    if is_spec_approved:
        resolved_approver = approver_actor
        if not resolved_approver:
            for unit_cand in (dept, faculty):
                if unit_cand is None:
                    continue
                qa_unit_staff = (
                    AcademicStaff.objects.filter(
                        role=AcademicStaff.Role.QA_OFFICER,
                        academic_unit=unit_cand,
                    )
                    .order_by("order", "pk")
                    .first()
                )
                if qa_unit_staff:
                    resolved_approver = _format_actor_display(staff=qa_unit_staff)
                    break
        if not resolved_approver and inst is not None and (inst.qa_dean_name or "").strip():
            resolved_approver = inst.qa_dean_name.strip()
        if not resolved_approver:
            central_qa = (
                AcademicStaff.objects.filter(
                    role__in=[AcademicStaff.Role.QA_OFFICER, AcademicStaff.Role.QA_DEAN]
                )
                .filter(
                    Q(academic_unit__isnull=True)
                    | Q(academic_unit__unit_type_2=AcademicUnit.UnitType2.UNIVERSITY)
                )
                .order_by("order", "pk")
                .first()
            )
            if central_qa:
                resolved_approver = _format_actor_display(staff=central_qa)
        if not resolved_approver:
            resolved_approver = "— (بانتظار الاعتماد)"
    else:
        resolved_approver = "— (بانتظار الاعتماد)"
        approval_date = ""

    return {
        "signature_prepared_by": prepared_by_name,
        "prepared_by_names": prep_names,
        "specifier_name": submitted_actor or (prep_names[0] if prep_names else "—"),
        "reviewer_name": resolved_reviewer,
        "department_head_name": resolved_reviewer,
        "faculty_dean_name": resolved_dean,
        "approver_name": resolved_approver,
        "qa_dean_name": resolved_approver,
        "submitted_date": submitted_date,
        "review_date": review_date,
        "approval_date": approval_date,
    }



