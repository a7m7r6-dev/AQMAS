"""
الخطوة 2: التأسيس القبلي للمجالات وطرق التدريس والتقييم والسياسات وسلم التقديرات والمرافق (`program_specs/views_portal/step2_setup.py`).
"""

from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse

from program_specs.models import (
    CoursesLinking,
    Domain as SpecDomain,
    ProgramSpecification,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
    cleanup_reviewer_notes_for_instance,
)
from program_specs.views_portal.helpers import (
    _clean_pasted_lines,
    _parse_decimal_or_none,
    _parse_int,
)


def _handle_step2_setup_post(request, spec: ProgramSpecification):
    """الخطوة 2: التأسيس القبلي للمجالات العلمية، طرق التدريس والتقييم، السياسات، سلم التقديرات، المرافق، وخطة التقييم."""
    action = (request.POST.get("action") or "").strip()
    subtab = (request.POST.get("subtab") or "domains").strip()
    if subtab not in ("domains", "strategies", "policies", "facilities"):
        subtab = "domains"
    base_url = f"{reverse('program_specs:wizard_step', args=[spec.pk, 2])}?tab={subtab}"

    if action == "save_spec_domain":
        dom_id = (request.POST.get("domain_id") or "").strip()
        theme_code = (request.POST.get("theme_code") or "").strip()
        domain_name = (request.POST.get("domain_name") or "").strip()
        raw_order = (request.POST.get("order") or "").strip()

        if not domain_name:
            messages.warning(request, "يرجى كتابة اسم المجال العلمي.")
            return redirect(base_url)

        old_theme_code = None
        if dom_id.isdigit():
            dom = get_object_or_404(SpecDomain, pk=int(dom_id), program_specification=spec)
            old_theme_code = dom.theme_code
            if theme_code in {str(i) for i in range(10)}:
                dom.theme_code = theme_code
            dom.domain_name = domain_name[:150]
            if raw_order:
                dom.order = _parse_int(raw_order, default=dom.order or 1, min_v=1, max_v=10)
            dom.updated_by = request.user
        else:
            used_codes = set(
                SpecDomain.objects.filter(program_specification=spec).values_list("theme_code", flat=True)
            )
            if not theme_code or theme_code not in {str(i) for i in range(10)}:
                free_codes = [str(i) for i in range(10) if str(i) not in used_codes]
                theme_code = free_codes[0] if free_codes else "0"
            default_ord = min(max(len(used_codes) + 1, 1), 10)
            dom = SpecDomain(
                program_specification=spec,
                theme_code=theme_code,
                domain_name=domain_name[:150],
                order=_parse_int(raw_order, default=default_ord, min_v=1, max_v=10) if raw_order else default_ord,
                created_by=request.user,
                updated_by=request.user,
            )
        try:
            with transaction.atomic():
                dom.full_clean()
                dom.save()
                if old_theme_code is not None and dom.theme_code != old_theme_code:
                    for cl in CoursesLinking.objects.filter(
                        program_specification_id=spec, domain_id=dom
                    ).select_related("domain_id"):
                        new_code = cl.build_course_code()
                        if new_code != cl.course_code:
                            cl.course_code = new_code
                            cl.updated_by = request.user
                            cl.save(update_fields=["course_code", "updated_by", "updated"])
            messages.success(request, f"تم حفظ المجال العلمي ({dom}) بنجاح.")
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
        return redirect(base_url)

    if action == "delete_spec_domain":
        dom_id_raw = (request.POST.get("domain_id") or "").strip()
        if not dom_id_raw.isdigit():
            messages.error(request, "معرّف المجال العلمي غير صالح.")
            return redirect(base_url)
        dom = get_object_or_404(
            SpecDomain, pk=int(dom_id_raw), program_specification=spec
        )
        lbl = str(dom)
        affected_courses = list(
            CoursesLinking.objects.filter(program_specification_id=spec, domain_id=dom)
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(
                dom, spec=spec, actor_user=request.user, item_label=lbl
            )
            dom.delete()
            for cl in affected_courses:
                cl.domain_id = None
                new_code = cl.build_course_code()
                if new_code != cl.course_code:
                    cl.course_code = new_code
                    cl.updated_by = request.user
                    cl.save(update_fields=["course_code", "updated_by", "updated"])
        messages.info(request, f"تم حذف المجال العلمي ({lbl}).")
        return redirect(base_url)

    if action == "add_spec_strategy":
        kind = (request.POST.get("strategy_kind") or "teaching").strip()
        name = (request.POST.get("strategy_name") or "").strip()
        desc = (request.POST.get("strategy_description") or "").strip() or None
        bulk = (request.POST.get("bulk_strategies") or "").strip()

        added = 0
        lines = _clean_pasted_lines(bulk) if bulk else ([name] if name else [])
        if not lines:
            messages.warning(request, "يرجى كتابة اسم الاستراتيجية أو لصق قائمة بها.")
            return redirect(base_url)

        for ln in lines:
            title_part, desc_part = (ln.split(":", 1) + [desc])[:2] if ":" in ln else (ln, desc)
            title_clean = title_part.strip()[:150]
            desc_clean = (desc_part or "").strip() or None
            if not title_clean:
                continue
            if kind == "assessment":
                SpecAssessmentStrategy.objects.create(
                    program_specification=spec,
                    strategy_name=title_clean,
                    description=desc_clean,
                    created_by=request.user,
                    updated_by=request.user,
                )
            else:
                SpecTeachingStrategy.objects.create(
                    program_specification=spec,
                    strategy_name=title_clean,
                    description=desc_clean,
                    created_by=request.user,
                    updated_by=request.user,
                )
            added += 1

        lbl_kind = "التقييم" if kind == "assessment" else "التدريس"
        messages.success(request, f"تمت إضافة ({added}) من طرق {lbl_kind} بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_strategy":
        kind = (request.POST.get("strategy_kind") or "teaching").strip()
        model_cls = SpecAssessmentStrategy if kind == "assessment" else SpecTeachingStrategy
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(model_cls, pk=int(item_id_raw), program_specification=spec)
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(
                obj, spec=spec, actor_user=request.user, item_label=str(obj)
            )
            obj.delete()
        messages.info(request, "تم حذف الطريقة بنجاح.")
        return redirect(base_url)

    if action == "add_spec_policy":
        title = (request.POST.get("policy_title") or "").strip()
        text = (request.POST.get("policy_text") or "").strip()
        if not title or not text:
            messages.warning(request, "يرجى إدخال عنوان السياسة ونصها.")
            return redirect(base_url)
        SpecProgramPolicy.objects.create(
            program_specification=spec,
            policy_title=title[:150],
            policy_text=text,
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, f"تمت إضافة السياسة ({title}) بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_policy":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecProgramPolicy, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(
                obj, spec=spec, actor_user=request.user, item_label=str(obj)
            )
            obj.delete()
        messages.info(request, "تم حذف السياسة.")
        return redirect(base_url)

    if action == "add_spec_grading":
        grade_ar = (request.POST.get("grade_ar") or "").strip()
        grade_en = (request.POST.get("grade_en") or "").strip()
        min_s = _parse_decimal_or_none(request.POST.get("min_score"))
        max_s = _parse_decimal_or_none(request.POST.get("max_score"))
        is_passing = request.POST.get("is_passing") == "1"
        if not grade_ar or min_s is None or max_s is None:
            messages.warning(request, "يرجى إدخال التقدير والنطاق الرقمي.")
            return redirect(base_url)
        gs = SpecGradingScale(
            program_specification=spec,
            grade_ar=grade_ar[:80],
            grade_en=grade_en[:80],
            min_score=min_s,
            max_score=max_s,
            is_passing=is_passing,
            created_by=request.user,
            updated_by=request.user,
        )
        try:
            gs.full_clean()
            gs.save()
            messages.success(request, f"تمت إضافة بند التقدير ({gs}) بنجاح.")
        except ValidationError as exc:
            messages.error(request, "؛ ".join(exc.messages))
        return redirect(base_url)

    if action == "delete_spec_grading":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecGradingScale, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(
                obj, spec=spec, actor_user=request.user, item_label=str(obj)
            )
            obj.delete()
        messages.info(request, "تم حذف بند التقدير.")
        return redirect(base_url)

    if action == "add_spec_facility":
        fname = (request.POST.get("facility_name") or "").strip()
        ftype = (request.POST.get("facility_type") or "").strip()
        if not fname:
            messages.warning(request, "يرجى إدخال اسم ومواصفات المرفق.")
            return redirect(base_url)
        SpecFacilityRequired.objects.create(
            program_specification=spec,
            facility_name=fname[:150],
            facility_type=ftype[:100],
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, f"تمت إضافة المرفق ({fname}) بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_facility":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecFacilityRequired, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(
                obj, spec=spec, actor_user=request.user, item_label=str(obj)
            )
            obj.delete()
        messages.info(request, "تم حذف المرفق.")
        return redirect(base_url)

    if action == "add_spec_assessment":
        atype = (request.POST.get("assessment_type") or "").strip()
        instruments = (request.POST.get("instruments_used") or "").strip()
        sample = (request.POST.get("sample") or "").strip()
        if not atype:
            messages.warning(request, "يرجى إدخال الجهة المقيمة.")
            return redirect(base_url)
        SpecProgramAssessment.objects.create(
            program_specification=spec,
            assessment_type=atype[:150],
            instruments_used=instruments or None,
            sample=sample[:100],
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, "تمت إضافة بند خطة تقييم البرنامج بنجاح.")
        return redirect(base_url)

    if action == "delete_spec_assessment":
        item_id_raw = (request.POST.get("item_id") or "").strip()
        if not item_id_raw.isdigit():
            return redirect(base_url)
        obj = get_object_or_404(
            SpecProgramAssessment, pk=int(item_id_raw), program_specification=spec
        )
        with transaction.atomic():
            cleanup_reviewer_notes_for_instance(
                obj, spec=spec, actor_user=request.user, item_label=str(obj)
            )
            obj.delete()
        messages.info(request, "تم حذف بند التقييم.")
        return redirect(base_url)

    if action in ("seed_default_strategies", "seed_default_grading"):
        messages.error(request, "غير مسموح بإضافة بيانات مسبقة؛ يرجى إدخال البيانات يدوياً.")
        return redirect(base_url)

    return redirect(base_url)
