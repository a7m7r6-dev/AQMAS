from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.html import format_html

from assessments.models import (
    AcademicTerm,
    AcademicYear,
    CourseTeachingAssignment,
    ExamModel,
    ExamStudent,
    Question,
    QuestionEstimation,
    StudentQuestionMark,
)
from assessments.services import (
    generate_exam_specification,
    sync_exam_questions_from_estimations,
)
from core.admin import BaseModelAdmin
from core.models import ApprovalStatus
from core.services import validate_assessment
from course_specs.models import CourseSpecification


class ExamModelAdminForm(forms.ModelForm):
    class Meta:
        model = ExamModel
        exclude = ("created_by", "updated_by")

    def clean(self):
        cleaned = super().clean()
        method = cleaned.get("assessment_method")
        topics = cleaned.get("included_topics")
        if method:
            is_approved = CourseSpecification.objects.filter(
                course_id=method.course_id,
                status=ApprovalStatus.APPROVED,
            ).exists()
            if not is_approved:
                raise ValidationError(
                    {
                        "assessment_method": (
                            f"لا يُسمح بإنشاء نموذج اختبار للمقرر ({method.course_id.course_code}) "
                            "قبل اعتماد توصيف المقرر في APP3."
                        )
                    }
                )
        if method and topics:
            invalid_topics = [
                t for t in topics if t.course_id_id != method.course_id_id
            ]
            if invalid_topics:
                raise ValidationError(
                    {
                        "included_topics": (
                            f"جميع المواضيع الداخلة في التقييم يجب أن تتبع المقرر "
                            f"({method.course_id.course_code}) المرتبط بطريقة التقييم المختارة."
                        )
                    }
                )
        return cleaned


class QuestionEstimationInline(admin.TabularInline):
    model = QuestionEstimation
    extra = 0
    can_delete = False
    fields = ("topic", "course_outcome", "questions_count", "marks")
    readonly_fields = ("topic", "course_outcome", "questions_count", "marks")
    verbose_name = "خلية تقدير"
    verbose_name_plural = "جدول تقدير عدد ودرجة الأسئلة (يُعبّأ آلياً من المعطيات)"

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(AcademicYear)
class AcademicYearAdmin(BaseModelAdmin):
    list_display = ("year_title", "order")
    search_fields = ("year_title",)


@admin.register(AcademicTerm)
class AcademicTermAdmin(BaseModelAdmin):
    list_display = ("term_code", "term_name", "term_type", "order")
    list_filter = ("term_type",)
    search_fields = ("term_code", "term_name", "term_type")


