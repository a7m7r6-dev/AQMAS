from django.core.validators import MinValueValidator
from django.db import models

from app1.models import AcademicProgram
from app2.models import Course
from core.models import BaseModel


class AcademicYear(BaseModel):
    year_title = models.CharField(max_length=30, unique=True)

    def __str__(self):
        return self.year_title


class AcademicTerm(BaseModel):
    class TermType(models.TextChoices):
        OPTIONAL = "optional", "Optional"
        TERM1 = "first", "First"
        TERM2 = "second", "Second"

    term_code = models.CharField(max_length=20)
    term_name = models.CharField(max_length=150)
    term_type = models.CharField(max_length=20, choices=TermType.choices)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["term_code", "term_type"], name="unique_term_per_year"
            )
        ]

    def __str__(self):
        return f"{self.term_code} - {self.term_name}"


class Professor(BaseModel):
    user = models.OneToOneField(
        "auth.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="professor_profile",
    )
    professor_name = models.CharField(max_length=150)
    professor_phone = models.CharField(max_length=20, null=True, blank=True)
    specialization = models.CharField(max_length=150, null=True, blank=True)

    def __str__(self):
        return self.professor_name


class SingleAssessment(BaseModel):
    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="single_assessment_course"
    )
    assessment_id = models.ForeignKey(
        "app3.ActivitiesAndAssessmentMethod",
        on_delete=models.PROTECT,
        related_name="single_assessment_assessment",
    )
    academic_term_id = models.ForeignKey(
        AcademicTerm,
        on_delete=models.PROTECT,
        related_name="single_assessment_academic_term",
    )
    academic_year_id = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="single_assessment_academic_year",
    )
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="single_assessment_academic_program",
    )
    professor_id = models.ForeignKey(
        Professor,
        on_delete=models.PROTECT,
        related_name="single_assessment_professor",
    )

    theoretical_topic_id = models.ManyToManyField(
        "app3.TheoreticalTopic",
        related_name="theoretical_topic_mapping_single_assessment",
    )

    exam_name = models.CharField(max_length=150)
    exam_type = models.CharField(max_length=50, null=True, blank=True)
    knowledge_and_understanding = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    cognitive_skills = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    professional_and_practical_skills = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    general_and_transferable_skills = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    total_of_questions = models.PositiveIntegerField(default=0)
    total_of_marks = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    total_of_lectures = models.PositiveIntegerField(default=0)
    number_of_questions = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.exam_name


class Question(BaseModel):
    single_assessment_id = models.ForeignKey(
        SingleAssessment,
        on_delete=models.PROTECT,
        related_name="question_single_assessment",
    )

    question_name = models.CharField(max_length=100)
    question_number = models.PositiveIntegerField(default=0)
    maximum_mark = models.DecimalField(
        max_digits=6, decimal_places=2, validators=[MinValueValidator(0)]
    )

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["question_name", "question_number"],
                name="unique_question_name_question_number",
            )
        ]

    def __str__(self):
        return self.question_name


class Student(BaseModel):
    university_number = models.CharField(max_length=50, unique=True)
    student_full_name = models.CharField(max_length=150)
    student_sequence_number = models.CharField(max_length=50, unique=True)

    program = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_student"
    )
    academic_level = models.ForeignKey(
        AcademicProgram,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="academic_level_student",
    )

    def __str__(self):
        return f"{self.university_number} - {self.student_full_name}"


class QuestionMark(BaseModel):
    question_id = models.ForeignKey(
        Question, on_delete=models.PROTECT, related_name="question_mark"
    )
    student_id = models.ForeignKey(
        Student, on_delete=models.PROTECT, related_name="student_mark"
    )
    question_mark = models.DecimalField(
        max_digits=6, decimal_places=2, validators=[MinValueValidator(0)]
    )

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["question_id", "student_id"],
                name="unique_question_student_question",
            )
        ]

    def __str__(self):
        return self.question_mark
