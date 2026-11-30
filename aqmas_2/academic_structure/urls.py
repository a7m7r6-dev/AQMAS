from django.urls import path

from .portal_views import program_setup_view, programs_hub_view
from .views import (
    generate_program_ar_pdf_view,
    generate_program_pdf_view,
    print_academic_program,
    program_print_ar_view,
    program_print_view,
    program_specification_ar_view,
    program_specification_view,
)

app_name = "academic_structure"

urlpatterns = [
    path("", programs_hub_view, name="programs_hub"),
    path("programs/<int:program_id>/", program_setup_view, name="program_setup"),
    path("specification/", program_specification_view, name="program_specification"),
    path("specification/ar/", program_specification_ar_view, name="program_specification_ar"),
    path(
        "specification/<int:program_id>/",
        program_specification_view,
        name="program_specification_detail",
    ),
    path(
        "specification/<int:program_id>/ar/",
        program_specification_ar_view,
        name="program_specification_ar_detail",
    ),
    path(
        "specification/<int:program_id>/print/",
        program_print_view,
        name="program_specification_print",
    ),
    path(
        "specification/<int:program_id>/ar/print/",
        program_print_ar_view,
        name="program_specification_ar_print",
    ),
    path(
        "specification/<int:program_id>/pdf/",
        generate_program_pdf_view,
        name="program_specification_pdf",
    ),
    path(
        "specification/<int:program_id>/ar/pdf/",
        generate_program_ar_pdf_view,
        name="program_specification_ar_pdf",
    ),
    path("print-program/", print_academic_program, name="print_academic_program_default"),
    path("print-program/<int:program_id>/", print_academic_program, name="print_academic_program"),
]
