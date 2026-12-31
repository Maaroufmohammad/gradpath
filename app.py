import io
import os
import secrets
from copy import deepcopy

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, URLSafeSerializer, URLSafeTimedSerializer

import accounts
import mail
from abroad import ACCEPTED, UNIVERSITIES, find_university, suggest, useful_courses
from accounts import AccountError
from evaluation import NotAnEvaluation, fail_course, read_evaluation, unfail_course
from minors import MINORS, NOT_TAUGHT, add_minor, compare_minors, minor_choices, own_minor, side_by_side
from planner import PREREQUISITES, curriculum, find_plan, make_categories, when_text
from schedule import (DEFAULTS, SUMMER_LIMIT, booked_too_early, can_still_add, clean_code, credit_limit, current_term, first_term, full_options,
                      items_left, make_semesters, match_item, most_allowed, named_item, regular_semesters, term_key, upcoming_terms,
                      taken_codes, with_added_courses)
from sheet import BadSheet, read_courses

app = Flask(__name__)
app.config.update(
    SECRET_KEY=accounts.secret_key(),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,  # 5 MB
    MAX_FORM_MEMORY_SIZE=1024 * 1024,
    TEMPLATES_AUTO_RELOAD=True,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("GRADPATH_ONLINE") == "1",
)
signer = URLSafeSerializer(app.config["SECRET_KEY"], salt="plan")
reset_signer = URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="reset")
app.add_template_filter(when_text, "when")

EXTRA = ("{} is marked as extra, so your plan and percentage stay the same. "
         "If it does count, choose what it counts as next to the course.")
ERRORS = {
    "transcript": "That's your transcript. GradPath needs your CAPP degree evaluation, because it also lists what's left. On the LAU Portal, open My Courses, then CAPP Degree.",
    "unknown": "That PDF isn't an LAU degree evaluation. On the LAU Portal, open My Courses, then CAPP Degree, and save that page as a PDF.",
}


@app.template_filter("cr")
def credits_text(value):
    return f"{value:g}"


# ---------- safety ----------

@app.before_request
def prepare():
    g.user = None
    if "user" in session:
        user = accounts.get_user(session["user"])
        if user and user["version"] == session.get("version"):
            g.user = user
        else:
            session.clear()
    # Every form carries a secret, so other websites can't submit forms for the student.
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and not secrets.compare_digest(
            request.form.get("csrf", "").encode(), session["csrf"].encode()):
        return sorry("The page was open for too long. Please try again.")


