from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from app1.models import (
    AssessmentStrategy,
    Course as ProgramCourse,
    CourseOffering,
    Domain as ProgramDomain,
    GraduateAttribute,
    ProgramObjective,
    ProgramPILOs,
    StudyPlan,
    TeachingStrategy,
)
from core.admin import BaseModelAdmin

from .models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as RefDomain,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceObjective,
    ReferenceProgram,
)


def _program_course_queryset(program):
    """إرجاع مقررات الخطة الدراسية للبرنامج الأكاديمي المحدد فقط."""
    plan_ids = list(
        StudyPlan.objects.filter(academic_program_id=program).values_list("pk", flat=True)
    )
    if not plan_ids:
        return ProgramCourse.objects.none()
    course_ids = CourseOffering.objects.filter(study_plan_id__in=plan_ids).values_list(
        "course_id", flat=True
    )
    return ProgramCourse.objects.filter(pk__in=course_ids).distinct().order_by("course_code")


class _ProgramScopedAdminMixin(BaseModelAdmin):
    """حصر القوائم المنسدلة وعناصر الربط داخل لوحة التحكم بالبرنامج الأكاديمي لوثيقة التوصيف."""

    def _resolve_spec(self, request):
        resolver = getattr(request, "resolver_match", None)
        obj_id = resolver.kwargs.get("object_id") if resolver else None
        if obj_id:
            obj = self.get_object(request, obj_id)
            if obj:
                for attr in ("program_specification", "program_specification_id"):
                    val = getattr(obj, attr, None)
                    if isinstance(val, ProgramSpecification):
                        return val
        if ProgramSpecification.objects.count() == 1:
            return ProgramSpecification.objects.first()
        return None

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        spec = self._resolve_spec(request)
        if spec:
            program = spec.academic_program_id
            if db_field.name == "program_objective":
                kwargs["queryset"] = ProgramObjective.objects.filter(
                    academic_program_id=program
                ).order_by("order", "objective_id")
            elif db_field.name in ("program_pilo", "pilo"):
                kwargs["queryset"] = ProgramPILOs.objects.filter(
                    academic_program_id=program
                ).order_by("pilos_type", "plo_code")
            elif db_field.name == "graduate_attribute":
                kwargs["queryset"] = GraduateAttribute.objects.filter(
                    academic_program_id=program
                ).order_by("order", "attribute_code")
            elif db_field.name == "program_domain":
                kwargs["queryset"] = ProgramDomain.objects.filter(
                    academic_program_id=program
                ).order_by("order", "pk")
            elif db_field.name == "program_course":
                kwargs["queryset"] = _program_course_queryset(program)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        spec = self._resolve_spec(request)
        if spec:
            program = spec.academic_program_id
            if db_field.name == "reference_Objective_id":
                kwargs["queryset"] = ReferenceObjective.objects.filter(
                    reference_program_id__program_specification_id=spec
                ).select_related("reference_program_id")
            elif db_field.name == "learning_outcomes_linking_id":
                kwargs["queryset"] = LearningOutcomesLinkingMapping.objects.filter(
                    program_specification_id=spec
                ).order_by("pilos_type", "plo_code")
            elif db_field.name == "course_id":
                if self.model is LearningOutcomesLinkingMapping:
                    kwargs["queryset"] = LearningOutcomes.objects.filter(
                        reference_program_id__program_specification_id=spec
                    ).select_related("reference_program_id")
                elif self.model is CoursesLinking:
                    kwargs["queryset"] = RefCourse.objects.filter(
                        reference_program_id__program_specification_id=spec
                    ).select_related("reference_program_id")
            elif db_field.name == "pilos":
                kwargs["queryset"] = ProgramPILOs.objects.filter(
                    academic_program_id=program
                ).order_by("pilos_type", "plo_code")
            elif db_field.name == "teaching_strategies":
                kwargs["queryset"] = TeachingStrategy.objects.filter(
                    academic_program_id=program
                ).order_by("order", "pk")
            elif db_field.name == "assessment_strategies":
                kwargs["queryset"] = AssessmentStrategy.objects.filter(
                    academic_program_id=program
                ).order_by("order", "pk")
        return super().formfield_for_manytomany(db_field, request, **kwargs)


