from datetime import date

from minors import MINORS, add_minor, compare_minors, find_minor, minor_choices, side_by_side
from planner import make_categories
from schedule import DEFAULTS, items_left, credit_limit, full_options, make_semesters, match_item, named_item, regular_semesters, term_today
from test_planner import CS, requirement

LEFT = ["ENG202", "LAS212", "MTH305", "MTH312", "CSC430", "CSC380", "AI and Data Science", "Change Makers"]


def categories():
    done = [requirement(c, 0, c, term="Fall 2026") for c in ("CSC243", "MTH207", "CSC310", "CSC320", "MTH201")]
    reqs = done + [requirement(name) for name in LEFT]
    return make_categories({"areas": [{"name": "Major", "note": "", "requirements": reqs}]}, CS)


def plan(limit=9, **options):
    return make_semesters(categories(), limit, options)


def where(semesters, name):
    return next((s["term"] for s in semesters for c in s["courses"] if c["name"] == name), None)


def added(code, term, confirmed=True, replaces="", kind="waitlist", credits=3):
    return {"id": code, "code": code, "title": "", "credits": credits, "term": term, "kind": kind,
            "for": replaces, "confirmed": confirmed}


def test_skipping_moves_a_course_to_later():
    before = plan()
    first = before[0]["courses"][0]
    after = plan(skips=[[first["id"], before[0]["term"]]])
    assert where(after, first["name"]) != before[0]["term"]
    assert sum(len(s["courses"]) for s in after) == len(LEFT)


def test_electives_only_semester():
    chosen = plan(electives_term="Fall 2027")
    semester = next(s for s in chosen if s["term"] == "Fall 2027")
    assert semester["courses"] and all(c["elective"] for c in semester["courses"])


def test_semester_abroad_has_only_approved_courses():
    item = "Change Makers#1"
    pending = plan(abroad_term="Fall 2027", added=[added("SOC1", "Fall 2027", False, item, "abroad")])
    abroad = next(s for s in pending if s["term"] == "Fall 2027")
    assert abroad["courses"] == [] and abroad["pending"]
    assert where(pending, "Change Makers")  # still planned at LAU until it's approved

    approved = plan(abroad_term="Fall 2027", added=[added("SOC1", "Fall 2027", True, item, "abroad")])
    abroad = next(s for s in approved if s["term"] == "Fall 2027")
    assert [c["name"] for c in abroad["courses"]] == ["SOC1"]
    assert where(approved, "Change Makers") is None


def test_waitlisted_course_counts_only_once_in():
    waiting = plan(added=[added("CSC460", "Spring 2027", False, "AI and Data Science#1")])
    assert where(waiting, "AI and Data Science") and not where(waiting, "CSC460")
    inside = plan(added=[added("CSC460", "Spring 2027", True, "AI and Data Science#1")])
    assert where(inside, "CSC460") == "Spring 2027" and not where(inside, "AI and Data Science")


def test_getting_into_a_course_this_semester_unlocks_the_next_one():
    reqs = [requirement("CSC243", 0, "CSC243", term="Fall 2026"), requirement("MTH201"), requirement("MTH305")]
    cats = make_categories({"areas": [{"name": "M", "note": "", "requirements": reqs}]}, CS)
    result = make_semesters(cats, 16, {"added": [added("MTH201", "Fall 2026", True, "MTH201#1")]})
    assert [(s["term"], [c["name"] for c in s["courses"]]) for s in result] == [("Spring 2027", ["MTH305"])]


def test_course_is_matched_to_its_requirement():
    items = items_left(categories())
    assert match_item("CSC380", items) == "CSC380#1"
    assert match_item("CSC461", items) == "AI and Data Science#1"
    assert match_item("ART101", items) == ""


def test_summers_finish_sooner_and_stay_small():
    summers = plan(summer_credits=9)
    assert any(s["term"].startswith("Summer") for s in summers)
    assert all(s["credits"] <= 9 for s in summers if s["term"].startswith("Summer"))
    assert len([s for s in summers if not s["term"].startswith("Summer")]) <= len(plan())


def test_minor_uses_what_you_have_and_keeps_nine_outside():
    items, summary = add_minor(categories(), "Mathematics")
    assert {"MTH201", "MTH207"} == {c["code"] for c in summary["have"]}
    assert "MTH305" in {c["code"] for c in summary["shared"]}
    assert summary["extra_credits"] >= 9


def test_every_minor_can_be_planned_completely():
    options = dict(DEFAULTS)
    for minor in MINORS:
        items, summary = add_minor(categories(), minor["name"])
        result = make_semesters(categories(), 15, options, items)
        assert sum(len(s["courses"]) for s in result) == len(items), minor["name"]
        total = sum(c["credits"] for k in ("have", "shared", "extra") for c in summary[k]) + summary["open"]
        assert total >= minor["total"], minor["name"]


def test_own_major_is_not_offered_as_a_minor():
    names = {m["name"] for m in compare_minors(categories(), minor_choices({"program": "BS in Computer Science"}), 16, dict(DEFAULTS))}
    assert "Computer Science" not in names and "Mathematics" in names


