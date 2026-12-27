"""Run the pipeline from raw files to answers on SYNTHETIC data, for anyone who does not have the competition dataset.

    python scripts/run_demo.py                 # about a minute; writes only to demo_output/ (git-ignored)

EVERYTHING THIS PRINTS OR WRITES IS SYNTHETIC. The orders come from a random generator with made-up demand; they are not a sample,
a copy or an imitation of the competition data, and no figure from here appears in the report, memo, slides or dashboard. The demo
exists to show that the code works: it plants a known number of duplicates, refunds, test orders, UTC timestamps and misspelt
cities, and fails if the cleaning does not find exactly those, or if the SQL and the Python answers differ.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo_output"
BANNER = "SYNTHETIC DEMO DATA - not competition data, not a finding"
CITY = {"Bengaluru": "BEN", "Mumbai": "MUM", "Gurugram": "GUR", "Hyderabad": "HYD"}
ALIAS = {"Bengaluru": ["bangalore", "BLR", " Bengaluru"], "Mumbai": ["Bombay", "mumbai"], "Gurugram": ["Gurgaon", "GURUGRAM"], "Hyderabad": ["Hyd", "hyderabad "]}


def generate(raw: Path, customers: int = 4000, orders: int = 30000, seed: int = 7) -> dict:
    """Invented customers and orders in the raw file format, with a known number of each data problem. Returns those numbers."""
    rng = np.random.default_rng(seed)
    raw.mkdir(parents=True, exist_ok=True)
    cities = np.array(list(CITY))
    stores = pd.DataFrame([dict(store_id=f"S{CITY[c]}{i:02d}", city=c, night_enabled=i < 4) for c in cities for i in range(7)])
    riders = pd.DataFrame([dict(rider_id=f"R{CITY[c]}{i:03d}", city=c) for c in cities for i in range(40)])
    cust = pd.DataFrame(dict(customer_id=[f"DEMO-C{i:05d}" for i in range(customers)], city=rng.choice(cities, customers),
                             signup_date=(pd.Timestamp("2026-08-01") - pd.to_timedelta(rng.integers(1, 700, customers), "D")).strftime("%Y-%m-%d")))
    arm = np.where(rng.permutation(customers) % 2 == 0, "control", "free_delivery")
    exp = pd.DataFrame(dict(customer_id=cust.customer_id, experiment_group=arm, assigned_at="2026-09-28"))

    who = rng.integers(0, customers, orders)
    day = pd.Timestamp("2026-08-03") + pd.to_timedelta(rng.integers(0, 112, orders), "D")
    night = (day >= pd.Timestamp("2026-09-28")) & (rng.random(orders) < np.where(arm[who] == "control", .30, .36))
    hour = np.where(night, rng.integers(0, 4, orders), rng.integers(6, 24, orders))
    ts = pd.Series(day + pd.to_timedelta(hour, "h") + pd.to_timedelta(rng.integers(0, 3600, orders), "s"))
    city = cust.city.to_numpy()[who]
    store = np.array([f"S{CITY[c]}{i:02d}" for c, i in zip(city, np.where(night, rng.integers(0, 4, orders), rng.integers(0, 7, orders)))])
    gmv = np.round(np.exp(rng.normal(5.8, .5, orders)) + 60, 2)
    promo = np.where(rng.random(orders) < .2, np.where(night, "NIGHT15", "SAVE15"), "")
    late = rng.poisson(np.where(night, 12, 8))
    o = pd.DataFrame(dict(order_id=[f"DEMO-O{i:06d}" for i in range(orders)], customer_id=cust.customer_id.to_numpy()[who], store_id=store,
                          rider_id=[f"R{CITY[c]}{i:03d}" for c, i in zip(city, rng.integers(0, 40, orders))], city=city, ts=ts, source_system="app",
                          status=np.where(rng.random(orders) < .03, "CANCELLED", "DELIVERED"), gmv=gmv, discount=np.where(promo != "", np.round(.15 * gmv, 2), 0.0),
                          delivery_fee=np.where(night, np.where(arm[who] == "control", 25.0, 0.0), 15.0), promo_code=promo, promised_minutes=np.where(night, 15, 10),
                          delivered_minutes=np.clip(late, 2, None).astype(float), is_test=False))
    back = o[o.status == "DELIVERED"].sample(500, random_state=seed)
    back = back.assign(order_id=back.order_id + "-R", ts=back.ts + pd.Timedelta(hours=6), status="REFUNDED", gmv=-back.gmv, discount=0.0, delivery_fee=0.0)
    test = o.sample(60, random_state=seed + 1)
    test = test.assign(order_id=[f"T{i:05d}" for i in range(60)], customer_id="C_TEST_QA", gmv=1.0, discount=0.0, promo_code="", is_test=True)
    clean = pd.concat([o, back, test], ignore_index=True)
    twice = clean[clean.is_test.eq(False) & clean.status.ne("REFUNDED")].sample(700, random_state=seed + 2)
    al = pd.concat([clean, twice], ignore_index=True)
    utc = rng.random(len(al)) < .15
    al["source_system"] = np.where(utc, "legacy_pos", "app")
    al["created_at"] = np.where(utc, (al.ts - pd.Timedelta(hours=5, minutes=30)).dt.strftime("%Y-%m-%dT%H:%M:%SZ"), al.ts.dt.strftime("%Y-%m-%d %H:%M:%S"))
    odd = rng.random(len(al)) < .1
    al["city"] = [rng.choice(ALIAS[c]) if x else c for c, x in zip(al.city, odd)]
    al = al.sample(frac=1, random_state=seed)
    al[["order_id", "customer_id", "store_id", "rider_id", "city", "created_at", "source_system", "status", "gmv", "discount", "delivery_fee", "promo_code",
        "promised_minutes", "delivered_minutes", "is_test"]].to_csv(raw / "orders.csv", index=False)
    for name, d in dict(customers=cust, stores=stores, riders=riders, experiment_assignment=exp).items():
        d.to_csv(raw / f"{name}.csv", index=False)
    cost = json.loads((ROOT / "dashboard" / "data" / "cost_assumptions.json").read_text(encoding="utf-8"))
    pd.Series(cost["rider_cost_per_order_by_hour"], name="rider_cost_per_order").rename_axis("hour").to_csv(raw / "cost_rider_by_hour.csv")
    (raw / "cost_sheet.json").write_text(json.dumps({k: cost[k] for k in ("gross_margin_on_goods", "packaging_cost_per_order", "night_store_cost_per_store_per_night_inr")}))
    return dict(raw_rows=len(al), orders=orders, delivered=int((o.status == "DELIVERED").sum()), refund_rows=500, test_orders=60, duplicates=700, utc_rows=int(utc.sum()), misspelt=int(odd.sum()))


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    # every output folder is moved before any project module reads its paths, so real results cannot be overwritten
    os.environ.update(ZIPPTO_DATA_DIR=str(OUT / "data"), ZIPPTO_REPORTS_DIR=str(OUT / "reports"), ZIPPTO_BUNDLE_DIR=str(OUT / "bundle"), ZIPPTO_FORCE_OFFLINE="1")
    sys.path.insert(0, str(ROOT))
    print(f"*** {BANNER} ***")
    planted, t = generate(OUT / "data" / "raw"), time.time()
    (OUT / "SYNTHETIC_DATA.txt").write_text(BANNER + "\nMade by scripts/run_demo.py with a random generator. Do not quote any number from this folder.\n", encoding="utf-8")
    from src.cleaning import pipeline
    from src.config import PROCESSED_DIR, RAW_DIR, TABLES_DIR
    from src.economics import unit_economics
    from src.experiments import analysis
    from src.metrics import answers, build_db
    assert OUT in RAW_DIR.parents and OUT in TABLES_DIR.parents
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    pipeline.run(verbose=False)
    unit_economics.run(verbose=False)
    build_db.build()
    answers.run(verbose=False)
    analysis.run(verbose=False)
    e, rec = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet"), pd.read_csv(TABLES_DIR / "reconciliation.csv")
    ex = pd.read_parquet(PROCESSED_DIR / "excluded_rows.parquet").exclusion_reason.value_counts()
    ref = pd.read_parquet(PROCESSED_DIR / "refunds_clean.parquet")
    match = [c for c in rec.columns if rec[c].dtype == bool or set(rec[c].astype(str)) <= {"True", "False"}][0]
    checks = [("delivered orders after cleaning", len(e), planted["delivered"]), ("refunds linked to their order", len(ref), planted["refund_rows"]),
              ("duplicate rows removed", int(ex.filter(like="duplicate").sum()), planted["duplicates"]), ("test orders removed", int(ex.get("test_order", 0)), planted["test_orders"]),
              ("rows converted from UTC", int(e.ts_was_utc.sum() > 0), 1), ("SQL answers equal to Python", int(rec[match].astype(str).eq("True").sum()), len(rec))]
    ok = True
    for name, got, want in checks:
        ok &= got == want
        print(f"{'ok  ' if got == want else 'FAIL'} {name}: {got:,} (expected {want:,})")
    print(f"*** {BANNER} *** {time.time() - t:.0f} s, output in demo_output/")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
