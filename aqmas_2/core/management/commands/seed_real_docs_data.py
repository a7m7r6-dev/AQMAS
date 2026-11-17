"""
أمر تهيئة وزراعة البيانات الأكاديمية الحقيقية لنظام AQMAS
مستخرجة مباشرة وبالكامل من وثائق الاعتماد المعتمدة في مجلد docs:
1. توصيف تكنولوجيا معلومات- 2025.docx (وثيقة توصيف البرنامج الشاملة)
2. Course Specification - Integrative Programming.pdf (وثيقة توصيف المقرر المرجعي)
3. ملحقات توصيف البرنامج (1 إلى 19)
"""

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.db import transaction
import docx
import os

from app1.models import (
    AcademicUnit,
    AcademicUnitObjective,
    AcademicProgram,
    ProgramObjective,
    ProgramPILOs,
    TeachingStrategy,
    AssessmentStrategy,
    ProgramPolicy,
    GraduateAttribute,
    FacilityRequired,
    ProgramAssessment,
    AcademicLevel,
    StudyPlan,
    Course,
    CourseOffering,
    Domain,
)
from app2.models import (
    ProgramSpecification,
    ReferenceProgram,
    ReferenceObjective,
    LearningOutcomes,
    ObjectivesLinkingMapping,
    LearningOutcomesLinkingMapping,
    GraduateSpecification,
    CoursesLinking,
    MappingPILOsWithCourse,
)
from app3.models import (
    CourseSpecification,
    CourseOutcomes,
    TheoreticalTopic,
    SubTopic,
    PracticalTask,
    ActivitiesAndAssessmentMethod,
    LearningResource,
    CoursePolicy as App3CoursePolicy,
    TargetLevel,
)
from app4.models import (
    AcademicYear,
    AcademicTerm,
    SingleAssessment,
    Question,
    Student,
    QuestionMark,
)
from core.models import AcademicStaff


