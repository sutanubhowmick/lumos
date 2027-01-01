import pytest
from fakes import CONTRADICTED, FACTS, FILLER, TEXT, Brain, Judge, Sec, filing

from lumos import LumosError, agent, figures, jev, store

GROWTH = "Revenue rose 10% to $110 million because we sold more lamps than in any year before."
OWN_CASH = "We paid for our growth mainly with cash from our own operations during the whole year."
CASH_ROW = "Net cash used in operating activities (20) 15 12"
FIRE = "Our loss came from a fire that closed the factory for five months of the fiscal year."


def claim(quote=GROWTH, evidence=(), numbers=("revenue",)):
    return {
        "quote": quote,
        "statement": "A plain sentence.",
        "topic": "revenue",
        "figures": list(numbers),
        "evidence": list(evidence),
    }


@pytest.fixture
def make(tmp_path):
    def build(brain=None, **answers):
        db = store.open_db(tmp_path)
        company = Sec().company("LMP")
        numbers = figures.from_filing(FACTS, vars(filing()))
        number = store.start(db, company, filing())
        brain = brain or Brain()
        return agent.Annual(db, number, company, filing(), numbers, brain, Judge(**answers))

    return build


def test_a_checked_claim_is_saved_in_the_words_of_the_filing(make):
    case = make()
    (result,) = case.check_claims([claim(GROWTH.upper().replace(" ", "  "))])
    assert (result["code"], result["verdict"]) == ("C1", "supported")
    assert case.findings["C1"]["quote"] == GROWTH
    assert case.findings["C1"]["section"] == "Item 7"


@pytest.mark.parametrize(
    ("given", "why"),
    [
        (claim("Revenue rose 30% to $130 million because we sold more lamps."), "word for word"),
        (claim(evidence=["Net cash from operating activities 20 15 12"]), "word for word"),
        (claim(evidence=[GROWTH[:60]]), "evidence for itself"),
        (claim(numbers=()), "Give figures or evidence"),
    ],
)
def test_what_cannot_be_proven_is_refused(make, given, why):
    case = make()
    (result,) = case.check_claims([given])
    assert why in result["refused"] and not case.findings


def test_a_statement_that_changes_the_quote_is_refused(make):
    (result,) = make(same=0.2).check_claims([claim()])
    assert "does not say the same" in result["refused"]


def test_one_bad_claim_does_not_stop_the_others(make):
    results = make().check_claims([claim("Nothing like this is in the filing."), claim()])
    assert "refused" in results[0] and results[1]["code"] == "C1"


def test_a_contradiction_needs_two_tests(make):
    guilty = make(Brain(verdict="contradicted"), **CONTRADICTED)
    guilty.check_claims([claim(OWN_CASH, [CASH_ROW], ["operating_cash"])])
    assert guilty.findings["C1"]["verdict"] == "contradicted"
    cleared = make(Brain(verdict="unclear"), **CONTRADICTED)
    cleared.check_claims([claim(OWN_CASH, [CASH_ROW], ["operating_cash"])])
    assert cleared.findings["C1"]["verdict"] == "unclear"
    assert cleared.findings["C1"]["reason"]


def test_a_contradiction_cannot_be_undone_with_other_evidence(make):
    case = make(Brain(), **CONTRADICTED)
    case.check_claims([claim(OWN_CASH, [CASH_ROW])])
    case.judge.answers |= {"enough": 0.9, "agrees": 0.9, "conflicts": 0.1}
    (again,) = case.check_claims([claim(OWN_CASH[:60])])
    assert "C1" in again["refused"] and case.findings["C1"]["verdict"] == "contradicted"


def test_a_claim_without_data_can_be_checked_again(make):
    case = make(enough=0.1, agrees=0.1, conflicts=0.1)
    case.check_claims([claim()])
    case.judge.answers |= {"enough": 0.9, "agrees": 0.9}
    case.check_claims([claim()])
    assert list(case.findings) == ["C1"] and case.findings["C1"]["verdict"] == "supported"


def test_a_sign_is_only_explained_by_a_real_quote(make):
    case = make()
    code = case.save("S", "sign", {"title": "The company lost money", "text": "-$5 million."})
    assert "refused" in case.explain_sign("S9", FIRE)
    assert "refused" in case.explain_sign(code, "We lost money because of the weather in June.")
    assert case.explain_sign(code, FIRE) == {"saved": code}
    assert case.findings[code]["quote"] == FIRE
    case.explain_sign(code, "")
    assert case.findings[code]["explained"] is False


