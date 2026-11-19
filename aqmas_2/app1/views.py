"""
واجهات عرض وخدمات تصدير وثيقة توصيف البرنامج الأكاديمي (app1)
وفق المنهجية المعيارية المعتمدة لنظام AQMAS.
"""

from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404
from django.http import HttpResponse, Http404

from app1.models import (
    AcademicProgram,
    AcademicUnitObjective,
    AssessmentStrategy,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    TeachingStrategy,
)
from app1.services.program_docx import generate_program_specification_docx
from app1.services.study_plan_helpers import build_study_plan_context
from app2.models import ProgramSpecification
from app2.views import _build_program_spec_context
from core.context_processors import resolve_active_university
from core.hierarchy import assert_program_access, get_actor_scope


@login_required
def print_program_specification(request, spec_id=None):
    """
    معاينة وطباعة وثيقة توصيف البرنامج الأكاديمي الكاملة بتنسيق جاهز للطباعة وتصدير PDF.
    """
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if spec_id:
        spec = get_object_or_404(ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id)
    else:
        qs = ProgramSpecification.objects.select_related("academic_program_id")
        if not scope["is_unrestricted"]:
            qs = qs.filter(academic_program_id__in=scope["allowed_programs_qs"])
        spec = qs.first()
        if not spec:
            denied = assert_program_access(request, None)
            if denied:
                return denied
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا يوجد توصيف برنامج متاح للطباعة حالياً",
                    "empty_message": "يرجى إضافة برنامج وتوصيفه أولاً لعرض وثيقة التوصيف الشاملة.",
                },
            )

    denied = assert_program_access(request, spec.academic_program_id)
    if denied:
        return denied

    context = _build_program_spec_context(spec)
    return render(request, "app2/program_specification_pdf.html", context)


@login_required
def export_program_specification_docx(request, spec_id=None):
    """
    تصدير وتحميل وثيقة توصيف البرنامج الأكاديمي الكاملة بصيغة Word (.docx).
    """
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    program = None
    spec = None
    if spec_id:
        spec = get_object_or_404(ProgramSpecification.objects.select_related("academic_program_id"), pk=spec_id)
        program = spec.academic_program_id
    else:
        if scope["is_unrestricted"]:
            program = AcademicProgram.objects.first()
        else:
            program = scope["allowed_programs_qs"].first()
        if program:
            spec = ProgramSpecification.objects.filter(academic_program_id=program).order_by("-is_active", "-pk").first()

    denied = assert_program_access(request, program)
    if denied:
        return denied

    docx_buffer = generate_program_specification_docx(program.id if program else None)
    prog_code = program.program_code if program and program.program_code else "Program"
    version_tag = f"_v{spec.version_number}" if spec else ""
    file_name = f"Program_Specification_{prog_code}{version_tag}.docx"

    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response


@login_required
def print_app1_program(request, program_id=None):
    """
    Renders an official, printable academic document containing
    ALL outputs and specifications belonging strictly to APP1
    (Program, Objectives, PILOs, Attributes, Strategies, Policies,
    Facilities, Assessments, and Study Plan/Courses) without any dependency
    on APP2 (ProgramSpecification / ReferencePrograms).
    """
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if program_id:
        program = get_object_or_404(AcademicProgram, pk=program_id)
    else:
        program = (
            AcademicProgram.objects.first()
            if scope["is_unrestricted"]
            else scope["allowed_programs_qs"].first()
        )
        if not program:
            denied = assert_program_access(request, None)
            if denied:
                return denied
            raise Http404("No Academic Program found.")

    denied = assert_program_access(request, program)
    if denied:
        return denied

    dept = program.academic_unit_id
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    # Institutional & Program Objectives
    univ_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=univ) if univ else []
    fac_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=faculty) if faculty else []
    dept_objectives = AcademicUnitObjective.objects.filter(academic_unit_id=dept) if dept else []
    prog_objectives = ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "objective_id")

    # Program Intended Learning Outcomes (PILOs)
    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by("pilos_type", "order")

    # PILOs Alignment Matrix dynamically built from ProgramPILOs in DB
    pilos_alignment_matrix = []
    prog_objs = list(prog_objectives)
    for p in pilos:
        aligned_obj_ids = set(p.objectives.values_list("id", flat=True))
        pilos_alignment_matrix.append({
            "code": p.plo_code or str(p.id),
            "domain": p.domain_name,
            "text": p.pilos_text,
            "matches": [obj.id in aligned_obj_ids for obj in prog_objs],
        })

    # Graduate Attributes, Strategies, Policies, Facilities & Assessments
    grad_attributes = GraduateAttribute.objects.filter(academic_program_id=program).order_by("order", "attribute_code")
    teaching_strategies = TeachingStrategy.objects.filter(academic_program_id=program).order_by("order")
    assessment_strategies = AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order")
    policies = ProgramPolicy.objects.filter(academic_program_id=program).order_by("order")
    facilities = FacilityRequired.objects.filter(academic_program_id=program).order_by("order")
    assessments = ProgramAssessment.objects.filter(academic_program_id=program).order_by("order")

    plan_context = build_study_plan_context(program, include_empty_req_rows=True)

    context = {
        "program": program,
        "dept": dept,
        "faculty": faculty,
        "univ": univ,
        "univ_objectives": univ_objectives,
        "fac_objectives": fac_objectives,
        "dept_objectives": dept_objectives,
        "prog_objectives": prog_objectives,
        "pilos": pilos,
        "pilos_alignment_matrix": pilos_alignment_matrix,
        "grad_attributes": grad_attributes,
        "teaching_strategies": teaching_strategies,
        "assessment_strategies": assessment_strategies,
        "policies": policies,
        "grading_scales": ProgramGradingScale.objects.filter(academic_program_id=program).order_by("-min_score", "order", "pk"),
        "effective_passing_grade": program.get_effective_passing_grade(),
        "facilities": facilities,
        "assessments": assessments,
        **plan_context,
    }
    return render(request, "app1/program_outcomes_pdf.html", context)
