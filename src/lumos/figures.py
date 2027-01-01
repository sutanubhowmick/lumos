"""The company's reported numbers, the ratios made from them, and the warning signs in them.

No AI works here. Every number comes from the filing's own machine-readable data (XBRL), and every
warning sign is a fixed rule, so the same filing always gives the same result.
"""

from collections import Counter
from datetime import date, timedelta

FLOW, STOCK = "flow", "stock"  # measured over some months, or on the last day of them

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
            "RegulatedAndUnregulatedOperatingRevenue",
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

# name: (label, unit, how it is made from the numbers of one year, or of the `days` they cover)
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
        lambda y: y["days"] * y["receivables"] / y["revenue"],
    ),
    "days_in_stock": (
        "Days that goods stay in stock",
        "days",
        lambda y: y["days"] * y["inventory"] / y["cost_of_revenue"],
    ),
    "current_ratio": (
        "Current assets for each dollar of current liabilities",
        "x",
        lambda y: y["current_assets"] / y["current_liabilities"],
    ),
}
LABELS = {name: about[0] for name, about in (REPORTED | MADE).items()}
CLAIMS = "PolicyholderBenefitsAndClaimsIncurredNet"  # what an insurer pays for its customers
STOCKS = {name for name, about in REPORTED.items() if about[1] == STOCK} | {"current_ratio"}


class Numbers:
    """The years a 10-K reports: `years[name]` is a list of values, newest year first.

    The numbers of a 10-Q have the same form. There `span` says how long each "year" is, such as
    "9 months", and the one before is the same part of the year before.
    """

    def __init__(self, ends, years, units, span=""):
        self.ends, self.years, self.units, self.span = ends, years, units, span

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
        over = f"{self.span} to " if self.span and name not in STOCKS else ""
        said = [
            f"{over}{end}: {show(value, unit)}"
            for end, value in zip(self.ends, values, strict=True)
            if value is not None
        ]
        line = f"{LABELS[name]}: " + "; ".join(said)
        if unit == "%" and None not in values[:2] and len(values) > 1:
            when = "from a year earlier" if self.span else "in the last year"
            return line + f" (change {when}: {values[0] - values[1]:+.1f} points)"
        changes = [self.growth(name, back) for back in range(len(values) - 1)]
        if self.span:
            known = bool(changes) and changes[0] is not None
            return line + (f" (change: {changes[0]:+.1f}%)" if known else "")
        said = [
            f"{change:+.1f}% in the year to {end}"
            for change, end in zip(changes, self.ends, strict=False)
            if change is not None
        ]
        return line + (f" (change: {'; '.join(said)})" if said else "")

    def a_year_earlier(self):
        """The same without the newest column."""
        years = {n: values[1:] for n, values in self.years.items() if None not in values[1:2]}
        return Numbers(self.ends[1:], years, self.units, self.span)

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


def _entries(facts, tag, accession=None, form=None):
    """What one filing, or one kind of form, gives for a tag: (days, last day, value, unit)."""
    units = facts.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {})
    for unit, entries in units.items():
        for entry in entries:
            if entry["accn"] == accession or (form and entry.get("form") == form):
                days = 0
                if "start" in entry:
                    days = (_day(entry["end"]) - _day(entry["start"])).days
                yield days, entry["end"], entry["val"], unit


def _day(text):
    return date.fromisoformat(text)


def _near(end, ends, most=7):
    """The fiscal year end that a date belongs to: some companies give it a few days off."""
    return next((e for e in ends if abs((_day(e) - _day(end)).days) <= most), None)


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

    def entries(tag, kind):
        for days, end, value, unit in _entries(facts, tag, accession):
            fits = 340 <= days <= 385 if kind == FLOW else days == 0
            if fits and (year := _near(end, ends)):
                yield year, value, unit

    return _numbers(ends, entries, currency, 365)


def from_quarter(facts, quarter, year, currency="USD"):
    """The numbers of a 10-Q, each next to the one from a year before.

    `year` holds the numbers of the 10-K. If it has no cost of revenue, the one in the 10-Q is only
    a part of the costs, and a gross profit made with it would be far too high.

    Returns two sets: for all months since the fiscal year began, and for the last quarter alone.
    The second is None for a first quarter, where both would be the same.
    """
    passed = (_day(quarter["period"]) - _day(year.ends[0])).days
    part = "cost_of_revenue" not in year.years
    whole = _months(facts, quarter, passed - 10, passed + 10, currency, part)
    whole.span = whole.span or _length(passed)  # the SEC's data can lag behind the filing
    last = _months(facts, quarter, 75, 120, currency, part) if passed > 120 else None
    return whole, last if last and last.years else None


