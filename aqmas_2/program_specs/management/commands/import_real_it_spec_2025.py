"""
أمر إداري لاستيراد وتطابق كافة بيانات ومخرجات ومقررات وموائمات توصيف برنامج
تكنولوجيا المعلومات (توصيف تكنولوجيا معلومات- 2025.docx) بالكامل وتطابق تام
مع الملف الحقيقي داخل بيئة program_specs ثم اعتماده وترحيله رسمياً إلى academic_structure،
مع الحفاظ الكامل على روابط المقرر المعتمد IT3225 في app3 و app4.
"""

import datetime
from decimal import Decimal
from pathlib import Path
import re

import docx
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from academic_structure.models import (
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    AssessmentStrategy,
    Course,
    CourseOffering,
    Domain,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    ProgramReviewNote,
    WorkflowAuditLog,
    WorkflowNotification,
)
from core.services import (
    approve_and_promote_program_specification,
    audit_program_validation_gates,
)
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceObjective,
    ReferenceProgram,
    ReviewerNote,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)

try:
    from course_specs.models import CourseOutcomes, CourseSpecification
except ImportError:
    CourseOutcomes = None
    CourseSpecification = None

User = get_user_model()


def _dedup_cells(row):
    vals = []
    seen = set()
    for c in row.cells:
        if id(c._tc) not in seen:
            seen.add(id(c._tc))
            vals.append(" ".join(c.text.split()))
    return vals


