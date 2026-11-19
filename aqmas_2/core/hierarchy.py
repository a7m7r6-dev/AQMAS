"""
محرك التسلسل الهرمي المؤسسي ونطاقات الصلاحيات (Institutional Hierarchy & Scoping Engine):
الجامعة (University) ⟵ الكلية (Faculty) ⟵ القسم العلمي (Department) ⟵ البرنامج (Program) ⟵ التوصيف والمقرر والتقييم.
"""

from collections import deque
from urllib.parse import urlencode

from django.db.models import Q
from django.urls import reverse

from app1.models import (
    AcademicProgram,
    AcademicUnit,
    Course,
    CourseOffering,
    StudyPlan,
)
from app2.models import ProgramSpecification
from app3.models import CourseSpecification
from app4.models import SingleAssessment
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile, WorkflowAuditLog
from core.services import (
    validate_assessment,
    validate_course_specification,
    validate_program_specification,
)


def get_unit_descendant_ids(root_unit, include_self: bool = True) -> list[int]:
    """إرجاع معرّفات جميع الوحدات الأكاديمية الفرعية أسفل وحدة معينة بأمان ودون تكرار."""
    if not root_unit:
        return []
    root_id = root_unit.pk if hasattr(root_unit, "pk") else int(root_unit)
    children_map: dict[int | None, list[int]] = {}
    for uid, pid in AcademicUnit.objects.values_list("pk", "parent_unit_id_id"):
        children_map.setdefault(pid, []).append(uid)

    result: list[int] = []
    visited: set[int] = set()
    queue = deque([root_id])
    while queue:
        curr = queue.popleft()
        if curr in visited:
            continue
        visited.add(curr)
        if include_self or curr != root_id:
            result.append(curr)
        for child_id in children_map.get(curr, []):
            if child_id not in visited:
                queue.append(child_id)
    return result


def resolve_unit_lineage(unit, unit_map: dict[int, AcademicUnit] | None = None) -> dict:
    """استخراج المسار المؤسسي الهرمي لوحدة أكاديمية: جامعة > كلية > قسم."""
    if not unit:
        return {
            "university": None,
            "faculty": None,
            "department": None,
            "trail": [],
            "label": "غير محدد",
        }
    if unit_map is None:
        unit_map = {u.pk: u for u in AcademicUnit.objects.all()}

    chain: list[AcademicUnit] = []
    visited: set[int] = set()
    curr = unit_map.get(unit.pk, unit)
    while curr and curr.pk not in visited:
        visited.add(curr.pk)
        chain.append(curr)
        pid = curr.parent_unit_id_id
        curr = unit_map.get(pid) if pid else None
    chain.reverse()

    university = None
    faculty = None
    department = None
    for node in chain:
        if node.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY:
            university = node
        elif node.unit_type_2 == AcademicUnit.UnitType2.FACULTY:
            faculty = node
        elif node.unit_type_2 == AcademicUnit.UnitType2.DEPARTMENT:
            department = node

    if university is None and chain:
        university = chain[0]
    if department is None and unit.unit_type_2 not in (
        AcademicUnit.UnitType2.UNIVERSITY,
        AcademicUnit.UnitType2.FACULTY,
    ):
        department = unit

    return {
        "university": university,
        "faculty": faculty,
        "department": department,
        "trail": chain,
        "label": " ⟵ ".join(u.arabic_name for u in chain) if chain else "غير محدد",
    }


def resolve_program_lineage(
    program: AcademicProgram | None,
    unit_map: dict[int, AcademicUnit] | None = None,
) -> dict:
    """استخراج المسار المؤسسي الهرمي لبرنامج أكاديمي."""
    if not program:
        return {
            "university": None,
            "faculty": None,
            "department": None,
            "program": None,
            "trail": [],
            "label": "غير محدد",
        }
    unit_lineage = resolve_unit_lineage(program.academic_unit_id, unit_map=unit_map)
    label_parts = [u.arabic_name for u in unit_lineage["trail"]] + [program.program_name]
    return {
        **unit_lineage,
        "program": program,
        "full_label": " ⟵ ".join(label_parts),
    }


def get_courses_for_programs_qs(program_ids):
    """استرجاع المقررات المرتبطة بقائمة البرامج عبر الخطط أو المجالات أو التقييمات."""
    ids = list(program_ids)
    if not ids:
        return Course.objects.none()
    return Course.objects.filter(
        Q(course_offering__study_plan__academic_program_id__in=ids)
        | Q(domain__academic_program_id__in=ids)
        | Q(single_assessment_course__academic_program_id__in=ids)
    ).distinct()


def get_course_program_map(course_ids=None) -> dict[int, AcademicProgram]:
    """بناء خريطة course_id -> AcademicProgram الأساسي بأقل استعلامات ممكنة."""
    course_prog_map: dict[int, AcademicProgram] = {}

    offerings = CourseOffering.objects.select_related(
        "study_plan__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id"
    ).order_by("-study_plan__is_active", "pk")
    if course_ids is not None:
        offerings = offerings.filter(course_id__in=course_ids)
    for off in offerings:
        if off.course_id not in course_prog_map and off.study_plan_id:
            course_prog_map[off.course_id] = off.study_plan.academic_program_id

    courses_qs = Course.objects.select_related(
        "domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id"
    )
    if course_ids is not None:
        courses_qs = courses_qs.filter(pk__in=course_ids)
    for c in courses_qs:
        if c.pk not in course_prog_map and c.domain_id and c.domain.academic_program_id_id:
            course_prog_map[c.pk] = c.domain.academic_program_id

    missing_ids = [
        cid for cid in (course_ids or []) if cid not in course_prog_map
    ]
    if missing_ids or course_ids is None:
        asmts = SingleAssessment.objects.select_related(
            "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id"
        )
        if course_ids is not None:
            asmts = asmts.filter(course_id__in=missing_ids)
        for a in asmts:
            if a.course_id_id not in course_prog_map and a.academic_program_id_id:
                course_prog_map[a.course_id_id] = a.academic_program_id

    return course_prog_map


