"""What happened after the annual report: the newest 10-Q, the 8-Ks, and news about the findings.

The fixed checks come first, as for the 10-K: the same rules for the numbers, the same search for
known problems, and a list of events. Then the agent looks for news about what it found in the 10-K.
Jev decides what the news means, and only from quotes and numbers that are really there.
"""

from lumos import figures, jev, store
from lumos.case import (
    EXPLAIN_SIGN,
    Case,
    converse,
    finish_tool,
    flag,
    known_problems,
    many,
    obj,
    reading_tools,
    source,
    text,
    tool,
)
from lumos.filing import ALWAYS_SERIOUS, EVENTS, gist

MAX_TURNS = 30
WRAP_UP = 20  # from this turn on the agent is told to finish
AT_ONCE = 5  # findings in one call
ENOUGH = 6  # findings to follow up, next to the problems in the text
FOLLOWED = ("passage", "claim", "new", "link")  # the kinds of findings that can have news
NEW_KINDS = ("later_sign", "later_passage")
REPEATED = "The newer filing says again what the annual report said, in nearly the same words."
SETTLED = ("got worse", "still true", "resolved")
SHOWN = 12  # new risks and events the agent is told about in full

SYSTEM = """\
You are Lumos, an investigator who checks what a public company says against the record. The \
reader decides what to make of it, so never give investment advice, never predict, and never call \
something good or bad to own.

You have already checked the annual report (10-K) for the year to {year}. Since then the company \
has filed {filed}. Find out what became of what you found. Fixed checks have already run. Their \
results are in the first message, each with a code. Your work:

1. Read management's discussion in the 10-Q in full, part by part, then the notes, the legal \
proceedings and the events that matter for the findings.
2. Follow up on findings with follow_up, up to {at_once} in one call. Start with every problem in \
the text (T codes) that has no follow-up yet. Then take at least {enough} others that a reader \
would care about most: claims about growth and its causes, margins, cash, debt and products, new \
risks, dependencies (C, N and D codes). Look hardest where the newer filings show a change, and \
skip what was done once, such as a sale. Warning signs (S codes) are followed up already.
3. For each new warning sign (L codes), search for the company's own explanation and save it with \
explain_sign, or say that you found none.
4. Call finish with what has happened since the annual report, the most important first. Serious \
events (E codes) and problems that got worse belong in it. Each point tells something that the \
annual report could not know, and names the months or the day it is about. Write for someone who \
has never heard of codes, scores or Jev. Say what an abbreviation or an inside name stands for, \
or use plain words instead. Each point is one idea with its numbers, in one or two short \
sentences, and names every finding it uses. It may also use the reported numbers from the first \
message. If it needs a fact that no finding holds, copy the sentences that say it into its \
quotes. Put the newer fact next to the older one where that helps. Leave out what has no news. \
Only say or suggest that the company is wrong where a claim came back as contradicted or told \
nearby. Everywhere else put the facts next to each other and let the reader judge.

Compare some months only with the same months a year earlier, never with a whole year. The newer \
numbers are not audited.

How follow_up works:
- code: the finding, such as T1 or C4.
- quotes: up to three pieces of the newer filings that show what became of it, each one unbroken \
and copied exactly. No "...", no changed words. Table rows need the lines that say what they are \
about.
- figures: the names of the newer reported numbers that show it, if any. They only cover the \
whole company.
- If you have searched and the newer filings say nothing about it, leave both empty. It is then \
saved as "no news". A 10-Q only has to tell what has changed, so silence does not mean that a \
problem is over.
Jev then judges from exactly this whether the matter got worse, is still true or is resolved. You \
see the result and cannot change it.

If a tool refuses something, read why, correct it and try again.
"""


def tools(filing, numbers):
    names = [name for name in figures.LABELS if name in numbers.years]
    follow = obj(
        {
            "code": text("The code of the finding, such as T1"),
            "quotes": many(text("A piece of a newer filing, copied exactly"), "Up to three"),
            "figures": many(
                {"type": "string", "enum": names} if names else text("There are none"),
                "Names of newer reported numbers that show it",
            ),
        }
    )
    return [
        *reading_tools(filing, "the newer filings"),
        tool(
            "follow_up",
            "Save what became of findings of the annual report. Jev judges each one.",
            findings=many(follow, "The findings to follow up"),
        ),
        EXPLAIN_SIGN,
        finish_tool("Three to six"),
    ]


