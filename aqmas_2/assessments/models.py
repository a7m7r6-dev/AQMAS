from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from core.models import AcademicStaff, BaseModel


class AcademicYear(BaseModel):
    """العام الدراسي (✓)."""

    year_title = models.CharField(
        max_length=30,
        unique=True,
        verbose_name="العام الدراسي",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "عام دراسي"
        verbose_name_plural = "الأعوام الدراسية"

    def __str__(self):
        return self.year_title


class AcademicTerm(BaseModel):
    """الفصل الدراسي (✓)."""

    class TermType(models.TextChoices):
        OPTIONAL = "optional", "فصل اختياري / صيفي (Optional)"
        TERM1 = "first", "الفصل الأول (First)"
        TERM2 = "second", "الفصل الثاني (Second)"

    term_code = models.CharField(max_length=20, verbose_name="رمز الفصل")
    term_name = models.CharField(max_length=150, verbose_name="اسم الفصل الدراسي")
    term_type = models.CharField(
        max_length=20,
        choices=TermType.choices,
        verbose_name="نوع الفصل",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "فصل دراسي"
        verbose_name_plural = "الفصول الدراسية"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["term_code", "term_type"],
                name="unique_term_per_year",
            )
        ]

    def __str__(self):
        return f"{self.term_code} - {self.term_name}"


class ExamModel(BaseModel):
    """
    نموذج الاختبار (48 ✓):
    - يرتبط بطريقة التقييم الجاهزة من APP3 (ActivitiesAndAssessmentMethod - 37)
    - يرتبط بالأستاذ (AcademicStaff)، الفصل الدراسي (AcademicTerm)، العام الدراسي (AcademicYear)
    - يرتبط بالمواضيع الداخلة في التقييم من APP3 (TheoreticalTopic - 34) عبر علاقة ManyToMany
    - ينسخ إجمالي الدرجة تلقائياً من درجة طريقة التقييم في APP3
    - يحدد فيه عدد الأسئلة الإجمالي، لتتولى الدالة الآلية تعبئة جدول (تقدير عدد ودرجة الأسئلة)
    """

    assessment_method = models.ForeignKey(
        "course_specs.ActivitiesAndAssessmentMethod",
        on_delete=models.PROTECT,
        related_name="exam_models",
        verbose_name="طريقة التقييم (من توصيف المقرر)",
    )
    professor = models.ForeignKey(
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="exam_models",
        verbose_name="أستاذ المقرر",
    )
    academic_term = models.ForeignKey(
        AcademicTerm,
        on_delete=models.PROTECT,
        related_name="exam_models",
        verbose_name="الفصل الدراسي",
    )
    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="exam_models",
        verbose_name="العام الدراسي",
    )
    included_topics = models.ManyToManyField(
        "course_specs.TheoreticalTopic",
        blank=True,
        related_name="exam_models",
        verbose_name="المواضيع الداخلة في التقييم",
    )

    exam_title = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="اسم نموذج الاختبار",
        help_text="يُعبّأ تلقائياً من طريقة التقييم والمقرر إذا تُرك فارغاً",
    )
    total_marks = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        verbose_name="إجمالي الدرجة (نسخ)",
        help_text="تُنسخ تلقائياً من درجة طريقة التقييم المرتبطة في APP3",
    )
    number_of_questions = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        verbose_name="عدد الأسئلة",
    )
    grades_locked = models.BooleanField(
        default=False,
        verbose_name="إقفال الرصد والتعديل للأستاذ",
        help_text="عند تثبيت الدرجات يُمنع أستاذ المقرر من تعديل الدرجات أو المواصفات أو الأسئلة، ويقتصر التعديل على المدير أو رئيس القسم.",
    )
    grades_locked_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="تاريخ تثبيت الدرجات",
    )
    grades_locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="locked_exam_models",
        verbose_name="مُثبّت الدرجات",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "نموذج اختبار"
        verbose_name_plural = "نماذج الاختبارات (جدول المواصفات)"

    @property
    def course(self):
        return self.assessment_method.course_id if self.assessment_method_id else None

    @property
    def total_lectures(self) -> int:
        return sum(
            (t.contact_hours or t.number_of_weeks or 0)
            for t in self.included_topics.all()
        )

    @property
    def has_specifications(self) -> bool:
        return self.estimations.exists()

    @property
    def has_questions(self) -> bool:
        return self.questions.exclude(question_text="").exists()

    @property
    def has_students(self) -> bool:
        return self.students.exists()

    @property
    def has_student_marks(self) -> bool:
        return StudentQuestionMark.objects.filter(student__exam_model=self).exists()

    @property
    def is_structure_locked(self) -> bool:
        """يقفل تعديل المواصفات والأسئلة فور البدء في رصد درجات الطلبة أو تثبيتها."""
        return bool(self.grades_locked or self.has_student_marks)

    def save(self, *args, **kwargs):
        if self.assessment_method_id:
            self.total_marks = self.assessment_method.mark
            if not self.exam_title:
                course_code = self.assessment_method.course_id.course_code
                method_name = self.assessment_method.assessment_method_name
                self.exam_title = f"{method_name} — {course_code}"
        super().save(*args, **kwargs)

    def __str__(self):
        title = self.exam_title or (
            self.assessment_method.assessment_method_name
            if self.assessment_method_id
            else f"ExamModel #{self.pk}"
        )
        return f"{title} ({self.academic_year})"


