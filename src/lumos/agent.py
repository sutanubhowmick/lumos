"""The investigation: fixed checks first, then an agent that follows up what they found.

First the annual report: the agent tests what the company says against the filing itself. When Jev
calls a claim contradicted, Claude tries once more, in conversations of their own, to find an
innocent explanation in the text around it. Then the newer filings: see later.py.
"""

from contextlib import closing

from lumos import LumosError, edgar, figures, haiku, jev, later, store
from lumos.case import (
    EXPLAIN_SIGN,
    GUILTY,
    Case,
    converse,
    finish_tool,
    flag,
    known_problems,
    many,
    obj,
    reading_tools,
    text,
    tool,
)
from lumos.filing import changed, letters

MAX_TURNS = 45
WRAP_UP = 32  # from this turn on the agent is told to finish
ENOUGH_CLAIMS = 15
AT_ONCE = 5  # claims in one call: more make the answer too long
SHOWN = 12  # new and dropped risks the agent is told about
AROUND = 3_000  # letters before and after a claim that the second look reads
LINKS = ["customer", "supplier", "partner", "lender", "government", "product", "place"]
TOPICS = ["revenue", "profit", "costs", "cash", "debt", "products", "customers", "legal", "other"]

SYSTEM = """\
You are Lumos, an investigator who checks what a public company says in its annual report (10-K) \
against the record. The reader decides what to make of it, so never give investment advice, never \
predict, and never call something good or bad to own.

Fixed checks have already run. They are in the first message, each with a code. Your work:

1. Read management's discussion and analysis in full, part by part, then the parts of the notes, \
legal proceedings and other sections that matter for what you find.
2. Check at least {claims} claims with check_claims, up to {at_once} in one call. Start as soon \
as you have read something worth checking, and go on in rounds. Choose claims that a reader would \
rely on and that could turn out wrong: growth and its causes, margins, segments, products, cash, \
debt, customers. Prefer claims that carry a number, a direction or a cause. Look hard for claims \
that sound better than the numbers. Skip beliefs, plans and hopes: no record can test them.
3. For each warning sign (S codes), search for the company's own explanation and save it with \
explain_sign, or say that you found none.
4. Follow up on new and dropped risks that look important.
5. Save what the company depends on with save_dependencies: customers, suppliers, partners, \
lenders, governments, products and places that give it a large share, or that it could not easily \
replace. Look in the business section, the risk factors and the notes. Give the names that the \
filing gives, one entry for each, and leave out what every company needs, such as suppliers in \
general or electricity.
6. Call finish with what a careful reader should know, the most important first. Problems found \
in the text (T codes) and contradicted claims come before good news. Write for someone who has \
never heard of codes, scores or Jev. Say what an abbreviation or an inside name stands for, or \
use plain words instead. Each point is one idea with its numbers, in one or two short sentences, \
and names every finding it uses. It may also use the reported numbers from the first message. If \
it needs a fact that no finding holds, copy the sentences that say it into its quotes. Say what \
the filing shows, and leave out checks that gave no result. Keep the limits that a sentence of \
the company has, such as "other than routine litigation". Only say or suggest that the company is \
wrong where a claim came back as contradicted or told nearby. Everywhere else put the facts next \
to each other and let the reader judge. Before you call something unpaid, open or missing, search \
for what the filing says happened after the year end.

How check_claims works:
- quote: one unbroken piece of the filing, copied exactly. No "...", no changed words. Never cut \
off words that limit the claim, such as "although", "excluding" or "partly offset by".
- statement: the same claim as one plain sentence that can be understood alone, with the subject \
and the fiscal year. Add nothing. If the quote gives a number and a cause, check them as two \
claims, each with its own part of the sentence as the quote.
- figures: the names of the reported numbers that test it, if any.
- evidence: other pieces of the filing that test it, copied exactly, such as table rows with \
their column headings, or notes. The figures only cover the whole company, so a claim about a \
segment, product, region or program needs its own table rows. A cause needs a number that shows \
how large that cause was. The claim itself is never evidence for itself.
Jev then scores the claim against exactly this evidence. You see the result and cannot change it. \
If the result is "no data" and better evidence exists, find it and check the claim again. "Told \
nearby" means that the sentence does not fit the evidence, but the same passage gives the reader \
the facts. If you report such a claim, say that the passage gives the facts.

If a tool refuses something, read why, correct it and try again.

The report is for the fiscal year that ended on {period}. Years are named by their last day.
"""


