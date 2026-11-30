"""
واجهات تقارير قياس تحقق المخرجات وتصدير/استيراد كشوف الدرجات Excel (app4).
"""

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render

from academic_structure.models import Course, CourseOffering
from assessments.models import Question, QuestionMark, SingleAssessment, Student
from core import context_processors as core_ctx
from core.models import InstitutionProfile
from core.services import (
    calculate_course_cilos_attainment,
    calculate_exam_blueprint,
    calculate_program_pilos_attainment,
)


def _resolve_course_offering_and_program(course, assessment=None):
    """
    استرجاع تسكين المقرر في الخطة وسلسلة الوحدات الأكاديمية؛
    وإذا كان المقرر خياراً فرعياً (elective_option) بلا تسكين مباشر، يُستنتج عبر المقرر الاختياري الأب في الخطة.
    """
    offering_qs = CourseOffering.objects.select_related(
        "study_plan__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        "academic_level",
        "domain",
    )
    offering = offering_qs.filter(course=course).first()
    if not offering and getattr(course, "parent_elective_course_id", None):
        offering = offering_qs.filter(course=course.parent_elective_course).first()

    program = (
        offering.study_plan.academic_program_id
        if offering
        else (
            assessment.academic_program_id
            if (assessment and getattr(assessment, "academic_program_id_id", None))
            else (course.domain.academic_program_id if getattr(course, "domain_id", None) else None)
        )
    )
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = (faculty.parent_unit_id if faculty else None) or core_ctx.resolve_active_university()
    return offering, program, dept, faculty, univ


def import_grading_excel_file(assessment: SingleAssessment, excel_file) -> int:
    """استيراد درجات الطلاب والأسئلة من ملف Excel (.xlsx) وتحديث قاعدة البيانات آلياً."""
    import openpyxl

    course = assessment.course_id
    wb = openpyxl.load_workbook(excel_file, data_only=True)
    ws = wb.active

    questions = list(
        Question.objects.filter(single_assessment_id=assessment).order_by("question_number", "pk")
    )
    offering, program, _, _, _ = _resolve_course_offering_and_program(course, assessment)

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
            elif name and student.student_full_name != name:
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
                                defaults={"question_mark": round(mark_val, 2)},
                            )
                        except ValueError:
                            pass
            imported_students_count += 1

    return imported_students_count


