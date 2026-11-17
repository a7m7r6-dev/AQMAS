from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import BaseModel


class AcademicUnit(BaseModel):
    class UnitType1(models.TextChoices):
        ACADEMIC = "academic", "Academic"
        ADMINSTRATION = "adminstration", "Administration"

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
    values = models.TextField(null=True, blank=True)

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

    def compute_total_credit_hours(self):
        """يحسب مجموع ساعات جميع المقررات في الخطط الدراسية المرتبطة بهذا البرنامج."""
        from decimal import Decimal
        try:
            result = (
                CourseOffering.objects
                .filter(study_plan__academic_program_id=self)
                .select_related("course")
                .aggregate(total=models.Sum("course__credit_hours"))
            )
            return result["total"] or Decimal("0.00")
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
        AcademicProgram, on_delete=models.PROTECT, related_name="program_objective"
    )
    objective_id = models.CharField(max_length=30)
    objective_text = models.TextField()

    class Meta(BaseModel.Meta):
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
        A = "A", "A - المعرفة والفهم (Knowledge & Understanding) [A1, A2]"
        B = "B", "B - المهارات الذهنية والفكرية (Intellectual Skills) [B1..B4]"
        C = "C", "C - المهارات المهنية والعملية (Professional Skills) [C1..C3]"
        D = "D", "D - المهارات العامة والقابلة للنقل (Transferable Skills) [D1..D2]"
        # التوافق مع التسميات الإنجليزية السابقة:
        LEGACY_A = "knowledge and understanding", "A - المعرفة والفهم (Knowledge & Understanding)"
        LEGACY_B = "cognitive/intellectual skills", "B - المهارات الذهنية والفكرية (Intellectual Skills)"
        LEGACY_C = "practical and professional skills", "C - المهارات المهنية والعملية (Professional Skills)"
        LEGACY_D = "general and transferable skills", "D - المهارات العامة والقابلة للنقل (Transferable Skills)"

    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_pilos"
    )

    plo_code = models.CharField(max_length=20, help_text='رمز المخرج (مثال: A1, A2, B1...)')
    pilos_type = models.CharField(
        max_length=40,
        choices=PILOsType.choices,
        verbose_name="المجال الأكاديمي (Academic Domain)",
    )
    pilos_text = models.TextField(verbose_name="نص مخرج التعلم المقصود (PILOs Statement)")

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

    assessment_strategy_name = models.CharField(max_length=150)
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
    class AssessmentType(models.TextChoices):
        DEAN_AND_PROFESSORS = "Dean and Professors", "Dean and Professors"
        LABOR_MARKET_REPS = "Representatives of the labor market", "Representatives of the labor market"
        GRADUATES = "Graduates", "Graduates"
        LAST_LEVEL_STUDENTS = "Last level Students", "Last level Students"
        QA_CENTER_AND_DEPT = (
            "Quality Assurance Center at the University and IT Department",
            "Quality Assurance Center at the University and IT Department",
        )

    class SampleType(models.TextChoices):
        ALL = "All", "All"
        FIVE = "5", "5"
        THIRTY = "30", "30"
        NOT_SPECIFIED = "—", "—"
        RANDOM_SAMPLE = "Random Sample", "Random Sample"
        REPRESENTATIVE = "Representative Sample", "Representative Sample"

    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="program_assessment"
    )
    assessment_type = models.CharField(
        max_length=150,
        choices=AssessmentType.choices,
        default=AssessmentType.DEAN_AND_PROFESSORS,
    )
    instruments_used = models.TextField(null=True, blank=True)
    sample = models.CharField(
        max_length=100,
        choices=SampleType.choices,
        default=SampleType.ALL,
        null=True,
        blank=True,
    )

    @property
    def instruments_display(self):
        return self.instruments_used or "—"

    def __str__(self):
        return f"{self.academic_program_id} - {self.assessment_type}"