def resolve_course_lineage(
    course: Course | None,
    unit_map: dict[int, AcademicUnit] | None = None,
    course_prog_map: dict[int, AcademicProgram] | None = None,
) -> dict:
    """استخراج المسار المؤسسي الهرمي لمقرر دراسي (جامعة > كلية > قسم > برنامج > مقرر)."""
    if not course:
        return resolve_program_lineage(None, unit_map=unit_map) | {"course": None}
    if course_prog_map is None:
        course_prog_map = get_course_program_map([course.pk])
    prog = course_prog_map.get(course.pk)
    lineage = resolve_program_lineage(prog, unit_map=unit_map)
    if prog:
        lineage["course_label"] = f"{lineage['full_label']} ⟵ {course.course_code}"
    else:
        lineage["course_label"] = f"{course.course_code} — {course.arabic_name or course.english_name}"
    lineage["course"] = course
    return lineage


def get_unit_tree_choices() -> list[dict]:
    """إرجاع الوحدات الأكاديمية مرتبة شجرياً لعرضها في قوائم الاختيار."""
    units = list(AcademicUnit.objects.all().order_by("order", "pk"))
    by_parent: dict[int | None, list[AcademicUnit]] = {}
    existing_ids = {u.pk for u in units}
    for u in units:
        pid = u.parent_unit_id_id if u.parent_unit_id_id in existing_ids else None
        by_parent.setdefault(pid, []).append(u)

    ordered: list[dict] = []
    visited: set[int] = set()

    def _walk(parent_id, depth):
        for node in by_parent.get(parent_id, []):
            if node.pk in visited:
                continue
            visited.add(node.pk)
            indent = ("— " * depth) if depth > 0 else ""
            type_lbl = node.get_unit_type_2_display() or ""
            ordered.append({
                "unit": node,
                "depth": depth,
                "indent_label": f"{indent}{node.arabic_name}",
                "type_label": type_lbl,
            })
            _walk(node.pk, depth + 1)

    _walk(None, 0)
    return ordered


def get_actor_scope(staff: AcademicStaff | None, is_superuser: bool = False) -> dict:
    """
    تحديد السقف التنظيمي المسموح للمستخدم حسب دوره وموقعه في الهيكل الهرمي:
    - عميد الجودة أو المشرف العام: الجامعة كاملة.
    - ضابط الجودة: الكلية (وكل ما يتبعها من أقسام وبرامج).
    - رئيس القسم: القسم (وكل ما يتبعه من برامج ومقررات).
    - موصّف البرنامج: البرامج المسندة أو برامج وحدته.
    - أستاذ المقرر: المقررات المسندة فقط.
    """
    unit_map = {u.pk: u for u in AcademicUnit.objects.all()}
    inst = InstitutionProfile.get_active()
    if inst and inst.root_university_id:
        univ_unit = unit_map.get(inst.root_university_id, inst.root_university)
    else:
        univ_unit = next(
            (u for u in unit_map.values() if u.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY),
            None,
        )

    if is_superuser or (staff and staff.role == AcademicStaff.Role.QA_DEAN):
        root_unit = (staff.academic_unit if staff and staff.academic_unit else univ_unit)
        return {
            "is_unrestricted": True,
            "tier": "university",
            "scope_label": root_unit.arabic_name if root_unit else "الجامعة ككل",
            "root_unit": root_unit,
            "root_lineage": resolve_unit_lineage(root_unit, unit_map),
            "allowed_unit_ids": None,
            "allowed_programs_qs": AcademicProgram.objects.all(),
            "allowed_courses_qs": Course.objects.all(),
        }

    if not staff:
        return {
            "is_unrestricted": False,
            "tier": "course",
            "scope_label": "غير محدد",
            "root_unit": None,
            "root_lineage": resolve_unit_lineage(None, unit_map),
            "allowed_unit_ids": set(),
            "allowed_programs_qs": AcademicProgram.objects.none(),
            "allowed_courses_qs": Course.objects.none(),
        }

    unit = staff.academic_unit
    unit_lineage = resolve_unit_lineage(unit, unit_map)

    if staff.role == AcademicStaff.Role.QA_OFFICER:
        desc_ids = set(get_unit_descendant_ids(unit)) if unit else set()
        prog_q = Q()
        has_filter = False
        if desc_ids:
            prog_q |= Q(academic_unit_id_id__in=desc_ids)
            has_filter = True
        assigned_p_ids = list(staff.assigned_programs.values_list("pk", flat=True))
        if assigned_p_ids:
            prog_q |= Q(pk__in=assigned_p_ids)
            has_filter = True
        progs_qs = AcademicProgram.objects.filter(prog_q).distinct() if has_filter else AcademicProgram.objects.none()
        if not unit:
            tier = "faculty"
        elif unit.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY:
            tier = "university"
        elif unit.unit_type_2 == AcademicUnit.UnitType2.FACULTY:
            tier = "faculty"
        else:
            tier = "department"
        prog_courses_ids = list(
            get_courses_for_programs_qs(progs_qs.values_list("pk", flat=True)).values_list("pk", flat=True)
        )
        unit_courses_qs = Course.objects.filter(
            Q(pk__in=prog_courses_ids)
            | Q(course_specifications__instructor__academic_unit_id__in=desc_ids)
            | Q(instructors__academic_unit_id__in=desc_ids)
        ).distinct() if desc_ids else Course.objects.filter(pk__in=prog_courses_ids)
        return {
            "is_unrestricted": False,
            "tier": tier,
            "scope_label": unit.arabic_name if unit else "نطاق ضابط الجودة",
            "root_unit": unit,
            "root_lineage": unit_lineage,
            "allowed_unit_ids": desc_ids,
            "allowed_programs_qs": progs_qs,
            "allowed_courses_qs": unit_courses_qs,
        }

    if staff.role == AcademicStaff.Role.HEAD_OF_DEPARTMENT:
        desc_ids = set(get_unit_descendant_ids(unit)) if unit else set()
        prog_q = Q()
        has_filter = False
        if desc_ids:
            prog_q |= Q(academic_unit_id_id__in=desc_ids)
            has_filter = True
        assigned_p_ids = list(staff.assigned_programs.values_list("pk", flat=True))
        if assigned_p_ids:
            prog_q |= Q(pk__in=assigned_p_ids)
            has_filter = True
        progs_qs = AcademicProgram.objects.filter(prog_q).distinct() if has_filter else AcademicProgram.objects.none()
        tier = (
            "faculty"
            if (unit and unit.unit_type_2 == AcademicUnit.UnitType2.FACULTY)
            else "department"
        )
        prog_courses_ids = list(
            get_courses_for_programs_qs(progs_qs.values_list("pk", flat=True)).values_list("pk", flat=True)
        )
        unit_courses_qs = Course.objects.filter(
            Q(pk__in=prog_courses_ids)
            | Q(course_specifications__instructor__academic_unit_id__in=desc_ids)
            | Q(instructors__academic_unit_id__in=desc_ids)
        ).distinct() if desc_ids else Course.objects.filter(pk__in=prog_courses_ids)
        return {
            "is_unrestricted": False,
            "tier": tier,
            "scope_label": unit.arabic_name if unit else "نطاق القسم الأكاديمي",
            "root_unit": unit,
            "root_lineage": unit_lineage,
            "allowed_unit_ids": desc_ids,
            "allowed_programs_qs": progs_qs,
            "allowed_courses_qs": unit_courses_qs,
        }

    if staff.role == AcademicStaff.Role.PROGRAM_SPECIFIER:
        assigned_p_ids = list(staff.assigned_programs.values_list("pk", flat=True))
        if assigned_p_ids:
            progs_qs = AcademicProgram.objects.filter(pk__in=assigned_p_ids)
            desc_ids = {p.academic_unit_id_id for p in progs_qs if p.academic_unit_id_id}
        elif unit:
            desc_ids = set(get_unit_descendant_ids(unit))
            progs_qs = AcademicProgram.objects.filter(academic_unit_id_id__in=desc_ids)
        else:
            desc_ids = set()
            progs_qs = AcademicProgram.objects.none()
        return {
            "is_unrestricted": False,
            "tier": "program",
            "scope_label": unit.arabic_name if unit else "البرامج المسندة",
            "root_unit": unit,
            "root_lineage": unit_lineage,
            "allowed_unit_ids": desc_ids,
            "allowed_programs_qs": progs_qs,
            "allowed_courses_qs": get_courses_for_programs_qs(
                progs_qs.values_list("pk", flat=True)
            ),
        }

    # COURSE_INSTRUCTOR (default lowest tier)
    assigned_c_ids = list(
        Course.objects.filter(
            Q(instructors=staff) | Q(course_specifications__instructor=staff)
        )
        .values_list("pk", flat=True)
        .distinct()
    )
    courses_qs = Course.objects.filter(pk__in=assigned_c_ids)
    progs_qs = AcademicProgram.objects.filter(
        Q(study_plan__study_plan_offering__course_id__in=assigned_c_ids)
        | Q(domains__courses__pk__in=assigned_c_ids)
    ).distinct()
    return {
        "is_unrestricted": False,
        "tier": "course",
        "scope_label": unit.arabic_name if unit else "المقررات المسندة",
        "root_unit": unit,
        "root_lineage": unit_lineage,
        "allowed_unit_ids": set(get_unit_descendant_ids(unit)) if unit else set(),
        "allowed_programs_qs": progs_qs,
        "allowed_courses_qs": courses_qs,
    }


