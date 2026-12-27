"""
نقاط الحفظ الفوري بالخلفية (AJAX JSON Endpoints) داخل `program_specs/views_portal/ajax_api.py`.
"""

from __future__ import annotations

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.permissions import can_edit_spec
from core.services import audit_program_validation_gates
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ReferenceObjective,
    ReviewerNote,
    SpecAssessmentStrategy,
    SpecTeachingStrategy,
)
from program_specs.services.alignment_helpers import (
    COVERAGE_INPUT_MAP,
    get_consumed_reference_maps,
    normalize_coverage_code,
)
from program_specs.services.workflow_permissions import get_spec_review_summary
from program_specs.views_portal.helpers import _parse_positive_int_or_none
from program_specs.views_portal.workflow import (
    _evaluate_workflow_progress,
    _workflow_unlock_payload,
)


def _parse_json_body(request) -> dict:
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return request.POST.dict()


def _require_step_unlocked_json(request, spec: ProgramSpecification, required_step: int):
    if not can_edit_spec(request.user, spec):
        return JsonResponse(
            {"ok": False, "error": "الوثيقة مقفلة حالياً ولا يمكن تعديلها في هذه المرحلة."},
            status=403,
        )
    wf = _evaluate_workflow_progress(spec)
    if not wf["steps"][required_step]["unlocked"]:
        return JsonResponse(
            {"ok": False, "error": wf["steps"][required_step]["lock_reason"]},
            status=403,
        )
    return None


@login_required
@require_POST
def api_resolve_reviewer_note(request, spec_id: int):
    """تأكيد الموصّف لمعالجة ملاحظة المراجع مع حفظ رد/توضيح المعالجة (resolution_note)."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    if not can_edit_spec(request.user, spec):
        return JsonResponse(
            {"ok": False, "error": "لا يمكن تعديل حالة الملاحظات والوثيقة مقفلة."},
            status=403,
        )

    payload = _parse_json_body(request)
    note_id = _parse_positive_int_or_none(payload.get("note_id"))
    if note_id is None:
        return JsonResponse({"ok": False, "error": "معرّف الملاحظة غير صالح."}, status=400)

    note = ReviewerNote.objects.filter(pk=note_id, program_specification=spec).first()
    if note is None:
        return JsonResponse({"ok": False, "error": "الملاحظة غير موجودة في هذه الوثيقة."}, status=404)

    if "resolved" in payload:
        new_state = bool(payload.get("resolved"))
    else:
        new_state = not note.is_resolved

    update_fields = ["is_resolved", "resolved_by", "resolved_at", "updated_by", "updated"]
    if "resolution_note" in payload:
        note.resolution_note = str(payload.get("resolution_note") or "").strip()[:1000]
        update_fields.append("resolution_note")

    note.is_resolved = new_state
    note.resolved_by = request.user if new_state else None
    note.resolved_at = timezone.now() if new_state else None
    note.updated_by = request.user
    note.save(update_fields=update_fields)

    summary = get_spec_review_summary(spec)
    return JsonResponse(
        {
            "ok": True,
            "note_id": note.pk,
            "is_resolved": note.is_resolved,
            "resolution_note": note.resolution_note,
            "open_issues_count": summary["open_issues_count"],
            "open_negative_count": summary["open_negative_count"],
            "resolved_count": summary["resolved_count"],
            "can_submit_to_reviewer": summary["open_issues_count"] == 0,
        }
    )


@login_required
@require_POST
def api_cycle_curriculum_cell(request, spec_id: int):
    """تبديل خلية خريطة المنهج (فارغ -> I -> P -> M/A) داخل إصدار التوصيف."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 5)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    cl_id = _parse_positive_int_or_none(payload.get("course_linking_id") or payload.get("course_id"))
    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    if cl_id is None or lol_id is None:
        return JsonResponse({"ok": False, "error": "معرّف المقرر أو مخرج التعلم غير صالح."}, status=400)

    cl = CoursesLinking.objects.filter(pk=cl_id, program_specification_id=spec).first()
    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not cl or not lol:
        return JsonResponse(
            {"ok": False, "error": "المقرر أو مخرج التعلم غير موجود في هذا الإصدار"}, status=404
        )

    existing_cells = list(
        MappingPILOsWithCourse.objects.filter(
            courses_linking_id=cl, learning_outcomes_linking_id=lol
        ).order_by("pk")
    )
    current_code = normalize_coverage_code(existing_cells[0].level) if existing_cells else ""
    requested_level = (payload.get("level") or "").strip().upper()
    if "level" in payload:
        if requested_level in ("I", "P", "M/A"):
            next_code = requested_level
        elif requested_level == "M":
            next_code = "P"
        elif requested_level in ("A", "MA"):
            next_code = "M/A"
        else:
            next_code = ""
    else:
        cycle_order = {"": "I", "I": "P", "P": "M/A", "M/A": ""}
        next_code = cycle_order.get(current_code, "I")

    from django.db import transaction

    with transaction.atomic():
        if not next_code:
            MappingPILOsWithCourse.objects.filter(
                courses_linking_id=cl, learning_outcomes_linking_id=lol
            ).delete()
        else:
            db_level = COVERAGE_INPUT_MAP[next_code]
            if existing_cells:
                primary = existing_cells[0]
                if len(existing_cells) > 1:
                    MappingPILOsWithCourse.objects.filter(
                        pk__in=[c.pk for c in existing_cells[1:]]
                    ).delete()
                primary.level = db_level
                primary.updated_by = request.user
                primary.save(update_fields=["level", "updated_by", "updated"])
            else:
                MappingPILOsWithCourse.objects.create(
                    courses_linking_id=cl,
                    learning_outcomes_linking_id=lol,
                    course=None,
                    pilo=None,
                    level=db_level,
                    created_by=request.user,
                    updated_by=request.user,
                )

    lol_cells = list(
        MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id=lol,
            courses_linking_id__program_specification_id=spec,
        )
    )
    counts = {"I": 0, "P": 0, "MA": 0, "M": 0, "A": 0}
    for m in lol_cells:
        c = normalize_coverage_code(m.level)
        if c == "I":
            counts["I"] += 1
        elif c == "P":
            counts["P"] += 1
            counts["M"] += 1
        elif c == "M/A":
            counts["MA"] += 1
            counts["A"] += 1

    audit = audit_program_validation_gates(spec)
    gate4 = next((g for g in audit["gates"] if g["id"] == 4), None)

    return JsonResponse(
        {
            "ok": True,
            "course_id": cl.pk,
            "course_linking_id": cl.pk,
            "pilo_id": lol.pk,
            "lol_id": lol.pk,
            "pilo_code": lol.plo_code,
            "code": next_code,
            "pilo_counts": counts,
            "has_advanced": counts["MA"] > 0,
            "gate4_passed": gate4["passed"] if gate4 else False,
            "gates_passed_count": audit["summary"]["passed_count"],
            "completion_percent": audit["summary"]["completion_percent"],
            **_workflow_unlock_payload(spec, 5, audit),
        }
    )


