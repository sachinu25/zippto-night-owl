"""Build the DuckDB analytics database (data/processed/zippto.duckdb).

Tables
  orders_raw            raw orders.csv, every column VARCHAR + raw_row_id (for Q10/Q11 and the SQL cleaning path)
  customers, stores, riders, experiment_assignment, cost_rider_by_hour, cost_params
  orders_clean, refunds_clean, order_economics, store_nights   (outputs of the pandas pipeline)
Views
  sql_*                 SQL-only cleaning + economics path (sql/01_clean_orders.sql)
  v_*                   semantic views for the dashboard / AI assistant (sql/02_semantic_views.sql)
"""
from __future__ import annotations

import duckdb
import pandas as pd

from src.config import (DB_PATH, GROSS_MARGIN, NIGHT_STORE_COST, PACKAGING_COST,
                        PROCESSED_DIR, RAW_DIR, SQL_DIR)
from src.ingestion.load_raw import read_raw_orders


def _obj(df: pd.DataFrame) -> pd.DataFrame:
    """duckdb 1.1 cannot ingest the pandas-3 'str' dtype: cast string columns to object."""
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_string_dtype(df[c]) and not pd.api.types.is_object_dtype(df[c]):
            df[c] = df[c].astype(object)
    return df


def build(db_path=DB_PATH) -> None:
    if db_path.exists():
        db_path.unlink()
    con = duckdb.connect(str(db_path))
    raw = read_raw_orders()
    con.register("raw_df", _obj(raw))
    con.execute("CREATE TABLE orders_raw AS SELECT * FROM raw_df")
    con.unregister("raw_df")
    for name in ["customers", "stores", "riders", "experiment_assignment"]:
        df = pd.read_parquet(PROCESSED_DIR / f"dim_{name}.parquet")
        con.register("t", _obj(df)); con.execute(f"CREATE TABLE {name} AS SELECT * FROM t"); con.unregister("t")
    rider = pd.read_csv(RAW_DIR / "cost_rider_by_hour.csv")
    con.register("t", _obj(rider)); con.execute("CREATE TABLE cost_rider_by_hour AS SELECT * FROM t"); con.unregister("t")
    con.execute("CREATE TABLE cost_params (gross_margin DOUBLE, packaging_cost DOUBLE, night_store_cost DOUBLE)")
    con.execute("INSERT INTO cost_params VALUES (?, ?, ?)", [GROSS_MARGIN, PACKAGING_COST, NIGHT_STORE_COST])
    for name in ["orders_clean", "refunds_clean", "order_economics", "store_nights"]:
        df = pd.read_parquet(PROCESSED_DIR / f"{name}.parquet")
        con.register("t", _obj(df)); con.execute(f"CREATE TABLE {name} AS SELECT * FROM t"); con.unregister("t")
    for f in ["01_clean_orders.sql", "02_semantic_views.sql"]:
        con.execute((SQL_DIR / f).read_text(encoding="utf-8"))
    con.close()


def connect(read_only: bool = True):
    return duckdb.connect(str(DB_PATH), read_only=read_only)


if __name__ == "__main__":
    build()
    con = connect()
    print(con.execute("SELECT table_name, table_type FROM information_schema.tables ORDER BY 2,1").fetchdf())
