"""
واجهة تجميعية موحّدة لحزمة خدمات النظام (`core/services/`):
تحافظ على التوافق الكامل مع جميع الاستيرادات الحالية مع تقسيم داخلي واضح المسؤوليات.
"""

from .attainment_engine import (
    calculate_course_cilos_attainment,
    calculate_exam_blueprint,
    calculate_program_pilos_attainment,
)
from .promotion_engine import (
    approve_and_promote_program_specification,
    approve_program_specification_version,
    promote_program_specification,
)
from .signatories import resolve_spec_signatories
from .validation_gates import (
    audit_program_validation_gates,
    validate_assessment,
    validate_course_specification,
    validate_program_specification,
)

__all__ = [
    "audit_program_validation_gates",
    "validate_program_specification",
    "validate_course_specification",
    "validate_assessment",
    "approve_and_promote_program_specification",
    "approve_program_specification_version",
    "promote_program_specification",
    "calculate_course_cilos_attainment",
    "calculate_program_pilos_attainment",
    "calculate_exam_blueprint",
    "resolve_spec_signatories",
]
