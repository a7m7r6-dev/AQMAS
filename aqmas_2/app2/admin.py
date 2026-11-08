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
        "degree_type",
        "study_system",
        "attendance_system",
        "print_pdf_button",
    )
    search_fields = (
        "academic_program_id",
        "degree_type",
        "study_system",
        "attendance_system",
    )

    def print_pdf_button(self, obj):
        url = reverse("print_program_specification", args=[obj.pk])
        return format_html(
            '<a class="button" style="background: linear-gradient(135deg, #1e3a8a, #2563eb); color: white; padding: 6px 14px; border-radius: 6px; font-weight: bold; text-decoration: none; display: inline-block; box-shadow: 0 2px 4px rgba(0,0,0,0.15);" href="{}" target="_blank">📄 طباعة PDF</a>',
            url,
        )

    print_pdf_button.short_description = "طباعة التوصيف (PDF)"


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
