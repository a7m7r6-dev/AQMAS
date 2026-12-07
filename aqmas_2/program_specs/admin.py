"""
لوحة إدارة Django Admin لتطبيق program_specs — معزولة 100% عن academic_structure.
لا تستورد ولا تعدّل أي جداول بيانات من academic_structure، وتعتمد الإصدارات داخل program_specs فقط.
"""

from urllib.parse import parse_qs

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.urls import reverse
from django.utils.html import format_html

from core.admin import BaseModelAdmin
from core.services import (
    approve_and_promote_program_specification,
    audit_program_validation_gates,
    validate_program_specification,
)
from program_specs.services.alignment_helpers import normalize_coverage_code

from .models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as SpecDomain,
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
    ReviewerNote,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)


def _extract_spec_id_from_request(request) -> int | None:
    if not request:
        return None
    for source in (request.POST, request.GET):
        for key in (
            "program_specification_id",
            "program_specification",
            "program_specification_id__id__exact",
            "program_specification__id__exact",
        ):
            val = source.get(key)
            if val and str(val).isdigit():
                return int(val)
    changelist_filters = request.GET.get("_changelist_filters", "")
    if changelist_filters:
        parsed = parse_qs(changelist_filters)
        for key in (
            "program_specification_id__id__exact",
            "program_specification__id__exact",
            "program_specification_id",
            "program_specification",
        ):
            vals = parsed.get(key)
            if vals and str(vals[0]).isdigit():
                return int(vals[0])
    return None


def _ref_short_title(ref: ReferenceProgram | None) -> str:
    if not ref:
        return "مرجع"
    return ref.university_name or ref.program_accrediting_body or f"مرجع #{ref.pk}"


class _RefObjectiveChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj: ReferenceObjective) -> str:
        ref_title = _ref_short_title(obj.reference_program_id)
        snippet = (obj.objective_text or "").strip()
        if len(snippet) > 95:
            snippet = snippet[:95] + "..."
        return f"[{ref_title}] — (هدف {obj.objective_order}) {snippet}"


class _RefOutcomeChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj: LearningOutcomes) -> str:
        ref_title = _ref_short_title(obj.reference_program_id)
        code = obj.outcome_code or obj.pilos_type or "—"
        snippet = (obj.outcome_text or "").strip()
        if len(snippet) > 90:
            snippet = snippet[:90] + "..."
        return f"[{ref_title}] — ({code}) {snippet}"


class _RefCourseChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj: RefCourse) -> str:
        ref_title = _ref_short_title(obj.reference_program_id)
        total_h = (obj.theory_hours or 0) + (obj.practical_hours or 0) + (obj.training_hours or 0)
        return f"[{ref_title}] — {obj.course_name} ({total_h} ساعة | {obj.get_courses_types_display()})"


class _SpecScopedAdminMixin(BaseModelAdmin):
    spec_fk_field = "program_specification_id"

    def _resolve_spec(self, request, obj=None) -> ProgramSpecification | None:
        if isinstance(obj, ProgramSpecification):
            return obj
        if obj is not None:
            for attr in ("program_specification", "program_specification_id"):
                val = getattr(obj, attr, None)
                if isinstance(val, ProgramSpecification):
                    return val
        resolver = getattr(request, "resolver_match", None)
        obj_id = resolver.kwargs.get("object_id") if resolver else None
        if obj_id:
            found_obj = self.get_object(request, obj_id)
            if isinstance(found_obj, ProgramSpecification):
                return found_obj
            if found_obj is not None:
                for attr in ("program_specification", "program_specification_id"):
                    val = getattr(found_obj, attr, None)
                    if isinstance(val, ProgramSpecification):
                        return val
        req_spec_id = _extract_spec_id_from_request(request)
        if req_spec_id:
            return ProgramSpecification.objects.filter(pk=req_spec_id).first()
        if ProgramSpecification.objects.count() == 1:
            return ProgramSpecification.objects.first()
        return None

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        spec_id = _extract_spec_id_from_request(request)
        if spec_id and self.spec_fk_field and self.spec_fk_field not in initial:
            initial[self.spec_fk_field] = spec_id
        return initial

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        spec = self._resolve_spec(request)
        if spec:
            if db_field.name == "domain_id":
                kwargs["queryset"] = SpecDomain.objects.filter(
                    program_specification=spec
                ).order_by("order", "theme_code")
            elif db_field.name in ("learning_outcomes_linking_id", "pilo_linking"):
                kwargs["queryset"] = LearningOutcomesLinkingMapping.objects.filter(
                    program_specification_id=spec
                ).order_by("pilos_type", "plo_code")
            elif db_field.name in ("courses_linking_id", "parent_elective_course", "pre_request", "course_request"):
                kwargs["queryset"] = CoursesLinking.objects.filter(
                    program_specification_id=spec
                ).order_by("level_number", "semester_number", "course_code")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        spec = self._resolve_spec(request)
        if spec:
            if db_field.name == "reference_Objective_id":
                kwargs["queryset"] = ReferenceObjective.objects.filter(
                    reference_program_id__program_specification_id=spec
                ).select_related("reference_program_id")
                kwargs["form_class"] = _RefObjectiveChoiceField
            elif db_field.name == "learning_outcomes_linking_id":
                kwargs["queryset"] = LearningOutcomesLinkingMapping.objects.filter(
                    program_specification_id=spec
                ).order_by("pilos_type", "plo_code")
            elif db_field.name == "course_id":
                if self.model is LearningOutcomesLinkingMapping:
                    kwargs["queryset"] = LearningOutcomes.objects.filter(
                        reference_program_id__program_specification_id=spec
                    ).select_related("reference_program_id")
                    kwargs["form_class"] = _RefOutcomeChoiceField
                elif self.model is CoursesLinking:
                    kwargs["queryset"] = RefCourse.objects.filter(
                        reference_program_id__program_specification_id=spec
                    ).select_related("reference_program_id")
                    kwargs["form_class"] = _RefCourseChoiceField
            elif db_field.name == "spec_teaching_strategies":
                kwargs["queryset"] = SpecTeachingStrategy.objects.filter(
                    program_specification=spec
                ).order_by("order", "pk")
            elif db_field.name == "spec_assessment_strategies":
                kwargs["queryset"] = SpecAssessmentStrategy.objects.filter(
                    program_specification=spec
                ).order_by("order", "pk")
        return super().formfield_for_manytomany(db_field, request, **kwargs)


