"""
بوابة إدارة الهيكل الأكاديمي الفعلي والخطط الدراسية واللوائح (app1).
تُمثّل المرحلة الأولى التأسيسية للبرنامج الأكاديمي، وتعرض السجل الرسمي المعتمد
للأهداف (POs) والمخرجات (PILOs) وسمات الخريج (GAs) وخريطة المنهج للقراءة فقط بعد ترحيلها من app2.
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, models, transaction
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from academic_structure.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    CourseOffering,
    Domain,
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
from academic_structure.services.study_plan_helpers import build_study_plan_context
from academic_structure.views import _build_caqa_10_row_structure
from program_specs.models import MappingPILOsWithCourse, ProgramSpecification
from program_specs.services.alignment_helpers import normalize_coverage_code
from core.context_processors import get_ssot_context, resolve_active_university
from core.models import ApprovalStatus, InstitutionProfile
from core.services import audit_program_validation_gates


INSTRUMENT_CHOICES = [
    ("Questionnaire", "استبانة (Questionnaire)"),
    ("Meetings", "اجتماعات (Meetings)"),
    ("Self - assessment tools + report", "أدوات تقييم ذاتي وتقرير"),
    ("Interviews", "مقابلات (Interviews)"),
    ("Workshops", "ورش عمل (Workshops)"),
]


def _ensure_standard_levels() -> dict[tuple[int, int], AcademicLevel]:
    """ضمان وجود المستويات الأربعة والفصول الثمانية القياسية تلقائياً دون إشغال الأكاديمي بها."""
    year_names = {
        1: "السنة الأولى",
        2: "السنة الثانية",
        3: "السنة الثالثة",
        4: "السنة الرابعة",
    }
    sem_names = {
        1: "الفصل الأول",
        2: "الفصل الثاني",
    }
    result: dict[tuple[int, int], AcademicLevel] = {}
    order_counter = 1
    for lvl in (1, 2, 3, 4):
        for sem in (1, 2):
            obj = AcademicLevel.objects.filter(
                level_number=str(lvl), semester_number=str(sem)
            ).first()
            if obj is None:
                obj = AcademicLevel.objects.create(
                    level_code=f"L{lvl}S{sem}",
                    level_number=str(lvl),
                    semester_number=str(sem),
                    academic_year_name=year_names[lvl],
                    semester_name=sem_names[sem],
                    order=order_counter,
                )
            result[(lvl, sem)] = obj
            order_counter += 1
    return result


# ==============================================================================
# 1. البوابة الموحدة للبرامج الأكاديمية والهيكل التنظيمي (/ و /app1/)
# ==============================================================================


@login_required
def programs_hub_view(request):
    """البوابة الرئيسية للنظام: تعرض شجرة الجامعة/الكليات/الأقسام للقراءة وبطاقات كافة البرامج."""
    if request.method == "POST" and request.POST.get("action") == "create_program":
        dept_id = (request.POST.get("academic_unit_id") or "").strip()
        prog_code = (request.POST.get("program_code") or "").strip().upper()
        prog_name = (request.POST.get("program_name") or "").strip()
        degree = (request.POST.get("degree_awarded") or "بكالوريوس العلوم").strip()
        dur_str = (request.POST.get("duration_years") or "4").strip()
        pass_str = (request.POST.get("passing_grade") or "50").strip()
        mission = (request.POST.get("mission") or "").strip()

        if not dept_id.isdigit() or not prog_code or not prog_name:
            messages.warning(request, "يرجى اختيار القسم الأكاديمي وإدخال رمز واسم البرنامج.")
            return redirect("academic_structure:programs_hub")

        dept = get_object_or_404(AcademicUnit, pk=int(dept_id))
        if AcademicProgram.objects.filter(
            academic_unit_id=dept, program_code=prog_code
        ).exists():
            messages.error(request, f"يوجد برنامج مسجل مسبقاً برمز ({prog_code}) في هذا القسم.")
            return redirect("academic_structure:programs_hub")

        try:
            pass_val = Decimal(pass_str)
        except Exception:
            pass_val = Decimal("50.00")

        inst = InstitutionProfile.get_active()
        start_yr = 2025
        if inst and inst.active_academic_year and inst.active_academic_year[:4].isdigit():
            start_yr = int(inst.active_academic_year[:4])

        with transaction.atomic():
            _ensure_standard_levels()
            prog = AcademicProgram.objects.create(
                academic_unit_id=dept,
                program_code=prog_code[:20],
                program_name=prog_name[:150],
                degree_awarded=degree[:150],
                duration_years=int(dur_str) if dur_str.isdigit() else 4,
                passing_grade=pass_val,
                mission=mission,
                created_by=request.user,
                updated_by=request.user,
            )
            StudyPlan.objects.create(
                academic_program_id=prog,
                study_name=f"الخطة الدراسية المعتمدة لبرنامج {prog.program_name}",
                start_year=start_yr,
                is_active=True,
                created_by=request.user,
                updated_by=request.user,
            )
            Domain.objects.create(
                academic_program_id=prog,
                theme_code="0",
                domain_name="متطلبات وأساسيات البرنامج",
                order=1,
                created_by=request.user,
                updated_by=request.user,
            )

        messages.success(
            request,
            f"تم تأسيس البرنامج الأكاديمي ({prog.program_name}) وخطته الدراسية المبدئية بنجاح! يمكنك الآن إكمال الخطة والسياسات.",
        )
        return redirect("academic_structure:program_setup", program_id=prog.pk)

    university = resolve_active_university()
    faculties = list(
        AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY)
        .select_related("parent_unit_id")
        .order_by("order", "pk")
    )
    departments = list(
        AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT)
        .select_related("parent_unit_id")
        .order_by("order", "pk")
    )
    selectable_units = departments or list(
        AcademicUnit.objects.exclude(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY).order_by(
            "order", "pk"
        )
    ) or list(AcademicUnit.objects.all().order_by("order", "pk"))

    programs = list(
        AcademicProgram.objects.select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
        ).order_by("order", "program_code", "pk")
    )

    specs_by_prog: dict[int, list[ProgramSpecification]] = {}
    for sp in ProgramSpecification.objects.order_by("-is_active", "-version_number", "-pk"):
        specs_by_prog.setdefault(sp.academic_program_id_id, []).append(sp)

    plans_by_prog: dict[int, StudyPlan] = {}
    for pl in StudyPlan.objects.order_by("-is_active", "-pk"):
        plans_by_prog.setdefault(pl.academic_program_id_id, pl)

    cards = []
    for prog in programs:
        plan = plans_by_prog.get(prog.pk)
        offerings_cnt = (
            CourseOffering.objects.filter(study_plan=plan)
            .exclude(course__elective_mode=Course.ElectiveMode.ELECTIVE_OPTION)
            .count()
            if plan
            else 0
        )
        domains_cnt = Domain.objects.filter(academic_program_id=prog).count()
        scales_cnt = ProgramGradingScale.objects.filter(academic_program_id=prog).count()
        strats_cnt = TeachingStrategy.objects.filter(academic_program_id=prog).count()
        approved_pilos_cnt = ProgramPILOs.objects.filter(academic_program_id=prog).count()

        prog_specs = specs_by_prog.get(prog.pk, [])
        primary_spec = prog_specs[0] if prog_specs else None
        audit = audit_program_validation_gates(primary_spec) if primary_spec else None

        dept = prog.academic_unit_id
        fac = dept.parent_unit_id if dept else None

        cards.append(
            {
                "program": prog,
                "department": dept,
                "faculty": fac,
                "active_plan": plan,
                "offerings_count": offerings_cnt,
                "domains_count": domains_cnt,
                "scales_count": scales_cnt,
                "strategies_count": strats_cnt,
                "approved_pilos_count": approved_pilos_cnt,
                "primary_spec": primary_spec,
                "audit": audit,
            }
        )

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "academic_structure",
            "university_unit": university,
            "faculties": faculties,
            "departments": departments,
            "selectable_units": selectable_units,
            "program_cards": cards,
        }
    )
    return render(request, "academic_structure/portal/programs_hub.html", context)


# ==============================================================================
# 2. مساحة إدارة البرنامج الأكاديمي في app1 (4 تبويبات متكاملة)
# ==============================================================================


def _handle_overview_post(request, program: AcademicProgram, redirect_url: str):
    action = (request.POST.get("action") or "").strip()

    if action == "save_program_info":
        unit_id = (request.POST.get("academic_unit_id") or "").strip()
        if unit_id.isdigit():
            program.academic_unit_id = get_object_or_404(AcademicUnit, pk=int(unit_id))
        code = (request.POST.get("program_code") or "").strip().upper()
        if code and code != program.program_code:
            if not AcademicProgram.objects.filter(
                academic_unit_id=program.academic_unit_id, program_code=code
            ).exclude(pk=program.pk).exists():
                program.program_code = code[:20]
        program.program_name = (request.POST.get("program_name") or program.program_name).strip()[:150]
        program.degree_awarded = (request.POST.get("degree_awarded") or program.degree_awarded).strip()[:150]
        dur_s = (request.POST.get("duration_years") or "").strip()
        if dur_s.isdigit():
            program.duration_years = int(dur_s)
        pass_s = (request.POST.get("passing_grade") or "").strip()
        if pass_s:
            try:
                program.passing_grade = Decimal(pass_s)
            except Exception:
                pass
        program.mission = (request.POST.get("mission") or "").strip()
        program.updated_by = request.user
        program.save()
        messages.success(request, "تم تحديث البيانات الأساسية للبرنامج الأكاديمي بنجاح.")
        return redirect(redirect_url)

    if action == "seed_standard_grading_scale":
        presets = [
            ("ممتاز", "Excellent", Decimal("90.00"), Decimal("100.00"), True, 1),
            ("جيد جداً", "Very Good", Decimal("80.00"), Decimal("89.99"), True, 2),
            ("جيد", "Good", Decimal("65.00"), Decimal("79.99"), True, 3),
            ("مقبول", "Pass", Decimal("50.00"), Decimal("64.99"), True, 4),
            ("راسب", "Fail", Decimal("0.00"), Decimal("49.99"), False, 5),
        ]
        added = 0
        for g_ar, g_en, mn, mx, is_p, ord_i in presets:
            _, created = ProgramGradingScale.objects.get_or_create(
                academic_program_id=program,
                grade_ar=g_ar,
                defaults={
                    "grade_en": g_en,
                    "min_score": mn,
                    "max_score": mx,
                    "is_passing": is_p,
                    "order": ord_i,
                    "created_by": request.user,
                    "updated_by": request.user,
                },
            )
            if created:
                added += 1
        if not program.passing_grade:
            program.passing_grade = Decimal("50.00")
            program.save(update_fields=["passing_grade", "updated"])
        messages.success(request, f"تم إدراج سلم التقديرات الجامعي القياسي ({added} شرائح جديدة).")
        return redirect(f"{redirect_url}#grading-section")

    if action == "add_grading_scale":
        g_ar = (request.POST.get("grade_ar") or "").strip()
        g_en = (request.POST.get("grade_en") or "").strip()
        mn_s = (request.POST.get("min_score") or "0").strip()
        mx_s = (request.POST.get("max_score") or "100").strip()
        is_p = request.POST.get("is_passing") == "1"
        if not g_ar:
            messages.warning(request, "يرجى إدخال اسم التقدير بالعربية.")
            return redirect(f"{redirect_url}#grading-section")
        try:
            mn, mx = Decimal(mn_s), Decimal(mx_s)
            if mn > mx:
                mn, mx = mx, mn
            ProgramGradingScale.objects.update_or_create(
                academic_program_id=program,
                grade_ar=g_ar[:80],
                defaults={
                    "grade_en": g_en[:80],
                    "min_score": mn,
                    "max_score": mx,
                    "is_passing": is_p,
                    "created_by": request.user,
                    "updated_by": request.user,
                },
            )
            messages.success(request, f"تم حفظ شريحة التقدير ({g_ar}) بنجاح.")
        except Exception:
            messages.error(request, "يرجى التأكد من صحة الأرقام المدخلة للدرجات.")
        return redirect(f"{redirect_url}#grading-section")

    if action == "delete_grading_scale":
        gs = get_object_or_404(
            ProgramGradingScale, pk=request.POST.get("scale_id"), academic_program_id=program
        )
        gs.delete()
        messages.info(request, "تم حذف شريحة التقدير.")
        return redirect(f"{redirect_url}#grading-section")

    return redirect(redirect_url)


def _handle_plan_post(request, program: AcademicProgram, redirect_url: str):
    action = (request.POST.get("action") or "").strip()
    levels_map = _ensure_standard_levels()

    if action == "save_study_plan_meta":
        plan_id = (request.POST.get("plan_id") or "").strip()
        study_name = (request.POST.get("study_name") or "").strip()
        start_yr_s = (request.POST.get("start_year") or "2025").strip()
        make_active = request.POST.get("is_active") == "1"
        if not study_name:
            messages.warning(request, "يرجى إدخال مسمى الخطة الدراسية.")
            return redirect(redirect_url)

        start_yr = int(start_yr_s) if start_yr_s.isdigit() else 2025
        with transaction.atomic():
            if make_active:
                StudyPlan.objects.filter(academic_program_id=program, is_active=True).update(
                    is_active=False
                )
            if plan_id.isdigit():
                plan = get_object_or_404(
                    StudyPlan, pk=int(plan_id), academic_program_id=program
                )
                plan.study_name = study_name[:150]
                plan.start_year = start_yr
                plan.is_active = make_active or not StudyPlan.objects.filter(
                    academic_program_id=program, is_active=True
                ).exclude(pk=plan.pk).exists()
                plan.updated_by = request.user
                plan.save()
            else:
                plan = StudyPlan.objects.create(
                    academic_program_id=program,
                    study_name=study_name[:150],
                    start_year=start_yr,
                    is_active=make_active or not StudyPlan.objects.filter(
                        academic_program_id=program, is_active=True
                    ).exists(),
                    created_by=request.user,
                    updated_by=request.user,
                )
            program.total_credit_hours = program.compute_total_credit_hours()
            program.save(update_fields=["total_credit_hours", "updated"])
        messages.success(request, f"تم حفظ بيانات الخطة الدراسية ({plan.study_name}) بنجاح.")
        return redirect(redirect_url)

    if action == "add_domain":
        t_code = (request.POST.get("theme_code") or "0").strip()
        d_name = (request.POST.get("domain_name") or "").strip()
        if not d_name:
            messages.warning(request, "يرجى كتابة اسم المجال المعرفي.")
            return redirect(f"{redirect_url}#domains-section")
        if Domain.objects.filter(academic_program_id=program).count() >= 10 and not Domain.objects.filter(
            academic_program_id=program, theme_code=t_code
        ).exists():
            messages.error(request, "الحد الأقصى للمجالات المعرفية هو 10 مجالات (من 0 إلى 9).")
            return redirect(f"{redirect_url}#domains-section")
        ord_val = min(10, Domain.objects.filter(academic_program_id=program).count() + 1)
        Domain.objects.update_or_create(
            academic_program_id=program,
            theme_code=t_code[:10],
            defaults={
                "domain_name": d_name[:150],
                "order": ord_val,
                "created_by": request.user,
                "updated_by": request.user,
            },
        )
        messages.success(request, f"تم حفظ المجال المعرفي ({t_code} - {d_name}).")
        return redirect(f"{redirect_url}#domains-section")

    if action == "delete_domain":
        dom = get_object_or_404(
            Domain, pk=request.POST.get("domain_id"), academic_program_id=program
        )
        try:
            dom.delete()
            messages.info(request, "تم حذف المجال المعرفي.")
        except ProtectedError:
            messages.error(request, "لا يمكن حذف هذا المجال لوجود مقررات مسكّنة تحته في الخطة.")
        return redirect(f"{redirect_url}#domains-section")

    # ضمان وجود خطة فعالة ومجال افتراضي قبل إضافة المقررات
    active_plan = (
        StudyPlan.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-pk")
        .first()
    )
    if active_plan is None:
        active_plan = StudyPlan.objects.create(
            academic_program_id=program,
            study_name=f"الخطة الدراسية المعتمدة لبرنامج {program.program_name}",
            start_year=2025,
            is_active=True,
            created_by=request.user,
            updated_by=request.user,
        )
    default_domain = (
        Domain.objects.filter(academic_program_id=program).order_by("order", "pk").first()
    )
    if default_domain is None:
        default_domain = Domain.objects.create(
            academic_program_id=program,
            theme_code="0",
            domain_name="متطلبات وأساسيات البرنامج",
            order=1,
            created_by=request.user,
            updated_by=request.user,
        )

    if action in ("add_semester_course", "add_elective_slot"):
        lvl_num = int(request.POST.get("level_number") or 1)
        sem_num = int(request.POST.get("semester_number") or 1)
        lvl_num = max(1, min(4, lvl_num))
        sem_num = 1 if sem_num not in (1, 2) else sem_num
        lvl_obj = levels_map[(lvl_num, sem_num)]

        ar_name = (request.POST.get("arabic_name") or "").strip()
        en_name = (request.POST.get("english_name") or "").strip()
        raw_code = (request.POST.get("course_code") or "").strip().upper()
        if not ar_name and not en_name:
            messages.warning(request, "يرجى إدخال اسم المقرر بالعربية أو الإنجليزية.")
            return redirect(f"{redirect_url}#sem-{lvl_num}-{sem_num}")

        dom_id = (request.POST.get("domain_id") or "").strip()
        chosen_dom = (
            Domain.objects.filter(pk=int(dom_id), academic_program_id=program).first()
            if dom_id.isdigit()
            else default_domain
        ) or default_domain

        lec_h = int(request.POST.get("lecture_hours") or 0)
        prac_h = int(request.POST.get("practical_hours") or 0)
        tut_h = int(request.POST.get("tutorial_hours") or 0)
        trn_h = int(request.POST.get("training_hours") or 0)

        prereq_id = (request.POST.get("pre_request") or "").strip()
        prereq_course = Course.objects.filter(pk=int(prereq_id)).first() if prereq_id.isdigit() else None

        is_slot = action == "add_elective_slot"
        c_source = request.POST.get("course_source") or Course.CourseSource.PROGRAM
        c_nature = (
            Course.CourseNature.COURSE
            if is_slot
            else (request.POST.get("course_nature") or Course.CourseNature.COURSE)
        )
        c_type = (
            Course.CourseType.ELECTIVE
            if is_slot
            else (request.POST.get("course_type") or Course.CourseType.MANDATORY)
        )
        elec_mode = (
            Course.ElectiveMode.PLAN_SLOT if is_slot else Course.ElectiveMode.NOT_ELECTIVE
        )

        ord_in_dom = (
            Course.objects.filter(domain=chosen_dom).count() + 1
            if chosen_dom
            else 1
        )
        ord_in_dom = max(1, min(99, ord_in_dom))

        with transaction.atomic():
            course = Course(
                arabic_name=ar_name[:150],
                english_name=en_name[:150],
                course_code=raw_code[:40],
                description=(request.POST.get("description") or "").strip(),
                course_type=c_type,
                course_source=c_source,
                course_nature=c_nature,
                elective_mode=elec_mode,
                lecture_hours=lec_h,
                practical_hours=prac_h,
                tutorial_hours=tut_h,
                training_hours=trn_h,
                level_number=lvl_num,
                semester_number=sem_num,
                domain=chosen_dom,
                order_in_domain=ord_in_dom,
                pre_request=prereq_course,
                created_by=request.user,
                updated_by=request.user,
            )
            if not course.course_code:
                cand = course.generate_course_code()
                suffix = 1
                base_cand = cand
                while Course.objects.filter(course_code=cand).exists():
                    suffix += 1
                    cand = f"{base_cand}{suffix}"
                course.course_code = cand
            elif Course.objects.filter(course_code=course.course_code).exists():
                messages.error(request, f"رمز المقرر ({course.course_code}) مستخدم مسبقاً لمقرر آخر.")
                return redirect(f"{redirect_url}#sem-{lvl_num}-{sem_num}")

            course.save()
            CourseOffering.objects.get_or_create(
                course=course,
                study_plan=active_plan,
                defaults={
                    "academic_level": lvl_obj,
                    "domain": chosen_dom,
                    "semester_number": sem_num,
                    "created_by": request.user,
                    "updated_by": request.user,
                },
            )

        if is_slot:
            messages.success(
                request,
                f"تمت إضافة المجموعة الاختيارية ({course.course_code} - {course.arabic_name or course.course_name}) في الفصل ({lvl_num}-{sem_num})؛ يمكنك الآن إضافة خياراتها الفرعية بداخل البطاقة.",
            )
        else:
            messages.success(
                request,
                f"تمت إضافة المقرر ({course.course_code}) وتسكينه في الفصل ({lvl_num}-{sem_num}) وحساب الساعات ({course.credit_hours_display} ساعة معتمدة) تلقائياً.",
            )
        return redirect(f"{redirect_url}#sem-{lvl_num}-{sem_num}")

    if action == "link_existing_course":
        lvl_num = max(1, min(4, int(request.POST.get("level_number") or 1)))
        sem_num = 1 if int(request.POST.get("semester_number") or 1) not in (1, 2) else int(request.POST.get("semester_number") or 1)
        lvl_obj = levels_map[(lvl_num, sem_num)]
        cid = (request.POST.get("existing_course_id") or "").strip()
        if not cid.isdigit():
            messages.warning(request, "يرجى اختيار المقرر من القائمة.")
            return redirect(f"{redirect_url}#sem-{lvl_num}-{sem_num}")

        course = get_object_or_404(Course, pk=int(cid))
        dom = course.domain or default_domain
        CourseOffering.objects.update_or_create(
            course=course,
            study_plan=active_plan,
            defaults={
                "academic_level": lvl_obj,
                "domain": dom,
                "semester_number": sem_num,
                "created_by": request.user,
                "updated_by": request.user,
            },
        )
        messages.success(
            request, f"تم تسكين المقرر المشترك ({course.course_code}) في الفصل ({lvl_num}-{sem_num})."
        )
        return redirect(f"{redirect_url}#sem-{lvl_num}-{sem_num}")

    if action == "add_elective_option":
        slot_id = (request.POST.get("slot_course_id") or "").strip()
        slot_course = get_object_or_404(
            Course, pk=int(slot_id), elective_mode=Course.ElectiveMode.PLAN_SLOT
        )
        ar_name = (request.POST.get("arabic_name") or "").strip()
        en_name = (request.POST.get("english_name") or "").strip()
        raw_code = (request.POST.get("course_code") or "").strip().upper()
        if not ar_name and not en_name:
            messages.warning(request, "يرجى كتابة اسم المقرر الاختياري الفرعي.")
            return redirect(f"{redirect_url}#sem-{slot_course.level_number}-{slot_course.semester_number}")

        dom = slot_course.domain or default_domain
        opt_ord = Course.objects.filter(parent_elective_course=slot_course).count() + 1
        opt_course = Course(
            arabic_name=ar_name[:150],
            english_name=en_name[:150],
            course_code=raw_code[:40],
            course_type=Course.CourseType.ELECTIVE,
            course_source=slot_course.course_source,
            course_nature=Course.CourseNature.COURSE,
            elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
            parent_elective_course=slot_course,
            lecture_hours=slot_course.lecture_hours,
            practical_hours=slot_course.practical_hours,
            tutorial_hours=slot_course.tutorial_hours,
            training_hours=slot_course.training_hours,
            level_number=slot_course.level_number,
            semester_number=slot_course.semester_number,
            domain=dom,
            order_in_domain=min(99, opt_ord),
            created_by=request.user,
            updated_by=request.user,
        )
        if not opt_course.course_code:
            cand = opt_course.generate_course_code()
            sfx = 1
            base_c = cand
            while Course.objects.filter(course_code=cand).exists():
                sfx += 1
                cand = f"{base_c}{sfx}"
            opt_course.course_code = cand
        elif Course.objects.filter(course_code=opt_course.course_code).exists():
            messages.error(request, f"الرمز ({opt_course.course_code}) مستخدم مسبقاً.")
            return redirect(f"{redirect_url}#sem-{slot_course.level_number}-{slot_course.semester_number}")

        opt_course.save()
        messages.success(
            request,
            f"تمت إضافة الخيار الاختياري ({opt_course.course_code} - {opt_course.arabic_name or opt_course.course_name}) ضمن ({slot_course.arabic_name or slot_course.course_code}).",
        )
        return redirect(f"{redirect_url}#sem-{slot_course.level_number}-{slot_course.semester_number}")

    if action == "update_course":
        course = get_object_or_404(Course, pk=request.POST.get("course_id"))
        course.arabic_name = (request.POST.get("arabic_name") or course.arabic_name).strip()[:150]
        course.english_name = (request.POST.get("english_name") or course.english_name).strip()[:150]
        new_code = (request.POST.get("course_code") or "").strip().upper()
        if new_code and new_code != course.course_code:
            if not Course.objects.filter(course_code=new_code).exclude(pk=course.pk).exists():
                course.course_code = new_code[:40]
        course.lecture_hours = int(request.POST.get("lecture_hours") or 0)
        course.practical_hours = int(request.POST.get("practical_hours") or 0)
        course.tutorial_hours = int(request.POST.get("tutorial_hours") or 0)
        course.training_hours = int(request.POST.get("training_hours") or 0)
        if request.POST.get("course_source"):
            course.course_source = request.POST.get("course_source")
        if request.POST.get("course_nature") and not course.is_plan_elective_slot:
            course.course_nature = request.POST.get("course_nature")
        dom_id = (request.POST.get("domain_id") or "").strip()
        if dom_id.isdigit():
            found_d = Domain.objects.filter(pk=int(dom_id), academic_program_id=program).first()
            if found_d:
                course.domain = found_d
        prereq_id = (request.POST.get("pre_request") or "").strip()
        if prereq_id.isdigit() and int(prereq_id) != course.pk:
            course.pre_request = Course.objects.filter(pk=int(prereq_id)).first()
        elif "pre_request" in request.POST and not prereq_id:
            course.pre_request = None
        course.description = (request.POST.get("description") or course.description).strip()
        course.updated_by = request.user
        course.save()
        messages.success(request, f"تم تحديث المقرر ({course.course_code}) وتحديث إجمالي ساعات الخطة تلقائياً.")
        return redirect(f"{redirect_url}#sem-{course.level_number}-{course.semester_number}")

    if action == "remove_offering":
        off = get_object_or_404(
            CourseOffering, pk=request.POST.get("offering_id"), study_plan=active_plan
        )
        c_code = off.course.course_code
        lvl_n = off.course.level_number
        sem_n = off.course.semester_number
        off.delete()
        messages.info(request, f"تمت إزالة المقرر ({c_code}) من الخطة الدراسية وتحديث إجمالي الساعات.")
        return redirect(f"{redirect_url}#sem-{lvl_n}-{sem_n}")

    if action == "delete_elective_option":
        opt = get_object_or_404(
            Course, pk=request.POST.get("option_id"), elective_mode=Course.ElectiveMode.ELECTIVE_OPTION
        )
        lvl_n, sem_n = opt.level_number, opt.semester_number
        try:
            opt.delete()
            messages.info(request, "تم حذف الخيار الاختياري.")
        except ProtectedError:
            opt.parent_elective_course = None
            opt.elective_mode = Course.ElectiveMode.NOT_ELECTIVE
            opt.save()
            messages.info(request, "تم فصل الخيار الاختياري من المجموعة.")
        return redirect(f"{redirect_url}#sem-{lvl_n}-{sem_n}")

    return redirect(redirect_url)


def _handle_policies_post(request, program: AcademicProgram, redirect_url: str):
    action = (request.POST.get("action") or "").strip()

    if action == "seed_standard_strategies":
        t_presets = [
            ("المحاضرات التفاعلية والعروض التقديمية", "شرح المفاهيم النظرية مع النقاش المفتوح"),
            ("التدريب العملي والتجارب المعملية", "التطبيق المباشر في معامل الحاسوب والشبكات"),
            ("التعلم القائم على المشاريع وحل المشكلات", "تنفيذ مشاريع فصلية جماعية وفردية"),
            ("التعلم التعاوني ومجموعات العمل", "تنمية مهارات العمل ضمن فريق والتواصل"),
            ("التعلم الذاتي والبحث العلمي الموجه", "تكليف الطلبة بأوراق بحثية ومطالعات حديثة"),
        ]
        a_presets = [
            ("الاختبارات التحريرية (نصفية ونهائية)", "قياس الفهم المعرفي والمهارات الذهنية"),
            ("الاختبارات العملية والمعملية", "قياس المهارات التطبيقية والبرمجية"),
            ("تقييم المشاريع والتقارير الفنية", "تقييم جودة التصميم والتنفيذ والتوثيق"),
            ("الاختبارات القصيرة والواجبات الدورية", "المتابعة التكوينية المستمرة خلال الفصل"),
            ("العروض التقديمية والمناقشات الشفهية", "قياس مهارات التواصل والعرض والعمل الجماعي"),
        ]
        t_added, a_added = 0, 0
        for name, desc in t_presets:
            if not TeachingStrategy.objects.filter(
                academic_program_id=program, teaching_strategy_name=name
            ).exists():
                TeachingStrategy.objects.create(
                    academic_program_id=program,
                    teaching_strategy_name=name,
                    teaching_strategy_description=desc,
                    created_by=request.user,
                    updated_by=request.user,
                )
                t_added += 1
        for name, desc in a_presets:
            if not AssessmentStrategy.objects.filter(
                academic_program_id=program, assessment_strategy_name=name
            ).exists():
                AssessmentStrategy.objects.create(
                    academic_program_id=program,
                    assessment_strategy_name=name,
                    assessment_strategy_description=desc,
                    created_by=request.user,
                    updated_by=request.user,
                )
                a_added += 1
        messages.success(
            request,
            f"تم إدراج الاستراتيجيات القياسية ({t_added} تدريس، {a_added} تقييم) بنجاح.",
        )
        return redirect(f"{redirect_url}#strategies-sec")

    if action == "add_strategy":
        kind = request.POST.get("strategy_kind") or "teaching"
        name = (request.POST.get("strategy_name") or "").strip()
        desc = (request.POST.get("strategy_description") or "").strip() or None
        if name:
            if kind == "assessment":
                AssessmentStrategy.objects.create(
                    academic_program_id=program,
                    assessment_strategy_name=name[:150],
                    assessment_strategy_description=desc,
                    created_by=request.user,
                    updated_by=request.user,
                )
            else:
                TeachingStrategy.objects.create(
                    academic_program_id=program,
                    teaching_strategy_name=name[:150],
                    teaching_strategy_description=desc,
                    created_by=request.user,
                    updated_by=request.user,
                )
            messages.success(request, f"تمت إضافة الاستراتيجية ({name}).")
        return redirect(f"{redirect_url}#strategies-sec")

    if action == "delete_strategy":
        kind = request.POST.get("strategy_kind") or "teaching"
        sid = request.POST.get("strategy_id")
        if kind == "assessment":
            get_object_or_404(AssessmentStrategy, pk=sid, academic_program_id=program).delete()
        else:
            get_object_or_404(TeachingStrategy, pk=sid, academic_program_id=program).delete()
        messages.info(request, "تم حذف الاستراتيجية.")
        return redirect(f"{redirect_url}#strategies-sec")

    if action == "seed_standard_policies":
        p_presets = [
            (
                "سياسة المواظبة والحضور والغياب",
                "يلتزم الطالب بحضور ما لا يقل عن 75% من الساعات النظرية والعملية، ويُحرم من دخول الاختبار النهائي عند تجاوز نسبة الغياب المقررة بدون عذر مقبول.",
            ),
            (
                "سياسة التقييم والامتحانات والتظلمات",
                "تُوزع درجات المقررات بين أعمال السنة والاختبارات النصفية والعملية والاختبار النهائي وفق توصيف كل مقرر، ويحق للطالب التقدم بطلب مراجعة نتيجته وفق لائحة شؤون الطلاب.",
            ),
            (
                "سياسة الإرشاد الأكاديمي ودعم الطلبة",
                "يُعيّن القسم مرشداً أكاديمياً لكل مجموعة من الطلبة لمتابعة خطتهم الدراسية وتوجيههم في اختيار المقررات ومعالجة حالات التعثر الأكاديمي.",
            ),
            (
                "سياسة النزاهة الأكاديمية وحقوق الملكية الفكرية",
                "يلتزم جميع الطلبة بأخلاقيات البحث العلمي والأمانة الأكاديمية في المشاريع والتقارير والاختبارات، وتُطبق اللائحة التأديبية في حالات الغش أو الانتحال العلمي.",
            ),
        ]
        added = 0
        for title, txt in p_presets:
            if not ProgramPolicy.objects.filter(
                academic_program_id=program, policy_title=title
            ).exists():
                ProgramPolicy.objects.create(
                    academic_program_id=program,
                    policy_title=title,
                    policy_text=txt,
                    created_by=request.user,
                    updated_by=request.user,
                )
                added += 1
        messages.success(request, f"تم إدراج السياسات الأكاديمية القياسية ({added} سياسات).")
        return redirect(f"{redirect_url}#policies-sec")

    if action == "add_policy":
        title = (request.POST.get("policy_title") or "").strip()
        txt = (request.POST.get("policy_text") or "").strip()
        if title and txt:
            ProgramPolicy.objects.create(
                academic_program_id=program,
                policy_title=title[:150],
                policy_text=txt,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة السياسة ({title}).")
        return redirect(f"{redirect_url}#policies-sec")

    if action == "delete_policy":
        get_object_or_404(
            ProgramPolicy, pk=request.POST.get("policy_id"), academic_program_id=program
        ).delete()
        messages.info(request, "تم حذف السياسة.")
        return redirect(f"{redirect_url}#policies-sec")

    if action == "add_facility":
        ftype = request.POST.get("facility_type") or FacilityRequired.FacilityType.CLASSROOM
        fname = (request.POST.get("facility_name") or "").strip()
        if fname:
            FacilityRequired.objects.create(
                academic_program_id=program,
                facility_type=ftype,
                facility_name=fname[:150],
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة المرفق ({fname}).")
        return redirect(f"{redirect_url}#facilities-sec")

    if action == "delete_facility":
        get_object_or_404(
            FacilityRequired, pk=request.POST.get("facility_id"), academic_program_id=program
        ).delete()
        messages.info(request, "تم حذف المرفق.")
        return redirect(f"{redirect_url}#facilities-sec")

    if action == "add_job":
        jtitle = (request.POST.get("job_title") or "").strip()
        jdesc = (request.POST.get("job_description") or "").strip() or None
        if jtitle:
            ord_j = PromisingJob.objects.filter(academic_program_id=program).count() + 1
            PromisingJob.objects.create(
                academic_program_id=program,
                job_title=jtitle[:200],
                job_description=jdesc,
                job_order=ord_j,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة المهنة الواعدة ({jtitle}).")
        return redirect(f"{redirect_url}#jobs-sec")

    if action == "delete_job":
        get_object_or_404(
            PromisingJob, pk=request.POST.get("job_id"), academic_program_id=program
        ).delete()
        messages.info(request, "تم حذف المهنة الواعدة.")
        return redirect(f"{redirect_url}#jobs-sec")

    if action == "seed_standard_assessments":
        eval_presets = [
            (
                ProgramAssessment.AssessmentType.LAST_LEVEL_STUDENTS,
                "Questionnaire",
                ProgramAssessment.SampleType.ALL,
            ),
            (
                ProgramAssessment.AssessmentType.GRADUATES,
                "Questionnaire, Interviews",
                ProgramAssessment.SampleType.REPRESENTATIVE,
            ),
            (
                ProgramAssessment.AssessmentType.LABOR_MARKET_REPS,
                "Questionnaire, Workshops",
                ProgramAssessment.SampleType.REPRESENTATIVE,
            ),
            (
                ProgramAssessment.AssessmentType.DEAN_AND_PROFESSORS,
                "Meetings, Questionnaire",
                ProgramAssessment.SampleType.ALL,
            ),
            (
                ProgramAssessment.AssessmentType.QA_CENTER_AND_DEPT,
                "Self - assessment tools + report",
                ProgramAssessment.SampleType.ALL,
            ),
        ]
        added = 0
        for atype, instr, smpl in eval_presets:
            if not ProgramAssessment.objects.filter(
                academic_program_id=program, assessment_type=atype
            ).exists():
                ProgramAssessment.objects.create(
                    academic_program_id=program,
                    assessment_type=atype,
                    instruments_used=instr,
                    sample=smpl,
                    created_by=request.user,
                    updated_by=request.user,
                )
                added += 1
        messages.success(request, f"تم إدراج خطة تقييم البرنامج القياسية ({added} فئات مقيمة).")
        return redirect(f"{redirect_url}#eval-sec")

    if action == "add_program_assessment":
        atype = (
            request.POST.get("assessment_type")
            or ProgramAssessment.AssessmentType.DEAN_AND_PROFESSORS
        )
        smpl = request.POST.get("sample") or ProgramAssessment.SampleType.ALL
        selected_inst = request.POST.getlist("instruments_list")
        extra_inst = (request.POST.get("instruments_custom") or "").strip()
        parts = [x for x in selected_inst if x]
        if extra_inst:
            parts.append(extra_inst)
        instr_str = ", ".join(parts) or "Questionnaire"
        ProgramAssessment.objects.create(
            academic_program_id=program,
            assessment_type=atype,
            instruments_used=instr_str,
            sample=smpl,
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, "تمت إضافة بند خطة تقييم البرنامج.")
        return redirect(f"{redirect_url}#eval-sec")

    if action == "delete_program_assessment":
        get_object_or_404(
            ProgramAssessment, pk=request.POST.get("eval_id"), academic_program_id=program
        ).delete()
        messages.info(request, "تم حذف بند التقييم.")
        return redirect(f"{redirect_url}#eval-sec")

    return redirect(redirect_url)


@login_required
def program_setup_view(request, program_id: int):
    """شاشة الإدارة التأسيسية الشاملة للبرنامج الأكاديمي في app1 (4 تبويبات واضحة)."""
    program = get_object_or_404(
        AcademicProgram.objects.select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
            "academic_unit_id__parent_unit_id__parent_unit_id",
        ),
        pk=program_id,
    )
    active_tab = (request.GET.get("tab") or "overview").strip()
    if active_tab not in ("overview", "plan", "policies", "registry"):
        active_tab = "overview"

    tab_url = f"{reverse('academic_structure:program_setup', args=[program.pk])}?tab={active_tab}"

    if request.method == "POST":
        if active_tab == "overview":
            return _handle_overview_post(request, program, tab_url)
        if active_tab == "plan":
            return _handle_plan_post(request, program, tab_url)
        if active_tab == "policies":
            return _handle_policies_post(request, program, tab_url)
        return redirect(tab_url)

    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    primary_spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )
    approved_spec = (
        ProgramSpecification.objects.filter(
            academic_program_id=program, status=ApprovalStatus.APPROVED
        )
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )

    plan_ctx = build_study_plan_context(program, include_empty_req_rows=True)
    active_plan = plan_ctx["study_plan"]

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "academic_structure",
            "program": program,
            "dept": dept,
            "faculty": faculty,
            "univ": univ,
            "active_tab": active_tab,
            "primary_spec": primary_spec,
            "approved_spec": approved_spec,
            "active_plan": active_plan,
        }
    )

    if active_tab == "overview":
        selectable_units = list(
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT).order_by(
                "order", "pk"
            )
        ) or list(AcademicUnit.objects.all().order_by("order", "pk"))
        context.update(
            {
                "selectable_units": selectable_units,
                "univ_objectives": (
                    list(AcademicUnitObjective.objects.filter(academic_unit_id=univ).order_by("order", "pk"))
                    if univ
                    else []
                ),
                "faculty_objectives": (
                    list(AcademicUnitObjective.objects.filter(academic_unit_id=faculty).order_by("order", "pk"))
                    if faculty
                    else []
                ),
                "dept_objectives": (
                    list(AcademicUnitObjective.objects.filter(academic_unit_id=dept).order_by("order", "pk"))
                    if dept
                    else []
                ),
                "grading_scales": list(
                    ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
                        "-min_score", "order", "pk"
                    )
                ),
            }
        )

    elif active_tab == "plan":
        _ensure_standard_levels()
        domains = list(
            Domain.objects.filter(academic_program_id=program).order_by("order", "theme_code", "pk")
        )
        offerings = plan_ctx["offerings"]
        caqa_rows, caqa_total_courses, caqa_total_hours = _build_caqa_10_row_structure(
            offerings, is_arabic=True
        )

        # حساب إحصاءات كل مجال معرفي
        total_ch_float = float(caqa_total_hours or 0)
        for d in domains:
            d_offs = [o for o in offerings if (o.domain_id == d.pk or o.course.domain_id == d.pk)]
            d.courses_cnt = len(d_offs)
            d.credits_sum = sum(float(o.course.credit_hours or 0) for o in d_offs)
            d.weight_pct = (
                round((d.credits_sum / total_ch_float) * 100.0, 1) if total_ch_float > 0 else 0.0
            )

        # بناء شبكة الفصول الـ 8 الكاملة دائماً (حتى الفصول الفارغة ليضيف فيها الدكتور فوراً)
        offs_by_slot: dict[tuple[int, int], list[CourseOffering]] = {}
        for off in offerings:
            l_n = int(
                off.academic_level.level_number
                if (off.academic_level and str(off.academic_level.level_number).isdigit())
                else (off.course.level_number or 1)
            )
            s_n = int(
                off.academic_level.semester_number
                if (off.academic_level and str(off.academic_level.semester_number).isdigit())
                else (off.course.semester_number or 1)
            )
            if off.course.is_plan_elective_slot:
                off.slot_options = list(
                    Course.objects.filter(
                        elective_mode=Course.ElectiveMode.ELECTIVE_OPTION,
                        parent_elective_course=off.course,
                    ).order_by("order_in_domain", "course_code")
                )
            else:
                off.slot_options = []
            offs_by_slot.setdefault((l_n, s_n), []).append(off)

        level_titles = {
            1: "المستوى الأول (السنة الأولى)",
            2: "المستوى الثاني (السنة الثانية)",
            3: "المستوى الثالث (السنة الثالثة)",
            4: "المستوى الرابع (السنة الرابعة)",
        }
        visual_levels = []
        for l_num in (1, 2, 3, 4):
            sem_pair = []
            for s_num in (1, 2):
                s_items = offs_by_slot.get((l_num, s_num), [])
                ch_sum = sum(float(it.course.credit_hours or 0) for it in s_items)
                sem_pair.append(
                    {
                        "level_number": l_num,
                        "semester_number": s_num,
                        "title": "الفصل الدراسي الأول" if s_num == 1 else "الفصل الدراسي الثاني",
                        "items": s_items,
                        "courses_count": len(s_items),
                        "total_credits": int(ch_sum) if ch_sum.is_integer() else round(ch_sum, 2),
                    }
                )
            visual_levels.append(
                {
                    "level_number": l_num,
                    "level_title": level_titles[l_num],
                    "semesters": sem_pair,
                }
            )

        placed_ids = [o.course_id for o in offerings]
        prereq_candidates = list(
            Course.objects.filter(pk__in=placed_ids).order_by(
                "level_number", "semester_number", "course_code"
            )
        )
        shared_catalog_courses = list(
            Course.objects.exclude(pk__in=placed_ids)
            .exclude(elective_mode=Course.ElectiveMode.ELECTIVE_OPTION)
            .order_by("course_code")[:200]
        )

        context.update(
            {
                "all_plans": list(
                    StudyPlan.objects.filter(academic_program_id=program).order_by(
                        "-is_active", "-start_year", "pk"
                    )
                ),
                "domains": domains,
                "domain_code_choices": Domain.DOMAIN_CODE_CHOICES,
                "caqa_rows": caqa_rows,
                "caqa_total_courses": caqa_total_courses,
                "caqa_total_hours": caqa_total_hours,
                "visual_levels": visual_levels,
                "course_source_choices": Course.CourseSource.choices,
                "course_nature_choices": Course.CourseNature.choices,
                "prereq_candidates": prereq_candidates,
                "shared_catalog_courses": shared_catalog_courses,
            }
        )

    elif active_tab == "policies":
        context.update(
            {
                "teaching_strategies": list(
                    TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "assessment_strategies": list(
                    AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "policies": list(
                    ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "facilities": list(
                    FacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "facility_type_choices": FacilityRequired.FacilityType.choices,
                "promising_jobs": list(
                    PromisingJob.objects.filter(academic_program_id=program).order_by(
                        "job_order", "job_title", "pk"
                    )
                ),
                "program_assessments": list(
                    ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "assessment_type_choices": ProgramAssessment.AssessmentType.choices,
                "sample_type_choices": ProgramAssessment.SampleType.choices,
                "instrument_choices": INSTRUMENT_CHOICES,
            }
        )

    else:
        # التبويب 4: السجل الرسمي المعتمد للبرنامج (Read-Only من app2)
        official_pos = list(
            ProgramObjective.objects.filter(academic_program_id=program).order_by(
                "order", "objective_id", "pk"
            )
        )
        official_pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program)
            .prefetch_related("objectives")
            .order_by("pilos_type", "order", "plo_code", "pk")
        )
        official_gas = list(
            GraduateAttribute.objects.filter(academic_program_id=program).order_by(
                "order", "attribute_code", "pk"
            )
        )

        # بناء مصفوفة خريطة المنهج المعتمدة (المرتبطة بـ pilo في app1)
        offerings = plan_ctx["offerings"]
        pilo_ids = [p.pk for p in official_pilos]
        course_ids = [o.course_id for o in offerings]
        approved_cells = {
            (m.course_id, m.pilo_id): normalize_coverage_code(m.level)
            for m in MappingPILOsWithCourse.objects.filter(
                course_id__in=course_ids, pilo_id__in=pilo_ids
            )
        }
        official_cmap_rows = []
        for off in offerings:
            row_cells = [
                approved_cells.get((off.course_id, p.pk), "") for p in official_pilos
            ]
            if any(row_cells) or official_pilos:
                official_cmap_rows.append(
                    {
                        "course": off.course,
                        "cells": row_cells,
                    }
                )

        for p in official_pilos:
            linked_po_ids = {o.pk for o in p.objectives.all()}
            p.po_flags = [po.pk in linked_po_ids for po in official_pos]

        context.update(
            {
                "official_pos": official_pos,
                "official_pilos": official_pilos,
                "official_gas": official_gas,
                "official_cmap_rows": official_cmap_rows,
            }
        )

    return render(request, "academic_structure/portal/program_workspace.html", context)
