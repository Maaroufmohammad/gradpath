import io
import sqlite3

import accounts
import pytest
from app import app
from test_evaluation import make_report, report  # noqa: F401  (the invented report)


class Browser:
    def __init__(self):
        self.client = app.test_client()
        self.client.get("/")

    def post(self, path, **data):
        with self.client.session_transaction() as session:
            data["csrf"] = session["csrf"]
        return self.client.post(path, data=data, follow_redirects=True)

    def get(self, path):
        return self.client.get(path, follow_redirects=True)


def state_in(page):
    return page.data.decode().split('name="state" value="')[1].split('"')[0]


def test_plan_is_kept_after_signing_up_and_logging_in_again(report):
    one = Browser()
    page = one.post("/result", report=(io.BytesIO(report), "r.pdf"))
    assert b"Save it with an account" in page.data
    page = one.post("/signup", email="Student@Example.com", password="long enough", state=state_in(page))
    assert b"Suggested study plan" in page.data
    one.post("/plan", action="credits", max_credits="12", summer_credits="9")

    two = Browser()
    page = two.post("/login", email="student@example.com ", password="long enough")
    assert b"Up to 12 credits" in page.data and b"and 9 in summer" in page.data


def test_password_is_never_stored_as_text(report):
    Browser().post("/signup", email="hash@example.com", password="my secret words")
    with sqlite3.connect(accounts.DATA / "gradpath.db") as db:
        saved = db.execute("SELECT password FROM users WHERE email = 'hash@example.com'").fetchone()[0]
    assert "my secret words" not in saved and saved.startswith("scrypt:")


def test_saved_plan_has_no_name_id_or_grades(report):
    user = Browser()
    user.post("/signup", email="private@example.com", password="long enough")
    user.post("/result", report=(io.BytesIO(report), "r.pdf"))
    with sqlite3.connect(accounts.DATA / "gradpath.db") as db:
        data = db.execute("SELECT data FROM plans p JOIN users u ON u.id = p.user_id WHERE email = 'private@example.com'").fetchone()[0]
    for private in ("Test Student", "000000000", "A-", "grade\""):
        assert private not in data


@pytest.mark.parametrize("email, password, message", [
    ("not-an-email", "long enough", b"valid email"), ("a@b.com", "short", b"at least 8")])
def test_bad_sign_ups(email, password, message):
    assert message in Browser().post("/signup", email=email, password=password).data


def test_same_email_twice():
    Browser().post("/signup", email="twice@example.com", password="long enough")
    assert b"already an account" in Browser().post("/signup", email="TWICE@example.com", password="other words").data


def test_wrong_password_then_lockout():
    Browser().post("/signup", email="lock@example.com", password="long enough")
    browser = Browser()
    for _ in range(5):
        assert b"email or password is wrong" in browser.post("/login", email="lock@example.com", password="guess guess").data
    assert b"Too many wrong tries" in browser.post("/login", email="lock@example.com", password="long enough").data


def test_forms_without_the_secret_are_refused():
    user = Browser()
    user.post("/signup", email="csrf@example.com", password="long enough")
    assert user.client.post("/account", data={"action": "delete", "password": "long enough"}).status_code == 400
    assert b"csrf@example.com" in user.get("/account").data


def test_changing_password_logs_out_other_devices():
    one, two = Browser(), Browser()
    one.post("/signup", email="devices@example.com", password="long enough")
    two.post("/login", email="devices@example.com", password="long enough")
    assert b"is changed" in one.post("/account", action="password", old="long enough", new="even longer now").data
    assert b"devices@example.com" in one.get("/account").data
    assert b"devices@example.com" not in two.get("/account").data


