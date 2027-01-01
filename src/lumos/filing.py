"""Filings as text: their sections, a search, and a check that a quote really is in them."""

import html
import re
from functools import cached_property
from itertools import pairwise

PART = 40_000  # letters of a section the agent reads at a time

ITEMS = {
    "Item 1": "Business",
    "Item 1A": "Risk factors",
    "Item 1B": "Unresolved staff comments",
    "Item 1C": "Cybersecurity",
    "Item 2": "Properties",
    "Item 3": "Legal proceedings",
    "Item 4": "Mine safety",
    "Item 5": "Market for the shares, buybacks",
    "Item 6": "Selected data",
    "Item 7": "Management's discussion and analysis",
    "Item 7A": "Market risk",
    "Item 8": "Financial statements and notes",
    "Item 9": "Changes in accountants",
    "Item 9A": "Controls and procedures",
    "Item 9B": "Other information",
    "Item 9C": "Foreign jurisdictions that prevent inspections",
    "Item 10": "Directors and officers",
    "Item 11": "Executive pay",
    "Item 12": "Share ownership",
    "Item 13": "Related-party transactions",
    "Item 14": "Accountant fees",
    "Item 15": "Exhibits and schedules",
    "Item 16": "Summary",
    "Exhibit 13": "Annual report to shareholders",
    "Whole filing": "Everything, because the usual sections are missing or short",
}

# The sections of a 10-Q: what they hold, and the words in their headers. Both parts of a 10-Q have
# an item 1 and an item 2, so the number alone does not say which one it is.
QUARTER = {
    "Part I, Item 1": ("Financial statements and notes", r"financial statements|financial info"),
    "Part I, Item 2": ("Management's discussion and analysis", r"management|md&a"),
    "Part I, Item 3": ("Market risk", r"quantitative|market risk"),
    "Part I, Item 4": ("Controls and procedures", r"controls"),
    "Part II, Item 1": ("Legal proceedings", r"legal"),
    "Part II, Item 1A": ("Risk factors, often only the changed ones", r"risk factors"),
    "Part II, Item 2": ("Sales and buybacks of shares", r"unregistered|repurchase|purchases"),
    "Part II, Item 3": ("Missed payments on debt", r"default"),
    "Part II, Item 4": ("Mine safety", r"mine"),
    "Part II, Item 5": ("Other information", r"other information"),
    "Part II, Item 6": ("Exhibits", r"exhibit"),
}
OPENING = "Opening pages"

# What an 8-K can report, by the SEC's own numbers, in plain words.
EVENTS = {
    "1.01": "An important new contract",
    "1.02": "An important contract ended",
    "1.03": "Bankruptcy or receivership",
    "1.05": "A serious cyberattack",
    "2.01": "A business was bought or sold",
    "2.02": "New results",
    "2.03": "New debt",
    "2.04": "A debt has to be paid back early",
    "2.05": "Jobs cut or parts closed",
    "2.06": "Assets lost their value",
    "3.01": "A notice about the stock exchange listing",
    "3.02": "New shares sold privately",
    "3.03": "Shareholders' rights changed",
    "4.01": "A new auditor",
    "4.02": "Earlier accounts can no longer be relied on",
    "5.01": "New owners took control",
    "5.02": "Directors, top officers or their pay",
    "5.03": "The company's own rules changed",
    "5.07": "Shareholders voted",
    "7.01": "News for investors",
    "8.01": "Other news",
    "late": "A report could not be filed in time",
}
ALWAYS_SERIOUS = {"1.03", "1.05", "2.04", "2.05", "2.06", "3.01", "4.01", "4.02", "5.01", "late"}

# A header is a short line that starts with "Item 7." A sentence that mentions an item is longer.
HEADER = re.compile(
    r"^[ ]*(?:part\s+i{1,3}v?\b[\s,.:|—–-]*)?"
    r"item\s*(\d{1,2}[abc]?)\b(?!\s*(?:of|and|in|to)\b).{0,160}$",
    re.IGNORECASE | re.MULTILINE,
)
EVENT_HEADER = re.compile(r"^[ ]*item\s*(\d\.\d\d)\b[\s.:—–-]*(.*)$", re.I | re.M)
BLOCK = re.compile(r"</?(?:p|div|li|ul|ol|h[1-6]|table|section|hr)\b[^>]*>|<br\s*/?>", re.I)
SENTENCE_END = re.compile(
    r"(?<!\bU\.S\.)(?<!\bInc\.)(?<!\bCorp\.)(?<!\bLtd\.)(?<!\bCo\.)(?<!\bNo\.)(?<!\bvs\.)"
    r"(?<!\bJ\.P\.)"
    r"(?<=[.!?])[”\"’')]*\s+(?=[A-Z“\"•▪])"
)
TABLE_ROW = re.compile(r"(?:\s\$?\s?(?:\(?\d[\d,.]*\)?|—)\s?%?){2,}\s*$")
# Words that can turn a warning into news: "could stop" and "has stopped", "is" and "is not".
TELLING = re.compile(r"\d.*|not|no|never|longer|have|has|had|been|was|were")
RISKY = re.compile(r"\b(?:may|might|could|adverse(?:ly)?|risks?|uncertain\w*|harm)\b", re.I)