# ==============================================================================
# الجداول المضمنة (Inlines) داخل ProgramSpecification و ReferenceProgram
# ==============================================================================


class ProjectAssessmentItemInline(admin.TabularInline):
    model = ProjectAssessmentItem
    extra = 0
    fields = ("display_order", "item_title", "marks_distribution")


class SpecDomainInline(admin.TabularInline):
    model = SpecDomain
    extra = 0
    fields = ("theme_code", "domain_name", "order")


class SpecTeachingStrategyInline(admin.TabularInline):
    model = SpecTeachingStrategy
    extra = 0
    fields = ("order", "strategy_name", "description")


class SpecAssessmentStrategyInline(admin.TabularInline):
    model = SpecAssessmentStrategy
    extra = 0
    fields = ("order", "strategy_name", "description")


class ReferenceProgramInline(admin.TabularInline):
    model = ReferenceProgram
    extra = 0
    show_change_link = True
    fields = ("reference_type", "university_name", "program_name", "country", "program_accrediting_body", "url")


class ReferenceObjectiveInline(admin.TabularInline):
    model = ReferenceObjective
    extra = 1
    fields = ("objective_order", "objective_text")


class LearningOutcomesInline(admin.TabularInline):
    model = LearningOutcomes
    extra = 1
    fields = ("outcome_code", "pilos_type", "outcome_text")


class ReferenceCourseInline(admin.TabularInline):
    model = RefCourse
    extra = 1
    fields = ("course_name", "courses_types", "theory_hours", "practical_hours", "training_hours")


class ObjectivesLinkingInline(admin.TabularInline):
    model = ObjectivesLinkingMapping
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("objective_code", "final_objective_version")


class LearningOutcomesLinkingInline(admin.TabularInline):
    model = LearningOutcomesLinkingMapping
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("plo_code", "pilos_type", "final_version")


class GraduateSpecificationInline(admin.TabularInline):
    model = GraduateSpecification
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("attribute_code", "title", "description")


class CoursesLinkingInline(admin.TabularInline):
    model = CoursesLinking
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("course_code", "final_course_name", "domain_id", "level_number", "semester_number", "credit_hours")


class CourseLinkingCurriculumInline(admin.TabularInline):
    model = MappingPILOsWithCourse
    fk_name = "courses_linking_id"
    extra = 1
    fields = ("learning_outcomes_linking_id", "level")


# ==============================================================================
# تسجيل جميع نماذج program_specs في Django Admin
# ==============================================================================


