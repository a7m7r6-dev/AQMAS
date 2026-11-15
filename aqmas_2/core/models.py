from django.conf import settings
from django.db import models


class BaseModel(models.Model):
    """
    Abstract base model inherited by all AQMAS models.
    Provides audit fields: name, order, created, updated, created_by, updated_by.
    """

    name = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="الاسم (Name)",
        help_text="الاسم أو المسمى",
    )

    order = models.PositiveIntegerField(
        default=0,
        blank=True,
        null=True,
        verbose_name="الترتيب (Order)",
        help_text="اتركه فارغاً ليتحدد تلقائياً بالتسلسل",
    )

    created = models.DateTimeField(
        auto_now_add=True,
        verbose_name="تاريخ الإنشاء",
        null=True,
    )

    updated = models.DateTimeField(
        auto_now=True,
        verbose_name="تاريخ آخر تعديل",
        null=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(app_label)s_%(class)s_created",
        verbose_name="أُنشئ بواسطة",
    )

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(app_label)s_%(class)s_updated",
        verbose_name="عُدِّل بواسطة",
    )

    class Meta:
        abstract = True
        ordering = ["order"]

    def save(self, *args, **kwargs):
        # التعبئة التلقائية لحقل الترتيب order إذا تُرك 0 أو فارغاً
        if self.order == 0 or self.order is None:
            max_order = self.__class__.objects.aggregate(models.Max("order"))["order__max"]
            self.order = (max_order or 0) + 1
        super().save(*args, **kwargs)


class ApprovalStatus(models.TextChoices):
    """حالات دورة المراجعة والاعتماد التراتبية ذات الـ 4 محطات لوثائق التوصيف (برنامج / مقرر)."""

    DRAFT = "draft", "مسودة قيد الإعداد (عند الموصّف/الأستاذ)"
    SUBMITTED_TO_HOD = "submitted_hod", "مرفوعة لمراجعة وتأييد رئيس القسم"
    RETURNED_BY_HOD = "returned_hod", "مُعادة من رئيس القسم لاستكمال الملاحظات"
    SUBMITTED_TO_QA_OFFICER = "submitted_qa", "مؤيدة من القسم ومرفوعة لضابط الجودة بالكلية"
    RETURNED_BY_QA_OFFICER = "returned_qa", "مُعادة من ضابط الجودة لتصحيح المواءمة"
    SUBMITTED_TO_QA_DEAN = "submitted_dean", "مدققة فنياً ومرفوعة لعميد مركز الجودة"
    RETURNED_BY_QA_DEAN = "returned_dean", "مُعادة من عميد مركز الجودة"
    UNDER_REVIEW = "under_review", "قيد المراجعة (Under Review)"
    RETURNED = "returned", "مُرجَع للتعديل (Returned)"
    APPROVED = "approved", "معتمدة نهائياً ومُرقّاة (Approved & Locked)"
    ARCHIVED = "archived", "مؤرشفة (Archived)"
    STAFF_PENDING = "staff_pending", "طلب تسجيل: قيد المراجعة والاعتماد"
    STAFF_APPROVED = "staff_approved", "طلب تسجيل: معتمد ومفعّل"
    STAFF_REJECTED = "staff_rejected", "طلب تسجيل: مرفوض للتعديل"


