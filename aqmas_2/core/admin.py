from django.contrib import admin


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