def _months(facts, quarter, least, most, currency, part):
    """The numbers of a 10-Q over all periods with this many days."""
    accession, year_before = quarter["accession"], _day(quarter["period"]) - timedelta(days=365)
    lengths, befores = Counter(), Counter()
    for _, kind, tags in REPORTED.values():
        for tag in tags if kind == FLOW else ():
            for days, end, _, _ in _entries(facts, tag, accession):
                if least <= days <= most and _near(end, [quarter["period"]]):
                    lengths[days + 1] += 1
                elif least <= days <= most and _near(end, [year_before.isoformat()], 10):
                    befores[end] += 1
    length = lengths.most_common(1)[0][0] if lengths else 0
    ends = [quarter["period"]] + [end for end, _ in befores.most_common(1)]

    def entries(tag, kind):
        for days, end, value, unit in _entries(facts, tag, accession):
            fits = least <= days <= most if kind == FLOW else days == 0
            if fits and (place := _near(end, ends)):
                yield place, value, unit
        if kind == STOCK:  # a 10-Q compares with the year end, so this is from last year's 10-Q
            for days, end, value, unit in _entries(facts, tag, form="10-Q"):
                if days == 0 and (place := _near(end, ends[1:])):
                    yield place, value, unit

    return _numbers(ends, entries, currency, length, _length(length) if length else "", part)


def _length(days):
    """How long a part of a year is: in months, or in weeks where the company counts those."""
    months = round(days / 30.44)
    return f"{months} months" if abs(days - 30.44 * months) <= 5 else f"{round(days / 7)} weeks"


def _numbers(ends, entries, currency, days, span="", part=False):
    """Picks the best tag for each number and works out the ratios.

    `entries(tag, kind)` gives (one of `ends`, value, unit) for what is reported under a tag.
    `part` says that the cost of revenue is not complete, so that nothing can be made with it.
    """
    years, units = {}, {}
    for name, (_, kind, tags) in REPORTED.items():
        best = {}
        for tag in tags:
            values = {}
            for end, value, unit in entries(tag, kind):
                if unit.split("/")[0] in (currency, "shares"):
                    values[end] = value
                    units.setdefault(name, unit)
            if len(values) > len(best) and ends[0] in values:
                best = values
        if best:
            years[name] = [best.get(end) for end in ends]
        else:
            units.pop(name, None)
    if years.get("net_income_all") == years.get("net_income"):
        years.pop("net_income_all", None)
    if part or any(end == ends[0] for end, *_ in entries(CLAIMS, FLOW)):
        years.pop("cost_of_revenue", None)  # an insurer that also sells things gives only theirs
        units.pop("cost_of_revenue", None)
    if "gross_profit" not in years and {"revenue", "cost_of_revenue"} <= years.keys():
        pairs = zip(years["revenue"], years["cost_of_revenue"], strict=True)
        years["gross_profit"] = [None if None in pair else pair[0] - pair[1] for pair in pairs]
        units["gross_profit"] = units["revenue"]
    for name, (_, unit, make) in MADE.items():
        values = []
        for back in range(len(ends)):
            year = {key: row[back] for key, row in years.items() if row[back] is not None}
            try:
                values.append(make(year | {"days": days}))
            except (KeyError, ZeroDivisionError):
                values.append(None)
        if values[0] is not None:
            years[name], units[name] = values, unit
    return Numbers(ends, years, units, span)


def is_financial(sic):
    """Banks and insurers: cash flow and working capital mean something else for them."""
    return 6000 <= sic <= 6499


