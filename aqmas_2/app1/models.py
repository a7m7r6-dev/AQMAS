from django.core.validators import MinValueValidator
from django.db import models

from core.models import BaseModel


class AcademicUnit(BaseModel):
    class UnitType1(models.TextChoices):
        ACADEMIC = "academic", "Academic"
        ADMINSTRATION = "adminstration", "Adminstration"

    class UnitType2(models.TextChoices):
        UNIVERSITY = "university", "University"
        FACULTY = "faculty", "Faculty"
        DEPARTMENT = "department", "Department"
        GENERAL_MANAGEMENT = "generalmanagement", "GeneralManagement"
        MANAGEMENT = "management", "Management"

    parent_unit_id = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )

    code = models.CharField(max_length=20, unique=True)
    arabic_name = models.CharField(max_length=150)
    english_name = models.CharField(max_length=150)

    vision = models.TextField(null=True, blank=True)
    mission = models.TextField(null=True, blank=True)
    values = models.JSONField(default=list, null=True, blank=True)

    unit_type_1 = models.CharField(
        max_length=20, choices=UnitType1.choices, null=True, blank=True
    )
    unit_type_2 = models.CharField(
        max_length=20, choices=UnitType2.choices, null=True, blank=True
    )

    def __str__(self):
        return f"{self.code} - {self.english_name}"


class AcademicUnitObjective(BaseModel):
    academic_unit_id = models.ForeignKey(
        AcademicUnit, on_delete=models.PROTECT, related_name="academic_unit_objective"
    )
    objective_code = models.CharField(max_length=20)
    objective_text = models.TextField()

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_unit_id", "objective_code"],
                name="unique_unit_objective_code",
            )
        ]

    def __str__(self):
        return f"{self.objective_code} - {self.objective_text}"


class AcademicProgram(BaseModel):
    academic_unit_id = models.ForeignKey(
        AcademicUnit, on_delete=models.PROTECT, related_name="academic_program"
    )
    program_code = models.CharField(max_length=20)
    program_name = models.CharField(max_length=150)
    degree_awarded = models.CharField(max_length=50)

    total_credit_hours = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )

    duration_years = models.PositiveSmallIntegerField(default=4)
    approval_date = models.DateField(null=True, blank=True)
    mission = models.TextField(null=True, blank=True)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_unit_id", "program_code"],
                name="unique_program_code_per_unit",
            )
        ]

    def __str__(self):
        return f"{self.program_code} - {self.program_name}"


class ProgramObjective(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_objective"
    )
    objective_id = models.CharField(max_length=30)
    objective_text = models.TextField()

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "objective_id"],
                name="unique_program_objective_code",
            )
        ]

    def __str__(self):
        return f"{self.objective_id} - {self.objective_text}"


class ProgramPILOs(BaseModel):
    class PILOsType(models.TextChoices):
        A = "knowledge and understanding", "Knowledge and Understanding"
        B = "cognitive/intellectual skills", "Cognitive/Intellectual Skills"
        C = "practical and professional skills", "Practical and Professional Skills"
        D = "general and transferable skills", "General and Transferable Skills"

    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_pilos"
    )

    plo_code = models.JSONField(default=list, null=True, blank=True)
    pilos_type = models.CharField(max_length=40, choices=PILOsType.choices)
    pilos_text = models.TextField()

    program_objectives = models.ManyToManyField(
        ProgramObjective,
        blank=True,
        related_name="pilos",
        verbose_name="أهداف البرنامج المتوائمة مع هذا المخرج",
    )

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "pilos_type"],
                name="unique_program_outcome_code",
            )
        ]

    def __str__(self):
        return f"{self.academic_program_id.program_code}:{self.plo_code}"


class TeachingStrategy(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="teaching_strategy"
    )

    teaching_strategy_name = models.CharField(max_length=150)
    teaching_strategy_description = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.academic_program_id} - {self.teaching_strategy_name}"


class AssessmentStrategy(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="assessment_strategy"
    )

    assessment_strategy_name = models.JSONField(default=list, null=True, blank=True)
    assessment_strategy_description = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.academic_program_id} - {self.assessment_strategy_name}"


class ProgramPolicy(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_policy"
    )

    policy_title = models.CharField(max_length=150)
    policy_text = models.TextField()

    def __str__(self):
        return f"{self.academic_program_id} - {self.policy_title}"


