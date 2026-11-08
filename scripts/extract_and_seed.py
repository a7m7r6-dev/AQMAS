import os
import sys
import datetime
from pathlib import Path
from decimal import Decimal
import docx

BASE_DIR = Path(r"c:\Users\USER\Desktop\aqmas_2-1\aqmas_2")
sys.path.append(str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()

from django.db import transaction
from app1.models import (
    AcademicUnit, AcademicUnitObjective, AcademicProgram, ProgramObjective,
    ProgramPILOs, TeachingStrategy, AssessmentStrategy, ProgramPolicy,
    GraduateAttribute, ProgramAssessment, FacilityRequired, StudyPlan,
    Course, AcademicLevel, Domain, CourseOffering
)
from app2.models import (
    ProgramSpecification, ReferenceProgram, ReferenceObjective,
    LearningOutcomes, LearningOutcomesLinkingMapping, ObjectivesLinkingMapping,
    GraduateSpecification, Course as RefCourse, Domain as App2Domain,
    CoursesLinking, MappingPILOsWithCourse
)

DOCX_PATH = r"c:\Users\USER\Desktop\ملفات المشروع\توصيف تكنولوجيا معلومات- 2025-1.docx"
doc = docx.Document(DOCX_PATH)

def clean_text(text):
    if not text:
        return ""
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())

