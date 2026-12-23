"""
طبقة صلاحيات الأدوار وحوكمة المراجعة والاعتماد لتطبيق program_specs:
- الموصّف (program_specifier): إعداد وتعديل التوصيف في حالة DRAFT / RETURNED ثم الإرسال للمراجع.
- المراجع الأكاديمي (head_of_department / Reviewer): الاطلاع للقراءة فقط + تقييم كل سجل عبر ReviewerNote ومعايير التقييم الثلاثية.
- ضابط الجودة (qa_officer): المراجعة النهائية والاعتماد والترحيل التلقائي إلى academic_structure.
- المدير / المشرف (qa_dean / superuser): يرى اللوحات الثلاث للتنقل والإشراف الكامل.
- أستاذ المقرر (course_instructor): وصول للقراءة فقط للسجل الرسمي المعتمد ضمن نطاق وحدته دون صلاحية التوصيف أو المراجعة أو الاعتماد.
"""

from __future__ import annotations

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse

from academic_structure.models import AcademicProgram, AcademicUnit
from core.models import AcademicStaff, ApprovalStatus
from program_specs.models import (
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomesLinkingMapping,
    ObjectivesLinkingMapping,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceProgram,
    ReviewerNote,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)


# السجل الرسمي المعتمد لكافة الكلاسات القابلة للتقييم داخل وثيقة التوصيف (لمنع IDOR وضمان الانتماء للوثيقة)
REVIEWABLE_MODELS: dict[str, tuple[type, str, str]] = {
    "programspecification": (ProgramSpecification, "pk", "الهوية والرسالة والمقدمة"),
    "projectassessmentitem": (ProjectAssessmentItem, "program_specification_id", "بنود تقييم مشروع التخرج"),
    "domain": (SpecDomain, "program_specification_id", "المجالات العلمية"),
    "specteachingstrategy": (SpecTeachingStrategy, "program_specification_id", "طرق التدريس"),
    "specassessmentstrategy": (SpecAssessmentStrategy, "program_specification_id", "طرق التقييم"),
    "specprogrampolicy": (SpecProgramPolicy, "program_specification_id", "السياسات الأكاديمية"),
    "specgradingscale": (SpecGradingScale, "program_specification_id", "سلم التقديرات"),
    "specfacilityrequired": (SpecFacilityRequired, "program_specification_id", "المرافق والتجهيزات"),
    "specprogramassessment": (SpecProgramAssessment, "program_specification_id", "خطة تقييم البرنامج"),
    "referenceprogram": (ReferenceProgram, "program_specification_id_id", "المرجعيات المقارنة"),
    "objectiveslinkingmapping": (ObjectivesLinkingMapping, "program_specification_id_id", "أهداف البرنامج (POs)"),
    "learningoutcomeslinkingmapping": (LearningOutcomesLinkingMapping, "program_specification_id_id", "مخرجات التعلم (PILOs)"),
    "graduatespecification": (GraduateSpecification, "program_specification_id_id", "سمات الخريج (GAs)"),
    "courseslinking": (CoursesLinking, "program_specification_id_id", "المقررات الدراسية"),
}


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
        scope_label = scope_unit.arabic_name if scope_unit else "بدون وحدة مسندة"
        home_url = reverse("program_specs:reviewer_dashboard")
    elif is_specifier:
        role_key = "specifier"
        role_label = "موصّف البرنامج"
        if scope_unit:
            scope_label = scope_unit.arabic_name
        elif staff and staff.assigned_programs.exists():
            scope_label = "برامج مسندة"
        else:
            scope_label = "بدون وحدة مسندة"
        home_url = reverse("program_specs:dashboard")
    elif is_instructor:
        role_key = "instructor"
        role_label = "أستاذ المقرر"
        scope_label = scope_unit.arabic_name if scope_unit else "المقررات المسندة"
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
    children_map: dict[int | None, list[int]] = {}
    for uid, pid in AcademicUnit.objects.values_list("pk", "parent_unit_id"):
        children_map.setdefault(pid, []).append(uid)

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

    if prof["is_specifier"]:
        assigned_ids = list(staff.assigned_programs.values_list("pk", flat=True))
        if assigned_ids:
            return AcademicProgram.objects.filter(pk__in=assigned_ids)
        unit_ids = get_accessible_unit_ids(user)
        if unit_ids:
            return AcademicProgram.objects.filter(academic_unit_id_id__in=unit_ids)
        return AcademicProgram.objects.none()

    if not (prof["is_qa_officer"] or prof["is_reviewer"] or prof["is_instructor"]):
        return AcademicProgram.objects.none()

    unit_ids = get_accessible_unit_ids(user)
    if unit_ids is None:
        return AcademicProgram.objects.all()
    if unit_ids:
        return AcademicProgram.objects.filter(academic_unit_id_id__in=unit_ids)
    return AcademicProgram.objects.none()