@login_required
@require_POST
def api_toggle_po_pilo(request, spec_id: int):
    """تبديل ارتباط هدف البرنامج (PO) بمخرج التعلم (PILO)."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 4)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    olm_id = _parse_positive_int_or_none(payload.get("olm_id") or payload.get("po_id"))
    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    if olm_id is None or lol_id is None:
        return JsonResponse({"ok": False, "error": "معرّف الهدف أو مخرج التعلم غير صالح."}, status=400)

    olm = ObjectivesLinkingMapping.objects.filter(pk=olm_id, program_specification_id=spec).first()
    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not olm or not lol:
        return JsonResponse({"ok": False, "error": "العنصر غير موجود في هذا الإصدار"}, status=404)

    if olm.learning_outcomes_linking_id.filter(pk=lol.pk).exists():
        olm.learning_outcomes_linking_id.remove(lol)
        mapped = False
    else:
        olm.learning_outcomes_linking_id.add(lol)
        mapped = True

    audit = audit_program_validation_gates(spec)
    gate3 = next((g for g in audit["gates"] if g["id"] == 3), None)

    return JsonResponse(
        {
            "ok": True,
            "olm_id": olm.pk,
            "lol_id": lol.pk,
            "mapped": mapped,
            "po_covered": olm.learning_outcomes_linking_id.exists(),
            "gate3_passed": gate3["passed"] if gate3 else False,
            "gates_passed_count": audit["summary"]["passed_count"],
            "completion_percent": audit["summary"]["completion_percent"],
            **_workflow_unlock_payload(spec, 4, audit),
        }
    )


@login_required
@require_POST
def api_toggle_pilo_strategy(request, spec_id: int):
    """تبديل ربط طريقة تدريس أو تقييم بمخرج التعلم."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 4)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    strat_id = _parse_positive_int_or_none(payload.get("strategy_id"))
    if lol_id is None or strat_id is None:
        return JsonResponse({"ok": False, "error": "معرّف المخرج أو الاستراتيجية غير صالح."}, status=400)

    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not lol:
        return JsonResponse({"ok": False, "error": "المخرج غير موجود في هذا الإصدار"}, status=404)

    kind = (payload.get("kind") or "teaching").strip()

    alignment, _ = PILOStrategyAlignment.objects.get_or_create(
        program_specification=spec,
        pilo_linking=lol,
        defaults={"created_by": request.user, "updated_by": request.user},
    )

    if kind == "assessment":
        strat = SpecAssessmentStrategy.objects.filter(
            pk=strat_id, program_specification=spec
        ).first()
        if strat is None:
            return JsonResponse({"ok": False, "error": "استراتيجية التقييم غير موجودة في هذا الإصدار."}, status=404)
        if alignment.spec_assessment_strategies.filter(pk=strat.pk).exists():
            alignment.spec_assessment_strategies.remove(strat)
            checked = False
        else:
            alignment.spec_assessment_strategies.add(strat)
            checked = True
    else:
        strat = SpecTeachingStrategy.objects.filter(
            pk=strat_id, program_specification=spec
        ).first()
        if strat is None:
            return JsonResponse({"ok": False, "error": "استراتيجية التدريس غير موجودة في هذا الإصدار."}, status=404)
        if alignment.spec_teaching_strategies.filter(pk=strat.pk).exists():
            alignment.spec_teaching_strategies.remove(strat)
            checked = False
        else:
            alignment.spec_teaching_strategies.add(strat)
            checked = True

    return JsonResponse(
        {
            "ok": True,
            "lol_id": lol.pk,
            "kind": kind,
            "strategy_id": strat.pk,
            "checked": checked,
            **_workflow_unlock_payload(spec, 4),
        }
    )


