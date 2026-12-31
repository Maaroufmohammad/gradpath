"""Reads the list of courses at a host university (.pdf, .xlsx, .csv, or a web table saved as .xls)."""
import csv
import io
import re
from html.parser import HTMLParser

import pdfplumber
from openpyxl import load_workbook

MOST_ROWS = 20000
MOST_PAGES = 40
NAME = [re.compile(p, re.I) for p in (r"(course|module|subject|unit).*(name|title)|(name|title).*(course|module|subject)",
                                      r"^(title|name)$|title", r"course|module|subject")]
CREDITS = re.compile(r"ects|credit", re.I)
SEMESTER = re.compile(r"semester|term|period|season", re.I)
LEVEL = re.compile(r"level|cycle|degree", re.I)
LINK = re.compile(r"link|url|website|description|syllabus", re.I)
NOTE = re.compile(r"requirement|comment|remark|note|prerequisite", re.I)
# Headers that are never the course's name, even if they mention "course" or "subject".
OTHER = re.compile(r"code|number|equivalent|lau|link|url|website|lecturer|teacher|professor|faculty|institute|department|school"
                   r"|comment|remark|requirement|only|language|hours", re.I)
SEASONS = {"Fall": re.compile(r"autumn|fall|winter", re.I), "Spring": re.compile(r"spring|summer", re.I)}


class BadSheet(ValueError):
    pass


class _Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.cell = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th") and self.rows:
            self.cell = ""

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.rows[-1].append(self.cell)
            self.cell = None


def _pieces(page, edges=()):
    """The page's text in the order it was written: (left, middle height, text).

    Long text can spill over the next column. Written order keeps the two apart, and
    where a piece starts tells which column it belongs to.
    """
    pieces, last = [], None
    for c in page.chars:
        space = c["x0"] - last["x1"] if last else 0
        near = last and abs(c["top"] - last["top"]) < 1 and -1 < space < c["size"]
        if near and not (space > 0.5 and any(last["x1"] - 1 <= x <= c["x0"] + 1 for x in edges)):
            gap = " " if space > c["size"] * 0.2 else ""
            pieces[-1][2] += gap + c["text"]
        else:
            pieces.append([c["x0"], (c["top"] + c["bottom"]) / 2, c["text"]])
        last = c
    return [p for p in pieces if p[2].strip()]


def _ruled_table(page, table):
    """Return the rows of a table drawn with lines."""
    edges = sorted({round(cell[0], 1) for cell in table.cells})
    edges = [x for i, x in enumerate(edges) if not i or x - edges[i - 1] > 2]
    pieces = _pieces(page, edges)
    left, top, right, bottom = table.bbox
    heights = sorted({round(y, 1) for cell in table.cells for y in (cell[1], cell[3])})
    heights = [y for i, y in enumerate(heights) if not i or y - heights[i - 1] > 2]
    rows = []
    for high, low in zip(heights, heights[1:]):
        cells = [{} for _ in edges]
        for x, y, text in pieces:
            if high <= y < low and left - 2 <= x <= right:
                column = max((i for i, edge in enumerate(edges) if x >= edge - 1), default=0)
                line = next((k for k in cells[column] if abs(k - y) < 3), y)
                cells[column][line] = (cells[column].get(line, "") + " " + text).strip()
        lines = [[c[k] for k in sorted(c)] for c in cells]
        # Two courses can share one box when the line between them is missing.
        most = max((len(c) for c in lines), default=0)
        full = sum(len(c) == most for c in lines)
        if most > 1 and full >= 3 and full == sum(bool(c) for c in lines):
            rows += [[c[i] if c else "" for c in lines] for i in range(most)]
        else:
            rows.append([" ".join(c) for c in lines])
    return rows


def _plain_table(pages):
    """Return the rows of a list with no lines: columns are where text keeps starting."""
    lines = []
    for pieces in pages:
        for x, y, text in sorted(pieces, key=lambda p: p[1]):
            if not lines or lines[-1][0] is not pieces or y - lines[-1][1] > 3:
                lines.append((pieces, y, []))
            lines[-1][2].append((x, text))
    starts = []
    for x in sorted(x for _, _, line in lines for x, _ in line):
        if starts and x - starts[-1][-1] < 3:
            starts[-1].append(x)
        else:
            starts.append([x])
    edges = [s[0] for s in starts if len(s) >= max(2, len(lines) * 0.3)] or [0]
    rows = []
    for _, _, line in lines:
        row = [""] * len(edges)
        for x, text in line:
            column = max((i for i, edge in enumerate(edges) if x >= edge - 1), default=0)
            row[column] = (row[column] + " " + text).strip()
        rows.append(row)
    return rows


def _pdf_tables(data):
    """Return one table with the rows of every page, so a header on page 1 covers them all."""
    groups, text, plain = {}, False, []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > MOST_PAGES:
            raise BadSheet(f"That PDF has more than {MOST_PAGES} pages. Upload only the pages with the list of courses.")
        for page in pdf.pages:
            text = text or bool(page.chars)
            ruled = [t for t in page.find_tables() if len(t.rows) > 1 or len(t.cells) > 2]
            if not ruled:
                plain.append(_pieces(page))
            for table in ruled:
                rows = [[" ".join(c.split()) for c in row] for row in _ruled_table(page, table)]
                if rows:
                    groups.setdefault(len(rows[0]), []).extend(rows)
            page.close()
    if not text:
        raise BadSheet("That PDF is a scan, so its text can't be read. Ask for the original PDF or the Excel sheet.")
    if not groups:
        return [_plain_table(plain)[:MOST_ROWS]]
    return [rows[:MOST_ROWS] for rows in groups.values()]


