from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_delete

from academic_structure.models import AcademicProgram
from core.academic_domain import (
    AssessmentSampleChoices,
    AssessmentTargetChoices,
    CourseNatureChoices,
    CourseSourceChoices,
    CourseTypeChoices,
    ElectiveModeChoices,
    FacilityTypeChoices,
    build_course_numeric_suffix,
    compute_course_credit_hours,
    extract_course_code_prefix,
    format_credit_hours_display,
    infer_default_course_prefix,
    sanitize_course_prefix,
    validate_course_prerequisites_graph,
    validate_elective_slot_credits,
    validate_grading_scale_entries,
)
from core.models import BaseModel, VersionedDocument


class SpecPILOsType(models.TextChoices):
    A = "A", "A - المعرفة والفهم (Knowledge & Understanding)"
    B = "B", "B - المهارات الذهنية والفكرية (Cognitive/Intellectual Skills)"
    C = "C", "C - المهارات المهنية والعملية (Practical & Professional Skills)"
    D = "D", "D - المهارات العامة والقابلة للنقل (General & Transferable Skills)"


class ProgramSpecification(VersionedDocument):
    class DegreeTypes(models.TextChoices):
        DIPLOMA = "diploma", "دبلوم"
        BACHELORS_DEGREE = "bachelor's degree", "بكالوريوس"
        HIGHER_DIPLOMA = "higher diploma", "دبلوم عالٍ"
        MASTERS = "master's", "ماجستير"
        DOCTORATE = "doctorate", "دكتوراه"

    class StudySystems(models.TextChoices):
        SEMESTER = "semester", "فصلي"
        ANNUAL = "annual", "سنوي"
        BLOCK = "block", "نظام الوحدات / الكتل"

    class AttendanceSystems(models.TextChoices):
        COMPULSORY = "compulsory", "حضور إلزامي (انتظام)"
        OPTIONAL = "optional", "اختياري / منتسب"

    # ربط البرنامج الأكاديمي للغلاف والترويسة والترحيل التلقائي إلى academic_structure عند الاعتماد النهائي
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="program_specification",
        verbose_name="البرنامج الأكاديمي (للغلاف والترويسة)",
    )

    degree_type = models.CharField(
        max_length=20, choices=DegreeTypes.choices, verbose_name="الدرجة العلمية الممنوحة"
    )
    program_type = models.CharField(
        max_length=60,
        default="",
        null=True,
        blank=True,
        verbose_name="طبيعة البرنامج (مستقل / مشترك)",
    )
    specification_text = models.TextField(
        null=True, blank=True, verbose_name="نص التوصيف العام للبرنامج"
    )
    place_implementation = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="مكان تنفيذ البرنامج"
    )
    participators = models.TextField(
        null=True, blank=True, verbose_name="الأقسام والجهات العلمية المشاركة"
    )
    study_system = models.CharField(
        max_length=20, choices=StudySystems.choices, verbose_name="نظام الدراسة"
    )

    responsible_unit = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="الوحدة الأكاديمية المسؤولة"
    )
    duration_semesters = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="عدد الفصول الدراسية"
    )
    study_duration = models.CharField(
        max_length=80, null=True, blank=True, verbose_name="مدة الدراسة"
    )
    target_credit_hours = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        verbose_name="إجمالي الساعات المعتمدة المستهدفة للتخرج",
        help_text="اختياري: يُستخدم في البوابة 5 للتحقق من تطابق مجموع ساعات المقررات الموصّفة",
    )
    passing_grade = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="درجة النجاح الصغرى (%)",
    )

    promising_jobs = models.TextField(
        null=True, blank=True, verbose_name="فرص العمل والمهن الواعدة للخريجين"
    )
    beginning_of_study_year = models.DateField(
        null=True, blank=True, verbose_name="تاريخ بدء العمل بالبرنامج"
    )
    language_of_instruction = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="لغة التدريس"
    )

    attendance_system = models.CharField(
        max_length=20, choices=AttendanceSystems.choices, verbose_name="نظام الحضور"
    )
    prepared_by = models.TextField(
        null=True, blank=True, verbose_name="أُعدت الوثيقة بواسطة"
    )
    preparation_team = models.ManyToManyField(
        "core.AcademicStaff",
        blank=True,
        related_name="prepared_program_specifications",
        verbose_name="أعضاء لجنة تطوير وثيقة التوصيف (ملحق 19)",
    )
    admission_qualifications = models.TextField(
        null=True, blank=True, verbose_name="شروط القبول والتحويل"
    )
    graduation_requirements = models.TextField(
        null=True, blank=True, verbose_name="متطلبات التخرج (القسم 20)"
    )
    training_assessment = models.TextField(
        null=True, blank=True, verbose_name="تقييم مقرر التدريب الميداني (القسم 14)"
    )

    last_approval_date = models.DateField(
        null=True, blank=True, verbose_name="تاريخ آخر اعتماد"
    )
    introduction = models.TextField(
        null=True, blank=True, verbose_name="مقدمة البرنامج"
    )
    mission = models.TextField(
        null=True, blank=True, verbose_name="رسالة البرنامج"
    )
    annex1_rich_content = models.TextField(
        null=True,
        blank=True,
        verbose_name="محتوى ملحق (1) المنسّق — معايير المحتوى العلمي لهيئة اعتماد دولية",
    )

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

    def compute_total_credit_hours(self) -> Decimal:
        """حساب إجمالي الساعات المعتمدة لمقررات هذا الإصدار (دون تكرار خيارات الاختياري)."""
        total = Decimal("0.00")
        for cl in self.derived_courses.exclude(
            elective_mode=CoursesLinking.ElectiveMode.ELECTIVE_OPTION
        ):
            ch = cl.credit_hours if cl.credit_hours is not None else cl.compute_credit_hours()
            total += Decimal(str(ch or 0))
        return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def get_effective_passing_grade(self) -> float | None:
        """إرجاع الحد الأدنى للنجاح من حقل الوثيقة أو من سلم تقديرات هذا الإصدار."""
        if self.passing_grade is not None:
            return float(self.passing_grade)
        first_pass = (
            self.spec_grading_scales.filter(is_passing=True)
            .order_by("min_score", "pk")
            .first()
        )
        return float(first_pass.min_score) if first_pass else None

    def __str__(self):
        return f"{self.academic_program_id} - إصدار v{self.version_number} ({self.get_status_display()})"


