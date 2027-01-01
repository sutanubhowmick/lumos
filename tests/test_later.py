import pytest
from fakes import EVENT, FACTS, NEWER, TEXT, Brain, Judge, Sec, filing, newer
from test_agent import END, FIRE, GROWTH, claim

from lumos import LumosError, agent, figures, jev, later, store

CLOSED = "In August the Department of Justice closed its investigation of our prices."
FELL = (
    "Revenue fell 20% to $60 million in the nine months because the factory stood still in summer."
)
NEWS = {"worse": 0.1, "over": 0.1, "still": 0.9}
GONE = {"worse": 0.1, "over": 0.95, "still": 0.1}
WORSE = {"worse": 0.95, "over": 0.1, "still": 0.2}

YEAR = figures.from_filing(FACTS, vars(filing()))


def follow(code, *quotes, numbers=()):
    return {"code": code, "quotes": list(quotes), "figures": list(numbers)}


@pytest.fixture
def make(tmp_path):
    def build(**answers):
        db = store.open_db(tmp_path)
        company = Sec().company("LMP")
        report = filing()
        year = agent.Annual(
            db,
            store.start(db, company, report),
            company,
            report,
            figures.from_filing(FACTS, vars(report)),
            Brain(),
            Judge(**(NEWS | answers)),
        )
        year.save(
            "T", "passage", {"title": "An authority is investigating", "quote": "A subpoena."}
        )
        year.save(
            "C", "claim", {"statement": "Revenue rose.", "quote": GROWTH, "verdict": "unclear"}
        )
        year.save("S", "sign", {"title": "The company lost money", "text": "…", "figures": []})
        text = newer()
        whole, last = figures.from_quarter(FACTS, vars(text), year.numbers)
        return later.Later(year, text, whole, last)

    return build


def test_news_is_saved_in_the_words_of_the_newer_filing(make):
    case = make(**GONE)
    (result,) = case.follow_up([follow("T1", CLOSED.upper())])
    assert (result["code"], result["verdict"]) == ("U1", "resolved")
    saved = case.findings["U1"]
    assert saved["of"] == "T1" and saved["quotes"][0]["quote"] == CLOSED
    assert saved["quotes"][0]["section"] == "Part II, Item 1"
    assert saved["quotes"][0]["url"] == "https://sec.test/q.htm"


def test_numbers_alone_can_be_news(make):
    case = make(**WORSE)
    (result,) = case.follow_up([follow("C1", numbers=["revenue"])])
    assert result["verdict"] == "got worse"
    assert "9 months to 2026-09-30: $60.00 million" in case.findings["U1"]["figures"][0]
    material, questions = case.judge.jobs[-1]
    assert questions is jev.FOLLOWS and "2025-12-31: $110.00 million" in material["numbers_then"]


@pytest.mark.parametrize(
    ("given", "why"),
    [
        (follow("T1", "In August the authority dropped everything and apologized to us."), "word"),
        (follow("T1", FIRE), "word"),  # this one stands in the 10-K, which is not news
        (follow("S1", CLOSED), "fixed rules"),
        (follow("C9", CLOSED), "no finding C9"),
    ],
)
def test_what_is_not_news_is_refused(make, given, why):
    case = make()
    (result,) = case.follow_up([given])
    assert why in result["refused"] and "U1" not in case.findings


def test_what_the_10k_said_already_is_not_news(make):
    """A quarterly report repeats old cases. That does not make them worse."""
    case = make(**WORSE)
    old = "The factory in Ohio burned down in May 2025, and the insurance has not paid yet."
    case.year.filing.text += f"\n{old}"
    case.filing.text += f"\n{old}"
    for text in (case.year.filing, case.filing):
        text.__dict__.pop("_index", None)
    (result,) = case.follow_up([follow("T1", old)])
    assert result["verdict"] == "still true"
    assert case.findings["U1"]["text"] == later.REPEATED
    case.fixed.add("T1")
    case.follow_up([follow("T1", old, CLOSED)])  # one old sentence and one new one
    material, _ = case.judge.jobs[-1]
    assert material["newer_text"] == [CLOSED] and material["finding"].endswith(old)