class QuestionEstimation(BaseModel):
    """
    تقدير عدد ودرجة الأسئلة (خلايا جدول مواصفات نموذج الاختبار):
    تُعبّأ آلياً احتساباً من المعطيات الأخرى بحيث يتم تحديد:
    - عدد الأسئلة (مدوّراً لأقرب عدد صحيح)
    - الدرجة (مدوّرة لأقرب عدد صحيح)
    لكل موضوع داخل في الاختبار ولكل مخرج تعلم من مخرجات المقرر (A1, B1, B2, C1, C2, D1)
    بأوزان المجالات (A=1, B=2, C=3, D=2).
    """

    exam_model = models.ForeignKey(
        ExamModel,
        on_delete=models.CASCADE,
        related_name="estimations",
        verbose_name="نموذج الاختبار",
    )
    topic = models.ForeignKey(
        "course_specs.TheoreticalTopic",
        on_delete=models.PROTECT,
        related_name="exam_estimations",
        verbose_name="الموضوع",
    )
    course_outcome = models.ForeignKey(
        "course_specs.CourseOutcomes",
        on_delete=models.PROTECT,
        related_name="exam_estimations",
        verbose_name="مخرج تعلم المقرر (CILO)",
    )
    questions_count = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        verbose_name="عدد الأسئلة",
    )
    marks = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        verbose_name="الدرجة",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "تقدير عدد ودرجة الأسئلة"
        verbose_name_plural = "جداول تقدير عدد ودرجة الأسئلة"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["exam_model", "topic", "course_outcome"],
                name="unique_estimation_per_exam_topic_cilo",
            )
        ]

    def __str__(self):
        return (
            f"{self.exam_model} | موضوع {self.topic.topic_order} × "
            f"{self.course_outcome.learning_outcome_code}: "
            f"{self.questions_count} سؤال / {self.marks} درجة"
        )


class CourseTeachingAssignment(BaseModel):
    """
    إسناد أستاذ المقرر لتدريس مقرر في عام دراسي محدد (صلاحية المدير).
    يُستخدم لتقييد المقررات ونماذج التقييم التي يراها ويُنشئها أستاذ المقرر في APP4.
    """

    course = models.ForeignKey(
        "academic_structure.Course",
        on_delete=models.PROTECT,
        related_name="teaching_assignments",
        verbose_name="المقرر الدراسي",
    )
    professor = models.ForeignKey(
        AcademicStaff,
        on_delete=models.PROTECT,
        related_name="teaching_assignments",
        verbose_name="أستاذ المقرر",
    )
    academic_year = models.ForeignKey(
        AcademicYear,
        on_delete=models.PROTECT,
        related_name="teaching_assignments",
        verbose_name="العام الدراسي",
    )
    is_active = models.BooleanField(default=True, verbose_name="إسناد فعّال")

    class Meta(BaseModel.Meta):
        verbose_name = "إسناد مدرس لمقرر"
        verbose_name_plural = "إسنادات المدرسين للمقررات"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course", "professor", "academic_year"],
                name="unique_course_professor_year",
            )
        ]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.professor_id and self.course_id:
            if self.is_active:
                self.professor.assigned_courses.add(self.course)
            else:
                still_active = CourseTeachingAssignment.objects.filter(
                    professor_id=self.professor_id,
                    course_id=self.course_id,
                    is_active=True,
                ).exclude(pk=self.pk).exists()
                if not still_active:
                    self.professor.assigned_courses.remove(self.course)

    def __str__(self):
        return f"{self.course.course_code} — {self.professor.full_name} ({self.academic_year})"


