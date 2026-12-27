"""
محرك الصلاحيات ونطاق الوصول المركزي الموحد لنظام AQMAS (`core/permissions.py`):
المصدر الوحيد للحقيقة لتحديد أدوار المستخدمين ونطاقاتهم التنظيمية عبر جميع تطبيقات النظام:
- `academic_structure` (السجل الرسمي المعتمد)
- `program_specs` (ورشة توصيف البرامج والمراجعة والاعتماد)
- `course_specs` (توصيف المقررات الدراسية)
- `assessments` (الاختبارات ورصد الدرجات وقياس المخرجات)

سياسة الإسناد الصريح والنطاق المغلق افتراضياً (Strict Explicit Scope & Fail-Closed):
- المدير (qa_dean / superuser): وصول شامل للجامعة كاملة.
- ضابط الجودة (qa_officer): نطاق وحدته الأكاديمية وفروعها، أو الجامعة كاملة إذا أُسندت له الجامعة / تُركت فارغة.
- المراجع الأكاديمي (head_of_department): نطاق وحدته الأكاديمية وفروعها، مع إمكانية تضييقه لـ assigned_programs إذا حُدّدت، بالإضافة إلى assigned_courses إن وُجدت.
- موصّف البرنامج (program_specifier): محصور صراحةً في assigned_programs فقط (دون أي توسّع ضمني للوحدة عند خلوها)، بالإضافة إلى assigned_courses إن وُجدت.
- أستاذ المقرر (course_instructor): محصور صراحةً في assigned_courses فقط (ولا يرى في السجل الرسمي إلا البرامج الحاضنة لمقرراته المسندة).
"""

from __future__ import annotations

from django.core.cache import cache
from django.db.models import Q
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.urls import reverse

from academic_structure.models import AcademicProgram, AcademicUnit, Course
from core.models import AcademicStaff

_UNIT_CHILDREN_CACHE_KEY = "aqmas_unit_children_map_v1"


@receiver([post_save, post_delete], sender=AcademicUnit)
def _invalidate_unit_children_cache(**kwargs):
    cache.delete(_UNIT_CHILDREN_CACHE_KEY)


