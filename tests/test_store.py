import sqlite3

import pytest
from fakes import FACTS, filing

from lumos import LumosError, figures, store

COMPANY = {"ticker": "LMP", "name": "Lamp Co", "industry": "Lamps"}


def test_everything_that_is_saved_comes_back(tmp_path):
    db = store.open_db(tmp_path)
    number = store.start(db, COMPANY, filing(), "2024-12-31")
    numbers = figures.from_filing(FACTS, vars(filing()))
    store.save_figures(db, number, numbers)
    store.save_finding(db, number, "C1", "claim", {"quote": "“Lamps”", "verdict": "no data"})
    store.save_finding(db, number, "C1", "claim", {"quote": "“Lamps”", "verdict": "supported"})
    store.save_points(db, number, [{"text": "Sales rose.", "based_on": ["C1"]}])
    store.save_step(db, number, "step", "Read it")
    store.end(db, number, "done", 0.05, 12)
    db.close()

    report = store.report(store.open_db(tmp_path), number)
    assert (report["status"], report["cost"], report["judged"]) == ("done", 0.05, 12)
    assert report["findings"] == [
        {"code": "C1", "kind": "claim", "quote": "“Lamps”", "verdict": "supported"}
    ]
    assert report["points"][0]["based_on"] == ["C1"]
    assert report["steps"][0]["text"] == "Read it"
    assert len(report["figures"]) == sum(
        value is not None for values in numbers.years.values() for value in values
    )


def test_the_newest_investigation_is_first(tmp_path):
    db = store.open_db(tmp_path)
    first, second = (store.start(db, COMPANY, filing()) for _ in range(2))
    assert [one["id"] for one in store.investigations(db)] == [second, first]
    with pytest.raises(LumosError):
        store.report(db, 99)


def test_a_database_of_another_version_is_left_alone(tmp_path):
    with sqlite3.connect(tmp_path / store.FILE) as db:
        db.execute("PRAGMA user_version = 99")
    with pytest.raises(LumosError, match="another version"):
        store.open_db(tmp_path)


def test_findings_come_in_the_order_of_their_numbers(tmp_path):
    db = store.open_db(tmp_path)
    number = store.start(db, COMPANY, filing())
    for i in range(1, 12):
        store.save_finding(db, number, f"N{i}", "new", {})
    assert [f["code"] for f in store.report(db, number)["findings"]] == [
        f"N{i}" for i in range(1, 12)
    ]


OLD = """
CREATE TABLE investigations (id INTEGER PRIMARY KEY, ticker TEXT NOT NULL, company TEXT NOT NULL,
    industry TEXT NOT NULL, period TEXT NOT NULL, filed TEXT NOT NULL, url TEXT NOT NULL,
    compared TEXT NOT NULL, started TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'running',
    problem TEXT NOT NULL DEFAULT '', cost REAL NOT NULL DEFAULT 0,
    judged INTEGER NOT NULL DEFAULT 0);
CREATE TABLE figures (investigation INTEGER NOT NULL, name TEXT NOT NULL, year TEXT NOT NULL,
    value REAL NOT NULL, unit TEXT NOT NULL);
CREATE TABLE findings (investigation INTEGER NOT NULL, code TEXT NOT NULL, kind TEXT NOT NULL,
    data TEXT NOT NULL, PRIMARY KEY (investigation, code));
CREATE TABLE points (investigation INTEGER NOT NULL, text TEXT NOT NULL, based_on TEXT NOT NULL);
CREATE TABLE steps (investigation INTEGER NOT NULL, time TEXT NOT NULL, kind TEXT NOT NULL,
    text TEXT NOT NULL);
CREATE TABLE jev_answers (question TEXT PRIMARY KEY, answer TEXT NOT NULL, tokens INTEGER NOT NULL)
    WITHOUT ROWID;
INSERT INTO investigations VALUES (1, 'LMP', 'Lamp Co', 'Lamps', '2025-12-31', '2026-02-01',
    'https://sec.test', '', '2026-12-30', 'done', '', 0.2, 9);
INSERT INTO points VALUES (1, 'Sales rose.', '["C1"]');
INSERT INTO figures VALUES (1, 'revenue', '2025-12-31', 110.0, 'USD');
PRAGMA user_version = 1;
"""


def test_reports_of_version_0_1_0_are_kept(tmp_path):
    old = sqlite3.connect(tmp_path / store.FILE)
    old.executescript(OLD)
    old.close()
    report = store.report(store.open_db(tmp_path), 1)
    assert report["points"] == [
        {"investigation": 1, "text": "Sales rose.", "based_on": ["C1"], "since": 0}
    ]
    assert report["newer"] is None and report["figures"][0]["span"] == ""
    db = store.open_db(tmp_path)  # and it opens again
    new = db.execute("SELECT * FROM investigations").fetchone().keys()
    db.close()
    (tmp_path / "new").mkdir()
    fresh = store.open_db(tmp_path / "new")
    assert set(new) == {r["name"] for r in fresh.execute("PRAGMA table_info(investigations)")}
