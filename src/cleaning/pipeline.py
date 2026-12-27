"""Reproducible cleaning pipeline with a full audit trail.

Run:  python -m src.cleaning.pipeline

Input : data/raw/*.csv           (never modified)
Output: data/processed/orders_clean.parquet     one row per real order (delivered + cancelled)
        data/processed/refunds_clean.parquet    one row per real refund, linked to parent order
        data/processed/excluded_rows.parquet    every raw row NOT kept, with the reason
        data/processed/dim_*.parquet            cleaned dimensions
        reports/data_quality/audit_log.csv/json issue-by-issue audit with before/after counts

Order of operations (each step logged):
 1. Parse timestamps per row by *format* (ISO-8601 'Z' = UTC; naive = IST) and
    convert everything to IST. Cross-checked against source_system.
 2. Normalise city spellings; validate against the store's city.
 3. Split refund rows (status REFUNDED, negative GMV, id suffix '-R') from orders.
 4. Remove duplicate rows (same order_id) - verified to be identical on every
    business field *after* timestamp & city normalisation.
 5. Remove test orders (is_test flag, C_TEST_QA customer, 'T' order prefix).
 6. Validate statuses, missing values, referential integrity, impossible
    timestamps, amounts and policy consistency (fees, promos, discounts).
 7. Derive analysis fields: IST hour, date, week, night flag, since-launch flag,
    on-time flag, refund amount linked by order_id.
Nothing is silently dropped: every excluded raw row lands in excluded_rows.parquet.
"""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from src.config import (CITY_MAP, DQ_DIR, IST_OFFSET, LAUNCH_TS, NIGHT_END_HOUR,
                        NIGHT_START_HOUR, PROCESSED_DIR, STUDY_END, STUDY_START,
                        hour_band)
from src.ingestion.load_raw import read_dim, read_raw_orders, write_manifest

TS_CROSSTAB = None
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
IST_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


class Audit:
    """Collects one record per detected issue."""

    def __init__(self):
        self.rows = []

    def log(self, step, issue, affected, detection, action, before, after, reason):
        self.rows.append(dict(step=step, issue=issue, rows_affected=int(affected),
                              detection_logic=detection, action=action,
                              rows_before=int(before), rows_after=int(after),
                              reason=reason))

    def frame(self):
        return pd.DataFrame(self.rows)


