from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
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


def _format_cilo_codes(cilos_qs) -> str:
    codes = sorted(
        c.learning_outcome_code for c in cilos_qs if getattr(c, "learning_outcome_code", None)
    )
    return ", ".join(codes) if codes else "—"


def _resolve_course_id(form) -> int | None:
    if form.instance and form.instance.pk and getattr(form.instance, "course_id_id", None):
        return form.instance.course_id_id
    raw = form.data.get("course_id") or form.initial.get("course_id")
    if raw:
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None
    return None


def _validate_same_course(course, items, field_label: str):
    if not course or not items:
        return
    mismatched = [str(obj) for obj in items if getattr(obj, "course_id_id", None) != course.pk]
    if mismatched:
        raise forms.ValidationError(
            f"لا يمكن ربط ({field_label}) من مقرر مختلف عن المقرر ({course.course_code}): "
            + "، ".join(mismatched)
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
    fields = (
        "topic_order",
        "topic_units",
        "number_of_weeks",
        "contact_hours",
        "aligned_cilos_display",
    )
    readonly_fields = ("aligned_cilos_display",)
    verbose_name = "موضوع نظري"
    verbose_name_plural = "2) المواضيع النظرية الأسبوعية"

    @admin.display(description="المخرجات المرتبطة (CILOs)")
    def aligned_cilos_display(self, obj):
        if not obj or not obj.pk:
            return "—"
        return _format_cilo_codes(obj.theoretical_topic_mapping_course_outcomes.all())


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
    show_change_link = True
    fields = (
        "assessment_method_name",
        "week_due",
        "week_due_label",
        "mark",
        "percentage",
        "aligned_cilos_display",
    )
    readonly_fields = ("aligned_cilos_display",)
    verbose_name = "نشاط تقييم"
    verbose_name_plural = "4) أنشطة وأساليب التقييم وتوزيع الدرجات (مجموع 100 درجة)"

    @admin.display(description="المخرجات المقاسة (CILOs)")
    def aligned_cilos_display(self, obj):
        if not obj or not obj.pk:
            return "—"
        return _format_cilo_codes(obj.activities_assessment_mapping.all())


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
        "prepared_by_column",
        "status",
        "is_active",
        "print_and_export_buttons",
    )
    list_filter = ("status", "is_active", "academic_year")
    search_fields = (
        "course_id__course_code",
        "course_id__english_name",
        "course_id__arabic_name",
        "instructor__full_name",
        "prepared_by_name",
        "reviewed_by_name",
    )
    autocomplete_fields = ("course_id",)
    fieldsets = (
        (
            "البيانات الأساسية والإصدار وحالة الاعتماد",
            {
                "fields": (
                    "course_id",
                    ("version_number", "academic_year"),
                    ("status", "is_active"),
                    "review_notes",
                )
            },
        ),
        (
            "بيانات الإعداد والمراجعة والتدريس",
            {
                "fields": (
                    ("instructor", "prepared_by_name"),
                    ("reviewed_by", "reviewed_by_name"),
                    "approved_by_bodies",
                    ("language_of_teaching", "teaching_location"),
                )
            },
        ),
        (
            "وصف المقرر وأهدافه",
            {
                "fields": ("general_description", "course_aims"),
            },
        ),
        (
            "بيانات التدقيق",
            {
                "fields": ("order", "created", "updated"),
                "classes": ("collapse",),
            },
        ),
    )
    inlines = [
        CourseOutcomesInline,
        TheoreticalTopicInline,
        PracticalTaskInline,
        ActivitiesAssessmentInline,
        LearningResourceInline,
        CoursePolicyInline,
    ]
    actions = ("action_validate_course_spec", "action_mark_approved")

    @admin.display(description="إعداد / أستاذ المقرر")
    def prepared_by_column(self, obj):
        return obj.prepared_by_display or "—"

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
            '<a class="button" href="{}?mode=spec&lang=ar" target="_blank">التوصيف (عربي)</a> '
            '<a class="button" href="{}?mode=spec&lang=en" target="_blank">Spec (EN)</a> '
            '<a class="button" href="{}?mode=plan&lang=en" target="_blank">Syllabus</a> '
            '<a class="button" href="{}?mode=all&lang=en&format=pdf" target="_blank">PDF</a> '
            '<a class="button" href="{}">Word</a> '
            '<a class="button" href="{}" target="_blank">القياس</a>',
            base_url,
            base_url,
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


class CourseOutcomesAdminForm(forms.ModelForm):
    class Meta:
        model = CourseOutcomes
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        course_id = _resolve_course_id(self)
        if course_id:
            for fname, qs in (
                ("theoretical_topic_id", TheoreticalTopic.objects.filter(course_id_id=course_id).order_by("topic_order")),
                ("activities_assessment_id", ActivitiesAndAssessmentMethod.objects.filter(course_id_id=course_id).order_by("order", "week_due")),
                ("practical_task_id", PracticalTask.objects.filter(course_id_id=course_id).order_by("task_order")),
                ("course_specification", CourseSpecification.objects.filter(course_id_id=course_id)),
            ):
                if fname in self.fields:
                    self.fields[fname].queryset = qs

    def clean(self):
        cleaned = super().clean()
        course = cleaned.get("course_id")
        if course:
            _validate_same_course(course, cleaned.get("theoretical_topic_id"), "المواضيع النظرية")
            _validate_same_course(course, cleaned.get("activities_assessment_id"), "طرق التقييم")
            _validate_same_course(course, cleaned.get("practical_task_id"), "المهام العملية")
            spec = cleaned.get("course_specification")
            if spec and spec.course_id_id != course.pk:
                raise forms.ValidationError("وثيقة توصيف المقرر المختارة لا تتبع نفس المقرر.")
        return cleaned


