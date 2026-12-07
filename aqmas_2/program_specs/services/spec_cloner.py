"""
محرك استنساخ إصدار وثيقة توصيف البرنامج بالكامل داخل تطبيق program_specs،
مع الحفاظ على روابط التتبع (Traceability FKs) لضمان التحديث الذكي (Smart Upsert) عند ترقية الإصدار الجديد.
"""

from __future__ import annotations

from django.db import transaction

from core.models import ApprovalStatus
from program_specs.models import (
    Course as RefCourse,
    CoursesLinking,
    Domain as SpecDomain,
    GraduateSpecification,
    LearningOutcomes,
    LearningOutcomesLinkingMapping,
    MappingPILOsWithCourse,
    ObjectivesLinkingMapping,
    PILOStrategyAlignment,
    ProgramSpecification,
    ProjectAssessmentItem,
    ReferenceObjective,
    ReferenceProgram,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)


@transaction.atomic
def clone_program_specification(
    source_spec: ProgramSpecification,
    new_version_number: int,
    *,
    academic_year: str | None = None,
    is_active: bool = False,
    user=None,
) -> ProgramSpecification:
    """
    إنشاء نسخة كاملة ومستقلة من إصدار توصيف سابق داخل جداول program_specs فقط،
    مع إعادة ربط جميع المراجع والموائمات والمجالات والاستراتيجيات والمقررات وخريطة المنهج.
    """
    if is_active:
        ProgramSpecification.objects.filter(
            academic_program_id=source_spec.academic_program_id,
            is_active=True,
        ).update(is_active=False)

    new_spec = ProgramSpecification.objects.create(
        academic_program_id=source_spec.academic_program_id,
        version_number=new_version_number,
        academic_year=academic_year or source_spec.academic_year,
        status=ApprovalStatus.DRAFT,
        is_active=is_active,
        degree_type=source_spec.degree_type,
        program_type=source_spec.program_type,
        specification_text=source_spec.specification_text,
        place_implementation=source_spec.place_implementation,
        participators=source_spec.participators,
        study_system=source_spec.study_system,
        responsible_unit=source_spec.responsible_unit,
        duration_semesters=source_spec.duration_semesters,
        study_duration=source_spec.study_duration,
        target_credit_hours=source_spec.target_credit_hours,
        passing_grade=source_spec.passing_grade,
        promising_jobs=source_spec.promising_jobs,
        beginning_of_study_year=source_spec.beginning_of_study_year,
        language_of_instruction=source_spec.language_of_instruction,
        attendance_system=source_spec.attendance_system,
        prepared_by=source_spec.prepared_by,
        admission_qualifications=source_spec.admission_qualifications,
        graduation_requirements=source_spec.graduation_requirements,
        training_assessment=source_spec.training_assessment,
        introduction=source_spec.introduction,
        mission=source_spec.mission,
        annex1_rich_content=source_spec.annex1_rich_content,
        created_by=user,
        updated_by=user,
    )

    if source_spec.preparation_team.exists():
        new_spec.preparation_team.set(source_spec.preparation_team.all())

    # 1. Project assessment items
    for pi in source_spec.project_assessment_items.all().order_by("display_order", "pk"):
        ProjectAssessmentItem.objects.create(
            program_specification=new_spec,
            item_title=pi.item_title,
            marks_distribution=pi.marks_distribution,
            display_order=pi.display_order,
            created_by=user,
            updated_by=user,
        )

    # 2. Pre-alignment setup entities (Domains, Strategies, Policies, Grading, Facilities, Assessments)
    dom_map: dict[int, SpecDomain] = {}
    for dom in source_spec.spec_domains.all().order_by("order", "theme_code", "pk"):
        dom_map[dom.pk] = SpecDomain.objects.create(
            program_specification=new_spec,
            theme_code=dom.theme_code,
            domain_name=dom.domain_name,
            order=dom.order,
            created_by=user,
            updated_by=user,
        )

    ts_map: dict[int, SpecTeachingStrategy] = {}
    for ts in source_spec.spec_teaching_strategies.all().order_by("order", "pk"):
        ts_map[ts.pk] = SpecTeachingStrategy.objects.create(
            program_specification=new_spec,
            strategy_name=ts.strategy_name,
            description=ts.description,
            order=ts.order,
            created_by=user,
            updated_by=user,
        )

    as_map: dict[int, SpecAssessmentStrategy] = {}
    for as_ in source_spec.spec_assessment_strategies.all().order_by("order", "pk"):
        as_map[as_.pk] = SpecAssessmentStrategy.objects.create(
            program_specification=new_spec,
            strategy_name=as_.strategy_name,
            description=as_.description,
            order=as_.order,
            created_by=user,
            updated_by=user,
        )

    for pol in source_spec.spec_policies.all().order_by("order", "pk"):
        SpecProgramPolicy.objects.create(
            program_specification=new_spec,
            policy_title=pol.policy_title,
            policy_text=pol.policy_text,
            order=pol.order,
            created_by=user,
            updated_by=user,
        )

    for gr in source_spec.spec_grading_scales.all().order_by("-min_score", "order", "pk"):
        SpecGradingScale.objects.create(
            program_specification=new_spec,
            grade_ar=gr.grade_ar,
            grade_en=gr.grade_en,
            min_score=gr.min_score,
            max_score=gr.max_score,
            is_passing=gr.is_passing,
            order=gr.order,
            created_by=user,
            updated_by=user,
        )

    for fac in source_spec.spec_facilities.all().order_by("order", "pk"):
        SpecFacilityRequired.objects.create(
            program_specification=new_spec,
            facility_name=fac.facility_name,
            facility_type=fac.facility_type,
            order=fac.order,
            created_by=user,
            updated_by=user,
        )

    for pa in source_spec.spec_program_assessments.all().order_by("order", "pk"):
        SpecProgramAssessment.objects.create(
            program_specification=new_spec,
            assessment_type=pa.assessment_type,
            instruments_used=pa.instruments_used,
            sample=pa.sample,
            order=pa.order,
            created_by=user,
            updated_by=user,
        )

    # 3. Reference Programs + Objectives + Learning Outcomes + Reference Courses
    ref_obj_map: dict[int, ReferenceObjective] = {}
    ref_lo_map: dict[int, LearningOutcomes] = {}
    ref_crs_map: dict[int, RefCourse] = {}

    for ref in source_spec.reference_program.all().order_by("pk"):
        new_ref = ReferenceProgram.objects.create(
            program_specification_id=new_spec,
            university_name=ref.university_name,
            program_name=ref.program_name,
            faculty=ref.faculty,
            department=ref.department,
            country=ref.country,
            program_accrediting_body=ref.program_accrediting_body,
            url=ref.url,
            degree_type=ref.degree_type,
            reference_type=ref.reference_type,
            total_credit_hours=ref.total_credit_hours,
            study_duration=ref.study_duration,
            study_system=ref.study_system,
            program_takeaways=ref.program_takeaways,
            order=ref.order,
            created_by=user,
            updated_by=user,
        )
        for ro in ref.reference_objective.all().order_by("objective_order", "pk"):
            ref_obj_map[ro.pk] = ReferenceObjective.objects.create(
                reference_program_id=new_ref,
                objective_text=ro.objective_text,
                objective_order=ro.objective_order,
                order=ro.order,
                created_by=user,
                updated_by=user,
            )
        for lo in ref.learning_outcomes.all().order_by("pilos_type", "outcome_code", "pk"):
            ref_lo_map[lo.pk] = LearningOutcomes.objects.create(
                reference_program_id=new_ref,
                outcome_code=lo.outcome_code,
                outcome_text=lo.outcome_text,
                pilos_type=lo.pilos_type,
                order=lo.order,
                created_by=user,
                updated_by=user,
            )
        for rc in ref.course_reference_program.all().order_by("course_name", "pk"):
            ref_crs_map[rc.pk] = RefCourse.objects.create(
                reference_program_id=new_ref,
                course_name=rc.course_name,
                theory_hours=rc.theory_hours,
                practical_hours=rc.practical_hours,
                training_hours=rc.training_hours,
                courses_types=rc.courses_types,
                order=rc.order,
                created_by=user,
                updated_by=user,
            )

    # 4. LearningOutcomesLinkingMapping (PILOs)
    lol_map: dict[int, LearningOutcomesLinkingMapping] = {}
    for lol in source_spec.derived_pilos.all().prefetch_related("course_id").order_by("order", "pk"):
        new_lol = LearningOutcomesLinkingMapping.objects.create(
            program_specification_id=new_spec,
            program_pilo=lol.program_pilo,
            plo_code=lol.plo_code,
            pilos_type=lol.pilos_type,
            final_version=lol.final_version,
            order=lol.order,
            created_by=user,
            updated_by=user,
        )
        mapped_ref_los = [ref_lo_map[x.pk] for x in lol.course_id.all() if x.pk in ref_lo_map]
        if mapped_ref_los:
            new_lol.course_id.set(mapped_ref_los)
        lol_map[lol.pk] = new_lol

    # 5. ObjectivesLinkingMapping (POs)
    for olm in (
        source_spec.derived_objectives.all()
        .prefetch_related("reference_Objective_id", "learning_outcomes_linking_id")
        .order_by("order", "pk")
    ):
        new_olm = ObjectivesLinkingMapping.objects.create(
            program_specification_id=new_spec,
            program_objective=olm.program_objective,
            objective_code=olm.objective_code,
            final_objective_version=olm.final_objective_version,
            order=olm.order,
            created_by=user,
            updated_by=user,
        )
        mapped_ref_objs = [
            ref_obj_map[x.pk] for x in olm.reference_Objective_id.all() if x.pk in ref_obj_map
        ]
        if mapped_ref_objs:
            new_olm.reference_Objective_id.set(mapped_ref_objs)
        mapped_lols = [
            lol_map[x.pk] for x in olm.learning_outcomes_linking_id.all() if x.pk in lol_map
        ]
        if mapped_lols:
            new_olm.learning_outcomes_linking_id.set(mapped_lols)

    # 6. PILOStrategyAlignment
    for psa in source_spec.pilo_strategy_alignments.all().prefetch_related(
        "spec_teaching_strategies", "spec_assessment_strategies"
    ):
        if psa.pilo_linking_id not in lol_map:
            continue
        new_psa = PILOStrategyAlignment.objects.create(
            program_specification=new_spec,
            pilo_linking=lol_map[psa.pilo_linking_id],
            order=psa.order,
            created_by=user,
            updated_by=user,
        )
        new_ts_list = [ts_map[x.pk] for x in psa.spec_teaching_strategies.all() if x.pk in ts_map]
        new_as_list = [as_map[x.pk] for x in psa.spec_assessment_strategies.all() if x.pk in as_map]
        if new_ts_list:
            new_psa.spec_teaching_strategies.set(new_ts_list)
        if new_as_list:
            new_psa.spec_assessment_strategies.set(new_as_list)

    # 7. GraduateSpecification
    for gs in source_spec.graduate_specification.all().prefetch_related(
        "learning_outcomes_linking_id"
    ).order_by("order", "pk"):
        new_gs = GraduateSpecification.objects.create(
            program_specification_id=new_spec,
            graduate_attribute=gs.graduate_attribute,
            attribute_code=gs.attribute_code,
            title=gs.title,
            description=gs.description,
            order=gs.order,
            created_by=user,
            updated_by=user,
        )
        mapped_lols = [
            lol_map[x.pk] for x in gs.learning_outcomes_linking_id.all() if x.pk in lol_map
        ]
        if mapped_lols:
            new_gs.learning_outcomes_linking_id.set(mapped_lols)

    # 8. CoursesLinking (two passes for self-FKs)
    src_courses = list(
        source_spec.derived_courses.all()
        .prefetch_related("course_id")
        .order_by("level_number", "semester_number", "order", "pk")
    )
    cl_map: dict[int, CoursesLinking] = {}
    for cl in src_courses:
        new_cl = CoursesLinking.objects.create(
            program_specification_id=new_spec,
            domain_id=dom_map.get(cl.domain_id_id) if cl.domain_id_id else None,
            program_course=cl.program_course,
            program_domain=cl.program_domain,
            course_code=cl.course_code,
            final_course_name=cl.final_course_name,
            english_name=cl.english_name,
            description=cl.description,
            course_type=cl.course_type,
            course_source=cl.course_source,
            course_nature=cl.course_nature,
            elective_mode=cl.elective_mode,
            lecture_hours=cl.lecture_hours,
            practical_hours=cl.practical_hours,
            tutorial_hours=cl.tutorial_hours,
            training_hours=cl.training_hours,
            credit_hours=cl.credit_hours,
            level_number=cl.level_number,
            semester_number=cl.semester_number,
            order_in_domain=cl.order_in_domain,
            course_spec_url=cl.course_spec_url,
            # يحتفظ الملف المرفوع بالمرجع المشترك غير القابل للكتابة فوقه (shared-storage immutability)
            course_spec_file=cl.course_spec_file,
            order=cl.order,
            created_by=user,
            updated_by=user,
        )
        mapped_rcs = [ref_crs_map[x.pk] for x in cl.course_id.all() if x.pk in ref_crs_map]
        if mapped_rcs:
            new_cl.course_id.set(mapped_rcs)
        cl_map[cl.pk] = new_cl

    for cl in src_courses:
        new_cl = cl_map[cl.pk]
        upd = []
        if cl.parent_elective_course_id and cl.parent_elective_course_id in cl_map:
            new_cl.parent_elective_course = cl_map[cl.parent_elective_course_id]
            upd.append("parent_elective_course")
        if cl.pre_request_id and cl.pre_request_id in cl_map:
            new_cl.pre_request = cl_map[cl.pre_request_id]
            upd.append("pre_request")
        if cl.course_request_id and cl.course_request_id in cl_map:
            new_cl.course_request = cl_map[cl.course_request_id]
            upd.append("course_request")
        if upd:
            new_cl.save(update_fields=upd)

    # 9. Curriculum Map cells (MappingPILOsWithCourse)
    for cell in MappingPILOsWithCourse.objects.filter(
        learning_outcomes_linking_id__program_specification_id=source_spec,
        courses_linking_id__program_specification_id=source_spec,
    ):
        if cell.learning_outcomes_linking_id_id in lol_map and cell.courses_linking_id_id in cl_map:
            MappingPILOsWithCourse.objects.create(
                learning_outcomes_linking_id=lol_map[cell.learning_outcomes_linking_id_id],
                courses_linking_id=cl_map[cell.courses_linking_id_id],
                level=cell.level,
                order=cell.order,
                created_by=user,
                updated_by=user,
            )

    return new_spec