def get_user_role_profile(user) -> dict:
    """استخراج ملف دور المستخدم وصلاحياته والرابط الرئيسي المناسب لدوره."""
    if not user or not getattr(user, "is_authenticated", False):
        return {
            "role_key": "anonymous",
            "role_label": "زائر",
            "staff": None,
            "scope_unit": None,
            "scope_label": "",
            "is_manager": False,
            "is_specifier": False,
            "is_reviewer": False,
            "is_qa_officer": False,
            "is_instructor": False,
            "can_specifier": False,
            "can_reviewer": False,
            "can_qa": False,
            "can_assessments": False,
            "home_url": reverse("aqmas_login"),
        }

    staff = getattr(user, "academic_staff", None)
    is_approved_staff = bool(staff is not None and staff.is_approved)
    staff_role = staff.role if is_approved_staff else ""

    is_manager = bool(
        getattr(user, "is_superuser", False)
        or (is_approved_staff and staff_role == AcademicStaff.Role.QA_DEAN)
    )
    is_specifier = bool(
        is_approved_staff and staff_role == AcademicStaff.Role.PROGRAM_SPECIFIER
    )
    is_reviewer = bool(
        is_approved_staff and staff_role == AcademicStaff.Role.HEAD_OF_DEPARTMENT
    )
    is_qa_officer = bool(
        is_approved_staff and staff_role == AcademicStaff.Role.QA_OFFICER
    )
    is_instructor = bool(
        is_approved_staff and staff_role == AcademicStaff.Role.COURSE_INSTRUCTOR
    )
    has_course_teaching = bool(
        is_approved_staff
        and staff is not None
        and (
            staff.teaching_assignments.filter(is_active=True).exists()
            or staff.assigned_courses.exists()
        )
    )

    can_specifier = is_manager or is_specifier
    can_reviewer = is_manager or is_reviewer
    can_qa = is_manager or is_qa_officer
    can_assessments = is_manager or is_reviewer or is_instructor or has_course_teaching

    scope_unit = (
        staff.academic_unit
        if (is_approved_staff and staff and staff.academic_unit_id)
        else None
    )
    if is_manager:
        role_key = "manager"
        role_label = "مدير النظام / الإشراف الأكاديمي"
        scope_label = "الجامعة كاملة"
        home_url = reverse("system_admin:dashboard")
    elif is_qa_officer:
        role_key = "qa_officer"
        role_label = "ضابط الجودة"
        if scope_unit and scope_unit.unit_type_2 != AcademicUnit.UnitType2.UNIVERSITY:
            scope_label = scope_unit.arabic_name
        else:
            scope_label = "الجامعة كاملة"
        home_url = reverse("program_specs:qa_dashboard")
    elif is_reviewer:
        role_key = "reviewer"
        role_label = "المراجع الأكاديمي"
        if staff and staff.assigned_programs.exists():
            scope_label = f"{scope_unit.arabic_name if scope_unit else 'برامج محددة'} (مضيّق)"
        else:
            scope_label = scope_unit.arabic_name if scope_unit else "بدون وحدة مسندة"
        home_url = reverse("program_specs:reviewer_dashboard")
    elif is_specifier:
        role_key = "specifier"
        role_label = "موصّف البرنامج"
        if staff and staff.assigned_programs.exists():
            cnt = staff.assigned_programs.count()
            scope_label = (
                f"{scope_unit.arabic_name} ({cnt} برنامج)"
                if scope_unit
                else f"{cnt} برامج مسندة"
            )
        else:
            scope_label = "بدون برامج مسندة"
        home_url = reverse("program_specs:dashboard")
    elif is_instructor:
        role_key = "instructor"
        role_label = "أستاذ المقرر"
        course_ids = set(staff.assigned_courses.values_list("pk", flat=True)) if staff else set()
        if staff:
            course_ids.update(
                staff.teaching_assignments.filter(is_active=True).values_list("course_id", flat=True)
            )
        if course_ids:
            cnt = len(course_ids)
            scope_label = (
                f"{scope_unit.arabic_name} ({cnt} مقرر)"
                if scope_unit
                else f"{cnt} مقررات مسندة"
            )
        else:
            scope_label = scope_unit.arabic_name if scope_unit else "بدون مقررات مسندة"
        home_url = reverse("assessments:teacher_dashboard")
    else:
        role_key = "unassigned"
        role_label = (
            "حساب غير معتمد"
            if (staff is not None and not staff.is_approved)
            else "بدون صلاحية مسندة"
        )
        scope_label = "بدون صلاحية"
        home_url = reverse("academic_structure:programs_hub")

    return {
        "role_key": role_key,
        "role_label": role_label,
        "staff": staff,
        "scope_unit": scope_unit,
        "scope_label": scope_label,
        "is_manager": is_manager,
        "is_specifier": is_specifier,
        "is_reviewer": is_reviewer,
        "is_qa_officer": is_qa_officer,
        "is_instructor": is_instructor,
        "can_specifier": can_specifier,
        "can_reviewer": can_reviewer,
        "can_qa": can_qa,
        "can_assessments": can_assessments,
        "home_url": home_url,
    }


def get_unit_subtree_ids(unit: AcademicUnit | None) -> set[int]:
    """إرجاع معرّف الوحدة الأكاديمية وكافة الوحدات الفرعية التابعة لها (كلية ➔ أقسامها)."""
    if unit is None:
        return set()
    children_map = cache.get(_UNIT_CHILDREN_CACHE_KEY)
    if children_map is None:
        children_map = {}
        for uid, pid in AcademicUnit.objects.values_list("pk", "parent_unit_id"):
            children_map.setdefault(pid, []).append(uid)
        cache.set(_UNIT_CHILDREN_CACHE_KEY, children_map, timeout=300)

    visited: set[int] = set()
    stack = [unit.pk]
    while stack:
        curr = stack.pop()
        if curr in visited:
            continue
        visited.add(curr)
        stack.extend(children_map.get(curr, []))
    return visited


def get_accessible_unit_ids(user) -> set[int] | None:
    """
    تحديد معرّفات الوحدات الأكاديمية المسموح للمستخدم بالوصول إليها:
    - None يعني وصولاً شاملاً للجامعة (مدير النظام أو ضابط الجودة المركزي).
    - set() فارغة تعني عدم وجود وحدة مسندة (حجب افتراضي آمن Fail-Closed).
    """
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return None
    staff = prof["staff"]
    if staff is None or not staff.is_approved:
        return set()
    unit = staff.academic_unit if staff.academic_unit_id else None
    if prof["is_qa_officer"]:
        if unit is None or unit.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY:
            return None
        return get_unit_subtree_ids(unit)
    if prof["is_specifier"]:
        assigned_unit_ids = set(
            staff.assigned_programs.values_list("academic_unit_id_id", flat=True)
        )
        return {uid for uid in assigned_unit_ids if uid}
    if prof["is_instructor"]:
        progs_qs = get_accessible_programs_qs(user)
        return {
            uid
            for uid in progs_qs.values_list("academic_unit_id_id", flat=True)
            if uid
        }
    if unit is not None:
        return get_unit_subtree_ids(unit)
    return set()


