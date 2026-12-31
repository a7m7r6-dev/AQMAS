"""
بناء السياق الموحد (Single Source of Truth) لوثيقة توصيف المقرر وخطة المقرر للطالب
(`course_specs/services/course_context.py`) — يُستخدم من:
- قوالب العرض والطباعة (PDF/HTML العربية والإنجليزية)
- خدمة التصدير بصيغة Word (.docx)
لمنع أي تكرار أو تباين بين المخرجات.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from decimal import Decimal

from django.db.models import Q

from academic_structure.models import CourseOffering
from core import context_processors as core_ctx
from core.models import InstitutionProfile
from core.services import (
    calculate_course_cilos_attainment,
    resolve_spec_signatories,
    validate_course_specification,
)
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    TheoreticalTopic,
)
from program_specs.models import ProgramSpecification

DOMAIN_META: OrderedDict[str, dict[str, str]] = OrderedDict(
    [
        (
            "A",
            {
                "code": "A",
                "title_en": "(A) Knowledge and Understanding:",
                "title_ar": "(A) المعرفة والفهم (Knowledge and Understanding):",
                "short_ar": "المعرفة والفهم",
                "short_en": "Knowledge & Understanding",
            },
        ),
        (
            "B",
            {
                "code": "B",
                "title_en": "(B) Intellectual Skills:",
                "title_ar": "(B) المهارات الذهنية والفكرية (Intellectual Skills):",
                "short_ar": "المهارات الذهنية",
                "short_en": "Intellectual Skills",
            },
        ),
        (
            "C",
            {
                "code": "C",
                "title_en": "(C) Professional and Practical Skills:",
                "title_ar": "(C) المهارات المهنية والعملية (Professional and Practical Skills):",
                "short_ar": "المهارات المهنية والعملية",
                "short_en": "Professional & Practical Skills",
            },
        ),
        (
            "D",
            {
                "code": "D",
                "title_en": "(D) General / Transferable Skills:",
                "title_ar": "(D) المهارات العامة والقابلة للنقل (General / Transferable Skills):",
                "short_ar": "المهارات العامة",
                "short_en": "General / Transferable Skills",
            },
        ),
    ]
)

OFFICE_HOUR_DAYS = ("SAT", "SUN", "MON", "TUE", "WED", "THU")
_DOMAIN_RANK = {"A": 0, "B": 1, "C": 2, "D": 3}
_CODE_SORT_RE = re.compile(r"^([A-Za-z]+)(\d+)(.*)$")


def _fmt_num(val) -> str:
    """تنسيق الأرقام العشرية الصحيحة بدون .00 (مثل: 100.00 -> 100، 3.00 -> 3)."""
    if val is None or val == "":
        return "0"
    try:
        d = Decimal(str(val))
    except Exception:
        return str(val)
    if d == d.to_integral_value():
        return str(int(d))
    return f"{d.normalize():f}"


def _cilo_sort_key(cilo_or_code) -> tuple:
    """ترتيب طبيعي لرموز المخرجات (a1, a2, ..., a10, b1, ...)."""
    code = (
        cilo_or_code
        if isinstance(cilo_or_code, str)
        else (getattr(cilo_or_code, "learning_outcome_code", "") or "")
    ).strip()
    m = _CODE_SORT_RE.match(code)
    if m:
        prefix = m.group(1).upper()
        num = int(m.group(2))
        rest = m.group(3)
        return (_DOMAIN_RANK.get(prefix[:1], 9), prefix, num, rest, code)
    return (9, code.upper(), 0, "", code)


def _split_cilo_verb(text: str) -> tuple[str, str]:
    """فصل فعل القياس الأول في بداية نص المخرج لإبرازه بخط عريض مطابق لنموذج CAQA."""
    clean = (text or "").strip()
    if not clean:
        return "", ""
    parts = clean.split(None, 1)
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1]


def _extract_unique_cilo_codes(cilos_iterable) -> list[str]:
    codes = {
        (c.learning_outcome_code or "").strip()
        for c in cilos_iterable
        if (getattr(c, "learning_outcome_code", "") or "").strip()
    }
    return sorted(codes, key=_cilo_sort_key)


def _parse_cilo_string_dedup(raw: str | None) -> list[str]:
    if not raw:
        return []
    tokens = [
        tok.strip()
        for tok in re.split(r"[,،;]+", str(raw))
        if tok.strip()
    ]
    unique = {t: None for t in tokens}
    return sorted(unique.keys(), key=_cilo_sort_key)


def _split_task_title_body(desc: str | None) -> tuple[str, str]:
    clean = (desc or "").strip()
    if not clean:
        return "", ""
    lines = clean.splitlines()
    if len(lines) >= 2:
        return lines[0].strip(), "\n".join(ln.strip() for ln in lines[1:] if ln.strip())
    return "", clean


def _parse_policy_items(description: str | None) -> list[str]:
    clean = (description or "").strip()
    if not clean:
        return []
    items: list[str] = []
    for raw_ln in clean.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        ln = re.sub(r"^[\s•●▪▫◦\-–—\*]+", "", ln).strip()
        if ln:
            items.append(ln)
    return items


def _split_resource_url(details: str | None) -> tuple[str, str]:
    """استخراج رابط إلكتروني إن وُجد في بداية تفاصيل المصدر الإلكتروني."""
    clean = (details or "").strip()
    if not clean:
        return "", ""
    lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
    if lines and lines[0].lower().startswith(("http://", "https://")):
        return lines[0], "\n".join(lines[1:]).strip()
    match = re.search(r"(https?://\S+)", clean)
    if match:
        url = match.group(1).rstrip(".,;)")
        rem = clean.replace(match.group(1), "").strip(" \t\r\n—–-:")
        return url, rem
    return "", clean


def resolve_course_offering_and_hierarchy(course):
    """
    استرجاع تسكين المقرر في الخطة الدراسية وسلسلة الوحدات الأكاديمية؛
    وإن كان المقرر خياراً فرعياً (elective_option) بلا تسكين مباشر، يُستنتج عبر المقرر الاختياري الأب في الخطة.
    """
    offering_qs = CourseOffering.objects.select_related(
        "study_plan__academic_program_id__academic_unit_id__parent_unit_id__parent_unit_id",
        "academic_level",
        "domain",
    ).order_by("-study_plan__is_active", "pk")
    offering = offering_qs.filter(course=course).first()
    if not offering and getattr(course, "parent_elective_course_id", None):
        offering = offering_qs.filter(course=course.parent_elective_course).first()

    program = (
        offering.study_plan.academic_program_id
        if offering
        else (
            course.domain.academic_program_id
            if getattr(course, "domain_id", None)
            else None
        )
    )
    dept = program.academic_unit_id if program else None
    faculty = dept.parent_unit_id if dept else None
    univ = (
        (faculty.parent_unit_id if faculty else None)
        or core_ctx.resolve_active_university()
    )
    return offering, program, dept, faculty, univ


def _build_cilo_domain_groups(cilos: list[CourseOutcomes]) -> list[dict]:
    """
    بناء تجميع القسم 3 (PILOs × CILOs) مطابقاً لنموذج CAQA الرسمي:
    المجال (A/B/C/D) -> مخرج البرنامج (PILO) -> قائمة مخرجات المقرر (CILOs).
    """
    groups_out: list[dict] = []
    for d_code, d_meta in DOMAIN_META.items():
        d_cilos = [c for c in cilos if (c.cilo_domain or "A").strip()[:1].upper() == d_code]
        if not d_cilos:
            continue

        pilo_buckets: OrderedDict[str, dict] = OrderedDict()
        for c in d_cilos:
            pilo_obj = (
                c.pilo
                or (
                    c.curriculum_map_entry.pilo
                    if c.curriculum_map_entry_id and c.curriculum_map_entry
                    else None
                )
            )
            p_key = pilo_obj.plo_code if pilo_obj else "__none__"
            if p_key not in pilo_buckets:
                pilo_buckets[p_key] = {
                    "pilo": pilo_obj,
                    "pilo_code": pilo_obj.plo_code if pilo_obj else "—",
                    "pilo_text": pilo_obj.pilos_text if pilo_obj else "",
                    "cilos": [],
                }
            pilo_buckets[p_key]["cilos"].append(c)

        pilo_rows = list(pilo_buckets.values())
        total_rows = sum(len(b["cilos"]) for b in pilo_rows)
        groups_out.append(
            {
                "domain_code": d_code,
                "title_en": d_meta["title_en"],
                "title_ar": d_meta["title_ar"],
                "short_ar": d_meta["short_ar"],
                "short_en": d_meta["short_en"],
                "pilo_rows": pilo_rows,
                "total_cilos": total_rows,
            }
        )
    return groups_out


def _build_cilo_alignment_groups(cilos: list[CourseOutcomes]) -> list[dict]:
    """
    بناء تجميع القسم 4 (Alignment CILOs to Teaching and Assessment Methods)
    حيث تُدمج المخرجات المتتالية التي تشترك في نفس استراتيجيات التدريس وأساليب التقييم.
    """
    groups: list[dict] = []
    for c in cilos:
        ts_list = list(c.teaching_strategy_id.all())
        as_list = list(c.assessment_strategy_id.all())
        if not as_list:
            # عرض أنشطة التقييم المرتبطة كبديل فقط في حال عدم ربط AssessmentStrategy
            as_names = [a.assessment_method_name for a in c.activities_assessment_id.all()]
        else:
            as_names = [s.assessment_strategy_name for s in as_list]
        ts_names = [s.teaching_strategy_name for s in ts_list]

        sig = (tuple(ts_names), tuple(as_names))
        if groups and groups[-1]["_sig"] == sig:
            groups[-1]["cilos"].append(c)
        else:
            groups.append(
                {
                    "_sig": sig,
                    "cilos": [c],
                    "teaching_strategies": ts_names,
                    "assessment_methods": as_names,
                }
            )
    for g in groups:
        g.pop("_sig", None)
    return groups


def build_course_specification_context(
    spec: CourseSpecification,
    *,
    lang: str = "ar",
    mode: str = "all",
    include_attainment: bool = True,
) -> dict:
    """
    بناء القاموس الكامل للسياق المستخدم في HTML / PDF / Word لوثيقة توصيف المقرر.
    """
    norm_lang = "en" if str(lang).strip().lower() == "en" else "ar"
    norm_mode = str(mode).strip().lower()
    if norm_mode not in ("all", "spec", "plan"):
        norm_mode = "all"

    course = spec.course_id
    offering, program, dept, faculty, univ = resolve_course_offering_and_hierarchy(course)
    inst = InstitutionProfile.get_active()

    # عزل بيانات الإصدار عند وجود أكثر من إصدار للمقرر مع الحفاظ على التوافق مع السجلات القديمة (NULL)
    version_scope = Q(course_specification=spec) | Q(course_specification__isnull=True)

    cilos = list(
        CourseOutcomes.objects.filter(course_id=course)
        .filter(version_scope)
        .select_related("pilo", "curriculum_map_entry__pilo", "target_level")
        .prefetch_related(
            "theoretical_topic_id",
            "practical_task_id",
            "teaching_strategy_id",
            "assessment_strategy_id",
            "activities_assessment_id",
        )
        .order_by("cilo_domain", "order", "learning_outcome_code")
    )
    cilos.sort(key=lambda c: _cilo_sort_key(c))
    for c in cilos:
        verb, rest = _split_cilo_verb(c.learning_outcome_text)
        c.verb_word = verb
        c.rest_text = rest
        c.domain_meta = DOMAIN_META.get((c.cilo_domain or "A")[:1].upper(), DOMAIN_META["A"])

    cilo_domain_groups = _build_cilo_domain_groups(cilos)
    cilo_alignment_groups = _build_cilo_alignment_groups(cilos)

    # استراتيجيات التدريس وأساليب التقييم المستخدمة في المقرر (القسمان 6 و7)
    teaching_seen: OrderedDict[int, object] = OrderedDict()
    assessment_seen: OrderedDict[int, object] = OrderedDict()
    for c in cilos:
        for ts in c.teaching_strategy_id.all():
            teaching_seen.setdefault(ts.pk, ts)
        for ast in c.assessment_strategy_id.all():
            assessment_seen.setdefault(ast.pk, ast)
    course_teaching_strategies = list(teaching_seen.values())
    course_assessment_strategies = list(assessment_seen.values())

    # المواضيع النظرية (القسم 5a)
    topics = list(
        TheoreticalTopic.objects.filter(course_id=course)
        .filter(version_scope)
        .prefetch_related("sub_topic", "theoretical_topic_mapping_course_outcomes")
        .order_by("topic_order", "order", "pk")
    )
    for t in topics:
        t_codes = _extract_unique_cilo_codes(
            t.theoretical_topic_mapping_course_outcomes.all()
        )
        t.cilo_codes_list = t_codes
        t.cilo_codes = ", ".join(t_codes)
        t.sub_topics_list = list(t.sub_topic.all())

    has_practical_hours = bool((course.practical_hours or 0) > 0)

    # المهام العملية (القسم 5b)
    if has_practical_hours:
        practical_tasks = list(
            PracticalTask.objects.filter(course_id=course)
            .filter(version_scope)
            .prefetch_related("practical_task_mapping")
            .order_by("task_order", "order", "pk")
        )
        for pt in practical_tasks:
            title, body = _split_task_title_body(pt.task_description)
            pt.task_title = title
            pt.task_body = body
            m2m_codes = _extract_unique_cilo_codes(pt.practical_task_mapping.all())
            raw_codes = _parse_cilo_string_dedup(pt.cilos)
            merged_codes = m2m_codes or raw_codes
            pt.cilo_codes_list = merged_codes
            pt.cilo_codes = ", ".join(merged_codes)
    else:
        practical_tasks = []

    # أنشطة وأساليب التقييم (القسم 8)
    assessments = list(
        ActivitiesAndAssessmentMethod.objects.filter(course_id=course)
        .filter(version_scope)
        .prefetch_related("activities_assessment_mapping")
        .order_by("order", "week_due", "pk")
    )
    for a in assessments:
        a_codes = _extract_unique_cilo_codes(a.activities_assessment_mapping.all())
        a.aligned_cilo_codes_list = a_codes
        a.aligned_cilo_codes = ", ".join(a_codes)
        a.mark_display = _fmt_num(a.mark)
        a.percentage_display = _fmt_num(a.percentage if a.percentage is not None else a.mark)

    # مراجع ومصادر التعلم (القسم 9)
    resources = list(
        LearningResource.objects.filter(course_id=course)
        .filter(version_scope)
        .order_by("source_type", "order", "pk")
    )
    required_textbooks: list[LearningResource] = []
    recommended_readings: list[LearningResource] = []
    electronic_resources: list[LearningResource] = []
    for r in resources:
        url, detail_text = _split_resource_url(r.resource_details)
        r.resource_url = url
        r.resource_detail_text = detail_text
        if r.source_type == LearningResource.SourcesTypes.ONE:
            required_textbooks.append(r)
        elif r.source_type == LearningResource.SourcesTypes.TWO:
            recommended_readings.append(r)
        elif r.source_type == LearningResource.SourcesTypes.THREE:
            electronic_resources.append(r)

    # سياسات المقرر (القسم 10)
    policies = list(
        CoursePolicy.objects.filter(course_id=course)
        .filter(version_scope)
        .order_by("order", "pk")
    )
    for pol in policies:
        pol.policy_lines = _parse_policy_items(pol.description)

    # المجاميع المحسوبة
    total_topic_weeks = sum(t.number_of_weeks for t in topics)
    total_topic_hours = sum(t.contact_hours for t in topics)
    total_task_weeks = sum(t.number_of_weeks for t in practical_tasks)
    total_task_hours = sum(t.contact_hours for t in practical_tasks)
    total_marks_dec = sum((a.mark or Decimal("0") for a in assessments), Decimal("0"))
    total_pct_dec = sum(
        (
            a.percentage if a.percentage is not None else Decimal("0")
            for a in assessments
        ),
        Decimal("0"),
    )

    # المستوى والفصل الدراسي
    level_num = (
        offering.academic_level.level_number
        if offering and offering.academic_level
        else course.level_number
    )
    sem_num = (
        offering.academic_level.semester_number
        if offering and offering.academic_level
        else course.semester_number
    )

    # اللغة والمكان وجهات الاعتماد
    prog_lang = (
        ProgramSpecification.objects.filter(academic_program_id=program)
        .order_by("-is_active", "-version_number", "-pk")
        .values_list("language_of_instruction", flat=True)
        .first()
        if program
        else None
    )
    effective_language = (spec.language_of_teaching or "").strip() or (prog_lang or "").strip() or "—"
    effective_location = (spec.teaching_location or "").strip() or (
        program.place_implementation.strip() if program and program.place_implementation else ""
    ) or "—"
    approved_by_list = spec.approved_by_list or (
        ["Department council", "Faculty council", "University council"]
        if norm_lang == "en"
        else ["مجلس القسم", "مجلس الكلية", "مجلس الجامعة"]
    )

    # التوقيعات والأسماء الحقيقية
    prog_sigs = resolve_spec_signatories(program=program) if program else {}
    prepared_by_display = spec.prepared_by_display or "—"
    if norm_lang == "en" and (spec.reviewed_by_name or "").strip():
        reviewed_by_display = spec.reviewed_by_name.strip()
    else:
        reviewed_by_display = spec.reviewed_by_display or prog_sigs.get("reviewer_name") or "—"
    raw_dean = (prog_sigs.get("faculty_dean_name") or "").strip()
    default_faculty_dean_name = "" if raw_dean in ("", "—") else raw_dean
    faculty_dean_name = (spec.faculty_dean_name or "").strip() or default_faculty_dean_name
    raw_qa = (inst.qa_dean_name or "").strip() if inst else ""
    default_qa_dean_name = raw_qa or (prog_sigs.get("approver_name") or "")
    qa_dean_name = (spec.qa_dean_name or "").strip() or default_qa_dean_name

    en_status_map = {
        "draft": "Draft",
        "submitted_hod": "Submitted for Academic Review",
        "returned_hod": "Returned by Reviewer",
        "submitted_qa": "Submitted to Quality Officer",
        "returned_qa": "Returned by Quality Officer",
        "submitted_dean": "Submitted for Final Approval",
        "returned_dean": "Returned for Revision",
        "under_review": "Under Review",
        "returned": "Returned for Revision",
        "approved": "Approved & Locked",
        "archived": "Archived",
    }
    status_display_label = (
        en_status_map.get(spec.status, spec.get_status_display())
        if norm_lang == "en"
        else spec.get_status_display()
    )

    # جدول الساعات المكتبية للأيام SAT–THU في خطة الطالب (Syllabus)
    raw_oh = spec.office_hours_schedule if isinstance(spec.office_hours_schedule, dict) else {}
    office_hours_days = [
        {"day": d, "hours": str(raw_oh.get(d, "") or "").strip()}
        for d in OFFICE_HOUR_DAYS
    ]

    effective_academic_year = spec.academic_year or (
        inst.active_academic_year if inst else ""
    )
    council_label = (
        inst.accreditation_council_en
        if norm_lang == "en" and inst and inst.accreditation_council_en
        else (inst.accreditation_council_ar if inst and inst.accreditation_council_ar else "")
    )
    badge_parts = [p for p in (council_label, course.course_code, effective_academic_year) if p]
    doc_banner_badge = " | ".join(badge_parts)

    validation_errors = validate_course_specification(spec)
    attainment_report = (
        calculate_course_cilos_attainment(course, program=program)
        if include_attainment
        else None
    )

    context = dict(core_ctx.get_ssot_context())
    context.update(
        {
            "spec": spec,
            "course": course,
            "offering": offering,
            "program": program,
            "dept": dept,
            "department": dept,
            "faculty": faculty,
            "univ": univ,
            "university": univ,
            "level_num": level_num,
            "sem_num": sem_num,
            "credit_hours_display": _fmt_num(course.credit_hours),
            "effective_language": effective_language,
            "effective_location": effective_location,
            "effective_academic_year": effective_academic_year,
            "approved_by_list": approved_by_list,
            "prepared_by_display": prepared_by_display,
            "reviewed_by_display": reviewed_by_display,
            "faculty_dean_name": faculty_dean_name,
            "qa_dean_name": qa_dean_name,
            "prepared_by_form_val": "" if prepared_by_display == "—" else prepared_by_display,
            "reviewed_by_form_val": "" if reviewed_by_display == "—" else reviewed_by_display,
            "faculty_dean_form_val": faculty_dean_name,
            "qa_dean_form_val": qa_dean_name,
            "status_display_label": status_display_label,
            "office_hours_days": office_hours_days,
            "doc_banner_badge": doc_banner_badge,
            "cilos": cilos,
            "cilo_domain_groups": cilo_domain_groups,
            "cilo_alignment_groups": cilo_alignment_groups,
            "course_teaching_strategies": course_teaching_strategies,
            "course_assessment_strategies": course_assessment_strategies,
            "topics": topics,
            "has_practical_hours": has_practical_hours,
            "practical_tasks": practical_tasks,
            "assessments": assessments,
            "resources": resources,
            "required_textbooks": required_textbooks,
            "recommended_readings": recommended_readings,
            "electronic_resources": electronic_resources,
            "policies": policies,
            "total_topic_weeks": total_topic_weeks,
            "total_topic_hours": total_topic_hours,
            "total_task_weeks": total_task_weeks,
            "total_task_hours": total_task_hours,
            "total_marks": _fmt_num(total_marks_dec),
            "total_pct": _fmt_num(total_pct_dec),
            "total_marks_raw": total_marks_dec,
            "total_pct_raw": total_pct_dec,
            "validation_errors": validation_errors,
            "is_spec_valid": len(validation_errors) == 0,
            "attainment_report": attainment_report,
            "mode": norm_mode,
            "lang": norm_lang,
            "is_arabic_template": norm_lang == "ar",
        }
    )
    return context