def test_delete_account_removes_everything(report):
    user = Browser()
    user.post("/signup", email="gone@example.com", password="long enough")
    user.post("/result", report=(io.BytesIO(report), "r.pdf"))
    assert b"nothing was deleted" in user.post("/account", action="delete", password="wrong words").data
    user.post("/account", action="delete", password="long enough")
    with sqlite3.connect(accounts.DATA / "gradpath.db") as db:
        assert db.execute("SELECT COUNT(*) FROM users WHERE email = 'gone@example.com'").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM plans WHERE user_id NOT IN (SELECT id FROM users)").fetchone()[0] == 0


def test_changed_plan_data_is_refused(report):
    visitor = Browser()
    state = state_in(visitor.post("/result", report=(io.BytesIO(report), "r.pdf")))
    assert b"Upload your report again" in visitor.post("/plan", action="settings", state=state[:-4] + "AAAA").data


def test_waitlist_from_the_page(report):
    visitor = Browser()
    state = state_in(visitor.post("/result", report=(io.BytesIO(report), "r.pdf")))
    page = visitor.post("/plan", state=state, action="add", code="fin 301", credits="3", term="Fall 2027", kind="waitlist", **{"for": "auto"})
    assert b"Waitlisted" in page.data and b"counts as FIN301" in page.data
    page = visitor.post("/plan", state=state_in(page), action="add", code="<script>", credits="3", term="Fall 2027")
    assert b"Enter a course code" in page.data
    page = visitor.post("/plan", state=state_in(page), action="add", code="XYZ101", credits="3", term="Fall 2027", title="<b>x</b>")
    assert b"<b>x</b>" not in page.data


def test_guest_can_go_back_to_the_plan_without_an_account(report):
    guest = Browser()
    state = state_in(guest.post("/result", report=(io.BytesIO(report), "r.pdf")))
    page = guest.post("/save", state=state)
    assert b"Continue as guest" in page.data
    assert b"Suggested study plan" in guest.post("/plan", state=state_in(page)).data
    assert b"Continue as guest" in guest.get("/login").data


def test_credit_limits_from_the_page(report):
    user = Browser()
    user.post("/signup", email="fast@example.com", password="long enough")
    user.post("/result", report=(io.BytesIO(report), "r.pdf"))
    page = user.post("/plan", action="credits", max_credits="99", summer_credits="50", page="study")
    assert b"Up to 21 credits a semester and 9 in summer" in page.data
    page = user.post("/plan", action="settings", electives_term="Fall 2027", page="whatif")
    assert b"Up to 21 credits" in page.data  # other choices don't undo the limits


def test_getting_in_updates_the_progress_numbers(report):
    user = Browser()
    user.post("/signup", email="progress@example.com", password="long enough")
    before = user.post("/result", report=(io.BytesIO(report), "r.pdf")).data
    assert b"<strong>54%</strong>" in before and b"6 left" in before
    waiting = user.post("/plan", action="add", code="FIN301", credits="3", term="Spring 2027", **{"for": "auto"}).data
    assert b"<strong>54%</strong>" in waiting  # a waitlisted course doesn't count yet
    added = waiting.decode().split("Courses you added")[1].split('name="id" value="')[1].split('"')[0]
    inside = user.post("/plan", action="confirm", id=added).data
    assert b"<strong>77%</strong>" in inside and b"3 left" in inside and b"4 in progress" in inside
    assert b"at 77% once you pass the courses you" in inside and b"It was 54%" in inside
    assert b"<strong>54%</strong>" in user.post("/plan", action="unconfirm", id=added).data


def member(report, email):
    user = Browser()
    user.post("/signup", email=email, password="long enough")
    user.post("/result", report=(io.BytesIO(report), "r.pdf"))
    return user


def test_a_course_cannot_be_closed_all_year(report):
    user = member(report, "closed@example.com")
    page = user.post("/plan", action="skip", reason="season", id="FIN301#1", term="Fall 2027", page="study")
    assert b"FIN301 never opens in fall" in page.data
    page = user.post("/plan", action="skip", reason="season", id="FIN301#1", term="Spring 2028", page="study")
    assert b"Undo that first" in page.data