class ProjectAssessmentItem(BaseModel):
    """بند تقييم مشروع التخرج (القسم 13 في وثيقة التوصيف - مجموع 100 درجة)."""

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="project_assessment_items",
        verbose_name="وثيقة توصيف البرنامج",
    )
    item_title = models.CharField(max_length=255, verbose_name="بند التقييم")
    marks_distribution = models.PositiveSmallIntegerField(verbose_name="الدرجة المخصصة")
    display_order = models.PositiveSmallIntegerField(default=1, verbose_name="الترتيب")

    class Meta(BaseModel.Meta):
        ordering = ["display_order", "id"]
        verbose_name = "بند تقييم مشروع التخرج"
        verbose_name_plural = "بنود تقييم مشروع التخرج (القسم 13)"

    def __str__(self):
        return f"{self.item_title} ({self.marks_distribution})"


# ==============================================================================
# التأسيس القبلي لمكونات التوصيف داخل program_specs (مرتبطة بإصدار الوثيقة)
# ==============================================================================


class SpecTeachingStrategy(BaseModel):
    """استراتيجية تدريس وتعلم خاصة بإصدار وثيقة التوصيف (تُعرّف قبل المواءمة مع PILOs)."""

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="spec_teaching_strategies",
        verbose_name="وثيقة توصيف البرنامج",
    )
    strategy_name = models.CharField(
        max_length=150, verbose_name="اسم استراتيجية التدريس"
    )
    description = models.TextField(
        null=True, blank=True, verbose_name="وصف الاستراتيجية"
    )

    class Meta(BaseModel.Meta):
        ordering = ["order", "pk"]
        verbose_name = "طريقة / استراتيجية تدريس (في التوصيف)"
        verbose_name_plural = "طرق واستراتيجيات التدريس (في التوصيف)"

    @property
    def teaching_strategy_name(self):
        return self.strategy_name

    @property
    def teaching_strategy_description(self):
        return self.description

    def __str__(self):
        return self.strategy_name


class SpecAssessmentStrategy(BaseModel):
    """طريقة / استراتيجية تقييم خاصة بإصدار وثيقة التوصيف (تُعرّف قبل المواءمة مع PILOs)."""

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="spec_assessment_strategies",
        verbose_name="وثيقة توصيف البرنامج",
    )
    strategy_name = models.CharField(
        max_length=150, verbose_name="اسم طريقة / استراتيجية التقييم"
    )
    description = models.TextField(
        null=True, blank=True, verbose_name="وصف الاستراتيجية"
    )

    class Meta(BaseModel.Meta):
        ordering = ["order", "pk"]
        verbose_name = "طريقة / استراتيجية تقييم (في التوصيف)"
        verbose_name_plural = "طرق واستراتيجيات التقييم (في التوصيف)"

    @property
    def assessment_strategy_name(self):
        return self.strategy_name

    @property
    def assessment_strategy_description(self):
        return self.description

    def __str__(self):
        return self.strategy_name


class SpecProgramPolicy(BaseModel):
    """سياسة أو لائحة خاصة بإصدار وثيقة التوصيف (القسم 15 في قالب CAQA)."""

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="spec_policies",
        verbose_name="وثيقة توصيف البرنامج",
    )
    policy_title = models.CharField(max_length=150, verbose_name="عنوان السياسة")
    policy_text = models.TextField(verbose_name="نص السياسة والضوابط")

    class Meta(BaseModel.Meta):
        ordering = ["order", "pk"]
        verbose_name = "سياسة برنامج (في التوصيف)"
        verbose_name_plural = "سياسات ولوائح البرنامج (في التوصيف)"

    def __str__(self):
        return self.policy_title


class SpecGradingScale(BaseModel):
    """سلم التقديرات والنجاح الخاص بإصدار وثيقة التوصيف (القسم 16 في قالب CAQA)."""

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="spec_grading_scales",
        verbose_name="وثيقة توصيف البرنامج",
    )
    grade_ar = models.CharField(max_length=80, verbose_name="التقدير بالعربية")
    grade_en = models.CharField(
        max_length=80, blank=True, default="", verbose_name="التقدير بالإنجليزية"
    )
    min_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="من درجة (%)",
    )
    max_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="إلى درجة (%)",
    )
    is_passing = models.BooleanField(default=True, verbose_name="يُعد نجاحاً (Passing)")

    class Meta(BaseModel.Meta):
        ordering = ["-min_score", "order", "pk"]
        verbose_name = "بند سلم التقديرات (في التوصيف)"
        verbose_name_plural = "سلم التقديرات (في التوصيف)"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["program_specification", "grade_ar"],
                name="unique_spec_grading_grade_ar",
            )
        ]

    def clean(self):
        super().clean()
        if (
            self.min_score is not None
            and self.max_score is not None
            and self.min_score > self.max_score
        ):
            raise ValidationError("الحد الأدنى للدرجة يجب أن يكون أقل من أو يساوي الحد الأعلى.")
        if self.program_specification_id and self.min_score is not None and self.max_score is not None:
            siblings = list(
                SpecGradingScale.objects.filter(
                    program_specification_id=self.program_specification_id
                ).exclude(pk=self.pk)
            )
            entries = [(s.grade_ar, s.min_score, s.max_score, s.is_passing) for s in siblings]
            entries.append((self.grade_ar, self.min_score, self.max_score, self.is_passing))
            errs, _warns = validate_grading_scale_entries(entries)
            if errs:
                raise ValidationError(errs[0])

    @staticmethod
    def _fmt_score(val):
        f = float(val)
        return str(int(f)) if f.is_integer() else f"{f:g}"

    @property
    def range_display(self):
        return f"{self._fmt_score(self.min_score)} – {self._fmt_score(self.max_score)}"

    def __str__(self):
        return f"{self.grade_ar} ({self.range_display}%)"


class SpecFacilityRequired(BaseModel):
    """المرافق والتجهيزات المطلوبة لإصدار وثيقة التوصيف."""

    FacilityType = FacilityTypeChoices

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="spec_facilities",
        verbose_name="وثيقة توصيف البرنامج",
    )
    facility_name = models.CharField(
        max_length=150, verbose_name="اسم ومواصفات المرفق"
    )
    facility_type = models.CharField(
        max_length=100,
        default="",
        null=True,
        blank=True,
        verbose_name="نوع المرفق",
    )

    class Meta(BaseModel.Meta):
        ordering = ["order", "pk"]
        verbose_name = "مرفق وتجهيز (في التوصيف)"
        verbose_name_plural = "المرافق والتجهيزات المطلوبة (في التوصيف)"

    def get_facility_type_display(self):
        return self.facility_type or ""

    def __str__(self):
        return f"{self.facility_type} — {self.facility_name}" if self.facility_type else self.facility_name


