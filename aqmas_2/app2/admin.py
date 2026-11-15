from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from core.admin import BaseModelAdmin

from .models import (
    Course,
    CoursesLinking,
    Domain,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    ProgramSpecification,
    ReferenceObjective,
    ReferenceProgram,
)


@admin.register(ProgramSpecification)
class ProgramSpecificationAdmin(BaseModelAdmin):
    list_display = (
        "academic_program_id",
        "version_number",
        "academic_year",
        "status",
        "is_active",
        "degree_type",
        "study_system",
        "print_pdf_button",
    )
    list_filter = ("status", "is_active", "degree_type", "study_system")
    search_fields = (
        "academic_program_id__program_name",
        "academic_program_id__program_code",
        "academic_year",
        "degree_type",
    )
    filter_horizontal = ("preparation_team",)

    def print_pdf_button(self, obj):
        spec_url = reverse("print_program_specification", args=[obj.pk])
        annex_url = reverse("print_program_annexes", args=[obj.pk])
        return format_html(
            '<div style="display:flex; gap:6px; flex-wrap:wrap;">'
            '<a class="button" style="background: linear-gradient(135deg, #1e3a8a, #2563eb); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none; display: inline-block;" href="{}" target="_blank">📄 توصيف البرنامج</a>'
            '<a class="button" style="background: linear-gradient(135deg, #b45309, #d97706); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none; display: inline-block;" href="{}" target="_blank">📚 الملاحق (1–19)</a>'
            '</div>',
            spec_url,
            annex_url,
        )

    print_pdf_button.short_description = "طباعة الوثائق والملاحق"


@admin.register(ReferenceProgram)
class ReferenceProgramAdmin(BaseModelAdmin):
    list_display = (
        "program_specification_id",
        "university_name",
        "faculty",
        "department",
        "country",
    )
    search_fields = (
        "program_specification_id",
        "university_name",
        "faculty",
        "department",
        "country",
    )


@admin.register(ReferenceObjective)
class ReferenceObjectiveAdmin(BaseModelAdmin):
    list_display = ("reference_program_id", "objective_text", "objective_order")
    search_fields = ("reference_program_id", "objective_order")


@admin.register(Course)
class CourseAdmin(BaseModelAdmin):
    list_display = (
        "reference_program_id",
        "course_name",
        "practical_hours",
        "courses_types",
    )
    search_fields = (
        "reference_program_id",
        "course_name",
        "theory_hours",
        "practical_hours",
        "training_hours",
    )


OTHER_MODELS = [
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    ObjectivesLinkingMapping,
    GraduateSpecification,
    Domain,
    CoursesLinking,
    MappingPILOsWithCourse,
]

for model in OTHER_MODELS:
    try:
        admin.site.register(model, BaseModelAdmin)
    except admin.sites.AlreadyRegistered:
        pass
