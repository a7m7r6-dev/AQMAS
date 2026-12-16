from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from .models import AcademicStaff, InstitutionProfile

User = get_user_model()

# إخفاء جداول المستخدمين والمجموعات والصلاحيات من لوحة التحكم للاكتفاء بحساب الأدمن فقط
for _auth_model in (Group, User):
    try:
        admin.site.unregister(_auth_model)
    except admin.sites.NotRegistered:
        pass

APP_ORDER = {
    "core": 0,
    "academic_structure": 1,
    "program_specs": 2,
    "course_specs": 3,
    "assessments": 4,
}

MODEL_ORDER_AND_LABELS = {
    "core": [
        ("InstitutionProfile", "01. الهوية المؤسسية وبيانات الجامعة"),
        ("AcademicStaff", "02. أعضاء هيئة التدريس ولجان التوصيف (ملحق 19)"),
    ],
    "academic_structure": [
        ("AcademicUnit", "01. الوحدات الأكاديمية (جامعة / كلية / قسم)"),
        ("AcademicUnitObjective", "02. أهداف الوحدات الأكاديمية"),
        ("AcademicProgram", "03. البرامج الأكاديمية"),
        ("ProgramObjective", "04. أهداف البرامج الأكاديمية (POs)"),
        ("ProgramPILOs", "05. مخرجات تعلم البرامج (PILOs) ومواءمتها مع POs"),
        ("GraduateAttribute", "06. مواصفات وسمات الخريج (GAs)"),
        ("Domain", "07. المجالات والمحاور المعرفية للبرنامج"),
        ("AcademicLevel", "08. المستويات والفصول الأكاديمية"),
        ("Course", "09. المقررات الدراسية"),
        ("StudyPlan", "10. الخطط الدراسية"),
        ("CourseOffering", "11. تسكين المقررات في الخطط الدراسية"),
        ("TeachingStrategy", "12. استراتيجيات التدريس"),
        ("AssessmentStrategy", "13. استراتيجيات وأساليب التقييم"),
        ("ProgramGradingScale", "14. سلالم التقديرات ودرجات النجاح"),
        ("ProgramPolicy", "15. السياسات والضوابط الأكاديمية للبرنامج"),
        ("ProgramAssessment", "16. خطط ومؤشرات تقييم البرنامج"),
        ("FacilityRequired", "17. المرافق والتجهيزات التعليمية المطلوبة"),
        ("PromisingJob", "18. المهن والوظائف الواعدة للخريجين"),
    ],
    "program_specs": [
        ("ProgramSpecification", "01. وثائق توصيف البرامج"),
        ("ProjectAssessmentItem", "02. بنود تقييم مشروع التخرج (القسم 13)"),
        ("ReferenceProgram", "03. البرامج والهيئات المرجعية المقارنة (ملاحق 1 و2 و4 و10)"),
        ("ReferenceObjective", "04. أهداف البرامج والهيئات المرجعية"),
        ("LearningOutcomes", "05. مخرجات التعلم المرجعية (جامعات / NARS / ABET)"),
        ("Course", "06. مقررات البرامج المرجعية المقارنة"),
        ("Domain", "07. المجالات العلمية للبرنامج (0–9)"),
        ("ObjectivesLinkingMapping", "08. مواءمة أهداف البرنامج (POs) مع المراجع (ملحق 6)"),
        ("LearningOutcomesLinkingMapping", "09. مواءمة مخرجات التعلم (PILOs) مع المراجع (ملاحق 3 و10 و11)"),
        ("PILOStrategyAlignment", "10. مواءمة المخرجات مع التدريس والتقييم (القسم 12)"),
        ("GraduateSpecification", "11. مواءمة مواصفات وسمات الخريج مع المخرجات (ملاحق 8 و9)"),
        ("CoursesLinking", "12. مواءمة المقررات الدراسية مع المراجع (ملحق 5 و 12–18)"),
        ("MappingPILOsWithCourse", "13. خريطة المنهج الشاملة — المقررات × PILOs (ملحق 14)"),
        ("SpecTeachingStrategy", "14. طرق التدريس (في التوصيف)"),
        ("SpecAssessmentStrategy", "15. طرق التقييم (في التوصيف)"),
        ("SpecProgramPolicy", "16. سياسات ولوائح البرنامج (في التوصيف)"),
        ("SpecGradingScale", "17. سلم التقديرات (في التوصيف)"),
        ("SpecFacilityRequired", "18. المرافق والتجهيزات (في التوصيف)"),
        ("SpecProgramAssessment", "19. خطة تقييم البرنامج (في التوصيف)"),
    ],
    "course_specs": [
        ("CourseSpecification", "01. وثائق توصيف المقررات الدراسية"),
        ("CourseOutcomes", "02. مخرجات تعلم المقررات (CILOs)"),
        ("TargetLevel", "03. المستويات المستهدفة لتحقق المخرجات (Target Levels)"),
        ("TheoreticalTopic", "04. المواضيع النظرية الأسبوعية"),
        ("SubTopic", "05. المواضيع الفرعية التفصيلية"),
        ("PracticalTask", "06. المهام والتجارب العملية / المعملية"),
        ("ActivitiesAndAssessmentMethod", "07. أنشطة وأساليب التقييم وتوزيع الدرجات"),
        ("LearningResource", "08. المراجع ومصادر التعلم"),
        ("CoursePolicy", "09. سياسات وضوابط المقرر الدراسي"),
    ],
    "assessments": [
        ("AcademicYear", "01. الأعوام الدراسية"),
        ("AcademicTerm", "02. الفصول الدراسية"),
        ("CourseTeachingAssignment", "03. إسناد المدرسين للمقررات"),
        ("ExamModel", "04. نماذج الاختبارات (جدول المواصفات)"),
        ("QuestionEstimation", "05. تقدير عدد ودرجة الأسئلة (المصفوفة الآلية)"),
        ("Question", "06. أسئلة نماذج الاختبارات"),
    ],
}

