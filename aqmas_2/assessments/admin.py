from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from assessments.views import import_grading_excel_file
from core.admin import BaseModelAdmin
from core.services import validate_assessment

from .models import (
    AcademicTerm,
    AcademicYear,
    Question,
    QuestionMark,
    SingleAssessment,
    Student,
)


class SingleAssessmentAdminForm(forms.ModelForm):
    import_excel_file = forms.FileField(
        required=False,
        label="استيراد كشف درجات الطلاب من ملف Excel (.xlsx)",
        help_text="اختياري: ارفع ملف Excel المصدّر من النظام ثم اضغط حفظ لاستيراد درجات الطلاب آلياً.",
    )

    class Meta:
        model = SingleAssessment
        exclude = ("created_by", "updated_by")


class QuestionInline(admin.TabularInline):
    model = Question
    extra = 1
    show_change_link = True
    fields = (
        "question_number",
        "question_name",
        "course_outcome",
        "bloom_level",
        "maximum_mark",
        "theoretical_topic",
    )
    verbose_name = "سؤال اختبار"
    verbose_name_plural = "أسئلة الاختبار وجدول المواصفات"


class QuestionMarkInlineForQuestion(admin.TabularInline):
    model = QuestionMark
    fk_name = "question_id"
    extra = 1
    fields = ("student_id", "question_mark")
    autocomplete_fields = ("student_id",)
    verbose_name = "درجة طالب"
    verbose_name_plural = "درجات الطلاب في هذا السؤال"


class QuestionMarkInlineForStudent(admin.TabularInline):
    model = QuestionMark
    fk_name = "student_id"
    extra = 0
    fields = ("question_id", "question_mark")
    verbose_name = "درجة سؤال"
    verbose_name_plural = "درجات الطالب التفصيلية في الأسئلة"


@admin.register(SingleAssessment)
class SingleAssessmentAdmin(BaseModelAdmin):
    form = SingleAssessmentAdminForm
    inlines = [QuestionInline]
    list_display = (
        "exam_name",
        "course_id",
        "academic_year_id",
        "academic_term_id",
        "professor_id",
        "total_of_questions",
        "total_of_marks",
        "print_and_export_buttons",
    )
    search_fields = (
        "course_id__course_code",
        "course_id__english_name",
        "exam_name",
        "academic_term_id__term_name",
        "academic_year_id__year_title",
    )
    list_filter = (
        "academic_year_id",
        "academic_term_id",
        "academic_program_id",
        "course_id",
        "professor_id",
    )
    autocomplete_fields = ("course_id", "academic_program_id")
    filter_horizontal = ("theoretical_topic_id",)
    actions = ("action_validate_assessment",)
    fieldsets = (
        (
            "البيانات الأساسية للاختبار / أداة التقييم",
            {
                "fields": (
                    "exam_name",
                    "exam_type",
                    "section_number",
                    "academic_program_id",
                    "course_id",
                    "assessment_id",
                    "academic_year_id",
                    "academic_term_id",
                    "professor_id",
                    "total_of_questions",
                    "total_of_marks",
                )
            },
        ),
        (
            "استيراد جماعي لدرجات الطلاب (Excel .xlsx)",
            {
                "fields": ("import_excel_file",),
            },
        ),
        (
            "المواضيع والأوزان الإضافية",
            {
                "classes": ("collapse",),
                "fields": (
                    "theoretical_topic_id",
                    "total_of_lectures",
                    "number_of_questions",
                    "knowledge_and_understanding",
                    "cognitive_skills",
                    "professional_and_practical_skills",
                    "general_and_transferable_skills",
                ),
            },
        ),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        obj = form.instance
        qs = list(Question.objects.filter(single_assessment_id=obj))
        if qs:
            total_q = len(qs)
            total_m = sum((q.maximum_mark for q in qs), Decimal("0"))
            SingleAssessment.objects.filter(pk=obj.pk).update(
                total_of_questions=total_q,
                total_of_marks=total_m,
            )

        excel_file = form.cleaned_data.get("import_excel_file")
        if excel_file:
            try:
                imported_count = import_grading_excel_file(obj, excel_file)
                self.message_user(
                    request,
                    f"تم استيراد درجات ({imported_count}) طالباً من ملف Excel بنجاح.",
                    level=messages.SUCCESS,
                )
            except Exception as exc:
                self.message_user(
                    request,
                    f"تعذر استيراد ملف الإكسل: {exc}",
                    level=messages.ERROR,
                )

    @admin.display(description="المعاينة والتصدير")
    def print_and_export_buttons(self, obj):
        excel_url = reverse("export_grading_excel", args=[obj.pk])
        report_url = reverse("attainment_report_course", args=[obj.course_id_id])
        return format_html(
            '<a class="button" href="{}">تصدير كشف Excel</a> '
            '<a class="button" href="{}" target="_blank">تقرير القياس</a>',
            excel_url,
            report_url,
        )

    @admin.action(description="فحص التحقق من الاختبار وأسئلته (Validation Check)")
    def action_validate_assessment(self, request, queryset):
        for asmt in queryset.select_related("course_id"):
            errors = validate_assessment(asmt)
            if not errors:
                self.message_user(
                    request,
                    f"[{asmt}]: الاختبار مستوفٍ لكافة المتطلبات.",
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(
                    request,
                    f"[{asmt}]: توجد ({len(errors)}) ملاحظات: {' ؛ '.join(errors)}",
                    level=messages.WARNING,
                )


@admin.register(AcademicYear)
class AcademicYearAdmin(BaseModelAdmin):
    list_display = ("year_title", "order")
    search_fields = ("year_title",)


@admin.register(AcademicTerm)
class AcademicTermAdmin(BaseModelAdmin):
    list_display = ("term_code", "term_name", "term_type")
    list_filter = ("term_type",)
    search_fields = ("term_code", "term_name", "term_type")


@admin.register(Question)
class QuestionAdmin(BaseModelAdmin):
    inlines = [QuestionMarkInlineForQuestion]
    list_display = (
        "single_assessment_id",
        "question_number",
        "question_name",
        "course_outcome",
        "bloom_level",
        "maximum_mark",
    )
    list_filter = ("bloom_level", "single_assessment_id", "single_assessment_id__course_id")
    search_fields = (
        "question_name",
        "course_outcome__learning_outcome_code",
        "single_assessment_id__exam_name",
    )


@admin.register(Student)
class StudentAdmin(BaseModelAdmin):
    inlines = [QuestionMarkInlineForStudent]
    list_display = (
        "university_number",
        "student_full_name",
        "student_sequence_number",
        "program",
        "academic_level",
    )
    list_filter = ("program", "academic_level")
    search_fields = (
        "university_number",
        "student_full_name",
        "student_sequence_number",
    )


@admin.register(QuestionMark)
class QuestionMarkAdmin(BaseModelAdmin):
    list_display = (
        "student_id",
        "question_id",
        "question_mark",
        "max_mark_display",
    )
    list_editable = ("question_mark",)
    list_filter = (
        "question_id__single_assessment_id",
        "question_id__course_outcome",
        "student_id__program",
    )
    search_fields = (
        "student_id__university_number",
        "student_id__student_full_name",
        "question_id__question_name",
    )
    autocomplete_fields = ("student_id",)

    @admin.display(description="الدرجة العظمى للسؤال")
    def max_mark_display(self, obj):
        return obj.question_id.maximum_mark if obj.question_id_id else "—"
