from django.db import models

from app1.models import AcademicProgram
from core.models import BaseModel


class ProgramSpecification(BaseModel):
    class DegreeTypes(models.TextChoices):
        DIPLOMA = "diploma", "Diploma"
        BACHELORS_DEGREE = "bachelor's degree", "Bachelor's Degree"
        HIGHER_DIPLOMA = "higher diploma", "Higher Diploma"
        MASTERS = "master's", "Master's"
        DOCTORATE = "doctorate", "Doctorate"

    class StudySystems(models.TextChoices):
        SEMESTER = "semester", "Semester"
        ANNUAL = "annual", "Annual"
        BLUCK = "bluck", "Bluck"

    class AttendanceSystems(models.TextChoices):
        COMPLUSORY = "complusory", "Complusory"
        OPTIONAL = "optional", "Optional"

    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_specification"
    )

    degree_type = models.CharField(max_length=20, choices=DegreeTypes.choices)
    specification_text = models.TextField(null=True, blank=True)
    place_implementation = models.CharField(max_length=150, null=True, blank=True)
    participators = models.TextField(null=True, blank=True)
    study_system = models.CharField(max_length=20, choices=StudySystems.choices)

    responsible_unit = models.CharField(max_length=150, null=True, blank=True)
    duration_semesters = models.PositiveIntegerField(null=True, blank=True)

    promising_jobs = models.JSONField(default=list, null=True, blank=True)
    beginning_of_study_year = models.DateField(null=True, blank=True)
    language_of_instruction = models.JSONField(default=list, null=True, blank=True)

    attendance_system = models.CharField(
        max_length=20, choices=AttendanceSystems.choices
    )
    prepared_by = models.JSONField(default=list, null=True, blank=True)
    admission_qualifications = models.JSONField(default=list, null=True, blank=True)

    last_approval_date = models.DateField(null=True, blank=True)
    introduction = models.TextField(null=True, blank=True)
    mission = models.TextField(null=True, blank=True)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id"], name="unique_program_spec_version"
            )
        ]

    def __str__(self):
        return f"{self.academic_program_id} - {self.degree_type}"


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
    url = models.SlugField(max_length=500, null=True, blank=True)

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


class LearningOutcomesLinkingMapping(BaseModel):
    course_id = models.ManyToManyField(
        LearningOutcomes,
        related_name="learning_outcomes_course_mapping",
    )

    final_version = models.TextField(null=True, blank=True)


    def __str__(self):
        return self.final_version


class ObjectivesLinkingMapping(BaseModel):
    learning_outcomes_linking_id = models.ManyToManyField(
        LearningOutcomesLinkingMapping,
        related_name="learning_outcomes_linking_mapping",
    )

    reference_Objective_id = models.ManyToManyField(
        ReferenceObjective,
        related_name="reference_objective_mapping",
    )

    final_objective_version = models.TextField()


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
    domain_id = models.ForeignKey(
        Domain, on_delete=models.PROTECT, related_name="courses_linking"
    )

    course_id = models.ManyToManyField(
        Course,
        related_name="courses_linking_course",
    )

    final_course_name = models.CharField(max_length=150)

    def __str__(self):
        return self.final_course_name


class MappingPILOsWithCourse(BaseModel):
    class Level(models.TextChoices):
        INTRODUCTORY = "introductory", "Introductory"
        INTERMEDIATE = "intermediate", "Intermediate"
        ADVANCED = "advanced", "Advanced"

    learning_outcomes_linking_id = models.ForeignKey(
        LearningOutcomesLinkingMapping,
        on_delete=models.PROTECT,
        related_name="mapping_learning_outcomes_linking",
    )
    courses_linking_id = models.ForeignKey(
        CoursesLinking, on_delete=models.PROTECT, related_name="courses_linking"
    )

    level = models.CharField(
        max_length=20, choices=Level.choices, default=Level.INTRODUCTORY
    )
