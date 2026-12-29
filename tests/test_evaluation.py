"""The report used here is invented: a made-up student in a made-up major."""
import io
import re

import pytest
from reportlab.pdfgen import canvas

from app import app
from evaluation import read_evaluation

X = [42, 60, 170, 210, 245, 285, 330, 365, 395, 500, 545]
HEADER = ["Met", "Rule", "Subject", "Course", "Req. Cr.", "Term", "Subject", "Course", "Title", "Earned Cr.", "Grade"]


@pytest.fixture
def report():
    out = io.BytesIO()
    pdf, y = canvas.Canvas(out), [800]

    def line(text, x=42, size=6):
        y[0] -= 16
        pdf.setFont("Helvetica", size)
        pdf.drawString(x, y[0], text)

    def row(*cells):
        y[0] -= 16
        pdf.setFont("Helvetica", 6)
        for x, cell in zip(X, cells):
            pdf.drawString(x, y[0], cell)

    line("Degree Evaluation Report")
    line("ID : 000000000 Name : Test Student")
    line("School : Business Program : BS in Business Campus : Byblos")
    line("Starting Date of Program : Fall 2024")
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
