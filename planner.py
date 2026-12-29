"""Turns a degree evaluation into categories and a semester-by-semester plan.

If we have LAU's suggested plan for the program, courses follow LAU's order.
For every other program the order is our own: lower course numbers come first.
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
PLANS = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((HERE / "plans").glob("*.json"))]
PREREQUISITES, COREQUISITES, TITLES = (json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))
                                        for name in ("prerequisites", "corequisites", "titles"))
ASIDE = "Not part of the degree"
EITHER = {"CHM201": "CHM205", "CHM205": "CHM201"}  # one replaces the other
SEASONS = {"F": "Fall", "S": "Spring", "M": "Summer"}
CODE = re.compile(r"\b([A-Z]{3})\s?(\d{3}[A-Z]?)\b")
COMMON = {"elective", "electives", "course", "courses", "requirement", "requirements", "free", "cr",
          "credits", "and", "or", "of", "the", "any", "level", "above", "in", "from", "a", "las"}


def find_plan(evaluation):
    """Find LAU's suggested plan for this program and starting term, if we have it."""
    if evaluation["graduate"]:
        return None
    degree = evaluation["program"].split()[0].replace(".", "").upper()
    text = " ".join(evaluation[k] for k in ("program", "major", "concentration")).lower()
    return next((p for p in PLANS if evaluation["start"] in p["starts"] and p["match"][0] == degree
                 and all(re.search(rf"\b{word}\b", text) for word in p["match"][1:])
                 and not any(re.search(rf"\b{word}\b", text) for word in p.get("not", []))), None)


def curriculum(start):
    """LAU changed its programs for students starting in Fall 2026."""
    if not start:
        return ""
    season, year = start.split()
    return "new" if int(year) > 2026 or start == "Fall 2026" else "old"


def _order(when):
    return int(when[0]) * 3 + (1 if when[1] == "Y" else "FSM".index(when[1]))  # Y: LAU gives only the year


def when_text(when):
    return f"Year {when[0]}" + (f", {SEASONS[when[1]]}" if when[1] in SEASONS else "")


def _codes(name):
    return ["".join(match) for match in CODE.findall(name)]


def _category(area, codes):
    name = area.lower()
    if "english" in name or (codes and all(c.startswith("ENG") for c in codes)):
        return "English courses"
    if "baccalaureate" in name:
        return "Baccalaureate credits"
    if re.search(r"\blas|liberal arts", name):
        return "Liberal arts courses"
    return re.sub(r"\s*(requirements?|req\.)\s*$", "", area, flags=re.I) + " courses"


def _elective_terms(name, electives):
    if name in electives:
        return electives[name]
    words = set(re.findall(r"[a-z]+", name.lower())) - COMMON
    for elective, whens in electives.items():
        if words & (set(re.findall(r"[a-z]+", elective.lower())) - COMMON):
            return whens
    return []


def _describe(req, area, plan):
    """What we know about a requirement: category, title, LAU's term, choices, needs."""
    codes = _codes(req["name"])
    known = plan.get("requirements", {}).get(req["name"]) if plan else None
    if known:
        return {"category": known["category"], "title": known.get("title", ""), "codes": codes,
                "whens": sorted(known.get("when", []), key=_order),
                "needs": known.get("needs", []), "options": known.get("options", {}), "checked": True}
    listed = [plan["courses"][c] for c in codes if c in plan.get("courses", {})] if plan else []
    whens = [listed[0]["when"]] if listed else []
    if plan and not codes:
        whens = _elective_terms(req["name"], plan.get("electives", {}))
    return {"category": _category(area, codes), "codes": codes, "options": {},
            "title": " or ".join(dict.fromkeys(TITLES[c] for c in codes if c in TITLES)),
            "whens": sorted(whens, key=_order),
            "needs": PREREQUISITES.get(codes[0], []) if len(codes) == 1 else [],
            "checked": bool(codes) and all(c in PREREQUISITES for c in codes)
            and (len(codes) == 1 or not any(PREREQUISITES[c] for c in codes))}


def _slots(req, codes):
    """Split "9 credits of electives" into courses of up to 3 credits."""
    if codes or req["left"] <= 4:
        return [req["left"]]
    whole, rest = divmod(req["left"], 3)
    return [3] * int(whole) + ([rest] if rest else [])


def make_categories(evaluation, plan):
    taken = {c["code"] for a in evaluation["areas"] for r in a["requirements"] for c in r["courses"]}
    groups = {name: [] for name in (plan.get("categories", []) if plan else [])}
    notes = dict(plan.get("notes", {})) if plan else {}
    own_notes = bool(notes)
    for area in evaluation["areas"]:
        for req in area["requirements"]:
            about = _describe(req, area["name"], plan)
            slots = _slots(req, about["codes"])
            about["whens"] = about["whens"][-len(slots):]  # the last ones are still to come
            about["options"] = {c: t for c, t in about["options"].items() if c not in taken}
            groups.setdefault(about["category"], []).append({**req, **about, "slots": slots})
            if area["note"] and not own_notes:
                notes[about["category"]] = area["note"]
    categories = [{
        "name": name,
        "requirements": reqs,
        "note": notes.get(name, ""),
        "open": any(r["state"] == "left" for r in reqs),
        **{key: sum(r[key] for r in reqs) for key in ("done", "progress", "left")},
        "need": sum(r["need"] for r in reqs),
        "done_courses": [c for r in reqs for c in r["courses"] if c["status"] == "done"],
        "progress_courses": [c for r in reqs for c in r["courses"] if c["status"] == "progress"],
    } for name, reqs in groups.items() if reqs]
    # The minor's courses and extra ones aren't part of the degree, but the student has taken them.
    minor = [{**c, "minor": True} for c in evaluation.get("minor_courses", [])]
    aside = {c["code"]: c for c in [*evaluation.get("extra", []), *minor] if c["code"] not in taken}
    if aside:
        empty = {"done": 0, "progress": 0, "left": 0, "need": 0, "note": ""}
        categories.append({**empty, "name": ASIDE, "open": False, "aside": True, "done_courses": [], "progress_courses": [],
                           "requirements": [{**empty, "name": ASIDE, "state": "done", "courses": list(aside.values())}]})
    failed = [{**f["course"], "req": f["req"], "because": f.get("because", "")} for f in evaluation.get("failed", [])]
    if failed and categories:  # still the current semester, even if every course in it was failed
        categories[0]["failed"] = failed
    return categories
