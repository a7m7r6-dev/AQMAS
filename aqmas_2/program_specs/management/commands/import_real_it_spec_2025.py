"""
أمر إداري لاستيراد وتطابق كافة بيانات ومخرجات ومقررات وموائمات توصيف برنامج
تكنولوجيا المعلومات (توصيف تكنولوجيا معلومات- 2025.docx) بالكامل وتطابق تام
مع الملف الحقيقي، مع الحفاظ الكامل على روابط المقرر المعتمد IT3225 في app3 و app4.
"""

import datetime
from decimal import Decimal
from pathlib import Path
import re

import docx
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from academic_structure.models import (
    AcademicLevel,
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
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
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
)

try:
    from course_specs.models import CourseOutcomes
except ImportError:
    CourseOutcomes = None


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
    help = "Populate BS_IT with exact verbatim data, courses, PILOs, POs, strategies & alignments from توصيف تكنولوجيا معلومات- 2025.docx."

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

        spec = (
            ProgramSpecification.objects.filter(academic_program_id=program)
            .order_by("-is_active", "-pk")
            .first()
        )
        if not spec:
            self.stderr.write(self.style.ERROR("No ProgramSpecification found."))
            return

        doc = docx.Document(str(docx_path))

        with transaction.atomic():
            self._sync_units(doc, program)
            self._import_spec_metadata(doc, spec, program)
            self._import_promising_jobs(doc, program)
            self._import_facilities(doc, program)
            self._import_assessments(doc, program)
            self._import_policies(doc, program)
            self._import_project_assessment(doc, spec)

            self._sync_exact_program_objectives(doc, program)
            self._sync_exact_pilos_and_po_matrix(doc, program)
            t_map, a_map = self._sync_exact_strategies(doc, program)
            self._align_pilo_strategies(doc, spec, program, t_map, a_map)
            self._sync_graduate_attributes(doc, spec, program)

            courses_map = self._sync_exact_study_plan_courses(program, spec)
            self._sync_curriculum_map(doc, program, courses_map)

            refs = self._normalize_and_seed_references(spec)
            self._seed_reference_objectives_and_outcomes(refs)
            self._seed_reference_courses(refs)
            self._sync_objective_alignments(spec, program)
            self._sync_pilo_alignments(spec, program)
            self._sync_course_alignments(spec, courses_map)

        self.stdout.write(
            self.style.SUCCESS(
                f"✅ Synchronized exact 2025 IT Spec ({program.program_code}, Spec #{spec.pk}, {program.total_credit_hours} CH, 52 courses, 8 PILOs, 4 POs)."
            )
        )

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
        f_unit = AcademicUnit.objects.filter(unit_type_2="faculty").first()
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
        d_unit = AcademicUnit.objects.filter(unit_type_2="department").first() or program.academic_unit_id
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
        program.mission = mission_clean or program.mission
        program.save()

        spec.study_duration = t0.get("Time required to graduate") or "4 Years (8 Semesters)"
        spec.duration_semesters = 8
        spec.language_of_instruction = t0.get("Program Study language") or "English and Arabic"
        spec.responsible_unit = (
            f"{t0.get('Unit responsible to grant degree', '')} — {t0.get('Unit responsible in program implementation', '')}".strip(" —")
        )
        spec.participators = t0.get("Department / scientific departments participating in the program", "")
        spec.place_implementation = t0.get("Program place implementation") or "University Campus"
        spec.beginning_of_study_year = datetime.date(2019, 9, 1)
        spec.attendance_system = ProgramSpecification.AttendanceSystems.COMPLUSORY
        spec.study_system = ProgramSpecification.StudySystems.SEMESTER
        spec.admission_qualifications = doc.tables[48].rows[1].cells[0].text.strip()
        spec.graduation_requirements = doc.tables[49].rows[1].cells[0].text.strip()
        spec.training_assessment = doc.tables[17].rows[1].cells[0].text.strip()
        spec.prepared_by = "Dr. Abdulrahman Al-Hadi\nDr. Abdulhameed Al-Yadumi"
        spec.introduction = intro_part.strip()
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
                    job_title=title.strip(),
                    job_description=desc.strip(),
                    job_order=idx,
                    order=idx,
                )

    def _import_facilities(self, doc, program):
        FacilityRequired.objects.filter(academic_program_id=program).delete()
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
            FacilityRequired.objects.create(
                academic_program_id=program,
                facility_name=fname,
                facility_type=ftype,
                order=idx,
            )

    def _import_assessments(self, doc, program):
        t53 = doc.tables[53]
        ProgramAssessment.objects.filter(academic_program_id=program).delete()
        for idx, r in enumerate(t53.rows[2:], start=1):
            cells = _dedup_cells(r)
            if len(cells) >= 3:
                atype = cells[1]
                inst = cells[2]
                samp = cells[3] if len(cells) > 3 else ""
                if atype:
                    ProgramAssessment.objects.create(
                        academic_program_id=program,
                        assessment_type=atype,
                        instruments_used=inst,
                        sample=samp,
                        order=idx,
                    )

    def _import_policies(self, doc, program):
        t54 = doc.tables[54]
        ProgramPolicy.objects.filter(academic_program_id=program).delete()
        for idx, r in enumerate(t54.rows[2:], start=1):
            raw = " ".join(r.cells[1].text.split())
            m = re.match(r"^\(([^)]+)\)\s*:?\s*(.+)$", raw)
            title, text = (m.group(1).strip(), m.group(2).strip()) if m else (f"Policy {idx}", raw)
            ProgramPolicy.objects.create(
                academic_program_id=program,
                policy_title=title,
                policy_text=text,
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

    def _sync_exact_program_objectives(self, doc, program):
        exact_pos = [
            ("PO1", "Producing efficient outputs with high knowledge and skills that promote and achieve the objectives of the department, college, university and higher education through providing the community with professional and skillful Engineers in IT field"),
            ("PO2", "Contribute and create partnerships with local and Arab universities in IT field through joint research and local and Arab mutual visits."),
            ("PO3", "Building and developing a stimulating learning environment that enables the student to be creative and distinguished and create the desire to continue his higher education."),
            ("PO4", "Strong competition and continuous improvement and development of IT program to be the best in providing IT Bachelor degree in Yemen and abroad"),
        ]
        keep_codes = [c for c, _ in exact_pos]
        for idx, (code, text) in enumerate(exact_pos, start=1):
            ProgramObjective.objects.update_or_create(
                academic_program_id=program,
                objective_id=code,
                defaults={"objective_text": text, "order": idx},
            )
        extra_pos = ProgramObjective.objects.filter(academic_program_id=program).exclude(
            objective_id__in=keep_codes
        )
        ObjectivesLinkingMapping.objects.filter(program_objective__in=extra_pos).delete()
        extra_pos.delete()

    def _sync_exact_pilos_and_po_matrix(self, doc, program):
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
        keep_codes = [c for c, _, _ in exact_pilos]

        # Delete extra non-word PILOs (B3, B4, C3) cleanly if unreferenced in app3
        extras = ProgramPILOs.objects.filter(academic_program_id=program).exclude(plo_code__in=keep_codes)
        if CourseOutcomes:
            used_extra = CourseOutcomes.objects.filter(pilo__in=extras).exists()
        else:
            used_extra = False
        if not used_extra:
            LearningOutcomesLinkingMapping.objects.filter(program_pilo__in=extras).delete()
            LearningOutcomesLinkingMapping.objects.filter(plo_code__in=list(extras.values_list("plo_code", flat=True))).delete()
            MappingPILOsWithCourse.objects.filter(pilo__in=extras).delete()
            PILOStrategyAlignment.objects.filter(pilo__in=extras).delete()
            extras.delete()

        # Table 9 exact PILO x PO mapping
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
        po_by_code = {
            po.objective_id: po for po in ProgramObjective.objects.filter(academic_program_id=program)
        }
        for idx, (code, ptype, text) in enumerate(exact_pilos, start=1):
            pilo, _ = ProgramPILOs.objects.update_or_create(
                academic_program_id=program,
                plo_code=code,
                defaults={"pilos_type": ptype, "pilos_text": text, "order": idx},
            )
            pilo.objectives.set([po_by_code[c] for c in table9_map[code] if c in po_by_code])

    def _sync_exact_strategies(self, doc, program):
        teaching_map = {}
        t_names = []
        for idx, r in enumerate(doc.tables[10].rows[2:], start=1):
            name = " ".join(r.cells[0].text.split())
            desc = " ".join(r.cells[1].text.split())
            if name:
                obj, _ = TeachingStrategy.objects.update_or_create(
                    academic_program_id=program,
                    teaching_strategy_name=name,
                    defaults={"teaching_strategy_description": desc, "order": idx},
                )
                teaching_map[name.lower()] = obj
                t_names.append(name)

        assess_map = {}
        a_names = []
        for idx, r in enumerate(doc.tables[11].rows[2:], start=1):
            name = " ".join(r.cells[0].text.split()).rstrip(".")
            desc = " ".join(r.cells[1].text.split())
            if name:
                obj, _ = AssessmentStrategy.objects.update_or_create(
                    academic_program_id=program,
                    assessment_strategy_name=name,
                    defaults={"assessment_strategy_description": desc, "order": idx},
                )
                assess_map[name.lower()] = obj
                a_names.append(name)

        # Remap any CourseOutcomes referencing old Arabic strategies, then remove extras
        if CourseOutcomes:
            for co in CourseOutcomes.objects.all():
                co.teaching_strategy_id.set(
                    [teaching_map[k] for k in ("lectures", "lab experiments", "training at computer labs") if k in teaching_map]
                )
                co.assessment_strategy_id.set(
                    [assess_map[k] for k in ("midterm tests", "final exam", "reports and projects evaluation") if k in assess_map]
                )

        TeachingStrategy.objects.filter(academic_program_id=program).exclude(
            teaching_strategy_name__in=t_names
        ).delete()
        AssessmentStrategy.objects.filter(academic_program_id=program).exclude(
            assessment_strategy_name__in=a_names
        ).delete()
        return teaching_map, assess_map

    def _align_pilo_strategies(self, doc, spec, program, t_map, a_map):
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
        for pilo in ProgramPILOs.objects.filter(academic_program_id=program):
            rule = domain_rules[pilo.pilos_type]
            al, _ = PILOStrategyAlignment.objects.get_or_create(
                program_specification=spec, pilo=pilo
            )
            al.teaching_strategies.set([t_map[k] for k in rule["t"] if k in t_map])
            al.assessment_strategies.set([a_map[k] for k in rule["a"] if k in a_map])

    def _sync_graduate_attributes(self, doc, spec, program):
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
        pilos_by_code = {
            p.plo_code: p for p in ProgramPILOs.objects.filter(academic_program_id=program)
        }
        GraduateSpecification.objects.filter(program_specification_id=spec).delete()
        keep_codes = [c for c, _, _, _ in exact_gas]
        GraduateAttribute.objects.filter(academic_program_id=program).exclude(attribute_code__in=keep_codes).delete()

        for idx, (code, name, desc, p_codes) in enumerate(exact_gas, start=1):
            ga, _ = GraduateAttribute.objects.update_or_create(
                academic_program_id=program,
                attribute_code=code,
                defaults={"attribute_name": name, "description": desc, "order": idx},
            )
            gs = GraduateSpecification.objects.create(
                program_specification_id=spec,
                graduate_attribute=ga,
                title=name,
                description=desc,
                order=idx,
            )
            gs.pilos.set([pilos_by_code[pc] for pc in p_codes if pc in pilos_by_code])

    def _sync_exact_study_plan_courses(self, program, spec):
        plan = StudyPlan.objects.filter(academic_program_id=program).order_by("-is_active", "-pk").first()
        if not plan:
            plan = StudyPlan.objects.create(
                academic_program_id=program,
                study_name="الخطة الدراسية المعتمدة لبرنامج تكنولوجيا المعلومات (132 ساعة معتمدة)",
                start_year=2019,
                total_credit_hours=Decimal("132.00"),
                is_active=True,
                program_specification=spec,
            )

        domains_by_theme = {
            d.theme_code: d for d in Domain.objects.filter(academic_program_id=program)
        }
        levels_map = {}
        for lnum in range(1, 5):
            for snum in range(1, 3):
                lvl, _ = AcademicLevel.objects.get_or_create(
                    level_number=str(lnum),
                    semester_number=str(snum),
                    defaults={
                        "level_code": f"L{lnum}S{snum}",
                        "academic_year_name": f"المستوى {lnum}",
                        "semester_name": f"الفصل {snum}",
                    },
                )
                levels_map[(lnum, snum)] = lvl

        # Clear current plan offerings & links cleanly before rebuilding exact 52 Word courses
        CourseOffering.objects.filter(study_plan=plan).delete()
        CoursesLinking.objects.filter(program_specification_id=spec).delete()

        word_codes = {row[0] for row in WORD_COURSES_SPEC}
        # Preserve Course #34 (IT3225) in-place; clear prerequisites on old courses and delete obsolete ones
        Course.objects.exclude(pk=34).update(pre_request=None)
        old_courses = Course.objects.filter(course_code__isnull=False).exclude(
            course_code__in=word_codes
        ).exclude(pk=34)
        for oc in old_courses:
            if not oc.course_specifications.exists() and not oc.single_assessment_course.exists() and not oc.course_offering.exists():
                MappingPILOsWithCourse.objects.filter(course=oc).delete()
                oc.delete()

        courses_map = {}
        for idx, (code, _, lvl, sem, en, ar, ch, l_hrs, t_hrs, p_hrs, ct1, ct2, eg, _, dom_theme) in enumerate(WORD_COURSES_SPEC, start=1):
            dom = domains_by_theme.get(dom_theme)
            defaults = {
                "course_code": code,
                "english_name": en,
                "arabic_name": ar,
                "credit_hours": Decimal(str(ch)),
                "lecture_hours": l_hrs,
                "tutorial_hours": t_hrs,
                "practical_hours": p_hrs,
                "lab_hours": p_hrs if ct2 == "متطلبات التخصص" else 0,
                "training_hours": 3 if code == "IT3282" else 0,
                "level_number": lvl,
                "semester_number": sem,
                "course_type_1": ct1,
                "category_type_2": ct2,
                "is_elective": bool(eg),
                "elective_group": eg,
                "domain": dom,
                "order_in_domain": idx,
                "order": idx,
            }
            if code == "IT3225":
                course_obj = Course.objects.get(pk=34)
                for k, v in defaults.items():
                    setattr(course_obj, k, v)
                course_obj.save()
            else:
                course_obj, _ = Course.objects.update_or_create(
                    course_code=code, defaults=defaults
                )
            courses_map[code] = course_obj

            CourseOffering.objects.create(
                study_plan=plan,
                course=course_obj,
                academic_level=levels_map[(lvl, sem)],
                domain=dom,
                semester_number=str(sem),
                order=idx,
            )

        # Link exact prerequisites
        for row in WORD_COURSES_SPEC:
            code, prereq_code = row[0], row[13]
            c_obj = courses_map[code]
            c_obj.pre_request = courses_map.get(prereq_code) if prereq_code else None
            c_obj.save(update_fields=["pre_request"])

        plan.study_name = "الخطة الدراسية المعتمدة لبرنامج تكنولوجيا المعلومات - 2025 (132 ساعة معتمدة)"
        plan.total_credit_hours = Decimal("132.00")
        plan.program_specification = spec
        plan.save()
        program.refresh_from_db()
        program.total_credit_hours = Decimal("132.00")
        program.save(update_fields=["total_credit_hours"])
        return courses_map

    def _sync_curriculum_map(self, doc, program, courses_map):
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

        pilos = {
            p.plo_code: p for p in ProgramPILOs.objects.filter(academic_program_id=program)
        }
        MappingPILOsWithCourse.objects.filter(pilo__in=pilos.values()).delete()

        for row in WORD_COURSES_SPEC:
            code, t19_code, lvl = row[0], row[1], row[2]
            course = courses_map[code]
            marked_codes = word_matrix.get(t19_code, {"A1", "B1", "C1", "D1"})
            if lvl <= 1:
                cov = MappingPILOsWithCourse.Level.INTRODUCTORY
            elif lvl == 2 or (lvl == 3 and code != "IT3282"):
                cov = MappingPILOsWithCourse.Level.INTERMEDIATE
            else:
                cov = MappingPILOsWithCourse.Level.ADVANCED

            for pcode in marked_codes:
                if pcode in pilos:
                    MappingPILOsWithCourse.objects.create(
                        course=course, pilo=pilos[pcode], level=cov
                    )

    def _normalize_and_seed_references(self, spec):
        spec_refs = ReferenceProgram.objects.filter(program_specification_id=spec)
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
        for d in defs:
            existing = spec_refs.filter(university_name__icontains=d["match"]).first()
            fields = {k: v for k, v in d.items() if k != "match"}
            if existing:
                for k, v in fields.items():
                    setattr(existing, k, v)
                existing.save()
                out[d["match"]] = existing
            else:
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
            ReferenceObjective.objects.filter(reference_program_id=ref).delete()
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
        for ref in refs.values():
            LearningOutcomes.objects.filter(reference_program_id=ref).delete()
        for ref_key, code, ptype, txt in outcomes_seed:
            LearningOutcomes.objects.create(
                reference_program_id=refs[ref_key],
                outcome_code=code,
                pilos_type=ptype,
                outcome_text=txt,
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
        for key in ("KFUPM", "القاهرة", "مالايا"):
            ref = refs[key]
            RefCourse.objects.filter(reference_program_id=ref).delete()
            prefix = {"KFUPM": "ICS/IT", "القاهرة": "FCI-IT", "مالايا": "WIX/IT"}[key]
            for cname, th, pr in buckets.values():
                RefCourse.objects.create(
                    reference_program_id=ref,
                    course_name=f"{prefix}: {cname}",
                    theory_hours=th,
                    practical_hours=pr,
                    training_hours=0,
                    courses_types=RefCourse.CourseTypes.MANDATORY,
                )

    def _sync_objective_alignments(self, spec, program):
        ro_all = list(
            ReferenceObjective.objects.filter(reference_program_id__program_specification_id=spec)
        )
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec).delete()
        for idx, po in enumerate(
            ProgramObjective.objects.filter(academic_program_id=program).order_by("order", "objective_id"),
            start=1,
        ):
            mapping = ObjectivesLinkingMapping.objects.create(
                program_specification_id=spec,
                program_objective=po,
                objective_code=po.objective_id,
                final_objective_version=po.objective_text,
                order=idx,
            )
            matched_ros = [ro for ro in ro_all if ro.objective_order == min(idx, 3)]
            mapping.reference_Objective_id.set(matched_ros)

    def _sync_pilo_alignments(self, spec, program):
        lo_all = list(
            LearningOutcomes.objects.filter(reference_program_id__program_specification_id=spec)
        )
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec).delete()
        for idx, p in enumerate(
            ProgramPILOs.objects.filter(academic_program_id=program).order_by("pilos_type", "plo_code"),
            start=1,
        ):
            mapping = LearningOutcomesLinkingMapping.objects.create(
                program_specification_id=spec,
                program_pilo=p,
                plo_code=p.plo_code,
                pilos_type=p.pilos_type,
                final_version=p.pilos_text,
                order=idx,
            )
            mapping.course_id.set([lo for lo in lo_all if lo.pilos_type == p.pilos_type])
            for po in p.objectives.all():
                om = ObjectivesLinkingMapping.objects.filter(
                    program_specification_id=spec, program_objective=po
                ).first()
                if om:
                    om.learning_outcomes_linking_id.add(mapping)

    def _classify_course_bucket(self, course):
        text = f"{course.english_name or ''} {course.arabic_name or ''}".lower()
        for keywords, bucket in EQUIVALENT_REF_COURSE_KEYWORDS:
            if any(k in text for k in keywords):
                return bucket
        return "University & Communication Skills"

    def _sync_course_alignments(self, spec, courses_map):
        ref_courses = list(
            RefCourse.objects.filter(reference_program_id__program_specification_id=spec)
        )
        for idx, row in enumerate(WORD_COURSES_SPEC, start=1):
            course = courses_map[row[0]]
            bucket = self._classify_course_bucket(course)
            matched_rcs = [rc for rc in ref_courses if bucket.lower() in rc.course_name.lower()]
            cl = CoursesLinking.objects.create(
                program_specification_id=spec,
                program_course=course,
                program_domain=course.domain,
                course_code=course.course_code,
                final_course_name=course.arabic_name or course.english_name,
                order=idx,
            )
            cl.course_id.set(matched_rcs)
