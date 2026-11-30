from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from core.admin import BaseModelAdmin
from core.models import ApprovalStatus
from core.services import validate_course_specification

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


class CourseOutcomesInline(admin.TabularInline):
    model = CourseOutcomes
    fk_name = "course_specification"
    extra = 0
    show_change_link = True
    fields = (
        "learning_outcome_code",
        "cilo_domain",
        "pilo",
        "link_type",
        "learning_outcome_text",
    )
    autocomplete_fields = ("pilo",)
    verbose_name = "مخرج تعلم مقرر (CILO)"
    verbose_name_plural = "1) مخرجات تعلم المقرر (CILOs)"


class TheoreticalTopicInline(admin.TabularInline):
    model = TheoreticalTopic
    fk_name = "course_specification"
    extra = 0
    show_change_link = True
    fields = ("topic_order", "topic_units", "number_of_weeks", "contact_hours")
    verbose_name = "موضوع نظري"
    verbose_name_plural = "2) المواضيع النظرية الأسبوعية"


class PracticalTaskInline(admin.TabularInline):
    model = PracticalTask
    fk_name = "course_specification"
    extra = 0
    fields = ("task_order", "task_description", "number_of_weeks", "contact_hours", "cilos")
    verbose_name = "مهمة عملية / معملية"
    verbose_name_plural = "3) المهام والتجارب العملية / المعملية"


class ActivitiesAssessmentInline(admin.TabularInline):
    model = ActivitiesAndAssessmentMethod
    fk_name = "course_specification"
    extra = 0
    fields = ("assessment_method_name", "week_due", "mark", "percentage")
    verbose_name = "نشاط تقييم"
    verbose_name_plural = "4) أنشطة وأساليب التقييم وتوزيع الدرجات (مجموع 100 درجة)"


class LearningResourceInline(admin.TabularInline):
    model = LearningResource
    fk_name = "course_specification"
    extra = 0
    fields = ("source_type", "resource_title", "resource_details")
    verbose_name = "مرجع ومصدر تعلم"
    verbose_name_plural = "5) المراجع ومصادر التعلم"


class CoursePolicyInline(admin.TabularInline):
    model = CoursePolicy
    fk_name = "course_specification"
    extra = 0
    fields = ("course_policy_title", "description")
    verbose_name = "سياسة مقرر"
    verbose_name_plural = "6) سياسات وضوابط المقرر الدراسي"