class Later(Case):
    """The check of everything newer than the 10-K. It adds to the findings of the annual check."""

    sign = "later_sign"
    explains = jev.in_months(jev.EXPLAINS)
    since = True

    def __init__(self, year, filing, numbers, last):
        super().__init__(
            year.db, year.number, year.company, filing, numbers, year.brain, year.judge
        )
        self.findings, self.kinds = year.findings, year.kinds
        self.year = year
        self.last = last  # the numbers of the last quarter alone
        self.fixed = set()  # findings followed up by a fixed check: the agent may find more

    def update_of(self, code):
        """The follow-up of a finding, as (its code, its data)."""
        updates = self.of_kind("update").items()
        return next(((u, data) for u, data in updates if data["of"] == code), (None, None))

    def undone(self):
        if not self.filing.url:
            return ""  # without a 10-Q there may be no news about most findings
        done = {data["of"] for data in self.of_kind("update").values()}
        flags = [code for code in self.of_kind("passage") if code not in done]
        rest = [code for code in self.of_kind("claim", "new", "link") if code in done]
        possible = min(ENOUGH, len(self.of_kind("claim", "new", "link")))
        if not flags and not self.open_signs and len(rest) >= possible:
            return ""
        return (
            f"Problems in the text without a follow-up: {', '.join(flags) or 'none'}. Other "
            f"findings followed up: {len(rest)} of {possible}. New warning signs still open: "
            f"{', '.join(sorted(self.open_signs)) or 'none'}."
        )

    def rests_on(self, codes):
        """A point that names a finding of the annual report also rests on the news about it."""
        news = [self.update_of(code)[0] for code in codes]
        return list(dict.fromkeys([*codes, *filter(None, news)]))

    def reported(self):
        """The reported numbers that a point may use."""
        newer = [self.numbers.table(), self.last.table() if self.last else ""]
        return "\n".join(filter(None, [self.year.reported(), "SINCE THEN", *newer]))

    def left_out(self):
        """New problems, serious events and problems that got worse, if no point names them."""
        named = self.named()
        named |= {data["of"] for code, data in self.of_kind("update").items() if code in named}

        def serious(code, found):
            if self.kinds[code] == "update":  # a problem that got worse, named itself or not
                return found["verdict"] == "got worse" and self.kinds[found["of"]] == "passage"
            return found.get("always") or found["score"] >= jev.SURE

        return [
            code
            for code, found in self.of_kind("event", "later_passage", "update").items()
            if not {code, found.get("of")} & named and serious(code, found)
        ]

    def objection(self, codes, quotes):
        kinds = {self.kinds[code] for code in codes}
        news = {self.findings[c]["verdict"] for c in codes if self.kinds[c] == "update"}
        if news == {"no news"} and not quotes and not kinds & {"event", *NEW_KINDS}:
            return "It tells of no news. Leave it out."
        return ""

    def headline(self, code):
        found, kind = self.findings[code], self.kinds[code]
        if kind == "event":
            return f"{found['date']}: {gist(found['quote'], 200)}"
        return f"{found['title']} (this got worse)" if kind == "update" else found["title"]

    # ---- the tool of this stage

    def follow_up(self, findings):
        results, ready = [{} for _ in findings], []
        for result, one in zip(results, findings, strict=True):
            code = one["code"]
            if self.kinds.get(code) not in FOLLOWED:
                result["refused"] = (
                    f"{code} is followed up by fixed rules."
                    if self.kinds.get(code) == "sign"
                    else f"There is no finding {code} to follow up."
                )
                continue
            known, before = self.update_of(code)
            if before and code not in self.fixed and before["verdict"] in SETTLED:
                result["refused"] = f"{code} already came back as {before['verdict']}. It stays."
                continue
            found = [self.exact(quote, 1_500) for quote in one["quotes"][:3]]
            if problem := next((why for _, why in found if why), None):
                result["refused"] = f"A quote for {code} is {problem}."
                continue
            quotes = [{"quote": quote["text"], **source(quote)} for quote, _ in found]
            names = [name for name in one["figures"] if name in self.numbers.years]
            if not quotes and not names:
                if known:
                    result["refused"] = f"{known} already holds news about {code}."
                else:
                    self._settle(code, "no news", result)
                continue
            ready.append((result, code, quotes, names))
        news = self.news([job for _, *job in ready])
        for (result, code, quotes, names), (answer, more) in zip(ready, news, strict=True):
            if answer["same"] < jev.SAME:
                result["refused"] = (
                    f"This is not about the same matter as {code}. Look for a better place, or "
                    "leave quotes and figures empty if there is none."
                )
            else:
                self._settle(code, result=result, quotes=quotes, figures=self.rows(names), **more)
        return results

    def news(self, jobs):
        """What became of findings, each given as (code, quotes, names of numbers).

        Returns (answer, what to save about it) for each. A sentence that the 10-K holds word for
        word is not news: it goes to Jev as a part of the finding, and cannot make it worse.
        """
        asked, repeated = [], []
        for code, quotes, names in jobs:
            whole = dict.fromkeys(self._whole(quote["quote"]) for quote in quotes)
            same, new = self.year.filing.not_in("\n".join(whole))
            repeated.append(not new and not names)
            finding = said(self.kinds[code], self.findings[code])
            material = {
                "finding": finding if repeated[-1] else " ".join([finding, *same]),
                "numbers_then": "\n".join(self.year.numbers.row(name) for name in names),
                "newer_numbers": "\n".join(self.rows(names)),
                "newer_text": same if repeated[-1] else new,
            }
            asked.append((material, jev.FOLLOWS))
        return [
            (answer, {"verdict": "still true", "scores": answer, "text": REPEATED})
            if again
            else (answer, {"verdict": jev.follow_up(answer), "scores": answer})
            for answer, again in zip(self.judge.ask(asked), repeated, strict=True)
        ]

    def _whole(self, quote):
        """The whole sentences that a quote is taken from: half a sentence hides what it repeats."""
        place = self.filing.find(quote)
        if not place:
            return quote
        start, end = self.filing.sentence(*place)
        return self.filing.text[start:end] if end - start <= 2 * len(quote) + 500 else quote

    def rows(self, names):
        sets = [self.numbers, self.last] if self.last else [self.numbers]
        rows = [numbers.row(name) for name in names for numbers in sets if name in numbers.years]
        return list(dict.fromkeys(rows))  # what the company owns is the same in both sets

    def _settle(self, code, verdict, result=None, **more):
        """Saves what became of a finding, in the place of what was known before."""
        kind, finding = self.kinds[code], self.findings[code]
        data = {"of": code, "title": title(kind, finding), "verdict": verdict, **more}
        known, _ = self.update_of(code)
        if known:
            self.put(known, "update", data)
        else:
            known = self.save("U", "update", data)
        self.fixed.discard(code)
        if result is not None:
            result |= {"code": known, "of": code, "verdict": verdict}


