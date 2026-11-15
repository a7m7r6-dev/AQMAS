from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from core.admin import BaseModelAdmin

from .models import (
    AcademicLevel,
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
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    StudyPlan,
    TeachingStrategy,
)


@admin.register(AcademicUnit)
class AcademicUnitAdmin(BaseModelAdmin):
    list_display = ("code", "english_name", "unit_type_1", "unit_type_2")
    search_fields = (
        "code",
        "english_name",
        "arabic_name",
        "unit_type_1",
        "unit_type_2",
    )
    list_filter = ("unit_type_1", "unit_type_2")


@admin.register(AcademicProgram)
class AcademicProgramAdmin(BaseModelAdmin):
    list_display = (
        "program_code",
        "program_name",
        "degree_awarded",
        "total_credit_hours",
        "approval_date",
        "print_pdf_button",
    )
    search_fields = ("program_code", "program_name", "duration_years")
    list_filter = ("program_name", "total_credit_hours", "approval_date")
    autocomplete_fields = ("academic_unit_id",)

    def print_pdf_button(self, obj):
        spec = obj.program_specification.first()
        if spec:
            url = reverse("print_program_specification", args=[spec.pk])
        else:
            url = reverse("print_specification_default")
        return format_html(
            '<a class="button" style="background: linear-gradient(135deg, #1e3a8a, #2563eb); color: white; padding: 6px 14px; border-radius: 6px; font-weight: bold; text-decoration: none; display: inline-block; box-shadow: 0 2px 4px rgba(0,0,0,0.15);" href="{}" target="_blank">📄 طباعة PDF</a>',
            url,
        )

    print_pdf_button.short_description = "طباعة التوصيف (PDF)"


@admin.register(Course)
class CourseAdmin(BaseModelAdmin):
    list_display = (
        "course_code",
        "english_name",
        "credit_hours",
        "pre_request",
        "course_request",
        "course_type_1",
        "category_type_2",
        "term_type_3",
    )
    search_fields = (
        "course_code",
        "english_name",
        "arabic_name",
        "category_type_2",
        "term_type_3",
    )
    list_filter = ("course_type_1", "category_type_2", "term_type_3")
    autocomplete_fields = ("pre_request", "course_request")


@admin.register(ProgramObjective)
class ProgramObjectiveAdmin(BaseModelAdmin):
    list_display = ("objective_id", "academic_program_id", "objective_text")
    search_fields = ("objective_id", "objective_text", "academic_program_id__program_code")
    list_filter = ("academic_program_id",)


@admin.register(ProgramPILOs)
class ProgramPILOsAdmin(BaseModelAdmin):
    list_display = ("plo_code", "pilos_type", "academic_program_id", "pilos_text")
    search_fields = ("plo_code", "pilos_type", "pilos_text")
    list_filter = ("academic_program_id", "pilos_type")
    autocomplete_fields = ("academic_program_id",)
    filter_horizontal = ("objectives", "teaching_strategies", "assessment_strategies")


@admin.register(GraduateAttribute)
class GraduateAttributeAdmin(BaseModelAdmin):
    list_display = ("attribute_code", "attribute_name", "academic_program_id")
    search_fields = ("attribute_code", "attribute_name", "description")
    list_filter = ("academic_program_id",)
    filter_horizontal = ("pilos",)


@admin.register(CurriculumMap)
class CurriculumMapAdmin(BaseModelAdmin):
    list_display = ("course", "pilo", "coverage_level")
    list_filter = ("coverage_level", "pilo__pilos_type", "pilo__academic_program_id")
    search_fields = ("course__course_code", "course__english_name", "pilo__plo_code")
    autocomplete_fields = ("course", "pilo")


@admin.register(AcademicLevel)
class AcademicLevelAdmin(BaseModelAdmin):
    list_display = (
        "level_code",
        "level_number",
        "academic_year_name",
        "semester_name",
        "semester_number",
    )
    search_fields = (
        "level_code",
        "level_number",
        "semester_number",
        "academic_year_name",
    )
    list_filter = ("level_number", "academic_year_name", "semester_number")


OTHER_MODELS = [
    AcademicUnitObjective,
    ProgramObjective,
    GraduateAttribute,
    ProgramPolicy,
    TeachingStrategy,
    AssessmentStrategy,
    ProgramAssessment,
    FacilityRequired,
    StudyPlan,
    CourseOffering,
    Domain,
]

for model in OTHER_MODELS:
    try:
        admin.site.register(model, BaseModelAdmin)
    except admin.sites.AlreadyRegistered:
        pass