class SpecProgramAssessment(BaseModel):
    """خطة تقييم البرنامج الخاصة بإصدار وثيقة التوصيف."""

    AssessmentType = AssessmentTargetChoices
    SampleType = AssessmentSampleChoices

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="spec_program_assessments",
        verbose_name="وثيقة توصيف البرنامج",
    )
    assessment_type = models.CharField(
        max_length=150,
        verbose_name="الجهة المقيمة",
    )
    instruments_used = models.TextField(
        null=True, blank=True, verbose_name="أدوات التقييم المستخدمة"
    )
    sample = models.CharField(
        max_length=100,
        default="",
        null=True,
        blank=True,
        verbose_name="حجم / نوع العينة",
    )

    class Meta(BaseModel.Meta):
        ordering = ["order", "pk"]
        verbose_name = "بند خطة تقييم البرنامج (في التوصيف)"
        verbose_name_plural = "خطة تقييم البرنامج (في التوصيف)"

    def get_assessment_type_display(self):
        return self.assessment_type or ""

    def get_sample_display(self):
        return self.sample or ""

    @property
    def instruments_display(self):
        return self.instruments_used or "—"

    def __str__(self):
        return f"{self.assessment_type} ({self.sample or '—'})"


# ==============================================================================
# البرامج والهيئات المرجعية المقارنة (الخطوة 3)
# ==============================================================================


class ReferenceProgram(BaseModel):
    class DegreeTypes(models.TextChoices):
        DIPLOMA = "diploma", "دبلوم"
        BACHELORS_DEGREE = "bachelor's degree", "بكالوريوس"
        HIGHER_DIPLOMA = "higher diploma", "دبلوم عالٍ"
        MASTERS = "master's", "ماجستير"
        DOCTORATE = "doctorate", "دكتوراه"

    class ReferenceTypes(models.TextChoices):
        PROGRAMS = "programs", "برامج جامعية مقارنة"
        NARS = "nars", "المعايير الأكاديمية الوطنية"
        BODIES = "bodies", "الهيئات والجمعيات الدولية"

    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reference_program",
        verbose_name="وثيقة توصيف البرنامج",
    )

    university_name = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="اسم الجامعة / المرجع"
    )
    program_name = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="اسم البرنامج المماثل"
    )
    faculty = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="الكلية / الجهة"
    )
    department = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="القسم / التخصص"
    )
    country = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="الدولة"
    )

    program_accrediting_body = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="جهة الاعتماد / المعيار"
    )
    url = models.CharField(
        max_length=500, null=True, blank=True, verbose_name="الرابط المرجعي (URL)"
    )

    degree_type = models.CharField(
        max_length=40, choices=DegreeTypes.choices, verbose_name="الدرجة العلمية"
    )
    reference_type = models.CharField(
        max_length=40, choices=ReferenceTypes.choices, verbose_name="نوع المرجعية"
    )

    total_credit_hours = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="إجمالي الساعات المعتمدة"
    )
    study_duration = models.CharField(
        max_length=80, null=True, blank=True, verbose_name="مدة الدراسة"
    )
    study_system = models.CharField(
        max_length=80, null=True, blank=True, verbose_name="نظام الدراسة"
    )
    program_takeaways = models.TextField(
        null=True, blank=True, verbose_name="نقاط الاستفادة من البرنامج المرجعي"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "برنامج ومرجعية مقارنة"
        verbose_name_plural = "البرامج والهيئات المرجعية"

    @property
    def program_Takeaways(self):
        return self.program_takeaways

    def __str__(self):
        title = self.university_name or self.program_accrediting_body or f"مرجعية #{self.pk}"
        return f"{title} ({self.get_reference_type_display()})"


class ReferenceObjective(BaseModel):
    reference_program_id = models.ForeignKey(
        ReferenceProgram,
        on_delete=models.PROTECT,
        related_name="reference_objective",
        verbose_name="البرنامج المرجعي",
    )
    objective_text = models.TextField(verbose_name="نص الهدف المرجعي")
    objective_order = models.PositiveIntegerField(default=0, verbose_name="ترتيب الهدف")

    class Meta(BaseModel.Meta):
        verbose_name = "هدف برنامج مرجعي"
        verbose_name_plural = "أهداف البرامج والهيئات المرجعية"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["reference_program_id", "objective_text"],
                name="unique_reference_objective_code",
            )
        ]

    def __str__(self):
        return f"{self.reference_program_id} - هدف ({self.objective_order})"


class LearningOutcomes(BaseModel):
    reference_program_id = models.ForeignKey(
        ReferenceProgram,
        on_delete=models.PROTECT,
        related_name="learning_outcomes",
        verbose_name="المرجعية الأكاديمية",
    )
    outcome_code = models.CharField(
        max_length=20, null=True, blank=True, verbose_name="رمز المخرج المرجعي"
    )
    outcome_text = models.TextField(
        null=True, blank=True, verbose_name="نص المخرج المرجعي"
    )
    pilos_type = models.CharField(
        max_length=40,
        choices=SpecPILOsType.choices,
        default=SpecPILOsType.A,
        verbose_name="مجال المخرج",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مخرج تعلم مرجعي"
        verbose_name_plural = "مخرجات التعلم المرجعية"

    def __str__(self):
        code = self.outcome_code or self.get_pilos_type_display()
        snippet = (self.outcome_text or "")[:45]
        return f"{self.reference_program_id} — [{code}] {snippet}"


# ==============================================================================
# صياغات ومواءمات المخرجات والأهداف والسمات داخل program_specs (الخطوة 4)
# ==============================================================================


class LearningOutcomesLinkingMapping(BaseModel):
    PILOsType = SpecPILOsType

    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="derived_pilos",
        verbose_name="وثيقة توصيف البرنامج",
    )
    # رابط تتبع (Traceability FK) يُملأ تلقائياً عند الترحيل المعتمد إلى academic_structure
    program_pilo = models.ForeignKey(
        "academic_structure.ProgramPILOs",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_linkings",
        verbose_name="مخرج التعلم في البرنامج (إرثي)",
    )
    course_id = models.ManyToManyField(
        LearningOutcomes,
        blank=True,
        related_name="learning_outcomes_course_mapping",
        verbose_name="المخرجات المرجعية المقابلة",
    )
    plo_code = models.CharField(
        max_length=20, null=True, blank=True, help_text='مثال: "A1"', verbose_name="رمز المخرج"
    )
    pilos_type = models.CharField(
        max_length=40,
        choices=SpecPILOsType.choices,
        default=SpecPILOsType.A,
        verbose_name="المجال المعرفي / المهاري",
    )
    final_version = models.TextField(
        null=True, blank=True, verbose_name="الصياغة النهائية للمخرج"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مواءمة مخرج تعلم البرنامج"
        verbose_name_plural = "مواءمات مخرجات التعلم (PILOs) مع المراجع"

    @property
    def reference_outcomes(self):
        return self.course_id

    @property
    def pilos_text(self):
        return self.final_version or ""

    @property
    def domain_code(self):
        val = (self.pilos_type or "").strip()
        low = val.lower()
        if low in ("a", "knowledge and understanding"):
            return "A"
        if low in ("b", "cognitive/intellectual skills"):
            return "B"
        if low in ("c", "practical and professional skills"):
            return "C"
        if low in ("d", "general and transferable skills"):
            return "D"
        if self.plo_code:
            prefix = self.plo_code.strip()[:1].upper()
            if prefix in ("A", "B", "C", "D"):
                return prefix
        return "A"

    @property
    def domain_name(self):
        names = {
            "A": "المعرفة والفهم (Knowledge & Understanding)",
            "B": "المهارات الذهنية والفكرية (Cognitive/Intellectual Skills)",
            "C": "المهارات المهنية والعملية (Practical & Professional Skills)",
            "D": "المهارات العامة والقابلة للنقل (General & Transferable Skills)",
        }
        return names.get(self.domain_code, self.pilos_type)

    def save(self, *args, **kwargs):
        if self.plo_code:
            prefix = self.plo_code.strip()[:1].upper()
            if prefix in ("A", "B", "C", "D") and (
                not self.pilos_type or self.pilos_type in ("A", "B", "C", "D")
            ):
                self.pilos_type = prefix
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.plo_code or ''}: {(self.final_version or '')[:60]}"