def get_accessible_specs_qs(user):
    """إرجاع QuerySet وثائق توصيف البرامج المصرح للمستخدم بالوصول إليها وفق نطاق وحدته."""
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return ProgramSpecification.objects.all()
    return ProgramSpecification.objects.filter(
        academic_program_id__in=get_accessible_programs_qs(user)
    )


def can_access_program(user, program: AcademicProgram | None) -> bool:
    if program is None or not user or not getattr(user, "is_authenticated", False):
        return False
    prof = get_user_role_profile(user)
    if prof["is_manager"]:
        return True
    return get_accessible_programs_qs(user).filter(pk=program.pk).exists()


def can_access_spec(user, spec: ProgramSpecification | None) -> bool:
    if spec is None or not user or not getattr(user, "is_authenticated", False):
        return False
    return can_access_program(user, spec.academic_program_id)


def get_unit_role_recipients(spec: ProgramSpecification, target_roles: list[str]) -> list[AcademicStaff]:
    """استرجاع الأعضاء الأكاديميين المستهدفين بالإشعار ضمن نطاق وحدة/برنامج هذه الوثيقة فقط."""
    from core.context_processors import resolve_active_university

    program = spec.academic_program_id
    if program is None:
        return []
    # استخراج سلسلة الوحدات الصاعدة للبرنامج (القسم ➔ الكلية ➔ الجامعة)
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
    for st in candidates:
        if st.role == AcademicStaff.Role.QA_DEAN:
            matched.append(st)
        elif st.role == AcademicStaff.Role.QA_OFFICER:
            if (
                not st.academic_unit_id
                or st.academic_unit_id in ancestor_unit_ids
                or st.academic_unit_id in univ_unit_ids
                or (
                    st.academic_unit is not None
                    and st.academic_unit.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY
                )
            ):
                matched.append(st)
        elif st.role == AcademicStaff.Role.PROGRAM_SPECIFIER:
            assigned_ids = {p.pk for p in st.assigned_programs.all()}
            if program.pk in assigned_ids or (not assigned_ids and st.academic_unit_id in ancestor_unit_ids):
                matched.append(st)
        else:
            if st.academic_unit_id in ancestor_unit_ids:
                matched.append(st)
    return matched


def can_edit_spec(user, spec: ProgramSpecification) -> bool:
    """
    سياسة التعديل الصارمة:
    - المراجع وضابط الجودة لا يعدّلان محتوى التوصيف إطلاقاً.
    - الموصّف (أو المدير) يعدّل فقط عندما تكون الوثيقة ضمن نطاق وحدته وفي حالة مسودة أو مُرجَعة للتعديل.
    """
    prof = get_user_role_profile(user)
    if not prof["can_specifier"]:
        return False
    if not can_access_spec(user, spec):
        return False
    return bool(spec.is_editable_by_author)


