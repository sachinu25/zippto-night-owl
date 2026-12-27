"""Unit-economics deep dive: hourly, city, store, weekly, cost waterfall, break-even,
refund sensitivity and the impact of each cleaning decision on the headline numbers.

Run: python -m src.economics.analysis   -> reports/tables/econ_*.csv + econ_summary.json
"""
from __future__ import annotations

import json

import pandas as pd

from src.config import (GROSS_MARGIN, IST_OFFSET, LAUNCH_TS, NIGHT_STORE_COST,
                        PACKAGING_COST, PROCESSED_DIR, RAW_DIR, TABLES_DIR, load_rider_cost)
from src.economics.unit_economics import period_summary


def load():
    econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    sn = pd.read_parquet(PROCESSED_DIR / "store_nights.parquet")
    return econ, sn


def hourly(econ):
    post = econ[econ.is_post_launch]
    h = post.groupby("hour_ist").agg(orders=("order_id", "size"), aov=("gmv", "mean"),
                                     net_revenue_po=("net_revenue", "mean"), rider_cost_po=("rider_cost", "mean"),
                                     store_cost_po=("store_cost_alloc", "mean"), variable_cm_po=("variable_cm", "mean"),
                                     cm_po=("cm", "mean"), cm_total=("cm", "sum")).reset_index()
    h["orders_per_day"] = h["orders"] / 56
    return h


def city_period(econ, sn):
    return period_summary(econ, sn, by=["city"])


def store_night_pnl(econ, sn):
    post_n = econ[econ.is_post_launch & econ.is_night]
    s = post_n.groupby("store_id").agg(city=("city", "first"), night_orders=("order_id", "size"),
                                       variable_cm=("variable_cm", "sum"), gmv=("gmv", "sum")).reset_index()
    cost = sn.groupby("store_id").agg(store_cost=("store_cost", "sum"), nights=("night_date", "size"),
                                      avg_orders_per_night=("n_orders", "mean"),
                                      min_orders=("n_orders", "min")).reset_index()
    s = s.merge(cost, on="store_id")
    s["night_cm"] = s["variable_cm"] - s["store_cost"]
    s["cm_per_order"] = s["night_cm"] / s["night_orders"]
    s["vcm_per_order"] = s["variable_cm"] / s["night_orders"]
    s["break_even_orders_per_night"] = NIGHT_STORE_COST / s["vcm_per_order"]
    # store-night level: how many individual nights lost money
    vcm_sn = post_n.groupby(["store_id", "order_date"])["variable_cm"].sum()
    snn = sn.set_index(["store_id", "night_date"]).copy()
    snn["variable_cm"] = vcm_sn.reindex(snn.index).fillna(0).to_numpy()
    snn["night_cm"] = snn["variable_cm"] - snn["store_cost"]
    loss_nights = snn.groupby(level=0)["night_cm"].apply(lambda x: (x < 0).sum()).rename("loss_nights")
    s = s.merge(loss_nights, left_on="store_id", right_index=True)
    s["loss_night_share"] = s["loss_nights"] / s["nights"]
    return s.sort_values("cm_per_order"), snn.reset_index()


def night_hour_slots(econ, sn):
    """Which of the four night hours carry the store cost? Store cost is a fixed block per
    store-night; here it is spread pro-rata to orders (= the allocation in use)."""
    pn = econ[econ.is_post_launch & econ.is_night]
    return pn.groupby(["city", "hour_ist"]).agg(orders=("order_id", "size"),
                                                vcm_po=("variable_cm", "mean"),
                                                orders_per_store_night=("order_id", lambda x: len(x) / (4 * 56))
                                                ).reset_index()


def weekly(econ, sn):
    w = period_summary(econ, sn, by=["week_num"], post_only=False)
    return w.sort_values(["week_num", "period"])


