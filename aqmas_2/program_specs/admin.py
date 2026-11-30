from urllib.parse import parse_qs

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils.html import format_html

from academic_structure.models import (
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
from program_specs.services.alignment_helpers import (
    normalize_coverage_code,
    sync_curriculum_cell_links,
    sync_graduate_spec_outcome_links,
    sync_program_spec_alignments,
)
from core.admin import BaseModelAdmin
from core.services import (
    audit_program_validation_gates,
    promote_program_specification,
    validate_program_specification,
)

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


# ==============================================================================
# 1. دوال مساعدة لحصر القوائم المنسدلة ببرنامج التوصيف وتنسيق التسميات المرجعية
# ==============================================================================


def _program_course_queryset(program):
    """إرجاع مقررات الخطة الدراسية أو مجالات البرنامج المحدد فقط."""
    if not program:
        return ProgramCourse.objects.none()
    plan_ids = list(
        StudyPlan.objects.filter(academic_program_id=program).values_list("pk", flat=True)
    )
    course_ids = set()
    if plan_ids:
        course_ids.update(
            CourseOffering.objects.filter(study_plan_id__in=plan_ids).values_list(
                "course_id", flat=True
            )
        )
    course_ids.update(
        ProgramCourse.objects.filter(domain__academic_program_id=program).values_list(
            "pk", flat=True
        )
    )
    if not course_ids:
        return ProgramCourse.objects.none()
    return ProgramCourse.objects.filter(pk__in=course_ids).distinct().order_by("course_code")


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
        ctype = obj.get_courses_types_display()
        return f"[{ref_title}] — {obj.course_name} ({total_h} ساعة | {ctype})"


class _ProgramScopedAdminMixin(BaseModelAdmin):
    """حصر القوائم المنسدلة وعناصر الربط داخل لوحة التحكم بوثيقة التوصيف وبرنامجها الأكاديمي."""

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
            return (
                ProgramSpecification.objects.select_related("academic_program_id")
                .filter(pk=req_spec_id)
                .first()
            )

        if ProgramSpecification.objects.count() == 1:
            return ProgramSpecification.objects.select_related("academic_program_id").first()
        return None

    def get_changeform_initial_data(self, request):
        initial = super().get_changeform_initial_data(request)
        spec_id = _extract_spec_id_from_request(request)
        if spec_id and self.spec_fk_field and self.spec_fk_field not in initial:
            initial[self.spec_fk_field] = spec_id
        return initial

    def get_form(self, request, obj=None, change=False, **kwargs):
        form_cls = super().get_form(request, obj=obj, change=change, **kwargs)
        resolved_spec = self._resolve_spec(request, obj=obj)

        class _RequestAwareForm(form_cls):
            _admin_resolved_spec = resolved_spec

        return _RequestAwareForm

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
            elif db_field.name in ("program_course", "course"):
                kwargs["queryset"] = _program_course_queryset(program)
            elif db_field.name == "learning_outcomes_linking_id":
                kwargs["queryset"] = LearningOutcomesLinkingMapping.objects.filter(
                    program_specification_id=spec
                ).order_by("pilos_type", "plo_code")
            elif db_field.name == "courses_linking_id":
                kwargs["queryset"] = CoursesLinking.objects.filter(
                    program_specification_id=spec
                ).order_by("course_code")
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
                    kwargs["form_class"] = _RefCourseChoiceField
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
        elif db_field.name == "course_id" and self.model is CoursesLinking:
            kwargs["queryset"] = RefCourse.objects.select_related("reference_program_id").all()
            kwargs["form_class"] = _RefCourseChoiceField
        return super().formfield_for_manytomany(db_field, request, **kwargs)


# ==============================================================================
# 2. الجداول المضمّنة (Inlines) لسير عمل منظم بين وثيقة التوصيف والمراجع والموائمات
# ==============================================================================


class ProjectAssessmentItemInline(admin.TabularInline):
    model = ProjectAssessmentItem
    extra = 0
    fields = ("display_order", "item_title", "marks_distribution")
    verbose_name = "بند تقييم مشروع التخرج"
    verbose_name_plural = "1) بنود تقييم مشروع التخرج (القسم 13 — مجموع 100 درجة)"


class ReferenceProgramInline(admin.TabularInline):
    model = ReferenceProgram
    extra = 0
    show_change_link = True
    fields = (
        "reference_type",
        "university_name",
        "faculty",
        "department",
        "country",
        "program_accrediting_body",
        "url",
        "degree_type",
        "total_credit_hours",
    )
    verbose_name = "مرجعية مقارنة"
    verbose_name_plural = "2) البرامج والهيئات المرجعية المقارنة (اضغط التعديل لإدخال أهداف ومخرجات ومقررات المرجع)"


class ObjectivesLinkingInline(admin.TabularInline):
    model = ObjectivesLinkingMapping
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("objective_code", "program_objective", "final_objective_version")
    verbose_name = "مواءمة هدف برنامج (PO)"
    verbose_name_plural = "3) مواءمات أهداف البرنامج (POs) — اضغط التعديل لربط الأهداف المرجعية (ملحق 6)"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "program_objective":
            resolver = getattr(request, "resolver_match", None)
            obj_id = resolver.kwargs.get("object_id") if resolver else None
            if obj_id:
                spec = ProgramSpecification.objects.filter(pk=obj_id).first()
                if spec:
                    kwargs["queryset"] = ProgramObjective.objects.filter(
                        academic_program_id=spec.academic_program_id
                    ).order_by("order", "objective_id")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class LearningOutcomesLinkingInline(admin.TabularInline):
    model = LearningOutcomesLinkingMapping
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("plo_code", "pilos_type", "program_pilo", "final_version")
    verbose_name = "مواءمة مخرج تعلم (PILO)"
    verbose_name_plural = "4) مواءمات مخرجات التعلم (PILOs) — اضغط التعديل للربط مع الجامعات / NARS / ABET (ملاحق 3 و10 و11)"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "program_pilo":
            resolver = getattr(request, "resolver_match", None)
            obj_id = resolver.kwargs.get("object_id") if resolver else None
            if obj_id:
                spec = ProgramSpecification.objects.filter(pk=obj_id).first()
                if spec:
                    kwargs["queryset"] = ProgramPILOs.objects.filter(
                        academic_program_id=spec.academic_program_id
                    ).order_by("pilos_type", "plo_code")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class PILOStrategyAlignmentInline(admin.TabularInline):
    model = PILOStrategyAlignment
    fk_name = "program_specification"
    extra = 0
    show_change_link = True
    fields = ("pilo",)
    verbose_name = "مواءمة استراتيجيات المخرج"
    verbose_name_plural = "5) مواءمات المخرجات مع التدريس والتقييم — اضغط التعديل لاختيار الاستراتيجيات (القسم 12)"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "pilo":
            resolver = getattr(request, "resolver_match", None)
            obj_id = resolver.kwargs.get("object_id") if resolver else None
            if obj_id:
                spec = ProgramSpecification.objects.filter(pk=obj_id).first()
                if spec:
                    kwargs["queryset"] = ProgramPILOs.objects.filter(
                        academic_program_id=spec.academic_program_id
                    ).order_by("pilos_type", "plo_code")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class GraduateSpecificationInline(admin.TabularInline):
    model = GraduateSpecification
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("graduate_attribute", "title", "description")
    verbose_name = "مواصفة خريج"
    verbose_name_plural = "6) مواصفات وسمات الخريج — اضغط التعديل لربطها بمخرجات التعلم (ملاحق 8 و9)"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "graduate_attribute":
            resolver = getattr(request, "resolver_match", None)
            obj_id = resolver.kwargs.get("object_id") if resolver else None
            if obj_id:
                spec = ProgramSpecification.objects.filter(pk=obj_id).first()
                if spec:
                    kwargs["queryset"] = GraduateAttribute.objects.filter(
                        academic_program_id=spec.academic_program_id
                    ).order_by("order", "attribute_code")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class CoursesLinkingInline(admin.TabularInline):
    model = CoursesLinking
    fk_name = "program_specification_id"
    extra = 0
    show_change_link = True
    fields = ("course_code", "final_course_name", "program_course", "program_domain")
    verbose_name = "مواءمة مقرر دراسي"
    verbose_name_plural = "7) مواءمات المقررات الدراسية — اضغط التعديل لربط المقررات المرجعية وتسكين خريطة المنهج (ملاحق 5 و14)"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        resolver = getattr(request, "resolver_match", None)
        obj_id = resolver.kwargs.get("object_id") if resolver else None
        if obj_id:
            spec = ProgramSpecification.objects.filter(pk=obj_id).first()
            if spec:
                if db_field.name == "program_course":
                    kwargs["queryset"] = _program_course_queryset(spec.academic_program_id)
                elif db_field.name == "program_domain":
                    kwargs["queryset"] = ProgramDomain.objects.filter(
                        academic_program_id=spec.academic_program_id
                    ).order_by("order", "pk")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class ReferenceObjectiveInline(admin.TabularInline):
    model = ReferenceObjective
    extra = 1
    fields = ("objective_order", "objective_text")
    verbose_name = "هدف مرجعي"
    verbose_name_plural = "1) الأهداف المرجعية لهذه الجامعة / الهيئة"


class LearningOutcomesInline(admin.TabularInline):
    model = LearningOutcomes
    extra = 1
    fields = ("outcome_code", "pilos_type", "outcome_text")
    verbose_name = "مخرج مرجعي"
    verbose_name_plural = "2) مخرجات التعلم والمعايير المرجعية لهذه الجامعة / الهيئة"


class ReferenceCourseInline(admin.TabularInline):
    model = RefCourse
    extra = 1
    fields = (
        "course_name",
        "courses_types",
        "theory_hours",
        "practical_hours",
        "training_hours",
    )
    verbose_name = "مقرر مرجعي"
    verbose_name_plural = "3) المقررات الدراسية المقارنة في هذه الجامعة المرجعية"


class CourseLinkingCurriculumInline(admin.TabularInline):
    model = MappingPILOsWithCourse
    fk_name = "courses_linking_id"
    extra = 1
    fields = ("pilo", "level")
    verbose_name = "تسكين مخرج تعلم (PILO) لهذا المقرر"
    verbose_name_plural = "تسكين هذا المقرر في خريطة المنهج الشاملة (I / M / A — ملحق 14)"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "pilo":
            resolver = getattr(request, "resolver_match", None)
            obj_id = resolver.kwargs.get("object_id") if resolver else None
            spec = None
            if obj_id:
                cl = (
                    CoursesLinking.objects.select_related("program_specification_id")
                    .filter(pk=obj_id)
                    .first()
                )
                if cl and cl.program_specification_id:
                    spec = cl.program_specification_id
            if not spec:
                spec_id = _extract_spec_id_from_request(request)
                if spec_id:
                    spec = ProgramSpecification.objects.filter(pk=spec_id).first()
            if spec:
                kwargs["queryset"] = ProgramPILOs.objects.filter(
                    academic_program_id=spec.academic_program_id
                ).order_by("pilos_type", "plo_code")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


# ==============================================================================
# 3. النماذج المنظمة للموائمات والربط التلقائي بين app1 و app2
# ==============================================================================


class ObjectivesLinkingMappingAdminForm(forms.ModelForm):
    uni_reference_objectives = _RefObjectiveChoiceField(
        queryset=ReferenceObjective.objects.none(),
        required=False,
        label="أهداف الجامعات المرجعية المقارنة (ملحق 6)",
        widget=FilteredSelectMultiple("أهداف الجامعات المرجعية", is_stacked=False),
    )
    standards_reference_objectives = _RefObjectiveChoiceField(
        queryset=ReferenceObjective.objects.none(),
        required=False,
        label="أهداف المعايير الوطنية والهيئات الدولية (NARS / ABET)",
        widget=FilteredSelectMultiple("أهداف المعايير والهيئات", is_stacked=False),
    )

    class Meta:
        model = ObjectivesLinkingMapping
        exclude = ("reference_Objective_id", "created_by", "updated_by")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["final_objective_version"].required = False
        self.fields["final_objective_version"].help_text = (
            "اتركه فارغاً ليُنسخ تلقائياً من نص هدف البرنامج المعتمد."
        )
        self.fields["objective_code"].help_text = (
            "اتركه فارغاً ليُنسخ تلقائياً من رمز هدف البرنامج المعتمد."
        )

        spec = (
            getattr(self.instance, "program_specification_id", None)
            if getattr(self.instance, "program_specification_id_id", None)
            else getattr(self, "_admin_resolved_spec", None)
        )
        base_qs = ReferenceObjective.objects.select_related("reference_program_id").order_by(
            "reference_program_id__pk", "objective_order", "pk"
        )
        if spec:
            base_qs = base_qs.filter(reference_program_id__program_specification_id=spec)

        self.fields["uni_reference_objectives"].queryset = base_qs.filter(
            reference_program_id__reference_type=ReferenceProgram.ReferenceTypes.PROGRAMS
        )
        self.fields["standards_reference_objectives"].queryset = base_qs.exclude(
            reference_program_id__reference_type=ReferenceProgram.ReferenceTypes.PROGRAMS
        )

        if self.instance and self.instance.pk:
            existing_ids = set(
                self.instance.reference_Objective_id.values_list("pk", flat=True)
            )
            self.initial["uni_reference_objectives"] = [
                pk
                for pk in self.fields["uni_reference_objectives"].queryset.values_list(
                    "pk", flat=True
                )
                if pk in existing_ids
            ]
            self.initial["standards_reference_objectives"] = [
                pk
                for pk in self.fields["standards_reference_objectives"].queryset.values_list(
                    "pk", flat=True
                )
                if pk in existing_ids
            ]

    def clean(self):
        cleaned = super().clean()
        spec = cleaned.get("program_specification_id")
        po = cleaned.get("program_objective")
        code = (cleaned.get("objective_code") or "").strip()
        final_text = (cleaned.get("final_objective_version") or "").strip()

        if not spec:
            self.add_error("program_specification_id", "يرجى تحديد وثيقة توصيف البرنامج.")

        if po and spec and po.academic_program_id_id != spec.academic_program_id_id:
            self.add_error(
                "program_objective",
                "هدف البرنامج المختار لا ينتمي لنفس البرنامج الأكاديمي لوثيقة التوصيف.",
            )

        if po:
            if not code:
                cleaned["objective_code"] = po.objective_id
            if not final_text:
                cleaned["final_objective_version"] = po.objective_text
                final_text = po.objective_text

        if not final_text:
            self.add_error(
                "final_objective_version",
                "يرجى اختيار هدف البرنامج (ليُملأ النص تلقائياً) أو كتابة الصياغة النهائية للهدف.",
            )

        if spec:
            for field_key in ("uni_reference_objectives", "standards_reference_objectives"):
                items = cleaned.get(field_key) or []
                invalid = [
                    it
                    for it in items
                    if it.reference_program_id.program_specification_id_id != spec.pk
                ]
                if invalid:
                    self.add_error(
                        field_key,
                        "أحد الأهداف المرجعية المختارة يتبع وثيقة توصيف أخرى.",
                    )
        return cleaned


class LearningOutcomesLinkingMappingAdminForm(forms.ModelForm):
    uni_reference_outcomes = _RefOutcomeChoiceField(
        queryset=LearningOutcomes.objects.none(),
        required=False,
        label="مخرجات الجامعات المرجعية المقارنة (ملحق 3)",
        widget=FilteredSelectMultiple("مخرجات الجامعات المرجعية", is_stacked=False),
    )
    nars_reference_outcomes = _RefOutcomeChoiceField(
        queryset=LearningOutcomes.objects.none(),
        required=False,
        label="مخرجات المعايير الوطنية المرجعية NARS (ملحق 10)",
        widget=FilteredSelectMultiple("معايير NARS الوطنية", is_stacked=False),
    )
    bodies_reference_outcomes = _RefOutcomeChoiceField(
        queryset=LearningOutcomes.objects.none(),
        required=False,
        label="معايير الهيئات الدولية ABET / ACM-IEEE (ملحق 11)",
        widget=FilteredSelectMultiple("معايير الهيئات الدولية ABET", is_stacked=False),
    )

    class Meta:
        model = LearningOutcomesLinkingMapping
        exclude = ("course_id", "created_by", "updated_by")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plo_code"].help_text = (
            "اتركه فارغاً ليُنسخ تلقائياً من مخرج البرنامج المعتمد."
        )
        self.fields["final_version"].help_text = (
            "اتركه فارغاً ليُنسخ تلقائياً من نص مخرج البرنامج المعتمد."
        )

        spec = (
            getattr(self.instance, "program_specification_id", None)
            if getattr(self.instance, "program_specification_id_id", None)
            else getattr(self, "_admin_resolved_spec", None)
        )
        base_qs = LearningOutcomes.objects.select_related("reference_program_id").order_by(
            "reference_program_id__pk", "pilos_type", "outcome_code", "pk"
        )
        if spec:
            base_qs = base_qs.filter(reference_program_id__program_specification_id=spec)

        self.fields["uni_reference_outcomes"].queryset = base_qs.filter(
            reference_program_id__reference_type=ReferenceProgram.ReferenceTypes.PROGRAMS
        )
        self.fields["nars_reference_outcomes"].queryset = base_qs.filter(
            reference_program_id__reference_type=ReferenceProgram.ReferenceTypes.NARS
        )
        self.fields["bodies_reference_outcomes"].queryset = base_qs.filter(
            reference_program_id__reference_type=ReferenceProgram.ReferenceTypes.BODIES
        )

        if self.instance and self.instance.pk:
            existing_ids = set(self.instance.course_id.values_list("pk", flat=True))
            for fname in (
                "uni_reference_outcomes",
                "nars_reference_outcomes",
                "bodies_reference_outcomes",
            ):
                self.initial[fname] = [
                    pk
                    for pk in self.fields[fname].queryset.values_list("pk", flat=True)
                    if pk in existing_ids
                ]

    def clean(self):
        cleaned = super().clean()
        spec = cleaned.get("program_specification_id")
        pilo = cleaned.get("program_pilo")
        code = (cleaned.get("plo_code") or "").strip()
        final_text = (cleaned.get("final_version") or "").strip()

        if not spec:
            self.add_error("program_specification_id", "يرجى تحديد وثيقة توصيف البرنامج.")

        if pilo and spec and pilo.academic_program_id_id != spec.academic_program_id_id:
            self.add_error(
                "program_pilo",
                "مخرج التعلم المختار لا ينتمي لنفس البرنامج الأكاديمي لوثيقة التوصيف.",
            )

        if pilo:
            if not code:
                cleaned["plo_code"] = pilo.plo_code
            if not final_text:
                cleaned["final_version"] = pilo.pilos_text
            if not self.instance.pk or not cleaned.get("pilos_type"):
                cleaned["pilos_type"] = pilo.pilos_type

        if spec:
            for field_key in (
                "uni_reference_outcomes",
                "nars_reference_outcomes",
                "bodies_reference_outcomes",
            ):
                items = cleaned.get(field_key) or []
                invalid = [
                    it
                    for it in items
                    if it.reference_program_id.program_specification_id_id != spec.pk
                ]
                if invalid:
                    self.add_error(
                        field_key,
                        "أحد المخرجات المرجعية المختارة يتبع وثيقة توصيف أخرى.",
                    )
        return cleaned


