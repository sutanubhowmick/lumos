"""The investigation: fixed checks first, then an agent that follows up what they found.

The agent (Claude Haiku) decides what to read, what to check and which leads to follow. It cannot
decide what is true: a quote is only saved if it is in the filing word for word, every score comes
from Jev, every number comes from the filing's own data, and a point of the summary is only kept
if the saved findings back it up. When Jev calls a claim contradicted, Claude tries once more, in a
conversations of their own, to find an innocent explanation in the text around it.
"""

import json
import re
from contextlib import closing

from lumos import LumosError, edgar, figures, haiku, jev, store
from lumos.filing import changed, letters

GUILTY = ("contradicted", "told nearby")  # only these let the summary say the company is wrong
MAX_TURNS = 45
CODES = re.compile(r"\s*[(\[](?:[CSTMNGDQ]\d+(?:,\s*|\s+and\s+)?)+[)\]]")  # "(C6, S2)" in a text
WRAP_UP = 32  # from this turn on, or at this share of the limit, the agent is told to finish
NEARLY_SPENT = 0.8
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
2. Check at least {claims} claims with check_claims, up to {at_once} in one call. Start as soon as \
you have read something worth checking, and go on in rounds. Choose claims that a reader \
would rely on and that could turn out wrong: growth and its causes, margins, segments, products, \
cash, debt, customers. Prefer claims that carry a number, a direction or a cause. Look hard for \
claims that sound better than the numbers. Skip beliefs, plans and hopes: no record can test them.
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
never heard of codes, scores or Jev. Each point is one idea with its numbers, in one or two short \
sentences, and names every finding it uses. It may also use the reported numbers from the first \
message. If it needs a fact that no finding holds, copy the sentences that say it into its quotes. \
Say what the filing shows, and leave out checks that gave no result. Keep the limits that \
a sentence of the company has, such as "other than routine litigation". Only say or suggest that \
the company is wrong where a claim came back as contradicted or told nearby. Everywhere else put \
the facts next to each other and let the reader judge. Before you call something unpaid, open or \
missing, search for what the filing says happened after the year end.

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
If the result is "no data" and better evidence exists, find it and check the claim again. \
"Told nearby" means that the sentence does not fit the evidence, but the same passage gives the \
reader the facts. If you report such a claim, say that the passage gives the facts.

If a tool refuses something, read why, correct it and try again.

