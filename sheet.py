"""Reads the list of courses at a host university (.xlsx, .csv, or a web table saved as .xls)."""
import csv
import io
import re
from html.parser import HTMLParser

from openpyxl import load_workbook

MOST_ROWS = 20000
NAME = [re.compile(p, re.I) for p in (r"(course|module|subject|unit).*(name|title)|(name|title).*(course|module|subject)",
                                      r"^(title|name)$|title", r"course|module|subject")]
CREDITS = re.compile(r"ects|credit", re.I)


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


def _tables(data):
    """Return a list of tables, each a list of rows."""
    if data.startswith(b"%PDF"):
        raise BadSheet("That's a PDF. Upload the Excel sheet, as .xlsx or .csv.")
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


def _find_columns(rows):
    """Return (header row, name column, credits column)."""
    for i, row in enumerate(rows[:15]):
        cells = [c.strip() for c in row]
        if sum(bool(c) for c in cells) < 2:
            continue
        for pattern in NAME:
            name = next((j for j, c in enumerate(cells) if len(c) < 60 and pattern.search(c)
                         and not re.search(r"code|number|equivalent|lau", c, re.I)), None)
            if name is not None:
                return i, name, next((j for j, c in enumerate(cells) if CREDITS.search(c)), None)
    # No header: the names are in the column with the longest text.
    width = max((len(r) for r in rows), default=0)
    if not width:
        return -1, None, None
    lengths = [sum(len(r[j]) for r in rows[:200] if j < len(r) and re.search("[A-Za-z]{3}", r[j])) for j in range(width)]
    return -1, lengths.index(max(lengths)) if max(lengths) else None, None


def read_courses(data):
    """Return [name, ECTS] for every course in the sheet."""
    found = {}
    try:
        for rows in _tables(data):
            start, name, credits = _find_columns(rows)
            if name is None:
                continue
            for row in rows[start + 1:]:
                title = " ".join(row[name].split())[:120] if name < len(row) else ""
                if not re.search("[A-Za-z]{3}", title):
                    continue
                number = re.search(r"\d+(?:[.,]\d+)?", row[credits]) if credits is not None and credits < len(row) else None
                found.setdefault(title.lower(), [title, float(number[0].replace(",", ".")) if number else 0])
    except BadSheet:
        raise
    except Exception:
        raise BadSheet("We couldn't read that file. Upload the Excel sheet as .xlsx or .csv.") from None
    if len(found) < 2:
        raise BadSheet("We couldn't find course names in that file.")
    return list(found.values())
