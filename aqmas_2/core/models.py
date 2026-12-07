from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone


class BaseModel(models.Model):
    """
    Abstract base model inherited by all AQMAS models.
    Provides audit fields: name, order, created, updated, created_by, updated_by.
    """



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

    def _get_order_scope_filters(self) -> dict:
        """حصر الترقيم التلقائي لحقل order ضمن السجل الأب المباشر بدلاً من الجدول كاملاً."""
        parent_field_names = (
            "program_specification",
            "program_specification_id",
            "course_specification",
            "course_specification_id",
            "reference_program_id",
            "study_plan",
            "study_plan_id",
            "academic_program_id",
            "academic_unit_id",
        )
        field_map = {
            f.name: f
            for f in self._meta.concrete_fields
            if isinstance(f, models.ForeignKey)
        }
        for fname in parent_field_names:
            f = field_map.get(fname)
            if f is not None:
                val = getattr(self, f.attname, None)
                if val is not None:
                    return {f.attname: val}
        return {}

    def save(self, *args, **kwargs):
        # التعبئة التلقائية لحقل الترتيب order إذا تُرك 0 أو فارغاً
        if self.order == 0 or self.order is None:
            qs = self.__class__.objects.all()
            scope_filters = self._get_order_scope_filters()
            if scope_filters:
                qs = qs.filter(**scope_filters)
            max_order = qs.aggregate(models.Max("order"))["order__max"]
            next_order = (max_order or 0) + 1
            order_field = self._meta.get_field("order")
            for validator in getattr(order_field, "validators", ()):
                limit = getattr(validator, "limit_value", None)
                if (
                    validator.__class__.__name__ == "MaxValueValidator"
                    and isinstance(limit, int)
                ):
                    next_order = min(next_order, limit)
            self.order = next_order
        super().save(*args, **kwargs)


