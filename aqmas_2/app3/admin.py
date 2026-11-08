from django.contrib import admin

from core.admin import BaseModelAdmin

from .models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    LearningResource,
    PracticalTask,
    SubTopic,
    TargetLevel,
    TheoreticalTopic,
)


@admin.register(CourseOutcomes)
class CourseOutcomesAdmin(BaseModelAdmin):
    list_display = ("course_id", "learning_outcome_code", "link_type")
    search_fields = ("learning_outcome_code", "link_type")


@admin.register(CoursePolicy)
class CoursePolicyAdmin(BaseModelAdmin):
    list_display = ("course_id", "course_policy_title", "description")
    search_fields = ("course_id", "course_policy_title")


@admin.register(PracticalTask)
class PracticalTaskAdmin(BaseModelAdmin):
    list_display = (
        "course_id",
        "task_order",
        "number_of_weeks",
        "contact_hours",
        "cilos",
    )
    search_fields = ("course_id", "task_order")


@admin.register(LearningResource)
class LearningResourceAdmin(BaseModelAdmin):
    list_display = ("course_id", "resource_title", "resource_details")
    search_fields = ("course_id", "resource_title")


OTHER_MODELS = [
    TheoreticalTopic,
    SubTopic,
    ActivitiesAndAssessmentMethod,
    TargetLevel,
]

for model in OTHER_MODELS:
    try:
        admin.site.register(model, BaseModelAdmin)
    except admin.sites.AlreadyRegistered:
        pass