def to_text(raw):
    """Turns a filing's HTML into text: one line for each paragraph or table row."""
    text = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    text = re.sub(r"<(ix:header|head|style|script)\b.*?</\1>", "", text, flags=re.S | re.I)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(
        r"<tr\b.*?</tr>", lambda row: "\n" + BLOCK.sub(" ", row[0]) + "\n", text, flags=re.I
    )
    text = BLOCK.sub("\n", text)
    text = re.sub(r"</t[dh]>", " ", text, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))  # other tags stand inside words
    text = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad]", "", text)
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r"\$ (?=[\d(])", "$", text)
    text = re.sub(r"(?<=\d) (?=[%)])", "", text)
    return re.sub(r" ?\n[ \n]*", "\n", text).strip()


def letters(text):
    """Only letters, digits and decimal points, so that quotes match across spaces and dashes.

    Also returns where each kept character stands in the original text.
    """
    kept, places = [], []
    lower = text.lower()
    if len(lower) != len(text):  # a few letters grow in lower case, which would shift the places
        lower = "".join(c.lower() if len(c.lower()) == 1 else c for c in text)
    for match in re.finditer(r"[^\W_]|(?<=\d)\.(?=\d)", lower):
        kept.append(match[0])
        places.append(match.start())
    return "".join(kept), places


