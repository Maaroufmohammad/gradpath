"""Accounts with an email and a password, and each student's saved plan.

Passwords are stored only as salted scrypt hashes. A saved plan holds course
codes, titles, credits and terms, and never a name, ID, GPA or grade.
"""
import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

DATA = Path(os.environ.get("GRADPATH_DATA", Path(__file__).parent / "data"))
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
TRIES, WINDOW = 5, 15 * 60  # 5 wrong passwords, then wait 15 minutes
FAKE_HASH = generate_password_hash(secrets.token_hex())


class AccountError(ValueError):
    pass


def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "gradpath.db", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS plans (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS failures (email TEXT NOT NULL, at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS suggestions (id INTEGER PRIMARY KEY, text TEXT NOT NULL, at TEXT NOT NULL);
    """)
    return db


def secret_key():
    """Signs the login cookie. Made once and kept out of GitHub."""
    if os.environ.get("GRADPATH_SECRET"):
        return os.environ["GRADPATH_SECRET"]
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / "secret.key"
    try:
        with open(path, "x") as file:
            file.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return path.read_text()


def _run(work):
    db = connect()
    try:
        with db:
            return work(db)
    finally:
        db.close()


def _check_password(password):
    if len(password) < 8:
        raise AccountError("Use a password with at least 8 characters.")
    if len(password) > 200:
        raise AccountError("That password is too long.")


def sign_up(email, password):
    email = email.strip().lower()
    if len(email) > 254 or not EMAIL.match(email):
        raise AccountError("Enter a valid email address.")
    _check_password(password)
    hashed = generate_password_hash(password)
    try:
        return _run(lambda db: db.execute("INSERT INTO users (email, password) VALUES (?, ?)", (email, hashed)).lastrowid)
    except sqlite3.IntegrityError:
        raise AccountError("There's already an account with this email. Log in instead.") from None


def log_in(email, password):
    email = email.strip().lower()

    def work(db):
        db.execute("DELETE FROM failures WHERE at < ?", (time.time() - WINDOW,))
        if db.execute("SELECT COUNT(*) FROM failures WHERE email = ?", (email,)).fetchone()[0] >= TRIES:
            return "wait"
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        # Always check a hash, so the timing doesn't reveal which emails exist.
        correct = check_password_hash(user["password"] if user else FAKE_HASH, password[:200])
        if user and correct:
            db.execute("DELETE FROM failures WHERE email = ?", (email,))
            return user["id"]
        db.execute("INSERT INTO failures VALUES (?, ?)", (email, time.time()))
        return None

    found = _run(work)
    if found == "wait":
        raise AccountError("Too many wrong tries. Wait 15 minutes and try again.")
    if found is None:
        raise AccountError("The email or password is wrong.")
    return found


def get_user(user_id):
    return _run(lambda db: db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def change_password(user_id, old, new):
    user = get_user(user_id)
    if not check_password_hash(user["password"], old[:200]):
        raise AccountError("Your current password is wrong.")
    _check_password(new)
    hashed = generate_password_hash(new)
    # The new version number logs out every other device.
    _run(lambda db: db.execute("UPDATE users SET password = ?, version = version + 1 WHERE id = ?", (hashed, user_id)))


def delete_account(user_id, password):
    if not check_password_hash(get_user(user_id)["password"], password[:200]):
        raise AccountError("That password is wrong, so nothing was deleted.")
    _run(lambda db: db.execute("DELETE FROM users WHERE id = ?", (user_id,)))


def save_plan(user_id, state):
    data = json.dumps(state)
    _run(lambda db: db.execute(
        "INSERT INTO plans VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET data = excluded.data", (user_id, data)))


def load_plan(user_id):
    row = _run(lambda db: db.execute("SELECT data FROM plans WHERE user_id = ?", (user_id,)).fetchone())
    return json.loads(row["data"]) if row else None


def may_ask_for_reset(email):
    """Return the user if this email has an account and hasn't asked too often."""
    email = email.strip().lower()

    def work(db):
        db.execute("DELETE FROM failures WHERE at < ?", (time.time() - WINDOW,))
        key = f"reset {email}"
        if db.execute("SELECT COUNT(*) FROM failures WHERE email = ?", (key,)).fetchone()[0] >= 3:
            return None
        db.execute("INSERT INTO failures VALUES (?, ?)", (key, time.time()))
        return db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    return _run(work)


def reset_password(user_id, new):
    _check_password(new)
    hashed = generate_password_hash(new)

    def work(db):
        # The new version number makes the reset link work only once and logs out every device.
        db.execute("UPDATE users SET password = ?, version = version + 1 WHERE id = ?", (hashed, user_id))
        db.execute("DELETE FROM failures WHERE email = (SELECT email FROM users WHERE id = ?)", (user_id,))

    _run(work)


def add_suggestion(text, label=""):
    text = text.strip()
    if len(text) < 5:
        raise AccountError("Write a few words first.")
    if len(text) > 1000:
        raise AccountError("Keep it under 1,000 characters.")

    def work(db):
        if db.execute("SELECT COUNT(*) FROM suggestions").fetchone()[0] >= 5000:
            raise AccountError("The suggestions box is full right now. Try again later.")
        db.execute("INSERT INTO suggestions (text, at) VALUES (?, date('now'))", (label + text,))

    _run(work)


def list_suggestions():
    return _run(lambda db: db.execute("SELECT text, at FROM suggestions ORDER BY id DESC LIMIT 500").fetchall())