class ObjectivesLinkingMapping(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="derived_objectives",
        verbose_name="وثيقة توصيف البرنامج",
    )
    # رابط تتبع (Traceability FK) يُملأ تلقائياً عند الترحيل المعتمد إلى academic_structure
    program_objective = models.ForeignKey(
        "academic_structure.ProgramObjective",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_linkings",
        verbose_name="هدف البرنامج (إرثي)",
    )
    learning_outcomes_linking_id = models.ManyToManyField(
        LearningOutcomesLinkingMapping,
        blank=True,
        related_name="learning_outcomes_linking_mapping",
        verbose_name="مواءمات المخرجات المرتبطة",
    )

    reference_Objective_id = models.ManyToManyField(
        ReferenceObjective,
        blank=True,
        related_name="reference_objective_mapping",
        verbose_name="الأهداف المرجعية المقابلة",
    )
    objective_code = models.CharField(
        max_length=30, null=True, blank=True, help_text='مثال: "PO1"', verbose_name="رمز الهدف"
    )
    final_objective_version = models.TextField(verbose_name="الصياغة النهائية للهدف")

    class Meta(BaseModel.Meta):
        verbose_name = "مواءمة هدف البرنامج"
        verbose_name_plural = "مواءمات أهداف البرنامج (POs) مع المراجع"

    @property
    def objective_id(self):
        return self.objective_code or f"PO{self.pk or ''}"

    @property
    def objective_text(self):
        return self.final_objective_version or ""

    def __str__(self):
        return f"{self.objective_code or ''}: {self.final_objective_version[:60]}"


class PILOStrategyAlignment(BaseModel):
    """مواءمة مخرج التعلم (PILO) مع استراتيجيات التدريس والتقييم داخل program_specs (القسم 12)."""

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="pilo_strategy_alignments",
        verbose_name="وثيقة توصيف البرنامج",
    )
    # روابط تتبع (Traceability FKs) تُملأ تلقائياً عند الترحيل المعتمد إلى academic_structure
    pilo = models.ForeignKey(
        "academic_structure.ProgramPILOs",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="strategy_alignments",
        verbose_name="مخرج التعلم المعتمد (إرثي)",
    )
    pilo_linking = models.ForeignKey(
        LearningOutcomesLinkingMapping,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="strategy_alignments",
        verbose_name="مخرج التعلم في التوصيف",
    )
    # الاستراتيجيات المعزولة داخل program_specs
    spec_teaching_strategies = models.ManyToManyField(
        SpecTeachingStrategy,
        blank=True,
        related_name="pilo_alignments",
        verbose_name="طرق التدريس (في التوصيف)",
    )
    spec_assessment_strategies = models.ManyToManyField(
        SpecAssessmentStrategy,
        blank=True,
        related_name="pilo_alignments",
        verbose_name="طرق التقييم (في التوصيف)",
    )
    # روابط تتبع (Traceability M2M) تُحدَّث تلقائياً عند الترحيل المعتمد إلى academic_structure
    teaching_strategies = models.ManyToManyField(
        "academic_structure.TeachingStrategy",
        blank=True,
        related_name="pilo_alignments",
        verbose_name="استراتيجيات التدريس (إرثي)",
    )
    assessment_strategies = models.ManyToManyField(
        "academic_structure.AssessmentStrategy",
        blank=True,
        related_name="pilo_alignments",
        verbose_name="استراتيجيات التقييم (إرثي)",
    )

    class Meta(BaseModel.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["program_specification", "pilo"],
                condition=models.Q(pilo__isnull=False),
                name="uniq_app2_spec_pilo_strategy",
            ),
            models.UniqueConstraint(
                fields=["program_specification", "pilo_linking"],
                condition=models.Q(pilo_linking__isnull=False),
                name="uniq_app2_spec_pilo_linking_strategy",
            ),
        ]
        ordering = ["order", "pk"]
        verbose_name = "مواءمة استراتيجيات المخرج"
        verbose_name_plural = "مواءمات المخرجات مع التدريس والتقييم"

    def __str__(self):
        code = (
            self.pilo_linking.plo_code
            if self.pilo_linking_id and self.pilo_linking
            else (self.pilo.plo_code if self.pilo_id and self.pilo else "PILO")
        )
        return f"{self.program_specification} - {code}"


