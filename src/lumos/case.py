"""What the agent can rely on, whichever filing it reads: its findings, its tools, and the talk.

The agent (Claude Haiku) decides what to read, what to check and which leads to follow. It cannot
decide what is true: a quote is only saved if it is in the filing word for word, every score comes
from Jev, every number comes from the filing's own data, and a point of the summary is only kept
if the saved findings back it up.
"""

import json
import re

from lumos import LumosError, figures, jev, store

GUILTY = ("contradicted", "told nearby")  # only these let the summary say the company is wrong
CODES = re.compile(  # "(C6, S2)" in a text
    r"\s*[(\[](?:[CSTMNGDQELPU]\d+(?:,\s*|\s+and\s+)?)+[)\]]"
)
NEARLY_SPENT = 0.8  # from this share of the limit on, the agent is told to finish


def tool(name, description, **properties):
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": obj(properties),
    }


def obj(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def text(description):
    return {"type": "string", "description": description}


def many(items, description):
    return {"type": "array", "items": items, "description": description}


def reading_tools(filing, what):
    return [
        tool(
            "read_section",
            f"Read one part of a section of {what}.",
            section={"type": "string", "enum": list(filing.sections)},
            part={"type": "integer", "description": "Which part, starting at 1"},
        ),
        tool(
            "search_filing",
            f"Find the places in {what} that hold the most of the given words.",
            words=text("A few words that would stand in the passage"),
        ),
    ]


EXPLAIN_SIGN = tool(
    "explain_sign",
    "Save what the company itself says about a warning sign.",
    code=text("The code of the warning sign, such as S1"),
    quote=text("The explanation, copied exactly, or an empty text if there is none"),
)


def finish_tool(how_many):
    point = obj(
        {
            "text": text("One idea in at most 45 words. Only what the findings and numbers say"),
            "based_on": many(text("A code such as C3 or S1"), "The findings it rests on"),
            "quotes": many(
                text("One or two sentences copied exactly from the filing"),
                "For facts in the text that no finding holds, at most three, or empty",
            ),
        }
    )
    return tool(
        "finish",
        "End the investigation with a summary.",
        points=many(point, f"{how_many} points, the most important first"),
    )


class Case:
    """What was found, and the tools that do not depend on the kind of filing."""

    sign = "sign"  # the kind of warning signs this case explains
    explains = jev.EXPLAINS
    since = False  # whether the summary is about the time after the annual report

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

    def of_kind(self, *kinds):
        return {code: data for code, data in self.findings.items() if self.kinds[code] in kinds}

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
            "place": [start, end],
            **self.filing.source(start),
        }, None

    # ---- what a kind of case adds

    def undone(self):
        """What the agent still has to do before it may finish, as one sentence, or nothing."""
        return ""

    def reported(self):
        """The reported numbers that a point may use."""
        return self.numbers.table()

    def rests_on(self, codes):
        """The findings that stand behind a point that names these."""
        return codes

    def objection(self, codes, quotes):
        """Why a point with these codes and quotes cannot stay, if there is a reason."""
        return ""

    def headline(self, code):
        """A serious finding in a few words, for the line that names what was left out."""
        found = self.findings[code]
        return found.get("title") or f"a claim that does not fit: {found['statement']}"

    def left_out(self):
        """Serious findings that no point of the summary names."""
        return []

    # ---- the tools

    def read_section(self, section, part):
        return self.filing.read(section, part)

    def search_filing(self, words):
        return self.filing.search(words) or "Nothing found. Try fewer or other words."

    def explain_sign(self, code, quote):
        if code not in self.findings or self.kinds[code] != self.sign:
            return {"refused": f"There is no warning sign {code} to explain."}
        sign = self.findings[code]
        if not quote.strip():
            sign |= {"explained": False}
        else:
            found, problem = self.exact(quote)
            if problem:
                return {"refused": f"The quote is {problem}."}
            job = {"sign": f"{sign['title']}. {sign['text']}", "quote": found["text"]}
            if self.judge.ask([(job, self.explains)])[0]["explains"] < jev.SURE:
                return {
                    "refused": "This does not say what caused the sign. Look further, or send an "
                    "empty quote if the filing does not say."
                }
            sign |= {"explained": True, "quote": found["text"], **source(found)}
        self.put(code, self.sign, sign)
        self.open_signs.discard(code)
        return {"saved": code}

    def finish(self, points):
        if not self.sent_back and (undone := self.undone()):
            self.sent_back = True
            return {
                "refused": f"Not yet. {undone} Go on, and call finish again when this is done or "
                "cannot be done."
            }
        self.tries += 1
        self.points, wrong, jobs = [], [], []
        for point in points:
            words = CODES.sub("", point["text"])
            found = [self.exact(quote, 1_000) for quote in point["quotes"]]
            # a reported number needs no code: all of them stand behind every point
            named = [c.removeprefix("figures:") for c in point["based_on"]]
            codes = self.rests_on([c for c in named if c not in figures.LABELS])
            unknown = [c for c in codes if c not in self.findings]
            if unknown:
                wrong.append(f"No such findings: {unknown}. Point: {words}")
            elif problem := next((why for _, why in found if why), None):
                wrong.append(f"One of its quotes is {problem}. Point: {words}")
            elif problem := self.objection(codes, point["quotes"]):
                wrong.append(f"{problem} Point: {words}")
            else:
                quotes = [{"quote": q["text"], **source(q)} for q, _ in found]
                material = {
                    "point": words,
                    "saved": [brief(self.findings[c]) for c in codes] + quotes,
                    "reported_numbers": self.reported(),
                }
                jobs.append((words, codes, quotes, material))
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
        if left := self.left_out():
            wrong.append(f"Serious findings that no point names: {', '.join(left)}")
        if wrong and self.tries < 3:
            return {
                "refused": "Not finished. Put these points right and send the whole list again, "
                "with the good points too: " + " | ".join(wrong)
            }
        self.save_points()
        return {"finished": True}

    def named(self):
        return {code for point in self.points for code in point["based_on"]}

    def save_points(self):
        """Saves the summary. Serious findings that the agent left out are named at its start."""
        points = []
        for point in self.points:
            codes = list(point["based_on"])
            for quote in point["quotes"]:
                same = (c for c, f in self.findings.items() if c[0] == "Q" and f == quote)
                codes.append(next(same, None) or self.save("Q", "quote", quote))
            points.append({"text": point["text"], "based_on": codes})
        if left := self.left_out():
            names = "; ".join(self.headline(code) for code in left)
            points.insert(0, {"text": f"Look at these first: {names}", "based_on": left})
        self.points = points
        store.save_points(self.db, self.number, points, self.since)


