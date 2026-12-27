from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower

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
from core.models import BaseModel


class AcademicUnit(BaseModel):
    class UnitType1(models.TextChoices):
        ACADEMIC = "academic", "أكاديمي (Academic)"
        ADMINISTRATION = "administration", "إداري (Administration)"

    class UnitType2(models.TextChoices):
        UNIVERSITY = "university", "جامعة (University)"
        FACULTY = "faculty", "كلية (Faculty)"
        DEPARTMENT = "department", "قسم (Department)"
        GENERAL_MANAGEMENT = "generalmanagement", "إدارة عامة (General Management)"
        MANAGEMENT = "management", "إدارة (Management)"

    parent_unit_id = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
        verbose_name="الوحدة الأعلى (Parent Unit)",
    )

    code = models.CharField(
        max_length=20, unique=True, verbose_name="رمز الوحدة (Code)"
    )
    arabic_name = models.CharField(
        max_length=150, verbose_name="الاسم بالعربية"
    )
    english_name = models.CharField(
        max_length=150, verbose_name="الاسم بالإنجليزية"
    )

    vision = models.TextField(
        null=True, blank=True, verbose_name="الرؤية (Vision)"
    )
    mission = models.TextField(
        null=True, blank=True, verbose_name="الرسالة (Mission)"
    )
    values = models.TextField(
        null=True, blank=True, verbose_name="القيم (Values)"
    )

    unit_type_1 = models.CharField(
        max_length=20,
        choices=UnitType1.choices,
        null=True,
        blank=True,
        verbose_name="التصنيف العام (أكاديمي/إداري)",
    )
    unit_type_2 = models.CharField(
        max_length=20,
        choices=UnitType2.choices,
        null=True,
        blank=True,
        verbose_name="المستوى التنظيمي (نوع الوحدة)",
    )
    head_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
        verbose_name="اسم عميد / رئيس الوحدة",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "وحدة أكاديمية / إدارية"
        verbose_name_plural = "الوحدات الأكاديمية والإدارية"

    def clean(self):
        super().clean()
        # 1. منع الحلقات الدائرية في الشجرة التنظيمية
        if self.parent_unit_id_id:
            curr = self.parent_unit_id
            visited: set[int] = set()
            while curr is not None and curr.pk not in visited:
                if self.pk and curr.pk == self.pk:
                    raise ValidationError(
                        {"parent_unit_id": "لا يمكن ربط الوحدة الأكاديمية بنفسها أو بإحدى وحداتها الفرعية."}
                    )
                visited.add(curr.pk)
                curr = curr.parent_unit_id

        # 2. فرض الهرمية الأكاديمية على مستوى الجامعة: جامعة (جذر وحيد) <- كلية <- قسم
        if self.unit_type_2 == self.UnitType2.UNIVERSITY:
            if self.parent_unit_id_id is not None:
                raise ValidationError(
                    {"parent_unit_id": "وحدة الجامعة هي الجذر الأعلى ولا يجوز أن تتبع وحدة أخرى."}
                )
            qs = AcademicUnit.objects.filter(unit_type_2=self.UnitType2.UNIVERSITY)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.exists():
                raise ValidationError(
                    {"unit_type_2": "يوجد جذر جامعة مسجّل مسبقاً؛ يجب أن يكون للنظام جذر جامعة واحد فقط."}
                )
        elif self.unit_type_2 == self.UnitType2.FACULTY:
            if (
                not self.parent_unit_id_id
                or self.parent_unit_id.unit_type_2 != self.UnitType2.UNIVERSITY
            ):
                raise ValidationError(
                    {"parent_unit_id": "الكلية يجب أن تتبع وحدة الجامعة الرئيسية مباشرة."}
                )
        elif self.unit_type_2 == self.UnitType2.DEPARTMENT:
            if (
                not self.parent_unit_id_id
                or self.parent_unit_id.unit_type_2 != self.UnitType2.FACULTY
            ):
                raise ValidationError(
                    {"parent_unit_id": "القسم الأكاديمي يجب أن يتبع كلية (Faculty) في الشجرة التنظيمية."}
                )

    def __str__(self):
        return f"{self.code} - {self.english_name}"

    @property
    def objectives(self):
        """خاصية توافقية للوصول إلى أهداف الوحدة عبر unit.objectives."""
        return self.academic_unit_objective


