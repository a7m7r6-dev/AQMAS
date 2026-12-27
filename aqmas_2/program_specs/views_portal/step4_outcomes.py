"""
الخطوة 4: مواءمة وصياغة POs و PILOs والمصفوفات والاستراتيجيات وسمات الخريج (`program_specs/views_portal/step4_outcomes.py`).
"""

from __future__ import annotations

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from program_specs.models import (
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ReferenceObjective,
    SpecAssessmentStrategy,
    SpecTeachingStrategy,
    cleanup_reviewer_notes_for_instance,
)
from program_specs.services.alignment_helpers import get_consumed_reference_maps


def _handle_step4_outcomes_post(request, spec: ProgramSpecification):
    """الخطوة 4: المواءمة أولاً ← ثم الصياغة النهائية لـ POs و PILOs + المصفوفات والاستراتيجيات و GAs داخل program_specs."""
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "pos").strip()
    if subtab not in ("pos", "pilos", "matrix", "strategies", "gas"):
        subtab = "pos"

    tab_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 4])}?tab={subtab}"

    if action == "save_po":
        mapping_id = (request.POST.get("mapping_id") or "").strip()
        code = (request.POST.get("objective_code") or "").strip()
        text = (request.POST.get("final_objective_version") or "").strip()
        if not text:
            messages.warning(request, "يرجى كتابة الصياغة النهائية لهدف البرنامج.")
            return redirect(tab_url)

        with transaction.atomic():
            if mapping_id.isdigit():
                olm = get_object_or_404(
                    ObjectivesLinkingMapping, pk=int(mapping_id), program_specification_id=spec
                )
                if code:
                    olm.objective_code = code[:30]
                olm.final_objective_version = text
                olm.updated_by = request.user
                olm.save()
            else:
                if not code:
                    idx = (
                        ObjectivesLinkingMapping.objects.filter(
                            program_specification_id=spec
                        ).count()
                        + 1
                    )
                    while ObjectivesLinkingMapping.objects.filter(
                        program_specification_id=spec, objective_code=f"PO{idx}"
                    ).exists():
                        idx += 1
                    code = f"PO{idx}"
                olm = ObjectivesLinkingMapping.objects.create(
                    program_specification_id=spec,
                    objective_code=code[:30],
                    final_objective_version=text,
                    created_by=request.user,
                    updated_by=request.user,
                )

            if "sync_ref_checkboxes" in request.POST or not mapping_id.isdigit():
                ref_ids = [
                    int(v) for v in request.POST.getlist("ref_objective_ids") if str(v).isdigit()
                ]
                if "sync_ref_checkboxes" in request.POST or ref_ids:
                    valid_refs = ReferenceObjective.objects.filter(
                        pk__in=ref_ids, reference_program_id__program_specification_id=spec
                    )
                    olm.reference_Objective_id.set(valid_refs)

        linked_cnt = olm.reference_Objective_id.count()
        messages.success(
            request,
            f"تم اعتماد وحفظ صياغة هدف البرنامج ({olm.objective_code}) مع ({linked_cnt}) أهداف مرجعية "
            f"— تم إخفاء الأهداف المرجعية المستخدمة تلقائياً من القائمة التالية.",
        )
        return redirect(f"{tab_url}#po-{olm.pk}")

    if action == "delete_po":
        map_id_raw = (request.POST.get("mapping_id") or "").strip()
        if not map_id_raw.isdigit():
            return redirect(tab_url)
        olm = get_object_or_404(
            ObjectivesLinkingMapping, pk=int(map_id_raw), program_specification_id=spec
        )
        code = olm.objective_code
        linked_objs = list(olm.reference_Objective_id.all())
        with transaction.atomic():
            olm.reference_Objective_id.clear()
            cleanup_reviewer_notes_for_instance(
                olm, spec=spec, actor_user=request.user, item_label=str(olm)
            )
            olm.delete()
        used_map = get_consumed_reference_maps(spec)["used_ref_obj_map"]
        released_cnt = sum(1 for ro in linked_objs if ro.pk not in used_map)
        still_used = [ro for ro in linked_objs if ro.pk in used_map]
        if still_used:
            messages.info(
                request,
                f"تم حذف الهدف ({code}) — تحرر ({released_cnt}) هدف مرجعي، بينما لا تزال ({len(still_used)}) أهداف مرجعية مرتبطة بأهداف أخرى.",
            )
        else:
            messages.info(
                request,
                f"تم حذف الهدف ({code}) من هذا الإصدار وعادت أهدافه المرجعية ({released_cnt}) تلقائياً إلى قائمة الخيارات المتاحة.",
            )
        return redirect(tab_url)

    if action == "save_pilo":
        mapping_id = (request.POST.get("mapping_id") or "").strip()
        domain = (request.POST.get("pilos_type") or "A").strip().upper()
        if domain not in ("A", "B", "C", "D"):
            domain = "A"
        code = (request.POST.get("plo_code") or "").strip().upper()
        text = (request.POST.get("final_version") or "").strip()
        if not text:
            messages.warning(request, "يرجى كتابة الصياغة النهائية لمخرج التعلم (PILO).")
            return redirect(tab_url)

        if code and code[:1] in ("A", "B", "C", "D"):
            domain = code[:1]

        with transaction.atomic():
            if mapping_id.isdigit():
                lol = get_object_or_404(
                    LearningOutcomesLinkingMapping,
                    pk=int(mapping_id),
                    program_specification_id=spec,
                )
                if code:
                    lol.plo_code = code[:20]
                lol.pilos_type = domain
                lol.final_version = text
                lol.updated_by = request.user
                lol.save()
            else:
                if not code:
                    idx = (
                        LearningOutcomesLinkingMapping.objects.filter(
                            program_specification_id=spec, pilos_type=domain
                        ).count()
                        + 1
                    )
                    while LearningOutcomesLinkingMapping.objects.filter(
                        program_specification_id=spec, plo_code=f"{domain}{idx}"
                    ).exists():
                        idx += 1
                    code = f"{domain}{idx}"
                lol = LearningOutcomesLinkingMapping.objects.create(
                    program_specification_id=spec,
                    plo_code=code[:20],
                    pilos_type=domain,
                    final_version=text,
                    created_by=request.user,
                    updated_by=request.user,
                )

            PILOStrategyAlignment.objects.get_or_create(
                program_specification=spec,
                pilo_linking=lol,
                defaults={
                    "created_by": request.user,
                    "updated_by": request.user,
                },
            )

            if "sync_ref_checkboxes" in request.POST or not mapping_id.isdigit():
                ref_lo_ids = [
                    int(v) for v in request.POST.getlist("ref_outcome_ids") if str(v).isdigit()
                ]
                if "sync_ref_checkboxes" in request.POST or ref_lo_ids:
                    valid_los = LearningOutcomes.objects.filter(
                        pk__in=ref_lo_ids, reference_program_id__program_specification_id=spec
                    )
                    lol.course_id.set(valid_los)

        linked_cnt = lol.course_id.count()
        messages.success(
            request,
            f"تم اعتماد وحفظ مخرج التعلم ({lol.plo_code}) مع ({linked_cnt}) مخرجات مرجعية "
            f"— تم إخفاء العناصر المرجعية المستخدمة تلقائياً من القائمة التالية.",
        )
        return redirect(f"{tab_url}#pilo-{lol.pk}")

    if action == "delete_pilo":
        map_id_raw = (request.POST.get("mapping_id") or "").strip()
        if not map_id_raw.isdigit():
            return redirect(tab_url)
        lol = get_object_or_404(
            LearningOutcomesLinkingMapping,
            pk=int(map_id_raw),
            program_specification_id=spec,
        )
        code = lol.plo_code
        linked_los = list(lol.course_id.all())
        with transaction.atomic():
            lol.course_id.clear()
            MappingPILOsWithCourse.objects.filter(learning_outcomes_linking_id=lol).delete()
            cleanup_reviewer_notes_for_instance(
                lol, spec=spec, actor_user=request.user, item_label=str(lol)
            )
            lol.delete()
        used_map = get_consumed_reference_maps(spec)["used_ref_lo_map"]
        released_cnt = sum(1 for lo in linked_los if lo.pk not in used_map)
        still_used = [lo for lo in linked_los if lo.pk in used_map]
        if still_used:
            messages.info(
                request,
                f"تم حذف المخرج ({code}) — تحرر ({released_cnt}) مخرج مرجعي، بينما لا تزال ({len(still_used)}) مخرجات مرتبطة بمخرجات أخرى.",
            )
        else:
            messages.info(
                request,
                f"تم حذف المخرج ({code}) وعادت مخرجاته المرجعية ({released_cnt}) تلقائياً إلى قائمة الخيارات المتاحة.",
            )
        return redirect(tab_url)

    if action == "quick_add_strategy":
        stype = (request.POST.get("strategy_kind") or "teaching").strip()
        sname = (request.POST.get("strategy_name") or "").strip()
        sdesc = (request.POST.get("strategy_description") or "").strip() or None
        if not sname:
            messages.warning(request, "يرجى كتابة اسم الاستراتيجية.")
            return redirect(tab_url)

        if stype == "assessment":
            SpecAssessmentStrategy.objects.create(
                program_specification=spec,
                strategy_name=sname[:150],
                description=sdesc,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة طريقة التقييم ({sname}) داخل هذا الإصدار بنجاح.")
        else:
            SpecTeachingStrategy.objects.create(
                program_specification=spec,
                strategy_name=sname[:150],
                description=sdesc,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة طريقة التدريس ({sname}) داخل هذا الإصدار بنجاح.")
        return redirect(tab_url)

    if action == "save_ga":
        gs_id = (request.POST.get("gs_id") or "").strip()
        code = (request.POST.get("attribute_code") or "").strip().upper()
        title = (request.POST.get("title") or "").strip()
        desc = (request.POST.get("description") or "").strip()
        if not title:
            messages.warning(request, "يرجى إدخال عنوان سمة/مواصفة الخريج.")
            return redirect(tab_url)

        if gs_id.isdigit():
            gs = get_object_or_404(
                GraduateSpecification, pk=int(gs_id), program_specification_id=spec
            )
            if code:
                gs.attribute_code = code[:20]
            gs.title = title[:150]
            gs.description = desc
            gs.updated_by = request.user
            gs.save()
        else:
            if not code:
                idx = GraduateSpecification.objects.filter(program_specification_id=spec).count() + 1
                while GraduateSpecification.objects.filter(
                    program_specification_id=spec, attribute_code=f"GA{idx}"
                ).exists():
                    idx += 1
                code = f"GA{idx}"
            gs = GraduateSpecification.objects.create(
                program_specification_id=spec,
                attribute_code=code[:20],
                title=title[:150],
                description=desc,
                created_by=request.user,
                updated_by=request.user,
            )

        messages.success(request, f"تم حفظ سمة الخريج ({gs.attribute_code} — {gs.title}) بنجاح.")
        return redirect(tab_url)

    if action == "delete_ga":
        gs_id_raw = (request.POST.get("gs_id") or "").strip()
        if not gs_id_raw.isdigit():
            return redirect(tab_url)
        gs = get_object_or_404(
            GraduateSpecification, pk=int(gs_id_raw), program_specification_id=spec
        )
        title = gs.title
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(
                gs, spec=spec, actor_user=request.user, item_label=title
            )
            gs.delete()
        messages.info(request, f"تم حذف سمة الخريج ({title}).")
        return redirect(tab_url)

    return redirect(tab_url)
