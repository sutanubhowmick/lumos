"""The company's reported numbers, the ratios made from them, and the warning signs in them.

No AI works here. Every number comes from the 10-K's own machine-readable data (XBRL), and every
warning sign is a fixed rule, so the same filing always gives the same result.
"""

from datetime import date

FLOW, STOCK = "flow", "stock"  # measured over a year, or on the last day of it

# name: (label, kind, the tags companies use for it, best first)
REPORTED = {
    "revenue": (
        "Revenue",
        FLOW,
        [
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "RevenuesNetOfInterestExpense",
            "SalesRevenueNet",
        ],
    ),
    "cost_of_revenue": (
        "Cost of revenue",
        FLOW,
        ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"],
    ),
    "gross_profit": ("Gross profit (revenue less cost of revenue)", FLOW, ["GrossProfit"]),
    "research": (
        "Research and development",
        FLOW,
        [
            "ResearchAndDevelopmentExpense",
            "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
        ],
    ),
    "selling_admin": (
        "Selling, general and administrative",
        FLOW,
        ["SellingGeneralAndAdministrativeExpense"],
    ),
    "operating_income": ("Operating income", FLOW, ["OperatingIncomeLoss"]),
    "interest_expense": (
        "Interest expense",
        FLOW,
        ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"],
    ),
    "income_tax": ("Income tax", FLOW, ["IncomeTaxExpenseBenefit"]),
    "net_income": (
        "Net income for the company's shareholders",
        FLOW,
        ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"],
    ),
    "net_income_all": (
        "Net income including the share of minority owners",
        FLOW,
        ["ProfitLoss"],
    ),
    "eps": (
        "Earnings per share, diluted",
        FLOW,
        ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],
    ),
    "shares": (
        "Average shares, diluted",
        FLOW,
        [
            "WeightedAverageNumberOfDilutedSharesOutstanding",
            "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
        ],
    ),
    "operating_cash": (
        "Cash from operations",
        FLOW,
        [
            "NetCashProvidedByUsedInOperatingActivities",
            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        ],
    ),
    "capital_spending": (
        "Capital spending",
        FLOW,
        ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    ),
    "buybacks": ("Share buybacks", FLOW, ["PaymentsForRepurchaseOfCommonStock"]),
    "dividends": (
        "Dividends paid",
        FLOW,
        ["PaymentsOfDividendsCommonStock", "PaymentsOfDividends"],
    ),
    "share_pay": ("Pay in shares", FLOW, ["ShareBasedCompensation"]),
    "goodwill_loss": ("Goodwill written off", FLOW, ["GoodwillImpairmentLoss"]),
    "cash": ("Cash", STOCK, ["CashAndCashEquivalentsAtCarryingValue"]),
    "receivables": (
        "Unpaid customer bills",
        STOCK,
        ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"],
    ),
    "inventory": ("Inventory", STOCK, ["InventoryNet"]),
    "current_assets": ("Current assets", STOCK, ["AssetsCurrent"]),
    "goodwill": ("Goodwill", STOCK, ["Goodwill"]),
    "assets": ("Total assets", STOCK, ["Assets"]),
    "current_liabilities": ("Current liabilities", STOCK, ["LiabilitiesCurrent"]),
    "long_term_debt": (
        "Long-term debt",
        STOCK,
        [
            "LongTermDebtNoncurrent",
            "LongTermDebtAndCapitalLeaseObligations",
            "LongTermDebt",
        ],
    ),
    "liabilities": ("Total liabilities", STOCK, ["Liabilities"]),
    "equity": (
        "Shareholders' equity",
        STOCK,
        [
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ],
    ),
}

