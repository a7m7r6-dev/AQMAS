from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from core.admin import BaseModelAdmin

from .models import (
    AcademicTerm,
    AcademicYear,
    Question,
    QuestionMark,
    SingleAssessment,
    Student,
)


@admin.register(SingleAssessment)
class SingleAssessmentAdmin(BaseModelAdmin):
    list_display = (
        "exam_name",
        "course_id",
        "academic_year_id",
        "academic_term_id",
        "professor_id",
        "total_of_questions",
        "total_of_marks",
        "assessment_actions",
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
        "course_id",
        "professor_id",
    )
    autocomplete_fields = ("course_id",)

    def assessment_actions(self, obj):
        blueprint_url = reverse("exam_blueprint", args=[obj.pk])
        grading_url = reverse("assessment_grading", args=[obj.pk])
        report_url = reverse("attainment_report_course", args=[obj.course_id_id])
        return format_html(
            '<div style="display:flex; gap:6px; flex-wrap:wrap;">'
            '<a class="button" style="background: linear-gradient(135deg, #0284c7, #38bdf8); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none;" href="{}" target="_blank">📐 جدول المواصفات</a>'
            '<a class="button" style="background: linear-gradient(135deg, #059669, #10b981); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none;" href="{}" target="_blank">📝 رصد الدرجات الشبكي</a>'
            '<a class="button" style="background: linear-gradient(135deg, #7c3aed, #8b5cf6); color: white; padding: 5px 10px; border-radius: 6px; font-weight: bold; text-decoration: none;" href="{}" target="_blank">📊 تقرير القياس</a>'
            '</div>',
            blueprint_url,
            grading_url,
            report_url,
        )

    assessment_actions.short_description = "أدوات الاختبار والقياس"


@admin.register(AcademicTerm)
class AcademicTermAdmin(BaseModelAdmin):
    list_display = ("term_code", "term_name", "term_type")
    search_fields = ("term_code", "term_name", "term_type")


@admin.register(Question)
class QuestionAdmin(BaseModelAdmin):
    list_display = (
        "single_assessment_id",
        "question_number",
        "question_name",
        "course_outcome",
        "bloom_level",
        "maximum_mark",
    )
    list_filter = ("bloom_level", "single_assessment_id")
    search_fields = (
        "question_name",
        "course_outcome__learning_outcome_code",
        "single_assessment_id__exam_name",
    )


@admin.register(Student)
class StudentAdmin(BaseModelAdmin):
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
    list_display = ("student_id", "question_id", "question_mark")
    list_filter = ("question_id__single_assessment_id", "question_id__course_outcome")
    search_fields = (
        "student_id__university_number",
        "student_id__student_full_name",
        "question_id__question_name",
    )


OTHER_MODELS = [
    AcademicYear,
]

for model in OTHER_MODELS:
    try:
        admin.site.register(model, BaseModelAdmin)
    except admin.sites.AlreadyRegistered:
        pass
