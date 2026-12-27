"""What makes a single night order lose money, and which lever alone would fix the night P&L?

  1. Order size      variable margin by basket size and fee, and the smallest basket that pays for its own delivery
  2. Minimum order   would a minimum basket help? Upper bound of the gain, before and after everyone pays the fee
  3. NIGHT15         does the night promo code buy anything? (not randomised: association, with a break-even test)
  4. Same customer   night against day basket of the SAME customers: is the small basket the person or the occasion?
  5. One lever       how far each lever must move, alone, for night to break even

Everything is computed from observed orders. Minimum-order and one-lever figures are HYPOTHETICAL: they hold all
other behaviour constant.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from src.config import GROSS_MARGIN, NIGHT_STORE_COST, PACKAGING_COST, PROCESSED_DIR, TABLES_DIR

NIGHTS, FEE = 56, 25.0
SIZE_BANDS = [0, 200, 300, 400, 500, 700, 1000, 1e9]
SIZE_LABELS = ["Under 200", "200-299", "300-399", "400-499", "500-699", "700-999", "1000+"]


def order_size(n: pd.DataFrame) -> pd.DataFrame:
    d = n.assign(band=pd.cut(n.gmv, SIZE_BANDS, labels=SIZE_LABELS, right=False),
                 fee_status=np.where(n.delivery_fee > 0, "Pays INR 25", "Free delivery"), neg=(n.variable_cm < 0))
    t = d.groupby(["fee_status", "band"], observed=True).agg(orders=("order_id", "size"), vcm_per_order=("variable_cm", "mean"),
                                                             variable_cm=("variable_cm", "sum"), loss_making_pct=("neg", lambda s: 100 * s.mean())).reset_index()
    t["share_of_orders_pct"] = 100 * t.orders / t.groupby("fee_status").orders.transform("sum")
    return t


def break_even_basket(n: pd.DataFrame) -> pd.DataFrame:
    """Basket (after discount) at which an order covers its own rider and packaging: 22% x basket + fee = rider + packaging."""
    rider = float(n.rider_cost.mean())
    rows = []
    for label, fee, d in [("Free delivery", 0.0, n[n.delivery_fee == 0]), ("Pays INR 25", FEE, n[n.delivery_fee > 0])]:
        neg = d.variable_cm < 0
        rows.append(dict(fee_status=label, fee=fee, orders=len(d), break_even_basket=(rider + PACKAGING_COST - fee) / GROSS_MARGIN,
                         loss_making_orders=int(neg.sum()), loss_making_pct=100 * float(neg.mean()),
                         loss_on_those_orders=float(d.variable_cm[neg].sum())))
    return pd.DataFrame(rows)


def minimum_order(n: pd.DataFrame) -> pd.DataFrame:
    """Change in night margin if every order below the minimum disappears. The other extreme (customers top up) is worth more,
    but nothing in the data measures it."""
    ctrl = n[n.delivery_fee > 0]
    rows = []
    for label, d in [("Free delivery", n[n.delivery_fee == 0]), ("Pays INR 25", ctrl)]:
        for m in (150, 200, 250, 300, 350, 400):
            lost = d[d.gmv < m]
            rows.append(dict(fee_status=label, minimum_basket=m, orders_lost=len(lost), orders_lost_pct=100 * len(lost) / len(d),
                             margin_change=float(-lost.variable_cm.sum())))
    return pd.DataFrame(rows)


def night15(n: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    d = n.assign(promo=np.where(n.promo_code.eq("NIGHT15"), "NIGHT15", "No code"))
    t = d.groupby("promo").agg(orders=("order_id", "size"), customers=("customer_id", "nunique"), basket=("gmv", "mean"), basket_sd=("gmv", "std"),
                               discount_per_order=("discount", "mean"), vcm_per_order=("variable_cm", "mean")).reset_index()
    m = smf.ols("gmv ~ C(promo, Treatment('No code')) + C(city) + C(hour_ist) + C(experiment_group)", d).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(d.customer_id)[0]})
    k = [i for i in m.params.index if "NIGHT15" in i][0]
    p = d[d.promo == "NIGHT15"]
    cost = GROSS_MARGIN * float(p.discount.mean())                         # margin given up per promo order (official formula)
    with_code, without = float(p.variable_cm.mean()), float(p.variable_cm.mean()) + cost
    full = (1 - GROSS_MARGIN) * float(p.discount.mean())
    first = n.sort_values("order_ts_ist").groupby("customer_id").head(1)     # did the first night order use the code?
    later = n.groupby("customer_id").size() - 1
    f = first.assign(later=first.customer_id.map(later), code=first.promo_code.eq("NIGHT15"))
    g = f.groupby("code").later
    diff, se = float(g.mean()[True] - g.mean()[False]), float(np.sqrt((g.var() / g.size()).sum()))
    return t, dict(orders=len(p), share_pct=100 * len(p) / len(n), basket_diff=float(m.params[k]),
                   basket_diff_ci=[float(v) for v in m.conf_int().loc[k]], discount_total=float(p.discount.sum()),
                   margin_cost_official=cost * len(p), margin_cost_if_zippto_pays_all=float(p.discount.sum()),
                   orders_that_must_be_extra_pct=100 * (1 - with_code / without),
                   orders_that_must_be_extra_pct_full=100 * (1 - (with_code - full) / without),
                   later_orders_diff=diff, later_orders_diff_ci=[diff - 1.96 * se, diff + 1.96 * se])


def same_customer(post: pd.DataFrame) -> dict:
    a = post.groupby(["customer_id", "is_night"]).gmv.mean().unstack()
    both = a.dropna()
    d = both[True] - both[False]
    se = float(d.std() / np.sqrt(len(d)))
    day = post[~post.is_night]
    adopters = set(post[post.is_night].customer_id)
    ia = day.customer_id.isin(adopters)
    return dict(customers=len(both), night_basket=float(both[True].mean()), day_basket=float(both[False].mean()), diff=float(d.mean()),
                ci=[float(d.mean() - 1.96 * se), float(d.mean() + 1.96 * se)], night_users_day_aov=float(day[ia].gmv.mean()),
                other_users_day_aov=float(day[~ia].gmv.mean()))


def one_lever(n: pd.DataFrame, store_nights: int) -> pd.DataFrame:
    """Change needed in ONE lever for night CM = 0, today (half of users free) and if everyone paid INR 25."""
    fixed = store_nights * NIGHT_STORE_COST
    ctrl = n[n.delivery_fee > 0]
    users = pd.read_parquet(PROCESSED_DIR / "dim_experiment_assignment.parquet")
    pay_orders = len(ctrl) / float((users.experiment_group == "control").mean())
    rows = []
    goods_all = float((GROSS_MARGIN * (n.gmv - n.discount)).mean())
    rider = float(n.rider_cost.mean())
    for label, orders, fee in [("Today (half of customers free)", len(n), float(n.delivery_fee.mean())), ("Everyone pays INR 25", pay_orders, FEE)]:
        vcm = goods_all + fee - rider - PACKAGING_COST
        gap = fixed / orders - vcm                                       # margin per order still missing
        rows += [dict(basis=label, lever=l, unit=u, needed=v, current=cur) for l, u, v, cur in [
            ("Night orders", "% more", 100 * (fixed / (vcm * orders) - 1), orders),
            ("Basket size", "% larger", 100 * gap / goods_all, float(n.gmv.mean())),
            ("Night fee on every order", "INR more", gap, fee),
            ("Rider cost per order", "% lower", 100 * gap / rider, rider),
            ("Store cost per night", "% lower", 100 * (1 - vcm * orders / fixed), NIGHT_STORE_COST),
            ("Night stores (all demand kept)", "of 16 must go", 16 - np.floor(vcm * orders / (NIGHTS * NIGHT_STORE_COST)), 16)]]
    return pd.DataFrame(rows)


def run(verbose=True) -> dict:
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    post = e[e.is_post_launch]
    n = post[post.is_night]
    sn = len(pd.read_parquet(PROCESSED_DIR / "store_nights.parquet"))
    size, be, mo = order_size(n), break_even_basket(n), minimum_order(n)
    promo, ps = night15(n)
    lev = one_lever(n, sn)
    for name, df in [("margin_order_size", size), ("margin_break_even_basket", be), ("margin_minimum_order", mo),
                     ("margin_night15", promo), ("margin_one_lever", lev)]:
        df.to_csv(TABLES_DIR / f"{name}.csv", index=False)
    s = dict(night15=ps, same_customer=same_customer(post))
    (TABLES_DIR / "margin_summary.json").write_text(json.dumps(s, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 200); pd.set_option("display.max_columns", 30)
        for d in (size, be, mo, promo, lev):
            print(d.round(2).to_string(), "\n")
        print(json.dumps(s, indent=1, default=float))
    return s


if __name__ == "__main__":
    run()
