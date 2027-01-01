"""Everything Lumos asks Jev. Jev answers each question with a number from 0 to 1.

Jev cannot write, so it can never make up a quote or a number: it only judges what it is shown.
"""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor

from lumos import LumosError

MODEL = "jev-1.16.0"  # always one exact version, so the same question gets the same kind of answer
PRICE = 0.042 / 1_000_000  # dollars per input token; answers are free
AT_ONCE = 8  # requests at the same time
WORSE = 0.8  # the same for saying that something got worse since the annual report
SAME = 0.6  # newer text only counts as news about a finding above this
SURE = 0.7  # a claim is only called contradicted above this: a false accusation is the worst error

# Each question: what is asked, when the answer is yes, when it is no.
CLAIM = {
    "enough": (
        "Do `company_totals` and `passages` contain what is needed to check `claim`?",
        "They give the same measure that `claim` is about, for the same part of the company and "
        "the same period",
        "They are about something else. `company_totals` is about the whole company only, so it "
        "cannot check a claim about one segment, product, region, program or adjusted measure. "
        "Or `claim` is an opinion or a hope that no record can check",
    ),
    "agrees": (
        "Do `company_totals` and `passages` show that `claim` is true?",
        "The numbers or facts in them say the same as `claim`, allowing for rounding",
        "They say something different, or they do not cover what `claim` says",
    ),
    "conflicts": (
        "Do `company_totals` or `passages` show that `claim` is wrong?",
        "A number, a direction or a fact about exactly the same thing as `claim`, with the same "
        "measure, the same part of the company and the same period, cannot be true together with "
        "`claim`",
        "They agree with `claim`, do not cover it, or differ only because they are about the "
        "whole company while `claim` is about a part of it, or because they measure something "
        "else, so that both can be true",
    ),
}
SAME_MEANING = {
    "same": (
        "Does `quote` say what `statement` says?",
        "Everything in `statement` is said by `quote`. `statement` may name the company, the "
        "subject or the year where `quote` leaves them out, and may cover only one part of it",
        "`statement` adds or changes something, or leaves out words of `quote` that limit or "
        "soften what the company says",
    )
}
EXPLAINS = {
    "explains": (
        "Does `quote` give a reason for `sign`?",
        "It says what caused exactly this, in the year of the report",
        "It only repeats the numbers, is about a part of the company or another matter, or speaks "
        "of what may happen or usually happens",
    )
}
DOUBTS = {
    "doubts": (
        "Does `point` say or suggest that a statement or a number of the company is wrong?",
        "It says that what the company states does not match, does not add up, cannot be right, "
        "is contradicted or is an open question",
        "It reports facts, puts facts or numbers next to each other, warns of a risk, or says that "
        "the filing gives no figure for something",
    )
}

BACKED = {
    "backed": (
        "Do `saved` and `reported_numbers` back up everything that `point` says?",
        "Each fact and number in `point` can be found in them or worked out from them",
        "`point` holds a fact, a number, a cause or a judgment that is not in them, or that "
        "differs from them, or it leaves out a limit that changes what the company said",
    )
}
DEPENDS = {
    "depends": (
        "Does `quote` say that `company` depends on `name`?",
        "It gives a large share for `name`, says that the company relies on `name` or uses it to "
        "make, sell or pay for its products, or says that losing `name` or trouble there would "
        "hurt the company",
        "It only mentions `name`, or is about a rival, a danger in general or another company, or "
        "`name` is a general word such as suppliers, partners or third parties without a share",
    )
}
# What became of a finding of the annual report, judged by what the company filed later.
FOLLOWS = {
    "same": (
        "Are `newer_text` and `newer_numbers` about the same matter as `finding`?",
        "They are about the same problem, case, risk, measure, product, customer or cause, at a "
        "later time",
        "They are about another matter or another part of the company, or only about such matters "
        "in general",
    ),
    "worse": (
        "Do `newer_text` and `newer_numbers` show that the matter in `finding` became worse for "
        "the company?",
        "A problem grew or had new bad consequences, or something that went well or was growing "
        "according to `finding` now goes less well, grows more slowly or falls",
        "It stayed as it was, went better, or they do not show how it changed. Or `finding` is "
        "about something that was done once, such as a sale or a purchase, or about costs that "
        "rise because the company sells more or grows",
    ),
    "over": (
        "Does `newer_text` say that the problem in `finding` is over?",
        "The problem was settled, repaired, paid, dismissed, withdrawn or ended, and nothing of it "
        "is left open",
        "A part of it is still open, it is only expected to end, or `finding` is not about a "
        "problem",
    ),
    "still": (
        "Do `newer_text` and `newer_numbers` show that what `finding` says is still so?",
        "The same problem, risk, dependence, growth or cause is there in the newer months too",
        "It ended, turned around, or they do not show whether it is still so",
    ),
}
EVENT = {
    "serious": (
        "Does `event` tell of trouble or of a big change at `company`?",
        "The chief executive, the finance chief or another top officer leaves, retires or is "
        "replaced, a director leaves because of a disagreement, or the company tells of a lawsuit, "
        "an investigation, a fine, a recall, an accident, an attack, a loss, a default, a lost "
        "contract, job cuts, or of a merger or the purchase, sale or closing of a large business, "
        "even if it is only planned",
        "It is routine: results or a presentation were published, loans or bonds were arranged, "
        "a dividend or a buyback was set, shareholders voted, pay was decided, somebody who only "
        "sits on the board was elected or leaves in the normal way, or an agreement was renewed",
    )
}
NEW_RISK = {
    "new": (
        "Does `paragraph` tell the reader something that `last_year` does not?",
        "It names an event, a problem, a rule, a product, a place or a danger that `last_year` "
        "does not mention",
        "It says the same as `last_year` in other words, in another order, or with only the dates "
        "and amounts brought up to date",
    ),
    "specific": (
        "Is `paragraph` about something particular to this company?",
        "It names something that happened to this company, or that it did, owns, sells or plans, "
        "and how that could hurt it",
        "It is a general warning that almost any company could print",
    ),
}
GONE_RISK = {
    "new": (
        "Did `paragraph`, from last year's report, tell the reader something that `this_year` "
        "does not?",
        "It named an event, a problem, a rule, a product, a place or a danger that `this_year` "
        "does not mention",
        "`this_year` says the same in other words, in another order, or with only the dates and "
        "amounts brought up to date",
    ),
    "specific": NEW_RISK["specific"],
}

