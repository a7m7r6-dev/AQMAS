"""
واجهة التوافق التجميعية (`program_specs/portal_views.py`):
تعيد تصدير كافة دوال بوابة توصيف البرامج من الحزمة المفككة `program_specs.views_portal`.
"""

from program_specs.views_portal import (  # noqa: F401
    _build_wizard_steps_meta,
    _evaluate_workflow_progress,
    _handle_step1_post,
    _handle_step2_setup_post,
    _handle_step3_references_post,
    _handle_step4_outcomes_post,
    _handle_step5_curriculum_post,
    _handle_step6_review_post,
    _workflow_unlock_payload,
    api_cycle_curriculum_cell,
    api_resolve_reviewer_note,
    api_toggle_ga_pilo,
    api_toggle_pilo_strategy,
    api_toggle_po_pilo,
    api_toggle_ref_link,
    api_upload_annex_image,
    create_spec_version_view,
    dashboard_view,
    delete_draft_spec_view,
    get_shared_catalog_courses_for_spec,
    wizard_view,
)