def test_half_of_a_repeated_warning_is_not_news_either(make):
    """A piece of a sentence can hide that the 10-K has the same one."""
    case = make(**WORSE)
    old = "Attacks on our lamps have and may continue to grow in times of war and of elections."
    case.year.filing.text += f"\n{old}"
    case.filing.text += f"\n{old.replace('have and', 'have increased and')}"
    for text in (case.year.filing, case.filing):
        text.__dict__.pop("_index", None)
    half = "Attacks on our lamps have increased and may continue to grow"
    (result,) = case.follow_up([follow("T1", half)])
    assert result["verdict"] == "still true"
    assert case.findings["U1"]["quotes"][0]["quote"] == half


def test_a_point_that_only_says_that_there_is_no_news_is_refused(make):
    case = make()
    case.sent_back = True
    case.follow_up([follow("T1")])
    points = [{"text": "Nothing new on the case.", "based_on": ["T1"], "quotes": []}]
    assert "no news. Leave it out" in case.finish(points)["refused"]
    points[0]["quotes"] = [FELL]
    assert case.finish(points)["finished"]


def test_news_about_something_else_is_refused(make):
    (result,) = make(same=0.3).follow_up([follow("T1", FELL)])
    assert "not about the same matter" in result["refused"]


def test_silence_is_no_news_and_can_be_replaced_but_a_result_stays(make):
    case = make(**WORSE)
    assert case.follow_up([follow("T1")])[0]["verdict"] == "no news"
    assert case.follow_up([follow("T1", CLOSED)])[0] == {
        "code": "U1",
        "of": "T1",
        "verdict": "got worse",
    }
    case.judge.answers |= GONE
    assert "It stays" in case.follow_up([follow("T1", CLOSED)])[0]["refused"]
    assert case.findings["U1"]["verdict"] == "got worse"


def test_a_point_that_names_a_finding_rests_on_its_news_too(make):
    case = make(**GONE)
    case.sent_back = True
    case.follow_up([follow("T1", CLOSED)])
    case.finish([{"text": "The investigation was closed.", "based_on": ["T1"], "quotes": []}])
    assert case.points[0]["based_on"] == ["T1", "U1"]
    material = next(m for m, q in case.judge.jobs if q is jev.BACKED)
    assert CLOSED in str(material["saved"]) and "SINCE THEN" in material["reported_numbers"]
    assert store.report(case.db, case.number)["points"][0]["since"] == 1


def test_a_point_may_name_a_reported_number_as_its_source(make):
    case = make()
    case.sent_back = True
    names = ["figures:revenue", "net_income", "C1"]
    assert case.finish([{"text": "Revenue fell.", "based_on": names, "quotes": []}])["finished"]
    assert case.points[0]["based_on"] == ["C1"]


def test_it_cannot_finish_before_the_problems_are_followed_up(make):
    case = make()
    assert "T1" in case.finish([])["refused"]
    case.follow_up([follow("T1", CLOSED), follow("C1", FELL)])
    assert case.undone() == ""


def test_a_problem_that_got_worse_cannot_be_left_out(make):
    case = make(**WORSE)
    case.sent_back = True
    case.follow_up([follow("T1", CLOSED), follow("C1", FELL)])
    for _ in range(3):
        case.finish([{"text": "Revenue fell.", "based_on": ["C1"], "quotes": []}])
    assert case.points[0]["based_on"] == ["U1"]
    assert (
        case.points[0]["text"]
        == "Look at these first: An authority is investigating (this got worse)"
    )


# ---- the whole investigation


def run(folder, brain, sec, **answers):
    db = store.open_db(folder)
    steps, problem = [], None
    try:
        for step in agent.investigate("LMP", db, brain, Judge(**(NEWS | answers)), sec):
            steps.append(step)
    except LumosError as error:
        problem = str(error)
    return steps, problem, store.report(db, 1)


SINCE = [("finish", {"points": [{"text": "Revenue fell.", "based_on": ["L1"], "quotes": []}]})]
WITH_EVENT = [
    ("finish", {"points": [{"text": "Revenue fell.", "based_on": ["L1", "E1"], "quotes": []}]})
]