@admin.register(ExamModel)
class ExamModelAdmin(BaseModelAdmin):
    form = ExamModelAdminForm
    inlines = [QuestionEstimationInline]
    list_display = (
        "exam_title_display",
        "course_display",
        "assessment_method",
        "professor",
        "academic_year",
        "academic_term",
        "total_marks",
        "number_of_questions",
        "estimations_count_display",
        "spec_sheet_buttons",
    )
    list_filter = (
        "academic_year",
        "academic_term",
        "assessment_method__course_id",
        "professor",
    )
    search_fields = (
        "exam_title",
        "assessment_method__assessment_method_name",
        "assessment_method__course_id__course_code",
        "assessment_method__course_id__arabic_name",
        "professor__full_name",
    )
    readonly_fields = ("total_marks",)
    filter_horizontal = ("included_topics",)
    actions = ("action_generate_spec_table", "action_validate_exam_model")

    fieldsets = (
        (
            "البيانات المرجعية لنموذج الاختبار (48 ✓)",
            {
                "fields": (
                    "assessment_method",
                    "exam_title",
                    "professor",
                    "academic_year",
                    "academic_term",
                )
            },
        ),
        (
            "المعايير والأوزان الآلية",
            {
                "fields": (
                    "total_marks",
                    "number_of_questions",
                    "included_topics",
                ),
                "description": (
                    "تُنسخ إجمالي الدرجة تلقائياً من درجة طريقة التقييم في توصيف المقرر (APP3). "
                    "وعند حفظ النموذج أو الضغط على زر الاحتساب، يتم توليد جدول «تقدير عدد ودرجة الأسئلة» آلياً."
                ),
            },
        ),
    )

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name in ("assessment_method", "professor", "included_topics") and formfield:
            widget = formfield.widget
            for attr in ("can_add_related", "can_change_related", "can_delete_related", "can_view_related"):
                if hasattr(widget, attr):
                    setattr(widget, attr, False)
        return formfield

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "assessment_method":
            kwargs["queryset"] = (
                db_field.remote_field.model.objects.filter(
                    course_id__course_specifications__status=ApprovalStatus.APPROVED,
                    course_id__course_specifications__is_active=True,
                )
                .select_related("course_id")
                .distinct()
                .order_by("course_id__course_code", "week_due", "pk")
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if db_field.name == "included_topics":
            obj_id = request.resolver_match.kwargs.get("object_id") if request.resolver_match else None
            if obj_id:
                exam = ExamModel.objects.filter(pk=obj_id).select_related("assessment_method").first()
                if exam and exam.assessment_method_id:
                    field.queryset = field.queryset.filter(
                        course_id=exam.assessment_method.course_id
                    ).order_by("topic_order")
            else:
                field.queryset = field.queryset.select_related("course_id").order_by(
                    "course_id__course_code", "topic_order"
                )
        return field

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        obj = form.instance
        if obj.included_topics.exists():
            if obj.is_structure_locked:
                self.message_user(
                    request,
                    "تم تخطي إعادة احتساب جدول المواصفات لأن النموذج مقفل لوجود درجات طلبة مرصودة.",
                    level=messages.WARNING,
                )
                return
            res = generate_exam_specification(obj)
            if res["ok"]:
                if obj.questions.exists() and not obj.has_student_marks:
                    sync_exam_questions_from_estimations(obj)
                self.message_user(
                    request,
                    f"تم احتساب جدول «تقدير عدد ودرجة الأسئلة» آلياً ({res['created_count']} خلية) "
                    f"بإجمالي {res['total_questions']} سؤال و{res['total_marks']} درجة.",
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(
                    request,
                    "تنبيه أثناء احتساب جدول المواصفات: " + " ؛ ".join(res["errors"]),
                    level=messages.WARNING,
                )

    @admin.display(description="نموذج الاختبار")
    def exam_title_display(self, obj):
        return obj.exam_title or str(obj)

    @admin.display(description="المقرر")
    def course_display(self, obj):
        return obj.course.course_code if obj.course else "—"

    @admin.display(description="خلايا التقدير")
    def estimations_count_display(self, obj):
        return obj.estimations.count()

    @admin.display(description="ورقة المواصفات والاحتساب")
    def spec_sheet_buttons(self, obj):
        calc_url = reverse("assessments:recalculate_exam_spec", args=[obj.pk])
        sheet_url = reverse("assessments:exam_spec_sheet", args=[obj.pk])
        if obj.is_structure_locked:
            return format_html(
                '<a class="button" href="{}" target="_blank">ورقة المواصفات</a>',
                sheet_url,
            )
        return format_html(
            '<button type="submit" class="button" formaction="{}" formmethod="post" '
            'title="احتساب الجدول آلياً بضغطة زر">احسب المواصفات</button> '
            '<a class="button" href="{}" target="_blank">ورقة المواصفات</a>',
            calc_url,
            sheet_url,
        )

    @admin.action(description="1. احتساب وتعبئة جدول تقدير عدد ودرجة الأسئلة آلياً")
    def action_generate_spec_table(self, request, queryset):
        for exam in queryset:
            if exam.is_structure_locked:
                self.message_user(
                    request,
                    f"[{exam}]: تم التخطي لأن النموذج مقفل لوجود درجات طلبة مرصودة.",
                    level=messages.WARNING,
                )
                continue
            res = generate_exam_specification(exam)
            if res["ok"]:
                if exam.questions.exists() and not exam.has_student_marks:
                    sync_exam_questions_from_estimations(exam)
                self.message_user(
                    request,
                    f"[{exam}]: تم احتساب {res['created_count']} خلية بنجاح.",
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(
                    request,
                    f"[{exam}]: " + " ؛ ".join(res["errors"]),
                    level=messages.WARNING,
                )

    @admin.action(description="2. فحص اكتمال متطلبات نموذج الاختبار (Validation Check)")
    def action_validate_exam_model(self, request, queryset):
        for exam in queryset:
            errors = validate_assessment(exam)
            if not errors:
                self.message_user(
                    request,
                    f"[{exam}]: نموذج الاختبار مستوفٍ لكافة المتطلبات.",
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(
                    request,
                    f"[{exam}]: توجد ({len(errors)}) ملاحظات: {' ؛ '.join(errors)}",
                    level=messages.WARNING,
                )


@admin.register(QuestionEstimation)
class QuestionEstimationAdmin(BaseModelAdmin):
    list_display = (
        "exam_model",
        "topic",
        "course_outcome",
        "questions_count",
        "marks",
    )
    list_filter = (
        "exam_model",
        "course_outcome__cilo_domain",
        "course_outcome",
    )
    search_fields = (
        "exam_model__exam_title",
        "topic__topic_units",
        "course_outcome__learning_outcome_code",
    )
    readonly_fields = (
        "exam_model",
        "topic",
        "course_outcome",
        "questions_count",
        "marks",
    )

    def has_add_permission(self, request):
        return False


@admin.register(CourseTeachingAssignment)
class CourseTeachingAssignmentAdmin(BaseModelAdmin):
    list_display = ("course", "professor", "academic_year", "is_active")
    list_editable = ("is_active",)
    list_filter = ("academic_year", "is_active", "course")
    search_fields = (
        "course__course_code",
        "course__arabic_name",
        "professor__full_name",
        "academic_year__year_title",
    )
    autocomplete_fields = ("course", "professor")


@admin.register(Question)
class QuestionAdmin(BaseModelAdmin):
    list_display = (
        "question_number",
        "exam_model",
        "topic",
        "course_outcome",
        "mark",
    )
    list_filter = ("exam_model", "course_outcome__cilo_domain", "course_outcome")
    search_fields = (
        "exam_model__exam_title",
        "question_text",
        "topic__topic_units",
        "course_outcome__learning_outcome_code",
    )


@admin.register(ExamStudent)
class ExamStudentAdmin(BaseModelAdmin):
    list_display = ("student_number", "student_name", "exam_model")
    list_filter = ("exam_model",)
    search_fields = ("student_name", "exam_model__exam_title")


@admin.register(StudentQuestionMark)
class StudentQuestionMarkAdmin(BaseModelAdmin):
    list_display = ("student", "question", "mark")
    list_filter = ("student__exam_model", "question__course_outcome")
    search_fields = ("student__student_name", "question__question_text")
