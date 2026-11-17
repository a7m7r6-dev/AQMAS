from django import forms
from django.contrib import admin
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
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)


@admin.register(AcademicUnit)
class AcademicUnitAdmin(BaseModelAdmin):
    list_display = ("code", "english_name", "unit_type_1", "unit_type_2")
    search_fields = (
        "code",
        "english_name",
        "arabic_name",
        "unit_type_1",
        "unit_type_2",
    )
    list_filter = ("unit_type_1", "unit_type_2")


@admin.register(AcademicProgram)
class AcademicProgramAdmin(BaseModelAdmin):
    list_display = (
        "program_code",
        "program_name",
        "degree_awarded",
        "computed_credit_hours_display",
        "approval_date",
        "print_app1_button",
        "print_pdf_button",
    )
    search_fields = ("program_code", "program_name", "duration_years")
    list_filter = ("program_name", "approval_date")
    autocomplete_fields = ("academic_unit_id",)
    readonly_fields = ("total_credit_hours",)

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


@admin.register(Course)
class CourseAdmin(BaseModelAdmin):
    form = CourseAdminForm
    list_display = (
        "course_code",
        "english_name",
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

    class Media:
        js = ("js/course_code_generator.js",)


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
        ("Questionnaire", "Questionnaire (استبانة)"),
        ("Meetings", "Meetings (اجتماعات)"),
        ("Self - assessment tools + report", "Self - assessment tools + report (أدوات تقييم ذاتي + تقرير)"),
        ("Interviews", "Interviews (مقابلات)"),
        ("Workshops", "Workshops (ورش عمل)"),
    ]
    instruments_used = forms.MultipleChoiceField(
        choices=INSTRUMENT_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="أدوات التقييم المستخدمة (Multi-Choice)",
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
    list_filter = ("study_plan", "academic_level", "domain")
    search_fields = (
        "course__course_code",
        "course__arabic_name",
        "course__english_name",
        "name",
    )
    autocomplete_fields = ("course", "domain")


OTHER_MODELS = [
    AcademicUnitObjective,
    ProgramObjective,
    GraduateAttribute,
    ProgramPolicy,
    TeachingStrategy,
    AssessmentStrategy,
    StudyPlan,
]

for model in OTHER_MODELS:
    try:
        admin.site.register(model, BaseModelAdmin)
    except admin.sites.AlreadyRegistered:
        pass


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
