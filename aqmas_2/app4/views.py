import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import models, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from app1.models import Course, CourseOffering
from app3.models import CourseOutcomes, CourseSpecification
from app4.models import Question, QuestionMark, SingleAssessment, Student
from core.context_processors import resolve_active_university
from core.hierarchy import assert_course_access, get_actor_scope, resolve_course_lineage
from core.models import AcademicStaff, ApprovalStatus, InstitutionProfile
from core.permissions import role_required
from core.services import (
    calculate_course_cilos_attainment,
    calculate_exam_blueprint,
    calculate_program_pilos_attainment,
)


def _get_scoped_assessments(request):
    staff = getattr(request.user, "academic_staff", None)
    qs = SingleAssessment.objects.select_related(
        "course_id", "academic_year_id", "academic_term_id", "professor_id", "academic_program_id"
    )
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if scope["is_unrestricted"]:
        return qs
    if staff and staff.role == AcademicStaff.Role.COURSE_INSTRUCTOR:
        return qs.filter(
            models.Q(professor_id=staff) | models.Q(course_id__in=scope["allowed_courses_qs"])
        ).distinct()
    return qs.filter(
        models.Q(academic_program_id__in=scope["allowed_programs_qs"])
        | models.Q(course_id__in=scope["allowed_courses_qs"])
    ).distinct()


@role_required(AcademicStaff.Role.COURSE_INSTRUCTOR)
def exam_blueprint_view(request, assessment_id=None):
    """
    الشاشة التفاعلية والتقرير الرسمي لجدول مواصفات الاختبار (Table of Specifications)
    بديل كامل لملف: Specifications Table جدول مواصفات الاختبار.xlsx
    """
    scoped_qs = _get_scoped_assessments(request)
    if assessment_id:
        assessment = get_object_or_404(scoped_qs, pk=assessment_id)
    else:
        assessment = scoped_qs.first() or (
            SingleAssessment.objects.select_related(
                "course_id", "academic_year_id", "academic_term_id", "professor_id"
            ).first()
            if request.user.is_superuser
            else None
        )
        if not assessment:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "actor_badge": "INST",
                    "portal_name": "بوابة رصد درجات الطلاب (Students Grading Grid)",
                    "empty_title": "لا يوجد تقييم أو اختبار مسجل حالياً",
                    "empty_message": "يرجى استكمال توصيف المقرر وإضافة تقييم أو اختبار ضمن المقررات المسندة إليك أولاً.",
                    "action_url": reverse("actor_instructor_home"),
                    "action_label": "العودة لتوصيف المقرر",
                },
            )

    course = assessment.course_id
    course_spec = CourseSpecification.objects.filter(course_id=course).first()
    is_governance_locked = (
        not request.user.is_superuser
        and (
            course_spec is None
            or course_spec.status in (
                ApprovalStatus.DRAFT,
                ApprovalStatus.RETURNED,
                ApprovalStatus.RETURNED_BY_HOD,
                ApprovalStatus.RETURNED_BY_QA_OFFICER,
                ApprovalStatus.RETURNED_BY_QA_DEAN,
            )
        )
    )

    cilos = CourseOutcomes.objects.filter(course_id=course).order_by(
        "order", "learning_outcome_code"
    )

    if request.method == "POST":
        if is_governance_locked:
            messages.error(
                request,
                "تنبيه الحوكمة الأكاديمية: لا يمكن تعديل جدول مواصفات الاختبار لأن توصيف المقرر ما زال قيد الإعداد كمسودة (Draft). يجب رفعه وتأييده من القسم الأكاديمي أولاً لضمان اعتماد مخرجات التعلم."
            )
            return redirect("exam_blueprint", assessment_id=assessment.pk)

        action = request.POST.get("action")
        with transaction.atomic():
            if action == "add_question":
                q_num = int(request.POST.get("question_number") or 1)
                q_name = request.POST.get("question_name", "").strip() or f"Q{q_num}"
                cilo_id = request.POST.get("course_outcome")
                bloom = request.POST.get("bloom_level") or Question.BloomLevel.APPLY
                max_mark = float(request.POST.get("maximum_mark") or 5.0)
                cilo_obj = get_object_or_404(
                    CourseOutcomes, pk=cilo_id, course_id=course
                )
                Question.objects.update_or_create(
                    single_assessment_id=assessment,
                    question_number=q_num,
                    defaults={
                        "question_name": q_name,
                        "course_outcome": cilo_obj,
                        "bloom_level": bloom,
                        "maximum_mark": max_mark,
                    },
                )
            elif action == "delete_question":
                q_id = request.POST.get("question_id")
                Question.objects.filter(
                    pk=q_id, single_assessment_id=assessment
                ).delete()

            # Recompute totals on assessment
            qs = Question.objects.filter(single_assessment_id=assessment)
            assessment.total_of_questions = qs.count()
            assessment.total_of_marks = int(round(sum(q.maximum_mark for q in qs)))
            assessment.save(update_fields=["total_of_questions", "total_of_marks"])

        return redirect("exam_blueprint", assessment_id=assessment.pk)

    blueprint = calculate_exam_blueprint(assessment)
    all_assessments = list(scoped_qs.order_by("course_id__course_code", "pk"))
    course_lineage = resolve_course_lineage(course)

    context = {
        "active_nav": "blueprint",
        "assessment": assessment,
        "course": course,
        "course_spec": course_spec,
        "course_lineage": course_lineage,
        "is_governance_locked": is_governance_locked,
        "cilos": cilos,
        "bloom_choices": Question.BloomLevel.choices,
        "blueprint": blueprint,
        "all_assessments": all_assessments,
    }
    return render(request, "app4/exam_blueprint.html", context)