class GraduateSpecificationAdminForm(forms.ModelForm):
    class Meta:
        model = GraduateSpecification
        exclude = ("created_by", "updated_by")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["title"].required = False
        self.fields["title"].help_text = (
            "اتركه فارغاً ليُنسخ تلقائياً من اسم سمة الخريج المعتمدة."
        )

    def clean(self):
        cleaned = super().clean()
        spec = cleaned.get("program_specification_id")
        ga = cleaned.get("graduate_attribute")
        title = (cleaned.get("title") or "").strip()
        desc = (cleaned.get("description") or "").strip()

        if ga and spec and ga.academic_program_id_id != spec.academic_program_id_id:
            self.add_error(
                "graduate_attribute",
                "سمة الخريج المختارة لا تنتمي لنفس البرنامج الأكاديمي لوثيقة التوصيف.",
            )

        if ga:
            if not title:
                cleaned["title"] = ga.attribute_name
                title = ga.attribute_name
            if not desc and ga.description:
                cleaned["description"] = ga.description

        if not title:
            self.add_error(
                "title",
                "يرجى اختيار سمة الخريج (ليُملأ العنوان تلقائياً) أو إدخال عنوان المواصفة.",
            )
        return cleaned


class CoursesLinkingAdminForm(forms.ModelForm):
    class Meta:
        model = CoursesLinking
        exclude = ("created_by", "updated_by")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["final_course_name"].required = False
        self.fields["final_course_name"].help_text = (
            "اتركه فارغاً ليُنسخ تلقائياً من اسم مقرر الخطة الدراسية."
        )
        self.fields["course_code"].help_text = (
            "اتركه فارغاً ليُنسخ تلقائياً من رمز مقرر الخطة الدراسية."
        )

    def clean(self):
        cleaned = super().clean()
        spec = cleaned.get("program_specification_id")
        course = cleaned.get("program_course")
        code = (cleaned.get("course_code") or "").strip()
        final_name = (cleaned.get("final_course_name") or "").strip()

        if not spec:
            self.add_error("program_specification_id", "يرجى تحديد وثيقة توصيف البرنامج.")

        if course:
            if not code:
                cleaned["course_code"] = course.course_code
            if not final_name:
                default_name = course.arabic_name or course.english_name or course.course_code
                cleaned["final_course_name"] = default_name
                final_name = default_name
            if not cleaned.get("program_domain") and course.domain_id:
                cleaned["program_domain"] = course.domain

        if not final_name:
            self.add_error(
                "final_course_name",
                "يرجى اختيار مقرر الخطة الدراسية (ليُملأ الاسم تلقائياً) أو كتابة اسم المقرر المعتمد.",
            )
        return cleaned