class FacilityRequired(BaseModel):
    class FacilityType(models.TextChoices):
        # ━━━ معامل ━━━
        PROGRAMMING_LAB    = "معمل", "معمل (Lab)"
        NETWORKS_LAB       = "معمل شبكات", "معمل شبكات (Networks Lab)"
        COMPUTING_LAB      = "معمل حاسوب", "معمل حاسوب (Computing Lab)"
        ELECTRONICS_LAB    = "معمل إلكترونيات", "معمل إلكترونيات (Electronics Lab)"
        IOT_LAB            = "معمل إنترنت الأشياء", "معمل إنترنت الأشياء (IoT Lab)"
        SECURITY_LAB       = "معمل أمن معلومات", "معمل أمن معلومات (Security Lab)"
        AI_LAB             = "معمل ذكاء اصطناعي", "معمل ذكاء اصطناعي (AI Lab)"
        # ━━━ قاعات ━━━
        CLASSROOM          = "قاعة دراسية", "قاعة دراسية (Classroom)"
        SMART_CLASSROOM    = "قاعة ذكية", "قاعة ذكية (Smart Classroom)"
        LECTURE_HALL       = "قاعة محاضرات", "قاعة محاضرات (Lecture Hall)"
        SEMINAR_ROOM       = "قاعة ندوات", "قاعة ندوات (Seminar Room)"
        # ━━━ مرافق تعليمية ━━━
        E_LIBRARY          = "مكتبة إلكترونية", "مكتبة إلكترونية (E-Library)"
        LIBRARY            = "مكتبة", "مكتبة (Library)"
        TRAINING_CENTER    = "مركز تدريب", "مركز تدريب (Training Center)"
        SERVER_ROOM        = "غرفة خوادم", "غرفة خوادم (Server Room)"
        MEDIA_CENTER       = "مركز وسائط", "مركز وسائط (Media Center)"
        # ━━━ أخرى ━━━
        OTHER              = "أخرى", "أخرى (Other)"

    academic_program_id = models.ForeignKey(
        AcademicProgram, on_delete=models.PROTECT, related_name="facilities_required"
    )
    facility_name = models.CharField(max_length=150)
    facility_type = models.CharField(
        max_length=100,
        choices=FacilityType.choices,
        default=FacilityType.CLASSROOM,
        null=True,
        blank=True,
    )

    def __str__(self):
        return f"{self.facility_type} — {self.facility_name}"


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

    # The specification version this study plan belongs to (version/status live there).
    program_specification = models.ForeignKey(
        "app2.ProgramSpecification",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="study_plans",
        verbose_name="إصدار توصيف البرنامج",
    )
    is_active = models.BooleanField(default=False, verbose_name="الخطة النشطة")

    class Meta(BaseModel.Meta):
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

    def __str__(self):
        return f"{self.study_name} - {self.start_year}"