@role_required(AcademicStaff.Role.COURSE_INSTRUCTOR)
def assessment_grading_view(request, assessment_id=None):
    """
    المصفوفة الشبكية التفاعلية لرصد درجات الطلاب (Students × Questions Grading Grid)
    بديل كامل لشيت رصد الدرجات في ملف: قياس مخرجات تعلم المقرر - الجامعة اليمنية.xlsx
    """
    scoped_qs = _get_scoped_assessments(request)
    if assessment_id:
        assessment = get_object_or_404(scoped_qs, pk=assessment_id)
    else:
        assessment = scoped_qs.first() or (
            SingleAssessment.objects.select_related(
                "course_id", "academic_year_id", "academic_term_id", "professor_id"
            ).first()
            if request.user.is_superuser
            else None
        )
        if not assessment:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "actor_badge": "INST",
                    "portal_name": "بوابة رصد درجات الطلاب (Students Grading Grid)",
                    "empty_title": "لا يوجد تقييم أو اختبار مسجل حالياً",
                    "empty_message": "يرجى استكمال توصيف المقرر وإضافة تقييم ضمن المقررات المسندة إليك أولاً.",
                    "action_url": reverse("actor_instructor_home"),
                    "action_label": "العودة لتوصيف المقرر",
                },
            )

    course = assessment.course_id
    course_spec = CourseSpecification.objects.filter(course_id=course).first()
    is_governance_locked = (
        not request.user.is_superuser
        and (
            course_spec is None
            or course_spec.status in (
                ApprovalStatus.DRAFT,
                ApprovalStatus.RETURNED,
                ApprovalStatus.RETURNED_BY_HOD,
                ApprovalStatus.RETURNED_BY_QA_OFFICER,
                ApprovalStatus.RETURNED_BY_QA_DEAN,
            )
        )
    )

    offering = (
        CourseOffering.objects.filter(course=course)
        .select_related("study_plan__academic_program_id", "academic_level")
        .first()
    )
    program = offering.study_plan.academic_program_id if offering else None

    questions = list(
        Question.objects.filter(single_assessment_id=assessment)
        .select_related("course_outcome__pilo")
        .order_by("question_number", "pk")
    )
    students = list(
        Student.objects.filter(program=program).order_by(
            "student_sequence_number", "university_number"
        )
        if program
        else Student.objects.all().order_by("student_sequence_number", "university_number")
    )

    saved_notice = False
    if request.method == "POST":
        action = request.POST.get("action", "save_marks")
        if is_governance_locked and action in ("save_marks", "add_student"):
            messages.error(
                request,
                "تنبيه الحوكمة الأكاديمية: لا يمكن رصد درجات الطلاب لأن توصيف المقرر ما زال قيد الإعداد كمسودة (Draft). يجب رفعه وتأييده من القسم الأكاديمي أولاً."
            )
            return redirect("assessment_grading", assessment_id=assessment.pk)

        with transaction.atomic():
            if action == "add_student":
                uni_num = request.POST.get("university_number", "").strip()
                full_name = request.POST.get("student_full_name", "").strip()
                if uni_num and full_name:
                    seq = len(students) + 1
                    Student.objects.update_or_create(
                        university_number=uni_num,
                        defaults={
                            "student_full_name": full_name,
                            "student_sequence_number": str(seq),
                            "program": program,
                            "academic_level": offering.academic_level if offering else None,
                        },
                    )
                return redirect("assessment_grading", assessment_id=assessment.pk)

            # Save all student × question marks from grid
            for s in students:
                for q in questions:
                    field_key = f"mark_{s.pk}_{q.pk}"
                    raw_val = request.POST.get(field_key)
                    if raw_val is not None and str(raw_val).strip() != "":
                        try:
                            val = float(raw_val)
                        except ValueError:
                            continue
                        val = max(0.0, min(val, float(q.maximum_mark)))
                        QuestionMark.objects.update_or_create(
                            student_id=s,
                            question_id=q,
                            defaults={"question_mark": round(val, 2)},
                        )
            saved_notice = True

    # Build lookup of existing marks
    marks_qs = QuestionMark.objects.filter(question_id__in=questions)
    mark_lookup = {
        (m.student_id_id, m.question_id_id): float(m.question_mark)
        for m in marks_qs
    }

    pass_threshold = program.get_effective_passing_grade() if program else None
    total_max = sum(float(q.maximum_mark) for q in questions)
    student_rows = []
    for s in students:
        cells = []
        row_total = 0.0
        for q in questions:
            val = mark_lookup.get((s.pk, q.pk), 0.0)
            row_total += val
            cells.append({
                "question": q,
                "mark": val,
            })
        pct = round((row_total / total_max) * 100.0, 1) if total_max > 0 else 0.0
        eval_res = (
            program.evaluate_percentage(pct)
            if program
            else {"symbol": "", "grade_ar": "", "is_passing": None}
        )
        student_rows.append({
            "student": s,
            "cells": cells,
            "total": round(row_total, 2),
            "percentage": pct,
            "passed": eval_res["is_passing"],
            "grade_symbol": eval_res["symbol"],
            "grade_ar": eval_res["grade_ar"],
        })

    attainment_summary = calculate_course_cilos_attainment(course)
    all_assessments = list(scoped_qs.order_by("course_id__course_code", "pk"))
    course_lineage = resolve_course_lineage(course)

    context = {
        "active_nav": "grading",
        "assessment": assessment,
        "course": course,
        "course_spec": course_spec,
        "course_lineage": course_lineage,
        "all_assessments": all_assessments,
        "is_governance_locked": is_governance_locked,
        "program": program,
        "pass_threshold": pass_threshold,
        "questions": questions,
        "student_rows": student_rows,
        "total_max": total_max,
        "attainment_summary": attainment_summary,
        "saved_notice": saved_notice,
    }
    return render(request, "app4/assessment_grading.html", context)


