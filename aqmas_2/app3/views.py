from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render

from app1.models import CourseOffering
from app3.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    TheoreticalTopic,
)
from core.context_processors import resolve_active_university
from core.hierarchy import assert_course_access, get_actor_scope
from core.services import calculate_course_cilos_attainment


@login_required
def print_course_specification(request, spec_id=None):
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if spec_id:
        spec = get_object_or_404(
            CourseSpecification.objects.select_related("course_id", "instructor"),
            pk=spec_id,
        )
    else:
        qs = CourseSpecification.objects.select_related("course_id", "instructor")
        if not scope["is_unrestricted"]:
            qs = qs.filter(course_id__in=scope["allowed_courses_qs"])
        spec = qs.first()
        if not spec:
            denied = assert_course_access(request, None)
            if denied:
                return denied
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "empty_title": "لا يوجد توصيف مقرر متاح للطباعة حالياً",
                    "empty_message": "يرجى إضافة وتوصيف مقرر أولاً لعرض وثيقة التوصيف وخطة التدريس الأسبوعية.",
                },
            )

    course = spec.course_id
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

    cilos = (
        CourseOutcomes.objects.filter(course_id=course)
        .select_related("pilo", "target_level")
        .prefetch_related(
            "theoretical_topic_id",
            "practical_task_id",
            "teaching_strategy_id",
            "assessment_strategy_id",
            "activities_assessment_id",
        )
        .order_by("order", "learning_outcome_code")
    )
    topics = list(
        TheoreticalTopic.objects.filter(course_id=course)
        .prefetch_related("sub_topic", "theoretical_topic_mapping_course_outcomes")
        .order_by("topic_order")
    )
    for t in topics:
        t.cilo_codes = ", ".join(
            sorted(
                c.learning_outcome_code
                for c in t.theoretical_topic_mapping_course_outcomes.all()
            )
        )

    practical_tasks = list(
        PracticalTask.objects.filter(course_id=course)
        .prefetch_related("practical_task_mapping")
        .order_by("task_order")
    )
    for pt in practical_tasks:
        pt.cilo_codes = pt.cilos or ", ".join(
            sorted(
                c.learning_outcome_code
                for c in pt.practical_task_mapping.all()
                if c.learning_outcome_code
            )
        )
    assessments = ActivitiesAndAssessmentMethod.objects.filter(
        course_id=course
    ).order_by("order", "week_due")
    resources = LearningResource.objects.filter(course_id=course).order_by("order")
    policies = CoursePolicy.objects.filter(course_id=course).order_by("order")

    total_topic_weeks = sum(t.number_of_weeks for t in topics)
    total_topic_hours = sum(t.contact_hours for t in topics)
    total_task_weeks = sum(t.number_of_weeks for t in practical_tasks)
    total_task_hours = sum(t.contact_hours for t in practical_tasks)
    total_marks = sum(a.mark for a in assessments)
    total_pct = sum(a.percentage or 0 for a in assessments)

    attainment_report = calculate_course_cilos_attainment(course)
    mode = request.GET.get("mode", "all").strip().lower()
    if mode not in ("all", "spec", "plan"):
        mode = "all"

    context = {
        "spec": spec,
        "course": course,
        "offering": offering,
        "program": program,
        "dept": dept,
        "faculty": faculty,
        "univ": univ,
        "cilos": cilos,
        "topics": topics,
        "practical_tasks": practical_tasks,
        "assessments": assessments,
        "resources": resources,
        "policies": policies,
        "total_topic_weeks": total_topic_weeks,
        "total_topic_hours": total_topic_hours,
        "total_task_weeks": total_task_weeks,
        "total_task_hours": total_task_hours,
        "total_marks": total_marks,
        "total_pct": total_pct,
        "attainment_report": attainment_report,
        "mode": mode,
    }
    return render(request, "app3/course_specification_pdf.html", context)


from decimal import Decimal
from django.contrib import messages
from django.db import models, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from app1.models import ProgramPILOs
from app2.models import MappingPILOsWithCourse
from app3.models import TargetLevel
from app4.models import SingleAssessment
from core.hierarchy import (
    build_instructor_course_hierarchy,
    get_actor_scope,
    resolve_course_lineage,
)
from core.models import AcademicStaff, ApprovalStatus, WorkflowAuditLog
from core.permissions import record_workflow_transition, role_required
from core.services import validate_course_specification