def title(kind, finding):
    """A finding in a few words."""
    if kind == "claim":
        return finding["statement"]
    if kind == "link":
        return f"The company depends on {finding['name']}"
    if "title" in finding:
        return finding["title"]
    return f"{finding['text'][:160].rsplit(' ', 1)[0]}…"


def said(kind, finding):
    """A finding in full, for Jev."""
    if kind == "passage":
        return f"{finding['title'].removeprefix('Possibly: ')}: {finding['quote']}"
    if kind == "link":
        return f"The company depends on {finding['name']}: {finding['quote']}"
    return finding["statement"] if kind == "claim" else finding["text"][:2_000]


# ---- the fixed checks


def look(year, facts, sec):
    """Runs the fixed checks. Yields (kind, text) and returns a Later for the agent, or None."""
    db, number, company, report = year.db, year.number, year.company, year.filing
    quarters, events = sec.since(company, vars(report))
    newer = sec.read_newer(company, quarters[0] if quarters else None)
    numbers, last = figures.Numbers([], {}, {}), None
    if quarters:
        numbers, last = figures.from_quarter(facts, quarters[0], year.numbers)
    store.save_newer(db, number, newer, numbers.span)
    case = Later(year, newer, numbers, last)
    if not quarters:
        yield "step", "No quarterly report has come out since the 10-K"
    else:
        yield "step", f"Read the 10-Q for the {numbers.span} to {newer.period}"
        yield from _numbers(case)
        yield from _problems(case)
    if events:
        yield from _events(case, events, sec)
    serious = any(event["serious"] for event in case.of_kind("event").values())
    return case if quarters or serious else None


