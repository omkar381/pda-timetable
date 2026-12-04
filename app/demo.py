"""Demo data: PDA College CSE & CSD, odd semester 2026-27.

Typed by eye from phone photos of the printed final timetable and the
7 Oct 2026 subject-teacher allotment sheet, so it must be verified on paper.
``demo_raw_rows`` reproduces the hand-made final timetable so the checker can
be shown on it.
"""
from __future__ import annotations

import re

from .catalog import FACULTY
from .models import (
    Allotment,
    Combined,
    Duty,
    LabItem,
    Period,
    RawRow,
    Room,
    Section,
    Settings,
    Subject,
    Teacher,
    TermData,
)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


HALLS = ["LH12", "LH13", "LH14", "LH20", "LH21", "LH22", "LH24", "LH25", "LH26", "LH27", "LH28"]
LABS = {
    "L1": "Right wing new centre",
    "L2": "Left wing",
    "L3": "Old centre lab",
    "L4": "Cybersecurity lab",
    "L5": "CSD lab 1",
    "L6": "CSD lab 2",
}

# code, name, short, L, T, P
SUBJECTS = [
    ("CSMAT301", "Probability Theory and Optimization Techniques", "MATHS", 3, 0, 0),
    ("CSDS0302", "Digital System Design and Organisation", "DSDO", 3, 0, 2),
    ("CSOOP303", "Object Oriented Programming with Java", "OOPS", 3, 2, 0),
    ("CSOSS304", "Operating System", "OS", 3, 0, 0),
    ("CSDSC305", "Data Structures", "DSC", 3, 0, 0),
    ("CSDCSL306", "Data Structures Lab", "DSL", 0, 0, 2),
    ("CSDAEL307A", "Project Management with Git", "PMG", 0, 0, 2),
    ("CSPMGL307C", "Data Analytics with Excel", "DAE", 0, 0, 2),
    ("CGDVP307B", "Data Visualization using Python", "DVP", 0, 0, 2),
    ("CSPRJ358", "Community / Societal Project", "CP", 0, 0, 2),
    ("22CS51", "Software Engineering and Testing", "SET", 4, 0, 0),
    ("22CS52", "Computer Networks", "CN", 3, 0, 2),
    ("22CS53", "Artificial Intelligence and Machine Learning", "AIML", 4, 0, 0),
    ("22CSL54", "AI and ML Lab", "AIMLL", 0, 0, 2),
    ("22CS552", "Design of IoT", "IOT", 3, 0, 0),
    ("22RMI57", "Research Methodology and IPR", "RMIPR", 3, 0, 0),
    ("22ES58", "Environmental Studies", "EVS", 2, 0, 0),
    ("22CG51", "Software Engineering and Project Management", "SEPM", 4, 0, 0),
    ("22CG52", "Computer Networks (CSD)", "CN-G", 3, 0, 2),
    ("22CG53", "Artificial Intelligence and Machine Learning (CSD)", "AIML-G", 4, 0, 0),
    ("22CGL54", "AI and ML Lab (CSD)", "AIMLL-G", 0, 0, 2),
    ("22CG552", "Design of IoT (CSD)", "IOT-G", 3, 0, 0),
    ("22CS71", "Big Data Analytics", "BDA", 3, 0, 2),
    ("22CS72", "Ethical Hacking", "EH", 3, 0, 2),
    ("22CS73", "Cloud Computing", "CC", 4, 0, 0),
    ("22CG71", "Web Development using Django", "DJ", 3, 0, 2),
    ("22CG72", "Web Application Security", "WAS", 3, 0, 2),
    ("22CG73", "Cloud Computing (CSD)", "CC-G", 4, 0, 0),
    ("22CS74X", "Professional Elective (GenAI / DL / Blockchain)", "PE", 3, 0, 0),
    ("22CG742", "Deep Learning (CSD elective)", "PE-DL", 3, 0, 0),
    ("22XXOE75X", "Open Elective", "OE", 3, 0, 0),
    # I sem (CS stream), from the Vice Principal's timetable with effect from 07.09.2026
    ("CSMAT101", "Calculus and Linear Algebra", "MATHS-I", 3, 0, 2),
    ("CSPHY102", "Quantum Physics and Applications", "PHY", 3, 0, 2),
    ("CSCED103", "Computer Aided Engineering Drawing", "CAED", 2, 0, 2),
    ("KKXXX104X", "Engineering Science Course - I (basket)", "ESC-I", 3, 0, 0),
    ("CSPOC105", "Programming in C", "POC", 3, 0, 0),
    ("KKSSC106", "Soft Skills", "SS", 1, 0, 0),
    ("CSPOCL107", "Programming in C Lab", "POCL", 0, 0, 2),
    ("KKIDT158", "Innovation and Design Thinking Lab", "IDT", 0, 0, 2),
    ("KKKSK109", "Samskritika / Balake Kannada", "KAN", 1, 0, 0),
]