# name: (label, unit, how it is made from the numbers of one year)
MADE = {
    "gross_margin": (
        "Gross margin",
        "%",
        lambda y: 100 * y["gross_profit"] / y["revenue"],
    ),
    "operating_margin": (
        "Operating margin",
        "%",
        lambda y: 100 * y["operating_income"] / y["revenue"],
    ),
    "net_margin": ("Net margin", "%", lambda y: 100 * y["net_income"] / y["revenue"]),
    "research_share": (
        "Research as a share of revenue",
        "%",
        lambda y: 100 * y["research"] / y["revenue"],
    ),
    "free_cash": (
        "Free cash flow by Lumos's formula (cash from operations less capital spending)",
        "USD",
        lambda y: y["operating_cash"] - y["capital_spending"],
    ),
    "days_to_collect": (
        "Days until customers pay",
        "days",
        lambda y: 365 * y["receivables"] / y["revenue"],
    ),
    "days_in_stock": (
        "Days that goods stay in stock",
        "days",
        lambda y: 365 * y["inventory"] / y["cost_of_revenue"],
    ),
    "current_ratio": (
        "Current assets for each dollar of current liabilities",
        "x",
        lambda y: y["current_assets"] / y["current_liabilities"],
    ),
}
LABELS = {name: about[0] for name, about in (REPORTED | MADE).items()}


class Numbers:
    """The years a 10-K reports: `years[name]` is a list of values, newest year first."""

    def __init__(self, ends, years, units):
        self.ends, self.years, self.units = ends, years, units

    def value(self, name, back=0):
        values = self.years.get(name) or []
        return values[back] if back < len(values) else None

    def growth(self, name, back=0):
        """Change in percent from the year before. It means nothing next to a loss."""
        now, then = self.value(name, back), self.value(name, back + 1)
        if now is None or not then or then < 0 or now < 0:
            return None
        return 100 * (now - then) / then

    def row(self, name):
        """One line of the table, for people and for the models."""
        values = self.years.get(name)
        if not values:
            return f"{LABELS[name]}: not reported"
        unit = self.units[name]
        said = [
            f"{end}: {show(value, unit)}"
            for end, value in zip(self.ends, values, strict=True)
            if value is not None
        ]
        line = f"{LABELS[name]}: " + "; ".join(said)
        if unit == "%" and None not in values[:2] and len(values) > 1:
            return line + f" (change in the last year: {values[0] - values[1]:+.1f} points)"
        changes = [self.growth(name, back) for back in range(len(values) - 1)]
        said = [
            f"{change:+.1f}% in the year to {end}"
            for change, end in zip(changes, self.ends, strict=False)
            if change is not None
        ]
        return line + (f" (change: {'; '.join(said)})" if said else "")

    def table(self):
        return "\n".join(self.row(name) for name in LABELS if name in self.years)


def show(value, unit):
    if unit == "%":
        return f"{value:.1f}%"
    if unit in ("x", "days"):
        return f"{value:.2f}" if unit == "x" else f"{value:.0f} days"
    if unit == "USD/shares":
        return f"${value:.2f}" if value >= 0 else f"-${-value:.2f}"
    sign, size = "-" if value < 0 else "", abs(value)
    money = "$" if unit == "USD" else ""
    tail = "" if unit == "USD" else f" {unit}"
    for step, word in ((1e9, "billion"), (1e6, "million")):
        if size >= step:
            return f"{sign}{money}{size / step:,.2f} {word}{tail}"
    return f"{sign}{money}{size:,.0f}{tail}"


def _entries(facts, tag, accession):
    """The numbers one filing gives for one tag, as (days, last day, value, unit)."""
    units = facts.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {})
    for unit, entries in units.items():
        for entry in entries:
            if entry["accn"] == accession:
                days = 0
                if "start" in entry:
                    days = (_day(entry["end"]) - _day(entry["start"])).days
                yield days, entry["end"], entry["val"], unit


def _day(text):
    return date.fromisoformat(text)


def _near(end, ends):
    """The fiscal year end that a date belongs to: some companies give it a few days off."""
    return next((e for e in ends if abs((_day(e) - _day(end)).days) <= 7), None)


