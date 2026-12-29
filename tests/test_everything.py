"""Clicks around at random on invented reports, and checks after every click that the plan still makes sense."""
import io
import os
import random

import accounts
import pytest
from app import count_progress, signer
from fake_reports import PROGRAMS, make
from minors import MINORS, add_minor, minor_choices, own_minor
from planner import COREQUISITES, EITHER, PREREQUISITES, find_plan, make_categories
from schedule import (credit_limit, current_term, full_options, items_left, is_lab_of, make_semesters, taken_codes, term_key,
                      upcoming_terms)
from test_accounts import Browser, state_in

RUNS, CLICKS = int(os.environ.get("RUNS", 12)), int(os.environ.get("CLICKS", 25))
JUNK = ["", "<b>x</b>", "None", "99999999", "-5", "Fall 1900", "é" * 200]


def check(state, trail):
    e, options = state["evaluation"], full_options(state["options"])
    cats, choices = make_categories(e, find_plan(e)), minor_choices(e)
    items, minor = add_minor(cats, options["minor"], options["added"], choices)
    limit = credit_limit(options, e["graduate"])
    semesters = make_semesters(cats, limit, options, items)
    where = {"added": [(a["code"], a["for"], a["kind"], a["confirmed"], a.get("done"), a.get("rejected"), a["credits"], a["term"]) for a in options["added"]],
             "last": trail[-3:], "options": {k: v for k, v in options.items() if k not in ("added", "sheet")}}

    # A failed course isn't taken, and it's planned again after the semester it was failed in.
    for f in e["failed"]:
        assert f["course"]["code"] not in taken_codes(cats), where
    assert e["done"] + e["progress"] + e["left"] == e["total"], where

    # No booked course still counts if it needs one that was failed in an earlier semester.
    failed = {f["course"]["code"]: f["course"]["term"] for f in e["failed"] if not f["because"]}
    for c in (c for cat in cats for r in cat["requirements"] for c in r["courses"] if c["status"] == "progress"):
        for need in PREREQUISITES.get(c["code"], []):
            assert need not in failed or need in taken_codes(cats) or term_key(c["term"]) <= term_key(failed[need]) or need in EITHER, where

    # Minors: one at most, never the student's own major.
    assert (minor is None) == (options["minor"] == ""), where
    assert options["minor"].lower() not in e["program"].lower() or not options["minor"], where

    # Progress always adds up, and the total is the major plus only what's on top of it.
    parts = count_progress(state)
    for name, part in parts.items():
        if part:
            assert abs(part["done"] + part["progress"] + part["left"] - part["total"]) < 0.01, (name, part, where)
            assert min(part.values()) >= 0 and part["percent"] <= part["soon"] <= 100, (name, part, where)
    assert parts["major"]["total"] == e["total"] and (parts["minor"] is None) == (minor is None), where
    if minor:
        assert parts["minor"]["total"] == minor["total"], where
        assert parts["on_top"]["total"] >= 9, (parts, where)  # LAU's rule
        assert parts["total"]["total"] == e["total"] + parts["on_top"]["total"], where
    else:
        assert parts["total"] == parts["major"], where

    # Nothing is planned twice, and nothing the student already has is planned again.
    planned = [(s["term"], c) for s in semesters for c in s["courses"]]
    from_plan = [c for _, c in planned if c.get("id") in {i["id"] for i in items}]
    assert len({c["id"] for c in from_plan}) == len(from_plan), where
    single = [c["codes"][0] for c in from_plan if len(c["codes"]) == 1]
    assert len(set(single)) == len(single), (sorted(single), where)
    taken = taken_codes(cats) | {a["code"] for a in options["added"] if a["confirmed"]}
    assert not set(single) & taken, (set(single) & taken, where)

    # Every course left is planned, except what the student's own courses cover.
    covered = {a["for"] for a in options["added"] if a["confirmed"]}
    assert {i["id"] for i in items} - {c["id"] for c in from_plan} <= covered, where

    # A lab is in the same semester as its course, unless the student moved one of them.
    moved = {i for i, *_ in options["skips"]} | {i for i, _ in options["closed"]}
    for one_term, one in planned:
        for other_term, other in planned:
            if one in from_plan and other in from_plan and one is not other and is_lab_of(one, other) and not {one["id"], other["id"]} & moved:
                assert one_term == other_term, (one["name"], one_term, other["name"], other_term, where)

    # Limits and order.
    when = {code: term for term, c in planned for code in c["codes"]}
    for s in semesters:
        cap = (options["summer_credits"] or 9) if s["term"].startswith("Summer") else limit
        mine = sum(c["credits"] for c in s["courses"] if c in from_plan)
        assert mine <= max(cap, 4) or len([c for c in s["courses"] if c in from_plan]) == 1, (s["term"], mine, cap, where)
        if s["term"].startswith("Summer") and not options["summer_credits"]:
            assert not [c for c in s["courses"] if c in from_plan], (s["term"], where)
    terms = [s["term"] for s in semesters]
    assert terms == sorted(set(terms), key=term_key), where
    skipped = {(i, t) for i, t, *_ in options["skips"]}
    closed = {tuple(c) for c in options["closed"]}
    for term, c in planned:
        if c not in from_plan:
            continue
        assert (c["id"], term) not in skipped and (c["id"], term.split()[0]) not in closed, where
        assert term != options["abroad_term"], where
        if term == options["electives_term"]:
            assert c["elective"], where
        for need in c["needs"]:
            if need in when and need not in taken:
                assert term_key(when[need]) < term_key(term), (c["name"], term, need, when[need], where)
        for need in (n for code in c["codes"] for n in COREQUISITES.get(code, [])):
            if need in when and need not in taken:
                assert term_key(when[need]) <= term_key(term), (c["name"], term, need, when[need], where)