# Teachers per section (lab teachers are "<SUBJECT>L"), from the 7 Oct 2026 sheet.
WHO = {
    "3A": dict(MATHS="Gopichand", DSDO="Nagalaxmi", OOPS="Rameshwari", OS="Shailaja", DSC="Radha B", DSDOL="Nagalaxmi/Anand", DSLL="Radha B/Anand", PMGL="Priyanka N/Surekha", CPL="Sayyada"),
    "3B": dict(MATHS="Veena", DSDO="Shradha", OOPS="Anuradha T", OS="Rajeshwari", DSC="Anita", DSDOL="Shradha/Poornima", DSLL="Anita/Renuka", PMGL="Nagalaxmi/Vishal", CPL="Soumya A"),
    "3C": dict(MATHS="Suvarna", DSDO="Shivani", OOPS="Shilpa", OS="Vaibhavi K", DSC="Shailaja", DSDOL="Shivani/Anand", DSLL="Shailaja/Poornima", DAEL="Shradha/Vishal", CPL="Shilpa"),
    "3D": dict(MATHS="Umadevi", DSDO="Satish", OOPS="Udayshankar", OS="Bhagyashree", DSC="Pooja A", DSDOL="Satish/Pushpa", DSLL="Pooja A/Pushpa", DAEL="Vaibhavi K/Vivekanand", CPL="Rekha Patil"),
    "3E": dict(MATHS="", DSDO="Spoorty", OOPS="Rajeshwari", OS="Priyadarshini", DSC="Shilpa", DSDOL="Spoorty/Jyothi", DSLL="Shilpa/Revamma", DVPL="Vaibhavi K/Vishal", CPL="Sharanabasappa"),
    "5A": dict(SET="Soumya A", CN="Pooja A", AIML="Spoorty", IOT="Rameshwari", RMIPR="Amar C", EVS="Afiya", CNL="Pooja A/Anuradha K", AIMLLL="Spoorty/Revamma"),
    "5B": dict(SET="Bhagyashree", CN="Soumya A", AIML="Sushmita", IOT="Sharanabasappa", RMIPR="Smitha", EVS="Afiya", CNL="Soumya A/Jyothi", AIMLLL="Sushmita/Surekha"),
    "5C": dict(SET="Vaibhavi K", CN="Sayyada", AIML="Pankaj C", IOT="Chetan K", RMIPR="Rameshwari", EVS="Pawadshetty", CNL="Sayyada/Jyothi", AIMLLL="Pankaj C/Anuradha K"),
    "5D": dict(SET="Rameshwari", CN="Amareshwari", AIML="Shivani", IOT="Vaibhavi K", RMIPR="Sushmita", EVS="Pawadshetty", CNL="Amareshwari/Vishal", AIMLLL="Shivani/Poornima"),
    "5E": dict(SEPM="Amar C", **{"CN-G": "Prashant", "AIML-G": "Neha P", "IOT-G": "Rajeshwari", "CN-GL": "Prashant/Vivekanand", "AIMLL-GL": "Neha P/Pushpa"}, RMIPR="Satish", EVS="Pawadshetty"),
    "7A": dict(BDA="Chetan K", EH="Prashant", CC="Pankaj C", BDAL="Chetan K/Revati", EHL="Prashant/Vishal"),
    "7B": dict(BDA="Sudha", EH="Smitha", CC="Poorvika", BDAL="Sudha/Pushpa", EHL="Smitha/Renuka"),
    "7C": dict(BDA="Bhagyashree", EH="Amar C", CC="Sudha", BDAL="Bhagyashree/Surekha", EHL="Amar C/Jyothi"),
    "7D": dict(DJ="Pankaj C", WAS="Pallavi", **{"CC-G": "Priyanka N"}, DJL="Pankaj C/Anuradha K", WASL="Pallavi/Renuka"),
}

# ---------------------------------------------------------------- I sem
# First-year sections sit in the First-year Block. Only CSE staff are named for now; Maths, Physics,
# CAED (Mechanical), Soft Skills and Kannada are taught by other departments and stay blank until
# those departments are brought in.
FY = {
    # section: (home hall, strength, POC + C lab teacher, IDT teacher, roll prefix(es))
    "1A": ("FBLH01", 64, "Radha B", "Shradha", [("ACS", 64)]),
    "1B": ("FBLH02", 64, "Revati S", "Mahananda", [("BCS", 64)]),
    "1C": ("FBLH05", 64, "Jayashree A", "Shivani", [("CCS", 64)]),
    "1D": ("FBLH03", 64, "Pooja B", "Priyanka N", [("DCS", 64)]),
    "1E": ("FBLH06", 51, "Mahananda", "Revati S", [("ECG", 42), ("ECS", 9)]),
}
FY_HALLS = ["FBLH01", "FBLH02", "FBLH03", "FBLH05", "FBLH06"]
FY_LABS = {"PHY-LAB": ("Physics lab (first year)", 36, False), "FY-CLAB": ("C programming lab (first year)", 36, False),
           "MATHS-LAB": ("Maths lab (first year)", 70, False), "CAED-HALL": ("CAED drawing hall (Mechanical)", 70, False)}
FY_LECTURES = [("MATHS-I", 3), ("PHY", 3), ("CAED", 2), ("POC", 3), ("SS", 1), ("KAN", 1)]
FY_LIBRARY = {"1A": 3, "1B": 3, "1C": 4, "1D": 3, "1E": 3}
ESC_IT = "Neha P/Spoorty/Shivani/Siddaram"  # ESC-I "Essentials of IT" batches B1-B4 (CSE dept)

