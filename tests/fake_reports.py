"""Invented Degree Evaluations for testing, laid out the way LAU prints them. No real student's data."""
import io
import json
import random
from pathlib import Path

from reportlab.pdfgen import canvas

PLANS = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (Path(__file__).parent.parent / "plans").glob("*.json")}
PROGRAMS = {
    "ba-journalism-2026": ("BA in Multimedia Journalism", "Multimedia Journalism"),
    "be-industrial-engineering-2026": ("BE in Industrial Engineering", "Industrial Engineering"),
    "bs-bioinformatics-2026": ("BS in Bioinformatics", "Bioinformatics"),
    "bs-biology-2026": ("BS in Biology", "Biology"),
    "bs-business-banking-finance-2021": ("BS in Business", "Banking and Finance"),
    "bs-business-emphasis-accounting-2026": ("BS in Business", "Accounting"),
    "bs-business-emphasis-marketing-2026": ("BS in Business", "Marketing"),
    "bs-business-management-2026": ("BS in Business", "Management"),
    "bs-chemistry-2026": ("BS in Chemistry", "Chemistry"),
    "bs-computer-science-2025": ("BS in Computer Science", "Computer Science"),
    "bs-economics-2026": ("BS in Economics", "Economics"),
}
MINOR = {  # how LAU lists the Business minor
    "rows": [("", "ACC", "203", 3), ("", "FIN", "301", 3), ("", "MGT", "201", 3), ("", "MKT", "201", 3),
             ("3 Cr. ECO201 0R ECO202", "", "", 3), ("One upper-level course 3 Cr.*", "", "", 3)],
    "note": ["*One upper-level course, requiring departmental approval and declaration of minor,", "from the following list:",
             "FEB304, FIN302, HOM304, MGT301, MGT411, MKT304 and OPM301."],
}
X = [42, 62, 168, 200, 232, 268, 310, 340, 372, 480, 530]
HEADER = ["Met", "Rule", "Subject", "Course", "Req. Cr.", "Term", "Subject", "Course", "Title", "Earned Cr.", "Grade"]


def split(code):
    head = code.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    return "".join(c for c in head if c.isalpha()), code[len("".join(c for c in head if c.isalpha())):]


