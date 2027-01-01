import json
from types import SimpleNamespace

import pytest
from fakes import FILLER, TEXT

from lumos import LumosError, edgar

FOLDER = f"{edgar.ARCHIVES}/7/A1"


class Pages(edgar.Edgar):
    def __init__(self, pages):
        self.pages = pages

    def get(self, url):
        page = self.pages[url]
        return SimpleNamespace(text=page, json=lambda: json.loads(page))


def listing(*rows):
    names = ("form", "accessionNumber", "primaryDocument", "reportDate", "filingDate")
    columns = zip(*rows, strict=True) if rows else [[]] * 5
    return dict(zip(names, map(list, columns), strict=True))


def company(recent, files=()):
    return {"cik": 7, "name": "Lamp Co", "filings": {"recent": recent, "files": list(files)}}


NEW = ("10-K", "A-1", "a.htm", "2025-12-31", "2026-02-01")
OLD = ("10-K", "A-0", "b.htm", "2024-12-31", "2025-02-01")


def test_the_company_behind_a_ticker():
    pages = {
        edgar.TICKERS_URL: '{"0": {"ticker": "BRK-B", "cik_str": 7, "title": "Lamp Co"}}',
        f"{edgar.DATA}/submissions/CIK0000000007.json": '{"sic": "3640", "filings": {}}',
    }
    found = Pages(pages).company(" brk.b ")
    assert (found["name"], found["cik"], found["sic"]) == ("Lamp Co", 7, 3640)
    with pytest.raises(LumosError, match="no company with the ticker NOPE"):
        Pages(pages).company("nope")


def test_the_two_newest_reports_even_when_one_is_on_an_older_list():
    pages = {f"{edgar.DATA}/submissions/old.json": json.dumps(listing(OLD))}
    about = company(listing(("8-K", "X", "x.htm", "", ""), NEW), [{"name": "old.json"}])
    assert [r["accession"] for r in Pages(pages).annual_reports(about)] == ["A-1", "A-0"]


def test_foreign_companies_get_a_clear_message():
    with pytest.raises(LumosError, match="20-F"):
        Pages({}).annual_reports(company(listing(("20-F", "X", "x.htm", "", ""))))


def test_exhibit_13_is_added_when_the_discussion_is_short():
    index = (
        '<tr><td>EX-10.1</td><td><a href="/x/other.htm">x</a></td></tr>'
        '<tr><td><a href="/x/annual.htm">x</a></td><td>EX-13</td></tr>'
    )
    main = f"<p>Item 1A. Risks</p><p>{FILLER}</p><p>Item 7. See Exhibit 13</p>"
    pages = {
        f"{FOLDER}/a.htm": main,
        f"{FOLDER}/A-1-index.html": index,
        f"{FOLDER}/annual.htm": f"<p>Sales of lamps doubled. {FILLER}</p>",
    }
    report = {"accession": "A-1", "document": "a.htm", "period": "2025-12-31", "filed": ""}
    filing = Pages(pages).read(company(listing(NEW)), report)
    assert "Sales of lamps doubled" in filing.sections["Exhibit 13"]


def test_a_normal_filing_needs_one_download():
    page = "".join(f"<p>{line}</p>" for line in TEXT.split("\n"))
    report = {"accession": "A-1", "document": "a.htm", "period": "2025-12-31", "filed": ""}
    filing = Pages({f"{FOLDER}/a.htm": page}).read(company(listing(NEW)), report)
    assert {"Item 1", "Item 1A", "Item 7", "Item 8"} <= filing.sections.keys()


def test_a_refusal_by_the_sec_names_the_setting(monkeypatch):
    monkeypatch.setattr(edgar, "WAIT", 0)
    sec = edgar.Edgar("Someone")
    sec.session = SimpleNamespace(get=lambda *a, **k: SimpleNamespace(status_code=403, ok=False))
    with pytest.raises(LumosError, match="SEC_USER_AGENT"):
        sec.get("https://sec.test")


def test_what_came_after_the_10k():
    rows = [
        ("8-K", "E-2", "e.htm", "2026-10-05", "2026-10-06"),
        ("10-Q", "Q-3", "q.htm", "2026-09-30", "2026-10-30"),
        ("NT 10-Q", "L-1", "l.htm", "2026-06-30", "2026-08-10"),
        ("10-Q", "Q-2", "p.htm", "2026-06-30", "2026-08-20"),
        NEW,
        ("8-K", "E-1", "d.htm", "2026-01-20", "2026-01-21"),
        ("10-Q", "Q-0", "o.htm", "2025-09-30", "2025-10-30"),
    ]
    about = company(listing(*rows) | {"items": ["5.02,9.01"] + [""] * 6})
    report = {"period": "2025-12-31", "filed": "2026-02-01"}
    quarters, events = Pages({}).since(about, report)
    assert [q["accession"] for q in quarters] == ["Q-3", "Q-2"]
    assert [(e["accession"], e["form"], e["items"]) for e in events] == [
        ("E-2", "8-K", "5.02,9.01"),
        ("L-1", "NT 10-Q", ""),
    ]


def test_a_10q_is_read_with_its_address():
    quarter = {"accession": "A-1", "document": "q.htm", "period": "2026-09-30", "filed": ""}
    found = Pages({f"{FOLDER}/q.htm": "<p>Item 1A. Risk Factors</p>"}).read_newer(
        {"cik": 7}, quarter
    )
    assert found.url.endswith("q.htm") and "Part II, Item 1A" in found.sections
    assert not Pages({}).read_newer({"cik": 7}, None).url
