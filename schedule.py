"""Places everything that is left into semesters, using the student's choices."""
import re
from copy import deepcopy
from datetime import date

from planner import CODE, COREQUISITES, EITHER, PREREQUISITES, TITLES, _order

MOST_CREDITS, SUMMER_LIMIT = 21, 9  # LAU's maximum in a fall or spring semester, and in a summer
LAST_DAY_TO_ADD = {"Spring": (1, 31), "Summer": (6, 15), "Fall": (9, 15)}  # roughly
DEFAULTS = {"max_credits": 0, "summer_credits": 0, "fill": False, "electives_term": "", "abroad_term": "", "university": "", "university_country": "", "sheet": {}, "minor": "", "compare": "",
            "skips": [], "closed": [], "added": []}

# LAU's suggested plans use summers for these, so they're the likeliest to be offered.
EASY_IN_SUMMER = ("Liberal arts courses", "English courses", "Math courses", "Science courses")


def term_key(term):
    return int(term.split()[-1]), ("Spring", "Summer", "Fall").index(term.split()[0])


def next_term(term, summers=False):
    season, year = term.split()[0], int(term.split()[-1])
    if season == "Fall":
        return f"Spring {year + 1}"
    return f"Summer {year}" if season == "Spring" and summers else f"Fall {year}"


def booked_too_early(categories, code, term=""):
    """Students book the next semester before grades are out. Which booked courses need the one they failed?"""
    current = [c for cat in categories for r in cat["requirements"] for c in r["courses"]]
    if EITHER.get(code) in {c["code"] for c in current}:
        return []
    return [c["code"] for c in current if c["status"] == "progress" and code in PREREQUISITES.get(c["code"], [])
            and (not term or term_key(c["term"]) > term_key(term))]


def term_today(today=None):
    """The semester whose registration has already closed, for students with no courses yet."""
    today = today or date.today()
    for season in ("Fall", "Summer", "Spring"):
        if today > date(today.year, *LAST_DAY_TO_ADD[season]):
            return f"{season} {today.year}"
    return f"Fall {today.year - 1}"


def current_term(categories):
    terms = [c["term"] for cat in categories for r in cat["requirements"] for c in r["courses"]]
    terms += [c["term"] for cat in categories for c in cat.get("failed", [])]
    return max(terms, key=term_key) if terms else term_today()


def first_term(categories):
    terms = [c["term"] for cat in categories for r in cat["requirements"] for c in r["courses"]]
    return min(terms, key=term_key) if terms else ""


def taken_codes(categories):
    return {c["code"] for cat in categories for r in cat["requirements"] for c in r["courses"]}


def can_still_add(term, today=None):
    """Is the newest semester on the report still open for adding courses?"""
    today = today or date.today()
    month, day = LAST_DAY_TO_ADD[term.split()[0]]
    return today <= date(int(term.split()[-1]), month, day)


def full_options(saved):
    """Saved choices with the defaults filled in. Older plans chose a pace instead of credits."""
    options = {**DEFAULTS, **saved}
    old_pace, old_summers = options.pop("pace", "normal"), options.pop("summers", False)
    if old_pace in ("fast", "max"):
        options.update(max_credits=21 if old_pace == "max" else 18, summer_credits=SUMMER_LIMIT, fill=True)
    elif old_summers:
        options["summer_credits"] = SUMMER_LIMIT
    return options


def most_allowed(graduate=False):
    return 12 if graduate else MOST_CREDITS


def credit_limit(options, graduate=False):
    """The most credits to plan in a fall or spring semester."""
    return min(options["max_credits"] or (9 if graduate else 16), most_allowed(graduate))


def _fill(items, space, waiting):
    """Choose the courses that fill the semester best, favouring those that unlock others."""
    def value(item):
        unlocks = sum(any(c in other["needs"] for c in item["codes"]) for other in waiting)
        return unlocks * 100 - item["order"]
    best = {0: (0, [])}  # credits used -> (value, courses)
    for item in items:
        for used, (worth, chosen) in sorted(best.items(), key=lambda x: x[0], reverse=True):
            total = used + item["credits"]
            if total <= space and (total not in best or worth + value(item) > best[total][0]):
                best[total] = (worth + value(item), chosen + [item])
    return best[max(best)][1]


