"""
بوابة لوحة وثائق توصيف البرامج وإنشاء وحذف المسودات (`program_specs/views_portal/dashboard.py`):
تعمل باستعلامات مجمّعة (بدون N+1) وتدعم الفلترة المتتالية (الكلية ← القسم ← الحالة ← العام ← البحث) والترقيم.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import models, transaction
from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from academic_structure.models import AcademicProgram, AcademicUnit, StudyPlan as AcadStudyPlan
from core.context_processors import get_ssot_context
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile
from core.permissions import (
    can_access_program,
    can_access_spec,
    get_accessible_programs_qs,
    get_accessible_specs_qs,
    get_accessible_unit_ids,
    get_user_role_profile,
)
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceObjective,
    ReferenceProgram,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)
from program_specs.services.dashboard_metrics import build_batched_specs_metrics
from program_specs.services.spec_cloner import clone_program_specification


@login_required
def dashboard_view(request):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        return redirect(role_prof["home_url"])

    unit_ids = get_accessible_unit_ids(request.user)
    dept_qs = AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT)
    fac_qs = AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY)
    if unit_ids is not None:
        dept_qs = dept_qs.filter(pk__in=unit_ids)
        fac_qs = fac_qs.filter(pk__in=unit_ids)
    departments = list(dept_qs.select_related("parent_unit_id").order_by("order", "arabic_name", "pk"))
    faculties = list(fac_qs.order_by("order", "arabic_name", "pk"))

    filter_faculty = (request.GET.get("faculty") or "").strip()
    filter_dept = (request.GET.get("department") or "").strip()
    filter_status = (request.GET.get("status") or "").strip()
    filter_year = (request.GET.get("academic_year") or "").strip()
    search_q = (request.GET.get("q") or "").strip()

    programs_qs = (
        get_accessible_programs_qs(request.user)
        .select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
        )
        .order_by("order", "program_code", "pk")
    )
    if filter_faculty.isdigit():
        programs_qs = programs_qs.filter(academic_unit_id__parent_unit_id_id=int(filter_faculty))
    if filter_dept.isdigit():
        programs_qs = programs_qs.filter(academic_unit_id_id=int(filter_dept))
    if search_q:
        programs_qs = programs_qs.filter(
            Q(program_code__icontains=search_q)
            | Q(program_name__icontains=search_q)
            | Q(academic_unit_id__arabic_name__icontains=search_q)
        )

    programs = list(programs_qs)
    prog_ids = [p.pk for p in programs]

    specs_by_prog: dict[int, list[ProgramSpecification]] = {}
    all_accessible_specs = list(
        get_accessible_specs_qs(request.user)
        .filter(academic_program_id_id__in=prog_ids)
        .select_related("academic_program_id")
        .order_by("-is_active", "-version_number", "-pk")
    ) if prog_ids else []
    academic_years: list[str] = []
    seen_years: set[str] = set()
    for sp in all_accessible_specs:
        specs_by_prog.setdefault(sp.academic_program_id_id, []).append(sp)
        if sp.academic_year and sp.academic_year not in seen_years:
            seen_years.add(sp.academic_year)
            academic_years.append(sp.academic_year)

    primary_specs: list[ProgramSpecification] = []
    filtered_programs: list[AcademicProgram] = []
    total_specs = 0
    approved_specs = 0
    for prog in programs:
        prog_specs = specs_by_prog.get(prog.pk, [])
        primary = prog_specs[0] if prog_specs else None
        if filter_status:
            if not primary or primary.status != filter_status:
                continue
        if filter_year:
            if not primary or primary.academic_year != filter_year:
                continue
        filtered_programs.append(prog)
        total_specs += len(prog_specs)
        if primary is not None:
            primary_specs.append(primary)
            if primary.status == ApprovalStatus.APPROVED:
                approved_specs += 1

    paginator = Paginator(filtered_programs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))
    page_progs = list(page_obj.object_list)
    page_primaries = [specs_by_prog[p.pk][0] for p in page_progs if specs_by_prog.get(p.pk)]
    metrics_by_spec = build_batched_specs_metrics(page_primaries)

    program_cards = []
    for prog in page_progs:
        prog_specs = specs_by_prog.get(prog.pk, [])
        primary_spec = prog_specs[0] if prog_specs else None
        latest_spec = (
            max(prog_specs, key=lambda s: (s.version_number, s.pk))
            if prog_specs
            else None
        )
        approved_spec = next(
            (s for s in prog_specs if s.status == ApprovalStatus.APPROVED),
            None,
        )
        next_version_number = (latest_spec.version_number + 1) if latest_spec else 1
        m = metrics_by_spec.get(primary_spec.pk, {}) if primary_spec else {}
        dept = prog.academic_unit_id
        faculty = dept.parent_unit_id if dept else None
        program_cards.append(
            {
                "program": prog,
                "department": dept,
                "faculty": faculty,
                "primary_spec": primary_spec,
                "latest_spec": latest_spec,
                "approved_spec": approved_spec,
                "next_version_number": next_version_number,
                "spec_credits": m.get("spec_credits"),
                "spec_courses_count": m.get("spec_courses_count", 0),
                "all_specs": prog_specs,
                "audit": m.get("audit"),
                "workflow": m.get("workflow"),
                "review_summary": m.get("review_summary"),
                "resume_step": m.get("resume_step", 1),
                "export_unlocked": m.get("export_unlocked", False),
            }
        )

    inst = InstitutionProfile.get_active()
    default_year = inst.active_academic_year if (inst and inst.active_academic_year) else ""

    params = request.GET.copy()
    params.pop("page", None)

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "program_specs",
            "program_cards": program_cards,
            "page_obj": page_obj,
            "query_prefix": params.urlencode(),
            "departments": departments,
            "faculties": faculties,
            "academic_years": sorted(academic_years, reverse=True),
            "status_choices": ApprovalStatus.active_choices(),
            "filter_faculty": filter_faculty,
            "filter_dept": filter_dept,
            "filter_status": filter_status,
            "filter_year": filter_year,
            "search_q": search_q,
            "degree_choices": ProgramSpecification.DegreeTypes.choices,
            "default_academic_year": default_year,
            "stats": {
                "programs_count": len(filtered_programs),
                "specs_count": total_specs,
                "approved_count": approved_specs,
            },
        }
    )
    return render(request, "program_specs/portal/dashboard.html", context)


@login_required
@require_POST
def delete_draft_spec_view(request, spec_id: int):
    """حذف مسودة وثيقة توصيف معزولة داخل program_specs فقط (يُمنع حذف الإصدارات المرسلة أو المعتمدة)."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        messages.warning(request, "حذف المسودات متاح لموصّف البرنامج فقط.")
        return redirect(role_prof["home_url"])

    spec = get_object_or_404(ProgramSpecification, pk=spec_id)
    if not can_access_spec(request.user, spec):
        messages.error(request, "غير مصرح لك بالوصول إلى وثيقة برنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:dashboard")
    if spec.status != ApprovalStatus.DRAFT:
        messages.warning(
            request,
            "لا يمكن حذف إلا المسودات الجديدة غير المرسلة للمراجعة؛ الوثائق المُرجَعة أو المرسلة أو المعتمدة محمية للحفاظ على سجل المراجعة.",
        )
        return redirect("program_specs:dashboard")
    if AcadStudyPlan.objects.filter(program_specification=spec).exists():
        messages.error(
            request,
            "لا يمكن حذف هذه الوثيقة لارتباطها بخطة دراسية رسمية معتمدة؛ يمكنك إنشاء إصدار جديد بدلاً من ذلك.",
        )
        return redirect("program_specs:dashboard")

    prog_name = spec.academic_program_id.program_name if spec.academic_program_id else ""
    ver = spec.version_number

    try:
        with transaction.atomic():
            MappingPILOsWithCourse.objects.filter(
                models.Q(courses_linking_id__program_specification_id=spec)
                | models.Q(learning_outcomes_linking_id__program_specification_id=spec)
            ).delete()
            CoursesLinking.objects.filter(program_specification_id=spec).update(
                parent_elective_course=None, pre_request=None, course_request=None
            )
            CoursesLinking.objects.filter(program_specification_id=spec).delete()
            GraduateSpecification.objects.filter(program_specification_id=spec).delete()
            PILOStrategyAlignment.objects.filter(program_specification=spec).delete()
            ObjectivesLinkingMapping.objects.filter(program_specification_id=spec).delete()
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).delete()
            RefCourse.objects.filter(reference_program_id__program_specification_id=spec).delete()
            LearningOutcomes.objects.filter(reference_program_id__program_specification_id=spec).delete()
            ReferenceObjective.objects.filter(reference_program_id__program_specification_id=spec).delete()
            ReferenceProgram.objects.filter(program_specification_id=spec).delete()
            SpecDomain.objects.filter(program_specification=spec).delete()
            ProjectAssessmentItem.objects.filter(program_specification=spec).delete()
            SpecTeachingStrategy.objects.filter(program_specification=spec).delete()
            SpecAssessmentStrategy.objects.filter(program_specification=spec).delete()
            SpecProgramPolicy.objects.filter(program_specification=spec).delete()
            SpecGradingScale.objects.filter(program_specification=spec).delete()
            SpecFacilityRequired.objects.filter(program_specification=spec).delete()
            SpecProgramAssessment.objects.filter(program_specification=spec).delete()
            spec.delete()
    except ProtectedError:
        messages.error(
            request,
            "تعذّر حذف الوثيقة لارتباطها بسجلات أكاديمية محمية؛ يمكنك إنشاء إصدار جديد بدلاً من ذلك.",
        )
        return redirect("program_specs:dashboard")

    messages.success(request, f"تم حذف مسودة وثيقة التوصيف ({prog_name} — الإصدار v{ver}) بنجاح.")
    return redirect("program_specs:dashboard")