@login_required
def export_grading_excel_view(request, assessment_id):
    """تصدير كشف رصد درجات الطلاب والأسئلة لملف Excel احترافي رسمي وفق الهوية المؤسسية (SSOT)."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    assessment = get_object_or_404(
        SingleAssessment.objects.select_related(
            "course_id",
            "course_id__parent_elective_course",
            "course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
            "academic_year_id",
            "academic_term_id",
            "professor_id",
            "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        ),
        pk=assessment_id,
    )
    course = assessment.course_id
    questions = list(
        Question.objects.filter(single_assessment_id=assessment)
        .select_related("course_outcome")
        .order_by("question_number", "pk")
    )
    offering, program, dept, faculty, univ = _resolve_course_offering_and_program(
        course, assessment
    )
    students = list(
        Student.objects.filter(program=program).order_by(
            "student_sequence_number", "university_number"
        )
        if program
        else Student.objects.all().order_by("student_sequence_number", "university_number")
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
    title_font = Font(name="Arial", size=12, bold=True, color="0F2942")
    sub_font = Font(name="Arial", size=9.5, bold=False, color="334155")
    bold_font = Font(name="Arial", size=10, bold=True)
    normal_font = Font(name="Arial", size=10)

    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )
    center_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right_align = Alignment(horizontal="right", vertical="center")

    total_cols = max(8, 6 + len(questions))
    last_col_letter = get_column_letter(total_cols)

    inst = InstitutionProfile.get_active()
    country_ar = inst.country_name_ar if (inst and inst.country_name_ar) else ""
    ministry_ar = inst.ministry_name_ar if (inst and inst.ministry_name_ar) else ""
    univ_name = (
        inst.university_name_ar
        if (inst and inst.university_name_ar)
        else (univ.arabic_name if univ else "")
    )
    qa_center = inst.qa_center_name_ar if (inst and inst.qa_center_name_ar) else ""
    council_ar = (
        inst.accreditation_council_ar
        if (inst and inst.accreditation_council_ar)
        else ""
    )

    ws.merge_cells(f"A1:{last_col_letter}1")
    top_identity = " — ".join(p for p in (country_ar, ministry_ar, univ_name, qa_center) if p)
    ws["A1"] = top_identity
    ws["A1"].font = title_font
    ws["A1"].alignment = center_align

    ws.merge_cells(f"A2:{last_col_letter}2")
    prog_part = f" | البرنامج: {program.program_name}" if program else ""
    ws["A2"] = (
        f"كشف رصد درجات الطلاب — اختبار: {assessment.exam_name} | "
        f"مقرر: {course.course_code} - {course.english_name}{prog_part}"
    )
    ws["A2"].font = bold_font
    ws["A2"].alignment = center_align

    ws.merge_cells(f"A3:{last_col_letter}3")
    prof_name = assessment.professor_id.full_name if assessment.professor_id else "—"
    year_title = (
        assessment.academic_year_id.year_title
        if assessment.academic_year_id
        else (inst.active_academic_year if inst else "—")
    )
    council_part = f" | {council_ar}" if council_ar else ""
    ws["A3"] = (
        f"العام الجامعي: {year_title} | "
        f"الفصل: {assessment.academic_term_id.term_name} | أستاذ المقرر: {prof_name}{council_part}"
    )
    ws["A3"].font = sub_font
    ws["A3"].alignment = center_align

    contact_parts = []
    if inst:
        if inst.campus_address:
            contact_parts.append(f"العنوان: {inst.campus_address}")
        if inst.official_phone:
            contact_parts.append(f"الهاتف: {inst.official_phone}")
        if inst.website_url:
            contact_parts.append(f"الموقع: {inst.website_url}")
        if inst.email_domain:
            contact_parts.append(f"البريد المؤسسي: {inst.email_domain}")
    contact_line = " | ".join(contact_parts)
    if contact_line:
        ws.merge_cells(f"A4:{last_col_letter}4")
        ws["A4"] = contact_line
        ws["A4"].font = sub_font
        ws["A4"].alignment = center_align

    headers = ["م.", "الرقم الجامعي", "اسم الطالب"]
    for q in questions:
        cilo_code = q.course_outcome.learning_outcome_code if q.course_outcome else "—"
        headers.append(f"س{q.question_number} ({q.maximum_mark}د)\n[{cilo_code}]")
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
            else {"grade_ar": "", "is_passing": None}
        )
        grade_ar = (eval_res.get("grade_ar") or "").strip()
        grade_suffix = f" ({grade_ar})" if grade_ar else ""
        if eval_res.get("is_passing") is True:
            res_text = f"ناجح{grade_suffix}"
            res_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        elif eval_res.get("is_passing") is False:
            res_text = f"راسب{grade_suffix}"
            res_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
        else:
            res_text = grade_ar or "غير محدد"
            res_fill = subtle_fill

        c_res = ws.cell(row=r_idx, column=res_col, value=res_text)
        c_res.alignment = center_align
        c_res.border = thin_border
        c_res.font = bold_font
        c_res.fill = res_fill

    footer_items = [p for p in (council_ar, contact_line) if p]
    if footer_items:
        footer_row = 6 + len(students) + 1
        ws.merge_cells(f"A{footer_row}:{last_col_letter}{footer_row}")
        ws[f"A{footer_row}"] = " — ".join(footer_items)
        ws[f"A{footer_row}"].font = sub_font
        ws[f"A{footer_row}"].alignment = center_align

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 16
    ws.column_dimensions["C"].width = 30
    for i in range(4, 4 + len(questions)):
        ws.column_dimensions[get_column_letter(i)].width = 14
    ws.column_dimensions[get_column_letter(4 + len(questions))].width = 12
    ws.column_dimensions[get_column_letter(5 + len(questions))].width = 12
    ws.column_dimensions[get_column_letter(6 + len(questions))].width = 18

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    safe_name = f"grading_{course.course_code}_{assessment.pk}.xlsx"
    response["Content-Disposition"] = f'attachment; filename="{safe_name}"'
    wb.save(response)
    return response


@login_required
def attainment_report_view(request, course_id=None):
    """التقرير الرسمي لقياس تحقق مخرجات تعلم المقرر والبرنامج (CILOs & PILOs Attainment Report)."""
    course_qs = Course.objects.select_related(
        "parent_elective_course",
        "domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
    )
    if course_id:
        course = get_object_or_404(course_qs, pk=course_id)
    else:
        first_assessment = SingleAssessment.objects.select_related(
            "course_id",
            "course_id__parent_elective_course",
            "course_id__domain__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        ).first()
        course = first_assessment.course_id if first_assessment else course_qs.first()
        if not course:
            raise Http404("لا يوجد مقرر دراسي مسجل حالياً لعرض تقرير القياس.")

    assessment = (
        SingleAssessment.objects.filter(course_id=course)
        .select_related(
            "academic_year_id",
            "academic_term_id",
            "professor_id",
            "academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        )
        .first()
    )
    offering, program, dept, faculty, univ = _resolve_course_offering_and_program(
        course, assessment
    )

    course_report = calculate_course_cilos_attainment(course)
    program_report = (
        {"pilos": calculate_program_pilos_attainment(program)}
        if program
        else {"pilos": []}
    )
    blueprint = calculate_exam_blueprint(assessment) if assessment else None

    inst = InstitutionProfile.get_active()
    effective_academic_year = (
        assessment.academic_year_id.year_title
        if (assessment and assessment.academic_year_id)
        else (inst.active_academic_year if inst else "")
    )
    council_ar = (
        inst.accreditation_council_ar
        if (inst and inst.accreditation_council_ar)
        else ""
    )
    badge_parts = [p for p in (council_ar, course.course_code, effective_academic_year) if p]
    doc_banner_badge = " | ".join(badge_parts)

    context = {}
    if hasattr(core_ctx, "get_ssot_context"):
        context.update(core_ctx.get_ssot_context())

    context.update(
        {
            "course": course,
            "offering": offering,
            "program": program,
            "dept": dept,
            "department": dept,
            "faculty": faculty,
            "univ": univ,
            "university": univ,
            "effective_academic_year": effective_academic_year,
            "doc_banner_badge": doc_banner_badge,
            "assessment": assessment,
            "course_report": course_report,
            "program_report": program_report,
            "blueprint": blueprint,
        }
    )
    return render(request, "assessments/attainment_report_pdf.html", context)