class Question(BaseModel):
    """
    كلاس الأسئلة (إعداد الأسئلة في APP4):
    - يحفظ نص السؤال ودرجته وفق مخطط الدكتور المعتمد.
    - يرتبط بنموذج الاختبار (ExamModel)، الموضوع (TheoreticalTopic)، ومخرج التعلم (CourseOutcomes).
    - يظل الوصول لإعداد الأسئلة مقفلاً حتى يتم إعداد مواصفات نموذج التقييم أولاً.
    """

    exam_model = models.ForeignKey(
        ExamModel,
        on_delete=models.CASCADE,
        related_name="questions",
        verbose_name="نموذج الاختبار",
    )
    estimation = models.ForeignKey(
        QuestionEstimation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="questions",
        verbose_name="خلية جدول المواصفات",
    )
    topic = models.ForeignKey(
        "course_specs.TheoreticalTopic",
        on_delete=models.PROTECT,
        related_name="exam_questions",
        verbose_name="الموضوع",
    )
    course_outcome = models.ForeignKey(
        "course_specs.CourseOutcomes",
        on_delete=models.PROTECT,
        related_name="exam_questions",
        verbose_name="مخرج التعلم (CILO)",
    )
    question_number = models.PositiveIntegerField(
        default=1,
        verbose_name="رقم السؤال",
    )
    question_text = models.TextField(
        blank=True,
        default="",
        verbose_name="نص السؤال",
    )
    mark = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        verbose_name="درجة السؤال",
    )

    class Meta(BaseModel.Meta):
        ordering = ["order", "question_number", "pk"]
        verbose_name = "سؤال اختبار"
        verbose_name_plural = "الأسئلة (إعداد أسئلة الاختبار)"

    def __str__(self):
        return (
            f"س{self.question_number} ({self.exam_model} | "
            f"موضوع {self.topic.topic_order} - {self.course_outcome.learning_outcome_code}): "
            f"{self.mark} درجة"
        )


class ExamStudent(BaseModel):
    """
    كلاس الطالب الممتحن لنموذج اختبار محدد (علاقة 1 إلى M مع ExamModel):
    يحدد الأستاذ عدد الطلاب ليتم توليد طلبة افتراضيين كممتحنين لهذا النموذج المحدد.
    """

    exam_model = models.ForeignKey(
        ExamModel,
        on_delete=models.CASCADE,
        related_name="students",
        verbose_name="نموذج الاختبار",
    )
    student_number = models.PositiveIntegerField(
        verbose_name="الرقم الجامعي / الترتيب",
    )
    student_name = models.CharField(
        max_length=150,
        verbose_name="اسم الطالب",
    )

    class Meta(BaseModel.Meta):
        ordering = ["order", "student_number", "pk"]
        verbose_name = "طالب (نموذج اختبار)"
        verbose_name_plural = "الطلبة الممتحنون (نماذج الاختبارات)"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["exam_model", "student_number"],
                name="unique_student_number_per_exam",
            )
        ]

    def __str__(self):
        return f"{self.student_name} (#{self.student_number}) — {self.exam_model}"


class StudentQuestionMark(BaseModel):
    """
    كلاس درجة الطالب في الفقرة/السؤال:
    يربط الطالب (ExamStudent) بالسؤال (Question) ويحفظ الدرجة المستحقة لكل فقرة.
    """

    student = models.ForeignKey(
        ExamStudent,
        on_delete=models.CASCADE,
        related_name="question_marks",
        verbose_name="الطالب",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="student_marks",
        verbose_name="السؤال / الفقرة",
    )
    mark = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        verbose_name="درجة الطالب",
    )

    class Meta(BaseModel.Meta):
        ordering = [
            "student__order",
            "student__student_number",
            "question__order",
            "question__question_number",
            "pk",
        ]
        verbose_name = "درجة طالب في سؤال"
        verbose_name_plural = "درجات الطلبة في الأسئلة (مصفوفة الرصد)"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["student", "question"],
                name="unique_mark_per_student_question",
            )
        ]

    def clean(self):
        super().clean()
        if self.question_id and self.mark is not None and self.mark > self.question.mark:
            raise ValidationError(
                {
                    "mark": (
                        f"لا يمكن أن تتجاوز درجة الطالب ({self.mark}) درجة السؤال "
                        f"({self.question.mark})."
                    )
                }
            )

    def __str__(self):
        return f"{self.student.student_name} | س{self.question.question_number}: {self.mark}"
