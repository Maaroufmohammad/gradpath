"""Suggests courses at a host university that might count for what is left.

"Accepted" courses come from LAU's Course Transfer Database: LAU gave another student
credit for them. Everything else is a guess from the course's name. LAU decides each time.
"""
import difflib
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote_plus

from planner import PLANS

HERE = Path(__file__).parent
DATA = json.loads((HERE / "abroad.json").read_text(encoding="utf-8"))
FOUND = DATA["found"]
# LAU's list of accepted courses isn't in the public code. Without it, only possible matches show.
ACCEPTED = json.loads((HERE / "accepted.json").read_text(encoding="utf-8")) if (HERE / "accepted.json").exists() else {}
UNIVERSITIES = sorted([{"name": n, "country": u["country"], "count": len(u["courses"])} for n, u in ACCEPTED.items()]
                      + [{**u, "count": 0} for u in DATA["others"]], key=lambda u: (u["country"], u["name"]))
# LAU has given credit for one of these when the student's plan asks for the other.
RELATED = {"MTH312": ["MTH301"], "MTH301": ["MTH312"]}
COMMON = {"introduction", "to", "the", "of", "and", "in", "for", "a", "an", "i", "ii", "iii", "fundamental", "principle",
          "applied", "advanced", "basic", "course", "intro", "with", "on", "lab", "topic", "from", "one", "any"}


def _plan_options(names):
    return {code for plan in PLANS for name, req in plan.get("requirements", {}).items()
            if name in names for code in req.get("options", {})}


TRACKS = _plan_options({"AI and Data Science", "Security and Networks", "Software Development"})
CHANGE_MAKERS = _plan_options({"Change Makers"})


def words(name):
    """The meaningful words of a course name, without codes like CSE 404 or (COMP-302)."""
    name = re.sub(r"\([^)]*\d[^)]*\)|\b[A-Z]{2,5}[ -]?\d{3,5}\w*\b", " ", name)
    return {w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-zà-ÿ]+", name.lower())} - COMMON


# The same course name accepted from any university is a good sign.
BY_NAME = {}
for _name, _university in ACCEPTED.items():
    for _course in _university["courses"]:
        BY_NAME.setdefault(tuple(sorted(words(_course["name"]))), []).append((_name, _course))
BY_NAME.pop((), None)


def _key(name):
    return " ".join(re.findall(r"\w+", name.lower()))


# A few courses were counted as different LAU courses for different students.
OUTCOMES = {}
for _name, _university in ACCEPTED.items():
    for _course in _university["courses"]:
        OUTCOMES.setdefault((_name, _key(_course["name"])), set()).add(" + ".join(_course["codes"]))


def _clean(name):
    name = unicodedata.normalize("NFD", name.lower())
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = re.sub(r"\buni(v|versitat|versita|versite|versidad)?\b\.?", "university", name)
    return " ".join(w for w in re.findall(r"[a-z0-9]+", name) if w not in ("the", "of"))


def find_university(name):
    """Return (name to use, similar names). A small typo becomes the university we know."""
    typed = " ".join(name.split())[:80]
    known = {_clean(u["name"]): u["name"] for u in UNIVERSITIES}
    if _clean(typed) in known:
        return known[_clean(typed)], []
    close = difflib.get_close_matches(_clean(typed), known, n=3, cutoff=0.75)
    if close and difflib.SequenceMatcher(None, _clean(typed), close[0]).ratio() >= 0.92:
        return known[close[0]], []
    return typed, [known[c] for c in close]


def _similar(a, b):
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 2 and (a <= b or b <= a)))


def _plain(code):
    return re.sub(r"(?<=\d)H$", "", code)  # LAS208H is the honors version of LAS208


