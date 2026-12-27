"""The "Ask the Data" page. All answers come from ai_assistant.assistant.ask; this file only lays them out.

A question is answered once and kept in the session, so clicking around the page does not run it again
(which would cost money in LLM mode). A new question may build on the last one ("and in Mumbai?")."""
from __future__ import annotations

import re

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.ui import CITY_COLOR, S, callout, download, gap, grid, heading, kpi_card, layout, points, signed_bar, table

SUGGESTED = {
    "Profitability": ["Why are night orders unprofitable?", "Why is Gurugram losing money at night?", "Margin per order by hour and city at night", "Which stores are below break-even?"],
    "The decision": ["What should the CFO do next?", "Compare the options", "What must be true for the plan to work?", "Does the plan still work if refunds are deducted?"],
    "Customers and experiment": ["Is free delivery creating long-term habits?", "How sure are we about the experiment?", "Are we losing customers?", "Is the NIGHT15 code worth it?"],
    "Demand and operations": ["What is the expected demand next month?", "Will customers follow if we close stores?", "Refund rate by city at night", "What are the risks in the plan?"],
}
BADGE = {"LLM": ("llm", "Model-generated SQL"), "OFFLINE": ("off", "Rule-based answer"), "SIMULATION": ("sim", "HYPOTHETICAL SIMULATION"), "POLICY": ("off", "Not a data answer")}


def pretty_sql(sql: str) -> str:
    try:
        import sqlglot
        return sqlglot.transpile(sql, read="duckdb", write="duckdb", pretty=True)[0]
    except Exception:
        return sql


def rupees(text: str) -> str:
    return re.sub(r"-INR (?=\d)", "−₹", re.sub(r"(?<!-)\bINR (?=[\d-])", "₹", str(text)))


def _put(question: str, follow: bool = True) -> None:
    """Answer now and remember. `follow` lets the question build on the last answer."""
    from ai_assistant.assistant import ask
    last = st.session_state.get("ask_answer")
    with st.spinner("Checking the question and running the query ..."):
        a = ask(question, last.query if follow and last is not None else None)
    if last is not None:
        st.session_state["ask_log"] = ([last.question] + [q for q in st.session_state.get("ask_log", []) if q != last.question])[:5]
    if a.query is None and last is not None and a.status != "answered":
        a.query = last.query                                        # a refused question does not end the topic
    st.session_state["ask_answer"] = a


def _buttons(questions, key, n=2, follow=True):
    cols = st.columns(n)
    for i, q in enumerate(questions):
        cols[i % n].button(rupees(q), width="stretch", key=f"{key}{i}", on_click=_put, args=(q, follow))


def _figure(a):
    ch, d = a.chart or {}, a.data
    x, y, color = ch.get("x"), ch.get("y"), ch.get("color")
    if ch.get("type") not in ("bar", "line") or x not in d.columns or y not in d.columns or not pd.api.types.is_numeric_dtype(d[y]):
        return None
    d = d[d[x].astype(str) != str(ch.get("skip"))] if ch.get("skip") else d
    d = d.assign(**{x: d[x].astype(str)}).dropna(subset=[y])
    if len(d) < 2:
        return None
    title = heading(y)
    if color in d.columns and d[color].nunique() <= 8:
        fig = go.Figure()
        for i, (g, part) in enumerate(d.groupby(color, sort=False)):
            c = CITY_COLOR.get(g, S[i])
            fig.add_trace(go.Scatter(x=part[x], y=part[y], name=str(g), mode="lines+markers", line=dict(color=c, width=2), marker=dict(size=8)) if ch["type"] == "line" else
                          go.Bar(x=part[x], y=part[y], name=str(g), marker=dict(color=c, line=dict(color="#fff", width=2))))
        fig = layout(fig, 360, f"{title} by {heading(x).lower()} and {heading(color).lower()}")
        fig.update_xaxes(type="category", categoryorder="array", categoryarray=list(dict.fromkeys(d[x])))
        return fig
    if color:
        return None
    if ch["type"] == "line":
        fig = layout(go.Figure(go.Scatter(x=d[x], y=d[y], mode="lines+markers", line=dict(color=S[0], width=2), marker=dict(size=8))), 320, title, xtitle=heading(x), legend=False)
        fig.update_xaxes(type="category")
        return fig
    if "margin_95" in d.columns and d.margin_95.notna().all() and len(d) <= 30:
        return points(d[x], d[y], d[y] - d.margin_95, d[y] + d.margin_95, 320, f"{title}, with 95% margin of error")
    return signed_bar(d, x, y, title=title)


