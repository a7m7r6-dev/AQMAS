"""
محرك إحصاءات اللوحات المجمّعة (`program_specs/services/dashboard_metrics.py`):
يحسب مؤشرات البوابات والمراحل وملاحظات المراجعة والساعات المعتمدة لمجموعة من الوثائق
بعدد ثابت من استعلامات SQL (`O(1) queries`) دون استعلامات N+1 عند تعدد الكليات والبرامج.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Q, Sum

from core.models import ApprovalStatus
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
    ReferenceProgram,
    ReviewerNote,
    SpecAssessmentStrategy,
    SpecFacilityRequired,
    SpecGradingScale,
    SpecProgramAssessment,
    SpecProgramPolicy,
    SpecTeachingStrategy,
)


def build_batched_specs_metrics(specs: list[ProgramSpecification]) -> dict[int, dict]:
    """حساب مؤشرات سريعة ودقيقة لكل وثيقة توصيف في القائمة باستخدام استعلامات مجمّعة فقط."""
    if not specs:
        return {}

    spec_ids = [sp.pk for sp in specs]

    def _count_by(model_cls, fk_field: str) -> dict[int, int]:
        return {
            row[fk_field]: row["cnt"]
            for row in model_cls.objects.filter(**{f"{fk_field}__in": spec_ids})
            .values(fk_field)
            .annotate(cnt=Count("pk"))
        }

    dom_cnts = _count_by(SpecDomain, "program_specification_id")
    ts_cnts = _count_by(SpecTeachingStrategy, "program_specification_id")
    as_cnts = _count_by(SpecAssessmentStrategy, "program_specification_id")
    pol_cnts = _count_by(SpecProgramPolicy, "program_specification_id")
    gs_cnts = _count_by(SpecGradingScale, "program_specification_id")
    fac_cnts = _count_by(SpecFacilityRequired, "program_specification_id")
    pa_cnts = _count_by(SpecProgramAssessment, "program_specification_id")
    ref_cnts = _count_by(ReferenceProgram, "program_specification_id_id")
    po_cnts = _count_by(ObjectivesLinkingMapping, "program_specification_id_id")
    ga_cnts = _count_by(GraduateSpecification, "program_specification_id_id")

    proj_sums: dict[int, tuple[int, int]] = {}
    for row in (
        ProjectAssessmentItem.objects.filter(program_specification_id__in=spec_ids)
        .values("program_specification_id")
        .annotate(cnt=Count("pk"), total=Sum("marks_distribution"))
    ):
        proj_sums[row["program_specification_id"]] = (row["cnt"], row["total"] or 0)

    # PILOs & domain coverage
    pilo_domains: dict[int, set[str]] = defaultdict(set)
    pilo_cnts: dict[int, int] = defaultdict(int)
    for sid, dcode, pcode in LearningOutcomesLinkingMapping.objects.filter(
        program_specification_id_id__in=spec_ids
    ).values_list("program_specification_id_id", "pilos_type", "plo_code"):
        pilo_cnts[sid] += 1
        d = (dcode or (pcode[:1] if pcode else "A")).strip().upper()[:1]
        if d in ("A", "B", "C", "D"):
            pilo_domains[sid].add(d)

    # Linked PO count
    po_linked_cnts: dict[int, int] = defaultdict(int)
    for sid, cnt in (
        ObjectivesLinkingMapping.objects.filter(
            program_specification_id_id__in=spec_ids,
            learning_outcomes_linking_id__isnull=False,
        )
        .values("program_specification_id_id")
        .annotate(cnt=Count("pk", distinct=True))
        .values_list("program_specification_id_id", "cnt")
    ):
        po_linked_cnts[sid] = cnt

    # Strategy linked count
    strat_linked_cnts: dict[int, int] = {
        row["program_specification_id"]: row["cnt"]
        for row in PILOStrategyAlignment.objects.filter(program_specification_id__in=spec_ids)
        .filter(Q(spec_teaching_strategies__isnull=False) | Q(spec_assessment_strategies__isnull=False))
        .values("program_specification_id")
        .annotate(cnt=Count("pk", distinct=True))
    }

    # Courses counts & credit sums
    course_cnts = _count_by(CoursesLinking, "program_specification_id_id")
    course_credits: dict[int, Decimal] = {
        row["program_specification_id_id"]: (row["total_ch"] or Decimal("0.00"))
        for row in CoursesLinking.objects.filter(program_specification_id_id__in=spec_ids)
        .exclude(elective_mode=CoursesLinking.ElectiveMode.ELECTIVE_OPTION)
        .values("program_specification_id_id")
        .annotate(total_ch=Sum("credit_hours"))
    }

    # PILOs covered with M/A in CurriculumMap
    ma_pilo_ids_by_spec: dict[int, set[int]] = defaultdict(set)
    for sid, lol_id in MappingPILOsWithCourse.objects.filter(
        learning_outcomes_linking_id__program_specification_id_id__in=spec_ids,
        courses_linking_id__program_specification_id_id__in=spec_ids,
        level=MappingPILOsWithCourse.Level.ADVANCED,
    ).values_list("learning_outcomes_linking_id__program_specification_id_id", "learning_outcomes_linking_id_id"):
        ma_pilo_ids_by_spec[sid].add(lol_id)

    # Reviewer notes summary grouped in 1 query
    rev_totals: dict[int, dict[str, int]] = {
        sid: {"total": 0, "open_issues": 0, "open_negative": 0, "resolved": 0}
        for sid in spec_ids
    }
    for n in ReviewerNote.objects.filter(program_specification_id__in=spec_ids).only(
        "program_specification_id",
        "clarity",
        "appropriateness",
        "measurability",
        "note_text",
        "is_resolved",
    ):
        bucket = rev_totals[n.program_specification_id]
        bucket["total"] += 1
        if n.has_negative_criterion:
            bucket["open_negative"] += 1
        if n.is_resolved:
            bucket["resolved"] += 1
        elif n.has_open_issue:
            bucket["open_issues"] += 1

    out: dict[int, dict] = {}
    for sp in specs:
        sid = sp.pk
        total_ch = course_credits.get(sid, Decimal("0.00"))
        c_cnt = course_cnts.get(sid, 0)
        proj_cnt, proj_total = proj_sums.get(sid, (0, 0))

        done_1 = bool(
            (sp.mission or "").strip()
            and ((sp.introduction or "").strip() or (sp.specification_text or "").strip())
            and (sp.academic_year or "").strip()
            and (sp.duration_semesters and sp.duration_semesters > 0)
            and (proj_cnt == 0 or proj_total == 100)
        )
        done_2 = bool(
            dom_cnts.get(sid, 0) > 0
            and ts_cnts.get(sid, 0) > 0
            and as_cnts.get(sid, 0) > 0
            and pol_cnts.get(sid, 0) > 0
            and gs_cnts.get(sid, 0) > 0
            and fac_cnts.get(sid, 0) > 0
            and pa_cnts.get(sid, 0) > 0
        )
        done_3 = ref_cnts.get(sid, 0) > 0

        po_cnt = po_cnts.get(sid, 0)
        pilo_cnt = pilo_cnts.get(sid, 0)
        g1_ok = bool((sp.mission or "").strip() and done_1 and done_2 and done_3 and po_cnt > 0)
        g2_ok = pilo_cnt > 0 and len(pilo_domains.get(sid, set())) == 4
        g3_ok = bool(po_cnt > 0 and pilo_cnt > 0 and po_linked_cnts.get(sid, 0) >= po_cnt)
        done_4 = bool(g1_ok and g2_ok and g3_ok and strat_linked_cnts.get(sid, 0) > 0 and ga_cnts.get(sid, 0) > 0)

        g4_ok = bool(pilo_cnt > 0 and len(ma_pilo_ids_by_spec.get(sid, set())) >= pilo_cnt)
        g5_ok = bool(
            c_cnt > 0
            and total_ch > Decimal("0")
            and (
                not sp.target_credit_hours
                or sp.target_credit_hours <= Decimal("0")
                or total_ch == sp.target_credit_hours
            )
        )
        done_5 = bool(g4_ok and g5_ok)
        all_gates = [g1_ok, g2_ok, g3_ok, g4_ok, g5_ok]
        passed_gates = sum(1 for x in all_gates if x)
        done_6 = bool(passed_gates == 5 and sp.status == ApprovalStatus.APPROVED)

        step_flags = [done_1, done_2, done_3, done_4, done_5, done_6]
        ordered = []
        all_prev = True
        max_unlocked = 1
        for num, is_d in enumerate(step_flags, start=1):
            unlocked = True if num == 1 else all_prev
            if unlocked:
                max_unlocked = num
            ordered.append({"num": num, "done": is_d, "unlocked": unlocked})
            all_prev = all_prev and is_d

        rev_b = rev_totals[sid]
        out[sid] = {
            "spec_credits": total_ch,
            "spec_courses_count": c_cnt,
            "audit": {
                "summary": {
                    "passed_count": passed_gates,
                    "total_gates": 5,
                    "completion_percent": int((passed_gates / 5) * 100),
                    "is_all_passed": passed_gates == 5,
                }
            },
            "workflow": {
                "completed_count": sum(1 for x in step_flags if x),
                "ordered": ordered,
                "max_unlocked_step": max_unlocked,
                "steps": {item["num"]: item for item in ordered},
            },
            "review_summary": {
                "total_evaluated": rev_b["total"],
                "open_issues_count": rev_b["open_issues"],
                "open_negative_count": rev_b["open_negative"],
                "resolved_count": rev_b["resolved"],
                "can_approve_review_to_qa": rev_b["open_negative"] == 0,
            },
            "resume_step": max_unlocked,
            "export_unlocked": ordered[5]["unlocked"],
        }
    return out
