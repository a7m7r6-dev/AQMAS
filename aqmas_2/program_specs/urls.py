from django.urls import path

from .portal_views import (
    api_cycle_curriculum_cell,
    api_toggle_ga_pilo,
    api_toggle_pilo_strategy,
    api_toggle_po_pilo,
    api_toggle_ref_link,
    create_spec_version_view,
    dashboard_view,
    wizard_view,
)

app_name = "program_specs"

urlpatterns = [
    path("", dashboard_view, name="dashboard"),
    path(
        "program/<int:program_id>/create-spec/",
        create_spec_version_view,
        name="create_spec_version",
    ),
    path("specs/<int:spec_id>/", wizard_view, {"step": 1}, name="wizard_home"),
    path("specs/<int:spec_id>/step/<int:step>/", wizard_view, name="wizard_step"),
    # نقاط الحفظ الفوري بالخلفية (AJAX JSON)
    path(
        "specs/<int:spec_id>/api/curriculum-cell/",
        api_cycle_curriculum_cell,
        name="api_cycle_curriculum_cell",
    ),
    path(
        "specs/<int:spec_id>/api/po-pilo/",
        api_toggle_po_pilo,
        name="api_toggle_po_pilo",
    ),
    path(
        "specs/<int:spec_id>/api/pilo-strategy/",
        api_toggle_pilo_strategy,
        name="api_toggle_pilo_strategy",
    ),
    path(
        "specs/<int:spec_id>/api/ga-pilo/",
        api_toggle_ga_pilo,
        name="api_toggle_ga_pilo",
    ),
    path(
        "specs/<int:spec_id>/api/ref-link/",
        api_toggle_ref_link,
        name="api_toggle_ref_link",
    ),
]