@login_required
@require_POST
def api_toggle_ga_pilo(request, spec_id: int):
    """تبديل ربط سمة الخريج بمخرج التعلم."""
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 4)
    if blocked:
        return blocked
    payload = _parse_json_body(request)

    gs_id = _parse_positive_int_or_none(payload.get("gs_id") or payload.get("ga_id"))
    lol_id = _parse_positive_int_or_none(payload.get("lol_id") or payload.get("pilo_id"))
    if gs_id is None or lol_id is None:
        return JsonResponse({"ok": False, "error": "معرّف سمة الخريج أو مخرج التعلم غير صالح."}, status=400)

    gs = GraduateSpecification.objects.filter(pk=gs_id, program_specification_id=spec).first()
    lol = LearningOutcomesLinkingMapping.objects.filter(
        pk=lol_id, program_specification_id=spec
    ).first()
    if not gs or not lol:
        return JsonResponse({"ok": False, "error": "العنصر غير موجود في هذا الإصدار"}, status=404)

    if gs.learning_outcomes_linking_id.filter(pk=lol.pk).exists():
        gs.learning_outcomes_linking_id.remove(lol)
        mapped = False
    else:
        gs.learning_outcomes_linking_id.add(lol)
        mapped = True

    return JsonResponse(
        {
            "ok": True,
            "gs_id": gs.pk,
            "lol_id": lol.pk,
            "mapped": mapped,
            **_workflow_unlock_payload(spec, 4),
        }
    )