def test_an_investigation_with_newer_filings(tmp_path):
    brain = Brain(
        END,
        END,  # the annual report is done
        [("explain_sign", {"code": "L1", "quote": FELL}), ("search_filing", {"words": "factory"})],
        SINCE,  # leaves out the serious event
        WITH_EVENT,
    )
    _, problem, report = run(tmp_path, brain, Sec(newer=NEWER, events=[EVENT]), serious=0.9)
    assert "no point names: E1" in str(brain.seen[-1])
    assert problem is None and report["status"] == "done"
    assert (report["newer"], report["newer_span"]) == ("2026-09-30", "9 months")
    found = {f["code"]: f for f in report["findings"]}
    assert found["S1"]["title"] == "The company lost money"
    assert (found["U1"]["of"], found["U1"]["verdict"]) == ("S1", "not seen again")
    assert found["L1"]["title"] == "Revenue fell" and found["L1"]["explained"]
    event = found["E1"]
    assert event["serious"] and event["url"] == "https://sec.test/e.htm"
    assert event["quote"].startswith("On October 5, 2026, our chief executive Ann Light")
    assert [p["since"] for p in report["points"]] == [0, 1]
    assert {row["span"] for row in report["figures"]} == {"", "9 months", "3 months"}


def test_a_known_problem_in_the_newer_text_is_followed_up_without_the_agent(tmp_path):
    subpoena = "We received another subpoena from the Department of Justice about our lamp prices."
    _, _, report = run(
        tmp_path, Brain(*[END] * 4, SINCE, SINCE), Sec(newer=f"{NEWER}\n{subpoena}"), yes=0.9
    )
    updates = {f["of"]: f for f in report["findings"] if f["kind"] == "update"}
    flags = {f["code"]: f["title"] for f in report["findings"] if f["kind"] == "passage"}
    code = next(c for c, title in flags.items() if "investigating" in title)
    assert updates[code]["verdict"] == "still true" and updates[code]["quotes"]


def test_a_doubtful_problem_that_the_10k_mostly_told_is_not_new(make):
    case = make()
    old = "The factory in Ohio burned down in May 2025. The insurance has not paid anything yet."
    case.year.filing.text += f"\n{old}"
    told = {"quote": f"{old} We asked them again in June."}
    assert not later._is_new(case, told | {"score": 0.55})
    assert later._is_new(case, told | {"score": 0.95})
    assert not later._is_new(case, {"quote": old, "score": 0.95})


def test_nothing_newer_ends_after_the_annual_report(tmp_path):
    steps, problem, report = run(tmp_path, Brain(END, END), Sec())
    assert problem is None and report["newer"] == ""
    assert any("No quarterly report" in said for _, said in steps)


def test_routine_events_alone_do_not_start_the_agent_again(tmp_path):
    _, problem, report = run(tmp_path, Brain(END, END), Sec(events=[EVENT]), serious=0.1)
    assert problem is None
    assert [f["serious"] for f in report["findings"] if f["kind"] == "event"] == [False]


def test_a_sign_that_was_there_a_year_earlier_too_says_so(tmp_path, monkeypatch):
    facts = {"facts": {"us-gaap": dict(FACTS["facts"]["us-gaap"])}}
    entries = [
        {"start": f"{y}-01-01", "end": f"{y}-09-30", "val": -1e6, "accn": "Q-3"}
        for y in (2026, 2025)
    ]
    cash = facts["facts"]["us-gaap"]["NetCashProvidedByUsedInOperatingActivities"]["units"]["USD"]
    facts["facts"]["us-gaap"]["NetCashProvidedByUsedInOperatingActivities"] = {
        "units": {"USD": cash + entries}
    }
    monkeypatch.setattr(Sec, "facts", lambda self, company: facts)
    _, _, report = run(tmp_path, Brain(END, END, SINCE, SINCE), Sec(newer=NEWER))
    signs = {f["title"]: f["text"] for f in report["findings"] if f["kind"] == "later_sign"}
    assert "a year earlier" not in signs["Revenue fell"]
    assert "a year earlier" not in signs["Profit did not turn into cash"]  # it was a loss then


def test_every_tool_of_this_stage_exists():
    text = newer()
    for numbers in (
        figures.from_quarter(FACTS, vars(text), YEAR)[0],
        figures.Numbers([], {}, {}),
    ):
        for tool in later.tools(text, numbers):
            assert callable(getattr(later.Later, tool["name"]))
            assert tool["strict"] and [] not in [
                p.get("enum") for p in tool["input_schema"]["properties"].values()
            ]


def test_claims_about_the_10k_stay_separate_from_the_news(tmp_path):
    brain = Brain([("check_claims", {"claims": [claim()]})], END, END, SINCE, SINCE)
    _, _, report = run(tmp_path, brain, Sec(TEXT, newer=NEWER))
    assert [f["section"] for f in report["findings"] if f["kind"] == "claim"] == ["Item 7"]
