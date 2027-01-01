from fakes import FILLER, TEXT, filing, newer

from lumos.filing import Filing, changed, event_items, gist, to_text


def test_html_becomes_one_line_for_each_paragraph_and_table_row():
    page = (
        "<head><style>p {color: red}</style></head><p>AT&amp;T&#160;grew <b>fast</b>er</p>"
        "<table><tr><td>Revenue</td><td>$</td><td>(5</td><td>)</td></tr></table><p>End</p>"
    )
    assert to_text(page).split("\n") == ["AT&T grew faster", "Revenue $(5)", "End"]


def test_a_section_is_joined_when_its_header_repeats_on_every_page():
    pages = "".join(f"Item 1A\nPage {i}. {FILLER}\n" for i in range(3))
    text = filing(pages + "Item 7\n" + FILLER).sections["Item 1A"]
    assert all(f"Page {i}." in text for i in range(3))


def test_a_filing_without_the_usual_headers_can_be_read_whole():
    one = filing("A report without any headers. " + FILLER * 8)
    assert list(one.sections) == ["Whole filing"]
    assert one.read("Whole filing", 1)["part"] == "1 of 2"
    assert one.read("Whole filing", 99)["part"] == "2 of 2"


def test_a_sentence_that_mentions_an_item_is_not_a_header():
    assert "Item 7" not in filing("Item 7 of this report explains the change in sales.").sections


def test_find_ignores_spaces_and_kinds_of_quotes_but_no_words():
    one = Filing("Before. The board’s plan - “Lamp 2030” - cost $1.5 million (net). After.")
    start, end = one.find('the board\'s plan — "Lamp 2030" — cost $1.5 million (net)')
    assert one.text[start:end] == "The board’s plan - “Lamp 2030” - cost $1.5 million (net)."
    assert one.find("the board's plan cost $1.5 million (net)") is None
    assert one.find("“Lamp 2030” - cost $15 million (net)") is None  # 1.5 is not 15
    assert one.find("Lamp 2030") is None  # too short to prove anything


def test_find_stays_in_place_after_letters_that_grow_in_lower_case():
    one = Filing("İİİ first. Sales of lamps rose in every region.")
    start, end = one.find("Sales of lamps rose in every region")
    assert one.text[start:end] == "Sales of lamps rose in every region."


def test_search_and_section_names():
    first = filing().search("lamp segment sales")[0]
    assert first["section"] in ("Item 7", "Item 8")
    assert "amp segment" in first["text"]  # and not only the long paragraph next to it
    assert filing().search("zebra crossing") == []


def test_an_added_exhibit_is_a_section_of_its_own():
    one = filing()
    one.add("Exhibit 13", "Sales of lamps doubled in the year. " + FILLER)
    place = one.find("Sales of lamps doubled in the year")
    assert one.section_at(place[0]) == "Exhibit 13" and "Exhibit 13" in one.sections


def test_changed_finds_new_paragraphs_and_not_reworded_or_moved_ones():
    old = [
        "Our factory in Ohio may flood when the river rises, which could stop production.",
        "Changes in tax rules may lower our profit in the countries where we sell our lamps.",
    ]
    new = [
        "Changes in tax rules may lower our profit in the countries where we sell our lamps.",
        "Our factory in Ohio may flood when the river rises, which could halt production.",
        "A former manager was charged with selling our designs and we could face large fines.",
    ]
    found = changed(new, old)
    assert [one["text"] for one in found] == [new[2]]
    assert set(found[0]["closest"]) == set(old)


def test_risks_come_from_the_risk_section():
    text = TEXT.replace("Item 8.", "This may harm us in a way that is not a risk factor.\nItem 8.")
    assert all("not a risk factor" not in risk for risk in filing(text).risks())


def test_a_quote_is_put_back_into_its_whole_sentence():
    one = Filing("We sell in the U.S. and Asia. Although sales rose, costs rose more. We go on.")
    start, end = one.sentence(*one.find("sales rose, costs rose"))
    assert one.text[start:end].strip() == "Although sales rose, costs rose more."
    start, end = one.sentence(*one.find("sell in the U.S. and Asia"))
    assert one.text[start:end].strip() == "We sell in the U.S. and Asia."


def test_passages_leave_out_table_rows_and_bring_the_text_before():
    lead = "An attack on our systems could have these results, among others:"
    danger = "a demand to pay a ransom to somebody who got into the systems of the company"
    row = "Restructuring and other write-downs of assets, in millions of dollars (51) 74 84"
    one = Filing("\n".join([lead, danger, row]))
    (found,) = one.passages("ransom|write-downs")
    assert found["text"] == danger and lead in found["before"]