@admin.register(CourseSpecification)
class CourseSpecificationAdmin(BaseModelAdmin):
    list_display = (
        "course_id",
        "version_number",
        "academic_year",
        "instructor",
        "is_active",
        "print_and_export_buttons",
    )
    list_filter = ("is_active", "academic_year")
    search_fields = (
        "course_id__course_code",
        "course_id__english_name",
        "course_id__arabic_name",
        "instructor__full_name",
    )
    autocomplete_fields = ("course_id",)
    inlines = [
        CourseOutcomesInline,
        TheoreticalTopicInline,
        PracticalTaskInline,
        ActivitiesAssessmentInline,
        LearningResourceInline,
        CoursePolicyInline,
    ]
    actions = ("action_validate_course_spec", "action_mark_approved")

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for del_obj in formset.deleted_objects:
            del_obj.delete()
        parent_course = form.instance.course_id
        for inst in instances:
            if hasattr(inst, "course_id_id") and not inst.course_id_id:
                inst.course_id = parent_course
            if not getattr(inst, "pk", None) or not getattr(inst, "created_by_id", None):
                if request.user.is_authenticated and hasattr(inst, "created_by_id"):
                    inst.created_by = request.user
            if request.user.is_authenticated and hasattr(inst, "updated_by_id"):
                inst.updated_by = request.user
            inst.save()
        formset.save_m2m()

    @admin.display(description="المعاينة والطباعة والتصدير")
    def print_and_export_buttons(self, obj):
        base_url = reverse("print_course_specification", args=[obj.pk])
        docx_url = reverse("export_course_specification", args=[obj.pk])
        attainment_url = reverse("attainment_report_course", args=[obj.course_id_id])
        return format_html(
            '<a class="button" href="{}?mode=spec" target="_blank">توصيف المقرر</a> '
            '<a class="button" href="{}?mode=plan" target="_blank">خطة المقرر</a> '
            '<a class="button" href="{}">تصدير Word</a> '
            '<a class="button" href="{}" target="_blank">تقرير القياس</a>',
            base_url,
            base_url,
            docx_url,
            attainment_url,
        )

    @admin.action(description="1. فحص اكتمال متطلبات توصيف المقرر (Validation Check)")
    def action_validate_course_spec(self, request, queryset):
        for spec in queryset.select_related("course_id"):
            errors = validate_course_specification(spec)
            if not errors:
                self.message_user(
                    request,
                    f"[{spec.course_id.course_code}]: توصيف المقرر مكتمل بنسبة 100%.",
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(
                    request,
                    f"[{spec.course_id.course_code}]: توجد ({len(errors)}) ملاحظات: {' ؛ '.join(errors)}",
                    level=messages.WARNING,
                )

    @admin.action(description="2. اعتماد وتفعيل توصيف المقرر لإتاحة التقويم والاختبارات وقياس المخرجات")
    def action_mark_approved(self, request, queryset):
        for spec in queryset.select_related("course_id"):
            errors = validate_course_specification(spec)
            if errors:
                self.message_user(
                    request,
                    f"تعذر اعتماد [{spec.course_id.course_code}] قبل استيفاء المتطلبات: {' ؛ '.join(errors)}",
                    level=messages.ERROR,
                )
                continue
            CourseSpecification.objects.filter(course_id=spec.course_id, is_active=True).exclude(
                pk=spec.pk
            ).update(is_active=False, status=ApprovalStatus.ARCHIVED)
            spec.status = ApprovalStatus.APPROVED
            spec.is_active = True
            spec.save(update_fields=["status", "is_active", "updated"])
            self.message_user(
                request,
                f"تم اعتماد وتفعيل توصيف المقرر [{spec.course_id.course_code}].",
                level=messages.SUCCESS,
            )


class TargetLevelInline(admin.TabularInline):
    model = TargetLevel
    extra = 1
    max_num = 1
    fields = ("student_percentage", "grade_percentage")
    verbose_name = "المستوى المستهدف (Target Level)"
    verbose_name_plural = "المستوى المستهدف لتحقق هذا المخرج (نسبة الطلاب % × عتبة الدرجة %)"


@admin.register(CourseOutcomes)
class CourseOutcomesAdmin(BaseModelAdmin):
    inlines = [TargetLevelInline]
    list_display = (
        "course_id",
        "learning_outcome_code",
        "cilo_domain",
        "pilo",
        "link_type",
        "target_summary",
    )
    list_filter = ("cilo_domain", "link_type", "course_id")
    search_fields = (
        "course_id__course_code",
        "learning_outcome_code",
        "learning_outcome_text",
    )
    autocomplete_fields = ("course_id", "pilo")
    filter_horizontal = (
        "teaching_strategy_id",
        "assessment_strategy_id",
        "practical_task_id",
        "theoretical_topic_id",
        "activities_assessment_id",
    )

    @admin.display(description="المستوى المستهدف")
    def target_summary(self, obj):
        tl = getattr(obj, "target_level", None)
        if tl:
            return f"{tl.student_percentage}% طلاب >= {tl.grade_percentage}%"
        return "—"


@admin.register(TargetLevel)
class TargetLevelAdmin(BaseModelAdmin):
    list_display = ("course_outcome_id", "student_percentage", "grade_percentage")
    list_editable = ("student_percentage", "grade_percentage")
    search_fields = (
        "course_outcome_id__learning_outcome_code",
        "course_outcome_id__course_id__course_code",
    )


class SubTopicInline(admin.TabularInline):
    model = SubTopic
    extra = 1
    fields = ("sub_title", "sub_text")
    verbose_name = "موضوع فرعي"
    verbose_name_plural = "المواضيع الفرعية التفصيلية"


@admin.register(TheoreticalTopic)
class TheoreticalTopicAdmin(BaseModelAdmin):
    inlines = [SubTopicInline]
    list_display = (
        "course_id",
        "topic_order",
        "topic_units",
        "number_of_weeks",
        "contact_hours",
    )
    list_filter = ("course_id",)
    search_fields = ("course_id__course_code", "topic_units")


@admin.register(SubTopic)
class SubTopicAdmin(BaseModelAdmin):
    list_display = ("theoretical_topic_id", "sub_title", "sub_text")
    list_filter = ("theoretical_topic_id__course_id",)
    search_fields = ("sub_title", "sub_text")


@admin.register(PracticalTask)
class PracticalTaskAdmin(BaseModelAdmin):
    list_display = (
        "course_id",
        "task_order",
        "number_of_weeks",
        "contact_hours",
        "cilos",
    )
    list_filter = ("course_id",)
    search_fields = ("course_id__course_code", "task_description")


@admin.register(ActivitiesAndAssessmentMethod)
class ActivitiesAndAssessmentMethodAdmin(BaseModelAdmin):
    list_display = (
        "course_id",
        "assessment_method_name",
        "week_due",
        "mark",
        "percentage",
    )
    list_editable = ("week_due", "mark", "percentage")
    list_filter = ("course_id",)
    search_fields = ("course_id__course_code", "assessment_method_name")


@admin.register(LearningResource)
class LearningResourceAdmin(BaseModelAdmin):
    list_display = ("course_id", "resource_title", "source_type", "resource_details")
    list_filter = ("source_type", "course_id")
    search_fields = ("course_id__course_code", "resource_title")


@admin.register(CoursePolicy)
class CoursePolicyAdmin(BaseModelAdmin):
    list_display = ("course_id", "course_policy_title", "description")
    list_filter = ("course_id",)
    search_fields = ("course_id__course_code", "course_policy_title")