def test_reason_is_needed_and_shown(report):
    user = member(report, "why@example.com")
    assert b"Choose why" in user.post("/plan", action="skip", id="FIN301#1", term="Fall 2027", page="study").data
    page = user.post("/plan", action="skip", reason="offered", id="FIN301#1", term="Fall 2027", page="study")
    assert b"Moved FIN301 out of Fall 2027: not offered that semester" in page.data


def test_time_conflict_moves_one_of_the_two(report):
    user = member(report, "clash@example.com")
    assert b"Choose which course" in user.post("/plan", action="skip", reason="conflict", id="FIN301#1", term="Fall 2027").data
    page = user.post("/plan", action="skip", reason="conflict", id="FIN301#1", term="Fall 2027", page="study", **{"with": "Electives#1"})
    assert page.data.count(b"time conflict with") == 1


def test_time_conflict_moves_the_course_that_keeps_the_finish_date():
    from app import skip_course
    from minors import add_minor
    from planner import make_categories
    from schedule import DEFAULTS, make_semesters
    from test_planner import CS, requirement
    # MTH201 unlocks MTH305, so moving MTH201 would cost an extra semester.
    reqs = [requirement("CSC243", 0, "CSC243"), requirement("MTH201"), requirement("CSC430"), requirement("MTH305")]
    cats = make_categories({"areas": [{"name": "M", "note": "", "requirements": reqs}]}, CS)
    options = {**DEFAULTS, "skips": [], "closed": [], "added": []}
    form = {"id": "MTH201#1", "term": "Fall 2027", "reason": "conflict", "with": "CSC430#1"}
    assert skip_course({"evaluation": {"graduate": False}}, cats, options, form) == ""
    assert options["skips"] == [["CSC430#1", "Fall 2027", "time conflict with MTH201"]]
    assert make_semesters(cats, 16, options, add_minor(cats, "")[0])[-1]["term"] == "Spring 2028"


def test_saying_you_are_in_a_course_counts_it_right_away(report):
    user = Browser()
    user.post("/signup", email="in@example.com", password="long enough")
    user.post("/result", report=(io.BytesIO(report), "r.pdf"))
    page = user.post("/plan", action="add", kind="in", code="FIN301", credits="3", term="Spring 2027", page="completed", **{"for": "auto"})
    assert b"<strong>77%</strong>" in page.data


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setenv("GRADPATH_MAIL_USER", "app@example.com")
    monkeypatch.setenv("GRADPATH_MAIL_PASSWORD", "x")
    monkeypatch.setattr("mail.send", lambda to, subject, body: sent.append((to, body)))
    return sent


def test_reset_link_works_once(outbox):
    Browser().post("/signup", email="forgot@example.com", password="old password")
    browser = Browser()
    known = browser.post("/forgot", email="FORGOT@example.com").data
    assert outbox[0][0] == "forgot@example.com"
    link = "/reset/" + outbox[0][1].split("/reset/")[1].split()[0]
    assert b"Choose a new password" in browser.get(link).data
    assert b"at least 8" in browser.post(link, password="short").data
    browser.post(link, password="brand new one")
    assert b"forgot@example.com" in browser.get("/account").data
    assert b"already used" in Browser().get(link).data
    assert b"email or password is wrong" in Browser().post("/login", email="forgot@example.com", password="old password").data
    unknown = Browser().post("/forgot", email="nobody@example.com").data
    assert len(outbox) == 1 and b"If that email has an account" in known and b"If that email has an account" in unknown


def test_reset_is_limited_and_tampering_fails(outbox):
    Browser().post("/signup", email="many@example.com", password="old password")
    for _ in range(5):
        Browser().post("/forgot", email="many@example.com")
    assert len(outbox) == 3
    assert b"expired or was already used" in Browser().get("/reset/WzEsMV0.fake.fake").data