def test_regular_semesters_skip_summer():
    assert regular_semesters("Fall 2025", "Spring 2028") == 6


def test_neighbouring_courses_wait_only_if_they_are_a_sequence():
    def course(code, title):
        return {"id": code, "name": code, "title": title, "codes": [code], "credits": 3, "needs": [], "checked": False,
                "order": 5, "options": {}, "elective": False, "tag": "", "label": code}
    separate = [course("COE543", "Data Processing"), course("COE544", "Algorithms")]
    sequence = [course("ACC311", "Accounting I"), course("ACC312", "Accounting II")]
    assert len(make_semesters(categories(), 16, None, separate)) == 1
    assert len(make_semesters(categories(), 16, None, sequence)) == 2


def fast(today, *in_progress):
    reqs = [requirement(c, 0, c, term="Spring 2026") for c in ("CSC243", "MTH207", "CSC310", "CSC320", "CSC326")]
    reqs += [requirement(c, 0, c, "progress") for c in in_progress] + [requirement(name) for name in LEFT]
    cats = make_categories({"areas": [{"name": "Major", "note": "", "requirements": reqs}]}, CS)
    limit, options = 18, full_options({"pace": "fast", "today": today})
    return make_semesters(cats, limit, options)


def test_fast_plan_fills_the_semester_you_are_registering_for():
    result = fast(date(2026, 12, 29), "MTH201", "CSC490", "CSC491", "CSC244")
    assert result[0]["term"] == "Spring 2027" and result[0]["credits"] == 18
    assert "MTH305" not in [c["name"] for c in result[0]["courses"]]  # it needs MTH201 first
    assert sum(len(s["courses"]) for s in result) == len(LEFT)


def test_fast_plan_leaves_a_semester_that_already_started():
    assert fast(date(2027, 3, 1), "MTH201")[0]["term"] == "Summer 2027"


def test_fast_plan_respects_the_limits():
    for semester in fast(date(2026, 12, 29), "MTH201"):
        assert semester["credits"] <= (9 if semester["term"].startswith("Summer") else 18)


def test_a_smaller_course_leaves_the_rest_of_an_elective():
    result = plan(added=[added("ART1", "Spring 2027", True, "Change Makers#1", credits=2)])
    rest = [c for s in result for c in s["courses"] if c["name"] == "Change Makers"]
    assert [c["credits"] for c in rest] == [1]


def test_credit_limits_and_older_saved_plans():
    assert credit_limit(DEFAULTS) == 16 and credit_limit(DEFAULTS, graduate=True) == 9
    assert credit_limit({**DEFAULTS, "max_credits": 30}) == 21
    old = full_options({"pace": "fast", "max_credits": 0, "summers": False})
    assert (old["max_credits"], old["summer_credits"], old["fill"]) == (18, 9, True)
    assert full_options({"summers": True})["summer_credits"] == 9


def test_summer_limit_is_respected():
    assert all(s["credits"] <= 4 for s in plan(summer_credits=4) if s["term"].startswith("Summer"))


def test_a_second_course_from_a_track_fills_the_next_requirement():
    def item(name, title="", options=()):
        return {"id": name, "name": name, "title": title, "codes": [], "options": dict.fromkeys(options, "")}
    items = [item("AI", "One course from this track", ["CSC460", "CSC461"]), item("Any Track Elective"),
             item("MATH Elective level 300 and above", "", ["MTH303"]), item("Free Electives")]
    assert match_item("CSC460", items) == "AI"
    assert match_item("CSC461", items, {"AI"}) == "Any Track Elective"
    assert match_item("MTH301", items).startswith("MATH") and match_item("MTH206", items) == "Free Electives"


def test_business_minor_takes_accounting_before_finance():
    items, summary = add_minor(categories(), "Business")
    result = make_semesters(categories(), 16, dict(DEFAULTS), items)
    order = [c["name"] for s in result for c in s["courses"]]
    terms = {c["name"]: i for i, s in enumerate(result) for c in s["courses"]}
    assert terms["ACC203"] < terms["FIN301"] and "ECO201" in order
    assert summary["extra_credits"] == 18


def test_a_course_closed_in_fall_is_never_planned_in_fall():
    result = plan(closed=[["CSC430#1", "Fall"], ["ENG202#1", "Fall"]])
    for name in ("CSC430", "ENG202"):
        assert where(result, name).startswith("Spring")
    assert sum(len(s["courses"]) for s in result) == len(LEFT)


def test_closed_season_also_holds_for_the_current_semester():
    limit, options = 18, full_options({"pace": "fast", "today": date(2026, 12, 29), "closed": [["CSC430#1", "Spring"]]})
    reqs = [requirement("CSC320", 0, "CSC320", term="Spring 2026"), requirement("CSC490", 0, "CSC490", "progress"), requirement("CSC430")]
    cats = make_categories({"areas": [{"name": "Major", "note": "", "requirements": reqs}]}, CS)
    assert [s["term"] for s in make_semesters(cats, limit, options) if s["courses"]] == ["Summer 2027"]


