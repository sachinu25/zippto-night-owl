"""Run the 12 SQL queries (SQL-only cleaning path), reconcile with the pandas answers and
write the official answer table.

Outputs: reports/tables/answers_table.csv, reports/tables/reconciliation.csv,
         docs/ANSWERS.md (question, answer, SQL, method, interpretation)
"""
from __future__ import annotations

import json

import duckdb
import pandas as pd

from src.config import DB_PATH, ROOT, SQL_DIR, TABLES_DIR
from src.metrics.questions import answer_all

QDIR = SQL_DIR / "questions"

QUESTIONS = [
    ("q01_delivered_orders", "How many delivered orders are there after cleaning (all 16 weeks)?",
     "Raw rows -> drop 10,128 refund rows (kept as a linked refunds table) -> drop 3,579 duplicate order rows "
     "(same order_id) -> drop 900 test orders -> keep status DELIVERED (drop 8,661 cancelled).",
     "The clean base is ~7% smaller than the raw file; every metric below uses it."),
    ("q02_net_gmv_by_city", "Net GMV (GMV minus refunds) by city since launch, ranked",
     "Delivered orders with IST time >= 2026-09-28 00:00; refunds linked by order_id to the parent order "
     "and attributed to the parent's date/city.",
     "Bengaluru and Mumbai carry ~65% of net GMV; Gurugram and Hyderabad are about half their size."),
    ("q03_night_share", "Share of orders since launch that are night orders (%)",
     "Night = IST hour in [00:00, 04:00). Denominator = all cleaned delivered orders since launch.",
     "Night is a meaningful ~1 in 6 orders, i.e. not a niche - but see margin."),
    ("q04_aov_night_day", "Average order value (GMV) of night vs day orders since launch",
     "Mean GMV per cleaned delivered order (GMV is pre-discount, pre-refund).",
     "Night baskets are ~INR 100 (17%) smaller: less margin to cover a costlier rider and a fixed store cost."),
    ("q05_on_time", "On-time % (delivered within promised minutes), night vs day, since launch",
     "on_time = delivered_minutes <= promised_minutes. Night promise is 15 min, day promise is 10 min.",
     "Night looks better only because its promise is 5 minutes looser; service is not the problem."),
    ("q06_cm_per_order", "Contribution margin per order, night vs day, since launch",
     "CM = 22%*(GMV-discount) + delivery fee - rider cost (by IST hour) - INR 7 packaging - night store cost. "
     "Night store cost = 16 night-enabled stores x 56 nights x INR 2,300 = INR 2,060,800 (store-night grid; "
     "zero-order store-nights would be included - none occur after cleaning). Refunds are not deducted "
     "(official definition); refund-adjusted sensitivity in the report.",
     "Each night order loses ~INR 22 while each day order earns ~INR 97: nights are margin-negative after store cost."),
    ("q07_city_worst_night_cm", "Which city has the most negative contribution margin per night order?",
     "Per city: (sum of night variable CM - the city's full night store cost) / night orders, since launch.",
     "Hyderabad (and Gurugram, almost tied) lose ~INR 50 per night order: same fixed cost, half Bengaluru's volume."),
    ("q08_night_repeat_rate", "Night repeat rate: of customers with a night order since launch, % with 2+ night orders",
     "Customers with >=1 cleaned delivered night order since launch; numerator = those with >=2 night orders.",
     "Night users who try it come back - the habit exists among adopters (but see experiment: fee waiver does not create it)."),
    ("q09_refund_rate", "Refund rate (refunded GMV as % of GMV), night vs day, since launch",
     "Sum of refund amounts linked to the parent order / sum of parent GMV, split by the PARENT order's night flag.",
     "Night refunds run ~50% higher than day (2.7% vs 1.8% of GMV) - a quality/fulfilment cost at night."),
    ("q10_duplicates_removed", "How many duplicate order rows were removed?",
     "Rows sharing an order_id (verified identical after IST conversion + city normalisation); first kept. "
     "3,579 order rows + 123 refund rows. Only 1,133 are byte-identical; the rest are UTC/IST re-sends.",
     "A naive exact-row dedupe would have left ~2,570 duplicates in and overstated orders and GMV."),
    ("q11_utc_rows", "How many raw rows have timestamps stamped in UTC?",
     "Raw created_at in ISO-8601 'Z' format (all and only source_system = legacy_pos). Converted +05:30 to IST.",
     "30% of rows are UTC: without conversion 17,710 rows flip night/day and fake 'night' demand appears pre-launch."),
    ("q12_experiment_night_orders", "Experiment: night orders per assigned user, free-delivery vs control, since launch, % lift",
     "ITT: all 42,000 assigned users in the denominator (zero-order users included); numerator = cleaned "
     "delivered night orders since launch.",
     "Free delivery lifts night orders ~15% (95% CI ~10-20%), but the lift decays from ~32% in weeks 9-10 to ~4% in weeks 15-16."),
]