class ApprovalStatus(models.TextChoices):
    """حالات دورة المراجعة والاعتماد التراتبية لوثائق البرامج (الموصّف ➔ المراجع ➔ ضابط الجودة)."""

    DRAFT = "draft", "مسودة قيد الإعداد (عند الموصّف)"
    SUBMITTED_TO_HOD = "submitted_hod", "مرفوعة للمراجع الأكاديمي (Reviewer)"
    RETURNED_BY_HOD = "returned_hod", "مُعادة من المراجع الأكاديمي للتعديل"
    SUBMITTED_TO_QA_OFFICER = "submitted_qa", "مُحالة لضابط الجودة (Quality Officer) للاعتماد"
    RETURNED_BY_QA_OFFICER = "returned_qa", "مُعادة من ضابط الجودة للتصحيح"
    SUBMITTED_TO_QA_DEAN = "submitted_dean", "مُحالة للاعتماد النهائي (ضابط الجودة)"
    RETURNED_BY_QA_DEAN = "returned_dean", "مُعادة للتصحيح والمواءمة"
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
    def is_pending_reviewer(self):
        """هل الوثيقة مرفوعة حالياً للمراجع الأكاديمي؟"""
        return self.status in (
            ApprovalStatus.SUBMITTED_TO_HOD,
            ApprovalStatus.UNDER_REVIEW,
        )

    @property
    def is_pending_qa(self):
        """هل الوثيقة مُحالة حالياً لضابط الجودة / الاعتماد النهائي؟"""
        return self.status in (
            ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
            ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        )

    @property
    def is_returned(self):
        """هل الوثيقة مُعادة للتصحيح من المراجع أو ضابط الجودة؟"""
        return self.status in (
            ApprovalStatus.RETURNED,
            ApprovalStatus.RETURNED_BY_HOD,
            ApprovalStatus.RETURNED_BY_QA_OFFICER,
            ApprovalStatus.RETURNED_BY_QA_DEAN,
        )

    @property
    def is_approved(self):
        """هل الوثيقة معتمدة نهائياً؟"""
        return self.status == ApprovalStatus.APPROVED

    @property
    def is_archived(self):
        """هل الوثيقة مؤرشفة؟"""
        return self.status == ApprovalStatus.ARCHIVED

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
        QA_DEAN = "qa_dean", "المدير الأكاديمي / إدارة النظام والهيكل (Manager)"
        QA_OFFICER = "qa_officer", "ضابط الجودة — المراقبة والاعتماد (Quality Officer)"
        HEAD_OF_DEPARTMENT = "head_of_department", "المراجع الأكاديمي (Reviewer)"
        PROGRAM_SPECIFIER = "program_specifier", "موصّف البرنامج والمقررات (Descriptor)"
        COURSE_INSTRUCTOR = "course_instructor", "أستاذ المقرر (Instructor)"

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
        "academic_structure.AcademicUnit",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="staff",
        verbose_name="الوحدة الأكاديمية (نطاق الصلاحية)",
    )
    assigned_programs = models.ManyToManyField(
        "academic_structure.AcademicProgram",
        blank=True,
        related_name="specifiers",
        verbose_name="البرامج المسندة (للموصّف)",
    )
    assigned_courses = models.ManyToManyField(
        "academic_structure.Course",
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
        SYSTEM_INIT = "system_init", "تهيئة النظام والهوية المؤسسية"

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


class InstitutionProfile(BaseModel):
    """
    المصدر الوحيد للحقيقة (Single Source of Truth) لهوية المؤسسة وإعدادات النظام الرسمية.
    يضبطها المدير / إدارة مركز الجودة مرة واحدة، وتُعمّم على جميع الواجهات والملفات الرسمية.
    """

    singleton_key = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)
    root_university = models.OneToOneField(
        "academic_structure.AcademicUnit",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="institution_profile",
        verbose_name="الوحدة الأكاديمية الجذر (الجامعة)",
    )
    university_code = models.CharField(
        max_length=20, default="UNIV", verbose_name="رمز الجامعة"
    )
    university_name_ar = models.CharField(
        max_length=200, blank=True, default="", verbose_name="اسم الجامعة بالعربية"
    )
    university_name_en = models.CharField(
        max_length=200, blank=True, default="", verbose_name="اسم الجامعة بالإنجليزية"
    )
    qa_center_name_ar = models.CharField(
        max_length=200,
        default="مركز التطوير وضمان الجودة",
        verbose_name="اسم مركز / قسم الجودة بالعربية",
    )
    qa_center_name_en = models.CharField(
        max_length=200,
        blank=True,
        default="Development and Quality Assurance Center",
        verbose_name="اسم مركز الجودة بالإنجليزية",
    )
    qa_dean_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
        verbose_name="اسم عميد مركز التطوير وضمان الجودة",
    )

    # الترويسة الوطنية والإشرافية المطابقة لوثيقة توصيف البرنامج (CAQA)
    country_name_ar = models.CharField(
        max_length=150, default="الجمهورية اليمنية", verbose_name="اسم الدولة بالعربية"
    )
    country_name_en = models.CharField(
        max_length=150, default="Republic of Yemen", verbose_name="اسم الدولة بالإنجليزية"
    )
    ministry_name_ar = models.CharField(
        max_length=200,
        default="وزارة التعليم العالي والبحث العلمي",
        verbose_name="اسم الوزارة بالعربية",
    )
    ministry_name_en = models.CharField(
        max_length=200,
        default="Ministry of Higher Education & Scientific Research",
        verbose_name="اسم الوزارة بالإنجليزية",
    )
    accreditation_council_ar = models.CharField(
        max_length=200,
        default="مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)",
        verbose_name="مجلس الاعتماد بالعربية",
    )
    accreditation_council_en = models.CharField(
        max_length=200,
        default="Council for Accreditation & Quality Assurance",
        verbose_name="مجلس الاعتماد بالإنجليزية",
    )

    university_logo = models.FileField(
        upload_to="institution/",
        validators=[FileExtensionValidator(["png", "jpg", "jpeg"])],
        null=True,
        blank=True,
        verbose_name="الشعار الرسمي للجامعة",
    )
    ministry_logo = models.FileField(
        upload_to="institution/",
        validators=[FileExtensionValidator(["png", "jpg", "jpeg"])],
        null=True,
        blank=True,
        verbose_name="شعار الدولة / الوزارة (اختياري)",
    )
    campus_address = models.CharField(
        max_length=255, blank=True, default="", verbose_name="المقر / العنوان الرسمي"
    )
    email_domain = models.CharField(
        max_length=120,
        blank=True,
        default="",
        verbose_name="نطاق البريد المؤسسي (مثال: univ.edu.ye)",
    )
    website_url = models.URLField(
        blank=True, default="", verbose_name="الموقع الإلكتروني الرسمي"
    )
    official_phone = models.CharField(
        max_length=40, blank=True, default="", verbose_name="رقم التواصل الرسمي"
    )
    active_academic_year = models.CharField(
        max_length=20, blank=True, default="", verbose_name="العام الجامعي الفعّال"
    )
    is_initialized = models.BooleanField(
        default=False, verbose_name="تم اعتماد التهيئة المركزية للنظام"
    )
    initialized_at = models.DateTimeField(
        null=True, blank=True, verbose_name="تاريخ اعتماد التهيئة"
    )
    initialized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="initialized_institutions",
        verbose_name="اعتمده",
    )

    class Meta(BaseModel.Meta):
        verbose_name = "التهيئة المركزية للمؤسسة (SSOT)"
        verbose_name_plural = "التهيئة المركزية للمؤسسة (SSOT)"

    @classmethod
    def get_active(cls):
        try:
            return (
                cls.objects.select_related("root_university")
                .filter(singleton_key=1)
                .first()
                or cls.objects.select_related("root_university").first()
            )
        except Exception:
            return None

    def sync_root_university(self, *, vision=None, mission=None, values=None):
        """مزامنة بيانات الجامعة مع الوحدة الأكاديمية الجذر في app1 بدون تكرار."""
        from academic_structure.models import AcademicUnit

        univ = self.root_university
        if not univ:
            univ = (
                AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY)
                .order_by("order", "pk")
                .first()
            )

        code = (self.university_code or "UNIV").strip()[:20]
        ar_name = (self.university_name_ar or "").strip()
        en_name = (self.university_name_en or ar_name or code).strip()
        if not ar_name:
            return univ

        if univ:
            univ.arabic_name = ar_name
            if en_name:
                univ.english_name = en_name
            if code and not AcademicUnit.objects.exclude(pk=univ.pk).filter(code=code).exists():
                univ.code = code
            univ.unit_type_1 = AcademicUnit.UnitType1.ACADEMIC
            univ.unit_type_2 = AcademicUnit.UnitType2.UNIVERSITY
            if vision is not None:
                univ.vision = vision
            if mission is not None:
                univ.mission = mission
            if values is not None:
                univ.values = values
            univ.save()
        else:
            unique_code = code
            if AcademicUnit.objects.filter(code=unique_code).exists():
                unique_code = f"{code[:15]}-U1"
            univ = AcademicUnit.objects.create(
                code=unique_code,
                arabic_name=ar_name,
                english_name=en_name,
                unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
                unit_type_2=AcademicUnit.UnitType2.UNIVERSITY,
                vision=vision or "",
                mission=mission or "",
                values=values or "",
                created_by=self.updated_by or self.created_by,
                updated_by=self.updated_by or self.created_by,
            )

        if self.root_university_id != univ.pk:
            InstitutionProfile.objects.filter(pk=self.pk).update(root_university=univ)
            self.root_university = univ
        return univ

    def save(self, *args, **kwargs):
        self.singleton_key = 1
        if self.is_initialized and not self.initialized_at:
            self.initialized_at = timezone.now()
        super().save(*args, **kwargs)
        if self.university_name_ar:
            try:
                self.sync_root_university()
            except Exception:
                pass

    def __str__(self):
        return self.university_name_ar or "إعدادات المؤسسة والنظام (SSOT)"