class Course(BaseModel):
    class CourseType1(models.TextChoices):
        MANDATORY = "إجباري", "إجباري (Mandatory)"
        OPTIONAL = "اختياري", "اختياري (Elective)"
        UNIV = "متطلب جامعة", "متطلب جامعة"
        FAC = "متطلب كلية", "متطلب كلية"
        PROG = "متطلب برنامج", "متطلب برنامج"
        ELEC1 = "متطلب اختياري (1)", "متطلب اختياري (1)"
        ELEC2 = "متطلب اختياري (2)", "متطلب اختياري (2)"
        # Legacy values for backward compatibility
        LEGACY_OPTIONAL = "optional", "اختياري (Legacy)"
        LEGACY_MANDATORY = "mandatory", "إجباري (Legacy)"

    class CategoryType2(models.TextChoices):
        UNIVERSITY = "متطلبات الجامعة", "متطلبات الجامعة"
        FACULTY = "متطلبات الكلية", "متطلبات الكلية"
        SPECIALTY = "متطلبات التخصص", "متطلبات التخصص"
        TRAINING = "التدريب الميداني", "التدريب الميداني"
        PROJECT = "مشاريع التخرج والبحث", "مشاريع التخرج والبحث"
        DEPARTMENT = "متطلبات القسم", "متطلبات القسم"
        # Legacy values for backward compatibility
        LEGACY_UNIV = "university", "متطلبات الجامعة (Legacy)"
        LEGACY_FAC = "faculty", "متطلبات الكلية (Legacy)"
        LEGACY_SPEC = "specialty", "متطلبات التخصص (Legacy)"
        LEGACY_DEPT = "department", "متطلبات القسم (Legacy)"

    class TermType3(models.TextChoices):
        OPTIONAL = "optional", "Optional"
        TERM_1 = "term1", "Term-1"
        TERM_2 = "term2", "Term-2"

    course_code = models.CharField(max_length=40, unique=True, blank=True)
    course_name = models.CharField(max_length=150, unique=True, blank=True)
    arabic_name = models.CharField(max_length=150, blank=True)
    english_name = models.CharField(max_length=150, blank=True)
    description = models.TextField(blank=True)

    prepared_by = models.CharField(max_length=255, null=True, blank=True)
    approved_by = models.CharField(max_length=255, null=True, blank=True)

    lecture_hours = models.PositiveSmallIntegerField(default=0)
    lab_hours = models.PositiveSmallIntegerField(default=0)
    practical_hours = models.PositiveSmallIntegerField(default=0)
    tutorial_hours = models.PositiveSmallIntegerField(default=0)
    training_hours = models.PositiveSmallIntegerField(default=0)

    credit_hours = models.DecimalField(
        max_digits=5, decimal_places=2, validators=[MinValueValidator(0)]
    )
    passing_score = models.DecimalField(
        max_digits=5, decimal_places=2, default=50, validators=[MinValueValidator(0)]
    )

    course_type_1 = models.CharField(
        max_length=50,
        choices=CourseType1.choices,
        default=CourseType1.MANDATORY,
        verbose_name="نوع / طبيعة المقرر",
    )
    category_type_2 = models.CharField(
        max_length=50,
        choices=CategoryType2.choices,
        blank=True,
        default=CategoryType2.SPECIALTY,
        verbose_name="تصنيف المتطلب الأكاديمي",
    )
    term_type_3 = models.CharField(max_length=20, choices=TermType3.choices)
    is_elective = models.BooleanField(
        default=False,
        verbose_name="مقرر اختياري (Elective)",
    )
    elective_group = models.PositiveSmallIntegerField(
        default=1,
        null=True,
        blank=True,
        choices=[
            (1, "1 - اختياري 1 (Elective 1)"),
            (2, "2 - اختياري 2 (Elective 2)"),
            (3, "3 - اختياري 3 (Elective 3)"),
            (4, "4 - اختياري 4 (Elective 4)"),
        ],
        verbose_name="المجموعة الاختيارية (Elective Group)",
        help_text="تحديد ما إذا كان المقرر يتبع مجموعة اختياري 1 أو اختياري 2...",
    )

    @classmethod
    def get_elective_group_choices(cls):
        """
        قائمة منسدلة ديناميكية لمجموعات المواد الاختيارية توضح المواد المسجلة فعلياً تحت كل خيار:
        اختياري 1 وتحته المواد التي هي اختياري 1 وهكذا.
        """
        choices = []
        try:
            for grp in range(1, 5):
                courses = list(cls.objects.filter(is_elective=True, elective_group=grp).order_by("course_code"))
                if courses:
                    c_names = " | ".join(c.arabic_name or c.english_name or c.course_name for c in courses)
                    label = f"{grp} - اختياري {grp} (المواد المسجلة حالياً: {c_names})"
                else:
                    label = f"{grp} - اختياري {grp} (مجموعة جديدة / لا توجد مواد مضافة بعد)"
                choices.append((grp, label))
        except Exception:
            choices = [
                (1, "1 - اختياري 1"),
                (2, "2 - اختياري 2"),
                (3, "3 - اختياري 3"),
                (4, "4 - اختياري 4"),
            ]
        return choices

    level_number = models.PositiveSmallIntegerField(
        default=1,
        choices=[
            (1, "1 - المستوى الأول"),
            (2, "2 - المستوى الثاني"),
            (3, "3 - المستوى الثالث"),
            (4, "4 - المستوى الرابع"),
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

    def generate_course_code(self):
        """
        توليد كود المقرر تلقائياً وفق القاعدة المعتمدة:
        [أول حرفين من اسم المقرر] + [المستوى] + [الترم] + [المجال] + [الترتيب داخل المجال]
        مثال: EN1101
        """
        src = (self.english_name or self.course_name or "").strip()
        clean_letters = [c.upper() for c in src if c.isascii() and c.isalpha()]
        if len(clean_letters) >= 2:
            prefix = "".join(clean_letters[:2])
        elif len(clean_letters) == 1:
            prefix = clean_letters[0] + "X"
        else:
            ar = (self.arabic_name or "").strip()
            if "إنجليز" in ar or "انجليز" in ar:
                prefix = "EN"
            elif "عرب" in ar:
                prefix = "AR"
            elif "رياض" in ar:
                prefix = "MA"
            elif "إسلام" in ar or "اسلام" in ar:
                prefix = "IS"
            elif "إدار" in ar or "ادار" in ar:
                prefix = "MA"
            elif "حاسوب" in ar:
                prefix = "CS"
            elif "شبك" in ar or "برمج" in ar or "تكنولوج" in ar:
                prefix = "IT"
            else:
                prefix = "IT"

        lvl = str(self.level_number or 1)
        term = str(self.semester_number or 1)
        dom = str(self.domain.theme_code) if (self.domain and self.domain.theme_code is not None) else "0"
        if getattr(self, "is_elective", False):
            dom = "E"
        ord_num = str(self.order_in_domain or 1)
        return f"{prefix}{lvl}{term}{dom}{ord_num}"

    def save(self, *args, **kwargs):
        if not self.course_code:
            self.course_code = self.generate_course_code()
        if not self.term_type_3:
            self.term_type_3 = "term1" if self.semester_number == 1 else "term2"
        super().save(*args, **kwargs)

    def __str__(self):
        name_display = self.arabic_name or self.english_name or self.course_name
        if getattr(self, "is_elective", False):
            grp = getattr(self, "elective_group", 1) or 1
            return f"{self.course_code} - {name_display} (اختياري {grp})"
        return f"{self.course_code} - {name_display}"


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
    DOMAIN_CODE_CHOICES = [(str(i), str(i)) for i in range(10)]

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="domains",
    )
    theme_code = models.CharField(
        max_length=10,
        choices=DOMAIN_CODE_CHOICES,
        default="0",
    )
    domain_name = models.CharField(max_length=150)
    order = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )

    class Meta(BaseModel.Meta):
        constraints = [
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
                raise ValidationError("لا يمكن إضافة أكثر من 10 مجالات معرفية لكل برنامج أكاديمي (من 0 إلى 9 فقط).")

    def __str__(self):
        return f"{self.theme_code} - {self.domain_name}" if self.theme_code else self.domain_name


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

    @property
    def is_elective(self):
        return self.course.is_elective if self.course else False

    class Meta(BaseModel.Meta):
        constraints = [  # noqa: RUF012
            models.UniqueConstraint(
                fields=["course", "study_plan"], name="unique_course_in_study_plan"
            )
        ]

    def _refresh_program_credit_hours(self):
        """يُحدِّث إجمالي ساعات البرنامج الأب بعد أي تغيير على CourseOffering."""
        try:
            program = self.study_plan.academic_program_id
            program.total_credit_hours = program.compute_total_credit_hours()
            AcademicProgram.objects.filter(pk=program.pk).update(
                total_credit_hours=program.total_credit_hours
            )
        except Exception:
            pass

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self._refresh_program_credit_hours()

    def delete(self, *args, **kwargs):
        study_plan = self.study_plan  # احفظ المرجع قبل الحذف
        result = super().delete(*args, **kwargs)
        try:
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
        verbose_name = "Promising Job"
        verbose_name_plural = "Promising Jobs"

    def __str__(self):
        return f"{self.job_title} ({self.academic_program_id})"