def resolve_reviewable_target(spec: ProgramSpecification, content_type_id: int, object_id: int):
    """
    التحقق الصارم من أن (content_type_id, object_id) يخص سجلاً حقيقياً داخل نفس وثيقة التوصيف.
    يرجع (ContentType, instance, model_label) أو (None, None, "").
    """
    try:
        ct = ContentType.objects.get(pk=content_type_id, app_label="program_specs")
    except ContentType.DoesNotExist:
        return None, None, ""

    meta = REVIEWABLE_MODELS.get(ct.model)
    if not meta:
        return None, None, ""

    model_cls, spec_lookup_field, section_label = meta
    if spec_lookup_field == "pk":
        if int(object_id) != spec.pk:
            return None, None, ""
        return ct, spec, section_label

    instance = model_cls.objects.filter(pk=object_id, **{spec_lookup_field: spec.pk}).first()
    if instance is None:
        return None, None, ""
    return ct, instance, section_label


def get_ct_map() -> dict[str, int]:
    """خريطة سريعة: اسم المودل (lowercase) -> ContentType.id لتفادي تكرار الاستعلامات."""
    ct_map: dict[str, int] = {}
    for model_key, (model_cls, _, _) in REVIEWABLE_MODELS.items():
        ct_map[model_key] = ContentType.objects.get_for_model(model_cls).pk
    return ct_map


def get_spec_review_summary(spec: ProgramSpecification) -> dict:
    """
    تجميع شامل لكل ملاحظات وتقييمات المراجع (`ReviewerNote` عبر `ContentTypes / GenericForeignKey`)
    مع تجاهل أي ملاحظات يتيمة تشير إلى سجلات محذوفة.
    """
    raw_notes = list(
        ReviewerNote.objects.filter(program_specification=spec)
        .select_related("content_type", "reviewer", "reviewer_staff", "resolved_by")
        .order_by("-updated", "-pk")
    )

    # التحقق المجمّع من وجود السجلات المشار إليها عبر GenericForeignKey لمنع احتساب ملاحظات يتيمة
    obj_ids_by_ct: dict[int, set[int]] = {}
    ct_objects: dict[int, ContentType] = {}
    for n in raw_notes:
        obj_ids_by_ct.setdefault(n.content_type_id, set()).add(n.object_id)
        ct_objects[n.content_type_id] = n.content_type

    existing_ids_by_ct: dict[int, set[int]] = {}
    for ct_id, obj_ids in obj_ids_by_ct.items():
        ct = ct_objects[ct_id]
        model_cls = ct.model_class()
        if model_cls is None:
            existing_ids_by_ct[ct_id] = set()
            continue
        existing_ids_by_ct[ct_id] = set(
            model_cls.objects.filter(pk__in=obj_ids).values_list("pk", flat=True)
        )

    notes = [
        n
        for n in raw_notes
        if n.object_id in existing_ids_by_ct.get(n.content_type_id, set())
    ]

    notes_by_key: dict[tuple[int, int], ReviewerNote] = {}
    notes_by_model_and_id: dict[str, dict[int, ReviewerNote]] = {}
    all_negative_notes: list[ReviewerNote] = []
    open_issue_notes: list[ReviewerNote] = []
    resolved_notes: list[ReviewerNote] = []
    unclear_count = 0
    inappropriate_count = 0
    unrealistic_count = 0
    with_note_count = 0

    for n in notes:
        notes_by_key[(n.content_type_id, n.object_id)] = n
        model_key = n.content_type.model
        notes_by_model_and_id.setdefault(model_key, {})[n.object_id] = n

        if n.clarity == ReviewerNote.ClarityChoice.UNCLEAR:
            unclear_count += 1
        if n.appropriateness == ReviewerNote.AppropriatenessChoice.INAPPROPRIATE:
            inappropriate_count += 1
        if n.measurability == ReviewerNote.MeasurabilityChoice.UNREALISTIC:
            unrealistic_count += 1
        if (n.note_text or "").strip():
            with_note_count += 1

        if n.has_negative_criterion:
            all_negative_notes.append(n)
        if n.is_resolved:
            resolved_notes.append(n)
        else:
            if n.has_open_issue:
                open_issue_notes.append(n)

    return {
        "notes": notes,
        "notes_by_key": notes_by_key,
        "notes_by_model_and_id": notes_by_model_and_id,
        "total_evaluated": len(notes),
        "open_negative_count": len(all_negative_notes),
        "open_issues_count": len(open_issue_notes),
        "resolved_count": len(resolved_notes),
        "unclear_count": unclear_count,
        "inappropriate_count": inappropriate_count,
        "unrealistic_count": unrealistic_count,
        "with_note_count": with_note_count,
        "open_negative_notes": all_negative_notes,
        "open_issue_notes": open_issue_notes,
        "can_approve_review_to_qa": len(all_negative_notes) == 0,
    }