# CSE staff who teach first-year sections of OTHER departments (Vice Principal's I sem timetable,
# 07.09.2026). Times are fixed by that timetable, so ours is planned around them.
# (teacher short, subject, class, room, kind, periods, [(day, period)...], note)  day 0 = Mon, period 0 = I
FY_DUTIES = [
    ("Priyadarshini", "Programming in C", "I sem F (ISE)", "FB LH02/03/06", "lecture", 1, [(1, 2), (2, 1), (3, 1)], ""),
    ("Priyadarshini", "Programming in C lab", "I sem F (ISE)", "First-year C lab", "lab", 2, [(4, 2), (5, 2)], "F2 on Fri, F1 on Sat"),
    ("Neha P", "IDT lab", "I sem F (ISE)", "FBLH07", "lab", 2, [(0, 5)], ""),
    ("Priyanka N", "Programming in C lab", "I sem H (AI&ML)", "First-year C lab", "lab", 1, [(3, 4)], "H2; the sheet says 1:15 to 3:15"),
    ("Priyanka N", "Programming in C lab", "I sem H (AI&ML)", "First-year C lab", "lab", 2, [(4, 5)], "H1"),
    ("Shridevi", "Programming in C", "I sem I (AI&DS, CSE)", "FB LH07/08", "lecture", 1, [(1, 3), (3, 3), (5, 0)], ""),
    ("Shridevi", "Programming in C lab", "I sem I (AI&DS, CSE)", "First-year C lab", "lab", 2, [(2, 5), (3, 5)], "I2 on Wed, I1 on Thu"),
    ("Nagalaxmi", "IDT lab", "I sem I (AI&DS, CSE)", "FBLH08", "lab", 2, [(5, 2)], ""),
    ("Neha P", "Introduction to C", "I sem J (E&CE)", "MBLH54", "lecture", 1, [(0, 1), (1, 3), (4, 2)], ""),
    ("Neha P", "Introduction to C lab", "I sem J (E&CE)", "Digital Library", "lab", 2, [(1, 0), (2, 0)], "J2 on Tue, J1 on Wed"),
    ("Pooja B", "Introduction to C", "I sem K (E&CE)", "MBLH55", "lecture", 1, [(0, 1), (1, 2), (3, 3)], ""),
    ("Pooja B", "Introduction to C lab", "I sem K (E&CE)", "Digital Library", "lab", 2, [(4, 0), (5, 0)], "K2 on Fri, K1 on Sat"),
    ("Sushmita", "Introduction to AI", "I sem K (E&CE)", "MBLH55", "lecture", 1, [(0, 3), (3, 2), (5, 3)], ""),
    ("Sushmita", "Introduction to C", "I sem L (E&CE, EIE, EEE)", "MBLH55/54", "lecture", 1, [(2, 0), (4, 2), (5, 1)], ""),
    ("Sushmita", "Introduction to C lab", "I sem L (E&CE, EIE, EEE)", "Digital Library", "lab", 2, [(1, 2), (2, 2)], "L2 on Tue, L1 on Wed"),
    ("Poorvika", "Introduction to C", "I sem M (EEE)", "MB Bosch Centre", "lecture", 1, [(0, 3), (2, 0), (3, 0)], ""),
    ("Poorvika", "Introduction to C lab", "I sem M (EEE)", "Digital Library", "lab", 2, [(4, 2), (5, 2)], "M2 on Fri, M1 on Sat"),
    ("Mahananda", "Introduction to C", "I sem N (Civil)", "MBIP01", "lecture", 1, [(1, 2), (3, 2), (5, 0)], ""),
    ("Mahananda", "Introduction to C lab", "I sem N (Civil)", "Digital Library", "lab", 2, [(0, 0), (3, 0)], "N2 on Mon, N1 on Thu"),
    ("Priyanka N", "Introduction to C", "I sem O (Civil)", "MB LH54/55", "lecture", 1, [(2, 0), (4, 0), (5, 3)], ""),
    ("Priyanka N", "Introduction to C lab", "I sem O (Civil)", "Digital Library", "lab", 2, [(0, 2), (3, 2)], "O2 on Mon, O1 on Thu"),
    ("Rekha Patil", "Introduction to C", "I sem P (Civil, CCT)", "MBIP11", "lecture", 1, [(0, 1), (1, 0), (4, 3)], ""),
    ("Rekha Patil", "Introduction to C lab", "I sem P (Civil, CCT)", "Digital Library", "lab", 2, [(0, 5), (1, 5)], "P2 on Mon, P1 on Tue"),
    ("Sharanabasappa", "Introduction to C", "I sem Q (Mech)", "FBLH04", "lecture", 1, [(1, 2), (2, 0), (4, 1)], ""),
    ("Sharanabasappa", "Introduction to C lab", "I sem Q (Mech)", "Digital Library", "lab", 1, [(3, 4)], "Q2; the sheet says 1:15 to 3:15"),
    ("Sharanabasappa", "Introduction to C lab", "I sem Q (Mech)", "Digital Library", "lab", 2, [(4, 5)], "Q1"),
    ("Revati S", "Introduction to C", "I sem R (Mech, IP)", "FBLH04/08", "lecture", 1, [(1, 1), (2, 3), (5, 0)], ""),
    ("Revati S", "Introduction to C lab", "I sem R (Mech, IP)", "Digital Library", "lab", 2, [(2, 5), (3, 5)], "R2 on Wed, R1 on Thu"),
]

CADRE = {
    "Professor": ["Rekha Patil", "Sudha", "Chetan K", "Shailaja", "Sayyada"],
    "Associate Professor": ["Amareshwari", "Radha B", "Pooja A", "Anuradha T", "Smitha", "Suvarna", "Shilpa", "Anita"],
}
NON_TEACHING_LAB_STAFF = {"Anand", "Vishal", "Surekha", "Renuka", "Poornima", "Pushpa", "Jyothi", "Revamma", "Revati", "Anuradha K", "Vivekanand"}