def is_program_in_scope(staff: AcademicStaff | None, program: AcademicProgram, user=None) -> bool:
    """التحقق من وقوع البرنامج الأكاديمي ضمن نطاق صلاحيات المستخدم."""
    is_super = bool(user and getattr(user, "is_superuser", False))
    scope = get_actor_scope(staff, is_superuser=is_super)
    if scope["is_unrestricted"]:
        return True
    return scope["allowed_programs_qs"].filter(pk=program.pk).exists()


def is_course_in_scope(staff: AcademicStaff | None, course: Course, user=None) -> bool:
    """التحقق من وقوع المقرر الدراسي ضمن نطاق صلاحيات المستخدم."""
    is_super = bool(user and getattr(user, "is_superuser", False))
    scope = get_actor_scope(staff, is_superuser=is_super)
    if scope["is_unrestricted"]:
        return True
    return scope["allowed_courses_qs"].filter(pk=course.pk).exists()


def _render_scope_forbidden(request, staff):
    from django.shortcuts import render
    from core.permissions import get_actor_home_url_name

    return render(
        request,
        "core/403_forbidden.html",
        {
            "staff": staff,
            "allowed_roles": (),
            "actor_home_url": reverse(get_actor_home_url_name(request.user)),
        },
        status=403,
    )


def assert_program_access(request, program: AcademicProgram | None):
    """حارس نطاق موحد لوثائق وطباعة وتصدير البرامج الأكاديمية."""
    if not request.user.is_authenticated:
        from django.shortcuts import redirect

        return redirect(f"{reverse('aqmas_login')}?next={request.path}")
    staff = getattr(request.user, "academic_staff", None)
    if (
        staff
        and staff.registration_status != AcademicStaff.RegistrationStatus.APPROVED
        and not request.user.is_superuser
    ):
        from django.shortcuts import redirect

        return redirect("pending_registration_status")
    if request.user.is_superuser:
        return None
    if not staff or (program is not None and not is_program_in_scope(staff, program, request.user)):
        return _render_scope_forbidden(request, staff)
    return None


def assert_course_access(request, course: Course | None):
    """حارس نطاق موحد لوثائق وتقارير وتصدير المقررات الدراسية."""
    if not request.user.is_authenticated:
        from django.shortcuts import redirect

        return redirect(f"{reverse('aqmas_login')}?next={request.path}")
    staff = getattr(request.user, "academic_staff", None)
    if (
        staff
        and staff.registration_status != AcademicStaff.RegistrationStatus.APPROVED
        and not request.user.is_superuser
    ):
        from django.shortcuts import redirect

        return redirect("pending_registration_status")
    if request.user.is_superuser:
        return None
    if not staff or (course is not None and not is_course_in_scope(staff, course, request.user)):
        return _render_scope_forbidden(request, staff)
    return None


