"""Claude Haiku, the agent's brain: one conversation with tools, and what it costs."""

import json
import os

from lumos import LumosError

MODEL = "claude-haiku-5-5"
# Dollars per million tokens (input, output). A request with a long prompt costs more.
SHORT_PRICE, LONG_PRICE, LONG = (0.10, 0.50), (0.50, 2.50), 100_000
MILD = ["unclear", "told nearby", "contradicted"]  # verdicts of a second look, mildest first
LOOKS = 3  # all of them must agree before a claim is called contradicted
CACHE_WRITE, CACHE_READ = 1.25, 0.1  # as a share of the input price

SECOND_LOOK = """\
Someone says that a sentence in a company's annual report is contradicted by other numbers or \
facts in the same report. Accusing a company wrongly is a serious mistake, and so is letting a \
false sentence pass. Judge what the company wrote, which stands between >>> and <<< in `filing`. \
`claim` is only somebody's short version of it and may have lost something.

First, reader_is_told. Read the marked sentence to its end, and the text before and after it. Is \
the very fact that is held against the sentence already told there, in words or numbers, so that \
the company hides nothing from someone who reads the passage? Then answer true, even if the \
sentence is badly worded. Answer false if the reader would have to find that fact in another part \
of the report.

Second, both_true. Test each innocent explanation against the text, and do the arithmetic:
- the sentence stands in a paragraph, note or list about one group of things, and the evidence is \
about something outside that group
- the evidence is about the whole company and the sentence about a part of it, or the reverse
- the sentence explains one force among several. A cause can be larger than the whole change, \
because other things worked against it, even if the text does not name them
- it gives the size of a change, and the evidence gives the size of the thing itself
- it uses a measure that has no official definition, such as free cash flow, adjusted or organic \
numbers. Each company has its own formula, often explained on another page, so a number from \
another formula never makes it false, and you need not find the company's formula
- it is the sum of several lines, or one of several lines
- a rounded number: 8.7 billion may be written as 9 billion
- cash paid against cost charged, or gross against net
- another period or another date
- an amount on one day, such as debt or cash at the end of the year, against a sentence about the \
whole year. Interest is paid on the debt of every day, so debt that is lower at the year end never \
makes "higher debt balances" false, and you need not find the average
- with or without the share of minority owners
Answer true if one of them fits what is written. If you would have to invent facts to save the \
sentence, answer false.

In reason, say in one or two plain sentences what settles it, with the numbers, for a reader who \
has seen neither this list nor the first check."""
ANSWER = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "reader_is_told": {"type": "boolean"},
        "both_true": {"type": "boolean"},
    },
    "required": ["reason", "reader_is_told", "both_true"],
    "additionalProperties": False,
}


class Haiku:
    def __init__(self, client):
        self.client = client
        self.spent = 0.0
        self.read = self.reread = self.written = 0  # tokens: new, from the cache, answers

    def reply(self, system, tools, messages):
        """The next turn. The conversation so far is cached, so reading it again is cheap."""
        request = dict(
            model=MODEL,
            max_tokens=32_000,
            system=system,
            tools=tools,
            messages=messages,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": "medium"},
            cache_control={"type": "ephemeral"},
        )
        response = self._send(request)
        if response.stop_reason == "refusal":
            raise LumosError("Claude declined to go on with this filing.")
        return response

    def second_look(self, claim, filing, company_totals, passages):
        """Tests a claim that Jev calls contradicted, in conversations of their own.

        The verdict is unclear if there is an innocent explanation, and "told nearby" if the claim
        does not fit but the same passage gives the reader the facts. The mildest of three looks
        counts, because one look can go either way on a hard case.
        """
        case = {
            "claim": claim,
            "filing": filing,
            "numbers_for_the_whole_company": company_totals,
            "evidence_against_it": passages,
        }
        request = dict(
            model=MODEL,
            max_tokens=12_000,
            system=SECOND_LOOK,
            messages=[{"role": "user", "content": json.dumps(case, ensure_ascii=False)}],
            output_config={
                "effort": "high",
                "format": {"type": "json_schema", "schema": ANSWER},
            },
        )
        mildest = None
        for _ in range(LOOKS):
            look = self._look(request)
            if mildest is None or MILD.index(look["verdict"]) < MILD.index(mildest["verdict"]):
                mildest = look
            if mildest["verdict"] == MILD[0]:
                break
        return mildest

    def _look(self, request):
        response = self._send(request)
        if response.stop_reason != "end_turn":
            return {"verdict": "unclear", "reason": "The second look gave no answer."}
        answer = json.loads(next(b.text for b in response.content if b.type == "text"))
        verdict = "told nearby" if answer["reader_is_told"] else "contradicted"
        if answer["both_true"]:
            verdict = "unclear"
        return {"verdict": verdict, "reason": answer["reason"]}

    def _send(self, request):
        try:
            with self.client.messages.stream(**request) as stream:
                response = stream.get_final_message()
        except Exception as error:
            raise explain(error) from error
        self._count(response.usage)
        return response

    def _count(self, usage):
        stored = usage.cache_creation_input_tokens or 0
        reused = usage.cache_read_input_tokens or 0
        prompt = usage.input_tokens + stored + reused
        price_in, price_out = LONG_PRICE if prompt > LONG else SHORT_PRICE
        paid = usage.input_tokens + CACHE_WRITE * stored + CACHE_READ * reused
        self.spent += (paid * price_in + usage.output_tokens * price_out) / 1_000_000
        self.read += usage.input_tokens + stored
        self.reread += reused
        self.written += usage.output_tokens


def explain(error):
    import anthropic

    if isinstance(error, anthropic.AuthenticationError):
        return LumosError("Anthropic did not accept your key. Check ANTHROPIC_API_KEY.")
    if isinstance(error, anthropic.RateLimitError):
        return LumosError("Anthropic is limiting your requests. Wait a minute and try again.")
    if isinstance(error, anthropic.APIStatusError):
        return LumosError(f"Anthropic answered with an error: {error.message[:300]}")
    if isinstance(error, anthropic.APIConnectionError):
        return LumosError("Anthropic could not be reached. Check your connection.")
    return error


def connect(env_file=".env"):
    """A client with your key, from the environment or from a .env file."""
    import anthropic
    from dotenv import dotenv_values

    saved = dotenv_values(env_file)
    names = ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")
    key = next((k for n in names if (k := os.environ.get(n) or saved.get(n))), None)
    if not key:
        raise LumosError(
            "Your Anthropic key was not found. Put a line ANTHROPIC_API_KEY=... into a file named "
            ".env in the folder you are in."
        )
    return Haiku(anthropic.Anthropic(api_key=key))