def test_only_the_owner_sees_suggestions(monkeypatch):
    visitor = Browser()
    assert b"We got it" in visitor.post("/suggestions", text="Add <b>dark mode</b>").data
    assert b"dark mode" not in visitor.get("/suggestions").data
    monkeypatch.setenv("GRADPATH_OWNER", "owner@example.com")
    owner = Browser()
    owner.post("/signup", email="owner@example.com", password="long enough")
    assert b"Add &lt;b&gt;dark mode" in owner.get("/suggestions").data
    assert b"Write a few words" in visitor.post("/suggestions", text=" ").data


def test_wrong_addresses_go_home():
    guest = Browser()
    for path in ("/result", "/save", "/nothing-here"):
        page = guest.get(path)
        assert page.status_code == 200 and b"Continue as guest" in page.data


def test_abroad_without_a_semester_says_what_is_missing(report):
    guest = Browser()
    page = guest.post("/result", report=(io.BytesIO(report), "r.pdf"))
    page = guest.post("/plan", action="abroad", university="Made Up University", country="Spain", state=state_in(page))
    assert b"Choose a semester too" in page.data


def test_an_unmatched_course_asks_what_it_counts_as(report):
    user = member(report, "extra@example.com")
    user.post("/result", report=(io.BytesIO(report), "r.pdf"))
    course = dict(action="add", code="XYZ201", credits="3", term="Spring 2027", kind="in", page="completed")
    page = user.post("/plan", **course, **{"for": "auto"}).data.decode()
    assert "tell what XYZ201 counts as" in page and 'value="XYZ201"' in page and "Courses you added" not in page
    page = user.post("/plan", **course, **{"for": ""}).data.decode()  # the student says it's extra
    added = page.split("Courses you added")[1].split('name="id" value="')[1].split('"')[0]
    assert "<strong>54%</strong>" in page
    page = user.post("/plan", action="count_as", id=added, **{"for": "FIN301#1"}).data
    assert b"<strong>77%</strong>" in page and b"counts as FIN301" in page


def test_completing_a_course_updates_everything(report):
    user = member(report, "done@example.com")
    before = user.post("/result", report=(io.BytesIO(report), "r.pdf")).data.decode()
    percent = before.split("% completed</h1>")[0].split("<h1>")[-1]
    page = user.post("/plan", action="add", code="FIN301", credits="3", kind="done", page="completed", **{"for": "auto"}).data.decode()
    after = page.split("% completed</h1>")[0].split("<h1>")[-1]
    assert int(after) > int(percent) and f"completed {after}%. It was {percent}%" in page
    study = page.split('id="study">')[1].split('id="whatif">')[0]
    assert "FIN301" not in study and '<option value="FIN301#1">' not in page
    added = page.split("Courses you added")[1].split('name="id" value="')[1].split('"')[0]
    assert "I passed it" in user.post("/plan", action="unconfirm", id=added).data.decode()  # back to "I'm in"
    assert f"<h1>{after}% completed" in user.post("/plan", action="passed", id=added).data.decode()
    assert "already added FIN301" in user.post("/plan", action="add", code="FIN 301", credits="3", term="Fall 2027", **{"for": "auto"}).data.decode()


def test_a_minor_named_on_the_report():
    def upload(*choices):
        return Browser().post("/result", report=(io.BytesIO(make_report(*choices)), "r.pdf")).data.decode()
    page = upload("Economics")
    assert "Minor progress" in page and "with a minor in Economics" in page
    page = upload("Cybersecurity")
    assert "have its courses" in page and "Minor progress" not in page
    assert "Minor progress" not in upload()


