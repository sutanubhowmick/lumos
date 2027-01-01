import pytest
from fakes import FACTS, facts, months, number

from lumos import figures

REPORT = {"accession": "A-1", "period": "2025-12-31"}


def titles(*tags, before=None, sic=3640):
    now = figures.from_filing(facts(*tags), REPORT)
    return [sign["title"] for sign in figures.warning_signs(now, before, sic)[0]]


def test_yearly_numbers_and_ratios():
    now = figures.from_filing(FACTS, REPORT)
    assert now.ends == ["2025-12-31", "2024-12-31", "2023-12-31"]
    assert now.years["revenue"] == [110e6, 100e6, 90e6]
    assert now.growth("revenue") == pytest.approx(10)
    assert now.value("net_margin", 1) == pytest.approx(4)


def test_only_numbers_of_this_filing_and_of_a_full_year_count():
    tag = number("Revenues", 110e6, 100e6)
    entries = tag["Revenues"]["units"]["USD"]
    entries.append(
        {"start": "2025-10-01", "end": "2025-12-31", "val": 30e6, "accn": "A-1"}  # a quarter
    )
    entries.append(
        {"start": "2025-01-01", "end": "2025-12-31", "val": 999e6, "accn": "B-2"}  # another filing
    )
    assert figures.from_filing(facts(tag), REPORT).years["revenue"] == [110e6, 100e6]


def test_the_tag_with_the_most_years_is_used():
    tags = (
        number("Revenues", 1e6),
        number("RevenueFromContractWithCustomerExcludingAssessedTax", 110e6, 100e6),
    )
    assert figures.from_filing(facts(*tags), REPORT).years["revenue"] == [110e6, 100e6]


def test_growth_from_or_to_a_loss_means_nothing():
    now = figures.from_filing(FACTS, REPORT)
    assert now.growth("net_income") is None
    assert "in the year to 2025-12-31" not in now.row("net_income")


def test_warning_signs():
    found = titles(
        number("Revenues", 80e6, 100e6),
        number("NetIncomeLoss", -5e6, 4e6),
        number("AccountsReceivableNetCurrent", 30e6, 20e6, start=False),
        number("StockholdersEquity", -1e6, 4e6, start=False),
    )
    assert found == [
        "Revenue fell",
        "The company lost money",
        "Debts are larger than everything the company owns",
        "Customers' unpaid bills grew faster than revenue",
    ]


def test_a_healthy_company_gets_no_signs():
    assert titles(number("Revenues", 110e6, 100e6), number("NetIncomeLoss", 11e6, 10e6)) == []


def test_cash_rules_do_not_apply_to_banks():
    tags = (
        number("NetIncomeLoss", 10e6, 9e6),
        number("NetCashProvidedByUsedInOperatingActivities", -50e6, 9e6),
    )
    assert titles(*tags, sic=3640) == ["Profit did not turn into cash"]
    assert titles(*tags, sic=6021) == []


def test_rules_without_numbers_are_named():
    now = figures.from_filing(facts(number("Revenues", 110e6, 100e6)), REPORT)
    assert "The company lost money" in figures.warning_signs(now)[1]


def test_an_earlier_year_that_was_changed_is_a_sign():
    earlier = {"Revenues": {"units": {"USD": []}}}
    entry = {"start": "2024-01-01", "end": "2024-12-31", "val": 104e6, "accn": "A-0"}
    earlier["Revenues"]["units"]["USD"].append(entry)
    before = figures.from_filing(facts(earlier), {"accession": "A-0", "period": "2024-12-31"})
    assert titles(number("Revenues", 110e6, 100e6), before=before) == [
        "Revenue of an earlier year was changed"
    ]


@pytest.mark.parametrize(
    ("value", "unit", "said"),
    [
        (-267e6, "USD", "-$267.00 million"),
        (52.853e9, "USD", "$52.85 billion"),
        (-0.06, "USD/shares", "-$0.06"),
        (4.5e9, "shares", "4.50 billion shares"),
        (12.34, "%", "12.3%"),
    ],
)
def test_show(value, unit, said):
    assert figures.show(value, unit) == said


# ---- a part of a year

QUARTER = {"accession": "Q-3", "period": "2026-09-30"}
YEAR = figures.from_filing(FACTS, REPORT)


def test_the_months_of_a_10q_stand_next_to_the_same_months_a_year_earlier():
    whole, last = figures.from_quarter(FACTS, QUARTER, YEAR)
    assert (whole.span, whole.ends) == ("9 months", ["2026-09-30", "2025-09-30"])
    assert whole.years["revenue"] == [60e6, 75e6] and last.years["revenue"] == [20e6, 26e6]
    assert whole.row("revenue") == (
        "Revenue: 9 months to 2026-09-30: $60.00 million; 9 months to 2025-09-30: $75.00 million "
        "(change: -20.0%)"
    )
    signs, _ = figures.warning_signs(whole)
    assert [sign["title"] for sign in signs] == ["Revenue fell"]
    assert whole.a_year_earlier().years["net_income"] == [-3e6]


def test_what_is_owned_is_compared_with_last_years_10q_and_not_with_the_year_end():
    def owned(accession, form, *values):
        return {
            "AccountsReceivableNetCurrent": {
                "units": {
                    "USD": [
                        {"end": end, "val": value, "accn": accession, "form": form}
                        for end, value in values
                    ]
                }
            }
        }

    now = owned("Q-3", "10-Q", ("2026-09-30", 9e6), ("2025-12-31", 5e6))
    then = owned("Q-0", "10-Q", ("2025-09-30", 8e6), ("2024-12-31", 4e6))
    whole, _ = figures.from_quarter(facts(months("Revenues", 60e6, 75e6), now, then), QUARTER, YEAR)
    assert whole.years["receivables"] == [9e6, 8e6]
    assert whole.value("days_to_collect") == pytest.approx(273 * 9 / 60)
    assert whole.row("receivables").startswith("Unpaid customer bills: 2026-09-30: $9.00 million")


@pytest.mark.parametrize(
    ("days", "said"), [(90, "3 months"), (181, "6 months"), (84, "12 weeks"), (252, "36 weeks")]
)
def test_companies_that_count_in_weeks_are_not_given_months(days, said):
    assert figures._length(days) == said


def test_a_10q_without_numbers_at_the_sec_still_has_a_length():
    whole, last = figures.from_quarter(facts(), QUARTER, YEAR)
    assert (whole.span, whole.years, last) == ("9 months", {}, None)


def test_a_part_of_the_costs_does_not_make_a_gross_profit():
    costs = [number("Revenues", 110e6), number("CostOfRevenue", 60e6)]
    assert figures.from_filing(facts(*costs), REPORT).value("gross_margin") == pytest.approx(
        45.45, abs=0.01
    )
    insurer = figures.from_filing(facts(*costs, number(figures.CLAIMS, 40e6)), REPORT)
    assert not {"cost_of_revenue", "gross_profit", "gross_margin"} & insurer.years.keys()
    now = facts(months("Revenues", 60e6, 75e6), months("CostOfRevenue", 5e6, 6e6))
    assert "gross_profit" not in figures.from_quarter(now, QUARTER, YEAR)[0].years
    with_costs = figures.from_filing(facts(*costs), REPORT)
    assert "gross_profit" in figures.from_quarter(now, QUARTER, with_costs)[0].years