# Things that every filing is searched for: where to look, and what Jev decides about each place.
# Jev also reads the text `before` a passage, which often says that a list is only about dangers.
CHECKS = {
    "Doubt whether the company can stay in business": (
        r"substantial doubt|going concern",
        "Does `passage` say that there is substantial doubt whether this company can stay in "
        "business?",
        "It says that such doubt exists for this company now",
        "It says there is no such doubt, explains a rule, or is about another company or about "
        "what could happen one day",
    ),
    "Weak controls over the accounts": (
        r"material weakness|not effective|ineffective",
        "Does `passage` say that this company had a material weakness in its controls over "
        "financial reporting in the year of this report?",
        "It says that a material weakness was found, still exists, or is being repaired",
        "It says the controls worked, explains the term, or warns that a weakness could be found",
    ),
    "Mistakes corrected in earlier accounts": (
        r"\brestate(?:d|ment)",
        "Does `passage` say that this company corrected mistakes in accounts it had published?",
        "It says that earlier accounts held errors and were or will be corrected",
        "Something was restated for another reason, such as a share split, a new rule, new "
        "segments or a contract that is called restated, or it is only a warning",
    ),
    "Few customers bring in much of the revenue": (
        r"customers?\b.{0,250}\b\d+(?:\.\d+)?%|\d+% or more.{0,120}customers?",
        "Does `passage` say that one customer, or a few, bring in 10% or more of this company's "
        "revenue?",
        "It gives a share of 10% or more for a single customer or for a few customers",
        "It says that no customer is that large, or is about something else, such as groups of "
        "customers, regions or products",
    ),
    "An authority is investigating the company": (
        r"subpoena|investigat|grand jury|Department of Justice|civil investigative demand",
        "Does `passage` say that an authority is investigating this company or has taken it to "
        "court?",
        "It names or describes an investigation, a subpoena or a case by a government or a "
        "regulator that is open now",
        "It is a general warning, a routine tax audit, is closed, says that nothing is open, or is "
        "about private lawsuits or other companies",
    ),
    "Conditions of a loan were broken": (
        r"covenant",
        "Does `passage` say that this company broke a condition of a loan or needed a waiver?",
        "It says that a condition was not met, or that lenders had to waive or change it",
        "It says that all conditions were met, lists them, or warns of what could happen",
    ),
    "Assets lost their value": (
        r"impairment (?:charge|loss)|write[- ]?(?:down|off)|written (?:down|off)",
        "Does `passage` say that this company wrote down assets in the year of this report?",
        "It gives an amount or names assets that were written down in the year that ended on "
        "`year_end`",
        "It explains how the company tests for this, says that nothing was written down, is "
        "about an earlier year, or is only a warning",
    ),
    "Attackers got into the company's systems": (
        r"cyber|unauthorized access|data breach|ransomware",
        "Does `passage` say that attackers got into this company's systems or data?",
        "It says that attackers did get in, that data was taken, or that an attack stopped this "
        "company's work",
        "It says only that attacks are tried, as at every company, lists what could happen, "
        "describes defenses, or is about another company",
    ),
    "Jobs were cut or parts were closed": (
        r"restructuring|workforce reduction|headcount reduction|layoffs?|severance",
        "Does `passage` say that this company is cutting jobs or closing parts of its business?",
        "It describes a plan or charges for this company in the year of this report",
        "It is a definition, a warning, or about an earlier year or another company",
    ),
}


