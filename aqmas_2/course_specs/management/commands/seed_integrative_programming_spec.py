"""
أمر إداري قابل لإعادة التشغيل (Idempotent) لتهيئة وإدخال بيانات توصيف مقرر
البرمجة التكاملية (IT3225 — Integrative Programming) المستخرجة حرفياً من ملف:
`Course Specification - Integrative Programming.pdf`
مع ربطها الكامل بمخرجات البرنامج (PILOs) وخريطة المنهج المعتمدة (CurriculumMap)
واستراتيجيات التدريس والتقييم في قاعدة البيانات دون المساس بأي تطبيق آخر.
"""

from __future__ import annotations

from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academic_structure.models import (
    AssessmentStrategy,
    Course,
    CourseOffering,
    CurriculumMap,
    ProgramPILOs,
    TeachingStrategy,
)
from core.models import AcademicStaff, ApprovalStatus
from core.services import validate_course_specification
from course_specs.models import (
    ActivitiesAndAssessmentMethod,
    CourseOutcomes,
    CoursePolicy,
    CourseSpecification,
    LearningResource,
    PracticalTask,
    SubTopic,
    TargetLevel,
    TheoreticalTopic,
)
from program_specs.models import MappingPILOsWithCourse

COURSE_CODE = "IT3225"

COURSE_DESCRIPTION = (
    "An Integrative Programming course focuses on the technics that holds modern IT systems together. "
    "Rather than building single applications from scratch, students learn to connect disparate software "
    "components—often built with different languages and platforms—into a unified, secure system. This "
    "discipline is essential for creating seamless information flow across an organization's digital infrastructure.\n\n"
    "The curriculum covers critical technologies such as APIs, web services, and middleware, alongside data "
    "exchange formats like XML and JSON. Students explore Service-Oriented Architecture (SOA) and "
    "scripting techniques to automate system management. By mastering these tools, graduates can solve real-world "
    "challenges like network unreliability and system heterogeneity, ensuring that independent "
    'applications can collaborate effectively in a "zero latency" business environment.'
)

# (code, domain, pilo_code, text)
CILOS_DATA = [
    (
        "a1",
        "A",
        "A1",
        "Identify the core principles of software integration, including vertical, horizontal, and star topologies.",
    ),
    (
        "a2",
        "A",
        "A1",
        "Describe the technical differences between communication protocols like SOAP and REST and data formats like XML and JSON.",
    ),
    (
        "a3",
        "A",
        "A2",
        "Explain the role of middleware, Enterprise Service Buses (ESB), and security frameworks in distributed systems.",
    ),
    (
        "b1",
        "B",
        "B1",
        "Evaluate the trade-offs between different Integration Design Patterns regarding system performance and scalability.",
    ),
    (
        "b2",
        "B",
        "B1",
        "Assess security vulnerabilities within an integrated ecosystem and design appropriate mitigation strategies.",
    ),
    (
        "b3",
        "B",
        "B2",
        "Analyze a business problem to determine the most efficient architectural pattern (SOA vs. Microservices).",
    ),
    (
        "c1",
        "C",
        "C1",
        "Develop functional Web Services and APIs that facilitate seamless data exchange between heterogeneous platforms.",
    ),
    (
        "c2",
        "C",
        "C1",
        "Implement versioning strategies and version control systems to manage software evolution without breaking dependencies.",
    ),
    (
        "c3",
        "C",
        "C2",
        "Construct automated CI/CD pipelines to test and deploy integrated software components reliably.",
    ),
    (
        "d1",
        "D",
        "D1",
        "Demonstrate a commitment to continuous learning by adapting to rapidly evolving integration technologies and industry standards.",
    ),
    (
        "d2",
        "D",
        "D2",
        "Collaborate effectively in a team environment using standardized governance and communication protocols.",
    ),
]

