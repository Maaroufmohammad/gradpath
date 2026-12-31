# GradPath

Upload an LAU Degree Evaluation Report and plan the rest of your degree.

- See what's completed, what's left, and your progress
- Get a semester-by-semester plan, at your own pace or as fast as possible
- Move a course, plan an electives-only semester, or use summers
- Plan a semester abroad: pick the university, see which courses LAU accepted from there in the past, upload the list of what it offers now (PDF, Excel or CSV) to find possible equivalences, and mark what LAU accepts for you
- Say why you can't take a course (time conflict, not offered) and the plan readjusts
- Add a waitlisted course: it counts once you're in
- See what each minor would add, side by side with your plan without it
- Use it as a guest, or save your plan with an email and password

Unofficial student project, not run by LAU. Confirm your plan with your advisor.

## Run it

You need Python 3.10 or newer.

**On Windows:** double-click `START-GRADPATH.bat`. The first start installs what it needs.

**Or by hand:**

```
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000

## How it works

| File | What it does |
| --- | --- |
| `evaluation.py` | Reads the report, then adds up what is done, in progress and left |
| `planner.py` | Finds LAU's suggested plan and groups requirements into categories |
| `schedule.py` | Places the courses into semesters, using the student's choices |
| `minors.py`, `minors.json` | Works out what each minor would add |
| `not_taught.json` | Courses LAU isn't teaching this year, and minors that can't be planned yet |
| `abroad.py`, `abroad.json` | Partner universities and courses LAU accepted from them before |
| `mail.py` | Sends password reset links |
| `sheet.py` | Reads a host university's list of courses (PDF, Excel or CSV) |
| `accounts.py` | Sign up, log in and saved plans (SQLite) |
| `app.py` | The web pages |
| `plans/`, `prerequisites.json`, `corequisites.json` | LAU's suggested plans and prerequisites |
| `tests/` | Automatic checks: `pip install -r requirements-dev.txt`, then `python -m pytest` |

Programs without a plan in `plans/` get GradPath's own estimate: lower-numbered courses first.

The report lists the requirements of the student's own program, so the reader is not tied to one major. So far it has been tested on one real report (BS in Computer Science) and one invented business report.

## Where the data comes from

1. The student's own report decides what is required, for the old and the new curriculum.
2. Suggested terms and prerequisites come from LAU's official site only.
3. If two LAU pages disagree, use the higher-level course. Example: the 2026 Computer Science page lists MTH312 in one place and MTH301 in another, so we use MTH312.

## Privacy

The report is read in memory and never saved. The name, ID, GPA and grades are not shown or kept. Guests carry their plan in a signed form field, so nothing about them is stored. Accounts store an email, a salted scrypt password hash, and the plan. Students can delete their account at any time.

Never commit a real report or the `data/` folder. `.gitignore` blocks both.

## Not done yet

- Checking that an email address is real when someone signs up
- LAU's suggested order for more majors, and the last few of LAU's minors

## Put it online

Set these on the server, never in the code:

| Setting | What it's for |
| --- | --- |
| `GRADPATH_ONLINE=1` | Sends login cookies only over HTTPS |
| `GRADPATH_DATA` | A private folder for accounts, kept between restarts |
| `GRADPATH_URL` | The site's address, used in password reset links |
| `GRADPATH_OWNER` | The email of the account that can read suggestions |
| `GRADPATH_MAIL_USER`, `GRADPATH_MAIL_PASSWORD` | The mailbox that sends reset links. For Gmail, use an app password |

Then point the server at `app` in `app.py`.

LAU's list of accepted transfer courses (`accepted.json`) is shared with LAU students only, so it isn't in this repository. Without it, Study abroad still works but shows only possible matches.