class AcademicUnitObjective(BaseModel):
    academic_unit_id = models.ForeignKey(
        AcademicUnit,
        on_delete=models.PROTECT,
        related_name="academic_unit_objective",
        verbose_name="الوحدة الأكاديمية",
    )
    objective_code = models.CharField(
        max_length=20, verbose_name="رمز الهدف"
    )
    objective_text = models.TextField(verbose_name="نص الهدف")

    class Meta(BaseModel.Meta):
        verbose_name = "هدف وحدة أكاديمية"
        verbose_name_plural = "أهداف الوحدات الأكاديمية"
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
        AcademicUnit,
        on_delete=models.PROTECT,
        related_name="academic_program",
        verbose_name="القسم / الوحدة الأكاديمية",
    )
    program_code = models.CharField(
        max_length=20, verbose_name="رمز البرنامج"
    )
    program_name = models.CharField(
        max_length=150, verbose_name="اسم البرنامج"
    )
    degree_awarded = models.CharField(
        max_length=150, verbose_name="الدرجة العلمية الممنوحة"
    )

    # محسوبة تلقائياً — لا تُدخَل يدوياً (تُحدَّث عند كل حفظ)
    total_credit_hours = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        editable=False,
        verbose_name="إجمالي الساعات المعتمدة (محسوبة تلقائياً)",
    )

    duration_years = models.PositiveSmallIntegerField(
        default=4, verbose_name="مدة الدراسة (سنوات)"
    )
    passing_grade = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        verbose_name="درجة النجاح الصغرى (%)",
        help_text="الحد الأدنى لنسبة النجاح في مقررات هذا البرنامج (مثال: 50 أو 60)",
    )
    approval_date = models.DateField(
        null=True, blank=True, verbose_name="تاريخ الاعتماد"
    )
    mission = models.TextField(
        null=True, blank=True, verbose_name="رسالة البرنامج"
    )
    introduction = models.TextField(
        blank=True, default="", verbose_name="مقدمة البرنامج"
    )
    admission_qualifications = models.TextField(
        blank=True, default="", verbose_name="شروط القبول والتحويل"
    )
    graduation_requirements = models.TextField(
        blank=True, default="", verbose_name="متطلبات التخرج"
    )
    training_assessment = models.TextField(
        blank=True, default="", verbose_name="آلية تقييم التدريب الميداني"
    )
    study_system = models.CharField(
        max_length=50, blank=True, default="", verbose_name="نظام الدراسة"
    )
    attendance_system = models.CharField(
        max_length=50, blank=True, default="", verbose_name="نظام الحضور"
    )
    language_of_instruction = models.CharField(
        max_length=150, blank=True, default="", verbose_name="لغة التدريس"
    )
    responsible_unit = models.CharField(
        max_length=150, blank=True, default="", verbose_name="الوحدة المسؤولة عن تنفيذ البرنامج"
    )
    place_implementation = models.CharField(
        max_length=255, blank=True, default="", verbose_name="مكان تنفيذ البرنامج"
    )
    participators = models.TextField(
        blank=True, default="", verbose_name="الأقسام والجهات المشاركة في التنفيذ"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "برنامج أكاديمي"
        verbose_name_plural = "البرامج الأكاديمية"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                Lower("program_code"),
                name="unique_program_code_university_ci",
            ),
        ]

    def get_hierarchy_chain(self) -> tuple["AcademicUnit | None", "AcademicUnit | None", "AcademicUnit | None"]:
        """
        إرجاع السلسلة التنظيمية الحقيقية للبرنامج: (القسم، الكلية، الجامعة)
        عبر الصعود في شجرة الوحدات الأكاديمية بغض النظر عن عمق التسلسل.
        """
        from core.context_processors import resolve_active_university

        dept = None
        faculty = None
        university = None
        curr = self.academic_unit_id if self.academic_unit_id_id else None
        visited: set[int] = set()
        while curr is not None and curr.pk not in visited:
            visited.add(curr.pk)
            if curr.unit_type_2 == AcademicUnit.UnitType2.DEPARTMENT and dept is None:
                dept = curr
            elif curr.unit_type_2 == AcademicUnit.UnitType2.FACULTY and faculty is None:
                faculty = curr
            elif curr.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY and university is None:
                university = curr
            curr = curr.parent_unit_id if curr.parent_unit_id_id else None

        if dept is None and self.academic_unit_id_id:
            raw_unit = self.academic_unit_id
            if raw_unit.unit_type_2 not in (
                AcademicUnit.UnitType2.FACULTY,
                AcademicUnit.UnitType2.UNIVERSITY,
            ):
                dept = raw_unit
        if university is None:
            university = resolve_active_university()
        return dept, faculty, university

    def clean(self):
        super().clean()
        if (
            self.academic_unit_id_id
            and self.academic_unit_id.unit_type_2
            and self.academic_unit_id.unit_type_2 != AcademicUnit.UnitType2.DEPARTMENT
        ):
            raise ValidationError(
                {"academic_unit_id": "يجب ربط البرنامج الأكاديمي بقسم أكاديمي (Department) وليس بكلية أو جامعة مباشرة."}
            )
        code_clean = (self.program_code or "").strip()
        if code_clean:
            dup_qs = AcademicProgram.objects.filter(program_code__iexact=code_clean)
            if self.pk:
                dup_qs = dup_qs.exclude(pk=self.pk)
            if dup_qs.exists():
                raise ValidationError(
                    {"program_code": f"رمز البرنامج ({code_clean}) مستخدم مسبقاً في الجامعة؛ يجب أن يكون رمز البرنامج فريداً على مستوى الجامعة."}
                )

    def get_effective_passing_grade(self):
        """إرجاع الحد الأدنى المعتمد للنجاح في البرنامج من حقل البرنامج أو من سلم تقديراته."""
        if self.passing_grade is not None:
            return float(self.passing_grade)
        first_pass = (
            self.grading_scales.filter(is_passing=True)
            .order_by("min_score", "pk")
            .first()
        )
        return float(first_pass.min_score) if first_pass else None

    def evaluate_percentage(self, pct):
        """تقييم نسبة الطالب المئوية استناداً إلى سلم تقديرات ودرجة نجاح هذا البرنامج فقط."""
        pass_threshold = self.get_effective_passing_grade()
        scales = list(self.grading_scales.order_by("-min_score", "-max_score", "pk"))
        matched = None
        for row in scales:
            if float(row.min_score) - 1e-9 <= pct <= float(row.max_score) + 1e-9:
                matched = row
                break
        if matched is None and scales:
            # Handle fractional boundary between adjacent integer bands (e.g. 89.5 between 89 and 90)
            for row in scales:
                if pct + 1e-9 >= float(row.min_score):
                    matched = row
                    break
            if matched is None:
                matched = scales[-1]

        if matched is not None:
            is_passing = matched.is_passing
        elif pass_threshold is not None:
            is_passing = (pct + 1e-9) >= pass_threshold
        else:
            is_passing = None

        return {
            "scale": matched,
            "grade_ar": matched.grade_ar if matched else "",
            "grade_en": matched.grade_en if matched else "",
            "is_passing": is_passing,
            "pass_threshold": pass_threshold,
        }

    def compute_total_credit_hours(self):
        """
        يحسب إجمالي الساعات المعتمدة من الخطة الدراسية النشطة للبرنامج
        (مع احتساب كل مجموعة اختيارية مرة واحدة فقط).
        """
        from academic_structure.services.study_plan_helpers import calculate_study_plan_credit_hours

        try:
            active_plan = (
                self.study_plan.order_by("-is_active", "-pk").first()
            )
            if not active_plan:
                return Decimal("0.00")
            return calculate_study_plan_credit_hours(active_plan)
        except Exception:
            return None

    def save(self, *args, **kwargs):
        # احسب الساعات تلقائياً قبل الحفظ (فقط إذا كان السجل موجوداً)
        if self.pk:
            self.total_credit_hours = self.compute_total_credit_hours()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.program_code} - {self.program_name}"


