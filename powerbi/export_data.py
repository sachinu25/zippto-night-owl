"""Export the validated analytics outputs as a Power BI star schema.

    python -m powerbi.export_data            # Parquet (~13 MB, git-ignored) -> powerbi/data/
    python -m powerbi.export_data --csv      # also CSV (git-ignored)          -> powerbi/data/csv/

Same source as the Streamlit dashboard and the SQL answers: data/processed/* and reports/tables/*,
produced by run_all.py. Nothing is recomputed here except key columns, so Power BI cannot drift
from the validated numbers (powerbi/validate_measures.py checks this on every build).

The export has one row per order, so it stays on the machine that has the competition data.

Star schema (see powerbi/data_model.md):
  Facts   FactOrders (order grain, delivered + cancelled), FactRefunds (refund grain, parent's time),
          FactStoreCosts (store-night grain, incl. zero-order nights), FactExperiment (assigned-user grain),
          FactExperimentWeekly (week x group), FactForecast (date x series), FactHourlyForecast
  Dims    DimDate, DimHour, DimCity, DimStore, DimCustomer, DimExperimentGroup
  Lookup  CityRecommendations, StoreBreakEven, ExperimentResults, ScenarioResults (disconnected / 1:1)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.config import CITIES, PROCESSED_DIR, TABLES_DIR, load_rider_cost  # noqa: E402
from src.privacy import customer_ids, replace_ids, stand_ins  # noqa: E402

OUT = ROOT / "powerbi" / "data"
GROUPS = pd.DataFrame({"group_key": [1, 2], "experiment_group": ["control", "free_delivery"],
                       "group_label": ["Control (pays INR 25 at night)", "Free night delivery (INR 0)"],
                       "night_fee_inr": [25.0, 0.0]})
GKEY = dict(zip(GROUPS.experiment_group, GROUPS.group_key))
CKEY = {c: i + 1 for i, c in enumerate(CITIES)}


def _date_key(s: pd.Series) -> pd.Series:
    return pd.Series(pd.to_datetime(pd.Series(s)).dt.strftime("%Y%m%d").astype(int).values,
                     index=s.index if isinstance(s, pd.Series) else None)


def dim_date() -> pd.DataFrame:
    d = pd.DataFrame({"date": pd.date_range("2026-08-03", "2026-12-20", freq="D")})
    d["date_key"] = _date_key(d.date)
    d["week_num"] = ((d.date - pd.Timestamp("2026-08-03")).dt.days // 7 + 1).astype(int)
    d["week_label"] = "W" + d.week_num.astype(str).str.zfill(2)
    d["weekday"] = d.date.dt.day_name().str[:3]
    d["weekday_num"] = d.date.dt.day_of_week + 1
    d["month"] = d.date.dt.strftime("%b %Y")
    d["is_post_launch"] = d.date >= pd.Timestamp("2026-09-28")
    d["period_flag"] = np.select([d.date > pd.Timestamp("2026-11-22"), d.is_post_launch],
                                 ["Forecast window", "Since launch"], "Pre-launch")
    return d


def dim_hour() -> pd.DataFrame:
    rider = load_rider_cost()
    h = pd.DataFrame({"hour": range(24)})
    h["hour_label"] = h.hour.map(lambda x: f"{x:02d}:00")
    h["period"] = np.where(h.hour < 4, "Night", "Day")
    h["hour_band"] = pd.cut(h.hour, [-1, 3, 5, 11, 16, 21, 23],
                            labels=["00-04 Night", "04-06 Early", "06-12 Morning", "12-17 Afternoon",
                                    "17-22 Evening", "22-24 Late"]).astype(str)
    h["rider_cost_per_order"] = h.hour.map(rider)
    return h


def export(verbose: bool = True, csv: bool = False) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    oc = pd.read_parquet(PROCESSED_DIR / "orders_clean.parquet")
    rf = pd.read_parquet(PROCESSED_DIR / "refunds_clean.parquet")
    sn = pd.read_parquet(PROCESSED_DIR / "store_nights.parquet")
    u = pd.read_parquet(PROCESSED_DIR / "experiment_users.parquet")
    stores = pd.read_parquet(PROCESSED_DIR / "dim_stores.parquet")
    cust = pd.read_parquet(PROCESSED_DIR / "dim_customers.parquet")
    feats = pd.read_parquet(PROCESSED_DIR / "customer_features.parquet")

    # ---------------- stand-in ids: the competition's own ids never leave data/processed (src/privacy.py)
    people, orders_map = customer_ids(), stand_ins(oc.order_id)
    e, oc, u, feats, cust = (replace_ids(x, "customer_id", people) for x in (e, oc, u, feats, cust))
    e, oc = replace_ids(e, "order_id", orders_map), replace_ids(oc, "order_id", orders_map)
    rf = replace_ids(replace_ids(rf, "parent_order_id", orders_map), "order_id", stand_ins(rf.order_id))

    # ---------------- FactOrders: delivered rows from the economics table + cancelled rows (no economics)
    econ_cols = ["gmv", "discount", "delivery_fee", "refund_amount", "goods_margin", "net_revenue", "rider_cost",
                 "packaging_cost", "variable_cm", "store_cost_alloc", "cm"]
    d = e[["order_id", "customer_id", "store_id", "city", "order_date", "hour_ist", "experiment_group", "promo_code",
           "promised_minutes", "delivered_minutes", "on_time"] + econ_cols].copy()
    d["status"] = "DELIVERED"
    c = oc[oc.status == "CANCELLED"][["order_id", "customer_id", "store_id", "city", "order_date", "hour_ist",
                                      "experiment_group", "promo_code", "promised_minutes", "gmv"]].copy()
    c["basket_value"] = c.pop("gmv")
    for col in econ_cols:
        c[col] = 0.0
    c["delivered_minutes"] = np.nan
    c["on_time"] = np.nan
    c["status"] = "CANCELLED"
    d["basket_value"] = d.gmv
    fo = pd.concat([d, c], ignore_index=True)
    fo["date_key"] = _date_key(fo.order_date)
    fo["city_key"] = fo.city.map(CKEY)
    fo["group_key"] = fo.experiment_group.map(GKEY)
    fo["hour"] = fo.hour_ist.astype(int)
    fo["on_time"] = pd.to_numeric(fo.on_time.astype(object), errors="coerce").astype("float")  # 1/0, NaN if cancelled
    if fo.loc[fo.status == "DELIVERED", "on_time"].isna().any():
        raise ValueError("on_time missing for delivered orders")
    fo["promo_code"] = fo.promo_code.fillna("").replace("", "none")
    fo = fo[["order_id", "date_key", "hour", "city_key", "store_id", "customer_id", "group_key", "status",
             "promo_code", "basket_value"] + econ_cols + ["promised_minutes", "delivered_minutes", "on_time"]]

    # ---------------- FactRefunds: attributed to the parent order's date, hour, city, store, arm
    par = e.set_index("order_id")
    fr = rf[["order_id", "parent_order_id", "refund_amount", "refund_ts_ist"]].rename(columns={"order_id": "refund_id"})
    p = par.loc[fr.parent_order_id]
    fr["date_key"] = _date_key(pd.Series(p.order_date.values)).values
    fr["hour"] = p.hour_ist.values.astype(int)
    fr["city_key"] = p.city.map(CKEY).values
    fr["store_id"] = p.store_id.values
    fr["customer_id"] = p.customer_id.values
    fr["group_key"] = p.experiment_group.map(GKEY).values
    fr["refund_date"] = pd.to_datetime(fr.refund_ts_ist).dt.date.astype(str)
    fr = fr.drop(columns="refund_ts_ist")

    # ---------------- FactStoreCosts: every night-enabled store x night since launch
    fs = sn[["store_id", "city", "night_date", "n_orders", "store_cost", "unabsorbed_cost"]].copy()
    fs["date_key"] = _date_key(fs.night_date)
    fs["city_key"] = fs.city.map(CKEY)
    fs["allocated_cost"] = fs.store_cost - fs.unabsorbed_cost
    fs = fs[["store_id", "date_key", "city_key", "n_orders", "store_cost", "allocated_cost", "unabsorbed_cost"]]

    # ---------------- FactExperiment: one row per ASSIGNED user (zero-order users included)
    fe = u[["customer_id", "experiment_group", "city", "signup_cohort", "pre_active", "night_orders", "day_orders",
            "total_orders", "night_converted", "night_repeat", "night_gmv", "night_net_revenue", "night_variable_cm",
            "total_variable_cm", "night_active_w13_16"]].copy()
    fe["group_key"] = fe.pop("experiment_group").map(GKEY)
    fe["city_key"] = fe.pop("city").map(CKEY)

    # ---------------- FactExperimentWeekly: week x group (assigned users constant)
    panel = pd.read_parquet(PROCESSED_DIR / "experiment_weekly_panel.parquet")
    wk = panel.groupby(["week_num", "experiment_group"]).agg(night_orders=("night_orders", "sum")).reset_index()
    wk["assigned_users"] = wk.experiment_group.map(u.experiment_group.value_counts())
    wk["group_key"] = wk.pop("experiment_group").map(GKEY)
    wl = pd.read_csv(TABLES_DIR / "experiment_weekly.csv")
    wk = wk.merge(wl[["week_num", "rel_lift_pct", "rel_lift_ci_low", "rel_lift_ci_high", "p_value"]], on="week_num")

    # ---------------- forecasts (labelled FORECAST) + actual history
    fd = pd.read_csv(TABLES_DIR / "forecast_28d.csv", parse_dates=["date"])
    hist = pd.read_csv(TABLES_DIR / "forecast_history.csv", parse_dates=["date"])
    fd["kind"] = "Forecast"
    hist["kind"] = "Actual"
    ff = pd.concat([hist.rename(columns={"actual": "value"}),
                    fd.rename(columns={"forecast": "value"})[["date", "series", "value", "lo80", "hi80", "lo95",
                                                              "hi95", "model", "kind"]]], ignore_index=True)
    ff["date_key"] = _date_key(ff.date)
    ff = ff.drop(columns="date")
    fh = pd.read_csv(TABLES_DIR / "forecast_hourly_28d.csv", parse_dates=["date"])
    fh["date_key"] = _date_key(fh.date)
    fh = fh.drop(columns="date")

    # ---------------- dimensions
    dc = pd.DataFrame({"city_key": list(CKEY.values()), "city": list(CKEY.keys())})
    ds = stores.copy()
    ds["night_enabled"] = ds.night_enabled.astype(str).str.lower().eq("true")
    dcu = cust.merge(feats[["customer_id", "segment"]], on="customer_id", how="left")
    dcu = dcu.merge(u[["customer_id", "signup_cohort"]], on="customer_id", how="left")
    dcu["segment"] = dcu.segment.fillna("Inactive since launch")
    dcu["signup_month"] = pd.to_datetime(dcu.pop("signup_date")).dt.strftime("%Y-%m")      # a day would be needless detail

    # ---------------- lookups (validated analysis outputs)
    rec = pd.read_csv(TABLES_DIR / "city_recommendations.csv")
    rec["city_key"] = rec.city.map(CKEY)
    sbe = pd.read_csv(TABLES_DIR / "intel_store_breakeven.csv")
    exr = pd.read_csv(TABLES_DIR / "experiment_outcomes.csv")
    scen = pd.concat([pd.read_csv(TABLES_DIR / "whatif_presets.csv").assign(source="presets"),
                      pd.read_csv(TABLES_DIR / "whatif_scenarios.csv").rename(columns={"night_cm_8wk": "cm"})
                      .assign(source="recommended", kind="HYPOTHETICAL")], ignore_index=True)
    scen.loc[scen.scenario.str.startswith("A. As observed"), "kind"] = "OBSERVED"

    tables = dict(FactOrders=fo, FactRefunds=fr, FactStoreCosts=fs, FactExperiment=fe, FactExperimentWeekly=wk,
                  FactForecast=ff, FactHourlyForecast=fh, DimDate=dim_date(), DimHour=dim_hour(), DimCity=dc,
                  DimStore=ds, DimCustomer=dcu, DimExperimentGroup=GROUPS, CityRecommendations=rec,
                  StoreBreakEven=sbe, ExperimentResults=exr, ScenarioResults=scen)
    sizes = {}
    for name, t in tables.items():
        t.to_parquet(OUT / f"{name}.parquet", index=False, compression="zstd")
        sizes[name] = len(t)
        if csv:
            (OUT / "csv").mkdir(exist_ok=True)
            t.to_csv(OUT / "csv" / f"{name}.csv", index=False)
    if verbose:
        print(sizes, round(sum(p.stat().st_size for p in OUT.glob("*.parquet")) / 1e6, 1), "MB")
    return sizes


if __name__ == "__main__":
    export(csv="--csv" in sys.argv)
