from decimal import Decimal
from django.db import migrations


def backfill_existing_specs(apps, schema_editor):
    """
    ترحيل بيانات لمرة واحدة (One-Time Snapshot) لإصدارات ProgramSpecification الموجودة حالياً
    في قاعدة البيانات لتصبح مكتفية ذاتياً 100% داخل جداول program_specs،
    مع عدم استخدام هذا الكود أبداً في التشغيل المستقبلي.
    """
    ProgramSpecification = apps.get_model("program_specs", "ProgramSpecification")
    SpecDomain = apps.get_model("program_specs", "Domain")
    SpecTeachingStrategy = apps.get_model("program_specs", "SpecTeachingStrategy")
    SpecAssessmentStrategy = apps.get_model("program_specs", "SpecAssessmentStrategy")
    SpecProgramPolicy = apps.get_model("program_specs", "SpecProgramPolicy")
    SpecGradingScale = apps.get_model("program_specs", "SpecGradingScale")
    SpecFacilityRequired = apps.get_model("program_specs", "SpecFacilityRequired")
    SpecProgramAssessment = apps.get_model("program_specs", "SpecProgramAssessment")
    CoursesLinking = apps.get_model("program_specs", "CoursesLinking")
    LearningOutcomesLinkingMapping = apps.get_model("program_specs", "LearningOutcomesLinkingMapping")
    ObjectivesLinkingMapping = apps.get_model("program_specs", "ObjectivesLinkingMapping")
    GraduateSpecification = apps.get_model("program_specs", "GraduateSpecification")
    PILOStrategyAlignment = apps.get_model("program_specs", "PILOStrategyAlignment")

    ADomain = apps.get_model("academic_structure", "Domain")
    ATeachingStrategy = apps.get_model("academic_structure", "TeachingStrategy")
    AAssessmentStrategy = apps.get_model("academic_structure", "AssessmentStrategy")
    AProgramPolicy = apps.get_model("academic_structure", "ProgramPolicy")
    AProgramGradingScale = apps.get_model("academic_structure", "ProgramGradingScale")
    AFacilityRequired = apps.get_model("academic_structure", "FacilityRequired")
    AProgramAssessment = apps.get_model("academic_structure", "ProgramAssessment")
    AStudyPlan = apps.get_model("academic_structure", "StudyPlan")
    ACourseOffering = apps.get_model("academic_structure", "CourseOffering")

    for spec in ProgramSpecification.objects.select_related("academic_program_id").all():
        program = spec.academic_program_id
        if not program:
            continue

        # 1. Target credit hours & passing grade & mission fallback
        changed_spec = []
        if spec.target_credit_hours is None and program.total_credit_hours:
            spec.target_credit_hours = program.total_credit_hours
            changed_spec.append("target_credit_hours")
        if spec.passing_grade is None and program.passing_grade is not None:
            spec.passing_grade = program.passing_grade
            changed_spec.append("passing_grade")
        if not spec.mission and program.mission:
            spec.mission = program.mission
            changed_spec.append("mission")
        if changed_spec:
            spec.save(update_fields=changed_spec)

        # 2. Domains -> program_specs.Domain
        dom_map = {}
        for idx, adom in enumerate(
            ADomain.objects.filter(academic_program_id=program).order_by("order", "pk"),
            start=1,
        ):
            sdom, _ = SpecDomain.objects.get_or_create(
                program_specification=spec,
                theme_code=str(adom.theme_code or "0"),
                defaults={
                    "domain_name": adom.domain_name,
                    "order": min(max(adom.order or idx, 1), 10),
                },
            )
            dom_map[adom.pk] = sdom

        # 3. Teaching & Assessment Strategies
        ts_map = {}
        for idx, ats in enumerate(
            ATeachingStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"),
            start=1,
        ):
            sts, _ = SpecTeachingStrategy.objects.get_or_create(
                program_specification=spec,
                strategy_name=ats.teaching_strategy_name,
                defaults={
                    "description": ats.teaching_strategy_description,
                    "order": ats.order or idx,
                },
            )
            ts_map[ats.pk] = sts

        as_map = {}
        for idx, aas in enumerate(
            AAssessmentStrategy.objects.filter(academic_program_id=program).order_by("order", "pk"),
            start=1,
        ):
            sas, _ = SpecAssessmentStrategy.objects.get_or_create(
                program_specification=spec,
                strategy_name=aas.assessment_strategy_name,
                defaults={
                    "description": aas.assessment_strategy_description,
                    "order": aas.order or idx,
                },
            )
            as_map[aas.pk] = sas

        # 4. Policies, Grading Scales, Facilities, Program Assessments
        if not SpecProgramPolicy.objects.filter(program_specification=spec).exists():
            for idx, pol in enumerate(
                AProgramPolicy.objects.filter(academic_program_id=program).order_by("order", "pk"),
                start=1,
            ):
                SpecProgramPolicy.objects.create(
                    program_specification=spec,
                    policy_title=pol.policy_title,
                    policy_text=pol.policy_text,
                    order=pol.order or idx,
                )

        if not SpecGradingScale.objects.filter(program_specification=spec).exists():
            for idx, gs in enumerate(
                AProgramGradingScale.objects.filter(academic_program_id=program).order_by(
                    "-min_score", "order", "pk"
                ),
                start=1,
            ):
                SpecGradingScale.objects.get_or_create(
                    program_specification=spec,
                    grade_ar=gs.grade_ar,
                    defaults={
                        "grade_en": gs.grade_en or "",
                        "min_score": gs.min_score,
                        "max_score": gs.max_score,
                        "is_passing": gs.is_passing,
                        "order": gs.order or idx,
                    },
                )

        if not SpecFacilityRequired.objects.filter(program_specification=spec).exists():
            for idx, fac in enumerate(
                AFacilityRequired.objects.filter(academic_program_id=program).order_by("order", "pk"),
                start=1,
            ):
                SpecFacilityRequired.objects.create(
                    program_specification=spec,
                    facility_name=fac.facility_name,
                    facility_type=fac.facility_type,
                    order=fac.order or idx,
                )

        if not SpecProgramAssessment.objects.filter(program_specification=spec).exists():
            for idx, pa in enumerate(
                AProgramAssessment.objects.filter(academic_program_id=program).order_by("order", "pk"),
                start=1,
            ):
                SpecProgramAssessment.objects.create(
                    program_specification=spec,
                    assessment_type=pa.assessment_type,
                    instruments_used=pa.instruments_used,
                    sample=pa.sample,
                    order=pa.order or idx,
                )

        # 5. Map PILOs by legacy program_pilo_id
        lol_by_app1_pilo = {}
        for lol in LearningOutcomesLinkingMapping.objects.filter(program_specification_id=spec):
            if lol.program_pilo_id:
                lol_by_app1_pilo[lol.program_pilo_id] = lol

        # 6. PILOStrategyAlignment -> copy strategies to spec_teaching_strategies / spec_assessment_strategies
        for psa in PILOStrategyAlignment.objects.filter(program_specification=spec):
            if not psa.pilo_linking_id and psa.pilo_id and psa.pilo_id in lol_by_app1_pilo:
                psa.pilo_linking = lol_by_app1_pilo[psa.pilo_id]
                psa.save(update_fields=["pilo_linking"])
            new_ts = [ts_map[t.pk] for t in psa.teaching_strategies.all() if t.pk in ts_map]
            new_as = [as_map[a.pk] for a in psa.assessment_strategies.all() if a.pk in as_map]
            if new_ts:
                psa.spec_teaching_strategies.set(new_ts)
            if new_as:
                psa.spec_assessment_strategies.set(new_as)

        # 7. ObjectivesLinkingMapping -> backfill learning_outcomes_linking_id if empty
        for olm in ObjectivesLinkingMapping.objects.filter(program_specification_id=spec):
            if not olm.learning_outcomes_linking_id.exists() and olm.program_objective_id:
                po = olm.program_objective
                linked_lols = [
                    lol_by_app1_pilo[p.pk]
                    for p in po.pilos.all()
                    if p.pk in lol_by_app1_pilo
                ]
                if linked_lols:
                    olm.learning_outcomes_linking_id.set(linked_lols)

        # 8. GraduateSpecification -> attribute_code + learning_outcomes_linking_id
        for idx, gspec in enumerate(
            GraduateSpecification.objects.filter(program_specification_id=spec)
            .select_related("graduate_attribute")
            .order_by("order", "pk"),
            start=1,
        ):
            if not gspec.attribute_code:
                code = (
                    gspec.graduate_attribute.attribute_code
                    if gspec.graduate_attribute_id and gspec.graduate_attribute
                    else f"GA{idx}"
                )
                gspec.attribute_code = code
                gspec.save(update_fields=["attribute_code"])
            if not gspec.learning_outcomes_linking_id.exists():
                linked = [
                    lol_by_app1_pilo[p.pk]
                    for p in gspec.pilos.all()
                    if p.pk in lol_by_app1_pilo
                ]
                if linked:
                    gspec.learning_outcomes_linking_id.set(linked)

        # 9. CoursesLinking -> full standalone course fields from linked program_course / offerings
        active_plan = (
            AStudyPlan.objects.filter(academic_program_id=program)
            .order_by("-is_active", "-pk")
            .first()
        )
        offering_by_course_id = {}
        if active_plan:
            for off in ACourseOffering.objects.filter(study_plan=active_plan).select_related(
                "academic_level", "domain"
            ):
                offering_by_course_id[off.course_id] = off

        cl_by_app1_course_id = {}
        cl_list = list(
            CoursesLinking.objects.filter(program_specification_id=spec).select_related(
                "program_course", "program_domain"
            )
        )
        for cl in cl_list:
            pc = cl.program_course
            if not pc:
                continue
            cl_by_app1_course_id[pc.pk] = cl
            off = offering_by_course_id.get(pc.pk)

            cl.english_name = pc.english_name or ""
            cl.description = pc.description or ""
            cl.course_type = pc.course_type or "mandatory"
            cl.course_source = pc.course_source or "program"
            cl.course_nature = pc.course_nature or "course"
            cl.elective_mode = pc.elective_mode or "not_elective"
            cl.lecture_hours = pc.lecture_hours or 0
            cl.practical_hours = pc.practical_hours or 0
            cl.tutorial_hours = pc.tutorial_hours or 0
            cl.training_hours = pc.training_hours or 0
            cl.credit_hours = pc.credit_hours if pc.credit_hours is not None else Decimal("0.00")

            lvl = pc.level_number or 1
            sem = pc.semester_number or 1
            if off and off.academic_level:
                if str(off.academic_level.level_number).isdigit():
                    lvl = int(off.academic_level.level_number)
                if str(off.academic_level.semester_number).isdigit():
                    sem = int(off.academic_level.semester_number)
            elif off and off.semester_number:
                sem = off.semester_number
            cl.level_number = min(max(int(lvl), 1), 4)
            cl.semester_number = min(max(int(sem), 1), 2)
            cl.order_in_domain = min(max(int(pc.order_in_domain or 1), 1), 9)

            src_dom_id = pc.domain_id or cl.program_domain_id or (off.domain_id if off else None)
            if src_dom_id and src_dom_id in dom_map:
                cl.domain_id = dom_map[src_dom_id]
            else:
                cl.domain_id = None

            if not cl.course_code and pc.course_code:
                cl.course_code = pc.course_code
            if not cl.final_course_name:
                cl.final_course_name = pc.arabic_name or pc.english_name or pc.course_code

            cl.save(
                update_fields=[
                    "english_name",
                    "description",
                    "course_type",
                    "course_source",
                    "course_nature",
                    "elective_mode",
                    "lecture_hours",
                    "practical_hours",
                    "tutorial_hours",
                    "training_hours",
                    "credit_hours",
                    "level_number",
                    "semester_number",
                    "order_in_domain",
                    "domain_id",
                    "course_code",
                    "final_course_name",
                ]
            )

        # Second pass: link parent_elective_course, pre_request, course_request inside CoursesLinking
        for cl in cl_list:
            pc = cl.program_course
            if not pc:
                continue
            upd = []
            if pc.parent_elective_course_id and pc.parent_elective_course_id in cl_by_app1_course_id:
                cl.parent_elective_course = cl_by_app1_course_id[pc.parent_elective_course_id]
                upd.append("parent_elective_course")
            if pc.pre_request_id and pc.pre_request_id in cl_by_app1_course_id:
                cl.pre_request = cl_by_app1_course_id[pc.pre_request_id]
                upd.append("pre_request")
            if pc.course_request_id and pc.course_request_id in cl_by_app1_course_id:
                cl.course_request = cl_by_app1_course_id[pc.course_request_id]
                upd.append("course_request")
            if upd:
                cl.save(update_fields=upd)


class Migration(migrations.Migration):
    dependencies = [
        ("program_specs", "0011_specassessmentstrategy_specfacilityrequired_and_more"),
        ("academic_structure", "0022_alter_course_order_in_domain_and_more"),
    ]

    operations = [
        migrations.RunPython(backfill_existing_specs, migrations.RunPython.noop),
    ]
