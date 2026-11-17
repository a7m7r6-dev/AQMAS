from django.db import models

from app1.models import AcademicProgram, ProgramPILOs
from core.models import BaseModel, VersionedDocument


class ProgramSpecification(VersionedDocument):
    class DegreeTypes(models.TextChoices):
        DIPLOMA = "diploma", "Diploma"
        BACHELORS_DEGREE = "bachelor's degree", "Bachelor's Degree"
        HIGHER_DIPLOMA = "higher diploma", "Higher Diploma"
        MASTERS = "master's", "Master's"
        DOCTORATE = "doctorate", "Doctorate"

    class StudySystems(models.TextChoices):
        SEMESTER = "semester", "Semester"
        ANNUAL = "annual", "Annual"
        BLUCK = "bluck", "Block"

    class AttendanceSystems(models.TextChoices):
        COMPLUSORY = "complusory", "Compulsory"
        OPTIONAL = "optional", "Optional"

    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_specification"
    )

    degree_type = models.CharField(max_length=20, choices=DegreeTypes.choices)
    program_type = models.CharField(
        max_length=60,
        default="Single / Independent",
        null=True,
        blank=True,
        verbose_name="طبيعة البرنامج (Independent / Shared)",
    )
    specification_text = models.TextField(null=True, blank=True)
    place_implementation = models.CharField(max_length=150, null=True, blank=True)
    participators = models.TextField(null=True, blank=True)
    study_system = models.CharField(max_length=20, choices=StudySystems.choices)

    responsible_unit = models.CharField(max_length=150, null=True, blank=True)
    duration_semesters = models.PositiveIntegerField(null=True, blank=True)

    promising_jobs = models.TextField(null=True, blank=True)
    beginning_of_study_year = models.DateField(null=True, blank=True)
    language_of_instruction = models.CharField(max_length=150, null=True, blank=True)

    attendance_system = models.CharField(
        max_length=20, choices=AttendanceSystems.choices
    )
    prepared_by = models.TextField(null=True, blank=True)
    preparation_team = models.ManyToManyField(
        "core.AcademicStaff",
        blank=True,
        related_name="prepared_program_specifications",
        verbose_name="أعضاء لجنة تطوير وثيقة التوصيف (ملحق 19)",
    )
    admission_qualifications = models.TextField(null=True, blank=True)
    graduation_requirements = models.TextField(
        null=True, blank=True, verbose_name="متطلبات التخرج (القسم 20)"
    )
    training_assessment = models.TextField(
        null=True, blank=True, verbose_name="تقييم مقرر التدريب الميداني (القسم 14)"
    )

    last_approval_date = models.DateField(null=True, blank=True)
    introduction = models.TextField(null=True, blank=True)
    mission = models.TextField(null=True, blank=True)

    class Meta(VersionedDocument.Meta):
        verbose_name = "وثيقة توصيف البرنامج"
        verbose_name_plural = "وثائق توصيف البرامج"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "version_number"],
                name="unique_program_spec_version",
            ),
            models.UniqueConstraint(
                fields=["academic_program_id"],
                condition=models.Q(is_active=True),
                name="one_active_spec_per_program",
            ),
        ]

    def __str__(self):
        return f"{self.academic_program_id} - v{self.version_number} ({self.get_status_display()})"


class ReferenceProgram(BaseModel):
    class DegreeTypes(models.TextChoices):
        DIPLOMA = "diploma", "Diploma"
        BACHELORS_DEGREE = "bachelor's degree", "Bachelor's Degree"
        HIGHER_DIPLOMA = "higher diploma", "Higher Diploma"
        MASTERS = "master's", "Master's"
        DOCTORATE = "doctorate", "Doctorate"

    class ReferenceTypes(models.TextChoices):
        PROGRAMS = "programs", "Programs"
        NARS = "nars", "Nars"
        BODIES = "bodies", "Bodies"

    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reference_program",
    )

    university_name = models.CharField(max_length=150, null=True, blank=True)
    faculty = models.CharField(max_length=150, null=True, blank=True)
    department = models.CharField(max_length=150, null=True, blank=True)
    country = models.CharField(max_length=150, null=True, blank=True)

    program_accrediting_body = models.CharField(max_length=150, null=True, blank=True)
    url = models.CharField(max_length=500, null=True, blank=True)

    degree_type = models.CharField(max_length=20, choices=DegreeTypes.choices)
    reference_type = models.CharField(max_length=20, choices=ReferenceTypes.choices)

    def __str__(self):
        return f"{self.program_specification_id} - {self.university_name}"


class ReferenceObjective(BaseModel):
    reference_program_id = models.ForeignKey(
        ReferenceProgram, on_delete=models.PROTECT, related_name="reference_objective"
    )
    objective_text = models.TextField()
    objective_order = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["reference_program_id", "objective_text"],
                name="unique_reference_objective_code",
            )
        ]

    def __str__(self):
        return f"{self.reference_program_id} - {self.objective_order}"


class LearningOutcomes(BaseModel):
    reference_program_id = models.ForeignKey(
        ReferenceProgram, on_delete=models.PROTECT, related_name="learning_outcomes"
    )
    outcome_code = models.CharField(max_length=20, null=True, blank=True)
    outcome_text = models.TextField(null=True, blank=True)
    pilos_type = models.CharField(
        max_length=40,
        choices=ProgramPILOs.PILOsType.choices,
        default=ProgramPILOs.PILOsType.A,
    )

    def __str__(self):
        return f"{self.reference_program_id} - {self.outcome_code or self.name or self.pk}"