def click(pick, user, state):
    """One random thing a student (or someone trying to break it) could do."""
    e, options = state["evaluation"], full_options(state["options"])
    cats = make_categories(e, find_plan(e))
    terms, left = [current_term(cats), *upcoming_terms(cats)], items_left(cats)
    items = add_minor(cats, options["minor"], options["added"], minor_choices(e))[0]
    planned = make_semesters(cats, credit_limit(options, e["graduate"]), options, items)
    codes = sorted({c for i in left for c in [*i["codes"], *i["options"]]} | taken_codes(cats)
                   | {"FIN301", "LAS207", "LAS207H", "ACC203", "PSY201", "XYZ999", "change maker", "Free Elective"})
    maybe = lambda value: pick.choice(JUNK) if pick.random() < 0.07 else value  # noqa: E731
    action = pick.choice(["credits", "settings", "abroad", "add_abroad", "add", "add", "add", "row", "row", "row", "minor", "minor",
                          "compare", "skip", "skip", "unskip", "open", "count_as", "nonsense", "failed", "failed", "unfailed"])
    data = {"page": pick.choice(["study", "completed", "abroad", "whatif", "x"])}
    if action == "credits":
        data |= {"max_credits": maybe(pick.randint(0, 30)), "summer_credits": maybe(pick.randint(0, 12))}
        data |= {"fill": "on"} if pick.random() < 0.5 else {}
    elif action == "settings":
        data["electives_term"] = maybe(pick.choice([*terms, ""]))
    elif action == "abroad":
        data |= {"abroad_term": maybe(pick.choice([*terms, "", ""])), "country": pick.choice(["", "Spain"]),
                 "university": maybe(pick.choice(["Michigan State University", "Masaryk University", "Made Up University", ""]))}
    elif action == "add_abroad":
        data |= {"title": maybe("Databases"), "for": maybe(pick.choice(left)["id"] if left else "")}
    elif action == "add":
        data |= {"code": maybe(pick.choice(codes)), "credits": maybe(pick.choice([1, 2, 3, 3, 3, 4])), "term": maybe(pick.choice(terms)),
                 "kind": pick.choice(["waitlist", "in", "done"]), "title": maybe("A course"),
                 "for": maybe(pick.choice(["auto", "auto", "auto", "", *([pick.choice(left)["id"]] if left else [])]))}
    elif action in ("row", "count_as"):
        data["id"] = maybe(pick.choice(options["added"])["id"] if options["added"] else "none")
        data["for"] = pick.choice(left)["id"] if left else ""
        action = pick.choice(["confirm", "unconfirm", "reject", "remove", "passed"]) if action == "row" else action
    elif action in ("minor", "compare"):
        data["minor"] = maybe(pick.choice([m["name"] for m in MINORS] + ["", "", own_minor(e)]))
    elif action == "skip":
        spots = [(s["term"], c) for s in planned for c in s["courses"]]
        if spots:
            term, course = pick.choice(spots)
            data |= {"id": maybe(course["id"]), "term": maybe(term), "with": maybe(pick.choice(spots)[1]["id"]),
                     "reason": maybe(pick.choice(["season", "offered", "conflict", "other"]))}
    elif action == "failed":
        current = [c["code"] for cat in cats for r in cat["requirements"] for c in r["courses"] if c["status"] == "progress"]
        data["code"] = maybe(pick.choice(current) if current else "CSC243")
    elif action == "unfailed":
        data["code"] = maybe(pick.choice(e["failed"])["course"]["code"] if e["failed"] else "CSC243")
    elif action == "unskip" and options["skips"]:
        data["id"], data["term"] = pick.choice(options["skips"])[:2]
    elif action == "open" and options["closed"]:
        data["id"], data["season"] = pick.choice(options["closed"])
    return {"action": action, **data}