# مطابقة مرنة لأسماء استراتيجيات التدريس وأساليب التقييم الموجودة في academic_structure
TEACHING_STRATEGY_BY_DOMAIN = {
    "A": [
        "Lectures",
        "Dialogue and discussion",
        "Presentations",
        "Self-learning",
    ],
    "B": [
        "Dialogue and discussion",
        "Presentations",
        "Brain Storm",
        "Self-learning",
        "Exercises and problems solving",
        "Training at computer labs",
        "Group or Individual projects",
    ],
    "C": [
        "Training at computer labs",
        "Dialogue and discussion",
        "Presentations",
        "Brain Storm",
        "Self-learning",
        "Exercises and problems solving",
        "Group or Individual projects",
    ],
    "D": [
        "Presentations",
        "Dialogue and discussion",
        "Group or Individual projects",
    ],
}

ASSESSMENT_STRATEGY_BY_DOMAIN = {
    "A": [
        "Midterm tests",
        "Final exam",
        "Home Work",
        "Quizzes",
    ],
    "B": [
        "Final exam",
        "Quizzes",
        "Reports and projects evaluation.",
        "Interviews and evaluating the presentation",
        "Oral discussion.",
    ],
    "C": [
        "Final exam",
        "Quizzes",
        "Reports and projects evaluation.",
        "Interviews and evaluating the presentation",
    ],
    "D": [
        "Reports and projects evaluation.",
        "Interviews and evaluating the presentation",
        "Oral discussion.",
    ],
}

# (topic_order, title, weeks, contact_hours, cilos, [(sub_title, sub_text), ...])
TOPICS_DATA = [
    (
        1,
        "Introduction to Integrative Programming and Technologies",
        1,
        2,
        ["a1", "d1", "d2"],
        [
            ("Definition", ""),
            ("Overview of integration system communication", ""),
            ("The need for integration", ""),
            ("Integration models", ""),
            ("Challenges of Integration", ""),
            ("Integrative Technologies/methods for integration", ""),
        ],
    ),
    (
        2,
        "Systems Integration Fundamentals",
        1,
        2,
        ["a1", "d1", "d2"],
        [
            ("Concepts of Integration", "Vertical, horizontal, and star integration strategies."),
            ('The "Glue" Philosophy', "Understanding how scripting languages connect independent modules."),
            ("System Heterogeneity", "Managing differences in operating systems, databases, and programming languages."),
        ],
    ),
    (
        3,
        "Data Exchange & Standards",
        1,
        2,
        ["a2", "d1", "d2"],  # تصحيح تكرار a2 في الملف الأصلي (a2, a2, d1, d2)
        [
            ("Data Serialization", "Mastering XML and JSON for cross-platform data representation."),
            ("Schema Validation", "Using XSD or JSON Schema to ensure data integrity."),
            ("Data Transformation", "Mapping and converting data formats between legacy and modern systems."),
        ],
    ),
    (
        4,
        "Design Patterns",
        3,
        6,
        ["a1", "b1", "b3", "d1", "d2"],
        [
            ("SOLID Principles", "The foundational rules of object-oriented design that patterns help enforce."),
            ("Creational Patterns", "Solving object creation logic (Singleton, Factory, Builder)."),
            ("Structural Patterns", "Organizing classes and objects for larger structures (Adapter, Decorator, Facade)."),
            ("Behavioral Patterns", "Managing communication and assignment of responsibilities between objects (Observer, Strategy, State)."),
            ("Architectural Patterns", "High-level strategies like MVC (Model-View-Controller), Microservices, and Layered Architecture."),
        ],
    ),
    (
        5,
        "Midterm Exam",
        1,
        2,
        ["a1", "a2", "b1", "b3"],
        [],
    ),
    (
        6,
        "Communication Protocols & Web Services",
        2,
        4,
        ["b3", "c1", "d1", "d2"],
        [
            ("HTTP", "Request, response."),
            ("Architectural Styles", "Comparing SOAP (XML-based) and REST (HTTP-based) architectures."),
            ("API Design", "Creating standardized endpoints and documentation (Swagger/OpenAPI)."),
            ("Remote Procedure Calls (RPC)", "Understanding RMI or gRPC for direct remote communication."),
        ],
    ),
    (
        7,
        "Middleware & Enterprise Service Bus (ESB)",
        2,
        4,
        ["a3", "d1", "d2"],
        [
            ("Message-Oriented Middleware (MOM)", "Using message queues (RabbitMQ, Kafka) for asynchronous communication."),
            ("The ESB Model", "Implementing a centralized hub for routing and orchestration."),
            ("Event-Driven Architecture", "Handling real-time triggers and automated responses."),
        ],
    ),
    (
        8,
        "Security in Integrated Systems",
        1,
        2,
        ["a3", "b2", "c3", "d1", "d2"],
        [
            ("Authentication & Authorization", "Implementing OAuth2, OpenID Connect, and JWT."),
            ("Secure Pipelines", "Managing SSL/TLS encryption for data in transit."),
            ("Identity Management", "Bridging user accounts across multiple integrated platforms."),
        ],
    ),
    (
        9,
        "Modern Architecture Patterns",
        2,
        4,
        ["b3", "c1", "d1", "d2"],
        [
            ("Service-Oriented Architecture (SOA)", "Enterprise-level service reuse and governance."),
            ("Microservices", "Decomposing monolithic applications into independent, scalable units."),
            ("Cloud Integration", "Utilizing SaaS and iPaaS (Integration Platform as a Service) solutions."),
        ],
    ),
    (
        10,
        "Versioning and Version Control",
        1,
        2,
        ["c1", "c2", "c3", "d1", "d2"],
        [
            ("API Versioning", "Implementing Semantic Versioning (SemVer) and management via URI paths or Headers to maintain backward compatibility."),
            ("Version Control Systems", "Using Git branching models and Git Hooks to coordinate code across distributed teams."),
            ("Dependency Management", "Controlling external libraries and Database Migrations to prevent integration failure."),
            ("CI/CD Integration", "Automating integration testing and rollbacks to ensure stable deployments."),
        ],
    ),
    (
        11,
        "Final Exam",
        1,
        2,
        ["a1", "a2", "a3", "b1", "b2", "b3", "c1", "c2", "c3"],
        [],
    ),
]

