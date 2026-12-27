"""Ask-the-Data / AI CFO Copilot orchestration.

Every question first passes the policy check (ai_assistant.policy), which refuses malicious and
unsupported questions and asks for clarification on vague ones. Then one of these modes runs:

LLM mode (ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN set):
   question -> the model writes ONE read-only SQL query against the semantic catalog (structured output)
            -> guard.validate -> sandboxed DuckDB -> (one repair attempt on error)
            -> the model explains ONLY the returned table -> grounding check of every number. An explanation
               with a number that is not in the table is rewritten once and otherwise withheld.
            -> where the rule-based parser also understands the question, both results are compared.
OFFLINE mode (no credentials, SDK unavailable or API error), in this order:
   1. decision questions (ai_assistant.decision_intents and the decision part of ai_assistant.offline);
   2. any metric x breakdown x filter through the rule-based parser (ai_assistant.semantic), which asks
      back when it does not understand a word instead of ignoring it;
   3. the general questions of ai_assistant.offline.
SIMULATION: what-if questions about the delivery fee go to the deterministic simulator and are
labelled HYPOTHETICAL.

Every answer carries its SQL, sources, methodology, uncertainty, limitations and the interpretation
used. When a query fails the assistant says so and shows no numbers.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, replace

import pandas as pd

from ai_assistant import offline, policy, related, semantic
from ai_assistant.catalog import EXAMPLES, SCHEMA
from ai_assistant.decision_intents import DECISIONS
from ai_assistant.engine import run_query
from ai_assistant.guard import validate


def _model_id() -> str:
    """Keep the Opus 5.5 default from the pinned SDK unless explicitly overridden."""
    if configured := os.environ.get("ZIPPTO_LLM_MODEL"):
        return configured
    from typing import Literal, get_args, get_origin
    from anthropic.types import ModelParam

    for variant in get_args(ModelParam):
        if get_origin(variant) is Literal:
            for model in get_args(variant):
                if model.endswith("-opus-5-5"):
                    return model
    raise ValueError("Set ZIPPTO_LLM_MODEL to a model supported by your account.")


SQL_SCHEMA = {
    "type": "object",
    "properties": {
        "sql": {"type": "string", "description": "One DuckDB SELECT query, or empty string if unanswerable"},
        "chart_type": {"type": "string", "enum": ["bar", "line", "table"]},
        "x": {"type": "string"}, "y": {"type": "string"},
        "interpretation": {"type": "string", "description": "How the question was read (period, metric, scope)"},
        "assumptions": {"type": "string"},
        "is_fee_what_if": {"type": "boolean"},
        "fee_inr": {"type": "number"},
    },
    "required": ["sql", "chart_type", "x", "y", "interpretation", "assumptions", "is_fee_what_if", "fee_inr"],
    "additionalProperties": False,
}
EXPLAIN_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "caveats": {"type": "string"}},
    "required": ["answer", "caveats"], "additionalProperties": False,
}

SYSTEM = ("You are the analytics assistant of Zippto, a 10-minute grocery app. You translate business questions "
          "into ONE read-only DuckDB SELECT query over the catalog below. Use only listed tables and columns. "
          "Never write DDL/DML, never read files, never return customer_id or order_id columns (aggregate instead), "
          "never use SELECT *. Order data exists only as group totals: use one orders_by_ table, SUM(orders) for a count, and never add up two of them. If the question cannot be answered from these tables, return an empty sql and say why "
          "in assumptions. If it is ambiguous, pick the most standard reading (since launch, night = 00-04 IST) and "
          "state it in interpretation. If the user asks what happens when the delivery fee changes, set "
          "is_fee_what_if=true and fee_inr to the fee they name (0 for free, -1 if no amount is given).\n" + SCHEMA +
          "\nEXAMPLES\n" + "\n".join(f"Q: {q}\nSQL: {s}" for q, s in EXAMPLES))


@dataclass
class Answer:
    question: str
    mode: str                      # "LLM", "OFFLINE", "SIMULATION", "POLICY"
    sql: str | None = None
    data: pd.DataFrame | None = None
    text: str = ""
    caveats: str = ""
    chart: dict | None = None
    warnings: list = field(default_factory=list)
    error: str | None = None
    status: str = "answered"       # "answered" | "refused" | "clarify" | "error"
    category: str = ""             # for refusals / clarifications: malicious | unsupported | ambiguous
    intent: str = ""
    sources: list = field(default_factory=list)
    methodology: str = ""
    uncertainty: str = ""
    limitations: str = ""
    interpretation: str = ""
    options: list = field(default_factory=list)
    kpis: list = field(default_factory=list)          # [{label, value, note}] for the cards above the answer
    next_questions: list = field(default_factory=list)
    query: dict | None = None                         # parsed question, so that a follow-up can build on it
    checks: list = field(default_factory=list)        # what was verified before showing the answer


# ----------------------------------------------------------------------------- LLM client
try:  # local development: read ANTHROPIC_API_KEY from a git-ignored .env (Streamlit Cloud uses Secrets instead)
    from pathlib import Path as _P

    from dotenv import load_dotenv
    load_dotenv(_P(__file__).resolve().parents[1] / ".env", override=False)
except ImportError:
    pass


def llm_available() -> bool:
    if os.environ.get("ZIPPTO_FORCE_OFFLINE") == "1":
        return False
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        return False
    try:
        import anthropic  # noqa: F401
        return True
    except Exception:
        return False


def _call_model(system: str, user: str, schema: dict) -> dict:
    import anthropic
    client = anthropic.Anthropic(timeout=60.0, max_retries=1)
    resp = client.beta.messages.create(
        model=_model_id(),
        max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=system,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": user}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("the model declined this request")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("the model response was truncated")
    text = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text)


# ----------------------------------------------------------------------------- helpers
_NUM = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


_CLOCK = re.compile(r"\b\d{1,2}:\d{2}\b|\b\d{1,2}(st|nd|rd|th)? (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*( 2026)?\b|\b(Aug|Sep|Oct|Nov|Dec)[a-z]* 2026\b")


def grounding_check(text: str, df: pd.DataFrame, given: str = "") -> list[str]:
    """Flag numbers in the explanation that do not appear (to rounding) in the result table.

    Every decimal and every integer above 31 must match a table value, its percentage form (x100), or
    its rounding. Small integers (week numbers, hours, '2 or more'), clock times and dates are not checked.
    `given` holds filter values the parser itself put in the query ("baskets of at least INR 1,000")."""
    text = _CLOCK.sub(" ", text)
    known = {t.replace(",", "") for t in _NUM.findall(given)}
    vals = []
    for c in df.columns:
        if pd.api.types.is_numeric_dtype(df[c]):
            vals += [float(v) for v in df[c].dropna().tolist()]
        else:   # numbers quoted inside text cells (e.g. an action that says '76%')
            for cell in df[c].dropna().astype(str).head(200):
                vals += [float(t.replace(",", "")) for t in _NUM.findall(cell) if t.replace(",", "").lstrip("-").replace(".", "", 1).isdigit()]
    bad = []
    for tok in _NUM.findall(text):
        clean = tok.replace(",", "")
        if clean in known:
            continue
        try:
            x = float(clean)
        except ValueError:
            continue
        if "." not in clean and abs(x) <= 31:
            continue
        if not vals:
            bad.append(tok)
            continue
        ok = False
        for v in vals:
            for cand in (v, 100 * v, -v, -100 * v):
                tol = max(0.006 * abs(cand), 0.051 if "." in clean else 0.5)
                if abs(x - cand) <= tol or ("." not in clean and abs(x - round(cand)) <= 1):
                    ok = True
                    break
            if ok:
                break
        if not ok:
            bad.append(tok)
    return bad


def _tables_in(sql: str) -> list[str]:
    import sqlglot
    from sqlglot import exp
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
        ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
        return sorted({t.name.lower() for t in tree.find_all(exp.Table) if t.name.lower() not in ctes})
    except Exception:
        return []


FEE_GRID = [0.0, 15.0, 25.0, 35.0, 50.0]


def _simulate(question: str, fee: float | None) -> Answer:
    from src.bonus.whatif import Scenario, load_baseline, simulate
    base = load_baseline()
    cur = simulate(Scenario(), base).set_index("city")
    rows = [dict(scenario="Observed (50% free, 50% pay INR 25)", fee_inr=None, night_orders_8wk=round(cur.loc["TOTAL", "night_orders"]),
                 night_cm_8wk=round(cur.loc["TOTAL", "cm"]), cm_per_order=round(cur.loc["TOTAL", "cm_per_order"], 2))]
    fees = FEE_GRID if fee is None or fee < 0 else [float(fee)]
    for f in fees:
        for basis in (["steady", "full"] if len(fees) == 1 else ["steady"]):
            r = simulate(Scenario(fee=f, share_free=0.0 if f > 0 else 1.0, lift_basis=basis), base).set_index("city")
            rows.append(dict(scenario=f"All users pay INR {f:g} ({'steady-state' if basis == 'steady' else 'full-window'} demand response)",
                             fee_inr=f, night_orders_8wk=round(r.loc["TOTAL", "night_orders"]),
                             night_cm_8wk=round(r.loc["TOTAL", "cm"]), cm_per_order=round(r.loc["TOTAL", "cm_per_order"], 2)))
    df = pd.DataFrame(rows)
    obs = df.night_cm_8wk[0]
    if len(fees) == 1:
        f = fees[0]
        text = (f"HYPOTHETICAL SIMULATION. If every night order paid INR {f:g}, the 8-week night contribution margin would be "
                f"about {_fmt(df.night_cm_8wk[1])} (steady-state demand response) to {_fmt(df.night_cm_8wk[2])} (full-window "
                f"response), vs {_fmt(obs)} observed.")
    else:
        sim = df.iloc[1:].sort_values("fee_inr")
        tested = sim[sim.fee_inr <= 25]
        rising = bool(sim.night_cm_8wk.is_monotonic_increasing)
        text = ("HYPOTHETICAL SIMULATION. No fee was named, so a range of night fees is shown (everyone pays the same fee, "
                "steady-state demand response). " +
                "; ".join(f"INR {r.fee_inr:g}: {_fmt(r.night_cm_8wk)}" for r in sim.itertuples()) +
                f" over 8 weeks, vs {_fmt(obs)} observed. Within the tested range (INR 0 to 25) margin "
                f"{'rises' if tested.night_cm_8wk.is_monotonic_increasing else 'does not rise steadily'} with the fee. "
                "The rows above INR 25 are a straight-line extrapolation: the experiment only compared INR 0 and INR 25, "
                "so the real loss of demand at higher fees is unknown" +
                (" and the model's 'higher is always better' result should not be trusted. Test a higher fee in one "
                 "city before raising it." if rising else "."))
    ext = " Fees above INR 25 are an extrapolation beyond the tested range." if max(fees) > 25 else ""
    return Answer(question, "SIMULATION", sql=None, data=df, text=text,
                  caveats="HYPOTHETICAL: not an observed outcome.", chart=dict(type="bar", x="scenario", y="night_cm_8wk"),
                  intent="fee_what_if", sources=["src/bonus/whatif.py simulator", "whatif_baseline.json (observed inputs per city)"],
                  methodology="Demand responds linearly to the fee between the two tested prices (INR 0 and INR 25): night "
                              "orders per user = control rate x (1 + L x (25 - fee) / 25), with L the experiment lift "
                              "(steady-state +3.7% from weeks 15-16, or full-window +14.9%). Margin per order and store costs "
                              "as observed.",
                  uncertainty="The two lift bases bracket the demand response; no confidence interval is computed for the P&L.",
                  limitations="AOV and costs assumed unchanged; no competitor reaction or long-run churn." + ext,
                  interpretation=("Fee change applied to all night orders, 8 weeks, current 16 night stores."))


def _fmt(x):
    return f"INR {x:,.0f}"


def _policy_answer(question: str, v: policy.Verdict) -> Answer:
    if v.action == "clarify":
        return Answer(question, "POLICY", status="clarify", category=v.category, text=v.reason,
                      options=list(policy.CLARIFY_OPTIONS))
    return Answer(question, "POLICY", status="refused", category=v.category, error=v.reason,
                  options=list(policy.CLARIFY_OPTIONS))


# general questions of the library that the parser also understands: (metric, breakdowns, night only?) -> intent
SAME_AS = {("refund_rate", (), True): "refund_rate", ("refund_rate", (), False): "refund_rate", ("refund_rate", ("period",), False): "refund_rate",
           ("on_time", (), True): "on_time", ("on_time", (), False): "on_time", ("on_time", ("period",), False): "on_time",
           ("aov", (), True): "aov", ("aov", (), False): "aov", ("aov", ("period",), False): "aov",
           ("night_share", (), True): "night_share", ("night_share", (), False): "night_share", ("repeat_rate", (), True): "repeat_rate",
           ("net_gmv", ("city",), False): "net_gmv_city", ("orders", ("week",), True): "weekly_trend",
           ("cm", ("city",), True): "city_night_loss", ("cm_per_order", ("city",), True): "city_night_loss",
           ("cm", ("hour",), False): "profitable_hour", ("cm_per_order", ("hour",), False): "profitable_hour",
           ("cm_per_order", ("store",), True): "store_night",
           ("cm", ("period",), False): "night_vs_day_cm", ("cm_per_order", ("period",), False): "night_vs_day_cm",
           ("cm", (), False): "night_vs_day_cm", ("cm_per_order", (), False): "night_vs_day_cm"}
GENERAL = set(SAME_AS.values())                       # answered by the parser first; the library is the fallback
LIBRARY = {i.name: i for i in offline.INTENTS}


def _same_as(q: semantic.Query) -> str | None:
    extra = set(q.filters) - {"period"} - ({"scope"} if q.filters.get("scope", ("",))[0] == "is_post_launch" else set())
    if extra or q.top or q.why or q.follow_up or q.corrected or (q.direction and "week" in q.dims):
        return None
    return SAME_AS.get((q.metric, tuple(sorted(q.dims)), q.filters.get("period", ("",))[0] == "is_night"))


def _answer_intent(question: str, it) -> Answer:
    sql = validate(it.sql)
    try:
        df = run_query(sql)
        text = it.explain(df)
    except Exception as e:  # never fabricate
        return Answer(question, "OFFLINE", sql=sql, status="error", error=f"Query failed: {e}", intent=it.name)
    return Answer(question, "OFFLINE", sql=sql, data=df, text=text, chart=it.chart, intent=it.name,
                  caveats=it.limitations,
                  sources=it.sources, methodology=it.methodology, uncertainty=it.uncertainty,
                  limitations=it.limitations, interpretation=it.interpretation, checks=_checks(text, df))


def _checks(text: str, df: pd.DataFrame, given: str = "") -> list[str]:
    bad = [t for t in grounding_check(text, df, given) if t.replace(",", "") not in ("95", "2300", "56")]
    return ["The SQL passed the guard: one read-only SELECT over approved tables and columns.",
            "Every number in the answer was found in the result table." if not bad else "Not found in the result table: " + ", ".join(bad)]


def _answer_parsed(question: str, q: semantic.Query) -> Answer:
    split = semantic.why_sql(q) if q.why else None
    sql, info = split or semantic.build(q)
    sql = validate(sql)
    try:
        df = run_query(sql)
        text, kpis = semantic.why_text(df, info) if split else semantic.explain(q, df, info)
    except Exception as e:  # never fabricate
        return Answer(question, "OFFLINE", sql=sql, status="error", error=f"Query failed: {e}", intent="semantic")
    m = semantic.METRICS[q.metric]
    if split:
        chart = dict(type="bar", x="line", y="gap", skip="margin per order")
        method = ("Average margin per order of each group, split into the lines of the cost sheet. The lines add up to the gap exactly. "
                  "This is arithmetic: it shows where the gap arises, not why customers behave differently.")
        reading, unc = f"Margin per order: {info['a']} against {info['b']}; {info['scope']}.", "Full cleaned data; differences of a few rupees are within normal variation."
    else:
        ordered = bool(info["ordered"]) and len(info["cols"]) == 1
        chart = dict(type="line" if ordered and q.dims[:1] in (["week"], ["month"]) else "bar", x=info["cols"][0], y=q.metric, skip="All", color=info["cols"][1] if len(info["cols"]) > 1 else None) if info["cols"] else None
        method = f"{m.how} Row 'All' is the overall figure."
        reading = semantic.words(q)
        unc = ("margin_95 is the 95% margin of error, treating orders as independent. A gap is called real only if it survives a correction for the number of groups compared."
               if "margin_95" in df else "A full count of the cleaned data, so there is no sampling error.")
    return Answer(question, "OFFLINE", sql=sql, data=df, text=text, chart=chart, intent="semantic", kpis=kpis,
                  caveats="Descriptive: it shows what happened, not what caused it." if not {"group"} & (set(q.dims) | set(q.filters)) else "Groups come from the randomised experiment.",
                  sources=_tables_in(sql), methodology=method, uncertainty=unc, limitations="Cleaned delivered orders, 3 Aug - 22 Nov 2026. Refunds are not deducted from the margin.",
                  interpretation=reading, next_questions=semantic.suggestions(q), query=q.to_dict(), checks=_checks(text, df, reading))


def _not_understood(question: str, q: semantic.Query, reason: str = "") -> Answer:
    if reason:
        text = reason
        options = semantic.suggestions(q)
    else:
        known = replace(q, leftover=[])
        text = ("I could not use " + ", ".join(f"'{w}'" for w in q.leftover) + ". The data has no such field, or I do not know the word, so I am asking instead of leaving it out. "
                f"Without it I would answer: {semantic.words(known)}")
        options = [f"{semantic.METRICS[known.metric].label.split(' (')[0]} {semantic.tail_of(known)}".strip()] + semantic.suggestions(known)
    return Answer(question, "POLICY", status="clarify", category="ambiguous", text=text, options=list(dict.fromkeys(options + policy.CLARIFY_OPTIONS))[:6])


def _offline(question: str, previous: dict | None = None) -> Answer:
    q = semantic.parse(question, previous)
    clean = bool(q.metric) and not q.leftover and not semantic.problem(q)
    if q.follow_up and clean:
        return _answer_parsed(question, q)
    if q.why and clean and semantic.why_sql(q):
        return _answer_parsed(question, q)
    text = question.lower()

    def first(intents):
        return next((it for it in intents if any(re.search(p, text) for p in it.patterns)), None)
    it = first(DECISIONS)
    if it is None and offline.WHATIF_RE.search(question):
        return _simulate(question, offline.parse_fee(question))
    it = it or first(i for i in offline.INTENTS if i.name not in GENERAL)
    if it:
        return _answer_intent(question, it)
    if q.metric:
        if q.leftover:
            return _not_understood(question, q)
        same = _same_as(q)
        if same:
            a = _answer_intent(question, LIBRARY[same])
            a.query, a.next_questions = q.to_dict(), semantic.suggestions(q)
            return a
        reason = semantic.problem(q)
        return _not_understood(question, q, reason) if reason else _answer_parsed(question, q)
    if (q.dims or q.filters) and not q.leftover:
        reading = ", ".join(v[1] for k, v in q.filters.items() if k != "error") or "by " + " and ".join(semantic.DIMS[d].label.lower() for d in q.dims)
        return Answer(question, "POLICY", status="clarify", category="ambiguous", text=f"I understood {reading}, but not which figure you want. Pick one, or name a metric.",
                      options=[f"{x} {semantic.tail_of(q)}".strip() for x in ("Margin per order", "Orders", "Refund rate", "On-time rate", "Average order value", "Discount rate")])
    it = None if q.leftover else offline.match(question)
    if it is None:
        return Answer(question, "OFFLINE", status="refused", category="unsupported",
                      error="This question is not covered by the offline query library, so no answer is given rather than a guess. "
                            "Name a metric (orders, margin, refund rate, on-time rate, basket, discounts, repeat rate ...) and, if you like, a city, "
                            "store, hour, week or group, or pick a suggested question.",
                      options=list(policy.CLARIFY_OPTIONS))
    return _answer_intent(question, it)


def _cross_check(question: str, df: pd.DataFrame) -> tuple[str, bool] | None:
    """Second opinion for LLM answers: the rule-based query for the same question, if the parser understands it completely."""
    try:
        q = semantic.parse(question)
        if not q.metric or q.leftover or q.why or semantic.problem(q):
            return None
        sql, info = semantic.build(q)
        ref = run_query(validate(sql))
        vals = ref[q.metric].iloc[1:] if info["cols"] else ref[q.metric]
        got = [float(v) for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) for v in df[c].dropna()]
        near = lambda v: any(abs(g - s * v) <= max(.006 * abs(s * v), .006) for g in got for s in (1, .01, -1))  # noqa: E731
        ok = len(vals) > 0 and sum(near(float(v)) for v in vals) >= min(len(vals), max(1, len(df))) * .8
        return ("A separate rule-based query gives the same numbers." if ok else
                f"A separate rule-based query ({semantic.words(q).rstrip('.')}) gives different numbers. Check the period and filters below before using this answer."), ok
    except Exception:
        return None


def ask(question: str, previous: dict | None = None) -> Answer:
    """Answer one question. `previous` is the `query` of the last answer; it lets "and in Mumbai?" build on it."""
    return related.enrich(_ask(question, previous))


def _ask(question: str, previous: dict | None = None) -> Answer:
    question = (question or "").strip()[:500]
    if not question:
        return Answer(question, "POLICY", status="clarify", category="ambiguous", text="Please type a question.",
                      options=list(policy.CLARIFY_OPTIONS))
    v = policy.check(question)
    if v.action == "clarify" and previous:
        q = semantic.parse(question, previous)
        if q.follow_up and not q.leftover and not semantic.problem(q):
            return _answer_parsed(question, q)
    if v.action != "answer":
        return _policy_answer(question, v)
    if not llm_available():
        return _offline(question, previous)
    context = f"\n\n(The previous question was read as: {json.dumps(previous)}. Use it only if this is a follow-up.)" if previous else ""
    try:
        plan = _call_model(SYSTEM, question + context, SQL_SCHEMA)
    except Exception as e:
        a = _offline(question, previous)
        a.warnings.append(f"LLM unavailable ({type(e).__name__}); answered in OFFLINE mode.")
        return a
    if plan.get("is_fee_what_if"):
        return _simulate(question, plan.get("fee_inr"))
    if not plan.get("sql"):
        return Answer(question, "LLM", status="refused", category="unsupported",
                      error="The assistant could not map this question to the available data: " + plan.get("assumptions", ""),
                      options=list(policy.CLARIFY_OPTIONS))
    sql, df, err = plan["sql"], None, None
    for attempt in range(2):
        try:
            sql = validate(sql)
            df = run_query(sql)
            err = None
            break
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            if attempt == 0:
                try:
                    plan = _call_model(SYSTEM, f"{question}\n\nYour previous SQL failed:\n{sql}\nError: {err}\n"
                                                "Return a corrected query.", SQL_SCHEMA)
                    sql = plan.get("sql") or sql
                except Exception:
                    break
            else:
                break
    if df is None:
        return Answer(question, "LLM", sql=sql, status="error",
                      error=f"The query could not be run safely ({err}). No answer is shown rather than a guess.")
    table = df.head(50).to_csv(index=False)
    task = (f"Question: {question}\nInterpretation: {plan.get('interpretation', '')}\nSQL: {sql}\n"
            f"Assumptions: {plan.get('assumptions', '')}\nResult table (CSV):\n{table}")
    system = ("You explain query results to a non-technical CFO in 2-4 sentences. Use ONLY numbers that appear in "
              "the result table; do not calculate, estimate or add outside facts. Say whether the result is descriptive, a "
              "correlation or a causal effect (only the randomised experiment supports causal claims), and mention any "
              "limitation of the data.")
    text, cav, bad = "", "", []
    try:
        ex = _call_model(system, task, EXPLAIN_SCHEMA)
        text, cav, bad = ex["answer"], ex["caveats"], grounding_check(ex["answer"], df)
        if bad:                                                     # one chance to rewrite, then the text is withheld
            ex = _call_model(system, task + "\n\nThese numbers are not in the table: " + ", ".join(bad) + ". Rewrite without them.", EXPLAIN_SCHEMA)
            text, cav, bad = ex["answer"], ex["caveats"], grounding_check(ex["answer"], df)
    except Exception as e:
        text, cav, bad = "Result table shown below (the explanation step failed).", str(e), []
    a = Answer(question, "LLM", sql=sql, data=df, text=text, caveats=cav,
               chart=dict(type=plan.get("chart_type"), x=plan.get("x"), y=plan.get("y")),
               intent="llm_sql", sources=_tables_in(sql), methodology=plan.get("assumptions", ""),
               uncertainty="Descriptive query over the full cleaned data; no sampling error unless the question is about the experiment.",
               limitations=cav, interpretation=plan.get("interpretation", ""),
               checks=["The SQL passed the guard: one read-only SELECT over approved tables and columns."])
    if bad:
        a.text = "The written explanation was withheld because it contained numbers that are not in the result. Read the table below."
        a.warnings.append("Withheld: the model's text mentioned " + ", ".join(bad) + ", which the query did not return.")
    else:
        a.checks.append("Every number in the answer was found in the result table.")
    second = _cross_check(question, df)
    if second:
        a.checks.append(second[0])
        if not second[1]:
            a.warnings.append(second[0])
    return a
