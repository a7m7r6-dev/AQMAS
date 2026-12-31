"""
السجل الأكاديمي الرسمي المعتمد ومركز الوثائق (academic_structure — 100% Read-Only Official Registry).

الحوكمة المعتمدة في AQMAS (Single Source of Truth):
- إدارة المؤسسة والوحدات الأكاديمية وتأسيس البرامج وتعيين الأعضاء تتم حصراً من بوابة مدير النظام (/manage/).
- إعداد وتعديل ومراجعة واعتماد توصيف البرامج يتم حصراً في ورشة توصيف البرامج (/program-specs/).
- عند الاعتماد النهائي من ضابط الجودة تُرحَّل الصيغة المعتمدة تلقائياً إلى academic_structure، وتعرض هذه البوابة
  السجل الرسمي المعتمد للقراءة والمعاينة وتصدير الوثائق الرسمية فقط ضمن النطاق التنظيمي لكل مستخدم.
"""

from __future__ import annotations

import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from academic_structure.models import (
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    CourseOffering,
    CurriculumMap,
    Domain,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    ProgramProjectAssessment,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)
from academic_structure.services.study_plan_helpers import build_study_plan_context
from core.caqa_context import (
    _build_caqa_10_row_structure,
    _parse_training_assessment_rows,
)
from core.context_processors import get_ssot_context, resolve_active_university
from core.models import ApprovalStatus
from core.permissions import (
    can_access_program,
    get_accessible_programs_qs,
    get_accessible_unit_ids,
    get_user_role_profile,
)
from core.services import resolve_spec_signatories
from program_specs.models import ProgramSpecification
from program_specs.services.dashboard_metrics import build_batched_specs_metrics
from program_specs.services.annexes_docx import ANNEX_CATALOG_META


_LEVEL_TITLES = {
    1: "المستوى الأول (السنة الأولى)",
    2: "المستوى الثاني (السنة الثانية)",
    3: "المستوى الثالث (السنة الثالثة)",
    4: "المستوى الرابع (السنة الرابعة)",
    5: "المستوى الخامس (السنة الخامسة)",
    6: "المستوى السادس (السنة السادسة)",
}

_TAB_ALIASES = {
    "identity": "identity",
    "overview": "identity",
    "policies": "identity",
    "outcomes": "outcomes",
    "registry": "outcomes",
    "plan": "plan",
    "documents": "documents",
}

_READONLY_GOVERNANCE_MSG = (
    "السجل الرسمي المعتمد (/structure/) مخصص للقراءة والمعاينة وتصدير الوثائق المعتمدة فقط. "
    "لإعداد أو تحديث توصيف البرنامج والمخرجات والخطة، استخدم ورشة توصيف البرامج (/program-specs/)؛ "
    "ولإدارة الهيكل التنظيمي أو إنشاء برامج جديدة، استخدم بوابة إدارة النظام (/manage/)."
)


def _get_approved_spec_for_program(program: AcademicProgram) -> ProgramSpecification | None:
    return (
        ProgramSpecification.objects.filter(
            academic_program_id=program,
            status=ApprovalStatus.APPROVED,
        )
        .prefetch_related("preparation_team")
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )


def _build_annexes_catalog(spec: ProgramSpecification | None) -> list[dict]:
    if spec is None:
        return []
    course_specs_url = (
        f"{reverse('course_specs:dashboard')}?program={spec.academic_program_id_id}"
        if spec.academic_program_id_id
        else reverse("course_specs:dashboard")
    )
    return [
        {
            "index_num": f"{idx:02d}",
            "key": key,
            "title_ar": re.sub(r"^ملحق\s*\([^)]+\)\s*:\s*", "", title_ar).strip(),
            "title_en": re.sub(r"^Annex\s*\([^)]+\)\s*:\s*", "", title_en, flags=re.IGNORECASE).strip(),
            "is_landscape": is_land,
            "preview_url": (
                course_specs_url
                if key == "21"
                else f"{reverse('print_program_annexes', args=[spec.pk])}?annex={key}"
            ),
            "docx_url": reverse("export_single_annex", args=[spec.pk, key]),
        }
        for idx, (key, title_ar, title_en, _fn, is_land) in enumerate(ANNEX_CATALOG_META, start=1)
    ]


# ==============================================================================
# 1. بوابة السجل الأكاديمي الرسمي المعتمد (/structure/)
# ==============================================================================