def get_accessible_programs_qs(user):
    """إرجاع QuerySet البرامج الأكاديمية المصرح لهذا المستخدم برؤيتها والتعامل معها فقط."""
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return AcademicProgram.objects.all()

    staff = prof["staff"]
    if staff is None or not staff.is_approved:
        return AcademicProgram.objects.none()

    # الموصّف: محصور صراحةً في assigned_programs فقط (بدون فولباك لوحدته)
    if prof["is_specifier"]:
        assigned_ids = list(staff.assigned_programs.values_list("pk", flat=True))
        if assigned_ids:
            return AcademicProgram.objects.filter(pk__in=assigned_ids)
        return AcademicProgram.objects.none()

    # أستاذ المقرر: محصور في البرامج التي تحتوي على مقرراته المسندة فقط
    if prof["is_instructor"]:
        assigned_course_ids = set(staff.assigned_courses.values_list("pk", flat=True))
        assigned_course_ids.update(
            staff.teaching_assignments.filter(is_active=True).values_list("course_id", flat=True)
        )
        assigned_course_ids = list(assigned_course_ids)
        if not assigned_course_ids:
            return AcademicProgram.objects.none()
        return (
            AcademicProgram.objects.filter(
                Q(study_plan__study_plan_offering__course_id__in=assigned_course_ids)
                | Q(
                    study_plan__study_plan_offering__course__elective_options__pk__in=assigned_course_ids
                )
                | Q(domains__courses__pk__in=assigned_course_ids)
            )
            .distinct()
        )

    # ضابط الجودة والمراجع الأكاديمي
    if prof["is_qa_officer"] or prof["is_reviewer"]:
        unit_ids = get_accessible_unit_ids(user)
        if unit_ids is None:
            qs = AcademicProgram.objects.all()
        elif unit_ids:
            qs = AcademicProgram.objects.filter(academic_unit_id_id__in=unit_ids)
        else:
            qs = AcademicProgram.objects.none()

        # المراجع الأكاديمي: إن حُدّدت له assigned_programs، يُضيّق نطاقه إليها ضمن وحدته
        if prof["is_reviewer"]:
            assigned_ids = list(staff.assigned_programs.values_list("pk", flat=True))
            if assigned_ids:
                qs = qs.filter(pk__in=assigned_ids)
        return qs

    return AcademicProgram.objects.none()


def get_accessible_specs_qs(user):
    """إرجاع QuerySet وثائق توصيف البرامج المصرح للمستخدم بالوصول إليها وفق نطاقه."""
    from program_specs.models import ProgramSpecification

    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return ProgramSpecification.objects.all()
    return ProgramSpecification.objects.filter(
        academic_program_id__in=get_accessible_programs_qs(user)
    )


def get_accessible_courses_qs(user):
    """
    إرجاع QuerySet المقررات الدراسية المعتمدة المصرح للمستخدم بالوصول إليها:
    - المدير: جميع المقررات.
    - أستاذ المقرر: المقررات المسندة له صراحةً في assigned_courses فقط.
    - الأدوار الأخرى المعتمدة: مقررات البرامج المصرح بها + أي مقررات مسندة له في assigned_courses.
    """
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return Course.objects.all()

    staff = prof["staff"]
    if staff is None or not staff.is_approved:
        return Course.objects.none()

    assigned_course_ids = set(staff.assigned_courses.values_list("pk", flat=True))
    assigned_course_ids.update(
        staff.teaching_assignments.filter(is_active=True).values_list("course_id", flat=True)
    )
    assigned_course_ids = list(assigned_course_ids)

    if prof["is_instructor"]:
        if not assigned_course_ids:
            return Course.objects.none()
        return Course.objects.filter(pk__in=assigned_course_ids)

    accessible_prog_ids = list(
        get_accessible_programs_qs(user).values_list("pk", flat=True)
    )
    q = Q()
    has_filter = False
    if accessible_prog_ids:
        q |= (
            Q(course_offering__study_plan__academic_program_id_id__in=accessible_prog_ids)
            | Q(
                parent_elective_course__course_offering__study_plan__academic_program_id_id__in=accessible_prog_ids
            )
            | Q(domain__academic_program_id_id__in=accessible_prog_ids)
        )
        has_filter = True
    if assigned_course_ids:
        q |= Q(pk__in=assigned_course_ids)
        has_filter = True

    if not has_filter:
        return Course.objects.none()
    return Course.objects.filter(q).distinct()


