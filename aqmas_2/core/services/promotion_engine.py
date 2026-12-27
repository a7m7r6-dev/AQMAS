"""
محرك الاعتماد والترحيل التلقائي الذكي (`core/services/promotion_engine.py`):
يرحّل وثيقة توصيف البرنامج المعتمدة تلقائياً وبشكل ذري من `program_specs` إلى `academic_structure`
(شاملاً الأهداف والمخرجات وسمات الخريج ومصفوفات المواءمة والخطط وخريطة المنهج الرسمية وبنود التقييم والبيانات الوصفية).
"""

from __future__ import annotations

from decimal import Decimal
import re

from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from academic_structure.models import (
    AcademicLevel,
    AcademicProgram,
    AcademicUnit,
    AssessmentStrategy,
    Course,
    CourseOffering,
    CurriculumMap,
    Domain as AcadDomain,
    FacilityRequired,
    GraduateAttribute,
    ProgramAssessment,
    ProgramGradingScale,
    ProgramObjective,
    ProgramPILOs,
    ProgramPolicy,
    ProgramProjectAssessment,
    PromisingJob,
    StudyPlan,
    TeachingStrategy,
)
from core.models import ApprovalStatus
from course_specs.models import CourseOutcomes
from program_specs.models import (
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)

_LEVEL_AR_NAMES = {
    1: "المستوى الأول",
    2: "المستوى الثاني",
    3: "المستوى الثالث",
    4: "المستوى الرابع",
    5: "المستوى الخامس",
    6: "المستوى السادس",
}
_SEM_AR_NAMES = {1: "الفصل الأول", 2: "الفصل الثاني"}


def _parse_promising_job_lines(raw_text: str | None) -> list[tuple[str, str]]:
    from core.academic_domain import parse_promising_jobs

    return [(item["title"], item["description"]) for item in parse_promising_jobs(raw_text)]


def _degree_awarded_matches_type(
    degree_awarded: str | None, degree_type: str | None
) -> bool:
    """التحقق مما إذا كان المسمى الحالي للدرجة العلمية يطابق درجة التوصيف."""
    txt = (degree_awarded or "").strip().lower()
    dtype = (degree_type or "").strip().lower()
    if not txt or not dtype:
        return False
    if dtype == "bachelor's degree":
        return any(k in txt for k in ("بكالوريوس", "bachelor", "b.sc", "bsc", "b.s", "b.a"))
    if dtype == "master's":
        return any(k in txt for k in ("ماجستير", "master", "m.sc", "msc", "m.a"))
    if dtype == "doctorate":
        return any(k in txt for k in ("دكتوراه", "doctor", "ph.d", "phd"))
    if dtype == "higher diploma":
        return any(k in txt for k in ("دبلوم عال", "الدبلوم العال", "higher diploma", "postgraduate diploma"))
    if dtype == "diploma":
        if any(k in txt for k in ("دبلوم عال", "الدبلوم العال", "higher diploma")):
            return False
        return any(k in txt for k in ("دبلوم", "diploma"))
    return False


def _normalize_facility_type(raw: str | None) -> str:
    """مواءمة نوع المرفق المُرحّل إلى أحد اختيارات FacilityRequired.FacilityType المعتمدة."""
    val = (raw or "").strip()
    if not val:
        return FacilityRequired.FacilityType.OTHER
    if val in FacilityRequired.FacilityType.values:
        return val
    low = val.lower()
    mapping = {
        "learning resources": FacilityRequired.FacilityType.LEARNING_RESOURCES,
        "مصادر تعلم": FacilityRequired.FacilityType.LEARNING_RESOURCES,
        "مصادر التعلم": FacilityRequired.FacilityType.LEARNING_RESOURCES,
        "equipment & tools": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "equipment and tools": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "تجهيزات وأدوات": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "تجهيزات ومعدات": FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS,
        "lab": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "laboratory": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "مختبر": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "معمل / مختبر": FacilityRequired.FacilityType.PROGRAMMING_LAB,
        "classroom": FacilityRequired.FacilityType.CLASSROOM,
        "lecture hall": FacilityRequired.FacilityType.LECTURE_HALL,
        "smart classroom": FacilityRequired.FacilityType.SMART_CLASSROOM,
        "seminar room": FacilityRequired.FacilityType.SEMINAR_ROOM,
        "library": FacilityRequired.FacilityType.LIBRARY,
        "e-library": FacilityRequired.FacilityType.E_LIBRARY,
        "workshop": FacilityRequired.FacilityType.WORKSHOP,
        "ورشة": FacilityRequired.FacilityType.WORKSHOP,
        "clinic": FacilityRequired.FacilityType.CLINIC,
        "عيادة / مختبر سريري": FacilityRequired.FacilityType.CLINIC,
        "training center": FacilityRequired.FacilityType.TRAINING_CENTER,
        "server room": FacilityRequired.FacilityType.SERVER_ROOM,
        "media center": FacilityRequired.FacilityType.MEDIA_CENTER,
        "other": FacilityRequired.FacilityType.OTHER,
    }
    if low in mapping:
        return mapping[low]
    if "مختبر" in val or "معمل" in val or "lab" in low:
        return FacilityRequired.FacilityType.PROGRAMMING_LAB
    if "مكتبة" in val or "library" in low or "مصادر" in val or "learning resource" in low:
        return FacilityRequired.FacilityType.LEARNING_RESOURCES
    if "تجهيز" in val or "أدوات" in val or "معدات" in val or "equipment" in low:
        return FacilityRequired.FacilityType.EQUIPMENT_AND_TOOLS
    if "قاعة" in val or "classroom" in low or "hall" in low:
        return FacilityRequired.FacilityType.CLASSROOM
    if "ورشة" in val or "workshop" in low:
        return FacilityRequired.FacilityType.WORKSHOP
    if "عيادة" in val or "سريري" in val or "clinic" in low:
        return FacilityRequired.FacilityType.CLINIC
    if "تدريب" in val or "training" in low:
        return FacilityRequired.FacilityType.TRAINING_CENTER
    return FacilityRequired.FacilityType.OTHER