def make(plan="bs-economics-2026", seed=0, done=0.4, progress=0.1, minor=None, minor_taken=(), free=6, extra=(), scale=1.0,
         phone=False, failing=0.0, booked=None, finished=None, done_term="Fall 2026", graduate=False, start=None, minor_total=False,
         makers=(), terms_by_year=None, odd=(), plain_free=False):
    """Returns (PDF, what the reader should find). `minor` is None, "named" or "listed"."""
    pick, data = random.Random(seed), PLANS[plan]
    program, major = PROGRAMS[plan]
    extra = [c for c in extra if c not in data["courses"]]  # LAU never leaves a needed course as extra
    terms = {}
    rows, expect = [], {"done": 0, "progress": 0, "left": 0}
    for code, info in data["courses"].items():
        roll, credits = pick.random(), 1 if code[-1] in "BL" else 3
        state = "done" if roll < done else "progress" if roll < done + progress else "left"
        state = dict(minor_taken).get(code, state) if minor == "listed" else state  # LAU counts a shared course for both
        state = "failed" if state == "left" and pick.random() < failing else state
        if finished is not None:
            state = "done" if code in finished else "left"
        terms[code] = done_term if state != "progress" or pick.random() < 0.3 else "Spring 2027"
        if terms_by_year and state == "done":
            terms[code] = terms_by_year[info["when"][:2]]
        if code in (booked or {}):  # {course: semester it's in, or "F"}
            state = "failed" if booked[code] == "F" else "progress"
            terms[code] = "Fall 2026" if state == "failed" else booked[code]
        expect["left" if state == "failed" else state] += credits
        rows.append((code, info["title"], credits, state))
    choices = [("Change Makers", 6), ("Free Elective", free)] if free else [("Change Makers", 6)]
    for name, credits in choices:  # makers: [(code, title, semester)], the two Change Makers courses
        expect["done" if makers and name == "Change Makers" else "left"] += credits
    out, y, page = io.BytesIO(), [0], [0]
    pdf = canvas.Canvas(out, pagesize=(612, 792))

    def new_page():
        if page[0]:
            pdf.setFont("Helvetica", 8 * scale)
            if phone:
                pdf.drawString(40, 24, "https://banweb.lau.edu.lb/prod/bwckcapp.P_Submit")
                pdf.drawRightString(570, 24, "12/29/26, 3:30 PM")
                pdf.drawRightString(570, 12, f"Page {page[0]} of 5")
            else:
                pdf.drawString(40, 18, f"https://banweb.lau.edu.lb/prod/bwckcapp.P_Submit {page[0]}/4")
            pdf.showPage()
        page[0] += 1
        y[0] = 770
        if not phone:
            pdf.setFont("Helvetica", 8 * scale)
            pdf.drawString(20, 780, "12/29/26, 1:03 PM Degree Evaluation Report")

    def line(text, x=42, size=5.6):
        if y[0] < 60:
            new_page()
        y[0] -= 15
        pdf.setFont("Helvetica", size * scale)
        pdf.drawString(x, y[0], text)

    def row(*cells):
        if y[0] < 60:
            new_page()
        y[0] -= 15
        for i, (x, cell) in enumerate(zip(X, cells)):
            pdf.setFont("Helvetica", (8 if i == 5 and cell != "Term" else 5.2) * scale)  # terms are printed larger
            pdf.drawString(x, y[0], cell)

    def area(name, required, actual):
        if y[0] < 160:
            new_page()
        y[0] -= 10
        line(name, size=9.8)
        line(f"Total Number of Credits Required : {'Yes' if actual >= required else 'No'} {required:.2f} {actual:.2f}")
        line("Detail Requirements", size=6.3)
        row(*HEADER)

    def course(code, title, credits, state, rule="", need=True):
        subject, number = split(code)
        left = (subject, number, f"{credits:.2f}") if need else ("", "", "-")
        taken = ("", "", "", "", "-", "") if state == "left" else (
            terms[code], subject, number, title[:26], f"{credits:.2f}",
            {"done": "A", "failed": pick.choice(["F", "W", "D"])}.get(state, "In Progress"))
        if code in odd:  # a course LAU prints in a way the reader doesn't know, like one from another university
            taken = ("Transferred", "", "", "", "", taken[-1])
        row("No" if state in ("left", "failed") else "Yes", rule, *left, *taken)

    total, have = sum(expect.values()), expect["done"] + expect["progress"]
    major_have = have - 3 * len(makers)
    new_page()
    line("Degree Evaluation Report", size=8)
    line("000000000 Test Student")
    line(f"School : Any School Program : {program} Campus : Beirut")
    line(f"Department : Any Department Major : {major} Starting Date of Program : {start or data['starts'][0]}")
    line(f"Level : {'Graduate' if graduate else 'Undergraduate'} Concentration : Request Number : 100")
    line(f"Degree: Bachelor of Science Minor : {'Business' if minor else ''} Results as of : 29-DEC-2026")
    line(f"Total Number of Credits Required : {"No" if expect["left"] or expect["progress"] else "Yes"} {total + (9 if minor_total else 0):.2f} {have:.2f}")
    line("** Unofficial Degree Evaluation Report **")
    area("Major Requirements", sum(r[2] for r in rows), major_have)
    for entry in rows:
        course(*entry)
    area("LAS Requirements", 6, 3 * len(makers))
    for i, (code, title, term) in enumerate(makers):
        row(*(("Yes", "6 Cr. Change Makers*", "", "", "-") if not i else ("",) * 5), term, *split(code), title[:26], "3.00", "A")
    if not makers:
        row("No", "6 Cr. Change Makers*", "", "", "-", "", "", "", "", "-", "")
    line("*See the catalog.", size=8)
    if minor == "listed":
        area("Minor Business 9 Add. cr.", 9, 3 * len(minor_taken))
        for i, (code, state) in enumerate(minor_taken or [("", "")]):
            subject, number = split(code) if code else ("", "")
            row(*(("No", "9 additional credits required*", "", "", "-") if not i else ("",) * 5),
                *((done_term if state == "done" else "Spring 2027", subject, number, "Minor course", "3.00",
                   "C" if state == "done" else "In Progress") if code else ("",) * 6))
        line("*Choose 9 credits Business Minor Courses from:", size=8)
        line("ACC203, FIN301, MGT201, MKT201, ECO201/ECO202, FEB304, FIN302, HOM304,", size=8)
        line("MGT301, MGT411, MKT304, and OPM301.", size=8)
        line("NOTE: For fulfilling the requirements of a minor, a student must take a minimum of 9", size=8)
        line("credits relevant to the minor from outside his/ her program of study.", size=8)
    if free:
        area("Free Electives", free, 0)
        row("No", f"{free} Cr. Free Elective*", "", "", "-", "", "", "", "", "-", "")
    elif extra:
        area("Free Electives", 0, 3 * len(extra))
        row("Yes", "0 Cr. Free Elective*", "", "", "-", "Fall 2026", *split(extra[0]), "Extra", "3.00", "B")
        for code in extra[1:]:
            row("", "", "", "", "", "Fall 2026", *split(code), "Extra", "3.00", "B")
    if free or extra:
        line("*This RULE corresponds to any 200 and above numbered courses which are not required in your program.", size=8)
    if minor == "listed":
        area("Minor in Business", 18, 3 * len(minor_taken))
        taken = dict(minor_taken)
        for rule, subject, number, credits in MINOR["rows"]:
            options = [subject + number] if subject else ["ECO201", "ECO202"] if "ECO" in rule else [
                "FEB304", "FIN302", "HOM304", "MGT301", "MGT411", "MKT304", "OPM301"]
            code = next((c for c in options if c in taken), None)
            cells = ("", "", "", "", "-", "") if not code else (
                done_term if taken[code] == "done" else "Spring 2027", *split(code), "Minor course", "3.00",
                "C" if taken[code] == "done" else "In Progress")
            row("Yes" if code else "No", rule, subject, number, f"{credits:.2f}" if subject else "-", *cells)
        for text in MINOR["note"]:
            line(text, size=8)
    area("Residency Requirement*", 0, 0)
    line("Courses Not Used for Graduation", size=9.8)
    row("STA", "", "", "", "", "Fall 2026", "STA", "205", "Statistics", "3.00", "WI")
    new_page()
    pdf.save()
    return out.getvalue(), {**expect, "total": total}