def _fmt(qid: str, a: dict) -> str:
    if qid == "q01_delivered_orders":
        return f"{a[qid]:,}"
    if qid == "q02_net_gmv_by_city":
        return "; ".join(f"{i+1}. {c}: INR {v:,.2f}" for i, (c, v) in enumerate(a[qid].items()))
    if qid == "q03_night_share":
        return f"{a['q03_night_share_pct']:.2f}% (29,343 of 173,726 orders)"
    if qid == "q04_aov_night_day":
        return f"Night INR {a['q04_aov_night']:.2f}; Day INR {a['q04_aov_day']:.2f}"
    if qid == "q05_on_time":
        return f"Night {a['q05_on_time_night_pct']:.2f}%; Day {a['q05_on_time_day_pct']:.2f}%"
    if qid == "q06_cm_per_order":
        return (f"Night INR {a['q06_cm_per_order_night']:.2f}/order (total INR {a['q06_cm_total_night']:,.0f}); "
                f"Day INR {a['q06_cm_per_order_day']:.2f}/order (total INR {a['q06_cm_total_day']:,.0f})")
    if qid == "q07_city_worst_night_cm":
        d = a["q07_night_cm_per_order_by_city"]
        return f"{a['q07_most_negative_city']} (INR {d[a['q07_most_negative_city']]:.2f}/night order); " + \
            ", ".join(f"{c} {v:.2f}" for c, v in d.items())
    if qid == "q08_night_repeat_rate":
        return f"{a['q08_night_repeat_rate_pct']:.2f}% ({a['q08_repeat_customers']:,} of {a['q08_night_customers']:,})"
    if qid == "q09_refund_rate":
        return f"Night {a['q09_refund_rate_night_pct']:.2f}%; Day {a['q09_refund_rate_day_pct']:.2f}%"
    if qid == "q10_duplicates_removed":
        return (f"{a['q10_duplicate_rows_removed']:,} ({a['q10_duplicate_order_rows']:,} order rows + "
                f"{a['q10_duplicate_refund_rows']:,} refund rows)")
    if qid == "q11_utc_rows":
        return f"{a['q11_utc_rows']:,} (all legacy_pos rows)"
    if qid == "q12_experiment_night_orders":
        return (f"Free delivery {a['q12_per_user_free_delivery']:.4f} ({a['q12_night_orders']['free_delivery']:,} / "
                f"{a['q12_assigned_users']['free_delivery']:,}); Control {a['q12_per_user_control']:.4f} "
                f"({a['q12_night_orders']['control']:,} / {a['q12_assigned_users']['control']:,}); "
                f"lift +{a['q12_lift_pct']:.2f}%")
    raise KeyError(qid)


def run_sql(con, qid: str) -> pd.DataFrame:
    return con.execute((QDIR / f"{qid}.sql").read_text(encoding="utf-8")).fetchdf()