LECTURES = {
    3: [("MATHS", 3), ("DSDO", 3), ("OOPS", 3), ("OS", 3), ("DSC", 3)],
    5: [("SET", 4), ("CN", 3), ("AIML", 4), ("IOT", 3), ("RMIPR", 3), ("EVS", 2)],
    "5E": [("SEPM", 3), ("CN-G", 3), ("AIML-G", 3), ("IOT-G", 3), ("RMIPR", 3), ("EVS", 2)],
    7: [("BDA", 3), ("EH", 3), ("CC", 4)],
    "7D": [("DJ", 3), ("WAS", 3), ("CC-G", 4)],
}
LAB_GROUPS = {
    "3A": [("DSL", "CP"), ("DSDO", "PMG")],
    "3B": [("DSL", "CP"), ("DSDO", "PMG")],
    "3C": [("DSL", "CP"), ("DSDO", "DAE")],
    "3D": [("DSL", "CP"), ("DSDO", "DAE")],
    "3E": [("DSL", "CP"), ("DSDO", "DVP")],
    "5A": [("AIMLL", "CN")],
    "5B": [("AIMLL", "CN")],
    "5C": [("AIMLL", "CN")],
    "5D": [("AIMLL", "CN")],
    "5E": [("AIMLL-G", "CN-G")],
    "7A": [("BDA", "EH")],
    "7B": [("BDA", "EH")],
    "7C": [("BDA", "EH")],
    "7D": [("DJ", "WAS")],
}
LAB_ROOMS = {
    "DSL": ["L6"], "CP": ["L5", "L2"], "DSDO": ["L5", "L1"], "PMG": ["L5", "L1", "L3"],
    "DAE": ["L5", "L1", "L3"], "DVP": ["L5", "L1", "L3"], "AIMLL": ["L2"], "AIMLL-G": ["L2"],
    "CN": ["L1", "L3"], "CN-G": ["L1", "L3"], "BDA": ["L1"], "EH": ["L4"], "DJ": ["L5"], "WAS": ["L4"],
}


