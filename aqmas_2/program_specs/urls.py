from django.urls import path

from .portal_views import (
    api_cycle_curriculum_cell,
    api_resolve_reviewer_note,
    api_toggle_ga_pilo,
    api_toggle_pilo_strategy,
    api_toggle_po_pilo,
    api_toggle_ref_link,
    api_upload_annex_image,
    create_program_and_spec_view,
    create_spec_version_view,
    dashboard_view,
    delete_draft_spec_view,
    wizard_view,
)
from .review_views import (
    api_save_reviewer_note,
    qa_dashboard_view,
    qa_spec_detail_view,
    qa_submit_decision_view,
    reviewer_dashboard_view,
    reviewer_spec_detail_view,
    reviewer_submit_decision_view,
)
from .views import (
    export_spec_version_docx_view,
    spec_caqa_ar_pdf_view,
    spec_caqa_ar_view,
    spec_caqa_en_view,
)

app_name = "program_specs"

urlpatterns = [
    path("", dashboard_view, name="dashboard"),
    path("programs/create/", create_program_and_spec_view, name="create_program_and_spec"),
    path(
        "program/<int:program_id>/create-spec/",
        create_spec_version_view,
        name="create_spec_version",
    ),
    path("specs/<int:spec_id>/delete/", delete_draft_spec_view, name="delete_draft_spec"),
    path("specs/<int:spec_id>/", wizard_view, {"step": 1}, name="wizard_home"),
    path("specs/<int:spec_id>/step/<int:step>/", wizard_view, name="wizard_step"),
    # مسارات المعاينة والتصدير المعزولة 100% لإصدار وثيقة التوصيف (CAQA عربي/إنجليزي/PDF/Word)
    path("specs/<int:spec_id>/caqa-ar/", spec_caqa_ar_view, name="spec_caqa_ar"),
    path("specs/<int:spec_id>/caqa-en/", spec_caqa_en_view, name="spec_caqa_en"),
    path("specs/<int:spec_id>/caqa-pdf/", spec_caqa_ar_pdf_view, name="spec_caqa_ar_pdf"),
    path("specs/<int:spec_id>/export-docx/", export_spec_version_docx_view, name="spec_export_docx"),
    # بوابة المراجع الأكاديمي (للقراءة فقط + تقييم ReviewerNote)
    path("review/", reviewer_dashboard_view, name="reviewer_dashboard"),
    path("review/<int:spec_id>/", reviewer_spec_detail_view, name="reviewer_spec_detail"),
    path("review/<int:spec_id>/api/note/", api_save_reviewer_note, name="api_save_reviewer_note"),
    path("review/<int:spec_id>/decision/", reviewer_submit_decision_view, name="reviewer_submit_decision"),
    # بوابة ضابط الجودة (المراجعة النهائية + الاعتماد والترحيل التلقائي إلى academic_structure)
    path("qa/", qa_dashboard_view, name="qa_dashboard"),
    path("qa/<int:spec_id>/", qa_spec_detail_view, name="qa_spec_detail"),
    path("qa/<int:spec_id>/decision/", qa_submit_decision_view, name="qa_submit_decision"),
    # نقاط الحفظ الفوري بالخلفية (AJAX JSON)
    path(
        "specs/<int:spec_id>/api/resolve-note/",
        api_resolve_reviewer_note,
        name="api_resolve_reviewer_note",
    ),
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
    path(
        "specs/<int:spec_id>/api/upload-annex-image/",
        api_upload_annex_image,
        name="api_upload_annex_image",
    ),
]