def _normalize_assessment_type(raw: str | None) -> str:
    """مواءمة الجهة المقيمة المُرحّلة إلى أحد اختيارات ProgramAssessment.AssessmentType المعتمدة."""
    val = (raw or "").strip()
    if not val:
        return ProgramAssessment.AssessmentType.OTHER
    if val in ProgramAssessment.AssessmentType.values:
        return val
    low = val.lower()
    if "quality assurance" in low or "ضمان الجودة" in val or "مركز الجودة" in val:
        return ProgramAssessment.AssessmentType.QA_CENTER_AND_DEPT
    if "dean" in low or "العميد" in val:
        return ProgramAssessment.AssessmentType.DEAN_AND_PROFESSORS
    if "labor market" in low or "سوق العمل" in val:
        return ProgramAssessment.AssessmentType.LABOR_MARKET_REPS
    if "graduate" in low or "خريج" in val or "الخريجون" in val:
        return ProgramAssessment.AssessmentType.GRADUATES
    if "student" in low or "طلبة" in val or "الطلبة" in val or "طلاب" in val:
        return ProgramAssessment.AssessmentType.LAST_LEVEL_STUDENTS
    if "staff" in low or "professor" in low or "أعضاء هيئة التدريس" in val or "التدريس" in val:
        return ProgramAssessment.AssessmentType.ACADEMIC_STAFF
    if "employer" in low or "stakeholder" in low or "أرباب العمل" in val or "المصلحة" in val:
        return ProgramAssessment.AssessmentType.EMPLOYERS
    return ProgramAssessment.AssessmentType.OTHER


def _normalize_assessment_sample(raw: str | None) -> str:
    """مواءمة حجم/نوع العينة المُرحّل إلى أحد اختيارات ProgramAssessment.SampleType المعتمدة."""
    val = (raw or "").strip()
    if not val or val in ("-", "—", "–", "N/A", "none", "None"):
        return ProgramAssessment.SampleType.NOT_SPECIFIED
    if val in ProgramAssessment.SampleType.values:
        return val
    low = val.lower()
    if low in ("all", "100%", "100", "الكل", "جميع", "الجميع") or "الكل" in val:
        return ProgramAssessment.SampleType.ALL
    if "random" in low or "عشوائي" in val:
        return ProgramAssessment.SampleType.RANDOM_SAMPLE
    if "representative" in low or "ممثل" in val:
        return ProgramAssessment.SampleType.REPRESENTATIVE
    return ProgramAssessment.SampleType.REPRESENTATIVE


def _normalize_cmap_level(raw: str | None) -> str:
    val = (raw or "").strip().lower()
    if val in (MappingPILOsWithCourse.Level.ADVANCED, "m/a", "ma", "a", "3"):
        return CurriculumMap.Level.MASTERED
    if val in (MappingPILOsWithCourse.Level.INTERMEDIATE, "p", "m", "2"):
        return CurriculumMap.Level.PRACTICED
    return CurriculumMap.Level.INTRODUCTORY


def _safe_prune_queryset(qs) -> int:
    """حذف السجلات المتقادمة بأمان مع احترام علاقات models.PROTECT دون كسر المعاملة."""
    pruned = 0
    for obj in list(qs):
        try:
            obj.delete()
            pruned += 1
        except ProtectedError:
            continue
    return pruned


def _resolve_course_owning_unit(
    course_source: str,
    dept: AcademicUnit | None,
    faculty: AcademicUnit | None,
    university: AcademicUnit | None,
) -> AcademicUnit | None:
    if course_source == Course.CourseSource.UNIVERSITY:
        return university or faculty or dept
    if course_source == Course.CourseSource.FACULTY:
        return faculty or dept or university
    return dept or faculty or university


