"""
خدمات إنشاء واستدعاء بيانات توصيف المقرر تلقائياً من السجل الرسمي للبرنامج
(`course_specs/services/course_builder.py`):
- استدعاء كافة بيانات المقرر الأساسية، اللغة، المكان، المتطلبات، ومخرجات البرنامج (PILOs)
  وخريطة المنهج (CurriculumMap) واستراتيجيات التدريس والتقييم، والسياسات/التقييمات/المراجع
  من توصيفات جاهزة بحيث يستطيع المستخدم اختيار ما يريده بسهولة من نفس المكان.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.db.models import Max, Q

from academic_structure.models import (
    AssessmentStrategy,
    Course,
    CourseOffering,
    CurriculumMap,
    ProgramPILOs,
    TeachingStrategy,
)
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    SubTopic,
    TargetLevel,
    TheoreticalTopic,
)
from program_specs.models import ProgramSpecification

_RESOURCE_TYPE_ORDER = {
    LearningResource.SourcesTypes.ONE: 1,
    LearningResource.SourcesTypes.TWO: 2,
    LearningResource.SourcesTypes.THREE: 3,
}


def _norm_key(val: str | None) -> str:
    return " ".join((val or "").strip().lower().split())


def _split_task_text(raw: str | None) -> tuple[str, str]:
    txt = (raw or "").strip()
    if not txt:
        return "", ""
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if len(lines) == 1:
        return lines[0], ""
    return lines[0], " ".join(lines[1:])


def _cilo_codes_csv(qs_or_list) -> str:
    codes = []
    seen = set()
    for c in qs_or_list:
        code = (getattr(c, "learning_outcome_code", "") or "").strip()
        low = code.lower()
        if code and low not in seen:
            seen.add(low)
            codes.append(code)
    return ", ".join(codes)


def build_content_catalog(
    allowed_specs: list[CourseSpecification] | None = None,
    *,
    source_spec: CourseSpecification | None = None,
    existing_course: Course | None = None,
    default_checked: bool = False,
) -> dict:
    """
    تجهيز كتالوج مرتّب وكامل لكافة بيانات المحتوى والتقييم والمراجع والسياسات المتاحة:
    1. المواضيع النظرية (TheoreticalTopic + SubTopic)
    2. المهام والتجارب العملية (PracticalTask)
    3. أنشطة وأساليب التقييم وتوزيع الدرجات (ActivitiesAndAssessmentMethod)
    4. مراجع ومصادر التعلم (LearningResource — مرتّبة حسب النوع 1/2/3)
    5. سياسات وضوابط المقرر (CoursePolicy)
    عند عدم اختيار توصيف مرجعي (source_spec=None)، تُجمع البيانات الفريدة من التوصيفات
    المتاحة (مع أولوية المعتمد) وتكون غير مشيّك عليها افتراضياً.
    """
    specs_list = list(allowed_specs or [])
    if source_spec is not None:
        target_specs = [source_spec]
    else:
        target_specs = sorted(
            specs_list,
            key=lambda s: (
                0 if s.status == ApprovalStatus.APPROVED else 1,
                0 if s.is_active else 1,
                -(s.version_number or 0),
                s.pk,
            ),
        )

    existing_topics = set()
    existing_tasks = set()
    existing_assessments = set()
    existing_resources = set()
    existing_policies = set()
    if existing_course is not None:
        existing_topics = {
            _norm_key(t)
            for t in TheoreticalTopic.objects.filter(course_id=existing_course).values_list(
                "topic_units", flat=True
            )
        }
        existing_tasks = {
            _norm_key(t)
            for t in PracticalTask.objects.filter(course_id=existing_course).values_list(
                "task_description", flat=True
            )
        }
        existing_assessments = {
            _norm_key(a)
            for a in ActivitiesAndAssessmentMethod.objects.filter(
                course_id=existing_course
            ).values_list("assessment_method_name", flat=True)
        }
        existing_resources = {
            (st, _norm_key(rt))
            for st, rt in LearningResource.objects.filter(course_id=existing_course).values_list(
                "source_type", "resource_title"
            )
        }
        existing_policies = {
            _norm_key(pt)
            for pt in CoursePolicy.objects.filter(course_id=existing_course).values_list(
                "course_policy_title", flat=True
            )
        }

    topics_out: list[dict] = []
    tasks_out: list[dict] = []
    assessments_out: list[dict] = []
    resources_out: list[dict] = []
    policies_out: list[dict] = []

    seen_topics: set[str] = set()
    seen_tasks: set[str] = set()
    seen_assessments: set[tuple[str, str]] = set()
    seen_resources: set[tuple[str, str]] = set()
    seen_policies: set[str] = set()

    for sp in target_specs:
        src_code = sp.course_id.course_code
        src_scope = Q(course_specification=sp) | Q(course_specification__isnull=True)

        # 1. المواضيع النظرية ومواضيعها الفرعية
        t_qs = (
            TheoreticalTopic.objects.filter(course_id=sp.course_id)
            .filter(src_scope)
            .prefetch_related("sub_topic", "theoretical_topic_mapping_course_outcomes")
            .order_by("topic_order", "order", "pk")
        )
        for t in t_qs:
            key = _norm_key(t.topic_units)
            if source_spec is None and key in seen_topics:
                continue
            seen_topics.add(key)
            subs = list(t.sub_topic.all().order_by("order", "pk"))
            already = key in existing_topics
            topics_out.append(
                {
                    "obj": t,
                    "source_code": src_code,
                    "subtopics_list": subs,
                    "subtopics_count": len(subs),
                    "cilo_codes": _cilo_codes_csv(
                        t.theoretical_topic_mapping_course_outcomes.all()
                    ),
                    "already_exists": already,
                    "checked": bool(default_checked and not already),
                }
            )

        # 2. المهام والتجارب العملية
        pt_qs = (
            PracticalTask.objects.filter(course_id=sp.course_id)
            .filter(src_scope)
            .prefetch_related("practical_task_mapping")
            .order_by("task_order", "order", "pk")
        )
        for pt in pt_qs:
            key = _norm_key(pt.task_description)
            if source_spec is None and key in seen_tasks:
                continue
            seen_tasks.add(key)
            title, body = _split_task_text(pt.task_description)
            already = key in existing_tasks
            cilo_codes = _cilo_codes_csv(pt.practical_task_mapping.all()) or (pt.cilos or "").strip()
            tasks_out.append(
                {
                    "obj": pt,
                    "source_code": src_code,
                    "title": title,
                    "body": body,
                    "cilo_codes": cilo_codes,
                    "already_exists": already,
                    "checked": bool(default_checked and not already),
                }
            )

        # 3. أنشطة وأساليب التقييم وتوزيع الدرجات
        a_qs = (
            ActivitiesAndAssessmentMethod.objects.filter(course_id=sp.course_id)
            .filter(src_scope)
            .prefetch_related("activities_assessment_mapping")
            .order_by("order", "week_due", "pk")
        )
        for a in a_qs:
            akey = (_norm_key(a.assessment_method_name), str(a.mark or 0))
            if source_spec is None and akey in seen_assessments:
                continue
            seen_assessments.add(akey)
            already = _norm_key(a.assessment_method_name) in existing_assessments
            assessments_out.append(
                {
                    "obj": a,
                    "source_code": src_code,
                    "cilo_codes": _cilo_codes_csv(a.activities_assessment_mapping.all()),
                    "already_exists": already,
                    "checked": bool(default_checked and not already),
                }
            )

        # 4. المراجع ومصادر التعلم
        r_qs = (
            LearningResource.objects.filter(course_id=sp.course_id)
            .filter(src_scope)
            .order_by("order", "pk")
        )
        for r in r_qs:
            rkey = (r.source_type, _norm_key(r.resource_title))
            if source_spec is None and rkey in seen_resources:
                continue
            seen_resources.add(rkey)
            already = rkey in existing_resources
            resources_out.append(
                {
                    "obj": r,
                    "source_code": src_code,
                    "type_order": _RESOURCE_TYPE_ORDER.get(r.source_type, 9),
                    "already_exists": already,
                    "checked": bool(default_checked and not already),
                }
            )

        # 5. سياسات وضوابط المقرر
        p_qs = (
            CoursePolicy.objects.filter(course_id=sp.course_id)
            .filter(src_scope)
            .order_by("order", "pk")
        )
        for pol in p_qs:
            pkey = _norm_key(pol.course_policy_title)
            if source_spec is None and pkey in seen_policies:
                continue
            seen_policies.add(pkey)
            already = pkey in existing_policies
            policies_out.append(
                {
                    "obj": pol,
                    "source_code": src_code,
                    "already_exists": already,
                    "checked": bool(default_checked and not already),
                }
            )

    resources_out.sort(key=lambda x: (x["type_order"], x["obj"].order or 0, x["obj"].pk))

    total_marks = sum(((x["obj"].mark or Decimal("0")) for x in assessments_out), Decimal("0"))
    total_pct = sum(
        (
            (x["obj"].percentage if x["obj"].percentage is not None else (x["obj"].mark or Decimal("0")))
            for x in assessments_out
        ),
        Decimal("0"),
    )

    def _fmt_num(val) -> str:
        d = Decimal(str(val or 0))
        return str(int(d)) if d == d.to_integral_value() else f"{d:.2f}".rstrip("0").rstrip(".")

    return {
        "topics": topics_out,
        "tasks": tasks_out,
        "assessments": assessments_out,
        "resources": resources_out,
        "policies": policies_out,
        "total_topic_weeks": sum((x["obj"].number_of_weeks or 0) for x in topics_out),
        "total_topic_hours": sum((x["obj"].contact_hours or 0) for x in topics_out),
        "total_task_weeks": sum((x["obj"].number_of_weeks or 0) for x in tasks_out),
        "total_task_hours": sum((x["obj"].contact_hours or 0) for x in tasks_out),
        "assessments_total_marks": _fmt_num(total_marks),
        "assessments_total_pct": _fmt_num(total_pct),
    }


@transaction.atomic
def import_selected_items_into_spec(
    spec: CourseSpecification,
    *,
    user=None,
    selected_topic_ids: list[int] | None = None,
    selected_task_ids: list[int] | None = None,
    selected_assess_activity_ids: list[int] | None = None,
    selected_resource_ids: list[int] | None = None,
    selected_policy_ids: list[int] | None = None,
    copy_policies_from: CourseSpecification | None = None,
    copy_assessments_from: CourseSpecification | None = None,
    copy_resources_from: CourseSpecification | None = None,
    skip_duplicates: bool = True,
) -> dict:
    """
    نسخ العناصر المختارة بدقة إلى وثيقة توصيف المقرر مع:
    - إعادة ترقيم topic_order وtask_order لتفادي تعارض قيود UniqueConstraint
    - نسخ المواضيع الفرعية (SubTopic) التابعة لكل موضوع نظري
    - ربط مخرجات التعلم (CILOs) المطابقة حسب الرمز داخل المقرر الجديد فقط
    - تفادي تكرار العناصر الموجودة مسبقاً في المقرر
    """
    course = spec.course_id
    actor = user if (user and user.is_authenticated) else None
    cilo_by_code = {
        (c.learning_outcome_code or "").strip().lower(): c
        for c in CourseOutcomes.objects.filter(course_id=course)
        if (c.learning_outcome_code or "").strip()
    }

    stats = {
        "topics_copied": 0,
        "subtopics_copied": 0,
        "tasks_copied": 0,
        "assessments_copied": 0,
        "resources_copied": 0,
        "policies_copied": 0,
    }

    # 1. المواضيع النظرية + المواضيع الفرعية
    if selected_topic_ids:
        existing_topic_titles = (
            {
                _norm_key(t)
                for t in TheoreticalTopic.objects.filter(course_id=course).values_list(
                    "topic_units", flat=True
                )
            }
            if skip_duplicates
            else set()
        )
        next_order = (
            TheoreticalTopic.objects.filter(course_id=course).aggregate(m=Max("topic_order"))["m"]
            or 0
        ) + 1
        src_topics = (
            TheoreticalTopic.objects.filter(pk__in=selected_topic_ids)
            .prefetch_related("sub_topic", "theoretical_topic_mapping_course_outcomes")
            .order_by("topic_order", "order", "pk")
        )
        for src_t in src_topics:
            key = _norm_key(src_t.topic_units)
            if skip_duplicates and key in existing_topic_titles:
                continue
            new_t = TheoreticalTopic.objects.create(
                course_id=course,
                course_specification=spec,
                topic_order=next_order,
                topic_units=src_t.topic_units,
                number_of_weeks=src_t.number_of_weeks,
                contact_hours=src_t.contact_hours,
                order=next_order,
                created_by=actor,
                updated_by=actor,
            )
            existing_topic_titles.add(key)
            next_order += 1
            stats["topics_copied"] += 1

            seen_subs = set()
            for sub in src_t.sub_topic.all().order_by("order", "pk"):
                skey = _norm_key(sub.sub_title)
                if skey in seen_subs:
                    continue
                seen_subs.add(skey)
                SubTopic.objects.create(
                    theoretical_topic_id=new_t,
                    sub_title=sub.sub_title,
                    sub_text=sub.sub_text,
                    order=sub.order,
                    created_by=actor,
                    updated_by=actor,
                )
                stats["subtopics_copied"] += 1

            matched_cilos = [
                cilo_by_code[sc.learning_outcome_code.strip().lower()]
                for sc in src_t.theoretical_topic_mapping_course_outcomes.all()
                if (sc.learning_outcome_code or "").strip().lower() in cilo_by_code
            ]
            if matched_cilos:
                new_t.theoretical_topic_mapping_course_outcomes.set(matched_cilos)

    # 2. المهام والتجارب العملية
    if selected_task_ids:
        existing_task_descs = (
            {
                _norm_key(t)
                for t in PracticalTask.objects.filter(course_id=course).values_list(
                    "task_description", flat=True
                )
            }
            if skip_duplicates
            else set()
        )
        next_pt_order = (
            PracticalTask.objects.filter(course_id=course).aggregate(m=Max("task_order"))["m"] or 0
        ) + 1
        src_tasks = (
            PracticalTask.objects.filter(pk__in=selected_task_ids)
            .prefetch_related("practical_task_mapping")
            .order_by("task_order", "order", "pk")
        )
        for src_pt in src_tasks:
            key = _norm_key(src_pt.task_description)
            if skip_duplicates and key in existing_task_descs:
                continue
            matched_cilos = [
                cilo_by_code[sc.learning_outcome_code.strip().lower()]
                for sc in src_pt.practical_task_mapping.all()
                if (sc.learning_outcome_code or "").strip().lower() in cilo_by_code
            ]
            matched_codes = sorted(
                {c.learning_outcome_code.strip() for c in matched_cilos if c.learning_outcome_code}
            )
            new_pt = PracticalTask.objects.create(
                course_id=course,
                course_specification=spec,
                task_order=next_pt_order,
                task_description=src_pt.task_description,
                number_of_weeks=src_pt.number_of_weeks,
                contact_hours=src_pt.contact_hours,
                cilos=", ".join(matched_codes),
                order=next_pt_order,
                created_by=actor,
                updated_by=actor,
            )
            if matched_cilos:
                new_pt.practical_task_mapping.set(matched_cilos)
            existing_task_descs.add(key)
            next_pt_order += 1
            stats["tasks_copied"] += 1

    # 3. أنشطة وأساليب التقييم وتوزيع الدرجات
    act_qs = ActivitiesAndAssessmentMethod.objects.none()
    if selected_assess_activity_ids:
        act_qs = (
            ActivitiesAndAssessmentMethod.objects.filter(pk__in=selected_assess_activity_ids)
            .prefetch_related("activities_assessment_mapping")
            .order_by("order", "week_due", "pk")
        )
    elif copy_assessments_from is not None:
        act_qs = (
            ActivitiesAndAssessmentMethod.objects.filter(course_id=copy_assessments_from.course_id)
            .prefetch_related("activities_assessment_mapping")
            .order_by("order", "week_due", "pk")
        )
    if act_qs.exists():
        existing_act_names = (
            {
                _norm_key(n)
                for n in ActivitiesAndAssessmentMethod.objects.filter(course_id=course).values_list(
                    "assessment_method_name", flat=True
                )
            }
            if skip_duplicates
            else set()
        )
        next_act_order = (
            ActivitiesAndAssessmentMethod.objects.filter(course_id=course).aggregate(m=Max("order"))[
                "m"
            ]
            or 0
        ) + 1
        for src_a in act_qs:
            akey = _norm_key(src_a.assessment_method_name)
            if skip_duplicates and akey in existing_act_names:
                continue
            new_a = ActivitiesAndAssessmentMethod.objects.create(
                course_id=course,
                course_specification=spec,
                assessment_method_name=src_a.assessment_method_name,
                week_due=src_a.week_due,
                week_due_label=src_a.week_due_label,
                mark=src_a.mark,
                percentage=src_a.percentage,
                order=next_act_order,
                created_by=actor,
                updated_by=actor,
            )
            matched_cilos = [
                cilo_by_code[sc.learning_outcome_code.strip().lower()]
                for sc in src_a.activities_assessment_mapping.all()
                if (sc.learning_outcome_code or "").strip().lower() in cilo_by_code
            ]
            if matched_cilos:
                new_a.activities_assessment_mapping.set(matched_cilos)
            existing_act_names.add(akey)
            next_act_order += 1
            stats["assessments_copied"] += 1

    # 4. المراجع ومصادر التعلم
    res_qs = LearningResource.objects.none()
    if selected_resource_ids:
        res_qs = LearningResource.objects.filter(pk__in=selected_resource_ids).order_by(
            "source_type", "order", "pk"
        )
    elif copy_resources_from is not None:
        res_qs = LearningResource.objects.filter(
            course_id=copy_resources_from.course_id
        ).order_by("source_type", "order", "pk")
    if res_qs.exists():
        existing_res_keys = (
            {
                (st, _norm_key(rt))
                for st, rt in LearningResource.objects.filter(course_id=course).values_list(
                    "source_type", "resource_title"
                )
            }
            if skip_duplicates
            else set()
        )
        next_res_order = (
            LearningResource.objects.filter(course_id=course).aggregate(m=Max("order"))["m"] or 0
        ) + 1
        for src_r in res_qs:
            rkey = (src_r.source_type, _norm_key(src_r.resource_title))
            if skip_duplicates and rkey in existing_res_keys:
                continue
            LearningResource.objects.create(
                course_id=course,
                course_specification=spec,
                source_type=src_r.source_type,
                resource_title=src_r.resource_title,
                resource_details=src_r.resource_details,
                resource_type=src_r.resource_type,
                order=next_res_order,
                created_by=actor,
                updated_by=actor,
            )
            existing_res_keys.add(rkey)
            next_res_order += 1
            stats["resources_copied"] += 1

    # 5. سياسات وضوابط المقرر
    pol_qs = CoursePolicy.objects.none()
    if selected_policy_ids:
        pol_qs = CoursePolicy.objects.filter(pk__in=selected_policy_ids).order_by("order", "pk")
    elif copy_policies_from is not None:
        pol_qs = CoursePolicy.objects.filter(course_id=copy_policies_from.course_id).order_by(
            "order", "pk"
        )
    if pol_qs.exists():
        existing_pol_titles = (
            {
                _norm_key(pt)
                for pt in CoursePolicy.objects.filter(course_id=course).values_list(
                    "course_policy_title", flat=True
                )
            }
            if skip_duplicates
            else set()
        )
        next_pol_order = (
            CoursePolicy.objects.filter(course_id=course).aggregate(m=Max("order"))["m"] or 0
        ) + 1
        for src_p in pol_qs:
            pkey = _norm_key(src_p.course_policy_title)
            if skip_duplicates and pkey in existing_pol_titles:
                continue
            CoursePolicy.objects.create(
                course_id=course,
                course_specification=spec,
                course_policy_title=src_p.course_policy_title,
                description=src_p.description,
                order=next_pol_order,
                created_by=actor,
                updated_by=actor,
            )
            existing_pol_titles.add(pkey)
            next_pol_order += 1
            stats["policies_copied"] += 1

    return stats


def resolve_course_defaults(course: Course, user=None) -> dict:
    """استرجاع القيم الافتراضية الذكية للمقرر من السجل الرسمي وإعدادات المؤسسة."""
    offering = (
        CourseOffering.objects.filter(course=course)
        .select_related("study_plan__academic_program_id__academic_unit_id__parent_unit_id")
        .order_by("-study_plan__is_active", "pk")
        .first()
    )
    if not offering and getattr(course, "parent_elective_course_id", None):
        offering = (
            CourseOffering.objects.filter(course=course.parent_elective_course)
            .select_related("study_plan__academic_program_id__academic_unit_id__parent_unit_id")
            .order_by("-study_plan__is_active", "pk")
            .first()
        )

    program = (
        offering.study_plan.academic_program_id
        if offering
        else (course.domain.academic_program_id if course.domain_id else None)
    )
    study_plan = offering.study_plan if offering else None
    if not program:
        cmap_fallback = (
            CurriculumMap.objects.filter(course=course)
            .select_related("academic_program__academic_unit_id__parent_unit_id", "study_plan")
            .order_by("-study_plan__is_active", "pk")
            .first()
        )
        if cmap_fallback:
            program = cmap_fallback.academic_program
            study_plan = study_plan or cmap_fallback.study_plan

    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    inst = InstitutionProfile.get_active()

    prog_spec = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-version_number", "-pk")
        .first()
        if program
        else None
    )

    academic_year = (
        (inst.active_academic_year if inst else "")
        or (prog_spec.academic_year if prog_spec else "")
        or ""
    )
    language = (
        (prog_spec.language_of_instruction if prog_spec else "")
        or (program.language_of_instruction if program else "")
        or ""
    )
    location = (
        (prog_spec.place_implementation if prog_spec else "")
        or (program.place_implementation if program else "")
        or ""
    )

    actor_staff = getattr(user, "academic_staff", None) if (user and user.is_authenticated) else None
    reviewer_staff = None
    if dept:
        reviewer_staff = (
            AcademicStaff.objects.filter(
                role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                academic_unit=dept,
                registration_status=AcademicStaff.RegistrationStatus.APPROVED,
            )
            .order_by("order", "pk")
            .first()
        )
    if not reviewer_staff and faculty:
        reviewer_staff = (
            AcademicStaff.objects.filter(
                role=AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                academic_unit=faculty,
                registration_status=AcademicStaff.RegistrationStatus.APPROVED,
            )
            .order_by("order", "pk")
            .first()
        )

    prog_pass = program.get_effective_passing_grade() if program else None
    passing_grade = Decimal(str(prog_pass if prog_pass is not None else 50))

    return {
        "offering": offering,
        "program": program,
        "study_plan": study_plan,
        "dept": dept,
        "faculty": faculty,
        "prog_spec": prog_spec,
        "academic_year": academic_year,
        "language_of_teaching": language,
        "teaching_location": location,
        "description": (course.description or "").strip(),
        "actor_staff": actor_staff,
        "reviewer_staff": reviewer_staff,
        "passing_grade": passing_grade,
        "approved_by_bodies": "Department council, Faculty council, University council",
    }


def build_course_create_preview(
    course: Course,
    *,
    source_spec: CourseSpecification | None = None,
    allowed_specs: list[CourseSpecification] | None = None,
    user=None,
) -> dict:
    """
    تجهيز جميع البيانات المتاحة للمقرر المختار عند الإنشاء من داخل البوابة،
    بحيث يختار الموصّف بسهولة عبر خانات اختيار (Checkboxes):
    - في حالة «بدون استدعاء من توصيف آخر» (source_spec=None): تظهر جميع البيانات
      كاملةً (مخرجات البرنامج، التدريس، التقييم، المواضيع، المهام، التقييمات، المراجع، السياسات)
      وجميعها غير مشيّك عليها (unchecked) ليختارها الموصّف بنفسه.
    - في حالة اختيار توصيف مرجعي (source_spec!=None): تُشيّك تلقائياً المخرجات المرتبطة في
      خريطة المنهج والاستراتيجيات المرتبطة بها وعناصر التوصيف المرجعي مع إتاحة تعديل أي اختيار.
    """
    defaults = resolve_course_defaults(course, user=user)
    program = defaults["program"]
    study_plan = defaults["study_plan"]
    has_source = source_spec is not None

    # خريطة تغطية المقرر لمخرجات البرنامج
    cmap_by_pilo_id: dict[int, CurriculumMap] = {}
    if program:
        cmap_qs = CurriculumMap.objects.filter(course=course).select_related("pilo")
        if study_plan:
            plan_qs = cmap_qs.filter(study_plan=study_plan)
            if plan_qs.exists():
                cmap_qs = plan_qs
        for cm in cmap_qs:
            cmap_by_pilo_id.setdefault(cm.pilo_id, cm)

    all_pilos = (
        list(
            ProgramPILOs.objects.filter(academic_program_id=program)
            .prefetch_related("teaching_strategies", "assessment_strategies")
            .order_by("pilos_type", "order", "plo_code")
        )
        if program
        else []
    )
    pilo_choices = []
    preselected_ts_ids: set[int] = set()
    preselected_as_ids: set[int] = set()
    for p in all_pilos:
        cm = cmap_by_pilo_id.get(p.pk)
        is_mapped = cm is not None
        if has_source and (is_mapped or not cmap_by_pilo_id):
            preselected_ts_ids.update(p.teaching_strategies.values_list("pk", flat=True))
            preselected_as_ids.update(p.assessment_strategies.values_list("pk", flat=True))
        pilo_choices.append(
            {
                "pilo": p,
                "cmap": cm,
                "level": cm.level if cm else "",
                "is_mapped": is_mapped,
                "default_checked": (is_mapped or not cmap_by_pilo_id) if has_source else False,
            }
        )

    teaching_strategies = (
        list(TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))
        if program
        else []
    )
    assessment_strategies = (
        list(AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))
        if program
        else []
    )
    teaching_choices = [
        {
            "obj": ts,
            "checked": (
                ((ts.pk in preselected_ts_ids) if preselected_ts_ids else True)
                if has_source
                else False
            ),
        }
        for ts in teaching_strategies
    ]
    assessment_choices = [
        {
            "obj": ast,
            "checked": (
                ((ast.pk in preselected_as_ids) if preselected_as_ids else True)
                if has_source
                else False
            ),
        }
        for ast in assessment_strategies
    ]

    catalog = build_content_catalog(
        allowed_specs or ([source_spec] if source_spec else []),
        source_spec=source_spec,
        existing_course=None,
        default_checked=has_source,
    )

    return {
        "defaults": defaults,
        "has_source": has_source,
        "pilo_choices": pilo_choices,
        "mapped_pilos_count": len(cmap_by_pilo_id),
        "teaching_choices": teaching_choices,
        "assessment_choices": assessment_choices,
        "catalog": catalog,
        "source_topics": [x["obj"] for x in catalog["topics"]],
        "source_tasks": [x["obj"] for x in catalog["tasks"]],
        "source_policies": [x["obj"] for x in catalog["policies"]],
        "source_assessments": [x["obj"] for x in catalog["assessments"]],
        "source_resources": [x["obj"] for x in catalog["resources"]],
    }


def pull_cilos_from_curriculum_map(
    spec: CourseSpecification,
    *,
    program=None,
    study_plan=None,
    passing_grade: Decimal = Decimal("50"),
    student_percentage: Decimal = Decimal("70"),
    selected_pilo_ids: list[int] | None = None,
    selected_teaching_ids: list[int] | None = None,
    selected_assessment_ids: list[int] | None = None,
    include_all_program_pilos: bool = False,
    user=None,
) -> int:
    """
    استدعاء مخرجات البرنامج (PILOs) المرتبطة بهذا المقرر في خريطة المنهج المعتمدة
    (أو جميع مخرجات البرنامج عند include_all_program_pilos=True، أو القائمة المختارة يدوياً)
    وإنشاء سجلات CourseOutcomes مرتبطة بها وبـ TargetLevel واستراتيجيات التدريس والتقييم
    دون المساس بأي مخرج موجود مسبقاً.
    """
    course = spec.course_id
    if program is None or study_plan is None:
        defaults = resolve_course_defaults(course, user=user)
        program = program or defaults["program"]
        study_plan = study_plan or defaults["study_plan"]
        if defaults["passing_grade"]:
            passing_grade = defaults["passing_grade"]

    if not program:
        return 0

    cmap_qs = CurriculumMap.objects.filter(course=course).select_related("pilo")
    if study_plan:
        plan_qs = cmap_qs.filter(study_plan=study_plan)
        if plan_qs.exists():
            cmap_qs = plan_qs
    cmap_by_pilo_id = {}
    for cm in cmap_qs:
        cmap_by_pilo_id.setdefault(cm.pilo_id, cm)

    if selected_pilo_ids is not None:
        pilos = list(
            ProgramPILOs.objects.filter(
                academic_program_id=program,
                pk__in=selected_pilo_ids,
            ).order_by("pilos_type", "order", "plo_code")
        )
        pairs = [(p, cmap_by_pilo_id.get(p.pk)) for p in pilos]
    elif include_all_program_pilos or not cmap_by_pilo_id:
        pilos = list(
            ProgramPILOs.objects.filter(academic_program_id=program).order_by(
                "pilos_type", "order", "plo_code"
            )
        )
        pairs = [(p, cmap_by_pilo_id.get(p.pk)) for p in pilos]
    else:
        pairs = [
            (cm.pilo, cm)
            for cm in sorted(
                cmap_by_pilo_id.values(),
                key=lambda x: (x.pilo.pilos_type or "", x.pilo.order or 0, x.pilo.plo_code or ""),
            )
        ]

    existing_pilo_ids = set(
        CourseOutcomes.objects.filter(course_id=course)
        .exclude(pilo_id__isnull=True)
        .values_list("pilo_id", flat=True)
    )
    existing_codes = {
        c.strip().lower()
        for c in CourseOutcomes.objects.filter(course_id=course).values_list(
            "learning_outcome_code", flat=True
        )
    }

    override_ts = (
        list(TeachingStrategy.objects.filter(academic_program_id=program, pk__in=selected_teaching_ids))
        if selected_teaching_ids is not None
        else None
    )
    override_as = (
        list(AssessmentStrategy.objects.filter(academic_program_id=program, pk__in=selected_assessment_ids))
        if selected_assessment_ids is not None
        else None
    )
    prog_ts = list(TeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))
    prog_as = list(AssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"))

    created_count = 0
    for pilo, cm in pairs:
        if pilo.pk in existing_pilo_ids:
            continue
        code = (pilo.plo_code or f"{pilo.domain_code}1").strip().lower()
        if code in existing_codes:
            idx = 2
            while f"{pilo.domain_code.lower()}{idx}" in existing_codes:
                idx += 1
            code = f"{pilo.domain_code.lower()}{idx}"

        level_map = {
            "I": CourseOutcomes.LinkType.INTRODUCTORY,
            "P": CourseOutcomes.LinkType.INTERMEDIATE,
            "M/A": CourseOutcomes.LinkType.ADVANCED,
        }
        link_type = (
            level_map.get(cm.level, CourseOutcomes.LinkType.INTERMEDIATE)
            if cm
            else CourseOutcomes.LinkType.INTERMEDIATE
        )
        co = CourseOutcomes.objects.create(
            course_id=course,
            course_specification=spec,
            pilo=pilo,
            curriculum_map_entry=cm,
            cilo_domain=pilo.domain_code,
            learning_outcome_code=code,
            learning_outcome_text=(pilo.pilos_text or "").strip(),
            link_type=link_type,
            created_by=user if (user and user.is_authenticated) else None,
            updated_by=user if (user and user.is_authenticated) else None,
        )
        ts_to_set = override_ts if override_ts is not None else (list(pilo.teaching_strategies.all()) or prog_ts[:3])
        as_to_set = override_as if override_as is not None else (list(pilo.assessment_strategies.all()) or prog_as[:3])
        if ts_to_set:
            co.teaching_strategy_id.set(ts_to_set)
        if as_to_set:
            co.assessment_strategy_id.set(as_to_set)

        TargetLevel.objects.get_or_create(
            course_outcome_id=co,
            defaults={
                "student_percentage": student_percentage,
                "grade_percentage": passing_grade,
                "created_by": user if (user and user.is_authenticated) else None,
                "updated_by": user if (user and user.is_authenticated) else None,
            },
        )
        existing_codes.add(code)
        created_count += 1

    return created_count


@transaction.atomic
def create_course_specification_from_registry(
    course: Course,
    *,
    user=None,
    academic_year: str | None = None,
    language_of_teaching: str | None = None,
    teaching_location: str | None = None,
    prepared_by_name: str | None = None,
    reviewed_by_name: str | None = None,
    approved_by_bodies: str | None = None,
    general_description: str | None = None,
    course_aims: str | None = None,
    auto_pull_cilos: bool = True,
    selected_pilo_ids: list[int] | None = None,
    selected_teaching_ids: list[int] | None = None,
    selected_assessment_ids: list[int] | None = None,
    selected_topic_ids: list[int] | None = None,
    selected_task_ids: list[int] | None = None,
    copy_policies_from: CourseSpecification | None = None,
    selected_policy_ids: list[int] | None = None,
    copy_assessments_from: CourseSpecification | None = None,
    selected_assess_activity_ids: list[int] | None = None,
    copy_resources_from: CourseSpecification | None = None,
    selected_resource_ids: list[int] | None = None,
) -> tuple[CourseSpecification, bool, dict]:
    """
    إنشاء وثيقة توصيف مقرر جديدة مباشرة من داخل البوابة مع استدعاء واختيار البيانات
    المتاحة في السجل الرسمي وتوصيفات المقررات الجاهزة.
    """
    existing = (
        CourseSpecification.objects.filter(course_id=course)
        .order_by("-is_active", "-version_number", "-pk")
        .first()
    )
    if existing is not None:
        return existing, False, {
            "cilos_created": 0,
            "topics_copied": 0,
            "subtopics_copied": 0,
            "tasks_copied": 0,
            "policies_copied": 0,
            "assessments_copied": 0,
            "resources_copied": 0,
        }

    defaults = resolve_course_defaults(course, user=user)
    actor_staff = defaults["actor_staff"]
    reviewer_staff = defaults["reviewer_staff"]

    resolved_prep = (prepared_by_name or "").strip() or (
        actor_staff.full_name if actor_staff else ""
    )
    resolved_rev = (reviewed_by_name or "").strip() or (
        reviewer_staff.full_name if reviewer_staff else ""
    )
    is_author_instructor = bool(
        actor_staff and actor_staff.role == AcademicStaff.Role.COURSE_INSTRUCTOR
    )

    spec = CourseSpecification.objects.create(
        course_id=course,
        version_number=1,
        academic_year=(academic_year or "").strip() or defaults["academic_year"] or None,
        status=ApprovalStatus.DRAFT,
        is_active=True,
        instructor=actor_staff if is_author_instructor else None,
        prepared_by_name=resolved_prep or None,
        reviewed_by=reviewer_staff,
        reviewed_by_name=resolved_rev or None,
        approved_by_bodies=(approved_by_bodies or "").strip() or defaults["approved_by_bodies"],
        language_of_teaching=(language_of_teaching or "").strip() or defaults["language_of_teaching"] or None,
        teaching_location=(teaching_location or "").strip() or defaults["teaching_location"] or None,
        general_description=(general_description or "").strip() or defaults["description"] or None,
        course_aims=(course_aims or "").strip() or None,
        created_by=user if (user and user.is_authenticated) else None,
        updated_by=user if (user and user.is_authenticated) else None,
    )

    cilos_created = 0
    if auto_pull_cilos or selected_pilo_ids is not None:
        cilos_created = pull_cilos_from_curriculum_map(
            spec,
            program=defaults["program"],
            study_plan=defaults["study_plan"],
            passing_grade=defaults["passing_grade"],
            selected_pilo_ids=selected_pilo_ids,
            selected_teaching_ids=selected_teaching_ids,
            selected_assessment_ids=selected_assessment_ids,
            user=user,
        )

    import_stats = import_selected_items_into_spec(
        spec,
        user=user,
        selected_topic_ids=selected_topic_ids,
        selected_task_ids=selected_task_ids,
        selected_assess_activity_ids=selected_assess_activity_ids,
        selected_resource_ids=selected_resource_ids,
        selected_policy_ids=selected_policy_ids,
        copy_policies_from=copy_policies_from,
        copy_assessments_from=copy_assessments_from,
        copy_resources_from=copy_resources_from,
        skip_duplicates=True,
    )
    stats = {"cilos_created": cilos_created, **import_stats}

    return spec, True, stats