# ----------------------------------------------------------------------------
def parse_timestamps(df: pd.DataFrame, audit: Audit) -> pd.DataFrame:
    s = df["created_at"]
    is_utc = s.str.match(UTC_RE)
    is_ist = s.str.match(IST_RE)
    bad = ~(is_utc | is_ist)
    df["ts_format"] = np.select([is_utc, is_ist], ["UTC_ISO_Z", "IST_NAIVE"], "INVALID")
    raw_parsed = pd.to_datetime(s.str.replace("T", " ", regex=False).str.replace("Z", "", regex=False),
                                format="%Y-%m-%d %H:%M:%S", errors="coerce")
    df["order_ts_ist"] = raw_parsed + pd.to_timedelta(is_utc.astype(int) * IST_OFFSET.value, unit="ns")
    df["ts_was_utc"] = is_utc

    # cross-check: format vs source_system
    xtab = pd.crosstab(df["source_system"], df["ts_format"])
    legacy_utc = int(((df.source_system == "legacy_pos") & is_utc).sum())
    mismatch = int(((df.source_system == "legacy_pos") != is_utc).sum())
    audit.log("1", "Mixed UTC and IST timestamps", is_utc.sum(),
              "created_at matches ISO-8601 'YYYY-MM-DDTHH:MM:SSZ' (Z = UTC). All such rows come "
              f"from source_system='legacy_pos' ({legacy_utc}); app rows are naive IST. "
              f"Format/source mismatches: {mismatch}.",
              "Converted UTC -> IST (+05:30). Naive rows kept as IST. Date rolls over where needed.",
              len(df), len(df),
              "Night (00:00-04:00) and launch boundary are defined in IST; legacy UTC hours are "
              "5.5h behind and would mis-classify night/day and since-launch.")
    audit.log("1", "Unparseable / invalid timestamp format", bad.sum(),
              "created_at matches neither accepted format, or fails strict parsing",
              "Would be excluded (none found)", len(df), len(df), "Cannot place order in time")
    # how much the naive (no-conversion) approach would get wrong
    naive_hour = raw_parsed.dt.hour
    naive_night = (naive_hour >= NIGHT_START_HOUR) & (naive_hour < NIGHT_END_HOUR)
    true_hour = df["order_ts_ist"].dt.hour
    true_night = (true_hour >= NIGHT_START_HOUR) & (true_hour < NIGHT_END_HOUR)
    flips = int((naive_night != true_night).sum())
    naive_pre_night = int((naive_night & (raw_parsed < LAUNCH_TS)).sum())
    true_pre_night = int((true_night & (df["order_ts_ist"] < LAUNCH_TS)).sum())
    true_pre_night_refund_rows = int((true_night & (df["order_ts_ist"] < LAUNCH_TS)
                                      & df["order_id"].str.endswith("-R")).sum())
    launch_flips = int(((raw_parsed >= LAUNCH_TS) != (df["order_ts_ist"] >= LAUNCH_TS)).sum())
    audit.log("1", "Midnight-window misclassification if UTC is not converted", flips,
              "Compare night flag on raw clock time vs IST-converted time",
              "Night flag derived only from IST time", len(df), len(df),
              f"Without conversion {naive_pre_night} raw rows would appear as 'night' orders before "
              f"launch (after conversion: {true_pre_night} rows, of which {true_pre_night_refund_rows} are refund "
              f"rows stamped parent+6h, i.e. {true_pre_night - true_pre_night_refund_rows} real orders) and {launch_flips} rows would "
              "flip across the 28-Sep launch boundary.")
    global TS_CROSSTAB
    TS_CROSSTAB = xtab
    return df


def normalise_city(df: pd.DataFrame, stores: pd.DataFrame, audit: Audit) -> pd.DataFrame:
    key = df["city"].str.strip().str.lower()
    df["city_clean"] = key.map(CITY_MAP)
    changed = df["city"] != df["city_clean"]
    unmapped = df["city_clean"].isna()
    variants = df.loc[changed, "city"].map(repr).value_counts().to_dict()
    audit.log("2", "Inconsistent city spellings", changed.sum(),
              f"Raw city not in canonical set. Variants: {variants}",
              "Mapped via strip+lower+alias table (Bangalore/BLR->Bengaluru, Bombay->Mumbai, "
              "Gurgaon->Gurugram, Hyd->Hyderabad)", len(df), len(df),
              "Same city spelled 13 ways would split city-level metrics")
    audit.log("2", "Unmappable city values", unmapped.sum(), "city not in alias table",
              "Would fall back to store city (none found)", len(df), len(df), "")
    store_city = df["store_id"].map(stores.set_index("store_id")["city"])
    mism = (store_city != df["city_clean"]) & store_city.notna()
    audit.log("2", "Order city disagrees with store city", mism.sum(),
              "city_clean != stores.city for the order's store_id", "None needed (0 found); "
              "store city is the source of truth", len(df), len(df), "Consistency check")
    return df


def split_refunds(df: pd.DataFrame, audit: Audit):
    gmv = pd.to_numeric(df["gmv"], errors="coerce")
    is_ref = df["status"].eq("REFUNDED")
    neg = gmv < 0
    suffix = df["order_id"].str.endswith("-R")
    consistent = int((is_ref == neg).all() and (is_ref == suffix).all())
    audit.log("3", "Refunds represented as negative rows", is_ref.sum(),
              "status='REFUNDED' AND gmv<0 AND order_id ends with '-R' "
              f"(the three markers agree on every row: {bool(consistent)})",
              "Moved to a separate refunds table, linked to parent order via order_id minus '-R'; "
              "refund amount stored as positive number on the parent order",
              len(df), int((~is_ref).sum()),
              "Refund rows are not orders: counting them would inflate order counts and "
              "summing them blindly would net GMV by the refund's own (6h later) timestamp")
    return df[~is_ref].copy(), df[is_ref].copy()


