from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from app1.models import (
    AcademicProgram,
    AcademicUnit,
    AcademicUnitObjective,
    Course,
    StudyPlan,
)
from app2.models import ProgramSpecification
from app4.models import AcademicTerm, AcademicYear
from core.hierarchy import get_unit_tree_choices, validate_role_unit_binding
from core.models import (
    AcademicStaff,
    ApprovalStatus,
    InstitutionProfile,
    WorkflowAuditLog,
    WorkflowNotification,
)
from core.notifications import notify_staff_members
from core.permissions import record_workflow_transition, role_required

FOUR_ACTOR_ROLE_CHOICES = [
    (AcademicStaff.Role.QA_DEAN, "مدير الجودة / المدير المؤسسي (Manager)"),
    (AcademicStaff.Role.PROGRAM_SPECIFIER, "الموصّف — توصيف البرنامج والمقررات (Descriptor)"),
    (AcademicStaff.Role.HEAD_OF_DEPARTMENT, "المراجع الأكاديمي (Reviewer)"),
    (AcademicStaff.Role.QA_OFFICER, "ضابط الجودة — المراقبة والاعتماد (Quality Officer)"),
]

ALLOWED_LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg"}
MAX_LOGO_BYTES = 5 * 1024 * 1024

ROLE_PERMISSION_MATRIX = [
    {
        "role": AcademicStaff.Role.QA_DEAN,
        "label": "مدير الجودة / المدير المؤسسي (Manager)",
        "scope_tier": "الجامعة كاملة (الجذر)",
        "unit_requirement": "وحدة الجامعة الجذر (تهيئة مركزية)",
        "capabilities": "تهيئة الهوية المؤسسية (SSOT)، بناء الهيكل التنظيمي (كليات ⟵ أقسام ⟵ برامج)، إنشاء وتسكين الكوادر الأربعة، ومتابعة البرامج وسجل التدقيق.",
        "approves_staff": "ينشئ ويسكّن الكوادر مركزياً؛ ولا يعتمد وثائق الجودة.",
    },
    {
        "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
        "label": "الموصّف (Descriptor)",
        "scope_tier": "البرامج المسندة له فقط (app1 & app2)",
        "unit_requirement": "قسم علمي + برنامج أكاديمي مسند واحد على الأقل",
        "capabilities": "إدارة بيانات البرنامج، الأهداف (POs)، المخرجات (PILOs)، المرجعيات، الخطة الدراسية والمقررات، خريطة المنهج (I/M/A)، والملاحق الـ 19 ثم الرفع للمراجع.",
        "approves_staff": "يرفع الوثيقة للمراجع بعد استيفاء بوابة التحقق وتُقفل تلقائياً.",
    },
    {
        "role": AcademicStaff.Role.HEAD_OF_DEPARTMENT,
        "label": "المراجع الأكاديمي (Reviewer)",
        "scope_tier": "الكلية أو القسم العلمي المحدد",
        "unit_requirement": "كلية أو قسم علمي محدد",
        "capabilities": "فحص وثائق البرامج والمواءمات والمرجعيات والخطط، تدوين الملاحظات، وإرجاع الوثيقة للموصّف للتصحيح أو تأييدها وإحالتها لضابط الجودة.",
        "approves_staff": "يراجع ويُرجع أو يحيل لضابط الجودة؛ لا يملك الاعتماد النهائي.",
    },
    {
        "role": AcademicStaff.Role.QA_OFFICER,
        "label": "ضابط الجودة (Quality Officer)",
        "scope_tier": "الجامعة أو الكلية أو القسم",
        "unit_requirement": "الجامعة أو كلية أو قسم",
        "capabilities": "مراقبة جودة البرامج وتدقيق بوابات التحقق، والاعتماد النهائي لوثائق البرامج وترقية خريطة المنهج، أو الإرجاع للتصحيح، أو إعادة فتح وثيقة معتمدة للتحديث.",
        "approves_staff": "السلطة النهائية لاعتماد وثائق الجودة وترقيتها أو إرجاعها.",
    },
]


def _setup_redirect(tab: str = "identity", **extra):
    params = {"tab": tab}
    for k, v in extra.items():
        if v is not None and str(v) != "":
            params[k] = str(v)
    return redirect(f"{reverse('qa_dean_system_setup')}?{urlencode(params)}")


def _validate_uploaded_logo(uploaded_file, field_label: str) -> str | None:
    if not uploaded_file:
        return None
    ext = Path(uploaded_file.name or "").suffix.lower()
    if ext not in ALLOWED_LOGO_EXTENSIONS:
        return f"صيغة ملف {field_label} غير مدعومة ({ext or 'فارغ'}). الصيغ المسموحة: PNG, JPG, JPEG."
    if getattr(uploaded_file, "size", 0) > MAX_LOGO_BYTES:
        return f"حجم ملف {field_label} يتجاوز الحد الأقصى المسموح (5 ميجابايت)."
    return None


