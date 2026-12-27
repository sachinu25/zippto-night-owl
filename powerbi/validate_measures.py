"""Validate the DAX measures (powerbi/measures.dax) against the SQL / Python answers.

    python -m powerbi.validate_measures          # writes powerbi/validation_report.md + .json

Power BI Desktop is not available in this environment, so the DAX cannot be executed here. Instead,
each measure is EMULATED in pandas exactly as written: same tables (powerbi/data/*.parquet, the files
Power BI imports), same relationships (single-direction, dimension -> fact), same filter-context rules
(a slicer on a dimension filters only the facts related to it). The emulation is then compared with:
  1. reports/tables/answers.json - the 12 answers, already reconciled SQL (DuckDB) == pandas;
  2. an independent DuckDB SQL query over the same star-schema parquet files;
  3. src/bonus/whatif.simulate() for the what-if measure;
  4. a synthetic zero-order store-night, to show the store-cost allocation never double counts.
When the PBIX is built, re-check the headline cards against the "expected" column in the report.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.config import CITIES, DQ_DIR, TABLES_DIR  # noqa: E402

DATA = ROOT / "powerbi" / "data"
NIGHT_HOURS = {0, 1, 2, 3}
STORE_NIGHT_COST = 2300.0
TOL = 0.01          # INR / count tolerance for totals (answers.json is rounded to 2 dp)


# ------------------------------------------------------------------ model
def load_model(data_dir: Path = DATA) -> dict[str, pd.DataFrame]:
    t = {p.stem: pd.read_parquet(p) for p in data_dir.glob("*.parquet")}
    for k in t:   # pandas 3 'str' dtype -> object, for duckdb 1.1
        for c in t[k].columns:
            if str(t[k][c].dtype) in ("str", "string"):
                t[k][c] = t[k][c].astype(object)
    dd = t["DimDate"][["date_key", "is_post_launch", "week_num"]]
    dh = t["DimHour"][["hour", "period"]]
    dc = t["DimCity"]
    dg = t["DimExperimentGroup"][["group_key", "experiment_group"]]
    t["_fo"] = t["FactOrders"].merge(dd, on="date_key").merge(dh, on="hour").merge(dc, on="city_key").merge(dg, on="group_key")
    t["_fr"] = t["FactRefunds"].merge(dd, on="date_key").merge(dh, on="hour").merge(dc, on="city_key").merge(dg, on="group_key")
    t["_fs"] = t["FactStoreCosts"].merge(dd, on="date_key").merge(dc, on="city_key")
    t["_fe"] = t["FactExperiment"].merge(dc, on="city_key").merge(dg, on="group_key")
    return t


@dataclass
class Ctx:
    """A Power BI filter context: slicers on dimensions (None = not filtered)."""
    period: str | None = None             # DimHour[period]
    hours: set | None = None              # DimHour[hour]
    post_launch: bool | None = None       # DimDate[is_post_launch]
    cities: list | None = None            # DimCity[city]
    stores: list | None = None            # DimStore[store_id]
    group: str | None = None              # DimExperimentGroup[experiment_group]
    customers: list | None = None         # DimCustomer[customer_id]
    promo: list | None = None             # FactOrders[promo_code]
    extra: dict = field(default_factory=dict)

    def with_(self, **kw) -> "Ctx":
        d = {**self.__dict__, **kw}
        return Ctx(**d)


def _f(df: pd.DataFrame, ctx: Ctx, has_hour=True, has_group=True, has_customer=True, has_promo=True) -> pd.DataFrame:
    m = pd.Series(True, index=df.index)
    if has_hour and ctx.period is not None: m &= df["period"] == ctx.period
    if has_hour and ctx.hours is not None: m &= df["hour"].isin(ctx.hours)
    if ctx.post_launch is not None and "is_post_launch" in df: m &= df["is_post_launch"] == ctx.post_launch
    if ctx.cities is not None: m &= df["city"].isin(ctx.cities)
    if ctx.stores is not None and "store_id" in df: m &= df["store_id"].isin(ctx.stores)
    if has_group and ctx.group is not None: m &= df["experiment_group"] == ctx.group
    if has_customer and ctx.customers is not None: m &= df["customer_id"].isin(ctx.customers)
    if has_promo and ctx.promo is not None and "promo_code" in df: m &= df["promo_code"].isin(ctx.promo)
    return df[m]


class Measures:
    """One method per DAX measure, same name and same logic as measures.dax."""

    def __init__(self, t: dict[str, pd.DataFrame]):
        self.t = t

    def fo(self, c): return _f(self.t["_fo"], c)
    def fr(self, c): return _f(self.t["_fr"], c, has_promo=False)
    # FactStoreCosts is related to DimDate, DimCity and DimStore only: hour, group, customer and promo
    # slicers do not reach it.
    def fs(self, c): return _f(self.t["_fs"], c, has_hour=False, has_group=False, has_customer=False, has_promo=False)
    def fe(self, c): return _f(self.t["_fe"], c, has_hour=False, has_customer=False, has_promo=False)

    # ---- volume / revenue
    def total_orders(self, c): return len(self.fo(c))
    def delivered_orders(self, c): return int((self.fo(c).status == "DELIVERED").sum())
    def gmv(self, c): return float(self.fo(c).gmv.sum())
    def discounts(self, c): return float(self.fo(c).discount.sum())
    def refund_gmv(self, c): return float(self.fr(c).refund_amount.sum())
    def net_gmv(self, c): return self.gmv(c) - self.refund_gmv(c)
    def net_revenue(self, c): return float(self.fo(c).net_revenue.sum())

    # ---- costs
    def rider_cost(self, c): return float(self.fo(c).rider_cost.sum())
    def packaging_cost(self, c): return float(self.fo(c).packaging_cost.sum())
    def variable_cm(self, c): return float(self.fo(c).variable_cm.sum())
    def allocated_store_cost(self, c): return float(self.fo(c).store_cost_alloc.sum())

    def unabsorbed_store_cost(self, c):
        visible = set(range(24))
        if c.period is not None:
            visible &= set(range(4)) if c.period == "Night" else set(range(4, 24))
        if c.hours is not None:
            visible &= set(c.hours)
        all_night = len(visible & NIGHT_HOURS) == 4
        order_level = c.customers is not None or c.group is not None or c.promo is not None
        return float(self.fs(c).unabsorbed_cost.sum()) if all_night and not order_level else 0.0

    def night_store_cost(self, c): return self.allocated_store_cost(c) + self.unabsorbed_store_cost(c)
    def total_operating_cost(self, c): return self.rider_cost(c) + self.packaging_cost(c) + self.night_store_cost(c)

    # ---- margin
    def contribution_margin(self, c): return self.variable_cm(c) - self.night_store_cost(c)
    def cm_per_order(self, c): return self.contribution_margin(c) / self.delivered_orders(c)
    def aov(self, c): return self.gmv(c) / self.delivered_orders(c)

    # ---- operations
    def night_order_share(self, c):
        return self.delivered_orders(c.with_(period="Night")) / self.delivered_orders(c.with_(period=None, hours=None))

    def on_time_pct(self, c):
        d = self.fo(c)
        d = d[d.status == "DELIVERED"]
        return float((d.on_time == 1).sum() / len(d))

    def refund_rate(self, c): return self.refund_gmv(c) / self.gmv(c)

    def repeat_rate(self, c):
        d = self.fo(c)
        n = d[d.status == "DELIVERED"].groupby("customer_id").size().reindex(d.customer_id.unique(), fill_value=0)
        return float((n >= 2).sum() / (n >= 1).sum()), int((n >= 1).sum()), int((n >= 2).sum())

    # ---- store-night
    def store_nights(self, c): return len(self.fs(c))
    def break_even_orders(self, c):
        cn = c.with_(period="Night")
        return STORE_NIGHT_COST / (self.variable_cm(cn) / self.delivered_orders(cn))

    # ---- experiment
    def assigned_users(self, c): return len(self.fe(c))
    def night_orders_per_user(self, c): return float(self.fe(c).night_orders.sum()) / self.assigned_users(c)
    def night_vcm_per_user(self, c): return float(self.fe(c).night_variable_cm.sum()) / self.assigned_users(c)
    def total_vcm_per_user(self, c): return float(self.fe(c).total_variable_cm.sum()) / self.assigned_users(c)
    def night_conversion(self, c): return float(self.fe(c).night_converted.sum()) / self.assigned_users(c)

    def experiment_lift(self, c):
        return self.night_orders_per_user(c.with_(group="free_delivery")) / self.night_orders_per_user(c.with_(group="control")) - 1

    def margin_lift_per_user(self, c):
        return self.night_vcm_per_user(c.with_(group="free_delivery")) / self.night_vcm_per_user(c.with_(group="control")) - 1

    def weekly_lift(self):
        w = self.t["FactExperimentWeekly"].merge(self.t["DimExperimentGroup"], on="group_key")
        r = w.assign(rate=w.night_orders / w.assigned_users).pivot(index="week_num", columns="experiment_group", values="rate")
        return (r["free_delivery"] / r["control"] - 1) * 100

    # ---- what-if (HYPOTHETICAL), mirrors the DAX SUMX over DimCity
    def scenario_night_cm(self, c, fee=25.0, share_free=0.0, stores=4, retention=0.9, lift=0.0367):
        total = 0.0
        for city in (c.cities or CITIES):
            cc = c.with_(cities=[city])
            uf = self.assigned_users(cc.with_(group="free_delivery"))
            uc = self.assigned_users(cc.with_(group="control"))
            n = uf + uc
            rate_ctrl = self.night_orders_per_user(cc.with_(group="control"))
            rate_paid = rate_ctrl * max(0.0, 1 + lift * (25 - fee) / 25)
            rate_free = rate_ctrl * (1 + lift)
            ret = retention if stores < 4 else 1.0
            o_paid = (1 - share_free) * n * rate_paid * ret
            o_free = share_free * n * rate_free * ret
            cn = cc.with_(period="Night", post_launch=True, group=None)
            d = self.fo(cn)
            d = d[d.status == "DELIVERED"]
            vcm_ex_fee = float((d.variable_cm - d.delivery_fee).sum()) / len(d)
            total += (o_paid + o_free) * vcm_ex_fee + o_paid * fee - stores * 56 * STORE_NIGHT_COST
        return total


# ------------------------------------------------------------------ checks
class Report:
    def __init__(self):
        self.rows: list[dict] = []

    def check(self, area, name, got, expected, tol=TOL, source="answers.json (SQL == pandas)"):
        got_f, exp_f = float(got), float(expected)
        ok = abs(got_f - exp_f) <= tol
        self.rows.append(dict(area=area, check=name, power_bi_emulation=got_f, expected=exp_f,
                              diff=got_f - exp_f, source=source, status="PASS" if ok else "FAIL"))
        return ok

    def true(self, area, name, cond, detail="", source="structural"):
        self.rows.append(dict(area=area, check=name, power_bi_emulation=detail, expected="", diff="",
                              source=source, status="PASS" if cond else "FAIL"))

    @property
    def df(self): return pd.DataFrame(self.rows)


def _duckdb_checks(rep: Report, t: dict, a: dict):
    """An independent SQL implementation over the star schema the PBIX imports."""
    import duckdb
    con = duckdb.connect()
    for name in ["FactOrders", "FactStoreCosts", "FactExperiment", "FactRefunds", "DimDate", "DimHour", "DimCity",
                 "DimExperimentGroup"]:
        con.register(name, t[name])
    q = con.execute("""
        WITH o AS (SELECT c.city, SUM(f.variable_cm) vcm, COUNT(*) n FROM FactOrders f
                   JOIN DimDate d USING (date_key) JOIN DimHour h USING (hour) JOIN DimCity c USING (city_key)
                   WHERE f.status = 'DELIVERED' AND d.is_post_launch AND h.period = 'Night' GROUP BY 1),
             s AS (SELECT c.city, SUM(store_cost) sc FROM FactStoreCosts JOIN DimCity c USING (city_key) GROUP BY 1)
        SELECT o.city, (vcm - sc) / n AS cm_po, vcm - sc AS cm FROM o JOIN s USING (city)""").df()
    for _, r in q.iterrows():
        rep.check("SQL on star schema", f"Night CM per order, {r.city}", r.cm_po,
                  a["q07_night_cm_per_order_by_city"][r.city], tol=1e-6, source="DuckDB over powerbi/data vs answers.json")
    rep.check("SQL on star schema", "Night CM total", q.cm.sum(), a["q06_cm_total_night"],
              source="DuckDB over powerbi/data vs answers.json")
    e = con.execute("""SELECT g.experiment_group, SUM(night_orders)::DOUBLE / COUNT(*) r FROM FactExperiment
                       JOIN DimExperimentGroup g USING (group_key) GROUP BY 1""").df().set_index("experiment_group").r
    rep.check("SQL on star schema", "Experiment lift % (ITT)", (e["free_delivery"] / e["control"] - 1) * 100,
              a["q12_lift_pct"], tol=1e-4, source="DuckDB over powerbi/data vs answers.json")
    rr = con.execute("""SELECT SUM(r.refund_amount) FROM FactRefunds r JOIN DimDate d USING (date_key)
                        JOIN DimHour h USING (hour) WHERE d.is_post_launch AND h.period = 'Night'""").fetchone()[0]
    g = con.execute("""SELECT SUM(gmv) FROM FactOrders f JOIN DimDate d USING (date_key) JOIN DimHour h USING (hour)
                       WHERE d.is_post_launch AND h.period = 'Night'""").fetchone()[0]
    rep.check("SQL on star schema", "Night refund rate %", 100 * rr / g, a["q09_refund_rate_night_pct"], tol=1e-6,
              source="DuckDB over powerbi/data vs answers.json")


def _zero_order_test(rep: Report, t: dict):
    """Synthetic: remove every order of one store-night so it becomes a zero-order night.
    The store-night's INR 2,300 must then appear exactly once - as unabsorbed cost - in the
    unfiltered and city/store/date-filtered views, and never in hour/arm/customer views."""
    t2 = {k: v.copy() for k, v in t.items()}
    fs = t2["FactStoreCosts"]
    target = fs.sort_values(["n_orders", "store_id", "date_key"]).iloc[0]
    sid, dk = target.store_id, int(target.date_key)
    fo = t2["FactOrders"]
    drop = (fo.store_id == sid) & (fo.date_key == dk) & (fo.hour < 4)
    n_dropped = int(drop.sum())
    dropped_alloc = float(fo.loc[drop, "store_cost_alloc"].sum())
    t2["FactOrders"] = fo[~drop]
    i = fs.index[(fs.store_id == sid) & (fs.date_key == dk)]
    fs.loc[i, ["n_orders", "allocated_cost", "unabsorbed_cost"]] = [0, 0.0, STORE_NIGHT_COST]
    for k in [k for k in t2 if k.startswith("_")]:
        del t2[k]
    m2 = Measures(load_model_from(t2))
    base = Ctx(post_launch=True, period="Night")
    city = t["DimStore"].set_index("store_id").city[sid]
    rep.check("Zero-order store-night", f"Synthetic: {n_dropped} orders of {sid} on {dk} removed; allocated cost removed",
              dropped_alloc, STORE_NIGHT_COST, source="synthetic test")
    rep.check("Zero-order store-night", "Night Store Cost (all nights) still = cost sheet total",
              m2.night_store_cost(base), 16 * 56 * STORE_NIGHT_COST, source="synthetic test / cost sheet")
    rep.check("Zero-order store-night", "Unabsorbed cost visible with city filter",
              m2.unabsorbed_store_cost(base.with_(cities=[city])), STORE_NIGHT_COST, source="synthetic test")
    rep.check("Zero-order store-night", "Store filter: Night Store Cost = 56 nights x INR 2,300",
              m2.night_store_cost(base.with_(stores=[sid])), 56 * STORE_NIGHT_COST, source="synthetic test")
    rep.check("Zero-order store-night", "Hour 00 only: unabsorbed cost NOT added (no hour to carry it)",
              m2.unabsorbed_store_cost(base.with_(hours={0})), 0.0, source="synthetic test")
    rep.check("Zero-order store-night", "Arm filter: unabsorbed cost NOT added (cannot be attributed to an arm)",
              m2.unabsorbed_store_cost(base.with_(group="control")), 0.0, source="synthetic test")
    arms = sum(m2.night_store_cost(base.with_(group=g)) for g in ["control", "free_delivery"])
    rep.check("Zero-order store-night", "Arms + unabsorbed = total (no double count, nothing lost)",
              arms + m2.unabsorbed_store_cost(base), m2.night_store_cost(base), source="synthetic test")
    cities = sum(m2.night_store_cost(base.with_(cities=[c])) for c in CITIES)
    rep.check("Zero-order store-night", "Sum over cities = total", cities, m2.night_store_cost(base), source="synthetic test")
    stores = sum(m2.night_store_cost(base.with_(stores=[s])) for s in t["FactStoreCosts"].store_id.unique())
    rep.check("Zero-order store-night", "Sum over stores = total", stores, m2.night_store_cost(base), source="synthetic test")


def load_model_from(t: dict) -> dict:
    tmp = dict(t)
    dd = tmp["DimDate"][["date_key", "is_post_launch", "week_num"]]
    dh = tmp["DimHour"][["hour", "period"]]
    dc, dg = tmp["DimCity"], tmp["DimExperimentGroup"][["group_key", "experiment_group"]]
    tmp["_fo"] = tmp["FactOrders"].merge(dd, on="date_key").merge(dh, on="hour").merge(dc, on="city_key").merge(dg, on="group_key")
    tmp["_fr"] = tmp["FactRefunds"].merge(dd, on="date_key").merge(dh, on="hour").merge(dc, on="city_key").merge(dg, on="group_key")
    tmp["_fs"] = tmp["FactStoreCosts"].merge(dd, on="date_key").merge(dc, on="city_key")
    tmp["_fe"] = tmp["FactExperiment"].merge(dc, on="city_key").merge(dg, on="group_key")
    return tmp


def run(write: bool = True) -> pd.DataFrame:
    t = load_model()
    m = Measures(t)
    a = json.loads((TABLES_DIR / "answers.json").read_text())
    rep = Report()
    post = Ctx(post_launch=True)
    night, day = post.with_(period="Night"), post.with_(period="Day")

    # ---- the 12 answers
    rep.check("Answers", "Q1 Delivered Orders (16 weeks)", m.delivered_orders(Ctx()), a["q01_delivered_orders"])
    dq = json.loads((DQ_DIR / "cleaning_summary.json").read_text())
    rep.check("Answers", "Total Orders (delivered and cancelled, 16 weeks)", m.total_orders(Ctx()), dq["orders_clean_rows"], tol=0, source="cleaning_summary.json")
    rep.check("Answers", "Cancelled Orders (16 weeks)", m.total_orders(Ctx()) - m.delivered_orders(Ctx()), dq["cancelled_orders"], tol=0, source="cleaning_summary.json")
    seen = pd.read_csv(TABLES_DIR / "whatif_presets.csv").set_index("scenario").loc["Observed (historical, 8 weeks)"]
    rep.check("Answers", "Net Revenue, night", m.net_revenue(night), seen.net_revenue, source="whatif_presets.csv")
    rep.check("Answers", "Total Operating Cost, night", m.total_operating_cost(night), seen.total_operating_cost, source="whatif_presets.csv")
    rep.check("Answers", "Discounts, night", m.discounts(night), -pd.read_csv(TABLES_DIR / "econ_waterfall.csv").set_index(["period", "step"]).total_inr[("Night", "- Discount")], source="econ_waterfall.csv")
    for c in CITIES:
        rep.check("Answers", f"Q2 Net GMV {c} (refunds on parent order)", m.net_gmv(post.with_(cities=[c])),
                  a["q02_net_gmv_by_city"][c])
    rep.check("Answers", "Q3 Night Order Share %", 100 * m.night_order_share(post), a["q03_night_share_pct"], tol=1e-6)
    rep.check("Answers", "Q4 AOV night", m.aov(night), a["q04_aov_night"], tol=1e-6)
    rep.check("Answers", "Q4 AOV day", m.aov(day), a["q04_aov_day"], tol=1e-6)
    rep.check("Answers", "Q5 On-Time % night", 100 * m.on_time_pct(night), a["q05_on_time_night_pct"], tol=1e-6)
    rep.check("Answers", "Q5 On-Time % day", 100 * m.on_time_pct(day), a["q05_on_time_day_pct"], tol=1e-6)
    rep.check("Answers", "Q6 Contribution Margin night", m.contribution_margin(night), a["q06_cm_total_night"])
    rep.check("Answers", "Q6 Contribution Margin day", m.contribution_margin(day), a["q06_cm_total_day"])
    rep.check("Answers", "Q6 CM per Order night", m.cm_per_order(night), a["q06_cm_per_order_night"], tol=1e-6)
    rep.check("Answers", "Q6 CM per Order day", m.cm_per_order(day), a["q06_cm_per_order_day"], tol=1e-6)
    for c in CITIES:
        rep.check("Answers", f"Q7 CM per night order {c}", m.cm_per_order(night.with_(cities=[c])),
                  a["q07_night_cm_per_order_by_city"][c], tol=1e-6)
    rr, n1, n2 = m.repeat_rate(night)
    rep.check("Answers", "Q8 night customers", n1, a["q08_night_customers"], tol=0)
    rep.check("Answers", "Q8 repeat night customers", n2, a["q08_repeat_customers"], tol=0)
    rep.check("Answers", "Q8 Repeat Rate %", 100 * rr, a["q08_night_repeat_rate_pct"], tol=1e-6)
    rep.check("Answers", "Q9 Refund Rate % night", 100 * m.refund_rate(night), a["q09_refund_rate_night_pct"], tol=1e-6)
    rep.check("Answers", "Q9 Refund Rate % day", 100 * m.refund_rate(day), a["q09_refund_rate_day_pct"], tol=1e-6)
    for g in ["control", "free_delivery"]:
        rep.check("Answers", f"Q12 Assigned Users {g}", m.assigned_users(Ctx(group=g)), a["q12_assigned_users"][g], tol=0)
    rep.check("Answers", "Q12 night orders per user, free", m.night_orders_per_user(Ctx(group="free_delivery")),
              a["q12_per_user_free_delivery"], tol=1e-6)
    rep.check("Answers", "Q12 night orders per user, control", m.night_orders_per_user(Ctx(group="control")),
              a["q12_per_user_control"], tol=1e-6)
    rep.check("Answers", "Q12 Experiment Lift %", 100 * m.experiment_lift(Ctx()), a["q12_lift_pct"], tol=1e-6)

    # ---- other measures vs validated Python outputs
    exr = pd.read_csv(TABLES_DIR / "experiment_outcomes.csv").set_index("metric")
    k = "night variable CM per user (INR, pre store cost)"
    rep.check("Experiment", "Night Variable CM per Assigned User, free", m.night_vcm_per_user(Ctx(group="free_delivery")),
              exr.loc[k, "treatment_mean"], tol=1e-6, source="experiment_outcomes.csv")
    rep.check("Experiment", "Margin Lift per Assigned User %", 100 * m.margin_lift_per_user(Ctx()), exr.loc[k, "rel_lift_pct"],
              tol=1e-6, source="experiment_outcomes.csv")
    k2 = "total variable CM per user (INR)"
    rep.check("Experiment", "Total Variable CM per Assigned User, control", m.total_vcm_per_user(Ctx(group="control")),
              exr.loc[k2, "control_mean"], tol=1e-6, source="experiment_outcomes.csv")
    k3 = "night conversion (>=1 night order)"
    rep.check("Experiment", "Night Conversion, free", m.night_conversion(Ctx(group="free_delivery")),
              exr.loc[k3, "treatment_mean"], tol=1e-6, source="experiment_outcomes.csv")
    wl = pd.read_csv(TABLES_DIR / "experiment_weekly.csv").set_index("week_num").rel_lift_pct
    wlift = m.weekly_lift()
    rep.check("Experiment", "Weekly Lift % (max abs diff over post-launch weeks)",
              float((wlift.reindex(wl.index) - wl).abs().max()), 0.0, tol=1e-6, source="experiment_weekly.csv")

    intel = json.loads((TABLES_DIR / "intel_summary.json").read_text())
    rep.check("Store-night", "Break-even Orders per Store-Night", m.break_even_orders(post), intel["break_even_orders_blended"],
              tol=1e-6, source="intel_summary.json")
    rep.check("Store-night", "Store-Nights", m.store_nights(post), 16 * 56, tol=0, source="cost sheet: 16 stores x 56 nights")
    rep.check("Store-night", "Night Store Cost = cost sheet total", m.night_store_cost(night), 16 * 56 * STORE_NIGHT_COST,
              source="cost sheet")
    rep.check("Store-night", "Zero-order store-nights in data", int((t["FactStoreCosts"].n_orders == 0).sum()), 0, tol=0,
              source="store_nights.parquet")
    sbe = pd.read_csv(TABLES_DIR / "intel_store_breakeven.csv").set_index("store_id")
    diffs = [m.contribution_margin(night.with_(stores=[s])) - sbe.loc[s, "night_cm"] for s in sbe.index]
    rep.check("Store-night", "Night CM by store (max abs diff, 16 stores)", float(np.max(np.abs(diffs))), 0.0, tol=TOL,
              source="intel_store_breakeven.csv")
    alloc = t["FactOrders"][t["FactOrders"].hour < 4].groupby(["store_id", "date_key"]).store_cost_alloc.sum()
    fsi = t["FactStoreCosts"].set_index(["store_id", "date_key"])
    rep.check("Store-night", "Allocated cost per store-night = allocated_cost (max abs diff)",
              float((alloc.reindex(fsi.index, fill_value=0) - fsi.allocated_cost).abs().max()), 0.0, tol=1e-6,
              source="FactOrders vs FactStoreCosts")

    # ---- additivity / no double counting
    tot = m.contribution_margin(night)
    rep.check("Additivity", "Night CM: sum over cities = total", sum(m.contribution_margin(night.with_(cities=[c])) for c in CITIES),
              tot, source="same measure, different grain")
    rep.check("Additivity", "Night CM: sum over hours 00-03 = total (0 zero-order nights)",
              sum(m.contribution_margin(night.with_(hours={h})) for h in range(4)), tot, source="same measure, different grain")
    rep.check("Additivity", "Night CM: sum over arms = total (0 zero-order nights)",
              sum(m.contribution_margin(night.with_(group=g)) for g in ["control", "free_delivery"]), tot,
              source="same measure, different grain")
    rep.check("Additivity", "Refund GMV: FactRefunds = FactOrders[refund_amount] (since launch)",
              m.refund_gmv(post), float(m.fo(post).refund_amount.sum()), source="two facts, same refunds")
    rep.check("Additivity", "Cancelled rows carry no GMV", float(t["FactOrders"].query("status == 'CANCELLED'").gmv.sum()), 0.0,
              source="structural")
    rep.check("Timezone", "Night orders since launch (IST hour < 4)", m.delivered_orders(night), 29343, tol=0,
              source="experiment readout (13,589 + 15,754)")
    rep.true("Model", "Every fact key has a dimension row (no blank members)",
             all(t[f][k].isin(t[d][k]).all() for f, k, d in [("FactOrders", "date_key", "DimDate"), ("FactOrders", "hour", "DimHour"),
                 ("FactOrders", "city_key", "DimCity"), ("FactOrders", "store_id", "DimStore"),
                 ("FactOrders", "customer_id", "DimCustomer"), ("FactOrders", "group_key", "DimExperimentGroup"),
                 ("FactRefunds", "date_key", "DimDate"), ("FactStoreCosts", "store_id", "DimStore"),
                 ("FactStoreCosts", "date_key", "DimDate"), ("FactExperiment", "customer_id", "DimCustomer"),
                 ("FactForecast", "date_key", "DimDate"), ("FactHourlyForecast", "date_key", "DimDate")]))
    rep.true("Model", "Dimension keys are unique (one-to-many relationships)",
             all(t[d][k].is_unique for d, k in [("DimDate", "date_key"), ("DimHour", "hour"), ("DimCity", "city_key"),
                 ("DimStore", "store_id"), ("DimCustomer", "customer_id"), ("DimExperimentGroup", "group_key")]))
    rep.true("Model", "Order and refund ids unique", t["FactOrders"].order_id.is_unique and t["FactRefunds"].refund_id.is_unique)

    # ---- forecast
    fc = pd.read_csv(TABLES_DIR / "forecast_28d.csv").groupby("series").forecast.sum()
    ff = t["FactForecast"]
    rep.check("Forecast", "Forecast Night Orders, Total (28 days)",
              ff[(ff.kind == "Forecast") & (ff.series == "Total")].value.sum(), fc["Total"], tol=1e-6, source="forecast_28d.csv")
    rep.true("Forecast", "Forecast rows start after the last actual date (no overlap)",
             ff[ff.kind == "Forecast"].date_key.min() > ff[ff.kind == "Actual"].date_key.max())

    # ---- what-if DAX vs simulate()
    from src.bonus.whatif import Scenario, baseline_inputs, simulate
    base = baseline_inputs()
    worst = 0.0
    n = 0
    for fee in [0.0, 15.0, 25.0, 40.0]:
        for share in [0.0, 0.5, 1.0]:
            for st in [4, 3, 2]:
                for ret in [0.8, 0.9]:
                    sim = simulate(Scenario(fee=fee, share_free=share, lift_basis="steady", demand_retention=ret,
                                            stores={c: st for c in CITIES}), base).set_index("city").loc["TOTAL", "cm"]
                    dax = m.scenario_night_cm(Ctx(), fee=fee, share_free=share, stores=st, retention=ret)
                    worst = max(worst, abs(sim - dax))
                    n += 1
    rep.check("What-if", f"Scenario Night CM vs simulate(): max abs diff over {n} parameter combinations", worst, 0.0,
              tol=0.01, source="src/bonus/whatif.simulate")
    for c in CITIES:
        b = base[c]
        rep.check("What-if", f"Control night rate {c}: FactExperiment vs simulator input",
                  m.night_orders_per_user(Ctx(cities=[c], group="control")), b["rate_ctrl"], tol=1e-9,
                  source="whatif.baseline_inputs")

    _duckdb_checks(rep, t, a)
    _zero_order_test(rep, t)

    df = rep.df
    if write:
        _write(df)
    return df


def validate(verbose: bool = False) -> int:
    """Pipeline entry point: write the report and fail loudly if any check fails."""
    df = run()
    bad = df[df.status != "PASS"]
    if len(bad):
        raise RuntimeError(f"{len(bad)} Power BI measure checks failed: {bad.check.tolist()}")
    if verbose:
        print(f"{len(df)} checks PASS")
    return len(df)


def _fmt(v):
    if isinstance(v, (int, np.integer)) or (isinstance(v, float) and float(v).is_integer() and abs(v) < 1e12):
        return f"{v:,.0f}"
    if isinstance(v, float):
        return f"{v:,.6f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:,.2f}"
    return str(v)


def _write(df: pd.DataFrame):
    out = ROOT / "powerbi"
    df.to_json(out / "validation_results.json", orient="records", indent=1)
    n_pass = int((df.status == "PASS").sum())
    lines = [
        "# Power BI measure validation report",
        "",
        "Generated by `python -m powerbi.validate_measures` (also run as a step of `run_all.py`).",
        "",
        f"**{n_pass} of {len(df)} checks PASS.**" + ("" if n_pass == len(df) else " See FAIL rows below."),
        "",
        "## What was validated, and how",
        "",
        "Power BI Desktop is not installed in the build environment, so the DAX in `measures.dax` could not be",
        "executed. Instead `validate_measures.py` **emulates every measure in pandas exactly as written**: the",
        "same tables Power BI imports (`powerbi/data/*.parquet`), the same single-direction relationships, the same",
        "filter-context rule (a slicer on a dimension filters only the facts related to it, so hour, arm, customer",
        "and promo slicers never reach `FactStoreCosts`). The emulation is compared with:",
        "",
        "1. `reports/tables/answers.json`, the 12 answers already reconciled between DuckDB SQL and pandas;",
        "2. an independent DuckDB SQL query over the star-schema parquet files;",
        "3. `src/bonus/whatif.simulate()`, for the what-if measure, over a grid of parameter values;",
        "4. a synthetic zero-order store-night, for the store-cost allocation rule.",
        "",
        "What this does **not** prove: that the DAX text compiles and behaves identically inside Power BI. When",
        "the PBIX is built, compare the cards on the Executive Overview page with the `expected` column below",
        "(the README lists the 10 numbers to check). A mismatch there means a typo in the DAX or a relationship",
        "set up differently from `data_model.md`.",
        "",
        "## Store-night cost: the double-counting rule",
        "",
        "Each night-enabled store-night costs INR 2,300. When it has orders, the cost is spread evenly over",
        "them (`FactOrders[store_cost_alloc]`). When it has none, there is no row to carry it, so it is kept in",
        "`FactStoreCosts[unabsorbed_cost]`. `[Night Store Cost]` adds the unabsorbed part only while the filter",
        "context still contains whole store-nights (all four night hours visible, no customer, arm or promo",
        "filter). The synthetic test shows the total stays INR 20,60,800 after a store-night loses all its",
        "orders, that city and store totals still add up, and that hour or arm views never pick the cost up",
        "twice. The real data has **0** zero-order store-nights, so in practice every hour and arm view also",
        "adds up to the total.",
        "",
    ]
    for area, g in df.groupby("area", sort=False):
        lines += [f"## {area}", "", "| Check | Power BI (emulated) | Expected | Diff | Source | Status |",
                  "|---|---:|---:|---:|---|---|"]
        for _, r in g.iterrows():
            lines.append(f"| {r.check} | {_fmt(r.power_bi_emulation)} | {_fmt(r.expected)} | "
                         f"{_fmt(r['diff']) if r['diff'] != '' else ''} | {r.source} | {r.status} |")
        lines.append("")
    (out / "validation_report.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    d = run()
    print(d.status.value_counts().to_dict())
    bad = d[d.status != "PASS"]
    if len(bad):
        print(bad.to_string())
        sys.exit(1)
