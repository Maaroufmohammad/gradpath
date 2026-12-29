"""Works out what each minor would add to a student's plan."""
import json
import re
from difflib import get_close_matches
from pathlib import Path

from planner import COREQUISITES, PREREQUISITES
from schedule import items_left, make_semesters, taken_codes, term_key

HERE = Path(__file__).parent
MINORS = json.loads((HERE / "minors.json").read_text(encoding="utf-8"))
NOT_TAUGHT = json.loads((HERE / "not_taught.json").read_text(encoding="utf-8"))  # missing from this year's catalog
ENTRY = {"ENG101", "ENG102", "CHM101", "CHM005"}  # first-year courses, settled early in any degree
EITHER = {"CHM201": "CHM205", "CHM205": "CHM201"}  # one replaces the other
OUTSIDE = 9  # LAU: at least 9 credits of a minor must come from outside the student's program


def _plain(words):
    return re.sub(r"[^a-z]+", " ", words.lower().replace("&", " and ")).replace("minor in", "").strip()


def find_minor(text):
    """The minor a report names, even if it's spelled a little differently."""
    names = {_plain(m["name"]): m["name"] for m in MINORS}
    close = get_close_matches(_plain(text), names, 1, 0.85) if text else []
    return names[close[0]] if close else ""


def own_minor(evaluation):
    """The name of the minor on the report, if we know what it needs."""
    name = evaluation.get("minor", "")
    return find_minor(name) or (name if evaluation.get("minor_plan") else "")


def minor_choices(evaluation):
    """Every minor this student could take: never their own major. The report's own rules win over ours."""
    major = f" {_plain(evaluation.get('program', ''))} | {_plain(evaluation.get('major', ''))} "
    choices = [m for m in MINORS if f" {_plain(m['name'])} " not in major]
    if evaluation.get("minor_plan"):
        name = own_minor(evaluation)
        known = {c: i for m in MINORS for g in m["groups"] for c, i in g["courses"].items()}
        ours = next((m for m in MINORS if m["name"] == name), {"source": ""})
        groups = [{**g, "courses": {code: known[code] if code in known and not info["title"] else info
                                    for code, info in g["courses"].items()}} for g in evaluation["minor_plan"]["groups"]]
        choices = [m for m in choices if m["name"] != name]
        choices.append({**evaluation["minor_plan"], "name": name, "source": ours["source"], "groups": groups, "own": True})
    return choices


def _is_free(item):
    return "free elective" in item["name"].lower()


def _move_to_free_electives(items, categories, minor, covered):
    """If the student leaves their minor, courses they took for it can fill free electives instead."""
    wanted = {c for g in minor["groups"] for c in g["courses"]} if minor else set()
    spare = [c for cat in categories if cat.get("aside") for r in cat["requirements"] for c in r["courses"]
             if c.get("minor") and c["code"] not in wanted]
    for course in spare:
        item = next((i for i in items if _is_free(i) and i["credits"] >= course["credits"] and i["id"] not in covered), None)
        if item:
            item["credits"] -= course["credits"]
    return [i for i in items if i["credits"] > 0]