@pytest.mark.parametrize("seed", range(int(os.environ.get("FIRST", 0)), int(os.environ.get("FIRST", 0)) + RUNS))
def test_random_clicking_never_breaks_the_plan(seed):
    pick = random.Random(seed)
    plan = pick.choice(list(PROGRAMS))
    listed = "business" not in plan
    free = pick.choice([0, 6, 12, 21])

    def report():
        return make(plan, seed, pick.choice([0, 0.3, 0.6, 0.95]), pick.choice([0, 0.1, 0.3]), free=free,
                    minor=pick.choice([None, "named", "listed", "listed"]) if listed else None,
                    minor_taken=pick.choice([(), (("ACC203", "done"),), (("ACC203", "done"), ("ECO202", "done"), ("FIN301", "progress"))]),
                    extra=() if free else pick.choice([(), ("ECO202", "PSY201")]),
                    failing=pick.choice([0, 0.2]), scale=pick.choice([1, 0.9, 1.1]), phone=pick.random() < 0.5)[0]

    user, guest = Browser(), seed % 3 == 0
    if not guest:
        user.post("/signup", email=f"random{seed}@example.com", password="long enough")

    def send(path, **data):
        """Guests carry their plan in the page. Students with an account have it saved."""
        nonlocal state
        page = user.post(path, **data, **({"state": signer.dumps(state)} if guest and state else {}))
        assert page.status_code == 200, (page.status_code, trail)
        text = page.data.decode()
        assert "id=\"study\"" in text and "<b>x</b>" not in text and "undefined" not in text.lower(), trail
        if guest:
            state = signer.loads(state_in(page))
        else:
            with user.client.session_transaction() as session:
                state = accounts.load_plan(session["user"])
        check(state, trail)

    state, trail = None, [plan]
    send("/result", report=(io.BytesIO(report()), "r.pdf"))
    for _ in range(CLICKS):
        upload = pick.random() < 0.04
        data = {"report": (io.BytesIO(report()), "r.pdf")} if upload else click(pick, user, state)
        trail.append("upload" if upload else data)
        send("/result" if upload else "/plan", **data)
