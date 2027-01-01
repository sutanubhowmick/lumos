"""The database: one SQLite file, lumos.db, in the folder you work from."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from lumos import LumosError

FILE = "lumos.db"
VERSION = 2

TABLES = """
CREATE TABLE investigations (
    id       INTEGER PRIMARY KEY,
    ticker   TEXT NOT NULL,
    company  TEXT NOT NULL,
    industry TEXT NOT NULL,
    period   TEXT NOT NULL,  -- last day of the year the 10-K is about
    filed    TEXT NOT NULL,
    url      TEXT NOT NULL,
    compared TEXT NOT NULL,  -- last day of the year before, or '' if there is no earlier 10-K
    started  TEXT NOT NULL,
    status   TEXT NOT NULL DEFAULT 'running',  -- running, done, stopped
    problem  TEXT NOT NULL DEFAULT '',
    cost     REAL NOT NULL DEFAULT 0,
    judged   INTEGER NOT NULL DEFAULT 0,  -- how many times Jev was asked
    -- The newest 10-Q. '' if there is none, and NULL if Lumos did not look for one (before 0.2.0).
    newer       TEXT,  -- the last day it is about
    newer_filed TEXT,
    newer_url   TEXT,
    newer_span  TEXT   -- what it covers since the fiscal year began, such as '9 months'
);
CREATE TABLE figures (
    investigation INTEGER NOT NULL REFERENCES investigations (id),
    name  TEXT NOT NULL,
    year  TEXT NOT NULL,
    value REAL NOT NULL,
    unit  TEXT NOT NULL,
    span  TEXT NOT NULL DEFAULT ''  -- '' for a whole year, or a part of one such as '9 months'
);
-- Everything Lumos found. `code` is how the summary points to it, such as C3.
CREATE TABLE findings (
    investigation INTEGER NOT NULL REFERENCES investigations (id),
    code TEXT NOT NULL,
    kind TEXT NOT NULL,  -- claim, sign, missing, passage, new, gone, link, quote,
                         -- and after the 10-K: update, later_sign, later_passage, event
    data TEXT NOT NULL,  -- JSON
    PRIMARY KEY (investigation, code)
);
CREATE TABLE points (
    investigation INTEGER NOT NULL REFERENCES investigations (id),
    text     TEXT NOT NULL,
    based_on TEXT NOT NULL,  -- JSON list of codes
    since    INTEGER NOT NULL DEFAULT 0  -- 1 if it is about the time after the 10-K
);
CREATE TABLE steps (
    investigation INTEGER NOT NULL REFERENCES investigations (id),
    time TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE jev_answers (
    question TEXT PRIMARY KEY,
    answer   TEXT NOT NULL,
    tokens   INTEGER NOT NULL
) WITHOUT ROWID;
"""

FROM_VERSION_1 = """
ALTER TABLE investigations ADD COLUMN newer TEXT;
ALTER TABLE investigations ADD COLUMN newer_filed TEXT;
ALTER TABLE investigations ADD COLUMN newer_url TEXT;
ALTER TABLE investigations ADD COLUMN newer_span TEXT;
ALTER TABLE figures ADD COLUMN span TEXT NOT NULL DEFAULT '';
ALTER TABLE points ADD COLUMN since INTEGER NOT NULL DEFAULT 0;
"""


def open_db(folder="."):
    path = Path(folder).expanduser() / FILE
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA synchronous = NORMAL")
    if db.execute("PRAGMA user_version").fetchone()[0] in (0, 1):
        _prepare(db)
    if db.execute("PRAGMA user_version").fetchone()[0] != VERSION:
        db.close()
        raise LumosError(f"This database was made by another version of Lumos: {path}")
    return db


def _prepare(db):
    """Makes the tables, or brings a file from Lumos 0.1.0 up to date and keeps its reports."""
    with db:
        db.execute("BEGIN IMMEDIATE")  # another Lumos may be doing the same right now
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version in (0, 1):
            for statement in (FROM_VERSION_1 if version else TABLES).split(";\n"):
                db.execute(statement)
            db.execute(f"PRAGMA user_version = {VERSION}")


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def start(db, company, filing, compared=""):
    with db:
        return db.execute(
            "INSERT INTO investigations "
            "(ticker, company, industry, period, filed, url, compared, started) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                company["ticker"],
                company["name"],
                company["industry"],
                filing.period,
                filing.filed,
                filing.url,
                compared,
                _now(),
            ),
        ).lastrowid


def end(db, number, status, cost, judged, problem=""):
    with db:
        db.execute(
            "UPDATE investigations SET status = ?, cost = ?, judged = ?, problem = ? WHERE id = ?",
            (status, cost, judged, problem, number),
        )


def save_newer(db, number, filing, span):
    """Notes which 10-Q was read, if there was one."""
    with db:
        db.execute(
            "UPDATE investigations SET newer = ?, newer_filed = ?, newer_url = ?, newer_span = ? "
            "WHERE id = ?",
            (filing.period, filing.filed, filing.url, span, number),
        )


def save_figures(db, number, figures):
    rows = [
        (number, name, year, value, figures.units[name], figures.span)
        for name, values in figures.years.items()
        for year, value in zip(figures.ends, values, strict=True)
        if value is not None
    ]
    with db:
        db.executemany("INSERT INTO figures VALUES (?, ?, ?, ?, ?, ?)", rows)


def save_finding(db, number, code, kind, data):
    with db:
        db.execute(
            "INSERT OR REPLACE INTO findings VALUES (?, ?, ?, ?)",
            (number, code, kind, json.dumps(data, ensure_ascii=False)),
        )


def save_points(db, number, points, since=False):
    with db:
        db.executemany(
            "INSERT INTO points VALUES (?, ?, ?, ?)",
            [(number, p["text"], json.dumps(p["based_on"]), since) for p in points],
        )


def save_step(db, number, kind, text):
    with db:
        db.execute("INSERT INTO steps VALUES (?, ?, ?, ?)", (number, _now(), kind, text))


def investigations(db):
    return [dict(r) for r in db.execute("SELECT * FROM investigations ORDER BY id DESC")]


def report(db, number):
    """Everything saved about one investigation."""

    def rows(table):
        found = db.execute(f"SELECT * FROM {table} WHERE investigation = ?", (number,))
        return [dict(row) for row in found]

    about = db.execute("SELECT * FROM investigations WHERE id = ?", (number,)).fetchone()
    if not about:
        raise LumosError(f"There is no investigation number {number}.")
    findings = [
        {"code": f["code"], "kind": f["kind"], **json.loads(f["data"])} for f in rows("findings")
    ]
    findings.sort(key=lambda f: (f["code"][0], int(f["code"][1:])))  # C2 before C10
    return {
        **dict(about),
        "figures": rows("figures"),
        "findings": findings,
        "points": [{**p, "based_on": json.loads(p["based_on"])} for p in rows("points")],
        "steps": rows("steps"),
    }