def add_minor(categories, name, added=(), choices=MINORS):
    """Return (items with the minor's courses added, a summary of the minor)."""
    items = [dict(i) for i in items_left(categories)]
    minor = next((m for m in choices if m["name"] == name), None)
    added = [a for a in added if a["confirmed"]]
    if any(m.get("own") for m in choices) and not (minor and minor.get("own")):
        items = _move_to_free_electives(items, categories, minor, {a["for"] for a in added})
    if not minor:
        return items, None
    in_degree = taken_codes([c for c in categories if not c.get("aside")]) | {a["code"] for a in added if a["for"]}
    taken = taken_codes(categories) | {a["code"] for a in added}
    covered = {a["for"] for a in added}
    named = {code: i for i in items for code in i["codes"]}
    used, have, shared, extra, open_credits = set(), [], [], [], 0

    def blocked(code):
        return any(code in group and used & set(group) for group in minor["exclusive"])

    def slot(code, credits):
        """A choice in the degree this course can fill: one that lists it, or a free elective."""
        open_items = [i for i in items if "choice" not in i and i["id"] not in covered]
        listed = next((i for i in open_items if code in i["options"]), None)
        # LAU wants 9 credits on top of the degree, so only the rest can come from free electives.
        inside = sum(c["credits"] for c in shared) + sum(c["credits"] for c in have if not c["outside"])
        if listed or inside + credits > minor["total"] - OUTSIDE:
            return listed
        return next((i for i in open_items if _is_free(i) and i["credits"] == credits and code[-3:][:1] >= "2"), None)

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
            return 2 if slot(code, group["courses"][code]["credits"]) else 4 if missing(code) else 3 if group["courses"][code]["title"] else 3.5
        while need > 0:
            left = [c for c in group["courses"] if c not in used and not blocked(c)]
            if not left:
                break
            code = min(left, key=rank)
            info = group["courses"][code]
            course = {"code": code, "title": info["title"], "credits": info["credits"],
                      "outside": code not in in_degree}
            kind = rank(code)
            if kind == 0:
                have.append(course)
            elif kind == 1:
                shared.append(course)
            elif slot(code, info["credits"]):
                item = slot(code, info["credits"])
                item.update(choice=code, codes=[code], title=f"{code} {info['title']}", tag="minor",
                            needs=PREREQUISITES.get(code, item["needs"]))
                shared.append(course)
            else:
                extra.append(course)
            used.add(code)
            need -= info["credits"]
    more = max(0, OUTSIDE - open_credits - sum(c["credits"] for c in extra + [h for h in have if h["outside"]]))
    chosen = [c["code"] for c in shared + extra]
    for course in extra:
        code = course["code"]
        items.append({"id": f"minor {code}", "name": code, "title": course["title"], "codes": [code],
                      "credits": course["credits"], "needs": PREREQUISITES.get(code, []),
                      "checked": code in PREREQUISITES, "order": int(code.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")[0]) * 3 - 3, "options": {},
                      "elective": False, "tag": "minor", "label": code})
    for i in range(int(-(-open_credits // 3))):
        items.append({"id": f"minor open {i}", "name": f"{name} minor course", "title": "Choose it with your advisor",
                      "codes": [], "credits": min(3, open_credits - 3 * i), "needs": [], "checked": True, "order": 6,
                      "options": {}, "elective": True, "tag": "minor", "label": "Minor course"})
    for i in range(int(-(-more // 3))):
        items.append({"id": f"minor extra {i}", "name": f"{name} minor course",
                      "title": "One more course from the minor's list", "codes": [], "credits": min(3, more - 3 * i),
                      "needs": [], "checked": True, "order": 9, "options": {}, "elective": True,
                      "tag": "minor", "label": "Minor course"})
    return items, {"name": name, "source": minor["source"], "total": minor["total"], "own": minor.get("own", False),
                   "codes": sorted({c for g in minor["groups"] for c in g["courses"]}), "have": have, "shared": shared, "extra": extra,
                   "more": more, "open": open_credits, "extra_credits": sum(c["credits"] for c in extra) + open_credits + more,
                   "before": sorted({n for code in chosen for n in missing(code)}),
                   "not_taught": [code for code in chosen if code in NOT_TAUGHT["codes"]]}


def compare_minors(categories, choices, max_credits, options):
    """Every minor the student could take, easiest first."""
    rows = []
    for minor in choices:
        items, summary = add_minor(categories, minor["name"], options["added"], choices)
        semesters = make_semesters(categories, max_credits, options, items)
        rows.append({**summary, "finish": semesters[-1]["term"] if semesters else "",
                     "semesters": len([s for s in semesters if not s["term"].startswith("Summer")])})
    return sorted(rows, key=lambda r: (r["extra_credits"], r["name"]))


def side_by_side(categories, name, max_credits, options, choices=MINORS):
    """The student's plan now, next to the plan with another minor, or with none."""
    if name not in {m["name"] for m in choices}:
        name = ""
    if name == options["minor"]:
        name = ""  # comparing your own minor shows life without it
    if name == options["minor"]:
        return None
    items_now, now = add_minor(categories, options["minor"], options["added"], choices)
    items, new = add_minor(categories, name, options["added"], choices)
    before = make_semesters(categories, max_credits, options, items_now)
    after = make_semesters(categories, max_credits, options, items)
    left, right = {s["term"]: s for s in before}, {s["term"]: s for s in after}
    had = {c["code"] for c in now["have"] if c["outside"]} if now else set()
    counts = {c["code"] for c in new["have"]} if new else set()
    return {"name": name, "now": now, "new": new, "kept": sorted(had & counts), "lost": sorted(had - counts),
            "extra_credits": (new["extra_credits"] if new else 0) - (now["extra_credits"] if now else 0),
            "rows": [{"term": t, "before": left.get(t), "after": right.get(t)} for t in sorted({*left, *right}, key=term_key)],
            "finish_before": before[-1]["term"] if before else "", "finish_after": after[-1]["term"] if after else ""}
