from django.db import models

from academic_structure.models import AcademicProgram, ProgramPILOs
from core.models import BaseModel, VersionedDocument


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
        BLUCK = "bluck", "نظام الوحدات / الكتل"

    class AttendanceSystems(models.TextChoices):
        COMPLUSORY = "complusory", "حضور إلزامي (انتظام)"
        OPTIONAL = "optional", "اختياري / منتسب"

    academic_program_id = models.ForeignKey(
        AcademicProgram,
        on_delete=models.PROTECT,
        related_name="program_specification",
        verbose_name="البرنامج الأكاديمي",
    )

    degree_type = models.CharField(
        max_length=20, choices=DegreeTypes.choices, verbose_name="الدرجة العلمية الممنوحة"
    )
    program_type = models.CharField(
        max_length=60,
        default="Single / Independent",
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


class ReferenceProgram(BaseModel):
    class DegreeTypes(models.TextChoices):
        DIPLOMA = "diploma", "دبلوم"
        BACHELORS_DEGREE = "bachelor's degree", "بكالوريوس"
        HIGHER_DIPLOMA = "higher diploma", "دبلوم عالٍ"
        MASTERS = "master's", "ماجستير"
        DOCTORATE = "doctorate", "دكتوراه"

    class ReferenceTypes(models.TextChoices):
        PROGRAMS = "programs", "برامج مقارنة (جامعات)"
        NARS = "nars", "المعايير الوطنية المرجعية (NARS)"
        BODIES = "bodies", "الهيئات والمعايير الدولية (ABET / ACM-IEEE)"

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
        choices=ProgramPILOs.PILOsType.choices,
        default=ProgramPILOs.PILOsType.A,
        verbose_name="مجال المخرج",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مخرج تعلم مرجعي"
        verbose_name_plural = "مخرجات التعلم المرجعية"

    def __str__(self):
        code = self.outcome_code or self.get_pilos_type_display()
        snippet = (self.outcome_text or "")[:45]
        return f"{self.reference_program_id} — [{code}] {snippet}"


class LearningOutcomesLinkingMapping(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="derived_pilos",
        verbose_name="وثيقة توصيف البرنامج",
    )
    program_pilo = models.ForeignKey(
        "academic_structure.ProgramPILOs",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_linkings",
        verbose_name="مخرج التعلم في البرنامج",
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
        choices=ProgramPILOs.PILOsType.choices,
        default=ProgramPILOs.PILOsType.A,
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
    program_objective = models.ForeignKey(
        "academic_structure.ProgramObjective",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_linkings",
        verbose_name="هدف البرنامج",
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

    def __str__(self):
        return f"{self.objective_code or ''}: {self.final_objective_version[:60]}"


class PILOStrategyAlignment(BaseModel):
    """مواءمة مخرج التعلم (PILO) مع استراتيجيات التدريس والتقييم (القسم 12 في الوثيقة)."""

    program_specification = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.CASCADE,
        related_name="pilo_strategy_alignments",
        verbose_name="وثيقة توصيف البرنامج",
    )
    pilo = models.ForeignKey(
        "academic_structure.ProgramPILOs",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="strategy_alignments",
        verbose_name="مخرج التعلم المعتمد",
    )
    pilo_linking = models.ForeignKey(
        LearningOutcomesLinkingMapping,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="strategy_alignments",
        verbose_name="مواءمة مخرج التعلم في التوصيف",
    )
    teaching_strategies = models.ManyToManyField(
        "academic_structure.TeachingStrategy",
        blank=True,
        related_name="pilo_alignments",
        verbose_name="استراتيجيات التدريس",
    )
    assessment_strategies = models.ManyToManyField(
        "academic_structure.AssessmentStrategy",
        blank=True,
        related_name="pilo_alignments",
        verbose_name="استراتيجيات التقييم",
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
            self.pilo.plo_code
            if self.pilo_id and self.pilo
            else (self.pilo_linking.plo_code if self.pilo_linking_id and self.pilo_linking else "PILO")
        )
        return f"{self.program_specification} - {code}"


class GraduateSpecification(BaseModel):
    program_specification_id = models.ForeignKey(
        ProgramSpecification,
        on_delete=models.PROTECT,
        related_name="graduate_specification",
        verbose_name="وثيقة توصيف البرنامج",
    )
    graduate_attribute = models.ForeignKey(
        "academic_structure.GraduateAttribute",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_specifications",
        verbose_name="سمة الخريج في البرنامج",
    )
    learning_outcomes_linking_id = models.ManyToManyField(
        LearningOutcomesLinkingMapping,
        blank=True,
        related_name="learning_outcomes_linking",
        verbose_name="مواءمات المخرجات المشتقة",
    )
    pilos = models.ManyToManyField(
        "academic_structure.ProgramPILOs",
        blank=True,
        related_name="graduate_specifications",
        verbose_name="مخرجات تعلم البرنامج المرتبطة",
    )

    title = models.CharField(max_length=150, verbose_name="عنوان مواصفة / سمة الخريج")
    description = models.TextField(null=True, blank=True, verbose_name="الوصف التفصيلي")

    class Meta(BaseModel.Meta):
        verbose_name = "مواصفة وسمة خريج"
        verbose_name_plural = "مواصفات وسمات الخريج ومخرجاتها"

    def __str__(self):
        return f"{self.title}"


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
    domain_name = models.CharField(max_length=150, verbose_name="اسم المجال المعرفي المرجعي")

    class Meta(BaseModel.Meta):
        verbose_name = "مجال معرفي مرجعي"
        verbose_name_plural = "مجالات المعرفة المرجعية"

    def __str__(self):
        return self.domain_name


class CoursesLinking(BaseModel):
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
        on_delete=models.PROTECT,
        related_name="courses_linking",
        verbose_name="المجال المعرفي المرجعي",
    )
    program_course = models.ForeignKey(
        "academic_structure.Course",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_linkings",
        verbose_name="مقرر الخطة الدراسية",
    )
    program_domain = models.ForeignKey(
        "academic_structure.Domain",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="app2_course_linkings",
        verbose_name="مجال المعرفة في البرنامج",
    )

    course_id = models.ManyToManyField(
        Course,
        blank=True,
        related_name="courses_linking_course",
        verbose_name="المقررات المكافئة في المراجع",
    )
    course_code = models.CharField(
        max_length=40, null=True, blank=True, verbose_name="رمز المقرر"
    )
    final_course_name = models.CharField(
        max_length=150, verbose_name="اسم المقرر المعتمد"
    )

    class Meta(BaseModel.Meta):
        verbose_name = "مواءمة مقرر دراسي"
        verbose_name_plural = "مواءمات المقررات الدراسية مع المراجع"

    def __str__(self):
        return f"{self.course_code or ''} — {self.final_course_name}".strip(" —")


class MappingPILOsWithCourse(BaseModel):
    class Level(models.TextChoices):
        INTRODUCTORY = "introductory", "I — تمهيدي (Introductory)"
        INTERMEDIATE = "intermediate", "M — متوسط (Intermediate)"
        ADVANCED = "advanced", "A — متقدم (Advanced)"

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
        "A": 3,
        "P": 2,
    }

    learning_outcomes_linking_id = models.ForeignKey(
        LearningOutcomesLinkingMapping,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mapping_learning_outcomes_linking",
        verbose_name="مواءمة المخرج المرجعي",
    )
    courses_linking_id = models.ForeignKey(
        CoursesLinking,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="courses_linking",
        verbose_name="مواءمة المقرر المرجعي",
    )
    course = models.ForeignKey(
        "academic_structure.Course",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pilo_mappings",
        verbose_name="المقرر الدراسي",
    )
    pilo = models.ForeignKey(
        "academic_structure.ProgramPILOs",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="course_mappings",
        verbose_name="مخرج التعلم للبرنامج",
    )

    level = models.CharField(
        max_length=20,
        choices=Level.choices,
        default=Level.INTRODUCTORY,
        verbose_name="مستوى التغطية (I / M / A)",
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
        c_code = self.course.course_code if self.course else (self.courses_linking_id.course_code if self.courses_linking_id else "")
        p_code = self.pilo.plo_code if self.pilo else (self.learning_outcomes_linking_id.plo_code if self.learning_outcomes_linking_id else "")
        return f"{c_code} × {p_code} ({self.get_level_display()})"