class ProjectAssessmentItemInline(admin.TabularInline):
    model = ProjectAssessmentItem
    extra = 0
    fields = ("display_order", "item_title", "marks_distribution")
    verbose_name = "بند تقييم مشروع التخرج"
    verbose_name_plural = "بنود تقييم مشروع التخرج (القسم 13)"


class ReferenceProgramInline(admin.TabularInline):
    model = ReferenceProgram
    extra = 0
    fields = (
        "reference_type",
        "university_name",
        "program_accrediting_body",
        "degree_type",
        "total_credit_hours",
        "study_duration",
    )
    verbose_name = "مرجعية أكاديمية"
    verbose_name_plural = "البرامج والهيئات المرجعية المرتبطة"


class ReferenceObjectiveInline(admin.TabularInline):
    model = ReferenceObjective
    extra = 0
    fields = ("objective_order", "objective_text")
    verbose_name = "هدف مرجعي"
    verbose_name_plural = "الأهداف المرجعية لهذه الجهة"


class LearningOutcomesInline(admin.TabularInline):
    model = LearningOutcomes
    extra = 0
    fields = ("outcome_code", "pilos_type", "outcome_text")
    verbose_name = "مخرج مرجعي"
    verbose_name_plural = "مخرجات التعلم المرجعية لهذه الجهة"


class ReferenceCourseInline(admin.TabularInline):
    model = RefCourse
    extra = 0
    fields = (
        "course_name",
        "courses_types",
        "theory_hours",
        "practical_hours",
        "training_hours",
    )
    verbose_name = "مقرر مرجعي"
    verbose_name_plural = "المقررات المكافئة في هذه الجامعة"


@admin.register(ProgramSpecification)
class ProgramSpecificationAdmin(BaseModelAdmin):
    list_display = (
        "academic_program_id",
        "version_number",
        "academic_year",
        "degree_type",
        "study_duration",
        "status",
        "is_active",
        "workspace_button",
        "print_spec_button",
        "print_annexes_button",
    )
    list_filter = ("status", "is_active", "degree_type", "study_system")
    search_fields = (
        "academic_program_id__program_name",
        "academic_program_id__program_code",
        "version_number",
        "academic_year",
    )
    filter_horizontal = ("preparation_team",)
    inlines = [ProjectAssessmentItemInline, ReferenceProgramInline]
    fieldsets = (
        (
            "الهوية والحالة والاعتماد",
            {
                "fields": (
                    "academic_program_id",
                    "version_number",
                    "academic_year",
                    "status",
                    "is_active",
                    "review_notes",
                    "last_approval_date",
                )
            },
        ),
        (
            "البيانات العامة ونظام الدراسة",
            {
                "fields": (
                    "degree_type",
                    "program_type",
                    "study_system",
                    "attendance_system",
                    "duration_semesters",
                    "study_duration",
                    "language_of_instruction",
                    "beginning_of_study_year",
                    "responsible_unit",
                    "place_implementation",
                    "participators",
                )
            },
        ),
        (
            "المحتوى الأكاديمي ومتطلبات البرنامج",
            {
                "fields": (
                    "introduction",
                    "mission",
                    "promising_jobs",
                    "admission_qualifications",
                    "graduation_requirements",
                    "training_assessment",
                    "specification_text",
                )
            },
        ),
        (
            "فريق إعداد ومراجعة التوصيف",
            {"fields": ("prepared_by", "preparation_team")},
        ),
    )

    @admin.display(description="لوحة الموائمة")
    def workspace_button(self, obj):
        url = reverse("program_workspace", args=[obj.pk])
        return format_html(
            '<a class="button" style="background:#0f766e;color:#fff;padding:4px 10px;border-radius:5px;text-decoration:none;font-weight:bold;" href="{}">🛠️ إدارة الموائمات</a>',
            url,
        )

    @admin.display(description="وثيقة التوصيف")
    def print_spec_button(self, obj):
        url = reverse("print_program_specification", args=[obj.pk])
        return format_html(
            '<a class="button" style="background:#1e3a8a;color:#fff;padding:4px 10px;border-radius:5px;text-decoration:none;font-weight:bold;" href="{}" target="_blank">📄 طباعة التوصيف</a>',
            url,
        )

    @admin.display(description="الملاحق (1-19)")
    def print_annexes_button(self, obj):
        url = reverse("print_program_annexes", args=[obj.pk]) + "?annex=all"
        return format_html(
            '<a class="button" style="background:#b45309;color:#fff;padding:4px 10px;border-radius:5px;text-decoration:none;font-weight:bold;" href="{}" target="_blank">📚 الملاحق</a>',
            url,
        )