class ProgramObjective(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="program_objective",
        verbose_name="البرنامج الأكاديمي",
    )
    objective_id = models.CharField(
        max_length=30, verbose_name="رمز الهدف"
    )
    objective_text = models.TextField(verbose_name="نص هدف البرنامج")

    class Meta(BaseModel.Meta):
        verbose_name = "هدف برنامج"
        verbose_name_plural = "أهداف البرامج الأكاديمية"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "objective_id"],
                name="unique_program_objective_code",
            )
        ]

    def __str__(self):
        return f"{self.objective_id} - {self.objective_text}"


class ProgramPILOs(BaseModel):
    """مخرج تعلم واحد للبرنامج (مثل A1) كسجل مستقل."""

    class PILOsType(models.TextChoices):
        A = "A", "A - المعرفة والفهم (Knowledge & Understanding)"
        B = "B", "B - المهارات الذهنية والفكرية (Cognitive/Intellectual Skills)"
        C = "C", "C - المهارات المهنية والعملية (Practical & Professional Skills)"
        D = "D", "D - المهارات العامة والقابلة للنقل (General & Transferable Skills)"

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="program_pilos",
        verbose_name="البرنامج الأكاديمي",
    )

    plo_code = models.CharField(
        max_length=20,
        verbose_name="رمز المخرج",
        help_text="رمز المخرج (مثال: A1, A2, B1...)",
    )
    pilos_type = models.CharField(
        max_length=40,
        choices=PILOsType.choices,
        verbose_name="المجال الأكاديمي (Academic Domain)",
    )
    pilos_text = models.TextField(
        verbose_name="نص مخرج التعلم المقصود (PILOs Statement)"
    )
    objectives = models.ManyToManyField(
        ProgramObjective,
        blank=True,
        related_name="pilos",
        verbose_name="أهداف البرنامج المرتبطة (Program Objectives)",
    )
    teaching_strategies = models.ManyToManyField(
        "TeachingStrategy",
        blank=True,
        related_name="pilos",
        verbose_name="استراتيجيات التدريس المرتبطة",
    )
    assessment_strategies = models.ManyToManyField(
        "AssessmentStrategy",
        blank=True,
        related_name="pilos",
        verbose_name="استراتيجيات التقييم المرتبطة",
    )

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

    @property
    def program_objectives(self):
        """خاصية توافقية لدعم الوصول عبر program_objectives."""
        return self.objectives

    class Meta(BaseModel.Meta):
        verbose_name = "مخرج تعلم برنامج (PILO)"
        verbose_name_plural = "مخرجات تعلم البرامج (PILOs)"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "plo_code"],
                name="unique_program_plo_code",
            )
        ]

    def __str__(self):
        return f"{self.plo_code} - {self.domain_name}"

    def save(self, *args, **kwargs):
        # مواءمة المجال الأكاديمي تلقائياً مع رمز المخرج إذا كان مناسباً
        if self.plo_code:
            prefix = self.plo_code.strip()[:1].upper()
            if prefix in ("A", "B", "C", "D"):
                if not self.pilos_type or self.pilos_type in ("A", "B", "C", "D"):
                    self.pilos_type = prefix
        super().save(*args, **kwargs)