def reconcile(con, a: dict) -> pd.DataFrame:
    """Compare every headline number: SQL (raw -> SQL cleaning) vs pandas pipeline."""
    r = []
    def add(metric, sql_v, py_v, tol):
        r.append(dict(metric=metric, sql=float(sql_v), pandas=float(py_v), abs_diff=abs(float(sql_v) - float(py_v)),
                      tolerance=tol, match=abs(float(sql_v) - float(py_v)) <= tol))
    q = {qid: run_sql(con, qid) for qid, *_ in QUESTIONS}
    add("Q1 delivered orders", q["q01_delivered_orders"].iloc[0, 0], a["q01_delivered_orders"], 0)
    for _, row in q["q02_net_gmv_by_city"].iterrows():
        add(f"Q2 net GMV {row.city}", row.net_gmv, a["q02_net_gmv_by_city"][row.city], 0.01)
    add("Q2 ranking identical", int(list(q["q02_net_gmv_by_city"].city) == a["q02_rank"]), 1, 0)
    add("Q3 night share %", q["q03_night_share"].night_share_pct[0], a["q03_night_share_pct"], 0.005)
    d4 = q["q04_aov_night_day"].set_index("period")
    add("Q4 AOV night", d4.loc["Night", "aov_gmv"], a["q04_aov_night"], 0.005)
    add("Q4 AOV day", d4.loc["Day", "aov_gmv"], a["q04_aov_day"], 0.005)
    d5 = q["q05_on_time"].set_index("period")
    add("Q5 on-time night %", d5.loc["Night", "on_time_pct"], a["q05_on_time_night_pct"], 0.005)
    add("Q5 on-time day %", d5.loc["Day", "on_time_pct"], a["q05_on_time_day_pct"], 0.005)
    d6 = q["q06_cm_per_order"].set_index("period")
    add("Q6 CM/order night", d6.loc["Night", "cm_per_order"], a["q06_cm_per_order_night"], 0.005)
    add("Q6 CM/order day", d6.loc["Day", "cm_per_order"], a["q06_cm_per_order_day"], 0.005)
    add("Q6 CM total night", d6.loc["Night", "total_cm"], a["q06_cm_total_night"], 0.01)
    d7 = q["q07_city_worst_night_cm"].set_index("city")
    for c, v in a["q07_night_cm_per_order_by_city"].items():
        add(f"Q7 night CM/order {c}", d7.loc[c, "night_cm_per_order"], v, 0.005)
    add("Q7 worst city identical", int(d7.index[0] == a["q07_most_negative_city"]), 1, 0)
    add("Q8 night repeat rate %", q["q08_night_repeat_rate"].night_repeat_rate_pct[0], a["q08_night_repeat_rate_pct"], 0.005)
    d9 = q["q09_refund_rate"].set_index("period")
    add("Q9 refund rate night %", d9.loc["Night", "refund_rate_pct"], a["q09_refund_rate_night_pct"], 0.005)
    add("Q9 refund rate day %", d9.loc["Day", "refund_rate_pct"], a["q09_refund_rate_day_pct"], 0.005)
    add("Q10 duplicate rows", q["q10_duplicates_removed"].duplicate_rows_removed[0], a["q10_duplicate_rows_removed"], 0)
    add("Q11 UTC rows", q["q11_utc_rows"].utc_rows.max(), a["q11_utc_rows"], 0)
    d12 = q["q12_experiment_night_orders"].set_index("experiment_group")
    add("Q12 per user free_delivery", d12.loc["free_delivery", "night_orders_per_user"], a["q12_per_user_free_delivery"], 0.00005)
    add("Q12 per user control", d12.loc["control", "night_orders_per_user"], a["q12_per_user_control"], 0.00005)
    add("Q12 lift %", d12.loc["free_delivery", "lift_pct_vs_control"], a["q12_lift_pct"], 0.005)
    return pd.DataFrame(r), q


def run(verbose=True):
    a = answer_all()
    con = duckdb.connect(str(DB_PATH), read_only=True)
    rec, q = reconcile(con, a)
    con.close()
    rows = []
    for i, (qid, text, method, interp) in enumerate(QUESTIONS, 1):
        rows.append(dict(no=i, question=text, answer=_fmt(qid, a), sql_file=f"sql/questions/{qid}.sql",
                         method=method, interpretation=interp))
    tbl = pd.DataFrame(rows)
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    tbl.to_csv(TABLES_DIR / "answers_table.csv", index=False)
    rec.to_csv(TABLES_DIR / "reconciliation.csv", index=False)
    (TABLES_DIR / "answers.json").write_text(json.dumps(a, indent=2))

    md = ["# The 12 business questions: answer table", "",
          "All numbers are produced by the SQL below, run on DuckDB against views that rebuild the cleaned "
          "population **directly from the raw table** (`sql/01_clean_orders.sql`). They are reconciled "
          f"against an independent pandas pipeline: **{int(rec['match'].sum())}/{len(rec)} checks match** "
          "(`reports/tables/reconciliation.csv`).", "",
          "Definitions: Night = 00:00-03:59:59 IST; since launch = IST >= 2026-09-28 00:00; cleaned delivered "
          "orders; refunds linked by order_id to the parent order. Amounts in INR.", "",
          "| # | Question | Answer | SQL |", "|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['no']} | {r['question']} | **{r['answer']}** | [`{r['sql_file'].split('/')[-1]}`](../{r['sql_file']}) |")
    md.append("")
    for (qid, text, method, interp), r in zip(QUESTIONS, rows):
        md += [f"## Q{r['no']}. {text}", "", f"**Answer:** {r['answer']}", "",
               f"**Method:** {method}", "", f"**Business interpretation:** {interp}", "",
               "**Query output:**", "", q[qid].to_markdown(index=False, floatfmt=".4f"), "",
               "```sql", (QDIR / f"{qid}.sql").read_text(encoding="utf-8").strip(), "```", ""]
    (ROOT / "docs" / "ANSWERS.md").write_text("\n".join(md), encoding="utf-8")
    if verbose:
        pd.set_option("display.width", 250, "display.max_colwidth", 120)
        print(rec.to_string())
        print(tbl[["no", "answer"]].to_string())
    assert rec["match"].all(), rec[~rec["match"]]
    return tbl, rec


if __name__ == "__main__":
    run()