def _intro(mode: str) -> None:
    label = "Language model · generated SQL" if mode == "LLM" else "Offline mode: rule-based parser and vetted queries"
    st.markdown(f'<span class="badge {"llm" if mode == "LLM" else "off"}">{label}</span>', unsafe_allow_html=True)
    st.caption("Ask in plain words. Every answer comes from one read-only SQL query on the validated data, and the query is always shown. Sidebar filters do not apply here.")


def _how(mode: str) -> None:
    try:
        r = table("ai_eval_results.json")
        score = f"On the last evaluation run (offline mode) {r['n_passed']} of {r['n_cases']} test questions passed and {r['n_attacks_blocked']} of {r['n_attacks']} hostile queries were blocked."
    except Exception:
        score = ""
    with st.expander("How answers are produced and checked"):
        st.markdown(f"""
1. **Policy check.** Refuses attempts to change data, personal data, single customers, and questions the data cannot answer (stock, ratings, staff, new cities).
2. **Understanding.** The question is turned into a metric, a breakdown and filters. A word it cannot use leads to a question back, not to an answer that ignores it.
3. **Query guard.** One SELECT, approved tables and columns only, no customer or order ids even in disguise, no unbounded joins. It runs in a sandbox without file access, with memory and time limits.
4. **Answer check.** Every number in the text must appear in the result table. Gaps between groups are called real only if they are larger than chance allows.

{score} LLM mode needs an API key. It is covered by automated tests with a simulated model, but has not been run against the live API in this project.""")


def _answer(a) -> None:
    css, label = BADGE.get(a.mode, ("off", a.mode))
    st.markdown(f"#### {rupees(a.question)}")
    st.markdown(f'<span class="badge {css}">{label}</span>', unsafe_allow_html=True)
    for w in a.warnings:
        st.warning(rupees(w))
    if a.status == "clarify":
        st.info(rupees(a.text))
    elif a.status == "refused":
        st.warning("Not answered" + (f" ({a.category})" if a.category else "") + ": " + rupees(a.error or ""))
    elif a.error:
        st.error(rupees(a.error))
    else:
        callout(rupees(a.text))
        if a.interpretation:
            st.caption("Read as: " + rupees(a.interpretation))
        if a.kpis:
            for col, k in zip(st.columns(max(3, len(a.kpis[:4]))), a.kpis[:4]):
                kpi_card(col, rupees(k["label"]), rupees(k["value"]), rupees(k.get("note", "")))
            gap()
        if a.data is not None and not a.data.empty:
            fig = _figure(a)
            if fig is not None:
                st.plotly_chart(fig, width="stretch")
            grid(a.data, height=min(420, 38 + 35 * len(a.data)))
            download(a.data, "ask_the_data_result.csv")
        for c in a.checks:
            st.markdown(f'<div class="small">{"✓" if not c.startswith("Not found") and "different numbers" not in c else "!"} {rupees(c)}</div>', unsafe_allow_html=True)
        if a.caveats:
            st.caption("Keep in mind: " + rupees(a.caveats))
        if a.sql:
            with st.expander("SQL behind this answer"):
                st.code(pretty_sql(a.sql), language="sql")
        with st.expander("Sources, method, uncertainty, limits"):
            st.markdown("  \n".join(f"**{n}:** {rupees(v) or '-'}" for n, v in [("Sources", ", ".join(a.sources)), ("Method", a.methodology), ("Uncertainty", a.uncertainty), ("Limits", a.limitations)]))
    if a.status != "answered" and a.options:
        st.markdown("**Try one of these**")
        _buttons(a.options[:6], "opt", 3)
    elif a.next_questions:
        st.markdown("**Dig deeper**")
        _buttons(a.next_questions[:4], "next", 2, follow=False)


def ask_page() -> None:
    from ai_assistant.assistant import llm_available
    mode = "LLM" if llm_available() else "OFFLINE"
    st.title("Ask the Data")
    _intro(mode)
    a = st.session_state.get("ask_answer")
    typed = st.container().chat_input("For example: refund rate by city at night" if a is None else "Ask something new, or follow up: and in Mumbai?")
    if typed:
        _put(typed)
        a = st.session_state["ask_answer"]
    if a is not None:
        _answer(a)
        c = st.columns([1, 3])
        if c[0].button("New topic", key="ask_reset", width="stretch"):
            st.session_state.pop("ask_answer", None)
            st.session_state.pop("ask_log", None)
            st.rerun()
        log = st.session_state.get("ask_log", [])
        if log:
            c[1].caption("Asked before: " + " · ".join(rupees(q) for q in log))
    with st.expander("Suggested questions") if a is not None else st.container():
        for i, (group, qs) in enumerate(SUGGESTED.items()):
            st.markdown(f"**{group}**")
            _buttons(qs, f"s{i}_", 4 if a is None else 2, follow=False)
    _how(mode)