def _tables(data):
    """Return a list of tables, each a list of rows."""
    if data.startswith(b"%PDF"):
        return _pdf_tables(data)
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise BadSheet("That's an old Excel file. Open it in Excel, save it as .xlsx, and try again.")
    if data.startswith(b"PK"):
        book, tables, count = load_workbook(io.BytesIO(data), read_only=True, data_only=True), [], 0
        for sheet in book.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                count += 1
                if count > MOST_ROWS:
                    break
                rows.append(["" if v is None else str(v) for v in row])
            tables.append(rows)
        return tables
    text = data.decode("utf-8-sig", errors="replace")
    if "<table" in text.lower():
        table = _Table()
        table.feed(text)
        return [table.rows[:MOST_ROWS]]
    mark = max(",;\t", key=text.split("\n", 1)[0].count)
    return [list(csv.reader(io.StringIO(text), delimiter=mark))[:MOST_ROWS]]


def _names_in(rows, column):
    """How many different course names a column seems to hold."""
    texts = [r[column].strip() for r in rows if column < len(r)]
    return len({t.lower() for t in texts if re.search("[A-Za-z]{3}", t) and not re.search(r"https?:|www\.|@", t)
                and t.lower() not in ("yes", "no", "autumn", "spring", "fall", "winter", "summer")})


def _find_columns(rows):
    """Return (header row, {"name": column, "credits": column, "semester": column, "level": column})."""
    width = max((len(r) for r in rows), default=0)
    for i, row in enumerate(rows[:15]):
        cells = [" ".join(c.split()) for c in row]
        if sum(bool(c) for c in cells) < 2:
            continue
        rest = rows[i + 1:]
        found = {key: next((j for j, c in enumerate(cells) if pattern.search(c)), None)
                 for key, pattern in (("credits", CREDITS), ("semester", SEMESTER), ("level", LEVEL), ("link", LINK))}
        found["notes"] = [j for j, c in enumerate(cells) if NOTE.search(c) and len(c) < 60]
        for pattern in NAME:
            name = next((j for j, c in enumerate(cells) if len(c) < 60 and pattern.search(c) and not OTHER.search(c)
                         and _names_in(rest, j)), None)
            if name is not None:
                return i, {**found, "name": name}
        if found["credits"] is not None and len([c for c in cells if c]) > 3:
            # A real header, but no column is called "course": take the one with the most different names.
            left = [j for j in range(width) if j not in (found["credits"], found["semester"], found["level"], found["link"]) and not (j < len(cells) and OTHER.search(cells[j]))]
            best = max(left, key=lambda j: _names_in(rest, j), default=None)
            if best is not None and _names_in(rest, best) > 1:
                return i, {**found, "name": best}
    # No header: the names are in the column with the longest text.
    lengths = [sum(len(r[j]) for r in rows[:200] if j < len(r) and re.search("[A-Za-z]{3}", r[j]) and "://" not in r[j]) for j in range(width)]
    return -1, {"name": lengths.index(max(lengths)) if lengths and max(lengths) else None}


def read_courses(data):
    """Return [name, ECTS, semesters, level, link, note] for every course in the list.

    Semesters are "Fall", "Spring", "Fall or Spring", or "" when the list doesn't say.
    Level is "Master's" or "Doctoral", or "" for everything else.
    """
    found = {}
    try:
        for rows in _tables(data):
            start, columns = _find_columns(rows)
            if columns["name"] is None:
                continue
            for row in rows[start + 1:]:
                def cell(key):
                    column = columns.get(key)
                    return " ".join(row[column].split()) if column is not None and column < len(row) else ""
                title = cell("name")[:120]
                if not re.search("[A-Za-z]{3}", title):
                    continue
                number = re.search(r"\d+(?:[.,]\d+)?", cell("credits"))
                level = {"m": "Master's", "d": "Doctoral"}.get(cell("level").lower()[:1], "") if re.fullmatch(
                    r"m|d|master.{0,12}|doctor.{0,12}", cell("level"), re.I) else ""
                link = re.search(r"https?://[^\s\"'<>]+", cell("link"))
                note = "; ".join(dict.fromkeys(t for j in columns.get("notes", []) if j < len(row)
                                               and len(t := " ".join(row[j].split())) > 3))[:120]
                course = found.setdefault(title.lower(), [title, float(number[0].replace(",", ".")) if number else 0, set(), level,
                                                          link[0][:300] if link else "", note])
                course[2] |= {season for season, pattern in SEASONS.items() if pattern.search(cell("semester"))}
                course[3] = course[3] and level  # one bachelor's row is enough
    except BadSheet:
        raise
    except Exception:
        raise BadSheet("We couldn't read that file. Upload the list as a PDF, .xlsx or .csv.") from None
    if len(found) < 2:
        raise BadSheet("We couldn't find course names in that file.")
    return [[title, ects, " or ".join(sorted(seasons)), *rest] for title, ects, seasons, *rest in found.values()]
