"""The report used here is invented: a made-up student in a made-up major."""
import io
import re

import pytest
from reportlab.pdfgen import canvas

from app import app
from evaluation import read_evaluation, fail_course, unfail_course

X = [42, 60, 170, 210, 245, 285, 330, 365, 395, 500, 545]
HEADER = ["Met", "Rule", "Subject", "Course", "Req. Cr.", "Term", "Subject", "Course", "Title", "Earned Cr.", "Grade"]


@pytest.fixture
def report():
    return make_report()


def make_report(minor="", minor_area=False, size=1, phone=False):
    """An invented report, which can name a minor and list its courses the way LAU does."""
    out = io.BytesIO()
    pdf, y = canvas.Canvas(out), [800]

    scale = size

    def line(text, x=42, size=6):
        y[0] -= 16
        pdf.setFont("Helvetica", size * scale)
        pdf.drawString(x, y[0], text)

    def row(*cells):
        y[0] -= 16
        pdf.setFont("Helvetica", 6 * scale)
        for x, cell in zip(X, cells):
            pdf.drawString(x, y[0], cell)

    line("Degree Evaluation Report")
    line("ID : 000000000 Name : Test Student")
    line("School : Business Program : BS in Business Campus : Byblos")
    line("Starting Date of Program : Fall 2024")
    line(f"Minor : {minor} Results as of : 29-DEC-2026")
    line("Total Number of Credits Required : No 13.00 7.00")
    line("** Unofficial Degree Evaluation Report **")
    line("Business Core", size=12)
    line("Total Number of Credits Required : No 13.00 7.00")
    line("Detail Requirements")
    row(*HEADER)
    row("Yes", "", "ACC", "201", "3.00", "Fall 2025", "ACC", "201", "Accounting", "3.00", "A-")
    row("Yes", "", "ECO", "201", "1.00", "Spring 2027", "ECO", "201", "Economics", "1.00", "In Progress")
    row("No", "", "FIN", "301", "3.00", "", "", "", "", "-")
    row("No", "6 Cr. Electives*", "", "", "-", "Fall 2025", "MKT", "201", "Marketing", "3.00", "B")
    line("*Electives: MKT201, MKT305 and MGT301.")
    pdf.showPage()
    y[0] = 800
    line("Free Electives", size=12)
    row(*HEADER)
    row("Yes", "0 Cr. Free Elective*", "", "", "-", "Fall 2025", "SPA", "201", "Spanish", "3.00", "A")
    if minor_area:
        line(f"Minor {minor} 9 Add. cr.", size=12)
        line("Total Number of Credits Required : No 9.00 3.00")
        row(*HEADER)
        row("No", "9 additional credits required*", "", "", "-", "Fall 2025", "ECO", "202", "Macro", "3.00", "B")
        line(f"*Choose 9 credits {minor} Minor Courses from:")
        line("ECO201/ECO202, ECO304, ECO305 and ECO311.")
        line(f"Minor in {minor}", size=12)
        line("Total Number of Credits Required : No 18.00 4.00")
        line("Max Allowed Transfer : Yes 9.00 0")
        row(*HEADER)
        row("Yes", "", "ECO", "201", "3.00", "Spring 2027", "ECO", "201", "Economics", "1.00", "In Progress")
        row("Yes", "", "ECO", "202", "3.00", "Fall 2025", "ECO", "202", "Macro", "3.00", "B")
        row("No", "", "ECO", "305", "3.00", "", "", "", "", "-")
        row("No", "3 Cr. ECO306 OR ECO304", "", "", "-", "", "", "", "", "-")
        row("No", "One upper-level course 3 Cr.*", "", "", "-", "", "", "", "", "-")
        if phone:
            line("https://banweb.lau.edu.lb/prod/bwckcapp.P_Submit 12/29/26, 3:30 PM")
            line("Page 1 of 2")
            pdf.showPage()
            y[0] = 800
        line("*One upper-level course, requiring departmental approval, from the following list:")
        line("ECO311, ECO320 and ECO342.")
    line("Courses Not Used for Graduation", size=12)
    row("STA", "", "", "", "", "Fall 2025", "STA", "205", "Statistics", "3.00", "WI")
    pdf.save()
    return out.getvalue()


def test_credits_add_up_for_another_major(report):
    e = read_evaluation(io.BytesIO(report))
    assert e["program"] == "BS in Business"
    assert (e["done"], e["progress"], e["left"], e["total"]) == (6, 1, 6, 13)
    assert e["adds_up"]


def test_partly_finished_rule_keeps_the_rest(report):
    core = read_evaluation(io.BytesIO(report))["areas"][0]
    electives = next(r for r in core["requirements"] if r["name"] == "Electives")
    assert electives["left"] == 3
    assert "MKT305" in electives["note"]


def test_courses_not_used_never_appear(report):
    assert "STA" not in str(read_evaluation(io.BytesIO(report)))


def visitor():
    client = app.test_client()
    client.get("/")
    with client.session_transaction() as session:
        return client, session["csrf"]


def test_page_never_shows_name_id_or_grades(report):
    client, csrf = visitor()
    page = client.post("/result", data={"csrf": csrf, "report": (io.BytesIO(report), "r.pdf")})
    assert page.status_code == 200
    visible = re.sub(rb'value="[^"]*"', b"", page.data)  # the signed plan is random letters
    for private in (b"Test Student", b"000000000", b"A-"):
        assert private not in visible