# (task_order, description, weeks, contact_hours, cilos)
PRACTICAL_TASKS_DATA = [
    (
        1,
        "The Data Translator (Data Exchange)\n"
        "Create a script that pulls raw data from a legacy XML file and a modern JSON API, "
        "merges them, and validates the output against a standardized schema (XSD/JSON Schema).",
        2,
        4,
        ["a2", "d1", "d2"],  # تصحيح تكرار a2 في الملف الأصلي
    ),
    (
        2,
        'Building a "Contract-First" API (Web Services)\n'
        "Design a RESTful API using Swagger / OpenAPI. Students must write the documentation first, "
        "then implement the code to ensure the service contract is strictly followed.",
        2,
        4,
        ["b3", "c1", "d1", "d2"],
    ),
    (
        3,
        "Implementing the Adapter Pattern (Design Patterns)\n"
        "Write an Adapter to connect a third-party weather service (which uses weird units) "
        "to a local dashboard that expects a specific, standardized interface.",
        1,
        2,
        ["a1", "b1", "b3", "d1", "d2"],
    ),
    (
        4,
        "Asynchronous Messaging (Middleware)\n"
        "Connect two applications that do not talk directly. Use a Message Broker like RabbitMQ or Kafka "
        'to send a task from a "Producer" to a "Consumer," ensuring the message is queued if the consumer is offline.',
        2,
        4,
        ["a3", "d1", "d2"],
    ),
    (
        5,
        "Secure Gatekeeper (Security)\n"
        "Implement an OAuth2 or JWT authentication layer between two independent services. "
        'The task is to ensure "Service A" cannot access "Service B" without a valid, encrypted token.',
        2,
        4,
        ["a3", "b2", "c3", "d1", "d2"],
    ),
    (
        6,
        "Microservices Orchestration (Modern Architecture)\n"
        'Build a "Mini-Store" using three microservices (Inventory, Payment, Shipping). '
        'Use a centralized orchestrator to manage the workflow: if Payment fails, the Inventory must be "rolled back."',
        2,
        4,
        ["b3", "c1", "d1", "d2"],
    ),
    (
        7,
        'The "Breaking Change" Challenge (Versioning)\n'
        'Deploy a "Version 1" API. Then, introduce a breaking change (e.g., renaming a field) '
        "and implement URI versioning (/v2/) so that legacy clients continue to function while new clients get the update.",
        2,
        4,
        ["c1", "c2", "c3", "d1", "d2"],
    ),
    (
        8,
        "The Automated Pipeline (CI/CD)\n"
        "Set up a GitHub Action or GitLab CI pipeline that automatically runs integration tests "
        'every time code is pushed, preventing "broken" integrations from reaching production.',
        1,
        2,
        ["c1", "c2", "c3", "d1", "d2"],
    ),
]