def items_left(categories):
    """One item for every course the student still has to take."""
    items = []
    for cat in categories:
        for req in cat["requirements"]:
            if req["state"] != "left":
                continue
            for i, credits in enumerate(req["slots"]):
                if req["whens"]:
                    order = _order(req["whens"][min(i, len(req["whens"]) - 1)])
                elif req["codes"]:
                    order = int(req["codes"][0][3]) * 3 - 3  # 200s, then 300s, ...
                else:
                    order = 3 + 2 * i  # spread the electives out
                items.append({"id": f"{req['name']}#{i + 1}", "name": req["name"], "title": req["title"],
                              "codes": req["codes"], "credits": credits, "needs": req["needs"],
                              "checked": req["checked"], "order": order, "options": req["options"],
                              "elective": not req["codes"], "tag": "", "summer": cat["name"] in EASY_IN_SUMMER,
                              "label": req["name"] + (f" ({i + 1})" if len(req["slots"]) > 1 else "")})
    return items


def with_added_courses(evaluation, categories, added):
    """The report as it looks once the student's confirmed courses are counted as in progress or completed."""
    slots = {i["id"]: i for i in items_left(categories)}
    view = deepcopy(evaluation)
    requirements = {r["name"]: r for a in view["areas"] for r in a["requirements"]}
    for course in added:
        slot = slots.get(course["for"])
        if not course["confirmed"] or not slot or slot["credits"] <= 0:
            continue
        req, status = requirements[slot["name"]], "done" if course.get("done") else "progress"
        counts = min(slot["credits"], course["credits"])
        slot["credits"] -= counts
        req["courses"].append({"code": course["code"], "title": course["title"], "credits": course["credits"],
                               "term": course["term"], "status": status})
        req["left"] -= counts
        req[status] += counts
        if not req["left"]:
            req["state"] = "progress" if req["progress"] else "done"
        view["left"] -= counts
        view[status] += counts
    return view


CHANGE_MAKERS = {"LAS201", "LAS202", "LAS203", "LAS205", "LAS206", "LAS207", "LAS208", "LAS209", "LAS210", "LAS217",
                 "LAS301", "LAS302", "LAS303", "LAS304"}


def named_item(text, items, covered=()):
    """The requirement whose name the student typed instead of a course code, like "change maker"."""
    def plain(words):
        return re.sub(r"[^a-z]", "", words.lower()).rstrip("s")
    return next((i for i in items if i["id"] not in covered and plain(text) and plain(i["name"]) == plain(text)
                 and not CODE.fullmatch(i["name"])), None)


def match_item(code, items, covered=()):
    """Which requirement would this course fill? The most specific one that isn't covered yet."""
    listed = {c for i in items if "track" in i["title"].lower() for c in i["options"]}

    def level(item):  # "MATH Elective level 300 and above"
        found = re.search(r"\b(\d)00 (?:level )?(?:and|or) above", item["name"])
        return (found and code[3:4] >= found[1] and code[3:4].isdigit()
                and any(option[:3] == code[:3] for option in item["options"]))

    if re.fullmatch(r"[A-Z]{3,4}\d{3}H", code):  # an honors section counts like the course itself
        code = code[:-1]
    rules = (lambda i: code in i["codes"], lambda i: code in i["options"], level,
             lambda i: "change maker" in i["name"].lower() and code in CHANGE_MAKERS,
             lambda i: "any track" in i["name"].lower() and code in listed,
             lambda i: "free elective" in i["name"].lower())
    free = [i for i in items if i["id"] not in covered]
    return next((i["id"] for rule in rules for i in free if rule(i)), "")


def _comes_first(a, b):
    """Without known prerequisites, guess whether course a should come before b."""
    for first in a["codes"]:
        for second in b["codes"]:
            if first[:3] != second[:3]:
                continue
            x, y = int(first[3:6]), int(second[3:6])
            if x // 100 < y // 100:
                return True
            # Neighbours like 201 and 202 are a sequence if they're named I and II, or have no name.
            named = a["title"] and b["title"]
            sequence = re.search(r" I$", a["title"]) and re.search(r" II$", b["title"])
            if y - x == 1 and b["credits"] > 1 and (sequence or not named):
                return True
    return False


def is_lab_of(lab, course):
    """A lab goes with its course: CSC243B with CSC243, or a 1-credit course LAU lists as taken together."""
    return any(b != a and (b[:-1] == a and b[-1] in "BL" or lab["credits"] <= 1 and a in COREQUISITES.get(b, []))
               for a in course["codes"] for b in lab["codes"] if len(lab["codes"]) == 1 and len(course["codes"]) == 1)


