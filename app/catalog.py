"""Built-in catalogue for PDA College of Engineering, CSE department.

Subjects come from the official schemes of teaching published on pdacek.ac.in
(22 Series). Where the college site has no scheme (CSE V-VIII 22 Series and the
new 25 Series III semester), the subjects are taken from the department's own
subject-teacher allotment sheet of 7 Oct 2026 and marked ``verify``.

Faculty: the department web page (teaching and non-teaching staff), merged with
the names on the allotment sheet. Short names are the names used on the sheet.
"""
from __future__ import annotations

SITE = "https://pdacek.ac.in"

# (code, name, short, L, T, P, type)
_NCMC = lambda n: [  # noqa: E731
    (f"22NS{n}", "National Service Scheme (NSS)", "NSS", 0, 0, 2, "NCMC"),
    (f"22PE{n}", "Physical Education (PE) and Sports", "PE-SPORTS", 0, 0, 2, "NCMC"),
    (f"22YO{n}", "Yoga and Meditation", "YOGA", 0, 0, 2, "NCMC"),
]

SCHEMES: list[dict] = [
    # ------------------------------------------------------------ 25 Series
    {
        "series": "25", "branch": "CSE & CSD", "sem": 3, "verify": True,
        "source": "Department subject-teacher allotment sheet, 7 Oct 2026 (scheme not yet on the college website; L-T-P read from the timetable)",
        "subjects": [
            ("CSMAT301", "Probability Theory and Optimization Techniques", "MATHS", 3, 0, 0, "BSC"),
            ("CSDS0302", "Digital System Design and Organisation", "DSDO", 3, 0, 2, "IPCC"),
            ("CSOOP303", "Object Oriented Programming with Java", "OOPS", 3, 2, 0, "IPCC"),
            ("CSOSS304", "Operating System", "OS", 3, 0, 0, "PCC"),
            ("CSDSC305", "Data Structures", "DSC", 3, 0, 0, "PCC"),
            ("CSDCSL306", "Data Structures Lab", "DSL", 0, 0, 2, "PCCL"),
            ("CSDAEL307A", "Project Management with Git", "PMG", 0, 0, 2, "AEC"),
            ("CGDVP307B", "Data Visualization using Python", "DVP", 0, 0, 2, "AEC"),
            ("CSPMGL307C", "Data Analytics with Excel", "DAE", 0, 0, 2, "AEC"),
            ("CSPRJ358", "Community Project / Societal Project", "CP", 0, 0, 2, "PROJ"),
            ("KKNSS309", "National Service Scheme (NSS)", "NSS", 0, 0, 2, "NCMC"),
            ("KKPED309", "Physical Education (PE) Sports", "PE-SPORTS", 0, 0, 2, "NCMC"),
        ],
    },
    # ------------------------------------------------------------ 22 Series CSE
    {
        "series": "22", "branch": "CSE", "sem": 3, "verify": False,
        "source": f"{SITE}/img/pdf/cse/syllabus/CSE-III_SEMESTER-22_Series.pdf",
        "subjects": [
            ("22MATS31", "Engineering Mathematics-III for Computer Science Engineering Stream", "MATHS", 3, 0, 0, "BSC"),
            ("22CS32", "Analog and Digital Electronics", "ADE", 3, 0, 2, "IPCC"),
            ("22CS33", "Object Oriented Programming with JAVA", "OOPJ", 3, 0, 2, "IPCC"),
            ("22CS34", "Data Structures", "DS", 3, 0, 0, "PCC"),
            ("22CSL35", "Data Structures Lab", "DSL", 0, 0, 2, "PCCL"),
            ("22CS36A", "Operating System", "OS", 3, 0, 0, "ESC"),
            ("22UHV37", "Social Connect and Responsibility", "SCR", 0, 0, 2, "UHV"),
            ("22CSAE381", "Mastering Microsoft Office", "MSO", 0, 0, 2, "AEC"),
            *_NCMC(39),
        ],
    },
    {
        "series": "22", "branch": "CSE", "sem": 4, "verify": False,
        "source": f"{SITE}/img/pdf/cse/syllabus/CSE-IV_SEMESTER-22_Series.pdf",
        "subjects": [
            ("22CS41", "Microprocessors and Microcontrollers", "MPMC", 3, 0, 0, "PCC"),
            ("22CS42", "Database Management Systems", "DBMS", 3, 0, 2, "IPCC"),
            ("22CS43", "Analysis and Design of Algorithms", "ADA", 3, 0, 2, "IPCC"),
            ("22CSL44", "Microprocessors and Microcontrollers Lab", "MPMCL", 0, 0, 2, "PCCL"),
            ("22CS45A", "Finite Automata and Formal Languages", "FAFL", 3, 0, 0, "ESC"),
            ("22BSC46", "Biology for Engineers", "BIO", 3, 0, 0, "BSC"),
            ("22UHV47", "Universal Human Values", "UHV", 0, 2, 0, "UHV"),
            ("22CSAE481", "Web Application Development", "WAD", 0, 0, 2, "AEC"),
            *_NCMC(49),
        ],
    },
    {
        "series": "22", "branch": "CSE", "sem": 5, "verify": True,
        "source": "Allotment sheet 7 Oct 2026 + CSD V sem scheme (the CSE V-VI scheme link on the college site is broken)",
        "subjects": [
            ("22CS51", "Software Engineering and Testing", "SET", 4, 0, 0, "PCC"),
            ("22CS52", "Computer Networks", "CN", 3, 0, 2, "IPCC"),
            ("22CS53", "Artificial Intelligence and Machine Learning", "AIML", 4, 0, 0, "PCC"),
            ("22CSL54", "Artificial Intelligence and Machine Learning Lab", "AIMLL", 0, 0, 2, "PCCL"),
            ("22CS552", "Design of IoT", "IOT", 3, 0, 0, "PEC"),
            ("22CSMP56", "Mini Project", "MP", 0, 0, 4, "PROJ"),
            ("22RMI57", "Research Methodology and IPR", "RMIPR", 3, 0, 0, "AEC"),
            ("22ES58", "Environmental Studies", "EVS", 2, 0, 0, "BSC"),
            ("22NS59", "National Service Scheme (NSS)", "NSS", 0, 0, 2, "NCMC"),
        ],
    },
    {
        "series": "22", "branch": "CSE", "sem": 7, "verify": True,
        "source": "Allotment sheet 7 Oct 2026 + CSD VII sem scheme (CSE VII-VIII scheme not on the college site)",
        "subjects": [
            ("22CS71", "Big Data Analytics", "BDA", 3, 0, 2, "IPCC"),
            ("22CS72", "Ethical Hacking", "EH", 3, 0, 2, "IPCC"),
            ("22CS73", "Cloud Computing", "CC", 4, 0, 0, "PCC"),
            ("22CS741", "Generative AI", "GAI", 3, 0, 0, "PEC"),
            ("22CS742", "Deep Learning", "DL", 3, 0, 0, "PEC"),
            ("22CS743", "Blockchain", "BCT", 3, 0, 0, "PEC"),
            ("22CSOE751", "Introduction to Cloud Computing", "OE-ICC", 3, 0, 0, "OEC"),
            ("22CGOE752", "Fundamentals of Artificial Intelligence", "OE-FAI", 3, 0, 0, "OEC"),
            ("22CS76", "Major Project Phase-II", "PROJ", 0, 0, 12, "PROJ"),
        ],
    },
    # ------------------------------------------------------------ 22 Series CSD
    {
        "series": "22", "branch": "CSD", "sem": 3, "verify": False,
        "source": f"{SITE}/img/pdf/csd/syllabus/CSD-III_sem-_2025-2026.pdf",
        "subjects": [
            ("22MATS31", "Engineering Mathematics-III for Computer Science Engineering Stream", "MATHS", 3, 0, 0, "BSC"),
            ("22CG32", "Digital System Design", "DSD", 3, 0, 2, "IPCC"),
            ("22CG33", "Object Oriented Programming with JAVA", "OOPJ", 3, 0, 2, "IPCC"),
            ("22CG34", "Data Structures", "DS", 3, 0, 0, "PCC"),
            ("22CGL35", "Data Structures Lab", "DSL", 0, 0, 2, "PCCL"),
            ("22CG36A", "Operating System", "OS", 3, 0, 0, "ESC"),
            ("22UHV37", "Social Connect and Responsibility", "SCR", 0, 0, 2, "UHV"),
            ("22CGAE381", "Mastering Microsoft Office", "MSO", 0, 0, 2, "AEC"),
            ("22CGAE382", "Data Visualization using Python", "DVP", 0, 0, 2, "AEC"),
            *_NCMC(39),
        ],
    },
    {
        "series": "22", "branch": "CSD", "sem": 4, "verify": False,
        "source": f"{SITE}/img/pdf/csd/syllabus/CSD-IV_sem-2025-2026.pdf",
        "subjects": [
            ("22CG41", "Microprocessors and Microcontrollers", "MPMC", 3, 0, 0, "PCC"),
            ("22CG42", "Database Management System", "DBMS", 3, 0, 2, "IPCC"),
            ("22CG43", "Analysis and Design of Algorithms", "ADA", 3, 0, 2, "IPCC"),
            ("22CGL44", "Microprocessors and Microcontrollers Lab", "MPMCL", 0, 0, 2, "PCCL"),
            ("22CG45A", "Finite Automata and Formal Languages", "FAFL", 3, 0, 0, "ESC"),
            ("22BSC46", "Biology for Engineers", "BIO", 3, 0, 0, "BSC"),
            ("22UHV47", "Universal Human Values", "UHV", 0, 2, 0, "UHV"),
            ("22CGAE481", "Web Application Development", "WAD", 0, 0, 2, "AEC"),
            ("22CGAE482", "Mobile Application Development", "MAD", 0, 0, 2, "AEC"),
            *_NCMC(49),
        ],
    },
    {
        "series": "22", "branch": "CSD", "sem": 5, "verify": False,
        "source": f"{SITE}/img/pdf/csd/syllabus/CSD_-_V_VI_sem-_2025-26.pdf",
        "subjects": [
            ("22CG51", "Software Engineering and Project Management", "SEPM", 4, 0, 0, "PCC"),
            ("22CG52", "Computer Networks", "CN", 3, 0, 2, "IPCC"),
            ("22CG53", "Artificial Intelligence and Machine Learning", "AIML", 4, 0, 0, "PCC"),
            ("22CGL54", "Artificial Intelligence and Machine Learning Lab", "AIMLL", 0, 0, 2, "PCCL"),
            ("22CG551", "System Software and Compiler Design", "SSCD", 3, 0, 0, "PEC"),
            ("22CG552", "Design of IoT System", "IOT", 3, 0, 0, "PEC"),
            ("22CG553", "Virtual and Augmented Reality", "VAR", 3, 0, 0, "PEC"),
            ("22CG554", "Robotic Process Automation", "RPA", 3, 0, 0, "PEC"),
            ("22CGMP56", "Mini Project", "MP", 0, 0, 4, "PROJ"),
            ("22RMI57", "Research Methodology and IPR", "RMIPR", 3, 0, 0, "AEC"),
            ("22ES58", "Environmental Studies", "EVS", 2, 0, 0, "BSC"),
            ("22NS59", "National Service Scheme (NSS)", "NSS", 0, 0, 2, "NCMC"),
        ],
    },
    {
        "series": "22", "branch": "CSD", "sem": 6, "verify": False,
        "source": f"{SITE}/img/pdf/csd/syllabus/CSD_-_V_VI_sem-_2025-26.pdf",
        "subjects": [
            ("22HU61", "Entrepreneurship, Management and Finance", "EMF", 3, 0, 0, "HSMS"),
            ("22CG62", "Digital Image Processing", "DIP", 4, 0, 0, "PCC"),
            ("22CG631", "Visual Design and Communication", "VDC", 3, 0, 0, "PEC"),
            ("22CG632", "Human Computer Interaction", "HCI", 3, 0, 0, "PEC"),
            ("22CG633", "Object Oriented Modelling and Design", "OOMD", 3, 0, 0, "PEC"),
            ("22CG634", "Large Language Models", "LLM", 3, 0, 0, "PEC"),
            ("22CGOE641", "Digital Forensics", "OE-DF", 3, 0, 0, "OEC"),
            ("22CGOE642", "Fundamentals of Database Management Systems", "OE-DBMS", 3, 0, 0, "OEC"),
            ("22CG65", "Major Project Phase-I", "PROJ-I", 0, 0, 4, "PROJ"),
            ("22CGL66", "Digital Image Processing Lab", "DIPL", 0, 0, 2, "PCCL"),
            ("22IKSAE67", "Indian Knowledge Systems", "IKS", 1, 0, 0, "AEC"),
            ("22NS68", "National Service Scheme (NSS)", "NSS", 0, 0, 2, "NCMC"),
            ("22PE68", "Physical Education (PE) Sports and Athletics", "PE-SPORTS", 0, 0, 2, "NCMC"),
            ("22YO68", "Yoga and Meditation", "YOGA", 0, 0, 2, "NCMC"),
        ],
    },
    {
        "series": "22", "branch": "CSD", "sem": 7, "verify": False,
        "source": f"{SITE}/img/pdf/csd/syllabus/CSD-VII-VIII_sem_-2025-26.pdf",
        "subjects": [
            ("22CG71", "Web Development using Django", "DJANGO", 3, 0, 2, "IPCC"),
            ("22CG72", "Web Application Security", "WAS", 3, 0, 2, "IPCC"),
            ("22CG73", "Cloud Computing", "CC", 4, 0, 0, "PCC"),
            ("22CG741", "Generative AI", "GAI", 3, 0, 0, "PEC"),
            ("22CG742", "Deep Learning", "DL", 3, 0, 0, "PEC"),
            ("22CG743", "Metaverse", "META", 3, 0, 0, "PEC"),
            ("22CG744", "DevOps", "DEVOPS", 3, 0, 0, "PEC"),
            ("22CGOE751", "Data Science with Python", "OE-DSP", 3, 0, 0, "OEC"),
            ("22CGOE752", "Fundamentals of Artificial Intelligence", "OE-FAI", 3, 0, 0, "OEC"),
            ("22CGP76", "Major Project Phase-II", "PROJ", 0, 0, 12, "PROJ"),
        ],
    },
    {
        "series": "22", "branch": "CSD", "sem": 8, "verify": False,
        "source": f"{SITE}/img/pdf/csd/syllabus/CSD-VII-VIII_sem_-2025-26.pdf",
        "subjects": [
            ("22CG81X", "Professional Elective-IV (Online Courses - NPTEL)", "PE-IV", 3, 0, 0, "PEC"),
            ("22CGOE82X", "Open Elective-III (Online Courses)", "OE-III", 3, 0, 0, "OEC"),
            ("22CGINT83", "Internship (Industry / Research), 14-20 weeks", "INT", 0, 0, 12, "INT"),
        ],
    },
]