def demo_data() -> TermData:
    settings = Settings(
        society="Hyderabad Karnataka Education Society's",
        institution="Poojya Doddappa Appa College of Engineering, Kalaburagi",
        affiliation="(An Autonomous Institution affiliated to VTU, Belagavi)",
        department="Department of Computer Science and Engineering [CSE & CSD]",
        term_label="Odd Semester 2026-27",
        signatures=["Time Table Coordinator", "HOD", "Principal"],
        # Saturday is a half day: no regular class after lunch (COE activities may still use it)
        closed=[[5, 4], [5, 5], [5, 6]],
        last_period_labs_only=True,
        periods=[
            Period(label="I", start="9.00", end="10.00"),
            Period(label="II", start="10.00", end="11.00", break_after="short"),
            Period(label="III", start="11.15", end="12.15"),
            Period(label="IV", start="12.15", end="1.15", break_after="long"),
            Period(label="V", start="2.15", end="3.15"),
            Period(label="VI", start="3.15", end="4.15"),
            Period(label="VII", start="4.15", end="5.15"),
        ],
    )
    rooms = [Room(id=f"r_{h.lower()}", name=h, type="lecture", capacity=72) for h in HALLS]
    # L1 and L5 take two batches at once (the college runs DSDO + PMG/DAE/DVP batches together there)
    rooms += [
        Room(id=f"r_{k.lower()}", name=k, type="lab", capacity=70 if k in ("L1", "L5") else 36, shareable=k in ("L1", "L5"), notes=v)
        for k, v in LABS.items()
    ]
    rid = {r.name: r.id for r in rooms}

    subjects = [Subject(id=f"sub_{_slug(s)}", code=c, name=n, short=s, L=L, T=T, P=P) for c, n, s, L, T, P in SUBJECTS]
    sid = {s.short: s.id for s in subjects}

    teachers = [
        Teacher(id=f"t_{_slug(short)}", name=full, short=short, cadre=cadre, designation=des, department=dep)
        for full, short, cadre, des, dep in FACULTY
    ]
    tid = {t.short: t.id for t in teachers}
    for d in WHO.values():
        for v in d.values():
            for n in v.split("/"):
                if n and n not in tid:
                    raise ValueError(f"demo teacher {n} missing from the faculty catalogue")

    def tl(s: str) -> list[str]:
        return [tid[x] for x in s.split("/") if x]

    sections = []
    # IA test halls as on the department's CIE sheets (half the class in each hall)
    test_halls = {"A": ["LH20", "LH21"], "B": ["LH22", "LH24"], "C": ["LH25", "LH26"], "D": ["LH27", "LH28"], "E": ["LH12", "LH13"]}
    next_roll: dict[str, int] = {}
    for name in WHO:
        sem = name[0]
        branch = "CSD" if name in ("5E", "7D") else "CSE"
        # sample USNs in roll order (replace with the real class lists)
        prefix = f"3PD{26 - (int(sem) + 1) // 2}{'CG' if branch == 'CSD' else 'CS'}"
        first = next_roll.get(prefix, 1)
        next_roll[prefix] = first + 60
        sections.append(Section(id=f"s_{name.lower()}", name=name, semester=sem, branch=branch, strength=60, batches=2,
                                test_rooms=[f"r_{h.lower()}" for h in test_halls[name[1]]],
                                usns=[f"{prefix}{n:03d}" for n in range(first, first + 60)]))
    rooms += [Room(id=f"r_{h.lower()}", name=h, type="lecture", capacity=72, common=False, notes="First-year Block") for h in FY_HALLS]
    rooms += [Room(id=f"r_{k.lower().replace('-', '_')}", name=k, type="lab", capacity=cap, common=common, notes=note)
              for k, (note, cap, common) in FY_LABS.items()]
    rid = {r.name: r.id for r in rooms}
    fy_sections = []
    for name, (home, strength, _poc, _idt, rolls) in FY.items():
        usns = [f"{p}{n:02d}" for p, cnt in rolls for n in range(1, cnt + 1)]
        nxt = FY_HALLS[(FY_HALLS.index(home) + 1) % len(FY_HALLS)]
        fy_sections.append(Section(id=f"s_{name.lower()}", name=name, semester="1", branch="CSD & CSE" if name == "1E" else "CSE",
                                strength=strength, batches=2, home_room=rid[home], test_rooms=[rid[home], rid[nxt]], usns=usns))
    sections = fy_sections + sections  # I sem first, as on the printed master
    secid = {s.name: s.id for s in sections}

    allot, labs = [], []
    for sec, (home, _n, poc, idt, _r) in FY.items():
        s = sec.lower()
        hall = [rid[home]]
        for short, n in FY_LECTURES:
            allot.append(Allotment(id=f"a_{s}_{_slug(short)}", section=secid[sec], subject=sid[short], kind="lecture",
                                   teachers=tl(poc) if short == "POC" else [], sessions=n, rooms=hall, max_per_day=2 if short == "CAED" else 1))
        allot += [
            Allotment(id=f"a_{s}_maths_lab", section=secid[sec], subject=sid["MATHS-I"], kind="practical", duration=2, rooms=[rid["MATHS-LAB"]]),
            Allotment(id=f"a_{s}_caed_lab", section=secid[sec], subject=sid["CAED"], kind="practical", duration=2, rooms=[rid["CAED-HALL"]]),
            Allotment(id=f"a_{s}_idt", section=secid[sec], subject=sid["IDT"], kind="practical", duration=2, teachers=tl(idt), rooms=hall),
        ]
        labs += [
            LabItem(id=f"l_{s}_phy", section=secid[sec], group="A", subject=sid["PHY"], rooms=[rid["PHY-LAB"]], duration=2),
            LabItem(id=f"l_{s}_pocl", section=secid[sec], group="A", subject=sid["POCL"], teachers=tl(poc), rooms=[rid["FY-CLAB"]], duration=2),
        ]
    for sec in WHO:
        sem = int(sec[0])
        plan = LECTURES.get(sec, LECTURES[sem])
        for short, n in plan:
            allot.append(
                Allotment(
                    id=f"a_{sec.lower()}_{_slug(short)}",
                    section=secid[sec],
                    subject=sid[short],
                    teachers=tl(WHO[sec].get(short, "")),
                    kind="lecture",
                    sessions=n,
                )
            )
        if sem == 3:
            allot.append(
                Allotment(
                    id=f"a_{sec.lower()}_oops_t",
                    section=secid[sec],
                    subject=sid["OOPS"],
                    teachers=tl(WHO[sec]["OOPS"]),
                    kind="tutorial",
                    sessions=1,
                    duration=2,
                )
            )
        for gi, pair in enumerate(LAB_GROUPS[sec]):
            for short in pair:
                labs.append(
                    LabItem(
                        id=f"l_{sec.lower()}_{_slug(short)}",
                        section=secid[sec],
                        group="AB"[gi],
                        subject=sid[short],
                        teachers=tl(WHO[sec].get(short + "L", "")),
                        rooms=[rid[r] for r in LAB_ROOMS[short]],
                        duration=2,
                    )
                )

    sat = settings.days.index("Sat")
    combined = [
        Combined(id="c_pe_7abc", name="Prof. Elective 7A-C", subject=sid["PE"], sections=[secid[s] for s in ("7A", "7B", "7C")],
                 teachers=tl("Rekha Patil/Sayyada/Anuradha T"), rooms=[rid["LH26"], rid["LH20"], rid["LH22"]], sessions=3),
        Combined(id="c_pe_7d", name="Prof. Elective 7D", subject=sid["PE-DL"], sections=[secid["7D"]],
                 teachers=tl("Pallavi"), rooms=[rid["LH21"]], sessions=3),
        Combined(id="c_oe_7", name="Open Elective 7A-D", subject=sid["OE"], sections=[secid[s] for s in ("7A", "7B", "7C", "7D")],
                 teachers=tl("Amareshwari/Nagalaxmi"), halls=2, seats_per_room=72, sessions=3),
        Combined(id="c_proj_7", name="Major Project Phase II", sections=[secid[s] for s in ("7A", "7B", "7C", "7D")],
                 duration=2, sessions=1, fixed=[[sat, 0]]),
        Combined(id="c_bluechip_7", name="Blue Chip Activity", sections=[secid[s] for s in ("7A", "7B", "7C", "7D")],
                 duration=2, sessions=1, fixed=[[sat, 2]]),
    ]
    for sec in ("3A", "3B", "3C", "3D", "3E", "5A", "5B", "5C", "5D", "5E"):
        combined.append(Combined(id=f"c_coe_{sec.lower()}", name=f"COE {sec}", sections=[secid[sec]], duration=2, sessions=2, allow_closed=True))
    # I sem: the ESC-I basket runs at the same time for every CS-stream section (fixed by the Vice Principal),
    # plus each section's library hours and Centre of Excellence blocks
    combined.append(Combined(id="c_esc_1", name="ESC-I basket (I sem)", subject=sid["ESC-I"], sections=[secid[s] for s in FY],
                             teachers=tl(ESC_IT), sessions=3, fixed=[[0, 4], [1, 4], [2, 4]]))
    for sec in FY:
        combined.append(Combined(id=f"c_lib_{sec.lower()}", name=f"Library {sec}", sections=[secid[sec]], sessions=FY_LIBRARY[sec], max_per_day=2))
        combined.append(Combined(id=f"c_coe_{sec.lower()}", name=f"COE {sec}", sections=[secid[sec]], duration=2, sessions=2))

    duties = [
        Duty(id=f"d_{i:02d}", teachers=tl(t), subject=s, group=g, where=w, kind=k, duration=n, slots=[list(x) for x in at], notes=note)
        for i, (t, s, g, w, k, n, at, note) in enumerate(FY_DUTIES, 1)
    ]
    return TermData(
        settings=settings, rooms=rooms, teachers=teachers, sections=sections, subjects=subjects,
        allotments=allot, labs=labs, combined=combined, duties=duties,
    )