def test_side_by_side_shows_both_plans():
    result = side_by_side(categories(), "Psychology", 12, dict(DEFAULTS))
    def total(side):
        return sum(len(row[side]["courses"]) for row in result["rows"] if row[side])
    assert total("before") == len(LEFT) and total("after") == len(LEFT) + 6
    assert result["rows"][-1]["before"] is None  # the plan without the minor ends sooner
    assert side_by_side(categories(), "Nothing", 12, dict(DEFAULTS)) is None


def test_new_minors_choose_courses_that_are_taught():
    names = {m["name"] for m in MINORS}
    assert {"Legal Studies", "Physics", "Translation", "Sociology"} <= names
    summary = add_minor(categories(), "Legal Studies")[1]
    chosen = {c["code"] for k in ("have", "shared", "extra") for c in summary[k]}
    assert {"LEG201", "LEG202"} <= chosen and "POL334" not in chosen and not summary["not_taught"]
    assert add_minor(categories(), "Gender Studies")[1]["not_taught"] == ["WOS311"]  # required, but not taught this year
    assert add_minor(categories(), "Performing Arts")[1]["open"] == 6
    chemistry = [c["code"] for c in add_minor(categories(), "Chemistry")[1]["extra"]]
    assert {"CHM311", "CHM312"} <= set(chemistry)  # never a lab without its course


def test_change_makers_match_in_every_plan():
    items = [{"id": "Change Makers#1", "name": "Change Makers", "title": "", "codes": [], "options": {}}]
    assert match_item("LAS207", items) == match_item("LAS207H", items) == "Change Makers#1"
    assert match_item("LAS204", items) == ""
    assert named_item("change maker", items) is items[0] and named_item("LAS204", items) is None


def test_report_names_of_minors():
    assert find_minor("Political Science/Internat. Affairs") == "Political Science/International Affairs"
    assert find_minor("Innovation & Entrepreneurship") == "Innovation and Entrepreneurship"
    assert find_minor("Mathematics") == "Mathematics" and find_minor("Cybersecurity") == find_minor("") == ""


def test_free_electives_can_count_for_a_minor():
    reqs = [requirement(f"{n} Free Elective") for n in ("First", "Second", "Third", "Fourth", "Fifth")]
    cats = make_categories({"areas": [{"name": "Free Electives", "note": "", "requirements": reqs}]}, CS)
    items, summary = add_minor(cats, "Political Science/International Affairs")
    assert sum(c["credits"] for c in summary["shared"]) == 9 and summary["extra_credits"] == 9  # 9 must be on top
    assert len(items) == 5 + 3


def test_a_new_student_with_no_courses_gets_a_plan():
    assert term_today(date(2026, 12, 29)) == "Fall 2026" and term_today(date(2027, 1, 10)) == "Fall 2026"
    assert term_today(date(2027, 3, 1)) == "Spring 2027" and term_today(date(2027, 7, 1)) == "Summer 2027"
    cats = make_categories({"areas": [{"name": "Major", "note": "", "requirements": [requirement("CSC243")]}]}, CS)
    assert make_semesters(cats, 16)


def test_failing_a_course_holds_back_what_needs_it():
    from copy import deepcopy

    from evaluation import fail_course
    def now(name, code):
        return {**requirement(name, 0, code, term="Spring 2027"), "retake": []}
    reqs = [now("MTH201", "MTH201"), now("AI and Data Science", "CSC460"), requirement("MTH305"), requirement("CSC464X or CSC464Y")]
    for r in reqs[:2]:
        r["state"], r["progress"], r["done"], r["courses"][0]["status"] = "progress", 3, 0, "progress"
    e = {"areas": [{"name": "Major", "note": "", "requirements": reqs, "done": 0, "progress": 6, "left": 6}],
         "done": 0, "progress": 6, "left": 6, "total": 12, "failed": []}

    def terms(evaluation, needs=(), added=()):
        cats = make_categories(evaluation, CS)
        items = [{**i, "needs": list(needs) if "464" in i["name"] else i["needs"]} for i in items_left(cats)]
        return {c["name"]: (s["term"], c) for s in make_semesters(cats, 16, {"added": list(added)}, items) for c in s["courses"]}
    assert terms(e)["MTH305"][0] == "Fall 2027"
    failed = deepcopy(e)
    fail_course(failed, "MTH201")
    after = terms(failed)
    assert after["MTH201"][0] == "Fall 2027" and after["MTH305"][0] == "Spring 2028"
    # A failed elective that something needs is retaken as that same course.
    fail_course(failed, "CSC460")
    after = terms(failed, needs=["CSC460"])
    assert after["AI and Data Science"][1]["codes"] == ["CSC460"] and after["AI and Data Science"][0] == "Fall 2027"
    assert after["CSC464X or CSC464Y"][0] == "Spring 2028"
    # A course the student placed too early gets a warning.
    early = terms(failed, added=[{**added("MTH305", "Fall 2027", replaces="MTH305#1"), "rejected": False}])["MTH305"][1]
    assert early["too_early"] == ["MTH201"]
