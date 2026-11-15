from django.contrib import admin

from .models import AcademicStaff, WorkflowAuditLog


class BaseModelAdmin(admin.ModelAdmin):
    """
    Base ModelAdmin that automatically sets created_by and updated_by,
    and displays audit fields in a collapsible fieldset.
    """

    readonly_fields = ("created", "updated", "created_by", "updated_by")

    def save_model(self, request, obj, form, change):
        if not change or not getattr(obj, "created_by_id", None):
            if request.user.is_authenticated:
                obj.created_by = request.user
        if request.user.is_authenticated:
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(AcademicStaff)
class AcademicStaffAdmin(BaseModelAdmin):
    list_display = (
        "full_name",
        "role",
        "academic_unit",
        "academic_rank",
        "specialization",
        "phone",
        "user",
    )
    list_filter = ("role", "academic_unit", "academic_rank")
    search_fields = ("full_name", "specialization", "phone", "user__username")
    filter_horizontal = ("assigned_programs", "assigned_courses")


@admin.register(WorkflowAuditLog)
class WorkflowAuditLogAdmin(BaseModelAdmin):
    list_display = (
        "created",
        "document_type",
        "document_id",
        "document_title",
        "actor",
        "from_status",
        "to_status",
        "action_label",
    )
    list_filter = ("document_type", "from_status", "to_status", "created")
    search_fields = ("document_title", "actor__full_name", "action_label", "notes")



