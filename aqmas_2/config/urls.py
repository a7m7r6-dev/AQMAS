from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from academic_structure.views import (
    print_academic_program,
)
from assessments.views import (
    attainment_report_view,
)
from core.auth_views import (
    aqmas_login_view,
    aqmas_logout_view,
    notification_read_redirect_view,
)
from course_specs.views import (
    export_course_specification_docx,
    print_course_specification,
)
from program_specs.views import (
    export_program_annexes_docx,
    export_program_annexes_zip,
    export_single_annex_docx,
    export_spec_version_docx_view,
    print_program_annexes,
    print_program_specification,
)

admin.site.site_header = "نظام AQMAS لإدارة الجودة والاعتماد الأكاديمي"
admin.site.site_title = "لوحة التحكم الأكاديمية — AQMAS"
admin.site.index_title = "لوحة إدارة الهيكل الأكاديمي وتوصيف البرامج والمقررات وتقارير القياس"

urlpatterns = [
    path(
        "",
        RedirectView.as_view(pattern_name="program_specs:dashboard", permanent=False),
        name="root_portal_redirect",
    ),
    path("login/", aqmas_login_view, name="aqmas_login"),
    path("logout/", aqmas_logout_view, name="aqmas_logout"),
    path("notifications/<int:notif_id>/read/", notification_read_redirect_view, name="notification_read"),
    path("manage/", include("core.urls", namespace="system_admin")),
    path("structure/", include("academic_structure.urls", namespace="academic_structure")),
    path("program-specs/", include("program_specs.urls", namespace="program_specs")),
    path("course-specs/", include("course_specs.urls", namespace="course_specs")),
    path("assessments/", include("assessments.urls", namespace="assessments")),
    path("admin/", admin.site.urls),
    # مسارات الطباعة والتصدير الرسمية للهيكل الأكاديمي والبرنامج
    path("print-program/", print_academic_program, name="print_academic_program_default"),
    path("print-program/<int:program_id>/", print_academic_program, name="print_academic_program"),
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
        export_spec_version_docx_view,
        name="export_program_specification_default",
    ),
    path(
        "export-program-specification/<int:spec_id>/",
        export_spec_version_docx_view,
        name="export_program_specification",
    ),
    # مسارات الطباعة والتصدير لوثائق توصيف البرامج والملاحق المرجعية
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
        "export-program-annexes-zip/",
        export_program_annexes_zip,
        name="export_program_annexes_zip_default",
    ),
    path(
        "export-program-annexes-zip/<int:spec_id>/",
        export_program_annexes_zip,
        name="export_program_annexes_zip",
    ),
    path(
        "export-single-annex/<str:annex_num>/",
        export_single_annex_docx,
        name="export_single_annex_default",
    ),
    path(
        "export-single-annex/<int:spec_id>/<str:annex_num>/",
        export_single_annex_docx,
        name="export_single_annex",
    ),
    # مسارات الطباعة والتصدير لتوصيف وخطط المقررات الدراسية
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
    # مسارات التقويم وورقة مواصفات نموذج الاختبار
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