ALL_CILOS = ["a1", "a2", "a3", "b1", "b2", "b3", "c1", "c2", "c3", "d1", "d2"]

# (order, name, week_due_int, week_due_label, mark, percentage, cilos)
ASSESSMENTS_DATA = [
    (1, "Homework & Quizzes", 1, "Weekly", Decimal("10.00"), Decimal("10.00"), ALL_CILOS),
    (2, "Group Project", 15, "Week 15", Decimal("10.00"), Decimal("10.00"), ALL_CILOS),
    (3, "Mid-term Exam (theoretical)", 7, "Week 7", Decimal("10.00"), Decimal("10.00"), ["a1", "a2", "b1", "b3"]),
    (
        4,
        "Reports and projects evaluation (practical)",
        14,
        "W2, w4, w5, w7, w9, w11, w13, w14",
        Decimal("20.00"),
        Decimal("20.00"),
        ALL_CILOS,
    ),
    (
        5,
        "Final-term Exam (theoretical)",
        16,
        "Week 16",
        Decimal("50.00"),
        Decimal("50.00"),
        ["a1", "a2", "a3", "b1", "b2", "b3", "c1", "c2", "c3"],
    ),
]

# (order, source_type, resource_type, title, details)
RESOURCES_DATA = [
    (
        1,
        LearningResource.SourcesTypes.ONE,
        "Required Textbook",
        "Enterprise Integration Patterns: Designing, Building, and Deploying Messaging Solutions",
        "Hohpe, G., & Woolf, B. (2003). Addison-Wesley Professional. (Covers Data Exchange, Middleware, Design Patterns)",
    ),
    (
        2,
        LearningResource.SourcesTypes.ONE,
        "Required Textbook",
        "Designing Data-Intensive Applications: The Big Ideas Behind Reliable, Scalable, and Maintainable Systems",
        "Kleppmann, M. (2017). O'Reilly Media. (Covers Systems Fundamentals, Data Exchange, Modern Architecture)",
    ),
    (
        1,
        LearningResource.SourcesTypes.TWO,
        "Recommended Reading",
        "Building Microservices",
        "Newman, S. (2015). O'Reilly Media. (Covers Communication Protocols, Modern Architecture, Security, Versioning)",
    ),
    (
        2,
        LearningResource.SourcesTypes.TWO,
        "Recommended Reading",
        "The Pragmatic Programmer: Your Journey to Mastery (20th Anniversary ed.)",
        "Thomas, D., & Hunt, A. (2019). Addison-Wesley Professional. (Covers General Skills, Version Control, Testing/Practical Skills)",
    ),
    (
        1,
        LearningResource.SourcesTypes.THREE,
        "Electronic Material",
        "Enterprise Integration Patterns (EIP)",
        "https://www.enterpriseintegrationpatterns.com/\n"
        "The companion website to your primary textbook. It provides a visual catalog of integration patterns "
        "(e.g., Content-Based Router, Message Broker) that serves as an essential reference for design projects.",
    ),
    (
        2,
        LearningResource.SourcesTypes.THREE,
        "Electronic Material",
        "Roadmap.sh - API Design",
        "https://roadmap.sh/api-design\n"
        "An interactive, visual guide that maps out every skill needed for modern API development, "
        "including REST vs. SOAP, OAuth2 security, and versioning strategies.",
    ),
    (
        3,
        LearningResource.SourcesTypes.THREE,
        "Electronic Material",
        "REST API Tutorial",
        "https://www.restapitutorial.com/\n"
        "A simplified, beginner-friendly site covering the basics of HTTP methods, status codes, "
        "and the philosophy of RESTful services.",
    ),
]

