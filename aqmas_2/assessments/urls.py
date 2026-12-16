from django.urls import path

from assessments.views import (
    assign_course_instructor_view,
    delete_exam_model_view,
    exam_model_preview_view,
    exam_questions_setup_view,
    exam_spec_setup_view,
    exam_specification_sheet_view,
    recalculate_exam_specification_view,
    teacher_dashboard_view,
    toggle_teaching_assignment_view,
)

app_name = "assessments"

urlpatterns = [
    path(
        "",
        teacher_dashboard_view,
        name="teacher_dashboard",
    ),
    path(
        "assign-instructor/",
        assign_course_instructor_view,
        name="assign_course_instructor",
    ),
    path(
        "assignments/<int:assignment_id>/toggle/",
        toggle_teaching_assignment_view,
        name="toggle_teaching_assignment",
    ),
    path(
        "exam/create/",
        exam_spec_setup_view,
        name="exam_spec_create",
    ),
    path(
        "exam/<int:exam_id>/setup/",
        exam_spec_setup_view,
        name="exam_spec_setup",
    ),
    path(
        "exam/<int:exam_id>/questions/",
        exam_questions_setup_view,
        name="exam_questions_setup",
    ),
    path(
        "exam/<int:exam_id>/preview/",
        exam_model_preview_view,
        name="exam_model_preview",
    ),
    path(
        "exam/<int:exam_id>/delete/",
        delete_exam_model_view,
        name="delete_exam_model",
    ),
    path(
        "exam-spec/",
        exam_specification_sheet_view,
        name="exam_spec_sheet_default",
    ),
    path(
        "exam-spec/<int:exam_id>/",
        exam_specification_sheet_view,
        name="exam_spec_sheet",
    ),
    path(
        "exam-spec/<int:exam_id>/calculate/",
        recalculate_exam_specification_view,
        name="recalculate_exam_spec",
    ),
]
