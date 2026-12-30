"""Stand-ins for the SEC, Jev and Claude, so that the tests need no keys and no network."""

from types import SimpleNamespace

from lumos.filing import Filing

FILLER = "The company may suffer harm if any of these risks becomes real in some coming year. " * 80
TEXT = f"""Item 1. Business
We sell lamps. Acme Glass is our only source of glass, and losing it would stop our factory.
Item 1A. Risk Factors
{FILLER}
Item 7. Management's Discussion and Analysis
Revenue rose 10% to $110 million because we sold more lamps than in any year before.
We paid for our growth mainly with cash from our own operations during the whole year.
The lamp segment had sales of $80 million, up from $70 million in the year before it.
{FILLER}
Item 8. Financial Statements
Net cash used in operating activities (20) 15 12
Lamp segment sales 80 70 65
In May we received a subpoena from the Department of Justice about the prices of our lamps.
Our loss came from a fire that closed the factory for five months of the fiscal year."""

YES = {"same": 0.99, "explains": 0.99, "backed": 0.99, "depends": 0.99, "yes": 0.01, "doubts": 0.01}
SUPPORTED = {"enough": 0.9, "agrees": 0.9, "conflicts": 0.1}
CONTRADICTED = {"enough": 0.9, "agrees": 0.1, "conflicts": 0.95}


def filing(text=TEXT, period="2025-12-31"):
    return Filing(
        text, url="https://sec.test/a.htm", accession="A-1", period=period, filed="2026-02-01"
    )


def number(tag, *values, start=True, unit="USD", accession="A-1"):
    """A tag as the SEC gives it: one value for each year from 2025 back."""
    entries = []
    for back, value in enumerate(values):
        entry = {"end": f"{2025 - back}-12-31", "val": value, "accn": accession}
        if start:
            entry["start"] = f"{2025 - back}-01-01"
        entries.append(entry)
    return {tag: {"units": {unit: entries}}}


def facts(*tags):
    joined = {}
    for tag in tags:
        joined |= tag
    return {"facts": {"us-gaap": joined}}


FACTS = facts(
    number("Revenues", 110e6, 100e6, 90e6),
    number("NetIncomeLoss", -5e6, 4e6, 3e6),
    number("NetCashProvidedByUsedInOperatingActivities", -20e6, 15e6, 12e6),
    number("Assets", 200e6, 190e6, 180e6, start=False),
)


class Judge:
    """Answers every question with yes, or with what a test puts into `answers`."""

    def __init__(self, **answers):
        self.answers = YES | SUPPORTED | {"new": 0.9, "specific": 0.9} | answers
        self.jobs, self.spent, self.asked = [], 0.0, 0

    def ask(self, jobs):
        self.jobs += jobs
        self.asked += len(jobs)
        return [{name: self.answers[name] for name in questions} for _, questions in jobs]


class Brain:
    """Plays back a list of turns: each one is a list of (tool, input)."""

    def __init__(self, *turns, verdict="contradicted"):
        self.turns, self.verdict = list(turns), verdict
        self.spent, self.looks, self.seen = 0.0, 0, []

    def reply(self, system, tools, messages):
        self.seen.append(messages[-1])
        turn = self.turns.pop(0)
        if turn == "cut off":
            return SimpleNamespace(stop_reason="max_tokens", content=[])
        blocks = [SimpleNamespace(type="thinking", thinking="Let me see.")]
        for i, (name, given) in enumerate(turn):
            blocks.append(SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=given))
        return SimpleNamespace(stop_reason="tool_use", content=blocks)

    def second_look(self, claim, filing, company_totals, passages):
        self.looks += 1
        return {"verdict": self.verdict, "reason": "Because of the numbers."}


class Sec:
    def __init__(self, new=TEXT, old=None):
        self.texts = {"2025-12-31": new} | ({"2024-12-31": old} if old else {})

    def company(self, ticker):
        return {"ticker": ticker, "cik": 1, "name": "Lamp Co", "sic": 3640, "industry": "LAMPS"}

    def annual_reports(self, company):
        return [{"period": period} for period in self.texts]

    def read(self, company, report):
        return filing(self.texts[report["period"]], report["period"])

    def facts(self, company):
        return FACTS