@admin.register(ProjectAssessmentItem)
class ProjectAssessmentItemAdmin(BaseModelAdmin):
    list_display = ("program_specification", "display_order", "item_title", "marks_distribution")
    list_filter = ("program_specification",)
    search_fields = ("item_title",)


@admin.register(ReferenceProgram)
class ReferenceProgramAdmin(BaseModelAdmin):
    list_display = (
        "__str__",
        "program_specification_id",
        "reference_type",
        "degree_type",
        "total_credit_hours",
        "study_duration",
        "country",
    )
    list_filter = ("program_specification_id", "reference_type", "degree_type")
    search_fields = (
        "university_name",
        "program_accrediting_body",
        "faculty",
        "department",
        "country",
    )
    inlines = [ReferenceObjectiveInline, LearningOutcomesInline, ReferenceCourseInline]
    fieldsets = (
        (
            "بيانات الجهة / الجامعة المرجعية",
            {
                "fields": (
                    "program_specification_id",
                    "reference_type",
                    "degree_type",
                    "university_name",
                    "program_accrediting_body",
                    "faculty",
                    "department",
                    "country",
                    "url",
                )
            },
        ),
        (
            "مقارنة الساعات والنظام ونقاط الاستفادة",
            {
                "fields": (
                    "total_credit_hours",
                    "study_duration",
                    "study_system",
                    "program_takeaways",
                )
            },
        ),
    )


@admin.register(ReferenceObjective)
class ReferenceObjectiveAdmin(BaseModelAdmin):
    list_display = ("objective_order", "reference_program_id", "short_text")
    list_filter = ("reference_program_id__program_specification_id", "reference_program_id")
    search_fields = ("objective_text", "reference_program_id__university_name")

    @admin.display(description="نص الهدف المرجعي")
    def short_text(self, obj):
        return (obj.objective_text or "")[:80]


@admin.register(LearningOutcomes)
class LearningOutcomesAdmin(BaseModelAdmin):
    list_display = ("outcome_code", "pilos_type", "reference_program_id", "short_text")
    list_filter = (
        "reference_program_id__program_specification_id",
        "reference_program_id__reference_type",
        "reference_program_id",
        "pilos_type",
    )
    search_fields = (
        "outcome_code",
        "outcome_text",
        "reference_program_id__university_name",
        "reference_program_id__program_accrediting_body",
    )

    @admin.display(description="نص المخرج المرجعي")
    def short_text(self, obj):
        return (obj.outcome_text or "")[:80]


@admin.register(ObjectivesLinkingMapping)
class ObjectivesLinkingMappingAdmin(_ProgramScopedAdminMixin):
    list_display = (
        "objective_code",
        "program_specification_id",
        "program_objective",
        "short_text",
    )
    list_filter = ("program_specification_id",)
    search_fields = ("objective_code", "final_objective_version")
    filter_horizontal = ("reference_Objective_id", "learning_outcomes_linking_id")
    fieldsets = (
        (
            "هدف البرنامج التابع له المواءمة",
            {
                "fields": (
                    "program_specification_id",
                    "program_objective",
                    "objective_code",
                    "final_objective_version",
                )
            },
        ),
        (
            "الربط مع الأهداف المرجعية والمخرجات",
            {
                "fields": (
                    "reference_Objective_id",
                    "learning_outcomes_linking_id",
                )
            },
        ),
    )

    @admin.display(description="صياغة الهدف")
    def short_text(self, obj):
        return (obj.final_objective_version or "")[:80]