def _numbers(case):
    now = case.numbers
    store.save_figures(case.db, case.number, now)
    if case.last:
        store.save_figures(case.db, case.number, case.last)
    if not now.years:
        yield "step", "The SEC's data has no numbers for this 10-Q yet, so only its text is used"
        return
    sic = case.company["sic"]
    signs, unusable = figures.warning_signs(now, None, sic)
    earlier = {s["title"] for s in figures.warning_signs(now.a_year_earlier(), None, sic)[0]}
    now_by_title = {sign["title"]: sign for sign in signs}
    known = case.of_kind("sign")
    for code, sign in known.items():
        if not sign["figures"]:
            continue  # a number of an earlier year was changed: nothing newer can say more
        rows = case.rows(sign["figures"])
        if sign["title"] in now_by_title:
            case._settle(code, "still true", text=now_by_title[sign["title"]]["text"], figures=rows)
        elif rows and sign["title"] not in unusable:
            case._settle(code, "not seen again", figures=rows)
        else:
            case._settle(code, "no news")
    titles = {sign["title"] for sign in known.values()}
    new = [sign for sign in signs if sign["title"] not in titles]
    for sign in new:
        sign["figures"] = case.rows(sign["figures"])
        if sign["title"] in earlier:
            sign["text"] += " The same months a year earlier showed this too."
        case.open_signs.add(case.save("L", "later_sign", sign))
    still = sum(sign["title"] in now_by_title for sign in known.values())
    yield (
        "step",
        f"Warning signs in the newer numbers: {len(new)} new, {still} of {len(known)} still there",
    )


def _problems(case):
    more, flags = {"months": case.numbers.span}, case.of_kind("passage")
    flags = {f["title"].removeprefix("Possibly: ").lower(): c for c, f in flags.items()}
    found = known_problems(case.company, case.filing, case.judge, jev.LATER_CHECKS, more)
    new = 0
    for name, passages in found.items():
        if code := flags.get(name.lower()):
            tries = [[{"quote": p["quote"], **source(p)}] for p in passages[:8]]
            news = zip(tries, case.news([(code, quotes, []) for quotes in tries]), strict=True)
            fits = [(quotes, *one) for quotes, one in news if one[0]["same"] >= jev.SAME]
            if fits:  # the best is about the same matter, and says something new if any does
                best = max(fits, key=lambda one: ("text" not in one[2], one[1]["same"]))
                case._settle(code, quotes=best[0], **best[2])
                case.fixed.add(code)
                continue
        passages = [p for p in passages if _is_new(case, p)]
        if not passages:
            continue  # the 10-K says the same
        new += 1
        case.save("P", "later_passage", {"title": flag(name, passages[0]["score"]), **passages[0]})
    yield "step", f"Searched the 10-Q for known problems: {new} new, {len(found) - new} known"


def _is_new(case, passage):
    """Whether a problem is new since the 10-K. A doubtful one has to be new for the most part."""
    same, new = case.year.filing.not_in(passage["quote"])
    return bool(new) and (passage["score"] >= jev.SURE or len(new) >= len(same))