The report is for the fiscal year that ended on {period}. Years are named by their last day.
"""


def tools(filing, numbers):
    def tool(name, description, **properties):
        return {
            "name": name,
            "description": description,
            "strict": True,
            "input_schema": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            },
        }

    def text(description):
        return {"type": "string", "description": description}

    def many(items, description):
        return {"type": "array", "items": items, "description": description}

    claim = {
        "type": "object",
        "properties": {
            "quote": text("The claim, copied exactly from the filing"),
            "statement": text("The claim as one plain sentence with its subject and year"),
            "topic": {"type": "string", "enum": TOPICS},
            "figures": many(
                {"type": "string", "enum": [n for n in figures.LABELS if n in numbers.years]},
                "Names of reported numbers that test the claim",
            ),
            "evidence": many(text("A piece of the filing, copied exactly"), "Other evidence"),
        },
        "required": ["quote", "statement", "topic", "figures", "evidence"],
        "additionalProperties": False,
    }
    point = {
        "type": "object",
        "properties": {
            "text": text("One idea in at most 45 words. Only what the findings and numbers say"),
            "based_on": many(text("A code such as C3 or S1"), "The findings it rests on"),
            "quotes": many(
                text("One or two sentences copied exactly from the filing"),
                "For facts in the text that no finding holds, at most three, or empty",
            ),
        },
        "required": ["text", "based_on", "quotes"],
        "additionalProperties": False,
    }
    link = {
        "type": "object",
        "properties": {
            "name": text("At most six words that stand in the quote, such as TSMC"),
            "link": {"type": "string", "enum": LINKS},
            "share": text("The share in the words of the quote, such as 22% of revenue, or empty"),
            "quote": text("The sentence that shows it, copied exactly from the filing"),
        },
        "required": ["name", "link", "share", "quote"],
        "additionalProperties": False,
    }
    return [
        tool(
            "read_section",
            "Read one part of a section of the 10-K.",
            section={"type": "string", "enum": list(filing.sections)},
            part={"type": "integer", "description": "Which part, starting at 1"},
        ),
        tool(
            "search_filing",
            "Find the places in the 10-K that hold the most of the given words.",
            words=text("A few words that would stand in the passage"),
        ),
        tool(
            "check_claims",
            "Check claims by management against evidence. Jev scores each one.",
            claims=many(claim, "The claims to check"),
        ),
        tool(
            "explain_sign",
            "Save what the company itself says about a warning sign.",
            code=text("The code of the warning sign, such as S1"),
            quote=text("The explanation, copied exactly, or an empty text if there is none"),
        ),
        tool(
            "save_dependencies",
            "Save who and what the company depends on.",
            links=many(link, "Up to ten, the most important first"),
        ),
        tool(
            "finish",
            "End the investigation with a summary.",
            points=many(point, "Five to eight points, the most important first"),
        ),
    ]


class Case:
    """One investigation: the filing, what was found, and the tools the agent can use."""

    def __init__(self, db, number, company, filing, numbers, brain, judge):
        self.db, self.number, self.company = db, number, company
        self.filing, self.numbers = filing, numbers
        self.brain, self.judge = brain, judge
        self.findings = {}  # code -> data
        self.kinds = {}
        self.open_signs = set()
        self.points, self.tries, self.sent_back = [], 0, False

    def save(self, letter, kind, data):
        code = f"{letter}{1 + sum(c[0] == letter for c in self.findings)}"
        self.put(code, kind, data)
        return code

    def put(self, code, kind, data):
        self.findings[code], self.kinds[code] = data, kind
        store.save_finding(self.db, self.number, code, kind, data)

    def exact(self, quote, longest=2_500):
        """The filing's own words for a quote, with where they stand, or the reason why not."""
        if len(quote) > longest:
            return None, f"too long: use at most {longest} letters"
        place = self.filing.find(quote)
        if not place:
            return None, "not in the filing word for word: copy one unbroken piece exactly"
        start, end = place
        return {
            "text": self.filing.text[start:end],
            "section": self.filing.section_at(start),
            "place": [start, end],
        }, None

    # ---- the tools

    def read_section(self, section, part):
        return self.filing.read(section, part)

    def search_filing(self, words):
        return self.filing.search(words) or "Nothing found. Try fewer or other words."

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
            for text in claim["evidence"]:
                passage, problem = self.exact(text)
                if problem:
                    result["refused"] = f"This evidence is {problem}: {text[:80]}"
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

    def explain_sign(self, code, quote):
        if code not in self.findings or self.kinds[code] != "sign":
            return {"refused": f"There is no warning sign {code}."}
        sign = self.findings[code]
        if not quote.strip():
            sign |= {"explained": False}
        else:
            found, problem = self.exact(quote)
            if problem:
                return {"refused": f"The quote is {problem}."}
            job = {"sign": f"{sign['title']}. {sign['text']}", "quote": found["text"]}
            if self.judge.ask([(job, jev.EXPLAINS)])[0]["explains"] < jev.SURE:
                return {
                    "refused": "This does not say what caused the sign. Look further, or send an "
                    "empty quote if the filing does not say."
                }
            sign |= {"explained": True, "quote": found["text"], "section": found["section"]}
        self.put(code, "sign", sign)
        self.open_signs.discard(code)
        return {"saved": code}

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

    def finish(self, points):
        claims = [f for c, f in self.findings.items() if self.kinds[c] == "claim"]
        done = sum(claim["verdict"] != "no data" for claim in claims)
        if not self.sent_back and (done < ENOUGH_CLAIMS or self.open_signs):
            self.sent_back = True
            return {
                "refused": f"Not yet. Claims with a result: {done} of {ENOUGH_CLAIMS}. Warning "
                f"signs still open: {', '.join(sorted(self.open_signs)) or 'none'}. Go on, and "
                "call finish again when this is done or cannot be done."
            }
        self.tries += 1
        self.points, wrong, jobs = [], [], []
        for point in points:
            words = CODES.sub("", point["text"])
            found = [self.exact(quote, 1_000) for quote in point["quotes"]]
            unknown = [c for c in point["based_on"] if c not in self.findings]
            if unknown:
                wrong.append(f"No such findings: {unknown}. Point: {words}")
            elif problem := next((why for _, why in found if why), None):
                wrong.append(f"One of its quotes is {problem}. Point: {words}")
            else:
                quotes = [{"quote": q["text"], "section": q["section"]} for q, _ in found]
                material = {
                    "point": words,
                    "saved": [_brief(self.findings[c]) for c in point["based_on"]] + quotes,
                    "reported_numbers": self.numbers.table(),
                }
                jobs.append((words, point["based_on"], quotes, material))
        backed = self.judge.ask([(material, jev.BACKED) for *_, material in jobs])
        doubts = self.judge.ask([({"point": words}, jev.DOUBTS) for words, *_ in jobs])
        for (words, codes, quotes, _), one, two in zip(jobs, backed, doubts, strict=True):
            guilty = any(self.findings[c].get("verdict") in GUILTY for c in codes)
            if one["backed"] < 0.5:
                wrong.append(
                    f"It says more than {', '.join(codes) or 'the reported numbers'} and its "
                    "quotes do. Find the sentences for the rest with search_filing and put them "
                    f"into its quotes, or cut the rest. Point: {words}"
                )
            elif two["doubts"] >= jev.SURE and not guilty:
                wrong.append(
                    "It doubts what the company says, but no claim it names was contradicted. "
                    f"Give the facts without that judgment. Point: {words}"
                )
            else:
                self.points.append({"text": words, "based_on": codes, "quotes": quotes})
        if left := self._left_out():
            wrong.append(f"Serious findings that no point names: {', '.join(left)}")
        if wrong and self.tries < 3:
            return {
                "refused": "Not finished. Put these points right and send the whole list again, "
                "with the good points too: " + " | ".join(wrong)
            }
        self.save_points()
        return {"finished": True}

    def _left_out(self):
        """The problems in the text and the contradicted claims that no point names."""
        named = {code for point in self.points for code in point["based_on"]}
        return [
            code
            for code, found in self.findings.items()
            if code not in named
            and (
                found.get("verdict") in GUILTY
                or (self.kinds[code] == "passage" and found["score"] >= jev.SURE)
            )
        ]

    def save_points(self):
        """Saves the summary. Serious findings that the agent left out are named at its start."""
        points = []
        for point in self.points:
            codes = list(point["based_on"])
            for quote in point["quotes"]:
                same = (c for c, f in self.findings.items() if c[0] == "Q" and f == quote)
                codes.append(next(same, None) or self.save("Q", "quote", quote))
            points.append({"text": point["text"], "based_on": codes})
        if left := self._left_out():
            found = [self.findings[code] for code in left]
            names = [
                f.get("title") or f"a claim that does not fit: {f['statement']}" for f in found
            ]
            points.insert(0, {"text": f"Look at these first: {'; '.join(names)}", "based_on": left})
        self.points = points
        store.save_points(self.db, self.number, points)


