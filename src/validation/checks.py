"""Data validation framework: declarative expectations over every pipeline output.

Each check returns (passed, observed, expected). Severity 'error' fails the build (run_all exits
non-zero); 'warn' is reported only. Results: reports/data_quality/validation_report.json and .md.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from src.config import BUNDLE_DIR, CITIES, DQ_DIR, GROSS_MARGIN, NIGHT_STORE_COST, PACKAGING_COST, PROCESSED_DIR, ROOT, TABLES_DIR


@dataclass
class Check:
    name: str
    table: str
    severity: str
    fn: Callable[[dict], tuple[bool, object, object]]


def _load() -> dict:
    p = PROCESSED_DIR
    d = dict(orders=pd.read_parquet(p / "orders_clean.parquet"), econ=pd.read_parquet(p / "order_economics.parquet"),
             refunds=pd.read_parquet(p / "refunds_clean.parquet"), sn=pd.read_parquet(p / "store_nights.parquet"),
             users=pd.read_parquet(p / "experiment_users.parquet"),
             bundle=pd.read_parquet(BUNDLE_DIR / "order_totals.parquet"),
             rec=pd.read_csv(TABLES_DIR / "reconciliation.csv"),
             answers=json.loads((TABLES_DIR / "answers.json").read_text()))
    return d


def _eq(a, b, tol=1e-6):
    return (abs(a - b) <= tol, a, b)


CHECKS = [
    # ---------------------------------------------------------------- orders_clean
    Check("order_id is unique", "orders_clean", "error", lambda d: (d["orders"].order_id.is_unique, "unique", "unique")),
    Check("status in {DELIVERED, CANCELLED}", "orders_clean", "error",
          lambda d: (set(d["orders"].status) <= {"DELIVERED", "CANCELLED"}, sorted(set(d["orders"].status)), "subset")),
    Check("city is one of the 4 canonical cities", "orders_clean", "error",
          lambda d: (set(d["orders"].city) == set(CITIES), sorted(set(d["orders"].city)), sorted(CITIES))),
    Check("is_night == IST hour < 4", "orders_clean", "error",
          lambda d: ((d["orders"].is_night == (d["orders"].order_ts_ist.dt.hour < 4)).all(), "match", "match")),
    Check("no test orders remain", "orders_clean", "error",
          lambda d: (int((d["orders"].customer_id.eq("C_TEST_QA") | d["orders"].order_id.str.startswith("T")).sum()) == 0,
                     int((d["orders"].customer_id.eq("C_TEST_QA") | d["orders"].order_id.str.startswith("T")).sum()), 0)),
    Check("gmv > 0 and 0 <= discount <= gmv", "orders_clean", "error",
          lambda d: (bool(((d["orders"].gmv > 0) & (d["orders"].discount >= 0) & (d["orders"].discount <= d["orders"].gmv)).all()),
                     "all rows", "all rows")),
    Check("fee policy: day 15, night 0 (free) / 25 (control)", "orders_clean", "error",
          lambda d: (int((d["econ"].delivery_fee != np.where(~d["econ"].is_night, 15.0,
                                                               np.where(d["econ"].experiment_group == "free_delivery", 0.0, 25.0))).sum()) == 0,
                     int((d["econ"].delivery_fee != np.where(~d["econ"].is_night, 15.0,
                                                               np.where(d["econ"].experiment_group == "free_delivery", 0.0, 25.0))).sum()), 0)),
    Check("no night orders before launch", "orders_clean", "error",
          lambda d: (int((d["orders"].is_night & ~d["orders"].is_post_launch).sum()) == 0,
                     int((d["orders"].is_night & ~d["orders"].is_post_launch).sum()), 0)),
    Check("delivered rows have delivered_minutes", "orders_clean", "error",
          lambda d: (int(d["orders"][d["orders"].status == "DELIVERED"].delivered_minutes.isna().sum()) == 0,
                     int(d["orders"][d["orders"].status == "DELIVERED"].delivered_minutes.isna().sum()), 0)),
    # ---------------------------------------------------------------- refunds
    Check("every refund has a delivered parent", "refunds_clean", "error",
          lambda d: (bool(d["refunds"].parent_order_id.isin(d["orders"][d["orders"].status == "DELIVERED"].order_id).all()),
                     "all", "all")),
    Check("refund amount within (0, parent GMV]", "refunds_clean", "error",
          lambda d: (bool(((d["refunds"].refund_amount > 0) &
                           (d["refunds"].refund_amount.values <= d["orders"].set_index("order_id").loc[
                               d["refunds"].parent_order_id, "gmv"].values + 1e-9)).all()), "all", "all")),
    # ---------------------------------------------------------------- economics
    Check("delivered orders = Q1 answer", "order_economics", "error",
          lambda d: (len(d["econ"]) == d["answers"]["q01_delivered_orders"], len(d["econ"]), d["answers"]["q01_delivered_orders"])),
    Check("net revenue = 22% x (GMV - discount) + fee", "order_economics", "error",
          lambda d: (bool(np.allclose(d["econ"].net_revenue,
                                      GROSS_MARGIN * (d["econ"].gmv - d["econ"].discount) + d["econ"].delivery_fee)), "all", "all")),
    Check("variable CM = net revenue - rider - packaging", "order_economics", "error",
          lambda d: (bool(np.allclose(d["econ"].variable_cm, d["econ"].net_revenue - d["econ"].rider_cost - PACKAGING_COST)),
                     "all", "all")),
    Check("store cost allocated + unabsorbed = 16 x 56 x 2,300", "order_economics", "error",
          lambda d: _eq(float(d["econ"].store_cost_alloc.sum() + d["sn"].unabsorbed_cost.sum()), 16 * 56 * NIGHT_STORE_COST, 1e-4)),
    Check("day orders carry no store cost", "order_economics", "error",
          lambda d: (float(d["econ"].loc[~d["econ"].is_night, "store_cost_alloc"].abs().sum()) == 0.0,
                     float(d["econ"].loc[~d["econ"].is_night, "store_cost_alloc"].abs().sum()), 0.0)),
    # ---------------------------------------------------------------- store nights
    Check("store-night grid = 16 stores x 56 nights", "store_nights", "error",
          lambda d: (len(d["sn"]) == 896 and not d["sn"].duplicated(["store_id", "night_date"]).any(), len(d["sn"]), 896)),
    Check("zero-order store-nights carry unabsorbed cost", "store_nights", "error",
          lambda d: (bool((d["sn"].loc[d["sn"].n_orders == 0, "unabsorbed_cost"] == NIGHT_STORE_COST).all()),
                     int((d["sn"].n_orders == 0).sum()), "each = 2,300")),
    Check("store-nights with < 10 orders (thin nights)", "store_nights", "warn",
          lambda d: (int((d["sn"].n_orders < 10).sum()) == 0, int((d["sn"].n_orders < 10).sum()), 0)),
    # ---------------------------------------------------------------- experiment
    Check("42,000 assigned users, unique, 2 groups", "experiment_users", "error",
          lambda d: (len(d["users"]) == 42000 and d["users"].customer_id.is_unique and
                     set(d["users"].experiment_group) == {"control", "free_delivery"}, len(d["users"]), 42000)),
    Check("experiment night orders = night orders since launch", "experiment_users", "error",
          lambda d: (int(d["users"].night_orders.sum()) == int((d["econ"].is_night & d["econ"].is_post_launch).sum()),
                     int(d["users"].night_orders.sum()), int((d["econ"].is_night & d["econ"].is_post_launch).sum()))),
    # ---------------------------------------------------------------- cross-layer consistency
    Check("SQL vs pandas: all answer checks match", "reconciliation", "error",
          lambda d: (bool(d["rec"]["match"].all()), int(d["rec"]["match"].sum()), len(d["rec"]))),
    Check("dashboard totals: orders in every split = economics rows", "dashboard_bundle", "error",
          lambda d: (set(d["bundle"].groupby("grouping").orders.sum()) == {len(d["econ"])}, sorted(set(d["bundle"].groupby("grouping").orders.sum())), len(d["econ"]))),
    Check("dashboard totals: at least 10 orders in every group", "dashboard_bundle", "error",
          lambda d: (d["bundle"].orders.min() >= 10, int(d["bundle"].orders.min()), 10)),
    Check("dashboard bundle CM total = economics CM total", "dashboard_bundle", "error",
          lambda d: _eq(float(d["bundle"][d["bundle"].grouping == "orders_by_city_week_hour"].cm.sum()), float(d["econ"].cm.sum()), 1e-2)),
]


def evaluate(d: dict) -> list[dict]:
    """Run every check on a data dict (as returned by _load). Pure: no files written, no exception."""
    res = []
    for c in CHECKS:
        try:
            ok, obs, exp_ = c.fn(d)
            err = None
        except Exception as e:  # a crashing check is a failed check
            ok, obs, exp_, err = False, None, None, f"{type(e).__name__}: {e}"
        res.append(dict(check=c.name, table=c.table, severity=c.severity, passed=bool(ok),
                        observed=str(obs), expected=str(exp_), error=err))
    return res


def run(verbose=True) -> dict:
    res = evaluate(_load())
    df = pd.DataFrame(res)
    failed_errors = df[(~df.passed) & (df.severity == "error")]
    out = dict(checks=len(df), passed=int(df.passed.sum()), failed_errors=len(failed_errors),
               warnings=int(((~df.passed) & (df.severity == "warn")).sum()), results=res)
    (DQ_DIR / "validation_report.json").write_text(json.dumps(out, indent=2))
    md = ["# Data validation report", "", f"{out['passed']} of {out['checks']} checks passed; "
          f"{out['failed_errors']} blocking failures; {out['warnings']} warnings. Generated by `src/validation/checks.py` "
          "on every `python run_all.py`.", "", "| Table | Check | Severity | Result | Observed | Expected |",
          "|---|---|---|---|---|---|"]
    md += [f"| {r['table']} | {r['check']} | {r['severity']} | {'PASS' if r['passed'] else 'FAIL'} | {r['observed']} | {r['expected']} |"
           for r in res]
    (DQ_DIR / "validation_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    if verbose:
        print(df[["table", "check", "severity", "passed", "observed"]].to_string())
    if len(failed_errors):
        raise RuntimeError(f"{len(failed_errors)} blocking validation checks failed: "
                           + "; ".join(failed_errors.check))
    return out


if __name__ == "__main__":
    run()