# --------------------------------------------------------------- hand-made

# day -> section -> "periods:SUB@hall" or "periods:L:SUB.batch.lab+SUB.batch.lab"
HANDMADE = {
    "Mon": {
        "3A": "2:OS@20 3:MATHS@12 4:DSC@12 5:DSDO@20", "3B": "3:DSDO@13 4:OS@13",
        "3C": "1:OS@22 2:DSDO@22 34:L:DSL.1.L6+CP.2.L5 5:MATHS@12", "3D": "3:OOPS@25 4:DSC@25 56:L:DSDO.1.L5+DAE.2.L5 12:COE",
        "3E": "1:OS@25 2:DSDO@25 56:L:DSL.1.L6+CP.2.L2 34:COE", "5A": "2:CN@14 3:RMIPR@24 4:AIML@24 5:SET@24",
        "5B": "2:AIML@24 34:L:AIMLL.1.L2+CN.2.L1 56:COE", "5C": "2:RMIPR@21 5:IOT@25 34:COE", "5D": "2:CN@28 5:SET@27 6:RMIPR@27 34:COE",
        "5E": "2:IOT-G@27 3:EVS@27 4:AIML-G@27", "7A": "12:L:BDA.1.L1+EH.2.L4 5:CC@26", "7B": "2:CC@26",
        "7C": "1:BDA@12 2:CC@12 56:L:BDA.1.L1+EH.2.L4", "7D": "1:CC-G@13 2:DJ@13",
    },
    "Tue": {
        "3A": "2:OOPS@20 5:DSC@20 6:OS@20 34:COE", "3B": "12:L:DSDO.1.L1+PMG.2.L1 3:DSC@27 4:MATHS@27 56:COE",
        "3C": "34:L:DSL.2.L6+CP.1.L5 5:OS@14 6:MATHS@14 12:COE", "3D": "2:OOPS@12 3:DSDO@12 4:OS@12 5:MATHS@12 67:L:DSDO.2.L5+DAE.1.L5",
        "3E": "12:L:DSL.2.L6+CP.1.L5 34:OOPS@13 5:OS@22 6:MATHS@22", "5A": "1:AIML@24 2:RMIPR@24 34:L:AIMLL.1.L2+CN.2.L1 5:IOT@13",
        "5B": "12:L:AIMLL.2.L2+CN.1.L1 3:CN@25 4:RMIPR@25 5:SET@24 6:AIML@24", "5C": "2:SET@13 3:AIML@14 4:RMIPR@14 5:EVS@25",
        "5D": "1:EVS@22 2:CN@22 3:AIML@28 4:IOT@28", "5E": "3:EVS@24 4:SEPM@24 12:COE", "7A": "1:CC@25 2:BDA@25 56:L:BDA.2.L1+EH.1.L4",
        "7B": "2:CC@26 5:BDA@21", "7C": "1:BDA@27 2:CC@27", "7D": "1:WAS@21 2:CC-G@21 5:DJ@26",
    },
    "Wed": {
        "3A": "2:MATHS@20 34:OOPS@22 56:COE", "3B": "12:L:DSDO.2.L5+PMG.1.L5 3:DSC@26 4:DSDO@26",
        "3C": "1:DSDO@22 2:DSC@22 3:OOPS@13 4:MATHS@13 56:OOPS@12", "3D": "3:OS@12 4:OOPS@12 5:DSDO@14",
        "3E": "1:DSC@26 2:DSDO@26 3:OOPS@28 4:OS@28", "5A": "1:CN@25 2:SET@25 34:L:AIMLL.2.L2+CN.1.L1 56:COE",
        "5B": "3:CN@25 4:IOT@25 5:SET@24 6:AIML@24 7:RMIPR@24", "5C": "3:IOT@24 4:AIML@24 5:EVS@25 6:SET@25",
        "5D": "3:EVS@14 4:IOT@14 5:SET@27 67:L:AIMLL.1.L2+CN.2.L1", "5E": "3:RMIPR@27 4:AIML-G@27 5:CN-G@28",
        "7A": "1:BDA@27 2:EH@27", "7B": "1:BDA@24 2:EH@24 6:CC@20", "7C": "12:L:BDA.2.L1+EH.1.L4 3:CC@20 6:EH@22",
        "7D": "1:WAS@21 2:DJ@21 5:CC-G@13 67:L:DJ.1.L5+WAS.2.L4",
    },
    "Thu": {
        "3A": "2:OOPS@27 3:DSC@21 4:OS@21 5:DSDO@20 6:MATHS@20", "3B": "2:DSDO@14 3:DSC@26 4:OOPS@26 5:OS@13 67:L:DSL.1.L6+CP.2.L5",
        "3C": "2:OOPS@12 34:L:DSDO.1.L1+DAE.2.L1 5:OS@28", "3D": "12:OOPS@28 34:L:DSL.1.L6+CP.2.L2 5:DSC@22",
        "3E": "12:L:DSDO.2.L5+DVP.1.L5 3:DSC@28 4:OOPS@28 5:DSDO@24", "5A": "2:SET@21 3:IOT@14 4:AIML@14 56:EVS@25",
        "5B": "2:AIML@24 3:IOT@20 4:CN@20", "5C": "2:CN@22 3:SET@22 4:IOT@22 56:L:AIMLL.1.L2+CN.2.L1",
        "5D": "3:CN@24 4:RMIPR@24 5:AIML@27 6:SET@27", "5E": "2:IOT-G@25 3:RMIPR@27 4:SEPM@27 5:CN-G@26 6:AIML-G@26",
        "7A": "1:CC@26 2:BDA@26 3:EH@12", "7B": "12:L:BDA.1.L1+EH.2.L4 3:CC@25 4:BDA@25 5:EH@12",
        "7C": "1:BDA@20 2:EH@20", "7D": "34:L:DJ.2.L5+WAS.1.L4 5:CC-G@21 6:WAS@21",
    },
    "Fri": {
        "3A": "1:DSDO@26 2:OOPS@26 34:L:DSL.1.L6+CP.2.L5 56:L:DSDO.1.L5+PMG.2.L5",
        "3B": "12:L:DSL.2.L6+CP.1.L5 3:OOPS@14 4:OS@14 5:MATHS@20 67:OOPS@21",
        "3C": "12:L:DSDO.2.L1+DAE.1.L1 3:DSC@13 4:OOPS@13 5:DSDO@21", "3D": "2:OS@12 3:MATHS@12 4:DSC@12 56:COE",
        "3E": "1:OOPS@27 2:DSC@27 3:MATHS@27", "5A": "2:CN@25 3:SET@26 4:AIML@26", "5B": "34:EVS@25 5:SET@22 12:COE",
        "5C": "3:CN@21 4:AIML@21 5:SET@25 67:L:AIMLL.2.L2+CN.1.L1", "5D": "1:IOT@24 2:RMIPR@24 3:AIML@20 4:SET@20",
        "5E": "12:L:AIMLL-G.1.L2+CN-G.2.L1 3:RMIPR@24 4:SEPM@24 56:COE", "7A": "2:CC@22 3:EH@22",
        "7B": "2:EH@20 34:L:BDA.2.L1+EH.1.L4", "7C": "1:EH@21 2:CC@21",
    },
    "Sat": {
        "3A": "12:L:DSDO.2.L5+PMG.1.L5 34:L:DSL.2.L6+CP.1.?", "3B": "1:MATHS@20 2:OOPS@20 34:COE", "3C": "3:DSC@27 12:COE",
        "3D": "12:L:DSL.2.L6+CP.1.? 3:MATHS@26 4:DSDO@26", "3E": "2:MATHS@21 34:L:DSDO.1.L5+DVP.2.L5 56:COE",
        "5A": "3:IOT@21 4:RMIPR@21 12:COE", "5B": "2:RMIPR@22 3:SET@22 4:IOT@22", "5C": "1:RMIPR@25 2:CN@25 3:AIML@25 56:COE",
        "5D": "12:L:AIMLL.2.L2+CN.1.L1 3:AIML@24 56:COE", "5E": "1:CN-G@24 2:IOT-G@24 34:L:AIMLL-G.1.L2+CN-G.2.L1",
    },
}