def _brief(finding):
    """A finding without the parts that only matter for the page."""
    return {k: v for k, v in finding.items() if k not in ("scores", "place", "closest", "score")}


def _told(name, given):
    if name == "read_section":
        return f"Reads {given['section']}, part {given['part']}"
    if name == "search_filing":
        return f"Searches for: {given['words']}"
    if name == "check_claims":
        return f"Checks {len(given['claims'])} claims"
    if name == "explain_sign":
        return f"Looks at warning sign {given['code']}"
    if name == "save_dependencies":
        return f"Notes {len(given['links'])} things the company depends on"
    return "Writes the summary"


def _outcome(name, result):
    if name == "check_claims":
        parts = []
        for one in result:
            parts.append(
                f"{one['code']} {one['verdict']}" if "code" in one else f"✗ {one['refused']}"
            )
        return "; ".join(parts)
    if name == "save_dependencies":
        return "; ".join(
            f"{r['code']} {r['name']}" if "code" in r else f"✗ {r['name']}: {r['refused']}"
            for r in result
        )
    if isinstance(result, dict) and "refused" in result:
        return f"✗ {result['refused']}"
    return ""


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
        for kind, text in _work(db, number, company, filing, before, brain, judge, sec, limit):
            store.save_step(db, number, kind, text)
            yield kind, text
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
    case = Case(db, number, company, filing, numbers, brain, judge)
    yield "step", f"Took {len(numbers.years)} reported numbers for {len(numbers.ends)} years"

    signs, unusable = figures.warning_signs(numbers, earlier, company["sic"])
    for sign in signs:
        case.open_signs.add(case.save("S", "sign", sign))
    for title in unusable:
        case.save("M", "missing", {"title": title})
    yield "step", f"Warning signs in the numbers: {len(signs)}"

    for name, one in _search_text(company, filing, judge):
        if one["score"] < jev.SURE:
            name = f"Possibly: {name[0].lower()}{name[1:]}"
        case.save("T", "passage", {"title": name, **one})
    found = sum(kind == "passage" for kind in case.kinds.values())
    yield "step", f"Searched the text for {len(jev.CHECKS)} known problems and found {found}"

    if before:
        for letter, kind, risks in _changes(filing, before, judge):
            for risk in risks:
                case.save(letter, kind, risk)
            yield "step", f"{'New' if kind == 'new' else 'Dropped'} risks: {len(risks)}"

    system = SYSTEM.format(claims=ENOUGH_CLAIMS, at_once=AT_ONCE, period=filing.period)
    toolbox = tools(filing, numbers)
    messages = [{"role": "user", "content": _briefing(company, filing, numbers, unusable, case)}]
    for turn in range(MAX_TURNS):
        if brain.spent + judge.spent >= limit:
            case.save_points()
            raise LumosError(
                f"Stopped at your limit of ${limit:.2f}. What was found so far is saved."
            )
        response = brain.reply(system, toolbox, messages)
        if response.stop_reason == "max_tokens":  # half a tool call cannot be used
            messages.append({"role": "user", "content": "Your answer was cut off. Send less."})
            continue
        for block in response.content:
            said = {"thinking": "thinking", "text": "text"}.get(block.type)
            if said and (words := getattr(block, said).strip()):
                yield "thought", words
        messages.append({"role": "assistant", "content": response.content})
        calls = [block for block in response.content if block.type == "tool_use"]
        if not calls:
            messages.append({"role": "user", "content": "Go on, and call finish at the end."})
            continue
        answers = []
        for call in calls:
            yield "tool", _told(call.name, call.input)
            result = getattr(case, call.name)(**call.input)
            if outcome := _outcome(call.name, result):
                yield "result", outcome
            content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
            answers.append({"type": "tool_result", "tool_use_id": call.id, "content": content})
            if call.name == "finish" and result.get("finished"):
                return
        if turn >= WRAP_UP or brain.spent + judge.spent >= NEARLY_SPENT * limit:
            case.sent_back = True  # finish is accepted now, whatever is still open
            answers.append({"type": "text", "text": "Time is nearly up. Call finish now."})
        messages.append({"role": "user", "content": answers})
    case.save_points()
    raise LumosError("The agent did not finish in time. What was found so far is saved.")


def _search_text(company, filing, judge):
    jobs = []
    for name, (pattern, *question) in jev.CHECKS.items():
        for passage in filing.passages(pattern):
            material = {
                "company": company["name"],
                "year_end": filing.period,
                "before": passage["before"],
                "passage": passage["text"],
            }
            jobs.append((name, passage, (material, {"yes": question})))
    best = {}
    answers = judge.ask([job for *_, job in jobs])
    for (name, passage, _), answer in zip(jobs, answers, strict=True):
        if answer["yes"] >= 0.5 and answer["yes"] > best.get(name, {"score": 0})["score"]:
            best[name] = {
                "quote": passage["text"],
                "section": passage["section"],
                "score": answer["yes"],
            }
    return best.items()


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