def test_dependencies_must_be_named_in_their_quote(make):
    case = make()
    quote = "Acme Glass is our only source of glass, and losing it would stop our factory."
    links = [
        {"name": "Acme Glass", "link": "supplier", "share": "", "quote": quote},
        {"name": "ACME GLASS", "link": "supplier", "share": "", "quote": quote},
        {"name": "Best Bulbs", "link": "supplier", "share": "", "quote": quote},
    ]
    first, twice, invented = case.save_dependencies(links)
    assert first["code"] == "D1"
    assert "already" in twice["refused"] and "not in the quote" in invented["refused"]
    wrong = {"name": "our factory", "link": "place", "share": "40% of glass", "quote": quote}
    long = {**wrong, "name": "our only source of glass, and losing it", "share": ""}
    (share,), (name,) = case.save_dependencies([wrong]), case.save_dependencies([long])
    assert "share" in share["refused"] and "too long" in name["refused"]


def test_a_text_flag_below_the_bar_is_marked_as_possible(tmp_path):
    _, _, report = run(tmp_path, Brain(END, END), yes=0.6)
    flags = [f["title"] for f in report["findings"] if f["kind"] == "passage"]
    assert flags and all(title.startswith("Possibly: ") for title in flags)


def test_finish_drops_points_that_the_findings_do_not_back(make):
    case = make()
    case.sent_back = True
    case.save("T", "passage", {"title": "Jobs were cut", "quote": "…"})
    good = {"text": "Jobs were cut.", "based_on": ["T1"], "quotes": []}
    bad = {"text": "The founder left.", "based_on": ["C7"], "quotes": []}
    assert "C7" in case.finish([good, bad])["refused"]
    assert case.finish([good]) == {"finished": True}
    assert [p["text"] for p in store.report(case.db, case.number)["points"]] == ["Jobs were cut."]


# ---- the whole investigation


POINT = {"text": "The company lost money.", "based_on": ["S1"], "quotes": []}
END = [("finish", {"points": [POINT]})]


def run(folder, brain, sec=None, limit=1.0, **answers):
    db = store.open_db(folder)
    events, problem = [], None
    try:
        for event in agent.investigate("LMP", db, brain, Judge(**answers), sec or Sec(), limit):
            events.append(event)
    except LumosError as error:
        problem = str(error)
    return events, problem, store.report(db, 1)


def test_an_investigation_from_start_to_end(tmp_path):
    news = "A former manager was charged with selling our designs, and we could face large fines, "
    news += "lose customers and suffer harm to our name in every country where we sell our lamps."
    changed = TEXT.replace("Item 7.", news + "\nItem 7.", 1)
    brain = Brain(
        [("read_section", {"section": "Item 7", "part": 1})],
        [("check_claims", {"claims": [claim()]}), ("explain_sign", {"code": "S1", "quote": FIRE})],
        END,  # sent back: too few claims
        END,
    )
    events, problem, report = run(tmp_path, brain, Sec(changed, TEXT))
    assert problem is None and events[-1] == ("done", 1)
    kinds = {f["code"]: f["kind"] for f in report["findings"]}
    assert (kinds["C1"], kinds["S1"], kinds["N1"]) == ("claim", "sign", "new")
    assert (report["status"], report["compared"]) == ("done", "2024-12-31")
    assert [p["text"] for p in report["points"]] == [POINT["text"]]
    assert FILLER[:40] in brain.seen[1]["content"][0]["content"]  # the agent did get the text


def test_an_answer_that_is_cut_off_does_not_end_the_investigation(tmp_path):
    _, problem, report = run(tmp_path, Brain("cut off", END, END))
    assert problem is None and report["status"] == "done"


def test_the_limit_stops_it_and_keeps_what_was_found(tmp_path):
    brain = Brain(END)
    brain.spent = 2.0
    _, problem, report = run(tmp_path, brain, limit=1.0)
    assert "$1.00" in problem and report["status"] == "stopped" and report["findings"]
    assert report["problem"] == problem


def test_a_first_filing_has_nothing_to_compare_with(tmp_path):
    _, problem, report = run(tmp_path, Brain(END, END), Sec(TEXT))
    assert problem is None and report["compared"] == ""