class TeachingStrategy(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="teaching_strategy",
        verbose_name="البرنامج الأكاديمي",
    )

    teaching_strategy_name = models.CharField(
        max_length=150, verbose_name="اسم استراتيجية التدريس"
    )
    teaching_strategy_description = models.TextField(
        null=True, blank=True, verbose_name="وصف الاستراتيجية"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "استراتيجية تدريس"
        verbose_name_plural = "استراتيجيات التدريس والتعلم"

    def __str__(self):
        return f"{self.academic_program_id} - {self.teaching_strategy_name}"


class AssessmentStrategy(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="assessment_strategy",
        verbose_name="البرنامج الأكاديمي",
    )

    assessment_strategy_name = models.CharField(
        max_length=150, verbose_name="اسم استراتيجية التقييم"
    )
    assessment_strategy_description = models.TextField(
        null=True, blank=True, verbose_name="وصف الاستراتيجية"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "استراتيجية تقييم"
        verbose_name_plural = "استراتيجيات التقييم"

    def __str__(self):
        return f"{self.academic_program_id} - {self.assessment_strategy_name}"


class ProgramPolicy(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="program_policy",
        verbose_name="البرنامج الأكاديمي",
    )

    policy_title = models.CharField(
        max_length=150, verbose_name="عنوان السياسة"
    )
    policy_text = models.TextField(verbose_name="نص السياسة والضوابط")

    class Meta(BaseModel.Meta):
        verbose_name = "سياسة برنامج"
        verbose_name_plural = "سياسات ولوائح البرامج"

    def __str__(self):
        return f"{self.academic_program_id} - {self.policy_title}"


class GraduateAttribute(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="graduate_attribute",
        verbose_name="البرنامج الأكاديمي",
    )
    attribute_code = models.CharField(
        max_length=20, verbose_name="رمز السمة"
    )
    attribute_name = models.CharField(
        max_length=150, verbose_name="عنوان سمة المتخرج"
    )
    description = models.TextField(
        null=True, blank=True, verbose_name="الوصف التفصيلي"
    )
    pilos = models.ManyToManyField(
        ProgramPILOs,
        blank=True,
        related_name="graduate_attributes",
        verbose_name="مخرجات التعلم المحققة للسمة (PILOs)",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "سمة متخرج"
        verbose_name_plural = "مواصفات وسمات المتخرج"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "attribute_code"],
                name="unique_graduate_attribute_code",
            )
        ]

    def __str__(self):
        return f"{self.attribute_code} - {self.attribute_name}"


class ProgramAssessment(BaseModel):
    AssessmentType = AssessmentTargetChoices
    SampleType = AssessmentSampleChoices

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="program_assessment",
        verbose_name="البرنامج الأكاديمي",
    )
    assessment_type = models.CharField(
        max_length=150,
        choices=AssessmentType.choices,
        default=AssessmentType.DEAN_AND_PROFESSORS,
        verbose_name="الجهة / الفئة المقيمة",
    )
    instruments_used = models.TextField(
        null=True, blank=True, verbose_name="أدوات التقييم المستخدمة"
    )
    sample = models.CharField(
        max_length=100,
        choices=SampleType.choices,
        default=SampleType.ALL,
        null=True,
        blank=True,
        verbose_name="حجم / نوع العينة",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "تقييم برنامج"
        verbose_name_plural = "خطة تقييم البرامج"

    @property
    def instruments_display(self):
        return self.instruments_used or "—"

    @property
    def assessment_type_ar(self):
        disp = self.get_assessment_type_display() or self.assessment_type or "—"
        return disp.split(" (", 1)[0].strip()

    @property
    def sample_ar(self):
        disp = self.get_sample_display() or self.sample or "—"
        return disp.split(" (", 1)[0].strip()

    def __str__(self):
        return f"{self.academic_program_id} - {self.assessment_type}"


class FacilityRequired(BaseModel):
    FacilityType = FacilityTypeChoices

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="facilities_required",
        verbose_name="البرنامج الأكاديمي",
    )
    facility_name = models.CharField(
        max_length=150, verbose_name="اسم / مواصفات المرفق"
    )
    facility_type = models.CharField(
        max_length=100,
        choices=FacilityType.choices,
        default=FacilityType.CLASSROOM,
        null=True,
        blank=True,
        verbose_name="نوع المرفق",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مرفق وتجهيز"
        verbose_name_plural = "التجهيزات والمرافق المطلوبة"

    def __str__(self):
        return f"{self.facility_type} — {self.facility_name}"


class StudyPlan(BaseModel):
    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="study_plan",
        verbose_name="البرنامج الأكاديمي",
    )

    study_name = models.CharField(
        max_length=150, verbose_name="مسمى الخطة الدراسية"
    )
    start_year = models.PositiveIntegerField(
        default=1, verbose_name="سنة البدء / الإصدار"
    )
    total_credit_hours = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("0.00"),
        blank=True,
        validators=[MinValueValidator(0)],
        verbose_name="إجمالي الساعات المعتمدة",
        help_text="يُحسب تلقائياً من المقررات المسكنة في هذه الخطة (مع احتساب كل مجموعة اختيارية مرة واحدة)",
    )
    course_hours = models.IntegerField(
        null=True, blank=True, verbose_name="إجمالي ساعات الاتصال"
    )

    # The specification version this study plan belongs to (version/status live there).
    program_specification = models.ForeignKey(
        "program_specs.ProgramSpecification",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="study_plans",
        verbose_name="إصدار توصيف البرنامج",
    )
    is_active = models.BooleanField(default=False, verbose_name="الخطة النشطة")

    class Meta(BaseModel.Meta):
        verbose_name = "خطة دراسية"
        verbose_name_plural = "الخطط الدراسية"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "study_name", "start_year"],
                name="unique_study_plan_version",
            ),
            models.UniqueConstraint(
                fields=["academic_program_id"],
                condition=models.Q(is_active=True),
                name="one_active_study_plan_per_program",
            ),
        ]

    def compute_total_credit_hours(self):
        from academic_structure.services.study_plan_helpers import calculate_study_plan_credit_hours

        return calculate_study_plan_credit_hours(self)

    def __str__(self):
        return f"{self.study_name} - {self.start_year}"