def in_months(questions):
    """The same questions about the months of a 10-Q in place of a year."""
    words = {
        "in the year of this report": "in the `months` up to `year_end`",
        "in the year that ended on `year_end`": "in the `months` up to `year_end`",
        "in the year of the report": "in the months that `sign` is about",
        "about an earlier year": "about an earlier time",
    }

    def changed(part):
        for a_year, months in words.items():
            part = part.replace(a_year, months)
        return part

    return {name: tuple(changed(part) for part in parts) for name, parts in questions.items()}


LATER_CHECKS = in_months(CHECKS)


class Jev:
    """Asks many questions at once, saves every answer, and counts what they cost."""

    def __init__(self, client, db):
        self.client, self.db = client, db
        self.tokens = self.asked = self.reused = 0

    @property
    def spent(self):
        return self.tokens * PRICE

    def ask(self, jobs):
        """`jobs` is a list of (what Jev reads, questions). Returns the answers in that order."""
        marks = [_mark(*job) for job in jobs]
        answers = {}
        for mark in set(marks):
            row = self.db.execute("SELECT answer FROM jev_answers WHERE question = ?", (mark,))
            if saved := row.fetchone():
                answers[mark] = json.loads(saved["answer"])
        self.reused += len(answers)
        todo = {m: job for m, job in zip(marks, jobs, strict=True) if m not in answers}
        problem = None
        with ThreadPoolExecutor(AT_ONCE) as pool:
            waiting = [(mark, pool.submit(self._send, *job)) for mark, job in todo.items()]
            with self.db:
                for mark, reply in waiting:
                    try:
                        answer, tokens = reply.result()
                    except Exception as error:  # keep the others: they are paid for
                        problem = problem or error
                        continue
                    answers[mark] = answer
                    self.tokens += tokens
                    self.asked += 1
                    self.db.execute(
                        "INSERT OR REPLACE INTO jev_answers VALUES (?, ?, ?)",
                        (mark, json.dumps(answer), tokens),
                    )
        if problem:
            raise _explain(problem) from problem
        return [answers[mark] for mark in marks]

    def _send(self, material, questions):
        from typesafe_sdk import Noul

        asked = {
            name: Noul(instructions=text, criteria={"true": yes, "false": no})
            for name, (text, yes, no) in questions.items()
        }
        result = self.client.system_one(material, asked, model=MODEL)
        answer = {name: round(float(result.answers[name].noul), 4) for name in questions}
        return answer, result.usage.input_tokens or 0


def verdict(answer):
    """What Jev's three answers about a claim mean together."""
    if answer["conflicts"] >= SURE and answer["conflicts"] > answer["agrees"]:
        return "contradicted"
    if answer["conflicts"] >= 0.5:
        return "unclear"
    if answer["enough"] < 0.5:
        return "no data"
    if answer["agrees"] >= 0.5:
        return "supported"
    return "unclear"


def follow_up(answer):
    """What Jev's answers about a finding and the newer filings mean together."""
    if answer["over"] >= SURE and max(answer["worse"], answer["still"]) < 0.5:
        return "resolved"
    if answer["worse"] >= WORSE:
        return "got worse"
    if answer["still"] >= 0.5:
        return "still true"
    return "unclear"


def _mark(material, questions):
    everything = json.dumps([MODEL, material, questions], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(everything.encode()).hexdigest()[:32]


def _explain(error):
    from typesafe_sdk import TypeSafeAuthenticationError, TypeSafeError

    if isinstance(error, TypeSafeAuthenticationError):
        return LumosError("TypeSafe did not accept your key. Check TYPESAFE_API_KEY.")
    if isinstance(error, TypeSafeError):
        return LumosError(
            f"Jev stopped answering ({type(error).__name__}: {str(error)[:200]}). "
            "The answers so far are saved, so the same command goes on from here."
        )
    return error


def connect(env_file=".env"):
    """A client with your key, from the environment or from a .env file."""
    from dotenv import dotenv_values
    from typesafe_sdk import TypeSafeClient

    key = os.environ.get("TYPESAFE_API_KEY") or dotenv_values(env_file).get("TYPESAFE_API_KEY")
    if not key:
        raise LumosError(
            "Your TypeSafe key was not found. Put a line TYPESAFE_API_KEY=... into a file named "
            ".env in the folder you are in."
        )
    return TypeSafeClient(api_key=key)