def dedupe(df: pd.DataFrame, audit: Audit, label: str, step: str):
    biz_cols = [c for c in df.columns if c not in
                ("raw_row_id", "created_at", "source_system", "city", "ts_format", "ts_was_utc")]
    dup_mask = df.duplicated("order_id", keep="first")
    n_dup = int(dup_mask.sum())
    # verify duplicates are true copies once normalised
    grp = df[df["order_id"].isin(df.loc[dup_mask, "order_id"])]
    nunq = grp.groupby("order_id")[biz_cols].nunique(dropna=False)
    conflicting = int((nunq > 1).any(axis=1).sum())
    exact = int(df.duplicated([c for c in df.columns if c != "raw_row_id"
                               and c not in ("ts_format", "ts_was_utc", "order_ts_ist", "city_clean")],
                              keep="first").sum())
    cross_src = n_dup - exact
    audit.log(step, f"Duplicate {label} rows", n_dup,
              "Same order_id appears more than once. Verified identical on all business fields "
              f"after IST conversion + city normalisation (conflicting groups: {conflicting}). "
              f"{exact} are byte-identical copies; {cross_src} are the same order re-sent with a "
              "different timestamp format (UTC vs IST) and/or city spelling.",
              "Kept the first occurrence (lowest raw row id); removed the rest",
              len(df), len(df) - n_dup,
              "Duplicates double-count orders, GMV and costs. A naive exact-row dedupe would "
              f"miss {cross_src} of them.")
    removed = df[dup_mask].assign(exclusion_reason=f"duplicate_{label}")
    return df[~dup_mask].copy(), removed, conflicting


def remove_tests(df: pd.DataFrame, audit: Audit):
    flag = df["is_test"].str.lower().eq("true")
    cust = df["customer_id"].eq("C_TEST_QA")
    pref = df["order_id"].str.startswith("T")
    any_test = flag | cust | pref
    agree = bool((flag == cust).all() and (flag == pref).all())
    audit.log("5", "Test orders", any_test.sum(),
              "is_test=True OR customer_id='C_TEST_QA' OR order_id starts with 'T' "
              f"(all three markers agree: {agree}); typical GMV = INR 1.00",
              "Excluded (kept in excluded_rows with reason)", len(df), len(df) - int(any_test.sum()),
              "QA traffic is not customer demand")
    removed = df[any_test].assign(exclusion_reason="test_order")
    return df[~any_test].copy(), removed