class Course(BaseModel):
    CourseType = CourseTypeChoices
    CourseSource = CourseSourceChoices
    CourseNature = CourseNatureChoices
    ElectiveMode = ElectiveModeChoices

    course_code = models.CharField(
        max_length=40, unique=True, blank=True, verbose_name="رمز المقرر"
    )
    arabic_name = models.CharField(
        max_length=150, blank=True, verbose_name="اسم المقرر بالعربية"
    )
    english_name = models.CharField(
        max_length=150, blank=True, verbose_name="اسم المقرر بالإنجليزية"
    )
    description = models.TextField(blank=True, verbose_name="وصف المقرر")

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
        verbose_name="مصدر المقرر",
    )
    course_nature = models.CharField(
        max_length=20,
        choices=CourseNature.choices,
        default=CourseNature.COURSE,
        verbose_name="طبيعة المقرر",
    )
    owning_unit = models.ForeignKey(
        AcademicUnit,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="owned_courses",
        verbose_name="الوحدة الأكاديمية المالكة / المقدمة للمقرر",
        help_text="تُحدّد هل المقرر مشترك على مستوى الجامعة أو الكلية أو مملوك لقسم بعينه.",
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
        limit_choices_to={"elective_mode": "plan_slot"},
        verbose_name="المقرر الاختياري التابع له في الخطة",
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

    @property
    def course_name(self):
        """خاصية توافقية تعيد اسم المقرر بالإنجليزية أو العربية أو الرمز."""
        return self.english_name or self.arabic_name or self.course_code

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

    @property
    def is_elective_course(self) -> bool:
        return self.course_type == "elective" or self.elective_mode in (
            "plan_slot",
            "elective_option",
        )

    @property
    def is_plan_elective_slot(self) -> bool:
        return self.elective_mode == "plan_slot"

    @property
    def is_elective_option(self) -> bool:
        return self.elective_mode == "elective_option"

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
        verbose_name="المستوى الدراسي (Level)",
    )
    semester_number = models.PositiveSmallIntegerField(
        default=1,
        choices=[
            (1, "1 - الفصل الأول (Term 1)"),
            (2, "2 - الفصل الثاني (Term 2)"),
        ],
        verbose_name="الفصل الدراسي / الترم (Term)",
    )
    domain = models.ForeignKey(
        "Domain",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="courses",
        verbose_name="المجال المعرفي (Domain)",
    )
    order_in_domain = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(9)],
        verbose_name="الترتيب داخل المجال (Order)",
        help_text="الرقم التسلسلي للمقرر داخل هذا المجال المعرفي (1-9)",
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

    class Meta(BaseModel.Meta):
        verbose_name = "مقرر دراسي"
        verbose_name_plural = "المقررات الدراسية"

    def clean(self):
        super().clean()
        has_contact_hours = (
            (self.lecture_hours or 0)
            + (self.practical_hours or 0)
            + (self.tutorial_hours or 0)
            + (self.training_hours or 0)
        ) > 0
        if has_contact_hours or self.credit_hours is None:
            self.credit_hours = self.compute_credit_hours()
        if self.elective_mode == self.ElectiveMode.ELECTIVE_OPTION:
            if not self.parent_elective_course:
                raise ValidationError(
                    {
                        "parent_elective_course": "يجب اختيار المقرر الاختياري التابع له في الخطة الدراسية عند تحديد الوضع كأحد خيارات المقرر الاختياري."
                    }
                )
            if self.pk and self.parent_elective_course_id == self.pk:
                raise ValidationError(
                    {
                        "parent_elective_course": "لا يمكن ربط المقرر الاختياري بنفسه."
                    }
                )
            if self.parent_elective_course.elective_mode != self.ElectiveMode.PLAN_SLOT:
                raise ValidationError(
                    {
                        "parent_elective_course": "المقرر المختار يجب أن يكون بوضع (اختياري يظهر في الخطة الدراسية)."
                    }
                )
        else:
            self.parent_elective_course = None

        if self.domain_id and self.elective_mode != self.ElectiveMode.PLAN_SLOT:
            qs_dom = Course.objects.filter(domain_id=self.domain_id).exclude(
                elective_mode=self.ElectiveMode.PLAN_SLOT
            )
            if self.pk:
                qs_dom = qs_dom.exclude(pk=self.pk)
            if qs_dom.count() >= 9:
                raise ValidationError(
                    {
                        "domain": f"وصل المجال المعرفي ({self.domain}) للحد الأقصى المسموح به (9 مقررات كحد أقصى لكل مجال معرفي)."
                    }
                )
        if self.order_in_domain and self.order_in_domain > 9:
            raise ValidationError(
                {
                    "order_in_domain": "الترتيب داخل المجال يجب أن يكون بين 1 و 9 كحد أقصى."
                }
            )
        if self.pre_request_id and self.pk and self.pre_request_id == self.pk:
            raise ValidationError({"pre_request": "لا يمكن أن يكون المقرر متطلباً سابقاً لنفسه."})
        if self.course_request_id and self.pk and self.course_request_id == self.pk:
            raise ValidationError({"course_request": "لا يمكن أن يكون المقرر متطلباً مصاحباً لنفسه."})
        opt_errs = validate_elective_slot_credits([self])
        if opt_errs:
            raise ValidationError({"credit_hours": opt_errs[0]})
        # فحص المتطلبات للجهة المالكة المفردة (المقررات المشتركة بين برامج قد تختلف خططها)
        if not self.owning_unit_id or self.owning_unit.unit_type_2 == AcademicUnit.UnitType2.DEPARTMENT:
            prereq_errs = validate_course_prerequisites_graph([self])
            if prereq_errs:
                raise ValidationError(prereq_errs[0])

    @staticmethod
    def sanitize_code_prefix(raw_prefix: str) -> str:
        return sanitize_course_prefix(raw_prefix)

    def _default_code_prefix(self) -> str:
        return infer_default_course_prefix(self.english_name, self.arabic_name)

    @property
    def code_prefix(self) -> str:
        return extract_course_code_prefix(self.course_code, self._default_code_prefix())

    @property
    def code_numeric_suffix(self) -> str:
        theme = (
            self.domain.theme_code
            if (self.domain and self.domain.theme_code is not None)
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
        clean_pref = self.sanitize_code_prefix(prefix) if prefix is not None else ""
        if not clean_pref:
            clean_pref = self.code_prefix
        return f"{clean_pref}{self.code_numeric_suffix}"

    def generate_course_code(self):
        """
        توليد كود المقرر تلقائياً من الاسم والإحداثيات وفق القاعدة المعتمدة:
        [حروف إنجليزية مشتقة] + [المستوى][الترم][المجال أو 0 أو E][الترتيب داخل المجال]
        مثال: EN1101 / CO1111 / IT41E1
        """
        return f"{self._default_code_prefix()}{self.code_numeric_suffix}"

    def save(self, *args, **kwargs):
        if self.elective_mode != self.ElectiveMode.ELECTIVE_OPTION:
            self.parent_elective_course = None

        has_contact_hours = (
            (self.lecture_hours or 0)
            + (self.practical_hours or 0)
            + (self.tutorial_hours or 0)
            + (self.training_hours or 0)
        ) > 0
        if has_contact_hours or self.credit_hours is None:
            self.credit_hours = self.compute_credit_hours()

        if not self.course_code:
            self.course_code = self.generate_course_code()

        super().save(*args, **kwargs)

        # تحديث المجال (مقصوراً على برنامج المجال فقط لمنع التداخل بين البرامج) وساعات الخطط المرتبطة
        try:
            if self.domain_id and self.domain and self.domain.academic_program_id_id:
                CourseOffering.objects.filter(
                    course=self,
                    study_plan__academic_program_id_id=self.domain.academic_program_id_id,
                ).update(domain=self.domain)
            elif self.domain_id is None:
                prog_count = (
                    CourseOffering.objects.filter(course=self)
                    .values("study_plan__academic_program_id")
                    .distinct()
                    .count()
                )
                if prog_count <= 1:
                    CourseOffering.objects.filter(course=self).update(domain=None)
            for offering in self.course_offering.select_related("study_plan__academic_program_id"):
                offering._refresh_program_credit_hours()
        except Exception:
            pass

    def __str__(self):
        name_display = self.arabic_name or self.english_name or self.course_code
        if self.elective_mode == self.ElectiveMode.ELECTIVE_OPTION:
            return f"{self.course_code} - {name_display} (خيار اختياري)"
        if (
            self.course_type == self.CourseType.ELECTIVE
            and self.elective_mode != self.ElectiveMode.PLAN_SLOT
        ):
            return f"{self.course_code} - {name_display} (اختياري)"
        return f"{self.course_code} - {name_display}"


class AcademicLevel(BaseModel):
    level_code = models.CharField(
        max_length=20, blank=True, verbose_name="رمز المستوى"
    )
    level_number = models.CharField(
        max_length=20, blank=True, verbose_name="رقم المستوى"
    )
    academic_year_name = models.CharField(
        max_length=150, blank=True, verbose_name="السنة الدراسية"
    )
    semester_name = models.CharField(
        max_length=150, blank=True, verbose_name="اسم الفصل الدراسي"
    )
    semester_number = models.CharField(
        max_length=20, blank=True, verbose_name="رقم الفصل"
    )
    total_level_credits = models.CharField(
        max_length=20, blank=True, verbose_name="ساعات المستوى"
    )

    class Meta(BaseModel.Meta):
        ordering = ["level_number", "semester_number", "order"]
        verbose_name = "مستوى دراسي"
        verbose_name_plural = "المستويات والفصول الدراسية"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["level_number", "semester_number"],
                condition=models.Q(level_number__gt="", semester_number__gt=""),
                name="unique_academic_level_semester",
            )
        ]

    def __str__(self):
        if self.academic_year_name or self.semester_name:
            return f"{self.level_code} ({self.level_number}-{self.semester_number})"
        return f"{self.level_code} - {self.level_number}"