class VersionedDocument(BaseModel):
    """
    Abstract base for versioned, reviewable specification documents
    (ProgramSpecification in app2, CourseSpecification in app3).
    Child models must declare their own per-parent uniqueness constraints
    (version_number unique per parent, and one active version per parent).
    """

    version_number = models.PositiveSmallIntegerField(
        default=1, verbose_name="رقم الإصدار (Version)"
    )
    academic_year = models.CharField(
        max_length=20,
        null=True,
        blank=True,
        verbose_name="العام الجامعي لبدء التطبيق",
        help_text="مثال: 2025/2026",
    )
    status = models.CharField(
        max_length=30,
        choices=ApprovalStatus.choices,
        default=ApprovalStatus.DRAFT,
        verbose_name="حالة الاعتماد (Status)",
    )
    is_active = models.BooleanField(
        default=False,
        verbose_name="الإصدار النشط",
        help_text="يُسمح بإصدار نشط واحد فقط لكل برنامج/مقرر",
    )
    review_notes = models.TextField(
        null=True,
        blank=True,
        verbose_name="ملاحظات المراجعة والاعتماد (Review Notes)",
    )

    class Meta(BaseModel.Meta):
        abstract = True

    @property
    def is_locked(self):
        """الوثيقة المعتمدة أو المؤرشفة أو المرفوعة للمراجعة مقفلة أمام التعديل المباشر."""
        return not self.is_editable_by_author

    @property
    def is_editable_by_author(self):
        """هل يحق لموصّف البرنامج أو أستاذ المقرر التعديل حالياً؟"""
        return self.status in (
            ApprovalStatus.DRAFT,
            ApprovalStatus.RETURNED,
            ApprovalStatus.RETURNED_BY_HOD,
            ApprovalStatus.RETURNED_BY_QA_OFFICER,
            ApprovalStatus.RETURNED_BY_QA_DEAN,
        )

    @property
    def workflow_stage(self):
        """رقم المحطة الحالية في مسار العمل (1..4) أو 5 عند الاعتماد النهائي."""
        if self.status in (
            ApprovalStatus.DRAFT,
            ApprovalStatus.RETURNED,
            ApprovalStatus.RETURNED_BY_HOD,
            ApprovalStatus.RETURNED_BY_QA_OFFICER,
            ApprovalStatus.RETURNED_BY_QA_DEAN,
        ):
            return 1
        if self.status in (ApprovalStatus.SUBMITTED_TO_HOD, ApprovalStatus.UNDER_REVIEW):
            return 2
        if self.status == ApprovalStatus.SUBMITTED_TO_QA_OFFICER:
            return 3
        if self.status == ApprovalStatus.SUBMITTED_TO_QA_DEAN:
            return 4
        if self.status in (ApprovalStatus.APPROVED, ApprovalStatus.ARCHIVED):
            return 5
        return 1