# The Vice Principal's I sem draft (07.09.2026), sections A-E. Tokens: periods:WHAT[@hall]
# LAB1 = batch 1 Physics lab + batch 2 C lab, LAB2 = the swap; MATHL / CAEDL = Maths lab / CAED lab;
# hall F01 = FBLH01, "?" = no hall written on the sheet; default = the section's home hall.
FY_HANDMADE = {
    "1A": {"Mon": "12:LAB1 3:MATHS-I 4:SS 5:ESC 6:POC 7:LIB", "Tue": "12:LAB2 3:CAED 4:CAED 5:ESC 67:COE",
           "Wed": "12:MATHL 3:PHY 4:POC 5:ESC", "Thu": "1:PHY 2:MATHS-I 34:CAEDL 5:LIB",
           "Fri": "1:POC 2:PHY 34:IDT@F01 5:LIB", "Sat": "1:MATHS-I 2:KAN 34:COE"},
    "1B": {"Mon": "1:MATHS-I 2:PHY 34:IDT@F03 5:ESC 67:COE", "Tue": "1:POC 2:MATHS-I 34:COE 5:ESC 6:LIB 7:LIB",
           "Wed": "12:LAB1 3:CAED 4:CAED 5:ESC", "Thu": "12:LAB2 3:MATHS-I 4:KAN 5:POC",
           "Fri": "12:MATHL 3:PHY 4:POC 5:LIB", "Sat": "12:CAEDL 3:PHY 4:SS"},
    "1C": {"Mon": "12:MATHL 3:PHY@F02 4:POC@F02 5:ESC 6:MATHS-I@F02", "Tue": "1:PHY@F01 2:MATHS-I@F01 3:POC@F02 4:SS@F02 5:ESC",
           "Wed": "12:CAEDL 3:LIB 4:LIB 5:ESC 67:IDT@F02", "Thu": "1:MATHS-I@F02 2:KAN@F02 3:POC@F01 4:PHY@F01 5:LIB 67:COE",
           "Fri": "12:LAB1 34:COE 5:LIB", "Sat": "12:LAB2 3:CAED@? 4:CAED@?"},
    "1D": {"Mon": "1:MATHS-I 2:KAN 34:LAB1 5:ESC", "Tue": "12:COE 34:LAB2 5:ESC 6:LIB 7:LIB",
           "Wed": "1:POC 2:PHY 34:MATHL 5:ESC", "Thu": "1:MATHS-I 2:POC 34:COE 5:LIB 67:IDT@F03",
           "Fri": "1:PHY 2:MATHS-I 34:CAEDL 5:POC", "Sat": "1:PHY 2:SS 3:CAED 4:CAED"},
    "1E": {"Mon": "1:MATHS-I 2:SS 34:CAEDL 5:ESC", "Tue": "1:POC 2:MATHS-I 3:PHY 4:KAN 5:ESC 67:COE",
           "Wed": "1:POC 2:PHY 34:LAB1 5:ESC", "Thu": "12:COE 34:LAB2 5:LIB",
           "Fri": "1:PHY 2:MATHS-I 34:MATHL 5:LIB 67:IDT@F06", "Sat": "1:CAED 2:CAED 3:POC 4:LIB"},
}