class Domain(BaseModel):
    DOMAIN_CODE_CHOICES = [(str(i), str(i)) for i in range(10)]

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="domains",
        verbose_name="البرنامج الأكاديمي",
    )
    theme_code = models.CharField(
        max_length=10,
        choices=DOMAIN_CODE_CHOICES,
        default="0",
        verbose_name="رقم المجال (0-9)",
    )
    domain_name = models.CharField(
        max_length=150, verbose_name="اسم المجال المعرفي"
    )
    order = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
        verbose_name="الترتيب (1-10)",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مجال معرفي"
        verbose_name_plural = "المجالات المعرفية للبرامج"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "theme_code"],
                name="unique_domain_code_per_program",
            ),
        ]

    def clean(self):
        super().clean()
        if self.academic_program_id:
            qs = Domain.objects.filter(academic_program_id=self.academic_program_id)
            if self.pk:
                qs = qs.exclude(pk=self.pk)
            if qs.count() >= 10:
                raise ValidationError(
                    "لا يمكن إضافة أكثر من 10 مجالات معرفية لكل برنامج أكاديمي (من 0 إلى 9 فقط)."
                )

    def __str__(self):
        return f"{self.theme_code} - {self.domain_name}" if self.theme_code else self.domain_name


class CourseOffering(BaseModel):
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="course_offering",
        verbose_name="المقرر الدراسي",
    )
    study_plan = models.ForeignKey(
        StudyPlan,
        on_delete=models.PROTECT,
        related_name="study_plan_offering",
        verbose_name="الخطة الدراسية",
    )
    academic_level = models.ForeignKey(
        AcademicLevel,
        on_delete=models.PROTECT,
        blank=True,
        related_name="academic_level_offering",
        verbose_name="المستوى والفصل الدراسي",
    )
    domain = models.ForeignKey(
        Domain,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="domain_offering",
        verbose_name="المجال المعرفي",
    )

    semester_number = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="رقم الفصل"
    )
    course_type_override = models.CharField(
        max_length=20,
        choices=CourseTypeChoices.choices,
        blank=True,
        default="",
        verbose_name="تخصيص نوع المقرر في هذه الخطة",
    )
    course_source_override = models.CharField(
        max_length=20,
        choices=CourseSourceChoices.choices,
        blank=True,
        default="",
        verbose_name="تخصيص مصدر المقرر في هذه الخطة",
    )

    @property
    def effective_course_type(self) -> str:
        return self.course_type_override or (self.course.course_type if self.course_id else "")

    @property
    def effective_course_source(self) -> str:
        return self.course_source_override or (self.course.course_source if self.course_id else "")

    @property
    def is_elective(self):
        return self.course.is_elective_course if self.course else False

    class Meta(BaseModel.Meta):
        verbose_name = "تسكين مقرر في خطة"
        verbose_name_plural = "تسكين المقررات في الخطط الدراسية"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course", "study_plan"], name="unique_course_in_study_plan"
            )
        ]

    def _refresh_program_credit_hours(self):
        """يُحدِّث إجمالي ساعات الخطة والبرنامج الأب بعد أي تغيير على CourseOffering."""
        try:
            if self.study_plan_id:
                plan_hours = self.study_plan.compute_total_credit_hours()
                StudyPlan.objects.filter(pk=self.study_plan_id).update(
                    total_credit_hours=plan_hours
                )
            program = self.study_plan.academic_program_id
            program.total_credit_hours = program.compute_total_credit_hours()
            AcademicProgram.objects.filter(pk=program.pk).update(
                total_credit_hours=program.total_credit_hours
            )
        except Exception:
            pass

    def save(self, *args, **kwargs):
        if self.course_id:
            if not self.academic_level_id:
                lvl = AcademicLevel.objects.filter(
                    level_number=str(self.course.level_number),
                    semester_number=str(self.course.semester_number),
                ).first()
                if lvl:
                    self.academic_level = lvl
            if not self.domain_id and self.course.domain_id:
                self.domain = self.course.domain
            if self.semester_number is None:
                self.semester_number = self.course.semester_number

        super().save(*args, **kwargs)
        self._refresh_program_credit_hours()

    def delete(self, *args, **kwargs):
        study_plan = self.study_plan
        result = super().delete(*args, **kwargs)
        try:
            plan_hours = study_plan.compute_total_credit_hours()
            StudyPlan.objects.filter(pk=study_plan.pk).update(
                total_credit_hours=plan_hours
            )
            program = study_plan.academic_program_id
            program.total_credit_hours = program.compute_total_credit_hours()
            AcademicProgram.objects.filter(pk=program.pk).update(
                total_credit_hours=program.total_credit_hours
            )
        except Exception:
            pass
        return result