@login_required
def programs_hub_view(request):
    """
    السجل الرسمي المعتمد للبرامج الأكاديمية (100% Read-Only):
    يعرض شجرة الجامعة والوحدات والبرامج المعتمدة ضمن النطاق التنظيمي المصرح للمستخدم فقط.
    """
    if request.method == "POST":
        messages.info(request, _READONLY_GOVERNANCE_MSG)
        return redirect("academic_structure:programs_hub")

    university = resolve_active_university()
    accessible_unit_ids = get_accessible_unit_ids(request.user)

    faculty_id = (request.GET.get("faculty") or "").strip()
    department_id = (request.GET.get("department") or "").strip()
    search_q = (request.GET.get("q") or "").strip()

    base_programs_qs = (
        get_accessible_programs_qs(request.user)
        .select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
        )
        .order_by("order", "program_code", "pk")
    )

    total_programs_count = base_programs_qs.count()
    approved_programs_count = (
        ProgramSpecification.objects.filter(
            academic_program_id__in=base_programs_qs,
            status=ApprovalStatus.APPROVED,
        )
        .values("academic_program_id_id")
        .distinct()
        .count()
    )

    # عزل شجرة الكليات والأقسام بصرامة ضمن نطاق صلاحية المستخدم فقط (باستعلامات مجمّعة)
    if accessible_unit_ids is None:
        faculties = list(
            AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY)
            .select_related("parent_unit_id")
            .order_by("order", "pk")
        )
        all_depts_qs = AcademicUnit.objects.filter(
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT
        ).select_related("parent_unit_id")
    else:
        prog_dept_ids = set(
            base_programs_qs.exclude(academic_unit_id_id__isnull=True).values_list(
                "academic_unit_id_id", flat=True
            )
        )
        scoped_dept_ids = set(accessible_unit_ids) | prog_dept_ids
        all_depts_qs = AcademicUnit.objects.filter(
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            pk__in=scoped_dept_ids,
        ).select_related("parent_unit_id")
        scoped_fac_ids = set(accessible_unit_ids) | set(
            all_depts_qs.exclude(parent_unit_id_id__isnull=True).values_list(
                "parent_unit_id_id", flat=True
            )
        )
        faculties = list(
            AcademicUnit.objects.filter(
                unit_type_2=AcademicUnit.UnitType2.FACULTY,
                pk__in=scoped_fac_ids,
            )
            .select_related("parent_unit_id")
            .order_by("order", "pk")
        )
    all_departments = list(all_depts_qs.order_by("order", "pk"))
    departments = (
        [d for d in all_departments if str(d.parent_unit_id_id) == faculty_id]
        if faculty_id.isdigit()
        else all_departments
    )

    filtered_qs = base_programs_qs
    if faculty_id.isdigit():
        fid = int(faculty_id)
        filtered_qs = filtered_qs.filter(
            Q(academic_unit_id_id=fid) | Q(academic_unit_id__parent_unit_id_id=fid)
        )
    if department_id.isdigit():
        filtered_qs = filtered_qs.filter(academic_unit_id_id=int(department_id))
    if search_q:
        filtered_qs = filtered_qs.filter(
            Q(program_code__icontains=search_q)
            | Q(program_name__icontains=search_q)
            | Q(english_name__icontains=search_q)
        )

    paginator = Paginator(filtered_qs, 24)
    page_obj = paginator.get_page(request.GET.get("page"))
    programs = list(page_obj.object_list)
    program_ids = [p.pk for p in programs]

    latest_spec_by_prog: dict[int, ProgramSpecification] = {}
    approved_spec_by_prog: dict[int, ProgramSpecification] = {}
    plans_by_prog: dict[int, StudyPlan] = {}
    offerings_cnt_by_plan: dict[int, int] = {}
    domains_cnt_by_prog: dict[int, int] = {}
    scales_cnt_by_prog: dict[int, int] = {}
    strats_cnt_by_prog: dict[int, int] = {}
    pilos_cnt_by_prog: dict[int, int] = {}
    pos_cnt_by_prog: dict[int, int] = {}

    if program_ids:
        for sp in ProgramSpecification.objects.filter(
            academic_program_id_id__in=program_ids
        ).order_by("-is_active", "-version_number", "-pk"):
            latest_spec_by_prog.setdefault(sp.academic_program_id_id, sp)
            if sp.status == ApprovalStatus.APPROVED:
                approved_spec_by_prog.setdefault(sp.academic_program_id_id, sp)

        for pl in StudyPlan.objects.filter(
            academic_program_id_id__in=program_ids
        ).order_by("-is_active", "-pk"):
            plans_by_prog.setdefault(pl.academic_program_id_id, pl)

        plan_ids = [pl.pk for pl in plans_by_prog.values()]
        if plan_ids:
            offerings_cnt_by_plan = {
                row["study_plan_id"]: row["cnt"]
                for row in CourseOffering.objects.filter(study_plan_id__in=plan_ids)
                .exclude(course__elective_mode=Course.ElectiveMode.ELECTIVE_OPTION)
                .values("study_plan_id")
                .annotate(cnt=Count("pk"))
            }

        def _count_by_prog(model_cls):
            return {
                row["academic_program_id_id"]: row["cnt"]
                for row in model_cls.objects.filter(academic_program_id_id__in=program_ids)
                .values("academic_program_id_id")
                .annotate(cnt=Count("pk"))
            }

        domains_cnt_by_prog = _count_by_prog(Domain)
        scales_cnt_by_prog = _count_by_prog(ProgramGradingScale)
        strats_cnt_by_prog = _count_by_prog(TeachingStrategy)
        pilos_cnt_by_prog = _count_by_prog(ProgramPILOs)
        pos_cnt_by_prog = _count_by_prog(ProgramObjective)

    primary_specs = list(latest_spec_by_prog.values())
    metrics_by_spec = build_batched_specs_metrics(primary_specs)

    cards = []
    for prog in programs:
        plan = plans_by_prog.get(prog.pk)
        approved_spec = approved_spec_by_prog.get(prog.pk)
        primary_spec = latest_spec_by_prog.get(prog.pk)
        spec_metric = metrics_by_spec.get(primary_spec.pk) if primary_spec else None

        dept = prog.academic_unit_id
        fac = dept.parent_unit_id if dept else None

        cards.append(
            {
                "program": prog,
                "department": dept,
                "faculty": fac,
                "active_plan": plan,
                "offerings_count": offerings_cnt_by_plan.get(plan.pk, 0) if plan else 0,
                "domains_count": domains_cnt_by_prog.get(prog.pk, 0),
                "scales_count": scales_cnt_by_prog.get(prog.pk, 0),
                "strategies_count": strats_cnt_by_prog.get(prog.pk, 0),
                "approved_pilos_count": pilos_cnt_by_prog.get(prog.pk, 0),
                "approved_pos_count": pos_cnt_by_prog.get(prog.pk, 0),
                "approved_spec": approved_spec,
                "primary_spec": primary_spec,
                "audit": spec_metric.get("audit") if spec_metric else None,
            }
        )

    params = request.GET.copy()
    params.pop("page", None)

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "academic_structure",
            "university_unit": university,
            "faculties": faculties,
            "departments": departments,
            "all_departments": all_departments,
            "program_cards": cards,
            "page_obj": page_obj,
            "filters": {
                "faculty": faculty_id,
                "department": department_id,
                "q": search_q,
            },
            "query_prefix": params.urlencode(),
            "approved_programs_count": approved_programs_count,
            "total_programs_count": total_programs_count,
            "filtered_programs_count": paginator.count,
        }
    )
    return render(request, "academic_structure/portal/programs_hub.html", context)