def _events(case, events, sec):
    company, rows, jobs = case.company, [], []
    for event in events:
        body, url = sec.read_event(company, event)
        section, items = case.filing.add_event(body, event | {"url": url})
        rows.append((event, url, section, items))
        for item, told in items.items():
            about = {"company": company["name"], "event": f"{_name(item)}. {told[:4_000]}"}
            jobs.append((about, jev.EVENT))
    answers = iter(case.judge.ask(jobs))
    for event, url, section, items in rows:
        scores = {item: next(answers)["serious"] for item in items}
        always = ALWAYS_SERIOUS & items.keys()
        first = max(items, key=lambda i: (i in always, scores[i] if scores[i] >= 0.5 else 0))
        data = {
            "title": "; ".join(_name(item) for item in items),
            "date": event["period"] if event["form"] == "8-K" else event["filed"],
            "quote": gist(items[first]),
            "section": section,
            "url": url,
            "serious": bool(always) or scores[first] >= 0.5,
            "always": bool(always),
            "score": scores[first],
        }
        case.save("E", "event", data)
    serious = sum(data["serious"] for data in case.of_kind("event").values())
    yield "step", f"Read {len(events)} event reports (8-K) filed since, {serious} of them serious"


def _name(item):
    return EVENTS.get(item, "Other")


# ---- the agent


def follow(case, limit):
    """Lets the agent find out what became of the findings. Yields (kind, text)."""
    quarter, events = case.filing.url, len(case.of_kind("event"))
    filed = " and ".join(
        filter(
            None,
            [
                f"a 10-Q for the {case.numbers.span} to {case.filing.period}" if quarter else "",
                f"{events} event reports (8-K)" if events else "",
            ],
        )
    )
    system = SYSTEM.format(
        year=case.year.filing.period, filed=filed, at_once=AT_ONCE, enough=ENOUGH
    )
    yield "step", "Now looks for news about what it found"
    toolbox = tools(case.filing, case.numbers)
    yield from converse(case, system, toolbox, _briefing(case), limit, MAX_TURNS, WRAP_UP)


def _briefing(case):
    def known(code):
        _, update = case.update_of(code)
        return f" FOLLOW-UP: {update['verdict']}. {update.get('text', '')}" if update else ""

    def listed(*kinds, most=100):
        lines = []
        for code, data in list(case.of_kind(*kinds).items())[:most]:
            kind = case.kinds[code]
            line = said(kind, data) if kind in FOLLOWED else f"{data['title']}. {data['text']}"
            result = f" ({data['verdict']})" if kind == "claim" else ""
            lines.append(f"{code}. {line[:700]}{result}{known(code)}")
        return "\n".join(lines) or "None."

    def placed(kind, most=100):
        lines = []
        for code, data in case.of_kind(kind).items():
            when = f"{data['date']}, " if "date" in data else ""
            mark = "SERIOUS, " if data.get("serious") else ""
            if len(lines) < most or mark:
                lines.append(
                    f"{code}. {mark}{when}{data['section']}: {data['title']}. {data['quote'][:600]}"
                )
        return "\n".join(lines) or "None."

    sets = [case.numbers, case.last] if case.last else [case.numbers]
    newer = "\n".join(
        f"{name}: {numbers.row(name)}"
        for name in figures.LABELS
        for numbers in sets
        if name in numbers.years
    )
    points = "\n".join(f"- {point['text']}" for point in case.year.points)
    no_quarter = (
        "There is no 10-Q yet. Only follow up on findings that one of the events is about, and "
        "write only about the events.\n\n"
    )
    return f"""\
{case.company["name"]} ({case.company["ticker"]}), {case.company["industry"]}

{"" if case.filing.url else no_quarter}\
NEWER REPORTED NUMBERS (name: label: values)
{newer or "None."}

REPORTED NUMBERS OF THE ANNUAL REPORT
{case.year.reported()}

WHAT YOU SAID ABOUT THE ANNUAL REPORT
{points or "Nothing."}

PROBLEMS IN ITS TEXT
{listed("passage")}

WARNING SIGNS IN ITS NUMBERS
{listed("sign")}

CLAIMS CHECKED
{listed("claim")}

RISKS THAT WERE NEW IN IT
{listed("new", most=SHOWN)}

WHAT THE COMPANY DEPENDS ON
{listed("link")}

NEW WARNING SIGNS IN THE NEWER NUMBERS
{listed("later_sign")}

NEW PROBLEMS IN THE TEXT OF THE 10-Q
{placed("later_passage")}

EVENTS SINCE THE ANNUAL REPORT, NEWEST FIRST
{placed("event", most=SHOWN)}

SECTIONS OF THE NEWER FILINGS
{case.filing.contents()}"""