class MappingPILOsWithCourseAdminForm(forms.ModelForm):
    class Meta:
        model = MappingPILOsWithCourse
        exclude = ("created_by", "updated_by")

    def clean(self):
        cleaned = super().clean()
        course = cleaned.get("course")
        pilo = cleaned.get("pilo")
        cl = cleaned.get("courses_linking_id")
        lol = cleaned.get("learning_outcomes_linking_id")

        if not course and cl and cl.program_course_id:
            course = cl.program_course
            cleaned["course"] = course
        if not pilo and lol and lol.program_pilo_id:
            pilo = lol.program_pilo
            cleaned["pilo"] = pilo

        if not course and not cl:
            raise ValidationError("يرجى اختيار المقرر الدراسي (أو مواءمة المقرر المرجعي).")
        if not pilo and not lol:
            raise ValidationError("يرجى اختيار مخرج التعلم للبرنامج PILO (أو مواءمة المخرج).")

        if course and pilo:
            dup_qs = MappingPILOsWithCourse.objects.filter(course=course, pilo=pilo)
            if self.instance and self.instance.pk:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise ValidationError(
                    f"المقرر ({course.course_code}) مسكّن مسبقاً مع المخرج ({pilo.plo_code})؛ "
                    "يرجى تعديل مستوى التغطية للسجل القائم بدلاً من تكراره."
                )
        return cleaned