@app.after_request
def protect(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.context_processor
def shared():
    return {"user": g.get("user"), "csrf": session.get("csrf", "")}


def sorry(message, code=400):
    return render_template("home.html", error=message), code


def start_session(user_id):
    session.clear()
    session["user"] = user_id
    session["version"] = accounts.get_user(user_id)["version"]
    session["csrf"] = secrets.token_hex(16)


# ---------- the student's plan ----------
# Visitors without an account carry their plan in a signed form field, so nothing is saved.

def read_state():
    if g.user:
        return accounts.load_plan(g.user["id"])
    return unpack(request.form.get("state"))


def unpack(text):
    try:
        return signer.loads(text) if text else None
    except BadSignature:
        return None


def show_plan(state, error="", page=""):
    e, options = state["evaluation"], full_options(state["options"])
    plan = find_plan(e)
    categories = make_categories(e, plan)
    limit = credit_limit(options, e["graduate"])
    choices = minor_choices(e)
    items, minor = add_minor(categories, options["minor"], options["added"], choices)
    semesters = make_semesters(categories, limit, options, items)
    now = current_term(categories)
    faster = []
    for credits, summer, fill in ((9, 0, 0), (12, 9, 1)) if e["graduate"] else ((16, 0, 0), (18, 0, 0), (18, 9, 0), (18, 9, 1), (21, 9, 1)):
        found = make_semesters(categories, credits, {**options, "summer_credits": summer, "fill": bool(fill)}, items)
        faster.append({"finish": found[-1]["term"] if found else "", "name": f"Up to {credits} credits"
                       + (f", {summer} in summer" if summer else ", no summers") + (f", and free space in {now}" if fill else "")})
    too_soon = bool(semesters and e["min_semesters"] and regular_semesters(
        first_term(categories), semesters[-1]["term"]) < int(e["min_semesters"]))
    terms = [s["term"] for s in semesters]
    covered = {a["for"] for a in options["added"] if not a.get("rejected")}
    left_items = [i for i in items_left(categories) if i["id"] not in covered]
    # Planning uses the report. The other pages also count courses the student got into.
    progress = count_progress(state)
    e = with_added_courses(e, categories, options["added"])
    return render_template(
        "result.html", e=e, o=options, plan=plan, categories=make_categories(e, plan), limit=limit, curriculum=curriculum(e["start"]),
        semesters=semesters, minor=minor, faster=faster, too_soon=too_soon, now=now, typed=request.form if error and request.form.get("action") == "add" else {}, can_add=bool(now) and can_still_add(now), most=most_allowed(e["graduate"]), error=error, page=page,
        minors=[] if e["graduate"] else compare_minors(categories, choices, limit, options),
        own_minor=own_minor(e), progress=progress,
        terms=upcoming_terms(categories), left_items=left_items, not_ready=NOT_TAUGHT["minors"],
        comparison=side_by_side(categories, options["compare"], limit, options, choices) if options["compare"] else None,
        universities=UNIVERSITIES, known_university=options["university"] in ACCEPTED,
        matches=find_matches(categories, options),
        labels={i["id"]: i["label"] for i in items},
        late=[t for t in (options["abroad_term"], options["electives_term"]) if t and t not in terms],
        percent=progress["total"]["percent"], soon=progress["total"]["soon"],
        current=[c for cat in categories for r in cat["requirements"] for c in r["courses"] if c["status"] == "progress"],
        state="" if g.user else signer.dumps(state))


@app.get("/")
def home():
    return render_template("home.html", saved=bool(g.user and accounts.load_plan(g.user["id"])))


class BadReport(ValueError):
    pass


def read_report(file):
    """Read an uploaded report in memory. The file is never saved."""
    data = file.read()
    if not data.startswith(b"%PDF"):
        raise BadReport("That file isn't a PDF. Save your CAPP degree evaluation as a PDF and try again.")
    try:
        return read_evaluation(io.BytesIO(data))
    except NotAnEvaluation as error:
        raise BadReport(ERRORS[str(error)])
    except Exception:
        app.logger.warning("A PDF could not be read")
        raise BadReport("We couldn't read that PDF. Save your CAPP degree evaluation as a PDF again and retry.")


def with_new_report(evaluation, old):
    """Start a plan from a report, keeping the student's earlier choices."""
    state = {"evaluation": evaluation, "options": full_options(old["options"]) if old else deepcopy(DEFAULTS)}
    # Start with the minor on the report, unless the student already chose to drop or switch it.
    if evaluation["minor"] and not (old and old["evaluation"].get("minor") == evaluation["minor"]):
        state["options"]["minor"], state["options"]["compare"] = own_minor(evaluation), ""
    if state["options"]["minor"] not in {m["name"] for m in minor_choices(evaluation)}:
        state["options"]["minor"] = ""  # they moved into that major
    # An F on the report also rules out courses they booked before the grade came out.
    before = make_categories(evaluation, find_plan(evaluation))
    passed = taken_codes(before)
    for code in {c for cat in before for r in cat["requirements"] for c in r.get("retake", [])} - passed:
        drop_followers(state, code)
    upcoming = upcoming_terms(before)
    for choice in ("electives_term", "abroad_term"):  # that semester may have started since
        if state["options"][choice] not in upcoming:
            state["options"][choice] = ""
    # Courses the student added by hand may be on the new report now, so don't count them twice.
    categories = make_categories(evaluation, find_plan(evaluation))
    on_report, spots, used = taken_codes(categories), items_left(categories), set()
    kept = []
    for added in state["options"]["added"]:
        if added["code"] in on_report:
            continue
        if added["for"] and (added["for"] not in {i["id"] for i in spots} or added["for"] in used):
            added["for"] = "" if added["kind"] == "abroad" else match_item(added["code"], spots, used)
        if not added.get("rejected"):
            used.add(added["for"])
        if added["for"] or added["kind"] != "abroad":
            kept.append(added)
    state["options"]["added"] = kept
    return state


@app.post("/result")
def result():
    file = request.files.get("report")
    if not file or not file.filename:
        return sorry("Choose the PDF of your CAPP degree evaluation first.")
    old = accounts.load_plan(g.user["id"]) if g.user else None
    try:
        evaluation = read_report(file)
    except BadReport as error:
        return sorry(str(error))
    state = with_new_report(evaluation, old)
    if g.user:
        accounts.save_plan(g.user["id"], state)
        return redirect(url_for("my_plan"))
    return show_plan(state)


@app.get("/plan")
def my_plan():
    state = read_state() if g.user else None
    return show_plan(state) if state else redirect(url_for("home"))


@app.post("/plan")
def change_plan():
    state = read_state()
    if not state:
        return sorry("Upload your report again to continue.")
    options = state["options"] = full_options(state["options"])
    page = request.form.get("page") if request.form.get("page") in ("study", "completed", "abroad", "progress") else "whatif"
    before, done_before = passing_percent(state), passing_percent(state, False)
    error = apply_change(state, options, request.form)
    after, done_after = passing_percent(state), passing_percent(state, False)
    if request.form.get("action") == "minor":
        pass  # it already has its own message
    elif not error and done_after != done_before:
        flash(f"Updated. You've completed {done_after}%. It was {done_before}%.")
    elif not error and after != before:
        flash(f"Updated. You'll be at {after}% once you pass the courses you're in. It was {before}%.")
    if g.user and not error:
        accounts.save_plan(g.user["id"], state)
        return redirect(url_for("my_plan", _anchor=page))
    return show_plan(state, error, page)


def count_progress(state):
    """Credits done, in progress and left for the major, the minor, and both together."""
    e, options = state["evaluation"], full_options(state["options"])
    categories = make_categories(e, find_plan(e))
    _, minor = add_minor(categories, options["minor"], options["added"], minor_choices(e))
    view = with_added_courses(e, categories, options["added"])
    major = {key: view[key] for key in ("done", "progress", "left", "total")}
    parts = {"major": major, "minor": None, "total": dict(major)}
    if minor:
        finished = {c["code"] for cat in categories for r in cat["requirements"] for c in r["courses"] if c["status"] == "done"}
        finished |= {a["code"] for a in options["added"] if a.get("done")}
        def add_up(courses, status):
            return sum(c["credits"] for c in courses if (c["code"] in finished) == (status == "done"))
        outside = [c for c in minor["have"] if c["outside"]]
        done = min(add_up(minor["have"], "done"), minor["total"])
        now = min(add_up(minor["have"], "progress"), minor["total"] - done)
        parts["minor"] = {"done": done, "progress": now, "left": minor["total"] - done - now, "total": minor["total"]}
        # A course that counts for both is only added once.
        on_top = {"done": add_up(outside, "done"), "progress": add_up(outside, "progress"), "left": minor["extra_credits"]}
        parts["on_top"] = {**on_top, "total": sum(on_top.values())}
        parts["total"] = {key: major[key] + parts["on_top"][key] for key in major}
    for part in parts.values():
        if part:
            whole = part["total"] or 1
            part["percent"], part["soon"] = round(100 * part["done"] / whole), round(100 * (part["done"] + part["progress"]) / whole)
    return parts


def passing_percent(state, with_current=True):
    """The percentage completed, usually counting the courses the student is in now."""
    return count_progress(state)["total"]["soon" if with_current else "percent"]


def apply_change(state, options, form):
    """Make one change the student asked for. Returns a message if it can't be done."""
    categories = make_categories(state["evaluation"], find_plan(state["evaluation"]))
    terms, action = upcoming_terms(categories), form.get("action", "")
    if action == "settings":
        options["electives_term"] = form.get("electives_term") if form.get("electives_term") in terms else ""
    elif action == "abroad":
        options["abroad_term"] = form.get("abroad_term") if form.get("abroad_term") in terms else ""
        university, similar = find_university(form.get("university", ""))
        listed, country = university in {u["name"] for u in UNIVERSITIES}, form.get("country", "").strip()[:40]
        if university and not listed and not country:
            return (f"Did you mean {' or '.join(similar)}? If it's a different one, add its country." if similar
                    else f"{university} isn't on our list yet. Add its country to use it.")
        options["university_country"] = "" if listed else country
        if university != options["university"]:
            options["university"], options["sheet"] = university, {}
        if options["abroad_term"]:  # keep the courses already added, in the new semester
            for added in options["added"]:
                if added["kind"] == "abroad":
                    added["term"] = options["abroad_term"]
    elif action == "add_abroad":
        return add_abroad(categories, options, form)
    elif action == "sheet":
        file = request.files.get("sheet")
        if not options["university"]:
            return "Choose your university first."
        if not file or not file.filename:
            return "Choose the list of courses first."
        try:
            courses = read_courses(file.read())
        except BadSheet as error:
            return str(error)
        options["sheet"] = {"total": len(courses), "courses": useful_courses(
            items_left(categories), taken_codes(categories), options["university"], courses)}
    elif action == "failed":
        code = form.get("code", "")
        term = next((c["term"] for cat in categories for r in cat["requirements"] for c in r["courses"] if c["code"] == code), "")
        if fail_course(state["evaluation"], code):
            drop_followers(state, code, term)
            again = make_categories(state["evaluation"], find_plan(state["evaluation"]))
            items = add_minor(again, options["minor"], options["added"], minor_choices(state["evaluation"]))[0]
            wait = [i["label"] for i in items if code in i["needs"]]
            flash(f"{code} is back in your study plan, so you can retake it." + (
                f" {' and '.join([', '.join(wait[:-1]), wait[-1]] if len(wait) > 1 else wait)} can't come before you pass it." if wait else ""))
        else:
            return "Choose one of your current courses."
    elif action == "unfailed":
        unfail_course(state["evaluation"], form.get("code", ""))
    elif action == "no_sheet":
        options["sheet"] = {}
    elif action == "credits":
        most = most_allowed(state["evaluation"]["graduate"])
        wanted, summer = form.get("max_credits", type=int) or 0, form.get("summer_credits", type=int) or 0
        options["max_credits"] = min(max(wanted, 6), most) if wanted > 0 else 0
        options["summer_credits"] = min(max(summer, 3), SUMMER_LIMIT) if summer > 0 else 0
        options["fill"] = bool(form.get("fill"))
    elif action == "minor":
        name, old = form.get("minor", ""), options["minor"]
        if name and name not in {m["name"] for m in minor_choices(state["evaluation"])}:
            return "You can't minor in your own major." if name in {m["name"] for m in MINORS} else "Choose a minor from the list."
        options["minor"], options["compare"] = name, ""
        if name != old:
            flash(f"Switched your minor from {old} to {name} in this plan." if name and old else
                  f"Added a minor in {name} to this plan." if name else f"Took the minor in {old} out of this plan.")
    elif action == "compare":
        options["compare"] = form.get("minor", "")[:60]
    elif action == "skip":
        return skip_course(state, categories, options, form)
    elif action == "unskip":
        options["skips"] = [s for s in options["skips"] if s[:2] != [form.get("id"), form.get("term")]]
    elif action == "open":
        options["closed"] = [c for c in options["closed"] if c != [form.get("id"), form.get("season")]]
    elif action == "add":
        code, credits = clean_code(form.get("code", "")), form.get("credits", type=float)
        term, kind = form.get("term", ""), form.get("kind")
        items = items_left(categories)
        covered = {a["for"] for a in options["added"] if not a.get("rejected")}
        named = named_item(form.get("code", ""), items, covered)
        if named:
            code = named["name"][:40]
        if kind == "done":
            term = current_term(categories)
        if not code:
            return "Enter a course code, like CSC460."
        if code in taken_codes(categories):
            return f"{code} is already on your report, so you don't need to add it."
        if any(a["code"] == code and not a.get("rejected") for a in options["added"]):
            return f"You already added {code}. Change it in the list below."
        if credits is None or not 0 <= credits <= 12:
            return "Enter the course's credits, from 0 to 12."
        if term not in [current_term(categories), *terms]:
            return "Choose which semester the course is in."
        if len(options["added"]) >= 40:
            return "You've added the most courses GradPath can hold. Remove one first."
        replaces = form.get("for", "auto")
        required = next((i for i in items if code in i["codes"]), None)
        if required:  # a course the degree names always counts as itself
            replaces, credits = required["id"], required["credits"]
        if replaces == "auto":
            replaces = named["id"] if named else match_item(code, items, covered)
            if not replaces and code not in minor_codes(state):
                return (f"We couldn't tell what {code} counts as. Choose it under Counts as, then press Add course. "
                        "If your plan doesn't need it, choose Extra.")
        elif replaces not in {i["id"] for i in items}:
            replaces = ""
        if replaces and any(a["for"] == replaces and not a.get("rejected") for a in options["added"]):
            return "Another course you added already covers that requirement."
        options["added"].append({"id": secrets.token_hex(4), "code": code, "title": form.get("title", "").strip()[:80],
                                 "credits": credits, "term": term, "kind": "waitlist", "for": replaces,
                                 "confirmed": kind in ("in", "done"), "done": kind == "done"})
        if not replaces and code not in minor_codes(state):
            flash(EXTRA.format(code))
    elif action == "count_as":
        replaces = form.get("for", "")
        if replaces not in {i["id"] for i in items_left(categories)}:
            return "Choose what the course counts as."
        if any(a["for"] == replaces and not a.get("rejected") for a in options["added"]):
            return "Another course you added already covers that requirement."
        for added in options["added"]:
            if added["id"] == form.get("id") and not added["for"]:
                added["for"] = replaces
    elif action in ("confirm", "unconfirm", "reject", "remove", "passed"):
        if action == "remove":
            options["added"] = [a for a in options["added"] if a["id"] != form.get("id")]
        for added in options["added"]:
            if added["id"] == form.get("id"):
                was_done = added.get("done")
                added["done"], added["rejected"] = action == "passed", action == "reject"
                added["confirmed"] = action in ("confirm", "passed") or (action == "unconfirm" and bool(was_done))  # Undo goes back one step
                if action == "confirm" and not added["for"] and added["code"] not in minor_codes(state):
                    flash(EXTRA.format(added["code"]))
    return ""


def drop_followers(state, code, term=""):
    """Take out the courses the student already booked that need one they failed."""
    e = state["evaluation"]
    followers = booked_too_early(make_categories(e, find_plan(e)), code, term)
    for follower in followers:
        fail_course(e, follower, because=code)
    for added in state["options"]["added"]:
        if (added["confirmed"] and not added.get("done") and code in PREREQUISITES.get(added["code"], [])
                and (not term or term_key(added["term"]) > term_key(term))):
            added["confirmed"] = False
            followers.append(added["code"])
    if followers:
        flash(f"You can't take {' or '.join(followers)} yet, because {'it needs' if len(followers) == 1 else 'they need'} {code}. "
              f"We moved {'it' if len(followers) == 1 else 'them'} back into your plan, so drop {'it' if len(followers) == 1 else 'them'} "
              "at LAU too, or ask your advisor.")


def minor_codes(state):
    """Every course that can count for the minor in the student's plan."""
    name = state["options"].get("minor")
    return {c for m in minor_choices(state["evaluation"]) if m["name"] == name for g in m["groups"] for c in g["courses"]}


def find_matches(categories, options):
    if not (options["abroad_term"] and options["university"]):
        return []
    return suggest(items_left(categories), taken_codes(categories), options["university"], options["abroad_term"],
                   options["abroad_term"] == options["electives_term"], options["sheet"].get("courses"))


def add_abroad(categories, options, form):
    """Add a course abroad. It waits for LAU's approval, unless LAU accepted it before and it isn't missing from the new list."""
    term, items = options["abroad_term"], {i["id"]: i for i in items_left(categories)}
    replaces = form.get("for", "")
    if not term:
        return "Choose your semester abroad first."
    if len(options["added"]) >= 40:
        return "You've added the most courses GradPath can hold. Remove one first."
    offers = {m["key"]: m for row in find_matches(categories, options) if row["item"]["id"] == replaces for m in row["matches"]}
    found = offers.get(form.get("key", ""))
    name = found["name"][:120] if found else " ".join(form.get("title", "").split())[:80]
    if not name:
        return "Enter the course's name."
    if replaces not in items:
        return "Choose which LAU course it could count as."
    space = items[replaces]["credits"] - sum(a["credits"] for a in options["added"]
                                             if a["for"] == replaces and not a.get("rejected"))
    if space <= 0:
        return f"You already added enough for {items[replaces]['label']}. Remove a course first."
    credits = min(found["credits"] if found else items[replaces]["credits"], space)
    options["added"].append({"id": secrets.token_hex(4), "code": name, "title": "", "credits": credits,
                             "term": term, "kind": "abroad", "for": replaces, "confirmed": bool(found and found["accepted"] and found["listed"] is not False), "rejected": False,
                             "ects": found["ects"] if found else 0})
    return ""


def skip_course(state, categories, options, form):
    """The student can't take a course in a semester. Ask why, and move the right course."""
    course, term, reason = form.get("id", "")[:120], form.get("term", "")[:20], form.get("reason", "")
    if len(options["skips"]) + len(options["closed"]) >= 80:
        return "You've made the most changes GradPath can hold. Undo one first."
    if reason == "season":
        season = term.split()[0] if term else ""
        other = {"Fall": "Spring", "Spring": "Fall"}.get(season)
        if other and [course, other] in options["closed"]:
            return f"You already said this course never opens in {other.lower()}. Undo that first."
        if season in ("Fall", "Spring", "Summer") and [course, season] not in options["closed"]:
            options["closed"].append([course, season])
        return ""
    text = {"offered": "not offered that semester", "other": "your choice"}.get(reason)
    if reason == "conflict":
        items, _ = add_minor(categories, options["minor"], options["added"], minor_choices(state["evaluation"]))
        labels = {i["id"]: i["label"] for i in items}
        rival = form.get("with", "")[:120]
        if not rival or rival == course:
            return "Choose which course it clashes with."
        moves = [[course, term, f"time conflict with {labels.get(rival, rival)}"]]
        if rival in labels:  # courses the student is already in can't be moved
            moves.append([rival, term, f"time conflict with {labels.get(course, course)}"])

        def finish(move):
            semesters = make_semesters(categories, credit_limit(options, state["evaluation"]["graduate"]),
                                       {**options, "skips": options["skips"] + [move]}, items)
            last = semesters[-1]
            return term_key(last["term"]), last["credits"]

        # Move whichever course lets the student finish sooner. If it's a tie, move the one they chose.
        options["skips"].append(min(moves, key=finish))
        return ""
    if not text:
        return "Choose why you can't take it."
    if not any(s[:2] == [course, term] for s in options["skips"]):
        options["skips"].append([course, term, text])
    return ""


# ---------- accounts ----------

@app.post("/save")
def save():
    """A visitor wants to keep their plan, so offer an account and carry the plan along."""
    return render_template("account_form.html", mode=request.form.get("mode", "signup"), state=request.form.get("state", ""))


@app.get("/login")
def login_page():
    return redirect(url_for("home")) if g.user else render_template("account_form.html", mode="login", state="")


@app.get("/signup")
def signup_page():
    return redirect(url_for("home")) if g.user else render_template("account_form.html", mode="signup", state="")


@app.post("/login")
@app.post("/signup")
def enter():
    mode = request.path.strip("/")
    email, password, state = (request.form.get(k, "") for k in ("email", "password", "state"))
    try:
        user_id = (accounts.log_in if mode == "login" else accounts.sign_up)(email, password)
    except AccountError as error:
        return render_template("account_form.html", mode=mode, state=state, email=email, error=str(error)), 400
    start_session(user_id)
    carried = unpack(state)
    if carried:
        accounts.save_plan(user_id, carried)
    return redirect(url_for("my_plan" if accounts.load_plan(user_id) else "home"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    """Email a link that works once, for one hour."""
    sent = False
    if request.method == "POST" and mail.ready():
        user = accounts.may_ask_for_reset(request.form.get("email", "")[:254])
        if user:
            token = reset_signer.dumps([user["id"], user["version"]])
            link = os.environ.get("GRADPATH_URL", request.url_root).rstrip("/") + url_for("reset", token=token)
            try:
                mail.send(user["email"], "Reset your GradPath password",
                          f"Open this link to choose a new password. It works once, for one hour:\n\n{link}\n\n"
                          "If you didn't ask for this, ignore this email.")
            except Exception:
                app.logger.exception("The reset email could not be sent")
        sent = True  # the same answer either way, so nobody can test which emails have accounts
    return render_template("forgot.html", sent=sent, ready=mail.ready())


@app.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    try:
        user_id, version = reset_signer.loads(token, max_age=3600)
    except BadSignature:
        user_id = version = None
    user = accounts.get_user(user_id) if user_id else None
    if not user or user["version"] != version:
        return sorry("That reset link has expired or was already used. Ask for a new one.")
    error = ""
    if request.method == "POST":
        try:
            accounts.reset_password(user_id, request.form.get("password", ""))
            start_session(user_id)
            return redirect(url_for("my_plan" if accounts.load_plan(user_id) else "home"))
        except AccountError as problem:
            error = str(problem)
    return render_template("reset.html", token=token, error=error), 400 if error else 200


PAGES = ["Progress", "What's left", "Study plan", "What if", "Study abroad", "Completed / In progress",
         "Uploading my report", "My account", "Something else"]


@app.route("/suggestions", methods=["GET", "POST"])
def suggestions():
    """Anyone can suggest something. Only the owner's account sees the list."""
    error, sent, report = "", False, request.values.get("type") == "error"
    if request.method == "POST":
        try:
            if session.get("suggested", 0) >= (20 if report else 5):
                raise AccountError("Thanks! You've sent a few already. Try again another day.")
            about = request.form.get("about") if request.form.get("about") in PAGES else "Something else"
            accounts.add_suggestion(request.form.get("text", ""), f"[Error: {about}] " if report else "")
            session["suggested"], sent = session.get("suggested", 0) + 1, True
        except AccountError as problem:
            error = str(problem)
    owner = os.environ.get("GRADPATH_OWNER", "").lower()
    everything = accounts.list_suggestions() if g.user and owner and g.user["email"] == owner else None
    return render_template("suggestions.html", error=error, sent=sent, everything=everything, report=report, pages=PAGES,
                           about=request.values.get("about", ""), text=request.form.get("text", "") if error else ""), 400 if error else 200


@app.route("/account", methods=["GET", "POST"])
def account():
    if not g.user:
        return redirect(url_for("login_page"))
    message = error = ""
    if request.method == "POST":
        try:
            if request.form.get("action") == "password":
                accounts.change_password(g.user["id"], request.form.get("old", ""), request.form.get("new", ""))
                session["version"] = accounts.get_user(g.user["id"])["version"]
                message = "Your password is changed."
            elif request.form.get("action") == "delete":
                accounts.delete_account(g.user["id"], request.form.get("password", ""))
                session.clear()
                return redirect(url_for("home"))
            else:
                abort(400)
        except AccountError as problem:
            error = str(problem)
    return render_template("account.html", message=message, error=error), 400 if error else 200


@app.errorhandler(413)
def too_large(_):
    return sorry("That file is too big. The limit is 5 MB.", 413)


@app.errorhandler(404)
@app.errorhandler(405)
def wrong_address(_):
    """Reopening a guest's page or mistyping an address goes to the saved plan, or home."""
    return redirect(url_for("my_plan"))


if __name__ == "__main__":
    app.run(use_reloader=True)