class LearningOutcomesLinkingMapping(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="derived_pilos",
    )
    course_id = models.ManyToManyField(
        LearningOutcomes,
        blank=True,
        related_name="learning_outcomes_course_mapping",
    )
    plo_code = models.CharField(max_length=20, null=True, blank=True, help_text='مثال: "A1"')
    pilos_type = models.CharField(
        max_length=40,
        choices=ProgramPILOs.PILOsType.choices,
        default=ProgramPILOs.PILOsType.A,
    )
    final_version = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.plo_code or ''}: {(self.final_version or '')[:60]}"


class ObjectivesLinkingMapping(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="derived_objectives",
    )
    learning_outcomes_linking_id = models.ManyToManyField(
        LearningOutcomesLinkingMapping,
        blank=True,
        related_name="learning_outcomes_linking_mapping",
    )

    reference_Objective_id = models.ManyToManyField(
        ReferenceObjective,
        blank=True,
        related_name="reference_objective_mapping",
    )
    objective_code = models.CharField(max_length=30, null=True, blank=True, help_text='مثال: "PEO1"')
    final_objective_version = models.TextField()

    def __str__(self):
        return f"{self.objective_code or ''}: {self.final_objective_version[:60]}"


class GraduateSpecification(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.PROTECT,
        related_name="graduate_specification",
    )
    learning_outcomes_linking_id = models.ManyToManyField(
        LearningOutcomesLinkingMapping,
        related_name="learning_outcomes_linking",
    )

    title = models.CharField(max_length=150)
    description = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.program_specification_id} - {self.title}"


class Course(BaseModel):
    class CourseTypes(models.TextChoices):
        OPTIONAL = "optional", "Optional"
        MANDATORY = "mandatory", "Mandatory"

    reference_program_id = models.ForeignKey(
        ReferenceProgram,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="course_reference_program",
    )

    course_name = models.CharField(max_length=150)
    theory_hours = models.PositiveSmallIntegerField(default=0)
    practical_hours = models.PositiveSmallIntegerField(default=0)
    training_hours = models.PositiveSmallIntegerField(default=0)
    courses_types = models.CharField(max_length=20, choices=CourseTypes.choices)

    def __str__(self):
        return f"{self.reference_program_id} - {self.course_name}"


class Domain(BaseModel):
    domain_name = models.CharField(max_length=150)

    def __str__(self):
        return self.domain_name


class CoursesLinking(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="derived_courses",
    )
    domain_id = models.ForeignKey(
        Domain, on_delete=models.PROTECT, related_name="courses_linking"
    )

    course_id = models.ManyToManyField(
        Course,
        blank=True,
        related_name="courses_linking_course",
    )
    course_code = models.CharField(max_length=40, null=True, blank=True)
    final_course_name = models.CharField(max_length=150)

    def __str__(self):
        return self.final_course_name


class MappingPILOsWithCourse(BaseModel):
    class Level(models.TextChoices):
        INTRODUCTORY = "introductory", "Introductory"
        INTERMEDIATE = "intermediate", "Intermediate"
        ADVANCED = "advanced", "Advanced"

    WEIGHTS = {
        Level.INTRODUCTORY: 1,
        Level.INTERMEDIATE: 2,
        Level.ADVANCED: 3,
        "introductory": 1,
        "intermediate": 2,
        "advanced": 3,
        "1": 1,
        "2": 2,
        "3": 3,
        1: 1,
        2: 2,
        3: 3,
        "I": 1,
        "M": 2,
        "A": 3,
        "P": 2,
    }

    learning_outcomes_linking_id = models.ForeignKey(
        LearningOutcomesLinkingMapping,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mapping_learning_outcomes_linking",
    )
    courses_linking_id = models.ForeignKey(
        CoursesLinking,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="courses_linking",
    )
    course = models.ForeignKey(
        "app1.Course",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pilo_mappings",
        verbose_name="المقرر الدراسي",
    )
    pilo = models.ForeignKey(
        "app1.ProgramPILOs",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="course_mappings",
        verbose_name="مخرج التعلم للبرنامج",
    )

    level = models.CharField(
        max_length=20, choices=Level.choices, default=Level.INTRODUCTORY
    )

    @property
    def coverage_level(self):
        return self.level

    @property
    def weight(self):
        val = str(self.level).strip()
        if val in self.WEIGHTS:
            return self.WEIGHTS[val]
        low = val.lower()
        return self.WEIGHTS.get(low, 1)

    class Meta(BaseModel.Meta):
        verbose_name = "مصفوفة مواءمة المقرر مع مخرجات البرنامج"
        verbose_name_plural = "مصفوفة مواءمة المقررات مع مخرجات البرنامج"

    def __str__(self):
        c_code = self.course.course_code if self.course else (self.courses_linking_id.course_code if self.courses_linking_id else "")
        p_code = self.pilo.plo_code if self.pilo else (self.learning_outcomes_linking_id.plo_code if self.learning_outcomes_linking_id else "")
        return f"{c_code} × {p_code} ({self.level})"
