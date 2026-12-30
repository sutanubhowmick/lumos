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