class GraduateSpecification(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.PROTECT,
        related_name="graduate_specification",
        verbose_name="وثيقة توصيف البرنامج",
    )
    # رابط تتبع (Traceability FK) يُملأ تلقائياً عند الترحيل المعتمد إلى academic_structure
    graduate_attribute = models.ForeignKey(
        "academic_structure.GraduateAttribute",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_specifications",
        verbose_name="سمة الخريج (إرثي)",
    )
    learning_outcomes_linking_id = models.ManyToManyField(
        LearningOutcomesLinkingMapping,
        blank=True,
        related_name="learning_outcomes_linking",
        verbose_name="مخرجات التعلم المرتبطة (PILOs)",
    )
    # رابط تتبع (Traceability M2M) يُحدَّث تلقائياً عند الترحيل المعتمد إلى academic_structure
    pilos = models.ManyToManyField(
        "academic_structure.ProgramPILOs",
        blank=True,
        related_name="graduate_specifications",
        verbose_name="مخرجات تعلم البرنامج (إرثي)",
    )

    attribute_code = models.CharField(
        max_length=20, blank=True, default="", verbose_name="رمز السمة (مثال: GA1)"
    )
    title = models.CharField(max_length=150, verbose_name="عنوان مواصفة / سمة الخريج")
    description = models.TextField(null=True, blank=True, verbose_name="الوصف التفصيلي")

    class Meta(BaseModel.Meta):
        verbose_name = "مواصفة وسمة خريج"
        verbose_name_plural = "مواصفات وسمات الخريج ومخرجاتها"

    @property
    def attribute_name(self):
        return self.title

    def __str__(self):
        return f"{self.attribute_code} - {self.title}" if self.attribute_code else f"{self.title}"


# ==============================================================================
# المقررات المرجعية + المجالات العلمية + المقررات الموصّفة وخريطة المنهج (الخطوة 5)
# ==============================================================================


class Course(BaseModel):
    class CourseTypes(models.TextChoices):
        OPTIONAL = "optional", "اختياري"
        MANDATORY = "mandatory", "إجباري"

    reference_program_id = models.ForeignKey(
        ReferenceProgram,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="course_reference_program",
        verbose_name="البرنامج المرجعي",
    )

    course_name = models.CharField(max_length=150, verbose_name="اسم المقرر المرجعي")
    theory_hours = models.PositiveSmallIntegerField(default=0, verbose_name="ساعات نظري")
    practical_hours = models.PositiveSmallIntegerField(default=0, verbose_name="ساعات عملي")
    training_hours = models.PositiveSmallIntegerField(default=0, verbose_name="ساعات تدريب")
    courses_types = models.CharField(
        max_length=20, choices=CourseTypes.choices, verbose_name="تصنيف المقرر"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مقرر برنامج مرجعي"
        verbose_name_plural = "مقررات البرامج المرجعية"

    def __str__(self):
        return f"{self.reference_program_id} - {self.course_name}"


class Domain(BaseModel):
    """المجال العلمي لإصدار وثيقة التوصيف (0–9، حد أقصى 10 مجالات لكل إصدار، و9 مقررات لكل مجال)."""

    DOMAIN_CODE_CHOICES = [(str(i), str(i)) for i in range(10)]

    program_specification = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="spec_domains",
        verbose_name="وثيقة توصيف البرنامج",
    )
    theme_code = models.CharField(
        max_length=10,
        choices=DOMAIN_CODE_CHOICES,
        default="0",
        verbose_name="رقم المجال (0-9)",
    )
    domain_name = models.CharField(max_length=150, verbose_name="اسم المجال العلمي")
    order = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        verbose_name="الترتيب (1-10)",
    )

    class Meta(BaseModel.Meta):
        ordering = ["order", "theme_code", "pk"]
        verbose_name = "مجال علمي (في التوصيف)"
        verbose_name_plural = "المجالات العلمية للبرنامج (في التوصيف)"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["program_specification", "theme_code"],
                condition=models.Q(program_specification__isnull=False),
                name="unique_spec_domain_code",
            )
        ]

    def clean(self):
        super().clean()
        if self.program_specification_id:
            qs = Domain.objects.filter(program_specification_id=self.program_specification_id)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.count() >= 10:
                raise ValidationError(
                    "لا يمكن إضافة أكثر من 10 مجالات علمية لكل إصدار توصيف (من 0 إلى 9 فقط)."
                )

    def __str__(self):
        return f"{self.theme_code} - {self.domain_name}" if self.theme_code else self.domain_name


