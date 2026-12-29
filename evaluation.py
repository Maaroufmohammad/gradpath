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
PAGE_EDGE = re.compile(r"^(\d+/\d+/\d+, .*|https?://\S+ \d+/\d+)$")
END = ("In Progress Courses", "Courses Not Used", "RELEASE:")


class NotAnEvaluation(ValueError):
    pass


def _lines(page):
    """Group the words of a page into lines, from top to bottom."""
    lines = []
    for word in sorted(page.extract_words(x_tolerance=1.5, extra_attrs=["size"]), key=lambda w: w["top"]):
        middle = (word["top"] + word["bottom"]) / 2
        if lines and abs(lines[-1][0] - middle) < 3.5:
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
        "status": "progress" if cells["grade"].startswith("In Progress") else "done",
    }


def _requirement(cells):
    rule, stars = cells["rule"], ""
    match = re.search(r"\*+$", rule)
    if match:
        rule, stars = rule[:match.start()], match.group()
    credits = RULE_CREDITS.match(rule)
    course = _course(cells)
    return {
        "name": RULE_CREDITS.sub("", rule) or cells["need_subject"] + cells["need_number"],
        "need": float(credits.group(1)) if credits else _number(cells["need_credits"]),
        "met": cells["met"] == "Yes",
        "stars": stars,
        "courses": [course] if course else [],
    }


def _read_areas(pages):
    areas, area, columns = [], None, None
    for words in (line for page in pages for line in page):
        text = " ".join(w["text"] for w in words)
        if PAGE_EDGE.match(text):
            continue
        if text.startswith(END):
            break
        # Area titles are the only large text after the program summary.
        title = [w["text"] for w in words if w["size"] >= 9.5]
        if title and "Detail" not in text:
            area = {"name": " ".join(title).rstrip("*"), "gap": 0, "requirements": [], "notes": []}
            areas.append(area)
            columns = None
        elif area is None or text in ("Met", "Detail Requirements", "Required Actual"):
            continue
        elif text.startswith("Total Number of Credits Required"):
            required, actual = text.split()[-2:]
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


def read_evaluation(file):
    with pdfplumber.open(file) as pdf:
        pages = [_lines(page) for page in pdf.pages]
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
    areas = _read_areas([first[cut + 1:]] + pages[start + 1:])
    areas = [a for a in areas if a["requirements"]]
    total = _number(find(r"Total Number of Credits Required : (?:Yes|No) ([\d.]+)"))
    if not areas or not total:
        raise NotAnEvaluation("unknown")
    for area in areas:
        _count(area)
    counted = [a for a in areas if any(r["need"] or not r["met"] for r in a["requirements"])]
    result = {
        "program": find(r"Program : (.*?) Campus :") or "Your program",
        "major": find(r"Major : (.*?) Starting Date"),
        "concentration": find(r"Concentration : (.*?) ?Request Number"),
        "graduate": find(r"Level : (\w+)").startswith("Grad"),
        "start": find(r"Starting Date of Program : (\w+ \d{4})"),
        "total": total,
        "areas": sorted(counted, key=lambda a: not a["left"]),
        "extra": [c for a in areas for r in a["requirements"] if not r["need"] and r["met"]
                  for c in r["courses"] if c["credits"]],
        "min_semesters": find(r"minimum requirement is (\d+) regular"),
    }
    for key in ("done", "progress", "left"):
        result[key] = sum(a[key] for a in counted)
    result["adds_up"] = result["done"] + result["progress"] + result["left"] == total
    return result
