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
    Domain,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)


@admin.register(AcademicUnit)
class AcademicUnitAdmin(BaseModelAdmin):
    list_display = ("code", "arabic_name", "english_name", "unit_type_1", "unit_type_2", "parent_unit_id")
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
    fields = ("symbol", "grade_ar", "grade_en", "min_score", "max_score", "gpa_points", "is_passing", "order")
    verbose_name = "بند سلم التقدير"
    verbose_name_plural = "سلم التقديرات ودرجات النجاح للبرنامج"


@admin.register(AcademicProgram)
class AcademicProgramAdmin(BaseModelAdmin):
    list_display = (
        "program_code",
        "program_name",
        "degree_awarded",
        "passing_grade",
        "computed_credit_hours_display",
        "approval_date",
        "print_app1_button",
        "print_pdf_button",
    )
    search_fields = ("program_code", "program_name", "duration_years")
    list_filter = ("program_name", "approval_date")
    autocomplete_fields = ("academic_unit_id",)
    readonly_fields = ("total_credit_hours",)
    inlines = [ProgramGradingScaleInline]

    def computed_credit_hours_display(self, obj):
        hours = obj.total_credit_hours
        if hours is not None:
            return format_html(
                '<span style="font-weight:bold; color:#1e3a8a;">{} ساعة</span>', hours
            )
        return format_html('<span style="color:#9ca3af;">— لم تُحسب بعد —</span>')

    computed_credit_hours_display.short_description = "إجمالي الساعات المعتمدة"

    def print_app1_button(self, obj):
        url = reverse("print_app1_program", args=[obj.pk])
        return format_html(
            '<a class="button" style="background: linear-gradient(135deg, #059669, #10b981); color: white; padding: 6px 12px; border-radius: 5px; font-weight: bold; text-decoration: none; display: inline-block; box-shadow: 0 2px 4px rgba(0,0,0,0.15);" href="{}" target="_blank">📄 طباعة مخرجات APP1</a>',
            url,
        )

    print_app1_button.short_description = "طباعة مخرجات APP1"

    def print_pdf_button(self, obj):
        spec = obj.program_specification.first()
        if spec:
            url = reverse("print_program_specification", args=[spec.pk])
            return format_html(
                '<a class="button" style="background: linear-gradient(135deg, #1e3a8a, #2563eb); color: white; padding: 6px 12px; border-radius: 5px; font-weight: bold; text-decoration: none; display: inline-block; box-shadow: 0 2px 4px rgba(0,0,0,0.15);" href="{}" target="_blank">📑 توصيف CAQA (App2)</a>',
                url,
            )
        return format_html('<span style="color: #94a3b8; font-size: 11px;">لا يوجد توصيف App2</span>')

    print_pdf_button.short_description = "توصيف CAQA (App2)"


class CourseAdminForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "elective_group" in self.fields:
            try:
                self.fields["elective_group"].choices = Course.get_elective_group_choices()
            except Exception:
                pass

    def clean(self):
        cleaned_data = super().clean()
        ctype = (cleaned_data.get("course_type_1") or "").strip()
        is_elective = bool(cleaned_data.get("is_elective"))
        if "اختياري" in ctype or ctype.lower() == "optional":
            is_elective = True
            cleaned_data["is_elective"] = True

        elective_group = cleaned_data.get("elective_group")
        if is_elective:
            if not elective_group:
                if "(1)" in ctype:
                    elective_group = 1
                    cleaned_data["elective_group"] = 1
                elif "(2)" in ctype:
                    elective_group = 2
                    cleaned_data["elective_group"] = 2
                else:
                    self.add_error(
                        "elective_group",
                        "يرجى اختيار المجموعة الاختيارية (اختياري 1 أو اختياري 2) للمقرر الاختياري.",
                    )
        else:
            cleaned_data["elective_group"] = None
        return cleaned_data


class CourseOfferingInline(admin.TabularInline):
    model = CourseOffering
    extra = 0
    fields = ("study_plan", "academic_level", "domain", "semester_number")
    verbose_name = "تسكين المقرر في الخطة الدراسية"
    verbose_name_plural = "تسكين المقرر في الخطط الدراسية"