@role_required(AcademicStaff.Role.COURSE_INSTRUCTOR)
def course_workspace_view(request, spec_id=None):
    """
    بوابة أستاذ وموصّف المقرر الدراسي المعزولة (Guided 6-Step Wizard Workspace):
    - مقيدة بصلاحيات أستاذ المقرر وحصر المقررات المسندة إليه، مع تصنيفها هرمياً حسب الكلية والقسم والبرنامج.
    - مقسمة إلى 6 خطوات واضحة ومنفصلة لمنع أي تشويش بصري.
    - تفرض قفل التعديل التلقائي بمجرد رفع توصيف المقرر لرئيس القسم.
    """
    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    scoped_qs = CourseSpecification.objects.select_related("course_id", "instructor")
    if not scope["is_unrestricted"]:
        scoped_qs = scoped_qs.filter(course_id__in=scope["allowed_courses_qs"]).distinct()

    my_course_specs = list(scoped_qs.order_by("course_id__course_code"))

    if spec_id:
        spec = get_object_or_404(scoped_qs, pk=spec_id)
    else:
        spec = my_course_specs[0] if my_course_specs else (
            CourseSpecification.objects.select_related("course_id", "instructor").first()
            if scope["is_unrestricted"]
            else None
        )
        if not spec:
            return render(
                request,
                "components/empty_workspace.html",
                {
                    "actor_badge": "INST",
                    "portal_name": "بوابة أستاذ وموصّف المقرر",
                    "empty_title": "لا توجد توصيفات مقررات مسندة إليك حالياً",
                    "empty_message": "يمكن لرئيس القسم أو عمادة الجودة إسناد المقررات إليك للبدء بتوصيفها ورفعها للاعتماد.",
                    "action_url": reverse("quality_portal"),
                    "action_label": "الانتقال لدليل الجودة",
                },
            )

    current_step = request.GET.get("step", "1")
    if current_step not in ("1", "2", "3", "4", "5", "6"):
        current_step = "1"

    course = spec.course_id
    cilos = list(
        CourseOutcomes.objects.filter(course_id=course)
        .select_related("pilo", "target_level")
        .prefetch_related("theoretical_topic_id", "practical_task_id")
        .order_by("order", "learning_outcome_code")
    )
    topics = list(
        TheoreticalTopic.objects.filter(course_id=course)
        .prefetch_related("sub_topic")
        .order_by("topic_order")
    )
    practical_tasks = list(
        PracticalTask.objects.filter(course_id=course).order_by("task_order")
    )
    assessments = list(
        ActivitiesAndAssessmentMethod.objects.filter(course_id=course).order_by(
            "order", "week_due"
        )
    )
    policies = list(CoursePolicy.objects.filter(course_id=course).order_by("order"))
    course_cmap_cells = list(
        MappingPILOsWithCourse.objects.filter(course=course).select_related("pilo")
    )

    if request.method == "POST":
        action = request.POST.get("action")
        target_step = request.POST.get("next_step", current_step)

        if action == "reopen_draft":
            old_status = spec.status
            spec.status = ApprovalStatus.DRAFT
            spec.save(update_fields=["status"])
            record_workflow_transition(
                doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                doc_id=spec.pk,
                doc_title=f"توصيف مقرر {course.course_code} - {course.english_name}",
                actor=staff,
                from_status=old_status,
                to_status=ApprovalStatus.DRAFT,
                action_label="فتح مسودة توصيف المقرر للتحديث",
                notes="بدء دورة تحديث من أستاذ المقرر.",
            )
            messages.success(request, "🔓 تم فتح مسودة توصيف المقرر للتعديل بنجاح.")
            return redirect(f"{reverse('course_workspace', kwargs={'spec_id': spec.pk})}?step={target_step}")

        if not spec.is_editable_by_author:
            messages.error(
                request,
                f"🔒 لا يمكن تعديل توصيف المقرر حالياً لأنه في حالة ({spec.get_status_display()}).",
            )
            return redirect(f"{reverse('course_workspace', kwargs={'spec_id': spec.pk})}?step={current_step}")

        with transaction.atomic():
            if action == "save_general":
                spec.general_description = request.POST.get(
                    "general_description", spec.general_description
                )
                spec.course_aims = request.POST.get("course_aims", spec.course_aims)
                spec.office_hours = request.POST.get("office_hours", spec.office_hours)
                spec.save()
                messages.success(
                    request, "✅ تم حفظ البيانات العامة للمقرر والساعات المكتبية بنجاح."
                )

            elif action == "add_cilo":
                lo_code = request.POST.get("learning_outcome_code", "").strip()
                lo_domain = request.POST.get("cilo_domain", ProgramPILOs.PILOsType.A)
                valid_domains = {c[0] for c in ProgramPILOs.PILOsType.choices}
                if lo_domain not in valid_domains:
                    lo_domain = ProgramPILOs.PILOsType.A
                lo_text = request.POST.get("text_outcomes", "").strip() or request.POST.get("learning_outcome_text", "").strip()
                cmap_id = request.POST.get("curriculum_map_id")
                target_pct = request.POST.get("target_student_percentage", "70")
                thresh_pct = request.POST.get("threshold_mark_percentage", "60")
                if lo_code and lo_text:
                    cmap_obj = MappingPILOsWithCourse.objects.filter(pk=cmap_id).first() if cmap_id else (course_cmap_cells[0] if course_cmap_cells else None)
                    pilo_obj = cmap_obj.pilo if cmap_obj else None
                    cilo_obj, _ = CourseOutcomes.objects.update_or_create(
                        course_id=course,
                        learning_outcome_code=lo_code,
                        defaults={
                            "course_specification": spec,
                            "cilo_domain": lo_domain,
                            "learning_outcome_text": lo_text,
                            "pilo": pilo_obj,
                            "mapping_pilos_with_course": cmap_obj,
                        },
                    )
                    TargetLevel.objects.update_or_create(
                        course_outcome_id=cilo_obj,
                        defaults={
                            "student_percentage": Decimal(str(target_pct or "70")),
                            "grade_percentage": Decimal(str(thresh_pct or "60")),
                        },
                    )
                    messages.success(request, f"✅ تم حفظ مخرج تعلم المقرر ({lo_code}) ومستواه المستهدف بنجاح.")

            elif action == "add_topic":
                t_order = int(request.POST.get("topic_order", len(topics) + 1))
                t_units = request.POST.get("topic_units", "").strip()
                n_weeks = int(request.POST.get("number_of_weeks", 1))
                c_hours = int(request.POST.get("contact_hours", 2))
                if t_units:
                    TheoreticalTopic.objects.update_or_create(
                        course_id=course,
                        topic_order=t_order,
                        defaults={
                            "order": t_order,
                            "course_specification": spec,
                            "topic_units": t_units,
                            "number_of_weeks": n_weeks,
                            "contact_hours": c_hours,
                        },
                    )
                    messages.success(request, f"✅ تم حفظ موضوع المحاضرة رقم ({t_order}) بنجاح.")

            elif action == "save_cilo_topic_matrix":
                for c in cilos:
                    selected_topic_ids = [
                        t.pk
                        for t in topics
                        if request.POST.get(f"cilo_topic_{c.pk}_{t.pk}") == "1"
                    ]
                    c.theoretical_topic_id.set(selected_topic_ids)
                messages.success(
                    request,
                    "✅ تم تحديث مصفوفة البناء التوافقي للمقرر (CILOs × Theoretical Topics) بنجاح.",
                )

            elif action in ("submit_to_hod", "submit_for_review"):
                errors = validate_course_specification(spec)
                if errors:
                    messages.error(
                        request,
                        f"❌ لا يمكن رفع توصيف المقرر لرئيس القسم لوجود {len(errors)} ملاحظات في بوابة الجودة.",
                    )
                    target_step = "6"
                else:
                    old_status = spec.status
                    submit_notes = request.POST.get("submit_notes", "").strip()
                    spec.status = ApprovalStatus.SUBMITTED_TO_HOD
                    if submit_notes:
                        spec.review_notes = submit_notes
                    spec.save()
                    record_workflow_transition(
                        doc_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
                        doc_id=spec.pk,
                        doc_title=f"توصيف مقرر {course.course_code} - {course.english_name}",
                        actor=staff,
                        from_status=old_status,
                        to_status=ApprovalStatus.SUBMITTED_TO_HOD,
                        action_label="رفع توصيف المقرر لرئيس القسم العلمي",
                        notes=submit_notes or "تم استيفاء فحص بوابة الجودة ورفع توصيف المقرر لمراجعة القسم.",
                    )
                    messages.success(
                        request,
                        "🚀 تم رفع توصيف المقرر رسمياً إلى رئيس القسم العلمي وقفل التعديل المباشر!",
                    )
                    target_step = "6"

        return redirect(f"{reverse('course_workspace', kwargs={'spec_id': spec.pk})}?step={target_step}")

    cilo_topic_matrix = []
    for c in cilos:
        linked_t_ids = {t.pk for t in c.theoretical_topic_id.all()}
        cilo_topic_matrix.append({
            "cilo": c,
            "cells": [{"topic": t, "mapped": t.pk in linked_t_ids} for t in topics],
        })

    first_exam = SingleAssessment.objects.filter(course_id=course).first()
    attainment_summary = calculate_course_cilos_attainment(course)
    audit_logs = list(
        WorkflowAuditLog.objects.filter(
            document_type=WorkflowAuditLog.DocumentType.COURSE_SPEC,
            document_id=spec.pk,
        ).select_related("actor")
    )

    course_lineage = resolve_course_lineage(course)
    course_hierarchy = build_instructor_course_hierarchy(
        my_course_specs, current_step=current_step
    )

    context = {
        "active_nav": "course_workspace",
        "current_step": current_step,
        "my_course_specs": my_course_specs,
        "course_lineage": course_lineage,
        "course_hierarchy": course_hierarchy,
        "spec": spec,
        "course": course,
        "cilos": cilos,
        "cilo_domains": ProgramPILOs.PILOsType.choices,
        "course_cmap_cells": course_cmap_cells,
        "topics": topics,
        "practical_tasks": practical_tasks,
        "assessments": assessments,
        "policies": policies,
        "cilo_topic_matrix": cilo_topic_matrix,
        "total_topic_hours": sum(t.contact_hours for t in topics),
        "total_task_hours": sum(pt.contact_hours for pt in practical_tasks),
        "total_marks": sum(a.mark for a in assessments),
        "validation_errors": validate_course_specification(spec),
        "first_exam": first_exam,
        "attainment_summary": attainment_summary,
        "audit_logs": audit_logs,
    }
    return render(request, "app3/course_workspace.html", context)


