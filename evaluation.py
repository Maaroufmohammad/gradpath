"""Reads an LAU Degree Evaluation Report (CAPP) and works out what is left.

The report already lists every requirement of the student's own program, so
nothing here is specific to one major. The student's name, ID, GPA and grades
are never returned, and "Courses Not Used for Graduation" is skipped.
"""
import re

import pdfplumber

TERM = re.compile(r"^(Fall|Spring|Summer)( I{1,2}| \d)? \d{4}$")
SUBJECT = re.compile(r"^[A-Z]{2,4}$")
NUMBER = re.compile(r"^\d{3}[A-Z]?$")
RULE_CREDITS = re.compile(r"^(\d+(?:\.\d+)?) Cr\.\s*")
PAGE_EDGE = re.compile(r"^(\d+/\d+/\d+, .*|https?://\S+( \d+/\d+.*)?|Page \d+ of \d+)$")  # computers and phones print these
CODES = re.compile(r"\b([A-Z]{3,4})\s?(\d{3}[A-Z]?)\b")
NORMAL = 5.6  # the size of "Total Number of Credits Required" when printed from a computer
NOT_PASSED = re.compile(r"^(F|W|WP|WF|WI|I|NP|NC|U)$")  # these grades don't earn the course
END = ("In Progress Courses", "Courses Not Used", "RELEASE:")


class NotAnEvaluation(ValueError):
    pass


def _scale(pdf):
    """Phones print the report a little smaller or larger. Compare one line that's always there."""
    for page in pdf.pages:
        words = page.extract_words(x_tolerance=1.5, extra_attrs=["size"])
        for one, two in zip(words, words[1:]):
            if (one["text"], two["text"]) == ("Total", "Number"):
                return one["size"] / NORMAL
    return 1


def _lines(page, scale=1):
    """Group the words of a page into lines, from top to bottom."""
    lines = []
    for word in sorted(page.extract_words(x_tolerance=1.5, extra_attrs=["size"]), key=lambda w: w["top"]):
        middle = (word["top"] + word["bottom"]) / 2
        if lines and abs(lines[-1][0] - middle) < 3.5 * scale:
            lines[-1][1].append(word)
        else:
            lines.append((middle, [word]))
    return [sorted(words, key=lambda w: w["x0"]) for _, words in lines]


def _columns(words):
    """Find where each column of a table starts, from its header line."""
    names, columns = ["met", "rule", "need_subject", "need_number", "need_credits",
                      "term", "subject", "number", "title", "credits", "grade"], []
    for word in words:
        if word["text"] != "Cr.":
            columns.append(word["x0"])
    return list(zip(names, columns)) if len(columns) == len(names) else None


def _cells(words, columns):
    cells = {name: [] for name, _ in columns}
    for word in words:
        name = next((n for n, x in reversed(columns) if word["x0"] >= x - 3), "met")
        cells[name].append(word["text"])
    return {name: " ".join(texts) for name, texts in cells.items()}


def _number(text):
    try:
        return float(text)
    except ValueError:
        return 0.0


def _course(cells):
    if not (TERM.match(cells["term"]) and SUBJECT.match(cells["subject"]) and NUMBER.match(cells["number"])):
        return None
    return {
        "code": cells["subject"] + cells["number"],
        "title": cells["title"],
        "credits": _number(cells["credits"]),
        "term": cells["term"],
        "status": ("progress" if cells["grade"].startswith("In Progress") else
                   "failed" if NOT_PASSED.match(cells["grade"]) else "done"),
    }


def _requirement(cells):
    rule, stars = cells["rule"], ""
    match = re.search(r"\*+$", rule)
    if match:
        rule, stars = rule[:match.start()], match.group()
    credits = RULE_CREDITS.match(rule)
    if not credits and (at_end := re.search(r"\s+(\d+(?:\.\d+)?) Cr\.?$", rule)):  # "One upper-level course 3 Cr."
        rule, credits = rule[:at_end.start()], at_end
    course = _course(cells)
    return {
        "name": RULE_CREDITS.sub("", rule) or cells["need_subject"] + cells["need_number"],
        "need": float(credits.group(1)) if credits else _number(cells["need_credits"]),
        "met": cells["met"] == "Yes",
        "stars": stars,
        "pending": not course and cells["grade"].startswith("In Progress"),  # taking a course we can't read
        "courses": [course] if course else [],
    }