class Command(BaseCommand):
    help = "تهيئة وزراعة قاعدة البيانات ببيانات حقيقية وشاملة من وثائق مجلد docs"

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("🚀 بدء زراعة البيانات الأكاديمية الحقيقية لنظام AQMAS..."))

        with transaction.atomic():
            # ---------------------------------------------------------
            # 1. إنشاء وتسكين الكوادر الأكاديمية والمستخدمين
            # ---------------------------------------------------------
            User = get_user_model()
            users_data = [
                {
                    "username": "admin",
                    "full_name": "د. مدير النظام الأكاديمي",
                    "email": "admin@aqmas.edu.ye",
                    "role": AcademicStaff.Role.QA_DEAN,
                    "is_superuser": True,
                },
                {
                    "username": "dr_hadi",
                    "full_name": "د. عبدالرحمن الهادي",
                    "email": "a.hadi@univ.edu.ye",
                    "role": AcademicStaff.Role.QA_DEAN,
                    "is_superuser": True,
                },
                {
                    "username": "dr_yadumi",
                    "full_name": "د. عبدالحميد اليدومي",
                    "email": "a.yadumi@univ.edu.ye",
                    "role": AcademicStaff.Role.HEAD_OF_DEPARTMENT,
                    "is_superuser": False,
                },
                {
                    "username": "specifier",
                    "full_name": "م. هشام - موصّف البرنامج الأكاديمي",
                    "email": "specifier@aqmas.edu.ye",
                    "role": AcademicStaff.Role.PROGRAM_SPECIFIER,
                    "is_superuser": False,
                },
                {
                    "username": "prof_gameil",
                    "full_name": "د. جميل سعد حمزة",
                    "email": "gameil.hamzh@univ.edu.ye",
                    "role": AcademicStaff.Role.COURSE_INSTRUCTOR,
                    "is_superuser": False,
                },
                {
                    "username": "qa_officer",
                    "full_name": "أ.د. ضابط الجودة الأكاديمي",
                    "email": "qa.officer@univ.edu.ye",
                    "role": AcademicStaff.Role.QA_OFFICER,
                    "is_superuser": False,
                },
            ]

            staff_dict = {}
            for u_data in users_data:
                user, _ = User.objects.get_or_create(
                    username=u_data["username"],
                    defaults={
                        "email": u_data["email"],
                        "first_name": u_data["full_name"][:30],
                        "is_staff": True,
                        "is_superuser": u_data["is_superuser"],
                    },
                )
                user.set_password("pass1234" if u_data["username"] != "admin" else "admin123")
                user.save()

                staff, _ = AcademicStaff.objects.get_or_create(
                    user=user,
                    defaults={
                        "name": u_data["full_name"],
                        "full_name": u_data["full_name"],
                        "role": u_data["role"],
                        "registration_status": AcademicStaff.RegistrationStatus.APPROVED,
                    },
                )
                staff_dict[u_data["username"]] = staff

            self.stdout.write(self.style.SUCCESS("✓ تم تسكين وتفعيل حسابات الكوادر الأكاديمية."))

            # ---------------------------------------------------------
            # 2. الهيكل التنظيمي الأكاديمي (جامعة -> كلية -> قسم)
            # ---------------------------------------------------------
            univ, _ = AcademicUnit.objects.update_or_create(
                code="YEM_UNIV",
                defaults={
                    "name": "الجامعة اليمنية",
                    "arabic_name": "الجامعة اليمنية",
                    "english_name": "Al-Yemenia University",
                    "vision": "السعي نحو الريادة والتميز في مجال التعليم العالي والبحث العلمي بما يسهم في تحقيق التنمية المستدامة.",
                    "mission": "تقديم تعليم متميز عالي الجودة من خلال تهيئة بيئة محفزة للتعليم والإبداع الفكري وتشجيع ودعم البحث العلمي لتلبية احتياجات سوق العمل المحلي والإقليمي.",
                    "values": "الجودة والتميز، النزاهة والشفافية، العمل بروح الفريق، المسؤولية المجتمعية، والتعلم المستمر.",
                    "unit_type_1": "جامعة",
                    "order": 1,
                },
            )

            univ_objectives = [
                (1, "التميز في تقديم البرامج التعليمية التي تكسب الطلبة المهارات والمعارف لتلبية متطلبات سوق العمل."),
                (2, "تشجيع ودعم البحث العلمي معرفياً وتطبيقياً في مختلف المجالات."),
                (3, "الالتزام بتطبيق أعلى معايير الجودة والسعي نحو نيل الاعتماد الأكاديمي المؤسسي والبرامجي."),
                (4, "توفير البنية التحتية والتقنية اللازمة لدعم العملية التعليمية والأنشطة الطلابية."),
                (5, "تطوير العلاقات والشراكات مع الجامعات والمؤسسات البحثية محلياً وإقليمياً ودولياً."),
                (6, "خدمة المجتمع والإسهام الفاعل في تنميته عبر الاستشارات والبرامج التدريبية."),
            ]
            for num, obj_text in univ_objectives:
                AcademicUnitObjective.objects.update_or_create(
                    academic_unit_id=univ,
                    objective_code=f"UO{num}",
                    defaults={"objective_text": obj_text, "order": num, "name": f"UO{num}"},
                )

            faculty, _ = AcademicUnit.objects.update_or_create(
                code="FAC_ENG_CS",
                defaults={
                    "name": "كلية الهندسة وعلوم الحاسوب",
                    "arabic_name": "كلية الهندسة وعلوم الحاسوب",
                    "english_name": "Faculty of Engineering and Computer Science",
                    "parent_unit_id": univ,
                    "vision": "السعي نحو الريادة والتميز في مجالات الهندسة وعلوم الحاسوب محلياً وإقليمياً.",
                    "mission": "تقديم برامج تعليمية تخصصية عالية الجودة تواكب التطور التكنولوجي الحديث في مجالات الهندسة وعلوم الحاسوب لتأهيل كوادر بشرية منافسة تلبي احتياجات سوق العمل.",
                    "values": "الإبداع الهندسي، الدقة والمهنية، التحسين المستمر، والشراكة المجتمعية.",
                    "unit_type_1": "كلية",
                    "order": 2,
                },
            )

            faculty_objectives = [
                (1, "التميز في تقديم البرامج التعليمية في مجالات الهندسة وعلوم الحاسوب لإكساب الطلبة المعارف والمهارات المنافسة."),
                (2, "تشجيع ودعم البحث العلمي والمشاريع الابتكارية في مجالات التكنولوجيا والهندسة."),
                (3, "توفير بيئة تعليمية وتقنية متطورة ومحفزة تواكب أحدث أساليب التعليم والتعلم."),
                (4, "خدمة المجتمع بتقديم الدراسات والاستشارات والحلول الهندسية والتقنية التخصصية."),
            ]
            for num, obj_text in faculty_objectives:
                AcademicUnitObjective.objects.update_or_create(
                    academic_unit_id=faculty,
                    objective_code=f"FO{num}",
                    defaults={"objective_text": obj_text, "order": num, "name": f"FO{num}"},
                )

            dept, _ = AcademicUnit.objects.update_or_create(
                code="DEPT_IT",
                defaults={
                    "name": "قسم تكنولوجيا المعلومات",
                    "arabic_name": "قسم تكنولوجيا المعلومات",
                    "english_name": "Department of Information Technology",
                    "parent_unit_id": faculty,
                    "vision": "السعي للريادة والتميز في مجال تدريس تكنولوجيا المعلومات محلياً وإقليمياً ودولياً.",
                    "mission": "تقديم برنامج تكنولوجيا معلومات عالي الجودة يواكب التطور التكنولوجي الحديث، وتأهيل كوادر بشرية منافسة تلبي متطلبات سوق العمل.",
                    "values": "التفوق التقني، الابتكار الرقمي، أخلاقيات المهنة، والتطوير المستمر.",
                    "unit_type_1": "قسم",
                    "order": 3,
                },
            )

            dept_objectives = [
                (1, "إعداد خريجين متخصصين في تكنولوجيا المعلومات مؤهلين أكاديمياً ومهنياً وفق معايير الجودة والاعتماد الدولية."),
                (2, "التطوير والتحديث المستمر للخطط والبرامج الأكاديمية لمواكبة التطورات المتسارعة في قطاع الاتصالات وتكنولوجيا المعلومات."),
                (3, "بناء شراكات فاعلة مع القطاعين العام والخاص في مجالات الاستشارات والتدريب والحلول التقنية."),
                (4, "إكساب الطلبة المهارات المتقدمة في البحث العلمي والتعلم الذاتي كركيزة لمواصلة الدراسات العليا والتطوير المهني."),
                (5, "خدمة خريجي الثانوية بالجمهورية اليمنية بتوفير بيئة تعليمية متميزة للحد من التسرب في التعليم العالي."),
            ]
            for num, obj_text in dept_objectives:
                AcademicUnitObjective.objects.update_or_create(
                    academic_unit_id=dept,
                    objective_code=f"DO{num}",
                    defaults={"objective_text": obj_text, "order": num, "name": f"DO{num}"},
                )

            # تسكين الكادر الأكاديمي في القسم
            staff_dict["dr_yadumi"].academic_unit = dept
            staff_dict["dr_yadumi"].save()
            staff_dict["specifier"].academic_unit = dept
            staff_dict["specifier"].save()
            staff_dict["prof_gameil"].academic_unit = dept
            staff_dict["prof_gameil"].save()
            staff_dict["qa_officer"].academic_unit = faculty
            staff_dict["qa_officer"].save()
            staff_dict["dr_hadi"].academic_unit = univ
            staff_dict["dr_hadi"].save()

            self.stdout.write(self.style.SUCCESS("✓ تم إنشاء الجامعة والكلية والقسم ورسائلها وأهدافها المؤسسية."))

            # ---------------------------------------------------------
            # 3. البرنامج الأكاديمي وتوصيفه (برنامج تكنولوجيا المعلومات)
            # ---------------------------------------------------------
            program, _ = AcademicProgram.objects.update_or_create(
                program_code="BS_IT",
                defaults={
                    "name": "برنامج بكالوريوس تكنولوجيا المعلومات",
                    "program_name": "Bachelor of Science in Information Technology",
                    "academic_unit_id": dept,
                    "degree_awarded": "بكالوريوس في تكنولوجيا المعلومات (Bachelor of Science in Information Technology)",
                    "total_credit_hours": 136,
                    "duration_years": 4,
                    "mission": "يسعى البرنامج لتحقيق رسالة القسم بتقديم مقررات متميزة وحديثة وتأهيل كوادر كفؤة ذات مهارات احترافية تسهم في بناء الاقتصاد المعرفي وتطوير المجتمع اليمني والإقليمي.",
                    "order": 1,
                },
            )
            staff_dict["dr_yadumi"].assigned_programs.add(program)
            staff_dict["specifier"].assigned_programs.add(program)

            # أهداف البرنامج (Program Objectives)
            prog_objectives = [
                ("PO1", "تخريج كوادر تمتلك المعارف والمهارات التقنية التخصصية العالية التي تسهم في خدمة المجتمع وسوق العمل."),
                ("PO2", "الإسهام في بناء شراكات بحثية وأكاديمية مع الجامعات المحلية والدولية من خلال الزيارات والأبحاث المشتركة."),
                ("PO3", "توفير بيئة تعليمية محفزة تمكن الطالب من الإبداع والتميز وتولد لديه الدافع لمواصلة التعليم العالي والبحث العلمي."),
                ("PO4", "التطوير والتحسين المستمر للبرنامج ليكون من أفضل برامج تكنولوجيا المعلومات المعتمدة في اليمن وخارجه."),
                ("PO5", "ترسيخ الالتزام بالمسؤوليات الأخلاقية والمهنية والقانونية في ممارسات تكنولوجيا المعلومات والحوسبة."),
            ]
            prog_obj_map = {}
            for code, text in prog_objectives:
                po_obj, _ = ProgramObjective.objects.update_or_create(
                    academic_program_id=program,
                    objective_id=code,
                    defaults={"objective_text": text, "name": code},
                )
                prog_obj_map[code] = po_obj

            # مخرجات التعلم المقصودة للبرنامج (PILOs)
            pilos_data = [
                ("A1", "A", "إظهار المعرفة والفهم العميق للتقنيات والمهارات والمعايير والأدوات الحديثة والضرورية لممارسة الحوسبة."),
                ("A2", "A", "شرح وتفسير المفاهيم التقنية والممارسات الحالية والحلول المتقدمة في مختلف مجالات تكنولوجيا المعلومات."),
                ("B1", "B", "القدرة على تحديد وتحليل احتياجات المستخدمين وأخذها في الحسبان عند اختيار وإنشاء وتقييم وإدارة النظم الحاسوبية."),
                ("B2", "B", "القدرة على تحليل المشكلات وتحديد وتعريف المتطلبات الحوسبية الملائمة لإيجاد حلول تقنية فعالة ومحكمة."),
                ("B3", "B", "القدرة على تقييم البدائل والخيارات المعمارية والبرمجية لاختيار أفضل الحلول التقنية لتلبية الاحتياجات التشغيلية."),
                ("B4", "B", "القدرة على التفكير النقدي والاستدلال المنطقي لمعالجة التحديات المعقدة في البنية التحتية والشبكات وأمن المعلومات."),
                ("C1", "C", "القدرة على تصميم وبناء وتنفيذ وتقييم النظم أو المكونات أو البرامج الحاسوبية لتحقيق الأهداف المحددة والمخرجات المطلوبة."),
                ("C2", "C", "القدرة على الدمج والتكامل الفعال للحلول المبنية على تكنولوجيا المعلومات في بيئة المستخدم باتباع أفضل الممارسات والمعايير."),
                ("C3", "C", "القدرة على إدارة وتأمين قواعد البيانات والشبكات واستخدام أدوات المراقبة والصيانة للأنظمة التقنية."),
                ("D1", "D", "الانخراط في مسار التعلم مدى الحياة للحفاظ على الكفاءة المهنية والالتزام بالمسؤوليات الأخلاقية والقانونية والاجتماعية."),
                ("D2", "D", "التواصل الفعال كتابياً وشفهياً والعمل بكفاءة واحترافية ضمن فرق العمل متعددة التخصصات كعضو أو كقائد فريق."),
            ]
            pilos_map = {}
            for code, ptype, text in pilos_data:
                pilo_obj, _ = ProgramPILOs.objects.update_or_create(
                    academic_program_id=program,
                    plo_code=code,
                    defaults={"pilos_type": ptype, "pilos_text": text, "name": code},
                )
                pilos_map[code] = pilo_obj

            # مواصفات المتخرج (Graduate Attributes)
            grad_attrs = [
                ("GA1", "واسع الاطلاع (Knowledgeable)", "يمتلك معرفة عميقة وشاملة بمبادئ الرياضيات والنظريات والممارسات المرتبطة بتكنولوجيا المعلومات."),
                ("GA2", "حل المشكلات (Problem Solver)", "يمتلك مهارات تحليل المشكلات وتقييم البدائل لاختيار أفضل الحلول للنظم الحاسوبية المعقدة."),
                ("GA3", "تصميم وتطوير الحلول (Design/Development)", "قادر على تصميم وتطوير وتنفيذ حلول حوسبية متكاملة وآمنة بكفاءة عالية."),
                ("GA4", "الكفاءة التقنية (Technical Proficiency)", "إتقان استخدام وتطوير الأدوات والتقنيات البرمجية الحديثة مع فهم محدداتها."),
                ("GA5", "التفكير الإبداعي (Creative Thinker)", "القدرة على التفكير الإبداعي والابتكار في إيجاد حلول تقنية للتحديات غير النمطية."),
                ("GA6", "المسؤولية المهنية والأخلاقية (Professional & Ethical)", "ملتزم بالمعايير الأخلاقية والمهنية والمسؤوليات القانونية والمجتمعية."),
                ("GA7", "التواصل والعمل الجماعي (Communicator & Team Player)", "مهارات اتصال تفاوضية متميزة والقدرة على قيادة وإدارة مشاريع النظم البرمجية."),
            ]
            for code, title, desc in grad_attrs:
                GraduateAttribute.objects.update_or_create(
                    academic_program_id=program,
                    attribute_code=code,
                    defaults={"attribute_name": title, "description": desc, "name": code},
                )

            # استراتيجيات التدريس والتقييم للبرنامج
            teaching_strategies = [
                ("المحاضرات التفاعلية والشرح النظري", "تقديم المفاهيم الأساسية والنظريات ومناقشة الأمثلة التطبيقية مع إشراك الطلبة."),
                ("التطبيقات والمختبرات العملية", "تمكين الطلبة من كتابة الأكواد والبرمجة العملية وبناء النظم في معامل الحاسوب."),
                ("التعلم القائم على المشاريع وحل المشكلات", "تكليف فرق طلابية بتطوير مشاريع حقيقية متكاملة لربط النظرية بالتطبيق."),
                ("العروض التقديمية وحلقات النقاش", "إعداد أوراق عمل وعروض تقديمية لتنمية مهارات التواصل والحوار العلمي."),
            ]
            for sname, sdesc in teaching_strategies:
                TeachingStrategy.objects.update_or_create(
                    academic_program_id=program,
                    teaching_strategy_name=sname,
                    defaults={"teaching_strategy_description": sdesc, "name": sname},
                )

            assessment_strategies = [
                ("الاختبارات التحريرية النصفية والنهائية", "قياس استيعاب المعارف والمفاهيم والقدرات التحليلية للمشكلات."),
                ("الاختبارات العملية المعملية", "تقييم مهارات البرمجة والدمج والتنفيذ العملي في بيئات العمل الحقيقية."),
                ("تقييم مشاريع التخرج والمشاريع الفصلية", "تقييم جودة المنتج البرمجي، العرض التقديمي، والتوثيق البرمجي."),
                ("الواجبات والتكليفات الدورية", "متابعة مستمرة للتحصيل وتنمية مهارات البحث والتعلم الذاتي."),
            ]
            for aname, adesc in assessment_strategies:
                AssessmentStrategy.objects.update_or_create(
                    academic_program_id=program,
                    assessment_strategy_name=aname,
                    defaults={"assessment_strategy_description": adesc, "name": aname},
                )

            # سياسات البرنامج (Program Policies)
            policies = [
                ("سياسة الحضور والغياب", "نسبة الحضور الإلزامية لا تقل عن 75% من إجمالي المحاضرات والتدريبات العملية، والحرمان يصدر لمن يتجاوز 25% غياباً."),
                ("سياسة النزاهة الأكاديمية والسرقة الأدبية", "حظر كامل للغش والسرقة الأدبية، وتطبق العقوبات الصارمة من الإنذار وحتى الفصل وفق اللائحة الموحدة للجامعة."),
                ("سياسة التقارير والتسليم المتأخر", "خصم 10% لكل يوم تأخير في تسليم الواجبات والتكاليف، ولا تقبل المشاريع المتأخرة لأكثر من أسبوع إلا بعذر قهري."),
                ("سياسة الامتحانات التكميلية والأعذار", "لا يعقد امتحان بديل إلا بقرار رسمي من مجلس الكلية بناءً على عذر طبي معتمد ومقدم خلال 48 ساعة."),
            ]
            for ptitle, ptext in policies:
                ProgramPolicy.objects.update_or_create(
                    academic_program_id=program,
                    policy_title=ptitle,
                    defaults={"policy_text": ptext, "name": ptitle},
                )

            # التسهيلات المطلوبة للبرنامج (Facilities)
            facilities = [
                ("معمل البرمجة وتطوير النظم", "معمل البرمجة وتطوير النظم", "معمل حاسوبي متطور مجهز بـ 35 محطة عمل وحزم البرمجة والتطوير وقواعد البيانات."),
                ("معمل الشبكات والأنظمة الموزعة", "معمل الشبكات والأنظمة الموزعة", "معمل مجهز بمحولات وموجهات وسيرفرات لتطبيق تجارب الربط والشبكات."),
                ("القاعات الدراسية الذكية", "القاعات الدراسية الذكية", "قاعات مجهزة بأنظمة العرض التفاعلي الذكية ومنصات الاتصال المرئي."),
                ("المكتبة الإلكترونية ومصادر التعلم", "المكتبة الإلكترونية ومصادر التعلم", "اشتراك مفعل في قواعد البيانات العلمية والكتب المرجعية المتخصصة."),
            ]
            for ftype, fname, fdesc in facilities:
                FacilityRequired.objects.update_or_create(
                    academic_program_id=program,
                    facility_name=fname,
                    defaults={"facility_type": ftype, "name": fname},
                )

            # 23- تقييم البرنامج الأكاديمي (Program Assessment - وفق جدول الوثيقة المعتمدة)
            assessments = [
                ("Dean and Professors", "Questionnaire", "All"),
                ("Representatives of the labor market", "Meetings", "5"),
                ("Graduates", "Questionnaire", "30"),
                ("Last level Students", "Questionnaire", "All"),
                ("Quality Assurance Center at the University and IT Department", "Self - assessment tools + report", "—"),
            ]
            for atype, inst_txt, smp in assessments:
                ProgramAssessment.objects.update_or_create(
                    academic_program_id=program,
                    assessment_type=atype,
                    defaults={
                        "instruments_used": inst_txt,
                        "sample": smp,
                        "name": atype,
                    },
                )

            self.stdout.write(self.style.SUCCESS("✓ تم إنشاء وثيقة برنامج تكنولوجيا المعلومات وأهدافه ومخرجاته وسياساته."))

            # ---------------------------------------------------------
            # 4. المستويات الأكاديمية والخطة الدراسية الكاملة لـ 4 سنوات
            # ---------------------------------------------------------
            levels_map = {}
            for lvl_num in range(1, 5):
                for sem_num in [1, 2]:
                    code = f"L{lvl_num}S{sem_num}"
                    level_obj, _ = AcademicLevel.objects.update_or_create(
                        level_code=code,
                        defaults={
                            "name": f"المستوى {lvl_num} — الفصل {sem_num}",
                            "level_number": lvl_num,
                            "semester_number": sem_num,
                            "academic_year_name": f"السنة {lvl_num}",
                            "semester_name": f"الفصل الدراسي {'الأول' if sem_num == 1 else 'الثاني'}",
                            "total_level_credits": 17,
                            "order": (lvl_num - 1) * 2 + sem_num,
                        },
                    )
                    levels_map[(lvl_num, sem_num)] = level_obj

            study_plan, _ = StudyPlan.objects.update_or_create(
                academic_program_id=program,
                study_name="الخطة الدراسية المعتمدة لبرنامج تكنولوجيا المعلومات (136 ساعة معتمدة)",
                defaults={
                    "start_year": 2024,
                    "total_credit_hours": 136,
                    "course_hours": 136,
                    "is_active": True,
                    "name": "خطة تكنولوجيا المعلومات 2024/2025",
                },
            )

            # استيراد المقررات الدراسية الـ 46 من جداول الخطة المرفقة
            courses_raw = [
                # Level 1 - Sem 1
                (1, 1, "EN1101", "English Language 1", "لغة انجليزية 1", 2, 2, 0, 0, "", "متطلب جامعة"),
                (1, 1, "MAT1101", "Mathematics 1", "رياضيات 1", 3, 2, 2, 0, "", "متطلب كلية"),
                (1, 1, "AR1101", "Arabic Language 1", "لغة عربية 1", 2, 2, 0, 0, "", "متطلب جامعة"),
                (1, 1, "IT1101", "Computer Skills", "مهارات الحاسوب", 2, 1, 0, 2, "", "متطلب جامعة"),
                (1, 1, "MAN1111", "Principles of Management", "مبادئ إدارة", 3, 3, 0, 0, "", "متطلب كلية"),
                (1, 1, "IT1111", "Introduction to Information Technology", "مقدمة في تكنولوجيا المعلومات", 3, 2, 0, 2, "", "متطلب برنامج"),
                (1, 1, "IT1121", "Programming Fundamentals", "أساسيات البرمجة", 3, 2, 0, 2, "", "متطلب برنامج"),

                # Level 1 - Sem 2
                (1, 2, "EN1201", "English Language 2", "لغة انجليزية 2", 2, 2, 0, 0, "EN1101", "متطلب جامعة"),
                (1, 2, "MAT1202", "Mathematics 2", "رياضيات 2", 3, 2, 2, 0, "MAT1101", "متطلب كلية"),
                (1, 2, "AR1201", "Arabic Language 2", "لغة عربية 2", 2, 2, 0, 0, "AR1101", "متطلب جامعة"),
                (1, 2, "IT1271", "Electronics & Circuits Theory", "إلكترونيات ونظرية الدوائر", 3, 2, 0, 2, "MAT1101", "متطلب كلية"),
                (1, 2, "IT1222", "Structured Programming", "برمجة مهيكلة", 3, 2, 0, 2, "IT1121", "متطلب برنامج"),
                (1, 2, "IT1241", "Web Design and Development", "تصميم وتطوير مواقع الويب", 3, 2, 0, 2, "IT1101", "متطلب برنامج"),

                # Level 2 - Sem 1
                (2, 1, "IS2101", "Islamic Culture", "ثقافة إسلامية", 2, 2, 0, 0, "", "متطلب جامعة"),
                (2, 1, "MAT2113", "Discrete Mathematics", "رياضيات متقطعة", 3, 2, 2, 0, "MAT1202", "متطلب كلية"),
                (2, 1, "IT2171", "Logic Design and Computer Architecture", "التصميم المنطقي وبنية الحاسوب", 3, 2, 0, 2, "IT1271", "متطلب كلية"),
                (2, 1, "IT2131", "Database Concepts", "مفاهيم قواعد البيانات", 3, 2, 0, 2, "IT1222", "متطلب برنامج"),
                (2, 1, "IT2123", "Data Structures and Algorithms", "تراكيب البيانات والخوارزميات", 3, 2, 0, 2, "IT1222", "متطلب برنامج"),
                (2, 1, "IT2122", "Object Oriented Programming 1", "برمجة كائنية التوجه 1", 3, 2, 0, 2, "IT1222", "متطلب برنامج"),

                # Level 2 - Sem 2
                (2, 2, "MAT2214", "Probability and Statistics", "الإحصاء والاحتمالات", 3, 2, 2, 0, "MAT1101", "متطلب كلية"),
                (2, 2, "IT2223", "Object Oriented Programming 2", "برمجة كائنية التوجه 2", 3, 2, 0, 2, "IT2122", "متطلب برنامج"),
                (2, 2, "IT2272", "Computer Networks 1", "شبكات الحاسوب 1", 3, 2, 0, 2, "IT2171", "متطلب برنامج"),
                (2, 2, "IT2251", "System Analysis and Design", "تحليل وتصميم النظم", 3, 2, 0, 2, "IT2131", "متطلب برنامج"),
                (2, 2, "IT2232", "Advanced Database Systems", "نظم قواعد بيانات متقدمة", 3, 2, 0, 2, "IT2131", "متطلب برنامج"),
                (2, 2, "IT2242", "Web Programming", "برمجة الويب", 3, 2, 0, 2, "IT1241", "متطلب برنامج"),

                # Level 3 - Sem 1
                (3, 1, "IT3133", "Database Administration", "إدارة قواعد البيانات", 3, 2, 0, 2, "IT2232", "متطلب برنامج"),
                (3, 1, "IT3173", "Operating Systems", "نظم التشغيل", 3, 2, 0, 2, "IT2171", "متطلب برنامج"),
                (3, 1, "IT3161", "Information Security Fundamentals", "أساسيات أمن المعلومات", 3, 2, 0, 2, "IT2272", "متطلب برنامج"),
                (3, 1, "IT3152", "Human Computer Interaction", "التفاعل بين الإنسان والحاسوب", 3, 2, 0, 2, "IT2251", "متطلب برنامج"),
                (3, 1, "IT3143", "Advanced Web Technologies", "تقنيات الويب المتقدمة", 3, 2, 0, 2, "IT2242", "متطلب برنامج"),
                (3, 1, "RES3101", "Scientific Research Methodology", "مناهج البحث العلمي", 2, 2, 0, 0, "MAT2214", "متطلب كلية"),

                # Level 3 - Sem 2 (يحتوي المقرر البؤري: البرمجة التكاملية IT3225)
                (3, 2, "IT3253", "Software Engineering", "هندسة برمجيات", 3, 2, 0, 2, "IT2251", "متطلب برنامج"),
                (3, 2, "IT3272", "Computer Networks 2", "شبكات الحاسوب 2", 3, 2, 0, 2, "IT2272", "متطلب برنامج"),
                (3, 2, "IT3225", "Integrative Programming", "البرمجة التكاملية", 3, 2, 0, 2, "IT2223", "متطلب برنامج"),
                (3, 2, "IT3228", "Mobile Application Programming", "برمجة تطبيقات الموبايل", 3, 2, 0, 2, "IT2223", "متطلب برنامج"),
                (3, 2, "IT3237", "Artificial Intelligence", "الذكاء الاصطناعي", 3, 2, 0, 2, "IT2123", "متطلب برنامج"),
                (3, 2, "IT3282", "Field Training", "التدريب الميداني", 3, 0, 0, 6, "90 Cr. Hrs.", "متطلب برنامج"),

                # Level 4 - Sem 1
                (4, 1, "IT4162", "Network and Information Security", "أمن الشبكات والمعلومات", 3, 2, 0, 2, "IT3161", "متطلب برنامج"),
                (4, 1, "IT4181", "IT Project Management", "إدارة مشاريع تكنولوجيا المعلومات", 3, 2, 0, 2, "IT3253", "متطلب برنامج"),
                (4, 1, "IT4191", "Graduation Project 1", "مشروع التخرج 1", 3, 1, 0, 4, "100 Cr. Hrs.", "متطلب برنامج"),
                (4, 1, "IT4101", "Cloud Computing", "الحوسبة السحابية", 3, 2, 0, 2, "IT3272", "متطلب برنامج"),
                # المقررات الاختيارية - المجموعة 1 (يختار الطالب مقرراً واحداً من 3):
                (4, 1, "IT41E1", "Big Data Analytics", "تحليل البيانات الضخمة", 3, 2, 0, 2, "IT3133", "متطلب اختياري (1)"),
                (4, 1, "IT41E2", "Machine Learning Applications", "تطبيقات تعلم الآلة والذكاء الاصطناعي", 3, 2, 0, 2, "IT2123", "متطلب اختياري (1)"),
                (4, 1, "IT41E3", "Information Security & Penetration Testing", "أمن واختبار اختراق النظم", 3, 2, 0, 2, "IT3161", "متطلب اختياري (1)"),

                # Level 4 - Sem 2
                (4, 2, "IT4292", "Graduation Project 2", "مشروع التخرج 2", 3, 0, 0, 6, "IT4191", "متطلب برنامج"),
                (4, 2, "IT4263", "Information Ethics and Cyber Law", "أخلاقيات وتشريعات تكنولوجيا المعلومات", 2, 2, 0, 0, "IT3161", "متطلب كلية"),
                (4, 2, "IT4274", "Distributed and Grid Computing", "الحوسبة الموزعة والشبكية", 3, 2, 0, 2, "IT3225", "متطلب برنامج"),
                # المقررات الاختيارية - المجموعة 2 (يختار الطالب مقرراً واحداً من 3):
                (4, 2, "IT42E4", "Internet of Things (IoT)", "إنترنت الأشياء والأنظمة المدمجة", 3, 2, 0, 2, "IT3272", "متطلب اختياري (2)"),
                (4, 2, "IT42E5", "Cloud Architecture & DevOps", "حوسبة السحاب وهندسة DevOps", 3, 2, 0, 2, "IT3225", "متطلب اختياري (2)"),
                (4, 2, "IT42E6", "Mobile Application Development", "برمجة وتطوير تطبيقات الهواتف الذكية المتقدمة", 3, 2, 0, 2, "IT3228", "متطلب اختياري (2)"),
            ]

            # إنشاء مجالات المحتوى العلمي للبرنامج (Domains - من 0 إلى 9 كحد أقصى والترتيب من 1 إلى 10)
            domains_data = [
                ("0", "البرمجة وهندسة البرمجيات", 28, 1),
                ("1", "الشبكات والاتصالات ونظم التشغيل", 20, 2),
                ("2", "قواعد البيانات وإدارة المعلومات", 18, 3),
                ("3", "أمن المعلومات والأمن السيبراني", 12, 4),
                ("4", "الرياضيات والعلوم الأساسية", 12, 5),
                ("5", "المتطلبات الجامعية واللغوية والإدارية", 10, 6),
            ]
            domains_map = {}
            for t_code, d_name, w_pct, d_order in domains_data:
                d_obj, _ = Domain.objects.update_or_create(
                    academic_program_id=program,
                    theme_code=t_code,
                    defaults={
                        "domain_name": d_name,
                        "order": d_order,
                        "name": d_name,
                    },
                )
                domains_map[t_code] = d_obj

            # توفير المفاتيح النصية القديمة للتوافق مع تسكين المقررات
            domains_map["DOM_PROG"] = domains_map["0"]
            domains_map["DOM_NET"] = domains_map["1"]
            domains_map["DOM_DATA"] = domains_map["2"]
            domains_map["DOM_SEC"] = domains_map["3"]
            domains_map["DOM_MATH"] = domains_map["4"]
            domains_map["DOM_GEN"] = domains_map["5"]

            # تحديث أي رموز مقررات قديمة لتجنب تكرار UNIQUE constraint
            Course.objects.filter(course_code="EN1151").update(course_code="EN1101")
            Course.objects.filter(course_code="MA3131").update(course_code="MAT1101", course_name="Mathematics 1")
            Course.objects.filter(course_code="IT42E2").update(course_code="IT42E4", course_name="Internet of Things (IoT)")

            courses_map = {}
            # مرحلة أولى: إنشاء المقررات بدون ربط المتطلب المسبق الذاتي
            for lvl, sem, code, name_en, name_ar, cr, lec, tut, prc, prereq, ctype in courses_raw:
                # تحديد مجال المحتوى العلمي للمقرر
                if code.startswith(("EN", "AR", "IS", "MAN", "RES")):
                    target_dom = domains_map["DOM_GEN"]
                elif code.startswith("MAT"):
                    target_dom = domains_map["DOM_MATH"]
                elif code in ["IT2131", "IT2232", "IT3133", "IT41E1", "IT41E2"]:
                    target_dom = domains_map["DOM_DATA"]
                elif code in ["IT1271", "IT2171", "IT2272", "IT3173", "IT3272", "IT4101", "IT4274", "IT42E4", "IT42E5"]:
                    target_dom = domains_map["DOM_NET"]
                elif code in ["IT3161", "IT4162", "IT4263", "IT41E3"]:
                    target_dom = domains_map["DOM_SEC"]
                else:
                    target_dom = domains_map["DOM_PROG"]

                ord_num = int(code[-1]) if code[-1].isdigit() else 1
                is_elec = "اختياري" in ctype
                elec_grp = 1 if (is_elec and (sem == 1 or "41E" in code)) else (2 if is_elec else None)

                course_obj, _ = Course.objects.update_or_create(
                    course_code=code,
                    defaults={
                        "name": f"{code} - {name_ar}",
                        "course_name": name_en,
                        "arabic_name": name_ar,
                        "english_name": name_en,
                        "credit_hours": cr,
                        "lecture_hours": lec,
                        "tutorial_hours": tut,
                        "practical_hours": prc,
                        "lab_hours": prc,
                        "pre_request": None,
                        "course_type_1": ctype,
                        "is_elective": is_elec,
                        "elective_group": elec_grp,
                        "level_number": lvl,
                        "semester_number": sem,
                        "domain": target_dom,
                        "order_in_domain": ord_num,
                        "passing_score": 50,
                        "prepared_by": "د. عبدالحميد اليدومي" if code != "IT3225" else "د. جميل سعد حمزة",
                        "approved_by": "مجلس قسم تكنولوجيا المعلومات",
                        "description": f"مقرر {name_ar} ({name_en}) يهدف إلى إكساب الطلبة المفاهيم والمعارف التطبيقية والمهنية المتقدمة وفق معايير الاعتماد الأكاديمي.",
                    },
                )
                courses_map[code] = course_obj

                # تسكين المقرر في الخطة والمستوى والمجال
                level_obj = levels_map[(lvl, sem)]
                CourseOffering.objects.update_or_create(
                    course=course_obj,
                    study_plan=study_plan,
                    academic_level=level_obj,
                    defaults={
                        "domain": target_dom,
                        "semester_number": sem,
                        "name": f"{code} ({level_obj.name})",
                    },
                )

            # مرحلة ثانية: ربط المتطلبات المسبقة للمقررات
            for lvl, sem, code, name_en, name_ar, cr, lec, tut, prc, prereq, ctype in courses_raw:
                if prereq and prereq in courses_map:
                    c_obj = courses_map[code]
                    c_obj.pre_request = courses_map[prereq]
                    c_obj.save(update_fields=["pre_request"])

            # خارطة المنهاج (Curriculum Map) - ربط المقررات بمخرجات التعلم PILOs
            curriculum_mappings = [
                # مقرر البرمجة التكاملية IT3225 (البؤري)
                ("IT3225", "A1", 3), ("IT3225", "B1", 3), ("IT3225", "B2", 3), ("IT3225", "B3", 3), ("IT3225", "C1", 3), ("IT3225", "C2", 3), ("IT3225", "D1", 2),
                # مقررات داعمة رئيسية
                ("IT1121", "A1", 2), ("IT1121", "C1", 2),
                ("IT1222", "A1", 2), ("IT1222", "B1", 2), ("IT1222", "C1", 3),
                ("IT2122", "A1", 3), ("IT2122", "B2", 2), ("IT2122", "C1", 3),
                ("IT2223", "A1", 3), ("IT2223", "B2", 3), ("IT2223", "C1", 3), ("IT2223", "C2", 2),
                ("IT2131", "A2", 3), ("IT2131", "C1", 2),
                ("IT2232", "A2", 3), ("IT2232", "B1", 3), ("IT2232", "C3", 3),
                ("IT3133", "A2", 3), ("IT3133", "C3", 3),
                ("IT2272", "A1", 3), ("IT2272", "B4", 2), ("IT2272", "C3", 2),
                ("IT3272", "A2", 3), ("IT3272", "B4", 3), ("IT3272", "C2", 3),
                ("IT3161", "A1", 3), ("IT3161", "B4", 3), ("IT3161", "D1", 3),
                ("IT3253", "A2", 3), ("IT3253", "B1", 3), ("IT3253", "C1", 3), ("IT3253", "D2", 3),
                ("IT4191", "B1", 3), ("IT4191", "B2", 3), ("IT4191", "B3", 3), ("IT4191", "C1", 3), ("IT4191", "D1", 3), ("IT4191", "D2", 3),
                ("IT4292", "B1", 3), ("IT4292", "B2", 3), ("IT4292", "B3", 3), ("IT4292", "C1", 3), ("IT4292", "C2", 3), ("IT4292", "D1", 3), ("IT4292", "D2", 3),
            ]
            cov_enum_map = {
                1: MappingPILOsWithCourse.Level.INTRODUCTORY,
                2: MappingPILOsWithCourse.Level.INTERMEDIATE,
                3: MappingPILOsWithCourse.Level.ADVANCED,
            }
            for c_code, p_code, cov in curriculum_mappings:
                if c_code in courses_map and p_code in pilos_map:
                    MappingPILOsWithCourse.objects.update_or_create(
                        course=courses_map[c_code],
                        pilo=pilos_map[p_code],
                        defaults={"level": cov_enum_map.get(cov, MappingPILOsWithCourse.Level.INTRODUCTORY), "name": f"{c_code}->{p_code}"},
                    )

            self.stdout.write(self.style.SUCCESS("✓ تم إنشاء الخطة الدراسية الكاملة (46 مقرراً) وخارطة المنهاج الأكاديمي."))

            # ---------------------------------------------------------
            # 5. وثيقة توصيف البرنامج والموائمات والمرجعيات الملحقة (app2)
            # ---------------------------------------------------------
            prog_spec, _ = ProgramSpecification.objects.update_or_create(
                academic_program_id=program,
                version_number=1,
                defaults={
                    "name": "وثيقة توصيف برنامج تكنولوجيا المعلومات 2024/2025",
                    "academic_year": "2024/2025",
                    "status": "APPROVED",
                    "is_active": True,
                    "degree_type": "بكالوريوس (Bachelor of Science)",
                    "program_type": "مستقل (Independent)",
                    "study_system": "فصلي (Semesters)",
                    "responsible_unit": "كلية الهندسة وعلوم الحاسوب - قسم تكنولوجيا المعلومات",
                    "duration_semesters": 8,
                    "beginning_of_study_year": "2019-09-01",
                    "last_approval_date": "2024-09-15",
                    "language_of_instruction": "الإنجليزية والعربية (English & Arabic)",
                    "attendance_system": "انتظام كلي إلزامي (Compulsory Attendance)",
                    "place_implementation": "الحرم الجامعي الرئيسي - صنعاء",
                    "admission_qualifications": "شهادة الثانوية العامة - القسم العلمي بمعدل قبول لا يقل عن 70% واجتياز اختبارات المفاضلة والمقابلة الشخصية.",
                    "graduation_requirements": "إتمام واجتياز 136 ساعة معتمدة بنجاح بمعدل تراكمي عام لا يقل عن 2.0 من 4.0 وإنجاز مشروع تخرج معتمد بنجاح.",
                    "training_assessment": "التدريب الميداني المعتمد (IT3282) بواقع 120 ساعة تدريبية موثقة في مؤسسة تقنية معتمدة وتقديم تقرير تدريب وعرض مناقشة أمام لجنة التقييم.",
                    "prepared_by": "د. عبدالرحمن الهادي و د. عبدالحميد اليدومي",
                    "mission": program.mission,
                    "introduction": "يعد برنامج تكنولوجيا المعلومات من البرامج النوعية التي صممت بعناية لتلبية الطلب المتزايد على المتخصصين في مجالات تطوير البرمجيات، النظم الموزعة، أمن الشبكات، وإدارة البنى التحتية للمعلومات وفق أحدث المعايير الوطنية NARS والمعايير العالمية ACM/IEEE.",
                    "promising_jobs": "مهندس ومطور برمجيات متكاملة، مسؤول قواعد بيانات ونظم، مهندس أمن سيبراني وشبكات، محلل نظم حوسبية، مطور تطبيقات ويب وموبايل، وأخصائي حوسبة سحابية.",
                },
            )

            # البرامج المرجعية المماثلة (Reference Programs)
            ref_programs_data = [
                ("جامعة الملك فهد للبترول والمعادن (KFUPM)", "كلية علوم وهندسة الحاسب الآلي", "قسم نظم المعلومات", "المملكة العربية السعودية", "ABET / NCAAA", "https://kfupm.edu.sa", "برنامج مرجعي إقليمي رائد"),
                ("جامعة القاهرة", "كلية الحاسبات والذكاء الاصطناعي", "قسم تكنولوجيا المعلومات", "جمهورية مصر العربية", "الهيئة القومية لضمان الجودة NAQAAE", "https://fci.cu.edu.eg", "برنامج مرجعي عربي"),
                ("جامعة مالايا (University of Malaya - UM)", "Faculty of Computer Science & IT", "Department of Information Technology", "ماليزيا (Malaysia)", "MQA", "https://um.edu.my", "برنامج مرجعي دولي مرموق"),
                ("معايير ACM / IEEE الدولية لعلوم تكنولوجيا المعلومات", "Association for Computing Machinery", "Curriculum Guidelines IT2017/IT2024", "الولايات المتحدة الأمريكية", "ACM/IEEE", "https://acm.org", "مرجعية معيارية دولية"),
                ("المعايير الأكاديمية المرجعية الوطنية (NARS-IT)", "مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي (CAQA)", "قطاع المعايير الوطنية", "الجمهورية اليمنية", "CAQA Yemen", "https://caqa.edu.ye", "المعيار الوطني الإلزامي"),
            ]
            for u_name, fac, dpt, cntry, acc, url, rtype in ref_programs_data:
                ReferenceProgram.objects.update_or_create(
                    program_specification_id=prog_spec,
                    university_name=u_name,
                    defaults={
                        "faculty": fac,
                        "department": dpt,
                        "country": cntry,
                        "program_accrediting_body": acc,
                        "url": url,
                        "reference_type": rtype,
                        "degree_type": "Bachelor of Science in IT",
                        "name": f"{u_name}",
                    },
                )

            # مواءمة الأهداف والمخرجات في app2
            for p_code, p_obj in pilos_map.items():
                LearningOutcomesLinkingMapping.objects.update_or_create(
                    program_specification_id=prog_spec,
                    plo_code=p_code,
                    defaults={
                        "pilos_type": p_obj.pilos_type,
                        "final_version": p_obj.pilos_text,
                        "name": f"Mapping_{p_code}",
                    },
                )

            for num, obj_tuple in enumerate(prog_objectives, start=1):
                code, text = obj_tuple
                ObjectivesLinkingMapping.objects.update_or_create(
                    program_specification_id=prog_spec,
                    objective_code=code,
                    defaults={"final_objective_version": text, "name": f"ObjMapping_{code}"},
                )

            for code, title, desc in grad_attrs:
                GraduateSpecification.objects.update_or_create(
                    program_specification_id=prog_spec,
                    title=f"{code} - {title}",
                    defaults={"description": desc, "name": code},
                )

            self.stdout.write(self.style.SUCCESS("✓ تم إنشاء وثيقة توصيف البرنامج وموائمات الملحقات الـ 19 (app2)."))

            # ---------------------------------------------------------
            # 6. توصيف مقرر البرمجة التكاملية (IT3225) التخصصي العميق (app3)
            # ---------------------------------------------------------
            course_it3225 = courses_map["IT3225"]
            staff_gameil = staff_dict["prof_gameil"]
            staff_gameil.assigned_courses.add(course_it3225)

            course_spec, _ = CourseSpecification.objects.update_or_create(
                course_id=course_it3225,
                version_number=1,
                defaults={
                    "academic_year": "2024/2025",
                    "instructor": staff_gameil,
                    "status": "APPROVED",
                    "is_active": True,
                    "office_hours": "الأحد والثلاثاء: 10:00 ص - 12:00 م (مكتب رقم 312)",
                    "course_aims": "يهدف هذا المقرر إلى إكساب الطالب المعارف والمفاهيم والمهارات والتقنيات اللازمة لبناء وتكامل النظم والبرمجيات غير المتجانسة، وفهم بنية الخدمات الشبكية (Web Services) وبروتوكولات تبادل البيانات الحديثة (REST, JSON, XML, SOAP) وبناء واجهات التطبيقات البرمجية APIs وربط التطبيقات بقواعد البيانات والأنظمة الخارجية بكفاءة وأمان عاليين.",
                    "general_description": "يتناول هذا المقرر المفاهيم المتقدمة للبرمجة التكاملية للأنظمة والبرمجيات. يشمل معمارية البرمجيات الموزعة، الاتصال الشبكي عبر المقابس (Sockets)، لغات وهياكل تبادل البيانات المعيارية XML و JSON، خدمات الويب والواجهات البرمجية RESTful APIs، معمارية الخدمات المصغرة (Microservices)، حافلة خدمات المؤسسة (ESB)، آليات الأمان والمصادقة في البيئات المتكاملة (OAuth2, JWT)، ودمج الحلول البرمجية وتكاملها مع المنصات والأنظمة المختلفة.",
                    "name": "توصيف مقرر البرمجة التكاملية IT3225",
                },
            )

            # مخرجات تعلم المقرر CILOs
            cilos_data = [
                ("A1", "A", "إظهار الفهم للمفاهيم الأساسية للبرمجة التكاملية، معمارية الأنظمة الموزعة، وتقنيات خدمات الويب وتبادل البيانات المعيارية.", "A1"),
                ("B1", "B", "تحليل متطلبات تكامل الأنظمة الحوسبية غير المتجانسة واختيار المعمارية والبروتوكولات البرمجية الملائمة لكل تطبيق.", "B1"),
                ("B2", "B", "حل مشكلات التشغيل البيني (Interoperability) وتصميم واجهات برمجية آمنة ومحكمة للتبادل اللحظي للبيانات.", "B2"),
                ("C1", "C", "تصميم وتطوير خدمات ويب وواجهات برمجية (RESTful APIs) كاملة باستخدام بيئات وأطر العمل البرمجية الحديثة.", "C1"),
                ("C2", "C", "بناء وتنفيذ حلول برمجية متكاملة تدمج قواعد البيانات وتطبيقات سطح المكتب والويب والموبايل والخدمات السحابية.", "C2"),
                ("D1", "D", "العمل بفاعلية واحترافية ضمن فريق برمجي لإنجاز مشروع تكاملي مع توثيق واجهات التطبيقات وعرض الحلول التقنية.", "D1"),
            ]
            cilo_objs = {}
            for c_code, domain, c_text, p_ref in cilos_data:
                p_obj = pilos_map.get(p_ref)
                cmap_obj = MappingPILOsWithCourse.objects.filter(course=course_it3225, pilo=p_obj).first()
                c_out, _ = CourseOutcomes.objects.update_or_create(
                    course_specification=course_spec,
                    learning_outcome_code=c_code,
                    defaults={
                        "course_id": course_it3225,
                        "cilo_domain": domain,
                        "learning_outcome_text": c_text,
                        "link_type": p_ref,
                        "pilo": p_obj,
                        "mapping_pilos_with_course": cmap_obj,
                        "name": f"CILO_{c_code}",
                    },
                )
                cilo_objs[c_code] = c_out

            # الموضوعات النظرية الأسبوعية (14 أسبوعاً)
            theory_topics = [
                (1, "مقدمة في البرمجة التكاملية والأنظمة الموزعة وتحديات التشغيل البيني (Interoperability)", 1, 2),
                (2, "الاتصال الشبكي عبر المقابس والبروتوكولات الأساسية (Sockets, TCP/UDP Programming)", 1, 2),
                (3, "تمثيل وهيكلة البيانات المعيارية: XML، مخططات XSD، وتقنيات التحليل Parsing (DOM & SAX)", 1, 2),
                (4, "تبادل البيانات الحديث باستخدام JSON، بنية الكائنات والتحويل التسلسلي (Serialization & Deserialization)", 1, 2),
                (5, "مفاهيم خدمات الويب ومعمارية الخدمات الموجهة (Service-Oriented Architecture - SOA)", 1, 2),
                (6, "خدمات الويب عبر بروتوكول SOAP: بنية رسائل SOAP، ملفات WSDL، والتطبيق العملي", 1, 2),
                (7, "واجهات برمجة التطبيقات المبنية على REST: المبادئ، العمليات HTTP Verbs، وتصميم المسارات URIs", 1, 2),
                (8, "الامتحان النصفي الفصلي (Midterm Examination) ومراجعة مشاريع الدمج النصفية", 1, 2),
                (9, "أمان واجهات التطبيقات: آليات التحقق والمصادقة (API Keys, Basic Auth, OAuth 2.0, JWT)", 1, 2),
                (10, "تكامل قواعد البيانات والخدمات الخلفية باستخدام أطر ORM والاتصال غير المتزامن", 1, 2),
                (11, "حافلة خدمات المؤسسة (ESB) وتوجيه وتحويل الرسائل (Message Routing and Transformation)", 1, 2),
                (12, "طوابير الرسائل غير المتزامنة والاتصال عبر الوسائط (Message Queues, RabbitMQ / Kafka concepts)", 1, 2),
                (13, "مقدمة في الخدمات المصغرة (Microservices Architecture) والحاويات ودمج الخدمات السحابية", 1, 2),
                (14, "مناقشة مشاريع التكامل النهائية للفرق الطلابية والمراجعة الشاملة لمقرر البرمجة التكاملية", 1, 2),
            ]
            for order, unit, weeks, hours in theory_topics:
                TheoreticalTopic.objects.update_or_create(
                    course_specification=course_spec,
                    topic_order=order,
                    defaults={
                        "course_id": course_it3225,
                        "topic_units": unit,
                        "number_of_weeks": weeks,
                        "contact_hours": hours,
                        "name": f"Topic_{order}",
                    },
                )

            # المهام المعملية والتطبيقية (14 مهمة عملية)
            practical_tasks = [
                (1, "تهيئة بيئة التطوير (IDE, Postman, Web Server, Git) واختبار أدوات التطوير", 1, 2, "A1"),
                (2, "بناء تطبيق اتصال عميل-خادم باستخدام مقابس الشبكة Sockets بلغة البرمجة", 1, 2, "C1"),
                (3, "إنشاء ومعالجة ملفات XML والتحقق منها باستخدام مخططات XSD وتطبيق التحليل", 1, 2, "C1"),
                (4, "معالجة وتحويل هياكل بيانات JSON وبناء نماذج البيانات في التطبيقات البرمجية", 1, 2, "C1"),
                (5, "بناء خدمة ويب SOAP متكاملة واختبار استدعاء الوظائف البرمجية عن بعد", 1, 2, "C1, C2"),
                (6, "استهلاك خدمة ويب SOAP خارجية ومعالجة النتائج والاستثناءات في الواجهة", 1, 2, "B2, C2"),
                (7, "تصميم وبناء أول واجهة برمجية RESTful API تدعم عمليات CRUD الأساسية", 1, 2, "C1"),
                (8, "تطبيق الامتحان العملي النصفي واختبار استدعاءات RESTful بواسطة Postman", 1, 2, "B1, C1"),
                (9, "تطبيق آليات المصادقة وتوليد واستخدام رموز التحقق الأمنية JWT في واجهات API", 1, 2, "B2, C2"),
                (10, "ربط واجهة RESTful API بقاعدة بيانات علائقية وتطبيق عمليات التصفية والفرز", 1, 2, "C1, C2"),
                (11, "بناء تطبيق عميل تفاعلي (Frontend) يستهلك واجهات RESTful API ويعرض البيانات لحظياً", 1, 2, "C2"),
                (12, "تطبيق تبادل الرسائل والاتصال غير المتزامن باستخدام طابور الرسائل Message Queue", 1, 2, "B2, C2"),
                (13, "نشر الخدمات البرمجية المتكاملة وتجهيز وثائق الواجهات التفاعلية عبر Swagger/OpenAPI", 1, 2, "C1, D1"),
                (14, "تسليم المشروع البرمجي التكاملي ومناقشة الاختبارات والتطبيق العملي النهائي", 1, 2, "C2, D1"),
            ]
            for order, desc, weeks, hours, cilos in practical_tasks:
                PracticalTask.objects.update_or_create(
                    course_specification=course_spec,
                    task_order=order,
                    defaults={
                        "course_id": course_it3225,
                        "task_description": desc,
                        "number_of_weeks": weeks,
                        "contact_hours": hours,
                        "cilos": cilos,
                        "name": f"Lab_{order}",
                    },
                )

            # أنشطة ومهام التقييم الفصلي (100 درجة)
            assessment_methods = [
                ("التكاليف والواجبات المنزلية البرمجية", 4, 10, 10),
                ("الاختبارات القصيرة المفاجئة (Quizzes)", 6, 10, 10),
                ("الامتحان التحريري النصفي الفصلي", 8, 20, 20),
                ("مشروع الفريق التكاملي والتقييم العملي في المعمل", 13, 20, 20),
                ("الامتحان التحريري النهائي الشامل", 16, 40, 40),
            ]
            for m_name, due, mark, pct in assessment_methods:
                ActivitiesAndAssessmentMethod.objects.update_or_create(
                    course_specification=course_spec,
                    assessment_method_name=m_name,
                    defaults={
                        "course_id": course_it3225,
                        "week_due": due,
                        "mark": mark,
                        "percentage": pct,
                        "name": m_name,
                    },
                )

            # مواءمة مخرجات المقرر مع الموضوعات والمهام واستراتيجيات التدريس والتقييم ومستويات التحقق المستهدفة
            all_tstrategies = list(TeachingStrategy.objects.all())
            all_assess_methods = list(ActivitiesAndAssessmentMethod.objects.filter(course_specification=course_spec))
            all_theory_topics = list(TheoreticalTopic.objects.filter(course_specification=course_spec))
            all_practical_tasks = list(PracticalTask.objects.filter(course_specification=course_spec))

            for idx, (c_code, c_out) in enumerate(cilo_objs.items()):
                if all_tstrategies:
                    c_out.teaching_strategy_id.set(all_tstrategies[:2])
                if all_assess_methods:
                    c_out.activities_assessment_id.set(all_assess_methods[:2])
                if all_theory_topics:
                    c_out.theoretical_topic_id.set(all_theory_topics[idx:idx+3] or all_theory_topics[:2])
                if all_practical_tasks:
                    c_out.practical_task_id.set(all_practical_tasks[idx:idx+2] or all_practical_tasks[:1])
                TargetLevel.objects.update_or_create(
                    course_outcome_id=c_out,
                    defaults={
                        "student_percentage": 70,
                        "grade_percentage": 60,
                        "name": f"Target_{c_code}",
                    },
                )

            # مراجع ومصادر التعلم
            resources = [
                ("Enterprise Integration Patterns: Designing, Building, and Deploying Messaging Solutions", "Gregor Hohpe, Bobby Woolf, Addison-Wesley Professional", "الكتاب المرجعي الإلزامي الرئيسي", "كتاب معتمد"),
                ("RESTful Web APIs: Services for a Changing World", "Leonard Richardson, Mike Amundsen, O'Reilly Media", "مرجع مساند في تصميم واجهات REST", "مرجع مساند"),
                ("Building Microservices: Designing Fine-Grained Systems", "Sam Newman, O'Reilly Media", "مرجع في بنية الخدمات المصغرة", "مرجع مساند"),
                ("Postman Learning Center & Documentation", "https://learning.postman.com/", "مصدر إلكتروني لاختبار وتوثيق الواجهات", "موقع تعليمي"),
            ]
            for title, details, rtype, stype in resources:
                LearningResource.objects.update_or_create(
                    course_specification=course_spec,
                    resource_title=title,
                    defaults={
                        "course_id": course_it3225,
                        "resource_details": details,
                        "resource_type": rtype,
                        "source_type": stype,
                        "name": title[:30],
                    },
                )

            # سياسات المقرر (Course Policies)
            course_policies = [
                ("سياسة الحضور والغياب", "يلزم حضور ما لا يقل عن 75% من المحاضرات والتدريبات المعملية، ومن يتجاوز نسبة الغياب المقررة يحرم من دخول الامتحان النهائي."),
                ("سياسة النزاهة العلمية والتسليم البرمجي", "الأكواد البرمجية والمشاريع يجب أن تكون من إنجاز الطالب أو الفريق، والنسخ البرمجي يعتبر غشاً ويعاقب عليه بالرسوب التلقائي."),
                ("سياسة التأخير عن المحاضرات والمعامل", "يمنع دخول القاعة أو المعمل بعد مضي 10 دقائق من بدء الجلسة لضمان الانضباط التعليمي."),
                ("سياسة الهواتف المحمولة والإزعاج", "يجب إغلاق الهواتف أو وضعها في وضع الصامت التام طوال فترة المحاضرات وجلسات المختبرات."),
            ]
            for p_title, p_desc in course_policies:
                App3CoursePolicy.objects.update_or_create(
                    course_specification=course_spec,
                    course_policy_title=p_title,
                    defaults={
                        "course_id": course_it3225,
                        "description": p_desc,
                        "name": p_title,
                    },
                )

            self.stdout.write(self.style.SUCCESS("✓ تم إنشاء وثيقة توصيف مقرر البرمجة التكاملية IT3225 ومواضيعه ومعامله وتقييماته (app3)."))

            # ---------------------------------------------------------
            # 7. التقييم وقياس مخرجات التعلم وجدول مواصفات الاختبار (app4)
            # ---------------------------------------------------------
            ay, _ = AcademicYear.objects.update_or_create(year_title="2024/2025", defaults={"name": "2024/2025"})
            term, _ = AcademicTerm.objects.update_or_create(
                term_code="2024-2",
                defaults={"term_name": "الفصل الدراسي الثاني 2024/2025", "term_type": "فصل ربيعي", "name": "2024-2"},
            )

            # ربط عناصر التقييم والموضوعات النظرية
            method_final = ActivitiesAndAssessmentMethod.objects.filter(
                course_specification=course_spec,
                assessment_method_name__contains="الامتحان التحريري النهائي",
            ).first()
            first_topic = TheoreticalTopic.objects.filter(course_specification=course_spec).first()
            cilos_db_map = {
                co.learning_outcome_code: co
                for co in CourseOutcomes.objects.filter(course_specification=course_spec)
            }

            assessment_it, _ = SingleAssessment.objects.update_or_create(
                course_id=course_it3225,
                exam_name="الامتحان النهائي الشامل — البرمجة التكاملية IT3225",
                defaults={
                    "assessment_id": method_final,
                    "academic_program_id": program,
                    "academic_year_id": ay,
                    "academic_term_id": term,
                    "professor_id": staff_gameil,
                    "exam_type": "FINAL",
                    "section_number": "1",
                    "total_of_questions": 5,
                    "total_of_marks": 40,
                    "total_of_lectures": 14,
                    "knowledge_and_understanding": 10,
                    "cognitive_skills": 15,
                    "professional_and_practical_skills": 15,
                    "general_and_transferable_skills": 0,
                    "number_of_questions": 5,
                    "name": "نهائي البرمجة التكاملية",
                },
            )
            if first_topic:
                assessment_it.theoretical_topic_id.set([first_topic])

            # أسئلة الامتحان وجدول المواصفات
            questions_data = [
                (1, "س1: أسئلة الاختيار من متعدد للمفاهيم الأساسية للأنظمة الموزعة والبرمجة التكاملية", 8, "Knowledge", "A1"),
                (2, "س2: مقارنة تفصيلية بين معمارية SOAP ومعمارية RESTful مع رسم نموذج تبادل الرسائل", 8, "Comprehension", "B1"),
                (3, "س3: تصميم واجهة برمجية RESTful متكاملة مع توضيح المسارات ورموز الحالة HTTP Status Codes", 8, "Application", "C1"),
                (4, "س4: سيناريو برمجي لتأمين واجهات التطبيقات باستخدام JWT ومعالجة أخطاء المصادقة", 8, "Analysis", "B2"),
                (5, "س5: كتابة كود برمجي لمعالجة وتحويل رسائل JSON والاتصال بالخدمة الخلفية", 8, "Synthesis", "C2"),
            ]
            q_objs = []
            for q_num, q_name, max_m, bloom, target_cilo in questions_data:
                q_obj, _ = Question.objects.update_or_create(
                    single_assessment_id=assessment_it,
                    question_number=q_num,
                    defaults={
                        "course_outcome": cilos_db_map.get(target_cilo, list(cilos_db_map.values())[0]),
                        "theoretical_topic": first_topic,
                        "question_name": q_name,
                        "maximum_mark": max_m,
                        "bloom_level": bloom,
                        "name": f"Q{q_num}",
                    },
                )
                q_objs.append(q_obj)

            # نماذج حقيقية لطلاب وتقييم درجاتهم
            students_data = [
                ("4410101", "أحمد محمد عبدالله القدسي", 1),
                ("4410102", "سارة خالد عبدالرحمن النعمان", 2),
                ("4410103", "محمد علي يحيى المتوكل", 3),
                ("4410104", "فاطمة حسن إبراهيم الشامي", 4),
                ("4410105", "عمر طارق عبدالعزيز الحميري", 5),
            ]
            marks_sample = [
                [7.5, 7.0, 7.5, 6.5, 7.0],  # 35.5 / 40 -> ممتاز
                [8.0, 8.0, 8.0, 7.5, 8.0],  # 39.5 / 40 -> ممتاز مرتفع
                [6.0, 6.5, 6.0, 5.5, 6.0],  # 30.0 / 40 -> جيد جداً
                [7.0, 7.0, 6.5, 7.0, 6.5],  # 34.0 / 40 -> جيد جداً مرتفع
                [5.5, 6.0, 5.0, 5.0, 5.5],  # 27.0 / 40 -> جيد
            ]

            lvl3_sem2 = levels_map[(3, 2)]
            for s_idx, (s_num, s_name, seq) in enumerate(students_data):
                student_obj = Student.objects.filter(university_number=s_num).first()
                if not student_obj:
                    student_obj = Student.objects.create(
                        university_number=s_num,
                        student_sequence_number=f"SEQ_{s_num}",
                        student_full_name=s_name,
                        program=program,
                        academic_level=lvl3_sem2,
                        name=s_name,
                    )
                else:
                    student_obj.student_full_name = s_name
                    student_obj.program = program
                    student_obj.academic_level = lvl3_sem2
                    student_obj.save()
                for q_idx, q_obj in enumerate(q_objs):
                    m_val = marks_sample[s_idx][q_idx]
                    QuestionMark.objects.update_or_create(
                        question_id=q_obj,
                        student_id=student_obj,
                        defaults={"question_mark": m_val, "name": f"{s_num}_Q{q_idx+1}"},
                    )

            self.stdout.write(self.style.SUCCESS("✓ تم إعداد جدول مواصفات الامتحان وقياس مخرجات التعلم وعينات الطلاب (app4)."))

        self.stdout.write(self.style.SUCCESS("🎉 تم بنجاح استيراد وزراعة كافة البيانات الأكاديمية الحقيقية والشاملة من وثائق docs!"))