class GraduateAttribute(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="graduate_attribute"
    )
    attribute_code = models.CharField(max_length=20)
    attribute_name = models.CharField(max_length=150)
    description = models.TextField(null=True, blank=True)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "attribute_code"],
                name="unique_graduate_attribute_code",
            )
        ]

    def __str__(self):
        return f"{self.attribute_code} - {self.attribute_name}"


class ProgramAssessment(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_assessment"
    )
    assessment_type = models.JSONField(default=list, null=True, blank=True)
    instruments_used = models.TextField(null=True, blank=True)
    sample = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.academic_program_id} - {self.assessment_type}"


class FacilityRequired(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="facilities_required"
    )
    facility_name = models.CharField(max_length=150)
    facility_type = models.CharField(max_length=50, null=True, blank=True)

    def __str__(self):
        return f"{self.academic_program_id} - {self.facility_name}"


class StudyPlan(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="study_plan"
    )

    study_name = models.CharField(max_length=150)
    start_year = models.PositiveIntegerField(default=1)
    total_credit_hours = models.DecimalField(
        max_digits=6, decimal_places=2, validators=[MinValueValidator(0)]
    )
    course_hours = models.IntegerField(null=True, blank=True)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "study_name", "start_year"],
                name="unique_study_plan_version",
            )
        ]

    def __str__(self):
        return f"{self.study_name} - {self.start_year}"


class Course(BaseModel):
    class CourseType1(models.TextChoices):
        OPTIONAL = "optional", "Optional"
        MANDATORY = "mandatory", "Mandatory"

    class CategoryType2(models.TextChoices):
        UNIVERSITY = "university", "University"
        FACULTY = "faculty", "Faculty"
        SPECIALTY = "specialty", "Specialty"
        DEPARTMENT = "department", "Department"

    class TermType3(models.TextChoices):
        OPTIONAL = "optional", "Optional"
        TERM_1 = "term1", "Term-1"
        TERM_2 = "term2", "Term-2"

    course_code = models.CharField(max_length=40, unique=True, blank=True)
    course_name = models.CharField(max_length=150, unique=True, blank=True)
    arabic_name = models.CharField(max_length=150, blank=True)
    english_name = models.CharField(max_length=150, blank=True)
    description = models.TextField(blank=True)

    prepared_by = models.JSONField(default=list, null=True, blank=True)
    approved_by = models.JSONField(default=list, null=True, blank=True)

    lecture_hours = models.PositiveSmallIntegerField(default=0)
    lab_hours = models.PositiveSmallIntegerField(default=0)
    practical_hours = models.PositiveSmallIntegerField(default=0)
    tutorial_hours = models.PositiveSmallIntegerField(default=0)

    credit_hours = models.DecimalField(
        max_digits=5, decimal_places=2, validators=[MinValueValidator(0)]
    )
    passing_score = models.DecimalField(
        max_digits=5, decimal_places=2, default=50, validators=[MinValueValidator(0)]
    )

    course_type_1 = models.CharField(max_length=20, choices=CourseType1.choices)
    category_type_2 = models.CharField(max_length=20, choices=CategoryType2.choices)
    term_type_3 = models.CharField(max_length=20, choices=TermType3.choices)

    pre_request = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prerequisite_for",
        verbose_name="المتطلب السابق (Pre-requisite)",
    )

    course_request = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="corequisite_for",
        verbose_name="المتطلب المصاحب (Co-requisite)",
    )

    def __str__(self):
        return f"{self.course_code} - {self.course_name}"


class AcademicLevel(BaseModel):
    level_code = models.CharField(max_length=20, blank=True)
    level_number = models.CharField(max_length=20, blank=True)
    academic_year_name = models.CharField(max_length=150, blank=True)
    semester_name = models.CharField(max_length=150, blank=True)
    semester_number = models.CharField(max_length=20, blank=True)
    total_level_credits = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return f"{self.level_code} - {self.level_number}"


class Domain(BaseModel):
    domain_name = models.CharField(max_length=150)

    def __str__(self):
        return self.domain_name


class CourseOffering(BaseModel):
    course = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="course_offering"
    )
    study_plan = models.ForeignKey(
        StudyPlan, on_delete=models.PROTECT, related_name="study_plan_offering"
    )
    academic_level = models.ForeignKey(
        AcademicLevel, on_delete=models.PROTECT, related_name="academic_level_offering"
    )
    domain = models.ForeignKey(
        Domain, on_delete=models.PROTECT, related_name="domain_offering"
    )

    semester_number = models.PositiveSmallIntegerField(null=True, blank=True)
    is_elective = models.BooleanField(default=False)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course", "study_plan"], name="unique_course_in_study_plan"
            )
        ]