def _read_areas(pages, scale=1):
    areas, area, columns = [], None, None
    for words in (line for page in pages for line in page):
        text = " ".join(w["text"] for w in words)
        if PAGE_EDGE.match(text):
            continue
        if text.startswith(END):
            break
        # Area titles are the only large text after the program summary.
        title = [w["text"] for w in words if w["size"] >= 9 * scale]
        if title and "Detail" not in text:
            area = {"name": " ".join(title).rstrip("*"), "gap": 0, "required": 0, "requirements": [], "notes": []}
            areas.append(area)
            columns = None
        elif area is None or text in ("Met", "Detail Requirements", "Required Actual"):
            continue
        elif text.startswith("Total Number of Credits Required"):
            required, actual = text.split()[-2:]
            area["required"] = _number(required)
            area["gap"] = max(0, _number(required) - _number(actual))
        elif text.startswith("Met Rule"):
            columns = _columns(words)
        elif columns:
            cells = _cells(words, columns)
            last = area["requirements"][-1] if area["requirements"] else None
            if cells["met"] in ("Yes", "No"):
                area["requirements"].append(_requirement(cells))
            elif last and not cells["met"] and _course(cells):
                last["courses"].append(_course(cells))
            elif last and not cells["met"] and cells["grade"].startswith("In Progress"):
                last["pending"] = True
            elif last and not area["notes"] and cells["rule"] and not any(
                    v for k, v in cells.items() if k != "rule"):
                last["name"] += " " + cells["rule"]  # a long rule on two lines
            elif text.startswith("*") or not area["notes"]:
                area["notes"].append(text)
            else:
                area["notes"][-1] += " " + text
        elif text.startswith("*"):
            area["notes"].append(text)
        elif area["notes"]:
            area["notes"][-1] += " " + text
    return areas


def _count(area):
    """Add up what is done, in progress and left in one area."""
    notes = {}
    for note in area["notes"]:
        stars = re.match(r"\**", note).group()
        notes.setdefault(stars, note[len(stars):].strip())
    for req in area["requirements"]:
        failed = [c for c in req["courses"] if c["status"] == "failed"]
        req["courses"] = [c for c in req["courses"] if c["status"] != "failed"]
        enough = sum(c["credits"] for c in req["courses"]) >= req["need"] > 0
        if not req["met"] and enough and not any(c["status"] == "progress" for c in req["courses"]):
            # LAU says it isn't met even though the credits are there, so the grade was too low.
            failed, req["courses"] = failed + req["courses"], []
        req["retake"] = sorted({c["code"] for c in failed} - {c["code"] for c in req["courses"]}) if not req["met"] else []
        done = sum(c["credits"] for c in req["courses"] if c["status"] == "done")
        progress = sum(c["credits"] for c in req["courses"] if c["status"] == "progress")
        req["done"] = min(done, req["need"])
        req["progress"] = min(progress, req["need"] - req["done"])
        req["left"] = 0 if req["met"] else req["need"] - req["done"] - req["progress"]
        req["state"] = ("left" if not req["met"] else
                        "progress" if any(c["status"] == "progress" for c in req["courses"]) else "done")
        req["note"] = notes.get(req["stars"], "") if req["stars"] else ""
    area["note"] = notes.get("", "")
    # Some areas ask for more credits than their listed rules explain.
    missing = area["gap"] - sum(r["left"] for r in area["requirements"])
    if missing > 0:
        area["requirements"].append({
            "name": "More credits in this area", "need": missing, "met": False, "stars": "", "courses": [],
            "done": 0, "progress": 0, "left": missing, "state": "left", "note": area["note"]})
    for key in ("done", "progress", "left"):
        area[key] = sum(r[key] for r in area["requirements"])
    order = {"left": 0, "progress": 1, "done": 2}
    area["requirements"].sort(key=lambda r: order[r["state"]])


