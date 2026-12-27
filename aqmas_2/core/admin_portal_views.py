"""
بوابة مدير النظام المركزية (/manage/):
إدارة الهوية المؤسسية (SSOT)، الهيكل الأكاديمي (الجامعة ➔ الكليات ➔ الأقسام + الأهداف والعمداء)،
البرامج الأكاديمية، وحسابات المستخدمين والأدوار وتحديد نطاق الوحدة الأكاديمية وإسناد الموصّفين.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from academic_structure.models import (
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    Course,
)
from core.context_processors import get_ssot_context, resolve_active_university
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    InstitutionProfile,
    WorkflowNotification,
)
from core.permissions import get_user_role_profile
from program_specs.models import ProgramSpecification

User = get_user_model()


def _require_manager(request):
    role_prof = get_user_role_profile(request.user)
    if not role_prof["is_manager"]:
        messages.error(request, "هذه البوابة مخصصة لمدير النظام / الإشراف الأكاديمي فقط.")
        return None, redirect(role_prof["home_url"])
    return role_prof, None


def _handle_ssot_post(request, tab_url: str):
    inst = InstitutionProfile.get_active()
    if inst is None:
        inst = InstitutionProfile(singleton_key=1, created_by=request.user)

    inst.university_code = (request.POST.get("university_code") or inst.university_code or "UNIV").strip()[:20]
    inst.university_name_ar = (request.POST.get("university_name_ar") or "").strip()[:200]
    inst.university_name_en = (request.POST.get("university_name_en") or "").strip()[:200]
    inst.qa_center_name_ar = (request.POST.get("qa_center_name_ar") or "مركز التطوير وضمان الجودة").strip()[:200]
    inst.qa_center_name_en = (request.POST.get("qa_center_name_en") or "").strip()[:200]
    inst.qa_dean_name = (request.POST.get("qa_dean_name") or "").strip()[:150]
    inst.country_name_ar = (request.POST.get("country_name_ar") or "الجمهورية اليمنية").strip()[:150]
    inst.country_name_en = (request.POST.get("country_name_en") or "Republic of Yemen").strip()[:150]
    inst.ministry_name_ar = (request.POST.get("ministry_name_ar") or "وزارة التعليم العالي والبحث العلمي").strip()[:200]
    inst.ministry_name_en = (request.POST.get("ministry_name_en") or "Ministry of Higher Education & Scientific Research").strip()[:200]
    inst.accreditation_council_ar = (request.POST.get("accreditation_council_ar") or "مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)").strip()[:200]
    inst.accreditation_council_en = (request.POST.get("accreditation_council_en") or "Council for Accreditation & Quality Assurance").strip()[:200]
    inst.campus_address = (request.POST.get("campus_address") or "").strip()[:255]
    inst.official_phone = (request.POST.get("official_phone") or "").strip()[:40]
    inst.website_url = (request.POST.get("website_url") or "").strip()[:200]
    inst.email_domain = (request.POST.get("email_domain") or "").strip()[:120]
    inst.active_academic_year = (request.POST.get("active_academic_year") or "").strip()[:20]

    if request.POST.get("clear_university_logo") == "1":
        inst.university_logo = None
    if request.FILES.get("university_logo"):
        inst.university_logo = request.FILES["university_logo"]
    if request.POST.get("clear_ministry_logo") == "1":
        inst.ministry_logo = None
    if request.FILES.get("ministry_logo"):
        inst.ministry_logo = request.FILES["ministry_logo"]

    inst.is_initialized = True
    if not inst.initialized_at:
        inst.initialized_at = timezone.now()
    if not inst.initialized_by_id:
        inst.initialized_by = request.user
    inst.updated_by = request.user

    univ_vision = (request.POST.get("univ_vision") or "").strip() if "univ_vision" in request.POST else None
    univ_mission = (request.POST.get("univ_mission") or "").strip() if "univ_mission" in request.POST else None
    univ_values = (request.POST.get("univ_values") or "").strip() if "univ_values" in request.POST else None
    has_univ_head = "univ_head_name" in request.POST
    univ_head = (request.POST.get("univ_head_name") or "").strip() if has_univ_head else ""

    with transaction.atomic():
        inst.save()
        univ = inst.sync_root_university(
            vision=univ_vision,
            mission=univ_mission,
            values=univ_values,
        )
        if univ and has_univ_head:
            univ.head_name = univ_head[:150]
            univ.updated_by = request.user
            univ.save(update_fields=["head_name", "updated_by", "updated"])

    messages.success(request, "تم حفظ بيانات الهوية المؤسسية المركزية (SSOT) ومزامنة الجامعة الجذر بنجاح.")
    return redirect(tab_url)


def _creates_unit_cycle(unit: AcademicUnit, candidate_parent: AcademicUnit | None) -> bool:
    """التحقق من عدم حدوث دورة هرمية (مباشرة أو متعددة المستويات) عند تغيير الوحدة الأب."""
    curr = candidate_parent
    visited: set[int] = set()
    while curr is not None and curr.pk not in visited:
        if curr.pk == unit.pk:
            return True
        visited.add(curr.pk)
        curr = curr.parent_unit_id
    return False


def _handle_hierarchy_post(request, action: str, tab_url: str):
    if action == "save_unit":
        unit_id = (request.POST.get("unit_id") or "").strip()
        code = re.sub(r"\s+", "_", (request.POST.get("code") or "").strip().upper())[:20]
        ar_name = (request.POST.get("arabic_name") or "").strip()[:150]
        en_name = (request.POST.get("english_name") or ar_name).strip()[:150]
        unit_type_1 = (request.POST.get("unit_type_1") or AcademicUnit.UnitType1.ACADEMIC).strip()
        unit_type_2 = (request.POST.get("unit_type_2") or AcademicUnit.UnitType2.DEPARTMENT).strip()
        parent_raw = (request.POST.get("parent_unit_id") or "").strip()
        has_head_name = "head_name" in request.POST
        has_vision = "vision" in request.POST
        has_mission = "mission" in request.POST
        has_values = "values" in request.POST
        head_name = (request.POST.get("head_name") or "").strip()[:150]
        vision = (request.POST.get("vision") or "").strip()
        mission = (request.POST.get("mission") or "").strip()
        values = (request.POST.get("values") or "").strip()

        if not code or not ar_name:
            messages.warning(request, "يرجى إدخال رمز الوحدة الأكاديمية واسمها بالعربية.")
            return redirect(tab_url)

        parent_unit = AcademicUnit.objects.filter(pk=int(parent_raw)).first() if parent_raw.isdigit() else None
        if unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY:
            parent_unit = None

        try:
            with transaction.atomic():
                if unit_id.isdigit():
                    unit = get_object_or_404(AcademicUnit, pk=int(unit_id))
                    if _creates_unit_cycle(unit, parent_unit):
                        messages.error(
                            request,
                            "لا يمكن ربط الوحدة الأكاديمية بنفسها أو بإحدى وحداتها الفرعية (دورة هرمية غير مسموحة).",
                        )
                        return redirect(tab_url)
                    unit.code = code
                    unit.arabic_name = ar_name
                    unit.english_name = en_name
                    unit.unit_type_1 = unit_type_1
                    unit.unit_type_2 = unit_type_2
                    unit.parent_unit_id = parent_unit
                    if has_head_name:
                        unit.head_name = head_name
                    if has_vision:
                        unit.vision = vision
                    if has_mission:
                        unit.mission = mission
                    if has_values:
                        unit.values = values
                    unit.updated_by = request.user
                    unit.full_clean()
                    unit.save()
                    messages.success(request, f"تم تحديث الوحدة الأكاديمية ({unit.arabic_name}) بنجاح.")
                else:
                    unit = AcademicUnit(
                        code=code,
                        arabic_name=ar_name,
                        english_name=en_name,
                        unit_type_1=unit_type_1,
                        unit_type_2=unit_type_2,
                        parent_unit_id=parent_unit,
                        head_name=head_name,
                        vision=vision,
                        mission=mission,
                        values=values,
                        created_by=request.user,
                        updated_by=request.user,
                    )
                    unit.full_clean()
                    unit.save()
                    messages.success(request, f"تم إنشاء الوحدة الأكاديمية ({unit.arabic_name}) وإضافتها للهيكل بنجاح.")
        except ValidationError as exc:
            err_txt = " ؛ ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
            messages.error(request, f"تعذر حفظ الوحدة الأكاديمية: {err_txt}")
        except IntegrityError:
            messages.error(request, f"رمز الوحدة ({code}) مستخدم مسبقاً؛ يرجى اختيار رمز فريد آخر.")
        return redirect(tab_url)

    if action == "delete_unit":
        unit_id_raw = (request.POST.get("unit_id") or "").strip()
        if not unit_id_raw.isdigit():
            messages.error(request, "معرّف الوحدة الأكاديمية غير صالح.")
            return redirect(tab_url)
        unit = get_object_or_404(AcademicUnit, pk=int(unit_id_raw))
        name = unit.arabic_name
        try:
            unit.delete()
            messages.info(request, f"تم حذف الوحدة ({name}) من الهيكل الأكاديمي.")
        except ProtectedError:
            messages.error(
                request,
                f"لا يمكن حذف الوحدة ({name}) لأنها مرتبطة بأقسام فرعية أو برامج أكاديمية أو كادر أو أهداف.",
            )
        return redirect(tab_url)

    if action == "save_unit_objective":
        unit_raw = (request.POST.get("academic_unit_id") or "").strip()
        if not unit_raw.isdigit():
            messages.error(request, "معرّف الوحدة الأكاديمية غير صالح.")
            return redirect(tab_url)
        unit = get_object_or_404(AcademicUnit, pk=int(unit_raw))
        obj_id = (request.POST.get("objective_id") or "").strip()
        obj_code = (request.POST.get("objective_code") or "").strip().upper()[:20]
        obj_text = (request.POST.get("objective_text") or "").strip()
        if not obj_text:
            messages.warning(request, "يرجى كتابة نص هدف الوحدة الأكاديمية.")
            return redirect(tab_url)

        if not obj_code:
            idx = AcademicUnitObjective.objects.filter(academic_unit_id=unit).count() + 1
            while AcademicUnitObjective.objects.filter(
                academic_unit_id=unit, objective_code=f"G{idx}"
            ).exists():
                idx += 1
            obj_code = f"G{idx}"

        try:
            if obj_id.isdigit():
                uo = get_object_or_404(AcademicUnitObjective, pk=int(obj_id), academic_unit_id=unit)
                uo.objective_code = obj_code
                uo.objective_text = obj_text
                uo.updated_by = request.user
                uo.save()
            else:
                AcademicUnitObjective.objects.create(
                    academic_unit_id=unit,
                    objective_code=obj_code,
                    objective_text=obj_text,
                    created_by=request.user,
                    updated_by=request.user,
                )
            messages.success(request, f"تم حفظ هدف الوحدة ({unit.arabic_name} — {obj_code}) بنجاح.")
        except IntegrityError:
            messages.error(request, f"رمز الهدف ({obj_code}) مكرر داخل نفس الوحدة.")
        return redirect(tab_url)

    if action == "delete_unit_objective":
        obj_id_raw = (request.POST.get("objective_id") or "").strip()
        if not obj_id_raw.isdigit():
            messages.error(request, "معرّف هدف الوحدة غير صالح.")
            return redirect(tab_url)
        uo = get_object_or_404(AcademicUnitObjective, pk=int(obj_id_raw))
        uo.delete()
        messages.info(request, "تم حذف هدف الوحدة الأكاديمية.")
        return redirect(tab_url)

    return redirect(tab_url)


_DEGREE_TYPE_ALIASES = {
    "bachelor": ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
    "master": ProgramSpecification.DegreeTypes.MASTERS,
    "phd": ProgramSpecification.DegreeTypes.DOCTORATE,
    "higher_diploma": ProgramSpecification.DegreeTypes.HIGHER_DIPLOMA,
}


def _resolve_degree_type(raw_val: str) -> str:
    cleaned = (raw_val or "").strip()
    mapped = _DEGREE_TYPE_ALIASES.get(cleaned, cleaned)
    if mapped in set(ProgramSpecification.DegreeTypes.values):
        return mapped
    return ProgramSpecification.DegreeTypes.BACHELORS_DEGREE


def _handle_programs_post(request, action: str, tab_url: str, role_prof: dict):
    if action == "save_program":
        prog_id = (request.POST.get("program_id") or "").strip()
        dept_raw = (request.POST.get("academic_unit_id") or "").strip()
        code = re.sub(r"\s+", "_", (request.POST.get("program_code") or "").strip().upper())[:20]
        name = (request.POST.get("program_name") or "").strip()[:150]
        degree = (request.POST.get("degree_awarded") or "بكالوريوس العلوم").strip()[:150]
        degree_type_val = _resolve_degree_type(request.POST.get("degree_type") or "")
        dur_raw = (request.POST.get("duration_years") or "4").strip()
        pass_raw = (request.POST.get("passing_grade") or "50").strip()
        target_ch_raw = (request.POST.get("target_credit_hours") or "").strip()
        academic_year = (request.POST.get("academic_year") or "").strip()[:20]
        open_initial = request.POST.get("open_initial_spec") == "1"

        if not dept_raw.isdigit() or not code or not name:
            messages.warning(request, "يرجى اختيار القسم الأكاديمي وإدخال رمز واسم البرنامج.")
            return redirect(tab_url)

        dept = get_object_or_404(AcademicUnit, pk=int(dept_raw))
        dur_years = max(1, min(8, int(dur_raw))) if dur_raw.isdigit() else 4
        try:
            pass_grade = Decimal(pass_raw)
        except (InvalidOperation, ValueError):
            pass_grade = Decimal("50.00")

        try:
            target_ch = Decimal(target_ch_raw) if target_ch_raw else None
        except (InvalidOperation, ValueError):
            target_ch = None

        inst = InstitutionProfile.get_active()
        if not academic_year and inst and inst.active_academic_year:
            academic_year = inst.active_academic_year

        try:
            with transaction.atomic():
                if prog_id.isdigit():
                    prog = get_object_or_404(AcademicProgram, pk=int(prog_id))
                    prog.academic_unit_id = dept
                    prog.program_code = code
                    prog.program_name = name
                    prog.degree_awarded = degree
                    prog.duration_years = dur_years
                    prog.passing_grade = pass_grade
                    prog.updated_by = request.user
                    prog.full_clean()
                    prog.save()
                    msg = f"تم تحديث البرنامج الأكاديمي ({prog.program_name}) بنجاح."
                else:
                    prog = AcademicProgram(
                        academic_unit_id=dept,
                        program_code=code,
                        program_name=name,
                        degree_awarded=degree,
                        duration_years=dur_years,
                        passing_grade=pass_grade,
                        created_by=request.user,
                        updated_by=request.user,
                    )
                    prog.full_clean()
                    prog.save()
                    if open_initial:
                        ProgramSpecification.objects.create(
                            academic_program_id=prog,
                            version_number=1,
                            academic_year=academic_year,
                            status=ApprovalStatus.DRAFT,
                            is_active=True,
                            degree_type=degree_type_val,
                            study_system=ProgramSpecification.StudySystems.SEMESTER,
                            attendance_system=ProgramSpecification.AttendanceSystems.COMPULSORY,
                            duration_semesters=dur_years * 2,
                            target_credit_hours=target_ch,
                            passing_grade=pass_grade,
                            created_by=request.user,
                            updated_by=request.user,
                        )
                    msg = f"تم إنشاء البرنامج الأكاديمي ({prog.program_name}) تحت قسم ({dept.arabic_name}) بنجاح."

            messages.success(request, msg)
        except ValidationError as exc:
            err_txt = " ؛ ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
            messages.error(request, f"تعذر حفظ البرنامج الأكاديمي: {err_txt}")
        except IntegrityError:
            messages.error(request, f"يوجد برنامج مسجّل مسبقاً بالرمز ({code}) داخل الجامعة أو القسم.")
        return redirect(tab_url)

    if action == "delete_program":
        prog_id_raw = (request.POST.get("program_id") or "").strip()
        if not prog_id_raw.isdigit():
            messages.error(request, "معرّف البرنامج غير صالح.")
            return redirect(tab_url)
        prog = get_object_or_404(AcademicProgram, pk=int(prog_id_raw))
        name = prog.program_name
        try:
            prog.delete()
            messages.info(request, f"تم حذف البرنامج ({name}).")
        except ProtectedError:
            messages.error(
                request,
                f"لا يمكن حذف البرنامج ({name}) لوجود وثائق توصيف أو خطط دراسية مرتبطة به.",
            )
        return redirect(tab_url)

    return redirect(tab_url)


def _sync_staff_assignments(
    request,
    staff: AcademicStaff,
    role_prof: dict,
    *,
    assigned_prog_ids: list[int],
    sync_programs: bool,
    assigned_course_ids: list[int],
    sync_courses: bool,
):
    """مزامنة إسناد البرامج والمقررات في مكان واحد مع التطبيع حسب الدور وإرسال الإشعارات."""
    sender_staff = role_prof.get("staff")

    if staff.role in (
        AcademicStaff.Role.QA_DEAN,
        AcademicStaff.Role.QA_OFFICER,
        AcademicStaff.Role.COURSE_INSTRUCTOR,
    ):
        staff.assigned_programs.clear()
    elif sync_programs or assigned_prog_ids:
        prev_prog_ids = set(staff.assigned_programs.values_list("pk", flat=True))
        progs = list(
            AcademicProgram.objects.filter(pk__in=assigned_prog_ids).select_related("academic_unit_id")
        )
        staff.assigned_programs.set(progs)
        if staff.role == AcademicStaff.Role.PROGRAM_SPECIFIER:
            if not staff.academic_unit_id and progs and progs[0].academic_unit_id_id:
                staff.academic_unit = progs[0].academic_unit_id
                staff.save(update_fields=["academic_unit", "updated"])
            for prog in progs:
                if prog.pk not in prev_prog_ids:
                    dept_lbl = prog.academic_unit_id.arabic_name if prog.academic_unit_id else ""
                    WorkflowNotification.objects.create(
                        recipient=staff,
                        sender=sender_staff,
                        category=WorkflowNotification.Category.ASSIGNMENT,
                        title=f"إسناد توصيف برنامج: {prog.program_code}",
                        message=(
                            f"تم إسناد توصيف برنامج «{prog.program_name}» ({dept_lbl}) إليك من قِبل مدير النظام."
                            if dept_lbl
                            else f"تم إسناد توصيف برنامج «{prog.program_name}» إليك من قِبل مدير النظام."
                        ),
                        action_url=reverse("program_specs:dashboard"),
                        created_by=request.user,
                        updated_by=request.user,
                    )

    if sync_courses or assigned_course_ids:
        prev_course_ids = set(staff.assigned_courses.values_list("pk", flat=True))
        courses = list(Course.objects.filter(pk__in=assigned_course_ids))
        staff.assigned_courses.set(courses)
        for crs in courses:
            if crs.pk not in prev_course_ids:
                WorkflowNotification.objects.create(
                    recipient=staff,
                    sender=sender_staff,
                    category=WorkflowNotification.Category.ASSIGNMENT,
                    title=f"إسناد مقرر دراسي: {crs.course_code}",
                    message=f"تم إسناد المقرر «{crs.arabic_name or crs.english_name or crs.course_code}» إليك من قِبل مدير النظام.",
                    action_url=reverse("academic_structure:programs_hub"),
                    created_by=request.user,
                    updated_by=request.user,
                )


def _handle_staff_post(request, action: str, tab_url: str, role_prof: dict):
    if action == "save_staff_user":
        staff_id = (request.POST.get("staff_id") or "").strip()
        username = (request.POST.get("username") or "").strip()
        password = (request.POST.get("password") or "").strip()
        has_email = "email" in request.POST
        has_academic_rank = "academic_rank" in request.POST
        has_qualification = "qualification" in request.POST
        has_specialization = "specialization" in request.POST
        has_phone = "phone" in request.POST
        has_office_location = "office_location" in request.POST
        email = (request.POST.get("email") or "").strip()
        full_name = (request.POST.get("full_name") or "").strip()[:150]
        academic_rank = (request.POST.get("academic_rank") or "").strip()[:80]
        qualification = (request.POST.get("qualification") or "").strip()[:100]
        specialization = (request.POST.get("specialization") or "").strip()[:150]
        phone = (request.POST.get("phone") or "").strip()[:20]
        office_location = (request.POST.get("office_location") or "").strip()[:150]
        role = (request.POST.get("role") or AcademicStaff.Role.PROGRAM_SPECIFIER).strip()
        if role not in dict(AcademicStaff.Role.choices):
            role = AcademicStaff.Role.PROGRAM_SPECIFIER

        unit_raw = (request.POST.get("academic_unit_id") or "").strip()
        unit = AcademicUnit.objects.filter(pk=int(unit_raw)).first() if unit_raw.isdigit() else None
        if role == AcademicStaff.Role.QA_DEAN:
            unit = None
        assigned_prog_ids = [
            int(v) for v in request.POST.getlist("assigned_program_ids") if str(v).isdigit()
        ]
        assigned_course_ids = [
            int(v) for v in request.POST.getlist("assigned_course_ids") if str(v).isdigit()
        ]
        sync_programs = "sync_assigned_programs" in request.POST
        sync_courses = "sync_assigned_courses" in request.POST
        if "has_is_active_field" in request.POST:
            is_active_provided = True
            is_active_flag = (request.POST.get("is_active") or "").strip().lower() in ("1", "true", "on")
        elif "is_active" in request.POST:
            is_active_provided = True
            is_active_flag = (request.POST.get("is_active") or "").strip().lower() in ("1", "true", "on")
        else:
            is_active_provided = False
            is_active_flag = True

        if not full_name:
            messages.warning(request, "يرجى إدخال الاسم الكامل للعضو الأكاديمي.")
            return redirect(tab_url)

        if staff_id.isdigit():
            staff = get_object_or_404(AcademicStaff.objects.select_related("user"), pk=int(staff_id))
            user_obj = staff.user
            if user_obj is None and username:
                if User.objects.filter(username__iexact=username).exists():
                    messages.error(request, f"اسم المستخدم ({username}) مستخدم بالفعل.")
                    return redirect(tab_url)
                if not password:
                    messages.warning(request, "يرجى تحديد كلمة مرور لربط حساب مستخدم جديد.")
                    return redirect(tab_url)
            elif user_obj is not None and username and username != user_obj.username:
                if User.objects.exclude(pk=user_obj.pk).filter(username__iexact=username).exists():
                    messages.error(request, f"اسم المستخدم ({username}) مستخدم بالفعل.")
                    return redirect(tab_url)

            with transaction.atomic():
                if user_obj is None and username:
                    user_obj = User.objects.create_user(
                        username=username,
                        password=password,
                        email=email if has_email else "",
                        first_name=full_name[:150],
                        is_active=is_active_flag,
                        is_staff=(role == AcademicStaff.Role.QA_DEAN),
                    )
                elif user_obj is not None:
                    if username and username != user_obj.username:
                        user_obj.username = username
                    if has_email:
                        user_obj.email = email
                    user_obj.first_name = full_name[:150]
                    if is_active_provided and user_obj.pk != request.user.pk:
                        user_obj.is_active = is_active_flag
                    if role == AcademicStaff.Role.QA_DEAN:
                        user_obj.is_staff = True
                    elif not user_obj.is_superuser:
                        user_obj.is_staff = False
                    if password:
                        user_obj.set_password(password)
                    user_obj.save()

                staff.user = user_obj
                staff.full_name = full_name
                if has_academic_rank:
                    staff.academic_rank = academic_rank
                if has_qualification:
                    staff.qualification = qualification
                if has_specialization:
                    staff.specialization = specialization
                if has_phone:
                    staff.phone = phone
                if has_office_location:
                    staff.office_location = office_location
                staff.role = role
                staff.academic_unit = unit
                staff.updated_by = request.user
                staff.save()
                _sync_staff_assignments(
                    request,
                    staff,
                    role_prof,
                    assigned_prog_ids=assigned_prog_ids,
                    sync_programs=sync_programs,
                    assigned_course_ids=assigned_course_ids,
                    sync_courses=sync_courses,
                )

            messages.success(request, f"تم تحديث بيانات ونطاق صلاحيات ({staff.full_name}) بنجاح.")
            return redirect(tab_url)

        # إنشاء مستخدم جديد + ملف AcademicStaff
        if not username or not password:
            messages.warning(request, "يرجى إدخال اسم المستخدم وكلمة المرور عند إنشاء حساب جديد.")
            return redirect(tab_url)
        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, f"اسم المستخدم ({username}) مسجل مسبقاً؛ اختر اسماً آخر.")
            return redirect(tab_url)

        with transaction.atomic():
            user_obj = User.objects.create_user(
                username=username,
                password=password,
                email=email,
                first_name=full_name[:150],
                is_active=is_active_flag,
                is_staff=(role == AcademicStaff.Role.QA_DEAN),
            )
            staff = AcademicStaff.objects.create(
                user=user_obj,
                full_name=full_name,
                academic_rank=academic_rank,
                qualification=qualification,
                specialization=specialization,
                phone=phone,
                office_location=office_location,
                role=role,
                academic_unit=unit,
                registration_status=AcademicStaff.RegistrationStatus.APPROVED,
                created_by=request.user,
                updated_by=request.user,
            )
            _sync_staff_assignments(
                request,
                staff,
                role_prof,
                assigned_prog_ids=assigned_prog_ids,
                sync_programs=sync_programs,
                assigned_course_ids=assigned_course_ids,
                sync_courses=sync_courses,
            )

        messages.success(
            request,
            f"تم إنشاء حساب ({username}) للعضو ({full_name}) بدور ({staff.get_role_display()}) بنجاح.",
        )
        return redirect(tab_url)

    if action == "toggle_user_active":
        staff_id_raw = (request.POST.get("staff_id") or "").strip()
        if not staff_id_raw.isdigit():
            messages.error(request, "معرّف العضو الأكاديمي غير صالح.")
            return redirect(tab_url)
        staff = get_object_or_404(AcademicStaff.objects.select_related("user"), pk=int(staff_id_raw))
        if staff.user and staff.user.pk == request.user.pk:
            messages.warning(request, "لا يمكنك تعطيل حسابك الحالي.")
            return redirect(tab_url)
        if staff.user:
            staff.user.is_active = not staff.user.is_active
            staff.user.save(update_fields=["is_active"])
            state_lbl = "تفعيل" if staff.user.is_active else "تعطيل"
            messages.info(request, f"تم {state_lbl} حساب المستخدم ({staff.user.username}).")
        return redirect(tab_url)

    return redirect(tab_url)


@login_required
def system_admin_dashboard_view(request):
    """بوابة مدير النظام الشاملة لإدارة SSOT والهيكل الأكاديمي والبرامج والمستخدمين والإسناد."""
    role_prof, denied = _require_manager(request)
    if denied:
        return denied

    active_tab = (request.GET.get("tab") or request.POST.get("tab") or "hierarchy").strip()
    if active_tab not in ("ssot", "hierarchy", "programs", "staff"):
        active_tab = "hierarchy"
    tab_url = f"{reverse('system_admin:dashboard')}?tab={active_tab}"

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        if action == "save_ssot":
            return _handle_ssot_post(request, tab_url)
        if action in ("save_unit", "delete_unit", "save_unit_objective", "delete_unit_objective"):
            return _handle_hierarchy_post(request, action, tab_url)
        if action in ("save_program", "delete_program"):
            return _handle_programs_post(request, action, tab_url, role_prof)
        if action in ("save_staff_user", "toggle_user_active"):
            return _handle_staff_post(request, action, tab_url, role_prof)
        return redirect(tab_url)

    inst = InstitutionProfile.get_active()
    root_univ = resolve_active_university()

    all_units = list(
        AcademicUnit.objects.select_related("parent_unit_id")
        .prefetch_related("academic_unit_objective")
        .order_by("unit_type_2", "order", "arabic_name", "pk")
    )
    faculties = [u for u in all_units if u.unit_type_2 == AcademicUnit.UnitType2.FACULTY]
    departments = [u for u in all_units if u.unit_type_2 == AcademicUnit.UnitType2.DEPARTMENT]
    other_units = [
        u
        for u in all_units
        if u.unit_type_2
        not in (
            AcademicUnit.UnitType2.UNIVERSITY,
            AcademicUnit.UnitType2.FACULTY,
            AcademicUnit.UnitType2.DEPARTMENT,
        )
    ]

    all_programs = list(
        AcademicProgram.objects.select_related(
            "academic_unit_id",
            "academic_unit_id__parent_unit_id",
        )
        .prefetch_related("specifiers", "program_specification")
        .order_by("academic_unit_id__parent_unit_id__arabic_name", "academic_unit_id__arabic_name", "program_code")
    )
    progs_by_unit: dict[int, list[AcademicProgram]] = {}
    for p in all_programs:
        p.assigned_specifier_ids = {s.pk for s in p.specifiers.all()}
        specs_list = sorted(
            p.program_specification.all(),
            key=lambda s: (not s.is_active, -s.version_number, -s.pk),
        )
        p.specs_count = len(specs_list)
        p.approved_spec = next(
            (s for s in specs_list if s.status == ApprovalStatus.APPROVED),
            None,
        )
        p.has_approved_spec = p.approved_spec is not None
        p.latest_degree_type = (
            specs_list[0].degree_type
            if specs_list
            else ProgramSpecification.DegreeTypes.BACHELORS_DEGREE
        )
        progs_by_unit.setdefault(p.academic_unit_id_id, []).append(p)

    all_staff = list(
        AcademicStaff.objects.select_related("user", "academic_unit", "academic_unit__parent_unit_id")
        .prefetch_related("assigned_programs", "assigned_courses")
        .order_by("role", "full_name", "pk")
    )
    all_courses = list(
        Course.objects.select_related("domain__academic_program_id")
        .exclude(elective_mode=Course.ElectiveMode.PLAN_SLOT)
        .order_by("course_code", "pk")
    )
    specifiers_list = [s for s in all_staff if s.role == AcademicStaff.Role.PROGRAM_SPECIFIER]
    staff_by_unit: dict[int, list[AcademicStaff]] = {}
    staff_warnings_count = 0
    for st in all_staff:
        st.assigned_prog_ids = {p.pk for p in st.assigned_programs.all()}
        st.assigned_course_ids = {c.pk for c in st.assigned_courses.all()}
        warnings_list: list[str] = []
        if st.role == AcademicStaff.Role.PROGRAM_SPECIFIER and not st.assigned_prog_ids:
            warnings_list.append("بدون برنامج مسند (لن يتمكن من الوصول لأي توصيف)")
        elif st.role == AcademicStaff.Role.COURSE_INSTRUCTOR and not st.assigned_course_ids:
            warnings_list.append("بدون مقرر مسند")
        elif st.role == AcademicStaff.Role.HEAD_OF_DEPARTMENT and not st.academic_unit_id and not st.assigned_prog_ids:
            warnings_list.append("بدون وحدة أكاديمية أو برنامج مسند")
        st.scope_warnings = warnings_list
        if warnings_list:
            staff_warnings_count += 1
        if st.academic_unit_id:
            staff_by_unit.setdefault(st.academic_unit_id, []).append(st)

    staff_q = (request.GET.get("staff_q") or "").strip()
    staff_role = (request.GET.get("staff_role") or "").strip()
    staff_faculty = (request.GET.get("staff_faculty") or "").strip()
    filtered_staff = []
    for st in all_staff:
        if staff_role and st.role != staff_role:
            continue
        if staff_faculty.isdigit():
            fid = int(staff_faculty)
            u = st.academic_unit
            if not u or (u.pk != fid and u.parent_unit_id_id != fid):
                continue
        if staff_q:
            q_low = staff_q.lower()
            uname = (st.user.username if st.user else "").lower()
            if q_low not in (st.full_name or "").lower() and q_low not in uname:
                continue
        filtered_staff.append(st)

    faculty_id_set = {f.pk for f in faculties}
    dept_map = {d.pk: d for d in departments}
    staff_central_list: list[AcademicStaff] = []
    staff_by_faculty_bucket: dict[int, list[AcademicStaff]] = {}
    staff_unassigned_list: list[AcademicStaff] = []
    for st in filtered_staff:
        u = st.academic_unit
        if st.role == AcademicStaff.Role.QA_DEAN or (
            st.role == AcademicStaff.Role.QA_OFFICER
            and (u is None or u.unit_type_2 == AcademicUnit.UnitType2.UNIVERSITY)
        ):
            staff_central_list.append(st)
        elif u is not None:
            if u.pk in faculty_id_set:
                staff_by_faculty_bucket.setdefault(u.pk, []).append(st)
            elif u.pk in dept_map and dept_map[u.pk].parent_unit_id_id in faculty_id_set:
                staff_by_faculty_bucket.setdefault(dept_map[u.pk].parent_unit_id_id, []).append(st)
            else:
                staff_unassigned_list.append(st)
        else:
            staff_unassigned_list.append(st)

    staff_faculty_groups = [
        {"faculty": f, "members": staff_by_faculty_bucket.get(f.pk, [])}
        for f in faculties
        if staff_by_faculty_bucket.get(f.pk)
    ]

    # بناء الشجرة الهرمية: الكليات ➔ الأقسام ➔ البرامج والكادر
    depts_by_faculty: dict[int | None, list[AcademicUnit]] = {}
    for d in departments:
        d.programs_list = progs_by_unit.get(d.pk, [])
        d.staff_list = staff_by_unit.get(d.pk, [])
        d.objectives_list = list(d.academic_unit_objective.all().order_by("order", "objective_code"))
        depts_by_faculty.setdefault(d.parent_unit_id_id, []).append(d)

    faculty_tree = []
    for f in faculties:
        f_depts = depts_by_faculty.get(f.pk, [])
        faculty_tree.append(
            {
                "faculty": f,
                "objectives": list(f.academic_unit_objective.all().order_by("order", "objective_code")),
                "staff": staff_by_unit.get(f.pk, []),
                "departments": f_depts,
                "programs_count": sum(len(d.programs_list) for d in f_depts),
            }
        )
    orphan_departments = [
        d for pid, dlist in depts_by_faculty.items() if pid not in {f.pk for f in faculties} for d in dlist
    ]
    univ_objectives = (
        list(root_univ.academic_unit_objective.all().order_by("order", "objective_code"))
        if root_univ
        else []
    )

    context = get_ssot_context()
    context.update(
        {
            "portal_stage": "system_admin",
            "active_tab": active_tab,
            "inst_profile": inst,
            "root_univ": root_univ,
            "univ_objectives": univ_objectives,
            "faculty_tree": faculty_tree,
            "orphan_departments": orphan_departments,
            "other_units": other_units,
            "all_units": all_units,
            "faculties": faculties,
            "departments": departments,
            "all_programs": all_programs,
            "all_courses": all_courses,
            "all_staff": all_staff,
            "filtered_staff": filtered_staff,
            "staff_central_list": staff_central_list,
            "staff_faculty_groups": staff_faculty_groups,
            "staff_unassigned_list": staff_unassigned_list,
            "staff_filters": {
                "staff_q": staff_q,
                "staff_role": staff_role,
                "staff_faculty": staff_faculty,
            },
            "staff_warnings_count": staff_warnings_count,
            "specifiers_list": specifiers_list,
            "unit_type_1_choices": AcademicUnit.UnitType1.choices,
            "unit_type_2_choices": AcademicUnit.UnitType2.choices,
            "role_choices": AcademicStaff.Role.choices,
            "degree_type_choices": ProgramSpecification.DegreeTypes.choices,
            "stats": {
                "faculties_count": len(faculties),
                "departments_count": len(departments),
                "programs_count": len(all_programs),
                "staff_count": len(all_staff),
            },
        }
    )
    return render(request, "core/system_admin.html", context)