def tools(filing, numbers):
    claim = obj(
        {
            "quote": text("The claim, copied exactly from the filing"),
            "statement": text("The claim as one plain sentence with its subject and year"),
            "topic": {"type": "string", "enum": TOPICS},
            "figures": many(
                {"type": "string", "enum": [n for n in figures.LABELS if n in numbers.years]},
                "Names of reported numbers that test the claim",
            ),
            "evidence": many(text("A piece of the filing, copied exactly"), "Other evidence"),
        }
    )
    link = obj(
        {
            "name": text("At most six words that stand in the quote, such as TSMC"),
            "link": {"type": "string", "enum": LINKS},
            "share": text("The share in the words of the quote, such as 22% of revenue, or empty"),
            "quote": text("The sentence that shows it, copied exactly from the filing"),
        }
    )
    return [
        *reading_tools(filing, "the 10-K"),
        tool(
            "check_claims",
            "Check claims by management against evidence. Jev scores each one.",
            claims=many(claim, "The claims to check"),
        ),
        EXPLAIN_SIGN,
        tool(
            "save_dependencies",
            "Save who and what the company depends on.",
            links=many(link, "Up to ten, the most important first"),
        ),
        finish_tool("Five to eight"),
    ]


class Annual(Case):
    """The check of the 10-K itself."""

    def undone(self):
        claims = self.of_kind("claim").values()
        done = sum(claim["verdict"] != "no data" for claim in claims)
        if done >= ENOUGH_CLAIMS and not self.open_signs:
            return ""
        return (
            f"Claims with a result: {done} of {ENOUGH_CLAIMS}. Warning signs still open: "
            f"{', '.join(sorted(self.open_signs)) or 'none'}."
        )

    def left_out(self):
        """The problems in the text and the contradicted claims that no point names."""
        named = self.named()
        return [
            code
            for code, found in self.of_kind("claim", "passage").items()
            if code not in named
            and (found["verdict"] in GUILTY if "verdict" in found else found["score"] >= jev.SURE)
        ]

    def check_claims(self, claims):
        results, ready = [{} for _ in claims], []
        for result, claim in zip(results, claims, strict=True):
            quote, problem = self.exact(claim["quote"], 1_000)
            if problem:
                result["refused"] = f"The quote is {problem}."
                continue
            if code := self._contradicted(quote["text"]):
                result["refused"] = f"{code} already found this contradicted, and that stays."
                continue
            passages, a, b = [], *quote["place"]
            for piece in claim["evidence"]:
                passage, problem = self.exact(piece)
                if problem:
                    result["refused"] = f"This evidence is {problem}: {piece[:80]}"
                    break
                if passage["place"][0] < b and a < passage["place"][1]:
                    result["refused"] = "The claim cannot be evidence for itself."
                    break
                passages.append(passage)
            if "refused" in result:
                continue
            if not passages and not claim["figures"]:
                result["refused"] = "Give figures or evidence that test the claim."
                continue
            start, end = self.filing.sentence(a, b)
            quote["sentence"] = self.filing.text[start:end].strip()
            ready.append((result, claim, quote, passages))
        same = self.judge.ask(
            [
                ({"quote": quote["sentence"], "statement": claim["statement"]}, jev.SAME_MEANING)
                for _, claim, quote, _ in ready
            ]
        )
        fair = []
        for one, answer in zip(ready, same, strict=True):
            if answer["same"] < 0.5:
                one[0]["refused"] = (
                    "The statement does not say the same as the whole sentence, with its limits: "
                    + one[2]["sentence"][:400]
                )
            else:
                fair.append(one)
        rows = [self._rows(claim["figures"]) for _, claim, _, _ in fair]
        answers = self.judge.ask(
            [
                (
                    {
                        "claim": claim["statement"],
                        "company_totals": "\n".join(row),
                        "passages": [p["text"] for p in passages],
                    },
                    jev.CLAIM,
                )
                for (_, claim, _, passages), row in zip(fair, rows, strict=True)
            ]
        )
        for (result, claim, quote, passages), row, answer in zip(fair, rows, answers, strict=True):
            data = {
                "quote": quote["text"],
                "sentence": quote["sentence"],
                "section": quote["section"],
                "statement": claim["statement"],
                "topic": claim["topic"],
                "figures": row,
                "passages": [{"text": p["text"], "section": p["section"]} for p in passages],
                "scores": answer,
                "verdict": jev.verdict(answer),
                "reason": "",
            }
            if data["verdict"] == "contradicted":
                self._look_again(data, self.filing.sentence(*quote["place"]))
            claims = (c for c, kind in self.kinds.items() if kind == "claim")
            code = next((c for c in claims if self.findings[c]["quote"] == quote["text"]), None)
            if code:  # checked again, with better evidence
                self.put(code, "claim", data)
            else:
                code = self.save("C", "claim", data)
            result.update(code=code, verdict=data["verdict"], scores=answer, reason=data["reason"])
        return results

    def _contradicted(self, quote):
        for code, found in self.findings.items():
            guilty = self.kinds[code] == "claim" and found["verdict"] in GUILTY
            if guilty and (quote in found["quote"] or found["quote"] in quote):
                return code
        return None

    def _look_again(self, data, place):
        """Nobody is accused on one score alone: the claim must fail a second, separate test."""
        start, end = place
        text = self.filing.text
        around = f"{text[max(0, start - AROUND) : start]}>>>{text[start:end]}<<<"
        around += text[end : end + AROUND]
        passages = [p["text"] for p in data["passages"]]
        answer = self.brain.second_look(data["statement"], around, self.numbers.table(), passages)
        data |= {"reason": answer["reason"], "verdict": answer["verdict"]}

    def _rows(self, names):
        names = list(dict.fromkeys(names))
        if "net_income" in names and "net_income_all" in self.numbers.years:
            names.append("net_income_all")  # a filing often means this one by "net income"
        return [self.numbers.row(name) for name in dict.fromkeys(names)]

    def save_dependencies(self, links):
        results, ready = [{"name": link["name"]} for link in links], []
        for result, link in zip(results, links, strict=True):
            quote, problem = self.exact(link["quote"], 1_000)
            if problem:
                result["refused"] = f"The quote is {problem}."
            elif letters(link["name"])[0] not in letters(quote["text"])[0]:
                result["refused"] = "The name is not in the quote. Use the words of the quote."
            elif len(link["name"].split()) > 6:
                result["refused"] = "The name is too long: at most six words."
            elif letters(link["share"])[0] not in letters(quote["text"])[0]:
                result["refused"] = "The share is not in the quote. Copy it, or leave it empty."
            else:
                ready.append((result, link, quote))
        answers = self.judge.ask(
            [
                (
                    {
                        "company": self.company["name"],
                        "name": link["name"],
                        "quote": quote["text"],
                    },
                    jev.DEPENDS,
                )
                for _, link, quote in ready
            ]
        )
        known = {letters(f["name"])[0] for c, f in self.findings.items() if self.kinds[c] == "link"}
        for (result, link, quote), answer in zip(ready, answers, strict=True):
            name = letters(link["name"])[0]
            if answer["depends"] < jev.SURE:
                result["refused"] = "The quote does not say that the company depends on it."
            elif name in known:
                result["refused"] = "It is saved already."
            else:
                known.add(name)
                data = {
                    "name": link["name"],
                    "link": link["link"],
                    "share": link["share"].strip(),
                    "quote": quote["text"],
                    "section": quote["section"],
                    "score": answer["depends"],
                }
                result["code"] = self.save("D", "link", data)
        return results


