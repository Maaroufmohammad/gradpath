import pytest

from planner import PLANS, curriculum, find_plan, make_categories
from schedule import make_semesters

CS = next(p for p in PLANS if "requirements" in p)


def requirement(name, left=3.0, code=None, status="done", term="Spring 2027"):
    courses = [{"code": code, "title": "", "credits": 3, "term": term, "status": status}] if code else []
    return {"name": name, "need": 3.0, "left": left, "done": 3.0 - left, "progress": 0,
            "state": "left" if left else "done", "note": "", "courses": courses}


def semesters(*reqs, limit=16, plan=CS):
    evaluation = {"areas": [{"name": "Major", "note": "", "requirements": list(reqs)}]}
    return make_semesters(make_categories(evaluation, plan), limit)


def test_a_course_never_comes_before_one_it_needs():
    plan = semesters(requirement("CSC375", 0, "CSC375"), requirement("MTH201"), requirement("MTH305"))
    assert [[c["name"] for c in s["courses"]] for s in plan] == [["MTH201"], ["MTH305"]]


def test_semesters_start_after_the_current_one_and_skip_summer():
    plan = semesters(requirement("MTH201", 0, "MTH201"), requirement("MTH305"), requirement("CSC430"), limit=3)
    assert [s["term"] for s in plan] == ["Fall 2027", "Spring 2028"]


def test_credit_limit_is_respected():
    names = ["ENG202", "LAS212", "LAS204", "MTH312", "CSC430"]
    plan = semesters(requirement("MTH201", 0, "MTH201"), *[requirement(n) for n in names], limit=12)
    assert all(s["credits"] <= 12 for s in plan)
    assert sum(s["credits"] for s in plan) == 15


def test_courses_already_taken_are_not_suggested():
    cats = make_categories({"areas": [{"name": "LAS", "note": "", "requirements": [
        requirement("Change Makers", 3.0, "LAS205")]}]}, CS)
    assert "LAS205" not in cats[0]["requirements"][0]["options"]


def student(program, major="", concentration="", start="Fall 2026", graduate=False):
    return {"program": program, "major": major, "concentration": concentration, "start": start, "graduate": graduate}


def test_the_right_plan_is_found():
    assert find_plan(student("BS in Computer Science")) is CS
    assert "accounting" in find_plan(student("BS in Business", "Business", "Accounting"))["match"]
    assert "management" in find_plan(student("BS in Business", "Business", "Management"))["match"]
    assert "banking" in find_plan(student("BS in Business", "Business", "Banking & Finance", "Fall 2023"))["match"]
    assert "economics" in find_plan(student("BS in Economics"))["match"]
    for other in ("Hospitality & Tourism Management", "Family & Entrepreneurial Business Management", "Information Technology Management"):
        assert find_plan(student("BS in Business", "Business", other)) is None
    assert find_plan(student("BS in Computer Science", start="Fall 2023")) is None
    assert find_plan(student("MS in Computer Science", graduate=True)) is None


@pytest.mark.parametrize("plan", [p for p in PLANS if "courses" in p], ids=lambda p: p["match"][-1] + p["starts"][0][-4:])
def test_every_lau_plan_places_each_course_once_and_in_order(plan):
    result = semesters(requirement("ENG101", 0, "ENG101"), *[requirement(c) for c in plan["courses"] if c != "ENG101"], plan=plan)
    placed = {c["name"]: i for i, s in enumerate(result) for c in s["courses"]}
    assert set(placed) == set(plan["courses"]) - {"ENG101"}
    assert sum(len(s["courses"]) for s in result) == len(placed)
    for first, second in (("BIO201", "BIO202"), ("CHM311", "CHM312"), ("ACC311", "ACC312"), ("INE591", "INE592")):
        if first in placed and second in placed:
            assert placed[first] < placed[second]


def test_unknown_program_still_gets_a_plan():
    result = semesters(requirement("PSY201", 0, "PSY201"), requirement("PSY401"), requirement("PSY301"),
                       requirement("Free Electives", 8), plan=None)
    placed = [c["name"] for s in result for c in s["courses"]]
    assert placed.index("PSY301") < placed.index("PSY401")
    assert placed.count("Free Electives") == 3
    assert sum(s["credits"] for s in result) == 14


def test_a_course_bigger_than_the_limit_is_still_placed():
    result = semesters(requirement("ART201", 0, "ART201"), requirement("ART699", 6), limit=3, plan=None)
    assert [s["credits"] for s in result] == [6]


def test_zero_credit_requirement_is_not_forgotten():
    zero = {**requirement("BUS299", 0), "need": 0, "state": "left"}
    assert semesters(requirement("ACC203", 0, "ACC203"), zero)[0]["courses"][0]["name"] == "BUS299"


def test_old_and_new_curriculum_never_mix():
    old, new = (find_plan(student("BS in Computer Science", start=s)) for s in ("Fall 2025", "Fall 2026"))
    assert old["catalog"] == "2025–2026" and new["catalog"] == "2026–2027"
    assert find_plan(student("BS in Biology", start="Fall 2025")) is None
    assert [curriculum(s) for s in ("Fall 2024", "Spring 2026", "Fall 2026", "Spring 2027")] == ["old", "old", "new", "new"]


def test_when_lau_pages_disagree_the_higher_course_is_used():
    names = CS["requirements"]
    assert "MTH312" in names and "MTH301" not in names
    assert "BIO209 or CHM209" in names


def test_known_prerequisites_work_for_a_major_without_a_plan():
    result = semesters(requirement("PHY111", 0, "PHY111"), *[requirement(c) for c in ("CIE306", "CIE302", "CIE202", "CIE200", "CIE205")], plan=None)
    placed = {c["name"]: i for i, s in enumerate(result) for c in s["courses"]}
    assert placed["CIE200"] < placed["CIE202"] < placed["CIE302"] < placed["CIE306"]
    assert placed["CIE205"] == placed["CIE202"]  # a lab comes with its course
