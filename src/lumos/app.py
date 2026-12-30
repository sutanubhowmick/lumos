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
        st.caption(f"{where} · [find it in the filing]({report['url']}#:~:text={start})")


def main():
    st.set_page_config(page_title="Lumos", page_icon="🔦", layout="wide")
    st.title("🔦 Lumos")
    st.caption(
        "Checks what a public company says in its annual report against the record. "
        "It is a research tool and gives no investment advice."
    )
    with st.sidebar:
        with st.form("start", border=False):
            ticker = st.text_input("Ticker", placeholder="KO").strip()
            limit = st.number_input("Stop at this cost ($)", 0.05, 20.0, 1.0, 0.25)
            started = st.form_submit_button("Investigate", type="primary", width="stretch")
        st.caption("Takes three to six minutes. Leave this page open while it works.")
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
        f"Cost: \\${report['cost']:.2f}."
    )
    if report["status"] != "done":
        why = report["problem"] or "It may still be running, or the program was closed."
        st.warning(f"This investigation is not complete. {plain(why)}")
    said = [f"{icon} **{count[name]}** {name}" for name, (icon, _) in VERDICTS.items()]
    st.markdown(f"Claims checked: {len(claims)}  \n" + " &nbsp; ".join(said))

    if report["points"]:
        st.subheader("What a careful reader should know")
        for point in report["points"]:
            source = " ".join(point["based_on"]) or "reported numbers"
            st.markdown(f"- {plain(point['text'])} `{source}`")
        st.caption("Written by Claude. The codes name the findings that each point rests on.")
        if quotes := found.get("quote"):
            with st.expander(f"Quotes behind the summary ({len(quotes)})"):
                for quote in quotes:
                    st.markdown(f"**{quote['code']}**")
                    quoted(quote, report)

    changes = len(found.get("new", [])) + len(found.get("gone", []))
    flags = len(found.get("sign", [])) + len(found.get("passage", []))
    tabs = st.tabs(
        [
            f"Claims ({len(claims)})",
            f"Red flags ({flags})",
            f"What changed ({changes})",
            f"Depends on ({len(found.get('link', []))})",
            "Numbers",
            "How it worked",
        ]
    )
    with tabs[0]:
        show_claims(claims, report)
    with tabs[1]:
        show_flags(found, report)
    with tabs[2]:
        show_changes(found, report)
    with tabs[3]:
        show_links(found.get("link", []), report)
    with tabs[4]:
        show_numbers(report["figures"])
    with tabs[5]:
        for step in report["steps"]:
            st.markdown(f"{MARKS[step['kind']]} {plain(step['text'])}")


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
    for sign in found.get("sign", []):
        with st.expander(f"⚠️ {sign['code']} · {plain(sign['title'])}. {plain(sign['text'])}"):
            if sign.get("explained"):
                st.markdown("**The company's explanation**")
                quoted(sign, report)
            elif sign.get("explained") is False:
                st.markdown("The agent looked for an explanation in the filing and found none.")
            else:
                st.markdown("The agent did not get to this one.")
    if not found.get("sign"):
        st.markdown("None of the rules found anything.")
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


def show_numbers(rows):
    years = sorted({row["year"] for row in rows}, reverse=True)
    table = {}
    for row in rows:
        line = table.setdefault(row["name"], {"": figures.LABELS[row["name"]]})
        line[row["year"]] = figures.show(row["value"], row["unit"])
    ordered = [
        {"": "", **dict.fromkeys(years, "–"), **table[n]} for n in figures.LABELS if n in table
    ]
    st.dataframe(ordered, hide_index=True, height="content")
    st.caption(
        "From the filing's own machine-readable data (XBRL). Margins, ratios and free cash flow "
        "are worked out from it by Lumos."
    )


main()