def run(ticker, folder=".", env_file=".env", limit=1.0):
    """Connects to everything and investigates. Yields what investigate() yields."""
    sec, brain = edgar.connect(env_file), haiku.connect(env_file)
    with jev.connect(env_file) as client, closing(store.open_db(folder)) as db:
        yield from investigate(ticker, db, brain, jev.Jev(client, db), sec, limit)


def investigate(ticker, db, brain, judge, sec, limit=1.0):
    """Runs one investigation. Yields (kind, text) while it works, and at the end ("done", id)."""
    company = sec.company(ticker)
    yield "step", f"{company['name']}, {company['industry'].lower()}"
    reports = sec.annual_reports(company)
    filing = sec.read(company, reports[0])
    before = sec.read(company, reports[1]) if len(reports) > 1 else None
    yield "step", f"Read the 10-K for the year to {filing.period} ({len(filing.text):,} letters)"

    number = store.start(db, company, filing, before.period if before else "")
    status, problem = "stopped", "It was interrupted."
    try:
        for kind, said in _work(db, number, company, filing, before, brain, judge, sec, limit):
            store.save_step(db, number, kind, said)
            yield kind, said
        status, problem = "done", ""
    except LumosError as error:
        problem = str(error)
        raise
    finally:
        store.end(db, number, status, brain.spent + judge.spent, judge.asked, problem)
    yield "done", number


