"""The page: start an investigation, watch it work, and read what it found."""

import re
from collections import Counter
from contextlib import closing
from urllib.parse import quote as in_url

import streamlit as st

from lumos import LumosError, agent, figures, store

VERDICTS = {  # in the order they are shown
    "contradicted": ("🔴", "Evidence elsewhere in the filing says something else"),
    "told nearby": ("🟠", "The sentence does not fit, but the same passage gives the facts"),
    "unclear": ("🟡", "The evidence does not settle it"),
    "supported": ("🟢", "Other evidence in the filing agrees"),
    "no data": ("⚪", "The filing gives nothing to test it with"),
}
NEWS = {  # what became of a finding, in the order they are shown
    "got worse": ("🔴", "The newer filings show that it got worse for the company"),
    "still true": ("🔵", "It is still so, good or bad"),
    "unclear": ("🟡", "There is news, but it does not settle what became of it"),
    "resolved": ("🟢", "The newer filings say that the problem is over"),
    "not seen again": ("🟢", "The same rule finds nothing in the newer numbers"),
    "no news": ("⚪", "The agent found nothing about it in the newer filings"),
}
COLORS = {
    "customer": "#cfe2ff",
    "supplier": "#ffe0c2",
    "partner": "#d9ead3",
    "lender": "#ead1dc",
    "government": "#e0e0e0",
    "product": "#fff2b3",
    "place": "#d5d1f0",
}
MARKS = {"step": "✓", "tool": "→", "result": "↳", "thought": "💭"}