# ==============================================================================
# 2. صفحة السجل الرسمي المعتمد للبرنامج (/structure/programs/<id>/) — 4 تبويبات للقراءة فقط
# ==============================================================================


@login_required
def program_setup_view(request, program_id: int):
    """
    السجل الأكاديمي الرسمي المعتمد ومركز وثائق البرنامج (100% Read-Only):
    1) identity  : الهوية واللوائح والتجهيزات
    2) outcomes  : الأهداف والمخرجات والمواءمات (PO×PILO, GA×PILO, PILO×Strategies)
    3) plan      : الخطة الدراسية والمقررات وخريطة المنهج المعتمدة
    4) documents : الوثائق الرسمية المعتمدة (CAQA AR/EN/PDF/DOCX + الملاحق 1–19 + بطاقة المخرجات)
    """
    program = get_object_or_404(
        AcademicProgram.objects.select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
            "academic_unit_id__parent_unit_id__parent_unit_id",
        ),
        pk=program_id,
    )
    if not can_access_program(request.user, program):
        messages.error(request, "غير مصرح لك بالوصول إلى برنامج أكاديمي خارج نطاق وحدتك الأكاديمية.")
        return redirect(get_user_role_profile(request.user)["home_url"])

    raw_tab = (request.GET.get("tab") or "identity").strip().lower()
    active_tab = _TAB_ALIASES.get(raw_tab, "identity")
    tab_url = f"{reverse('academic_structure:program_setup', args=[program.pk])}?tab={active_tab}"

    if request.method == "POST":
        messages.info(request, _READONLY_GOVERNANCE_MSG)
        return redirect(tab_url)

    dept, faculty, univ = program.get_hierarchy_chain()

    primary_spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )
    approved_spec = _get_approved_spec_for_program(program)

    plan_ctx = build_study_plan_context(program, include_empty_req_rows=True)
    active_plan = plan_ctx["study_plan"]

    # إحصاءات سريعة لعرضها على شريط التبويبات
    tab_counts = {
        "pilos": ProgramPILOs.objects.filter(academic_program_id=program).count(),
        "courses": len(plan_ctx["offerings"]),
        "annexes": len(ANNEX_CATALOG_META) if approved_spec else 0,
    }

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
            "tab_counts": tab_counts,
            "effective_passing_grade": program.get_effective_passing_grade(),
        }
    )

    if active_tab == "identity":
        project_items = list(
            ProgramProjectAssessment.objects.filter(academic_program=program).order_by(
                "display_order", "pk"
            )
        )
        total_project_marks = sum(pi.marks_distribution for pi in project_items) if project_items else 0
        training_raw = program.training_assessment or (
            approved_spec.training_assessment if approved_spec else ""
        )
        training_rows = (
            _parse_training_assessment_rows(training_raw, is_arabic=True)
            if training_raw
            else []
        )
        prep_team = list(approved_spec.preparation_team.all()) if approved_spec else []
        signatories = resolve_spec_signatories(spec=approved_spec, program=program)

        context.update(
            {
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
                "policies": list(
                    ProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "grading_scales": list(
                    ProgramGradingScale.objects.filter(academic_program_id=program).order_by(
                        "-min_score", "order", "pk"
                    )
                ),
                "facilities": list(
                    FacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "program_assessments": list(
                    ProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk")
                ),
                "project_items": project_items,
                "total_project_marks": total_project_marks,
                "training_rows": training_rows,
                "promising_jobs": list(
                    PromisingJob.objects.filter(academic_program_id=program).order_by(
                        "job_order", "job_title", "pk"
                    )
                ),
                "prep_team": prep_team,
                "signatories": signatories,
            }
        )

    elif active_tab == "outcomes":
        official_pos = list(
            ProgramObjective.objects.filter(academic_program_id=program).order_by(
                "order", "objective_id", "pk"
            )
        )
        official_pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program)
            .prefetch_related("objectives", "teaching_strategies", "assessment_strategies")
            .order_by("pilos_type", "order", "plo_code", "pk")
        )
        official_gas = list(
            GraduateAttribute.objects.filter(academic_program_id=program)
            .prefetch_related("pilos")
            .order_by("order", "attribute_code", "pk")
        )
        teaching_strategies = list(
            TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
        )
        assessment_strategies = list(
            AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk")
        )

        # 1. مصفوفة PO × PILO من ProgramPILOs.objectives المُرَحّلة
        for p in official_pilos:
            linked_po_ids = {o.pk for o in p.objectives.all()}
            p.po_flags = [po.pk in linked_po_ids for po in official_pos]

        # 2. مصفوفة GA × PILO مباشرة من GraduateAttribute.pilos المُرَحّلة في academic_structure
        ga_pilo_rows = []
        for ga in official_gas:
            linked_p_ids = {p.pk for p in ga.pilos.all()}
            ga_pilo_rows.append(
                {
                    "ga": ga,
                    "flags": [p.pk in linked_p_ids for p in official_pilos],
                }
            )

        # 3. مصفوفة PILO × استراتيجيات التدريس والتقييم مباشرة من ProgramPILOs المُرَحّلة
        pilo_strategy_rows = []
        for p in official_pilos:
            ts_ids = {t.pk for t in p.teaching_strategies.all()}
            as_ids = {a.pk for a in p.assessment_strategies.all()}
            pilo_strategy_rows.append(
                {
                    "pilo": p,
                    "ts_flags": [t.pk in ts_ids for t in teaching_strategies],
                    "as_flags": [a.pk in as_ids for a in assessment_strategies],
                    "ts_names": [t.teaching_strategy_name for t in teaching_strategies if t.pk in ts_ids],
                    "as_names": [a.assessment_strategy_name for a in assessment_strategies if a.pk in as_ids],
                }
            )

        context.update(
            {
                "official_pos": official_pos,
                "official_pilos": official_pilos,
                "official_gas": official_gas,
                "ga_pilo_rows": ga_pilo_rows,
                "teaching_strategies": teaching_strategies,
                "assessment_strategies": assessment_strategies,
                "pilo_strategy_rows": pilo_strategy_rows,
            }
        )

    elif active_tab == "plan":
        domains = list(
            Domain.objects.filter(academic_program_id=program).order_by("order", "theme_code", "pk")
        )
        offerings = plan_ctx["offerings"]
        elective_groups = plan_ctx["elective_groups"]
        all_plan_and_option_courses = plan_ctx["all_plan_and_option_courses"]
        caqa_rows, caqa_total_courses, caqa_total_hours = _build_caqa_10_row_structure(
            offerings, is_arabic=True
        )

        # حساب إحصاءات كل مجال معرفي بدقة من الخطة النشطة (فصل مقررات الخطة عن الخيارات الاختيارية)
        total_ch_float = float(caqa_total_hours or 0)
        option_courses = plan_ctx["elective_option_courses"]
        for d in domains:
            d_offs = [
                o
                for o in offerings
                if (o.domain_id == d.pk or o.course.domain_id == d.pk)
                and not o.course.is_plan_elective_slot
            ]
            d_opts = [opt for opt in option_courses if opt.domain_id == d.pk]
            d.plan_courses_cnt = len(d_offs)
            d.option_courses_cnt = len(d_opts)
            d.courses_cnt = d.plan_courses_cnt + d.option_courses_cnt
            d.credits_sum = sum(float(o.course.credit_hours or 0) for o in d_offs)
            d.weight_pct = (
                round((d.credits_sum / total_ch_float) * 100.0, 1) if total_ch_float > 0 else 0.0
            )

        # بناء شبكة المستويات ديناميكياً من 1 وحتى max(duration_years, max_offering_level, 4) (دعم المستويات 5 و 6)
        offs_by_slot: dict[tuple[int, int], list[CourseOffering]] = {}
        options_by_slot_pk = {
            grp["slot_course"].pk: grp["option_courses"] for grp in elective_groups
        }
        max_offering_level = 0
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
            if l_n > max_offering_level:
                max_offering_level = l_n
            off.slot_options = options_by_slot_pk.get(off.course_id, [])
            offs_by_slot.setdefault((l_n, s_n), []).append(off)

        max_level = max(int(program.duration_years or 4), max_offering_level, 4)
        visual_levels = []
        for l_num in range(1, max_level + 1):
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
                    "level_title": _LEVEL_TITLES.get(l_num, f"المستوى {l_num}"),
                    "semesters": sem_pair,
                }
            )

        # خريطة المنهج المعتمدة مباشرة من academic_structure.CurriculumMap للخطة النشطة
        official_pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program).order_by(
                "pilos_type", "order", "plo_code", "pk"
            )
        )
        pilo_ids = [p.pk for p in official_pilos]
        all_course_ids = [c.pk for c in all_plan_and_option_courses]
        approved_cells: dict[tuple[int, int], str] = {}
        if active_plan is not None and pilo_ids and all_course_ids:
            for m in CurriculumMap.objects.filter(
                study_plan=active_plan,
                course_id__in=all_course_ids,
                pilo_id__in=pilo_ids,
            ):
                approved_cells[(m.course_id, m.pilo_id)] = m.level

        official_cmap_rows = []
        for crs in all_plan_and_option_courses:
            row_cells = [approved_cells.get((crs.pk, p.pk), "") for p in official_pilos]
            official_cmap_rows.append(
                {
                    "course": crs,
                    "is_option": crs.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION,
                    "is_slot": crs.elective_mode == Course.ElectiveMode.PLAN_SLOT,
                    "cells": row_cells,
                }
            )

        context.update(
            {
                "domains": domains,
                "caqa_rows": caqa_rows,
                "caqa_total_courses": caqa_total_courses,
                "caqa_total_hours": caqa_total_hours,
                "visual_levels": visual_levels,
                "elective_groups": elective_groups,
                "elective_groups_total": plan_ctx["elective_groups_total"],
                "official_pilos": official_pilos,
                "official_cmap_rows": official_cmap_rows,
            }
        )

    else:
        # التبويب 4: مركز الوثائق الرسمية المعتمدة (CAQA AR/EN/PDF/DOCX + الملاحق 1–19 + بطاقة المخرجات)
        context.update(
            {
                "annexes_list": _build_annexes_catalog(approved_spec),
                "signatories": resolve_spec_signatories(spec=approved_spec, program=program),
            }
        )

    return render(request, "academic_structure/portal/program_workspace.html", context)