def build_reviewable_sections(spec: ProgramSpecification, review_summary: dict | None = None) -> list[dict]:
    """
    بناء هيكل العرض الكامل (للقراءة فقط) لواجهة المراجع الأكاديمي وضابط الجودة:
    يشمل كافة أقسام وموائمات وصياغات وثيقة التوصيف، وكل سجل مزود بـ (ct_id, obj_id, note)
    للتقييم الثلاثي (الوضوح / المناسبة / قابلية القياس + ملاحظة نصية).
    """
    if review_summary is None:
        review_summary = get_spec_review_summary(spec)
    ct_map = get_ct_map()
    notes_by_key = review_summary["notes_by_key"]

    def _make_item(
        model_key: str,
        obj_id: int,
        title: str,
        body: str = "",
        code: str = "",
        meta: list[str] | None = None,
        chips: list[str] | None = None,
        default_measurability_applicable: bool = True,
    ) -> dict:
        ct_id = ct_map[model_key]
        note = notes_by_key.get((ct_id, obj_id))
        return {
            "model_key": model_key,
            "ct_id": ct_id,
            "obj_id": obj_id,
            "code": code,
            "title": title,
            "body": body,
            "meta": meta or [],
            "chips": chips or [],
            "note": note,
            "clarity": note.clarity if note else ReviewerNote.ClarityChoice.CLEAR,
            "appropriateness": note.appropriateness if note else ReviewerNote.AppropriatenessChoice.APPROPRIATE,
            "measurability": (
                note.measurability
                if note
                else (
                    ReviewerNote.MeasurabilityChoice.REALISTIC
                    if default_measurability_applicable
                    else None
                )
            ),
            "note_text": note.note_text if note else "",
            "has_note_text": bool((note.note_text or "").strip()) if note else False,
            "is_evaluated": note is not None,
            "has_negative": note.has_negative_criterion if note else False,
            "has_open_issue": note.has_open_issue if note else False,
            "is_resolved": note.is_resolved if note else False,
        }

    # 1. الهوية والرسالة ومشروع التخرج
    identity_items = [
        _make_item(
            "programspecification",
            spec.pk,
            "رسالة البرنامج ومقدمته والهوية الأكاديمية",
            body=spec.mission or "—",
            code=f"v{spec.version_number}",
            meta=[
                f"الدرجة: {spec.get_degree_type_display()}",
                f"العام: {spec.academic_year or '—'}",
                f"الفصول: {spec.duration_semesters or '—'}",
                f"الساعات المستهدفة: {spec.target_credit_hours or '—'}",
            ],
            chips=[
                f"المقدمة: {(spec.introduction or spec.specification_text or '—')[:140]}",
                *(
                    [f"شروط القبول: {spec.admission_qualifications[:110]}"]
                    if spec.admission_qualifications
                    else []
                ),
                *(
                    [f"متطلبات التخرج: {spec.graduation_requirements[:110]}"]
                    if spec.graduation_requirements
                    else []
                ),
            ],
        )
    ]
    for pi in spec.project_assessment_items.all().order_by("display_order", "pk"):
        identity_items.append(
            _make_item(
                "projectassessmentitem",
                pi.pk,
                pi.item_title,
                code=f"{pi.marks_distribution}%",
                meta=["بند تقييم مشروع التخرج"],
            )
        )

    # 2. البنية التأسيسية (المجالات، الاستراتيجيات، السياسات، التقديرات، المرافق، خطة التقييم)
    setup_items = []
    for dom in spec.spec_domains.all().order_by("theme_code", "order", "pk"):
        setup_items.append(
            _make_item(
                "domain",
                dom.pk,
                dom.domain_name,
                code=f"مجال {dom.theme_code}",
                meta=["مجال علمي"],
                default_measurability_applicable=False,
            )
        )
    for ts in spec.spec_teaching_strategies.all().order_by("order", "pk"):
        setup_items.append(
            _make_item(
                "specteachingstrategy",
                ts.pk,
                ts.strategy_name,
                body=ts.description or "",
                code="تدريس",
                meta=["طريقة تدريس"],
            )
        )
    for as_item in spec.spec_assessment_strategies.all().order_by("order", "pk"):
        setup_items.append(
            _make_item(
                "specassessmentstrategy",
                as_item.pk,
                as_item.strategy_name,
                body=as_item.description or "",
                code="تقييم",
                meta=["طريقة تقييم"],
            )
        )
    for pol in spec.spec_policies.all().order_by("order", "pk"):
        setup_items.append(
            _make_item(
                "specprogrampolicy",
                pol.pk,
                pol.policy_title,
                body=pol.policy_text,
                code="سياسة",
                meta=["سياسة أكاديمية"],
                default_measurability_applicable=False,
            )
        )
    for gs in spec.spec_grading_scales.all().order_by("-min_score", "order", "pk"):
        setup_items.append(
            _make_item(
                "specgradingscale",
                gs.pk,
                f"{gs.grade_ar} ({gs.grade_en})" if gs.grade_en else gs.grade_ar,
                code=f"{gs.range_display}%",
                meta=["سلم التقديرات", "ناجح" if gs.is_passing else "راسب"],
            )
        )
    for fac in spec.spec_facilities.all().order_by("order", "pk"):
        setup_items.append(
            _make_item(
                "specfacilityrequired",
                fac.pk,
                fac.facility_name,
                code=fac.facility_type or "مرفق",
                meta=["مرفق وتجهيز"],
                default_measurability_applicable=False,
            )
        )
    for pa in spec.spec_program_assessments.all().order_by("order", "pk"):
        setup_items.append(
            _make_item(
                "specprogramassessment",
                pa.pk,
                pa.assessment_type,
                body=pa.instruments_used or "",
                code=pa.sample or "تقييم",
                meta=["خطة تقييم البرنامج"],
            )
        )

    # 3. المرجعيات المقارنة
    ref_items = []
    for ref in (
        ReferenceProgram.objects.filter(program_specification_id=spec)
        .prefetch_related("reference_objective", "learning_outcomes", "course_reference_program")
        .order_by("reference_type", "order", "pk")
    ):
        ref_items.append(
            _make_item(
                "referenceprogram",
                ref.pk,
                ref.university_name or ref.program_accrediting_body or "مرجع",
                body=ref.program_name or "",
                code=ref.get_reference_type_display(),
                meta=[
                    *( [ref.country] if ref.country else [] ),
                    *( [ref.program_accrediting_body] if ref.program_accrediting_body else [] ),
                    f"أهداف: {ref.reference_objective.count()}",
                    f"مخرجات: {ref.learning_outcomes.count()}",
                    f"مقررات: {ref.course_reference_program.count()}",
                ],
                chips=[ref.url] if ref.url else [],
                default_measurability_applicable=False,
            )
        )

    # 4. الأهداف النهائية والمخرجات النهائية وسمات الخريج ومواءماتها
    outcomes_items = []
    for olm in (
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .prefetch_related("reference_Objective_id__reference_program_id", "learning_outcomes_linking_id")
        .order_by("order", "pk")
    ):
        ref_chips = [
            f"{ro.reference_program_id.university_name or 'مرجع'}: {ro.objective_text[:70]}"
            for ro in olm.reference_Objective_id.all()
        ]
        pilo_codes = [p.plo_code for p in olm.learning_outcomes_linking_id.all() if p.plo_code]
        outcomes_items.append(
            _make_item(
                "objectiveslinkingmapping",
                olm.pk,
                olm.final_objective_version or "—",
                code=olm.objective_code or "PO",
                meta=[
                    "هدف برنامج نهائي",
                    f"مرتبط بمخرجات: {', '.join(pilo_codes) if pilo_codes else '—'}",
                ],
                chips=ref_chips,
            )
        )

    for lol in (
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        .prefetch_related("course_id__reference_program_id")
        .order_by("pilos_type", "order", "pk")
    ):
        ref_chips = [
            f"{lo.reference_program_id.university_name or 'مرجع'} [{lo.outcome_code or lo.pilos_type}]: {(lo.outcome_text or '')[:70]}"
            for lo in lol.course_id.all()
        ]
        outcomes_items.append(
            _make_item(
                "learningoutcomeslinkingmapping",
                lol.pk,
                lol.final_version or "—",
                code=lol.plo_code or lol.domain_code,
                meta=["مخرج تعلم نهائي", f"المجال {lol.domain_code}"],
                chips=ref_chips,
            )
        )

    for gs in (
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "pk")
    ):
        pilo_codes = [p.plo_code for p in gs.learning_outcomes_linking_id.all() if p.plo_code]
        outcomes_items.append(
            _make_item(
                "graduatespecification",
                gs.pk,
                gs.title,
                body=gs.description or "",
                code=gs.attribute_code or "GA",
                meta=[
                    "سمة خريج",
                    f"المخرجات المحققة: {', '.join(pilo_codes) if pilo_codes else '—'}",
                ],
            )
        )

    # 5. المقررات النهائية ومواءماتها والخطة الدراسية
    courses_items = []
    for cl in (
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id", "pre_request")
        .prefetch_related("course_id__reference_program_id", "courses_linking__learning_outcomes_linking_id")
        .order_by("level_number", "semester_number", "order_in_domain", "order", "pk")
    ):
        ref_chips = [
            f"{rc.reference_program_id.university_name or 'مرجع'}: {rc.course_name}"
            for rc in cl.course_id.all()
        ]
        cmap_summary = [
            f"{m.learning_outcomes_linking_id.plo_code} ({m.level})"
            for m in cl.courses_linking.all()
            if m.learning_outcomes_linking_id_id
        ]
        courses_items.append(
            _make_item(
                "courseslinking",
                cl.pk,
                f"{cl.final_course_name}" + (f" — {cl.english_name}" if cl.english_name else ""),
                body=cl.description or "",
                code=cl.course_code or "—",
                meta=[
                    f"م{cl.level_number}-ف{cl.semester_number}",
                    f"{cl.credit_hours_display} س.م ({cl.lecture_hours}L/{cl.practical_hours}P)",
                    f"مجال {cl.domain_id.theme_code}" if cl.domain_id else "بدون مجال",
                    *( [f"سابق: {cl.pre_request.course_code}"] if cl.pre_request else [] ),
                    *( [f"خريطة المنهج: {', '.join(cmap_summary[:8])}"] if cmap_summary else [] ),
                ],
                chips=ref_chips,
            )
        )

    sections = [
        {"key": "identity", "title": "1. الهوية والرسالة", "items": identity_items},
        {"key": "setup", "title": "2. البنية التأسيسية", "items": setup_items},
        {"key": "references", "title": "3. المرجعيات المقارنة", "items": ref_items},
        {"key": "outcomes", "title": "4. الأهداف والمخرجات والسمات", "items": outcomes_items},
        {"key": "courses", "title": "5. المقررات وخريطة المنهج", "items": courses_items},
    ]
    for sec in sections:
        sec["count"] = len(sec["items"])
        sec["issues_count"] = sum(1 for it in sec["items"] if it["has_negative"])
    return sections
