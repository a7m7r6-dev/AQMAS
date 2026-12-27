"""
واجهة التوافق التجميعية لحزمة بوابة توصيف البرامج (`program_specs/views_portal/`).
"""

from .ajax_api import (
    api_cycle_curriculum_cell,
    api_resolve_reviewer_note,
    api_toggle_ga_pilo,
    api_toggle_pilo_strategy,
    api_toggle_po_pilo,
    api_toggle_ref_link,
    api_upload_annex_image,
)
from .dashboard import (
    create_spec_version_view,
    dashboard_view,
    delete_draft_spec_view,
)
from .helpers import (
    _attach_reviewer_notes_to_context,
    _clean_pasted_lines,
    _parse_course_line,
    _parse_date_or_none,
    _parse_decimal_or_none,
    _parse_int,
    _parse_outcome_line,
    _parse_positive_int_or_none,
    _resolve_actor_staff,
)
from .step1_identity import _handle_step1_post
from .step2_setup import _handle_step2_setup_post
from .step3_references import _handle_step3_references_post
from .step4_outcomes import _handle_step4_outcomes_post
from .step5_curriculum import _handle_step5_curriculum_post, get_shared_catalog_courses_for_spec
from .step6_review import _handle_step6_review_post
from .wizard import wizard_view
from .workflow import (
    _build_wizard_steps_meta,
    _evaluate_workflow_progress,
    _workflow_unlock_payload,
)

__all__ = [
    "dashboard_view",
    "delete_draft_spec_view",
    "create_spec_version_view",
    "wizard_view",
    "api_resolve_reviewer_note",
    "api_cycle_curriculum_cell",
    "api_toggle_po_pilo",
    "api_toggle_pilo_strategy",
    "api_toggle_ga_pilo",
    "api_toggle_ref_link",
    "api_upload_annex_image",
    "get_shared_catalog_courses_for_spec",
    "_evaluate_workflow_progress",
    "_build_wizard_steps_meta",
    "_workflow_unlock_payload",
    "_handle_step1_post",
    "_handle_step2_setup_post",
    "_handle_step3_references_post",
    "_handle_step4_outcomes_post",
    "_handle_step5_curriculum_post",
    "_handle_step6_review_post",
]