def _parse_optional_decimal(raw_val: str | None, *, min_val: float = 0, max_val: float = 100):
    txt = (raw_val or "").strip()
    if not txt:
        return None, None
    try:
        dec = Decimal(txt)
    except InvalidOperation:
        return None, f"القيمة الرقمية غير صالحة: {txt}"
    if dec < Decimal(str(min_val)) or dec > Decimal(str(max_val)):
        return None, f"يجب أن تكون القيمة بين {min_val} و {max_val}."
    return dec, None


def _handle_identity_action(request, staff: AcademicStaff | None, action: str):
    if action == "save_institution_profile":
        ar_name = (request.POST.get("university_name_ar") or "").strip()
        if not ar_name:
            messages.error(request, "يجب إدخال اسم الجامعة بالعربية قبل اعتماد التهيئة المركزية.")
            return _setup_redirect("identity")

        univ_logo = request.FILES.get("university_logo")
        ministry_logo = request.FILES.get("ministry_logo")
        for file_obj, label in ((univ_logo, "شعار الجامعة"), (ministry_logo, "شعار الدولة / الوزارة")):
            err = _validate_uploaded_logo(file_obj, label)
            if err:
                messages.error(request, err)
                return _setup_redirect("identity")

        univ_code = (request.POST.get("university_code") or "UNIV").strip()[:20] or "UNIV"
        en_name = (request.POST.get("university_name_en") or "").strip()
        qa_ar = (request.POST.get("qa_center_name_ar") or "").strip() or "مركز التطوير وضمان الجودة"
        qa_en = (request.POST.get("qa_center_name_en") or "").strip() or "Development and Quality Assurance Center"
        email_domain = (request.POST.get("email_domain") or "").strip().lstrip("@").lower()
        active_year = (request.POST.get("active_academic_year") or "").strip()

        univ_vision = (request.POST.get("univ_vision") or "").strip()
        univ_mission = (request.POST.get("univ_mission") or "").strip()
        univ_values = (request.POST.get("univ_values") or "").strip()

        with transaction.atomic():
            inst, _ = InstitutionProfile.objects.get_or_create(singleton_key=1)
            was_initialized = inst.is_initialized
            inst.university_code = univ_code
            inst.university_name_ar = ar_name
            inst.university_name_en = en_name or ar_name
            inst.qa_center_name_ar = qa_ar
            inst.qa_center_name_en = qa_en
            inst.country_name_ar = (request.POST.get("country_name_ar") or "").strip() or "الجمهورية اليمنية"
            inst.country_name_en = (request.POST.get("country_name_en") or "").strip() or "Republic of Yemen"
            inst.ministry_name_ar = (request.POST.get("ministry_name_ar") or "").strip() or "وزارة التعليم العالي والبحث العلمي"
            inst.ministry_name_en = (request.POST.get("ministry_name_en") or "").strip() or "Ministry of Higher Education & Scientific Research"
            inst.accreditation_council_ar = (request.POST.get("accreditation_council_ar") or "").strip() or "مجلس الاعتماد الأكاديمي وضمان الجودة (CAQA)"
            inst.accreditation_council_en = (request.POST.get("accreditation_council_en") or "").strip() or "Council for Accreditation & Quality Assurance"
            inst.campus_address = (request.POST.get("campus_address") or "").strip()
            inst.email_domain = email_domain
            inst.website_url = (request.POST.get("website_url") or "").strip()
            inst.official_phone = (request.POST.get("official_phone") or "").strip()
            inst.active_academic_year = active_year

            if request.POST.get("clear_university_logo") == "1":
                inst.university_logo = None
            elif univ_logo:
                inst.university_logo = univ_logo

            if request.POST.get("clear_ministry_logo") == "1":
                inst.ministry_logo = None
            elif ministry_logo:
                inst.ministry_logo = ministry_logo

            inst.is_initialized = True
            if not inst.initialized_at:
                inst.initialized_at = timezone.now()
            inst.initialized_by = inst.initialized_by or request.user
            if not inst.created_by_id:
                inst.created_by = request.user
            inst.updated_by = request.user
            inst.save()

            inst.sync_root_university(
                vision=univ_vision,
                mission=univ_mission,
                values=univ_values,
            )

            if active_year:
                AcademicYear.objects.get_or_create(
                    year_title=active_year,
                    defaults={"created_by": request.user, "updated_by": request.user},
                )

            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.SYSTEM_INIT,
                doc_id=inst.pk,
                doc_title=f"تهيئة المؤسسة: {inst.university_name_ar}",
                actor=staff,
                from_status=ApprovalStatus.APPROVED if was_initialized else ApprovalStatus.DRAFT,
                to_status=ApprovalStatus.APPROVED,
                action_label=(
                    "تحديث الهوية المؤسسية المركزية (SSOT)"
                    if was_initialized
                    else "اعتماد التهيئة المركزية الأولى للنظام (SSOT)"
                ),
                notes=f"الجامعة: {inst.university_name_ar} | المركز: {inst.qa_center_name_ar}",
            )

        messages.success(
            request,
            f"تم اعتماد وتحديث الهوية المؤسسية المرجعية ({inst.university_name_ar}) بنجاح وتعميمها على النظام والوثائق.",
        )
        next_tab = "hierarchy" if not was_initialized else "identity"
        return _setup_redirect(next_tab)

    if action == "add_university_objective":
        inst = InstitutionProfile.get_active()
        root_univ = inst.root_university if inst else None
        if not root_univ:
            messages.error(request, "يجب اعتماد بيانات الجامعة أولاً قبل إضافة الأهداف الاستراتيجية.")
            return _setup_redirect("identity")
        obj_code = (request.POST.get("objective_code") or "").strip()
        obj_text = (request.POST.get("objective_text") or "").strip()
        if not obj_code or not obj_text:
            messages.error(request, "يرجى إدخال رمز الهدف ونص الهدف الاستراتيجي للجامعة.")
            return _setup_redirect("identity")
        AcademicUnitObjective.objects.update_or_create(
            academic_unit_id=root_univ,
            objective_code=obj_code,
            defaults={
                "objective_text": obj_text,
                "created_by": request.user,
                "updated_by": request.user,
            },
        )
        messages.success(request, f"تم حفظ هدف الجامعة ({obj_code}).")
        return _setup_redirect("identity")

    if action == "delete_university_objective":
        obj_id = request.POST.get("objective_id")
        obj = get_object_or_404(AcademicUnitObjective, pk=obj_id)
        try:
            obj.delete()
            messages.success(request, "تم حذف الهدف من سجل الجامعة.")
        except ProtectedError:
            messages.error(request, "تعذر حذف الهدف لارتباطه بسجلات أخرى.")
        return _setup_redirect("identity")

    return _setup_redirect("identity")