def validate_role_unit_binding(
    role: str,
    unit: AcademicUnit | None,
    assigned_programs=None,
) -> tuple[bool, str | None, AcademicUnit | None]:
    """
    التحقق الوظيفي من توافق الدور الأكاديمي مع المستوى التنظيمي للوحدة الأكاديمية.
    يُرجع (صالح؟، رسالة الخطأ، الوحدة المعتمدة بعد الضبط التلقائي).
    """
    assigned_programs = list(assigned_programs or [])
    inst = InstitutionProfile.get_active()
    root_univ = (
        inst.root_university
        if inst and inst.root_university_id
        else AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY)
        .order_by("order", "pk")
        .first()
    )

    if role == AcademicStaff.Role.QA_DEAN:
        resolved_unit = unit or root_univ
        if resolved_unit and resolved_unit.unit_type_2 != AcademicUnit.UnitType2.UNIVERSITY:
            return (
                False,
                "دور المدير (Manager) يرتبط بوحدة الجامعة الجذر لتهيئة النظام وإدارة الهيكل.",
                unit,
            )
        return True, None, resolved_unit

    if role == AcademicStaff.Role.QA_OFFICER:
        resolved_unit = unit or root_univ
        if not resolved_unit or resolved_unit.unit_type_2 not in (
            AcademicUnit.UnitType2.UNIVERSITY,
            AcademicUnit.UnitType2.FACULTY,
            AcademicUnit.UnitType2.DEPARTMENT,
        ):
            return (
                False,
                "دور ضابط الجودة (Quality Officer) يرتبط بالجامعة أو كلية أو قسم محدد.",
                unit,
            )
        return True, None, resolved_unit

    if role == AcademicStaff.Role.HEAD_OF_DEPARTMENT:
        if not unit or unit.unit_type_2 not in (
            AcademicUnit.UnitType2.DEPARTMENT,
            AcademicUnit.UnitType2.FACULTY,
        ):
            return (
                False,
                "دور المراجع (Reviewer) يجب ربطه بقسم علمي أو كلية ضمن الهيكل.",
                unit,
            )
        return True, None, unit

    if role == AcademicStaff.Role.PROGRAM_SPECIFIER:
        if not unit and assigned_programs:
            unit = assigned_programs[0].academic_unit_id
        if not unit or unit.unit_type_2 not in (
            AcademicUnit.UnitType2.DEPARTMENT,
            AcademicUnit.UnitType2.FACULTY,
        ):
            return (
                False,
                "موصّف البرنامج يجب ربطه بقسم علمي أو ببرنامج أكاديمي محدد.",
                unit,
            )
        if not assigned_programs:
            return (
                False,
                "يجب إسناد برنامج أكاديمي واحد على الأقل لموصّف البرنامج.",
                unit,
            )
        desc_ids = set(get_unit_descendant_ids(unit))
        for prog in assigned_programs:
            if prog.academic_unit_id_id not in desc_ids:
                return (
                    False,
                    f"البرنامج ({prog.program_name}) لا يتبع الوحدة المختارة ({unit.arabic_name}).",
                    unit,
                )
        return True, None, unit

    if role == AcademicStaff.Role.COURSE_INSTRUCTOR:
        if not unit or unit.unit_type_2 not in (
            AcademicUnit.UnitType2.DEPARTMENT,
            AcademicUnit.UnitType2.FACULTY,
        ):
            return (
                False,
                "أستاذ المقرر يجب ربطه بقسم علمي (أو كلية) ضمن الهيكل.",
                unit,
            )
        return True, None, unit

    return False, "الدور الأكاديمي غير معروف.", unit


def hierarchy_query_params(request, extra: dict | None = None) -> dict[str, str]:
    """جمع معاملات التصفية الهرمية من GET أو POST لإبقاء الموقع الهرمي محفوظاً بعد أي إجراء."""
    src = request.POST if request.method == "POST" else request.GET
    params: dict[str, str] = {}
    for key in ("tab", "faculty_id", "department_id", "program_id"):
        val = (src.get(key) or request.GET.get(key) or "").strip()
        if val:
            params[key] = val
    if extra:
        for k, v in extra.items():
            if v is not None and str(v) != "":
                params[k] = str(v)
    return params


def _build_url_with_params(base_url: str, **params) -> str:
    clean = {k: str(v) for k, v in params.items() if v is not None and str(v) != ""}
    if not clean:
        return base_url
    return f"{base_url}?{urlencode(clean)}"


def _status_bucket(status_val: str) -> str:
    if status_val == ApprovalStatus.APPROVED:
        return "approved"
    if status_val in (
        ApprovalStatus.SUBMITTED_TO_HOD,
        ApprovalStatus.SUBMITTED_TO_QA_OFFICER,
        ApprovalStatus.SUBMITTED_TO_QA_DEAN,
        ApprovalStatus.UNDER_REVIEW,
    ):
        return "in_review"
    return "draft_or_returned"


def _summarize_programs_metrics(
    progs: list[AcademicProgram],
    specs_by_prog: dict[int, list[ProgramSpecification]],
    courses_by_prog: dict[int, set[int]],
    cspecs_by_course: dict[int, list[CourseSpecification]],
    active_plans_by_prog: dict[int, StudyPlan],
    errors_by_spec: dict[int, list[str]],
    pending_status_filter: str | None = None,
) -> dict:
    prog_ids = {p.pk for p in progs}
    course_ids: set[int] = set()
    specs_list: list[ProgramSpecification] = []
    for pid in prog_ids:
        course_ids.update(courses_by_prog.get(pid, set()))
        specs_list.extend(specs_by_prog.get(pid, []))

    cspecs_list: list[CourseSpecification] = []
    for cid in course_ids:
        cspecs_list.extend(cspecs_by_course.get(cid, []))

    approved_specs = sum(1 for s in specs_list if s.status == ApprovalStatus.APPROVED)
    approved_cspecs = sum(1 for cs in cspecs_list if cs.status == ApprovalStatus.APPROVED)
    total_ch = sum(
        float(active_plans_by_prog[pid].total_credit_hours or 0)
        for pid in prog_ids
        if pid in active_plans_by_prog
    )
    if pending_status_filter:
        action_needed = sum(1 for s in specs_list if s.status == pending_status_filter)
    else:
        action_needed = sum(1 for s in specs_list if _status_bucket(s.status) == "in_review")
    gate_issues = sum(len(errors_by_spec.get(s.pk, [])) for s in specs_list)

    return {
        "programs": len(progs),
        "courses": len(course_ids),
        "specs": len(specs_list),
        "approved_specs": approved_specs,
        "cspecs": len(cspecs_list),
        "approved_cspecs": approved_cspecs,
        "action_needed": action_needed,
        "gate_issues": gate_issues,
        "total_credit_hours": round(total_ch, 1),
    }