def test_cancelling_and_switching_a_minor():
    user = member(None, "minor@example.com")
    report = make_report("Economics", True)
    page = user.post("/result", report=(io.BytesIO(report), "r.pdf")).data.decode()
    assert all(f"<strong>{name} progress</strong>" in page for name in ("Major", "Minor", "Total"))
    assert "What if I cancel it?" in page and 'aria-label="Switch to Mathematics"' in page and 'aria-label="Add ' not in page
    page = user.post("/plan", action="compare", minor="Economics").data.decode()
    assert "If you cancel Economics" in page and "ECO202 would stop counting" in page and "Without a minor" in page
    page = user.post("/plan", action="compare", minor="Mathematics").data.decode()
    assert "If you switch from Economics to Mathematics" in page
    page = user.post("/plan", action="minor", minor="").data.decode()
    assert "Took the minor in Economics out" in page and "Minor progress" not in page and "this plan leaves it out" in page
    assert "Minor progress" not in user.post("/result", report=(io.BytesIO(report), "r.pdf")).data.decode()  # remembered
    page = user.post("/plan", action="minor", minor="Economics").data.decode()
    assert "Minor progress" in page
    page = user.post("/plan", action="minor", minor="Mathematics").data.decode()
    assert "Switched your minor from Economics to Mathematics" in page and page.count("<strong>Minor progress</strong>") == 1


def test_no_minor_in_your_own_major(report):
    user = member(report, "own@example.com")
    page = user.post("/result", report=(io.BytesIO(report), "r.pdf")).data.decode()
    assert 'aria-label="Add Business"' not in page and 'aria-label="Add Economics"' in page
    assert "minor in your own major" in user.post("/plan", action="minor", minor="Business", page="whatif").data.decode()


def test_reporting_an_error(monkeypatch):
    monkeypatch.setenv("GRADPATH_OWNER", "boss2@example.com")
    visitor = Browser()
    assert b"report-error" in visitor.get("/").data
    page = visitor.get("/suggestions?type=error&about=Study%20plan").data
    assert b"<h1>Report an error</h1>" in page and b"<option selected>Study plan</option>" in page
    assert b"We got it" in visitor.post("/suggestions", type="error", about="Study plan", text="ENG202 shows twice").data
    visitor.post("/suggestions", type="error", about="<b>x</b>", text="Another one")
    kept = visitor.post("/suggestions", type="error", about="Study plan", text="x" * 1001).data
    assert b"under 1,000" in kept and b"xxxx" in kept
    owner = Browser()
    owner.post("/signup", email="boss2@example.com", password="long enough")
    page = owner.get("/suggestions").data
    assert b"[Error: Study plan] ENG202 shows twice" in page and b"[Error: Something else] Another one" in page


def test_failing_a_course_also_drops_what_was_booked_after_it():
    from fake_reports import make
    booked = {"ECO201": "Fall 2026", "ECO305": "Spring 2027", "ECO202": "Spring 2027"}
    pdf = make("bs-economics-2026", 1, done=0, progress=0, booked=booked)[0]
    needs = {"ECO305": ["ECO201"]}
    import schedule
    old = {c: schedule.PREREQUISITES.get(c) for c in needs}
    schedule.PREREQUISITES.update(needs)
    try:
        user = member(None, "booked@example.com")
        assert "9 in progress" in user.post("/result", report=(io.BytesIO(pdf), "r.pdf")).data.decode()
        page = user.post("/plan", action="failed", code="ECO201").data.decode()
        assert "take ECO305 yet, because it needs ECO201" in page and "3 in progress" in page and "Needs ECO201 first" in page
        assert "9 in progress" in user.post("/plan", action="unfailed", code="ECO201").data.decode()
        # The same thing when the F is already on the report.
        pdf = make("bs-economics-2026", 1, done=0, progress=0, booked={**booked, "ECO201": "F"})[0]
        page = user.post("/result", report=(io.BytesIO(pdf), "r.pdf")).data.decode()
        assert "take ECO305 yet, because it needs ECO201" in page and "3 in progress" in page
    finally:
        for code, value in old.items():
            schedule.PREREQUISITES.pop(code) if value is None else schedule.PREREQUISITES.update({code: value})