def can_access_program(user, program: AcademicProgram | None) -> bool:
    if program is None or not user or not getattr(user, "is_authenticated", False):
        return False
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return True
    return get_accessible_programs_qs(user).filter(pk=program.pk).exists()


def can_access_spec(user, spec) -> bool:
    if spec is None or not user or not getattr(user, "is_authenticated", False):
        return False
    return can_access_program(user, spec.academic_program_id)


def can_access_course(user, course: Course | None) -> bool:
    if course is None or not user or not getattr(user, "is_authenticated", False):
        return False
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return True
    return get_accessible_courses_qs(user).filter(pk=course.pk).exists()


def can_access_course_spec(user, course_spec) -> bool:
    if course_spec is None or not user or not getattr(user, "is_authenticated", False):
        return False
    return can_access_course(user, getattr(course_spec, "course_id", None))


def can_access_assessment(user, assessment) -> bool:
    if assessment is None or not user or not getattr(user, "is_authenticated", False):
        return False
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return True
    staff = prof["staff"]
    if staff is None or not staff.is_approved:
        return False
    if getattr(assessment, "professor_id", None) == staff.pk:
        return True
    course = getattr(assessment, "course", None) or getattr(assessment, "course_id", None)
    return can_access_course(user, course)


def get_unit_role_recipients(spec, target_roles: list[str]) -> list[AcademicStaff]:
    """استرجاع الأعضاء الأكاديميين المستهدفين بالإشعار ضمن نطاق وحدة/برنامج هذه الوثيقة فقط."""
    from core.context_processors import resolve_active_university

    program = spec.academic_program_id
    if program is None:
        return []

    ancestor_unit_ids: set[int] = set()
    curr = program.academic_unit_id
    while curr is not None and curr.pk not in ancestor_unit_ids:
        ancestor_unit_ids.add(curr.pk)
        curr = curr.parent_unit_id

    root_univ = resolve_active_university()
    univ_unit_ids: set[int] = {root_univ.pk} if root_univ is not None else set()

    candidates = (
        AcademicStaff.objects.filter(
            role__in=target_roles,
            registration_status=AcademicStaff.RegistrationStatus.APPROVED,
        )
        .select_related("academic_unit")
        .prefetch_related("assigned_programs")
    )
    matched: list[AcademicStaff] = []
    local_qa: list[AcademicStaff] = []
    central_qa: list[AcademicStaff] = []
    for st in candidates:
        if st.role == AcademicStaff.Role.QA_DEAN:
            matched.append(st)
        elif st.role == AcademicStaff.Role.QA_OFFICER:
            is_central_qa = (
                not st.academic_unit_id
                or st.academic_unit_id in univ_unit_ids
                or (
                    st.academic_unit is not None
                    and st.academic_unit.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY
                )
            )
            if is_central_qa:
                central_qa.append(st)
            elif st.academic_unit_id in ancestor_unit_ids:
                local_qa.append(st)
        elif st.role == AcademicStaff.Role.PROGRAM_SPECIFIER:
            # إسناد صريح فقط بدون فولباك لوحدة أكاديمية
            assigned_ids = {p.pk for p in st.assigned_programs.all()}
            if program.pk in assigned_ids:
                matched.append(st)
        elif st.role == AcademicStaff.Role.HEAD_OF_DEPARTMENT:
            assigned_ids = {p.pk for p in st.assigned_programs.all()}
            if assigned_ids:
                if program.pk in assigned_ids and (
                    not st.academic_unit_id or st.academic_unit_id in ancestor_unit_ids
                ):
                    matched.append(st)
            elif st.academic_unit_id in ancestor_unit_ids:
                matched.append(st)
        else:
            if st.academic_unit_id in ancestor_unit_ids:
                matched.append(st)

    if AcademicStaff.Role.QA_OFFICER in target_roles:
        matched.extend(local_qa if local_qa else central_qa)
    return matched


def can_edit_spec(user, spec) -> bool:
    """
    سياسة التعديل الصارمة:
    - المراجع وضابط الجودة لا يعدّلان محتوى التوصيف إطلاقاً.
    - الموصّف (أو المدير) يعدّل فقط عندما تكون الوثيقة ضمن نطاقه وفي حالة مسودة أو مُرجَعة للتعديل.
    """
    prof = get_user_role_profile(user)
    if not prof["can_specifier"]:
        return False
    if not can_access_spec(user, spec):
        return False
    return bool(spec.is_editable_by_author)