@transaction.atomic
def approve_and_promote_program_specification(
    spec: ProgramSpecification, actor_user=None
) -> dict[str, int]:
    """
    اعتماد إصدار وثيقة توصيف البرنامج من قِبل ضابط الجودة وترحيل كافة صياغاته
    ومصفوفاته النهائية المعتمدة تلقائياً (Smart Upsert + استقلالية كاملة لـ academic_structure).
    """
    program = spec.academic_program_id
    dept, faculty, university = program.get_hierarchy_chain()
    today = timezone.now().date()

    # 1. أرشفة الإصدارات السابقة واعتماد الإصدار الحالي
    ProgramSpecification.objects.filter(
        academic_program_id=program, is_active=True
    ).exclude(pk=spec.pk).update(is_active=False, status=ApprovalStatus.ARCHIVED)

    spec.status = ApprovalStatus.APPROVED
    spec.is_active = True
    spec.last_approval_date = today
    if actor_user is not None:
        spec.updated_by = actor_user
    spec.save(update_fields=["status", "is_active", "last_approval_date", "updated_by", "updated"])

    # 2. تحديث بيانات البرنامج الأساسية والوصفية المعتمدة في academic_structure
    total_spec_ch = spec.compute_total_credit_hours()
    program.mission = (spec.mission or "").strip()
    program.introduction = (spec.introduction or spec.specification_text or "").strip()
    program.admission_qualifications = (spec.admission_qualifications or "").strip()
    program.graduation_requirements = (spec.graduation_requirements or "").strip()
    program.training_assessment = (spec.training_assessment or "").strip()
    program.study_system = spec.study_system or ""
    program.attendance_system = spec.attendance_system or ""
    program.language_of_instruction = (spec.language_of_instruction or "").strip()
    program.responsible_unit = (spec.responsible_unit or "").strip()
    program.place_implementation = (spec.place_implementation or "").strip()
    program.participators = (spec.participators or "").strip()
    if spec.degree_type and not _degree_awarded_matches_type(
        program.degree_awarded, spec.degree_type
    ):
        program.degree_awarded = spec.get_degree_type_display()
    if spec.duration_semesters:
        program.duration_years = max(1, int((spec.duration_semesters + 1) // 2))
    if spec.passing_grade is not None:
        program.passing_grade = spec.passing_grade
    program.approval_date = today
    program.total_credit_hours = total_spec_ch
    if actor_user is not None:
        program.updated_by = actor_user
    program.save()

    # 3. ترحيل المجالات العلمية (Domain)
    spec_domain_to_acad: dict[int, AcadDomain] = {}
    for idx, sd in enumerate(
        SpecDomain.objects.filter(program_specification=spec).order_by("theme_code", "order", "pk"),
        start=1,
    ):
        acad_dom, _ = AcadDomain.objects.update_or_create(
            academic_program_id=program,
            theme_code=str(sd.theme_code),
            defaults={
                "domain_name": sd.domain_name[:150],
                "order": min(10, max(1, idx)),
                "updated_by": actor_user,
            },
        )
        spec_domain_to_acad[sd.pk] = acad_dom
    promoted_domain_ids = {d.pk for d in spec_domain_to_acad.values()}

    # 4. ترحيل أهداف البرنامج النهائية
    olm_to_po: dict[int, ProgramObjective] = {}
    promoted_objectives = 0
    spec_olms = list(
        ObjectivesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_objective")
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "pk")
    )
    for idx, olm in enumerate(spec_olms, start=1):
        final_txt = (olm.final_objective_version or "").strip()
        if not final_txt:
            continue
        code = (olm.objective_code or f"PO{idx}").strip()[:20]
        po = olm.program_objective
        if po and po.academic_program_id_id != program.pk:
            po = None
        if po is None:
            po = ProgramObjective.objects.filter(
                academic_program_id=program, objective_id=code
            ).first()
        if po is None:
            po = ProgramObjective.objects.create(
                academic_program_id=program,
                objective_id=code,
                objective_text=final_txt,
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            if po.objective_id != code and not ProgramObjective.objects.filter(
                academic_program_id=program, objective_id=code
            ).exclude(pk=po.pk).exists():
                po.objective_id = code
            po.objective_text = final_txt
            po.order = idx
            if actor_user is not None:
                po.updated_by = actor_user
            po.save()
        if olm.program_objective_id != po.pk:
            ObjectivesLinkingMapping.objects.filter(pk=olm.pk).update(program_objective=po)
        olm_to_po[olm.pk] = po
        promoted_objectives += 1
    promoted_po_ids = {po.pk for po in olm_to_po.values()}

    lol_to_pos: dict[int, list[ProgramObjective]] = {}
    for olm in spec_olms:
        po_obj = olm_to_po.get(olm.pk)
        if po_obj is None:
            continue
        for linked_lol in olm.learning_outcomes_linking_id.all():
            lol_to_pos.setdefault(linked_lol.pk, []).append(po_obj)

    # 5. ترحيل مخرجات التعلم النهائية + مزامنة M2M بالأهداف
    lol_to_pilo: dict[int, ProgramPILOs] = {}
    for idx, lol in enumerate(
        LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec)
        .select_related("program_pilo")
        .order_by("pilos_type", "order", "pk"),
        start=1,
    ):
        final_txt = (lol.final_version or "").strip()
        if not final_txt:
            continue
        d_code = lol.domain_code if lol.domain_code in ("A", "B", "C", "D") else "A"
        code = (lol.plo_code or f"{d_code}{idx}").strip()[:20]
        pilo = lol.program_pilo
        if pilo and pilo.academic_program_id_id != program.pk:
            pilo = None
        if pilo is None:
            pilo = ProgramPILOs.objects.filter(
                academic_program_id=program, plo_code=code
            ).first()
        if pilo is None:
            pilo = ProgramPILOs.objects.create(
                academic_program_id=program,
                plo_code=code,
                pilos_type=d_code,
                pilos_text=final_txt,
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            if pilo.plo_code != code and not ProgramPILOs.objects.filter(
                academic_program_id=program, plo_code=code
            ).exclude(pk=pilo.pk).exists():
                pilo.plo_code = code
            pilo.pilos_type = d_code
            pilo.pilos_text = final_txt
            pilo.order = idx
            if actor_user is not None:
                pilo.updated_by = actor_user
            pilo.save()
        pilo.objectives.set(lol_to_pos.get(lol.pk, []))
        if lol.program_pilo_id != pilo.pk:
            LearningOutcomesLinkingMapping.objects.filter(pk=lol.pk).update(program_pilo=pilo)
        lol_to_pilo[lol.pk] = pilo
    promoted_pilo_ids = {p.pk for p in lol_to_pilo.values()}

    # 6. ترحيل طرق التدريس والتقييم ومواءمتها مباشرة على ProgramPILOs (بالإضافة إلى PILOStrategyAlignment)
    spec_ts_to_acad: dict[int, TeachingStrategy] = {}
    for idx, sts in enumerate(
        SpecTeachingStrategy.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        ts_obj, _ = TeachingStrategy.objects.update_or_create(
            academic_program_id=program,
            teaching_strategy_name=sts.strategy_name[:150],
            defaults={
                "teaching_strategy_description": sts.description or "",
                "order": idx,
                "updated_by": actor_user,
            },
        )
        spec_ts_to_acad[sts.pk] = ts_obj
    promoted_ts_ids = {t.pk for t in spec_ts_to_acad.values()}

    spec_as_to_acad: dict[int, AssessmentStrategy] = {}
    for idx, sas in enumerate(
        SpecAssessmentStrategy.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        as_obj, _ = AssessmentStrategy.objects.update_or_create(
            academic_program_id=program,
            assessment_strategy_name=sas.strategy_name[:150],
            defaults={
                "assessment_strategy_description": sas.description or "",
                "order": idx,
                "updated_by": actor_user,
            },
        )
        spec_as_to_acad[sas.pk] = as_obj
    promoted_as_ids = {a.pk for a in spec_as_to_acad.values()}

    seen_pilo_strategy_ids: set[int] = set()
    for psa in PILOStrategyAlignment.objects.filter(program_specification=spec).prefetch_related(
        "spec_teaching_strategies", "spec_assessment_strategies"
    ):
        linked_pilo = lol_to_pilo.get(psa.pilo_linking_id) if psa.pilo_linking_id else None
        if linked_pilo and psa.pilo_id != linked_pilo.pk:
            PILOStrategyAlignment.objects.filter(pk=psa.pk).update(pilo=linked_pilo)
        acad_ts_list = [
            spec_ts_to_acad[s.pk]
            for s in psa.spec_teaching_strategies.all()
            if s.pk in spec_ts_to_acad
        ]
        acad_as_list = [
            spec_as_to_acad[s.pk]
            for s in psa.spec_assessment_strategies.all()
            if s.pk in spec_as_to_acad
        ]
        psa.teaching_strategies.set(acad_ts_list)
        psa.assessment_strategies.set(acad_as_list)
        if linked_pilo is not None:
            linked_pilo.teaching_strategies.set(acad_ts_list)
            linked_pilo.assessment_strategies.set(acad_as_list)
            seen_pilo_strategy_ids.add(linked_pilo.pk)
    for p_obj in lol_to_pilo.values():
        if p_obj.pk not in seen_pilo_strategy_ids:
            p_obj.teaching_strategies.clear()
            p_obj.assessment_strategies.clear()

    # 7. ترحيل السياسات، سلم التقديرات، المرافق، خطة التقييم، بنود مشروع التخرج، سمات الخريج، الوظائف الواعدة
    promoted_policy_ids: set[int] = set()
    for idx, sp in enumerate(
        SpecProgramPolicy.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        pol_obj, _ = ProgramPolicy.objects.update_or_create(
            academic_program_id=program,
            policy_title=sp.policy_title[:150],
            defaults={"policy_text": sp.policy_text, "order": idx, "updated_by": actor_user},
        )
        promoted_policy_ids.add(pol_obj.pk)
    _safe_prune_queryset(
        ProgramPolicy.objects.filter(academic_program_id=program).exclude(pk__in=promoted_policy_ids)
    )
    promoted_policies = len(promoted_policy_ids)

    promoted_grading_ids: set[int] = set()
    for idx, sg in enumerate(
        SpecGradingScale.objects.filter(program_specification=spec).order_by("-min_score", "order", "pk"),
        start=1,
    ):
        gs_obj, _ = ProgramGradingScale.objects.update_or_create(
            academic_program_id=program,
            grade_ar=sg.grade_ar[:80],
            defaults={
                "grade_en": sg.grade_en[:80],
                "min_score": sg.min_score,
                "max_score": sg.max_score,
                "is_passing": sg.is_passing,
                "order": idx,
                "updated_by": actor_user,
            },
        )
        promoted_grading_ids.add(gs_obj.pk)
    _safe_prune_queryset(
        ProgramGradingScale.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_grading_ids
        )
    )
    promoted_grading = len(promoted_grading_ids)

    promoted_facility_ids: set[int] = set()
    for idx, sf in enumerate(
        SpecFacilityRequired.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        norm_ftype = _normalize_facility_type(sf.facility_type)
        fac_obj, _ = FacilityRequired.objects.update_or_create(
            academic_program_id=program,
            facility_name=sf.facility_name[:150],
            defaults={
                "facility_type": norm_ftype,
                "order": idx,
                "updated_by": actor_user,
            },
        )
        promoted_facility_ids.add(fac_obj.pk)
    _safe_prune_queryset(
        FacilityRequired.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_facility_ids
        )
    )
    promoted_facilities = len(promoted_facility_ids)

    promoted_assessment_ids: set[int] = set()
    for idx, spa in enumerate(
        SpecProgramAssessment.objects.filter(program_specification=spec).order_by("order", "pk"),
        start=1,
    ):
        norm_atype = _normalize_assessment_type(spa.assessment_type)
        norm_sample = _normalize_assessment_sample(spa.sample)
        existing_pa = (
            ProgramAssessment.objects.filter(
                academic_program_id=program, assessment_type=norm_atype
            )
            .exclude(pk__in=promoted_assessment_ids)
            .order_by("order", "pk")
            .first()
        )
        if existing_pa is None:
            pa_obj = ProgramAssessment.objects.create(
                academic_program_id=program,
                assessment_type=norm_atype,
                instruments_used=spa.instruments_used or "",
                sample=norm_sample,
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            existing_pa.instruments_used = spa.instruments_used or ""
            existing_pa.sample = norm_sample
            existing_pa.order = idx
            if actor_user is not None:
                existing_pa.updated_by = actor_user
            existing_pa.save()
            pa_obj = existing_pa
        promoted_assessment_ids.add(pa_obj.pk)
    _safe_prune_queryset(
        ProgramAssessment.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_assessment_ids
        )
    )
    promoted_assessments = len(promoted_assessment_ids)

    # ترحيل بنود تقييم مشروع التخرج مباشرة إلى academic_structure.ProgramProjectAssessment
    ProgramProjectAssessment.objects.filter(academic_program=program).delete()
    promoted_proj_items = 0
    for idx, pi in enumerate(
        ProjectAssessmentItem.objects.filter(program_specification=spec).order_by(
            "display_order", "pk"
        ),
        start=1,
    ):
        ProgramProjectAssessment.objects.create(
            academic_program=program,
            item_title=pi.item_title,
            marks_distribution=pi.marks_distribution,
            display_order=pi.display_order or idx,
            order=idx,
            created_by=actor_user,
            updated_by=actor_user,
        )
        promoted_proj_items += 1

    # ترحيل سمات الخريج ومصفوفة GA × PILO مباشرة إلى GraduateAttribute.pilos
    promoted_ga_ids: set[int] = set()
    for idx, gs in enumerate(
        GraduateSpecification.objects.filter(program_specification_id=spec)
        .select_related("graduate_attribute")
        .prefetch_related("learning_outcomes_linking_id")
        .order_by("order", "pk"),
        start=1,
    ):
        ga_code = (gs.attribute_code or f"GA{idx}").strip()[:20]
        ga = gs.graduate_attribute
        if ga and ga.academic_program_id_id != program.pk:
            ga = None
        if ga is None:
            ga = GraduateAttribute.objects.filter(
                academic_program_id=program, attribute_code=ga_code
            ).first()
        if ga is None:
            ga = GraduateAttribute.objects.create(
                academic_program_id=program,
                attribute_code=ga_code,
                attribute_name=gs.title[:150],
                description=gs.description or "",
                order=idx,
                created_by=actor_user,
                updated_by=actor_user,
            )
        else:
            if ga.attribute_code != ga_code and not GraduateAttribute.objects.filter(
                academic_program_id=program, attribute_code=ga_code
            ).exclude(pk=ga.pk).exists():
                ga.attribute_code = ga_code
            ga.attribute_name = gs.title[:150]
            ga.description = gs.description or ""
            ga.order = idx
            if actor_user is not None:
                ga.updated_by = actor_user
            ga.save()
        if gs.graduate_attribute_id != ga.pk:
            GraduateSpecification.objects.filter(pk=gs.pk).update(graduate_attribute=ga)
        linked_acad_pilos = [
            lol_to_pilo[l.pk]
            for l in gs.learning_outcomes_linking_id.all()
            if l.pk in lol_to_pilo
        ]
        gs.pilos.set(linked_acad_pilos)
        ga.pilos.set(linked_acad_pilos)
        promoted_ga_ids.add(ga.pk)
    _safe_prune_queryset(
        GraduateAttribute.objects.filter(academic_program_id=program).exclude(
            pk__in=promoted_ga_ids
        )
    )
    promoted_gas = len(promoted_ga_ids)

    promoted_job_ids: set[int] = set()
    for idx, (j_title, j_desc) in enumerate(_parse_promising_job_lines(spec.promising_jobs), start=1):
        job_obj, _ = PromisingJob.objects.update_or_create(
            academic_program_id=program,
            job_title=j_title,
            defaults={"job_description": j_desc, "job_order": idx, "order": idx, "updated_by": actor_user},
        )
        promoted_job_ids.add(job_obj.pk)
    _safe_prune_queryset(
        PromisingJob.objects.filter(academic_program_id=program).exclude(pk__in=promoted_job_ids)
    )
    promoted_jobs = len(promoted_job_ids)

    # 8. ترحيل المقررات النهائية على 3 تمريرات آمنة مع تحديد owning_unit
    all_cls = list(
        CoursesLinking.objects.filter(program_specification_id=spec)
        .select_related("domain_id", "program_course", "parent_elective_course", "pre_request", "course_request")
        .order_by("level_number", "semester_number", "order_in_domain", "order", "pk")
    )
    cl_to_acad_course: dict[int, Course] = {}
    shared_course_ids: set[int] = set()

    def _upsert_course_from_cl(cl: CoursesLinking, parent_course: Course | None = None) -> Course:
        acad_dom = spec_domain_to_acad.get(cl.domain_id_id) if cl.domain_id_id else None
        raw_code = (cl.course_code or f"{program.program_code[:4]}{cl.level_number}{cl.semester_number}{cl.order_in_domain}").strip()[:40]
        c_src = cl.course_source or Course.CourseSource.PROGRAM
        target_owner = _resolve_course_owning_unit(c_src, dept, faculty, university)

        existing = cl.program_course
        is_shared_catalog = False
        if existing is not None:
            is_shared_catalog = CourseOffering.objects.filter(course=existing).exclude(
                study_plan__academic_program_id=program
            ).exists()
        else:
            cand = Course.objects.filter(course_code__iexact=raw_code).first()
            if cand is not None:
                other_plan = CourseOffering.objects.filter(course=cand).exclude(
                    study_plan__academic_program_id=program
                ).exists()
                if not other_plan:
                    existing = cand
                elif (
                    c_src in (Course.CourseSource.UNIVERSITY, Course.CourseSource.FACULTY)
                    and cand.course_source in (Course.CourseSource.UNIVERSITY, Course.CourseSource.FACULTY)
                    and (
                        (cand.arabic_name or "").strip() == (cl.final_course_name or "").strip()
                        or (
                            bool(cand.english_name and cl.english_name)
                            and cand.english_name.strip().lower() == cl.english_name.strip().lower()
                        )
                    )
                    and (cand.credit_hours or Decimal("0.00")) == (cl.credit_hours or Decimal("0.00"))
                ):
                    existing = cand
                    is_shared_catalog = True
                else:
                    suffix = 1
                    unique_code = f"{program.program_code[:8]}-{raw_code}"[:40]
                    while Course.objects.filter(course_code__iexact=unique_code).exists():
                        suffix += 1
                        unique_code = f"{program.program_code[:6]}-{raw_code}-{suffix}"[:40]
                    raw_code = unique_code

        lvl_clamped = min(6, max(1, int(cl.level_number or 1)))
        sem_clamped = 2 if int(cl.semester_number or 1) == 2 else 1
        ord_clamped = min(9, max(1, int(cl.order_in_domain or 1)))
        cl_credit = cl.credit_hours if cl.credit_hours is not None else Decimal("0.00")

        if existing is None:
            c_obj = Course(
                course_code=raw_code,
                arabic_name=(cl.final_course_name or raw_code)[:150],
                english_name=(cl.english_name or "")[:150],
                description=cl.description or "",
                course_type=cl.course_type or Course.CourseType.MANDATORY,
                course_source=c_src,
                course_nature=cl.course_nature or Course.CourseNature.COURSE,
                elective_mode=cl.elective_mode or Course.ElectiveMode.NOT_ELECTIVE,
                parent_elective_course=parent_course,
                owning_unit=target_owner,
                lecture_hours=cl.lecture_hours or 0,
                practical_hours=cl.practical_hours or 0,
                tutorial_hours=cl.tutorial_hours or 0,
                training_hours=cl.training_hours or 0,
                credit_hours=cl_credit,
                level_number=lvl_clamped,
                semester_number=sem_clamped,
                domain=acad_dom,
                order_in_domain=ord_clamped,
                created_by=actor_user,
                updated_by=actor_user,
            )
            c_obj.save()
        elif is_shared_catalog:
            shared_course_ids.add(existing.pk)
            changed = False
            if not existing.english_name and cl.english_name:
                existing.english_name = cl.english_name[:150]
                changed = True
            if not existing.description and cl.description:
                existing.description = cl.description
                changed = True
            if not existing.owning_unit_id and target_owner is not None:
                existing.owning_unit = target_owner
                changed = True
            if changed:
                if actor_user is not None:
                    existing.updated_by = actor_user
                existing.save()
            c_obj = existing
        else:
            if existing.course_code != raw_code and not Course.objects.filter(
                course_code__iexact=raw_code
            ).exclude(pk=existing.pk).exists():
                existing.course_code = raw_code
            existing.arabic_name = (cl.final_course_name or raw_code)[:150]
            existing.english_name = (cl.english_name or "")[:150]
            existing.description = cl.description or ""
            existing.course_type = cl.course_type or Course.CourseType.MANDATORY
            existing.course_source = c_src
            existing.course_nature = cl.course_nature or Course.CourseNature.COURSE
            existing.elective_mode = cl.elective_mode or Course.ElectiveMode.NOT_ELECTIVE
            existing.parent_elective_course = parent_course
            existing.owning_unit = target_owner
            existing.lecture_hours = cl.lecture_hours or 0
            existing.practical_hours = cl.practical_hours or 0
            existing.tutorial_hours = cl.tutorial_hours or 0
            existing.training_hours = cl.training_hours or 0
            existing.credit_hours = cl_credit
            existing.level_number = lvl_clamped
            existing.semester_number = sem_clamped
            existing.domain = acad_dom
            existing.order_in_domain = ord_clamped
            if actor_user is not None:
                existing.updated_by = actor_user
            existing.save()
            c_obj = existing

        CoursesLinking.objects.filter(pk=cl.pk).update(
            program_course=c_obj, program_domain=acad_dom
        )
        return c_obj

    for cl in all_cls:
        if cl.elective_mode != CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
            cl_to_acad_course[cl.pk] = _upsert_course_from_cl(cl, parent_course=None)

    active_options_by_slot: dict[int, set[int]] = {}
    for cl in all_cls:
        if cl.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
            p_course = cl_to_acad_course.get(cl.parent_elective_course_id)
            opt_c = _upsert_course_from_cl(cl, parent_course=p_course)
            cl_to_acad_course[cl.pk] = opt_c
            if p_course is not None:
                active_options_by_slot.setdefault(p_course.pk, set()).add(opt_c.pk)

    promoted_slot_ids = {
        c.pk
        for cl_i, c in ((cl_i, cl_to_acad_course.get(cl_i.pk)) for cl_i in all_cls)
        if c is not None and cl_i.elective_mode == CoursesLinking.ElectiveMode.PLAN_SLOT
    }
    for slot_pk in promoted_slot_ids:
        keep_opt_ids = active_options_by_slot.get(slot_pk, set())
        Course.objects.filter(parent_elective_course_id=slot_pk).exclude(
            pk__in=keep_opt_ids
        ).update(
            parent_elective_course=None,
            elective_mode=Course.ElectiveMode.NOT_ELECTIVE,
        )

    for cl in all_cls:
        c_obj = cl_to_acad_course.get(cl.pk)
        if not c_obj or c_obj.pk in shared_course_ids:
            continue
        pre_c = cl_to_acad_course.get(cl.pre_request_id) if cl.pre_request_id else None
        co_c = cl_to_acad_course.get(cl.course_request_id) if cl.course_request_id else None
        if c_obj.pre_request_id != (pre_c.pk if pre_c else None) or c_obj.course_request_id != (
            co_c.pk if co_c else None
        ):
            Course.objects.filter(pk=c_obj.pk).update(pre_request=pre_c, course_request=co_c)

    # 9. بناء وتفعيل الخطة الدراسية الرسمية
    StudyPlan.objects.filter(academic_program_id=program, is_active=True).exclude(
        program_specification=spec
    ).update(is_active=False)

    year_match = re.search(r"(\d{4})", spec.academic_year or "")
    start_year = int(year_match.group(1)) if year_match else (today.year or 1)
    study_name = f"الخطة الدراسية المعتمدة — {program.program_code} (v{spec.version_number})"[:150]

    study_plan = StudyPlan.objects.filter(
        academic_program_id=program, program_specification=spec
    ).first()
    if study_plan is None:
        study_plan = StudyPlan.objects.filter(
            academic_program_id=program, study_name=study_name, start_year=start_year
        ).first()
    if study_plan is None:
        study_plan = StudyPlan.objects.create(
            academic_program_id=program,
            program_specification=spec,
            study_name=study_name,
            start_year=start_year,
            total_credit_hours=total_spec_ch,
            is_active=True,
            created_by=actor_user,
            updated_by=actor_user,
        )
    else:
        study_plan.program_specification = spec
        study_plan.total_credit_hours = total_spec_ch
        study_plan.is_active = True
        if actor_user is not None:
            study_plan.updated_by = actor_user
        study_plan.save()

    promoted_offerings = 0
    promoted_plan_course_ids: set[int] = set()
    for cl in all_cls:
        if cl.elective_mode == CoursesLinking.ElectiveMode.ELECTIVE_OPTION:
            continue
        c_obj = cl_to_acad_course.get(cl.pk)
        if not c_obj:
            continue
        lvl_int = min(6, max(1, int(cl.level_number or 1)))
        sem_int = 2 if int(cl.semester_number or 1) == 2 else 1
        lvl_str = str(lvl_int)
        sem_str = str(sem_int)
        acad_level, _ = AcademicLevel.objects.get_or_create(
            level_number=lvl_str,
            semester_number=sem_str,
            defaults={
                "level_code": f"L{lvl_str}-S{sem_str}",
                "academic_year_name": _LEVEL_AR_NAMES.get(lvl_int, f"المستوى {lvl_str}"),
                "semester_name": _SEM_AR_NAMES.get(sem_int, f"الفصل {sem_str}"),
            },
        )
        acad_dom = spec_domain_to_acad.get(cl.domain_id_id) if cl.domain_id_id else None
        CourseOffering.objects.update_or_create(
            study_plan=study_plan,
            course=c_obj,
            defaults={
                "academic_level": acad_level,
                "domain": acad_dom,
                "semester_number": sem_int,
                "course_type_override": (
                    cl.course_type
                    if (c_obj.pk in shared_course_ids and cl.course_type != c_obj.course_type)
                    else ""
                ),
                "course_source_override": (
                    cl.course_source
                    if (c_obj.pk in shared_course_ids and cl.course_source != c_obj.course_source)
                    else ""
                ),
                "updated_by": actor_user,
            },
        )
        promoted_plan_course_ids.add(c_obj.pk)
        promoted_offerings += 1

    CourseOffering.objects.filter(study_plan=study_plan).exclude(
        course_id__in=promoted_plan_course_ids
    ).delete()

    computed_plan_ch = study_plan.compute_total_credit_hours()
    StudyPlan.objects.filter(pk=study_plan.pk).update(total_credit_hours=computed_plan_ch)
    program.total_credit_hours = computed_plan_ch
    program.save(update_fields=["total_credit_hours", "updated"])

    # 10. ترحيل خريطة المنهج الرسمية إلى academic_structure.CurriculumMap + تحديث CourseOutcomes
    promoted_cmap = 0
    promoted_cmap_keys: set[tuple[int, int]] = set()
    for cm in MappingPILOsWithCourse.objects.filter(
        learning_outcomes_linking_id__program_specification_id=spec,
        courses_linking_id__program_specification_id=spec,
    ):
        p_c = cl_to_acad_course.get(cm.courses_linking_id_id)
        p_lo = lol_to_pilo.get(cm.learning_outcomes_linking_id_id)
        if p_c and p_lo:
            MappingPILOsWithCourse.objects.filter(pk=cm.pk).update(course=p_c, pilo=p_lo)
            cmap_entry, _ = CurriculumMap.objects.update_or_create(
                study_plan=study_plan,
                course=p_c,
                pilo=p_lo,
                defaults={
                    "academic_program": program,
                    "level": _normalize_cmap_level(cm.level),
                    "updated_by": actor_user,
                },
            )
            CourseOutcomes.objects.filter(mapping_pilos_with_course_id=cm.pk).update(
                curriculum_map_entry=cmap_entry, pilo=p_lo
            )
            promoted_cmap_keys.add((p_c.pk, p_lo.pk))
            promoted_cmap += 1

    # تنظيف خلايا CurriculumMap المتقادمة لنفس الخطة الدراسية
    for existing_cm in list(CurriculumMap.objects.filter(study_plan=study_plan)):
        if (existing_cm.course_id, existing_cm.pilo_id) not in promoted_cmap_keys:
            try:
                existing_cm.delete()
            except ProtectedError:
                pass

    referenced_cm_ids = set(
        CourseOutcomes.objects.filter(mapping_pilos_with_course__isnull=False).values_list(
            "mapping_pilos_with_course_id", flat=True
        )
    )
    (
        MappingPILOsWithCourse.objects.filter(
            learning_outcomes_linking_id__program_specification_id__academic_program_id=program
        )
        .exclude(learning_outcomes_linking_id__program_specification_id=spec)
        .exclude(pk__in=referenced_cm_ids)
        .update(course=None, pilo=None)
    )

    # 11. تنظيف السجلات المتقادمة في المجالات والأهداف والمخرجات والاستراتيجيات
    _safe_prune_queryset(
        AcadDomain.objects.filter(academic_program_id=program).exclude(pk__in=promoted_domain_ids)
    )
    _safe_prune_queryset(
        ProgramObjective.objects.filter(academic_program_id=program).exclude(pk__in=promoted_po_ids)
    )
    _safe_prune_queryset(
        ProgramPILOs.objects.filter(academic_program_id=program).exclude(pk__in=promoted_pilo_ids)
    )
    _safe_prune_queryset(
        TeachingStrategy.objects.filter(academic_program_id=program).exclude(pk__in=promoted_ts_ids)
    )
    _safe_prune_queryset(
        AssessmentStrategy.objects.filter(academic_program_id=program).exclude(pk__in=promoted_as_ids)
    )

    return {
        "domains": len(spec_domain_to_acad),
        "objectives": promoted_objectives,
        "pilos": len(lol_to_pilo),
        "teaching_strategies": len(spec_ts_to_acad),
        "assessment_strategies": len(spec_as_to_acad),
        "policies": promoted_policies,
        "grading_scales": promoted_grading,
        "facilities": promoted_facilities,
        "program_assessments": promoted_assessments,
        "project_assessments": promoted_proj_items,
        "graduate_attributes": promoted_gas,
        "promising_jobs": promoted_jobs,
        "courses": len(cl_to_acad_course),
        "offerings": promoted_offerings,
        "curriculum_cells": promoted_cmap,
        "study_plan_id": study_plan.pk,
    }


@transaction.atomic
def approve_program_specification_version(spec: ProgramSpecification, actor_user=None) -> dict[str, int]:
    """دالة توافقية تستدعي محرك الاعتماد والترحيل التلقائي إلى academic_structure."""
    return approve_and_promote_program_specification(spec, actor_user=actor_user)


@transaction.atomic
def promote_program_specification(spec: ProgramSpecification, actor_user=None) -> dict[str, int]:
    """دالة الترحيل التلقائي الرسمية (program_specs ➔ academic_structure)."""
    return approve_and_promote_program_specification(spec, actor_user=actor_user)