class Filing:
    """A 10-K."""

    NAMES = ITEMS

    def __init__(self, text, url="", accession="", document="", period="", filed=""):
        self.text, self.url, self.accession = text, url, accession
        self.document, self.period, self.filed = document, period, filed
        self.names = dict(self.NAMES)  # section name -> what it holds
        self.spans = []  # (start, end, section name)
        heads = self.headers()
        for i, (start, name) in enumerate(heads):
            end = heads[i + 1][0] if i + 1 < len(heads) else len(text)
            if name in self.names:
                self.spans.append((start, end, name))

    def headers(self):
        """Where the sections start: (place, name)."""
        return [(head.start(), "Item " + head[1].upper()) for head in HEADER.finditer(self.text)]

    def add(self, name, text):
        start = len(self.text) + 1
        self.text += "\n" + text
        self.spans.append((start, len(self.text), name))
        self.__dict__.pop("sections", None)
        self.__dict__.pop("_index", None)

    @cached_property
    def sections(self):
        """Section name -> text. A header that repeats on every page continues its section."""
        joined = {}
        for start, end, name in self.spans:
            joined.setdefault(name, []).append(self.text[start:end].strip())
        found = {name: "\n".join(joined[name]) for name in self.names if name in joined}
        if not self.is_split(found):
            found["Whole filing"] = self.text
        return found

    def is_split(self, sections):
        long = {name for name, text in sections.items() if len(text) >= 5_000}
        return "Item 1A" in long and bool({"Item 7", "Exhibit 13"} & long)

    def contents(self):
        """The list of sections the agent chooses from."""
        lines = []
        for name, text in self.sections.items():
            parts = -(-len(text) // PART)
            lines.append(f"{name}: {self.names[name]} ({len(text):,} letters, {parts} parts)")
        return "\n".join(lines)

    def read(self, name, part=1):
        text = self.sections[name]
        parts = max(1, -(-len(text) // PART))
        part = min(max(1, part), parts)
        return {
            "section": name,
            "part": f"{part} of {parts}",
            "text": text[(part - 1) * PART : part * PART],
        }

    def section_at(self, place):
        for start, end, name in self.spans:
            if start <= place < end:
                return name
        return "Whole filing"

    def source(self, place):
        """Where a place is, in the form in which findings keep it."""
        return {"section": self.section_at(place)}

    @cached_property
    def _index(self):
        return letters(self.text)

    def find(self, quote):
        """Returns (start, end) of a quote in the filing, or None if it is not there."""
        wanted, _ = letters(quote)
        if len(wanted) < 15:
            return None
        body, places = self._index
        at = body.find(wanted)
        if at < 0:
            return None
        end = places[at + len(wanted) - 1] + 1
        while end < len(self.text) and self.text[end] in "%).”\"’'":
            end += 1
        return places[at], end

    def not_in(self, text):
        """Sorts the sentences of another text: (those that this filing holds too, the others)."""
        same, new = [], []
        for line in text.split("\n"):
            stops = [0, *(m.end() for m in SENTENCE_END.finditer(line)), len(line)]
            for start, stop in pairwise(stops):
                if sentence := re.sub(r"^\(?\w{1,2}\)", "", line[start:stop].strip()).strip():
                    known = self.find(sentence) or self._warned(sentence)
                    (same if known else new).append(sentence)
        # what is too short to be looked up says nothing alone
        return same, new if any(len(sentence) >= 25 for sentence in new) else []

    def _warned(self, sentence):
        """Whether a warning of what may happen stands here too, with hardly a word changed."""
        words = _words(sentence)
        most = max(2, len(words) // 10)
        return bool(RISKY.search(sentence)) and any(
            len(changed := words ^ warning) <= most and not any(map(TELLING.fullmatch, changed))
            for warning in self._warnings
        )

    @cached_property
    def _warnings(self):
        sentences = (s for line in self.text.split("\n") for s in SENTENCE_END.split(line))
        return [_words(s) for s in sentences if len(s) >= 25 and RISKY.search(s)]

    def sentence(self, start, end):
        """The place of the whole sentence, or sentences, that a quote is taken from."""
        first = self.text.rfind("\n", 0, start) + 1
        last = self.text.find("\n", end)
        last = len(self.text) if last < 0 else last
        stops = [first + m.end() for m in SENTENCE_END.finditer(self.text[first:last])]
        before = [stop for stop in stops if stop <= start]
        after = [stop for stop in stops if stop >= end]
        return (before[-1] if before else first), (after[0] if after else last)

    def search(self, words, most=8):
        """The lines that hold the most of these words, with the lines around short ones."""
        wanted = {w for w in re.findall(r"[a-z0-9.,%]+", words.lower()) if len(w) > 2}
        if not wanted:
            return []
        lines = self.text.split("\n")
        starts, place = [], 0
        for line in lines:
            starts.append(place)
            place += len(line) + 1
        scored = []
        for i, line in enumerate(lines):
            low = line.lower()
            hits = sum(w in low for w in wanted)
            if hits * 2 >= len(wanted):
                scored.append((-hits, len(line) < 40, i))
        found, used = [], set()
        for _, _, i in sorted(scored):
            if i in used:
                continue
            first = last = i
            if len(lines[i]) < 200:  # a table row or a heading: take its short neighbors too
                while first > max(0, i - 4) and len(lines[first - 1]) < 200:
                    first -= 1
                while last < min(len(lines) - 1, i + 4) and len(lines[last + 1]) < 200:
                    last += 1
            used.update(range(first, last + 1))
            text = "\n".join(lines[first : last + 1])[:2_000]
            found.append({"section": self.section_at(starts[i]), "text": text})
            if len(found) == most:
                break
        return found

    def passages(self, pattern, most=80):
        """Whole sentences around each match of a pattern, with the text that stands before them.

        Table rows are left out: without their headings nobody can tell what they say.
        """
        found, seen, place = [], set(), 0
        for line in self.text.split("\n"):
            done = 0  # a long paragraph can match again after the end of the last passage
            if len(line) >= 60 and not TABLE_ROW.search(line):
                for match in re.finditer(pattern, line, re.I):
                    if match.start() < done:
                        continue
                    start, end = self.sentence(
                        place + max(0, match.start() - 500),
                        place + min(len(line), match.end() + 500),
                    )
                    done = end - place
                    text = self.text[start:end].strip()
                    key = letters(text)[0][:200]
                    if key not in seen:
                        seen.add(key)
                        before = self.text[max(0, start - 1_200) : start]
                        found.append({**self.source(start), "text": text, "before": before})
            place += len(line) + 1
        return found[:most]

    def risks(self):
        """The paragraphs that describe risks."""
        text = self.sections.get("Item 1A", "")
        if len(text) < 5_000:
            text = self.text
        lines = (line.strip(" •▪●·–-") for line in text.split("\n"))
        return list(dict.fromkeys(ln for ln in lines if len(ln) >= 150 and RISKY.search(ln)))


class Newer(Filing):
    """What the company filed after its 10-K: the newest 10-Q, then each 8-K as its own section."""

    NAMES = {name: holds for name, (holds, _) in QUARTER.items()} | {
        OPENING: "Everything before the first header",
        "Whole filing": "The whole 10-Q, because it has no usual headers",
    }

    def __init__(self, text="", **about):
        super().__init__(text, **about)
        self.urls = {}  # section -> address, where it is not the 10-Q

    def headers(self):
        found = []
        for head in HEADER.finditer(self.text):
            if name := self._name(head):  # an unknown header is a part of the section before it
                found.append((head.start(), name))
        return found

    def _name(self, head):
        line, item = head[0].strip(), head[1].upper()
        if re.search(r"[a-z.]\s*\d{1,3}$", head[0][head.end(1) - head.start() :].strip(), re.I):
            return OPENING  # a line of the table of contents, with its page number
        above = self.text[max(0, head.start() - 20) : head.start()].strip().split("\n")[-1]
        below = self.text[head.end() : head.end() + 120].strip().split("\n")[0]
        before = f"{above} {line[: line.lower().find('item')]}"
        part = re.search(r"\bpart\s+(i{1,2})\b", before, re.I)
        for title in (line, below if not part else ""):
            for name, (_, words) in QUARTER.items():
                if name.endswith(f"Item {item}") and re.search(words, title, re.I):
                    return name
        name = f"Part {part[1].upper()}, Item {item}" if part else ""
        return name if name in QUARTER else None

    def is_split(self, sections):
        return not self.url or len(sections.get("Part I, Item 2", "")) >= 5_000

    def add_event(self, text, event):
        """Adds one 8-K or late notice without its cover page. Returns its section and items."""
        items = event_items(text, event)
        form = "8-K" if event["form"] == "8-K" else "Late notice"
        name, more = f"{form} of {event['filed']}", 2
        while name in self.names:
            name, more = f"{form} of {event['filed']} ({more})", more + 1
        self.names[name] = "; ".join(EVENTS.get(item, "Other") for item in items)
        self.urls[name] = event["url"]
        self.add(name, "\n".join(items.values()))
        return name, items

    def source(self, place):
        section = self.section_at(place)
        return {"section": section, "url": self.urls.get(section, self.url)}


def event_items(text, event):
    """What an 8-K or a late notice says: item -> text, without cover, exhibits and signature."""
    if event["form"] != "8-K":
        told = re.split(r"\n\s*part iii\b.{0,20}narrative.*\n", text, flags=re.I)[-1]
        return {"late": re.split(r"\n\s*part iv\b", told, flags=re.I)[0].strip()}
    text = re.split(r"\n\s*signatures?\s*\n", text, flags=re.I)[0]
    heads = list(EVENT_HEADER.finditer(text))
    found = {}
    for i, head in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[head.end() : end].strip()
        if len(head[2]) < 10:  # the title stands on the next line
            body = body.partition("\n")[2]
        elif len(head[2]) > 250:  # the text stands on the same line
            body = f"{head[2]}\n{body}"
        if head[1] != "9.01" and body:
            found[head[1]] = f"{found[head[1]]}\n{body}" if head[1] in found else body
    if not found:  # no headers: the SEC's own list says what it is about
        listed = [item for item in event["items"].split(",") if item and item != "9.01"]
        found[listed[0] if listed else "8.01"] = re.split(r"Section 13\(a\).*\n", text)[-1]
    return found


def gist(text, most=450):
    """The first sentences of an item, as they stand there."""
    line = next((line for line in text.split("\n") if len(line) >= 60), text).strip()
    stops = [stop.end() for stop in SENTENCE_END.finditer(line)] + [len(line)]
    return line[: max((stop for stop in stops if stop <= most), default=stops[0])].strip()


def _words(text):
    return set(re.findall(r"[a-z]+|\d[\d.,]*", text.lower()))


def _shingles(text):
    words = re.findall(r"[a-z]+", text.lower())
    return {tuple(words[i : i + 3]) for i in range(len(words) - 2)}


def changed(new, old, limit=0.5):
    """Paragraphs of `new` that `old` does not have, each with the closest three from `old`.

    Two paragraphs are compared by the runs of three words they share.
    """
    before = [(text, _shingles(text)) for text in old]
    everything = set().union(*(s for _, s in before)) if before else set()
    found = []
    for text in new:
        mine = _shingles(text)
        # Paragraphs are often split or joined from one year to the next, so look everywhere too.
        if not mine or len(mine & everything) / len(mine) >= 0.8:
            continue
        ranked = sorted(
            ((len(mine & theirs) / len(mine), text_before) for text_before, theirs in before),
            reverse=True,
        )[:3]
        if not ranked or ranked[0][0] < limit:
            found.append({"text": text, "closest": [text_before for _, text_before in ranked]})
    return found