@admin.register(ProgramSpecification)
class ProgramSpecificationAdmin(BaseModelAdmin):
    list_display = (
        "academic_program_id",
        "version_number",
        "academic_year",
        "status",
        "is_active",
        "computed_credits_badge",
        "gates_summary_badge",
        "portal_links",
    )
    list_filter = ("status", "is_active", "degree_type", "study_system", "academic_program_id")
    search_fields = ("academic_program_id__program_name", "academic_program_id__program_code", "mission")
    filter_horizontal = ("preparation_team",)
    inlines = [
        ProjectAssessmentItemInline,
        SpecDomainInline,
        SpecTeachingStrategyInline,
        SpecAssessmentStrategyInline,
        ReferenceProgramInline,
        ObjectivesLinkingInline,
        LearningOutcomesLinkingInline,
        GraduateSpecificationInline,
        CoursesLinkingInline,
    ]
    actions = ["action_approve_versions"]

    @admin.display(description="الساعات المعتمدة")
    def computed_credits_badge(self, obj):
        return f"{obj.compute_total_credit_hours():g} س.م"

    @admin.display(description="بوابات الجودة")
    def gates_summary_badge(self, obj):
        audit = audit_program_validation_gates(obj)
        s = audit["summary"]
        color = "#15803d" if s["is_all_passed"] else "#b45309"
        return format_html(
            '<strong style="color:{};">{}/{} ({}%)</strong>',
            color,
            s["passed_count"],
            s["total_gates"],
            s["completion_percent"],
        )

    @admin.display(description="المعالج والمراجعة والاعتماد")
    def portal_links(self, obj):
        wiz = reverse("program_specs:wizard_step", args=[obj.pk, 1])
        rev = reverse("program_specs:reviewer_spec_detail", args=[obj.pk])
        qa = reverse("program_specs:qa_spec_detail", args=[obj.pk])
        caqa = reverse("program_specs:spec_caqa_ar", args=[obj.pk])
        return format_html(
            '<a class="button" href="{}">المعالج</a> '
            '<a class="button" href="{}">المراجع</a> '
            '<a class="button" href="{}">ضابط الجودة</a> '
            '<a class="button" target="_blank" href="{}">CAQA</a>',
            wiz,
            rev,
            qa,
            caqa,
        )

    @admin.action(description="اعتماد الإصدارات المحددة وترحيل بياناتها تلقائياً إلى academic_structure")
    def action_approve_versions(self, request, queryset):
        ok_cnt = 0
        for spec in queryset:
            errs = validate_program_specification(spec)
            if errs:
                self.message_user(
                    request,
                    f"تعذر اعتماد ({spec}): {' ؛ '.join(errs[:2])}",
                    level=messages.ERROR,
                )
            else:
                approve_and_promote_program_specification(spec, actor_user=request.user)
                ok_cnt += 1
        if ok_cnt:
            self.message_user(
                request,
                f"تم اعتماد ({ok_cnt}) إصدار وترحيل بياناته تلقائياً إلى academic_structure بنجاح.",
                level=messages.SUCCESS,
            )


@admin.register(ProjectAssessmentItem)
class ProjectAssessmentItemAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "display_order", "item_title", "marks_distribution")
    list_filter = ("program_specification",)


@admin.register(SpecTeachingStrategy)
class SpecTeachingStrategyAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "order", "strategy_name")
    list_filter = ("program_specification",)
    search_fields = ("strategy_name", "description")


@admin.register(SpecAssessmentStrategy)
class SpecAssessmentStrategyAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "order", "strategy_name")
    list_filter = ("program_specification",)
    search_fields = ("strategy_name", "description")


@admin.register(SpecProgramPolicy)
class SpecProgramPolicyAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "order", "policy_title")
    list_filter = ("program_specification",)
    search_fields = ("policy_title", "policy_text")


@admin.register(SpecGradingScale)
class SpecGradingScaleAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "grade_ar", "grade_en", "min_score", "max_score", "is_passing")
    list_filter = ("program_specification", "is_passing")


@admin.register(SpecFacilityRequired)
class SpecFacilityRequiredAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "facility_type", "facility_name")
    list_filter = ("program_specification", "facility_type")


@admin.register(SpecProgramAssessment)
class SpecProgramAssessmentAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "assessment_type", "sample")
    list_filter = ("program_specification", "assessment_type")


@admin.register(ReferenceProgram)
class ReferenceProgramAdmin(_SpecScopedAdminMixin):
    list_display = (
        "university_name",
        "program_name",
        "reference_type",
        "country",
        "program_accrediting_body",
        "total_credit_hours",
        "program_specification_id",
    )
    list_filter = ("reference_type", "degree_type", "program_specification_id")
    search_fields = ("university_name", "program_name", "program_accrediting_body", "country")
    inlines = [ReferenceObjectiveInline, LearningOutcomesInline, ReferenceCourseInline]