def test_extra_course_is_not_counted(report):
    assert [c["code"] for c in read_evaluation(io.BytesIO(report))["extra"]] == ["SPA201"]


def test_wrong_files_get_a_message():
    client, csrf = visitor()
    assert client.post("/result", data={"csrf": csrf}).status_code == 400
    for content in (b"hello", b"%PDF-1.4 broken"):
        reply = client.post("/result", data={"csrf": csrf, "report": (io.BytesIO(content), "x.pdf")})
        assert reply.status_code == 400 and b"PDF" in reply.data


@pytest.mark.parametrize("size,phone", [(1, False), (0.8, True), (1.1, True)])
def test_a_minor_listed_in_the_report_is_kept_apart_from_the_degree(size, phone):
    e = read_evaluation(io.BytesIO(make_report("Economics", True, size, phone)))
    assert (e["done"], e["progress"], e["left"], e["total"]) == (6, 1, 6, 13) and e["adds_up"]
    assert e["minor"] == "Economics" and {c["code"] for c in e["minor_courses"]} == {"ECO201", "ECO202"}
    plan = e["minor_plan"]
    assert plan["total"] == 18 and [sorted(g["courses"]) for g in plan["groups"] if not g.get("open")] == [
        ["ECO305"], ["ECO304", "ECO306"], ["ECO311", "ECO320", "ECO342"], ["ECO201"], ["ECO202"]] or sorted(
        sorted(g["courses"]) for g in plan["groups"] if not g.get("open")) == [
        ["ECO201"], ["ECO202"], ["ECO304", "ECO306"], ["ECO305"], ["ECO311", "ECO320", "ECO342"]]


def test_no_minor():
    e = read_evaluation(io.BytesIO(make_report()))
    assert e["minor"] == "" and not e["minor_plan"]


def test_a_failed_course_must_be_retaken():
    from fake_reports import make
    for seed in range(4):
        pdf, expect = make("bs-chemistry-2026", seed, failing=1)
        e = read_evaluation(io.BytesIO(pdf))
        assert {k: e[k] for k in expect} == expect
        again = [r for a in e["areas"] for r in a["requirements"] if r.get("retake")]
        assert again and all(r["state"] == "left" and r["left"] == r["need"] and not r["courses"] for r in again)


def test_failing_a_current_course_and_undoing_it():
    from copy import deepcopy
    e = read_evaluation(io.BytesIO(make_report("Economics", True)))
    before = deepcopy(e)
    assert not fail_course(e, "ACC201")  # already passed
    assert fail_course(e, "ECO201") and (e["done"], e["progress"], e["left"]) == (6, 0, 7)
    assert "ECO201" not in {c["code"] for c in e["minor_courses"]}
    unfail_course(e, "ECO201")
    assert (e["done"], e["progress"], e["left"]) == (before["done"], before["progress"], before["left"]) and not e["failed"]
    assert {c["code"] for c in e["minor_courses"]} == {c["code"] for c in before["minor_courses"]}


@pytest.mark.parametrize("booked, done, progress", [({}, 60, 0), ({"FIN301": "Spring 2027"}, 57, 3)])
def test_credits_lau_counts_are_kept_when_the_course_cannot_be_read(booked, done, progress):
    """A transferred course can be printed differently, but LAU still marks its requirement as met."""
    from fake_reports import PLANS, make
    plan = "bs-business-banking-finance-2021"
    code = "FIN301" if booked else "ACC203"
    assert code in PLANS[plan]["courses"]
    pdf, _ = make(plan, free=0, finished=[c for c in PLANS[plan]["courses"] if c not in booked], booked=booked, odd=(code,),
                  makers=[("LAS205", "Change Makers", "Fall 2024"), ("LAS206", "Change Makers", "Fall 2024")])
    evaluation = read_evaluation(io.BytesIO(pdf))
    assert (evaluation["done"], evaluation["progress"], evaluation["left"]) == (done, progress, 0)
    assert evaluation["adds_up"]
    assert evaluation["unread"] == [{"name": code, "credits": 3, "status": "progress" if booked else "done"}]
    client, csrf = visitor()
    page = client.post("/result", data={"csrf": csrf, "report": (io.BytesIO(pdf), "capp.pdf")}).data.decode()
    assert "don't add up" not in page and f"LAU counts {code} (3 credits), but we couldn't read" in page


def test_an_area_lau_calls_complete_keeps_its_credits_when_a_rule_has_no_number():
    from evaluation import _count, _fill
    course = {"code": "SPA201", "title": "Spanish", "credits": 3.0, "term": "Fall 2025", "status": "progress"}
    area = {"name": "Free Electives", "gap": 0, "required": 3.0, "notes": [], "requirements": [
        {"name": "Free Elective", "need": 0.0, "met": True, "stars": "", "pending": False, "courses": [course]}]}
    _count(area)
    assert _fill([area], 3) == [] and (area["done"], area["progress"], area["left"]) == (0, 3, 0)


def test_nothing_is_filled_in_when_the_report_already_adds_up(report):
    assert read_evaluation(io.BytesIO(report))["unread"] == []