def _work(db, number, company, filing, before, brain, judge, sec, limit):
    facts = sec.facts(company)
    numbers = figures.from_filing(facts, vars(filing))
    earlier = figures.from_filing(facts, vars(before)) if before else None
    store.save_figures(db, number, numbers)
    case = Annual(db, number, company, filing, numbers, brain, judge)
    yield "step", f"Took {len(numbers.years)} reported numbers for {len(numbers.ends)} years"

    signs, unusable = figures.warning_signs(numbers, earlier, company["sic"])
    for sign in signs:
        case.open_signs.add(case.save("S", "sign", sign))
    for title in unusable:
        case.save("M", "missing", {"title": title})
    yield "step", f"Warning signs in the numbers: {len(signs)}"

    for name, (best, *_) in known_problems(company, filing, judge, jev.CHECKS).items():
        case.save("T", "passage", {"title": flag(name, best["score"]), **best})
    found = sum(kind == "passage" for kind in case.kinds.values())
    yield "step", f"Searched the text for {len(jev.CHECKS)} known problems and found {found}"

    if before:
        for letter, kind, risks in _changes(filing, before, judge):
            for risk in risks:
                case.save(letter, kind, risk)
            yield "step", f"{'New' if kind == 'new' else 'Dropped'} risks: {len(risks)}"

    newer = yield from later.look(case, facts, sec)
    system = SYSTEM.format(claims=ENOUGH_CLAIMS, at_once=AT_ONCE, period=filing.period)
    toolbox = tools(filing, numbers)
    briefing = _briefing(company, filing, numbers, unusable, case)
    yield from converse(case, system, toolbox, briefing, limit, MAX_TURNS, WRAP_UP)
    if newer:
        yield from later.follow(newer, limit)


def _changes(filing, before, judge):
    now, then = filing.risks(), before.risks()
    for letter, kind, risks, other, questions in (
        ("N", "new", changed(now, then), "last_year", jev.NEW_RISK),
        ("G", "gone", changed(then, now), "this_year", jev.GONE_RISK),
    ):
        jobs = [
            ({"paragraph": r["text"][:3_000], other: [c[:3_000] for c in r["closest"]]}, questions)
            for r in risks
        ]
        kept = [
            r | {"scores": answer}
            for r, answer in zip(risks, judge.ask(jobs), strict=True)
            if answer["new"] >= jev.SURE
        ]
        kept.sort(key=lambda r: -r["scores"]["new"] * r["scores"]["specific"])
        yield letter, kind, kept


def _briefing(company, filing, numbers, unusable, case):
    def listed(kind, most=100):
        lines = []
        for code, data in case.findings.items():
            if case.kinds[code] == kind and len(lines) < most:
                body = data.get("text") or data["quote"]
                title = f"{data['title']}: " if "title" in data else ""
                lines.append(f"{code}. {title}{body[:900]}")
        return "\n".join(lines) or "None."

    names = "\n".join(f"{n}: {numbers.row(n)}" for n in figures.LABELS if n in numbers.years)
    return f"""\
{company["name"]} ({company["ticker"]}), {company["industry"]}
10-K for the fiscal year that ended {filing.period}, filed {filing.filed}

REPORTED NUMBERS (name: label: values)
{names}

WARNING SIGNS IN THE NUMBERS
{listed("sign")}
Rules that could not be used because numbers are missing: {", ".join(unusable) or "none"}

FOUND IN THE TEXT
{listed("passage")}

RISKS THAT ARE NEW SINCE LAST YEAR'S 10-K
{listed("new", SHOWN)}

RISKS THAT LAST YEAR'S 10-K HAD AND THIS ONE DOES NOT
{listed("gone", SHOWN)}

SECTIONS
{filing.contents()}"""