def waterfall(econ, sn):
    out = []
    for period in ["Night", "Day"]:
        d = econ[econ.is_post_launch & (econ.period == period)]
        n = len(d)
        store = len(sn) * NIGHT_STORE_COST if period == "Night" else 0.0
        steps = [("GMV", d.gmv.sum()), ("- Discount", -d.discount.sum()),
                 ("= Net goods value", (d.gmv - d.discount).sum()),
                 ("Goods margin 22%", d.goods_margin.sum()), ("+ Delivery fee", d.delivery_fee.sum()),
                 ("= Net revenue", d.net_revenue.sum()), ("- Rider cost", -d.rider_cost.sum()),
                 ("- Packaging", -d.packaging_cost.sum()), ("= Variable CM", d.variable_cm.sum()),
                 ("- Night store cost", -store), ("= Contribution margin", d.variable_cm.sum() - store)]
        for k, v in steps:
            out.append(dict(period=period, step=k, total_inr=v, per_order_inr=v / n))
    return pd.DataFrame(out)


def refund_sensitivity(econ, sn):
    rows = []
    total_store = len(sn) * NIGHT_STORE_COST
    for period in ["Night", "Day"]:
        d = econ[econ.is_post_launch & (econ.period == period)]
        store = total_store if period == "Night" else 0
        n = len(d)
        rows.append(dict(period=period, official_cm_po=(d.variable_cm.sum() - store) / n,
                         refund_reverses_margin_cm_po=(d.variable_cm.sum() - GROSS_MARGIN * d.refund_amount.sum() - store) / n,
                         refund_full_writeoff_cm_po=(d.variable_cm.sum() - d.refund_amount.sum() - store) / n))
    return pd.DataFrame(rows)


def outlier_sensitivity(econ, sn):
    """Night and day margins with and without the flagged GMV outliers (they are kept in every headline)."""
    flagged = pd.read_parquet(PROCESSED_DIR / "orders_clean.parquet", columns=["order_id", "is_gmv_outlier"]).query("is_gmv_outlier").order_id
    post = econ[econ.is_post_launch]
    store, rows = len(sn) * NIGHT_STORE_COST, []
    for label, d in [("All delivered orders", post), ("Without the GMV outliers", post[~post.order_id.isin(flagged)])]:
        n, day = d[d.is_night], d[~d.is_night]
        rows.append(dict(scenario=label, orders=len(d), orders_removed=len(post) - len(d), night_cm_per_order=(n.variable_cm.sum() - store) / len(n),
                         night_aov=n.gmv.mean(), day_cm_per_order=day.variable_cm.mean(), largest_basket=econ.gmv.max()))
    return pd.DataFrame(rows)


def conditions(econ, sn):
    """Under what conditions is a night order profitable?"""
    pn = econ[econ.is_post_launch & econ.is_night]
    out = {}
    vcm = pn.variable_cm.mean()
    out["night_variable_cm_per_order"] = vcm
    out["break_even_orders_per_store_night"] = NIGHT_STORE_COST / vcm
    out["actual_avg_orders_per_store_night"] = sn.n_orders.mean()
    out["share_store_nights_above_break_even"] = float((sn.n_orders >= NIGHT_STORE_COST / vcm).mean())
    for grp, g in pn.groupby("experiment_group"):
        out[f"vcm_per_order_{grp}"] = g.variable_cm.mean()
        out[f"break_even_orders_{grp}"] = NIGHT_STORE_COST / g.variable_cm.mean()
    # basket size needed (for an average night order) to cover store cost at current volume
    alloc = len(sn) * NIGHT_STORE_COST / len(pn)
    fee = pn.delivery_fee.mean(); disc_rate = pn.discount.sum() / pn.gmv.sum()
    out["avg_store_cost_per_night_order"] = alloc
    out["break_even_night_aov_at_current_volume"] = (58 + PACKAGING_COST + alloc - fee) / (GROSS_MARGIN * (1 - disc_rate))
    # paid-fee scenario per city
    return out