# ==============================================================================
# 4. تسجيل جداول app2 الـ 13 بتنسيق جانغو الرسمي وسير عمل احترافي مع app1
# ==============================================================================


@admin.register(ProgramSpecification)
class ProgramSpecificationAdmin(BaseModelAdmin):
    list_display = (
        "academic_program_id",
        "version_number",
        "academic_year",
        "degree_type",
        "is_active",
        "gates_status_text",
        "print_and_export_buttons",
    )
    list_filter = ("is_active", "degree_type", "study_system")
    search_fields = (
        "academic_program_id__program_name",
        "academic_program_id__program_code",
        "version_number",
        "academic_year",
    )
    filter_horizontal = ("preparation_team",)
    inlines = [
        ProjectAssessmentItemInline,
        ReferenceProgramInline,
        ObjectivesLinkingInline,
        LearningOutcomesLinkingInline,
        PILOStrategyAlignmentInline,
        GraduateSpecificationInline,
        CoursesLinkingInline,
    ]
    actions = (
        "action_sync_alignments",
        "action_validate_gates",
        "action_promote_to_academic_structure",
    )
    fieldsets = (
        (
            "بيانات وثيقة التوصيف والإصدار",
            {
                "fields": (
                    "academic_program_id",
                    "version_number",
                    "academic_year",
                    "is_active",
                    "last_approval_date",
                ),
                "description": (
                    "بمجرد حفظ وثيقة التوصيف، يقوم النظام تلقائياً بإنشاء ومزامنة سجلات المواءمة "
                    "(الأهداف POs، المخرجات PILOs، الاستراتيجيات، سمات الخريج، والمقررات) من بيانات الهيكل والخطة الدراسية للبرنامج."
                ),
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
            "فريق إعداد التوصيف (ملحق 19)",
            {"fields": ("prepared_by", "preparation_team")},
        ),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        user = request.user if request.user.is_authenticated else None
        sync_program_spec_alignments(form.instance, user=user)

    @admin.display(description="اكتمال منطق البرنامج")
    def gates_status_text(self, obj):
        summary = audit_program_validation_gates(obj)["summary"]
        return f"{summary['passed_count']} / {summary['total_gates']} ({summary['completion_percent']}%)"

    @admin.display(description="المعاينة والطباعة والتصدير")
    def print_and_export_buttons(self, obj):
        wizard_url = reverse("program_specs:wizard_step", args=[obj.pk, 1])
        spec_pdf = reverse("print_program_specification", args=[obj.pk])
        caqa_ar = reverse("academic_structure:program_specification_ar_detail", args=[obj.academic_program_id_id])
        caqa_en = reverse("academic_structure:program_specification_detail", args=[obj.academic_program_id_id])
        dl_pdf = reverse("academic_structure:program_specification_ar_pdf", args=[obj.academic_program_id_id])
        spec_docx = reverse("export_program_specification", args=[obj.pk])
        annex_pdf = reverse("print_program_annexes", args=[obj.pk]) + "?annex=all"
        annex_docx = reverse("export_program_annexes", args=[obj.pk])
        annex_zip = reverse("export_program_annexes_zip", args=[obj.pk])
        return format_html(
            '<a class="button" style="background:#059669;color:#fff;font-weight:700;" href="{}">فتح المعالج التفاعلي</a> '
            '<a class="button" href="{}" target="_blank">وثيقة التوصيف الشاملة</a> '
            '<a class="button" href="{}" target="_blank">قالب CAQA (عربي)</a> '
            '<a class="button" href="{}" target="_blank">قالب CAQA (EN)</a> '
            '<a class="button" href="{}" target="_blank">تحميل PDF</a> '
            '<a class="button" href="{}">تصدير Word</a> '
            '<a class="button" href="{}" target="_blank">الملاحق (1-19)</a> '
            '<a class="button" href="{}">ملاحق Word</a> '
            '<a class="button" href="{}">مجلد الملاحق (.zip)</a>',
            wizard_url,
            spec_pdf,
            caqa_ar,
            caqa_en,
            dl_pdf,
            spec_docx,
            annex_pdf,
            annex_docx,
            annex_zip,
        )

    @admin.action(description="1. مزامنة وتوليد سجلات الموائمات تلقائياً من بيانات الهيكل والخطة الدراسية")
    def action_sync_alignments(self, request, queryset):
        user = request.user if request.user.is_authenticated else None
        for spec in queryset.select_related("academic_program_id"):
            stats = sync_program_spec_alignments(spec, user=user)
            self.message_user(
                request,
                f"[{spec.academic_program_id.program_code} v{spec.version_number}] تمت المزامنة بنجاح: "
                f"أهداف POs جديدة ({stats['objective_linkings']})، "
                f"مخرجات PILOs جديدة ({stats['pilo_linkings']})، "
                f"استراتيجيات ({stats['strategy_alignments']})، "
                f"سمات خريج ({stats['graduate_specs']})، "
                f"مقررات ({stats['course_linkings']})، "
                f"خلايا خريطة منهج محدّثة ({stats['curriculum_cells_synced']}).",
                level=messages.SUCCESS,
            )

    @admin.action(description="2. فحص اكتمال متطلبات ومنطق البرنامج الخمسة (Validation Check)")
    def action_validate_gates(self, request, queryset):
        for spec in queryset.select_related("academic_program_id"):
            errors = validate_program_specification(spec)
            label = f"[{spec.academic_program_id.program_code} v{spec.version_number}]"
            if not errors:
                self.message_user(
                    request,
                    f"{label}: جميع بوابات منطق البرنامج الخمس مكتملة بنسبة 100%.",
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(
                    request,
                    f"{label}: توجد ({len(errors)}) متطلبات غير مستوفاة: {' ؛ '.join(errors)}",
                    level=messages.WARNING,
                )

    @admin.action(description="3. ترحيل واعتماد الموائمات النهائية إلى السجل الأكاديمي للبرنامج")
    def action_promote_to_academic_structure(self, request, queryset):
        for spec in queryset.select_related("academic_program_id"):
            errors = validate_program_specification(spec)
            if errors:
                self.message_user(
                    request,
                    f"تعذر ترحيل [{spec.academic_program_id.program_code}] قبل استيفاء المتطلبات: {' ؛ '.join(errors)}",
                    level=messages.ERROR,
                )
                continue
            counts = promote_program_specification(spec)
            self.message_user(
                request,
                f"تم ترحيل واعتماد [{spec}] إلى السجل الأكاديمي للبرنامج بنجاح "
                f"(الأهداف: {counts['objectives']} | المخرجات: {counts['pilos']} | خلايا خريطة المنهج: {counts['curriculum_cells']}).",
                level=messages.SUCCESS,
            )


@admin.register(ProjectAssessmentItem)
class ProjectAssessmentItemAdmin(_ProgramScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = (
        "program_specification",
        "display_order",
        "item_title",
        "marks_distribution",
    )
    list_editable = ("display_order", "marks_distribution")
    list_filter = ("program_specification",)
    search_fields = ("item_title", "program_specification__academic_program_id__program_name")


@admin.register(ReferenceProgram)
class ReferenceProgramAdmin(_ProgramScopedAdminMixin):
    spec_fk_field = "program_specification_id"
    list_display = (
        "__str__",
        "program_specification_id",
        "reference_type",
        "degree_type",
        "total_credit_hours",
        "objectives_count",
        "outcomes_count",
        "courses_count",
        "country",
    )
    list_filter = ("program_specification_id", "reference_type", "degree_type", "country")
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
            "بيانات الجامعة / الهيئة المرجعية ونوعها",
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
            "مقارنة الساعات والنظام ونقاط الاستفادة (ملاحق 1 و2 و4)",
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

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("program_specification_id__academic_program_id")
            .annotate(
                _obj_cnt=models.Count("reference_objective", distinct=True),
                _lo_cnt=models.Count("learning_outcomes", distinct=True),
                _crs_cnt=models.Count("course_reference_program", distinct=True),
            )
        )

    @admin.display(description="الأهداف")
    def objectives_count(self, obj):
        return getattr(obj, "_obj_cnt", obj.reference_objective.count())

    @admin.display(description="المخرجات")
    def outcomes_count(self, obj):
        return getattr(obj, "_lo_cnt", obj.learning_outcomes.count())

    @admin.display(description="المقررات")
    def courses_count(self, obj):
        return getattr(obj, "_crs_cnt", obj.course_reference_program.count())


@admin.register(ReferenceObjective)
class ReferenceObjectiveAdmin(BaseModelAdmin):
    list_display = (
        "objective_order",
        "reference_program_id",
        "spec_display",
        "short_text",
    )
    list_filter = (
        "reference_program_id__program_specification_id",
        "reference_program_id__reference_type",
        "reference_program_id",
    )
    search_fields = (
        "objective_text",
        "reference_program_id__university_name",
        "reference_program_id__program_accrediting_body",
    )

    @admin.display(description="وثيقة التوصيف")
    def spec_display(self, obj):
        return obj.reference_program_id.program_specification_id if obj.reference_program_id else "—"

    @admin.display(description="نص الهدف المرجعي")
    def short_text(self, obj):
        return (obj.objective_text or "")[:90]


@admin.register(LearningOutcomes)
class LearningOutcomesAdmin(BaseModelAdmin):
    list_display = (
        "outcome_code",
        "pilos_type",
        "reference_program_id",
        "ref_type_text",
        "short_text",
    )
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

    @admin.display(description="فئة المرجع")
    def ref_type_text(self, obj):
        return obj.reference_program_id.get_reference_type_display() if obj.reference_program_id else "—"

    @admin.display(description="نص المخرج المرجعي")
    def short_text(self, obj):
        return (obj.outcome_text or "")[:90]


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
    list_display = ("domain_name", "order")
    search_fields = ("domain_name",)


@admin.register(ObjectivesLinkingMapping)
class ObjectivesLinkingMappingAdmin(_ProgramScopedAdminMixin):
    form = ObjectivesLinkingMappingAdminForm
    spec_fk_field = "program_specification_id"
    list_display = (
        "objective_code",
        "program_specification_id",
        "program_objective",
        "matched_refs_summary",
        "linked_pilos_count",
        "short_text",
    )
    list_filter = ("program_specification_id",)
    search_fields = ("objective_code", "final_objective_version")
    filter_horizontal = ("learning_outcomes_linking_id",)
    fieldsets = (
        (
            "1. هدف البرنامج الأكاديمي والصياغة المعتمدة",
            {
                "fields": (
                    "program_specification_id",
                    "program_objective",
                    "objective_code",
                    "final_objective_version",
                ),
            },
        ),
        (
            "2. المواءمة مع أهداف الجامعات والهيئات المرجعية (ملحق 6)",
            {
                "fields": (
                    "uni_reference_objectives",
                    "standards_reference_objectives",
                )
            },
        ),
        (
            "3. الربط مع مواءمات مخرجات التعلم المشتقة (PILOs)",
            {"fields": ("learning_outcomes_linking_id",)},
        ),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("program_specification_id__academic_program_id", "program_objective")
            .prefetch_related("reference_Objective_id__reference_program_id", "learning_outcomes_linking_id")
        )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        uni_objs = list(form.cleaned_data.get("uni_reference_objectives") or [])
        std_objs = list(form.cleaned_data.get("standards_reference_objectives") or [])
        form.instance.reference_Objective_id.set(uni_objs + std_objs)

    @admin.display(description="المراجع المقابلة")
    def matched_refs_summary(self, obj):
        refs = list(obj.reference_Objective_id.all())
        uni_cnt = sum(
            1
            for r in refs
            if r.reference_program_id
            and r.reference_program_id.reference_type == ReferenceProgram.ReferenceTypes.PROGRAMS
        )
        other_cnt = len(refs) - uni_cnt
        return f"جامعات: {uni_cnt} | معايير: {other_cnt}"

    @admin.display(description="مخرجات PILOs المرتبطة")
    def linked_pilos_count(self, obj):
        return obj.learning_outcomes_linking_id.count()

    @admin.display(description="صياغة الهدف")
    def short_text(self, obj):
        return (obj.final_objective_version or "")[:80]


@admin.register(LearningOutcomesLinkingMapping)
class LearningOutcomesLinkingMappingAdmin(_ProgramScopedAdminMixin):
    form = LearningOutcomesLinkingMappingAdminForm
    spec_fk_field = "program_specification_id"
    list_display = (
        "plo_code",
        "pilos_type",
        "program_specification_id",
        "program_pilo",
        "reference_breakdown_text",
        "curriculum_coverage_text",
        "short_text",
    )
    list_filter = ("program_specification_id", "pilos_type")
    search_fields = ("plo_code", "final_version")
    fieldsets = (
        (
            "1. مخرج التعلم للبرنامج (PILO) والصياغة المعتمدة",
            {
                "fields": (
                    "program_specification_id",
                    "program_pilo",
                    "plo_code",
                    "pilos_type",
                    "final_version",
                ),
            },
        ),
        (
            "2. المواءمة مع مخرجات الجامعات المرجعية المقارنة (ملحق 3)",
            {"fields": ("uni_reference_outcomes",)},
        ),
        (
            "3. المواءمة مع المعايير الوطنية المرجعية NARS (ملحق 10)",
            {"fields": ("nars_reference_outcomes",)},
        ),
        (
            "4. المواءمة مع معايير الهيئات الدولية ABET / ACM-IEEE (ملحق 11)",
            {"fields": ("bodies_reference_outcomes",)},
        ),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("program_specification_id__academic_program_id", "program_pilo")
            .prefetch_related(
                "course_id__reference_program_id",
                "program_pilo__course_mappings",
            )
        )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        combined = (
            list(form.cleaned_data.get("uni_reference_outcomes") or [])
            + list(form.cleaned_data.get("nars_reference_outcomes") or [])
            + list(form.cleaned_data.get("bodies_reference_outcomes") or [])
        )
        form.instance.course_id.set(combined)

    @admin.display(description="المواءمات المرجعية (3 / 10 / 11)")
    def reference_breakdown_text(self, obj):
        los = list(obj.course_id.all())
        uni = sum(
            1
            for lo in los
            if lo.reference_program_id
            and lo.reference_program_id.reference_type == ReferenceProgram.ReferenceTypes.PROGRAMS
        )
        nars = sum(
            1
            for lo in los
            if lo.reference_program_id
            and lo.reference_program_id.reference_type == ReferenceProgram.ReferenceTypes.NARS
        )
        bodies = sum(
            1
            for lo in los
            if lo.reference_program_id
            and lo.reference_program_id.reference_type == ReferenceProgram.ReferenceTypes.BODIES
        )
        return f"جامعات: {uni} | NARS: {nars} | دولي: {bodies}"

    @admin.display(description="تغطية المنهج (I/M/A)")
    def curriculum_coverage_text(self, obj):
        pilo = obj.program_pilo
        if not pilo:
            return "—"
        counts = {"I": 0, "M": 0, "A": 0}
        for cm in pilo.course_mappings.all():
            code = normalize_coverage_code(cm.level)
            if code in counts:
                counts[code] += 1
        return f"I: {counts['I']} | M: {counts['M']} | A: {counts['A']}"

    @admin.display(description="صياغة المخرج")
    def short_text(self, obj):
        return (obj.final_version or "")[:75]


@admin.register(PILOStrategyAlignment)
class PILOStrategyAlignmentAdmin(_ProgramScopedAdminMixin):
    spec_fk_field = "program_specification"
    list_display = (
        "pilo",
        "program_specification",
        "teaching_count",
        "assessment_count",
    )
    list_filter = ("program_specification", "pilo__pilos_type")
    search_fields = ("pilo__plo_code", "pilo__pilos_text")
    filter_horizontal = ("teaching_strategies", "assessment_strategies")
    fieldsets = (
        ("1. وثيقة التوصيف ومخرج التعلم (PILO)", {"fields": ("program_specification", "pilo")}),
        (
            "2. استراتيجيات التدريس والتقييم المرتبطة (القسم 12)",
            {"fields": ("teaching_strategies", "assessment_strategies")},
        ),
    )

    @admin.display(description="استراتيجيات التدريس")
    def teaching_count(self, obj):
        return obj.teaching_strategies.count()

    @admin.display(description="أساليب التقييم")
    def assessment_count(self, obj):
        return obj.assessment_strategies.count()


@admin.register(GraduateSpecification)
class GraduateSpecificationAdmin(_ProgramScopedAdminMixin):
    form = GraduateSpecificationAdminForm
    spec_fk_field = "program_specification_id"
    list_display = (
        "title",
        "graduate_attribute",
        "program_specification_id",
        "linked_pilos_display",
    )
    list_filter = ("program_specification_id",)
    search_fields = ("title", "description", "graduate_attribute__attribute_code")
    filter_horizontal = ("pilos", "learning_outcomes_linking_id")
    fieldsets = (
        (
            "1. سمة ومواصفة الخريج (ملحق 8)",
            {
                "fields": (
                    "program_specification_id",
                    "graduate_attribute",
                    "title",
                    "description",
                ),
            },
        ),
        (
            "2. مواءمة السمة مع مخرجات تعلم البرنامج PILOs (ملحق 9)",
            {
                "fields": ("pilos", "learning_outcomes_linking_id"),
                "description": "عند اختيار مخرجات البرنامج (pilos) تتم مزامنة حقل مواءمات المخرجات المشتقة تلقائياً عند الحفظ.",
            },
        ),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        sync_graduate_spec_outcome_links(form.instance)

    @admin.display(description="مخرجات PILOs المرتبطة")
    def linked_pilos_display(self, obj):
        codes = [p.plo_code for p in obj.pilos.all() if p.plo_code]
        return ", ".join(codes) if codes else "—"


@admin.register(CoursesLinking)
class CoursesLinkingAdmin(_ProgramScopedAdminMixin):
    form = CoursesLinkingAdminForm
    spec_fk_field = "program_specification_id"
    inlines = [CourseLinkingCurriculumInline]
    list_display = (
        "course_code",
        "final_course_name",
        "program_specification_id",
        "program_domain",
        "ref_courses_count",
        "mapped_pilos_summary",
    )
    list_filter = ("program_specification_id", "program_domain")
    search_fields = (
        "course_code",
        "final_course_name",
        "program_course__course_code",
        "program_course__english_name",
    )
    filter_horizontal = ("course_id",)
    fieldsets = (
        (
            "1. مقرر الخطة الدراسية ومجال المعرفة",
            {
                "fields": (
                    "program_specification_id",
                    "program_course",
                    "program_domain",
                    "domain_id",
                    "course_code",
                    "final_course_name",
                ),
            },
        ),
        (
            "2. المقررات المكافئة في الجامعات المرجعية المقارنة (ملحق 5)",
            {"fields": ("course_id",)},
        ),
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related(
                "program_specification_id__academic_program_id",
                "program_course",
                "program_domain",
            )
            .prefetch_related("course_id", "courses_linking__pilo")
        )

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for del_obj in formset.deleted_objects:
            del_obj.delete()
        parent_cl = form.instance
        for inst in instances:
            if isinstance(inst, MappingPILOsWithCourse):
                if not inst.course_id and parent_cl.program_course_id:
                    inst.course = parent_cl.program_course
                inst.courses_linking_id = parent_cl
                sync_curriculum_cell_links(inst, spec=parent_cl.program_specification_id)
            if not getattr(inst, "pk", None) or not getattr(inst, "created_by_id", None):
                if request.user.is_authenticated and hasattr(inst, "created_by_id"):
                    inst.created_by = request.user
            if request.user.is_authenticated and hasattr(inst, "updated_by_id"):
                inst.updated_by = request.user
            inst.save()
        formset.save_m2m()

    @admin.display(description="المقررات المرجعية")
    def ref_courses_count(self, obj):
        return obj.course_id.count()

    @admin.display(description="تسكين PILOs (I/M/A)")
    def mapped_pilos_summary(self, obj):
        cells = list(obj.courses_linking.all())
        if not cells and obj.program_course_id:
            cells = list(
                MappingPILOsWithCourse.objects.filter(
                    course_id=obj.program_course_id
                ).select_related("pilo")
            )
        if not cells:
            return "—"
        parts = [
            f"{c.pilo.plo_code}:{normalize_coverage_code(c.level)}"
            for c in cells
            if c.pilo_id
        ]
        return " | ".join(parts) if parts else "—"


@admin.register(MappingPILOsWithCourse)
class MappingPILOsWithCourseAdmin(_ProgramScopedAdminMixin):
    form = MappingPILOsWithCourseAdminForm
    spec_fk_field = ""
    list_display = (
        "course",
        "pilo",
        "level",
        "courses_linking_id",
        "learning_outcomes_linking_id",
    )
    list_editable = ("level",)
    list_filter = (
        "level",
        "pilo__academic_program_id",
        "pilo__pilos_type",
        "course__level_number",
        "course__semester_number",
    )
    search_fields = (
        "course__course_code",
        "course__arabic_name",
        "course__english_name",
        "pilo__plo_code",
        "pilo__pilos_text",
    )
    autocomplete_fields = ("course", "pilo")
    fieldsets = (
        (
            "تسكين المقرر مع مخرج التعلم في خريطة المنهج (ملحق 14)",
            {
                "fields": ("course", "pilo", "level"),
                "description": "اختر المقرر الدراسي ومخرج التعلم (PILO) وحدد مستوى التغطية (I / M / A). يتم ربط حقول المواءمة المرجعية في توصيف البرنامج تلقائياً بالخلفية عند الحفظ.",
            },
        ),
        (
            "روابط المواءمة المرجعية في توصيف البرنامج (تُحدّث تلقائياً بالخلفية)",
            {
                "classes": ("collapse",),
                "fields": ("courses_linking_id", "learning_outcomes_linking_id"),
            },
        ),
    )

    def save_model(self, request, obj, form, change):
        sync_curriculum_cell_links(obj)
        super().save_model(request, obj, form, change)
        sync_curriculum_cell_links(obj)
