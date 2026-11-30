from django.core.validators import MinValueValidator
from django.db import models

from academic_structure.models import AcademicLevel, AcademicProgram, Course
from core.models import AcademicStaff, BaseModel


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

    class Meta(BaseModel.Meta):
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["term_code", "term_type"], name="unique_term_per_year"
            )
        ]

    def __str__(self):
        return f"{self.term_code} - {self.term_name}"


class SingleAssessment(BaseModel):
    course_id = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="single_assessment_course",
        verbose_name="المقرر الدراسي المعتمد",
    )
    assessment_id = models.ForeignKey(
        "course_specs.ActivitiesAndAssessmentMethod",
        on_delete=models.PROTECT,
        related_name="single_assessment_assessment",
        verbose_name="نشاط التقييم في توصيف المقرر",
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
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="single_assessment_professor",
        verbose_name="أستاذ المقرر",
    )

    theoretical_topic_id = models.ManyToManyField(
        "course_specs.TheoreticalTopic",
        blank=True,
        related_name="theoretical_topic_mapping_single_assessment",
    )

    exam_name = models.CharField(max_length=150)
    exam_type = models.CharField(max_length=50, null=True, blank=True)
    section_number = models.CharField(
        max_length=30, null=True, blank=True, verbose_name="رقم الشعبة"
    )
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
        return f"{self.course_id.course_code} - {self.exam_name}"


class Question(BaseModel):
    class BloomLevel(models.TextChoices):
        REMEMBER = "remember", "تذكر (Remember)"
        UNDERSTAND = "understand", "فهم (Understand)"
        APPLY = "apply", "تطبيق (Apply)"
        ANALYZE = "analyze", "تحليل (Analyze)"
        EVALUATE = "evaluate", "تقييم (Evaluate)"
        CREATE = "create", "ابتكار (Create)"

    single_assessment_id = models.ForeignKey(
        SingleAssessment,
        on_delete=models.PROTECT,
        related_name="question_single_assessment",
    )
    course_outcome = models.ForeignKey(
        "course_specs.CourseOutcomes",
        on_delete=models.PROTECT,
        related_name="questions",
        verbose_name="مخرج تعلم المقرر (CILO)",
    )
    theoretical_topic = models.ForeignKey(
        "course_specs.TheoreticalTopic",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="questions",
        verbose_name="الموضوع النظري المرتبط",
    )
    practical_task = models.ForeignKey(
        "course_specs.PracticalTask",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="questions",
        verbose_name="المهمة العملية المرتبطة",
    )
    bloom_level = models.CharField(
        max_length=20,
        choices=BloomLevel.choices,
        default=BloomLevel.UNDERSTAND,
        verbose_name="مستوى بلوم المعرفي",
    )

    question_name = models.CharField(max_length=100)
    question_number = models.PositiveIntegerField(default=1)
    maximum_mark = models.DecimalField(
        max_digits=6, decimal_places=2, validators=[MinValueValidator(0)]
    )

    class Meta(BaseModel.Meta):
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["single_assessment_id", "question_number"],
                name="unique_question_per_assessment",
            )
        ]

    def __str__(self):
        return f"{self.single_assessment_id.exam_name} - Q{self.question_number} ({self.course_outcome.learning_outcome_code})"


class Student(BaseModel):
    university_number = models.CharField(max_length=50, unique=True)
    student_full_name = models.CharField(max_length=150)
    student_sequence_number = models.CharField(max_length=50, unique=True)

    program = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_student"
    )
    academic_level = models.ForeignKey(
        AcademicLevel,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="academic_level_student",
        verbose_name="المستوى الدراسي (AcademicLevel)",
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

    class Meta(BaseModel.Meta):
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["question_id", "student_id"],
                name="unique_question_student_question",
            )
        ]

    def __str__(self):
        return f"{self.student_id.university_number} - {self.question_id}: {self.question_mark}"
