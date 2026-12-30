"""Everything Lumos downloads from the SEC: a company, its 10-K filings and its numbers."""

import os
import re
import time

import requests

from lumos import LumosError
from lumos.filing import Filing, to_text

DATA = "https://data.sec.gov"
ARCHIVES = "https://www.sec.gov/Archives/edgar/data"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
WAIT = 0.12  # seconds between requests: the SEC allows ten a second
SHORT = 5_000  # letters; a shorter discussion section only points to another place


class Edgar:
    """Asks the SEC politely: one request at a time, with your name in every request."""

    def __init__(self, user_agent):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = user_agent

    def get(self, url):
        time.sleep(WAIT)
        try:
            response = self.session.get(url, timeout=60)
        except requests.RequestException as error:
            raise LumosError(f"The SEC could not be reached ({type(error).__name__}).") from error
        if response.status_code == 403:
            raise LumosError(
                "The SEC refused the request. Check that SEC_USER_AGENT in your .env file "
                "holds your real name and email address."
            )
        if not response.ok:
            raise LumosError(f"The SEC answered {response.status_code} for {url}")
        return response

    def company(self, ticker):
        """Returns the company's number at the SEC, its name, industry code and list of filings."""
        wanted = ticker.strip().upper().replace(".", "-")
        for entry in self.get(TICKERS_URL).json().values():
            if entry["ticker"] == wanted:
                break
        else:
            raise LumosError(f"The SEC has no company with the ticker {wanted}.")
        cik = entry["cik_str"]
        about = self.get(f"{DATA}/submissions/CIK{cik:010d}.json").json()
        return {
            "ticker": wanted,
            "cik": cik,
            "name": entry["title"],
            "sic": int(about.get("sic") or 0),
            "industry": about.get("sicDescription") or "",
            "filings": about["filings"],
        }

    def annual_reports(self, company, count=2):
        """The newest 10-K filings, newest first, without their text."""
        found = _pick(company["filings"]["recent"], "10-K")
        for older in company["filings"]["files"]:
            if len(found) >= count:
                break
            found += _pick(self.get(f"{DATA}/submissions/{older['name']}").json(), "10-K")
        if not found:
            forms = set(company["filings"]["recent"]["form"])
            why = (
                "It files as a foreign company (form 20-F), which Lumos cannot read yet."
                if "20-F" in forms
                else "It may be new, or have changed its legal form and filed under an older name."
            )
            raise LumosError(f"{company['name']} has no 10-K at the SEC. {why}")
        return found[:count]

    def read(self, company, report):
        """Downloads one 10-K and returns it as a Filing."""
        folder = f"{ARCHIVES}/{company['cik']}/{report['accession'].replace('-', '')}"
        url = f"{folder}/{report['document']}"
        filing = Filing(to_text(self.get(url).text), url=url, **report)
        if len(filing.sections.get("Item 7", "")) < SHORT:
            # Some companies put the discussion and the statements into a separate exhibit.
            for name in self._exhibits(folder, report["accession"]):
                filing.add("Exhibit 13", to_text(self.get(f"{folder}/{name}").text))
        return filing

    def _exhibits(self, folder, accession):
        """The documents that the SEC's page about this filing marks as exhibit 13."""
        page = self.get(f"{folder}/{accession}-index.html").text
        rows = re.findall(r"<tr\b.*?</tr>", page, re.S | re.I)
        marked = (row for row in rows if re.search(r">\s*EX-13(\.\d+)?\s*<", row))
        links = (re.search(r'href="[^"]*/([^"/]+\.html?)"', row) for row in marked)
        return [link[1] for link in links if link]

    def facts(self, company):
        """Every number the company has reported in machine-readable form (XBRL)."""
        return self.get(f"{DATA}/api/xbrl/companyfacts/CIK{company['cik']:010d}.json").json()


def _pick(listing, form):
    rows = zip(
        listing["form"],
        listing["accessionNumber"],
        listing["primaryDocument"],
        listing["reportDate"],
        listing["filingDate"],
        strict=True,
    )
    return [
        {"accession": accession, "document": document, "period": period, "filed": filed}
        for name, accession, document, period, filed in rows
        if name == form and document
    ]


def connect(env_file=".env"):
    """The SEC wants to know who is asking, so this needs your name and email address."""
    from dotenv import dotenv_values

    name = os.environ.get("SEC_USER_AGENT") or dotenv_values(env_file).get("SEC_USER_AGENT")
    if not name:
        raise LumosError(
            "The SEC asks every program for a name and an email address. Put a line "
            "SEC_USER_AGENT=Your Name you@example.com into a file named .env in the folder you "
            "are in."
        )
    return Edgar(name)