_original_get_app_list = admin.AdminSite.get_app_list


def _ordered_get_app_list(self, request, app_label=None):
    app_list = _original_get_app_list(self, request, app_label=app_label)
    app_list.sort(key=lambda a: (APP_ORDER.get(a["app_label"], 99), a["name"]))
    for app in app_list:
        spec_list = MODEL_ORDER_AND_LABELS.get(app["app_label"])
        if not spec_list:
            continue
        order_map = {obj_name: (idx, label) for idx, (obj_name, label) in enumerate(spec_list)}
        for m in app["models"]:
            obj_name = m.get("object_name")
            if obj_name in order_map:
                m["name"] = order_map[obj_name][1]
        app["models"].sort(
            key=lambda m: (order_map.get(m.get("object_name"), (999, ""))[0], m["name"])
        )
    return app_list


admin.AdminSite.get_app_list = _ordered_get_app_list


class BaseModelAdmin(admin.ModelAdmin):
    """ضبط حقول الإنشاء والتحديث تلقائياً في النماذج الرئيسية والفرعية."""

    exclude = ("created_by", "updated_by")
    readonly_fields = ("created", "updated")

    def save_model(self, request, obj, form, change):
        if not change or not getattr(obj, "created_by_id", None):
            if request.user.is_authenticated and hasattr(obj, "created_by_id"):
                obj.created_by = request.user
        if request.user.is_authenticated and hasattr(obj, "updated_by_id"):
            obj.updated_by = request.user
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for del_obj in formset.deleted_objects:
            del_obj.delete()
        for inst in instances:
            if not getattr(inst, "pk", None) or not getattr(inst, "created_by_id", None):
                if request.user.is_authenticated and hasattr(inst, "created_by_id"):
                    inst.created_by = request.user
            if request.user.is_authenticated and hasattr(inst, "updated_by_id"):
                inst.updated_by = request.user
            inst.save()
        formset.save_m2m()


@admin.register(InstitutionProfile)
class InstitutionProfileAdmin(BaseModelAdmin):
    list_display = (
        "university_name_ar",
        "university_name_en",
        "qa_center_name_ar",
        "active_academic_year",
        "updated",
    )
    exclude = ("initialized_at", "initialized_by", "is_initialized", "created_by", "updated_by")
    readonly_fields = ("created", "updated")

    def has_add_permission(self, request):
        if InstitutionProfile.objects.exists():
            return False
        return super().has_add_permission(request)


@admin.register(AcademicStaff)
class AcademicStaffAdmin(BaseModelAdmin):
    """بيانات الكادر الأكاديمي (للجان إعداد التوصيف في ملحق 19 وأساتذة المقررات فقط دون صلاحيات أو أدوار)."""

    list_display = (
        "full_name",
        "academic_rank",
        "qualification",
        "specialization",
        "academic_unit",
        "phone",
    )
    list_filter = ("academic_unit", "academic_rank")
    search_fields = ("full_name", "specialization", "qualification", "phone")
    fields = (
        "full_name",
        "academic_rank",
        "qualification",
        "specialization",
        "academic_unit",
        "phone",
        "office_location",
        "office_hours",
        "order",
    )