def _retakes(categories, waiting):
    """If another course needs a failed elective, that same elective has to be retaken, not just any other choice."""
    failed = [(c["code"], c.get("req", "")) for cat in categories for c in cat.get("failed", [])]
    failed += [(code, r["name"]) for cat in categories for r in cat["requirements"] if r["state"] == "left" for code in r.get("retake", [])]
    for code, name in failed:
        if any(code in i["codes"] for i in waiting) or not any(code in i["needs"] for i in waiting):
            continue
        spot = next((i for i in waiting if not i["codes"] and (code in i["options"] or i["name"] == name)), None)
        if spot:
            again = {**spot, "codes": [code], "title": f"Retake {code} {TITLES.get(code, '')}".strip(), "needs": PREREQUISITES.get(code, [])}
            waiting = [again if i is spot else i for i in waiting]
    return waiting


def _with_labs(waiting, moved):
    """Join each course and its lab, so they land in the same semester. If the student moved one of them, leave both alone."""
    joined, used = [], set()
    for course in waiting:
        if course["id"] in used or course["id"] in moved:
            continue
        labs = [i for i in waiting if i is not course and i["id"] not in used | moved and is_lab_of(i, course)]
        if not labs or any(is_lab_of(course, other) for other in waiting):
            continue
        parts = [course, *labs]
        codes = [c for p in parts for c in p["codes"]]
        used |= {p["id"] for p in parts}
        joined.append({**course, "codes": codes, "credits": sum(p["credits"] for p in parts), "parts": parts,
                       "needs": [n for n in dict.fromkeys(n for p in parts for n in p["needs"]) if n not in codes],
                       "checked": all(p["checked"] for p in parts), "elective": all(p["elective"] for p in parts), "order": min(p["order"] for p in parts)})
    return sorted([i for i in waiting if i["id"] not in used] + joined, key=lambda i: i["order"])


def _apart(courses):
    return [p for c in courses for p in c.get("parts", [c])]


def _ready(item, waiting, passed, known):
    if not all(n in passed or n not in known for n in item["needs"]):
        return False
    return item["checked"] or not any(_comes_first(other, item) for other in waiting if other is not item)


def _add_to_current(categories, waiting, skips, known, now, limit, confirmed):
    """Fill the free space in the newest semester. Courses taken now can't unlock others yet."""
    current = [c for cat in categories for r in cat["requirements"] for c in r["courses"] if c["status"] == "progress"]
    busy = sum(c["credits"] for c in current) + sum(c["credits"] for c in confirmed)
    finished = taken_codes(categories) - {c["code"] for c in current}
    unfinished = [{"codes": [c["code"]], "title": c["title"], "credits": c["credits"]} for c in current
                  if CODE.fullmatch(c["code"])]
    taking = finished | {c["code"] for c in current}
    ready = [i for i in waiting if (i["id"], now) not in skips and _ready(i, waiting + unfinished, finished, known)
             and all(n in taking or n in i["codes"] or n not in known
                     for code in i["codes"] for n in COREQUISITES.get(code, []))]
    return _fill(ready, limit - busy, waiting), busy


