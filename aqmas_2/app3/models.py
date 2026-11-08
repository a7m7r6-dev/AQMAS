from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from app1.models import AssessmentStrategy, Course, TeachingStrategy
from app2.models import MappingPILOsWithCourse
from core.models import BaseModel


class PracticalTask(BaseModel):
    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="practical_task"
    )
    task_order = models.PositiveIntegerField()
    task_description = models.TextField(null=True, blank=True)
    number_of_weeks = models.PositiveSmallIntegerField(default=0)
    contact_hours = models.PositiveSmallIntegerField(default=0)
    cilos = models.TextField(null=True, blank=True)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course_id", "task_order"], name="unique_practical_task_order"
            )
        ]

    def __str__(self):
        return f"{self.course_id.course_code}:{self.task_order}"


class TheoreticalTopic(BaseModel):
    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="theoretical_topic"
    )
    topic_order = models.PositiveIntegerField()
    topic_units = models.TextField(null=True, blank=True)
    number_of_weeks = models.PositiveSmallIntegerField(default=0)
    contact_hours = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course_id", "topic_order"],
                name="unique_theoretical_topic_order",
            )
        ]

    def __str__(self):
        return f"{self.course_id.course_code}:{self.topic_order}"


class ActivitiesAndAssessmentMethod(BaseModel):
    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="activities_assessment"
    )

    assessment_method_name = models.CharField(max_length=150)
    week_due = models.PositiveIntegerField(default=1)
    mark = models.DecimalField(
        max_digits=7, decimal_places=2, validators=[MinValueValidator(0)]
    )

    def __str__(self):
        return f"{self.course_id.course_code}:{self.assessment_method_name}"


class CourseOutcomes(BaseModel):
    class LinkType(models.TextChoices):
        INTRODUCTORY = "introductory", "Introductory"
        INTERMEDIATE = "intermediate", "Intermediate"
        ADVANCED = "advanced", "Advanced"

    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="course_outcomes_course"
    )
    mapping_pilos_with_course_id = models.ForeignKey(
        MappingPILOsWithCourse,
        on_delete=models.PROTECT,
        related_name="mapping_pilos_with_course",
    )

    teaching_strategy_id = models.ManyToManyField(
        TeachingStrategy,
        related_name="teaching_strategy_mapping",
    )

    assessment_strategy_id = models.ManyToManyField(
        AssessmentStrategy,
        related_name="assessment_strategy_mapping",
    )

    practical_task_id = models.ManyToManyField(
        PracticalTask,
        related_name="practical_task_mapping",
    )

    theoretical_topic_id = models.ManyToManyField(
        TheoreticalTopic,
        related_name="theoretical_topic_mapping_course_outcomes",
    )

    activities_assessment_id = models.ManyToManyField(
        ActivitiesAndAssessmentMethod,
        related_name="activities_assessment_mapping",
    )

    question_id = models.ManyToManyField(
        "app4.Question",
        related_name="question_mapping",
    )

    learning_outcome_code = models.CharField(max_length=30)
    learning_outcome_text = models.TextField()
    link_type = models.CharField(
        max_length=20, choices=LinkType.choices, default=LinkType.INTRODUCTORY
    )

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course_id", "learning_outcome_code"],
                name="unique_course_outcome_code",
            )
        ]

    def __str__(self):
        return f"{self.course_id.course_code}:{self.learning_outcome_code}"


class CoursePolicy(BaseModel):
    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="course_policy"
    )

    course_policy_title = models.CharField(max_length=150, null=True, blank=True)
    description = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.course_id} - {self.course_policy_title}"


class SubTopic(BaseModel):
    theoretical_topic_id = models.ForeignKey(
        TheoreticalTopic, on_delete=models.PROTECT, related_name="sub_topic"
    )
    sub_title = models.CharField(max_length=150)
    sub_text = models.TextField(null=True, blank=True)

    class Meta:
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["theoretical_topic_id", "sub_title"],
                name="unique_subtopic_sub_title",
            )
        ]

    def __str__(self):
        return f"{self.theoretical_topic_id}:{self.sub_title}"


class LearningResource(BaseModel):
    class SourcesTypes(models.TextChoices):
        ONE = "RequiredTextbook", "RequiredTextbook."
        TWO = (
            "RecommendedReadingsAndReferenceMaterials",
            "RecommendedReadingsAndReferenceMaterials.",
        )
        THREE = "ElectronicMaterialsAndWebSites", "ElectronicMaterialsAndWebSites."

    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="learning_resource"
    )
    resource_title = models.CharField(max_length=150)
    resource_details = models.TextField(null=True, blank=True)
    resource_type = models.CharField(max_length=80, null=True, blank=True)
    source_type = models.CharField(max_length=50, choices=SourcesTypes.choices)

    def __str__(self):
        return f"{self.course_id.course_code}:{self.resource_title}"


class TargetLevel(BaseModel):
    course_outcome_id = models.OneToOneField(
        CourseOutcomes, on_delete=models.PROTECT, related_name="target_level"
    )

    student_percentage = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    grade_percentage = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )

    def __str__(self):
        return f"{self.student_percentage}:{self.grade_percentage}"