@admin.register(Course)
class CourseAdmin(BaseModelAdmin):
    form = CourseAdminForm
    inlines = [CourseOfferingInline]
    list_display = (
        "course_code",
        "english_name",
        "arabic_name",
        "level_number",
        "semester_number",
        "domain",
        "order_in_domain",
        "credit_hours",
        "is_elective",
        "elective_group",
        "pre_request",
    )
    search_fields = (
        "course_code",
        "english_name",
        "arabic_name",
        "category_type_2",
        "term_type_3",
    )
    list_filter = (
        "level_number",
        "semester_number",
        "domain",
        "is_elective",
        "elective_group",
        "course_type_1",
        "category_type_2",
    )
    autocomplete_fields = ("pre_request", "course_request")
    fieldsets = (
        (
            "البيانات الأساسية للمقرر",
            {
                "fields": (
                    "english_name",
                    "arabic_name",
                    "course_code",
                    "description",
                    "prepared_by",
                    "approved_by",
                )
            },
        ),
        (
            "المستوى والمجال المعرفي",
            {
                "fields": (
                    "level_number",
                    "semester_number",
                    "domain",
                    "order_in_domain",
                    "term_type_3",
                )
            },
        ),
        (
            "التصنيف الأكاديمي والمقررات الاختيارية",
            {
                "fields": (
                    "category_type_2",
                    "course_type_1",
                    "is_elective",
                    "elective_group",
                )
            },
        ),
        (
            "الساعات المعتمدة وساعات الاتصال",
            {
                "fields": (
                    "credit_hours",
                    "lecture_hours",
                    "tutorial_hours",
                    "practical_hours",
                    "lab_hours",
                    "training_hours",
                    "passing_score",
                )
            },
        ),
        (
            "المتطلبات السابقة والمصاحبة",
            {
                "fields": (
                    "pre_request",
                    "course_request",
                    "order",
                )
            },
        ),
    )

    class Media:
        js = ("js/course_code_generator.js",)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        obj = form.instance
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
                dom = obj.domain or Domain.objects.filter(
                    academic_program_id=target_plan.academic_program_id
                ).order_by("order").first()
                if lvl and dom:
                    CourseOffering.objects.create(
                        course=obj,
                        study_plan=target_plan,
                        academic_level=lvl,
                        domain=dom,
                        semester_number=obj.semester_number,
                    )
                    self.message_user(
                        request,
                        f"تم تسكين المقرر ({obj.course_code}) تلقائياً في الخطة الدراسية: {target_plan.study_name}",
                        level=messages.INFO,
                    )
        elif change and obj.course_offering.count() == 1 and not any(fs.has_changed() for fs in formsets):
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
class ProgramObjectiveAdmin(BaseModelAdmin):
    list_display = ("objective_id", "academic_program_id", "objective_text")
    search_fields = ("objective_id", "objective_text", "academic_program_id__program_code")
    list_filter = ("academic_program_id",)


@admin.register(ProgramPILOs)
class ProgramPILOsAdmin(BaseModelAdmin):
    list_display = ("plo_code", "domain_name", "academic_program_id", "pilos_text", "print_pilos_button")
    search_fields = ("plo_code", "pilos_type", "pilos_text")
    list_filter = ("academic_program_id", "pilos_type")
    autocomplete_fields = ("academic_program_id",)
    filter_horizontal = ("objectives",)

    class Media:
        js = ("js/pilo_domain_helper.js",)

    def print_pilos_button(self, obj):
        if obj.academic_program_id:
            url = reverse("print_app1_program", args=[obj.academic_program_id.pk])
            return format_html(
                '<a class="button" style="background: linear-gradient(135deg, #059669, #10b981); color: white; padding: 4px 10px; border-radius: 4px; font-weight: bold; text-decoration: none; display: inline-block;" href="{}" target="_blank">📄 طباعة مخرجات البرنامج</a>',
                url,
            )
        return "—"

    print_pilos_button.short_description = "طباعة مخرجات APP1"


@admin.register(GraduateAttribute)
class GraduateAttributeAdmin(BaseModelAdmin):
    list_display = ("attribute_code", "attribute_name", "academic_program_id")
    search_fields = ("attribute_code", "attribute_name", "description")
    list_filter = ("academic_program_id",)


@admin.register(AcademicLevel)
class AcademicLevelAdmin(BaseModelAdmin):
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
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.instruments_used:
            raw = self.instance.instruments_used
            known_codes = [c[0] for c in self.INSTRUMENT_CHOICES]
            selected = [c for c in known_codes if c in raw]
            if not selected and raw:
                selected = [p.strip() for p in raw.split(",") if p.strip()]
            self.initial["instruments_used"] = selected

    def clean_instruments_used(self):
        val = self.cleaned_data.get("instruments_used")
        if isinstance(val, (list, tuple)):
            return ", ".join(val)
        return val or ""


