# Lumos

Lumos checks what a public company says in its annual report against the record, and what has
happened since.

Give it a stock ticker. An agent (Claude Haiku) reads the company's newest annual report (10-K)
from the SEC, picks claims that can be tested, and looks for evidence in the same filing. A second
model (Jev) scores each claim against that evidence. Then the agent reads the newest quarterly
report (10-Q) and the event reports (8-K) filed since, and follows up on what it found. You get a
report in your browser where every finding comes with a quote from the filing.

> **Lumos is a research tool and gives no investment advice.** It does not predict anything and
> does not say whether a share is worth buying.

## What you get

- **What has happened since.** An annual report can be almost a year old when you read it. Lumos
  puts the numbers of the newest 10-Q next to the same months a year earlier and runs the same
  warning rules on them. It follows up on its main findings in the newer filings, and gives each a
  result: *got worse*, *still true*, *resolved*, *unclear*, or *no news*. And it lists the events
  the company had to report within days, such as a new finance chief, job cuts or a change of
  auditor, with the serious ones first.
- **Claims against evidence.** Twenty to thirty claims by management, each with the quote, the
  evidence, the scores and one of five results: *supported*, *contradicted*, *told nearby* (the
  sentence does not fit the evidence, but the text around it gives the reader the facts),
  *unclear*, or *no data* (the filing holds nothing to test it with).
- **Red flags.** Fixed rules look at the numbers (for example profit that did not turn into cash),
  and the text is searched for nine known problems, such as weak controls or open investigations.
  For each warning sign the agent looks for the company's own explanation. A problem that Jev is
  less sure about is marked "possibly". Checks that could not be made because a number is missing
  are listed too.
- **What changed.** Risk factors that are new since last year's 10-K, and those that are gone.
- **What the company depends on.** A map of customers, suppliers, lenders, products and places.
- **How it worked.** Every step of the agent, live while it runs and saved afterwards.

Everything is saved in one SQLite file, `lumos.db`, in the folder you work from.

## Install

You need Python 3.11 or newer.

```bash
pip install lumos-agent
```

## Set up

Put three lines into a file named `.env` in the folder you work from:

```
ANTHROPIC_API_KEY=your-anthropic-key
TYPESAFE_API_KEY=your-typesafe-key
SEC_USER_AGENT=Your Name you@example.com
```

The first key is from the [Claude Console](https://platform.claude.com/), the second from
[TypeSafe](https://typesafe.ai). The SEC asks every program for a name and an email address, and
gives its data for free. Never commit this file.

## Use

```bash
lumos app
```

This prints an address, usually http://localhost:8501. Open it in your browser to start
investigations and read them. Only your own computer can reach the page. To work in the terminal:

```bash
lumos investigate KO
```

One investigation takes five to fifteen minutes. In our tests it cost between $0.05 and $0.60, nearly
all of it for Claude. It stops at $1.00 unless you change that with `--limit`, and what it found
until then is saved.

## How it avoids making things up

Language models invent quotes and numbers. Lumos does not rely on asking them not to:

- A quote is only saved if the filing holds it word for word. This is checked by code.
- Numbers come from the filing's own machine-readable data (XBRL), not from a model.
- Scores come only from Jev, which cannot write text. The agent sees them and cannot change them.
- A claim that Jev calls contradicted gets up to three more looks by Claude, in conversations of
  their own, which search the text around it for an innocent explanation. The mildest result counts.
- A point of the summary is only kept if Jev finds it backed by the findings and quotes it names
  and the reported numbers. It may only doubt the company where a claim was contradicted.
- A serious finding cannot vanish: if the summary leaves one out, Lumos adds a line that names it.
- A quarterly report often repeats old cases, with hardly a word changed. Sentences that the annual
  report already had do not count as news, so an old fine does not look like a case that got worse.

## How well it works

We measured this before the releases, on filings of large US companies:

| Check | Result |
|---|---|
| Quotes and evidence in finished reports that stand in the filing word for word | all of them |
| Reported numbers that also stand in the printed filing (17 companies) | 849 of 854, the other 5 are gross profits that Lumos works out and labels as such |
| The same for the numbers of the newest 10-Q (22 companies) | 1,312 of 1,328, the other 16 are gross profits too |
| What became of a finding, in 91 test cases with a known answer | 88 right, 2 unclear, 1 refused. None was wrongly called worse or resolved |
| Made-up claims about real numbers, judged by Jev | 490 of 496 right, the other 6 came out as unclear |
| Harder made-up claims, true ones called contradicted | 0 of 36 |
| Harder made-up claims, false ones found | 8 of 12, the other 4 came out as unclear |
| Summary points with one number changed that got through | 0 of 47 |

Two things to keep in mind. These are tests with claims we wrote, and some wordings were improved
on the same kind of cases, so expect less on new ones. And Lumos is careful by design: on real
reports nearly every claim ends as supported, unclear or no data, and "contradicted" is rare. The
red flags, the changes and the summary are where most of the useful findings are.

## What it cannot do

- **It can be wrong.** A verdict is a judgment by a model. The summary is written by a model too,
  and can mix up two similar numbers: in one of our tests it gave Boeing's gain from all disposals
  as the gain from one sale. Read the quote and the evidence before you rely on either.
- **It only knows what the company files.** It cannot find what a company leaves out, and
  "supported" means that the filing agrees with itself, not that the filing is true.
- **"No news" does not mean that a problem is over.** A 10-Q only has to tell what has changed, and
  its numbers are not audited. Of several 10-Qs since the annual report, Lumos reads the newest.
- **"Got worse" can be a small step.** Lumos does not weigh how much a change matters: it gave this
  result to a tax rate of Microsoft that went from 19% to 20%. Look at the quote.
- It does not read exhibits (the press releases attached to an 8-K, for example), share sales by
  insiders, news or court records. It cannot read companies that file as foreign ones (form 20-F),
  or that moved to a new legal entity without a 10-K of its own yet.
- For banks and insurers it skips the rules about cash flow and working capital, which mean
  something else there.
- Two runs on the same company can pick different claims and different dependencies.

## Privacy

Lumos sends parts of the public filing to Anthropic and TypeSafe, and your SEC_USER_AGENT to the
SEC. It collects nothing and sends nothing to its author.

## License

Apache-2.0