def warning_signs(now, before=None, sic=0):
    """Fixed rules that point at numbers worth a closer look. Returns (signs, rules not usable).

    `before` holds the numbers as last year's 10-K gave them, to find numbers changed since then.
    """
    signs, unusable = [], []
    v, g = now.value, now.growth

    def rule(title, names, needs, test, text):
        if any(need is None for need in needs):
            unusable.append(title)
        elif test():
            signs.append({"title": title, "text": text(), "figures": names})

    def said(name, back=0):
        return show(v(name, back), now.units[name])

    revenue_growth = g("revenue")
    rule(
        "Revenue fell",
        ["revenue"],
        [revenue_growth],
        lambda: revenue_growth <= -3,
        lambda: (
            f"Revenue fell {-revenue_growth:.1f}%, from {said('revenue', 1)} to {said('revenue')}."
        ),
    )
    rule(
        "The company lost money",
        ["net_income"],
        [v("net_income")],
        lambda: v("net_income") < 0,
        lambda: f"Net income was {said('net_income')}.",
    )
    rule(
        "Gross margin fell",
        ["gross_margin"],
        [v("gross_margin"), v("gross_margin", 1)],
        lambda: v("gross_margin") <= v("gross_margin", 1) - 2,
        lambda: f"Gross margin went from {said('gross_margin', 1)} to {said('gross_margin')}.",
    )
    rule(
        "Operating margin fell",
        ["operating_margin"],
        [v("operating_margin"), v("operating_margin", 1)],
        lambda: v("operating_margin") <= v("operating_margin", 1) - 3,
        lambda: (
            f"Operating margin went from {said('operating_margin', 1)} "
            f"to {said('operating_margin')}."
        ),
    )
    rule(
        "Many new shares",
        ["shares"],
        [g("shares")],
        lambda: g("shares") >= 5,
        lambda: (
            f"The average number of shares grew {g('shares'):.1f}%, "
            "so each share owns less of the company."
        ),
    )
    rule(
        "Goodwill is large next to equity",
        ["goodwill", "equity"],
        [v("goodwill"), v("equity")],
        lambda: v("equity") > 0 and v("goodwill") > 0.5 * v("equity"),
        lambda: (
            f"Goodwill of {said('goodwill')} is {100 * v('goodwill') / v('equity'):.0f}% of "
            "equity. Goodwill is what was paid for other companies beyond what they own."
        ),
    )
    rule(
        "Debts are larger than everything the company owns",
        ["equity"],
        [v("equity")],
        lambda: v("equity") < 0,
        lambda: f"Shareholders' equity is {said('equity')}.",
    )
    if v("goodwill_loss"):
        rule(
            "Goodwill was written off",
            ["goodwill_loss"],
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
            ["net_income", "operating_cash"],
            [v("net_income"), v("operating_cash")],
            lambda: v("net_income") > 0 and v("operating_cash") < 0.8 * v("net_income"),
            lambda: (
                f"Net income was {said('net_income')}, but operations brought in only "
                f"{said('operating_cash')} of cash."
            ),
        )
        rule(
            "Spent more cash than it earned",
            ["free_cash"],
            [v("free_cash")],
            lambda: v("free_cash") < 0,
            lambda: f"Free cash flow was {said('free_cash')}.",
        )
        rule(
            "Customers' unpaid bills grew faster than revenue",
            ["receivables", "revenue"],
            [g("receivables"), revenue_growth],
            lambda: g("receivables") >= revenue_growth + 10,
            lambda: f"Unpaid bills grew {g('receivables'):.1f}% and revenue {revenue_growth:.1f}%.",
        )
        rule(
            "Inventory grew faster than revenue",
            ["inventory", "revenue"],
            [g("inventory"), revenue_growth],
            lambda: g("inventory") >= revenue_growth + 10 and v("inventory") > 0.01 * v("revenue"),
            lambda: f"Inventory grew {g('inventory'):.1f}% and revenue {revenue_growth:.1f}%.",
        )
        rule(
            "Short-term bills are larger than short-term assets",
            ["current_ratio"],
            [v("current_ratio")],
            lambda: v("current_ratio") < 1,
            lambda: (
                f"There are ${v('current_ratio'):.2f} of current assets for each dollar "
                "due within a year."
            ),
        )
        rule(
            "Interest takes a large part of the profit",
            ["operating_income", "interest_expense"],
            [v("operating_income"), v("interest_expense")],
            lambda: v("interest_expense") > 0 and v("operating_income") < 3 * v("interest_expense"),
            lambda: (
                f"Operating income was {said('operating_income')} and interest "
                f"{said('interest_expense')}."
            ),
        )
        rule(
            "Debt grew while cash from operations fell",
            ["long_term_debt", "operating_cash"],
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
                    "figures": [],  # it is about the past, so newer numbers say nothing about it
                }
            )
    return signs