# (order, title, description)
POLICIES_DATA = [
    (
        1,
        "Class Attendance",
        "- Attendance in all lectures and practical classes are required, except in very emergency circumstances, "
        "such as serious illness or death in the family with providing an acceptable documentation approved by the "
        "university and forwarded by the chairman of the department. Otherwise the absence shall be considered unexcused.\n"
        "- In accordance with the university rules, if the percentage of student's absence exceeds 25 % of the total "
        "lectures or practical classes, the student involved shall be disqualified in the final written and practical "
        "examination of the course and shall be deemed to have failed in the course.",
    ),
    (
        2,
        "Tardy",
        "- Roll will be called in the very beginning of each lecture and practical class. Retardation for more than "
        "three weeks without a reasonable cause, the student involved shall not be allowed to attend the class any longer "
        "and consequently shall be considered to be absent.",
    ),
    (
        3,
        "Exam Attendance/Punctuality",
        "- It is incumbent on student to report at the examination hall for checking in and rolls calling at least "
        "15 minutes before the commencement of examination.\n"
        "- A student is not allowed to submit answer booklet and leave the examination hall only on or after the passage "
        "of the half examination duration.\n"
        "- A student who comes late shall not be admitted to the examination hall, only within the first 30 minutes of "
        "the examination. After this time, the student will be considered to be missed in the examination and shall be "
        "deemed to have failed in the course.\n"
        "- When a student misses the final examination due to a legitimate medical problems or death in the family, an "
        "acceptable documentation approved by the university medical unit for the excused absence must be provided no "
        "later than three weeks and consequently the student shall be disqualified in the examination but with the excused absence.",
    ),
    (
        4,
        "Assignments & Projects",
        "Assignments and reports are to be submitted in hardcopy in due date in the class, unless otherwise that may be "
        "specified by the teacher. Email submissions of assignments are not accepted. Late assignments and reports will "
        "be penalized at least 5 % per day (including weekends and holidays). Depending on the circumstances the penalty "
        "may be higher, for example, if an assignment is received after the solution has been discussed.",
    ),
    (
        5,
        "Cheating",
        "If a student is found cheating in examination (midterm or final or quizzes) (copying from unauthorized materials "
        "and another students' work or allowing other students to copy from his/her own work), the student involved shall "
        "be disqualified in the examination and shall be deemed to have failed in the course and also suspended from "
        "examinations of two more courses.\n"
        "If a student is found engaging in any unauthorized communications (oral, sign, call, etc.), while the examination "
        "is in progress or in possessing of any authorized materials or electronic devices before the distribution of "
        "examination papers, the student involved shall be disqualified in the examination and shall be deemed to have "
        "failed the course.",
    ),
    (
        6,
        "Plagiarism",
        "Plagiarism is the presentation of any material (text, data or figures) from any other source in preparation of "
        "assignments or practical reports without clear and adequate acknowledgement of the source.\n"
        "Plagiarism is also the use or copy of other students' work (with, or without payment) to prepare all or part "
        "of undertaken assignments or practical reports of work submitted for assessment.\n"
        "All types of plagiarism are unacceptable and are considered dishonest practices. If a student is found to have "
        "committed plagiarism, the student involved shall be subjected to the same penalties as in the case of cheating "
        "as already mentioned above.",
    ),
    (
        7,
        "Other policies",
        "Students are expected to be punctual, and, as always, to conduct themselves professionally and courteously: "
        "Using electronic devices or speaking with each other is not allowed, the student involved shall be expelled out "
        "of the class and shall be considered to be absent.",
    ),
]


def _find_strategy(model_cls, program, name_field: str, target_name: str):
    qs = model_cls.objects.all()
    if program is not None:
        prog_qs = qs.filter(academic_program_id=program)
        if prog_qs.exists():
            qs = prog_qs
    clean = target_name.strip().rstrip(".").lower()
    for obj in qs:
        cur = (getattr(obj, name_field, "") or "").strip().rstrip(".").lower()
        if cur == clean:
            return obj
    return None


