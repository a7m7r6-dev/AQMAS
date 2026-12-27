from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from academic_structure.models import (
    AssessmentStrategy,
    Course,
    ProgramPILOs,
    TeachingStrategy,
)
from core.models import AcademicStaff, BaseModel, VersionedDocument


class CourseSpecification(VersionedDocument):
    """
    وثيقة توصيف المقرر الدراسي (Course Specification):
    تحمل رقم الإصدار والعام الجامعي وحالة الاعتماد وملاحظات ضابط الجودة.
    تُقفل الوثيقة عند اعتمادها وتُفتح صلاحية إنشاء الاختبارات في app4.
    """

    course_id = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="course_specifications",
        verbose_name="المقرر الدراسي",
    )
    instructor = models.ForeignKey(
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="authored_course_specifications",
        verbose_name="موصّف / أستاذ المقرر",
    )
    general_description = models.TextField(
        null=True, blank=True, verbose_name="وصف عام للمقرر"
    )
    course_aims = models.TextField(
        null=True, blank=True, verbose_name="أهداف المقرر (Course Aims)"
    )
    office_hours = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="الساعات المكتبية ومكان المكتب (Office Hours & Location)",
    )

    class Meta(VersionedDocument.Meta):
        verbose_name = "وثيقة توصيف مقرر"
        verbose_name_plural = "وثائق توصيف المقررات"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course_id", "version_number"],
                name="unique_course_spec_version",
            ),
            models.UniqueConstraint(
                fields=["course_id"],
                condition=models.Q(is_active=True),
                name="one_active_spec_per_course",
            ),
        ]

    def __str__(self):
        return f"{self.course_id.course_code} - v{self.version_number} ({self.get_status_display()})"


class PracticalTask(BaseModel):
    course_id = models.ForeignKey(
        Course, on_delete=models.PROTECT, related_name="practical_task"
    )
    course_specification = models.ForeignKey(
        CourseSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="practical_tasks",
    )
    task_order = models.PositiveIntegerField()
    task_description = models.TextField(null=True, blank=True)
    number_of_weeks = models.PositiveSmallIntegerField(default=0)
    contact_hours = models.PositiveSmallIntegerField(default=0)
    cilos = models.TextField(null=True, blank=True)

    class Meta(BaseModel.Meta):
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
    course_specification = models.ForeignKey(
        CourseSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="theoretical_topics",
    )
    topic_order = models.PositiveIntegerField()
    topic_units = models.TextField(null=True, blank=True)
    number_of_weeks = models.PositiveSmallIntegerField(default=0)
    contact_hours = models.PositiveSmallIntegerField(default=0)

    class Meta(BaseModel.Meta):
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
    course_specification = models.ForeignKey(
        CourseSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assessment_methods",
    )

    assessment_method_name = models.CharField(max_length=150)
    week_due = models.PositiveIntegerField(default=1)
    mark = models.DecimalField(
        max_digits=7, decimal_places=2, validators=[MinValueValidator(0)]
    )
    percentage = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="النسبة المئوية من إجمالي المقرر (%)",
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
    course_specification = models.ForeignKey(
        CourseSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="course_outcomes",
    )
    pilo = models.ForeignKey(
        ProgramPILOs,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="course_outcomes",
        verbose_name="مخرج البرنامج المرتبط (PILO)",
    )
    curriculum_map_entry = models.ForeignKey(
        "academic_structure.CurriculumMap",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="course_outcomes",
        verbose_name="خريطة المنهج الرسمية المعتمدة",
    )
    mapping_pilos_with_course = models.ForeignKey(
        "program_specs.MappingPILOsWithCourse",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="course_outcomes",
        verbose_name="موائمة المقرر مع مخرج البرنامج (إرثي)",
    )

    @property
    def curriculum_map(self):
        if (
            not self.curriculum_map_entry_id
            and not self.pilo_id
            and not self.mapping_pilos_with_course_id
        ):
            return None

        class _CmapWrapper:
            def __init__(self, cilo):
                if cilo.curriculum_map_entry_id and cilo.curriculum_map_entry:
                    self.pilo = cilo.curriculum_map_entry.pilo
                    self.course = cilo.curriculum_map_entry.course
                    self.level = cilo.curriculum_map_entry.level
                else:
                    self.pilo = cilo.pilo
                    self.course = cilo.course_id
                    self.level = (
                        cilo.mapping_pilos_with_course.level
                        if cilo.mapping_pilos_with_course
                        else (cilo.link_type or "I")
                    )

            def __bool__(self):
                return bool(self.pilo)

        return _CmapWrapper(self)

    @property
    def curriculum_map_id(self):
        return (
            self.curriculum_map_entry_id
            or self.mapping_pilos_with_course_id
            or self.pilo_id
        )

    teaching_strategy_id = models.ManyToManyField(
        TeachingStrategy,
        blank=True,
        related_name="teaching_strategy_mapping",
    )

    assessment_strategy_id = models.ManyToManyField(
        AssessmentStrategy,
        blank=True,
        related_name="assessment_strategy_mapping",
    )

    practical_task_id = models.ManyToManyField(
        PracticalTask,
        blank=True,
        related_name="practical_task_mapping",
    )

    theoretical_topic_id = models.ManyToManyField(
        TheoreticalTopic,
        blank=True,
        related_name="theoretical_topic_mapping_course_outcomes",
    )

    activities_assessment_id = models.ManyToManyField(
        ActivitiesAndAssessmentMethod,
        blank=True,
        related_name="activities_assessment_mapping",
    )

    cilo_domain = models.CharField(
        max_length=40,
        choices=ProgramPILOs.PILOsType.choices,
        default=ProgramPILOs.PILOsType.A,
        verbose_name="مجال مخرج التعلم (A/B/C/D)",
    )
    learning_outcome_code = models.CharField(max_length=30)
    learning_outcome_text = models.TextField()
    link_type = models.CharField(
        max_length=20, choices=LinkType.choices, default=LinkType.INTRODUCTORY
    )

    class Meta(BaseModel.Meta):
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
    course_specification = models.ForeignKey(
        CourseSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="policies",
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

    class Meta(BaseModel.Meta):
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
    course_specification = models.ForeignKey(
        CourseSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="learning_resources",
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
        verbose_name="نسبة الطلاب المستهدف تحقيقهم للعتبة (%)",
    )
    grade_percentage = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=50,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="درجة الاجتياز المستهدفة للطالب الواحد (%)",
    )

    def __str__(self):
        return f"Students>={self.student_percentage}% @ Grade>={self.grade_percentage}%"