def plain(text):
    """Filing text as it is: without this, $ starts a formula and * starts bold text."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|$~<>:])", r"\\\1", text).replace("\n", "  \n")


def quoted(finding, report):
    """A quote with its section and a link that opens the filing at that place."""
    text = finding.get("sentence") or finding.get("quote") or finding["text"]
    st.markdown("> " + plain(text).replace("\n", "\n> "))
    where = finding.get("section")
    if where == "Exhibit 13":  # another document than the one we can link to
        st.caption("From Exhibit 13, the annual report to shareholders")
    elif where:
        words = text.split("\n")[0].split()
        start = in_url(" ".join(words[:14]), safe="").replace("-", "%2D")  # fewer are not unique
        url = finding.get("url") or report["url"]
        st.caption(f"{where} · [find it in the filing]({url}#:~:text={start})")


def main():
    st.set_page_config(page_title="Lumos", page_icon="🔦", layout="wide")
    st.title("🔦 Lumos")
    st.caption(
        "Checks what a public company says in its annual report against the record, and what has "
        "happened since. It is a research tool and gives no investment advice."
    )
    with st.sidebar:
        with st.form("start", border=False):
            ticker = st.text_input("Ticker", placeholder="KO").strip()
            limit = st.number_input("Stop at this cost ($)", 0.05, 20.0, 1.0, 0.25)
            started = st.form_submit_button("Investigate", type="primary", width="stretch")
        st.caption("Takes five to fifteen minutes. Leave this page open while it works.")
    if started and ticker:
        watch(ticker, limit)
    elif started:
        st.warning("Type a ticker first, for example KO.")

    try:
        with closing(store.open_db()) as db:
            saved = {one["id"]: one for one in store.investigations(db)}
            if not saved:
                st.info("Nothing here yet. Type a ticker on the left to start.")
                return
            number = st.sidebar.selectbox(
                "Saved investigations",
                saved,
                key="number",
                format_func=lambda n: f"{n}. {saved[n]['ticker']}, year to {saved[n]['period']}",
            )
            report = store.report(db, number)
    except LumosError as error:
        st.error(plain(str(error)))
        return
    show(report)


def watch(ticker, limit):
    """Shows the agent at work. The report follows below when it is done."""
    with st.status(f"Investigating {plain(ticker.upper())}", expanded=True) as status:
        lines = st.container(height=420, autoscroll=True)
        try:
            for kind, said in agent.run(ticker, limit=limit):
                if kind == "done":
                    st.session_state["number"] = said
                elif kind == "thought":
                    lines.caption(f"{MARKS[kind]} {plain(said)}")
                else:
                    lines.markdown(f"{MARKS[kind]} {plain(said)}")
            status.update(label="Done", state="complete", expanded=False)
        except LumosError as error:
            st.session_state.pop("number", None)
            status.update(label="Stopped", state="error")
            st.error(plain(str(error)))


def show(report):
    found = {}
    for finding in report["findings"]:
        found.setdefault(finding["kind"], []).append(finding)
    claims = sorted(found.get("claim", []), key=lambda c: list(VERDICTS).index(c["verdict"]))
    count = Counter(claim["verdict"] for claim in claims)

    st.header(f"{plain(report['company'])} ({plain(report['ticker'])})")
    st.markdown(
        f"[10-K for the year to {report['period']}]({report['url']}), filed {report['filed']}. "
        f"{newest(report)} Cost: \\${report['cost']:.2f}."
    )
    if report["status"] != "done":
        why = report["problem"] or "It may still be running, or the program was closed."
        st.warning(f"This investigation is not complete. {plain(why)}")
    said = [f"{icon} **{count[name]}** {name}" for name, (icon, _) in VERDICTS.items()]
    st.markdown(f"Claims checked: {len(claims)}  \n" + " &nbsp; ".join(said))

    if report["points"]:
        since = [point for point in report["points"] if point["since"]]
        if since:
            st.subheader(f"What has happened since {report['period']}")
            write(since)
            st.caption("From quarterly and event reports. Their numbers are not audited.")
        st.subheader(f"What a careful reader should know about the year to {report['period']}")
        write([point for point in report["points"] if not point["since"]])
        st.caption("Written by Claude. The codes name the findings that each point rests on.")
        if quotes := found.get("quote"):
            with st.expander(f"Quotes behind the summary ({len(quotes)})"):
                for quote in quotes:
                    st.markdown(f"**{quote['code']}**")
                    quoted(quote, report)

    changes = len(found.get("new", [])) + len(found.get("gone", []))
    flags = len(found.get("sign", [])) + len(found.get("passage", []))
    news = sum(len(found.get(k, [])) for k in ("update", "later_sign", "later_passage", "event"))
    tabs = st.tabs(
        [
            f"Since then ({news})",
            f"Claims ({len(claims)})",
            f"Red flags ({flags})",
            f"What changed ({changes})",
            f"Depends on ({len(found.get('link', []))})",
            "Numbers",
            "How it worked",
        ]
    )
    with tabs[0]:
        show_since(found, report)
    with tabs[1]:
        show_claims(claims, report)
    with tabs[2]:
        show_flags(found, report)
    with tabs[3]:
        show_changes(found, report)
    with tabs[4]:
        show_links(found.get("link", []), report)
    with tabs[5]:
        show_numbers(report)
    with tabs[6]:
        for step in report["steps"]:
            st.markdown(f"{MARKS[step['kind']]} {plain(step['text'])}")


def write(points):
    for point in points:
        source = " ".join(point["based_on"]) or "reported numbers"
        st.markdown(f"- {plain(point['text'])} `{source}`")


def newest(report):
    """Says how up to date the report is."""
    if report["newer"] is None:
        return "**Newer filings were not read.** Investigate again to add them."
    if not report["newer"]:
        return "No quarterly report had come out since."
    return (
        f"Newest quarterly report: [10-Q for the {report['newer_span']} to {report['newer']}]"
        f"({report['newer_url']}), filed {report['newer_filed']}."
    )


def show_since(found, report):
    if report["newer"] is None:
        st.info("This report was made before Lumos could read newer filings. Investigate again.")
        return
    if report["newer"]:
        st.markdown("**New warning signs in the newer numbers.** The same fixed rules.")
        show_signs(found.get("later_sign", []), report)
        st.markdown("**New problems named in the 10-Q.**")
        for passage in found.get("later_passage", []):
            with st.expander(f"⚠️ {passage['code']} · {plain(passage['title'])}"):
                quoted(passage, report)
        if not found.get("later_passage"):
            st.markdown("None of the known problems is new in the text.")
    show_events(found.get("event", []), report)
    st.subheader("Did it hold up?")
    if not report["newer"]:
        st.markdown("There is no quarterly report since the annual report yet.")
        return
    st.markdown(
        "What became of the findings of the annual report. A quarterly report only has to tell "
        "what has changed, so silence does not mean that a problem is over."
    )
    for verdict, (icon, meaning) in NEWS.items():
        updates = [one for one in found.get("update", []) if one["verdict"] == verdict]
        if updates:
            st.markdown(f"{icon} **{verdict.capitalize()}: {len(updates)}.** {meaning}.")
        for update in updates:
            show_update(update, report)


def show_update(update, report):
    label = f"{update['code']} · {plain(update['title'])} · {update['of']}"
    if update["verdict"] == "no news":
        st.markdown(f"- {label}")
        return
    with st.expander(label):
        if update.get("text"):
            st.markdown(plain(update["text"]))
        for row in update.get("figures", []):
            st.markdown(f"- {plain(row)}")
        for quote in update.get("quotes", []):
            quoted(quote, report)


def show_events(events, report):
    serious = [event for event in events if event["serious"]]
    st.markdown(
        f"**Events since {report['filed']}: {len(events)}**, of which {len(serious)} tell of "
        "trouble or a big change. Companies report these within days (form 8-K)."
    )
    for event in serious:
        begins = plain(event["quote"][:120].rsplit(" ", 1)[0])
        label = f"📌 {event['date']} · **{plain(event['title'])}** · {begins}… · {event['code']}"
        with st.expander(label):
            quoted(event, report)
    if routine := [event for event in events if not event["serious"]]:
        with st.expander(f"{len(routine)} routine ones"):
            for event in routine:
                st.markdown(f"**{event['date']} · {plain(event['title'])}** `{event['code']}`")
                quoted(event, report)


def show_signs(signs, report):
    for sign in signs:
        with st.expander(f"⚠️ {sign['code']} · {plain(sign['title'])}. {plain(sign['text'])}"):
            if sign.get("explained"):
                st.markdown("**The company's explanation**")
                quoted(sign, report)
            elif sign.get("explained") is False:
                st.markdown("The agent looked for an explanation in the filing and found none.")
            else:
                st.markdown("The agent did not get to this one.")
    if not signs:
        st.markdown("None of the rules found anything.")


def show_claims(claims, report):
    if not claims:
        st.info("No claims were checked.")
        return
    st.dataframe(
        [
            {
                "Code": claim["code"],
                "Result": f"{VERDICTS[claim['verdict']][0]} {claim['verdict']}",
                "Claim": claim["statement"],
                "Enough evidence": claim["scores"]["enough"],
                "Evidence agrees": claim["scores"]["agrees"],
                "Evidence conflicts": claim["scores"]["conflicts"],
                "Section": claim["section"],
            }
            for claim in claims
        ],
        hide_index=True,
        column_config={"Claim": st.column_config.TextColumn(width="large")},
    )
    st.caption("  \n".join(f"{icon} {name}: {said}" for name, (icon, said) in VERDICTS.items()))
    st.caption(
        "Jev gives each claim three scores from 0 to 1. A claim that Jev calls contradicted gets "
        "three more looks by Claude, which reads the text around it for an innocent explanation. "
        "The mildest result counts."
    )
    for claim in claims:
        icon = VERDICTS[claim["verdict"]][0]
        with st.expander(f"{icon} {claim['code']} · {plain(claim['statement'])}"):
            if claim["reason"]:
                st.markdown(f"**Second look (by Claude):** {plain(claim['reason'])}")
            says, shows = st.columns(2)
            with says:
                st.markdown("**The company says**")
                quoted(claim, report)
            with shows:
                st.markdown("**The evidence it was tested against**")
                for row in claim["figures"]:
                    st.markdown(f"- {plain(row)}")
                for passage in claim["passages"]:
                    quoted(passage, report)


def show_flags(found, report):
    st.markdown("**Warning signs in the numbers.** Fixed rules, the same for every company.")
    show_signs(found.get("sign", []), report)
    st.markdown("**Problems named in the text.**")
    for passage in found.get("passage", []):
        with st.expander(f"⚠️ {passage['code']} · {plain(passage['title'])}"):
            quoted(passage, report)
    if not found.get("passage"):
        st.markdown("None of the known problems was found in the text.")
    if missing := found.get("missing"):
        st.markdown("**Could not be checked,** because the filing's data has no number for it:")
        st.markdown("\n".join(f"- {plain(one['title'])}" for one in missing))


def show_changes(found, report):
    if not report["compared"]:
        st.info("There is no earlier 10-K to compare with.")
        return
    st.markdown(f"Risk factors compared with the 10-K for the year to {report['compared']}.")
    for kind, title in (("new", "New this year"), ("gone", "No longer there")):
        risks = found.get(kind, [])
        own = [risk for risk in risks if risk["scores"]["specific"] >= 0.5]
        st.markdown(f"**{title}: {len(risks)}**, of which {len(own)} are about this company itself")
        for risk in own:
            with st.expander(f"{risk['code']} · {plain(risk['text'][:140])}…"):
                st.markdown(plain(risk["text"]))
        if general := [risk for risk in risks if risk not in own]:
            with st.expander(f"{len(general)} more general ones"):
                for risk in general:
                    st.markdown(f"**{risk['code']}** {plain(risk['text'])}")


def show_links(links, report):
    if not links:
        st.info("No dependencies were saved.")
        return
    st.graphviz_chart(graph(report["company"], links))
    for link in links:
        what = ", ".join(filter(None, [link["link"], link.get("share")]))
        with st.expander(f"{link['code']} · {plain(link['name'])} ({plain(what)})"):
            quoted(link, report)


def graph(company, links):
    def name(text):
        return '"' + text.replace("\\", "").replace('"', "'") + '"'

    lines = [
        'graph { bgcolor="transparent"; layout="neato"; overlap=false; splines=true;',
        'node [shape=box, style="rounded,filled", fontname="sans-serif", fontcolor="#222222"];',
        'edge [color="#888888", fontcolor="#888888", fontname="sans-serif", fontsize=10, len=2.2];',
        f'{name(company)} [fillcolor="#ffd866", penwidth=2];',
    ]
    for link in links:
        lines.append(f'{name(link["name"])} [fillcolor="{COLORS[link["link"]]}"];')
        label = "\\n".join(filter(None, [link["link"], name(link.get("share", ""))[1:-1]]))
        lines.append(f'{name(company)} -- {name(link["name"])} [label="{label}"];')
    return "\n".join([*lines, "}"])


def show_numbers(report):
    parts = {}
    for row in report["figures"]:
        parts.setdefault(row["span"], []).append(row)
    spans = sorted((span for span in parts if span), key=lambda span: span != report["newer_span"])
    for span in spans:
        st.markdown(f"**{span} to {report['newer']}**, next to the same months a year earlier")
        show_table(parts[span])
    if spans:
        st.markdown("**Whole years**")
    show_table(parts.get("", []))
    st.caption(
        "From the filing's own machine-readable data (XBRL). Margins, ratios and free cash flow "
        "are worked out from it by Lumos."
    )


def show_table(rows):
    years = sorted({row["year"] for row in rows}, reverse=True)
    table = {}
    for row in rows:
        line = table.setdefault(row["name"], {"": figures.LABELS[row["name"]]})
        line[row["year"]] = figures.show(row["value"], row["unit"])
    ordered = [
        {"": "", **dict.fromkeys(years, "–"), **table[n]} for n in figures.LABELS if n in table
    ]
    st.dataframe(ordered, hide_index=True, height="content")


main()