def test_a_long_paragraph_gives_every_match_in_whole_sentences():
    calm = "Our lawyers follow the rules of each country in which we sell our lamps. " * 20
    general = "Like every company we may face an investigation one day. "
    real = "In May the Department of Justice opened an investigation of our prices."
    first, second = Filing(general + calm + real).passages("investigat")
    assert first["text"].startswith("Like every") and first["text"].endswith("our lamps.")
    assert second["text"].startswith("Our lawyers") and second["text"].endswith(real)


# ---- what came after the 10-K

LONG = "Sales of lamps went up and costs went down in the whole of this period. " * 90


def test_both_parts_of_a_10q_are_told_apart():
    text = newer(
        f"Item 6. Exhibits 51\nWords we use often\nItem 1. Financial Statements\nA table\n"
        f"Item 2. Management's Discussion\n{LONG}\nItem 1. Legal Proceedings\nA case\n"
        "Item 2. Unregistered Sales of Equity Securities\nNone at all"
    )
    sections = text.sections
    assert "A table" in sections["Part I, Item 1"] and "A case" in sections["Part II, Item 1"]
    assert "None at all" in sections["Part II, Item 2"]
    assert "Words we use" in sections["Opening pages"] and "Whole filing" not in sections


def test_page_headers_without_a_title_belong_to_the_part_named_above():
    text = newer(f"PART I\nItem 2\nOur results\n{LONG}\nPART II\nItem 1A\nOur dangers")
    assert "Our results" in text.sections["Part I, Item 2"]
    assert "Our dangers" in text.sections["Part II, Item 1A"]


def test_a_10q_without_headers_is_read_as_a_whole():
    assert list(newer(LONG).sections) == ["Whole filing"]


def test_an_event_report_loses_its_cover_exhibits_and_signature():
    body = "On May 4, 2026, the finance chief resigned. He had been with us since the year 2011."
    eight = {
        "form": "8-K",
        "filed": "2026-05-05",
        "items": "5.02,9.01",
        "url": "https://sec.test/e",
    }
    page = f"FORM 8-K\nItem 5.02. Departure of Directors\n{body}\nItem 9.01\nList\nSIGNATURE\nX"
    text = newer()
    name, items = text.add_event(page, eight)
    assert (name, items) == ("8-K of 2026-05-05", {"5.02": body})
    assert text.add_event(page, eight)[0] == "8-K of 2026-05-05 (2)"
    start, _ = text.find("the finance chief resigned")
    assert text.source(start) == {"section": name, "url": "https://sec.test/e"}
    assert gist(body, 50) == "On May 4, 2026, the finance chief resigned."


def test_event_reports_in_other_forms():
    on_one_line = "We bought the lamp maker Glow for $40 million. " * 8
    event = {"form": "8-K", "items": "8.01,9.01"}
    assert event_items(f"Item 2.01. {on_one_line}", event)["2.01"].startswith("We bought")
    bare = "the Exchange Act.\npursuant to Section 13(a) of the Act.\nRates\nThey rose by 4%."
    assert event_items(bare, event) == {"8.01": "Rates\nThey rose by 4%."}
    notice = "Cover\nPART III — NARRATIVE\nWe need more time.\nPART IV — OTHER\nA name"
    assert event_items(notice, {"form": "NT 10-K"}) == {"late": "We need more time."}


def test_sentences_of_another_text_are_sorted_into_old_and_new():
    old = "Revenue is what we get for lamps, shades and repairs of both."
    text = filing(f"{TEXT}\n{old}")
    new = "In May 2026 we stopped making shades in Ohio."
    assert text.not_in(f"{old} {new}") == ([old], [new])
    assert text.not_in(f"(6) {old}") == ([old], [])  # a loose number is not news


def test_a_warning_with_a_word_changed_is_not_new():
    old = (
        "Attacks by foreign states against us, our customers and our suppliers have and may "
        "continue to intensify in times of conflict."
    )
    text = filing(f"{TEXT}\n{old}")
    reworded = old.replace("have and may", "have increased and may")
    assert text.not_in(reworded) == ([reworded], [])
    for news in (
        old.replace("have and may", "have and may not"),
        old.replace("our suppliers have", "our 3 suppliers have"),
        old.replace("in times of", "and were worse in times of"),
        old.replace("may continue to", "did"),  # no warning any more
        "Attacks by foreign states may harm our customers.",
    ):
        assert text.not_in(news) == ([], [news])