@admin.register(CourseOutcomes)
class CourseOutcomesAdmin(BaseModelAdmin):
    form = CourseOutcomesAdminForm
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


class BaseCiloAlignmentAdminForm(forms.ModelForm):
    """نموذج مشترك لإدارة موائمة العنصر (موضوع نظري أو طريقة تقييم) مع مخرجات تعلم المقرر."""

    cilo_related_name: str = ""

    course_outcomes = forms.ModelMultipleChoiceField(
        queryset=CourseOutcomes.objects.none(),
        required=False,
        label="مخرجات تعلم المقرر (CILOs)",
        widget=FilteredSelectMultiple("مخرجات تعلم المقرر (CILOs)", is_stacked=False),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        course_id = _resolve_course_id(self)
        cilo_qs = CourseOutcomes.objects.select_related("course_id").order_by(
            "course_id__course_code", "cilo_domain", "order", "learning_outcome_code"
        )
        if course_id:
            cilo_qs = cilo_qs.filter(course_id_id=course_id)
            if "course_specification" in self.fields:
                self.fields["course_specification"].queryset = CourseSpecification.objects.filter(
                    course_id_id=course_id
                )
        self.fields["course_outcomes"].queryset = cilo_qs
        if self.instance and self.instance.pk and self.cilo_related_name:
            self.fields["course_outcomes"].initial = getattr(
                self.instance, self.cilo_related_name
            ).values_list("pk", flat=True)

    def clean(self):
        cleaned = super().clean()
        course = cleaned.get("course_id")
        if course:
            _validate_same_course(course, cleaned.get("course_outcomes"), "مخرجات تعلم المقرر")
            spec = cleaned.get("course_specification")
            if spec and spec.course_id_id != course.pk:
                raise forms.ValidationError("وثيقة توصيف المقرر المختارة لا تتبع نفس المقرر.")
        return cleaned


class TheoreticalTopicAdminForm(BaseCiloAlignmentAdminForm):
    cilo_related_name = "theoretical_topic_mapping_course_outcomes"

    class Meta:
        model = TheoreticalTopic
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["course_outcomes"].label = "موائمة مخرجات تعلم المقرر مع الموضوع (CILOs)"
        self.fields["course_outcomes"].help_text = (
            "اختر مخرجات التعلم التي يغطيها هذا الموضوع (تُستخدم في حساب جدول مواصفات الاختبار بـ APP4)."
        )


class ActivitiesAndAssessmentMethodAdminForm(BaseCiloAlignmentAdminForm):
    cilo_related_name = "activities_assessment_mapping"

    class Meta:
        model = ActivitiesAndAssessmentMethod
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["course_outcomes"].label = "مخرجات تعلم المقرر مع طريقة التقييم (CILOs)"
        self.fields["course_outcomes"].help_text = (
            "اختر مخرجات تعلم المقرر التي يقيسها هذا النشاط (تُحدد تلقائياً أعمدة ورقة مواصفات الاختبار في APP4)."
        )
        if not (self.instance and self.instance.pk) and "order" in self.fields:
            self.initial["order"] = None
            self.fields["order"].initial = None
            self.fields["order"].widget.attrs.setdefault("placeholder", "اتركه فارغاً للتسلسل التلقائي")


class SubTopicInline(admin.TabularInline):
    model = SubTopic
    extra = 1
    fields = ("sub_title", "sub_text")
    verbose_name = "موضوع فرعي"
    verbose_name_plural = "المواضيع الفرعية التفصيلية"


@admin.register(TheoreticalTopic)
class TheoreticalTopicAdmin(BaseModelAdmin):
    form = TheoreticalTopicAdminForm
    inlines = [SubTopicInline]
    list_display = (
        "course_id",
        "topic_order",
        "topic_units",
        "number_of_weeks",
        "contact_hours",
        "aligned_cilos_display",
    )
    list_filter = ("course_id",)
    search_fields = ("course_id__course_code", "topic_units")

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .prefetch_related("theoretical_topic_mapping_course_outcomes")
        )

    @admin.display(description="المخرجات المرتبطة (CILOs)")
    def aligned_cilos_display(self, obj):
        return _format_cilo_codes(obj.theoretical_topic_mapping_course_outcomes.all())

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "course_outcomes" in form.cleaned_data:
            obj.theoretical_topic_mapping_course_outcomes.set(
                form.cleaned_data["course_outcomes"]
            )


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
    form = ActivitiesAndAssessmentMethodAdminForm
    autocomplete_fields = ("course_id",)
    list_display = (
        "course_id",
        "assessment_method_name",
        "week_due",
        "mark",
        "percentage",
        "aligned_cilos_display",
    )
    list_editable = ("week_due", "mark", "percentage")
    list_filter = ("course_id",)
    search_fields = ("course_id__course_code", "course_id__arabic_name", "assessment_method_name")

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("activities_assessment_mapping")

    @admin.display(description="المخرجات المقاسة (CILOs)")
    def aligned_cilos_display(self, obj):
        return _format_cilo_codes(obj.activities_assessment_mapping.all())

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if "course_outcomes" in form.cleaned_data:
            obj.activities_assessment_mapping.set(form.cleaned_data["course_outcomes"])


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