class CoursesLinking(BaseModel):
    """بطاقة المقرر الدراسي الموصّف والمواءَم مع مقررات الجامعات المرجعية داخل program_specs."""

    CourseType = CourseTypeChoices
    CourseSource = CourseSourceChoices
    CourseNature = CourseNatureChoices
    ElectiveMode = ElectiveModeChoices

    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="derived_courses",
        verbose_name="وثيقة توصيف البرنامج",
    )
    domain_id = models.ForeignKey(
        Domain,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="courses_linking",
        verbose_name="المجال العلمي (اختياري)",
    )
    # روابط تتبع (Traceability FKs) تُملأ تلقائياً عند الترحيل المعتمد إلى academic_structure
    program_course = models.ForeignKey(
        "academic_structure.Course",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_linkings",
        verbose_name="مقرر الخطة (إرثي)",
    )
    program_domain = models.ForeignKey(
        "academic_structure.Domain",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_course_linkings",
        verbose_name="مجال البرنامج (إرثي)",
    )

    course_id = models.ManyToManyField(
        Course,
        blank=True,
        related_name="courses_linking_course",
        verbose_name="المقررات المكافئة في الجامعات المرجعية",
    )
    course_code = models.CharField(
        max_length=40, null=True, blank=True, verbose_name="رمز المقرر"
    )
    final_course_name = models.CharField(
        max_length=150, verbose_name="اسم المقرر المعتمد (بالعربية)"
    )
    english_name = models.CharField(
        max_length=150, blank=True, default="", verbose_name="اسم المقرر بالإنجليزية"
    )
    description = models.TextField(
        blank=True, default="", verbose_name="وصف المقرر المختصر (ملحق 17)"
    )

    course_type = models.CharField(
        max_length=20,
        choices=CourseType.choices,
        default=CourseType.MANDATORY,
        verbose_name="نوع المقرر",
    )
    course_source = models.CharField(
        max_length=20,
        choices=CourseSource.choices,
        default=CourseSource.PROGRAM,
        verbose_name="مصدر المقرر (ملحق 16)",
    )
    course_nature = models.CharField(
        max_length=20,
        choices=CourseNature.choices,
        default=CourseNature.COURSE,
        verbose_name="طبيعة المقرر",
    )
    elective_mode = models.CharField(
        max_length=25,
        choices=ElectiveMode.choices,
        default=ElectiveMode.NOT_ELECTIVE,
        verbose_name="وضع المقرر الاختياري",
    )
    parent_elective_course = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="elective_options",
        verbose_name="المقرر الاختياري الأب في الخطة",
    )

    lecture_hours = models.PositiveSmallIntegerField(
        default=0, verbose_name="ساعات النظري (L)"
    )
    practical_hours = models.PositiveSmallIntegerField(
        default=0, verbose_name="ساعات العملي (P)"
    )
    tutorial_hours = models.PositiveSmallIntegerField(
        default=0, verbose_name="ساعات التمارين (T)"
    )
    training_hours = models.PositiveSmallIntegerField(
        default=0, verbose_name="ساعات التدريب"
    )
    credit_hours = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        blank=True,
        validators=[MinValueValidator(0)],
        verbose_name="الساعات المعتمدة",
    )

    level_number = models.PositiveSmallIntegerField(
        default=1,
        choices=[
            (1, "1 - المستوى الأول"),
            (2, "2 - المستوى الثاني"),
            (3, "3 - المستوى الثالث"),
            (4, "4 - المستوى الرابع"),
            (5, "5 - المستوى الخامس"),
            (6, "6 - المستوى السادس"),
        ],
        verbose_name="المستوى الدراسي",
    )
    semester_number = models.PositiveSmallIntegerField(
        default=1,
        choices=[
            (1, "1 - الفصل الأول"),
            (2, "2 - الفصل الثاني"),
        ],
        verbose_name="الفصل الدراسي",
    )
    order_in_domain = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(9)],
        verbose_name="الترتيب داخل المجال (1-9)",
    )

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

    course_spec_url = models.CharField(
        max_length=500,
        null=True,
        blank=True,
        verbose_name="رابط تحميل توصيف المقرر (ملحق 18)",
    )
    course_spec_file = models.FileField(
        upload_to="course_specs_files/",
        null=True,
        blank=True,
        verbose_name="ملف توصيف المقرر (اختياري لملحق 18)",
    )

    class Meta(BaseModel.Meta):
        ordering = ["level_number", "semester_number", "order", "course_code", "pk"]
        verbose_name = "مقرر دراسي موصّف ومواءَم"
        verbose_name_plural = "المقررات الدراسية الموصّفة ومواءمتها مع المراجع"

    @property
    def arabic_name(self):
        return self.final_course_name

    @property
    def course_name(self):
        return self.english_name or self.final_course_name or self.course_code or ""

    @property
    def domain(self):
        return self.domain_id

    @property
    def is_elective_course(self) -> bool:
        return self.course_type == self.CourseType.ELECTIVE or self.elective_mode in (
            self.ElectiveMode.PLAN_SLOT,
            self.ElectiveMode.ELECTIVE_OPTION,
        )

    @property
    def is_plan_elective_slot(self) -> bool:
        return self.elective_mode == self.ElectiveMode.PLAN_SLOT

    @property
    def is_elective_option(self) -> bool:
        return self.elective_mode == self.ElectiveMode.ELECTIVE_OPTION

    def compute_credit_hours(self) -> Decimal:
        """حساب الساعات المعتمدة تلقائياً: نظري + عملي/2 + تمارين/2 + تدريب/3."""
        return compute_course_credit_hours(
            self.lecture_hours,
            self.practical_hours,
            self.tutorial_hours,
            self.training_hours,
        )

    @property
    def credit_hours_display(self) -> str:
        val = (
            Decimal(str(self.credit_hours))
            if self.credit_hours is not None
            else self.compute_credit_hours()
        )
        return format_credit_hours_display(val)

    @staticmethod
    def sanitize_code_prefix(raw_prefix: str) -> str:
        """تنظيف بادئة رمز المقرر لتقبل حروفاً إنجليزية مرنة (1–6 أحرف كبيرة)."""
        return sanitize_course_prefix(raw_prefix)

    def _default_code_prefix(self) -> str:
        prog_code = ""
        if self.program_specification_id_id and self.program_specification_id:
            prog = getattr(self.program_specification_id, "academic_program_id", None)
            prog_code = getattr(prog, "program_code", "") or ""
        return infer_default_course_prefix(
            self.english_name,
            self.final_course_name,
            fallback_code=prog_code or "IT",
        )

    @property
    def code_prefix(self) -> str:
        """استخراج الحروف الإنجليزية المرنة من رمز المقرر (مثل IT, MAT, MAN, AR, CS)."""
        return extract_course_code_prefix(self.course_code, self._default_code_prefix())

    @property
    def code_numeric_suffix(self) -> str:
        """الجزء الرقمي الثابت المحسوب آلياً: [المستوى][الفصل][المجال أو 0 أو E][الترتيب]."""
        theme = (
            self.domain_id.theme_code
            if (self.domain_id_id and self.domain_id and self.domain_id.theme_code is not None)
            else "0"
        )
        return build_course_numeric_suffix(
            self.level_number,
            self.semester_number,
            theme,
            self.order_in_domain,
            is_plan_elective_slot=self.is_plan_elective_slot,
        )

    def build_course_code(self, prefix: str | None = None) -> str:
        """تركيب رمز المقرر النهائي: [حروف إنجليزية مرنة] + [الجزء الرقمي الثابت]."""
        clean_pref = self.sanitize_code_prefix(prefix) if prefix is not None else ""
        if not clean_pref:
            clean_pref = self.code_prefix
        return f"{clean_pref}{self.code_numeric_suffix}"

    def generate_course_code(self) -> str:
        """توليد رمز المقرر تلقائياً: [حروف إنجليزية مشتقة][المستوى][الفصل][المجال أو 0 أو E][الترتيب]."""
        return f"{self._default_code_prefix()}{self.code_numeric_suffix}"

    def clean(self):
        super().clean()
        if (
            (self.lecture_hours or 0)
            + (self.practical_hours or 0)
            + (self.tutorial_hours or 0)
            + (self.training_hours or 0)
        ) > 0:
            self.credit_hours = self.compute_credit_hours()

        if self.domain_id_id and self.program_specification_id_id:
            if self.domain_id.program_specification_id != self.program_specification_id_id:
                raise ValidationError(
                    {"domain_id": "المجال العلمي يجب أن ينتمي إلى نفس وثيقة التوصيف."}
                )

        if self.pre_request_id:
            if self.pk and self.pre_request_id == self.pk:
                raise ValidationError(
                    {"pre_request": "لا يمكن أن يكون المقرر متطلباً سابقاً لنفسه."}
                )
            if (
                self.program_specification_id_id
                and self.pre_request.program_specification_id_id
                != self.program_specification_id_id
            ):
                raise ValidationError(
                    {"pre_request": "المتطلب السابق يجب أن ينتمي إلى نفس وثيقة التوصيف."}
                )

        if self.course_request_id:
            if self.pk and self.course_request_id == self.pk:
                raise ValidationError(
                    {"course_request": "لا يمكن أن يكون المقرر متطلباً مصاحباً لنفسه."}
                )
            if (
                self.program_specification_id_id
                and self.course_request.program_specification_id_id
                != self.program_specification_id_id
            ):
                raise ValidationError(
                    {"course_request": "المتطلب المصاحب يجب أن ينتمي إلى نفس وثيقة التوصيف."}
                )

        if self.elective_mode == self.ElectiveMode.ELECTIVE_OPTION:
            if not self.parent_elective_course_id:
                raise ValidationError(
                    {
                        "parent_elective_course": "يجب اختيار المقرر الاختياري الأب في الخطة عند تحديد الوضع كأحد خيارات الاختياري."
                    }
                )
            if self.pk and self.parent_elective_course_id == self.pk:
                raise ValidationError(
                    {"parent_elective_course": "لا يمكن ربط المقرر الاختياري بنفسه."}
                )
            if (
                self.program_specification_id_id
                and self.parent_elective_course.program_specification_id_id
                != self.program_specification_id_id
            ):
                raise ValidationError(
                    {
                        "parent_elective_course": "المقرر الاختياري الأب يجب أن ينتمي إلى نفس وثيقة التوصيف."
                    }
                )
            if self.parent_elective_course.elective_mode != self.ElectiveMode.PLAN_SLOT:
                raise ValidationError(
                    {
                        "parent_elective_course": "المقرر الأب يجب أن يكون بوضع (اختياري يظهر في الخطة الدراسية)."
                    }
                )
        else:
            self.parent_elective_course = None

        if (
            self.domain_id_id
            and self.elective_mode != self.ElectiveMode.PLAN_SLOT
            and not getattr(self, "_skip_domain_cap_check", False)
        ):
            qs_dom = CoursesLinking.objects.filter(
                program_specification_id=self.program_specification_id,
                domain_id=self.domain_id_id,
            ).exclude(elective_mode=self.ElectiveMode.PLAN_SLOT)
            if self.pk:
                qs_dom = qs_dom.exclude(pk=self.pk)
            if qs_dom.count() >= 9:
                raise ValidationError(
                    {
                        "domain_id": f"وصل المجال العلمي ({self.domain_id}) للحد الأقصى المسموح به (9 مقررات كحد أقصى لكل مجال)."
                    }
                )

        if self.order_in_domain and (self.order_in_domain < 1 or self.order_in_domain > 9):
            raise ValidationError(
                {"order_in_domain": "الترتيب داخل المجال يجب أن يكون بين 1 و 9 كحد أقصى."}
            )

        opt_errs = validate_elective_slot_credits([self])
        if opt_errs:
            raise ValidationError({"credit_hours": opt_errs[0]})
        prereq_errs = validate_course_prerequisites_graph([self])
        if prereq_errs:
            raise ValidationError(prereq_errs[0])

    def save(self, *args, **kwargs):
        if self.elective_mode != self.ElectiveMode.ELECTIVE_OPTION:
            self.parent_elective_course = None
        if self.elective_mode in (self.ElectiveMode.PLAN_SLOT, self.ElectiveMode.ELECTIVE_OPTION):
            self.course_type = self.CourseType.ELECTIVE

        contact_sum = (
            (self.lecture_hours or 0)
            + (self.practical_hours or 0)
            + (self.tutorial_hours or 0)
            + (self.training_hours or 0)
        )
        if contact_sum > 0:
            self.credit_hours = self.compute_credit_hours()
        elif self.credit_hours is None:
            self.credit_hours = Decimal("0.00")

        if not (self.course_code or "").strip():
            self.course_code = self.generate_course_code()

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.course_code or ''} — {self.final_course_name}".strip(" —")