def build_hierarchy_dashboard_context(
    request,
    staff: AcademicStaff | None,
    active_tab: str = "inbox",
    base_url: str = "",
) -> dict:
    """
    بناء سياق لوحة القيادة الهرمي الموحد (الجامعة ⟵ الكليات ⟵ الأقسام ⟵ البرامج ⟵ المقررات والتوصيفات):
    يُستخدم في بوابات: عميد الجودة، ضابط الجودة، رئيس القسم، لوحة الحوكمة، ودليل الجودة الشامل.
    """
    is_super = bool(getattr(request.user, "is_superuser", False))
    scope = get_actor_scope(staff, is_superuser=is_super)
    unit_map = {u.pk: u for u in AcademicUnit.objects.all().order_by("order", "pk")}

    scoped_programs = list(
        scope["allowed_programs_qs"]
        .select_related("academic_unit_id__parent_unit_id__parent_unit_id")
        .order_by("program_code", "pk")
    )
    prog_lineages = {
        p.pk: resolve_program_lineage(p, unit_map=unit_map) for p in scoped_programs
    }

    # Pre-index faculties & departments available within actor's authorized subtree
    faculty_ids_in_scope: set[int] = set()
    dept_ids_in_scope: set[int] = set()
    for p in scoped_programs:
        lin = prog_lineages[p.pk]
        if lin["faculty"]:
            faculty_ids_in_scope.add(lin["faculty"].pk)
        if lin["department"]:
            dept_ids_in_scope.add(lin["department"].pk)
    if scope["allowed_unit_ids"] is None:
        for u in unit_map.values():
            if u.unit_type_2 == AcademicUnit.UnitType2.FACULTY:
                faculty_ids_in_scope.add(u.pk)
            elif u.unit_type_2 == AcademicUnit.UnitType2.DEPARTMENT:
                dept_ids_in_scope.add(u.pk)
    else:
        for uid in scope["allowed_unit_ids"]:
            u = unit_map.get(uid)
            if not u:
                continue
            if u.unit_type_2 == AcademicUnit.UnitType2.FACULTY:
                faculty_ids_in_scope.add(u.pk)
            elif u.unit_type_2 == AcademicUnit.UnitType2.DEPARTMENT:
                dept_ids_in_scope.add(u.pk)
                if u.parent_unit_id_id and unit_map.get(u.parent_unit_id_id):
                    par = unit_map[u.parent_unit_id_id]
                    if par.unit_type_2 == AcademicUnit.UnitType2.FACULTY:
                        faculty_ids_in_scope.add(par.pk)

    # Requested filters clamped strictly to authorized scope
    req_faculty_id = request.GET.get("faculty_id") or ""
    req_dept_id = request.GET.get("department_id") or ""
    req_prog_id = request.GET.get("program_id") or ""

    def _safe_int(val):
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    f_id = _safe_int(req_faculty_id)
    d_id = _safe_int(req_dept_id)
    p_id = _safe_int(req_prog_id)

    prog_by_id = {p.pk: p for p in scoped_programs}
    selected_program = prog_by_id.get(p_id) if p_id else None
    selected_department = unit_map.get(d_id) if (d_id and d_id in dept_ids_in_scope) else None
    selected_faculty = unit_map.get(f_id) if (f_id and f_id in faculty_ids_in_scope) else None

    # Enforce role locks cleanly
    is_faculty_locked = False
    is_department_locked = False
    if scope["tier"] == "faculty" and scope["root_unit"]:
        selected_faculty = scope["root_unit"]
        is_faculty_locked = True
    elif scope["tier"] == "department" and scope["root_unit"]:
        selected_department = scope["root_unit"]
        is_department_locked = True
        root_lin = scope["root_lineage"]
        if root_lin["faculty"]:
            selected_faculty = root_lin["faculty"]
            is_faculty_locked = True

    # Auto-align parent selection if deeper level chosen
    if selected_program:
        p_lin = prog_lineages[selected_program.pk]
        if not is_department_locked and p_lin["department"] and p_lin["department"].pk in dept_ids_in_scope:
            selected_department = p_lin["department"]
        if not is_faculty_locked and p_lin["faculty"] and p_lin["faculty"].pk in faculty_ids_in_scope:
            selected_faculty = p_lin["faculty"]
        # Ensure department/program don't conflict if department was switched independently
        if selected_department and p_lin["department"] and selected_department.pk != p_lin["department"].pk:
            selected_program = None
        elif selected_faculty and p_lin["faculty"] and selected_faculty.pk != p_lin["faculty"].pk:
            selected_program = None
    if selected_department and selected_faculty:
        d_lin = resolve_unit_lineage(selected_department, unit_map)
        if d_lin["faculty"] and d_lin["faculty"].pk != selected_faculty.pk:
            selected_department = None

    # Compute cascade selector options
    faculty_options = sorted(
        [unit_map[fid] for fid in faculty_ids_in_scope if fid in unit_map],
        key=lambda u: (u.order or 0, u.pk),
    )

    if selected_faculty:
        fac_desc = set(get_unit_descendant_ids(selected_faculty))
        department_options = sorted(
            [unit_map[did] for did in dept_ids_in_scope if did in unit_map and did in fac_desc],
            key=lambda u: (u.order or 0, u.pk),
        )
    else:
        department_options = sorted(
            [unit_map[did] for did in dept_ids_in_scope if did in unit_map],
            key=lambda u: (u.order or 0, u.pk),
        )

    if selected_department:
        dept_desc = set(get_unit_descendant_ids(selected_department))
        program_options = [p for p in scoped_programs if p.academic_unit_id_id in dept_desc]
    elif selected_faculty:
        fac_desc = set(get_unit_descendant_ids(selected_faculty))
        program_options = [p for p in scoped_programs if p.academic_unit_id_id in fac_desc]
    else:
        program_options = list(scoped_programs)

    # Focused subset of programs & courses
    if selected_program:
        focused_programs = [selected_program]
    else:
        focused_programs = list(program_options)

    focused_prog_ids = [p.pk for p in focused_programs]
    focused_unit_ids: set[int] = set()
    if selected_department:
        focused_unit_ids.update(get_unit_descendant_ids(selected_department))
    elif selected_faculty:
        focused_unit_ids.update(get_unit_descendant_ids(selected_faculty))
    else:
        if scope["allowed_unit_ids"] is None:
            focused_unit_ids.update(unit_map.keys())
        else:
            focused_unit_ids.update(scope["allowed_unit_ids"])
    for p in focused_programs:
        focused_unit_ids.add(p.academic_unit_id_id)

    # Batch-load all program specs, active plans, courses, course specs, assessments
    all_scoped_prog_ids = [p.pk for p in scoped_programs]
    all_specs = list(
        ProgramSpecification.objects.filter(academic_program_id_id__in=all_scoped_prog_ids)
        .select_related("academic_program_id__academic_unit_id")
        .order_by("pk")
    )
    specs_by_prog: dict[int, list[ProgramSpecification]] = {}
    errors_by_spec: dict[int, list[str]] = {}
    for ps in all_specs:
        ps.validation_errors = validate_program_specification(ps)
        ps.lineage = prog_lineages.get(ps.academic_program_id_id, {})
        specs_by_prog.setdefault(ps.academic_program_id_id, []).append(ps)
        errors_by_spec[ps.pk] = ps.validation_errors

    active_plans_by_prog: dict[int, StudyPlan] = {}
    for sp in StudyPlan.objects.filter(academic_program_id_id__in=all_scoped_prog_ids).order_by("-is_active", "pk"):
        if sp.academic_program_id_id not in active_plans_by_prog:
            active_plans_by_prog[sp.academic_program_id_id] = sp

    courses_by_prog: dict[int, set[int]] = {pid: set() for pid in all_scoped_prog_ids}
    all_course_ids: set[int] = set()
    for cid, pid in CourseOffering.objects.filter(
        study_plan__academic_program_id_id__in=all_scoped_prog_ids
    ).values_list("course_id", "study_plan__academic_program_id_id"):
        courses_by_prog.setdefault(pid, set()).add(cid)
        all_course_ids.add(cid)
    for cid, pid in Course.objects.filter(
        domain__academic_program_id_id__in=all_scoped_prog_ids
    ).values_list("pk", "domain__academic_program_id_id"):
        courses_by_prog.setdefault(pid, set()).add(cid)
        all_course_ids.add(cid)

    course_prog_map = get_course_program_map(list(all_course_ids)) if all_course_ids else {}
    all_cspecs = list(
        CourseSpecification.objects.filter(course_id_id__in=all_course_ids)
        .select_related("course_id", "instructor")
        .order_by("course_id__course_code", "pk")
    )
    cspecs_by_course: dict[int, list[CourseSpecification]] = {}
    for cs in all_cspecs:
        cs.validation_errors = validate_course_specification(cs)
        cs.lineage = resolve_course_lineage(cs.course_id, unit_map=unit_map, course_prog_map=course_prog_map)
        cspecs_by_course.setdefault(cs.course_id_id, []).append(cs)

    # Role-specific pending status badge hint for rollup cards (app1 & app2 only)
    pending_status_filter = None
    if staff:
        if staff.role == AcademicStaff.Role.HEAD_OF_DEPARTMENT:
            pending_status_filter = ApprovalStatus.SUBMITTED_TO_HOD
        elif staff.role == AcademicStaff.Role.QA_OFFICER:
            pending_status_filter = ApprovalStatus.SUBMITTED_TO_QA_OFFICER
        elif staff.role == AcademicStaff.Role.QA_DEAN:
            pending_status_filter = None

    # Determine Drill-Down Display Level & Cards
    tab_param = active_tab if active_tab else None
    if selected_program:
        hierarchy_level = "program"
    elif selected_department:
        hierarchy_level = "department"
    elif selected_faculty:
        hierarchy_level = "faculty"
    else:
        hierarchy_level = "university"

    drilldown_cards: list[dict] = []
    program_course_rows: list[dict] = []

    if hierarchy_level == "university":
        for fac in faculty_options:
            f_desc = set(get_unit_descendant_ids(fac))
            f_depts = [d for d in department_options if d.pk in f_desc]
            f_progs = [p for p in scoped_programs if p.academic_unit_id_id in f_desc]
            metrics = _summarize_programs_metrics(
                f_progs, specs_by_prog, courses_by_prog, cspecs_by_course,
                active_plans_by_prog, errors_by_spec, pending_status_filter
            )
            drilldown_cards.append({
                "kind": "faculty",
                "code": fac.code,
                "title": fac.arabic_name,
                "subtitle": f"{len(f_depts)} أقسام علمية • {metrics['programs']} برامج أكاديمية",
                "metrics": metrics,
                "url": _build_url_with_params(base_url, tab=tab_param, faculty_id=fac.pk),
                "action_label": "استعراض أقسام الكلية",
            })
        # Also include orphan/direct department programs if university has departments with no faculty parent
        no_fac_depts = [d for d in department_options if not resolve_unit_lineage(d, unit_map)["faculty"]]
        for dept in no_fac_depts:
            d_desc = set(get_unit_descendant_ids(dept))
            d_progs = [p for p in scoped_programs if p.academic_unit_id_id in d_desc]
            metrics = _summarize_programs_metrics(
                d_progs, specs_by_prog, courses_by_prog, cspecs_by_course,
                active_plans_by_prog, errors_by_spec, pending_status_filter
            )
            drilldown_cards.append({
                "kind": "department",
                "code": dept.code,
                "title": dept.arabic_name,
                "subtitle": f"قسم مباشر • {metrics['programs']} برامج",
                "metrics": metrics,
                "url": _build_url_with_params(base_url, tab=tab_param, department_id=dept.pk),
                "action_label": "استعراض برامج القسم",
            })

    elif hierarchy_level == "faculty":
        fac_id = selected_faculty.pk if selected_faculty else None
        for dept in department_options:
            d_desc = set(get_unit_descendant_ids(dept))
            d_progs = [p for p in program_options if p.academic_unit_id_id in d_desc]
            metrics = _summarize_programs_metrics(
                d_progs, specs_by_prog, courses_by_prog, cspecs_by_course,
                active_plans_by_prog, errors_by_spec, pending_status_filter
            )
            drilldown_cards.append({
                "kind": "department",
                "code": dept.code,
                "title": dept.arabic_name,
                "subtitle": f"{metrics['programs']} برامج أكاديمية • {metrics['courses']} مقرر",
                "metrics": metrics,
                "url": _build_url_with_params(base_url, tab=tab_param, faculty_id=fac_id, department_id=dept.pk),
                "action_label": "استعراض برامج القسم",
            })
        # Any programs linked straight to Faculty without a Department child
        direct_fac_progs = [p for p in program_options if p.academic_unit_id_id == fac_id]
        for prog in direct_fac_progs:
            metrics = _summarize_programs_metrics(
                [prog], specs_by_prog, courses_by_prog, cspecs_by_course,
                active_plans_by_prog, errors_by_spec, pending_status_filter
            )
            drilldown_cards.append({
                "kind": "program",
                "code": prog.program_code,
                "title": prog.program_name,
                "subtitle": f"{prog.degree_awarded} • {metrics['total_credit_hours']} ساعة",
                "metrics": metrics,
                "url": _build_url_with_params(base_url, tab=tab_param, faculty_id=fac_id, program_id=prog.pk),
                "action_label": "فتح ملف البرنامج ومقرراته",
            })

    elif hierarchy_level == "department":
        fac_id = selected_faculty.pk if selected_faculty else None
        dept_id = selected_department.pk if selected_department else None
        for prog in program_options:
            metrics = _summarize_programs_metrics(
                [prog], specs_by_prog, courses_by_prog, cspecs_by_course,
                active_plans_by_prog, errors_by_spec, pending_status_filter
            )
            active_sp = specs_by_prog.get(prog.pk, [None])[0]
            status_disp = active_sp.get_status_display() if active_sp else "لا توجد وثيقة توصيف"
            drilldown_cards.append({
                "kind": "program",
                "code": prog.program_code,
                "title": prog.program_name,
                "subtitle": f"{prog.degree_awarded} • {metrics['total_credit_hours']} س.م • {status_disp}",
                "metrics": metrics,
                "spec": active_sp,
                "program": prog,
                "url": _build_url_with_params(
                    base_url, tab=tab_param, faculty_id=fac_id, department_id=dept_id, program_id=prog.pk
                ),
                "action_label": "الدخول لمقررات ووثائق البرنامج",
            })

    elif hierarchy_level == "program" and selected_program:
        p_courses_ids = courses_by_prog.get(selected_program.pk, set())
        prog_courses = list(
            Course.objects.filter(pk__in=p_courses_ids)
            .select_related("domain")
            .order_by("level_number", "semester_number", "course_code")
        )
        asmt_by_course: dict[int, SingleAssessment] = {}
        for a in SingleAssessment.objects.filter(course_id_id__in=p_courses_ids).order_by("pk"):
            asmt_by_course.setdefault(a.course_id_id, a)
        for c in prog_courses:
            cs = cspecs_by_course.get(c.pk, [None])[0]
            program_course_rows.append({
                "course": c,
                "course_spec": cs,
                "assessment": asmt_by_course.get(c.pk),
            })

    # Focused querysets filtered cleanly to focused_programs / focused_courses
    focused_course_ids: set[int] = set()
    for pid in focused_prog_ids:
        focused_course_ids.update(courses_by_prog.get(pid, set()))

    filtered_program_specs = [
        ps for pid in focused_prog_ids for ps in specs_by_prog.get(pid, [])
    ]
    filtered_program_specs.sort(key=lambda x: x.pk)

    filtered_course_specs = [
        cs for cs in all_cspecs if cs.course_id_id in focused_course_ids
    ]

    assessments_qs = (
        SingleAssessment.objects.filter(
            Q(academic_program_id_id__in=focused_prog_ids)
            | Q(course_id_id__in=focused_course_ids)
        )
        .select_related("course_id", "academic_year_id", "academic_term_id", "professor_id", "academic_program_id")
        .distinct()
        .order_by("pk")
    )
    filtered_assessments = list(assessments_qs)
    for asmt in filtered_assessments:
        asmt.validation_errors = validate_assessment(asmt)
        asmt.lineage = resolve_course_lineage(asmt.course_id, unit_map=unit_map, course_prog_map=course_prog_map)

    # Filtered Audit Logs scoped strictly to current hierarchy focus
    focused_spec_ids = {ps.pk for ps in filtered_program_specs}
    focused_cspec_ids = {cs.pk for cs in filtered_course_specs}
    scoped_staff_ids = set(
        AcademicStaff.objects.filter(academic_unit_id__in=focused_unit_ids).values_list("pk", flat=True)
    )
    audit_q = (
        Q(document_type=WorkflowAuditLog.DocumentType.PROGRAM_SPEC, document_id__in=focused_spec_ids)
        | Q(document_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION, document_id__in=scoped_staff_ids)
        | Q(document_type=WorkflowAuditLog.DocumentType.SYSTEM_INIT)
    )
    filtered_audit_logs = list(
        WorkflowAuditLog.objects.filter(audit_q).select_related("actor")[:50]
    )

    # Staff & Courses for HOD assignments grouped cleanly by Program
    branch_unit_ids = set(focused_unit_ids)
    if selected_faculty:
        branch_unit_ids.update(get_unit_descendant_ids(selected_faculty))
    elif scope["root_lineage"].get("faculty"):
        branch_unit_ids.update(get_unit_descendant_ids(scope["root_lineage"]["faculty"]))

    instructors_qs = AcademicStaff.objects.filter(
        role__in=(
            AcademicStaff.Role.COURSE_INSTRUCTOR,
            AcademicStaff.Role.PROGRAM_SPECIFIER,
            AcademicStaff.Role.HEAD_OF_DEPARTMENT,
        )
    )
    if branch_unit_ids:
        instructors_qs = instructors_qs.filter(
            Q(academic_unit_id__in=branch_unit_ids)
            | Q(assigned_programs__in=focused_programs)
            | Q(assigned_courses__pk__in=focused_course_ids)
        ).distinct()
    instructors = list(instructors_qs.order_by("full_name"))

    all_courses = list(
        Course.objects.filter(pk__in=focused_course_ids).order_by("level_number", "semester_number", "course_code")
    )
    course_lookup = {c.pk: c for c in all_courses}
    courses_grouped_by_program = []
    for p in focused_programs:
        p_cids = courses_by_prog.get(p.pk, set())
        p_courses = sorted(
            [course_lookup[cid] for cid in p_cids if cid in course_lookup],
            key=lambda c: (c.level_number or 0, c.semester_number or 0, c.course_code),
        )
        if p_courses:
            courses_grouped_by_program.append({"program": p, "courses": p_courses})

    # Interactive Breadcrumb
    breadcrumb = []
    if scope["tier"] == "university":
        breadcrumb.append({
            "label": scope["root_unit"].arabic_name if scope["root_unit"] else "الجامعة ككل",
            "url": _build_url_with_params(base_url, tab=tab_param),
            "is_current": hierarchy_level == "university",
            "tier": "الجامعة",
        })
    if selected_faculty:
        breadcrumb.append({
            "label": selected_faculty.arabic_name,
            "url": _build_url_with_params(base_url, tab=tab_param, faculty_id=selected_faculty.pk),
            "is_current": hierarchy_level == "faculty",
            "tier": "الكلية",
        })
    if selected_department:
        breadcrumb.append({
            "label": selected_department.arabic_name,
            "url": _build_url_with_params(
                base_url,
                tab=tab_param,
                faculty_id=selected_faculty.pk if selected_faculty else None,
                department_id=selected_department.pk,
            ),
            "is_current": hierarchy_level == "department",
            "tier": "القسم",
        })
    if selected_program:
        breadcrumb.append({
            "label": f"{selected_program.program_name} ({selected_program.program_code})",
            "url": _build_url_with_params(
                base_url,
                tab=tab_param,
                faculty_id=selected_faculty.pk if selected_faculty else None,
                department_id=selected_department.pk if selected_department else None,
                program_id=selected_program.pk,
            ),
            "is_current": True,
            "tier": "البرنامج",
        })

    # Summary KPIs for the current focus node
    summary_metrics = _summarize_programs_metrics(
        focused_programs, specs_by_prog, courses_by_prog, cspecs_by_course,
        active_plans_by_prog, errors_by_spec, pending_status_filter
    )
    visible_faculties_count = len(faculty_options) if not selected_faculty else 1
    visible_depts_count = len(department_options) if not selected_department else 1
    hierarchy_kpis = {
        **summary_metrics,
        "faculties": visible_faculties_count,
        "departments": visible_depts_count,
    }

    preserved_params = {
        "faculty_id": str(selected_faculty.pk) if selected_faculty else "",
        "department_id": str(selected_department.pk) if selected_department else "",
        "program_id": str(selected_program.pk) if selected_program else "",
    }
    qs_pairs = {k: v for k, v in preserved_params.items() if v}
    hierarchy_qs_suffix = f"&{urlencode(qs_pairs)}" if qs_pairs else ""
    reset_url = _build_url_with_params(base_url, tab=tab_param)

    return {
        "active_tab": active_tab,
        "hierarchy_base_url": base_url,
        "hierarchy_reset_url": reset_url,
        "hierarchy_qs_suffix": hierarchy_qs_suffix,
        "hierarchy_preserved_params": preserved_params,
        "actor_scope": scope,
        "hierarchy_level": hierarchy_level,
        "breadcrumb": breadcrumb,
        "is_faculty_locked": is_faculty_locked,
        "is_department_locked": is_department_locked,
        "faculty_options": faculty_options,
        "department_options": department_options,
        "program_options": program_options,
        "selected_faculty": selected_faculty,
        "selected_department": selected_department,
        "selected_program": selected_program,
        "drilldown_cards": drilldown_cards,
        "program_course_rows": program_course_rows,
        "hierarchy_kpis": hierarchy_kpis,
        "focused_unit_ids": focused_unit_ids,
        "focused_programs": focused_programs,
        "program_specs": filtered_program_specs,
        "course_specs": filtered_course_specs,
        "assessments": filtered_assessments,
        "audit_logs": filtered_audit_logs,
        "instructors": instructors,
        "all_courses": all_courses,
        "courses_grouped_by_program": courses_grouped_by_program,
    }