def test_every_tool_the_agent_is_offered_exists():
    offered = agent.tools(filing(), figures.from_filing(FACTS, vars(filing())))
    for tool in offered:
        assert callable(getattr(agent.Annual, tool["name"]))
        assert tool["strict"] and tool["input_schema"]["additionalProperties"] is False


def test_the_agent_is_told_to_finish_when_the_money_runs_low(tmp_path):
    brain = Brain([("search_filing", {"words": "lamp sales"})], END)
    brain.spent = 0.85
    _, problem, report = run(tmp_path, brain, limit=1.0)
    assert problem is None and report["points"]  # accepted although few claims were checked
    assert brain.seen[1]["content"][-1]["text"].endswith("Call finish now.")


def test_codes_are_taken_out_of_the_text_of_a_point(make):
    case = make()
    case.sent_back = True
    case.save("T", "passage", {"title": "Jobs were cut", "quote": "…"})
    text = "Jobs were cut (T1), and sales (up 3%) rose [C2, S1 and D10]."
    case.finish([{"text": text, "based_on": ["T1"], "quotes": []}])
    assert case.points[0]["text"] == "Jobs were cut, and sales (up 3%) rose."


def test_a_claim_checked_again_replaces_itself_even_next_to_a_flag(make):
    case = make()
    case.save("T", "passage", {"title": "Jobs were cut", "quote": GROWTH})
    first, again = case.check_claims([claim()]), case.check_claims([claim()])
    assert first[0]["code"] == again[0]["code"] == "C1"


def test_points_that_passed_are_kept_when_the_money_runs_out(tmp_path):
    good = {"text": "The company lost money.", "based_on": ["S1"], "quotes": []}
    bad = {"text": "The founder left.", "based_on": ["C7"], "quotes": []}
    brain = Brain(END, [("finish", {"points": [good, bad]})])
    reply = brain.reply

    def costly(*given):
        brain.spent += 0.5
        return reply(*given)

    brain.reply = costly
    _, problem, report = run(tmp_path, brain, limit=1.0)
    assert "limit" in problem and [p["text"] for p in report["points"]] == [good["text"]]


@pytest.mark.parametrize(
    "verdict, kept", [("unclear", False), ("no data", False), ("contradicted", True)]
)
def test_the_summary_only_doubts_the_company_after_a_failed_claim(make, verdict, kept):
    case = make(doubts=0.95)
    case.sent_back, case.tries = True, 2
    case.save("C", "claim", {"quote": GROWTH, "verdict": verdict})
    case.finish([{"text": "The revenue does not add up.", "based_on": ["C1"], "quotes": []}])
    assert bool(case.points) is kept


def test_a_point_can_rest_on_the_reported_numbers_alone(make):
    case = make()
    case.sent_back = True
    case.finish(
        [{"text": "Revenue rose from $100 million to $110 million.", "based_on": [], "quotes": []}]
    )
    material, question = case.judge.jobs[-2]
    assert case.points and question is jev.BACKED and "110" in str(material["reported_numbers"])


def test_a_point_can_bring_its_own_quote_but_no_invented_one(make):
    case = make()
    case.sent_back = True
    point = {"text": "A fire closed the factory.", "based_on": [], "quotes": [FIRE]}
    fake = {**point, "quotes": ["The founder sold all of the shares in the spring of that year."]}
    assert "not in the filing" in case.finish([fake])["refused"] and not case.points
    assert case.finish([point, point]) == {"finished": True}
    assert case.points[0]["based_on"] == case.points[1]["based_on"] == ["Q1"]
    assert case.findings["Q1"] == {"quote": FIRE, "section": "Item 8"}


def test_a_serious_finding_cannot_disappear_from_the_summary(make):
    case = make()
    case.sent_back = True
    case.save("T", "passage", {"title": "Weak controls", "quote": "…", "score": 0.99})
    case.save("T", "passage", {"title": "Possibly: jobs were cut", "quote": "…", "score": 0.6})
    points = [{"text": "Revenue rose.", "based_on": [], "quotes": []}]
    assert "T1" in case.finish(points)["refused"] and "T1" in case.finish(points)["refused"]
    assert case.finish(points) == {"finished": True}
    assert case.points[0] == {"text": "Look at these first: Weak controls", "based_on": ["T1"]}
