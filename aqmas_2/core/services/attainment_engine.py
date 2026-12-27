"""
محرك القياس الرياضي لتحقق مخرجات التعلم ومخطط الاختبار (`core/services/attainment_engine.py`).
"""

from __future__ import annotations

from academic_structure.models import AcademicProgram, Course, CourseOffering, ProgramPILOs
from assessments.models import ExamModel, StudentQuestionMark
from core.services.validation_gates import validate_assessment
from course_specs.models import CourseOutcomes


def calculate_course_cilos_attainment(
    course: Course,
    academic_year=None,
    academic_term=None,
    *,
    program: AcademicProgram | None = None,
) -> dict:
    """
    حساب تحقق مخرجات تعلم المقرر (CILOs Attainment) من واقع درجات الطلبة المرصودة
    في نماذج الاختبارات (ExamModel + Question + ExamStudent + StudentQuestionMark) في APP4.
      - يدعم تمرير `program` صراحةً للمقررات المشتركة بين عدة برامج وكليات.
    """
    cilos = list(
        CourseOutcomes.objects.filter(course_id=course)
        .select_related("target_level", "pilo", "curriculum_map_entry__pilo", "mapping_pilos_with_course")
        .order_by("order", "learning_outcome_code")
    )

    if program is None:
        offering = (
            CourseOffering.objects.filter(course=course)
            .select_related("study_plan__academic_program_id")
            .order_by("-study_plan__is_active", "pk")
            .first()
        )
        program = (
            offering.study_plan.academic_program_id
            if offering and offering.study_plan
            else None
        )
    program_passing_grade = program.get_effective_passing_grade() if program else None

    exams_qs = ExamModel.objects.filter(assessment_method__course_id=course)
    if academic_year is not None:
        if hasattr(academic_year, "pk"):
            exams_qs = exams_qs.filter(academic_year=academic_year)
        else:
            exams_qs = exams_qs.filter(academic_year__year_title=str(academic_year))
    if academic_term is not None:
        if hasattr(academic_term, "pk"):
            exams_qs = exams_qs.filter(academic_term=academic_term)
        else:
            exams_qs = exams_qs.filter(academic_term__term_code=str(academic_term))

    exams_with_marks = list(
        exams_qs.filter(students__question_marks__isnull=False)
        .distinct()
        .prefetch_related("students", "questions")
    )
    exam_ids = [e.pk for e in exams_with_marks]
    marks_by_exam_st_q: dict[tuple[int, int], float] = {}
    if exam_ids:
        for st_id, q_id, mark_val in StudentQuestionMark.objects.filter(
            student__exam_model_id__in=exam_ids
        ).values_list("student_id", "question_id", "mark"):
            marks_by_exam_st_q[(st_id, q_id)] = float(mark_val or 0)

    cilo_results = []
    measured_att_values: list[float] = []

    for cilo in cilos:
        target = getattr(cilo, "target_level", None)
        target_student_pct = float(target.student_percentage) if target else 60.0
        target_grade_pct = (
            float(target.grade_percentage)
            if target
            else (float(program_passing_grade) if program_passing_grade is not None else 50.0)
        )
        pilo_obj = (
            cilo.curriculum_map_entry.pilo
            if getattr(cilo, "curriculum_map_entry_id", None) and cilo.curriculum_map_entry
            else cilo.pilo
        )

        q_count = 0
        max_marks_total = 0.0
        eval_pcts: list[float] = []
        passed_count = 0

        for exam in exams_with_marks:
            rel_qs = [
                q
                for q in exam.questions.all()
                if q.course_outcome_id == cilo.pk and float(q.mark or 0) > 0
            ]
            if not rel_qs:
                continue
            exam_cilo_max = sum(float(q.mark or 0) for q in rel_qs)
            if exam_cilo_max <= 0:
                continue
            q_count += len(rel_qs)
            max_marks_total += exam_cilo_max

            for st in exam.students.all():
                st_score = sum(
                    marks_by_exam_st_q.get((st.pk, q.pk), 0.0) for q in rel_qs
                )
                st_pct = (st_score / exam_cilo_max) * 100.0
                eval_pcts.append(st_pct)
                if st_pct + 1e-9 >= target_grade_pct:
                    passed_count += 1

        students_evaluated = len(eval_pcts)
        if students_evaluated > 0 and q_count > 0:
            class_average_pct = round(sum(eval_pcts) / students_evaluated, 2)
            attainment_pct = round((passed_count / students_evaluated) * 100.0, 2)
            is_attained = attainment_pct + 1e-9 >= target_student_pct
            status_label = "متحقق" if is_attained else "غير متحقق"
            measured_att_values.append(attainment_pct)
        else:
            class_average_pct = None
            attainment_pct = None
            is_attained = None
            status_label = "بانتظار رصد درجات الطلبة"

        cilo_results.append(
            {
                "cilo_id": cilo.pk,
                "code": cilo.learning_outcome_code,
                "domain": cilo.get_cilo_domain_display(),
                "text": cilo.learning_outcome_text,
                "pilo_code": pilo_obj.plo_code if pilo_obj else None,
                "coverage_level": cilo.link_type,
                "questions_count": q_count,
                "max_marks": round(max_marks_total, 2),
                "students_count": students_evaluated,
                "students_evaluated": students_evaluated,
                "passed_students_count": passed_count,
                "students_passed": passed_count,
                "target_grade_pct": target_grade_pct,
                "target_student_pct": target_student_pct,
                "class_average_pct": class_average_pct,
                "attainment_pct": attainment_pct,
                "is_attained": is_attained,
                "attained": is_attained,
                "status_label": status_label,
            }
        )

    overall_att = (
        round(sum(measured_att_values) / len(measured_att_values), 2)
        if measured_att_values
        else None
    )

    return {
        "course_code": course.course_code,
        "course_name": course.english_name or course.course_name,
        "cilos": cilo_results,
        "measured_cilos_count": len(measured_att_values),
        "total_cilos_count": len(cilo_results),
        "overall_course_attainment_pct": overall_att,
    }


