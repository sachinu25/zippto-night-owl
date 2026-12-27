"""Profitability Intelligence Engine (night vs day), built on the validated order economics.

Every table is OBSERVED (computed from cleaned data since launch) unless its name says
'sensitivity', in which case one cost input is varied and everything else is held at observed values.

Outputs (reports/tables/intel_*.csv + intel_summary.json):
  intel_city_hour          city x IST hour: orders, CM/order, variable CM/order           (heatmap)
  intel_store_hour         night store x night hour: orders/night, variable CM/order        (heatmap)
  intel_decomposition      per-order CM decomposition by period and by city (night)
  intel_store_breakeven    store break-even at the observed mix and at the paid fee, gap, status
  intel_marginal           marginal (incremental) vs average CM of a night order, by city and arm
  intel_cost_structure     fixed vs variable cost, operating leverage, by city (night) and period
  intel_rider_sensitivity  night CM and break-even under rider cost changes (-30% .. +30%)
  intel_leakage            discount, refund and waived-fee leakage, by period / promo / city
  intel_customer_value     customer contribution deciles (16 weeks, observed)
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from src.config import CITIES, GROSS_MARGIN, NIGHT_STORE_COST, PROCESSED_DIR, TABLES_DIR

NIGHTS = 56


def _load():
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    sn = pd.read_parquet(PROCESSED_DIR / "store_nights.parquet")
    return e, sn


def city_hour(post: pd.DataFrame) -> pd.DataFrame:
    g = post.groupby(["city", "hour_ist"]).agg(orders=("order_id", "size"), cm=("cm", "sum"),
                                                vcm=("variable_cm", "sum"), gmv=("gmv", "sum")).reset_index()
    g["cm_po"] = g.cm / g.orders
    g["vcm_po"] = g.vcm / g.orders
    g["orders_per_day"] = g.orders / NIGHTS
    return g


def store_hour(night: pd.DataFrame) -> pd.DataFrame:
    g = night.groupby(["city", "store_id", "hour_ist"]).agg(orders=("order_id", "size"), vcm=("variable_cm", "sum"),
                                                            cm=("cm", "sum")).reset_index()
    g["orders_per_night"] = g.orders / NIGHTS
    g["vcm_po"] = g.vcm / g.orders
    g["cm_po"] = g.cm / g.orders
    return g


def decomposition(post: pd.DataFrame) -> pd.DataFrame:
    rows = []
    groups = [("Night", "All cities", post[post.is_night]), ("Day", "All cities", post[~post.is_night])]
    groups += [("Night", c, post[post.is_night & (post.city == c)]) for c in CITIES]
    for period, city, d in groups:
        n = len(d)
        rows.append(dict(period=period, city=city, orders=n, gmv_po=d.gmv.sum() / n, discount_po=d.discount.sum() / n,
                         goods_margin_po=d.goods_margin.sum() / n, delivery_fee_po=d.delivery_fee.sum() / n,
                         net_revenue_po=d.net_revenue.sum() / n, rider_cost_po=d.rider_cost.sum() / n,
                         packaging_po=d.packaging_cost.sum() / n, variable_cm_po=d.variable_cm.sum() / n,
                         store_cost_po=d.store_cost_alloc.sum() / n, cm_po=d.cm.sum() / n,
                         discount_margin_lost_po=GROSS_MARGIN * d.discount.sum() / n))
    return pd.DataFrame(rows)


def store_breakeven(night: pd.DataFrame, sn: pd.DataFrame) -> pd.DataFrame:
    g = night.groupby(["store_id", "city"]).agg(orders=("order_id", "size"), vcm=("variable_cm", "sum")).reset_index()
    paid = night[night.experiment_group == "control"].groupby("store_id").variable_cm.mean().rename("vcm_po_paid")
    g = g.merge(paid, on="store_id")
    g["avg_orders_per_night"] = g.orders / NIGHTS
    g["vcm_po"] = g.vcm / g.orders
    g["break_even_orders"] = NIGHT_STORE_COST / g.vcm_po
    g["break_even_orders_if_all_paid"] = NIGHT_STORE_COST / g.vcm_po_paid
    g["gap_orders_per_night"] = g.avg_orders_per_night - g.break_even_orders
    g["night_cm"] = g.vcm - NIGHT_STORE_COST * NIGHTS
    g["cm_po"] = g.night_cm / g.orders
    above = sn.merge(g[["store_id", "break_even_orders"]], on="store_id")
    share = (above.n_orders >= above.break_even_orders).groupby(above.store_id).mean().rename("share_nights_above_be")
    g = g.merge(share, on="store_id")
    g["status"] = np.select(
        [g.night_cm >= 0, g.avg_orders_per_night >= g.break_even_orders_if_all_paid],
        ["Profitable now", "Profitable if all customers pay INR 25"], "Below break-even even at INR 25")
    return g.sort_values("night_cm").reset_index(drop=True)


def marginal(night: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for c in ["All cities"] + CITIES:
        d = night if c == "All cities" else night[night.city == c]
        for arm in ["all", "control", "free_delivery"]:
            x = d if arm == "all" else d[d.experiment_group == arm]
            rows.append(dict(city=c, arm=arm, orders=len(x), average_cm_po=x.cm.mean(),
                             marginal_cm_per_extra_order=x.variable_cm.mean(),
                             fixed_cost_po=x.store_cost_alloc.mean()))
    out = pd.DataFrame(rows)
    out["note"] = "An extra order at an open store adds its variable CM; the INR 2,300 store-night cost does not change."
    return out


def cost_structure(post: pd.DataFrame) -> pd.DataFrame:
    rows = []
    groups = [("Day", "All cities", post[~post.is_night]), ("Night", "All cities", post[post.is_night])]
    groups += [("Night", c, post[post.is_night & (post.city == c)]) for c in CITIES]
    for period, city, d in groups:
        variable = d.rider_cost.sum() + d.packaging_cost.sum()
        fixed = d.store_cost_alloc.sum()
        cm = d.cm.sum()
        rows.append(dict(period=period, city=city, orders=len(d), net_revenue=d.net_revenue.sum(), variable_cost=variable,
                         fixed_cost=fixed, total_cost=variable + fixed, fixed_share_of_cost=fixed / (variable + fixed),
                         variable_cm=d.variable_cm.sum(), cm=cm,
                         # volume increase (same mix, same fixed cost) needed for CM = 0; 0 if already profitable
                         volume_increase_to_break_even_pct=max(0.0, -100 * cm / d.variable_cm.sum())))
    return pd.DataFrame(rows)


def rider_sensitivity(night: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for pct in range(-30, 31, 10):
        vcm = night.variable_cm + night.rider_cost * (-pct / 100)
        tot = vcm.sum() - NIGHT_STORE_COST * 16 * NIGHTS
        rows.append(dict(rider_cost_change_pct=pct, night_rider_cost_po=night.rider_cost.mean() * (1 + pct / 100),
                         night_vcm_po=vcm.mean(), night_cm_8wk=tot, night_cm_po=tot / len(night),
                         break_even_orders_per_store_night=NIGHT_STORE_COST / vcm.mean()))
    return pd.DataFrame(rows)


def leakage(post: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for period in ["Night", "Day"]:
        d = post[post.period == period]
        rows.append(dict(kind="discount", group=period, base_gmv=d.gmv.sum(), amount=d.discount.sum(),
                         pct_of_gmv=100 * d.discount.sum() / d.gmv.sum(), margin_impact=-GROSS_MARGIN * d.discount.sum(),
                         orders_affected=int((d.discount > 0).sum())))
        rows.append(dict(kind="refund", group=period, base_gmv=d.gmv.sum(), amount=d.refund_amount.sum(),
                         pct_of_gmv=100 * d.refund_amount.sum() / d.gmv.sum(),
                         margin_impact=-GROSS_MARGIN * d.refund_amount.sum(),
                         orders_affected=int((d.refund_amount > 0).sum())))
    for code in ["SAVE15", "NIGHT15"]:
        d = post[post.promo_code == code]
        rows.append(dict(kind="discount_by_code", group=code, base_gmv=d.gmv.sum(), amount=d.discount.sum(),
                         pct_of_gmv=100 * d.discount.sum() / d.gmv.sum() if len(d) else 0,
                         margin_impact=-GROSS_MARGIN * d.discount.sum(), orders_affected=len(d)))
    n = post[post.is_night]
    free = n[n.experiment_group == "free_delivery"]
    rows.append(dict(kind="waived_night_fee", group="free_delivery arm", base_gmv=free.gmv.sum(),
                     amount=25.0 * len(free), pct_of_gmv=100 * 25.0 * len(free) / free.gmv.sum(),
                     margin_impact=-25.0 * len(free), orders_affected=len(free)))
    for c in CITIES:
        d = n[n.city == c]
        rows.append(dict(kind="night_refund_by_city", group=c, base_gmv=d.gmv.sum(), amount=d.refund_amount.sum(),
                         pct_of_gmv=100 * d.refund_amount.sum() / d.gmv.sum(),
                         margin_impact=-GROSS_MARGIN * d.refund_amount.sum(),
                         orders_affected=int((d.refund_amount > 0).sum())))
    out = pd.DataFrame(rows)
    out["margin_impact_note"] = np.where(out.kind == "waived_night_fee", "fee revenue forgone (100% margin)",
                                         "22% goods margin on the amount (official CM excludes refunds)")
    return out


def customer_value(e: pd.DataFrame):
    c = e.assign(night_cm=e.cm.where(e.is_night, 0.0)).groupby("customer_id").agg(orders=("order_id", "size"), night_orders=("is_night", "sum"),
                                     cm=("cm", "sum"), variable_cm=("variable_cm", "sum"),
                                     night_cm=("night_cm", "sum"),
                                     gmv=("gmv", "sum")).reset_index()
    c["decile"] = pd.qcut(c.cm.rank(method="first"), 10, labels=[f"D{i}" for i in range(1, 11)])
    tot = c.cm.sum()
    dec = c.groupby("decile", observed=True).agg(customers=("customer_id", "size"), avg_orders=("orders", "mean"),
                                                 avg_night_orders=("night_orders", "mean"), avg_cm=("cm", "mean"),
                                                 total_cm=("cm", "sum"), avg_night_cm=("night_cm", "mean")).reset_index()
    dec["share_of_total_cm_pct"] = 100 * dec.total_cm / tot
    summary = dict(customers=len(c), total_cm=float(tot),
                   top10_share_pct=float(100 * c.nlargest(len(c) // 10, "cm").cm.sum() / tot),
                   negative_cm_customers=int((c.cm < 0).sum()),
                   night_customers_negative_night_cm_pct=float(100 * (c[c.night_orders > 0].night_cm < 0).mean()))
    return dec, summary


def run(verbose=True) -> dict:
    e, sn = _load()
    post = e[e.is_post_launch]
    night = post[post.is_night]
    ch, sh = city_hour(post), store_hour(night)
    dec, sbe, mg = decomposition(post), store_breakeven(night, sn), marginal(night)
    cs, rs, lk = cost_structure(post), rider_sensitivity(night), leakage(post)
    cv, cvs = customer_value(e)
    out = {"intel_city_hour": ch, "intel_store_hour": sh, "intel_decomposition": dec, "intel_store_breakeven": sbe,
           "intel_marginal": mg, "intel_cost_structure": cs, "intel_rider_sensitivity": rs, "intel_leakage": lk,
           "intel_customer_value": cv}
    for k, v in out.items():
        v.to_csv(TABLES_DIR / f"{k}.csv", index=False)
    hr = ch.groupby("hour_ist").agg(orders=("orders", "sum"), cm=("cm", "sum")).reset_index()
    hr["cm_po"] = hr.cm / hr.orders
    city_night = night.groupby("city").agg(orders=("order_id", "size"), cm=("cm", "sum")).reset_index()
    city_night["cm_po"] = city_night.cm / city_night.orders
    summary = dict(
        most_profitable_hours_by_cm_per_order=hr.nlargest(3, "cm_po")[["hour_ist", "cm_po", "orders"]].to_dict("records"),
        most_profitable_hours_by_total_cm=hr.nlargest(3, "cm")[["hour_ist", "cm", "orders"]].to_dict("records"),
        worst_hour=hr.nsmallest(1, "cm_po")[["hour_ist", "cm_po"]].to_dict("records")[0],
        most_loss_making_stores=sbe.head(5)[["store_id", "city", "night_cm", "avg_orders_per_night",
                                              "break_even_orders"]].to_dict("records"),
        profitable_stores=sbe[sbe.night_cm >= 0].store_id.tolist(),
        best_city_night=city_night.nlargest(1, "cm_po")[["city", "cm_po"]].to_dict("records")[0],
        stores_profitable_if_all_paid=int((sbe.status != "Below break-even even at INR 25").sum()),
        break_even_orders_blended=float(NIGHT_STORE_COST / night.variable_cm.mean()),
        break_even_orders_paid=float(NIGHT_STORE_COST / night[night.experiment_group == "control"].variable_cm.mean()),
        marginal_cm_per_extra_night_order=float(night.variable_cm.mean()),
        night_fixed_share_of_cost=float(cs[(cs.period == "Night") & (cs.city == "All cities")].fixed_share_of_cost.iloc[0]),
        rider_cost_change_needed_for_break_even_pct=None,
        customer_value=cvs,
        waived_fee_8wk=float(lk[lk.kind == "waived_night_fee"].amount.iloc[0]),
    )
    # rider cost cut that alone would make nights break even (linear in rider cost)
    need = -(night.variable_cm.sum() - NIGHT_STORE_COST * 16 * NIGHTS) / night.rider_cost.sum()
    summary["rider_cost_change_needed_for_break_even_pct"] = float(-100 * need)
    (TABLES_DIR / "intel_summary.json").write_text(json.dumps(summary, indent=2, default=float))
    if verbose:
        print(json.dumps(summary, indent=1, default=float)[:3000])
    return summary


if __name__ == "__main__":
    run()