@login_required
@require_POST
def api_toggle_ref_link(request, spec_id: int):
    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    payload = _parse_json_body(request)
    kind = (payload.get("kind") or "").strip()
    mapping_id = _parse_positive_int_or_none(payload.get("mapping_id"))
    ref_item_id = _parse_positive_int_or_none(payload.get("ref_item_id"))
    if kind not in ("po_ref", "pilo_ref", "course_ref"):
        return JsonResponse({"ok": False, "error": "نوع ربط غير معروف"}, status=400)
    if mapping_id is None or ref_item_id is None:
        return JsonResponse({"ok": False, "error": "معرّفات الربط غير صالحة."}, status=400)

    if kind == "po_ref":
        blocked = _require_step_unlocked_json(request, spec, 4)
        if blocked:
            return blocked
        olm = ObjectivesLinkingMapping.objects.filter(
            pk=mapping_id, program_specification_id=spec
        ).first()
        ro = ReferenceObjective.objects.filter(
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        ).first()
        if olm is None or ro is None:
            return JsonResponse({"ok": False, "error": "الهدف أو الهدف المرجعي غير موجود في هذا الإصدار."}, status=404)
        if olm.reference_Objective_id.filter(pk=ro.pk).exists():
            olm.reference_Objective_id.remove(ro)
            checked = False
        else:
            olm.reference_Objective_id.add(ro)
            checked = True
        used_map = get_consumed_reference_maps(spec)["used_ref_obj_map"]
        total_pool = ReferenceObjective.objects.filter(
            reference_program_id__program_specification_id=spec
        ).count()
        used_in = used_map.get(ro.pk, [])
        return JsonResponse(
            {
                "ok": True,
                "checked": checked,
                "linked_count": olm.reference_Objective_id.count(),
                "ref_item_id": ro.pk,
                "is_consumed": bool(used_in),
                "used_in": used_in,
                "pool_used": len(used_map),
                "pool_available": max(0, total_pool - len(used_map)),
            }
        )

    if kind == "pilo_ref":
        blocked = _require_step_unlocked_json(request, spec, 4)
        if blocked:
            return blocked
        lol = LearningOutcomesLinkingMapping.objects.filter(
            pk=mapping_id, program_specification_id=spec
        ).first()
        lo = LearningOutcomes.objects.filter(
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        ).first()
        if lol is None or lo is None:
            return JsonResponse({"ok": False, "error": "المخرج أو المخرج المرجعي غير موجود في هذا الإصدار."}, status=404)
        if lol.course_id.filter(pk=lo.pk).exists():
            lol.course_id.remove(lo)
            checked = False
        else:
            lol.course_id.add(lo)
            checked = True
        used_map = get_consumed_reference_maps(spec)["used_ref_lo_map"]
        total_pool = LearningOutcomes.objects.filter(
            reference_program_id__program_specification_id=spec
        ).count()
        used_in = used_map.get(lo.pk, [])
        return JsonResponse(
            {
                "ok": True,
                "checked": checked,
                "linked_count": lol.course_id.count(),
                "ref_item_id": lo.pk,
                "is_consumed": bool(used_in),
                "used_in": used_in,
                "pool_used": len(used_map),
                "pool_available": max(0, total_pool - len(used_map)),
            }
        )

    if kind == "course_ref":
        blocked = _require_step_unlocked_json(request, spec, 5)
        if blocked:
            return blocked
        cl = CoursesLinking.objects.filter(
            pk=mapping_id, program_specification_id=spec
        ).first()
        rc = RefCourse.objects.filter(
            pk=ref_item_id,
            reference_program_id__program_specification_id=spec,
        ).first()
        if cl is None or rc is None:
            return JsonResponse({"ok": False, "error": "المقرر أو المقرر المرجعي غير موجود في هذا الإصدار."}, status=404)
        if cl.course_id.filter(pk=rc.pk).exists():
            cl.course_id.remove(rc)
            checked = False
        else:
            cl.course_id.add(rc)
            checked = True
        used_map = get_consumed_reference_maps(spec)["used_ref_course_map"]
        total_pool = RefCourse.objects.filter(
            reference_program_id__program_specification_id=spec
        ).count()
        used_in = used_map.get(rc.pk, [])
        return JsonResponse(
            {
                "ok": True,
                "checked": checked,
                "linked_count": cl.course_id.count(),
                "ref_item_id": rc.pk,
                "is_consumed": bool(used_in),
                "used_in": used_in,
                "pool_used": len(used_map),
                "pool_available": max(0, total_pool - len(used_map)),
            }
        )

    return JsonResponse({"ok": False, "error": "نوع ربط غير معروف"}, status=400)


@login_required
@require_POST
def api_upload_annex_image(request, spec_id: int):
    """رفع صورة من المحرر النصي للتقرير المرجعي وحفظها محلياً."""
    import io
    from pathlib import Path
    import uuid
    from django.conf import settings
    from PIL import Image

    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
    if spec is None:
        return JsonResponse({"ok": False, "error": "وثيقة التوصيف غير موجودة."}, status=404)
    blocked = _require_step_unlocked_json(request, spec, 3)
    if blocked:
        return blocked
    uploaded = request.FILES.get("image")
    if not uploaded:
        return JsonResponse({"ok": False, "error": "لم يتم إرفاق ملف صورة"}, status=400)
    if uploaded.size > 10 * 1024 * 1024:
        return JsonResponse(
            {"ok": False, "error": "حجم الصورة يتجاوز الحد المسموح (10 ميجابايت)"}, status=400
        )

    try:
        raw = uploaded.read()
        with Image.open(io.BytesIO(raw)) as img:
            fmt = img.format if img.format in ("PNG", "JPEG") else "PNG"
            ext = "jpg" if fmt == "JPEG" else "png"
            out_img = img
            if fmt == "JPEG" and img.mode != "RGB":
                out_img = img.convert("RGB")
            elif fmt == "PNG" and img.mode not in ("RGB", "RGBA", "L", "P"):
                out_img = img.convert("RGBA")

            target_dir = Path(settings.MEDIA_ROOT) / "annexes"
            target_dir.mkdir(parents=True, exist_ok=True)
            fname = f"spec{spec_id}_{uuid.uuid4().hex[:12]}.{ext}"
            out_img.save(target_dir / fname, format=fmt)
    except Exception:
        return JsonResponse({"ok": False, "error": "الملف المرفوع ليس صورة صالحة"}, status=400)

    media_prefix = "/" + settings.MEDIA_URL.strip("/") + "/"
    return JsonResponse({"ok": True, "url": f"{media_prefix}annexes/{fname}"})
