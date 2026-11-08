from django.contrib import admin

from core.admin import BaseModelAdmin

from .models import (
    AcademicTerm,
    AcademicYear,
    Professor,
    Question,
    QuestionMark,
    SingleAssessment,
    Student,
)


@admin.register(SingleAssessment)
class SingleAssessmentAdmin(BaseModelAdmin):
    list_display = (
        "exam_name",
        "total_of_questions",
        "total_of_marks",
        "total_of_lectures",
        "number_of_questions",
    )
    search_fields = ("course_id", "exam_name", "academic_term_id", "academic_year_id")
    list_filter = (
        "exam_name",
        "assessment_id",
        "academic_term_id",
        "academic_year_id",
        "professor_id",
    )


@admin.register(Professor)
class ProfessorAdmin(BaseModelAdmin):
    list_display = ("professor_name", "professor_phone", "specialization")
    search_fields = ("professor_name", "professor_phone")


@admin.register(AcademicTerm)
class AcademicTermAdmin(BaseModelAdmin):
    list_display = ("term_code", "term_name", "term_type")
    search_fields = ("term_code", "term_name", "term_type")


@admin.register(Question)
class QuestionAdmin(BaseModelAdmin):
    list_display = ("question_name", "question_number", "maximum_mark")
    search_fields = ("question_name", "question_number", "maximum_mark")


@admin.register(Student)
class StudentAdmin(BaseModelAdmin):
    list_display = (
        "university_number",
        "student_full_name",
        "student_sequence_number",
        "academic_level",
    )
    search_fields = (
        "university_number",
        "student_full_name",
        "student_sequence_number",
        "academic_level",
    )


OTHER_MODELS = [
    AcademicYear,
    QuestionMark,
]

for model in OTHER_MODELS:
    try:
        admin.site.register(model, BaseModelAdmin)
    except admin.sites.AlreadyRegistered:
        pass
