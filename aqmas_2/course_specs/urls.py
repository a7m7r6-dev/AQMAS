from django.urls import path

from course_specs.portal_views import (
    api_toggle_cilo_link,
    api_toggle_cilo_pilo,
    api_toggle_cilo_strategy,
    course_specs_dashboard_view,
    course_workspace_view,
    create_course_spec_view,
    delete_draft_course_spec_view,
)
from course_specs.views import (
    export_course_specification_docx,
    print_course_specification,
)

app_name = "course_specs"

urlpatterns = [
    path("", course_specs_dashboard_view, name="dashboard"),
    path("create/", create_course_spec_view, name="create_spec"),
    path("<int:spec_id>/", course_workspace_view, name="course_workspace"),
    path("<int:spec_id>/delete/", delete_draft_course_spec_view, name="delete_draft_spec"),
    path("<int:spec_id>/print/", print_course_specification, name="print_spec"),
    path("<int:spec_id>/export-docx/", export_course_specification_docx, name="export_docx"),
    # نقاط الحفظ الفوري للمصفوفات (AJAX JSON)
    path("<int:spec_id>/api/cilo-pilo/", api_toggle_cilo_pilo, name="api_toggle_cilo_pilo"),
    path("<int:spec_id>/api/cilo-strategy/", api_toggle_cilo_strategy, name="api_toggle_cilo_strategy"),
    path("<int:spec_id>/api/cilo-link/", api_toggle_cilo_link, name="api_toggle_cilo_link"),
]
