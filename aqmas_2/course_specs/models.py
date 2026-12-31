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
    prepared_by_name = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        verbose_name="إعداد (Prepared By)",
        help_text="اسم مُعِدّ الوثيقة في حال لم يُربط بحساب عضو هيئة تدريس.",
    )
    reviewed_by = models.ForeignKey(
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_course_specifications",
        verbose_name="المراجع الأكاديمي (Reviewed By)",
    )
    reviewed_by_name = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        verbose_name="اسم المراجع الأكاديمي",
        help_text="اسم المراجع في حال لم يُربط بحساب عضو هيئة تدريس.",
    )
    faculty_dean_name = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        verbose_name="عميد الكلية",
        help_text="اسم عميد الكلية عند التعديل اليدوي؛ يُترك فارغاً لاستخدام القيمة الافتراضية.",
    )
    qa_dean_name = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        verbose_name="ضابط / عميد الجودة",
        help_text="اسم ضابط أو عميد الجودة عند التعديل اليدوي؛ يُترك فارغاً لاستخدام القيمة الافتراضية.",
    )
    approved_by_bodies = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="جهات الاعتماد (Approved By)",
        help_text="مثال: Department council, Faculty council, University council",
    )
    language_of_teaching = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        verbose_name="لغة تدريس المقرر (Language of Teaching)",
        help_text="مثال: English/Arabic",
    )
    teaching_location = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        verbose_name="مكان تدريس المقرر (Location of Teaching)",
        help_text="مثال: Main u building",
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
    office_hours_schedule = models.JSONField(
        null=True,
        blank=True,
        verbose_name="جدول الساعات المكتبية (SAT–THU)",
        help_text="قاموس اختياري بمواعيد الساعات المكتبية لأيام SAT, SUN, MON, TUE, WED, THU",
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

    @property
    def prepared_by_display(self) -> str:
        if (self.prepared_by_name or "").strip():
            return self.prepared_by_name.strip()
        if self.instructor_id and self.instructor and self.instructor.full_name:
            return self.instructor.full_name
        return ""

    @property
    def reviewed_by_display(self) -> str:
        if self.reviewed_by_id and self.reviewed_by and self.reviewed_by.full_name:
            return self.reviewed_by.full_name
        return (self.reviewed_by_name or "").strip()

    @property
    def office_hours_display(self) -> str:
        if (self.office_hours or "").strip():
            return self.office_hours.strip()
        if self.instructor_id and self.instructor and (self.instructor.office_hours or "").strip():
            return self.instructor.office_hours.strip()
        return ""

    @property
    def approved_by_list(self) -> list[str]:
        raw = (self.approved_by_bodies or "").strip()
        if not raw:
            return []
        normalized = raw.replace("،", "\n").replace(",", "\n")
        return [ln.strip() for ln in normalized.splitlines() if ln.strip()]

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
        verbose_name = "مهمة عملية / معملية"
        verbose_name_plural = "المهام والتجارب العملية / المعملية"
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
        verbose_name = "موضوع نظري"
        verbose_name_plural = "المواضيع النظرية الأسبوعية"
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

    assessment_method_name = models.CharField(
        max_length=150, verbose_name="طريقة / نشاط التقييم"
    )
    week_due = models.PositiveIntegerField(
        default=1, verbose_name="أسبوع التقييم (رقمي)"
    )
    week_due_label = models.CharField(
        max_length=120,
        null=True,
        blank=True,
        verbose_name="نص موعد التقييم (Week Due)",
        help_text="مثال: Weekly أو W2, w4, w5, w7, w9, w11, w13, w14 أو Week 15",
    )
    mark = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        verbose_name="الدرجة",
    )
    percentage = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="النسبة المئوية من إجمالي المقرر (%)",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "نشاط / أسلوب تقييم"
        verbose_name_plural = "أنشطة وأساليب التقييم وتوزيع الدرجات"

    @property
    def week_due_display_en(self) -> str:
        lbl = (self.week_due_label or "").strip()
        if lbl:
            return lbl
        return f"Week {self.week_due}"

    @property
    def week_due_display_ar(self) -> str:
        lbl = (self.week_due_label or "").strip()
        if lbl:
            return lbl
        return f"الأسبوع {self.week_due}"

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
        verbose_name = "مخرج تعلم مقرر (CILO)"
        verbose_name_plural = "مخرجات تعلم المقررات (CILOs)"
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

    course_policy_title = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="عنوان السياسة"
    )
    description = models.TextField(
        null=True, blank=True, verbose_name="وصف وضوابط السياسة"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "سياسة مقرر"
        verbose_name_plural = "سياسات وضوابط المقررات"

    def __str__(self):
        return f"{self.course_id} - {self.course_policy_title}"


class SubTopic(BaseModel):
    theoretical_topic_id = models.ForeignKey(
        TheoreticalTopic, on_delete=models.PROTECT, related_name="sub_topic"
    )
    sub_title = models.CharField(max_length=150, verbose_name="عنوان الموضوع الفرعي")
    sub_text = models.TextField(null=True, blank=True, verbose_name="تفاصيل الموضوع الفرعي")

    class Meta(BaseModel.Meta):
        verbose_name = "موضوع فرعي"
        verbose_name_plural = "المواضيع الفرعية التفصيلية"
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
        ONE = "RequiredTextbook", "1- الكتب المقررة (Required Textbooks)"
        TWO = (
            "RecommendedReadingsAndReferenceMaterials",
            "2- المراجع والقراءات الموصى بها (Recommended Readings)",
        )
        THREE = (
            "ElectronicMaterialsAndWebSites",
            "3- المواد الإلكترونية والمواقع (Electronic Materials & Web Sites)",
        )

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
    resource_title = models.CharField(max_length=150, verbose_name="عنوان المرجع")
    resource_details = models.TextField(
        null=True, blank=True, verbose_name="بيانات النشر والتفاصيل والروابط"
    )
    resource_type = models.CharField(
        max_length=80, null=True, blank=True, verbose_name="تصنيف فرعي"
    )
    source_type = models.CharField(
        max_length=50, choices=SourcesTypes.choices, verbose_name="نوع المصدر"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مرجع / مصدر تعلم"
        verbose_name_plural = "المراجع ومصادر التعلم"

    @property
    def source_type_label_ar(self) -> str:
        mapping = {
            self.SourcesTypes.ONE: "الكتب المقررة (Required Textbooks)",
            self.SourcesTypes.TWO: "المراجع والقراءات الموصى بها (Recommended Readings)",
            self.SourcesTypes.THREE: "المواد الإلكترونية والمواقع (Electronic Materials)",
        }
        return mapping.get(self.source_type, self.get_source_type_display())

    @property
    def source_type_label_en(self) -> str:
        mapping = {
            self.SourcesTypes.ONE: "Required Textbook(s)",
            self.SourcesTypes.TWO: "Recommended Readings and Reference Materials",
            self.SourcesTypes.THREE: "Electronic Materials and Web Sites",
        }
        return mapping.get(self.source_type, self.source_type)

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

    class Meta(BaseModel.Meta):
        verbose_name = "المستوى المستهدف (Target Level)"
        verbose_name_plural = "المستويات المستهدفة لتحقق المخرجات"

    def __str__(self):
        return f"Students>={self.student_percentage}% @ Grade>={self.grade_percentage}%"
