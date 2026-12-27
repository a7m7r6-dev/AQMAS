from django.db import migrations


def _norm_level(raw: str | None) -> str:
    val = (raw or "").strip().lower()
    if val in ("advanced", "m/a", "ma", "a", "3"):
        return "M/A"
    if val in ("intermediate", "p", "m", "2"):
        return "P"
    return "I"


def backfill_official_structure_and_enums(apps, schema_editor):
    AcademicUnit = apps.get_model("academic_structure", "AcademicUnit")
    AcademicProgram = apps.get_model("academic_structure", "AcademicProgram")
    ProgramPILOs = apps.get_model("academic_structure", "ProgramPILOs")
    GraduateAttribute = apps.get_model("academic_structure", "GraduateAttribute")
    CurriculumMap = apps.get_model("academic_structure", "CurriculumMap")
    ProgramProjectAssessment = apps.get_model("academic_structure", "ProgramProjectAssessment")
    StudyPlan = apps.get_model("academic_structure", "StudyPlan")
    Course = apps.get_model("academic_structure", "Course")
    CourseOffering = apps.get_model("academic_structure", "CourseOffering")

    ProgramSpecification = apps.get_model("program_specs", "ProgramSpecification")
    ProjectAssessmentItem = apps.get_model("program_specs", "ProjectAssessmentItem")
    GraduateSpecification = apps.get_model("program_specs", "GraduateSpecification")
    PILOStrategyAlignment = apps.get_model("program_specs", "PILOStrategyAlignment")
    MappingPILOsWithCourse = apps.get_model("program_specs", "MappingPILOsWithCourse")
    CourseOutcomes = apps.get_model("course_specs", "CourseOutcomes")

    # 1. Normalize legacy enum values in ProgramSpecification
    ProgramSpecification.objects.filter(study_system="bluck").update(study_system="block")
    ProgramSpecification.objects.filter(attendance_system="complusory").update(
        attendance_system="compulsory"
    )

    root_univ = AcademicUnit.objects.filter(unit_type_2="university").order_by("pk").first()

    # 2. Backfill promoted descriptive fields, GA×PILO, PILO×Strategies, ProjectAssessment, CurriculumMap
    approved_specs = list(
        ProgramSpecification.objects.filter(status="approved")
        .select_related("academic_program_id", "academic_program_id__academic_unit_id")
        .order_by("-is_active", "-version_number", "-pk")
    )
    handled_programs: set[int] = set()
    for spec in approved_specs:
        prog = spec.academic_program_id
        if prog is None or prog.pk in handled_programs:
            continue
        handled_programs.add(prog.pk)

        prog.introduction = (spec.introduction or spec.specification_text or "").strip()
        prog.admission_qualifications = (spec.admission_qualifications or "").strip()
        prog.graduation_requirements = (spec.graduation_requirements or "").strip()
        prog.training_assessment = (spec.training_assessment or "").strip()
        prog.study_system = spec.study_system or ""
        prog.attendance_system = spec.attendance_system or ""
        prog.language_of_instruction = (spec.language_of_instruction or "").strip()
        prog.responsible_unit = (spec.responsible_unit or "").strip()
        prog.place_implementation = (spec.place_implementation or "").strip()
        prog.participators = (spec.participators or "").strip()
        prog.save()

        # Project assessments
        if not ProgramProjectAssessment.objects.filter(academic_program=prog).exists():
            for idx, pi in enumerate(
                ProjectAssessmentItem.objects.filter(program_specification=spec).order_by(
                    "display_order", "pk"
                ),
                start=1,
            ):
                ProgramProjectAssessment.objects.create(
                    academic_program=prog,
                    item_title=pi.item_title,
                    marks_distribution=pi.marks_distribution,
                    display_order=pi.display_order or idx,
                )

        # GA x PILO
        for gs in GraduateSpecification.objects.filter(program_specification_id=spec):
            if gs.graduate_attribute_id:
                ga = GraduateAttribute.objects.filter(pk=gs.graduate_attribute_id).first()
                if ga is not None:
                    pilo_ids = list(gs.pilos.values_list("pk", flat=True))
                    if pilo_ids:
                        ga.pilos.set(pilo_ids)

        # PILO x Strategies
        for psa in PILOStrategyAlignment.objects.filter(program_specification=spec):
            if psa.pilo_id:
                pilo = ProgramPILOs.objects.filter(pk=psa.pilo_id).first()
                if pilo is not None:
                    ts_ids = list(psa.teaching_strategies.values_list("pk", flat=True))
                    as_ids = list(psa.assessment_strategies.values_list("pk", flat=True))
                    if ts_ids:
                        pilo.teaching_strategies.set(ts_ids)
                    if as_ids:
                        pilo.assessment_strategies.set(as_ids)

        # CurriculumMap
        study_plan = (
            StudyPlan.objects.filter(academic_program_id=prog, program_specification=spec).first()
            or StudyPlan.objects.filter(academic_program_id=prog, is_active=True).first()
        )
        if study_plan is not None:
            for cm in MappingPILOsWithCourse.objects.filter(
                learning_outcomes_linking_id__program_specification_id=spec,
                course__isnull=False,
                pilo__isnull=False,
            ):
                cmap_obj, _ = CurriculumMap.objects.update_or_create(
                    study_plan=study_plan,
                    course_id=cm.course_id,
                    pilo_id=cm.pilo_id,
                    defaults={
                        "academic_program": prog,
                        "level": _norm_level(cm.level),
                    },
                )
                CourseOutcomes.objects.filter(
                    mapping_pilos_with_course_id=cm.pk,
                    curriculum_map_entry__isnull=True,
                ).update(curriculum_map_entry=cmap_obj)

    # 3. Backfill Course.owning_unit from course_source and offerings
    for course in Course.objects.filter(owning_unit__isnull=True):
        src = course.course_source or "program"
        if src == "university" and root_univ is not None:
            course.owning_unit = root_univ
            course.save(update_fields=["owning_unit"])
            continue
        off = (
            CourseOffering.objects.filter(course=course)
            .select_related(
                "study_plan__academic_program_id__academic_unit_id",
                "study_plan__academic_program_id__academic_unit_id__parent_unit_id",
            )
            .first()
        )
        if off and off.study_plan and off.study_plan.academic_program_id:
            dept = off.study_plan.academic_program_id.academic_unit_id
            if src == "faculty" and dept and dept.parent_unit_id_id:
                course.owning_unit = dept.parent_unit_id
            elif dept:
                course.owning_unit = dept
            if course.owning_unit_id:
                course.save(update_fields=["owning_unit"])


class Migration(migrations.Migration):

    dependencies = [
        ("academic_structure", "0025_curriculummap_programprojectassessment_and_more"),
        ("program_specs", "0016_reviewernote_resolution_note_and_more"),
        ("course_specs", "0008_courseoutcomes_curriculum_map_entry_and_more"),
    ]

    operations = [
        migrations.RunPython(
            backfill_official_structure_and_enums,
            migrations.RunPython.noop,
        ),
    ]
