"""
محرك تقييم تقدم المراحل المتسلسل في معالج التوصيف (`program_specs/views_portal/workflow.py`).
"""

from __future__ import annotations

from django.db import models
from django.urls import reverse

from core.models import ApprovalStatus
from core.services import audit_program_validation_gates
from program_specs.models import (
    Course as RefCourse,
    GraduateSpecification,
    LearningOutcomes,
    PILOStrategyAlignment,
    ProgramSpecification,
    ReferenceObjective,
    ReferenceProgram,
)


def _evaluate_workflow_progress(spec: ProgramSpecification, audit: dict | None = None) -> dict:
    """
    تقييم حالة اكتمال وإتاحة المراحل الست وفق سير العمل الإلزامي المتسلسل:
    لا يُفتح الانتقال إلى المرحلة (ن + 1) إلا بعد استكمال متطلبات المرحلة (ن) فعلياً.
    """
    if audit is None:
        audit = audit_program_validation_gates(spec)
    gates_by_id = {g["id"]: g for g in audit.get("gates", [])}

    # --- المرحلة 1: الهوية وبيانات البرنامج ---
    missing_1: list[str] = []
    if not (spec.mission or "").strip():
        missing_1.append("إدخال رسالة البرنامج")
    if not ((spec.introduction or "").strip() or (spec.specification_text or "").strip()):
        missing_1.append("إدخال مقدمة البرنامج")
    if not (spec.academic_year or "").strip():
        missing_1.append("تحديد العام الجامعي")
    if not (spec.duration_semesters and spec.duration_semesters > 0):
        missing_1.append("تحديد عدد الفصول الدراسية")
    proj_items = list(spec.project_assessment_items.all())
    if proj_items and sum(i.marks_distribution for i in proj_items) != 100:
        missing_1.append("اكتمال مجموع درجات مشروع التخرج إلى 100")
    done_1 = len(missing_1) == 0

    # --- المرحلة 2: البنية التأسيسية ---
    dom_cnt = spec.spec_domains.count()
    ts_cnt = spec.spec_teaching_strategies.count()
    as_cnt = spec.spec_assessment_strategies.count()
    pol_cnt = spec.spec_policies.count()
    gs_cnt = spec.spec_grading_scales.count()
    fac_cnt = spec.spec_facilities.count()
    pa_cnt = spec.spec_program_assessments.count()

    missing_2: list[str] = []
    if dom_cnt == 0:
        missing_2.append("إضافة مجال علمي واحد على الأقل")
    if ts_cnt == 0:
        missing_2.append("إضافة طريقة تدريس واحدة على الأقل")
    if as_cnt == 0:
        missing_2.append("إضافة طريقة تقييم واحدة على الأقل")
    if pol_cnt == 0:
        missing_2.append("إضافة سياسة أكاديمية واحدة على الأقل")
    if gs_cnt == 0:
        missing_2.append("إضافة بنود سلم التقديرات")
    if fac_cnt == 0:
        missing_2.append("إضافة مرفق تعليمي واحد على الأقل")
    if pa_cnt == 0:
        missing_2.append("إضافة بند في خطة تقييم البرنامج")
    done_2 = len(missing_2) == 0
    step2_tabs_done = {
        "domains": dom_cnt > 0,
        "strategies": ts_cnt > 0 and as_cnt > 0,
        "policies": pol_cnt > 0 and gs_cnt > 0,
        "facilities": fac_cnt > 0 and pa_cnt > 0,
    }

    # --- المرحلة 3: المرجعيات الأكاديمية المقارنة ---
    ref_cnt = ReferenceProgram.objects.filter(program_specification_id=spec).count()
    ro_cnt = ReferenceObjective.objects.filter(
        reference_program_id__program_specification_id=spec
    ).count()
    lo_cnt = LearningOutcomes.objects.filter(
        reference_program_id__program_specification_id=spec
    ).count()
    rc_cnt = RefCourse.objects.filter(
        reference_program_id__program_specification_id=spec
    ).count()

    missing_3: list[str] = []
    if ref_cnt == 0:
        missing_3.append("إضافة مرجعية مقارنة واحدة على الأقل")
    else:
        if ro_cnt == 0:
            missing_3.append("إضافة هدف مرجعي واحد على الأقل")
        if lo_cnt == 0:
            missing_3.append("إضافة مخرج تعلم مرجعي واحد على الأقل")
        if rc_cnt == 0:
            missing_3.append("إضافة مقرر مرجعي واحد على الأقل")
    done_3 = len(missing_3) == 0

    # --- المرحلة 4: الأهداف والمخرجات وسمات الخريج ---
    g1_ok = gates_by_id.get(1, {}).get("passed", False)
    g2_ok = gates_by_id.get(2, {}).get("passed", False)
    g3_ok = gates_by_id.get(3, {}).get("passed", False)
    strat_linked_cnt = (
        PILOStrategyAlignment.objects.filter(program_specification=spec)
        .filter(
            models.Q(spec_teaching_strategies__isnull=False)
            | models.Q(spec_assessment_strategies__isnull=False)
        )
        .distinct()
        .count()
    )
    ga_cnt = GraduateSpecification.objects.filter(program_specification_id=spec).count()

    missing_4: list[str] = []
    if not g1_ok:
        missing_4.append("صياغة هدف واحد للبرنامج على الأقل")
    if not g2_ok:
        missing_4.append("تغطية مجالات مخرجات التعلم الأربعة (A, B, C, D)")
    if not g3_ok:
        missing_4.append("ربط جميع أهداف البرنامج بمخرجات التعلم في المصفوفة")
    if strat_linked_cnt == 0:
        missing_4.append("ربط مخرجات التعلم بطرق التدريس والتقييم")
    if ga_cnt == 0:
        missing_4.append("إضافة سمة خريج واحدة على الأقل")
    done_4 = len(missing_4) == 0
    step4_tabs_done = {
        "pos": g1_ok,
        "pilos": g2_ok,
        "matrix": g3_ok,
        "strategies": strat_linked_cnt > 0,
        "gas": ga_cnt > 0,
    }

    # --- المرحلة 5: المقررات والخطة الدراسية وخريطة المنهج ---
    g4_ok = gates_by_id.get(4, {}).get("passed", False)
    g5_ok = gates_by_id.get(5, {}).get("passed", False)
    missing_5: list[str] = []
    if not g5_ok:
        g5_errs = gates_by_id.get(5, {}).get("errors", [])
        missing_5.append(g5_errs[0] if g5_errs else "استكمال مقررات الخطة الدراسية والساعات المعتمدة")
    if not g4_ok:
        missing_5.append("تغطية جميع مخرجات التعلم في خريطة المنهج حتى مستوى الإتقان (M/A)")
    done_5 = len(missing_5) == 0
    step5_tabs_done = {
        "courses": spec.derived_courses.exists(),
        "plan": g5_ok,
        "cmap": g4_ok,
    }

    # --- المرحلة 6: المراجعة والاعتماد والتصدير ---
    all_gates_ok = bool(audit["summary"]["is_all_passed"])
    done_6 = bool(all_gates_ok and spec.status == ApprovalStatus.APPROVED)
    missing_6 = [] if done_6 else ["إرسال التوصيف للمراجع الأكاديمي واعتماده وترحيله من ضابط الجودة"]

    raw_steps = [
        (1, "الهوية والبيانات", done_1, missing_1),
        (2, "البنية التأسيسية", done_2, missing_2),
        (3, "المرجعيات المقارنة", done_3, missing_3),
        (4, "الأهداف والمخرجات", done_4, missing_4),
        (5, "المقررات والخطة", done_5, missing_5),
        (6, "الاعتماد والتصدير", done_6, missing_6),
    ]

    steps_map: dict[int, dict] = {}
    all_prev_done = True
    first_incomplete_num = None
    first_incomplete_title = ""
    first_incomplete_missing: list[str] = []
    max_unlocked = 1

    for num, title, is_done, missing in raw_steps:
        unlocked = True if num == 1 else all_prev_done
        if unlocked:
            max_unlocked = num
        lock_reason = ""
        if not unlocked and first_incomplete_num is not None:
            details_txt = "، ".join(first_incomplete_missing[:3])
            lock_reason = (
                f"لا يمكن الانتقال إلى المرحلة {num} قبل إكمال المرحلة {first_incomplete_num} "
                f"({first_incomplete_title}): {details_txt}."
            )

        steps_map[num] = {
            "num": num,
            "title": title,
            "done": is_done,
            "unlocked": unlocked,
            "missing": missing,
            "lock_reason": lock_reason,
            "url": reverse("program_specs:wizard_step", args=[spec.pk, num]),
        }

        if not is_done and first_incomplete_num is None:
            first_incomplete_num = num
            first_incomplete_title = title
            first_incomplete_missing = missing
        all_prev_done = all_prev_done and is_done

    completed_count = sum(1 for s in steps_map.values() if s["done"])
    return {
        "steps": steps_map,
        "ordered": [steps_map[i] for i in range(1, 7)],
        "max_unlocked_step": max_unlocked,
        "completed_count": completed_count,
        "progress_percent": int((completed_count / 6) * 100),
        "step2_tabs_done": step2_tabs_done,
        "step4_tabs_done": step4_tabs_done,
        "step5_tabs_done": step5_tabs_done,
    }


def _build_wizard_steps_meta(
    spec: ProgramSpecification,
    audit: dict,
    current_step: int,
    workflow: dict | None = None,
) -> list[dict]:
    if workflow is None:
        workflow = _evaluate_workflow_progress(spec, audit)
    meta_list = []
    for st in workflow["ordered"]:
        item = dict(st)
        item["active"] = st["num"] == current_step
        meta_list.append(item)
    return meta_list


def _workflow_unlock_payload(spec: ProgramSpecification, current_step: int, audit: dict | None = None) -> dict:
    wf = _evaluate_workflow_progress(spec, audit)
    nxt = wf["steps"].get(current_step + 1)
    return {
        "current_step_done": wf["steps"][current_step]["done"],
        "workflow_next_unlocked": bool(nxt and nxt["unlocked"]),
        "workflow_next_step": nxt["num"] if nxt else None,
        "workflow_next_url": nxt["url"] if nxt else "",
        "workflow_next_lock_reason": nxt["lock_reason"] if nxt else "",
        "workflow_completed_count": wf["completed_count"],
        "step4_tabs_done": wf["step4_tabs_done"],
        "step5_tabs_done": wf["step5_tabs_done"],
    }
