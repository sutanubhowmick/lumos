import pytest
from fakes import CONTRADICTED, EVENT, NEWER, SUPPORTED, TEXT, Brain, Judge, Sec
from streamlit.testing.v1 import AppTest
from test_agent import CASH_ROW, END, FIRE, GROWTH, OWN_CASH, POINT, claim
from test_later import CLOSED, FELL, GONE, SINCE, WITH_EVENT, follow

import lumos
from lumos import LumosError, agent, store

APP = lumos.__path__[0] + "/app.py"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def open_page():
    page = AppTest.from_file(APP, default_timeout=30).run()
    assert not page.exception
    return page


def words(page):
    return "\n".join(str(one.value) for one in [*page.markdown, *page.caption, *page.header])


def scripted():
    quote = "Acme Glass is our only source of glass, and losing it would stop our factory."
    return Brain(
        [
            ("check_claims", {"claims": [claim(), claim(OWN_CASH, [CASH_ROW])]}),
            ("explain_sign", {"code": "S1", "quote": FIRE}),
            (
                "save_dependencies",
                {
                    "links": [
                        {"name": "Acme Glass", "link": "supplier", "share": "", "quote": quote}
                    ]
                },
            ),
        ],
        *[[("finish", {"points": [{**POINT, "quotes": [FIRE]}]})]] * 4,
    )


def test_an_empty_page_says_what_to_do(folder):
    assert "Type a ticker" in open_page().info[0].value


def test_a_saved_report_is_shown(folder):
    judge = Judge(**CONTRADICTED)
    old = TEXT.replace(
        "Item 7.", "A storm may harm our only port, so that lamps come late.\nItem 7."
    )
    for _ in agent.investigate("LMP", store.open_db(folder), scripted(), judge, Sec(TEXT, old)):
        pass
    page = open_page()
    said = words(page)
    assert "Lamp Co" in said and "The company lost money" in said
    assert "Second look" in said and "year to 2024-12-31" in said
    assert "🔴 **2** contradicted" in said
    assert r"\$110 million" in said  # a bare $ would start a formula
    assert GROWTH not in said
    assert "a claim that does not fit" in said  # the agent never named these two
    assert "Quotes behind the summary (1)" in [box.label for box in page.expander]


def test_the_page_runs_an_investigation_and_shows_the_report(folder, monkeypatch):
    def run(ticker, limit):
        db = store.open_db(folder)
        yield from agent.investigate(ticker, db, scripted(), Judge(**SUPPORTED), Sec(), limit)

    monkeypatch.setattr(agent, "run", run)
    page = open_page()
    page.text_input[0].set_value("lmp")
    page.button[0].click().run()
    assert not page.exception
    assert page.status[0].state == "complete"
    assert "🟢 **2** supported" in words(page)


def test_a_problem_is_shown_and_does_not_crash_the_page(folder, monkeypatch):
    def run(ticker, limit):
        raise LumosError("The SEC has no company with the ticker NOPE.")
        yield

    monkeypatch.setattr(agent, "run", run)
    page = open_page()
    page.text_input[0].set_value("nope")
    page.button[0].click().run()
    assert not page.exception and "NOPE" in page.error[0].value


def test_what_happened_since_the_10k_is_shown(folder):
    brain = Brain(
        END, END, [("follow_up", {"findings": [follow("N1", CLOSED)]})], SINCE, WITH_EVENT
    )
    risk = (
        "A storm may harm our only port, so that lamps come late and our customers leave us. " * 3
    )
    new = TEXT.replace("Item 7.", f"{risk}\nItem 7.", 1)
    judge = Judge(**GONE, serious=0.9)
    sec = Sec(new, TEXT, newer=NEWER, events=[EVENT])
    for _ in agent.investigate("LMP", store.open_db(folder), brain, judge, sec):
        pass
    page = open_page()
    said = words(page)
    assert "10-Q for the 9 months to 2026-09-30" in said and "Revenue fell" in said
    assert "What has happened since 2025-12-31" in [one.value for one in page.subheader]
    labels = [box.label for box in page.expander]
    assert any(label.startswith("U2") and label.endswith("N1") for label in labels)
    assert "Resolved: 1" in said
    assert any("2026-10-05" in label for label in labels)  # the event
    assert "https://sec.test/q.htm" in said and "https://sec.test/e.htm" in said
    assert FELL not in said  # nobody explained the sign


def test_a_report_from_before_says_that_it_read_nothing_newer(folder):
    db = store.open_db(folder)
    for _ in agent.investigate("LMP", db, Brain(END, END), Judge(), Sec()):
        pass
    assert "No quarterly report had come out since" in words(open_page())
    with db:
        db.execute("UPDATE investigations SET newer = NULL")
    assert "Newer filings were not read" in words(open_page())