def _handle_hierarchy_action(request, inst: InstitutionProfile | None, action: str):
    root_univ = inst.root_university if inst else None
    if not inst or not inst.is_initialized or not root_univ:
        messages.error(request, "يجب إتمام تهيئة الهوية المؤسسية للجامعة أولاً قبل بناء الهيكل الأكاديمي.")
        return _setup_redirect("identity")

    if action == "create_faculty":
        code = (request.POST.get("code") or "").strip()[:20]
        ar_name = (request.POST.get("arabic_name") or "").strip()
        en_name = (request.POST.get("english_name") or "").strip() or ar_name
        if not code or not ar_name:
            messages.error(request, "يجب إدخال رمز الكلية واسمها بالعربية.")
            return _setup_redirect("hierarchy")
        if AcademicUnit.objects.filter(code=code).exists():
            messages.error(request, f"الرمز الأكاديمي ({code}) مستخدم مسبقاً لوحدة أخرى.")
            return _setup_redirect("hierarchy")
        AcademicUnit.objects.create(
            code=code,
            arabic_name=ar_name,
            english_name=en_name,
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
            parent_unit_id=root_univ,
            vision=(request.POST.get("vision") or "").strip(),
            mission=(request.POST.get("mission") or "").strip(),
            values=(request.POST.get("values") or "").strip(),
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, f"تمت إضافة الكلية ({ar_name}) تحت {root_univ.arabic_name}.")
        return _setup_redirect("hierarchy")

    if action == "create_department":
        faculty_id = request.POST.get("parent_faculty_id")
        code = (request.POST.get("code") or "").strip()[:20]
        ar_name = (request.POST.get("arabic_name") or "").strip()
        en_name = (request.POST.get("english_name") or "").strip() or ar_name
        faculty = get_object_or_404(
            AcademicUnit,
            pk=faculty_id,
            unit_type_2=AcademicUnit.UnitType2.FACULTY,
        )
        if not code or not ar_name:
            messages.error(request, "يجب إدخال رمز القسم العلمي واسمه بالعربية.")
            return _setup_redirect("hierarchy")
        if AcademicUnit.objects.filter(code=code).exists():
            messages.error(request, f"الرمز الأكاديمي ({code}) مستخدم مسبقاً لوحدة أخرى.")
            return _setup_redirect("hierarchy")
        AcademicUnit.objects.create(
            code=code,
            arabic_name=ar_name,
            english_name=en_name,
            unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
            unit_type_2=AcademicUnit.UnitType2.DEPARTMENT,
            parent_unit_id=faculty,
            vision=(request.POST.get("vision") or "").strip(),
            mission=(request.POST.get("mission") or "").strip(),
            values=(request.POST.get("values") or "").strip(),
            created_by=request.user,
            updated_by=request.user,
        )
        messages.success(request, f"تمت إضافة القسم العلمي ({ar_name}) تحت {faculty.arabic_name}.")
        return _setup_redirect("hierarchy")

    if action == "update_unit":
        unit = get_object_or_404(AcademicUnit, pk=request.POST.get("unit_id"))
        if unit.pk == root_univ.pk:
            messages.error(request, "يتم تعديل بيانات الجامعة الجذر من تبويب (الهوية المؤسسية).")
            return _setup_redirect("identity")
        new_code = (request.POST.get("code") or unit.code).strip()[:20]
        new_ar = (request.POST.get("arabic_name") or "").strip()
        new_en = (request.POST.get("english_name") or "").strip() or new_ar
        if not new_code or not new_ar:
            messages.error(request, "رمز الوحدة واسمها بالعربية حقلان إلزاميان.")
            return _setup_redirect("hierarchy")
        if AcademicUnit.objects.exclude(pk=unit.pk).filter(code=new_code).exists():
            messages.error(request, f"الرمز ({new_code}) مستخدم لوحدة أخرى.")
            return _setup_redirect("hierarchy")
        if unit.unit_type_2 == AcademicUnit.UnitType2.DEPARTMENT:
            parent_id = request.POST.get("parent_unit_id")
            if parent_id:
                parent_fac = get_object_or_404(
                    AcademicUnit, pk=parent_id, unit_type_2=AcademicUnit.UnitType2.FACULTY
                )
                unit.parent_unit_id = parent_fac
        unit.code = new_code
        unit.arabic_name = new_ar
        unit.english_name = new_en
        unit.vision = (request.POST.get("vision") or "").strip()
        unit.mission = (request.POST.get("mission") or "").strip()
        unit.values = (request.POST.get("values") or "").strip()
        unit.updated_by = request.user
        unit.save()
        messages.success(request, f"تم تحديث بيانات الوحدة ({unit.arabic_name}).")
        return _setup_redirect("hierarchy")

    if action == "add_unit_objective":
        unit = get_object_or_404(AcademicUnit, pk=request.POST.get("unit_id"))
        obj_code = (request.POST.get("objective_code") or "").strip()
        obj_text = (request.POST.get("objective_text") or "").strip()
        if not obj_code or not obj_text:
            messages.error(request, "يرجى إدخال رمز الهدف ونصه.")
            return _setup_redirect("hierarchy")
        AcademicUnitObjective.objects.update_or_create(
            academic_unit_id=unit,
            objective_code=obj_code,
            defaults={"objective_text": obj_text, "created_by": request.user, "updated_by": request.user},
        )
        messages.success(request, f"تم حفظ هدف الوحدة ({obj_code}) لـ {unit.arabic_name}.")
        return _setup_redirect("hierarchy")

    if action == "delete_unit_objective":
        obj = get_object_or_404(AcademicUnitObjective, pk=request.POST.get("objective_id"))
        obj.delete()
        messages.success(request, "تم حذف الهدف من الوحدة.")
        return _setup_redirect("hierarchy")

    if action == "delete_unit":
        unit = get_object_or_404(AcademicUnit, pk=request.POST.get("unit_id"))
        if unit.pk == root_univ.pk:
            messages.error(request, "لا يمكن حذف الوحدة الجذر للجامعة.")
            return _setup_redirect("hierarchy")
        try:
            name = unit.arabic_name
            unit.delete()
            messages.success(request, f"تم حذف الوحدة ({name}) بنجاح.")
        except ProtectedError:
            messages.error(
                request,
                f"تعذر حذف ({unit.arabic_name}) لارتباطها بأقسام أو برامج أو كوادر أكاديمية مسجلة.",
            )
        return _setup_redirect("hierarchy")

    if action == "create_program":
        dept_id = request.POST.get("department_id")
        dept = get_object_or_404(AcademicUnit, pk=dept_id)
        if dept.unit_type_2 not in (AcademicUnit.UnitType2.DEPARTMENT, AcademicUnit.UnitType2.FACULTY):
            messages.error(request, "يجب ربط البرنامج الأكاديمي بقسم علمي (أو كلية).")
            return _setup_redirect("hierarchy")

        p_code = (request.POST.get("program_code") or "").strip()[:20]
        p_name = (request.POST.get("program_name") or "").strip()
        degree_awarded = (request.POST.get("degree_awarded") or "").strip()
        if not p_code or not p_name or not degree_awarded:
            messages.error(request, "رمز البرنامج واسمه والدرجة العلمية الممنوحة حقول إلزامية.")
            return _setup_redirect("hierarchy")
        if AcademicProgram.objects.filter(academic_unit_id=dept, program_code=p_code).exists():
            messages.error(request, f"يوجد برنامج بالرمز ({p_code}) مسجل مسبقاً تحت {dept.arabic_name}.")
            return _setup_redirect("hierarchy")

        try:
            duration_years = max(1, int(request.POST.get("duration_years") or 4))
        except ValueError:
            messages.error(request, "مدة الدراسة يجب أن تكون عدداً صحيحاً موجباً.")
            return _setup_redirect("hierarchy")

        passing_grade, err = _parse_optional_decimal(request.POST.get("passing_grade"))
        if err:
            messages.error(request, f"درجة النجاح الصغرى: {err}")
            return _setup_redirect("hierarchy")

        approval_raw = (request.POST.get("approval_date") or "").strip()
        approval_dt = None
        if approval_raw:
            try:
                approval_dt = date.fromisoformat(approval_raw)
            except ValueError:
                messages.error(request, "صيغة تاريخ الاعتماد غير صحيحة.")
                return _setup_redirect("hierarchy")

        p_mission = (request.POST.get("mission") or "").strip()

        with transaction.atomic():
            prog = AcademicProgram.objects.create(
                academic_unit_id=dept,
                program_code=p_code,
                program_name=p_name,
                degree_awarded=degree_awarded,
                duration_years=duration_years,
                passing_grade=passing_grade,
                approval_date=approval_dt,
                mission=p_mission,
                created_by=request.user,
                updated_by=request.user,
            )

            created_spec = None
            if request.POST.get("create_draft_spec") == "1":
                deg_type = request.POST.get("spec_degree_type") or ProgramSpecification.DegreeTypes.BACHELORS_DEGREE
                study_sys = request.POST.get("spec_study_system") or ProgramSpecification.StudySystems.SEMESTER
                att_sys = request.POST.get("spec_attendance_system") or ProgramSpecification.AttendanceSystems.COMPLUSORY
                if deg_type not in ProgramSpecification.DegreeTypes.values:
                    deg_type = ProgramSpecification.DegreeTypes.BACHELORS_DEGREE
                if study_sys not in ProgramSpecification.StudySystems.values:
                    study_sys = ProgramSpecification.StudySystems.SEMESTER
                if att_sys not in ProgramSpecification.AttendanceSystems.values:
                    att_sys = ProgramSpecification.AttendanceSystems.COMPLUSORY

                created_spec = ProgramSpecification.objects.create(
                    academic_program_id=prog,
                    degree_type=deg_type,
                    study_system=study_sys,
                    attendance_system=att_sys,
                    responsible_unit=dept.arabic_name,
                    study_duration=f"{duration_years} سنوات",
                    duration_semesters=duration_years * 2 if study_sys == ProgramSpecification.StudySystems.SEMESTER else duration_years,
                    academic_year=inst.active_academic_year or None,
                    mission=p_mission,
                    status=ApprovalStatus.DRAFT,
                    is_active=True,
                    version_number=1,
                    created_by=request.user,
                    updated_by=request.user,
                )

            if request.POST.get("create_study_plan") == "1":
                plan_name = (request.POST.get("study_name") or "").strip() or f"الخطة الدراسية - {p_name}"
                try:
                    start_year = max(1, int(request.POST.get("start_year") or 2025))
                except ValueError:
                    start_year = 2025
                StudyPlan.objects.create(
                    academic_program_id=prog,
                    study_name=plan_name,
                    start_year=start_year,
                    program_specification=created_spec,
                    is_active=True,
                    created_by=request.user,
                    updated_by=request.user,
                )

        messages.success(request, f"تم إنشاء البرنامج الأكاديمي ({p_name}) بنجاح تحت {dept.arabic_name}.")
        return _setup_redirect("hierarchy")

    if action == "update_program":
        prog = get_object_or_404(AcademicProgram, pk=request.POST.get("program_id"))
        p_name = (request.POST.get("program_name") or "").strip()
        degree_awarded = (request.POST.get("degree_awarded") or "").strip()
        if not p_name or not degree_awarded:
            messages.error(request, "اسم البرنامج والدرجة العلمية مطلوبان.")
            return _setup_redirect("hierarchy")
        passing_grade, err = _parse_optional_decimal(request.POST.get("passing_grade"))
        if err:
            messages.error(request, f"درجة النجاح الصغرى: {err}")
            return _setup_redirect("hierarchy")
        try:
            duration_years = max(1, int(request.POST.get("duration_years") or prog.duration_years))
        except ValueError:
            duration_years = prog.duration_years
        prog.program_name = p_name
        prog.degree_awarded = degree_awarded
        prog.duration_years = duration_years
        prog.passing_grade = passing_grade
        prog.mission = (request.POST.get("mission") or "").strip()
        prog.updated_by = request.user
        prog.save()
        messages.success(request, f"تم تحديث البرنامج ({prog.program_name}).")
        return _setup_redirect("hierarchy")

    if action == "delete_program":
        prog = get_object_or_404(AcademicProgram, pk=request.POST.get("program_id"))
        try:
            name = prog.program_name
            prog.delete()
            messages.success(request, f"تم حذف البرنامج ({name}).")
        except ProtectedError:
            messages.error(
                request,
                f"تعذر حذف البرنامج ({prog.program_name}) لوجود خطط دراسية أو توصيفات أو كوادر مرتبطة به.",
            )
        return _setup_redirect("hierarchy")

    if action == "create_academic_year":
        year_title = (request.POST.get("year_title") or "").strip()
        if not year_title:
            messages.error(request, "يرجى كتابة مسمى العام الجامعي (مثال: 2025/2026).")
            return _setup_redirect("hierarchy")
        _, created = AcademicYear.objects.get_or_create(
            year_title=year_title,
            defaults={"created_by": request.user, "updated_by": request.user},
        )
        if created:
            messages.success(request, f"تمت إضافة العام الجامعي ({year_title}).")
        else:
            messages.info(request, f"العام الجامعي ({year_title}) مسجل مسبقاً.")
        return _setup_redirect("hierarchy")

    if action == "create_academic_term":
        term_code = (request.POST.get("term_code") or "").strip()[:20]
        term_name = (request.POST.get("term_name") or "").strip()[:150]
        term_type = (request.POST.get("term_type") or "").strip()
        if not term_code or not term_name or term_type not in AcademicTerm.TermType.values:
            messages.error(request, "يرجى إدخال رمز الفصل واسمه ونوعه بشكل صحيح.")
            return _setup_redirect("hierarchy")
        try:
            AcademicTerm.objects.create(
                term_code=term_code,
                term_name=term_name,
                term_type=term_type,
                created_by=request.user,
                updated_by=request.user,
            )
            messages.success(request, f"تمت إضافة الفصل الدراسي ({term_name}).")
        except IntegrityError:
            messages.error(request, f"الفصل الدراسي ({term_code} / {term_type}) مسجل مسبقاً.")
        return _setup_redirect("hierarchy")

    return _setup_redirect("hierarchy")


