"""Second opinion on the evidence tables: every headline is recomputed in DuckDB from the SQL-only cleaning path
(sql/01_clean_orders.sql, raw file to order economics without pandas) and compared with what the Python engines wrote.

Output: reports/tables/evidence_crosscheck.csv. A mismatch stops the pipeline.
"""
from __future__ import annotations

import json

import pandas as pd

from src.config import TABLES_DIR
from src.metrics.build_db import connect

NIGHT = "is_post_launch AND is_night"
PAIRS = """WITH o AS (SELECT city, store_id, customer_id, LAG(store_id) OVER (PARTITION BY customer_id ORDER BY order_ts_ist, order_id) AS prev
           FROM night_base WHERE {w}),
     s AS (SELECT city, SUM(p * p) AS e FROM (SELECT city, store_id, COUNT(*) * 1.0 / SUM(COUNT(*)) OVER (PARTITION BY city) AS p
           FROM night_base WHERE {w} GROUP BY 1, 2) GROUP BY 1)
     SELECT {sel} FROM o JOIN s USING (city) WHERE prev IS NOT NULL"""
LIFT = """SELECT 100 * ((SUM(n) FILTER (WHERE g = 'free_delivery') / COUNT(*) FILTER (WHERE g = 'free_delivery'))
                 / (SUM(n) FILTER (WHERE g = 'control') / COUNT(*) FILTER (WHERE g = 'control')) - 1)
          FROM (SELECT a.customer_id, a.experiment_group AS g, COUNT(o.order_id) * 1.0 AS n FROM experiment_assignment a
                LEFT JOIN night_base o ON o.customer_id = a.customer_id AND o.is_post_launch AND o.is_night AND {w} GROUP BY 1, 2)"""
WEEK = "week_num"


def _t(name):
    return pd.read_csv(TABLES_DIR / f"{name}.csv")


def _j(name):
    return json.loads((TABLES_DIR / f"{name}.json").read_text())