def calculate_program_pilos_attainment(program, academic_year=None) -> list[dict]:
    """حساب تحقق مخرجات البرنامج (PILO Attainment) بالتجميع المرجّح بمستوى التغطية."""
    pilos = ProgramPILOs.objects.filter(academic_program_id=program).order_by(
        "order", "plo_code"
    )
    weight_map = {
        "I": 1,
        "P": 2,
        "M/A": 3,
        "M": 3,
        "A": 3,
        "introductory": 1,
        "intermediate": 2,
        "advanced": 3,
        "beginner": 1,
        "proficient": 2,
        "mastery": 3,
    }

    course_cache: dict[int, dict] = {}
    results = []

    for pilo in pilos:
        linked_cilos = CourseOutcomes.objects.filter(
            pilo=pilo
        ).select_related("course_id", "curriculum_map_entry", "mapping_pilos_with_course")

        weighted_sum = 0.0
        total_weight = 0
        simple_values = []
        contributions = []

        for cilo in linked_cilos:
            cid = cilo.course_id_id
            if cid not in course_cache:
                course_cache[cid] = calculate_course_cilos_attainment(
                    cilo.course_id, academic_year=academic_year, program=program
                )
            course_report = course_cache[cid]
            cilo_entry = next(
                (item for item in course_report["cilos"] if item["cilo_id"] == cilo.pk),
                None,
            )
            if not cilo_entry or cilo_entry["attainment_pct"] is None:
                continue

            if getattr(cilo, "curriculum_map_entry_id", None) and cilo.curriculum_map_entry:
                level_str = cilo.curriculum_map_entry.level
            elif cilo.mapping_pilos_with_course_id:
                level_str = cilo.mapping_pilos_with_course.level
            else:
                level_str = cilo.link_type
            w = weight_map.get(level_str, 1)
            att = cilo_entry["attainment_pct"]

            weighted_sum += w * att
            total_weight += w
            simple_values.append(att)
            contributions.append(
                {
                    "course_code": cilo.course_id.course_code,
                    "cilo_code": cilo.learning_outcome_code,
                    "coverage_level": level_str,
                    "weight": w,
                    "attainment_pct": att,
                }
            )

        weighted_attainment = (
            round(weighted_sum / total_weight, 2) if total_weight > 0 else None
        )
        simple_attainment = (
            round(sum(simple_values) / len(simple_values), 2)
            if simple_values
            else None
        )

        results.append(
            {
                "plo_code": pilo.plo_code,
                "domain": pilo.get_pilos_type_display(),
                "text": pilo.pilos_text,
                "weighted_attainment_pct": weighted_attainment,
                "simple_attainment_pct": simple_attainment,
                "contributing_cilos_count": len(contributions),
                "contributing_courses_count": len({c["course_code"] for c in contributions}),
                "contributions": contributions,
            }
        )

    return results


def calculate_exam_blueprint(exam_model: ExamModel) -> dict:
    """تجهيز جدول مواصفات الاختبار (Exam Blueprint / Table of Specifications) عبر assessments.services."""
    from assessments.services import build_exam_spec_sheet_context

    ctx = build_exam_spec_sheet_context(exam_model)
    ctx["validation_errors"] = validate_assessment(exam_model)
    return ctx