def _fill(areas, gap):
    """LAU can mark something as met while printing its course in a way we can't read, like a transferred one.
    Those credits still count, so add them back, up to what's missing from the report's total."""
    unread = []

    def add(area, req, credits, status):
        req[status] += credits
        area[status] += credits
        if req["state"] == "done" and status == "progress":
            req["state"] = "progress"

    for area in areas:
        for req in area["requirements"]:
            short = min(gap, req["need"] - req["done"] - req["progress"]) if req["met"] else 0
            if short > 0:
                gap -= short
                status = "progress" if req["pending"] else "done"
                add(area, req, short, status)
                unread.append({"name": req["name"], "credits": short, "status": status})
    for area in areas:
        # LAU calls the whole area complete, but one of its rules doesn't say how many credits it's worth.
        short = min(gap, area["required"] - area["done"] - area["progress"] - area["left"]) if not area["gap"] else 0
        for req in (r for r in area["requirements"] if r["met"] and not r["need"]):
            for status in ("done", "progress"):
                credits = min(short, sum(c["credits"] for c in req["courses"] if c["status"] == status))
                if credits > 0:
                    req["need"] += credits
                    add(area, req, credits, status)
                    short, gap = short - credits, gap - credits
    return unread


def _is_minor(area, minor, program):
    name = area["name"].lower()
    return bool(re.search(r"\bminor\b", name)) or bool(
        minor and name.startswith(minor.lower()) and minor.lower() not in program.lower())


def _read_minor(areas, name):
    """What the report asks for the minor, as groups of courses, whatever the student already has."""
    # LAU also lists "Minor X 9 Add. cr.", which repeats some of the same courses, so it isn't added up again.
    main = [a for a in areas if not re.search(r"\badd\b", a["name"], re.I)] or areas
    name = name or re.sub(r"^Minor( in)?\s+|\s+\d+ Add.*$", "", main[0]["name"], flags=re.I)
    groups = []
    for req in (r for a in main for r in a["requirements"] if r["need"] and r["name"] != "More credits in this area"):
        codes = CODES.findall(req["name"]) or CODES.findall(req["note"])
        courses = {"".join(c): {"title": "", "credits": min(3, req["need"])} for c in codes}
        courses.update({c["code"]: {"title": c["title"], "credits": c["credits"]} for c in req["courses"]})
        groups.append({"credits": req["need"], "courses": courses, **({} if courses else {"open": True})})
    total = max(sum(a["required"] for a in main), sum(g["credits"] for g in groups))
    rest = total - sum(g["credits"] for g in groups)
    if rest > 0:
        groups.append({"credits": rest, "courses": {}, "open": True})
    return {"name": name, "total": total, "groups": groups, "exclusive": []}


def _find_course(evaluation, code):
    """Where a current course sits on the report: its list, and its requirement if it has one."""
    places = [(r["courses"], a, r) for a in evaluation["areas"] for r in a["requirements"]]
    places += [(evaluation.get("minor_courses", []), None, None), (evaluation.get("extra", []), None, None)]
    return [(courses, area, req, c) for courses, area, req in places for c in courses
            if c["code"] == code and c["status"] == "progress"]


def fail_course(evaluation, code, because=""):
    """The student didn't pass a current course, so its requirement opens again.
    `because` is set when they can't take a booked course, since they failed what it needs."""
    found = _find_course(evaluation, code)
    for courses, area, req, course in found:
        courses.remove(course)
        back = 0
        if req:
            still = sum(c["credits"] for c in req["courses"] if c["status"] == "progress")
            back = req["progress"] - min(req["progress"], still)
            for part in (req, area, evaluation):
                part["progress"] -= back
                part["left"] += back
            if back or not req["need"]:
                req["state"] = "left"
            if not because:
                req["retake"] = sorted({*req.get("retake", []), code})
        evaluation.setdefault("failed", []).append({
            "course": course, "because": because, "credits": back, "area": area["name"] if area else "",
            "req": req["name"] if req else "", "list": "extra" if courses is evaluation.get("extra") else "minor_courses"})
    return bool(found)