def from_filing(facts, report, currency="USD"):
    """The yearly numbers exactly as one 10-K reports them."""
    accession = report["accession"]
    ends = {report["period"]}
    for name in ("net_income", "revenue", "assets"):
        _, kind, tags = REPORTED[name]
        for tag in tags:
            for days, end, _, _ in _entries(facts, tag, accession):
                yearly = 340 <= days <= 385 if kind == FLOW else True
                if yearly and end <= report["period"] and not _near(end, ends):
                    apart = (_day(report["period"]) - _day(end)).days / 365.25
                    if apart < 3.1 and abs(apart - round(apart)) < 0.04:
                        ends.add(end)
    ends = sorted(ends, reverse=True)[:3]
    years, units = {}, {}
    for name, (_, kind, tags) in REPORTED.items():
        best = {}
        for tag in tags:
            values = {}
            for days, end, value, unit in _entries(facts, tag, accession):
                year = _near(end, ends)
                fits = 340 <= days <= 385 if kind == FLOW else days == 0
                if year and fits and unit.split("/")[0] in (currency, "shares"):
                    values[year] = value
                    units.setdefault(name, unit)
            if len(values) > len(best) and ends[0] in values:
                best = values
        if best:
            years[name] = [best.get(end) for end in ends]
        else:
            units.pop(name, None)
    if years.get("net_income_all") == years.get("net_income"):
        years.pop("net_income_all", None)
    if "gross_profit" not in years and {"revenue", "cost_of_revenue"} <= years.keys():
        pairs = zip(years["revenue"], years["cost_of_revenue"], strict=True)
        years["gross_profit"] = [None if None in pair else pair[0] - pair[1] for pair in pairs]
        units["gross_profit"] = units["revenue"]
    for name, (_, unit, make) in MADE.items():
        values = []
        for back in range(len(ends)):
            year = {key: row[back] for key, row in years.items() if row[back] is not None}
            try:
                values.append(make(year))
            except (KeyError, ZeroDivisionError):
                values.append(None)
        if values[0] is not None:
            years[name], units[name] = values, unit
    return Numbers(ends, years, units)


def is_financial(sic):
    """Banks and insurers: cash flow and working capital mean something else for them."""
    return 6000 <= sic <= 6499