@admin.register(LearningOutcomesLinkingMapping)
class LearningOutcomesLinkingMappingAdmin(_ProgramScopedAdminMixin):
    list_display = (
        "plo_code",
        "pilos_type",
        "program_specification_id",
        "program_pilo",
        "short_text",
    )
    list_filter = ("program_specification_id", "pilos_type")
    search_fields = ("plo_code", "final_version")
    filter_horizontal = ("course_id",)
    fieldsets = (
        (
            "مخرج التعلم في البرنامج",
            {
                "fields": (
                    "program_specification_id",
                    "program_pilo",
                    "plo_code",
                    "pilos_type",
                    "final_version",
                )
            },
        ),
        (
            "الربط مع المخرجات المرجعية (Universities / NARS / ABET)",
            {"fields": ("course_id",)},
        ),
    )

    @admin.display(description="صياغة المخرج")
    def short_text(self, obj):
        return (obj.final_version or "")[:80]


@admin.register(PILOStrategyAlignment)
class PILOStrategyAlignmentAdmin(_ProgramScopedAdminMixin):
    list_display = ("program_specification", "pilo", "teaching_count", "assessment_count")
    list_filter = ("program_specification", "pilo__pilos_type")
    search_fields = ("pilo__plo_code", "pilo__pilos_text")
    filter_horizontal = ("teaching_strategies", "assessment_strategies")
    fieldsets = (
        ("مخرج التعلم والتوصيف", {"fields": ("program_specification", "pilo")}),
        ("استراتيجيات التدريس والتقييم المرتبطة", {"fields": ("teaching_strategies", "assessment_strategies")}),
    )

    @admin.display(description="عدد استراتيجيات التدريس")
    def teaching_count(self, obj):
        return obj.teaching_strategies.count()

    @admin.display(description="عدد استراتيجيات التقييم")
    def assessment_count(self, obj):
        return obj.assessment_strategies.count()


@admin.register(GraduateSpecification)
class GraduateSpecificationAdmin(_ProgramScopedAdminMixin):
    list_display = ("title", "program_specification_id", "graduate_attribute")
    list_filter = ("program_specification_id",)
    search_fields = ("title", "description")
    filter_horizontal = ("pilos", "learning_outcomes_linking_id")
    fieldsets = (
        (
            "سمة ومواصفة الخريج",
            {
                "fields": (
                    "program_specification_id",
                    "graduate_attribute",
                    "title",
                    "description",
                )
            },
        ),
        (
            "مواءمة مخرجات التعلم",
            {"fields": ("pilos", "learning_outcomes_linking_id")},
        ),
    )


@admin.register(RefCourse)
class RefCourseAdmin(BaseModelAdmin):
    list_display = (
        "course_name",
        "reference_program_id",
        "courses_types",
        "theory_hours",
        "practical_hours",
        "training_hours",
    )
    list_filter = (
        "reference_program_id__program_specification_id",
        "reference_program_id",
        "courses_types",
    )
    search_fields = ("course_name", "reference_program_id__university_name")


@admin.register(RefDomain)
class RefDomainAdmin(BaseModelAdmin):
    list_display = ("domain_name",)
    search_fields = ("domain_name",)


@admin.register(CoursesLinking)
class CoursesLinkingAdmin(_ProgramScopedAdminMixin):
    list_display = (
        "course_code",
        "final_course_name",
        "program_specification_id",
        "program_course",
        "program_domain",
    )
    list_filter = ("program_specification_id", "program_domain")
    search_fields = ("course_code", "final_course_name", "program_course__course_code")
    filter_horizontal = ("course_id",)
    fieldsets = (
        (
            "مقرر البرنامج ومجال المعرفة",
            {
                "fields": (
                    "program_specification_id",
                    "program_course",
                    "program_domain",
                    "domain_id",
                    "course_code",
                    "final_course_name",
                )
            },
        ),
        (
            "المقررات المكافئة في الجامعات المرجعية",
            {"fields": ("course_id",)},
        ),
    )


@admin.register(MappingPILOsWithCourse)
class MappingPILOsWithCourseAdmin(BaseModelAdmin):
    list_display = (
        "course",
        "pilo",
        "level",
        "learning_outcomes_linking_id",
        "courses_linking_id",
    )
    list_editable = ("level",)
    list_filter = ("level", "pilo__academic_program_id", "pilo__pilos_type")
    search_fields = (
        "course__course_code",
        "course__arabic_name",
        "course__english_name",
        "pilo__plo_code",
        "pilo__pilos_text",
    )
    autocomplete_fields = ("course", "pilo")