class WorkflowNotification(BaseModel):
    """
    نظام الإشعارات والتنبيهات والملاحظات الفورية بين الفاعلين الأربعة (المدير، الموصّف، المراجع، ضابط الجودة).
    """

    class Category(models.TextChoices):
        SUBMISSION = "submission", "رفع وثيقة للمراجعة"
        ENDORSEMENT = "endorsement", "تأييد وإحالة للاعتماد"
        RETURNED = "returned", "إرجاع للتعديل والتصحيح"
        APPROVED = "approved", "اعتماد نهائي وترقية"
        REOPENED = "reopened", "فتح دورة تحديث"
        NOTE = "note", "ملاحظة وتوجيه مباشر"
        ASSIGNMENT = "assignment", "تسكين وإسناد مهام"
        SYSTEM = "system", "إشعار إداري"

    recipient = models.ForeignKey(
        AcademicStaff,
        on_delete=models.CASCADE,
        related_name="notifications_received",
        verbose_name="المستلم",
    )
    sender = models.ForeignKey(
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="notifications_sent",
        verbose_name="المرسل",
    )
    program_spec = models.ForeignKey(
        "program_specs.ProgramSpecification",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="notifications",
        verbose_name="وثيقة البرنامج المرتبطة",
    )
    category = models.CharField(
        max_length=25,
        choices=Category.choices,
        default=Category.NOTE,
        verbose_name="نوع الإشعار",
    )
    title = models.CharField(max_length=200, verbose_name="عنوان الإشعار")
    message = models.TextField(verbose_name="نص الإشعار / الملاحظة")
    action_url = models.CharField(
        max_length=300, blank=True, default="", verbose_name="رابط الانتقال المباشر"
    )
    is_read = models.BooleanField(default=False, verbose_name="مقروء")
    read_at = models.DateTimeField(null=True, blank=True, verbose_name="وقت القراءة")

    class Meta(BaseModel.Meta):
        ordering = ["-created", "-pk"]
        verbose_name = "إشعار نظام"
        verbose_name_plural = "الإشعارات والتنبيهات"

    def mark_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=["is_read", "read_at"])

    def __str__(self):
        return f"[{self.get_category_display()}] {self.title} -> {self.recipient}"