def warning_signs(now, before=None, sic=0):
    """Fixed rules that point at numbers worth a closer look. Returns (signs, rules not usable).

    `before` holds the numbers as last year's 10-K gave them, to find numbers changed since then.
    """
    signs, unusable = [], []
    v, g = now.value, now.growth

    def rule(title, needs, test, text):
        if any(need is None for need in needs):
            unusable.append(title)
        elif test():
            signs.append({"title": title, "text": text()})

    def said(name, back=0):
        return show(v(name, back), now.units[name])

    revenue_growth = g("revenue")
    rule(
        "Revenue fell",
        [revenue_growth],
        lambda: revenue_growth <= -3,
        lambda: (
            f"Revenue fell {-revenue_growth:.1f}%, from {said('revenue', 1)} to {said('revenue')}."
        ),
    )
    rule(
        "The company lost money",
        [v("net_income")],
        lambda: v("net_income") < 0,
        lambda: f"Net income was {said('net_income')}.",
    )
    rule(
        "Gross margin fell",
        [v("gross_margin"), v("gross_margin", 1)],
        lambda: v("gross_margin") <= v("gross_margin", 1) - 2,
        lambda: f"Gross margin went from {said('gross_margin', 1)} to {said('gross_margin')}.",
    )
    rule(
        "Operating margin fell",
        [v("operating_margin"), v("operating_margin", 1)],
        lambda: v("operating_margin") <= v("operating_margin", 1) - 3,
        lambda: (
            f"Operating margin went from {said('operating_margin', 1)} "
            f"to {said('operating_margin')}."
        ),
    )
    rule(
        "Many new shares",
        [g("shares")],
        lambda: g("shares") >= 5,
        lambda: (
            f"The average number of shares grew {g('shares'):.1f}%, "
            "so each share owns less of the company."
        ),
    )
    rule(
        "Goodwill is large next to equity",
        [v("goodwill"), v("equity")],
        lambda: v("equity") > 0 and v("goodwill") > 0.5 * v("equity"),
        lambda: (
            f"Goodwill of {said('goodwill')} is {100 * v('goodwill') / v('equity'):.0f}% of "
            "equity. Goodwill is what was paid for other companies beyond what they own."
        ),
    )
    rule(
        "Debts are larger than everything the company owns",
        [v("equity")],
        lambda: v("equity") < 0,
        lambda: f"Shareholders' equity is {said('equity')}.",
    )
    if v("goodwill_loss"):
        rule(
            "Goodwill was written off",
            [],
            lambda: v("goodwill_loss") > 0,
            lambda: (
                f"{said('goodwill_loss')} of goodwill was written off: an earlier purchase "
                "turned out to be worth less than was paid."
            ),
        )
    if not is_financial(sic):
        rule(
            "Profit did not turn into cash",
            [v("net_income"), v("operating_cash")],
            lambda: v("net_income") > 0 and v("operating_cash") < 0.8 * v("net_income"),
            lambda: (
                f"Net income was {said('net_income')}, but operations brought in only "
                f"{said('operating_cash')} of cash."
            ),
        )
        rule(
            "Spent more cash than it earned",
            [v("free_cash")],
            lambda: v("free_cash") < 0,
            lambda: f"Free cash flow was {said('free_cash')}.",
        )
        rule(
            "Customers' unpaid bills grew faster than revenue",
            [g("receivables"), revenue_growth],
            lambda: g("receivables") >= revenue_growth + 10,
            lambda: f"Unpaid bills grew {g('receivables'):.1f}% and revenue {revenue_growth:.1f}%.",
        )
        rule(
            "Inventory grew faster than revenue",
            [g("inventory"), revenue_growth],
            lambda: g("inventory") >= revenue_growth + 10 and v("inventory") > 0.01 * v("revenue"),
            lambda: f"Inventory grew {g('inventory'):.1f}% and revenue {revenue_growth:.1f}%.",
        )
        rule(
            "Short-term bills are larger than short-term assets",
            [v("current_ratio")],
            lambda: v("current_ratio") < 1,
            lambda: (
                f"There are ${v('current_ratio'):.2f} of current assets for each dollar "
                "due within a year."
            ),
        )
        rule(
            "Interest takes a large part of the profit",
            [v("operating_income"), v("interest_expense")],
            lambda: v("interest_expense") > 0 and v("operating_income") < 3 * v("interest_expense"),
            lambda: (
                f"Operating income was {said('operating_income')} and interest "
                f"{said('interest_expense')}."
            ),
        )
        rule(
            "Debt grew while cash from operations fell",
            [g("long_term_debt"), g("operating_cash")],
            lambda: g("long_term_debt") >= 15 and g("operating_cash") <= -5,
            lambda: (
                f"Long-term debt grew {g('long_term_debt'):.1f}% and cash from operations "
                f"fell {-g('operating_cash'):.1f}%."
            ),
        )
    if before is not None:
        signs += _rewritten(now, before)
    return signs, unusable


def _rewritten(now, before):
    """Numbers for last year that are no longer what last year's 10-K said."""
    signs = []
    for name in ("revenue", "operating_income", "net_income", "operating_cash", "assets", "equity"):
        new, old = now.value(name, 1), before.value(name)
        same_year = len(now.ends) > 1 and before.ends and _near(now.ends[1], before.ends[:1])
        if same_year and new is not None and old and abs(new - old) > 0.005 * abs(old):
            unit = now.units[name]
            signs.append(
                {
                    "title": f"{LABELS[name]} of an earlier year was changed",
                    "text": f"For the year to {now.ends[1]}, last year's 10-K said "
                    f"{show(old, unit)} and this one says {show(new, unit)}. This can be a "
                    "correction, or a new way to group the numbers. The notes should say why.",
                }
            )
    return signs