class AcademicStaff(BaseModel):
    """
    الملف التعريفي الموحد لمستخدمي النظام الأكاديميين وأدوارهم الخمسة.
    نطاق الصلاحية:
      - qa_dean: الجامعة كاملة.
      - qa_officer / head_of_department: academic_unit (كلية أو قسم) وما تحتها.
      - program_specifier: assigned_programs.
      - course_instructor: assigned_courses.
    إسناد المقررات (assigned_courses) مستقل عن الدور، فيمكن لرئيس قسم أن يدرّس مقرراً.
    """

    class Role(models.TextChoices):
        QA_DEAN = "qa_dean", "عميد مركز التطوير وضمان الجودة (QA Dean)"
        QA_OFFICER = "qa_officer", "ضابط الجودة / المراجع (QA Officer)"
        HEAD_OF_DEPARTMENT = "head_of_department", "رئيس القسم / منسق البرنامج"
        PROGRAM_SPECIFIER = "program_specifier", "لجنة توصيف البرنامج (Specifier)"
        COURSE_INSTRUCTOR = "course_instructor", "أستاذ / موصّف المقرر (Instructor)"

    class RegistrationStatus(models.TextChoices):
        PENDING = "pending", "قيد المراجعة والاعتماد الأكاديمي"
        APPROVED = "approved", "معتمد ومفعّل"
        REJECTED = "rejected", "مرفوض / بانتظار تصحيح الملاحظات"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="academic_staff",
        verbose_name="حساب المستخدم",
    )
    full_name = models.CharField(max_length=150, verbose_name="الاسم الكامل")
    academic_rank = models.CharField(
        max_length=80, null=True, blank=True, verbose_name="الدرجة العلمية"
    )
    qualification = models.CharField(
        max_length=100, null=True, blank=True, verbose_name="المؤهل العلمي"
    )
    specialization = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="التخصص"
    )
    phone = models.CharField(max_length=20, null=True, blank=True, verbose_name="الهاتف")
    office_location = models.CharField(
        max_length=150, null=True, blank=True, verbose_name="موقع المكتب"
    )
    office_hours = models.CharField(
        max_length=255, null=True, blank=True, verbose_name="الساعات المكتبية (Office Hours)"
    )
    role = models.CharField(
        max_length=30,
        choices=Role.choices,
        default=Role.COURSE_INSTRUCTOR,
        verbose_name="الدور (Role)",
    )
    academic_unit = models.ForeignKey(
        "app1.AcademicUnit",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="staff",
        verbose_name="الوحدة الأكاديمية (نطاق الصلاحية)",
    )
    assigned_programs = models.ManyToManyField(
        "app1.AcademicProgram",
        blank=True,
        related_name="specifiers",
        verbose_name="البرامج المسندة (للموصّف)",
    )
    assigned_courses = models.ManyToManyField(
        "app1.Course",
        blank=True,
        related_name="instructors",
        verbose_name="المقررات المسندة (للأستاذ)",
    )
    registration_status = models.CharField(
        max_length=20,
        choices=RegistrationStatus.choices,
        default=RegistrationStatus.APPROVED,
        verbose_name="حالة التسجيل والاعتماد",
    )
    rejection_notes = models.TextField(
        null=True,
        blank=True,
        verbose_name="ملاحظات سبب الرفض/التعديل",
    )
    approved_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="approved_staff_members",
        verbose_name="المعتمد من قبل",
    )
    approved_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="تاريخ الاعتماد",
    )
    submission_count = models.PositiveSmallIntegerField(
        default=1,
        verbose_name="عدد مرات التقديم",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "عضو أكاديمي"
        verbose_name_plural = "الأعضاء الأكاديميون والأدوار"

    @property
    def is_approved(self):
        return self.registration_status == self.RegistrationStatus.APPROVED

    @property
    def is_pending(self):
        return self.registration_status == self.RegistrationStatus.PENDING

    @property
    def is_rejected(self):
        return self.registration_status == self.RegistrationStatus.REJECTED

    def __str__(self):
        return f"{self.full_name} ({self.get_role_display()})"


class WorkflowAuditLog(BaseModel):
    """
    سجل التدقيق والتتبع الكامل (Audit Trail) لانتقالات الوثائق عبر محطات الاعتماد الأربع:
    [1] إعداد المسودة (الموصّف/الأستاذ) -> [2] رئيس القسم -> [3] ضابط الجودة -> [4] عميد مركز الجودة.
    """

    class DocumentType(models.TextChoices):
        PROGRAM_SPEC = "program_spec", "وثيقة توصيف برنامج أكاديمي"
        COURSE_SPEC = "course_spec", "وثيقة توصيف مقرر دراسي"
        STAFF_REGISTRATION = "staff_reg", "طلب تسجيل كادر أكاديمي"

    document_type = models.CharField(
        max_length=25,
        choices=DocumentType.choices,
        verbose_name="نوع الوثيقة",
    )
    document_id = models.PositiveIntegerField(verbose_name="معرّف الوثيقة")
    document_title = models.CharField(
        max_length=255, verbose_name="عنوان الوثيقة"
    )
    actor = models.ForeignKey(
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="workflow_audit_logs",
        verbose_name="القائم بالإجراء",
    )
    from_status = models.CharField(
        max_length=30,
        choices=ApprovalStatus.choices,
        verbose_name="من الحالة",
    )
    to_status = models.CharField(
        max_length=30,
        choices=ApprovalStatus.choices,
        verbose_name="إلى الحالة",
    )
    action_label = models.CharField(
        max_length=120, verbose_name="نوع القرار / الإجراء"
    )
    notes = models.TextField(
        null=True, blank=True, verbose_name="الملاحظات والتوجيهات"
    )

    class Meta(BaseModel.Meta):
        ordering = ["-created", "-pk"]
        verbose_name = "سجل تتبع سير العمل"
        verbose_name_plural = "سجلات تتبع سير العمل (Audit Trail)"

    def __str__(self):
        return f"{self.document_title}: {self.from_status} -> {self.to_status} ({self.action_label})"