class PromisingJob(BaseModel):
    """
    الوظائف الواعدة والمهن المتوقعة لخريجي البرنامج الأكاديمي.
    تُدخَل من الأدمن وتظهر في وثيقة توصيف البرنامج (PDF) تلقائياً.
    """

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.CASCADE,
        related_name="promising_jobs_list",
        verbose_name="البرنامج الأكاديمي",
    )

    job_title = models.CharField(
        max_length=200,
        verbose_name="مسمى الوظيفة / المهنة",
        help_text="مثال: مطوّر تطبيقات ويب، مهندس شبكات، محلل بيانات ...",
    )
    job_description = models.TextField(
        null=True,
        blank=True,
        verbose_name="وصف الوظيفة (اختياري)",
        help_text="وصف مختصر لطبيعة العمل أو بيئة العمل المتوقعة.",
    )
    job_order = models.PositiveSmallIntegerField(
        default=0,
        verbose_name="ترتيب العرض",
        help_text="رقم أصغر = يظهر أولاً",
    )

    class Meta(BaseModel.Meta):
        ordering = ["job_order", "job_title"]
        verbose_name = "وظيفة واعدة"
        verbose_name_plural = "الوظائف الواعدة للخريجين"

    def __str__(self):
        return f"{self.job_title} ({self.academic_program_id})"