def cleaning_impact():
    """Headline night metrics under naive handling vs the cleaned pipeline (for the walkthrough)."""
    raw = pd.read_csv(RAW_DIR / "orders.csv", dtype=str, keep_default_na=False)
    rider = load_rider_cost()
    ts_naive = pd.to_datetime(raw.created_at.str.replace("T", " ").str.replace("Z", ""))
    is_utc = raw.created_at.str.endswith("Z")
    ts_ist = ts_naive + pd.to_timedelta(is_utc.astype(int) * IST_OFFSET.value, unit="ns")
    raw["gmv_n"] = raw.gmv.astype(float); raw["disc_n"] = raw.discount.astype(float); raw["fee_n"] = raw.delivery_fee.astype(float)

    def metrics(df, ts, label, store_nights=896):
        hr = ts.loc[df.index].dt.hour
        post = ts.loc[df.index] >= LAUNCH_TS
        night = (hr < 4) & post
        d = df.assign(hr=hr)
        vcm = GROSS_MARGIN * (d.gmv_n - d.disc_n) + d.fee_n - d.hr.map(rider) - PACKAGING_COST
        n_night = int(night.sum())
        cm_night = (vcm[night].sum() - store_nights * NIGHT_STORE_COST) / n_night
        pre_night = int(((hr < 4) & ~post).sum())
        return dict(scenario=label, rows=len(df), night_orders_since_launch=n_night,
                    night_share_pct=100 * n_night / int(post.sum()),
                    night_cm_per_order=cm_night, pre_launch_night_orders=pre_night,
                    gmv_since_launch=float(d.gmv_n[post].sum()))
    base = raw[raw.status == "DELIVERED"]
    rows = [metrics(base, ts_naive, "Naive: raw DELIVERED rows, no UTC fix, dups + tests kept")]
    rows.append(metrics(base, ts_ist, "UTC fixed only"))
    dd = raw.drop_duplicates("order_id")
    dd = dd[dd.status == "DELIVERED"]
    rows.append(metrics(dd, ts_ist, "UTC fixed + duplicates removed"))
    cl = dd[dd.is_test == "False"]
    rows.append(metrics(cl, ts_ist, "Fully cleaned (UTC + dedupe + tests removed)"))
    ex = raw.drop_duplicates()
    ex = ex[(ex.status == "DELIVERED") & (ex.is_test == "False")]
    rows.append(metrics(ex, ts_ist, "Alt: exact-row dedupe only (misses UTC/IST twins)"))
    return pd.DataFrame(rows)


def run(verbose=True):
    econ, sn = load()
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    h = hourly(econ); h.to_csv(TABLES_DIR / "econ_hourly.csv", index=False)
    cp = city_period(econ, sn); cp.to_csv(TABLES_DIR / "econ_city_period.csv", index=False)
    st, snn = store_night_pnl(econ, sn); st.to_csv(TABLES_DIR / "econ_store_night.csv", index=False)
    snn.to_parquet(PROCESSED_DIR / "store_night_pnl.parquet", index=False)
    slots = night_hour_slots(econ, sn); slots.to_csv(TABLES_DIR / "econ_night_slots.csv", index=False)
    wk = weekly(econ, sn); wk.to_csv(TABLES_DIR / "econ_weekly.csv", index=False)
    wf = waterfall(econ, sn); wf.to_csv(TABLES_DIR / "econ_waterfall.csv", index=False)
    rs = refund_sensitivity(econ, sn); rs.to_csv(TABLES_DIR / "econ_refund_sensitivity.csv", index=False)
    outlier_sensitivity(econ, sn).to_csv(TABLES_DIR / "econ_outlier_sensitivity.csv", index=False)
    cond = conditions(econ, sn)
    imp = cleaning_impact(); imp.to_csv(TABLES_DIR / "cleaning_impact.csv", index=False)
    # city x experiment group night CM (store cost allocated per order, same for both groups)
    pn = econ[econ.is_post_launch & econ.is_night]
    cg = pn.groupby(["city", "experiment_group"]).agg(orders=("order_id", "size"), vcm_po=("variable_cm", "mean"),
                                                      cm_po=("cm", "mean")).reset_index()
    cg.to_csv(TABLES_DIR / "econ_city_group.csv", index=False)
    # city paid-only scenario: what if every night order paid the INR 25 fee (volume as control)?
    summary = dict(conditions=cond,
                   overall=period_summary(econ, sn).set_index("period")[["orders", "gmv", "net_revenue", "variable_cm",
                                                                        "store_cost_total", "cm", "cm_per_order", "aov"]].to_dict("index"))
    (TABLES_DIR / "econ_summary.json").write_text(json.dumps(summary, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 250)
        print(h.round(2).to_string()); print(cp.round(2).to_string()); print(st.round(2).to_string())
        print(wk[["week_num", "period", "orders", "cm", "cm_per_order"]].round(2).to_string())
        print(wf.round(2).to_string()); print(rs.round(2)); print(json.dumps(cond, indent=1, default=float))
        print(imp.round(2).to_string()); print(cg.round(2))
    return summary


if __name__ == "__main__":
    run()
