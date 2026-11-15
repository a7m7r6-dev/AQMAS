from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from core.admin import BaseModelAdmin

from .models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    SubTopic,
    TargetLevel,
    TheoreticalTopic,
)


@admin.register(CourseSpecification)
class CourseSpecificationAdmin(BaseModelAdmin):
    list_display = (
        "course_id",
        "version_number",
        "academic_year",
        "instructor",
        "status",
        "is_active",
        "print_pdf_button",
    )
    list_filter = ("status", "is_active", "academic_year")
    search_fields = (
        "course_id__course_code",
        "course_id__english_name",
        "course_id__arabic_name",
        "instructor__full_name",
    )
    autocomplete_fields = ("course_id",)

    def print_pdf_button(self, obj):
        base_url = reverse("print_course_specification", args=[obj.pk])
        attainment_url = reverse("attainment_report_course", args=[obj.course_id_id])
        return format_html(
            '<div style="display:flex; gap:6px; flex-wrap:wrap;">'
            '<a class="button" style="background: linear-gradient(135deg, #059669, #10b981); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none;" href="{}?mode=spec" target="_blank">📄 توصيف المقرر</a>'
            '<a class="button" style="background: linear-gradient(135deg, #0284c7, #38bdf8); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none;" href="{}?mode=plan" target="_blank">📋 خطة المقرر (Syllabus)</a>'
            '<a class="button" style="background: linear-gradient(135deg, #7c3aed, #8b5cf6); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none;" href="{}" target="_blank">📊 قياس المخرجات</a>'
            '</div>',
            base_url,
            base_url,
            attainment_url,
        )

    print_pdf_button.short_description = "طباعة الوثائق والتقارير"


@admin.register(CourseOutcomes)
class CourseOutcomesAdmin(BaseModelAdmin):
    list_display = (
        "course_id",
        "learning_outcome_code",
        "cilo_domain",
        "curriculum_map",
        "link_type",
    )
    list_filter = ("cilo_domain", "link_type", "course_id")
    search_fields = (
        "course_id__course_code",
        "learning_outcome_code",
        "learning_outcome_text",
    )
    autocomplete_fields = ("course_id", "curriculum_map")
    filter_horizontal = (
        "teaching_strategy_id",
        "assessment_strategy_id",
        "practical_task_id",
        "theoretical_topic_id",
        "activities_assessment_id",
    )


@admin.register(CoursePolicy)
class CoursePolicyAdmin(BaseModelAdmin):
    list_display = ("course_id", "course_policy_title", "description")
    search_fields = ("course_id__course_code", "course_policy_title")


@admin.register(PracticalTask)
class PracticalTaskAdmin(BaseModelAdmin):
    list_display = (
        "course_id",
        "task_order",
        "number_of_weeks",
        "contact_hours",
        "cilos",
    )
    search_fields = ("course_id__course_code", "task_description")


@admin.register(LearningResource)
class LearningResourceAdmin(BaseModelAdmin):
    list_display = ("course_id", "resource_title", "source_type", "resource_details")
    list_filter = ("source_type",)
    search_fields = ("course_id__course_code", "resource_title")


@admin.register(TargetLevel)
class TargetLevelAdmin(BaseModelAdmin):
    list_display = ("course_outcome_id", "student_percentage", "grade_percentage")
    search_fields = ("course_outcome_id__learning_outcome_code", "course_outcome_id__course_id__course_code")


OTHER_MODELS = [
    TheoreticalTopic,
    SubTopic,
    ActivitiesAndAssessmentMethod,
]

for model in OTHER_MODELS:
    try:
        admin.site.register(model, BaseModelAdmin)
    except admin.sites.AlreadyRegistered:
        pass
