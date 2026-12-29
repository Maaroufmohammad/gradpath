import io
import re

import pytest
from abroad import ACCEPTED, find_university, suggest, words
from openpyxl import Workbook
from schedule import items_left, taken_codes
from sheet import BadSheet, read_courses
from test_accounts import member
from test_evaluation import report  # noqa: F401
from test_options import added, categories, plan, where


def sheet(*rows):
    book, out = Workbook(), io.BytesIO()
    for row in rows:
        book.active.append(row)
    book.save(out)
    return out.getvalue()


needs_list = pytest.mark.skipif(not ACCEPTED, reason="LAU's list of accepted courses isn't in the public code")


def rows(university, term="Fall 2027", **more):
    cats = categories()
    return {r["item"]["name"]: r["matches"] for r in suggest(items_left(cats), taken_codes(cats), university, term, **more)}


@needs_list
def test_accepted_courses_look_right():
    courses = [c for u in ACCEPTED.values() for c in u["courses"]]
    assert len(ACCEPTED) > 50 and len(courses) > 1400
    for c in courses:
        assert c["name"] and c["terms"] and 0 < c["credits"] <= 9
        assert all(re.fullmatch(r"[A-Z]{2,4}\d{3}[A-Z]{0,2}", code) for code in c["codes"]), c
        assert all(re.fullmatch(r"(Fall|Spring|Summer) 20\d\d", t) for t in c["terms"]), c


@needs_list
def test_accepted_before_comes_first():
    found = rows("Michigan State University")
    assert any("Computer Networks" in m["name"] and m["accepted"] for m in found["CSC430"])
    assert any(m["as"] == "CSC380" for m in found["CSC380"])
    assert any(m["as"] == "CSC461" for m in found["AI and Data Science"])


@needs_list
def test_partial_credit_is_shown():
    english = rows("Masaryk University")["ENG202"]
    assert english[0]["accepted"] and english[0]["credits"] == 2


def test_courses_found_online_are_only_possible():
    networks = rows("University of Porto")["CSC430"]
    assert [m["accepted"] for m in networks] == [False] and networks[0]["source"].startswith("https://")


@needs_list
def test_electives_only():
    cats = categories()
    result = suggest(items_left(cats), taken_codes(cats), "Masaryk University", "Fall 2027", only_electives=True)
    assert result and all(r["item"]["elective"] for r in result)


@needs_list
def test_sheet_marks_what_is_running_and_adds_new_matches():
    found = rows("Michigan State University", sheet=[["CSE 422 Computer Networks", 3], ["Theory of Computation", 3]])
    assert next(m for m in found["CSC430"] if m["accepted"])["listed"] is True
    assert [m["listed"] for m in found["CSC380"] if m["accepted"]] and all(m["listed"] is False for m in found["CSC380"] if m["accepted"])
    assert found["CSC380"][0]["name"] == "Theory of Computation"


def test_words_ignore_codes():
    assert words("CSE 404 – Introduction to Machine Learning") == words("Machine Learning (IB031)")


@pytest.mark.parametrize("data", [
    sheet(["List of courses"], ["Code", "Course title", "ECTS"], ["A1", "Computer Networks", 6], ["A2", "Databases", "5 ECTS"]),
    b"Code;Course title;ECTS\nA1;Computer Networks;6\nA2;Databases;5\n",
    b"<table><tr><th>Course name</th><th>Credits</th></tr><tr><td>Computer Networks</td><td>6</td></tr><tr><td>Databases</td><td>5</td></tr></table>"])
def test_sheet_layouts(data):
    assert read_courses(data) == [["Computer Networks", 6.0], ["Databases", 5.0]]


@pytest.mark.parametrize("bad", [b"hello", b"PK broken", b"\xd0\xcf\x11\xe0 old", b"%PDF-1.4"])
def test_bad_sheets(bad):
    with pytest.raises(BadSheet):
        read_courses(bad)


def test_two_small_courses_fill_one_requirement():
    parts = [added("Writing A", "Fall 2027", True, "ENG202#1", "abroad", 2), added("Writing B", "Fall 2027", True, "ENG202#1", "abroad", 1)]
    half = plan(abroad_term="Fall 2027", added=parts[:1])
    assert [c["credits"] for s in half for c in s["courses"] if c["name"] == "ENG202"] == [1]
    assert where(plan(abroad_term="Fall 2027", added=parts), "ENG202") is None


def course_id(page):
    return page.decode().split("Your courses abroad")[1].split('name="id" value="')[1].split('"')[0]


def test_abroad_from_the_page(report):
    user = member(report, "abroad@example.com")
    page = user.post("/plan", action="abroad", abroad_term="Fall 2027", university="University of Porto", page="abroad").data
    assert b"Matches for Fall 2027" in page
    page = user.post("/plan", action="add_abroad", title="Corporate <b>Finance</b>", page="abroad", **{"for": "FIN301#1"}).data
    assert b"Waiting for LAU" in page and b"<strong>54%</strong>" in page and b"<b>Finance" not in page
    again = user.post("/plan", action="add_abroad", title="Other", page="abroad", **{"for": "FIN301#1"}).data
    assert b"You already added enough" in again
    page = user.post("/plan", action="confirm", id=course_id(page), page="abroad").data
    assert b"<strong>77%</strong>" in page and b"(counts as FIN301)" in page
    page = user.post("/plan", action="reject", id=course_id(page), page="abroad").data
    assert b"Not accepted" in page and b"<strong>54%</strong>" in page


def test_upload_from_the_page(report):
    user = member(report, "sheet@example.com")
    data = sheet(["Course title", "ECTS"], ["Computer Networks", 6], ["Databases", 5])
    assert b"Choose your university first" in user.post("/plan", action="sheet", page="abroad", sheet=(io.BytesIO(data), "x.xlsx")).data
    user.post("/plan", action="abroad", abroad_term="Fall 2027", university="Test Academy", country="Malta", page="abroad")
    assert b"Using your sheet of 2 courses" in user.post("/plan", action="sheet", page="abroad", sheet=(io.BytesIO(data), "x.xlsx")).data


@needs_list
def test_accepted_before_counts_right_away(report):
    user = member(report, "counts@example.com")
    page = user.post("/plan", action="abroad", abroad_term="Fall 2027", university="university of helsinky", page="abroad").data
    assert b'value="University of Helsinki"' in page
    school = next(n for n, u in ACCEPTED.items() if any("FIN301" in c["codes"] for c in u["courses"]))
    page = user.post("/plan", action="abroad", abroad_term="Fall 2027", university=school, page="abroad").data.decode()
    key = re.search(r'name="for" value="FIN301#1"><input type="hidden" name="key" value="(a\d+)"', page)[1]
    page = user.post("/plan", action="add_abroad", key=key, page="abroad", **{"for": "FIN301#1"}).data
    assert b"<strong>77%</strong>" in page and b"Accepted</span>" in page


def test_university_names():
    assert find_university("Univ. of Porto")[0] == "University of Porto"
    assert find_university("aarhus universty")[0] == "Aarhus University"
    assert find_university("Universite Catholique de Louvain")[0] == "Université Catholique de Louvain"
    assert find_university("Hogwarts School") == ("Hogwarts School", [])


def test_new_university_needs_a_country(report):
    user = member(report, "newuni@example.com")
    page = user.post("/plan", action="abroad", abroad_term="Fall 2027", university="Zzz Institute", page="abroad").data
    assert b"Add its country" in page
    page = user.post("/plan", action="abroad", abroad_term="Fall 2027", university="Zzz Institute", country="Malta", page="abroad").data
    assert b"Matches for Fall 2027" in page