def _counts_for(item, taken):
    """Return a test: would credit for this LAU code fill this requirement?"""
    if item["codes"]:
        wanted = set(item["codes"]) | {r for c in item["codes"] for r in RELATED.get(c, [])}
        return lambda code: _plain(code) in wanted
    name, listed = item["name"].lower(), set(item["options"])
    if name == "any track elective":
        listed = TRACKS
    elif "change makers" in name:
        listed = listed or CHANGE_MAKERS
    level = re.search(r"\b(math|mth)\b.*level (\d)00", name)
    if level:
        return lambda code: code.startswith("MTH") and int(code[3]) >= int(level[2]) and _plain(code) not in taken
    if "free elective" in name:
        return lambda code: code[-3:].isdigit() and 2 <= int(code[-3]) <= 4 and _plain(code) not in taken
    return lambda code: _plain(code) in listed and _plain(code) not in taken


def suggest(items, taken, university, term, only_electives=False, sheet=()):
    """For each course left: what LAU accepted before, possible matches, and a search link."""
    season = term.split()[0] if term else ""
    needed = taken | {code for i in items for code in i["codes"]}
    running = [(name, ects, words(name)) for name, ects in sheet]
    names = [w for _, _, w in running]
    rows = []
    for item in items:
        if only_electives and not item["elective"]:
            continue
        counts, matches = _counts_for(item, needed if item["elective"] else taken), []
        for i, course in enumerate(ACCEPTED.get(university, {}).get("courses", [])):
            if any(counts(code) for code in course["codes"]):
                seasons = {t.split()[0] for t in course["terms"]}
                matches.append({
                    "key": f"a{i}", "name": course["name"], "ects": course["ects"], "accepted": True,
                    "as": " + ".join(course["codes"]), "credits": course["credits"] / len(course["codes"]),
                    "other": " and ".join(sorted(OUTCOMES[university, _key(course["name"])] - {" + ".join(course["codes"])})),
                    "when": course["terms"][-1], "same": season in seasons,
                    "listed": (words(course["name"]) in names) if sheet else None})
        known = {tuple(sorted(words(m["name"]))) for m in matches}
        for i, course in enumerate(FOUND.get(university, [])):
            if {item["name"], *item["codes"], *item["options"]} & set(course["for"]) and tuple(sorted(words(course["name"]))) not in known:
                matches.append({"key": f"f{i}", "name": course["name"], "ects": course["ects"], "accepted": False,
                                "source": course["source"], "note": course["note"], "credits": item["credits"],
                                "when": course["season"].lower(), "same": course["season"] == season, "listed": None})
        topics = [words(t) for t in ([item["title"]] if item["codes"] else item["options"].values())]
        for i, (name, ects, own) in enumerate(running):
            elsewhere = next((u for u, c in BY_NAME.get(tuple(sorted(own)), []) if any(counts(x) for x in c["codes"])), "")
            if tuple(sorted(own)) not in known and (elsewhere or any(_similar(own, t) for t in topics)):
                matches.append({"key": f"s{i}", "name": name, "ects": ects, "accepted": False, "credits": item["credits"],
                                "note": f"LAU accepted a course with this name from {elsewhere}" if elsewhere
                                else "From your Excel sheet", "when": "", "same": True, "listed": True})
        matches.sort(key=lambda m: (m["listed"] is False, not m["accepted"], not m["same"], m["name"]))
        topic = item["title"] if item["codes"] and item["title"] else item["name"]
        rows.append({"item": item, "matches": matches, "search": "https://www.google.com/search?q=" + quote_plus(
            f"{university} {topic} course in English exchange students")})
    return sorted(rows, key=lambda r: not r["matches"])


def useful_courses(items, taken, university, courses):
    """Keep only the sheet's courses that could matter, so a saved plan stays small."""
    accepted = {tuple(sorted(words(c["name"]))) for c in ACCEPTED.get(university, {}).get("courses", [])}
    rows = suggest(items, taken, university, "", sheet=courses)
    matched = {m["name"] for r in rows for m in r["matches"] if m["key"][0] == "s"}
    return [c for c in courses if c[0] in matched or tuple(sorted(words(c[0]))) in accepted][:300]