class MappingPILOsWithCourse(BaseModel):
    class Level(models.TextChoices):
        INTRODUCTORY = "introductory", "I — مبتدئ (Introductory)"
        INTERMEDIATE = "intermediate", "P — وظيفي (Practiced / Functional)"
        ADVANCED = "advanced", "M/A — متقدم (Mastered / Advanced)"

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
        "P": 2,
        "A": 3,
        "M/A": 3,
    }

    learning_outcomes_linking_id = models.ForeignKey(
        LearningOutcomesLinkingMapping,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="mapping_learning_outcomes_linking",
        verbose_name="مخرج التعلم في التوصيف (PILO)",
    )
    courses_linking_id = models.ForeignKey(
        CoursesLinking,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="courses_linking",
        verbose_name="المقرر الدراسي في التوصيف",
    )
    # روابط تتبع (Traceability FKs) تُملأ تلقائياً عند الترحيل المعتمد للتوافق مع course_specs و academic_structure
    course = models.ForeignKey(
        "academic_structure.Course",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pilo_mappings",
        verbose_name="المقرر الدراسي (إرثي)",
    )
    pilo = models.ForeignKey(
        "academic_structure.ProgramPILOs",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="course_mappings",
        verbose_name="مخرج التعلم (إرثي)",
    )

    level = models.CharField(
        max_length=20,
        choices=Level.choices,
        default=Level.INTRODUCTORY,
        verbose_name="مستوى التغطية (I / P / M/A)",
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
        verbose_name = "تسكين مقرر في خريطة المنهج"
        verbose_name_plural = "خريطة المنهج الشاملة (المقررات × PILOs)"

    def __str__(self):
        c_code = (
            self.courses_linking_id.course_code
            if self.courses_linking_id_id and self.courses_linking_id
            else (self.course.course_code if self.course_id and self.course else "")
        )
        p_code = (
            self.learning_outcomes_linking_id.plo_code
            if self.learning_outcomes_linking_id_id and self.learning_outcomes_linking_id
            else (self.pilo.plo_code if self.pilo_id and self.pilo else "")
        )
        return f"{c_code} × {p_code} ({self.get_level_display()})"


# ==============================================================================
# ملاحظات وتقييم المراجع الأكاديمي على أي سجل في التوصيف (GenericForeignKey)
# ==============================================================================


class ReviewerNote(BaseModel):
    """
    كلاس ملاحظات المراجع الأكاديمي على أي سجل داخل وثيقة توصيف البرنامج:
    - يعتمد على Django ContentTypes (GenericForeignKey) لربط الملاحظة بأي كلاس/مودل (content_type)
      وأي سجل بداخله (object_id) في المشروع دون الحاجة لتكرار مفاتيح أجنبية.
    - يتضمن معايير المراجعة الثلاثة: الوضوح، المناسبة، قابلية القياس (القيمة الافتراضية لأول خيار، مع إتاحة null).
    """

    class ClarityChoice(models.TextChoices):
        CLEAR = "clear", "واضح"
        UNCLEAR = "unclear", "غير واضح"

    class AppropriatenessChoice(models.TextChoices):
        APPROPRIATE = "appropriate", "مناسب"
        INAPPROPRIATE = "inappropriate", "غير مناسب"

    class MeasurabilityChoice(models.TextChoices):
        REALISTIC = "realistic", "واقعي"
        UNREALISTIC = "unrealistic", "غير واقعي"

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="reviewer_notes",
        verbose_name="وثيقة توصيف البرنامج",
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="spec_reviewer_notes",
        verbose_name="حساب المراجع",
    )
    reviewer_staff = models.ForeignKey(
        "core.AcademicStaff",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="spec_reviewer_notes",
        verbose_name="المراجع الأكاديمي",
    )

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        verbose_name="المودل / الكلاس",
    )
    object_id = models.PositiveIntegerField(verbose_name="معرّف العنصر")
    content_object = GenericForeignKey("content_type", "object_id")

    clarity = models.CharField(
        max_length=20,
        choices=ClarityChoice.choices,
        default=ClarityChoice.CLEAR,
        null=True,
        blank=True,
        verbose_name="الوضوح",
    )
    appropriateness = models.CharField(
        max_length=20,
        choices=AppropriatenessChoice.choices,
        default=AppropriatenessChoice.APPROPRIATE,
        null=True,
        blank=True,
        verbose_name="المناسبة",
    )
    measurability = models.CharField(
        max_length=20,
        choices=MeasurabilityChoice.choices,
        default=MeasurabilityChoice.REALISTIC,
        null=True,
        blank=True,
        verbose_name="قابلية القياس",
    )
    note_text = models.TextField(blank=True, default="", verbose_name="نص الملاحظة")
    resolution_note = models.TextField(
        blank=True, default="", verbose_name="رد / توضيح الموصّف على المعالجة"
    )

    is_resolved = models.BooleanField(default=False, verbose_name="تمت المعالجة")
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_spec_reviewer_notes",
        verbose_name="عُولجت بواسطة",
    )
    resolved_at = models.DateTimeField(
        null=True, blank=True, verbose_name="تاريخ المعالجة"
    )

    class Meta(BaseModel.Meta):
        ordering = ["-updated", "-pk"]
        verbose_name = "ملاحظة وتقييم مراجع"
        verbose_name_plural = "ملاحظات وتقييمات المراجع على التوصيف"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["program_specification", "content_type", "object_id"],
                name="unique_reviewer_note_per_spec_record",
            )
        ]
        indexes = [  # noqa: RUF012
            models.Index(fields=["program_specification", "content_type", "object_id"]),
        ]

    @property
    def has_negative_criterion(self) -> bool:
        return (
            self.clarity == self.ClarityChoice.UNCLEAR
            or self.appropriateness == self.AppropriatenessChoice.INAPPROPRIATE
            or self.measurability == self.MeasurabilityChoice.UNREALISTIC
        )

    @property
    def negative_criteria_labels(self) -> list[str]:
        labels: list[str] = []
        if self.clarity == self.ClarityChoice.UNCLEAR:
            labels.append("غير واضح")
        if self.appropriateness == self.AppropriatenessChoice.INAPPROPRIATE:
            labels.append("غير مناسب")
        if self.measurability == self.MeasurabilityChoice.UNREALISTIC:
            labels.append("غير واقعي")
        return labels

    @property
    def has_open_issue(self) -> bool:
        """يُعد السجل بحاجة لتعديل إذا حمل معياراً سلبياً أو ملاحظة نصية ولم يُغلق بعد."""
        return (self.has_negative_criterion or bool((self.note_text or "").strip())) and not self.is_resolved

    @property
    def target_key(self) -> tuple[int, int]:
        return (self.content_type_id, self.object_id)

    def __str__(self):
        return (
            f"{self.program_specification} | "
            f"{self.content_type.model}#{self.object_id}"
        )