@admin.register(ReferenceObjective)
class ReferenceObjectiveAdmin(BaseModelAdmin):
    list_display = ("reference_program_id", "objective_order", "objective_text")
    list_filter = ("reference_program_id",)
    search_fields = ("objective_text",)


@admin.register(LearningOutcomes)
class LearningOutcomesAdmin(BaseModelAdmin):
    list_display = ("reference_program_id", "outcome_code", "pilos_type", "outcome_text")
    list_filter = ("pilos_type", "reference_program_id")
    search_fields = ("outcome_code", "outcome_text")


@admin.register(RefCourse)
class RefCourseAdmin(BaseModelAdmin):
    list_display = ("reference_program_id", "course_name", "courses_types", "theory_hours", "practical_hours")
    list_filter = ("courses_types", "reference_program_id")
    search_fields = ("course_name",)


@admin.register(SpecDomain)
class SpecDomainAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "theme_code", "domain_name", "order")
    list_filter = ("program_specification",)
    search_fields = ("domain_name",)


@admin.register(ObjectivesLinkingMapping)
class ObjectivesLinkingMappingAdmin(_SpecScopedAdminMixin):
    list_display = ("objective_code", "final_objective_version", "program_specification_id")
    list_filter = ("program_specification_id",)
    search_fields = ("objective_code", "final_objective_version")
    exclude = ("program_objective", "created_by", "updated_by")
    filter_horizontal = ("reference_Objective_id", "learning_outcomes_linking_id")


@admin.register(LearningOutcomesLinkingMapping)
class LearningOutcomesLinkingMappingAdmin(_SpecScopedAdminMixin):
    list_display = ("plo_code", "pilos_type", "final_version", "program_specification_id")
    list_filter = ("program_specification_id", "pilos_type")
    search_fields = ("plo_code", "final_version")
    exclude = ("program_pilo", "created_by", "updated_by")
    filter_horizontal = ("course_id",)


@admin.register(PILOStrategyAlignment)
class PILOStrategyAlignmentAdmin(_SpecScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = ("program_specification", "pilo_linking")
    list_filter = ("program_specification",)
    exclude = ("pilo", "teaching_strategies", "assessment_strategies", "created_by", "updated_by")
    filter_horizontal = ("spec_teaching_strategies", "spec_assessment_strategies")


@admin.register(GraduateSpecification)
class GraduateSpecificationAdmin(_SpecScopedAdminMixin):
    list_display = ("attribute_code", "title", "program_specification_id")
    list_filter = ("program_specification_id",)
    search_fields = ("attribute_code", "title", "description")
    exclude = ("graduate_attribute", "pilos", "created_by", "updated_by")
    filter_horizontal = ("learning_outcomes_linking_id",)


@admin.register(CoursesLinking)
class CoursesLinkingAdmin(_SpecScopedAdminMixin):
    list_display = (
        "course_code",
        "final_course_name",
        "domain_id",
        "level_number",
        "semester_number",
        "credit_hours",
        "elective_mode",
        "program_specification_id",
    )
    list_filter = (
        "program_specification_id",
        "domain_id",
        "level_number",
        "semester_number",
        "course_source",
        "elective_mode",
    )
    search_fields = ("course_code", "final_course_name", "english_name")
    exclude = ("program_course", "program_domain", "created_by", "updated_by")
    filter_horizontal = ("course_id",)
    inlines = [CourseLinkingCurriculumInline]


@admin.register(MappingPILOsWithCourse)
class MappingPILOsWithCourseAdmin(_SpecScopedAdminMixin):
    spec_fk_field = ""
    list_display = ("courses_linking_id", "learning_outcomes_linking_id", "normalized_level_badge")
    list_filter = ("level", "courses_linking_id__program_specification_id")
    exclude = ("course", "pilo", "created_by", "updated_by")

    @admin.display(description="المستوى")
    def normalized_level_badge(self, obj):
        return normalize_coverage_code(obj.level) or obj.level


@admin.register(ReviewerNote)
class ReviewerNoteAdmin(BaseModelAdmin):
    list_display = (
        "program_specification",
        "content_type",
        "object_id",
        "clarity",
        "appropriateness",
        "measurability",
        "short_note",
        "is_resolved",
        "reviewer",
        "updated",
    )
    list_filter = (
        "clarity",
        "appropriateness",
        "measurability",
        "is_resolved",
        "content_type",
        "program_specification",
    )
    search_fields = ("note_text", "reviewer__username", "content_type__model")
    readonly_fields = ("resolved_by", "resolved_at", "created", "updated")

    @admin.display(description="نص الملاحظة")
    def short_note(self, obj):
        txt = (obj.note_text or "").strip()
        return (txt[:60] + "…") if len(txt) > 60 else (txt or "—")
