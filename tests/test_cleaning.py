"""Cleaning: duplicates, timestamps, midnight/launch boundaries, refunds, tests, cities, audit trail."""
import json

import pandas as pd

from src.cleaning.pipeline import Audit, parse_timestamps
from src.config import BUNDLE_DIR, CITIES, LAUNCH_TS, PROCESSED_DIR, RAW_DIR, ROOT
from src.ingestion.load_raw import MANIFEST, build_manifest


def _ts(values):
    df = pd.DataFrame({"order_id": [f"O{i}" for i in range(len(values))], "created_at": values, "source_system": ["legacy_pos" if v.endswith("Z") else "app" for v in values]})
    return parse_timestamps(df, Audit())


def test_raw_files_unchanged():
    assert json.loads(MANIFEST.read_text()) == build_manifest()


def test_utc_converted_to_ist_with_date_rollover():
    d = _ts(["2026-09-27T18:30:00Z", "2026-09-27T18:29:59Z", "2026-09-28 00:00:00"])
    assert d.order_ts_ist.tolist() == [pd.Timestamp("2026-09-28 00:00:00"), pd.Timestamp("2026-09-27 23:59:59"),
                                       pd.Timestamp("2026-09-28 00:00:00")]
    assert d.ts_was_utc.tolist() == [True, True, False]


def test_midnight_window_boundaries(orders_clean):
    d = _ts(["2026-10-01 00:00:00", "2026-10-01 03:59:59", "2026-10-01 04:00:00", "2026-09-30 23:59:59",
             "2026-09-30T22:29:59Z", "2026-09-30T22:30:00Z", "2026-09-30T18:30:00Z", "2026-09-30T18:29:59Z"])
    hrs = d.order_ts_ist.dt.hour
    night = (hrs >= 0) & (hrs < 4)
    # 22:29:59Z = 03:59:59 IST (night); 22:30:00Z = 04:00 IST (day); 18:30Z = 00:00 IST (night); 18:29:59Z = 23:59:59 IST (day)
    assert night.tolist() == [True, True, False, False, True, False, True, False]
    # in the cleaned table the flag is exactly hour in {0,1,2,3}
    assert (orders_clean.is_night == orders_clean.order_ts_ist.dt.hour.lt(4)).all()


def test_launch_boundary(orders_clean):
    assert (orders_clean.is_post_launch == (orders_clean.order_ts_ist >= LAUNCH_TS)).all()
    # no night orders exist before launch once timestamps are in IST
    assert not (orders_clean.is_night & ~orders_clean.is_post_launch).any()


def test_duplicates(summary, orders_clean):
    assert summary["duplicate_rows_removed_total"] == 3702
    assert summary["duplicate_order_rows_removed"] == 3579 and summary["duplicate_refund_rows_removed"] == 123
    assert orders_clean.order_id.is_unique
    raw = pd.read_csv(RAW_DIR / "orders.csv", usecols=["order_id"], dtype=str)
    assert len(raw) - raw.order_id.nunique() == 3702


def test_utc_row_count(summary):
    raw = pd.read_csv(RAW_DIR / "orders.csv", usecols=["created_at", "source_system"], dtype=str)
    utc = raw.created_at.str.endswith("Z")
    assert utc.sum() == summary["raw_utc_rows"] == 102224
    assert (utc == raw.source_system.eq("legacy_pos")).all()


def test_every_raw_row_accounted_for(summary):
    oc = pd.read_parquet(PROCESSED_DIR / "orders_clean.parquet", columns=["raw_row_id"])
    rf = pd.read_parquet(PROCESSED_DIR / "refunds_clean.parquet", columns=["raw_row_id"])
    ex = pd.read_parquet(PROCESSED_DIR / "excluded_rows.parquet", columns=["raw_row_id", "exclusion_reason"])
    ids = pd.concat([oc.raw_row_id, rf.raw_row_id, ex.raw_row_id])
    assert ids.is_unique and len(ids) == summary["raw_rows"] == 340249
    assert set(ex.exclusion_reason) <= {"duplicate_order", "duplicate_refund", "test_order", "refund_of_test_order"}


def test_no_test_orders_and_canonical_cities(orders_clean):
    assert not orders_clean.customer_id.eq("C_TEST_QA").any()
    assert not orders_clean.order_id.str.startswith("T").any()
    assert set(orders_clean.city) == set(CITIES)


def test_refunds_linked_and_attributed_to_parent(orders_clean):
    rf = pd.read_parquet(PROCESSED_DIR / "refunds_clean.parquet")
    assert rf.parent_order_id.isin(orders_clean.order_id).all()
    assert (rf.refund_amount > 0).all()
    par = orders_clean.set_index("order_id").loc[rf.parent_order_id]
    assert (par.status == "DELIVERED").all()
    assert (rf.refund_amount.values <= par.gmv.values + 1e-9).all()
    # refund money sits on the parent row, classified by the PARENT's time (refund rows are 6h later)
    assert abs(orders_clean.refund_amount.sum() - rf.refund_amount.sum()) < 1e-6
    assert ((rf.refund_ts_ist - rf.parent_order_ts_ist) == pd.Timedelta(hours=6)).all()


def test_delivered_count(summary, econ):
    assert summary["delivered_orders"] == len(econ) == 316981


def test_published_cost_assumptions_equal_the_cost_sheet():
    """The cost files themselves are not published; the parameters we list must be the ones they contain."""
    pub, raw = json.loads((BUNDLE_DIR / "cost_assumptions.json").read_text(encoding="utf-8")), json.loads((RAW_DIR / "cost_sheet.json").read_text(encoding="utf-8"))
    assert all(pub[k] == raw[k] for k in raw if k != "notes")
    r = pd.read_csv(RAW_DIR / "cost_rider_by_hour.csv").set_index("hour").rider_cost_per_order
    assert {int(k): v for k, v in pub["rider_cost_per_order_by_hour"].items()} == r.to_dict()