def checks() -> list[tuple[str, str, float, float]]:
    """(claim, SQL returning one number, value written by Python, tolerance)."""
    port, m, ch = _j("port_summary"), _j("margin_summary"), _j("churn_summary")
    be = _t("margin_break_even_basket").set_index("fee_status")
    size = _t("margin_order_size").set_index(["fee_status", "band"])
    load, clos = _t("port_load").set_index("band"), _t("port_as_if_closure").set_index("exposure")
    spec, peek, price = _t("robust_specifications").set_index("spec"), _t("robust_peeking").set_index("week"), _t("robust_price_of_order").set_index("window")
    acc = _t("decision_accounting").set_index(["refund_treatment", "discount_share"])
    out = []
    for k, w in [("night", NIGHT), ("day", "NOT is_night")]:
        r = port[f"routing_{k}"]
        out += [(f"{k}: repeat pairs", PAIRS.format(w=w, sel="COUNT(*)"), r["repeat_pairs"], 0),
                (f"{k}: next order from the same store, %", PAIRS.format(w=w, sel="100 * AVG((store_id = prev)::INT)"), r["same_store_pct"], 1e-6),
                (f"{k}: same store if routing were random, %", PAIRS.format(w=w, sel="100 * AVG(e)"), r["expected_if_random_pct"], 1e-6)]
    expo = """WITH p AS (SELECT o.customer_id, AVG(CASE WHEN s.night_enabled::BOOLEAN THEN 0.0 ELSE 1.0 END) AS shut FROM night_base o
              JOIN stores s USING (store_id) WHERE NOT o.is_post_launch GROUP BY 1),
              n AS (SELECT customer_id, COUNT(*) AS n FROM night_base WHERE is_post_launch AND is_night GROUP BY 1)
              SELECT {sel} FROM p LEFT JOIN n USING (customer_id) WHERE {w}"""
    for lab, w in [("All earlier orders from stores open at night", "shut = 0"), ("All earlier orders from stores shut at night", "shut = 1")]:
        out += [(f"{lab}: customers", expo.format(sel="COUNT(*)", w=w), clos.loc[lab, "customers"], 0),
                (f"{lab}: night orders each", expo.format(sel="AVG(COALESCE(n, 0))", w=w), clos.loc[lab, "night_orders"], 1e-6)]
    sh = f"SELECT store_id, order_date, hour_ist, COUNT(*) AS n, SUM(on_time::INT) AS ok FROM night_base WHERE {NIGHT} GROUP BY 1, 2, 3"
    out += [("most orders one store handled in one night hour", f"SELECT MAX(n) FROM ({sh})", port["load"]["max_store_hour"], 0),
            ("on-time in store-hours with 19+ orders, %", f"SELECT 100.0 * SUM(ok) / SUM(n) FROM ({sh}) WHERE n >= 19", load.loc["19+", "on_time_pct"], 1e-6),
            ("on-time in store-hours with 1-3 orders, %", f"SELECT 100.0 * SUM(ok) / SUM(n) FROM ({sh}) WHERE n <= 3", load.loc["1-3", "on_time_pct"], 1e-6)]
    for lab, w in [("Free delivery", "delivery_fee = 0"), ("Pays INR 25", "delivery_fee > 0")]:
        out += [(f"{lab}: loss-making night orders", f"SELECT COUNT(*) FROM night_base WHERE {NIGHT} AND {w} AND variable_cm < 0", be.loc[lab, "loss_making_orders"], 0),
                (f"{lab}: total loss on them", f"SELECT SUM(variable_cm) FROM night_base WHERE {NIGHT} AND {w} AND variable_cm < 0", be.loc[lab, "loss_on_those_orders"], .01),
                (f"{lab}: margin per order, basket 200-299", f"SELECT AVG(variable_cm) FROM night_base WHERE {NIGHT} AND {w} AND gmv >= 200 AND gmv < 300", size.loc[(lab, "200-299"), "vcm_per_order"], 1e-6)]
    p = m["night15"]
    out += [("NIGHT15 night orders", f"SELECT COUNT(*) FROM night_base WHERE {NIGHT} AND promo_code = 'NIGHT15'", p["orders"], 0),
            ("NIGHT15 discount given", f"SELECT SUM(discount) FROM night_base WHERE {NIGHT} AND promo_code = 'NIGHT15'", p["discount_total"], .01),
            ("same customers: night basket minus day basket", """SELECT AVG(n - d) FROM (SELECT customer_id, AVG(gmv) FILTER (WHERE is_night) AS n, AVG(gmv) FILTER (WHERE NOT is_night) AS d
             FROM night_base WHERE is_post_launch GROUP BY 1) WHERE n IS NOT NULL AND d IS NOT NULL""", m["same_customer"]["diff"], 1e-6)]
    silent = f"""WITH c AS (SELECT o.customer_id, COUNT(*) FILTER (WHERE {WEEK} BETWEEN 1 AND 4) AS a, COUNT(*) FILTER (WHERE {WEEK} BETWEEN 5 AND 8) AS b
              FROM night_base o JOIN customers k USING (customer_id) WHERE k.signup_date <= TIMESTAMP '2026-08-03' GROUP BY 1)
              SELECT {{sel}} FROM c WHERE a > 0"""
    out += [("before launch: active customers", silent.format(sel="COUNT(*)"), ch["memoryless"]["customers"], 0),
            ("before launch: silent for the next 4 weeks, %", silent.format(sel="100 * AVG((b = 0)::INT)"), ch["memoryless"]["actual_silent_pct"], 1e-6),
            ("experiment: lift, all 8 weeks, %", LIFT.format(w="TRUE"), spec.loc["Reported result: every assigned user", "lift_pct"], 1e-6),
            ("experiment: lift, weeks 13-16, %", LIFT.format(w=f"{WEEK} >= 13"), spec.loc["Second half only (weeks 13-16)", "lift_pct"], 1e-6),
            ("experiment: lift after the first week, %", LIFT.format(w=f"{WEEK} = 9"), peek.loc[1, "cumulative_lift_pct"], 1e-4),
            ("experiment: fee given up per extra order", """SELECT 25 * t / (t - c) FROM (SELECT SUM(n) FILTER (WHERE g = 'free_delivery') * 1.0 / COUNT(*) FILTER (WHERE g = 'free_delivery') AS t,
             SUM(n) FILTER (WHERE g = 'control') * 1.0 / COUNT(*) FILTER (WHERE g = 'control') AS c FROM (SELECT a.customer_id, a.experiment_group AS g, COUNT(o.order_id) AS n
             FROM experiment_assignment a LEFT JOIN night_base o ON o.customer_id = a.customer_id AND o.is_post_launch AND o.is_night GROUP BY 1, 2))""",
             price.loc["All 8 weeks", "fee_given_up_per_extra_order"], 1e-6)]
    # today's paid set-up and the plan, rebuilt from order sums: control-arm orders scaled to everyone, pooled unit margin
    plan = f"""WITH u AS (SELECT c.city, COUNT(*) AS users, COUNT(*) FILTER (WHERE a.experiment_group = 'control') AS ctrl FROM experiment_assignment a JOIN customers c USING (customer_id) GROUP BY 1),
              o AS (SELECT o.city, COUNT(*) FILTER (WHERE a.experiment_group = 'control') AS paid, AVG(0.22 * (gmv - discount) + 25 - rider_cost - packaging_cost) AS unit,
                    AVG(0.22 * refund_amount) AS ref, AVG(0.78 * discount) AS disc FROM night_base o JOIN experiment_assignment a USING (customer_id) WHERE {NIGHT} GROUP BY 1),
              k AS (SELECT * FROM (VALUES ('Bengaluru', 4, 1.0), ('Mumbai', 3, 0.9), ('Gurugram', 2, 0.9), ('Hyderabad', 2, 0.9)) t(city, stores, keep))
              SELECT SUM(paid * users * 1.0 / ctrl * keep * (unit - {{ref}} * ref - {{disc}} * disc) - stores * 56 * 2300) FROM o JOIN u USING (city) JOIN k USING (city)"""
    for ref, r in [("none", 0), ("margin", 1)]:
        for d in (0.0, 1.0):
            out.append((f"plan margin, refunds {ref}, discount share {d:g}", plan.format(ref=r, disc=d), acc.loc[(ref, d), "plan_cm"], .01))
    return out


def run(verbose=True) -> pd.DataFrame:
    con = connect()
    con.execute("CREATE TEMP TABLE night_base AS SELECT * FROM sql_order_econ")      # evaluate the SQL path once
    rows = []
    for name, sql, py, tol in checks():
        v = float(con.execute(sql).fetchone()[0])
        rows.append(dict(claim=name, sql_value=v, python_value=float(py), difference=v - float(py), match=abs(v - float(py)) <= tol))
    con.close()
    d = pd.DataFrame(rows)
    d.assign(difference=d.difference.round(6) + 0.0).round(6).to_csv(TABLES_DIR / "evidence_crosscheck.csv", index=False)   # + 0.0: no "-0.0"
    if verbose:
        print(d.to_string())
    if not d.match.all():
        raise RuntimeError("SQL and Python disagree: " + "; ".join(d[~d.match].claim))
    return d


if __name__ == "__main__":
    run()