@transaction.atomic
def run_seed():
    print("Clearing existing app1 and app2 data...")
    # Delete in reverse foreign key order
    MappingPILOsWithCourse.objects.all().delete()
    CoursesLinking.objects.all().delete()
    App2Domain.objects.all().delete()
    RefCourse.objects.all().delete()
    GraduateSpecification.objects.all().delete()
    ObjectivesLinkingMapping.objects.all().delete()
    LearningOutcomesLinkingMapping.objects.all().delete()
    LearningOutcomes.objects.all().delete()
    ReferenceObjective.objects.all().delete()
    ReferenceProgram.objects.all().delete()
    ProgramSpecification.objects.all().delete()

    CourseOffering.objects.all().delete()
    Course.objects.all().delete()
    Domain.objects.all().delete()
    AcademicLevel.objects.all().delete()
    StudyPlan.objects.all().delete()
    FacilityRequired.objects.all().delete()
    ProgramAssessment.objects.all().delete()
    GraduateAttribute.objects.all().delete()
    ProgramPolicy.objects.all().delete()
    AssessmentStrategy.objects.all().delete()
    TeachingStrategy.objects.all().delete()
    ProgramPILOs.objects.all().delete()
    ProgramObjective.objects.all().delete()
    AcademicProgram.objects.all().delete()
    AcademicUnitObjective.objects.all().delete()
    AcademicUnit.objects.all().delete()

    print("1. Creating Academic Units (University, Faculty, Department)...")
    # Table 2: University
    univ_vision = "Striving towards leadership and excellence in the field of higher education and scientific research, in a way that contributes to achieving sustainable development"
    univ_mission = "Providing distinguished education of high quality by creating a stimulating environment for education and intellectual creativity and encouraging and supporting scientific research in Yemen to meet the needs of the local and regional labor market."
    univ = AcademicUnit.objects.create(
        code="YU",
        arabic_name="الجامعة اليمنية",
        english_name="Al-Yemenia University",
        vision=univ_vision,
        mission=univ_mission,
        values=["Excellence", "Quality", "Creativity", "Sustainability"],
        unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
        unit_type_2=AcademicUnit.UnitType2.UNIVERSITY
    )

    univ_objs = [
        ("UO1", "Excellence in providing educational programs that provide students with the skills and knowledge necessary to meet the needs of the labour market"),
        ("UO2", "Encouraging and supporting scientific research in terms of knowledge and application in various fields"),
        ("UO3", "Commitment to applying the highest quality standards and striving towards obtaining academic accreditation."),
        ("UO4", "Providing the necessary infrastructure to support the educational process and encourage student activities"),
        ("UO5", "Developing relations with universities and scientific research institutions locally, regionally and internationally."),
        ("UO6", "Community service through the establishment of advisory and training.")
    ]
    for code, text in univ_objs:
        AcademicUnitObjective.objects.create(academic_unit_id=univ, objective_code=code, objective_text=text)

    # Table 3: Faculty
    fac_vision = "Striving towards leadership and excellence in the fields of engineering and computer science locally and regionally."
    fac_mission = "Providing specialized educational programs of high quality that keep pace with modern technology in the fields of engineering and computer science to qualify and develop competitive human cadres to meet the needs of the local and regional labor market."
    faculty = AcademicUnit.objects.create(
        parent_unit_id=univ,
        code="FECS",
        arabic_name="كلية الهندسة وعلوم الحاسوب",
        english_name="Faculty of Engineering and Computer Science",
        vision=fac_vision,
        mission=fac_mission,
        values=["Leadership", "Modern Technology", "Quality", "Competitiveness"],
        unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
        unit_type_2=AcademicUnit.UnitType2.FACULTY
    )

    fac_objs = [
        ("FO1", "Excellence in providing modern academic programs in the fields of engineering and computer science."),
        ("FO2", "Providing students with fundamental, cognitive, and applied engineering knowledge and skills in accordance with academic standards."),
        ("FO3", "Providing a stimulating learning environment that keeps pace with rapid technological advancements."),
        ("FO4", "Developing research skills among students and faculty members and directing them toward solving community problems."),
        ("FO5", "Promoting ethical values, social responsibility, and professional leadership among graduates.")
    ]
    for code, text in fac_objs:
        AcademicUnitObjective.objects.create(academic_unit_id=faculty, objective_code=code, objective_text=text)

    # Table 4: Department
    dept_vision = "Striving to be one of the best computer departments in Yemen by providing high quality education, excellence in scientific research and community service in the field of information technology."
    dept_mission = "Providing distinct educational services in the field of information technology to qualify specialized and distinguished cadres through a professional staff and producing the desired and efficient outputs that contribute to achieving the objectives of the department, college and university and reaching quality and excellence at the local and regional levels."
    dept = AcademicUnit.objects.create(
        parent_unit_id=faculty,
        code="IT-DEPT",
        arabic_name="قسم تكنولوجيا المعلومات",
        english_name="Department of Information Technology",
        vision=dept_vision,
        mission=dept_mission,
        values=["Quality Education", "Excellence", "Innovation", "Professionalism"],
        unit_type_1=AcademicUnit.UnitType1.ACADEMIC,
        unit_type_2=AcademicUnit.UnitType2.DEPARTMENT
    )

    dept_objs = [
        ("DO1", "Providing students with high-level education and deep knowledge in information technology."),
        ("DO2", "Qualifying students with practical and technical skills required by the local and regional labor market."),
        ("DO3", "Fostering teamwork, ethical practices, and continuous learning among IT students.")
    ]
    for code, text in dept_objs:
        AcademicUnitObjective.objects.create(academic_unit_id=dept, objective_code=code, objective_text=text)

    print("2. Creating Academic Program...")
    prog_mission = dept_mission
    program = AcademicProgram.objects.create(
        academic_unit_id=dept,
        program_code="IT",
        program_name="Bachelor of Science in Information Technology",
        degree_awarded="Bachelor of Science in Information Technology",
        total_credit_hours=Decimal("132.00"),
        duration_years=4,
        approval_date=datetime.date(2024, 1, 1),
        mission=prog_mission
    )

    print("3. Creating Program Objectives...")
    prog_objs = [
        ("P.O.1", "Producing efficient outputs with high knowledge and skills that promote and achieve the objectives of the department, college, university and higher education through providing the community with professional and skillful Engineers in IT field"),
        ("P.O.2", "Contribute and create partnerships with local and Arab universities in IT field through joint research and local and Arab mutual visits."),
        ("P.O.3", "Building and developing a stimulating learning environment that enables the student to be creative and distinguished and create the desire to continue his higher education."),
        ("P.O.4", "Strong competition and continuous improvement and development of IT program to be the best in providing IT Bachelor degree in Yemen and abroad")
    ]
    for o_id, text in prog_objs:
        ProgramObjective.objects.create(academic_program_id=program, objective_id=o_id, objective_text=text)

    print("4. Creating Program PILOs...")
    pilos_data = [
        (
            ProgramPILOs.PILOsType.A,
            ["A1", "A2"],
            "(A1) Demonstrate a strong knowledge on current techniques, skills, standards, and tools necessary for computing practice.\n"
            "(A2) Explain current technical concepts, practices, and modern cases concerning Information Technology and its various fields."
        ),
        (
            ProgramPILOs.PILOsType.B,
            ["B1", "B2"],
            "(B1) An ability to identify and analyze user needs and take them into account in the selection, creation, evaluation and administration of computer-based systems.\n"
            "(B2) An ability to analyze a problem, and identify and define the computing requirements appropriate to its solution."
        ),
        (
            ProgramPILOs.PILOsType.C,
            ["C1", "C2"],
            "(C1) An ability to design, implement, and evaluate a computer-based system, process, component, or program to meet desired needs.\n"
            "(C2) An ability to effectively integrate IT-based solutions into the user environment and using of best practices and standards and their application."
        ),
        (
            ProgramPILOs.PILOsType.D,
            ["D1", "D2"],
            "(D1) Engage in the process of continuing learning needed to retain the necessary level of Professional Skills and knowledge in the area of Information Technology and understanding of professional, ethical, legal, and social issues and responsibilities.\n"
            "(D2) Communicate effectively with other computer scientists and the wider global community using a wide range of communication technologies which work professionally as an individual and in a team."
        )
    ]
    for p_type, codes, text in pilos_data:
        ProgramPILOs.objects.create(
            academic_program_id=program,
            plo_code=codes,
            pilos_type=p_type,
            pilos_text=text
        )

    print("5. Creating Teaching Strategies (Table 10)...")
    teaching_strategies = [
        ("Lectures", "It is the most frequently employed teaching method to convey knowledge and explain theories to students in large groups (50-100) or in sessions, which consist of more than one group gathered in one classroom. Especially used in Educational sciences and general language courses e.g. Arabic Language, Islamic Education, Research Methodology, Comparative Semantics and the theoretical courses of English."),
        ("Seminars", "These are mainly used with small groups of students (20-30) students in which they find better chances for discussing and negotiating the different concerns of their studies."),
        ("Lab experiments", "Students doing practices in computer and engineering labs individually or in small groups. Used in practical computing and programming courses."),
        ("Cooperative learning", "Such kind of strategy helps the students to work with each other so as to foster their abilities in problem-solving and creativity."),
        ("Field visits and training", "This is a practical kind of course where the students are required to plan and execute some field visits to companies, corporations or institutions where IT practices are essential."),
        ("Dialogue and discussion", "This is done by allowing the students to ask questions during the lecture and respond to them by the lecturer or other students for the purpose of establishing and clarifying the subject."),
        ("Training at computer labs", "Used mainly in computer and programming courses, with average number of students in session (20-30) students: instruction in the use of software tools, development environments, and programming languages."),
        ("Presentations", "Helps the students to be more confident with themselves and make them to show the others what knowledge they have acquired."),
        ("Self-learning", "Self-learning is the process by which learners teach themselves using any materials or resources to achieve clear goals without direct help of teacher."),
        ("Brain Storm", "Brainstorming sessions will encourage collaborative thinking at the start of topics. Small groups will generate ideas based on guided questions."),
        ("Exercises and problems solving", "Hands-on exercises will reinforce concepts through real-world IT challenges. Students will follow structured guidelines for systematic problem-solving."),
        ("Group or Individual projects", "Projects will allow students to explore IT topics in-depth, choosing subjects aligned with their interests.")
    ]
    for name, desc in teaching_strategies:
        TeachingStrategy.objects.create(
            academic_program_id=program,
            teaching_strategy_name=name,
            teaching_strategy_description=desc
        )

    print("6. Creating Assessment Strategies (Table 11)...")
    assessment_strategies = [
        (["Midterm tests"], "Closed-book examinations used in all levels and in most of the courses and partially in laboratory practice. Course work (tests and mid-semester exams) account for 40% of the total mark."),
        (["Final exam"], "Comprehensive final examinations conducted at the end of each semester representing 60% of the total course grade."),
        (["Oral tests"], "Allotted to evaluate direct communication, technical presentation, and immediate analytical thinking in specific courses."),
        (["Quizzes"], "Short continuous assessment tests administered throughout the semester to measure ongoing understanding."),
        (["Reports and projects evaluation"], "Evaluation of practical lab work, semester projects, and written technical reports against predefined rubrics."),
        (["Interviews and evaluating the presentation"], "Assessing student presentations, defense of projects, and oral communication skills."),
        (["Oral discussion"], "Continuous discussions during lectures and laboratory sessions.")
    ]
    for name_list, desc in assessment_strategies:
        AssessmentStrategy.objects.create(
            academic_program_id=program,
            assessment_strategy_name=name_list,
            assessment_strategy_description=desc
        )

    print("7. Creating Program Policies (Table 54)...")
    policies = [
        ("Class Attendance", "A student should attend not less than 75% of total hours of the subject; otherwise he/she will not be able to take the exam and will be considered as exam failure. If the student is absent due to illness, he/she should bring a proof statement from university clinic. If absence exceeds 25%, the student must retake the course."),
        ("Tardy", "For late attendance, the student will be initially notified. Repeated tardiness will be counted as absence."),
        ("Exam Attendance/Punctuality", "A student must attend the exam on time. Permitted entry is up to 30 minutes from start; after that, entry is prohibited and marked absent."),
        ("Assignments & Projects", "Assignments and projects are given as per course specification; students must submit on time, mostly within one week of assignment."),
        ("Cheating", "Cheating in exams results in course failure. Repeated cheating three times leads to dismissal from the Faculty."),
        ("Plagiarism", "Impersonation or submitting copied work leads to disciplinary action and potential dismissal in accordance with university bylaws."),
        ("Other policies", "Mobile phones are strictly prohibited during lectures and exams. Professional conduct and dress code must be observed on campus.")
    ]
    for title, text in policies:
        ProgramPolicy.objects.create(academic_program_id=program, policy_title=title, policy_text=text)

    print("8. Creating Graduate Attributes (Table 7)...")
    grad_attrs = [
        ("GA1", "Knowledgeable", "Has deep and comprehensive knowledge in the principles of mathematics, theories and practice or facts related to Information Technology."),
        ("GA2", "Problem Solver", "Has the skills of problem solving, solution evaluating and selecting the best for designing and improving complex computing-based systems."),
        ("GA3", "Design / development of solutions", "Has the skills of design, development and implementing complex computing-based systems and secure solutions."),
        ("GA4", "Technical", "Has the skills of creating, selecting and applying suitable tools and techniques with an understanding of limitations."),
        ("GA5", "Creative Thinker", "Has the skills of creative thinking for problem solving, evaluating complex problems and applying computer science and mathematics."),
        ("GA6", "Professional", "Committed to professional responsibilities (including social, legal, ethical, and cultural issues) in professional practices."),
        ("GA7", "Communicator", "Has the skills of negotiation and oral and written communication in different contexts."),
        ("GA8", "Collaborator and Decision Maker", "Has the skills of working as an individual and as a team member or leader in computing project management."),
        ("GA9", "Researcher and Self-learner", "Dedicated to research and committed to Lifelong Learning for development and advancement of career skills.")
    ]
    for code, name, desc in grad_attrs:
        GraduateAttribute.objects.create(
            academic_program_id=program,
            attribute_code=code,
            attribute_name=name,
            description=desc
        )

    print("9. Creating Program Assessments (Table 53)...")
    assessments = [
        (["Dean and Professors"], "Questionnaire", "All"),
        (["Representatives of the labor market"], "Meetings", "5"),
        (["Graduates"], "Questionnaire", "30"),
        (["Last level Students"], "Questionnaire", "All"),
        (["Quality Assurance Center at the University and IT Department"], "Self - assessment tools + report", "Comprehensive")
    ]
    for a_type, inst, sample in assessments:
        ProgramAssessment.objects.create(
            academic_program_id=program,
            assessment_type=a_type,
            instruments_used=inst,
            sample=sample
        )

    print("10. Creating Facilities Required (Table 52)...")
    facilities = [
        ("Books and References", "Learning Resources"),
        ("Journals and Periodicals", "Learning Resources"),
        ("Thesis (Master + PhD)", "Learning Resources"),
        ("Articles and Research on the Web", "Learning Resources"),
        ("Electronic Library", "Learning Resources"),
        ("Projectors and Smart Screens", "Equipment & Tools"),
        ("Standard Classrooms", "Classrooms"),
        ("High-speed Wi-Fi Internet", "Infrastructure"),
        ("Equipped Computer Labs", "Laboratories"),
        ("Specialized Training Hall", "Training"),
        ("Advanced IT & Networking Training Lab", "Laboratories")
    ]
    for name, f_type in facilities:
        FacilityRequired.objects.create(
            academic_program_id=program,
            facility_name=name,
            facility_type=f_type
        )

    print("11. Creating Academic Levels and Study Plan...")
    study_plan = StudyPlan.objects.create(
        academic_program_id=program,
        study_name="Study Plan for Bachelor of Science in Information Technology",
        start_year=2019,
        total_credit_hours=Decimal("132.00"),
        course_hours=132
    )

    levels_info = [
        ("L1S1", "1", "First Year", "First Semester", "1", "17"),
        ("L1S2", "1", "First Year", "Second Semester", "2", "18"),
        ("L2S1", "2", "Second Year", "First Semester", "1", "17"),
        ("L2S2", "2", "Second Year", "Second Semester", "2", "16"),
        ("L3S1", "3", "Third Year", "First Semester", "1", "17"),
        ("L3S2", "3", "Third Year", "Second Semester", "2", "17"),
        ("L4S1", "4", "Fourth Year", "First Semester", "1", "15"),
        ("L4S2", "4", "Fourth Year", "Second Semester", "2", "15"),
    ]
    levels_dict = {}
    for code, num, y_name, sem_name, sem_num, credits in levels_info:
        lvl = AcademicLevel.objects.create(
            level_code=code,
            level_number=num,
            academic_year_name=y_name,
            semester_name=sem_name,
            semester_number=sem_num,
            total_level_credits=credits
        )
        levels_dict[code] = lvl

    print("12. Creating Domains...")
    dom_univ = Domain.objects.create(domain_name="University Requirements")
    dom_fac = Domain.objects.create(domain_name="Faculty Requirements")
    dom_prog_comp = Domain.objects.create(domain_name="Program Compulsory Requirements")
    dom_prog_elec = Domain.objects.create(domain_name="Program Elective Requirements")
    dom_training = Domain.objects.create(domain_name="Field Training")
    dom_project = Domain.objects.create(domain_name="Research / Graduation Project")

    print("13. Extracting and Seeding Courses from docx Tables...")
    all_courses = [
        # Table 23: University Requirements (8 courses, 16 CH)
        ("AR1101", "Arabic Language 1", "لغة عربية 1", 2, 2, 0, 0, dom_univ, "L1S1", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_1),
        ("AR1201", "Arabic Language 2", "لغة عربية 2", 2, 2, 0, 0, dom_univ, "L1S2", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_2),
        ("EN1101", "English Language 1", "لغة انجليزية 1", 2, 2, 0, 0, dom_univ, "L1S1", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_1),
        ("EN1201", "English Language 2", "لغة انجليزية 2", 2, 2, 0, 0, dom_univ, "L1S2", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_2),
        ("IS2101", "Islamic Culture", "ثقافة إسلامية", 2, 2, 0, 0, dom_univ, "L2S1", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_1),
        ("NC1101", "National Culture", "ثقافة وطنية", 2, 2, 0, 0, dom_univ, "L1S2", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_2),
        ("CS1101", "Computer Skills", "مهارات حاسوب", 2, 1, 0, 2, dom_univ, "L1S1", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_1),
        ("CS1201", "Communication Skills", "مهارات اتصال", 2, 2, 0, 0, dom_univ, "L1S2", False, Course.CategoryType2.UNIVERSITY, Course.TermType3.TERM_2),

        # Table 26: Faculty Requirements (5 courses, 15 CH)
        ("MAT1101", "Mathematics I", "رياضيات 1", 3, 2, 2, 0, dom_fac, "L1S1", False, Course.CategoryType2.FACULTY, Course.TermType3.TERM_1),
        ("EN2103", "Specific English", "انجليزية تخصصية", 3, 2, 2, 0, dom_fac, "L2S1", False, Course.CategoryType2.FACULTY, Course.TermType3.TERM_1),
        ("MAT1201", "Mathematics II", "رياضيات 2", 3, 2, 2, 0, dom_fac, "L1S2", False, Course.CategoryType2.FACULTY, Course.TermType3.TERM_2),
        ("MAT2102", "Probability and Statistics", "احتمالات وإحصاء", 3, 2, 2, 0, dom_fac, "L2S1", False, Course.CategoryType2.FACULTY, Course.TermType3.TERM_1),
        ("MAT2203", "Discrete Mathematics", "رياضيات متقطعة", 3, 2, 2, 0, dom_fac, "L2S2", False, Course.CategoryType2.FACULTY, Course.TermType3.TERM_2),

        # Table 29: Program Compulsory Requirements (28 courses, 84 CH)
        ("IT1117", "IT Fundamentals", "اساسيات تكنولوجيا المعلومات", 3, 2, 0, 2, dom_prog_comp, "L1S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("MAN1111", "Principles of Management", "مبادئ إدارة", 3, 3, 0, 0, dom_prog_comp, "L1S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT1211", "Fundamentals of Programming", "اساسيات برمجة", 3, 2, 0, 2, dom_prog_comp, "L1S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT1218", "Digital Systems", "انظمة رقمية", 3, 2, 0, 2, dom_prog_comp, "L1S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT2112", "Object Oriented Programming (OOP)", "برمجة كينونية", 3, 2, 0, 2, dom_prog_comp, "L2S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT2120", "Data Structures", "تراكيب بيانات", 3, 2, 0, 2, dom_prog_comp, "L2S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT2131", "Computer Architecture and Organization", "معمارية وتنظيم حواسيب", 3, 2, 0, 2, dom_prog_comp, "L2S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT2214", "Visual Programming", "برمجة مرئية", 3, 2, 0, 2, dom_prog_comp, "L2S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT2221", "Algorithm Design and Analysis", "تصميم وتحليل خوارزميات", 3, 2, 0, 2, dom_prog_comp, "L2S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT2232", "Operating Systems", "انظمة تشغيل", 3, 2, 0, 2, dom_prog_comp, "L2S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT2241", "Database Systems", "انظمة قواعد بيانات", 3, 2, 0, 2, dom_prog_comp, "L2S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT3124", "Web Application Development", "تطوير تطبيقات الويب", 3, 2, 0, 2, dom_prog_comp, "L3S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT3142", "Advanced Database Systems", "انظمة قواعد بيانات متقدمة", 3, 2, 0, 2, dom_prog_comp, "L3S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT3151", "Computer Networks", "شبكات الحاسوب", 3, 2, 0, 2, dom_prog_comp, "L3S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT3161", "Software Engineering", "هندسة برمجيات", 3, 2, 0, 2, dom_prog_comp, "L3S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT3171", "Information Security", "امن المعلومات", 3, 2, 0, 2, dom_prog_comp, "L3S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT3225", "Mobile Application Development", "تطوير تطبيقات الموبايل", 3, 2, 0, 2, dom_prog_comp, "L3S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT3252", "Network Administration", "إدارة شبكات", 3, 2, 0, 2, dom_prog_comp, "L3S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT3253", "Wireless and Mobile Networks", "شبكات لاسلكية ونقالة", 3, 2, 0, 2, dom_prog_comp, "L3S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT3262", "Human Computer Interaction", "التفاعل بين الانسان والحاسوب", 3, 2, 0, 2, dom_prog_comp, "L3S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT3272", "Network Security", "امن الشبكات", 3, 2, 0, 2, dom_prog_comp, "L3S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT4126", "Cloud Computing", "الحوسبة السحابية", 3, 2, 0, 2, dom_prog_comp, "L4S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT4154", "Distributed Systems", "انظمة موزعة", 3, 2, 0, 2, dom_prog_comp, "L4S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT4173", "Cybersecurity and Forensics", "الامن السيبراني والأدلة الجنائية", 3, 2, 0, 2, dom_prog_comp, "L4S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT4227", "Artificial Intelligence", "الذكاء الاصطناعي", 3, 2, 0, 2, dom_prog_comp, "L4S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT4243", "Data Mining and Warehousing", "تنقيب ومستودعات البيانات", 3, 2, 0, 2, dom_prog_comp, "L4S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT4263", "IT Project Management", "إدارة مشاريع تكنولوجيا المعلومات", 3, 2, 2, 0, dom_prog_comp, "L4S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),
        ("IT4274", "Ethical Hacking", "القرصنة الأخلاقية", 3, 2, 0, 2, dom_prog_comp, "L4S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),

        # Table 30: Elective Courses (Choose 2 courses, 6 CH)
        ("IT4155", "Parallel Algorithms", "برمجة متوازية", 3, 2, 0, 2, dom_prog_elec, "L4S1", True, Course.CategoryType2.SPECIALTY, Course.TermType3.OPTIONAL),
        ("IT4256", "Internet of Things (IoT)", "إنترنت الأشياء", 3, 2, 0, 2, dom_prog_elec, "L4S2", True, Course.CategoryType2.SPECIALTY, Course.TermType3.OPTIONAL),

        # Table 31: Field Training (1 course, 3 CH)
        ("IT3282", "Field Training", "تدريب ميداني", 3, 0, 3, 3, dom_training, "L3S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2),

        # Table 32: Research / Graduation Project (2 courses, 6 CH - Total 132 CH)
        ("IT4183", "Graduation Project 1 (Analysis)", "مشروع تخرج 1 (التحليل)", 3, 0, 0, 3, dom_project, "L4S1", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_1),
        ("IT4284", "Graduation Project 2 (Implementation)", "مشروع تخرج 2 (التطبيق)", 3, 0, 0, 3, dom_project, "L4S2", False, Course.CategoryType2.DEPARTMENT, Course.TermType3.TERM_2)
    ]

    created_courses = {}
    for code, en_name, ar_name, ch, l, t, p, dom, lvl_code, is_elec, cat_type, term_type in all_courses:
        c = Course.objects.create(
            course_code=code,
            course_name=en_name,
            english_name=en_name,
            arabic_name=ar_name,
            description=f"Course: {en_name} ({ar_name}) - Code: {code}",
            prepared_by=["Dr. Abdulrahman Al-Hadi", "Dr. Abdulhameed Al-Yadumi"],
            approved_by=["Faculty Board", "Department Council"],
            lecture_hours=l,
            tutorial_hours=t,
            practical_hours=p,
            lab_hours=p,
            credit_hours=Decimal(str(ch)),
            passing_score=Decimal("50.00"),
            course_type_1=Course.CourseType1.OPTIONAL if is_elec else Course.CourseType1.MANDATORY,
            category_type_2=cat_type,
            term_type_3=term_type
        )
        created_courses[code] = c

        # Create CourseOffering
        lvl = levels_dict[lvl_code]
        CourseOffering.objects.create(
            course=c,
            study_plan=study_plan,
            academic_level=lvl,
            domain=dom,
            semester_number=int(lvl.semester_number),
            is_elective=is_elec
        )

    print(f"Created {len(created_courses)} courses and course offerings in app1.")

    print("14. Creating app2 Data (ProgramSpecification, ReferenceProgram, etc.)...")
    promising_jobs = [
        "Software Developer: Design, develop, and maintain software applications. Proficient in programming languages such as Python, Java, and C++.",
        "Data Analyst: Analyze data to help organizations make informed decisions. Responsible for interpreting data trends and visualizing findings.",
        "Network Administrator: Manage and maintain computer networks, ensuring optimal performance and security.",
        "IT Support Specialist: Provide technical support and assistance to users and organizations.",
        "Web Developer: Design and create websites or web applications, focusing on user experience and functionality.",
        "Cloud Solutions Architect: Design and manage cloud-based systems and solutions, ensuring scalability, security, and cost-effectiveness.",
        "Machine Learning Engineer: Develop algorithms and models that enable machines to learn from and make predictions based on data."
    ]

    intro_text = (
        "The Information Technology (IT) program aims to equip students with the essential skills and knowledge required "
        "to thrive in the dynamic field of technology. As technology continues to evolve rapidly, professionals in IT are "
        "increasingly in demand across various industries. This program focuses on both theoretical foundations and practical applications, "
        "ensuring that students are well-prepared to tackle real-world challenges.\n\n"
        "Key objectives of the program include:\n"
        "- Development of Technical Skills\n"
        "- Critical Thinking and Problem Solving\n"
        "- Industry-Relevant Experience"
    )

    prog_spec = ProgramSpecification.objects.create(
        academic_program_id=program,
        degree_type=ProgramSpecification.DegreeTypes.BACHELORS_DEGREE,
        specification_text="Information Technology (IT) Program Specifications - Al-Yemenia University",
        place_implementation="University Campus - Sana'a",
        participators="Faculty of Arts, Faculty of Management and Economy",
        study_system=ProgramSpecification.StudySystems.SEMESTER,
        responsible_unit="Department of Information Technology",
        duration_semesters=8,
        promising_jobs=promising_jobs,
        beginning_of_study_year=datetime.date(2019, 9, 1),
        language_of_instruction=["English", "Arabic"],
        attendance_system=ProgramSpecification.AttendanceSystems.COMPLUSORY,
        prepared_by=["Dr. Abdulrahman Al-Hadi", "Dr. Abdulhameed Al-Yadumi"],
        admission_qualifications=["High School Degree (Scientific Section) with required minimum score"],
        last_approval_date=datetime.date(2024, 1, 15),
        introduction=intro_text,
        mission=prog_mission
    )

    print("15. Creating Reference Programs & Objectives in app2 (Table 6)...")
    ref_acm = ReferenceProgram.objects.create(
        program_specification_id=prog_spec,
        university_name="ACM / IEEE Computer Society",
        faculty="Computing Curricula",
        department="Information Technology",
        country="USA",
        program_accrediting_body="Association for Computing Machinery (ACM), IEEE Computer Society",
        url="https://www.acm.org/education/curricula-recommendations",
        degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
        reference_type=ReferenceProgram.ReferenceTypes.PROGRAMS
    )

    ref_abet = ReferenceProgram.objects.create(
        program_specification_id=prog_spec,
        university_name="ABET",
        faculty="Computing Accreditation Commission",
        department="Information Technology",
        country="USA",
        program_accrediting_body="Accreditation Board for Engineering and Technology (ABET)",
        url="https://www.abet.org/accreditation/",
        degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
        reference_type=ReferenceProgram.ReferenceTypes.BODIES
    )

    ref_caqa = ReferenceProgram.objects.create(
        program_specification_id=prog_spec,
        university_name="CAQA-Yemen",
        faculty="Council for Accreditation & Quality Assurance",
        department="National Academic Reference Standards (NARS)",
        country="Yemen",
        program_accrediting_body="CAQA Yemen",
        url="https://caqa.gov.ye",
        degree_type=ReferenceProgram.DegreeTypes.BACHELORS_DEGREE,
        reference_type=ReferenceProgram.ReferenceTypes.NARS
    )

    ref_objs = [
        (ref_acm, "Provide students with core computing foundation and pervasive IT themes.", 1),
        (ref_acm, "Emphasize user advocacy, system administration, and network management.", 2),
        (ref_abet, "Analyze a complex computing problem and apply principles of computing.", 1),
        (ref_abet, "Design, implement, and evaluate a computing-based solution to meet requirements.", 2),
        (ref_caqa, "Meet the national academic standards for IT undergraduate programs in Yemen.", 1)
    ]
    for r_prog, o_text, order in ref_objs:
        ReferenceObjective.objects.create(
            reference_program_id=r_prog,
            objective_text=o_text,
            objective_order=order
        )

    # Learning Outcomes in app2
    lo_acm = LearningOutcomes.objects.create(reference_program_id=ref_acm)
    lo_abet = LearningOutcomes.objects.create(reference_program_id=ref_abet)
    lo_caqa = LearningOutcomes.objects.create(reference_program_id=ref_caqa)

    lo_map_a = LearningOutcomesLinkingMapping.objects.create(
        final_version="Knowledge & Understanding: Strong foundation in IT, mathematics, networks and software systems."
    )
    lo_map_a.course_id.add(lo_acm, lo_caqa)

    lo_map_b = LearningOutcomesLinkingMapping.objects.create(
        final_version="Intellectual Skills: Identifying user needs, problem solving and analyzing system architecture."
    )
    lo_map_b.course_id.add(lo_abet, lo_caqa)

    lo_map_c = LearningOutcomesLinkingMapping.objects.create(
        final_version="Professional & Practical Skills: Designing, implementing and administering secure IT infrastructures."
    )
    lo_map_c.course_id.add(lo_acm, lo_abet)

    lo_map_d = LearningOutcomesLinkingMapping.objects.create(
        final_version="Transferable Skills: Lifelong learning, teamwork, communication and professional ethics."
    )
    lo_map_d.course_id.add(lo_acm, lo_caqa)

    # Graduate Specifications in app2
    for ga in GraduateAttribute.objects.filter(academic_program_id=program):
        gs = GraduateSpecification.objects.create(
            program_specification_id=prog_spec,
            title=ga.attribute_name,
            description=ga.description
        )
        gs.learning_outcomes_linking_id.add(lo_map_a, lo_map_b, lo_map_c, lo_map_d)

    # app2 Domain & Courses Linking & MappingPILOsWithCourse
    app2_dom_it = App2Domain.objects.create(domain_name="Information Technology Core")
    app2_dom_net = App2Domain.objects.create(domain_name="Networks & Security")
    app2_dom_sw = App2Domain.objects.create(domain_name="Software & Databases")

    # Sample linking for app2 models
    for code in ["IT1117", "IT1211", "IT2112", "IT2241", "IT3151", "IT3171", "IT4183"]:
        c = created_courses.get(code)
        if c:
            ref_c = RefCourse.objects.create(
                reference_program_id=ref_acm,
                course_name=c.course_name,
                theory_hours=c.lecture_hours,
                practical_hours=c.practical_hours,
                training_hours=0,
                courses_types=RefCourse.CourseTypes.MANDATORY
            )
            cl = CoursesLinking.objects.create(
                domain_id=app2_dom_it,
                final_course_name=c.course_name
            )
            cl.course_id.add(ref_c)

            # Map with Learning Outcomes
            MappingPILOsWithCourse.objects.create(
                learning_outcomes_linking_id=lo_map_a,
                courses_linking_id=cl,
                level=MappingPILOsWithCourse.Level.INTRODUCTORY if "1" in code else (
                    MappingPILOsWithCourse.Level.INTERMEDIATE if "2" in code or "3" in code else MappingPILOsWithCourse.Level.ADVANCED
                )
            )

    print("Seeding completed successfully!")

if __name__ == "__main__":
    run_seed()
