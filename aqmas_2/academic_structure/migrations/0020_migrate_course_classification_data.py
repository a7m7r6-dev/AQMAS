from decimal import Decimal, ROUND_HALF_UP
from django.db import migrations


def _compute_credit_hours(lec, prac, tut, trn) -> Decimal:
    total = (
        Decimal(lec or 0)
        + Decimal(prac or 0) / Decimal(2)
        + Decimal(tut or 0) / Decimal(2)
        + Decimal(trn or 0) / Decimal(3)
    )
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def migrate_courses_forward(apps, schema_editor):
    Course = apps.get_model("academic_structure", "Course")
    CourseOffering = apps.get_model("academic_structure", "CourseOffering")
    StudyPlan = apps.get_model("academic_structure", "StudyPlan")
    AcademicProgram = apps.get_model("academic_structure", "AcademicProgram")
    AcademicLevel = apps.get_model("academic_structure", "AcademicLevel")
    Domain = apps.get_model("academic_structure", "Domain")

    if not Course.objects.exists():
        return

    grp1_codes = {"IT4155", "IT4126", "IT4124", "IT4185"}
    grp2_codes = {"IT4227", "IT4239", "IT4238", "IT4286"}

    all_courses = list(
        Course.objects.select_related("domain").order_by("order_in_domain", "pk")
    )
    grp1_courses = []
    grp2_courses = []

    for c in all_courses:
        if c.course_code in ("IT41E1", "IT42E2"):
            continue
        if c.course_code in grp1_codes or (c.is_elective and c.elective_group == 1):
            grp1_courses.append(c)
            continue
        if c.course_code in grp2_codes or (c.is_elective and c.elective_group == 2):
            grp2_courses.append(c)
            continue

        cat = (c.category_type_2 or "").strip()
        t1 = (c.course_type_1 or "").strip()

        c.elective_mode = "not_elective"
        c.parent_elective_course_id = None

        if c.course_code == "IT3282" or cat == "التدريب الميداني":
            c.course_source = "program"
            c.course_type = "mandatory"
            c.course_nature = "training"
            c.lecture_hours = 0
            c.practical_hours = 0
            c.tutorial_hours = 0
            c.training_hours = 9
            c.credit_hours = Decimal("3.00")
        elif c.course_code in ("IT4183", "IT4284") or cat == "مشاريع التخرج والبحث":
            c.course_source = "program"
            c.course_type = "mandatory"
            c.course_nature = "project"
            c.credit_hours = _compute_credit_hours(
                c.lecture_hours, c.practical_hours, c.tutorial_hours, c.training_hours
            )
        elif cat == "متطلبات الجامعة" or "جامعة" in t1:
            c.course_source = "university"
            c.course_type = "mandatory"
            c.course_nature = "course"
            c.credit_hours = _compute_credit_hours(
                c.lecture_hours, c.practical_hours, c.tutorial_hours, c.training_hours
            )
        elif cat == "متطلبات الكلية" or "كلية" in t1:
            c.course_source = "faculty"
            c.course_type = "mandatory"
            c.course_nature = "course"
            c.credit_hours = _compute_credit_hours(
                c.lecture_hours, c.practical_hours, c.tutorial_hours, c.training_hours
            )
        elif cat == "متطلبات القسم":
            c.course_source = "department"
            c.course_type = "elective" if c.is_elective else "mandatory"
            c.course_nature = "course"
            c.credit_hours = _compute_credit_hours(
                c.lecture_hours, c.practical_hours, c.tutorial_hours, c.training_hours
            )
        else:
            c.course_source = "program"
            c.course_type = "elective" if c.is_elective else "mandatory"
            c.course_nature = "course"
            c.credit_hours = _compute_credit_hours(
                c.lecture_hours, c.practical_hours, c.tutorial_hours, c.training_hours
            )

        c.save()

    def _setup_elective_slot(
        slot_code,
        arabic_name,
        english_name,
        level_num,
        sem_num,
        slot_order_in_domain,
        default_order,
        option_courses,
    ):
        if not option_courses:
            return
        first_opt = option_courses[0]
        slot_domain = first_opt.domain

        existing_offs = list(
            CourseOffering.objects.filter(course__in=option_courses)
            .select_related("study_plan", "academic_level", "domain")
            .order_by("order", "pk")
        )
        plans = []
        seen_plan_ids = set()
        for off in existing_offs:
            if off.study_plan_id not in seen_plan_ids:
                seen_plan_ids.add(off.study_plan_id)
                plans.append(off.study_plan)
        if not plans:
            plans = list(StudyPlan.objects.filter(is_active=True))

        slot_course, _ = Course.objects.update_or_create(
            course_code=slot_code,
            defaults={
                "arabic_name": arabic_name,
                "english_name": english_name,
                "description": f"يختار الطالب مقرراً واحداً من قائمة الخيارات المعتمدة لـ {arabic_name} (3 ساعات معتمدة).",
                "course_type": "elective",
                "course_source": "program",
                "course_nature": "course",
                "elective_mode": "plan_slot",
                "parent_elective_course": None,
                "level_number": level_num,
                "semester_number": sem_num,
                "lecture_hours": 2,
                "practical_hours": 2,
                "tutorial_hours": 0,
                "training_hours": 0,
                "credit_hours": Decimal("3.00"),
                "domain": slot_domain,
                "order_in_domain": slot_order_in_domain,
                "order": existing_offs[0].order if existing_offs else default_order,
            },
        )

        lvl_obj = (
            existing_offs[0].academic_level
            if existing_offs and existing_offs[0].academic_level_id
            else AcademicLevel.objects.filter(
                level_number=str(level_num), semester_number=str(sem_num)
            ).first()
        )
        for sp in plans:
            dom_obj = (
                slot_domain
                or Domain.objects.filter(
                    academic_program_id=sp.academic_program_id
                )
                .order_by("order", "pk")
                .first()
            )
            if lvl_obj and dom_obj:
                CourseOffering.objects.update_or_create(
                    course=slot_course,
                    study_plan=sp,
                    defaults={
                        "academic_level": lvl_obj,
                        "domain": dom_obj,
                        "semester_number": sem_num,
                        "order": existing_offs[0].order
                        if existing_offs
                        else default_order,
                    },
                )

        for opt in option_courses:
            opt.course_type = "elective"
            opt.course_source = "program"
            opt.course_nature = "course"
            opt.elective_mode = "elective_option"
            opt.parent_elective_course = slot_course
            opt.credit_hours = _compute_credit_hours(
                opt.lecture_hours,
                opt.practical_hours,
                opt.tutorial_hours,
                opt.training_hours,
            )
            opt.save()

        CourseOffering.objects.filter(course__in=option_courses).delete()

    _setup_elective_slot(
        slot_code="IT41E1",
        arabic_name="مقرر اختياري (1)",
        english_name="Elective Course (1)",
        level_num=4,
        sem_num=1,
        slot_order_in_domain=1,
        default_order=42,
        option_courses=grp1_courses,
    )
    _setup_elective_slot(
        slot_code="IT42E2",
        arabic_name="مقرر اختياري (2)",
        english_name="Elective Course (2)",
        level_num=4,
        sem_num=2,
        slot_order_in_domain=2,
        default_order=46,
        option_courses=grp2_courses,
    )

    for sp in StudyPlan.objects.all():
        total_ch = Decimal("0.00")
        seen_cids = set()
        for off in CourseOffering.objects.filter(study_plan=sp).select_related("course"):
            if not off.course_id or off.course_id in seen_cids:
                continue
            if off.course.elective_mode == "elective_option":
                continue
            seen_cids.add(off.course_id)
            total_ch += off.course.credit_hours or Decimal("0.00")
        StudyPlan.objects.filter(pk=sp.pk).update(total_credit_hours=total_ch)

    for prog in AcademicProgram.objects.all():
        active_sp = (
            StudyPlan.objects.filter(academic_program_id=prog)
            .order_by("-is_active", "pk")
            .first()
        )
        if active_sp:
            AcademicProgram.objects.filter(pk=prog.pk).update(
                total_credit_hours=active_sp.total_credit_hours
            )


class Migration(migrations.Migration):

    dependencies = [
        ("academic_structure", "0019_add_course_classification_and_update_grading_scale"),
    ]

    operations = [
        migrations.RunPython(migrate_courses_forward, migrations.RunPython.noop),
    ]