@role_required(AcademicStaff.Role.COURSE_INSTRUCTOR)
def export_grading_excel_view(request, assessment_id):
    """تصدير كشف رصد درجات الطلاب والأسئلة لملف Excel احترافي رسمي."""
    scoped_qs = _get_scoped_assessments(request)
    assessment = get_object_or_404(scoped_qs, pk=assessment_id)
    course = assessment.course_id
    questions = list(
        Question.objects.filter(single_assessment_id=assessment)
        .select_related("course_outcome")
        .order_by("question_number", "pk")
    )
    offering = (
        CourseOffering.objects.filter(course=course)
        .select_related(
            "study_plan__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id"
        )
        .first()
    )
    program = offering.study_plan.academic_program_id if offering else None
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = faculty.parent_unit_id if faculty else None
    if not univ:
        from core.context_processors import resolve_active_university
        univ = resolve_active_university()
    students = list(
        Student.objects.filter(program=program).order_by("student_sequence_number", "university_number")
        if program else Student.objects.all().order_by("student_sequence_number", "university_number")
    )

    marks_qs = QuestionMark.objects.filter(question_id__in=questions)
    mark_lookup = {(m.student_id_id, m.question_id_id): float(m.question_mark) for m in marks_qs}

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "كشف رصد الدرجات"
    ws.views.sheetView[0].rightToLeft = True

    navy_fill = PatternFill(start_color="0F2942", end_color="0F2942", fill_type="solid")
    subtle_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    header_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    title_font = Font(name="Arial", size=13, bold=True, color="0F2942")
    sub_font = Font(name="Arial", size=10, bold=False, color="334155")
    bold_font = Font(name="Arial", size=10, bold=True)
    normal_font = Font(name="Arial", size=10)

    thin_border = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )
    center_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right_align = Alignment(horizontal="right", vertical="center")

    ws.merge_cells("A1:H1")
    inst = InstitutionProfile.get_active()
    qa_center = (inst.qa_center_name_ar if inst and inst.qa_center_name_ar else "مركز التطوير وضمان الجودة")
    univ_name = (inst.university_name_ar if inst and inst.university_name_ar else (univ.arabic_name if univ else ""))
    ws["A1"] = f"{univ_name} — {qa_center}" if univ_name else qa_center
    ws["A1"].font = title_font
    ws["A1"].alignment = center_align

    ws.merge_cells("A2:H2")
    ws["A2"] = f"كشف رصد درجات الطلاب — اختبار: {assessment.exam_name} | مقرر: {course.course_code} - {course.english_name}"
    ws["A2"].font = bold_font
    ws["A2"].alignment = center_align

    ws.merge_cells("A3:H3")
    prof_name = assessment.professor_id.full_name if assessment.professor_id else "—"
    ws["A3"] = f"العام الجامعي: {assessment.academic_year_id.year_title} | الفصل: {assessment.academic_term_id.term_name} | أستاذ المقرر: {prof_name}"
    ws["A3"].font = sub_font
    ws["A3"].alignment = center_align

    headers = ["م.", "الرقم الجامعي", "اسم الطالب"]
    for q in questions:
        headers.append(f"س{q.question_number} ({q.maximum_mark}د)\n[{q.course_outcome.learning_outcome_code}]")
    headers.extend(["المجموع", "النسبة %", "النتيجة"])

    ws.row_dimensions[5].height = 34
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=5, column=col_idx, value=h)
        cell.fill = navy_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = thin_border

    total_max = sum(float(q.maximum_mark) for q in questions)

    for r_idx, s in enumerate(students, 6):
        ws.row_dimensions[r_idx].height = 20
        c1 = ws.cell(row=r_idx, column=1, value=r_idx - 5)
        c1.alignment = center_align
        c1.border = thin_border
        c1.font = bold_font

        c2 = ws.cell(row=r_idx, column=2, value=s.university_number)
        c2.alignment = center_align
        c2.border = thin_border
        c2.font = bold_font

        c3 = ws.cell(row=r_idx, column=3, value=s.student_full_name)
        c3.alignment = right_align
        c3.border = thin_border
        c3.font = normal_font

        row_sum = 0.0
        for q_idx, q in enumerate(questions, 4):
            val = mark_lookup.get((s.pk, q.pk), 0.0)
            row_sum += val
            cq = ws.cell(row=r_idx, column=q_idx, value=val)
            cq.alignment = center_align
            cq.border = thin_border
            cq.font = bold_font
            cq.number_format = "0.00"

        tot_col = 4 + len(questions)
        pct_col = tot_col + 1
        res_col = pct_col + 1

        c_tot = ws.cell(row=r_idx, column=tot_col, value=round(row_sum, 2))
        c_tot.alignment = center_align
        c_tot.border = thin_border
        c_tot.font = bold_font
        c_tot.fill = subtle_fill

        pct_val = round((row_sum / total_max * 100.0), 1) if total_max > 0 else 0.0
        c_pct = ws.cell(row=r_idx, column=pct_col, value=f"{pct_val}%")
        c_pct.alignment = center_align
        c_pct.border = thin_border
        c_pct.font = bold_font
        c_pct.fill = subtle_fill

        eval_res = (
            program.evaluate_percentage(pct_val)
            if program
            else {"symbol": "", "is_passing": None}
        )
        sym = f" ({eval_res['symbol']})" if eval_res.get("symbol") else ""
        if eval_res["is_passing"] is True:
            res_text = f"ناجح{sym}"
            res_fill = PatternFill(start_color="DCFCE7", fill_type="solid")
        elif eval_res["is_passing"] is False:
            res_text = f"راسب{sym}"
            res_fill = PatternFill(start_color="FEE2E2", fill_type="solid")
        else:
            res_text = eval_res["symbol"] or "غير محدد"
            res_fill = subtle_fill

        c_res = ws.cell(row=r_idx, column=res_col, value=res_text)
        c_res.alignment = center_align
        c_res.border = thin_border
        c_res.font = bold_font
        c_res.fill = res_fill

    ws.column_dimensions['A'].width = 6
    ws.column_dimensions['B'].width = 16
    ws.column_dimensions['C'].width = 30
    for i in range(4, 4 + len(questions)):
        ws.column_dimensions[get_column_letter(i)].width = 14
    ws.column_dimensions[get_column_letter(4 + len(questions))].width = 12
    ws.column_dimensions[get_column_letter(5 + len(questions))].width = 12
    ws.column_dimensions[get_column_letter(6 + len(questions))].width = 12

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    safe_name = f"grading_{course.course_code}_{assessment.pk}.xlsx"
    response["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    wb.save(response)
    return response


@role_required(AcademicStaff.Role.COURSE_INSTRUCTOR)
def import_grading_excel_view(request, assessment_id):
    """استيراد درجات الطلاب والأسئلة مباشرة من ملف Excel وتحديث قاعدة البيانات آلياً."""
    if request.method != "POST" or "excel_file" not in request.FILES:
        messages.error(request, "لم يتم اختيار ملف إكسل صالح للاستيراد.")
        return redirect("assessment_grading", assessment_id=assessment_id)

    scoped_qs = _get_scoped_assessments(request)
    assessment = get_object_or_404(scoped_qs, pk=assessment_id)
    course = assessment.course_id

    course_spec = CourseSpecification.objects.filter(course_id=course).first()
    if not request.user.is_superuser and course_spec and course_spec.status in (
        ApprovalStatus.DRAFT,
        ApprovalStatus.RETURNED,
        ApprovalStatus.RETURNED_BY_HOD,
        ApprovalStatus.RETURNED_BY_QA_OFFICER,
        ApprovalStatus.RETURNED_BY_QA_DEAN,
    ):
        messages.error(
            request,
            "تنبيه الحوكمة: لا يمكن استيراد الدرجات لأن توصيف المقرر ما زال في مرحلة المسودة (Draft). يُرجى رفعه للاعتماد أولاً."
        )
        return redirect("assessment_grading", assessment_id=assessment_id)

    excel_file = request.FILES["excel_file"]
    try:
        wb = openpyxl.load_workbook(excel_file, data_only=True)
        ws = wb.active

        questions = list(
            Question.objects.filter(single_assessment_id=assessment)
            .order_by("question_number", "pk")
        )

        offering = CourseOffering.objects.filter(course=course).select_related("study_plan__academic_program_id", "academic_level").first()
        program = offering.study_plan.academic_program_id if offering else None

        imported_students_count = 0
        with transaction.atomic():
            for row in ws.iter_rows(min_row=6, values_only=True):
                if not row or len(row) < 3:
                    continue
                uni_num = str(row[1]).strip() if row[1] is not None else ""
                name = str(row[2]).strip() if row[2] is not None else ""
                if not uni_num or uni_num.lower() in ("none", ""):
                    continue

                student = Student.objects.filter(university_number=uni_num).first()
                if not student:
                    seq_candidate = str(row[0] or imported_students_count + 1).strip()
                    if Student.objects.filter(student_sequence_number=seq_candidate).exists():
                        seq_candidate = f"{uni_num}-{seq_candidate}"
                    student = Student.objects.create(
                        university_number=uni_num,
                        student_full_name=name or f"طالب {uni_num}",
                        student_sequence_number=seq_candidate,
                        program=program,
                        academic_level=offering.academic_level if offering else None,
                    )
                else:
                    if name and student.student_full_name != name:
                        student.student_full_name = name
                        student.save(update_fields=["student_full_name"])

                for q_idx, q in enumerate(questions):
                    col_index = 3 + q_idx
                    if col_index < len(row):
                        raw_val = row[col_index]
                        if raw_val is not None and str(raw_val).strip() != "":
                            try:
                                mark_val = float(raw_val)
                                mark_val = max(0.0, min(mark_val, float(q.maximum_mark)))
                                QuestionMark.objects.update_or_create(
                                    student_id=student,
                                    question_id=q,
                                    defaults={"question_mark": round(mark_val, 2)}
                                )
                            except ValueError:
                                pass
                imported_students_count += 1

        messages.success(request, f"✅ تم بنجاح استيراد درجات {imported_students_count} طالباً وتحديث تقارير قياس المخرجات آلياً!")
    except Exception as e:
        messages.error(request, f"❌ حدث خطأ أثناء قراءة ملف الإكسل: {str(e)}")

    return redirect("assessment_grading", assessment_id=assessment.pk)


@login_required
def attainment_report_view(request, course_id=None):
    """
    التقرير الشامل والرسوم البيانية لقياس تحقق مخرجات تعلم المقرر والبرنامج (CILOs & PILOs Attainment Report)
    """
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if course_id:
        course = get_object_or_404(Course, pk=course_id)
    else:
        assessment_qs = SingleAssessment.objects.select_related("course_id")
        if not scope["is_unrestricted"]:
            assessment_qs = assessment_qs.filter(course_id__in=scope["allowed_courses_qs"])
        first_assessment = assessment_qs.first()
        if first_assessment:
            course = first_assessment.course_id
        else:
            course = (
                Course.objects.first()
                if scope["is_unrestricted"]
                else scope["allowed_courses_qs"].first()
            )
            if not course:
                denied = assert_course_access(request, None)
                if denied:
                    return denied
                return render(
                    request,
                    "components/empty_workspace.html",
                    {
                        "actor_badge": "INST",
                        "portal_name": "تقرير قياس مخرجات التعلم والتحسين الأكاديمي",
                        "empty_title": "لا يوجد مقرر دراسي مسجل حالياً",
                        "empty_message": "يرجى إضافة مقرر دراسي ورصد درجات التقييم الخاصة به لعرض التقرير التحليلي لقياس المخرجات.",
                        "action_url": reverse("admin:app1_course_add"),
                        "action_label": "إضافة مقرر دراسي يدوياً",
                    },
                )

    denied = assert_course_access(request, course)
    if denied:
        return denied

    offering = (
        CourseOffering.objects.filter(course=course)
        .select_related(
            "study_plan__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
            "academic_level",
            "domain",
        )
        .first()
    )
    program = offering.study_plan.academic_program_id if offering else None
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or resolve_active_university()

    assessment = (
        SingleAssessment.objects.filter(course_id=course)
        .select_related("academic_year_id", "academic_term_id", "professor_id")
        .first()
    )
    course_report = calculate_course_cilos_attainment(course)
    program_report = (
        {"pilos": calculate_program_pilos_attainment(program)}
        if program
        else {"pilos": []}
    )
    blueprint = calculate_exam_blueprint(assessment) if assessment else None

    context = {
        "course": course,
        "offering": offering,
        "program": program,
        "dept": dept,
        "faculty": faculty,
        "univ": univ,
        "assessment": assessment,
        "course_report": course_report,
        "program_report": program_report,
        "blueprint": blueprint,
    }
    return render(request, "app4/attainment_report_pdf.html", context)