class Command(BaseCommand):
    help = "تهيئة وإدخال توصيف مقرر البرمجة التكاملية (IT3225) من الملف المرجعي PDF بشكل آمن وقابل لإعادة التشغيل."

    def add_arguments(self, parser):
        parser.add_argument(
            "--academic-year",
            default="2022",
            help="العام الجامعي للوثيقة (الافتراضي: 2022 كما في غلاف ملف PDF).",
        )
        parser.add_argument(
            "--status",
            choices=[ApprovalStatus.DRAFT, ApprovalStatus.APPROVED],
            default=ApprovalStatus.APPROVED,
            help="حالة الوثيقة (draft أو approved؛ الافتراضي: approved).",
        )
        parser.add_argument(
            "--target-student-pct",
            type=float,
            default=70.0,
            help="نسبة الطلاب المستهدفة لتحقيق المخرج (%) — الافتراضي 70.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        course = Course.objects.filter(course_code__iexact=COURSE_CODE).first()
        if not course:
            raise CommandError(
                f"لم يتم العثور على المقرر ({COURSE_CODE}) في academic_structure.Course."
            )

        offering = (
            CourseOffering.objects.filter(course=course)
            .select_related("study_plan__academic_program_id")
            .order_by("-study_plan__is_active", "pk")
            .first()
        )
        program = (
            offering.study_plan.academic_program_id
            if offering
            else (course.domain.academic_program_id if course.domain_id else None)
        )
        study_plan = offering.study_plan if offering else None

        # درجة النجاح المعتمدة للبرنامج (مثلاً BS_IT = 50)
        prog_pass = program.get_effective_passing_grade() if program else None
        target_grade_pct = Decimal(str(prog_pass if prog_pass is not None else 50))
        target_student_pct = Decimal(str(options["target_student_pct"]))

        # ربط المراجع الأكاديمي الفعلي د. عبدالحميد اليدومي إن وُجد في AcademicStaff (دون إنشاء حسابات جديدة)
        reviewer_staff = AcademicStaff.objects.filter(full_name__icontains="اليدومي").first()

        spec_status = options["status"]
        spec, spec_created = CourseSpecification.objects.update_or_create(
            course_id=course,
            version_number=1,
            defaults={
                "academic_year": options["academic_year"],
                "status": spec_status,
                "is_active": True,
                "prepared_by_name": "Dr. Gameil Saad Hamzh",
                "reviewed_by": reviewer_staff,
                "reviewed_by_name": "Dr. Abdulhameed Al-Yadumi",
                "approved_by_bodies": "Department council, Faculty council, University council",
                "language_of_teaching": "English/Arabic",
                "teaching_location": "Main u building",
                "general_description": COURSE_DESCRIPTION,
                "course_aims": "",
            },
        )
        if spec_status == ApprovalStatus.APPROVED:
            CourseSpecification.objects.filter(course_id=course, is_active=True).exclude(
                pk=spec.pk
            ).update(is_active=False, status=ApprovalStatus.ARCHIVED)

        # خرائط PILOs و CurriculumMap و MappingPILOsWithCourse (إرثي)
        pilos_by_code = {
            p.plo_code.upper(): p
            for p in ProgramPILOs.objects.filter(academic_program_id=program)
        } if program else {}
        cmap_by_code = {}
        if study_plan:
            for cm in CurriculumMap.objects.filter(
                study_plan=study_plan, course=course
            ).select_related("pilo"):
                cmap_by_code[cm.pilo.plo_code.upper()] = cm
        legacy_map_by_code = {}
        for lm in MappingPILOsWithCourse.objects.filter(
            courses_linking_id__course_code__iexact=course.course_code,
            learning_outcomes_linking_id__program_specification_id__is_active=True,
        ).select_related("learning_outcomes_linking_id"):
            code = (lm.learning_outcomes_linking_id.plo_code or "").upper()
            if code:
                legacy_map_by_code[code] = lm

        # 1. المواضيع النظرية والمواضيع الفرعية
        topics_by_order: dict[int, TheoreticalTopic] = {}
        for t_order, t_title, n_weeks, c_hours, _cilos, subtopics in TOPICS_DATA:
            topic, _ = TheoreticalTopic.objects.update_or_create(
                course_id=course,
                topic_order=t_order,
                defaults={
                    "course_specification": spec,
                    "topic_units": t_title,
                    "number_of_weeks": n_weeks,
                    "contact_hours": c_hours,
                    "order": t_order,
                },
            )
            topics_by_order[t_order] = topic
            keep_sub_titles = set()
            for s_idx, (s_title, s_text) in enumerate(subtopics, 1):
                keep_sub_titles.add(s_title)
                SubTopic.objects.update_or_create(
                    theoretical_topic_id=topic,
                    sub_title=s_title,
                    defaults={"sub_text": s_text, "order": s_idx},
                )
            SubTopic.objects.filter(theoretical_topic_id=topic).exclude(
                sub_title__in=keep_sub_titles
            ).delete()

        # 2. المهام العملية والمعملية
        tasks_by_order: dict[int, PracticalTask] = {}
        for pt_order, pt_desc, n_weeks, c_hours, pt_cilos in PRACTICAL_TASKS_DATA:
            task, _ = PracticalTask.objects.update_or_create(
                course_id=course,
                task_order=pt_order,
                defaults={
                    "course_specification": spec,
                    "task_description": pt_desc,
                    "number_of_weeks": n_weeks,
                    "contact_hours": c_hours,
                    "cilos": ", ".join(pt_cilos),
                    "order": pt_order,
                },
            )
            tasks_by_order[pt_order] = task

        # 3. أنشطة وأساليب التقييم (100 درجة / 100%)
        assessments_by_name: dict[str, ActivitiesAndAssessmentMethod] = {}
        keep_assessment_ids = []
        for a_order, a_name, w_int, w_label, mark, pct, _a_cilos in ASSESSMENTS_DATA:
            act, _ = ActivitiesAndAssessmentMethod.objects.update_or_create(
                course_id=course,
                assessment_method_name=a_name,
                defaults={
                    "course_specification": spec,
                    "week_due": w_int,
                    "week_due_label": w_label,
                    "mark": mark,
                    "percentage": pct,
                    "order": a_order,
                },
            )
            assessments_by_name[a_name] = act
            keep_assessment_ids.append(act.pk)
        ActivitiesAndAssessmentMethod.objects.filter(
            course_id=course, course_specification=spec
        ).exclude(pk__in=keep_assessment_ids).delete()

        # 4. مخرجات تعلم المقرر (CILOs) + المستويات المستهدفة + استراتيجيات التدريس والتقييم
        cilos_by_code: dict[str, CourseOutcomes] = {}
        ts_cache = {
            dom: [
                s
                for name in names
                if (s := _find_strategy(TeachingStrategy, program, "teaching_strategy_name", name)) is not None
            ]
            for dom, names in TEACHING_STRATEGY_BY_DOMAIN.items()
        }
        as_cache = {
            dom: [
                s
                for name in names
                if (s := _find_strategy(AssessmentStrategy, program, "assessment_strategy_name", name)) is not None
            ]
            for dom, names in ASSESSMENT_STRATEGY_BY_DOMAIN.items()
        }

        for idx, (c_code, dom, pilo_code, c_text) in enumerate(CILOS_DATA, 1):
            pilo_obj = pilos_by_code.get(pilo_code.upper())
            cmap_obj = cmap_by_code.get(pilo_code.upper())
            lmap_obj = legacy_map_by_code.get(pilo_code.upper())
            link_type = (
                CourseOutcomes.LinkType.ADVANCED
                if (cmap_obj and cmap_obj.level == "M/A")
                else CourseOutcomes.LinkType.INTERMEDIATE
            )
            co, _ = CourseOutcomes.objects.update_or_create(
                course_id=course,
                learning_outcome_code=c_code,
                defaults={
                    "course_specification": spec,
                    "pilo": pilo_obj,
                    "curriculum_map_entry": cmap_obj,
                    "mapping_pilos_with_course": lmap_obj,
                    "cilo_domain": dom,
                    "learning_outcome_text": c_text,
                    "link_type": link_type,
                    "order": idx,
                },
            )
            co.teaching_strategy_id.set(ts_cache.get(dom, []))
            co.assessment_strategy_id.set(as_cache.get(dom, []))
            TargetLevel.objects.update_or_create(
                course_outcome_id=co,
                defaults={
                    "student_percentage": target_student_pct,
                    "grade_percentage": target_grade_pct,
                    "order": 1,
                },
            )
            cilos_by_code[c_code] = co

        # ربط المخرجات بالمواضيع النظرية والمهام العملية وأنشطة التقييم
        topics_map: dict[str, list[TheoreticalTopic]] = {c: [] for c in ALL_CILOS}
        for t_order, _t_title, _nw, _ch, t_cilos, _subs in TOPICS_DATA:
            for c_code in t_cilos:
                topics_map[c_code].append(topics_by_order[t_order])

        tasks_map: dict[str, list[PracticalTask]] = {c: [] for c in ALL_CILOS}
        for pt_order, _pt_desc, _nw, _ch, pt_cilos in PRACTICAL_TASKS_DATA:
            for c_code in pt_cilos:
                tasks_map[c_code].append(tasks_by_order[pt_order])

        assess_map: dict[str, list[ActivitiesAndAssessmentMethod]] = {c: [] for c in ALL_CILOS}
        for _ao, a_name, _wi, _wl, _mk, _pc, a_cilos in ASSESSMENTS_DATA:
            for c_code in a_cilos:
                assess_map[c_code].append(assessments_by_name[a_name])

        for c_code, co in cilos_by_code.items():
            co.theoretical_topic_id.set(topics_map[c_code])
            co.practical_task_id.set(tasks_map[c_code])
            co.activities_assessment_id.set(assess_map[c_code])

        # 5. مراجع ومصادر التعلم (7 مصادر)
        keep_res_ids = []
        for r_order, src_type, r_type, r_title, r_details in RESOURCES_DATA:
            res, _ = LearningResource.objects.update_or_create(
                course_id=course,
                source_type=src_type,
                resource_title=r_title,
                defaults={
                    "course_specification": spec,
                    "resource_type": r_type,
                    "resource_details": r_details,
                    "order": r_order,
                },
            )
            keep_res_ids.append(res.pk)
        LearningResource.objects.filter(
            course_id=course, course_specification=spec
        ).exclude(pk__in=keep_res_ids).delete()

        # 6. سياسات المقرر (7 سياسات)
        keep_pol_ids = []
        for p_order, p_title, p_desc in POLICIES_DATA:
            pol, _ = CoursePolicy.objects.update_or_create(
                course_id=course,
                course_policy_title=p_title,
                defaults={
                    "course_specification": spec,
                    "description": p_desc,
                    "order": p_order,
                },
            )
            keep_pol_ids.append(pol.pk)
        CoursePolicy.objects.filter(
            course_id=course, course_specification=spec
        ).exclude(pk__in=keep_pol_ids).delete()

        errors = validate_course_specification(spec)
        if errors:
            raise CommandError("فشل اجتياز بوابات التحقق لتوصيف المقرر: " + " ؛ ".join(errors))

        action_lbl = "أُنشئت" if spec_created else "حُدِّثت"
        self.stdout.write(
            self.style.SUCCESS(
                f"✓ {action_lbl} وثيقة توصيف المقرر {course.course_code} (id={spec.pk}, v{spec.version_number}, status={spec.status})"
            )
        )
        self.stdout.write(
            f"  - CILOs: {len(cilos_by_code)} | Topics: {len(topics_by_order)} | "
            f"Practical Tasks: {len(tasks_by_order)} | Assessments: {len(assessments_by_name)} | "
            f"Resources: {len(keep_res_ids)} | Policies: {len(keep_pol_ids)}"
        )
        self.stdout.write(
            f"  - Teaching Strategies matched: {sum(len(v) for v in ts_cache.values())} links | "
            f"Assessment Strategies matched: {sum(len(v) for v in as_cache.values())} links"
        )
        self.stdout.write(
            self.style.SUCCESS("  - بوابات التحقق (validate_course_specification): 0 أخطاء ✓")
        )
