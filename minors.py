"""Works out what each minor would add to a student's plan."""
import json
from pathlib import Path

from planner import COREQUISITES, PREREQUISITES
from schedule import items_left, make_semesters, taken_codes, term_key

HERE = Path(__file__).parent
MINORS = json.loads((HERE / "minors.json").read_text(encoding="utf-8"))
NOT_TAUGHT = json.loads((HERE / "not_taught.json").read_text(encoding="utf-8"))  # missing from this year's catalog
ENTRY = {"ENG101", "ENG102", "CHM101", "CHM005"}  # first-year courses, settled early in any degree
EITHER = {"CHM201": "CHM205", "CHM205": "CHM201"}  # one replaces the other
OUTSIDE = 9  # LAU: at least 9 credits of a minor must come from outside the student's program


def add_minor(categories, name, added=()):
    """Return (items with the minor's courses added, a summary of the minor)."""
    items = [dict(i) for i in items_left(categories)]
    minor = next((m for m in MINORS if m["name"] == name), None)
    if not minor:
        return items, None
    added = [a for a in added if a["confirmed"]]
    taken = taken_codes(categories) | {a["code"] for a in added}
    covered = {a["for"] for a in added}
    named = {code: i for i in items for code in i["codes"]}
    used, have, shared, extra, open_credits = set(), [], [], [], 0

    def blocked(code):
        return any(code in group and used & set(group) for group in minor["exclusive"])

    def slot(code):
        return next((i for i in items if code in i["options"] and "choice" not in i
                     and i["id"] not in covered), None)

    def missing(code):
        ready = taken | used | set(named) | ENTRY
        return [n for n in PREREQUISITES.get(code, []) + COREQUISITES.get(code, [])
                if n not in ready and EITHER.get(n) not in ready]

    for group in minor["groups"]:
        need = group["credits"]
        if group.get("open"):  # LAU doesn't list these courses
            open_credits += need
            continue
        # Use what the student has, then what the degree already asks for, then new courses.
        def rank(code):
            if code in taken or code in named:
                return 0 if code in taken else 1
            if code in NOT_TAUGHT["codes"]:
                return 5
            return 2 if slot(code) else 4 if missing(code) else 3
        while need > 0:
            left = [c for c in group["courses"] if c not in used and not blocked(c)]
            if not left:
                break
            code = min(left, key=rank)
            info = group["courses"][code]
            course = {"code": code, "title": info["title"], "credits": info["credits"]}
            kind = rank(code)
            if kind == 0:
                have.append(course)
            elif kind == 1:
                shared.append(course)
            elif slot(code):
                item = slot(code)
                item.update(choice=code, codes=[code], title=f"{code} {info['title']}", tag="minor",
                            needs=PREREQUISITES.get(code, item["needs"]))
                shared.append(course)
            else:
                extra.append(course)
            used.add(code)
            need -= info["credits"]
    more = max(0, OUTSIDE - open_credits - sum(c["credits"] for c in extra))
    chosen = [c["code"] for c in shared + extra]
    for course in extra:
        code = course["code"]
        items.append({"id": f"minor {code}", "name": code, "title": course["title"], "codes": [code],
                      "credits": course["credits"], "needs": PREREQUISITES.get(code, []),
                      "checked": code in PREREQUISITES, "order": int(code.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")[0]) * 3 - 3, "options": {},
                      "elective": False, "tag": "minor", "label": code})
    for i in range(-(-open_credits // 3)):
        items.append({"id": f"minor open {i}", "name": f"{name} minor course", "title": "Choose it with your advisor",
                      "codes": [], "credits": min(3, open_credits - 3 * i), "needs": [], "checked": True, "order": 6,
                      "options": {}, "elective": True, "tag": "minor", "label": "Minor course"})
    for i in range(-(-more // 3)):
        items.append({"id": f"minor extra {i}", "name": f"{name} minor course",
                      "title": "One more course from the minor's list", "codes": [], "credits": min(3, more - 3 * i),
                      "needs": [], "checked": True, "order": 9, "options": {}, "elective": True,
                      "tag": "minor", "label": "Minor course"})
    return items, {"name": name, "source": minor["source"], "have": have, "shared": shared, "extra": extra,
                   "more": more, "open": open_credits, "extra_credits": sum(c["credits"] for c in extra) + open_credits + more,
                   "before": sorted({n for code in chosen for n in missing(code)}),
                   "not_taught": [code for code in chosen if code in NOT_TAUGHT["codes"]]}


def compare_minors(categories, program, max_credits, options):
    """Every minor except the student's own major, easiest first."""
    rows = []
    for minor in MINORS:
        if minor["name"].lower() in program.lower():
            continue
        items, summary = add_minor(categories, minor["name"], options["added"])
        semesters = make_semesters(categories, max_credits, options, items)
        rows.append({**summary, "finish": semesters[-1]["term"] if semesters else "",
                     "semesters": len([s for s in semesters if not s["term"].startswith("Summer")])})
    return sorted(rows, key=lambda r: (r["extra_credits"], r["name"]))


def side_by_side(categories, name, max_credits, options):
    """The same plan without and with a minor, semester by semester."""
    items, summary = add_minor(categories, name, options["added"])
    if not summary:
        return None
    without = make_semesters(categories, max_credits, options)
    together = make_semesters(categories, max_credits, options, items)
    left, right = {s["term"]: s for s in without}, {s["term"]: s for s in together}
    terms = sorted({*left, *right}, key=term_key)
    return {**summary, "rows": [{"term": t, "without": left.get(t), "with": right.get(t)} for t in terms],
            "finish_without": without[-1]["term"] if without else "", "finish_with": together[-1]["term"] if together else ""}
