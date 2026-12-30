from fakes import FILLER, TEXT, filing

from lumos.filing import Filing, changed, to_text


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