def build_specifier_hierarchy_portfolio(
    scoped_specs: list[ProgramSpecification],
    scoped_programs: list[AcademicProgram] | None = None,
    current_step: str = "1",
) -> list[dict]:
    """
    تنظيم محفظة البرامج المسندة لموصّف البرنامج هرمياً: الكلية ⟵ القسم ⟵ البرنامج ⟵ وثيقة التوصيف.
    """
    unit_map = {u.pk: u for u in AcademicUnit.objects.all()}
    specs_by_prog: dict[int, list[ProgramSpecification]] = {}
    for ps in scoped_specs:
        specs_by_prog.setdefault(ps.academic_program_id_id, []).append(ps)

    programs = list(scoped_programs) if scoped_programs is not None else []
    seen_pids = {p.pk for p in programs}
    for ps in scoped_specs:
        if ps.academic_program_id_id not in seen_pids:
            programs.append(ps.academic_program_id)
            seen_pids.add(ps.academic_program_id_id)

    grouped: dict[tuple, dict] = {}
    for prog in programs:
        lin = resolve_program_lineage(prog, unit_map=unit_map)
        fac_name = lin["faculty"].arabic_name if lin["faculty"] else "الكليات والوحدات"
        dept_name = lin["department"].arabic_name if lin["department"] else (
            prog.academic_unit_id.arabic_name if prog.academic_unit_id else "الأقسام"
        )
        grp_key = (
            lin["faculty"].pk if lin["faculty"] else 0,
            lin["department"].pk if lin["department"] else 0,
        )
        if grp_key not in grouped:
            grouped[grp_key] = {
                "faculty_name": fac_name,
                "department_name": dept_name,
                "items": [],
            }
        prog_specs = specs_by_prog.get(prog.pk, [])
        primary_spec = prog_specs[0] if prog_specs else None
        grouped[grp_key]["items"].append({
            "program": prog,
            "spec": primary_spec,
            "all_specs": prog_specs,
            "workspace_url": (
                f"{reverse('program_workspace', args=[primary_spec.pk])}?step={current_step}"
                if primary_spec
                else reverse("admin:app2_programspecification_add")
            ),
        })
    return list(grouped.values())


def build_instructor_course_hierarchy(
    course_specs: list[CourseSpecification],
    current_step: str = "1",
) -> list[dict]:
    """
    تنظيم مقررات الأستاذ هرمياً حسب الكلية والقسم والبرنامج الأكاديمي.
    """
    if not course_specs:
        return []
    unit_map = {u.pk: u for u in AcademicUnit.objects.all()}
    course_ids = [cs.course_id_id for cs in course_specs]
    course_prog_map = get_course_program_map(course_ids)

    grouped: dict[int, dict] = {}
    for cs in course_specs:
        lin = resolve_course_lineage(cs.course_id, unit_map=unit_map, course_prog_map=course_prog_map)
        cs.lineage = lin
        prog = lin.get("program")
        prog_key = prog.pk if prog else 0
        if prog_key not in grouped:
            grouped[prog_key] = {
                "program": prog,
                "program_label": lin.get("full_label") or "مقررات عامة غير مسكنة في برنامج",
                "course_specs": [],
            }
        grouped[prog_key]["course_specs"].append({
            "spec": cs,
            "url": f"{reverse('course_workspace', args=[cs.pk])}?step={current_step}",
        })
    return list(grouped.values())