def unfail_course(evaluation, code):
    """Undo fail_course, for the course and for the booked ones that needed it."""
    for item in [f for f in evaluation.get("failed", []) if f.get("because") == code]:
        unfail_course(evaluation, item["course"]["code"])
    for item in [f for f in evaluation.get("failed", []) if f["course"]["code"] == code]:
        evaluation["failed"].remove(item)
        spot = next(((a, r) for a in evaluation["areas"] for r in a["requirements"]
                     if item["req"] and (a["name"], r["name"]) == (item["area"], item["req"])), None)
        if not spot:
            evaluation.setdefault(item["list"], []).append(item["course"])
            continue
        area, req = spot
        req["courses"].append(item["course"])
        for part in (req, area, evaluation):
            part["progress"] += item["credits"]
            part["left"] -= item["credits"]
        req["retake"] = [c for c in req.get("retake", []) if c != code]
        if req["left"] <= 0:
            req["state"] = "progress"


def read_evaluation(file):
    with pdfplumber.open(file) as pdf:
        scale = _scale(pdf)
        pages = [_lines(page, scale) for page in pdf.pages]
    text = "\n".join(" ".join(w["text"] for w in line) for page in pages for line in page)
    if "Degree Evaluation Report" not in text:
        raise NotAnEvaluation("transcript" if "Transcript" in text else "unknown")

    def find(pattern):
        match = re.search(pattern, text)
        return match.group(1).strip() if match else ""

    start = next((i for i, page in enumerate(pages) for line in page
                  if "Unofficial Degree Evaluation Report" in " ".join(w["text"] for w in line)), 0)
    first = pages[start]
    cut = next((i for i, line in enumerate(first)
                if "Unofficial Degree Evaluation Report" in " ".join(w["text"] for w in line)), -1)
    areas = _read_areas([first[cut + 1:]] + pages[start + 1:], scale)
    areas = [a for a in areas if a["requirements"]]
    total = _number(find(r"Total Number of Credits Required : (?:Yes|No) ([\d.]+)"))
    if not areas or not total:
        raise NotAnEvaluation("unknown")
    for area in areas:
        _count(area)
    program, minor = find(r"Program : (.*?) Campus :") or "Your program", find(r"Minor : (.*?) ?Results as of")
    minors = [a for a in areas if _is_minor(a, minor, program)]
    areas = [a for a in areas if a not in minors]
    unread = _fill(areas, total - sum(a[key] for a in areas for key in ("done", "progress", "left")))
    minor_plan = _read_minor(minors, minor) if minors else None
    minor_courses = {c["code"]: c for a in minors for r in a["requirements"] for c in r["courses"]
                     if c["status"] != "failed"}
    counted = [a for a in areas if any(r["need"] or not r["met"] for r in a["requirements"])]
    result = {
        "program": program,
        "minor": minor or (minor_plan["name"] if minor_plan else ""),
        "minor_plan": minor_plan,  # kept apart from the degree, so the student can see what cancelling changes
        "minor_courses": list(minor_courses.values()),
        "major": find(r"Major : (.*?) Starting Date"),
        "concentration": find(r"Concentration : (.*?) ?Request Number"),
        "graduate": find(r"Level : (\w+)").startswith("Grad"),
        "start": find(r"Starting Date of Program : (\w+ \d{4})"),
        "total": total,
        "areas": sorted(counted, key=lambda a: not a["left"]),
        "extra": [c for a in areas for r in a["requirements"] if not r["need"] and r["met"]
                  for c in r["courses"] if c["credits"]],
        "unread": unread,  # credits LAU counts for courses we couldn't read
        "failed": [],  # current courses the student says they didn't pass
        "min_semesters": find(r"minimum requirement is (\d+) regular"),
    }
    for key in ("done", "progress", "left"):
        result[key] = sum(a[key] for a in counted)
    degree = result["done"] + result["progress"] + result["left"]
    if minors and degree < total <= degree + minor_plan["total"]:  # LAU's total can include the minor
        result["total"] = total = degree
    result["adds_up"] = result["done"] + result["progress"] + result["left"] == total
    return result
