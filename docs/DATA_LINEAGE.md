# Data lineage

How each published number is traced back to the raw files. Row counts are from the last `python run_all.py`.

## 1. Raw → clean

| Raw file (never modified) | Rows | Clean output | Rule set | Audit |
|---|---|---|---|---|
| `orders.csv` | 340,249 rows (336,547 distinct ids, 102,224 legacy-POS rows in UTC) | `data/processed/orders_clean.parquet`: 325,642 orders (316,981 delivered, 8,661 cancelled) | 3,579 duplicate order rows and 900 test orders removed; UTC rows converted to IST; city names normalised | `reports/data_quality/audit_log.csv` |
| refunds (in `orders.csv`) | 10,128 | `refunds_clean.parquet`: 10,005 | 123 duplicate refunds removed; each refund must have a delivered parent and amount ≤ parent GMV | same |
| `customers.csv`, `stores.csv`, `riders.csv` | — | `dim_customers`, `dim_stores`, `dim_riders` parquet | reference tables | same |
| `experiment_assignment.csv` | 42,000 | `experiment_users.parquet` | one row per assigned user, 2 groups, assigned on launch day | `experiment_advanced.json` → `integrity_checks` |
| `cost_sheet.json`, `cost_rider_by_hour.csv` | — | `src/config.py` constants | fee ₹25 night / ₹15 day, 22% take rate, rider ₹58 / ₹42 / ₹34 by hour, packaging ₹7, ₹2,300 per store-night | `dashboard/data/cost_assumptions.json` lists the same parameters (tested) |

Raw-file SHA-256 hashes are recorded in `reports/data_quality/raw_manifest.json`; `tests/test_cleaning.py::test_raw_files_unchanged` fails if any file changes.

## 2. Clean → economics

`src/economics/unit_economics.py` adds per order: net revenue = 22% × (GMV − discount) + fee; rider cost by IST hour; packaging; variable CM; and for night orders a share of that store-night's ₹2,300. The store-night grid has 16 stores × 56 nights = 896 store-nights, and every one had orders, so unabsorbed cost is ₹0. Allocated store cost totals 16 × 56 × ₹2,300 = ₹20,60,800 (check in `validation_report.md`).

## 3. Economics → tables → surfaces

| Published number | Table (in `reports/tables/`) | Produced by | Shown in |
|---|---|---|---|
| 12 brief answers | `answers.json`, `answers_table.csv`, `reconciliation.csv` | `src/metrics/answers.py` (SQL and pandas) | Executive Overview, report section "12 answers", `docs/ANSWERS.md` |
| Night CM −₹6.32 L, −₹21.52 per order | `econ_summary.json`, `econ_city_period.csv` | `src/economics/analysis.py` | Control Tower, Executive Overview, memo |
| Break-even 47.2 orders per store-night (37.1 if all paid) | `intel_summary.json`, `intel_store_breakeven.csv` | `src/economics/intelligence.py` | Control Tower, Profitability Intelligence |
| Experiment lift +14.85% (CI 10.0–19.7%) | `experiment_outcomes.csv`, `experiment_weekly.csv` | `src/experiments/analysis.py` | Experiment Analysis, memo |
| HTE, contamination, evidence grading | `experiment_hte.csv`, `experiment_contamination.csv`, `experiment_evidence.csv`, `experiment_advanced.json` | `src/experiments/advanced.py` | Experiment Analysis tabs |
| Forecast 14,154 night orders in the next 28 nights | `forecast_28d.csv`, `forecast_metrics.csv`, `forecast_summary.json` | `src/forecasting/forecast.py` | Demand Forecast, Control Tower |
| Scenarios and presets (base +₹1.70 L) | `whatif_scenarios.csv`, `whatif_presets.csv` | `src/bonus/whatif.py` | What-if Simulator, Control Tower, memo |
| City decisions | `city_recommendations.csv/json` | `src/decision/recommendations.py` | Control Tower, Executive Overview |
| Plan interval, refund cases, cost of waiting, stopping rules | `decision_*.csv`, `pilot_*.csv`, `decision_risk_summary.json` | `src/decision/risk.py` | Decision Risk & Pilots, Control Tower, copilot, memo, report |
| Will demand follow; delivery promise with fewer stores | `port_*.csv`, `port_summary.json` | `src/decision/portability.py` | Demand & Capacity, memo, slides |
| Order size, minimum order, NIGHT15, one lever at a time | `margin_*.csv`, `margin_summary.json` | `src/economics/drivers.py` | Margin Drivers |
| Plan per accounting answer | `decision_accounting.csv`, `decision_accounting_city.csv` | `src/decision/risk.py` | Margin Drivers, Decision Risk & Pilots, memo |
| Shuffle test, specifications, peeking, price of an extra order | `robust_*.csv`, `robust_summary.json` | `src/experiments/robustness.py` | Experiment Analysis |
| Churn against pure chance | `churn_*.csv`, `churn_summary.json` | `src/bonus/churn.py` | Customer Intelligence |
| Forecast against simple rules, scenarios, riders and load | `fcval_*.csv`, `fcval_summary.json` | `src/forecasting/validation.py` | Demand Forecast, Demand & Capacity |
| Control limits, trip-wires | `monitor_*.csv` | `src/decision/monitor.py` | Risk Monitor |
| All headline figures in one place | `facts.csv` | `src/reporting/facts.py` | copilot cards, report, slides |
| Segments, cohorts, Poisson repeat test | `cust_*.csv`, `cust_summary.json` | `src/bonus/customers.py` | Customer Intelligence |

## 4. Tables → serving copies

- `src/metrics/dashboard_bundle.py` adds the orders up into 38 tables of group totals (`src/metrics/totals.py`), counts customers, and copies the result tables and PDFs into `dashboard/data/`. Every table must add up to the same order count and margin as the order rows, and no group may have fewer than 10 orders.
- `powerbi/export_data.py` builds the star schema in `powerbi/data/` (17 tables, on your own machine only, not in the repository); `powerbi/validate_measures.py` checks the DAX logic against the answers and an independent DuckDB query (76/76).
- `ai_assistant/engine.py` loads `dashboard/data/` into an in-memory DuckDB as read-only views. There are no customer or order ids in it, and the SQL guard would still refuse them.

## 5. Freshness

`dashboard/data/build_info.json` records the build time and the data window (2026-08-03 to 2026-11-22). The dashboard sidebar shows both, plus the validation result.
