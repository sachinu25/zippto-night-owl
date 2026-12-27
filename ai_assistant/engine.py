"""Sandboxed, read-only analytics database for the "Ask the Data" assistant.

* Data is loaded from the validated dashboard bundle into an in-memory DuckDB database.
* After loading, external access is disabled and the configuration is locked, so a query
  can never read or write files (read_csv, COPY, ATTACH, httpfs ... all fail), even if the
  SQL guard were bypassed. Every query also passes through ai_assistant.guard first.
* Queries are interrupted after a time limit, results are capped in rows, and the database runs
  with a memory limit and 2 threads, so one query cannot starve the dashboard.
* Only curated tables exist in the sandbox: group totals of at least 10 orders (no order or customer rows) plus validated analysis outputs
  (store break-even, city recommendations, experiment results, forecasts, scenarios, segments).
  Nothing else - no raw files, no audit internals - is reachable.
"""
from __future__ import annotations

import threading
from functools import lru_cache

import duckdb
import pandas as pd

from src.config import BUNDLE_DIR
from src.metrics import totals

DATA = BUNDLE_DIR
MAX_ROWS = 1000
TIMEOUT_S = 15
MEMORY_LIMIT = "1GB"
THREADS = 2

TABLE_FILES = {
    "customer_counts": totals.CUSTOMERS_FILE,
    "store_nights": "store_nights.parquet",
}

# validated analysis outputs exposed as read-only tables: name -> (file, columns kept)
CSV_TABLES = {
    "experiment_groups": ("experiment_groups.csv", None),
    "store_break_even": ("intel_store_breakeven.csv",
                         ["store_id", "city", "orders", "avg_orders_per_night", "vcm_po", "vcm_po_paid",
                          "break_even_orders", "break_even_orders_if_all_paid", "gap_orders_per_night", "night_cm",
                          "cm_po", "share_nights_above_be", "status"]),
    "city_recommendations": ("city_recommendations.csv",
                             ["city", "category", "confidence", "recommended_night_stores", "action",
                              "observed_night_cm_8wk", "observed_cm_per_night_order", "observed_orders_per_store_night",
                              "paid_break_even_orders", "weekly_night_order_trend_pct", "cm_all_pay_4_stores_base",
                              "cm_recommended_conservative", "cm_recommended_base", "cm_recommended_optimistic",
                              "retention_break_even", "retention_to_beat_waiting", "evidence", "assumptions"]),
    "experiment_results": ("experiment_outcomes.csv",
                           ["metric", "treatment_mean", "control_mean", "abs_diff", "ci_low", "ci_high", "p_value",
                            "rel_lift_pct", "rel_lift_ci_low", "rel_lift_ci_high", "n_t", "n_c"]),
    "experiment_weekly": ("experiment_weekly.csv",
                          ["week_num", "treatment_mean", "control_mean", "rel_lift_pct", "rel_lift_ci_low",
                           "rel_lift_ci_high", "p_value", "n_t", "n_c"]),
    "forecast_daily": ("forecast_28d.csv", ["date", "series", "model", "forecast", "lo80", "hi80", "lo95", "hi95", "label"]),
    "forecast_accuracy": ("forecast_metrics.csv", None),
    "scenario_presets": ("whatif_presets.csv", None),
    "scenarios": ("whatif_scenarios.csv", None),
    "customer_segments": ("cust_segments.csv",
                          ["segment", "customers", "avg_orders", "avg_night_orders", "avg_night_share",
                           "avg_discount_share", "total_cm", "avg_cm", "night_cm_total", "share_of_customers",
                           "share_of_cm", "recommended_action"]),
    "segment_validation": ("cust_segment_validation.csv",
                           ["segment", "rule", "customers", "holdout_metric", "segment_mean", "comparison_mean",
                            "comparison", "p_holm", "validated"]),
    "cost_waterfall": ("econ_waterfall.csv", None),
    # decision risk engine (src/decision/risk.py)
    "decision_city_options": ("decision_city_options.csv", None),
    "decision_tornado": ("decision_tornado.csv", None),
    "decision_monte_carlo": ("decision_monte_carlo.csv", None),
    "decision_cost_of_waiting": ("decision_cost_of_waiting.csv", None),
    "pilot_precision": ("pilot_precision.csv", None),
    "pilot_rules": ("pilot_rules.csv", None),
    "plan_accounting": ("decision_accounting.csv", None),
    "accounting_by_city": ("decision_accounting_city.csv", None),
    # evidence engines (src/decision/portability.py and monitor.py, src/economics/drivers.py, src/bonus/churn.py,
    # src/experiments/robustness.py, src/forecasting/validation.py) and the registry of headline facts
    "facts": ("facts.csv", None),
    "store_routing": ("port_routing.csv", None),
    "demand_as_if_closure": ("port_as_if_closure.csv", None),
    "delivery_promise": ("port_promise.csv", None),
    "demand_by_delivery_speed": ("port_speed.csv", None),
    "break_even_basket": ("margin_break_even_basket.csv", None),
    "order_size_margin": ("margin_order_size.csv", None),
    "minimum_order": ("margin_minimum_order.csv", None),
    "one_lever": ("margin_one_lever.csv", None),
    "churn_by_orders": ("churn_memoryless.csv", None),
    "churn_drivers": ("churn_drivers.csv", None),
    "churn_models": ("churn_models.csv", None),
    "experiment_checks": ("robust_specifications.csv", None),
    "experiment_peeking": ("robust_peeking.csv", None),
    "experiment_price_of_order": ("robust_price_of_order.csv", None),
    "forecast_totals": ("fcval_totals.csv", None),
    "forecast_vs_simple": ("fcval_vs_simple.csv", None),
    "forecast_scenarios": ("fcval_scenarios.csv", None),
    "capacity_plan": ("fcval_capacity.csv", None),
    "plan_break_even_conditions": ("whatif_must_be_true.csv", None),
    "monitor_weekly": ("monitor_weekly.csv", None),
    "monitor_status": ("monitor_status.csv", None),
    "monitor_tripwires": ("monitor_tripwires.csv", None),
}
RENAME = {"experiment_price_of_order": {"window": "time_window"}}      # WINDOW is a reserved word in SQL

