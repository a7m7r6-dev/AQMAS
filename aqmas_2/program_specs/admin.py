"""
لوحة إدارة Django Admin لتطبيق program_specs — معزولة 100% عن academic_structure.
لا تستورد ولا تعدّل أي جداول بيانات من academic_structure، وتعتمد الإصدارات داخل program_specs فقط.
"""

from urllib.parse import parse_qs

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.db import transaction
from django.urls import reverse
from django.utils.html import format_html

from core.academic_domain import ApprovalStatus
from core.admin import BaseModelAdmin
from core.models import AcademicStaff, WorkflowAuditLog, WorkflowNotification
from core.permissions import can_access_spec, get_unit_role_recipients, get_user_role_profile
from core.services import (
    approve_and_promote_program_specification,
    validate_program_specification,
)
from program_specs.services.alignment_helpers import normalize_coverage_code
from program_specs.services.workflow_permissions import get_spec_review_summary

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


LOCKED_SPEC_STATUSES = {
    ApprovalStatus.SUBMITTED_TO_HOD,
    ApprovalStatus.UNDER_REVIEW,
    ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
    ApprovalStatus.SUBMITTED_TO_QA_DEAN,
    ApprovalStatus.APPROVED,
    ApprovalStatus.ARCHIVED,
}


class ImmutableSpecWorkflowAdminMixin(BaseModelAdmin):
    """منع تعديل أو حذف أو إضافة سجلات لوثيقة توصيف مقفلة (قيد المراجعة أو معتمدة أو مؤرشفة) عبر Django Admin."""

    spec_fk_field = "program_specification_id"

    def _extract_spec_from_obj(self, request, obj=None) -> ProgramSpecification | None:
        if isinstance(obj, ProgramSpecification):
            return obj
        if obj is not None:
            for attr in ("program_specification", "program_specification_id"):
                val = getattr(obj, attr, None)
                if isinstance(val, ProgramSpecification):
                    return val
            courses_linking = getattr(obj, "courses_linking_id", None)
            if courses_linking is not None:
                return getattr(courses_linking, "program_specification_id", None)
            ref_prog = getattr(obj, "reference_program_id", None)
            if ref_prog is not None:
                return getattr(ref_prog, "program_specification_id", None)
        req_spec_id = _extract_spec_id_from_request(request)
        if req_spec_id:
            return ProgramSpecification.objects.filter(pk=req_spec_id).first()
        return None

    def _is_spec_locked(self, request, obj=None) -> bool:
        spec = self._extract_spec_from_obj(request, obj)
        return bool(spec and spec.status in LOCKED_SPEC_STATUSES)

    def has_add_permission(self, request):
        if self.model is not ProgramSpecification and self._is_spec_locked(request, None):
            return False
        return super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        if obj is not None and self._is_spec_locked(request, obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and self._is_spec_locked(request, obj):
            return False
        return super().has_delete_permission(request, obj)


class _SpecScopedAdminMixin(ImmutableSpecWorkflowAdminMixin):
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


class _SpecLockedTabularInline(admin.TabularInline):
    """تجميد الجداول المضمنة تلقائياً متى ما كانت وثيقة التوصيف قيد المراجعة أو معتمدة أو مؤرشفة."""

    def _parent_spec(self, obj) -> ProgramSpecification | None:
        if obj is None:
            return None
        if isinstance(obj, ProgramSpecification):
            return obj
        return getattr(obj, "program_specification_id", None) or getattr(
            obj, "program_specification", None
        )

    def _is_parent_locked(self, obj) -> bool:
        spec = self._parent_spec(obj)
        return bool(spec and spec.status in LOCKED_SPEC_STATUSES)

    def has_add_permission(self, request, obj=None):
        if self._is_parent_locked(obj):
            return False
        return super().has_add_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if self._is_parent_locked(obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if self._is_parent_locked(obj):
            return False
        return super().has_delete_permission(request, obj)


class ProjectAssessmentItemInline(_SpecLockedTabularInline):
    model = ProjectAssessmentItem
    extra = 0
    fields = ("display_order", "item_title", "marks_distribution")


class SpecDomainInline(_SpecLockedTabularInline):
    model = SpecDomain
    extra = 0
    fields = ("theme_code", "domain_name", "order")


class SpecTeachingStrategyInline(_SpecLockedTabularInline):
    model = SpecTeachingStrategy
    extra = 0
    fields = ("order", "strategy_name", "description")


class SpecAssessmentStrategyInline(_SpecLockedTabularInline):
    model = SpecAssessmentStrategy
    extra = 0
    fields = ("order", "strategy_name", "description")


class ReferenceProgramInline(_SpecLockedTabularInline):
    model = ReferenceProgram
    extra = 0
    show_change_link = True
    fields = ("reference_type", "university_name", "program_name", "country", "program_accrediting_body", "url")


class ReferenceObjectiveInline(_SpecLockedTabularInline):
    model = ReferenceObjective
    extra = 1
    fields = ("objective_order", "objective_text")


class LearningOutcomesInline(_SpecLockedTabularInline):
    model = LearningOutcomes
    extra = 1
    fields = ("outcome_code", "pilos_type", "outcome_text")


class ReferenceCourseInline(_SpecLockedTabularInline):
    model = RefCourse
    extra = 1
    fields = ("course_name", "courses_types", "theory_hours", "practical_hours", "training_hours")


class ObjectivesLinkingInline(_SpecLockedTabularInline):
    model = ObjectivesLinkingMapping
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("objective_code", "final_objective_version")


class LearningOutcomesLinkingInline(_SpecLockedTabularInline):
    model = LearningOutcomesLinkingMapping
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("plo_code", "pilos_type", "final_version")


class GraduateSpecificationInline(_SpecLockedTabularInline):
    model = GraduateSpecification
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("attribute_code", "title", "description")


class CoursesLinkingInline(_SpecLockedTabularInline):
    model = CoursesLinking
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("course_code", "final_course_name", "domain_id", "level_number", "semester_number", "credit_hours")


class CourseLinkingCurriculumInline(_SpecLockedTabularInline):
    model = MappingPILOsWithCourse
    fk_name = "courses_linking_id"
    extra = 1
    fields = ("learning_outcomes_linking_id", "level")


# ==============================================================================
# تسجيل جميع نماذج program_specs في Django Admin
# ==============================================================================


@admin.register(ProgramSpecification)
class ProgramSpecificationAdmin(ImmutableSpecWorkflowAdminMixin):
    list_display = (
        "academic_program_id",
        "version_number",
        "academic_year",
        "status",
        "is_active",
        "computed_credits_badge",
        "portal_links",
    )
    list_filter = ("status", "is_active", "degree_type", "study_system", "academic_program_id")
    search_fields = ("academic_program_id__program_name", "academic_program_id__program_code", "mission")
    readonly_fields = ("status", "is_active", "last_approval_date", "created", "updated")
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

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
        )

    @admin.display(description="الساعات المعتمدة")
    def computed_credits_badge(self, obj):
        return f"{obj.compute_total_credit_hours():g} س.م"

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

    @admin.action(description="اعتماد الإصدارات المحالة لضابط الجودة وترحيلها إلى academic_structure")
    def action_approve_versions(self, request, queryset):
        role_prof = get_user_role_profile(request.user)
        ok_cnt = 0
        for spec in queryset.select_related(
            "academic_program_id",
            "academic_program_id__academic_unit_id",
            "academic_program_id__academic_unit_id__parent_unit_id",
        ):
            if not (request.user.is_superuser or (role_prof["can_qa"] and can_access_spec(request.user, spec))):
                self.message_user(
                    request,
                    f"غير مصرح لك باعتماد ({spec}) من هذه الصلاحية.",
                    level=messages.ERROR,
                )
                continue
            if spec.status not in (
                ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
                ApprovalStatus.SUBMITTED_TO_QA_DEAN,
            ):
                self.message_user(
                    request,
                    f"تعذر اعتماد ({spec}): يجب أن يكون الإصدار محالاً لضابط الجودة أو عميد الجودة أولاً.",
                    level=messages.ERROR,
                )
                continue
            errs = validate_program_specification(spec)
            if errs:
                self.message_user(
                    request,
                    f"تعذر اعتماد ({spec}): {' ؛ '.join(errs[:2])}",
                    level=messages.ERROR,
                )
                continue
            rev_summary = get_spec_review_summary(spec)
            if not rev_summary["can_approve_review_to_qa"]:
                self.message_user(
                    request,
                    f"تعذر اعتماد ({spec}): توجد ({rev_summary['open_negative_count']}) ملاحظات مراجعة سلبية مفتوحة.",
                    level=messages.ERROR,
                )
                continue

            prev_status = spec.status
            with transaction.atomic():
                stats = approve_and_promote_program_specification(spec, actor_user=request.user)
                summary_line = (
                    f"ترحيل: {stats['objectives']} هدف، {stats['pilos']} مخرج تعلم، "
                    f"{stats['courses']} مقرر، {stats['domains']} مجال."
                )
                WorkflowAuditLog.objects.create(
                    document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                    document_id=spec.pk,
                    document_title=str(spec),
                    actor=role_prof["staff"],
                    from_status=prev_status,
                    to_status=ApprovalStatus.APPROVED,
                    action_label="اعتماد البرنامج والترحيل التلقائي (من لوحة الإدارة)",
                    notes=summary_line,
                    created_by=request.user,
                    updated_by=request.user,
                )
                recipients = get_unit_role_recipients(
                    spec,
                    [AcademicStaff.Role.PROGRAM_SPECIFIER, AcademicStaff.Role.HEAD_OF_DEPARTMENT],
                )
                for st in recipients:
                    if st.user_id and st.user_id != request.user.pk:
                        WorkflowNotification.objects.create(
                            recipient=st,
                            sender=role_prof["staff"],
                            program_spec=spec,
                            category=WorkflowNotification.Category.APPROVED,
                            title=f"تم اعتماد وترحيل برنامج {spec.academic_program_id.program_code} (v{spec.version_number})",
                            message=summary_line,
                            action_url=reverse("program_specs:wizard_step", args=[spec.pk, 6]),
                            created_by=request.user,
                            updated_by=request.user,
                        )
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
class ReferenceObjectiveAdmin(ImmutableSpecWorkflowAdminMixin):
    list_display = ("reference_program_id", "objective_order", "objective_text")
    list_filter = ("reference_program_id",)
    search_fields = ("objective_text",)


@admin.register(LearningOutcomes)
class LearningOutcomesAdmin(ImmutableSpecWorkflowAdminMixin):
    list_display = ("reference_program_id", "outcome_code", "pilos_type", "outcome_text")
    list_filter = ("pilos_type", "reference_program_id")
    search_fields = ("outcome_code", "outcome_text")


@admin.register(RefCourse)
class RefCourseAdmin(ImmutableSpecWorkflowAdminMixin):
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