class ProgramGradingScale(BaseModel):
    """سلم التقديرات والنجاح الخاص بكل برنامج أكاديمي على حدة."""

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.CASCADE,
        related_name="grading_scales",
        verbose_name="البرنامج الأكاديمي",
    )
    grade_ar = models.CharField(
        max_length=80,
        verbose_name="التقدير بالعربية",
        help_text="مثال: ممتاز، جيد جداً، راسب",
    )
    grade_en = models.CharField(
        max_length=80,
        blank=True,
        default="",
        verbose_name="التقدير بالإنجليزية",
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
    is_passing = models.BooleanField(
        default=True,
        verbose_name="يُعد نجاحاً (Passing)",
    )

    class Meta(BaseModel.Meta):
        ordering = ["-min_score", "order", "pk"]
        verbose_name = "بند سلم التقديرات"
        verbose_name_plural = "سلالم تقديرات البرامج"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["academic_program_id", "grade_ar"],
                name="unique_grading_grade_ar_per_program",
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
        if self.academic_program_id_id and self.min_score is not None and self.max_score is not None:
            siblings = list(
                ProgramGradingScale.objects.filter(
                    academic_program_id_id=self.academic_program_id_id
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
        return f"{self.academic_program_id.program_code} | {self.grade_ar} ({self.range_display}%)"


class CurriculumMap(BaseModel):
    """خريطة المنهج الرسمية المعتمدة داخل academic_structure (Course × PILO على مستوى الخطة)."""

    class Level(models.TextChoices):
        INTRODUCTORY = "I", "تقديمي (I)"
        PRACTICED = "P", "تطبيقي (P)"
        MASTERED = "M/A", "إتقان وتقييم (M/A)"

    academic_program = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="curriculum_maps",
        verbose_name="البرنامج الأكاديمي",
    )
    study_plan = models.ForeignKey(
        StudyPlan,
        on_delete=models.CASCADE,
        related_name="curriculum_maps",
        verbose_name="الخطة الدراسية",
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.PROTECT,
        related_name="curriculum_maps",
        verbose_name="المقرر الدراسي",
    )
    pilo = models.ForeignKey(
        ProgramPILOs,
        on_delete=models.PROTECT,
        related_name="curriculum_maps",
        verbose_name="مخرج التعلم (PILO)",
    )
    level = models.CharField(
        max_length=10,
        choices=Level.choices,
        default=Level.INTRODUCTORY,
        verbose_name="مستوى التغطية (I / P / M/A)",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "خلية خريطة المنهج المعتمدة"
        verbose_name_plural = "خرائط المناهج المعتمدة"
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["study_plan", "course", "pilo"],
                name="unique_curriculum_map_cell_per_plan",
            )
        ]

    def __str__(self):
        return f"{self.study_plan_id} | {self.course.course_code} × {self.pilo.plo_code} ({self.level})"


class ProgramProjectAssessment(BaseModel):
    """بنود تقييم مشروع التخرج المعتمدة والمرّحلة داخل academic_structure."""

    academic_program = models.ForeignKey(
        AcademicProgram,
        on_delete=models.CASCADE,
        related_name="project_assessments",
        verbose_name="البرنامج الأكاديمي",
    )
    item_title = models.CharField(
        max_length=255, verbose_name="بند تقييم مشروع التخرج"
    )
    marks_distribution = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(100)],
        verbose_name="توزيع الدرجة (%)",
    )
    display_order = models.PositiveSmallIntegerField(
        default=1, verbose_name="ترتيب العرض"
    )

    class Meta(BaseModel.Meta):
        ordering = ["display_order", "pk"]
        verbose_name = "بند تقييم مشروع تخرج (معتمد)"
        verbose_name_plural = "بنود تقييم مشاريع التخرج (المعتمدة)"

    def __str__(self):
        return f"{self.academic_program.program_code} | {self.item_title} ({self.marks_distribution}%)"