@admin.register(ProgramAssessment)
class ProgramAssessmentAdmin(BaseModelAdmin):
    form = ProgramAssessmentForm
    list_display = ("assessment_type", "academic_program_id", "sample", "instruments_used")
    list_filter = ("assessment_type", "sample", "academic_program_id")
    search_fields = ("assessment_type", "sample", "instruments_used")


@admin.register(FacilityRequired)
class FacilityRequiredAdmin(BaseModelAdmin):
    list_display = ("facility_type", "facility_name", "academic_program_id")
    list_filter = ("facility_type", "academic_program_id")
    search_fields = ("facility_name", "facility_type")


@admin.register(Domain)
class DomainAdmin(BaseModelAdmin):
    list_display = ("theme_code", "domain_name", "order", "academic_program_id")
    list_filter = ("academic_program_id", "theme_code")
    search_fields = ("theme_code", "domain_name")


@admin.register(CourseOffering)
class CourseOfferingAdmin(BaseModelAdmin):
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
class TeachingStrategyAdmin(BaseModelAdmin):
    list_display = ("teaching_strategy_name", "academic_program_id", "order", "short_desc")
    list_filter = ("academic_program_id",)
    search_fields = ("teaching_strategy_name", "teaching_strategy_description")

    @admin.display(description="وصف الاستراتيجية")
    def short_desc(self, obj):
        return (obj.teaching_strategy_description or "")[:80]


@admin.register(AssessmentStrategy)
class AssessmentStrategyAdmin(BaseModelAdmin):
    list_display = ("assessment_strategy_name", "academic_program_id", "order", "short_desc")
    list_filter = ("academic_program_id",)
    search_fields = ("assessment_strategy_name", "assessment_strategy_description")

    @admin.display(description="وصف أسلوب التقييم")
    def short_desc(self, obj):
        return (obj.assessment_strategy_description or "")[:80]


@admin.register(ProgramPolicy)
class ProgramPolicyAdmin(BaseModelAdmin):
    list_display = ("policy_title", "academic_program_id", "order", "short_text")
    list_filter = ("academic_program_id",)
    search_fields = ("policy_title", "policy_text")

    @admin.display(description="نص السياسة")
    def short_text(self, obj):
        return (obj.policy_text or "")[:80]


class StudyPlanOfferingInline(admin.TabularInline):
    model = CourseOffering
    extra = 0
    fields = ("academic_level", "semester_number", "course", "domain", "order")
    autocomplete_fields = ("course", "domain")
    verbose_name = "مقرر في الخطة"
    verbose_name_plural = "مقررات الخطة الدراسية"


@admin.register(StudyPlan)
class StudyPlanAdmin(BaseModelAdmin):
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
    search_fields = ("study_name", "academic_program_id__program_name", "academic_program_id__program_code")
    inlines = [StudyPlanOfferingInline]

    @admin.display(description="عدد المقررات")
    def courses_count(self, obj):
        return obj.study_plan_offering.count()

    @admin.display(description="معاينة الخطة")
    def print_plan_button(self, obj):
        if obj.academic_program_id_id:
            url = reverse("print_app1_program", args=[obj.academic_program_id_id])
            return format_html(
                '<a class="button" style="background:#059669;color:#fff;padding:4px 10px;border-radius:4px;text-decoration:none;font-weight:bold;" href="{}" target="_blank">📄 طباعة الخطة</a>',
                url,
            )
        return "—"


@admin.register(PromisingJob)
class PromisingJobAdmin(BaseModelAdmin):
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

    def short_description(self, obj):
        if obj.job_description:
            text = obj.job_description[:80]
            return f"{text}..." if len(obj.job_description) > 80 else text
        return "—"

    short_description.short_description = "وصف مختصر"


@admin.register(ProgramGradingScale)
class ProgramGradingScaleAdmin(BaseModelAdmin):
    list_display = (
        "academic_program_id",
        "symbol",
        "grade_ar",
        "grade_en",
        "min_score",
        "max_score",
        "gpa_points",
        "is_passing",
    )
    list_filter = ("academic_program_id", "is_passing")
    search_fields = ("symbol", "grade_ar", "grade_en", "academic_program_id__program_name", "academic_program_id__program_code")
    autocomplete_fields = ("academic_program_id",)