def make_semesters(categories, max_credits, options=None, items=None):
    options = {**DEFAULTS, **(options or {})}
    now = current_term(categories)
    if not now:
        return []
    waiting = sorted(items if items is not None else items_left(categories), key=lambda i: i["order"])
    waiting = _retakes(categories, waiting)
    passed = taken_codes(categories)  # current courses count as passed
    known = passed | {code for i in waiting for code in i["codes"]}

    # Courses the student added count only once confirmed: approved by LAU, or off the waitlist.
    fixed, pending = {}, {}
    for added in options["added"]:
        past = term_key(added["term"]) < term_key(now)
        if past and not added["confirmed"]:
            continue
        course = {"name": added["code"], "title": added["title"], "credits": added["credits"],
                  "codes": [added["code"]], "id": added["id"], "tag": added["kind"], "elective": False}
        if added.get("rejected"):
            continue
        if not added["confirmed"]:
            pending.setdefault(added["term"], []).append(course)
            continue
        replaced = next((i for i in waiting if i["id"] == added["for"]), None)
        course["wants"] = PREREQUISITES.get(added["code"], replaced["needs"] if replaced else [])
        if replaced:
            short = replaced["credits"] - added["credits"]
            waiting = [i for i in waiting if i is not replaced]
            if short > 0:  # a 2-credit course can't fill a 3-credit requirement
                waiting.append({**replaced, "credits": short})
            course["title"] = f"{added['title']} (counts as {replaced['label']})".strip()
            course["codes"] = [added["code"], *(replaced["codes"] if short <= 0 else [])]
        if past or added["term"] == now or added.get("done"):
            passed |= set(course["codes"])
        else:
            fixed.setdefault(added["term"], []).append(course)

    skips = {tuple(s[:2]) for s in options["skips"]}  # (course, semester), then the reason
    closed = {tuple(c) for c in options["closed"]}  # (course, season it isn't offered in)
    waiting = _with_labs(waiting, {i for i, _ in skips | closed})
    semesters, term, fast = [], now, options["fill"]
    summers = options["summer_credits"] > 0
    if fast and can_still_add(now, options.get("today")):
        confirmed = [a for a in options["added"] if a["confirmed"] and a["term"] == now and not a.get("done")]
        season = now.split()[0]
        blocked = skips | {(course, now) for course, closed_in in closed if closed_in == season}
        failed = {c["code"] for cat in categories for c in cat.get("failed", []) if c["term"] == now and not c.get("because")}
        blocked |= {(i["id"], now) for i in waiting if failed & {*i["codes"]}}  # retake it later, not now
        extra, busy = _add_to_current(categories, waiting, blocked, known, now,
                                      options["summer_credits"] if now.startswith("Summer") else max_credits, confirmed)
        if extra:
            waiting = [i for i in waiting if not any(i is x for x in extra)]
            passed |= {code for c in extra for code in c["codes"]}
            semesters.append({"term": now, "courses": _apart(extra), "credits": busy + sum(c["credits"] for c in extra),
                              "kind": "now", "busy": busy, "pending": [], "over": False})
    stuck = 0
    while (waiting or fixed) and len(semesters) < 40:
        term = next_term(term, summers)
        # A course added to a summer is kept even if the plan has no other summer courses.
        if not summers and term.startswith("Fall") and f"Summer {term[-4:]}" in fixed:
            term = f"Summer {term[-4:]}"
        chosen = fixed.pop(term, [])
        for course in chosen:  # the student chose the semester, so warn instead of moving it
            course["too_early"] = [n for n in course["wants"] if n in known and n not in passed]
        total = sum(c["credits"] for c in chosen)
        kind = ("abroad" if term == options["abroad_term"] else
                "electives" if term == options["electives_term"] else "")
        limit = min(max_credits, options["summer_credits"] or SUMMER_LIMIT) if term.startswith("Summer") else max_credits
        candidates = []
        if kind != "abroad" and (summers or not term.startswith("Summer")):
            candidates = [i for i in waiting if (i["id"], term) not in skips and (i["id"], term.split()[0]) not in closed
                          and (kind != "electives" or i["elective"])]
        ready = [i for i in candidates if _ready(i, waiting, passed, known)]
        if term.startswith("Summer"):
            ready.sort(key=lambda i: not i.get("summer"))
        def together(item, others):
            """Labs and similar courses must come with, or after, the course they go with."""
            taking = passed | {c for other in others for c in other["codes"]}
            return all(n in taking or n in item["codes"] or n not in known for code in item["codes"] for n in COREQUISITES.get(code, []))

        placed = []
        if fast:
            easy = [i for i in ready if i.get("summer")] if term.startswith("Summer") else ready
            placed = _fill(easy, limit - total, waiting)
            while len(kept := [p for p in placed if together(p, chosen + placed)]) < len(placed):
                placed = kept
            total += sum(i["credits"] for i in placed)
        added_one = True
        while added_one:  # again after each round, because a course can unlock its lab
            added_one = False
            for item in ready:
                if (not any(item is p for p in placed) and total + item["credits"] <= limit
                        and together(item, chosen + placed)):
                    placed.append(item)
                    total += item["credits"]
                    added_one = True
        if not placed and not chosen and not kind and candidates and not term.startswith("Summer"):
            stuck += 1
            if ready or stuck > 3:  # bigger than the limit, or courses that wait for each other
                placed = [(ready or candidates)[0]]
                total = placed[0]["credits"]
        if placed:
            stuck = 0
        waiting = [i for i in waiting if not any(i is p for p in placed)]
        chosen = chosen + placed
        passed |= {code for c in chosen for code in c["codes"]}
        if chosen or kind or not term.startswith("Summer"):
            semesters.append({"term": term, "courses": _apart(chosen), "credits": total, "kind": kind,
                              "pending": pending.get(term, []), "over": total > limit})
    return semesters


def upcoming_terms(categories, count=9):
    term, terms = current_term(categories), []
    while term and len(terms) < count:
        term = next_term(term, True)
        terms.append(term)
    return terms


def regular_semesters(start, end):
    """How many fall and spring semesters there are from start to end."""
    count, term = 0, start
    while term_key(term) <= term_key(end) and count < 60:
        count += not term.startswith("Summer")
        term = next_term(term)
    return count


def clean_code(text):
    code = re.sub(r"[\s-]+", "", text).upper()
    return code if re.fullmatch(r"[A-Z0-9.]{2,14}", code) else ""
