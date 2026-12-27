from django import forms
from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from core.admin import BaseModelAdmin

from .models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    CourseOffering,
    CurriculumMap,
    Domain,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    ProgramProjectAssessment,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)


class ReadOnlyPromotedAdminMixin:
    """حماية جداول السجل الأكاديمي المُرحَّلة من التعديل اليدوي في Django Admin."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AcademicUnit)
class AcademicUnitAdmin(BaseModelAdmin):
    list_display = (
        "code",
        "arabic_name",
        "english_name",
        "unit_type_1",
        "unit_type_2",
        "parent_unit_id",
    )
    search_fields = (
        "code",
        "english_name",
        "arabic_name",
        "unit_type_1",
        "unit_type_2",
    )
    list_filter = ("unit_type_1", "unit_type_2")
    autocomplete_fields = ("parent_unit_id",)


class ProgramGradingScaleInline(admin.TabularInline):
    model = ProgramGradingScale
    extra = 0
    max_num = 0
    can_delete = False
    readonly_fields = ("grade_ar", "grade_en", "min_score", "max_score", "is_passing", "order")
    fields = (
        "grade_ar",
        "grade_en",
        "min_score",
        "max_score",
        "is_passing",
        "order",
    )
    verbose_name = "بند سلم التقدير"
    verbose_name_plural = "سلم التقديرات ودرجات النجاح للبرنامج (مُرحَّل للقراءة فقط)"

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AcademicProgram)
class AcademicProgramAdmin(BaseModelAdmin):
    list_display = (
        "program_code",
        "program_name",
        "academic_unit_id",
        "degree_awarded",
        "passing_grade",
        "total_credit_hours",
        "approval_date",
        "print_actions",
    )
    search_fields = ("program_code", "program_name", "duration_years")
    list_filter = ("academic_unit_id", "approval_date")
    autocomplete_fields = ("academic_unit_id",)
    readonly_fields = ("total_credit_hours", "created", "updated")
    inlines = [ProgramGradingScaleInline]

    @admin.display(description="المعاينة والطباعة والتصدير")
    def print_actions(self, obj):
        setup_url = reverse("academic_structure:program_setup", args=[obj.pk])
        ar_url = reverse("academic_structure:program_specification_ar_detail", args=[obj.pk])
        en_url = reverse("academic_structure:program_specification_detail", args=[obj.pk])
        pdf_url = reverse("academic_structure:program_specification_ar_pdf", args=[obj.pk])
        app1_url = reverse("academic_structure:print_academic_program", args=[obj.pk])
        spec = obj.program_specification.order_by("-is_active", "-pk").first()
        if spec:
            wizard_url = reverse("program_specs:wizard_step", args=[spec.pk, 1])
            docx_url = reverse("export_program_specification", args=[spec.pk])
            return format_html(
                '<a class="button" style="background:#1e4d7b;color:#fff;font-weight:700;" href="{}">الهيكل والخطة الدراسية</a> '
                '<a class="button" style="background:#059669;color:#fff;font-weight:700;" href="{}">ورشة توصيف البرنامج</a> '
                '<a class="button" href="{}" target="_blank">التوصيف (عربي)</a> '
                '<a class="button" href="{}" target="_blank">التوصيف (EN)</a> '
                '<a class="button" href="{}" target="_blank">تحميل PDF</a> '
                '<a class="button" href="{}">تصدير Word</a> '
                '<a class="button" href="{}" target="_blank">سجل الخطة والمخرجات</a>',
                setup_url,
                wizard_url,
                ar_url,
                en_url,
                pdf_url,
                docx_url,
                app1_url,
            )
        return format_html(
            '<a class="button" style="background:#1e4d7b;color:#fff;font-weight:700;" href="{}">الهيكل والخطة الدراسية</a> '
            '<a class="button" href="{}" target="_blank">التوصيف (عربي)</a> '
            '<a class="button" href="{}" target="_blank">التوصيف (EN)</a> '
            '<a class="button" href="{}" target="_blank">تحميل PDF</a> '
            '<a class="button" href="{}" target="_blank">سجل الخطة والمخرجات</a>',
            setup_url,
            ar_url,
            en_url,
            pdf_url,
            app1_url,
        )


class CourseAdminForm(forms.ModelForm):
    class Meta:
        model = Course
        exclude = ("created_by", "updated_by", "order")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "parent_elective_course" in self.fields:
            qs = Course.objects.filter(
                elective_mode=Course.ElectiveMode.PLAN_SLOT
            ).order_by("level_number", "semester_number", "course_code")
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            self.fields["parent_elective_course"].queryset = qs
            self.fields["parent_elective_course"].empty_label = (
                "--------- اختر المقرر الاختياري في الخطة ---------"
            )

    def clean(self):
        cleaned_data = super().clean()
        elective_mode = cleaned_data.get("elective_mode")
        parent = cleaned_data.get("parent_elective_course")

        if elective_mode == Course.ElectiveMode.ELECTIVE_OPTION:
            if not parent:
                self.add_error(
                    "parent_elective_course",
                    "يرجى اختيار المقرر الاختياري التابع له في الخطة الدراسية.",
                )
            elif self.instance and self.instance.pk and parent.pk == self.instance.pk:
                self.add_error(
                    "parent_elective_course",
                    "لا يمكن ربط المقرر الاختياري بنفسه.",
                )
            elif parent.elective_mode != Course.ElectiveMode.PLAN_SLOT:
                self.add_error(
                    "parent_elective_course",
                    "المقرر المختار يجب أن يكون بوضع (اختياري يظهر في الخطة الدراسية).",
                )
        else:
            cleaned_data["parent_elective_course"] = None

        return cleaned_data


class CourseOfferingInline(admin.TabularInline):
    model = CourseOffering
    extra = 0
    max_num = 0
    can_delete = False
    fields = ("study_plan",)
    verbose_name = "تسكين المقرر في الخطة الدراسية"
    verbose_name_plural = "تسكين المقرر في الخطط الدراسية"


class CourseCurriculumMapInline(admin.TabularInline):
    model = CurriculumMap
    fk_name = "course"
    extra = 0
    max_num = 0
    can_delete = False
    fields = ("study_plan", "pilo", "level")
    autocomplete_fields = ("pilo",)
    verbose_name = "تسكين مع مخرج تعلم (PILO)"
    verbose_name_plural = "تسكين المقرر في خريطة المنهج الشاملة (I / P / M/A)"


@admin.register(Course)
class CourseAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    form = CourseAdminForm
    inlines = [CourseOfferingInline, CourseCurriculumMapInline]
    exclude = ("created_by", "updated_by", "order")
    readonly_fields = ("credit_hours", "created", "updated")
    list_display = (
        "course_code",
        "english_name",
        "arabic_name",
        "level_number",
        "semester_number",
        "domain",
        "credit_hours",
        "course_type",
        "course_source",
        "course_nature",
        "elective_mode",
        "mapped_pilos_text",
        "pre_request",
    )
    search_fields = (
        "course_code",
        "english_name",
        "arabic_name",
        "description",
    )
    list_filter = (
        "level_number",
        "semester_number",
        "domain",
        "course_type",
        "course_source",
        "course_nature",
        "elective_mode",
    )
    autocomplete_fields = ("pre_request", "course_request")
    fieldsets = (
        (
            "البيانات الأساسية",
            {
                "fields": (
                    "english_name",
                    "arabic_name",
                    "course_code",
                    "description",
                )
            },
        ),
        (
            "تصنيف المقرر والاختياري",
            {
                "fields": (
                    "course_type",
                    "course_source",
                    "course_nature",
                    "elective_mode",
                    "parent_elective_course",
                )
            },
        ),
        (
            "الساعات التدريسية والمعتمدة",
            {
                "fields": (
                    "lecture_hours",
                    "practical_hours",
                    "tutorial_hours",
                    "training_hours",
                    "credit_hours",
                )
            },
        ),
        (
            "المستوى والمجال والمتطلبات",
            {
                "fields": (
                    "level_number",
                    "semester_number",
                    "domain",
                    "order_in_domain",
                    "pre_request",
                    "course_request",
                )
            },
        ),
    )

    class Media:
        js = ("js/course_admin.js",)

    @admin.display(description="تسكين PILOs")
    def mapped_pilos_text(self, obj):
        cells = list(
            obj.curriculum_maps.filter(study_plan__is_active=True).select_related("pilo")
        )
        if not cells:
            cells = list(obj.curriculum_maps.all().select_related("pilo"))
        if not cells:
            return "—"
        return " | ".join(
            f"{c.pilo.plo_code}:{c.level}"
            for c in cells
            if c.pilo_id
        )

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for del_obj in formset.deleted_objects:
            del_obj.delete()
        for inst in instances:
            if not getattr(inst, "pk", None) or not getattr(inst, "created_by_id", None):
                if request.user.is_authenticated and hasattr(inst, "created_by_id"):
                    inst.created_by = request.user
            if request.user.is_authenticated and hasattr(inst, "updated_by_id"):
                inst.updated_by = request.user
            inst.save()
        formset.save_m2m()

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        obj = form.instance
        if obj.elective_mode == Course.ElectiveMode.ELECTIVE_OPTION:
            return
        if not obj.course_offering.exists():
            target_plan = None
            if obj.domain and obj.domain.academic_program_id:
                target_plan = (
                    StudyPlan.objects.filter(
                        academic_program_id=obj.domain.academic_program_id
                    )
                    .order_by("-is_active", "pk")
                    .first()
                )
            elif StudyPlan.objects.filter(is_active=True).count() == 1:
                target_plan = StudyPlan.objects.filter(is_active=True).first()
            elif StudyPlan.objects.count() == 1:
                target_plan = StudyPlan.objects.first()

            if target_plan:
                lvl = AcademicLevel.objects.filter(
                    level_number=str(obj.level_number),
                    semester_number=str(obj.semester_number),
                ).first()
                if lvl:
                    CourseOffering.objects.create(
                        course=obj,
                        study_plan=target_plan,
                        academic_level=lvl,
                        domain=obj.domain,
                        semester_number=obj.semester_number,
                    )
                    self.message_user(
                        request,
                        f"تم تسكين المقرر ({obj.course_code}) تلقائياً في الخطة الدراسية: {target_plan.study_name}",
                        level=messages.INFO,
                    )
        elif change and obj.course_offering.count() == 1 and not any(
            fs.has_changed() for fs in formsets if fs.model is CourseOffering
        ):
            off = obj.course_offering.first()
            lvl = AcademicLevel.objects.filter(
                level_number=str(obj.level_number),
                semester_number=str(obj.semester_number),
            ).first()
            updated = False
            if lvl and off.academic_level_id != lvl.pk:
                off.academic_level = lvl
                updated = True
            if off.semester_number != obj.semester_number:
                off.semester_number = obj.semester_number
                updated = True
            if obj.domain_id and off.domain_id != obj.domain_id:
                off.domain = obj.domain
                updated = True
            if updated:
                off.save()


@admin.register(ProgramObjective)
class ProgramObjectiveAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("objective_id", "academic_program_id", "objective_text", "order")
    search_fields = ("objective_id", "objective_text", "academic_program_id__program_code")
    list_filter = ("academic_program_id",)


class PILOCurriculumMapInline(admin.TabularInline):
    model = CurriculumMap
    fk_name = "pilo"
    extra = 0
    max_num = 0
    can_delete = False
    fields = ("study_plan", "course", "level")
    autocomplete_fields = ("course",)
    verbose_name = "مقرر محقق لهذا المخرج"
    verbose_name_plural = "تسكين المقررات المحققة لهذا المخرج في خريطة المنهج (I / P / M/A)"


@admin.register(ProgramPILOs)
class ProgramPILOsAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    inlines = [PILOCurriculumMapInline]
    list_display = (
        "plo_code",
        "domain_name",
        "academic_program_id",
        "curriculum_coverage_text",
        "pilos_text",
        "print_pilos_button",
    )
    search_fields = ("plo_code", "pilos_type", "pilos_text")
    list_filter = ("academic_program_id", "pilos_type")
    autocomplete_fields = ("academic_program_id",)
    filter_horizontal = ("objectives",)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("academic_program_id")
            .prefetch_related("curriculum_maps")
        )

    @admin.display(description="تغطية المنهج (I/P/M/A)")
    def curriculum_coverage_text(self, obj):
        counts = {"I": 0, "P": 0, "M/A": 0}
        approved_cells = [
            cm for cm in obj.curriculum_maps.all() if cm.study_plan_id
        ]
        for cm in approved_cells:
            if cm.level in counts:
                counts[cm.level] += 1
        return f"I: {counts['I']} | P: {counts['P']} | M/A: {counts['M/A']}"

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for del_obj in formset.deleted_objects:
            del_obj.delete()
        for inst in instances:
            if not getattr(inst, "pk", None) or not getattr(inst, "created_by_id", None):
                if request.user.is_authenticated and hasattr(inst, "created_by_id"):
                    inst.created_by = request.user
            if request.user.is_authenticated and hasattr(inst, "updated_by_id"):
                inst.updated_by = request.user
            inst.save()
        formset.save_m2m()

    @admin.display(description="معاينة المخرجات")
    def print_pilos_button(self, obj):
        if obj.academic_program_id:
            url = reverse("academic_structure:print_academic_program", args=[obj.academic_program_id.pk])
            return format_html(
                '<a class="button" href="{}" target="_blank">طباعة المخرجات</a>',
                url,
            )
        return "—"


@admin.register(GraduateAttribute)
class GraduateAttributeAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("attribute_code", "attribute_name", "academic_program_id", "order")
    search_fields = ("attribute_code", "attribute_name", "description")
    list_filter = ("academic_program_id",)


@admin.register(AcademicLevel)
class AcademicLevelAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = (
        "level_code",
        "level_number",
        "academic_year_name",
        "semester_name",
        "semester_number",
    )
    search_fields = (
        "level_code",
        "level_number",
        "semester_number",
        "academic_year_name",
    )
    list_filter = ("level_number", "academic_year_name", "semester_number")


class ProgramAssessmentForm(forms.ModelForm):
    INSTRUMENT_CHOICES = [
        ("Questionnaire", "استبانة (Questionnaire)"),
        ("Meetings", "اجتماعات (Meetings)"),
        ("Self - assessment tools + report", "أدوات تقييم ذاتي وتقرير (Self-assessment tools + report)"),
        ("Interviews", "مقابلات (Interviews)"),
        ("Workshops", "ورش عمل (Workshops)"),
    ]
    instruments_used = forms.MultipleChoiceField(
        choices=INSTRUMENT_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="أدوات التقييم المستخدمة (اختيار متعدد)",
    )

    class Meta:
        model = ProgramAssessment
        exclude = ("created_by", "updated_by")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.instruments_used:
            raw = self.instance.instruments_used
            norm_raw = raw.replace("Self-assessment", "Self - assessment").lower()
            selected = [
                code
                for code, _lbl in self.INSTRUMENT_CHOICES
                if code.lower() in norm_raw
            ]
            if not selected and raw:
                selected = [p.strip() for p in raw.split(",") if p.strip()]
            self.initial["instruments_used"] = selected

    def clean_instruments_used(self):
        val = self.cleaned_data.get("instruments_used")
        if isinstance(val, (list, tuple)):
            return ", ".join(val)
        return val or ""


@admin.register(ProgramAssessment)
class ProgramAssessmentAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    form = ProgramAssessmentForm
    list_display = ("assessment_type", "academic_program_id", "sample", "instruments_used")
    list_filter = ("assessment_type", "sample", "academic_program_id")
    search_fields = ("assessment_type", "sample", "instruments_used")


@admin.register(FacilityRequired)
class FacilityRequiredAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("facility_type", "facility_name", "academic_program_id")
    list_filter = ("facility_type", "academic_program_id")
    search_fields = ("facility_name", "facility_type")


@admin.register(Domain)
class DomainAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("theme_code", "domain_name", "order", "academic_program_id")
    list_filter = ("academic_program_id", "theme_code")
    search_fields = ("theme_code", "domain_name")


@admin.register(CourseOffering)
class CourseOfferingAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = (
        "course",
        "study_plan",
        "academic_level",
        "domain",
        "semester_number",
        "is_elective",
    )
    list_filter = ("study_plan", "academic_level", "domain", "semester_number")
    search_fields = (
        "course__course_code",
        "course__arabic_name",
        "course__english_name",
        "study_plan__study_name",
    )
    autocomplete_fields = ("course", "domain")


@admin.register(AcademicUnitObjective)
class AcademicUnitObjectiveAdmin(BaseModelAdmin):
    list_display = ("objective_code", "academic_unit_id", "short_text", "order")
    list_filter = ("academic_unit_id",)
    search_fields = ("objective_code", "objective_text", "academic_unit_id__arabic_name")

    @admin.display(description="نص الهدف")
    def short_text(self, obj):
        return (obj.objective_text or "")[:80]


@admin.register(TeachingStrategy)
class TeachingStrategyAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("teaching_strategy_name", "academic_program_id", "order", "short_desc")
    list_filter = ("academic_program_id",)
    search_fields = ("teaching_strategy_name", "teaching_strategy_description")

    @admin.display(description="وصف الاستراتيجية")
    def short_desc(self, obj):
        return (obj.teaching_strategy_description or "")[:80]


@admin.register(AssessmentStrategy)
class AssessmentStrategyAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("assessment_strategy_name", "academic_program_id", "order", "short_desc")
    list_filter = ("academic_program_id",)
    search_fields = ("assessment_strategy_name", "assessment_strategy_description")

    @admin.display(description="وصف أسلوب التقييم")
    def short_desc(self, obj):
        return (obj.assessment_strategy_description or "")[:80]


@admin.register(ProgramPolicy)
class ProgramPolicyAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("policy_title", "academic_program_id", "order", "short_text")
    list_filter = ("academic_program_id",)
    search_fields = ("policy_title", "policy_text")

    @admin.display(description="نص السياسة")
    def short_text(self, obj):
        return (obj.policy_text or "")[:80]


class StudyPlanOfferingInline(admin.TabularInline):
    model = CourseOffering
    extra = 0
    max_num = 0
    can_delete = False
    fields = ("academic_level", "semester_number", "course", "domain", "order")
    autocomplete_fields = ("course", "domain")
    verbose_name = "مقرر في الخطة"
    verbose_name_plural = "مقررات الخطة الدراسية"


@admin.register(StudyPlan)
class StudyPlanAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = (
        "study_name",
        "academic_program_id",
        "start_year",
        "total_credit_hours",
        "courses_count",
        "is_active",
        "print_plan_button",
    )
    list_filter = ("academic_program_id", "is_active", "start_year")
    search_fields = (
        "study_name",
        "academic_program_id__program_name",
        "academic_program_id__program_code",
    )
    inlines = [StudyPlanOfferingInline]

    @admin.display(description="عدد المقررات")
    def courses_count(self, obj):
        return obj.study_plan_offering.exclude(
            course__elective_mode=Course.ElectiveMode.ELECTIVE_OPTION
        ).count()

    @admin.display(description="معاينة الخطة")
    def print_plan_button(self, obj):
        if obj.academic_program_id_id:
            url = reverse("academic_structure:print_academic_program", args=[obj.academic_program_id_id])
            return format_html(
                '<a class="button" href="{}" target="_blank">طباعة الخطة</a>',
                url,
            )
        return "—"


@admin.register(PromisingJob)
class PromisingJobAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = (
        "job_title",
        "academic_program_id",
        "job_order",
        "short_description",
    )
    list_filter = ("academic_program_id",)
    search_fields = ("job_title", "job_description")
    ordering = ("academic_program_id", "job_order", "job_title")
    autocomplete_fields = ("academic_program_id",)

    @admin.display(description="وصف مختصر")
    def short_description(self, obj):
        if obj.job_description:
            text = obj.job_description[:80]
            return f"{text}..." if len(obj.job_description) > 80 else text
        return "—"


@admin.register(ProgramGradingScale)
class ProgramGradingScaleAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = (
        "academic_program_id",
        "grade_ar",
        "grade_en",
        "min_score",
        "max_score",
        "is_passing",
    )
    list_filter = ("academic_program_id", "is_passing")
    search_fields = (
        "grade_ar",
        "grade_en",
        "academic_program_id__program_name",
        "academic_program_id__program_code",
    )
    autocomplete_fields = ("academic_program_id",)


@admin.register(CurriculumMap)
class CurriculumMapAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("academic_program", "study_plan", "course", "pilo", "level")
    list_filter = ("academic_program", "level")
    search_fields = ("course__course_code", "pilo__plo_code", "academic_program__program_code")


@admin.register(ProgramProjectAssessment)
class ProgramProjectAssessmentAdmin(ReadOnlyPromotedAdminMixin, BaseModelAdmin):
    list_display = ("academic_program", "display_order", "item_title", "marks_distribution")
    list_filter = ("academic_program",)
    search_fields = ("item_title", "academic_program__program_code")