def known_problems(company, filing, judge, checks, more=None):
    """Searches a filing for known problems. Returns name -> the passages that tell of it.

    `checks` are the questions of jev.CHECKS, and `more` is something Jev has to know for them.
    """
    jobs = []
    for name, (pattern, *question) in checks.items():
        for passage in filing.passages(pattern):
            if passage.get("url", filing.url) != filing.url:
                continue  # events have their own list
            material = {
                "company": company["name"],
                "year_end": filing.period,
                "before": passage["before"],
                "passage": passage["text"],
            }
            jobs.append((name, passage, (material | (more or {}), {"yes": question})))
    found = {}
    answers = judge.ask([job for *_, job in jobs])
    for (name, passage, _), answer in zip(jobs, answers, strict=True):
        if answer["yes"] >= 0.5:
            one = {"quote": passage["text"], **source(passage), "score": answer["yes"]}
            found.setdefault(name, []).append(one)
    return {name: sorted(all_, key=lambda p: -p["score"]) for name, all_ in found.items()}


def flag(name, score):
    """The title of a known problem, which says so when Jev is not sure."""
    return name if score >= jev.SURE else f"Possibly: {name[0].lower()}{name[1:]}"


def source(found):
    """Where a quote stands, for the page."""
    return {key: found[key] for key in ("section", "url") if key in found}


def brief(finding):
    """A finding without the parts that only matter for the page."""
    hidden = ("scores", "place", "closest", "score", "url")
    return {k: v for k, v in finding.items() if k not in hidden}


def converse(case, system, toolbox, briefing, limit, turns, wrap_up):
    """Lets the agent work until it has finished. Yields (kind, text) for every step.

    From turn `wrap_up` on, or when the money runs low, it is told to finish.
    """
    brain, judge = case.brain, case.judge
    messages = [{"role": "user", "content": briefing}]
    for turn in range(turns):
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
            yield "tool", told(call.name, call.input)
            result = getattr(case, call.name)(**call.input)
            if said := outcome(result):
                yield "result", said
            content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
            answers.append({"type": "tool_result", "tool_use_id": call.id, "content": content})
            if call.name == "finish" and result.get("finished"):
                return
        if turn >= wrap_up or brain.spent + judge.spent >= NEARLY_SPENT * limit:
            case.sent_back = True  # finish is accepted now, whatever is still open
            answers.append({"type": "text", "text": "Time is nearly up. Call finish now."})
        messages.append({"role": "user", "content": answers})
    case.save_points()
    raise LumosError("The agent did not finish in time. What was found so far is saved.")


def told(name, given):
    """What the agent does now, in words."""
    if name == "read_section":
        return f"Reads {given['section']}, part {given['part']}"
    if name == "search_filing":
        return f"Searches for: {given['words']}"
    if name == "check_claims":
        return f"Checks {len(given['claims'])} claims"
    if name == "follow_up":
        return f"Follows up on {', '.join(one['code'] for one in given['findings'])}"
    if name == "explain_sign":
        return f"Looks at warning sign {given['code']}"
    if name == "save_dependencies":
        return f"Notes {len(given['links'])} things the company depends on"
    return "Writes the summary"


def outcome(result):
    """What came of it, in words. Texts that were read are not repeated."""
    if isinstance(result, dict):
        return f"✗ {result['refused']}" if "refused" in result else ""
    if isinstance(result, str) or any("text" in one for one in result):
        return ""
    return "; ".join(
        f"✗ {one.get('name', '')} {one['refused']}".replace("  ", " ")
        if "refused" in one
        else f"{one['code']} {one.get('verdict') or one['name']}"
        for one in result
    )