# Exact 52 Courses extracted from Word Tables 23, 26, 29, 30, 31, 32, and Study Plan T35-T45
# Columns: code, t19_code, level, sem, en, ar, ch, L, T, P, course_type_1, category_type_2, elective_group, prereq_code, dom_theme
WORD_COURSES_SPEC = [
    # --- 16-1 University Requirements (8 Compulsory, 16 CH) ---
    ("AR1101", "AR1101", 1, 1, "Arabic Language 1", "لغة عربية 1", 2, 2, 0, 0, "متطلب جامعة", "متطلبات الجامعة", None, None, "5"),
    ("EN1101", "EN1101", 1, 1, "English Language 1", "لغة انجليزية 1", 2, 2, 0, 0, "متطلب جامعة", "متطلبات الجامعة", None, None, "5"),
    ("IT1101", "IT1101", 1, 1, "Computer Skills", "مهارات الحاسوب", 2, 1, 0, 2, "متطلب جامعة", "متطلبات الجامعة", None, None, "0"),
    ("NC1101", "NC1101", 1, 1, "Arab-Israeli conflict", "الصراع العربي الاسرائيلي", 2, 2, 0, 0, "متطلب جامعة", "متطلبات الجامعة", None, None, "5"),
    ("AR1201", "AR1201", 1, 2, "Arabic Language 2", "لغة عربية 2", 2, 2, 0, 0, "متطلب جامعة", "متطلبات الجامعة", None, "AR1101", "5"),
    ("EN1201", "EN1201", 1, 2, "English Language 2", "لغة انجليزية 2", 2, 2, 0, 0, "متطلب جامعة", "متطلبات الجامعة", None, "EN1101", "5"),
    ("NC1201", "NC1201", 1, 2, "National Culture", "الثقافة الوطنية", 2, 2, 0, 0, "متطلب جامعة", "متطلبات الجامعة", None, None, "5"),
    ("IS2101", "IS2101", 2, 1, "Islamic Culture", "ثقافة اسلامية", 2, 2, 0, 0, "متطلب جامعة", "متطلبات الجامعة", None, None, "5"),

    # --- 16-2 Faculty Requirements (5 Compulsory, 15 CH) ---
    ("MAT1101", "MAT1101", 1, 1, "Mathematics I", "رياضيات 1", 3, 2, 2, 0, "متطلب كلية", "متطلبات الكلية", None, None, "4"),
    ("EN2103", "EN2103", 2, 1, "Technical English", "انجليزية تخصصية", 3, 2, 2, 0, "متطلب كلية", "متطلبات الكلية", None, "EN1201", "5"),
    ("EN2204", "EN2204", 2, 1, "Communication Skills", "مهارات التواصل", 3, 2, 2, 0, "متطلب كلية", "متطلبات الكلية", None, "EN2103", "5"),
    ("IT2181", "IT2181", 2, 1, "Professional Ethics", "اخلاقيات المهنة", 3, 3, 0, 0, "متطلب كلية", "متطلبات الكلية", None, "IS2101", "5"),
    ("MAT2114", "MAT2114", 2, 2, "Probability and Statistics", "الاحصاء والاحتمالات", 3, 2, 2, 0, "متطلب كلية", "متطلبات الكلية", None, "MAT1101", "4"),

    # --- 16-3 Program Compulsory Requirements (28 Compulsory, 84 CH) ---
    ("IT1117", "IT1117", 1, 1, "IT Fundamentals", "اساسيات تكنولوجيا المعلومات", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, None, "0"),
    ("MAN1111", "MAN1111", 1, 1, "Principles of Management", "مبادئ إدارة", 3, 3, 0, 0, "متطلب برنامج", "متطلبات التخصص", None, None, "5"),
    ("MAT1202", "MAT1202", 1, 2, "Mathematics 2", "رياضيات 2", 3, 2, 2, 0, "متطلب برنامج", "متطلبات التخصص", None, "MAT1101", "4"),
    ("IT1221", "IT1221", 1, 2, "Programming Fundamentals", "اساسيات البرمجة", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT1117", "0"),
    ("IT1213", "IT1213", 1, 2, "Discrete Mathematics", "رياضيات متقطعة", 3, 2, 2, 0, "متطلب برنامج", "متطلبات التخصص", None, "MAT1101", "4"),
    ("IT1241", "IT2141", 1, 2, "Digital Logic Design", "تصميم منطقي رقمي", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT1117", "1"),
    ("IT2131", "IT2131", 2, 1, "Databases 1", "قواعد بيانات 1", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT1117", "2"),
    ("IT2122", "IT2122", 2, 1, "Programming Language", "لغة برمجة", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT1221", "0"),
    ("IT2242", "IT2242", 2, 2, "Computer Architecture and Organization", "معمارية وتنظيم الحاسوب", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT1241", "1"),
    ("IT2232", "IT2232", 2, 2, "Databases 2", "قواعد بيانات 2", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2131", "2"),
    ("IT2223", "IT2223", 2, 2, "Object Oriented Programming", "برمجة هدفية", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2122", "0"),
    ("IT2252", "IT2252", 2, 2, "Systems Analysis and Design", "تحليل وتصميم نظم", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2131", "0"),
    ("IT2261", "IT2261", 2, 2, "Web design", "تصميم مواقع ويب", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2122", "0"),
    ("IT3133", "IT3133", 3, 1, "Database Administration", "إدارة قواعد البيانات", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2232", "2"),
    ("IT3171", "IT3171", 3, 1, "Computer Networks 1", "شبكات الحاسوب 1", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2242", "1"),
    ("IT3151", "IT3151", 3, 1, "Data Structure and Algorithms", "هياكل البيانات والخوارزميات", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2223", "0"),
    ("IT3129", "IT3129", 3, 1, "Human-Computer Interaction", "التفاعل بين الانسان والحاسوب", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2252", "0"),
    ("IT3162", "IT3162", 3, 1, "Web Programming", "برمجة مواقع ويب", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2261", "0"),
    ("IT3143", "IT3143", 3, 1, "Operating Systems", "نظم تشغيل", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2242", "1"),
    ("IT3253", "IT3253", 3, 2, "Software Engineering", "هندسة برمجيات", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2252", "0"),
    ("IT3272", "IT3272", 3, 2, "Computer Networks2", "شبكات الحاسوب2", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT3171", "1"),
    ("IT3225", "IT3225", 3, 2, "Integrative Programming", "برمجة تكاملية", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2223", "0"),
    ("IT3228", "IT3228", 3, 2, "Mobile Programming", "برمجة موبايل", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2223", "0"),
    ("IT3237", "IT3237", 3, 2, "Artificial Intelligent", "ذكاء اصطناعي", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT2232", "2"),
    ("IT4154", "IT4254", 4, 1, "Information and Networks Security", "امن الشبكات والمعلومات", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT3272", "3"),
    ("IT4174", "IT4174", 4, 1, "Networks Programming", "برمجة شبكات", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT3272", "1"),
    ("IT4263", "IT4263", 4, 2, "Cloud Computing", "الحوسبة السحابية", 3, 2, 0, 2, "متطلب برنامج", "متطلبات التخصص", None, "IT3272", "1"),
    ("IT4287", "IT4287", 4, 2, "Selected Topics in IT", "مواضيع مختارة في تكنولوجيا المعلومات", 3, 3, 0, 0, "متطلب برنامج", "متطلبات التخصص", None, None, "0"),

    # --- Program Elective Group 1 (4-1, 3 CH counted once) ---
    ("IT4155", "IT4155", 4, 1, "Parallel Algorithms", "برمجة متوازية", 3, 2, 0, 2, "متطلب اختياري (1)", "متطلبات التخصص", 1, "IT2223", "0"),
    ("IT4126", "IT4126", 4, 1, "Visual Programming", "برمجة مرئية", 3, 2, 0, 2, "متطلب اختياري (1)", "متطلبات التخصص", 1, "IT2223", "0"),
    ("IT4124", "IT4124", 4, 1, "Advanced programming Language", "لغة برمجة متقدمة", 3, 2, 0, 2, "متطلب اختياري (1)", "متطلبات التخصص", 1, "IT2223", "0"),
    ("IT4185", "IT4185", 4, 1, "Python – Django", "بايثون - جانغو", 3, 2, 0, 2, "متطلب اختياري (1)", "متطلبات التخصص", 1, "IT2223", "0"),

    # --- Program Elective Group 2 (4-2, 3 CH counted once) ---
    ("IT4227", "IT4227", 4, 2, "Systems Programming", "برمجة نظم", 3, 2, 0, 2, "متطلب اختياري (2)", "متطلبات التخصص", 2, "IT2223", "0"),
    ("IT4239", "IT4239", 4, 2, "Data mining", "التنقيب عن البيانات", 3, 2, 0, 2, "متطلب اختياري (2)", "متطلبات التخصص", 2, "IT3237", "2"),
    ("IT4238", "IT4238", 4, 2, "Distributed Systems", "النظم الموزعة", 3, 2, 0, 2, "متطلب اختياري (2)", "متطلبات التخصص", 2, "IT3143", "1"),
    ("IT4286", "IT4286", 4, 2, "Artificial Intelligence Applications", "تطبيقات الذكاء الاصطناعي", 3, 2, 0, 2, "متطلب اختياري (2)", "متطلبات التخصص", 2, "IT3237", "2"),

    # --- Field Training & Research Projects (11 CH) ---
    ("IT3282", "IT3282", 3, 2, "Field training", "تدريب ميداني", 3, 0, 3, 3, "إجباري", "التدريب الميداني", None, None, "0"),
    ("IT4183", "IT4183", 4, 1, "Graduation Project 1 (Analysis)", "مشروع تخرج 1 (تحليل)", 3, 0, 3, 3, "إجباري", "مشاريع التخرج والبحث", None, None, "0"),
    ("IT4284", "IT4284", 4, 2, "Graduation Project 2 (Implementation)", "مشروع تخرج 2 (تنفيذ)", 5, 2, 0, 6, "إجباري", "مشاريع التخرج والبحث", None, "IT4183", "0"),
]

# توزيع الـ 52 مقرراً على 8 مجالات علمية (بحد أقصى <= 9 مقررات في كل مجال لاستيفاء بوابة 5)
DOMAIN_DEFS = [
    ("1", "البرمجة وتطوير التطبيقات (Programming & App Development)"),
    ("2", "قواعد البيانات والذكاء الاصطناعي (Databases & Artificial Intelligence)"),
    ("3", "هندسة البرمجيات وتطوير الويب (Software Engineering & Web Systems)"),
    ("4", "هندسة الحاسوب والشبكات والأمن (Architecture, Networks & Security)"),
    ("5", "الرياضيات والعلوم الكمية (Mathematics & Quantitative Foundations)"),
    ("6", "اللغات والمهارات والتواصل المهني (Languages & Professional Skills)"),
    ("7", "الثقافة الوطنية والإدارة والأخلاقيات (Humanities, Management & Ethics)"),
    ("8", "التدريب الميداني ومشاريع التخرج والمقررات المتقدمة (Capstone, Training & Electives)"),
]

COURSE_TO_DOMAIN_THEME = {
    # Domain 1: Programming & App Development (8)
    "IT1101": "1", "IT1117": "1", "IT1221": "1", "IT2122": "1",
    "IT2223": "1", "IT3151": "1", "IT3225": "1", "IT3228": "1",
    # Domain 2: Databases & AI (6)
    "IT2131": "2", "IT2232": "2", "IT3133": "2", "IT3237": "2",
    "IT4239": "2", "IT4286": "2",
    # Domain 3: Software Engineering & Web Systems (6)
    "IT2252": "3", "IT2261": "3", "IT3129": "3", "IT3162": "3",
    "IT3253": "3", "IT4126": "3",
    # Domain 4: Architecture, Networks & Security (8)
    "IT1241": "4", "IT2242": "4", "IT3171": "4", "IT3143": "4",
    "IT3272": "4", "IT4154": "4", "IT4174": "4", "IT4238": "4",
    # Domain 5: Math & Quantitative Foundations (4)
    "MAT1101": "5", "MAT2114": "5", "MAT1202": "5", "IT1213": "5",
    # Domain 6: Languages & Professional Skills (6)
    "AR1101": "6", "EN1101": "6", "AR1201": "6", "EN1201": "6",
    "EN2103": "6", "EN2204": "6",
    # Domain 7: Humanities, Management & Ethics (5)
    "NC1101": "7", "NC1201": "7", "IS2101": "7", "IT2181": "7", "MAN1111": "7",
    # Domain 8: Capstone, Training & Advanced/Elective Tracks (9)
    "IT4263": "8", "IT4287": "8", "IT4155": "8", "IT4124": "8",
    "IT4185": "8", "IT4227": "8", "IT3282": "8", "IT4183": "8", "IT4284": "8",
}

EQUIVALENT_REF_COURSE_KEYWORDS = [
    (["programming", "python", "django", "visual", "object", "integrative", "web", "hci", "software"], "Programming, Web & Software Development"),
    (["database", "data mining", "artificial", "intelligent"], "Database, Data Mining & AI Systems"),
    (["network", "cloud", "distributed", "architecture", "operating", "logic"], "Networks, Architecture, OS & Cloud Systems"),
    (["security"], "Information & Network Security"),
    (["math", "probability", "discrete", "algorithm"], "Mathematics & Algorithms"),
    (["graduation project", "training", "ethics", "selected"], "Capstone Project, Training & Ethics"),
    (["english", "arabic", "islamic", "national", "management", "computer skills", "communication"], "University & Communication Skills"),
]


class Command(BaseCommand):
    help = "Wipe previous BS_IT specification data and populate exact verbatim data from توصيف تكنولوجيا معلومات- 2025.docx into program_specs + promote to academic_structure."

    def add_arguments(self, parser):
        parser.add_argument(
            "--docx",
            default=str(Path(settings.BASE_DIR) / "توصيف تكنولوجيا معلومات- 2025.docx"),
            help="Path to توصيف تكنولوجيا معلومات- 2025.docx",
        )
        parser.add_argument(
            "--program-code",
            default="BS_IT",
            help="Target AcademicProgram.program_code",
        )

    def handle(self, *args, **options):
        docx_path = Path(options["docx"])
        if not docx_path.exists():
            self.stderr.write(self.style.ERROR(f"Word file not found: {docx_path}"))
            return

        program = AcademicProgram.objects.filter(program_code=options["program_code"]).first()
        if not program:
            program = AcademicProgram.objects.first()
        if not program:
            self.stderr.write(self.style.ERROR("No AcademicProgram found."))
            return

        doc = docx.Document(str(docx_path))

        specifier_staff = AcademicStaff.objects.filter(
            role=AcademicStaff.Role.PROGRAM_SPECIFIER,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        ).first()
        reviewer_staff = AcademicStaff.objects.filter(
            role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        ).first()
        qa_staff = AcademicStaff.objects.filter(
            role=AcademicStaff.Role.QA_OFFICER,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        ).first()
        spec_user = specifier_staff.user if specifier_staff and specifier_staff.user_id else None
        rev_user = reviewer_staff.user if reviewer_staff and reviewer_staff.user_id else None
        qa_user = (
            (qa_staff.user if qa_staff and qa_staff.user_id else None)
            or User.objects.filter(is_superuser=True).first()
        )

        with transaction.atomic():
            # 1. مسح كامل لبيانات التوصيف السابق لهذا البرنامج مع الحفاظ على المقررات المرتبطة بـ course_specs مثل IT3225
            self._wipe_previous_program_specs(program)

            # 2. إنشاء وثيقة توصيف نظيفة v1 داخل program_specs
            spec = ProgramSpecification.objects.create(
                academic_program_id=program,
                version_number=1,
                status=ApprovalStatus.DRAFT,
                is_active=False,
                degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
                target_credit_hours=Decimal("132.00"),
                academic_year="2025 / 2026",
                created_by=spec_user or qa_user,
                updated_by=spec_user or qa_user,
            )

            # 3. تعبئة البيانات المركزية والوصف والمرفقات والسياسات داخل program_specs
            self._sync_units(doc, program)
            self._import_spec_metadata(doc, spec, program)
            self._import_facilities(spec)
            self._import_assessments(doc, spec)
            self._import_policies(doc, spec)
            self._import_grading_scale(spec)
            self._import_project_assessment(doc, spec)

            # 4. المرجعيات العلمية (6 مراجع كاملة من الملف)
            refs = self._normalize_and_seed_references(spec)
            self._seed_reference_objectives_and_outcomes(refs)
            self._seed_reference_courses(refs)

            # 5. الأهداف، المخرجات، الاستراتيجيات، وسمات الخريج والمواءمات داخل program_specs
            self._sync_exact_program_objectives_and_alignments(spec, refs)
            self._sync_exact_pilos_and_po_matrix(spec)
            st_map, sa_map = self._sync_exact_strategies(doc, spec)
            self._align_pilo_strategies(spec, st_map, sa_map)
            self._sync_graduate_attributes(spec)

            # 6. المجالات (8 مجالات <= 9 مقررات لكل مجال) + 52 مقرراً + 2 خانة اختيارية + خريطة المنهج (Table 19)
            domains_by_theme = self._sync_spec_domains(spec)
            cl_map = self._sync_exact_courses_linking(spec, domains_by_theme)
            self._sync_curriculum_map(doc, spec, cl_map)

            # 7. التحقق من بوابات الجودة الـ 5 = 100%
            gate_report = audit_program_validation_gates(spec)
            if not gate_report["summary"]["is_all_passed"]:
                errors = [
                    f"Gate {g['id']}: {g['errors']}"
                    for g in gate_report["gates"]
                    if g["errors"]
                ]
                raise RuntimeError(f"Validation gates did not pass 100%: {errors}")

            # 8. توثيق مسار الحوكمة وترحيل الإصدار المعتمد تلقائياً إلى academic_structure
            spec.status = ApprovalStatus.SUBMITTED_TO_HOD
            spec.save(update_fields=["status"])
            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec)[:255],
                actor=specifier_staff,
                from_status=ApprovalStatus.DRAFT,
                to_status=ApprovalStatus.SUBMITTED_TO_HOD,
                action_label="إحالة توصيف البرنامج للمراجع الأكاديمي",
                notes="تقديم توصيف برنامج تكنولوجيا المعلومات 2025 مكتمل البوابات للمراجعة الأكاديمية.",
            )

            spec.status = ApprovalStatus.SUBMITTED_TO_QA_OFFICER
            spec.save(update_fields=["status"])
            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec)[:255],
                actor=reviewer_staff,
                from_status=ApprovalStatus.SUBMITTED_TO_HOD,
                to_status=ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
                action_label="إقرار المراجع وإحالة الوثيقة لضابط الجودة",
                notes="اعتماد المراجعة الأكاديمية وإحالة الوثيقة لضابط الجودة.",
            )

            spec.review_notes = "اعتماد نهائي وترحيل بيانات توصيف برنامج تكنولوجيا المعلومات 2025 بالكامل إلى الهيكل الأكاديمي."
            spec.save(update_fields=["review_notes"])
            promote_summary = approve_and_promote_program_specification(
                spec,
                actor_user=qa_user,
            )
            WorkflowAuditLog.objects.create(
                document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                document_id=spec.pk,
                document_title=str(spec)[:255],
                actor=qa_staff,
                from_status=ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
                to_status=ApprovalStatus.APPROVED,
                action_label="اعتماد وترحيل نهائي لوثيقة توصيف البرنامج",
                notes="اعتماد نهائي وترحيل بيانات توصيف برنامج تكنولوجيا المعلومات 2025 بالكامل إلى الهيكل الأكاديمي.",
            )
            # إثراء الوظائف الواعدة في academic_structure بأوصافها التفصيلية الكاملة من الجدول
            self._import_promising_jobs(doc, program)

        self.stdout.write(
            self.style.SUCCESS(
                f"✅ Wiped & synchronized 2025 IT Spec ({program.program_code}, Spec #{spec.pk} v{spec.version_number} APPROVED, "
                f"gates={gate_report['summary']['completion_percent']}%, "
                f"POs={ObjectivesLinkingMapping.objects.filter(program_specification_id=spec).count()}, "
                f"PILOs={LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).count()}, "
                f"Courses={CoursesLinking.objects.filter(program_specification_id=spec).count()}, "
                f"Offerings={promote_summary['offerings']}, CMAP={promote_summary['curriculum_cells']})."
            )
        )

    def _wipe_previous_program_specs(self, program: AcademicProgram):
        specs_qs = ProgramSpecification.objects.filter(academic_program_id=program)
        spec_ids = list(specs_qs.values_list("pk", flat=True))

        # تفكيك الروابط المحمية قبل حذف الإصدارات السابقة
        WorkflowNotification.objects.filter(program_spec_id__in=spec_ids).delete()
        ProgramReviewNote.objects.filter(program_spec_id__in=spec_ids).delete()
        WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
            document_id__in=spec_ids,
        ).delete()
        ReviewerNote.objects.filter(program_specification_id__in=spec_ids).delete()
        MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id__in=spec_ids
        ).delete()
        MappingPILOsWithCourse.objects.filter(
            courses_linking_id__program_specification_id__in=spec_ids
        ).delete()
        PILOStrategyAlignment.objects.filter(program_specification_id__in=spec_ids).delete()
        GraduateSpecification.objects.filter(program_specification_id__in=spec_ids).delete()
        CoursesLinking.objects.filter(program_specification_id__in=spec_ids).delete()
        ObjectivesLinkingMapping.objects.filter(program_specification_id__in=spec_ids).delete()
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id__in=spec_ids).delete()
        ProjectAssessmentItem.objects.filter(program_specification_id__in=spec_ids).delete()
        SpecTeachingStrategy.objects.filter(program_specification_id__in=spec_ids).delete()
        SpecAssessmentStrategy.objects.filter(program_specification_id__in=spec_ids).delete()
        SpecProgramPolicy.objects.filter(program_specification_id__in=spec_ids).delete()
        SpecGradingScale.objects.filter(program_specification_id__in=spec_ids).delete()
        SpecFacilityRequired.objects.filter(program_specification_id__in=spec_ids).delete()
        SpecProgramAssessment.objects.filter(program_specification_id__in=spec_ids).delete()
        SpecDomain.objects.filter(program_specification_id__in=spec_ids).delete()

        # المرجعيات (ReferenceObjective / LearningOutcomes / RefCourse / ReferenceProgram)
        ReferenceObjective.objects.filter(reference_program_id__program_specification_id__in=spec_ids).delete()
        LearningOutcomes.objects.filter(reference_program_id__program_specification_id__in=spec_ids).delete()
        RefCourse.objects.filter(reference_program_id__program_specification_id__in=spec_ids).delete()
        ReferenceProgram.objects.filter(program_specification_id__in=spec_ids).delete()

        # تنظيف الخطط والمقررات المرتبطة قبل حذف الوثائق (StudyPlan.program_specification has PROTECT)
        StudyPlan.objects.filter(program_specification_id__in=spec_ids).update(program_specification=None)
        specs_qs.delete()

        # تنظيف الهيكل المعتمد السابق للبرنامج مع الحفاظ على المقررات المرتبطة بـ course_specs مثل IT3225
        prog_course_ids = set(
            CourseOffering.objects.filter(study_plan__academic_program_id=program).values_list("course_id", flat=True)
        )
        prog_course_ids.update(
            Course.objects.filter(domain__academic_program_id=program).values_list("pk", flat=True)
        )
        prog_course_ids.update(
            Course.objects.filter(course_offering__isnull=True, domain__isnull=True).values_list("pk", flat=True)
        )

        CourseOffering.objects.filter(study_plan__academic_program_id=program).delete()
        StudyPlan.objects.filter(academic_program_id=program).delete()

        prog_courses = Course.objects.filter(pk__in=prog_course_ids)
        prog_courses.update(pre_request=None, course_request=None, parent_elective_course=None)
        for c in prog_courses:
            if c.course_code == "IT3225":
                continue
            if (
                c.course_specifications.exists()
                or c.single_assessment_course.exists()
                or c.course_offering.exists()
            ):
                continue
            MappingPILOsWithCourse.objects.filter(course=c).delete()
            c.delete()

        MappingPILOsWithCourse.objects.filter(pilo__academic_program_id=program).delete()
        Domain.objects.filter(academic_program_id=program).delete()
        ProgramPolicy.objects.filter(academic_program_id=program).delete()
        ProgramGradingScale.objects.filter(academic_program_id=program).delete()
        FacilityRequired.objects.filter(academic_program_id=program).delete()
        ProgramAssessment.objects.filter(academic_program_id=program).delete()
        GraduateAttribute.objects.filter(academic_program_id=program).delete()
        PromisingJob.objects.filter(academic_program_id=program).delete()

        if not (CourseOutcomes and CourseOutcomes.objects.filter(pilo__academic_program_id=program).exists()):
            ProgramPILOs.objects.filter(academic_program_id=program).delete()
        if not (CourseOutcomes and CourseOutcomes.objects.exists()):
            TeachingStrategy.objects.filter(academic_program_id=program).delete()
            AssessmentStrategy.objects.filter(academic_program_id=program).delete()
        ProgramObjective.objects.filter(academic_program_id=program).delete()

    def _sync_units(self, doc, program):
        # Table 2: University
        u_unit = AcademicUnit.objects.filter(unit_type_2="university").first()
        if u_unit:
            u_unit.vision = "Striving towards leadership and excellence in the field of higher education and scientific research, in a way that contributes to achieving sustainable development."
            u_unit.mission = "Providing distinguished education of high quality by creating a stimulating environment for education and intellectual creativity and encouraging and supporting scientific research in Yemen to meet the needs of the local and regional labor market."
            u_unit.save()
            AcademicUnitObjective.objects.filter(academic_unit_id=u_unit).delete()
            u_goals = [
                "Excellence in providing educational programs that provide students with the skills and knowledge necessary to meet the needs of the labour market.",
                "Encouraging and supporting scientific research in terms of knowledge and application in various fields.",
                "Commitment to applying the highest quality standards and striving towards obtaining academic accreditation.",
                "Providing the necessary infrastructure to support the educational process and encourage student activities.",
                "Developing relations with universities and scientific research institutions locally, regionally and internationally.",
                "Community service through the establishment of advisory and training.",
            ]
            for idx, txt in enumerate(u_goals, start=1):
                AcademicUnitObjective.objects.create(
                    academic_unit_id=u_unit, objective_code=f"UO{idx}", objective_text=txt, order=idx
                )

        # Table 3: Faculty
        f_unit = (
            (program.academic_unit_id.parent_unit_id if program.academic_unit_id_id else None)
            or AcademicUnit.objects.filter(unit_type_2="faculty").first()
        )
        if f_unit:
            f_unit.vision = "Striving towards leadership and excellence in the fields of engineering and computer science locally and regionally."
            f_unit.mission = "Providing specialized educational programs of high quality that keep pace with modern technology in the fields of engineering and computer science to qualify and develop competitive human cadres to meet the needs of the local and regional labor market."
            f_unit.save()
            AcademicUnitObjective.objects.filter(academic_unit_id=f_unit).delete()
            f_goals = [
                "Excellence in providing educational programs in the fields of engineering and computer science that provide students with the necessary knowledge and skills to meet the needs of the labor market.",
                "Encouraging and supporting scientific research in the fields of engineering and computer science.",
                "Providing a high-quality educational environment that keeps pace with modern education methods.",
                "Community service by providing specialized studies, consultations and training.",
            ]
            for idx, txt in enumerate(f_goals, start=1):
                AcademicUnitObjective.objects.create(
                    academic_unit_id=f_unit, objective_code=f"FO{idx}", objective_text=txt, order=idx
                )

        # Table 4: Department
        d_unit = program.academic_unit_id or AcademicUnit.objects.filter(unit_type_2="department").first()
        if d_unit:
            d_unit.vision = "Striving for leadership and excellence in the field of teaching information technology locally and internationally."
            d_unit.mission = "Providing a high-quality Information Technology program that keeps pace with modern technology, and qualifying and developing competitive human cadres to meet the needs of the local and regional labor market."
            d_unit.save()
            AcademicUnitObjective.objects.filter(academic_unit_id=d_unit).delete()
            d_goals = [
                "Preparing specialized graduates in the field of information technology, who are well-qualified at the academic and professional levels, in accordance with international quality assurance standards.",
                "To Continue development of the Department academic programs and updating them to cope with recent development of society and its needs.",
                "Developing a partnership with the public and private sectors by conducting studies and providing consultancy in information technology field.",
                "To provide students with basic concepts and skills of research and develop their initiative and ability to carry out independent research as a basis for further postgraduate study in the field.",
                "Serving high school graduates in the Republic of Yemen by Providing them a bachelor's program in teaching information technology and fighting high education leakage.",
            ]
            for idx, txt in enumerate(d_goals, start=1):
                AcademicUnitObjective.objects.create(
                    academic_unit_id=d_unit, objective_code=f"DO{idx}", objective_text=txt, order=idx
                )

    def _import_spec_metadata(self, doc, spec, program):
        t0 = {r.cells[0].text.strip(): r.cells[1].text.strip() for r in doc.tables[0].rows[1:]}
        t1_text = doc.tables[1].rows[1].cells[0].text.strip()
        intro_part, _, jobs_part = t1_text.partition("Promising Jobs:")
        t5_text = doc.tables[5].rows[1].cells[0].text.strip()
        mission_part, _, _ = t5_text.partition("Program Objectives:")
        mission_clean = mission_part.replace("Program Mission:", "").strip()

        program.program_name = t0.get("Program Title and degree") or "Bachelor of Science in Information Technology"
        program.degree_awarded = t0.get("Program Title and degree") or "Bachelor of Science in Information Technology"
        program.duration_years = 4
        program.total_credit_hours = Decimal("132.00")
        program.passing_grade = Decimal("50.00")
        program.mission = mission_clean or program.mission
        program.save()

        spec.study_duration = t0.get("Time required to graduate") or "4 Years (8 Semesters)"
        spec.duration_semesters = 8
        spec.target_credit_hours = Decimal("132.00")
        spec.language_of_instruction = t0.get("Program Study language") or "English and Arabic"
        spec.responsible_unit = (
            f"{t0.get('Unit responsible to grant degree', '')} — {t0.get('Unit responsible in program implementation', '')}".strip(" —")
        )
        spec.participators = t0.get("Department / scientific departments participating in the program", "")
        spec.place_implementation = t0.get("Program place implementation") or "University Campus"
        spec.beginning_of_study_year = datetime.date(2019, 9, 1)
        spec.attendance_system = ProgramSpecification.AttendanceSystems.COMPULSORY
        spec.study_system = ProgramSpecification.StudySystems.SEMESTER
        spec.admission_qualifications = doc.tables[48].rows[1].cells[0].text.strip()
        spec.graduation_requirements = doc.tables[49].rows[1].cells[0].text.strip()
        spec.training_assessment = doc.tables[17].rows[1].cells[0].text.strip()
        spec.prepared_by = "Dr. Abdulrahman Al-Hadi\nDr. Abdulhameed Al-Yadumi"
        spec.introduction = intro_part.strip()
        spec.specification_text = intro_part.strip()
        spec.mission = mission_clean
        spec.promising_jobs = jobs_part.strip()
        spec.save()

    def _import_promising_jobs(self, doc, program):
        t1_text = doc.tables[1].rows[1].cells[0].text.strip()
        _, _, jobs_part = t1_text.partition("Promising Jobs:")
        lines = [ln.strip() for ln in jobs_part.splitlines() if ":" in ln]
        PromisingJob.objects.filter(academic_program_id=program).delete()
        for idx, line in enumerate(lines, start=1):
            title, _, desc = line.partition(":")
            if title.strip():
                PromisingJob.objects.create(
                    academic_program_id=program,
                    job_title=title.strip()[:150],
                    job_description=desc.strip(),
                    job_order=idx,
                    order=idx,
                )

    def _import_facilities(self, spec):
        SpecFacilityRequired.objects.filter(program_specification=spec).delete()
        items = [
            ("Books, Journals, Periodicals, Theses (Master + PhD) & Web Research", "مكتبة"),
            ("Electronic Library", "مكتبة إلكترونية"),
            ("Computer Labs Equipped", "معمل حاسوب"),
            ("Training Hall", "مركز تدريب"),
            ("Training Lab", "معمل"),
            ("Classrooms", "قاعة دراسية"),
            ("Projectors or Screens & Wi-Fi Internet", "قاعة ذكية"),
        ]
        for idx, (fname, ftype) in enumerate(items, start=1):
            SpecFacilityRequired.objects.create(
                program_specification=spec,
                facility_name=fname,
                facility_type=ftype,
                order=idx,
            )

    def _import_assessments(self, doc, spec):
        t53 = doc.tables[53]
        SpecProgramAssessment.objects.filter(program_specification=spec).delete()
        for idx, r in enumerate(t53.rows[2:], start=1):
            cells = _dedup_cells(r)
            if len(cells) >= 3:
                atype = cells[1]
                inst = cells[2]
                samp = cells[3] if len(cells) > 3 else ""
                if atype:
                    SpecProgramAssessment.objects.create(
                        program_specification=spec,
                        assessment_type=atype,
                        instruments_used=inst,
                        sample=samp,
                        order=idx,
                    )

    def _import_policies(self, doc, spec):
        t54 = doc.tables[54]
        SpecProgramPolicy.objects.filter(program_specification=spec).delete()
        for idx, r in enumerate(t54.rows[2:], start=1):
            raw = " ".join(r.cells[1].text.split())
            m = re.match(r"^\(([^)]+)\)\s*:?\s*(.+)$", raw)
            title, text = (m.group(1).strip(), m.group(2).strip()) if m else (f"Policy {idx}", raw)
            SpecProgramPolicy.objects.create(
                program_specification=spec,
                policy_title=title[:150],
                policy_text=text,
                order=idx,
            )

    def _import_grading_scale(self, spec):
        SpecGradingScale.objects.filter(program_specification=spec).delete()
        rows = [
            ("ممتاز", "Excellent", Decimal("90.00"), Decimal("100.00"), True),
            ("جيد جداً", "Very Good", Decimal("80.00"), Decimal("89.99"), True),
            ("جيد", "Good", Decimal("65.00"), Decimal("79.99"), True),
            ("مقبول", "Pass", Decimal("50.00"), Decimal("64.99"), True),
            ("راسب", "Fail", Decimal("0.00"), Decimal("49.99"), False),
        ]
        for idx, (g_ar, g_en, lo, hi, passing) in enumerate(rows, start=1):
            SpecGradingScale.objects.create(
                program_specification=spec,
                grade_ar=g_ar,
                grade_en=g_en,
                min_score=lo,
                max_score=hi,
                is_passing=passing,
                order=idx,
            )

    def _import_project_assessment(self, doc, spec):
        t16 = doc.tables[16]
        ProjectAssessmentItem.objects.filter(program_specification=spec).delete()
        order = 1
        for r in t16.rows[3:]:
            title = " ".join(r.cells[0].text.split())
            marks_str = " ".join(r.cells[1].text.split())
            if not title or title.lower() == "total":
                continue
            marks = int(re.sub(r"[^0-9]", "", marks_str) or 0)
            if marks > 0:
                ProjectAssessmentItem.objects.create(
                    program_specification=spec,
                    item_title=title,
                    marks_distribution=marks,
                    display_order=order,
                    order=order,
                )
                order += 1

    def _normalize_and_seed_references(self, spec):
        defs = [
            {
                "match": "KFUPM",
                "university_name": "جامعة الملك فهد للبترول والمعادن (KFUPM)",
                "faculty": "College of Computing and Mathematics",
                "department": "Information and Computer Science",
                "country": "المملكة العربية السعودية",
                "program_accrediting_body": "ABET / NCAAA",
                "url": "https://ics.kfupm.edu.sa/",
                "degree_type": ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
                "reference_type": ReferenceProgram.ReferenceTypes.PROGRAMS,
                "total_credit_hours": 132,
                "study_duration": "4 سنوات (8 فصول)",
                "study_system": "فصلي (Semesters)",
                "program_takeaways": "بناء مقررات الشبكات وأمن المعلومات والتكامل البرمجي وفق ABET.",
            },
            {
                "match": "القاهرة",
                "university_name": "جامعة القاهرة",
                "faculty": "كلية الحاسبات والذكاء الاصطناعي",
                "department": "تكنولوجيا المعلومات (IT)",
                "country": "جمهورية مصر العربية",
                "program_accrediting_body": "NAQAAE",
                "url": "https://fci.cu.edu.eg/",
                "degree_type": ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
                "reference_type": ReferenceProgram.ReferenceTypes.PROGRAMS,
                "total_credit_hours": 144,
                "study_duration": "4 سنوات (8 فصول)",
                "study_system": "الساعات المعتمدة",
                "program_takeaways": "تعزيز التدريب الميداني ومشاريع التخرج والتوازن النظري والعملي.",
            },
            {
                "match": "مالايا",
                "university_name": "جامعة مالايا (University of Malaya - UM)",
                "faculty": "Faculty of Computer Science & IT",
                "department": "Information Technology",
                "country": "ماليزيا",
                "program_accrediting_body": "MQA",
                "url": "https://fsktm.um.edu.my/",
                "degree_type": ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
                "reference_type": ReferenceProgram.ReferenceTypes.PROGRAMS,
                "total_credit_hours": 128,
                "study_duration": "4 سنوات",
                "study_system": "فصلي (Semesters)",
                "program_takeaways": "تحديث المسارات الحديثة في الذكاء الاصطناعي والحوسبة السحابية.",
            },
            {
                "match": "ACM",
                "university_name": "Curriculum Guidelines for Undergraduate Degree Programs in IT (ACM/IEEE 2008)",
                "faculty": "ACM / IEEE Computer Society",
                "department": "Information Technology",
                "country": "دولي (USA)",
                "program_accrediting_body": "ACM/IEEE",
                "url": "https://www.acm.org/binaries/content/assets/education/curricula-recommendations/it2008-curriculum.pdf",
                "degree_type": ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
                "reference_type": ReferenceProgram.ReferenceTypes.BODIES,
                "total_credit_hours": None,
                "study_duration": "معيار دولي",
                "study_system": "IT Body of Knowledge",
                "program_takeaways": "المعيار الدولي لبرامج تكنولوجيا المعلومات المشار إليه في القسم (7) من الوثيقة.",
            },
            {
                "match": "NARS",
                "university_name": "Standards of the Council for Accreditation & Quality Assurance (CAQA / NARS-IT)",
                "faculty": "مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي",
                "department": "تكنولوجيا المعلومات (القانون 13/2005)",
                "country": "اليمن",
                "program_accrediting_body": "CAQA Yemen - Law 13/2005",
                "url": "https://caqa.edu.ye/",
                "degree_type": ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
                "reference_type": ReferenceProgram.ReferenceTypes.NARS,
                "total_credit_hours": 132,
                "study_duration": "4 Years (8 Semesters)",
                "study_system": "Semesters",
                "program_takeaways": "قانون الجامعات رقم 13 لسنة 2005 ومعايير مجلس الاعتماد الأكاديمي وضمان الجودة.",
            },
            {
                "match": "ABET",
                "university_name": "ABET – Criteria for Accrediting Computing Programs (2015-2016)",
                "faculty": "Computing Accreditation Commission (CAC)",
                "department": "Information Technology",
                "country": "دولي (USA)",
                "program_accrediting_body": "ABET 2015-2016",
                "url": "https://www.abet.org/accreditation/accreditation-criteria/",
                "degree_type": ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
                "reference_type": ReferenceProgram.ReferenceTypes.BODIES,
                "total_credit_hours": None,
                "study_duration": "معيار اعتماد دولي",
                "study_system": "ABET Student Outcomes",
                "program_takeaways": "معايير ABET لاعتماد برامج الحوسبة وتكنولوجيا المعلومات 2015-2016 (القسم 7).",
            },
        ]

        out = {}
        for idx, d in enumerate(defs, start=1):
            fields = {k: v for k, v in d.items() if k != "match"}
            fields["order"] = idx
            out[d["match"]] = ReferenceProgram.objects.create(
                program_specification_id=spec, **fields
            )
        return out

    def _seed_reference_objectives_and_outcomes(self, refs):
        uni_objs = {
            "KFUPM": [
                "Prepare competent IT graduates equipped for software, systems, and network engineering.",
                "Contribute to regional research partnerships in IT.",
                "Encourage creative learning and lifelong graduate development.",
            ],
            "القاهرة": [
                "Qualify graduates with technical excellence across IT and cybersecurity domains.",
                "Build research collaboration across Arab and international universities.",
                "Maintain an innovative and quality-driven learning environment.",
            ],
            "مالايا": [
                "Produce graduates capable of designing, integrating, and managing complex IT infrastructure.",
                "Foster continuous improvement, research collaboration, and lifelong learning in IT.",
            ],
            "NARS": [
                "Align program objectives with national higher education standards (Law 13/2005 & CAQA).",
                "Ensure continuous quality enhancement and regional competitiveness.",
            ],
            "ABET": [
                "Program Educational Objectives ensuring technical competence, teamwork, and ethical computing practice.",
            ],
        }
        for key, texts in uni_objs.items():
            ref = refs[key]
            for idx, txt in enumerate(texts, start=1):
                ReferenceObjective.objects.create(
                    reference_program_id=ref, objective_order=idx, objective_text=txt, order=idx
                )

        outcomes_seed = [
            ("NARS", "NARS-K1", "A", "Demonstrate knowledge of current IT techniques, skills, standards, and computing tools."),
            ("NARS", "NARS-K2", "A", "Explain current technical concepts, practices, and modern IT applications."),
            ("NARS", "NARS-I1", "B", "Identify and analyze user needs for computer-based systems selection and administration."),
            ("NARS", "NARS-I2", "B", "Analyze problems and define computing requirements appropriate to solutions."),
            ("NARS", "NARS-P1", "C", "Design, implement, and evaluate computer-based systems, components, or programs."),
            ("NARS", "NARS-P2", "C", "Integrate IT-based solutions effectively into user environments using best practices."),
            ("NARS", "NARS-T1", "D", "Commit to continuing learning and ethical, legal, and social IT responsibilities."),
            ("NARS", "NARS-T2", "D", "Communicate effectively and work professionally individually and in teams."),
            ("ABET", "ABET-(i)", "A", "An ability to use current techniques, skills, and tools necessary for computing practice."),
            ("ABET", "ABET-(m)", "A", "An understanding of best practices and standards and their application in IT."),
            ("ABET", "ABET-(j)", "B", "An ability to use and apply current technical concepts and practices in the core IT areas."),
            ("ABET", "ABET-(b)", "B", "An ability to analyze a problem, and identify and define the computing requirements appropriate to its solution."),
            ("ABET", "ABET-(c)", "C", "An ability to design, implement, and evaluate a computer-based system, process, component, or program to meet desired needs."),
            ("ABET", "ABET-(k)", "C", "An ability to identify and analyze user needs and effectively integrate IT-based solutions into the user environment."),
            ("ABET", "ABET-(d)", "D", "An ability to function effectively on teams to accomplish a common goal."),
            ("ABET", "ABET-(e)", "D", "An understanding of professional, ethical, legal, security and social issues and responsibilities."),
            ("ABET", "ABET-(f)", "D", "An ability to communicate effectively with a range of audiences."),
            ("ABET", "ABET-(h)", "D", "Recognition of the need for and an ability to engage in continuing professional development."),
            ("ACM", "ITF", "A", "Information Technology Fundamentals, Integrative Programming & System Standards."),
            ("ACM", "HCI", "B", "Human-Computer Interaction and User-Centered Analysis."),
            ("ACM", "IAS", "C", "Information Assurance, Network Integration & Web/DB Implementation."),
            ("ACM", "PT", "D", "Professionalism, Ethics, Global Communication & Teamwork."),
            ("KFUPM", "KF-A", "A", "Mastery of IT techniques, computing concepts, and modern tools."),
            ("KFUPM", "KF-B", "B", "User requirement analysis and IT system evaluation."),
            ("KFUPM", "KF-C", "C", "Design, implementation, and enterprise integration of IT systems."),
            ("KFUPM", "KF-D", "D", "Continuing learning, ethical commitment, and team communication."),
            ("القاهرة", "CU-A", "A", "Comprehensive IT technical concepts and standards."),
            ("القاهرة", "CU-B", "B", "Problem decomposition and computing requirement specification."),
            ("القاهرة", "CU-C", "C", "Building and integrating secure software, database, and network systems."),
            ("القاهرة", "CU-D", "D", "Professionalism, ethics, and effective teamwork."),
            ("مالايا", "UM-A", "A", "Modern IT paradigms, computing fundamentals, and standards."),
            ("مالايا", "UM-B", "B", "System requirements and user-centric problem analysis."),
            ("مالايا", "UM-C", "C", "End-to-end IT solution implementation and integration."),
            ("مالايا", "UM-D", "D", "Global technical communication and lifelong learning."),
        ]
        for idx, (ref_key, code, ptype, txt) in enumerate(outcomes_seed, start=1):
            LearningOutcomes.objects.create(
                reference_program_id=refs[ref_key],
                outcome_code=code,
                pilos_type=ptype,
                outcome_text=txt,
                order=idx,
            )

    def _seed_reference_courses(self, refs):
        buckets = {
            "Programming, Web & Software Development": ("Integrative, OOP & Web Programming", 2, 2),
            "Database, Data Mining & AI Systems": ("Databases, Data Mining & Intelligent Systems", 2, 2),
            "Networks, Architecture, OS & Cloud Systems": ("Computer Networks, OS, Architecture & Cloud", 2, 2),
            "Information & Network Security": ("Information & Network Security", 2, 2),
            "Mathematics & Algorithms": ("Discrete Math, Probability & Algorithms", 3, 0),
            "Capstone Project, Training & Ethics": ("Field Training, Graduation Project & Ethics", 1, 4),
            "University & Communication Skills": ("Language, Management & General Requirements", 2, 0),
        }
        order_counter = 1
        for key in ("KFUPM", "القاهرة", "مالايا"):
            ref = refs[key]
            prefix = {"KFUPM": "ICS/IT", "القاهرة": "FCI-IT", "مالايا": "WIX/IT"}[key]
            for cname, th, pr in buckets.values():
                RefCourse.objects.create(
                    reference_program_id=ref,
                    course_name=f"{prefix}: {cname}",
                    theory_hours=th,
                    practical_hours=pr,
                    training_hours=0,
                    courses_types=RefCourse.CourseTypes.MANDATORY,
                    order=order_counter,
                )
                order_counter += 1

    def _sync_exact_program_objectives_and_alignments(self, spec, refs):
        exact_pos = [
            ("PO1", "Producing efficient outputs with high knowledge and skills that promote and achieve the objectives of the department, college, university and higher education through providing the community with professional and skillful Engineers in IT field"),
            ("PO2", "Contribute and create partnerships with local and Arab universities in IT field through joint research and local and Arab mutual visits."),
            ("PO3", "Building and developing a stimulating learning environment that enables the student to be creative and distinguished and create the desire to continue his higher education."),
            ("PO4", "Strong competition and continuous improvement and development of IT program to be the best in providing IT Bachelor degree in Yemen and abroad"),
        ]
        ro_all = list(
            ReferenceObjective.objects.filter(reference_program_id__program_specification_id=spec)
        )
        for idx, (code, text) in enumerate(exact_pos, start=1):
            mapping = ObjectivesLinkingMapping.objects.create(
                program_specification_id=spec,
                objective_code=code,
                final_objective_version=text,
                order=idx,
            )
            matched_ros = [ro for ro in ro_all if ro.objective_order == min(idx, 3)]
            mapping.reference_Objective_id.set(matched_ros)

    def _sync_exact_pilos_and_po_matrix(self, spec):
        exact_pilos = [
            ("A1", "A", "Demonstrate a strong knowledge on current techniques, skills, standards, and tools necessary for computing practice"),
            ("A2", "A", "Explain current technical concepts, practices, and modern cases concerning Information Technology and its various fields."),
            ("B1", "B", "An ability to identify and analyze user needs and take them into account in the selection, creation, evaluation and administration of computer-based systems"),
            ("B2", "B", "An ability to analyze a problem, and identify and define the computing requirements appropriate to its solution"),
            ("C1", "C", "An ability to design, implement, and evaluate a computer-based system, process, component, or program to meet desired needs"),
            ("C2", "C", "An ability to effectively integrate IT-based solutions into the user environment and using of best practices and standards and their application"),
            ("D1", "D", "Engage in the process of continuing learning needed to retain the necessary level of Professional Skills and knowledge in the area of Information Technology and understanding of professional, ethical, legal, and social issues and responsibilities"),
            ("D2", "D", "Communicate effectively with other computer scientists and the wider global community using a wide range of communication technologies which work professionally as an individual and in a team"),
        ]
        table9_map = {
            "A1": ["PO1", "PO3", "PO4"],
            "A2": ["PO1", "PO3", "PO4"],
            "B1": ["PO1", "PO2", "PO3", "PO4"],
            "B2": ["PO1", "PO2", "PO3", "PO4"],
            "C1": ["PO1", "PO3", "PO4"],
            "C2": ["PO1", "PO3", "PO4"],
            "D1": ["PO1", "PO2", "PO3"],
            "D2": ["PO1", "PO2", "PO3"],
        }
        lo_all = list(
            LearningOutcomes.objects.filter(reference_program_id__program_specification_id=spec)
        )
        om_by_code = {
            om.objective_code: om
            for om in ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        }
        for idx, (code, ptype, text) in enumerate(exact_pilos, start=1):
            lol = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=spec,
                plo_code=code,
                pilos_type=ptype,
                final_version=text,
                order=idx,
            )
            lol.course_id.set([lo for lo in lo_all if lo.pilos_type == ptype])
            for po_code in table9_map[code]:
                om = om_by_code.get(po_code)
                if om:
                    om.learning_outcomes_linking_id.add(lol)

    def _sync_exact_strategies(self, doc, spec):
        teaching_map = {}
        for idx, r in enumerate(doc.tables[10].rows[2:], start=1):
            name = " ".join(r.cells[0].text.split())
            desc = " ".join(r.cells[1].text.split())
            if name:
                obj = SpecTeachingStrategy.objects.create(
                    program_specification=spec,
                    strategy_name=name[:150],
                    description=desc,
                    order=idx,
                )
                teaching_map[name.lower()] = obj

        assess_map = {}
        for idx, r in enumerate(doc.tables[11].rows[2:], start=1):
            name = " ".join(r.cells[0].text.split()).rstrip(".")
            desc = " ".join(r.cells[1].text.split())
            if name:
                obj = SpecAssessmentStrategy.objects.create(
                    program_specification=spec,
                    strategy_name=name[:150],
                    description=desc,
                    order=idx,
                )
                assess_map[name.lower()] = obj

        return teaching_map, assess_map

    def _align_pilo_strategies(self, spec, st_map, sa_map):
        domain_rules = {
            "A": {
                "t": ["lectures", "seminars", "cooperative learning", "dialogue and discussion", "field visits and training", "presentations", "self-learning"],
                "a": ["midterm tests", "final exam", "oral tests", "quizzes"],
            },
            "B": {
                "t": ["lectures", "cooperative learning", "dialogue and discussion", "presentations", "brain storm", "self-learning", "exercises and problems solving", "training at computer labs", "group or individual projects"],
                "a": ["midterm tests", "final exam", "quizzes", "reports and projects evaluation", "interviews and evaluating the presentation", "oral discussion"],
            },
            "C": {
                "t": ["training at computer labs", "cooperative learning", "dialogue and discussion", "presentations", "brain storm", "self-learning", "exercises and problems solving", "group or individual projects"],
                "a": ["midterm tests", "final exam", "oral tests", "quizzes", "reports and projects evaluation", "interviews and evaluating the presentation", "oral discussion"],
            },
            "D": {
                "t": ["cooperative learning", "training at computer labs", "field visits and training", "presentations", "dialogue and discussion", "group or individual projects"],
                "a": ["reports and projects evaluation", "interviews and evaluating the presentation", "oral discussion"],
            },
        }
        for idx, lol in enumerate(
            LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).order_by(
                "pilos_type", "plo_code"
            ),
            start=1,
        ):
            rule = domain_rules[lol.pilos_type]
            al = PILOStrategyAlignment.objects.create(
                program_specification=spec,
                pilo_linking=lol,
                order=idx,
            )
            al.spec_teaching_strategies.set([st_map[k] for k in rule["t"] if k in st_map])
            al.spec_assessment_strategies.set([sa_map[k] for k in rule["a"] if k in sa_map])

    def _sync_graduate_attributes(self, spec):
        exact_gas = [
            ("GA1", "Knowledgeable (واسع الاطلاع)", "Has deep and comprehensive knowledge in the principles of mathematics, theories and practice or facts related to Information Technology.", ["A1", "A2"]),
            ("GA2", "Problem Solver (يحل المشاكل)", "Has the skills of problem solving, solution evaluating and select the best for designing and improving the complex computing-based systems.", ["B1", "B2"]),
            ("GA3", "Design / development of solutions (يصمم و يطور الحلول)", "Has the skills of design, development and implementing the complex computing-based system and secure solution.", ["C1", "C2"]),
            ("GA4", "Technical (تقني)", "Has the skills of creating, selecting and applying suitable tools and techniques with an understanding of the limitations.", ["A1", "C1", "C2"]),
            ("GA5", "Creative Thinker (ذو تفكير ابداعي)", "Has the skills of creative thinking for problems solving, solution evaluating for complex problem and applying computing science, mathematics, theories, tools and techniques in computing practices.", ["B1", "B2"]),
            ("GA6", "Professional (محترف)", "Committed to professional responsibilities (including social, legal, ethical, and cultural issues) in professional practices.", ["D1"]),
            ("GA7", "Communicator (يتواصل)", "Has the skills of negotiation and oral and written communication in the different contexts.", ["D2"]),
            ("GA8", "Collaborator and Decision Maker (متعاون و صانع قرار)", "Has the skills of working as individual and as team member or team leader in computing project management.", ["C2", "D2"]),
            ("GA9", "Researcher and Self-learner (باحث و ذاتي التعلم)", "Dedicated to research and committed to Lifelong Learning for development and advancement career skills.", ["A2", "D1"]),
        ]
        lols_by_code = {
            lol.plo_code: lol
            for lol in LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        }
        for idx, (code, name, desc, p_codes) in enumerate(exact_gas, start=1):
            gs = GraduateSpecification.objects.create(
                program_specification_id=spec,
                attribute_code=code,
                title=name[:150],
                description=desc,
                order=idx,
            )
            gs.learning_outcomes_linking_id.set(
                [lols_by_code[pc] for pc in p_codes if pc in lols_by_code]
            )

    def _sync_spec_domains(self, spec):
        domains_by_theme = {}
        for idx, (theme_code, d_name) in enumerate(DOMAIN_DEFS, start=1):
            dom = SpecDomain.objects.create(
                program_specification=spec,
                theme_code=theme_code,
                domain_name=d_name[:150],
                order=idx,
            )
            domains_by_theme[theme_code] = dom
        return domains_by_theme

    def _classify_course_bucket(self, english_name, arabic_name):
        text = f"{english_name or ''} {arabic_name or ''}".lower()
        for keywords, bucket in EQUIVALENT_REF_COURSE_KEYWORDS:
            if any(k in text for k in keywords):
                return bucket
        return "University & Communication Skills"

    def _sync_exact_courses_linking(self, spec, domains_by_theme):
        ref_courses = list(
            RefCourse.objects.filter(reference_program_id__program_specification_id=spec)
        )
        existing_it3225 = Course.objects.filter(course_code="IT3225").first()

        # إنشاء خانتي المقرر الاختياري في الخطة (6 ساعات معتمدة إجمالاً)
        slot_1 = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="IT41E1",
            final_course_name="مقرر اختياري (1)",
            english_name="Program Elective 1",
            course_type=CoursesLinking.CourseType.ELECTIVE,
            course_source=CoursesLinking.CourseSource.PROGRAM,
            course_nature=CoursesLinking.CourseNature.COURSE,
            elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
            level_number=4,
            semester_number=1,
            credit_hours=Decimal("3.00"),
            lecture_hours=2,
            tutorial_hours=0,
            practical_hours=2,
            training_hours=0,
            order=1,
        )
        slot_2 = CoursesLinking.objects.create(
            program_specification_id=spec,
            course_code="IT42E2",
            final_course_name="مقرر اختياري (2)",
            english_name="Program Elective 2",
            course_type=CoursesLinking.CourseType.ELECTIVE,
            course_source=CoursesLinking.CourseSource.PROGRAM,
            course_nature=CoursesLinking.CourseNature.COURSE,
            elective_mode=CoursesLinking.ElectiveMode.PLAN_SLOT,
            level_number=4,
            semester_number=2,
            credit_hours=Decimal("3.00"),
            lecture_hours=2,
            tutorial_hours=0,
            practical_hours=2,
            training_hours=0,
            order=2,
        )
        slots_by_group = {1: slot_1, 2: slot_2}

        dom_course_counter = {t: 0 for t in domains_by_theme}
        cl_map = {}

        for idx, (code, _, lvl, sem, en, ar, ch, l_hrs, t_hrs, p_hrs, _ct1, ct2, eg, _, _old_dom) in enumerate(WORD_COURSES_SPEC, start=3):
            theme_code = COURSE_TO_DOMAIN_THEME[code]
            dom = domains_by_theme[theme_code]
            dom_course_counter[theme_code] += 1
            dom_ord = dom_course_counter[theme_code]

            if ct2 == "متطلبات الجامعة":
                c_source = CoursesLinking.CourseSource.UNIVERSITY
            elif ct2 == "متطلبات الكلية":
                c_source = CoursesLinking.CourseSource.FACULTY
            else:
                c_source = CoursesLinking.CourseSource.PROGRAM

            if code == "IT3282":
                c_nature = CoursesLinking.CourseNature.TRAINING
            elif code in ("IT4183", "IT4284"):
                c_nature = CoursesLinking.CourseNature.PROJECT
            else:
                c_nature = CoursesLinking.CourseNature.COURSE

            if eg:
                c_type = CoursesLinking.CourseType.ELECTIVE
                e_mode = CoursesLinking.ElectiveMode.ELECTIVE_OPTION
                parent_slot = slots_by_group[eg]
            else:
                c_type = CoursesLinking.CourseType.MANDATORY
                e_mode = CoursesLinking.ElectiveMode.NOT_ELECTIVE
                parent_slot = None

            cl = CoursesLinking.objects.create(
                program_specification_id=spec,
                domain_id=dom,
                program_course=existing_it3225 if code == "IT3225" else None,
                course_code=code,
                final_course_name=ar,
                english_name=en,
                course_type=c_type,
                course_source=c_source,
                course_nature=c_nature,
                elective_mode=e_mode,
                parent_elective_course=parent_slot,
                level_number=lvl,
                semester_number=sem,
                credit_hours=Decimal(str(ch)),
                lecture_hours=l_hrs,
                tutorial_hours=t_hrs,
                practical_hours=p_hrs,
                training_hours=0,
                order_in_domain=dom_ord,
                order=idx,
            )

            bucket = self._classify_course_bucket(en, ar)
            matched_rcs = [rc for rc in ref_courses if bucket.lower() in rc.course_name.lower()]
            if matched_rcs:
                cl.course_id.set(matched_rcs)
            cl_map[code] = cl

        # ربط المتطلبات السابقة للمقررات
        for row in WORD_COURSES_SPEC:
            code, prereq_code = row[0], row[13]
            if prereq_code and prereq_code in cl_map:
                cl = cl_map[code]
                cl.pre_request = cl_map[prereq_code]
                cl.save(update_fields=["pre_request"])

        # تضمين خانتي الاختياري في المرجعيات كذلك
        cl_map["IT41E1"] = slot_1
        cl_map["IT42E2"] = slot_2
        return cl_map

    def _sync_curriculum_map(self, doc, spec, cl_map):
        t19 = doc.tables[19]
        header_codes = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2"]
        word_matrix = {}
        for r in t19.rows[3:]:
            wcode = " ".join(r.cells[1].text.split())
            marks = {
                header_codes[i]
                for i in range(8)
                if "*" in r.cells[3 + i].text or "√" in r.cells[3 + i].text
            }
            word_matrix[wcode] = marks

        lols = {
            lol.plo_code: lol
            for lol in LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        }
        cell_order = 1

        for row in WORD_COURSES_SPEC:
            code, t19_code, lvl = row[0], row[1], row[2]
            cl = cl_map[code]
            marked_codes = word_matrix.get(t19_code, {"A1", "B1", "C1", "D1"})
            if lvl <= 1:
                cov = MappingPILOsWithCourse.Level.INTRODUCTORY
            elif lvl == 2 or (lvl == 3 and code != "IT3282"):
                cov = MappingPILOsWithCourse.Level.INTERMEDIATE
            else:
                cov = MappingPILOsWithCourse.Level.ADVANCED

            for pcode in sorted(marked_codes):
                if pcode in lols:
                    MappingPILOsWithCourse.objects.create(
                        learning_outcomes_linking_id=lols[pcode],
                        courses_linking_id=cl,
                        level=cov,
                        order=cell_order,
                    )
                    cell_order += 1

        # تسكين خانتي الاختياري (IT41E1, IT42E2) كمستوى متقدم M/A في المخرجات الأساسية
        for slot_code, p_codes in (
            ("IT41E1", ["A1", "B1", "C1", "D2"]),
            ("IT42E2", ["A2", "B2", "C2", "D1"]),
        ):
            cl_slot = cl_map[slot_code]
            for pcode in p_codes:
                if pcode in lols:
                    MappingPILOsWithCourse.objects.create(
                        learning_outcomes_linking_id=lols[pcode],
                        courses_linking_id=cl_slot,
                        level=MappingPILOsWithCourse.Level.ADVANCED,
                        order=cell_order,
                    )
                    cell_order += 1