@login_required
def export_course_specification_docx(request, spec_id=None):
    """
    تصدير وتحميل وثيقة توصيف المقرر الدراسي بصيغة Word (.docx)
    مطابقة تماماً لقوالب مجلس الاعتماد ولوثيقة 'Course Specification - Integrative Programming'.
    """
    from app3.services.course_docx import generate_course_specification_docx

    staff = getattr(request.user, "academic_staff", None)
    scope = get_actor_scope(staff, is_superuser=request.user.is_superuser)
    if spec_id:
        spec = get_object_or_404(CourseSpecification.objects.select_related("course_id"), pk=spec_id)
    else:
        qs = CourseSpecification.objects.select_related("course_id")
        if not scope["is_unrestricted"]:
            qs = qs.filter(course_id__in=scope["allowed_courses_qs"])
        spec = qs.first()

    denied = assert_course_access(request, spec.course_id if spec else None)
    if denied:
        return denied

    docx_buffer = generate_course_specification_docx(spec_id=spec.pk if spec else None)
    file_name = "Course_Specification.docx"
    if spec and spec.course_id:
        file_name = f"Course_Specification_{spec.course_id.course_code}.docx"

    response = HttpResponse(
        docx_buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    response["Content-Disposition"] = f'attachment; filename="{file_name}"'
    return response