# Faculty: (full name, short name used on the allotment sheet, cadre, designation, department)
FACULTY: list[tuple[str, str, str, str, str]] = [
    ("Dr. Shridevi Soma", "Shridevi", "Professor", "Professor & Head", "CSE"),
    ("Dr. Suvarna Nandyal", "Suvarna", "Professor", "Professor", "CSE"),
    ("Dr. Jayashree Agarkhed", "Jayashree A", "Professor", "Professor", "CSE"),
    ("Dr. Anita Harsoor", "Anita", "Professor", "Professor", "CSE"),
    ("Dr. Anuradha T.", "Anuradha T", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Amareshwari Patil", "Amareshwari", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Radha B. K.", "Radha B", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Priyadarshini C. Patil", "Priyadarshini", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Shailaja S.", "Shailaja", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Sayyada Fahmeeda", "Sayyada", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Shilpa Mangshetty", "Shilpa", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Sharanabasappa Gandage", "Sharanabasappa", "Associate Professor", "Associate Professor", "CSE"),
    ("Dr. Soumya M Anakal", "Soumya A", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Sri. Santosh K Bandak", "Santosh B", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Smt. Rekha S Patil", "Rekha Patil", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Sri. Udayshankar B.", "Udayshankar", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Smt. Poorvika Harsoor", "Poorvika", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Dr. Smitha Padashetty", "Smitha", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Dr. Sudha V Pareddy", "Sudha", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Miss. Pallavi Patil", "Pallavi", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Dr. Pooja Aspalli", "Pooja A", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Dr. Chetankumar Kalaskar", "Chetan K", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Sri. Satishkumar Harsoor", "Satish", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Amar Chinti", "Amar C", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Pooja Bhusare", "Pooja B", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Pankaj R Chapparbandi", "Pankaj C", "Assistant Professor", "Assistant Professor", "CSE"),
    # on the 7 Oct 2026 allotment sheet, not yet on the website
    ("Prof. Rameshwari", "Rameshwari", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Bhagyashree", "Bhagyashree", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Vaibhavi K", "Vaibhavi K", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Spoorty", "Spoorty", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Shivani", "Shivani", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Sushmita P", "Sushmita", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Neha P", "Neha P", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Priyanka N", "Priyanka N", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Nagalaxmi", "Nagalaxmi", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Shradha K", "Shradha", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Rajeshwari", "Rajeshwari", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Prashant", "Prashant", "Assistant Professor", "Assistant Professor", "CSE"),
    # on the I sem 2026-27 timetable (Programming in C, IDT, ESC-I Essentials of IT)
    ("Prof. Revati Soma", "Revati S", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Mahananda H", "Mahananda", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Prof. Siddaram S", "Siddaram", "Assistant Professor", "Assistant Professor", "CSE"),
    ("Dr. Afiya", "Afiya", "Assistant Professor", "Assistant Professor", "Other department (EVS)"),
    ("Prof. Pawadshetty", "Pawadshetty", "Assistant Professor", "Assistant Professor", "Other department (EVS)"),
    ("Dr. Gopichand", "Gopichand", "Assistant Professor", "Assistant Professor", "Mathematics"),
    ("Dr. Veena", "Veena", "Assistant Professor", "Assistant Professor", "Mathematics"),
    ("Dr. Umadevi", "Umadevi", "Assistant Professor", "Assistant Professor", "Mathematics"),
    # lab staff
    ("Smt. Surekha B Shivshetty", "Surekha", "Lab staff", "Programmer", "CSE"),
    ("Sri. Anand Govardhan", "Anand", "Lab staff", "Programmer", "CSE"),
    ("Sri. Khaja Moinuddin", "Khaja", "Lab staff", "Programmer", "CSE"),
    ("Smt. Renuka A Gola", "Renuka", "Lab staff", "Instructor", "CSE"),
    ("Smt. Poornima V Gugwad", "Poornima", "Lab staff", "Instructor", "CSE"),
    ("Smt. Revamma Hatti", "Revamma", "Lab staff", "Instructor", "CSE"),
    ("Smt. Jyothi G", "Jyothi", "Lab staff", "Instructor", "CSE"),
    ("Smt. Pushpa", "Pushpa", "Lab staff", "Instructor", "CSE"),
    ("Smt. Anuradha K", "Anuradha K", "Lab staff", "Instructor", "CSE"),
    ("Smt. Revati", "Revati", "Lab staff", "Instructor", "CSE"),
    ("Mr. Vishal", "Vishal", "Lab staff", "Instructor", "CSE"),
    ("Sri. Vivekanand", "Vivekanand", "Lab staff", "Instructor", "CSE"),
]

SOURCE_FACULTY = f"{SITE}/department-computer-science-and-engineering.php (and allotment sheet 7 Oct 2026)"


def catalog_json() -> dict:
    return {
        "schemes": [
            {
                "id": f"{s['series']}-{s['branch']}-{s['sem']}",
                "series": s["series"],
                "branch": s["branch"],
                "sem": s["sem"],
                "verify": s["verify"],
                "source": s["source"],
                "subjects": [
                    {"code": c, "name": n, "short": sh, "L": L, "T": T, "P": P, "type": ty}
                    for c, n, sh, L, T, P, ty in s["subjects"]
                ],
            }
            for s in SCHEMES
        ],
        "faculty": [
            {"name": n, "short": sh, "cadre": cad, "designation": des, "department": dep} for n, sh, cad, des, dep in FACULTY
        ],
        "faculty_source": SOURCE_FACULTY,
    }
