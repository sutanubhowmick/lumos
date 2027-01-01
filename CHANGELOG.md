# Changelog

## 0.2.0

Lumos now also reads what a company filed after its annual report:

- the numbers of the newest 10-Q next to the same months a year earlier, with the same warning signs
- what became of the main findings of the annual report: got worse, still true, resolved, unclear
  or no news
- the events from the 8-Ks since then, the serious ones first
- the report says how up to date it is

Changed:

- No gross profit is worked out any more for companies that also pay medical or insurance claims,
  such as UnitedHealth and CVS. It counted only the cost of the goods they sell and was far too high.
- An amount at the end of the year, such as debt, is no longer held against a sentence about the
  whole year. Lumos wrongly called such a claim of Gilead contradicted.
- Reports made with 0.1.0 stay readable. Investigate a company again to add the newer filings.

## 0.1.0

First release. Lumos reads the newest 10-K of a US company and reports:

- claims by management, each tested against evidence from the same filing
- warning signs in the numbers and known problems in the text
- risk factors that are new or gone since the 10-K of the year before
- what the company depends on