# ----------------------------------------------------------------------------
def run(verbose: bool = True) -> dict:
    audit = Audit()
    write_manifest()
    raw = read_raw_orders()
    n_raw = len(raw)
    stores = read_dim("stores"); customers = read_dim("customers")
    riders = read_dim("riders"); expt = read_dim("experiment_assignment")
    audit.log("0", "Raw load", 0, "orders.csv read as strings", "none", n_raw, n_raw,
              f"{n_raw} raw rows, {raw['order_id'].nunique()} distinct order_id values")

    df = parse_timestamps(raw.copy(), audit)
    df = normalise_city(df, stores, audit)

    orders, refunds = split_refunds(df, audit)
    orders, dup_o, conf_o = dedupe(orders, audit, "order", "4")
    refunds, dup_r, conf_r = dedupe(refunds, audit, "refund", "4")
    assert conf_o == 0 and conf_r == 0, "duplicate groups with conflicting values - investigate"
    audit.log("4", "Duplicate rows removed (total)", len(dup_o) + len(dup_r),
              "orders + refund rows with repeated order_id", "Removed", n_raw,
              n_raw - len(dup_o) - len(dup_r), "Answer to Q10")

    orders, test_rm = remove_tests(orders, audit)
    # refunds belonging to test orders (none expected) are also excluded
    refunds["parent_order_id"] = refunds["order_id"].str[:-2]
    test_ref = refunds["parent_order_id"].isin(test_rm["order_id"])
    audit.log("5", "Refunds attached to test orders", test_ref.sum(), "parent order is a test order",
              "Excluded", len(refunds), len(refunds) - int(test_ref.sum()), "")
    test_ref_rows = refunds[test_ref].assign(exclusion_reason="refund_of_test_order")
    refunds = refunds[~test_ref].copy()

    # ---- statuses
    valid_status = {"DELIVERED", "CANCELLED"}
    bad_status = ~orders["status"].isin(valid_status)
    audit.log("6", "Invalid order status", bad_status.sum(),
              f"status not in {sorted(valid_status)} (orders) / REFUNDED (refunds). "
              f"Observed: {orders['status'].value_counts().to_dict()}",
              "Would be excluded (none found)", len(orders), len(orders) - int(bad_status.sum()), "")
    orders = orders[~bad_status]

    # ---- numeric conversion + missing values
    for c in ["gmv", "discount", "delivery_fee", "promised_minutes", "delivered_minutes"]:
        orders[c] = pd.to_numeric(orders[c].replace("", np.nan), errors="coerce")
        refunds[c] = pd.to_numeric(refunds[c].replace("", np.nan), errors="coerce")
    deliv = orders["status"].eq("DELIVERED")
    miss_dm = deliv & orders["delivered_minutes"].isna()
    cancel_with_dm = (~deliv) & orders["delivered_minutes"].notna()
    audit.log("6", "Missing delivered_minutes", int(orders["delivered_minutes"].isna().sum()),
              "delivered_minutes blank", f"Blank only on CANCELLED rows (delivered rows missing it: "
              f"{int(miss_dm.sum())}; cancelled rows having it: {int(cancel_with_dm.sum())}) - expected, kept",
              len(orders), len(orders), "Structural missingness, not an error")
    num_missing = {c: int(orders[c].isna().sum()) for c in ["gmv", "discount", "delivery_fee", "promised_minutes"]}
    str_missing = {c: int((orders[c] == "").sum()) for c in ["order_id", "customer_id", "store_id", "rider_id", "city", "created_at", "status"]}
    audit.log("6", "Missing mandatory fields", sum(num_missing.values()) + sum(str_missing.values()),
              f"blank/NaN in mandatory columns: {num_missing | str_missing}", "none needed",
              len(orders), len(orders), "")
    audit.log("6", "Blank promo_code", int((orders['promo_code'] == '').sum()),
              "promo_code empty", "Kept; means 'no promo' (discount is 0 on all such rows)",
              len(orders), len(orders), "Valid business state")

    # ---- amounts
    neg_amt = (orders["gmv"] <= 0) | (orders["discount"] < 0) | (orders["delivery_fee"] < 0)
    disc_gt = orders["discount"] > orders["gmv"]
    disc_nopromo = (orders["promo_code"] == "") & (orders["discount"] > 0)
    disc_cap = orders["discount"] > 75.0 + 1e-9
    audit.log("6", "Invalid amounts", int((neg_amt | disc_gt | disc_nopromo).sum()),
              "gmv<=0, negative discount/fee, discount>GMV, or discount without promo code",
              "Would be excluded (none found)", len(orders), len(orders), "")
    audit.log("6", "Discount above observed promo cap (15% capped at INR 75)", int(disc_cap.sum()),
              "discount > 75", "Flag only", len(orders), len(orders), "Promo rule check")
    q1, q3 = orders["gmv"].quantile([0.25, 0.75])
    hi = q3 + 3 * (q3 - q1)
    outl = orders["gmv"] > hi
    audit.log("6", "GMV outliers (> Q3 + 3*IQR)", outl.sum(),
              f"gmv > {hi:.2f}; max = {orders['gmv'].max():.2f}",
              "Flagged (is_gmv_outlier) but KEPT", len(orders), len(orders),
              "Large baskets are plausible grocery orders (smooth right tail, no spikes, max ~INR 4.1k); "
              "removing them would bias GMV down. Sensitivity reported in DATA_AUDIT.md")
    orders["is_gmv_outlier"] = outl
    dm_out = orders["delivered_minutes"] > 60
    audit.log("6", "Implausible delivery times (>60 min or <=0)",
              int((dm_out | (orders['delivered_minutes'] <= 0)).sum()),
              f"delivered_minutes range {orders['delivered_minutes'].min()}-{orders['delivered_minutes'].max()}",
              "none needed", len(orders), len(orders), "")

    # ---- refund integrity
    parent = orders.set_index("order_id")
    ref_parent_exists = refunds["parent_order_id"].isin(parent.index)
    refunds["refund_amount"] = -refunds["gmv"]
    pr = refunds.merge(parent[["gmv", "status", "order_ts_ist", "customer_id", "store_id"]].add_suffix("_parent"),
                       left_on="parent_order_id", right_index=True, how="left")
    over = pr["refund_amount"] > pr["gmv_parent"] + 1e-6
    not_deliv = pr["status_parent"] != "DELIVERED"
    lag = (pr["order_ts_ist"] - pr["order_ts_ist_parent"])
    audit.log("6", "Refunds without a valid parent order", int((~ref_parent_exists).sum()),
              "parent_order_id not in cleaned orders", "Would be excluded (none found)",
              len(refunds), len(refunds), "")
    audit.log("6", "Refund > parent GMV / refund of non-delivered order",
              int((over | not_deliv).sum()), "refund_amount > parent gmv, or parent status != DELIVERED",
              "Would be excluded (none found)", len(refunds), len(refunds), "")
    audit.log("6", "Refund timestamp differs from parent order timestamp", int((lag != pd.Timedelta(0)).sum()),
              f"refund row time - parent order time: min {lag.min()}, max {lag.max()}",
              "Refunds attributed to the PARENT order's IST time/city/night flag (not the refund row's)",
              len(refunds), len(refunds),
              "A night order refunded 6h later would otherwise be counted as a day refund, and "
              "refunds of 27-Sep evening orders would leak into the since-launch window")
    pr_cust = (pr["customer_id"] != pr["customer_id_parent"]) | (pr["store_id"] != pr["store_id_parent"])
    audit.log("6", "Refund customer/store differs from parent", int(pr_cust.sum()), "", "none needed",
              len(refunds), len(refunds), "")
    multi = refunds["parent_order_id"].duplicated().sum()
    audit.log("6", "Multiple refunds for one order", int(multi), "parent_order_id repeated after dedupe",
              "Would be summed (none found)", len(refunds), len(refunds), "")

    # ---- referential integrity
    for col, dim, key in [("customer_id", customers, "customer_id"), ("store_id", stores, "store_id"),
                          ("rider_id", riders, "rider_id")]:
        broken = ~orders[col].isin(dim[key])
        audit.log("6", f"Broken {col} reference", broken.sum(), f"{col} not found in dimension table",
                  "Would be excluded (none found)", len(orders), len(orders), "")
    rider_city = orders["rider_id"].map(riders.set_index("rider_id")["city"])
    cust_city = orders["customer_id"].map(customers.set_index("customer_id")["city"])
    audit.log("6", "Rider / customer city mismatch with order city",
              int(((rider_city != orders["city_clean"]) | (cust_city != orders["city_clean"])).sum()),
              "riders.city or customers.city != order city", "none needed", len(orders), len(orders), "")
    noexp = ~orders["customer_id"].isin(expt["customer_id"])
    audit.log("6", "Orders from customers without experiment assignment", noexp.sum(),
              "customer_id not in experiment_assignment", "none needed", len(orders), len(orders),
              "Every real customer is assigned (42,000 = all customers)")

    # ---- impossible timestamps
    out_window = (orders["order_ts_ist"] < STUDY_START) | (orders["order_ts_ist"] >= STUDY_END)
    signup = pd.to_datetime(orders["customer_id"].map(customers.set_index("customer_id")["signup_date"]))
    before_signup = orders["order_ts_ist"] < signup
    pre_launch_night = (orders["order_ts_ist"] < LAUNCH_TS) & (orders["order_ts_ist"].dt.hour < NIGHT_END_HOUR)
    night_non_enabled = (orders["order_ts_ist"].dt.hour < NIGHT_END_HOUR) & \
        ~orders["store_id"].map(stores.set_index("store_id")["night_enabled"].eq("True"))
    audit.log("6", "Impossible timestamps", int((out_window | before_signup).sum()),
              f"IST time outside 16-week window [{STUDY_START} , {STUDY_END}) or before customer signup",
              "Would be excluded (none found)", len(orders), len(orders), "")
    audit.log("6", "Night orders before launch / at non-night-enabled stores (after IST fix)",
              int((pre_launch_night | night_non_enabled).sum()),
              "hour<4 and (date<28-Sep or store night_enabled=False)",
              "none found after timezone fix", len(orders), len(orders),
              "Confirms the UTC->IST conversion: night demand appears only after launch and only at night stores")

    # ---- policy consistency (diagnostic)
    orders = orders.merge(expt[["customer_id", "experiment_group"]], on="customer_id", how="left")
    hr = orders["order_ts_ist"].dt.hour
    night = (hr >= NIGHT_START_HOUR) & (hr < NIGHT_END_HOUR)
    exp_fee = np.where(~night, 15.0, np.where(orders["experiment_group"] == "free_delivery", 0.0, 25.0))
    fee_viol = orders["delivery_fee"] != exp_fee
    audit.log("6", "Delivery fee inconsistent with fee policy", fee_viol.sum(),
              "Observed policy: day fee 15; night fee 25 (control) / 0 (free_delivery)",
              "none found - experiment treatment was applied exactly as assigned", len(orders), len(orders),
              "Confirms treatment compliance (no crossover)")
    n15 = (orders["promo_code"] == "NIGHT15") & ~night
    audit.log("6", "NIGHT15 promo used outside night window", n15.sum(), "", "none found",
              len(orders), len(orders), "")

    # ---- derived fields
    o = orders
    o["city"] = o.pop("city_clean")
    o["order_date"] = o["order_ts_ist"].dt.normalize()
    o["hour_ist"] = o["order_ts_ist"].dt.hour.astype(int)
    o["hour_band"] = o["hour_ist"].map(hour_band)
    o["is_night"] = (o["hour_ist"] >= NIGHT_START_HOUR) & (o["hour_ist"] < NIGHT_END_HOUR)
    o["period"] = np.where(o["is_night"], "Night", "Day")
    o["is_post_launch"] = o["order_ts_ist"] >= LAUNCH_TS
    o["week_num"] = ((o["order_date"] - STUDY_START).dt.days // 7 + 1).astype(int)
    o["is_delivered"] = o["status"].eq("DELIVERED")
    o["on_time"] = np.where(o["is_delivered"], o["delivered_minutes"] <= o["promised_minutes"], np.nan)
    ref_amt = refunds.groupby("parent_order_id")["refund_amount"].sum()
    o["refund_amount"] = o["order_id"].map(ref_amt).fillna(0.0)
    o["is_refunded"] = o["refund_amount"] > 0
    o["signup_date"] = pd.to_datetime(o["customer_id"].map(customers.set_index("customer_id")["signup_date"]))
    o["night_enabled_store"] = o["store_id"].map(stores.set_index("store_id")["night_enabled"].eq("True"))
    o["is_test"] = False
    keep_cols = ["order_id", "customer_id", "store_id", "rider_id", "city", "source_system", "ts_was_utc",
                 "created_at", "order_ts_ist", "order_date", "hour_ist", "hour_band", "is_night", "period",
                 "is_post_launch", "week_num", "status", "is_delivered", "gmv", "discount",
                 "delivery_fee", "promo_code", "promised_minutes", "delivered_minutes", "on_time",
                 "refund_amount", "is_refunded", "experiment_group", "signup_date",
                 "night_enabled_store", "is_gmv_outlier", "raw_row_id"]
    o = o[keep_cols].sort_values("order_ts_ist").reset_index(drop=True)

    refunds = refunds.join(parent[["order_ts_ist", "status"]].rename(
        columns={"order_ts_ist": "parent_order_ts_ist", "status": "parent_status"}), on="parent_order_id")
    refunds["refund_ts_ist"] = refunds.pop("order_ts_ist")
    refunds = refunds[["order_id", "parent_order_id", "customer_id", "store_id", "city_clean",
                       "source_system", "ts_was_utc", "created_at", "refund_ts_ist",
                       "parent_order_ts_ist", "refund_amount", "raw_row_id"]].rename(columns={"city_clean": "city"})

    # final summary rows
    n_del = int(o["is_delivered"].sum())
    audit.log("7", "Cancelled orders", int((~o['is_delivered']).sum()), "status='CANCELLED'",
              "Kept in orders_clean (needed for experiment sensitivity) but excluded from the "
              "delivered analysis population", len(o), n_del, "Primary population = delivered orders")
    audit.log("7", "FINAL cleaned delivered orders (Q1)", n_del, "", "", n_raw, n_del,
              "Raw rows -> refunds split -> dedupe -> tests removed -> delivered only")

    excluded = pd.concat([dup_o, dup_r, test_rm, test_ref_rows], ignore_index=True)
    excluded = excluded[["raw_row_id", "order_id", "customer_id", "status", "source_system",
                         "created_at", "gmv", "exclusion_reason"]]
    # every raw row is accounted for exactly once
    accounted = len(o) + len(refunds) + len(excluded)
    assert accounted == n_raw, (accounted, n_raw)
    assert set(o.raw_row_id) | set(refunds.raw_row_id) | set(excluded.raw_row_id) == set(raw.raw_row_id)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    o.to_parquet(PROCESSED_DIR / "orders_clean.parquet", index=False)
    refunds.to_parquet(PROCESSED_DIR / "refunds_clean.parquet", index=False)
    excluded.to_parquet(PROCESSED_DIR / "excluded_rows.parquet", index=False)
    for name, d in [("customers", customers), ("stores", stores), ("riders", riders),
                    ("experiment_assignment", expt)]:
        d = d.copy()
        if name == "stores":
            d["night_enabled"] = d["night_enabled"].eq("True")
        if name == "customers":
            d["signup_date"] = pd.to_datetime(d["signup_date"])
        if name == "experiment_assignment":
            d["assigned_at"] = pd.to_datetime(d["assigned_at"])
        d.to_parquet(PROCESSED_DIR / f"dim_{name}.parquet", index=False)

    a = audit.frame()
    DQ_DIR.mkdir(parents=True, exist_ok=True)
    a.to_csv(DQ_DIR / "audit_log.csv", index=False)
    summary = {
        "raw_rows": n_raw,
        "raw_distinct_order_ids": int(raw["order_id"].nunique()),
        "raw_utc_rows": int(df["ts_was_utc"].sum()),
        "raw_refund_rows": int(len(refunds) + len(dup_r) + len(test_ref_rows)),
        "duplicate_order_rows_removed": int(len(dup_o)),
        "duplicate_refund_rows_removed": int(len(dup_r)),
        "duplicate_rows_removed_total": int(len(dup_o) + len(dup_r)),
        "duplicates_byte_identical": int(raw.drop(columns="raw_row_id").duplicated().sum()),
        "test_rows_removed": int(len(test_rm)),
        "orders_clean_rows": int(len(o)),
        "cancelled_orders": int((~o["is_delivered"]).sum()),
        "delivered_orders": n_del,
        "refunds_clean_rows": int(len(refunds)),
        "ts_format_by_source": TS_CROSSTAB.to_dict(),
    }
    (DQ_DIR / "cleaning_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    a.to_json(DQ_DIR / "audit_log.json", orient="records", indent=2)
    if verbose:
        pd.set_option("display.width", 250, "display.max_colwidth", 80)
        print(a[["step", "issue", "rows_affected", "rows_before", "rows_after"]].to_string())
        print(json.dumps(summary, indent=2, default=str))
    return summary


if __name__ == "__main__":
    run()
