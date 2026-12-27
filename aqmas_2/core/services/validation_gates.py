"""
بوابات التحقق الذكية الإلزامية في نظام AQMAS (`core/services/validation_gates.py`):
1. audit_program_validation_gates & validate_program_specification (البوابات الخمس + اتساق المراحل).
2. validate_course_specification (توصيف المقرر app3).
3. validate_assessment (الاختبارات app4).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from academic_structure.models import Course, CourseOffering
from assessments.models import ExamModel, QuestionEstimation
from core.academic_domain import (
    validate_course_prerequisites_graph,
    validate_elective_slot_credits,
    validate_grading_scale_entries,
)
from core.models import ApprovalStatus
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CourseSpecification,
    TargetLevel,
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
    ProjectAssessmentItem,
    ReferenceProgram,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)


def audit_program_validation_gates(spec: ProgramSpecification) -> dict:
    """
    تدقيق هيكلي وتفصيلي لبوابات الجودة الـ 5 لوثيقة توصيف البرنامج (معزول 100% داخل program_specs،
    مع فحص استباقي لتعارض رموز المقررات عبر الجامعة قبل الاعتماد):
    - البوابة 1: الهوية والرسالة والبنية التأسيسية ومشروع التخرج وأهداف البرنامج (POs) والمرجعية
    - البوابة 2: مخرجات التعلم (PILOs) وتغطية المجالات الأربعة (A, B, C, D)
    - البوابة 3: مصفوفة مواءمة الأهداف مع مخرجات التعلم (POs ⟷ PILOs)
    - البوابة 4: خارطة المنهاج وتسكين المقررات وقاعدة الإتقان المتقدم (M/A) عبر الإجباري أو كل خيارات الاختياري
    - البوابة 5: الخطة الدراسية، الساعات المعتمدة، تطابق ساعات الاختياري، المتطلبات السابقة، ومنع تعارض الرموز
    """
    gates = []
    spec_courses = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id", "pre_request", "course_request", "parent_elective_course")
        .order_by("level_number", "semester_number", "order", "course_code", "pk")
    )

    # -------------------------------------------------------------
    # GATE 1: الهوية والبنية التأسيسية ومشروع التخرج والمرجعية وأهداف البرنامج
    # -------------------------------------------------------------
    g1_errors = []
    g1_details = []
    g1_warnings = []

    if not (spec.mission or "").strip():
        g1_errors.append("يجب إدخال رسالة البرنامج الأكاديمي (Mission) في الخطوة 1.")
    else:
        g1_details.append("رسالة البرنامج الأكاديمي محددة ومستوفاة.")

    if not ((spec.introduction or "").strip() or (spec.specification_text or "").strip()):
        g1_errors.append("يجب إدخال مقدمة أو وصف عام للبرنامج في الخطوة 1.")
    if not (spec.academic_year or "").strip():
        g1_errors.append("يجب تحديد العام الجامعي في الخطوة 1.")
    if not (spec.duration_semesters and spec.duration_semesters > 0):
        g1_errors.append("يجب تحديد عدد الفصول الدراسية للبرنامج في الخطوة 1.")

    proj_items = list(
        ProjectAssessmentItem.objects.filter(program_specification=spec).order_by("display_order", "pk")
    )
    has_project_course = any(
        c.course_nature == CoursesLinking.CourseNature.PROJECT for c in spec_courses
    )
    if proj_items:
        proj_sum = sum(i.marks_distribution for i in proj_items)
        if proj_sum != 100:
            g1_errors.append(
                f"مجموع درجات بنود تقييم مشروع التخرج يساوي ({proj_sum}) ويجب أن يساوي 100 درجة في الخطوة 1."
            )
        else:
            g1_details.append("بنود تقييم مشروع التخرج مكتملة بمجموع 100 درجة.")
    elif has_project_course:
        g1_warnings.append(
            "تتضمن الخطة مقرر مشروع تخرج دون إضافة بنود تقييم مشروع التخرج (100 درجة) في الخطوة 1."
        )

    # اتساق البنية التأسيسية للخطوة 2 والمرجعية للخطوة 3
    if not SpecDomain.objects.filter(program_specification=spec).exists():
        g1_errors.append("يجب تعريف مجال علمي واحد على الأقل في الخطوة 2.")
    if not SpecTeachingStrategy.objects.filter(program_specification=spec).exists():
        g1_errors.append("يجب تعريف استراتيجية تدريس واحدة على الأقل في الخطوة 2.")
    if not SpecAssessmentStrategy.objects.filter(program_specification=spec).exists():
        g1_errors.append("يجب تعريف طريقة تقييم واحدة على الأقل في الخطوة 2.")
    if not SpecProgramPolicy.objects.filter(program_specification=spec).exists():
        g1_errors.append("يجب إضافة سياسة أكاديمية واحدة على الأقل في الخطوة 2.")
    if not SpecFacilityRequired.objects.filter(program_specification=spec).exists():
        g1_errors.append("يجب إضافة مرفق/تجهيز واحد على الأقل في الخطوة 2.")
    if not SpecProgramAssessment.objects.filter(program_specification=spec).exists():
        g1_errors.append("يجب إضافة بند واحد على الأقل في خطة تقييم البرنامج (الخطوة 2).")

    grading_rows = list(
        SpecGradingScale.objects.filter(program_specification=spec).order_by("-min_score", "order", "pk")
    )
    if not grading_rows:
        g1_errors.append("يجب إدخال بنود سلم التقديرات في الخطوة 2.")
    else:
        gs_errs, gs_warns = validate_grading_scale_entries(
            [(g.grade_ar, g.min_score, g.max_score, g.is_passing) for g in grading_rows],
            passing_grade=spec.passing_grade,
        )
        g1_errors.extend(gs_errs)
        g1_warnings.extend(gs_warns)

    if not ReferenceProgram.objects.filter(program_specification_id=spec).exists():
        g1_errors.append("يجب إضافة مرجعية مقارنة واحدة على الأقل في الخطوة 3.")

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
        "title": "البوابة 1: الهوية والبنية التأسيسية وأهداف البرنامج",
        "description": "التحقق من اكتمال الهوية، سلم التقديرات، البنية التأسيسية، المرجعية، وأهداف البرنامج (POs).",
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
    # GATE 4: خارطة المنهاج وقاعدة الإتقان المضمون (M/A) عبر الإجباري أو كل خيارات الاختياري
    # -------------------------------------------------------------
    g4_errors = []
    g4_details = []
    g4_warnings = []
    course_by_id = {c.pk: c for c in spec_courses}
    slot_options_map: dict[int, list[int]] = defaultdict(list)
    for c in spec_courses:
        if c.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION and c.parent_elective_course_id:
            slot_options_map[c.parent_elective_course_id].append(c.pk)

    if derived_pilos:
        cells_by_lol: dict[int, list[MappingPILOsWithCourse]] = defaultdict(list)
        covered_course_ids: set[int] = set()
        for cm in MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id=spec,
            courses_linking_id_id__in=course_by_id.keys(),
        ):
            cells_by_lol[cm.learning_outcomes_linking_id_id].append(cm)
            covered_course_ids.add(cm.courses_linking_id_id)

        for dp in derived_pilos:
            dp_cells = cells_by_lol.get(dp.pk, [])
            code_lbl = dp.plo_code or f"PILO#{dp.pk}"
            if not dp_cells:
                g4_errors.append(
                    f"مخرج البرنامج ({code_lbl}) غير مغطى بأي مقرر في خارطة المنهاج."
                )
                continue

            adv_course_ids = {
                cm.courses_linking_id_id
                for cm in dp_cells
                if cm.level == MappingPILOsWithCourse.Level.ADVANCED
            }
            if not adv_course_ids:
                g4_errors.append(
                    f"مخرج البرنامج ({code_lbl}) غير مغطى بمستوى الإتقان المتقدم (M/A) في خارطة المنهاج."
                )
                continue

            # ضمان بلوغ كل طالب متخرج مستوى M/A: عبر مقرر إجباري، أو خانة اختياري، أو جميع خيارات الخانة
            has_guaranteed_ma = False
            for cid in adv_course_ids:
                crs = course_by_id.get(cid)
                if not crs:
                    continue
                if (
                    crs.elective_mode == CoursesLinking.ElectiveMode.NOT_ELECTIVE
                    and crs.course_type == CoursesLinking.CourseType.MANDATORY
                ) or crs.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT:
                    has_guaranteed_ma = True
                    break
            if not has_guaranteed_ma:
                for slot_id, opt_ids in slot_options_map.items():
                    if opt_ids and all(oid in adv_course_ids for oid in opt_ids):
                        has_guaranteed_ma = True
                        break

            if not has_guaranteed_ma:
                g4_errors.append(
                    f"مخرج البرنامج ({code_lbl}) مغطى بمستوى (M/A) عبر خيار اختياري غير مضمون لجميع الطلبة؛ "
                    f"يجب تغطيته بمستوى (M/A) عبر مقرر إجباري أو عبر جميع خيارات المجموعة الاختيارية."
                )

        if not g4_errors:
            g4_details.append(
                f"كافة مخرجات التعلم الـ ({len(derived_pilos)}) مغطاة بمسارات مضمونة حتى مستوى الإتقان المتقدم (M/A)."
            )

        unmapped_courses = [
            c.course_code or c.final_course_name
            for c in spec_courses
            if c.elective_mode != CoursesLinking.ElectiveMode.PLAN_SLOT
            and c.pk not in covered_course_ids
        ]
        if unmapped_courses:
            g4_warnings.append(
                f"توجد مقررات غير مسكّنة في خريطة المنهج ({'، '.join(unmapped_courses[:5])})."
            )
    else:
        g4_errors.append("لا توجد مخرجات تعلم لفحص تسكينها في خارطة المنهاج.")

    gates.append({
        "id": 4,
        "title": "البوابة 4: خارطة المنهاج وتسكين المقررات ومستوى الإتقان (I / P / M/A)",
        "description": "التأكد من تغطية جميع المخرجات حتى مستوى الإتقان (M/A) عبر مقررات إجبارية أو كافة خيارات المجموعة الاختيارية.",
        "passed": len(g4_errors) == 0,
        "step": 5,
        "step_link": "?step=5",
        "errors": g4_errors,
        "details": g4_details,
        "warnings": g4_warnings,
    })

    # -------------------------------------------------------------
    # GATE 5: الخطة الدراسية، الاختياري، المتطلبات السابقة، وتعارض الرموز عبر الجامعة
    # -------------------------------------------------------------
    g5_errors = []
    g5_details = []
    g5_warnings = []
    if not spec_courses:
        g5_errors.append("يجب صياغة وإضافة مقررات الخطة الدراسية في الخطوة 5.")
    else:
        total_ch = spec.compute_total_credit_hours()
        plan_courses = [
            c for c in spec_courses if c.elective_mode != CoursesLinking.ElectiveMode.ELECTIVE_OPTION
        ]
        g5_details.append(
            f"إجمالي المقررات الموصّفة في الإصدار: {len(spec_courses)} مقرراً ({len(plan_courses)} ضمن الخطة بمجموع {total_ch:g} ساعة معتمدة)."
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

        # تطابق ساعات الخيارات الاختيارية مع خانتها الأب
        g5_errors.extend(validate_elective_slot_credits(spec_courses))

        # سلامة رسم المتطلبات السابقة والمتزامنة
        g5_errors.extend(validate_course_prerequisites_graph(spec_courses))

        # حد الـ 9 مقررات لكل مجال علمي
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

        # فحص استباقي لتعارض رموز المقررات مع برامج أخرى في الجامعة (لغير المقررات المشتركة المتطابقة)
        program = spec.academic_program_id
        raw_codes = [c.course_code.strip() for c in spec_courses if (c.course_code or "").strip()]
        if raw_codes and program:
            existing_by_code_ci: dict[str, Course] = {}
            for ac in Course.objects.filter(course_code__in=raw_codes):
                existing_by_code_ci[ac.course_code.strip().upper()] = ac
            # أيضاً استعلام regex غير حساس لحالة الأحرف فقط عند وجود اختلاف حالة
            missing_ci = [rc for rc in raw_codes if rc.upper() not in existing_by_code_ci]
            for rc in missing_ci:
                cand = Course.objects.filter(course_code__iexact=rc).first()
                if cand is not None:
                    existing_by_code_ci[rc.upper()] = cand

            if existing_by_code_ci:
                shared_other_ids = set(
                    CourseOffering.objects.filter(course_id__in=[ac.pk for ac in existing_by_code_ci.values()])
                    .exclude(study_plan__academic_program_id=program)
                    .values_list("course_id", flat=True)
                )
                for c in spec_courses:
                    cc_norm = (c.course_code or "").strip().upper()
                    cand = existing_by_code_ci.get(cc_norm)
                    if cand is None or cand.pk not in shared_other_ids:
                        continue
                    if c.program_course_id == cand.pk:
                        continue
                    is_shared_match = (
                        c.course_source in (Course.CourseSource.UNIVERSITY, Course.CourseSource.FACULTY)
                        and cand.course_source in (Course.CourseSource.UNIVERSITY, Course.CourseSource.FACULTY)
                        and (
                            (cand.arabic_name or "").strip() == (c.final_course_name or "").strip()
                            or (
                                bool(cand.english_name and c.english_name)
                                and cand.english_name.strip().lower() == c.english_name.strip().lower()
                            )
                        )
                        and (cand.credit_hours or Decimal("0.00")) == (c.credit_hours or Decimal("0.00"))
                    )
                    if not is_shared_match:
                        g5_errors.append(
                            f"رمز المقرر ({c.course_code}) محجوز مسبقاً لمقرر آخر في برنامج آخر بالجامعة "
                            f"({cand.arabic_name or cand.english_name})؛ يرجى تعديل الرمز أو استيراد المقرر المشترك."
                        )

        # تنبيه العبء الفصلي للساعات المعتمدة (> 21 ساعة أو < 9 ساعات)
        sem_credits: dict[tuple[int, int], Decimal] = defaultdict(lambda: Decimal("0.00"))
        sem_has_capstone: dict[tuple[int, int], bool] = defaultdict(bool)
        for c in plan_courses:
            key = (int(c.level_number or 1), int(c.semester_number or 1))
            sem_credits[key] += Decimal(str(c.credit_hours or 0))
            if c.course_nature in (
                CoursesLinking.CourseNature.TRAINING,
                CoursesLinking.CourseNature.PROJECT,
            ):
                sem_has_capstone[key] = True
        max_sem_key = max(sem_credits.keys()) if sem_credits else None
        for key, cr_sum in sorted(sem_credits.items()):
            if cr_sum > Decimal("21.00"):
                g5_warnings.append(
                    f"تنبيه العبء الفصلي: الفصل (م{key[0]}-ف{key[1]}) يبلغ ({cr_sum:g} س.م) ويتجاوز الحد المعتاد (21 ساعة)."
                )
            elif (
                len(sem_credits) > 1
                and cr_sum < Decimal("9.00")
                and not (key == max_sem_key and sem_has_capstone.get(key))
            ):
                g5_warnings.append(
                    f"تنبيه العبء الفصلي: الفصل (م{key[0]}-ف{key[1]}) يبلغ ({cr_sum:g} س.م) وهو أقل من 9 ساعات معتمدة."
                )

    gates.append({
        "id": 5,
        "title": "البوابة 5: الخطة الدراسية، المتطلبات السابقة، والاختياري",
        "description": "التحقق من الساعات المعتمدة، تطابق ساعات الاختياري، سلامة المتطلبات السابقة، ومنع تعارض الرموز.",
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
        if (
            not getattr(cilo, "curriculum_map_entry_id", None)
            and not cilo.pilo_id
            and not getattr(cilo, "mapping_pilos_with_course_id", None)
        ):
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


def validate_assessment(exam_model: ExamModel) -> list[str]:
    """
    بوابات التحقق لنموذج الاختبار وجدول تقدير عدد ودرجة الأسئلة في app4:
    1. أن يكون للمقرر توصيف معتمد في app3.
    2. تحديد المواضيع الداخلة في التقييم.
    3. احتساب جدول تقدير عدد ودرجة الأسئلة وتطابق المجاميع مع إجمالي الدرجة وعدد الأسئلة.
    """
    errors: list[str] = []
    course = exam_model.course
    if not course:
        errors.append("نموذج الاختبار غير مرتبط بمقرر دراسي صحيح.")
        return errors

    approved_spec_exists = CourseSpecification.objects.filter(
        course_id=course, status=ApprovalStatus.APPROVED
    ).exists()
    if not approved_spec_exists:
        errors.append(
            f"لا يُسمح باعتماد نموذج اختبار للمقرر ({course.course_code}) قبل اعتماد وثيقة توصيف المقرر الدراسي."
        )

    if not exam_model.included_topics.exists():
        errors.append("لم يتم تحديد المواضيع الداخلة في التقييم لنموذج الاختبار.")

    estimations = list(QuestionEstimation.objects.filter(exam_model=exam_model))
    if not estimations:
        errors.append("لم يتم احتساب جدول «تقدير عدد ودرجة الأسئلة» بعد.")
    else:
        marks_sum = sum((e.marks for e in estimations), Decimal("0"))
        questions_sum = sum((e.questions_count for e in estimations), Decimal("0"))
        if exam_model.total_marks is not None and abs(marks_sum - exam_model.total_marks) > Decimal("0.05"):
            errors.append(
                f"مجموع درجات جدول المواصفات ({marks_sum}) لا يطابق إجمالي درجة الاختبار ({exam_model.total_marks})."
            )
        if abs(questions_sum - Decimal(exam_model.number_of_questions)) > Decimal("0.05"):
            errors.append(
                f"مجموع عدد الأسئلة في جدول المواصفات ({questions_sum}) لا يطابق عدد الأسئلة المحدد ({exam_model.number_of_questions})."
            )

    return errors