_REVIEWABLE_MODEL_CLASSES = (
    ProgramSpecification,
    ProjectAssessmentItem,
    Domain,
    SpecTeachingStrategy,
    SpecAssessmentStrategy,
    SpecProgramPolicy,
    SpecGradingScale,
    SpecFacilityRequired,
    SpecProgramAssessment,
    ReferenceProgram,
    ObjectivesLinkingMapping,
    LearningOutcomesLinkingMapping,
    GraduateSpecification,
    CoursesLinking,
)


def cleanup_reviewer_notes_for_instance(
    instance, spec=None, *, actor_user=None, item_label: str = ""
) -> int:
    """
    حذف أي ملاحظات ReviewerNote مرتبطة بسجل محذوف لمنع الملاحظات اليتيمة،
    مع توثيق حذف أي سجل كانت عليه ملاحظة مراجع مفتوحة في WorkflowAuditLog.
    """
    if instance is None or not getattr(instance, "pk", None):
        return 0
    try:
        from core.models import WorkflowAuditLog

        ct = ContentType.objects.get_for_model(instance.__class__)
        qs = ReviewerNote.objects.filter(content_type=ct, object_id=instance.pk)
        if spec is not None:
            qs = qs.filter(program_specification=spec)

        notes = list(qs.select_related("program_specification"))
        if not notes:
            return 0

        if not isinstance(instance, ProgramSpecification):
            actor_staff = getattr(actor_user, "academic_staff", None) if actor_user else None
            resolved_label = (item_label or str(instance) or ct.model)[:150]
            for n in notes:
                if n.has_open_issue or n.has_negative_criterion:
                    target_spec = spec or n.program_specification
                    if target_spec is not None:
                        WorkflowAuditLog.objects.create(
                            document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC,
                            document_id=target_spec.pk,
                            document_title=str(target_spec)[:200],
                            actor=actor_staff,
                            from_status=target_spec.status,
                            to_status=target_spec.status,
                            action_label="حذف بند مرتبط بملاحظة مراجع",
                            notes=(
                                f"تم حذف البند ({resolved_label}) قبل إغلاق ملاحظة المراجع: "
                                f"{(n.note_text or '، '.join(n.negative_criteria_labels))[:300]}"
                            ),
                            created_by=actor_user,
                            updated_by=actor_user,
                        )

        deleted_count, _ = qs.delete()
        return deleted_count
    except Exception:
        return 0


def _on_reviewable_model_deleted(sender, instance, **kwargs):
    cleanup_reviewer_notes_for_instance(instance)


for _reviewable_cls in _REVIEWABLE_MODEL_CLASSES:
    post_delete.connect(
        _on_reviewable_model_deleted,
        sender=_reviewable_cls,
        dispatch_uid=f"aqmas_cleanup_reviewer_notes_{_reviewable_cls._meta.model_name}",
    )