def _handle_staff_action(request, inst: InstitutionProfile | None, staff: AcademicStaff | None, action: str):
    User = get_user_model()
    if not inst or not inst.is_initialized or not inst.root_university_id:
        messages.error(request, "يجب إتمام تهيئة الهوية المؤسسية للجامعة أولاً قبل إنشاء وتسكين الكوادر.")
        return _setup_redirect("identity")

    if action == "create_staff":
        username = (request.POST.get("username") or "").strip()
        full_name = (request.POST.get("full_name") or "").strip()
        email = (request.POST.get("email") or "").strip()
        password = request.POST.get("password") or ""
        role = (request.POST.get("role") or "").strip()
        unit_id = request.POST.get("academic_unit_id") or ""
        prog_ids = [int(x) for x in request.POST.getlist("assigned_program_ids") if x.isdigit()]
        course_ids = [int(x) for x in request.POST.getlist("assigned_course_ids") if x.isdigit()]

        if not username or not full_name or len(password) < 6:
            messages.error(request, "يجب إدخال اسم المستخدم والاسم الكامل وكلمة مرور لا تقل عن 6 أحرف.")
            return _setup_redirect("staff")
        if role not in AcademicStaff.Role.values:
            messages.error(request, "الدور الأكاديمي المختار غير صالح.")
            return _setup_redirect("staff")
        if User.objects.filter(username=username).exists():
            messages.error(request, f"اسم المستخدم ({username}) مسجل مسبقاً.")
            return _setup_redirect("staff")

        unit = AcademicUnit.objects.filter(pk=unit_id).first() if unit_id else None
        progs = list(AcademicProgram.objects.filter(pk__in=prog_ids)) if prog_ids else []
        courses = list(Course.objects.filter(pk__in=course_ids)) if course_ids else []

        is_valid, err_msg, resolved_unit = validate_role_unit_binding(role, unit, assigned_programs=progs)
        if not is_valid:
            messages.error(request, err_msg)
            return _setup_redirect("staff")

        if not email and inst.email_domain:
            email = f"{username}@{inst.email_domain}"

        with transaction.atomic():
            new_user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
                first_name=full_name[:30],
            )
            new_staff = AcademicStaff.objects.create(
                user=new_user,
                full_name=full_name,
                academic_rank=(request.POST.get("academic_rank") or "").strip(),
                qualification=(request.POST.get("qualification") or "").strip(),
                specialization=(request.POST.get("specialization") or "").strip(),
                phone=(request.POST.get("phone") or "").strip(),
                office_location=(request.POST.get("office_location") or "").strip(),
                role=role,
                academic_unit=resolved_unit,
                registration_status=AcademicStaff.RegistrationStatus.APPROVED,
                approved_by=staff,
                approved_at=timezone.now(),
                created_by=request.user,
                updated_by=request.user,
            )
            if progs:
                new_staff.assigned_programs.set(progs)
            if courses:
                new_staff.assigned_courses.set(courses)

            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                doc_id=new_staff.pk,
                doc_title=f"تسكين عضو: {new_staff.full_name} ({new_staff.get_role_display()})",
                actor=staff,
                from_status=ApprovalStatus.STAFF_PENDING,
                to_status=ApprovalStatus.STAFF_APPROVED,
                action_label="إنشاء وتسكين مركزي معتمد",
                notes=f"الوحدة: {resolved_unit.arabic_name if resolved_unit else '-'}",
            )
            progs_txt = "، ".join(p.program_name for p in progs) if progs else ""
            notify_staff_members(
                [new_staff],
                sender=staff,
                category=WorkflowNotification.Category.ASSIGNMENT,
                title=f"تم تفعيل حسابك وتسكينك كـ {new_staff.get_role_display()}",
                message=(
                    f"مرحباً {new_staff.full_name}، تم تفعيل حسابك في النظام وربطه بـ ({resolved_unit.arabic_name if resolved_unit else 'الهيكل الأكاديمي'})."
                    + (f"\nالبرامج المسندة إليك: {progs_txt}" if progs_txt else "")
                ),
                action_url=reverse("quality_portal_home"),
            )

        messages.success(request, f"تم إنشاء وتفعيل حساب ({new_staff.full_name}) كـ {new_staff.get_role_display()}.")
        return _setup_redirect("staff")

    if action == "update_staff_assignment":
        target = get_object_or_404(AcademicStaff, pk=request.POST.get("staff_id"))
        new_role = (request.POST.get("role") or target.role).strip()
        unit_id = request.POST.get("academic_unit_id") or ""
        prog_ids = [int(x) for x in request.POST.getlist("assigned_program_ids") if x.isdigit()]
        course_ids = [int(x) for x in request.POST.getlist("assigned_course_ids") if x.isdigit()]

        if new_role not in AcademicStaff.Role.values:
            messages.error(request, "الدور الأكاديمي غير صالح.")
            return _setup_redirect("staff")
        if target.user_id == request.user.pk and not request.user.is_superuser and new_role != AcademicStaff.Role.QA_DEAN:
            messages.error(request, "لا يمكنك تخفيض صلاحية حسابك النشط بنفسك.")
            return _setup_redirect("staff")

        unit = AcademicUnit.objects.filter(pk=unit_id).first() if unit_id else None
        progs = list(AcademicProgram.objects.filter(pk__in=prog_ids)) if prog_ids else []
        courses = list(Course.objects.filter(pk__in=course_ids)) if course_ids else []

        is_valid, err_msg, resolved_unit = validate_role_unit_binding(new_role, unit, assigned_programs=progs)
        if not is_valid:
            messages.error(request, err_msg)
            return _setup_redirect("staff")

        with transaction.atomic():
            target.full_name = (request.POST.get("full_name") or target.full_name).strip()
            target.academic_rank = (request.POST.get("academic_rank") or "").strip()
            target.specialization = (request.POST.get("specialization") or "").strip()
            target.role = new_role
            target.academic_unit = resolved_unit
            target.registration_status = AcademicStaff.RegistrationStatus.APPROVED
            target.updated_by = request.user
            target.save()
            target.assigned_programs.set(progs)
            target.assigned_courses.set(courses)

            if target.user:
                new_email = (request.POST.get("email") or "").strip()
                new_pw = request.POST.get("new_password") or ""
                if new_email:
                    target.user.email = new_email
                if new_pw:
                    if len(new_pw) < 6:
                        messages.error(request, "كلمة المرور الجديدة يجب ألا تقل عن 6 أحرف.")
                        return _setup_redirect("staff")
                    target.user.set_password(new_pw)
                target.user.save()

            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.STAFF_REGISTRATION,
                doc_id=target.pk,
                doc_title=f"تحديث تسكين: {target.full_name} ({target.get_role_display()})",
                actor=staff,
                from_status=ApprovalStatus.STAFF_APPROVED,
                to_status=ApprovalStatus.STAFF_APPROVED,
                action_label="تحديث الدور والنطاق الوظيفي",
                notes=f"الوحدة: {resolved_unit.arabic_name if resolved_unit else '-'}",
            )
            progs_txt = "، ".join(p.program_name for p in progs) if progs else ""
            notify_staff_members(
                [target],
                sender=staff,
                category=WorkflowNotification.Category.ASSIGNMENT,
                title="تم تحديث صلاحياتك ونطاقك الأكاديمي",
                message=(
                    f"تم تحديث دورك إلى ({target.get_role_display()}) ضمن ({resolved_unit.arabic_name if resolved_unit else 'الهيكل الأكاديمي'})."
                    + (f"\nالبرامج المسندة: {progs_txt}" if progs_txt else "")
                ),
                action_url=reverse("quality_portal_home"),
            )

        messages.success(request, f"تم تحديث صلاحيات ونطاق ({target.full_name}) بنجاح.")
        return _setup_redirect("staff")

    if action == "toggle_staff_active":
        target = get_object_or_404(AcademicStaff, pk=request.POST.get("staff_id"))
        if target.user_id == request.user.pk:
            messages.error(request, "لا يمكنك تعطيل حسابك النشط.")
            return _setup_redirect("staff")
        if not target.user:
            messages.error(request, "هذا السجل غير مرتبط بحساب دخول.")
            return _setup_redirect("staff")
        target.user.is_active = not target.user.is_active
        target.user.save(update_fields=["is_active"])
        state_lbl = "تفعيل" if target.user.is_active else "تعطيل"
        messages.success(request, f"تم {state_lbl} حساب ({target.full_name}).")
        return _setup_redirect("staff")

    return _setup_redirect("staff")