def _fy_rows(data: TermData, add) -> None:
    days = data.settings.days
    tid = {t.short: t.id for t in data.teachers}
    rid = {r.name: r.id for r in data.rooms}
    secid = {s.name: s.id for s in data.sections}
    sid = {s.short: s.id for s in data.subjects}
    esc_t = [tid[x] for x in ESC_IT.split("/")]
    for sec, week in FY_HANDMADE.items():
        home, _n, poc, idt, _r = FY[sec]
        for day, line in week.items():
            d = days.index(day)
            for item in line.split():
                per, rest = item.split(":", 1)
                p0, dur = int(per[0]) - 1, len(per)
                what, _, hall = rest.partition("@")
                room = [] if hall == "?" else [rid[f"FBLH{hall[1:]}" if hall else home]]
                base = dict(section=secid[sec], day=d, period=p0, duration=dur)
                if what in ("LAB1", "LAB2"):
                    phy_b = 0 if what == "LAB1" else 1
                    add(**base, subject=f"sub:{sid['PHY']}", batch=phy_b, rooms=[rid["PHY-LAB"]], label=f"PHY-B{phy_b + 1}")
                    add(**base, subject=f"sub:{sid['POCL']}", batch=1 - phy_b, teachers=[tid[poc]], rooms=[rid["FY-CLAB"]], label=f"POCL-B{2 - phy_b}")
                elif what == "ESC":
                    add(**base, subject="cb:c_esc_1", together=f"esc{day}", teachers=esc_t, label="ESC-I")
                elif what in ("LIB", "COE"):
                    add(**base, subject=f"cb:c_{'lib' if what == 'LIB' else 'coe'}_{sec.lower()}", label="Library" if what == "LIB" else "COE")
                elif what == "MATHL":
                    add(**base, subject=f"sub:{sid['MATHS-I']}", rooms=[rid["MATHS-LAB"]], label="MATHS-I (P)")
                elif what == "CAEDL":
                    add(**base, subject=f"sub:{sid['CAED']}", rooms=[rid["CAED-HALL"]], label="CAED (P)")
                else:
                    who = poc if what == "POC" else idt if what == "IDT" else ""
                    add(**base, subject=f"sub:{sid[what]}", teachers=[tid[who]] if who else [], rooms=room, label=what)


def demo_raw_rows(data: TermData) -> list[RawRow]:
    days = data.settings.days
    tid = {t.short: t.id for t in data.teachers}
    rid = {r.name: r.id for r in data.rooms}
    secid = {s.name: s.id for s in data.sections}
    sid = {s.short: s.id for s in data.subjects}
    rows: list[RawRow] = []
    n = 1

    def add(**kw):
        nonlocal n
        n += 1
        rows.append(RawRow(row=n, **kw))

    def teachers(sec, key):
        return [tid[x] for x in WHO[sec].get(key, "").split("/") if x]

    for day, secs in HANDMADE.items():
        d = days.index(day)
        for sec, line in secs.items():
            for item in line.split():
                per, rest = item.split(":", 1)
                p0, dur = int(per[0]) - 1, len(per)
                if rest == "COE":
                    add(section=secid[sec], day=d, period=p0, duration=dur, subject=f"cb:c_coe_{sec.lower()}", label="COE")
                elif rest.startswith("L:"):
                    for part in rest[2:].split("+"):
                        sub, b, lab = part.split(".")
                        add(section=secid[sec], day=d, period=p0, duration=dur, subject=f"sub:{sid[sub]}", batch=int(b) - 1,
                            teachers=teachers(sec, sub + "L"), rooms=[] if lab == "?" else [rid[lab]], label=f"{sub}-B{b}")
                else:
                    sub, hall = rest.split("@")
                    add(section=secid[sec], day=d, period=p0, duration=dur, subject=f"sub:{sid[sub]}",
                        teachers=teachers(sec, sub), rooms=[rid[f"LH{hall}"]], label=sub)
    # shared electives and fixed Saturday blocks
    for day, p in (("Mon", 2), ("Tue", 2), ("Wed", 4)):
        for s in ("7A", "7B", "7C"):
            add(section=secid[s], day=days.index(day), period=p, subject="cb:c_pe_7abc", together=f"pe{day}",
                teachers=[tid["Rekha Patil"], tid["Sayyada"], tid["Anuradha T"]], rooms=[rid["LH26"], rid["LH20"], rid["LH22"]], label="PE")
    for day, p in (("Mon", 2), ("Tue", 2), ("Wed", 2)):
        add(section=secid["7D"], day=days.index(day), period=p, subject="cb:c_pe_7d", teachers=[tid["Pallavi"]], rooms=[rid["LH21"]], label="PE")
    for day, p, hall in (("Mon", 3, "LH26"), ("Tue", 3, "LH26"), ("Wed", 3, "LH20")):
        for s in ("7A", "7B", "7C", "7D"):
            add(section=secid[s], day=days.index(day), period=p, subject="cb:c_oe_7", together=f"oe{day}",
                teachers=[tid["Amareshwari"], tid["Nagalaxmi"]], rooms=[rid[hall], rid["LH21"]], label="OE")
    for s in ("7A", "7B", "7C", "7D"):
        add(section=secid[s], day=days.index("Sat"), period=0, duration=2, subject="cb:c_proj_7", together="proj", label="Major Project")
        add(section=secid[s], day=days.index("Sat"), period=2, duration=2, subject="cb:c_bluechip_7", together="bc", label="Blue Chip")
    _fy_rows(data, add)
    return rows
