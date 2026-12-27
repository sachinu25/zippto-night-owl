# Data

The competition dataset is **not** in this repository, and neither is any file with one row per order, customer or rider. It belongs to the organisers, and we have no written permission to redistribute it.

## To rebuild everything

1. Download the official dataset zip (v1.1) from the competition page of India AI Open, Round 2, "Data Analyst (Gen AI)".
2. `python src/ingestion/download_raw.py path/to/dataset.zip` unpacks the seven data files into `data/raw/`.
3. `python run_all.py`

`reports/data_quality/raw_manifest.json` holds the size and SHA-256 of each file we used, so you can check that yours are the same. Everything in this folder except this page is git-ignored. To keep the data elsewhere, set `ZIPPTO_DATA_DIR` to a folder that contains `raw/`.

## Without the dataset

- The dashboard, the copilot and most tests run from `dashboard/data/`, which holds group totals and result tables only.
- `python scripts/run_demo.py` runs cleaning, unit economics, the SQL answers and the experiment readout on **synthetic** data. It writes to `demo_output/` and marks everything as synthetic. Its numbers mean nothing for Zippto.
