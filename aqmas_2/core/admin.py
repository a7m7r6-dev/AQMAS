from django.contrib import admin

from .models import (
    AcademicStaff,
    InstitutionProfile,
    ProgramReviewNote,
    WorkflowAuditLog,
    WorkflowNotification,
)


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


@admin.register(InstitutionProfile)
class InstitutionProfileAdmin(BaseModelAdmin):
    list_display = (
        "university_name_ar",
        "university_name_en",
        "qa_center_name_ar",
        "active_academic_year",
        "is_initialized",
        "updated",
    )
    readonly_fields = ("root_university", "initialized_at", "initialized_by", "created", "updated", "created_by", "updated_by")

    def has_add_permission(self, request):
        if InstitutionProfile.objects.exists():
            return False
        return super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(WorkflowNotification)
class WorkflowNotificationAdmin(BaseModelAdmin):
    list_display = ("created", "category", "title", "sender", "recipient", "is_read")
    list_filter = ("category", "is_read", "created")
    search_fields = ("title", "message", "recipient__full_name", "sender__full_name")


@admin.register(ProgramReviewNote)
class ProgramReviewNoteAdmin(BaseModelAdmin):
    list_display = ("created", "program_spec", "section", "author", "is_resolved")
    list_filter = ("section", "is_resolved", "created")
    search_fields = ("note_text", "author__full_name")




