"""Build the self-contained data bundle that the dashboard and the copilot read (dashboard/data/).

Nothing in it describes a single order or customer. Orders are published as group totals (src/metrics/totals.py, at least 10 orders
per group), customers as counts, store-nights as one line per store and night, and everything else is a result table. The competition's
own files are not copied either: the few cost parameters used in the analysis are written to cost_assumptions.json.
"""
from __future__ import annotations

import json
import shutil

import pandas as pd

from src.bonus.whatif import baseline_inputs
from src.config import (BUNDLE_DIR, DQ_DIR, GROSS_MARGIN, LAUNCH_TS, NIGHT_STORE_COST, PACKAGING_COST, PROCESSED_DIR, REPORTS_DIR, ROOT, TABLES_DIR,
                        load_rider_cost)
from src.metrics import totals

OUT = BUNDLE_DIR
# files earlier versions wrote; they must not survive a rebuild
RETIRED = ["orders.parquet", "experiment_users.parquet", "night_segments.parquet", "stores.parquet", "customer_features.parquet",
           "experiment_weekly_panel.parquet", "cost_sheet.json", "cost_rider_by_hour.csv", "intel_top_customers.csv"]


def cohort(signup: pd.Series) -> pd.Series:
    days = (LAUNCH_TS - signup).dt.days
    return pd.cut(days, [-1, 90, 180, 365, 10_000], labels=["<3m", "3-6m", "6-12m", "12m+"]).astype(str)


def experiment_groups(u: pd.DataFrame) -> pd.DataFrame:
    """The 42,000 assigned customers as totals per group, city and time since sign-up."""
    g = u.groupby(["experiment_group", "city", "signup_cohort"], observed=True).agg(
        assigned_users=("customer_id", "size"), night_orders=("night_orders", "sum"), night_buyers=("night_converted", "sum"), night_repeaters=("night_repeat", "sum"),
        day_orders=("day_orders", "sum"), night_variable_cm=("night_variable_cm", "sum"), total_variable_cm=("total_variable_cm", "sum"),
        total_net_revenue=("total_net_revenue", "sum")).reset_index()
    if g.assigned_users.min() < totals.MIN_CUSTOMERS:
        raise ValueError("an experiment group cell is too small to publish")
    for c in ("night_orders", "night_buyers", "night_repeaters", "day_orders"):
        g[c] = g[c].astype("int64")
    return g.round(6)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    for f in RETIRED:
        (OUT / f).unlink(missing_ok=True)
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    d = totals.with_dimensions(e, cohort(e["signup_date"]))
    totals.order_totals(d).to_parquet(OUT / totals.TOTALS_FILE, index=False, compression="zstd")
    totals.customer_counts(d).to_parquet(OUT / totals.CUSTOMERS_FILE, index=False, compression="zstd")
    totals.delivery_minutes(d).to_csv(OUT / "delivery_minutes.csv", index=False)
    cohorts, habits = totals.night_habits(d)
    cohorts.to_csv(OUT / "night_cohorts.csv", index=False)
    habits.to_csv(OUT / "night_order_counts.csv", index=False)
    experiment_groups(pd.read_parquet(PROCESSED_DIR / "experiment_users.parquet")).to_csv(OUT / "experiment_groups.csv", index=False)
    (OUT / "whatif_baseline.json").write_text(json.dumps(baseline_inputs(), indent=1), encoding="utf-8")
    (OUT / "cost_assumptions.json").write_text(json.dumps(dict(
        what="Cost parameters used in the analysis, as stated in the report and the memo", gross_margin_on_goods=GROSS_MARGIN, packaging_cost_per_order=PACKAGING_COST,
        night_store_cost_per_store_per_night_inr=NIGHT_STORE_COST, rider_cost_per_order_by_hour={str(k): v for k, v in load_rider_cost().items()}), indent=1), encoding="utf-8")
    for name in ("store_nights", "store_night_pnl"):
        s = pd.read_parquet(PROCESSED_DIR / f"{name}.parquet")
        if s.n_orders[s.n_orders > 0].min() < totals.MIN_ORDERS:
            raise ValueError("a store-night with too few orders would be published")
        s.to_parquet(OUT / f"{name}.parquet", index=False)
    for f in [*TABLES_DIR.glob("*.csv"), *TABLES_DIR.glob("*.json"), DQ_DIR / "audit_log.csv", DQ_DIR / "cleaning_summary.json"]:
        shutil.copy(f, OUT / f.name)
    if (DQ_DIR / "validation_report.json").exists():
        shutil.copy(DQ_DIR / "validation_report.json", OUT / "validation_report.json")
    for pdf in ["Zippto_Night_Owl_Final_Report.pdf", "Zippto_Night_Owl_CFO_Memo.pdf"]:
        if (REPORTS_DIR / pdf).exists():
            shutil.copy(REPORTS_DIR / pdf, OUT / pdf)
    manifest = json.loads((DQ_DIR / "raw_manifest.json").read_text())
    (OUT / "build_info.json").write_text(json.dumps(dict(
        built_at_utc=pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M UTC"),
        data_from=str(e.order_date.min().date()), data_through=str(e.order_date.max().date()),
        delivered_orders=int(len(e)), launch=str(LAUNCH_TS.date()),
        raw_files=len(manifest) if isinstance(manifest, (list, dict)) else None,
        published="group totals only: at least 10 orders or customers per group, no order or customer rows",
        source="official Zippto Night Owl dataset v1.1, cleaned by src/cleaning/pipeline.py"), indent=2))
    return sum(p.stat().st_size for p in OUT.iterdir()) / 1e6


def refresh_artifacts() -> int:
    """Last pipeline step: copy the files produced AFTER the bundle was built (validation report, AI
    evaluation results, Power BI validation, PDFs, final tables) so the dashboard never shows a previous
    run's versions."""
    n = 0
    for src in [DQ_DIR / "validation_report.json", REPORTS_DIR / "ai_eval_results.json",
                ROOT / "powerbi" / "validation_results.json",
                REPORTS_DIR / "Zippto_Night_Owl_Final_Report.pdf", REPORTS_DIR / "Zippto_Night_Owl_CFO_Memo.pdf",
                *TABLES_DIR.glob("*.csv"), *TABLES_DIR.glob("*.json")]:
        if src.exists():
            dst = OUT / ("powerbi_validation_results.json" if src.parent.name == "powerbi" else src.name)
            shutil.copy(src, dst)
            n += 1
    return n


if __name__ == "__main__":
    print(f"{build():.1f} MB")