VIEWS = """
CREATE VIEW city_night_pnl AS
WITH o AS (SELECT city, SUM(orders) AS night_orders, SUM(gmv) AS gmv, SUM(net_revenue) AS net_revenue,
                  SUM(rider_cost) AS rider_cost, SUM(packaging_cost) AS packaging_cost,
                  SUM(variable_cm) AS variable_cm
           FROM orders_by_city_launch_hour_group WHERE is_post_launch AND is_night GROUP BY city),
     s AS (SELECT city, SUM(store_cost) AS store_cost FROM store_nights GROUP BY city)
SELECT o.*, s.store_cost, o.variable_cm - s.store_cost AS cm,
       (o.variable_cm - s.store_cost) / o.night_orders AS cm_per_order
FROM o JOIN s USING (city);

CREATE VIEW hourly_pnl AS
SELECT hour_ist, period, SUM(t.orders) AS orders, SUM(gmv) / SUM(t.orders) AS aov, SUM(net_revenue) AS net_revenue,
       SUM(rider_cost) AS rider_cost, SUM(store_cost_alloc) AS store_cost, SUM(cm) AS cm,
       SUM(cm) / SUM(t.orders) AS cm_per_order
FROM orders_by_city_launch_hour_group t WHERE is_post_launch GROUP BY 1, 2;

CREATE VIEW experiment_summary AS
SELECT experiment_group, SUM(g.assigned_users) AS assigned_users, SUM(g.night_orders) AS night_orders,
       SUM(g.night_orders) / SUM(g.assigned_users) AS night_orders_per_user, SUM(night_buyers) / SUM(g.assigned_users) AS night_conversion,
       SUM(day_orders) / SUM(g.assigned_users) AS day_orders_per_user, SUM(night_variable_cm) / SUM(g.assigned_users) AS night_variable_cm_per_user,
       SUM(total_variable_cm) / SUM(g.assigned_users) AS total_variable_cm_per_user
FROM experiment_groups g GROUP BY 1;
"""


def _obj(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        if isinstance(df[c].dtype, pd.CategoricalDtype):
            df[c] = df[c].astype(str).astype(object)
        elif pd.api.types.is_string_dtype(df[c]) and not pd.api.types.is_object_dtype(df[c]):
            df[c] = df[c].astype(object)
    return df


@lru_cache(maxsize=1)
def get_connection() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    for name, f in TABLE_FILES.items():
        df = _obj(pd.read_parquet(DATA / f))
        con.register("tmp_df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM tmp_df")
        con.unregister("tmp_df")
    for name, df in totals.load(DATA).items():
        con.register("tmp_df", _obj(df))
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM tmp_df")
        con.unregister("tmp_df")
    for name, (f, cols) in CSV_TABLES.items():
        df = pd.read_csv(DATA / f)
        df = _obj((df[cols] if cols else df).rename(columns=RENAME.get(name, {})))
        con.register("tmp_df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM tmp_df")
        con.unregister("tmp_df")
    con.execute(VIEWS)
    # sandbox: no file system / network access, bounded resources, configuration frozen
    con.execute(f"SET memory_limit = '{MEMORY_LIMIT}'")
    con.execute(f"SET threads = {THREADS}")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con


VIEW_NAMES = {"city_night_pnl", "hourly_pnl", "experiment_summary"}
ALLOWED_TABLES = set(totals.NAMES) | set(TABLE_FILES) | set(CSV_TABLES) | VIEW_NAMES
# row-level identifiers. The sandbox holds none; the guard still refuses them. They may be used inside a query (COUNT DISTINCT, GROUP BY in a CTE) but never returned
IDENTIFIER_COLUMNS = {"customer_id", "order_id"}


@lru_cache(maxsize=1)
def table_columns() -> dict[str, set[str]]:
    """Columns of every allowed table, read from the sandbox itself (the guard uses this to reject
    invented columns before execution)."""
    con = get_connection()
    with _lock:
        cur = con.cursor()
    try:
        return {t: {r[0].lower() for r in cur.execute(f"DESCRIBE {t}").fetchall()} for t in sorted(ALLOWED_TABLES)}
    finally:
        cur.close()

_lock = threading.Lock()


def run_query(sql: str) -> pd.DataFrame:
    """Execute an ALREADY VALIDATED query with a timeout and row cap (cursor per call)."""
    con = get_connection()
    with _lock:
        cur = con.cursor()
    timer = threading.Timer(TIMEOUT_S, cur.interrupt)
    timer.start()
    try:
        cur.execute(sql)
        whole = [d[0] for d in cur.description if "HUGEINT" in str(d[1]).upper()]       # SUM of whole numbers; pandas would show 10070.0
        df = cur.fetchdf()
        for c in whole:
            if c in df and df[c].notna().all():
                df[c] = df[c].astype("int64")
    finally:
        timer.cancel()
        cur.close()
    return df.head(MAX_ROWS)