class ProgramReviewNote(BaseModel):
    """
    ملاحظات المراجعة والمحادثة الرسمية المنظمة حول وثيقة توصيف برنامج أكاديمي (app1 & app2).
    تتيح للموصّف والمراجع وضابط الجودة والمدير تبادل الملاحظات مرتبطة بكل قسم/خطوة من الوثيقة ومتابعة معالجتها.
    """

    class SectionTag(models.TextChoices):
        GENERAL = "general", "عام — الهوية والوثيقة كاملة"
        STEP_1 = "step_1", "خطوة 1: الهوية والأهداف والمرافق والتقييم"
        STEP_2 = "step_2", "خطوة 2: المخرجات (PILOs) والاستراتيجيات وسمات الخريج"
        STEP_3 = "step_3", "خطوة 3: المرجعيات والموائمات المنظمة"
        STEP_4 = "step_4", "خطوة 4: الخطة الدراسية والمقررات وخريطة المنهج"
        STEP_5 = "step_5", "خطوة 5: الملاحق المرجعية (1–19)"
        DECISION = "decision", "قرار مراجعة / اعتماد رسمي"

    program_spec = models.ForeignKey(
        "program_specs.ProgramSpecification",
        on_delete=models.CASCADE,
        related_name="review_thread_notes",
        verbose_name="وثيقة توصيف البرنامج",
    )
    author = models.ForeignKey(
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="authored_review_notes",
        verbose_name="كاتب الملاحظة",
    )
    target_role = models.CharField(
        max_length=30,
        blank=True,
        default="",
        verbose_name="موجّهة إلى دور",
    )
    section = models.CharField(
        max_length=25,
        choices=SectionTag.choices,
        default=SectionTag.GENERAL,
        verbose_name="القسم المرتبط",
    )
    note_text = models.TextField(verbose_name="نص الملاحظة")
    is_resolved = models.BooleanField(default=False, verbose_name="تمت المعالجة")
    resolved_by = models.ForeignKey(
        AcademicStaff,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="resolved_review_notes",
        verbose_name="أُغلقت بواسطة",
    )
    resolved_at = models.DateTimeField(null=True, blank=True, verbose_name="تاريخ المعالجة")

    class Meta(BaseModel.Meta):
        ordering = ["-created", "-pk"]
        verbose_name = "ملاحظة مراجعة برنامج"
        verbose_name_plural = "ملاحظات المراجعة والتواصل على البرامج"

    def __str__(self):
        author_lbl = self.author.full_name if self.author else "النظام"
        return f"{self.program_spec} | {author_lbl} ({self.get_section_display()})"