@login_required
@require_POST
def create_spec_version_view(request, program_id: int):
    """إنشاء وثيقة توصيف جديدة داخل program_specs فقط (فارغة أو مستنسخة)."""
    role_prof = get_user_role_profile(request.user)
    if not role_prof["can_specifier"]:
        messages.warning(request, "إنشاء إصدارات التوصيف متاح لموصّف البرنامج فقط.")
        return redirect(role_prof["home_url"])

    program = get_object_or_404(
        AcademicProgram.objects.select_related("academic_unit_id"), pk=program_id
    )
    if not can_access_program(request.user, program):
        messages.error(request, "غير مصرح لك بإنشاء إصدار لبرنامج خارج نطاق وحدتك الأكاديمية.")
        return redirect("program_specs:dashboard")
    latest_spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-version_number", "-pk")
        .first()
    )
    has_active = ProgramSpecification.objects.filter(
        academic_program_id=program, is_active=True
    ).exists()
    inst = InstitutionProfile.get_active()
    default_year = inst.active_academic_year if (inst and inst.active_academic_year) else ""
    next_version = (latest_spec.version_number + 1) if latest_spec else 1
    clone_mode = (request.POST.get("clone_mode") or "blank").strip().lower()

    with transaction.atomic():
        if clone_mode == "clone" and latest_spec is not None:
            new_spec = clone_program_specification(
                latest_spec,
                next_version,
                academic_year=latest_spec.academic_year or default_year,
                is_active=not has_active,
                user=request.user,
            )
            msg = (
                f"تم إنشاء الإصدار (v{new_spec.version_number}) لبرنامج ({program.program_name}) "
                f"باستنساخ الإصدار السابق (v{latest_spec.version_number})."
            )
        else:
            new_spec = ProgramSpecification.objects.create(
                academic_program_id=program,
                version_number=next_version,
                academic_year=default_year,
                status=ApprovalStatus.DRAFT,
                is_active=not has_active,
                degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                program_type="",
                study_system=ProgramSpecification.StudySystems.SEMESTER,
                attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
                responsible_unit="",
                duration_semesters=None,
                study_duration="",
                language_of_instruction="",
                place_implementation="",
                created_by=request.user,
                updated_by=request.user,
            )
            assigned_specifiers = list(
                program.specifiers.filter(
                    registration_status=AcademicStaff.RegistrationStatus.APPROVED
                )
            )
            if assigned_specifiers:
                new_spec.preparation_team.set(assigned_specifiers)
                new_spec.prepared_by = "\n".join(m.full_name for m in assigned_specifiers)
                new_spec.save(update_fields=["prepared_by", "updated"])
            msg = (
                f"تم إنشاء مسودة توصيف جديدة لبرنامج ({program.program_name} — الإصدار v{new_spec.version_number})."
            )

    messages.success(request, msg)
    return redirect("program_specs:wizard_step", spec_id=new_spec.pk, step=1)
