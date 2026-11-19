from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "نظام AQMAS لإدارة الجودة والاعتماد الأكاديمي"
admin.site.site_title = "لوحة التحكم الأكاديمية — AQMAS"
admin.site.index_title = "لوحة إدارة البيانات والبرامج والموائمات المرجعية"
from app1.views import (
    export_program_specification_docx,
    print_app1_program,
    print_program_specification,
)
from app2.views import (
    export_program_annexes_docx,
    export_single_annex_docx,
    print_program_annexes,
    program_workspace_view,
)
from app3.views import (
    course_workspace_view,
    export_course_specification_docx,
    print_course_specification,
)
from app4.views import (
    assessment_grading_view,
    attainment_report_view,
    exam_blueprint_view,
    export_grading_excel_view,
    import_grading_excel_view,
)
from core.initialization_views import system_initialization_view
from core.views import (
    actor_hod_view,
    actor_instructor_view,
    actor_qa_dean_view,
    actor_qa_officer_view,
    actor_specifier_dashboard_view,
    api_toggle_matrix_cell_view,
    aqmas_login_view,
    aqmas_logout_view,
    faculty_onboarding_view,
    faculty_register_view,
    governance_workspace_view,
    notifications_center_view,
    pending_registration_status_view,
    quality_portal_view,
    root_entry_view,
)

urlpatterns = [
    path("", root_entry_view, name="quality_portal_home"),
    path("quality-portal/", quality_portal_view, name="quality_portal"),
    path("notifications/", notifications_center_view, name="notifications_center"),
    path("login/", aqmas_login_view, name="aqmas_login"),
    path("logout/", aqmas_logout_view, name="aqmas_logout"),
    path("register/", faculty_register_view, name="faculty_register"),
    path("registration-status/", pending_registration_status_view, name="pending_registration_status"),
    # بوابات الأدوار الأكاديمية المعزولة (Isolated Actor Workspaces - المرحلة الحالية: app1 & app2)
    path("actors/instructor/", actor_instructor_view, name="actor_instructor_home"),
    path("actors/specifier/", actor_specifier_dashboard_view, name="actor_specifier_home"),
    path("actors/hod/", actor_hod_view, name="actor_hod_home"),
    path("actors/qa-officer/", actor_qa_officer_view, name="actor_qa_officer_home"),
    path("actors/qa-dean/", actor_qa_dean_view, name="actor_qa_dean_home"),
    path("actors/qa-dean/setup/", system_initialization_view, name="qa_dean_system_setup"),
    path("workspace/onboard-faculty/", faculty_onboarding_view, name="faculty_onboarding"),
    path("api/toggle-matrix-cell/", api_toggle_matrix_cell_view, name="api_toggle_matrix_cell"),
    # المسارات المتوافقة
    path("workspace/governance/", governance_workspace_view, name="governance_workspace"),
    path(
        "workspace/program/",
        program_workspace_view,
        name="program_workspace_default",
    ),
    path(
        "workspace/program/<int:spec_id>/",
        program_workspace_view,
        name="program_workspace",
    ),
    path(
        "workspace/course/",
        course_workspace_view,
        name="course_workspace_default",
    ),
    path(
        "workspace/course/<int:spec_id>/",
        course_workspace_view,
        name="course_workspace",
    ),
    path("admin/", admin.site.urls),
    # مسارات APP1
    path("app1/", include("app1.urls")),
    path("print-program/", print_app1_program, name="print_app1_program_root_default"),
    path("print-program/<int:program_id>/", print_app1_program, name="print_app1_program_root"),
    path(
        "print-specification/",
        print_program_specification,
        name="print_specification_default",
    ),
    path(
        "print-specification/<int:spec_id>/",
        print_program_specification,
        name="print_program_specification",
    ),
    path(
        "export-program-specification/",
        export_program_specification_docx,
        name="export_program_specification_default",
    ),
    path(
        "export-program-specification/<int:spec_id>/",
        export_program_specification_docx,
        name="export_program_specification",
    ),
    path(
        "print-program-annexes/",
        print_program_annexes,
        name="print_program_annexes_default",
    ),
    path(
        "print-program-annexes/<int:spec_id>/",
        print_program_annexes,
        name="print_program_annexes",
    ),
    path(
        "export-program-annexes/",
        export_program_annexes_docx,
        name="export_program_annexes_default",
    ),
    path(
        "export-program-annexes/<int:spec_id>/",
        export_program_annexes_docx,
        name="export_program_annexes",
    ),
    path(
        "export-single-annex/<int:annex_num>/",
        export_single_annex_docx,
        name="export_single_annex_default",
    ),
    path(
        "export-single-annex/<int:spec_id>/<int:annex_num>/",
        export_single_annex_docx,
        name="export_single_annex",
    ),
    path(
        "print-course-specification/",
        print_course_specification,
        name="print_course_specification_default",
    ),
    path(
        "print-course-specification/<int:spec_id>/",
        print_course_specification,
        name="print_course_specification",
    ),
    path(
        "export-course-specification/",
        export_course_specification_docx,
        name="export_course_specification_default",
    ),
    path(
        "export-course-specification/<int:spec_id>/",
        export_course_specification_docx,
        name="export_course_specification",
    ),
    path(
        "exam-blueprint/",
        exam_blueprint_view,
        name="exam_blueprint_default",
    ),
    path(
        "exam-blueprint/<int:assessment_id>/",
        exam_blueprint_view,
        name="exam_blueprint",
    ),
    path(
        "assessment-grading/",
        assessment_grading_view,
        name="assessment_grading_default",
    ),
    path(
        "assessment-grading/<int:assessment_id>/",
        assessment_grading_view,
        name="assessment_grading",
    ),
    path(
        "assessment-grading/<int:assessment_id>/export-excel/",
        export_grading_excel_view,
        name="export_grading_excel",
    ),
    path(
        "assessment-grading/<int:assessment_id>/import-excel/",
        import_grading_excel_view,
        name="import_grading_excel",
    ),
    path(
        "attainment-report/",
        attainment_report_view,
        name="attainment_report_default",
    ),
    path(
        "attainment-report/<int:course_id>/",
        attainment_report_view,
        name="attainment_report_course",
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