@role_required(AcademicStaff.Role.QA_DEAN, allow_before_init=True)
def system_initialization_view(request):
    """
    بوابة التهيئة المركزية وبناء الهيكل الأكاديمي وتسكين الكوادر (Single Source of Truth).
    مقصورة على إدارة مركز/قسم الجودة (QA_DEAN) أو المشرف العام (superuser).
    """
    staff = getattr(request.user, "academic_staff", None)
    inst = InstitutionProfile.get_active()
    active_tab = (request.POST.get("tab") or request.GET.get("tab") or "identity").strip()
    if active_tab not in ("identity", "hierarchy", "staff", "permissions"):
        active_tab = "identity"

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        if active_tab == "identity" or action in (
            "save_institution_profile",
            "add_university_objective",
            "delete_university_objective",
        ):
            return _handle_identity_action(request, staff, action)
        if active_tab == "hierarchy" or action in (
            "create_faculty",
            "create_department",
            "update_unit",
            "add_unit_objective",
            "delete_unit_objective",
            "delete_unit",
            "create_program",
            "update_program",
            "delete_program",
            "create_academic_year",
            "create_academic_term",
        ):
            return _handle_hierarchy_action(request, inst, action)
        if active_tab == "staff" or action in (
            "create_staff",
            "update_staff_assignment",
            "toggle_staff_active",
        ):
            return _handle_staff_action(request, inst, staff, action)
        return _setup_redirect(active_tab)

    root_univ = (
        inst.root_university
        if (inst and inst.root_university_id)
        else AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.UNIVERSITY)
        .order_by("order", "pk")
        .first()
    )
    faculties = list(
        AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.FACULTY)
        .prefetch_related("academic_unit_objective")
        .annotate(prog_count=Count("academic_program"))
        .order_by("order", "pk")
    )
    departments = list(
        AcademicUnit.objects.filter(unit_type_2=AcademicUnit.UnitType2.DEPARTMENT)
        .select_related("parent_unit_id")
        .prefetch_related("academic_unit_objective")
        .annotate(prog_count=Count("academic_program"))
        .order_by("order", "pk")
    )
    dept_by_faculty: dict[int | None, list[AcademicUnit]] = {}
    for d in departments:
        dept_by_faculty.setdefault(d.parent_unit_id_id, []).append(d)

    programs = list(
        AcademicProgram.objects.select_related("academic_unit_id", "academic_unit_id__parent_unit_id")
        .annotate(spec_count=Count("program_specification"), plan_count=Count("study_plan"))
        .order_by("order", "pk")
    )
    progs_by_unit: dict[int, list[AcademicProgram]] = {}
    for p in programs:
        progs_by_unit.setdefault(p.academic_unit_id_id, []).append(p)

    hierarchy_tree = []
    for fac in faculties:
        fac_depts = dept_by_faculty.get(fac.pk, [])
        hierarchy_tree.append({
            "faculty": fac,
            "direct_programs": progs_by_unit.get(fac.pk, []),
            "departments": [
                {"department": d, "programs": progs_by_unit.get(d.pk, [])}
                for d in fac_depts
            ],
        })

    staff_list = list(
        AcademicStaff.objects.select_related("user", "academic_unit", "approved_by")
        .prefetch_related("assigned_programs", "assigned_courses")
        .order_by("role", "full_name")
    )
    compliance_rows = []
    binding_violations = 0
    for s in staff_list:
        ok, err_msg, _ = validate_role_unit_binding(
            s.role, s.academic_unit, assigned_programs=list(s.assigned_programs.all())
        )
        if not ok:
            binding_violations += 1
        compliance_rows.append({"staff": s, "is_valid": ok, "issue": err_msg})

    unit_objectives = (
        list(root_univ.objectives.all().order_by("objective_code", "pk")) if root_univ else []
    )

    context = {
        "staff": staff,
        "inst": inst,
        "root_univ": root_univ,
        "unit_objectives": unit_objectives,
        "active_tab": active_tab,
        "active_nav": "system_setup",
        "faculties": faculties,
        "departments": departments,
        "hierarchy_tree": hierarchy_tree,
        "programs": programs,
        "courses": Course.objects.all().order_by("course_code", "pk"),
        "academic_years": AcademicYear.objects.all().order_by("-year_title", "-pk"),
        "academic_terms": AcademicTerm.objects.all().order_by("order", "pk"),
        "term_type_choices": AcademicTerm.TermType.choices,
        "degree_type_choices": ProgramSpecification.DegreeTypes.choices,
        "study_system_choices": ProgramSpecification.StudySystems.choices,
        "attendance_system_choices": ProgramSpecification.AttendanceSystems.choices,
        "unit_choices": get_unit_tree_choices(),
        "role_choices": FOUR_ACTOR_ROLE_CHOICES,
        "staff_list": staff_list,
        "compliance_rows": compliance_rows,
        "binding_violations": binding_violations,
        "role_permission_matrix": ROLE_PERMISSION_MATRIX,
        "init_logs": WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.SYSTEM_INIT
        ).select_related("actor")[:12],
    }
    return render(request, "actors/qa_dean/system_setup.html", context)
