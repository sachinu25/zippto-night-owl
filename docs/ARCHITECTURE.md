# Architecture

One command (`python run_all.py`) turns the raw competition files (7 data files, plus `questions.md` and a README) into every number in the dashboard, the Power BI model, the AI copilot and the PDF report. Every consumer reads the same generated tables, so the surfaces cannot disagree.

```
data/raw/ (7 data files, never modified, SHA-256 manifest)
   │
   ▼
src/cleaning/pipeline.py ── audit log (every row kept, dropped or fixed, with a reason)
   │   data/processed/orders_clean.parquet, refunds_clean.parquet, ...
   ▼
src/economics/unit_economics.py ── order-level P&L + store-night cost allocation
   │   data/processed/order_economics.parquet, store_nights.parquet
   ├──► src/metrics/build_db.py ── DuckDB: raw tables + SQL cleaning views (independent re-implementation)
   ├──► src/metrics/answers.py ── 12 brief questions, SQL vs pandas, must agree
   ├──► src/experiments/analysis.py, advanced.py, robustness.py ── ITT readout, HTE, novelty; shuffles, specifications, peeking
   ├──► src/economics/analysis.py, intelligence.py, drivers.py ── break-even, decomposition, leakage, order size, NIGHT15
   ├──► src/bonus/spillover.py, segmentation.py, customers.py, churn.py ── spillover, RFM, validated segments, churn against chance
   ├──► src/forecasting/forecast.py, validation.py ── 8 models, rolling tests against simple rules, scenarios, capacity
   ├──► src/bonus/whatif.py ── simulator, named scenarios, conservative/base/optimistic presets
   ├──► src/decision/recommendations.py ── Expand / Optimize / Maintain / Restrict per city
   ├──► src/decision/risk.py ── bootstrap, refund and discount accounting, cost of waiting, test power
   ├──► src/decision/portability.py ── will demand follow? routing, as-if closures, speed, delivery promise
   └──► src/decision/monitor.py ── weekly control limits and trip-wires
            │
            ▼  reports/tables/*.csv|json   (the single source of truth for every surface)
   ┌────────┼──────────────┬───────────────────────┬────────────────────────┐
   ▼        ▼              ▼                       ▼                        ▼
src/metrics/ src/validation/ powerbi/export_data.py  ai_assistant/eval_suite   src/reporting/
dashboard_   checks.py       star schema (17 tables) 95 questions, 32 attacks  figures, PDF report, memo, slides
bundle.py    25 checks       powerbi/validate_       5 sandbox checks          facts.csv, project_counts.json
   │         evidence_sql.py measures.py 76 checks
   │         32 recounts     
   │         claims.py: every figure in the text against the tables
   ▼
dashboard/data/  (committed, ~7 MB, no raw files) ──► dashboard/app.py (19 Streamlit pages)
                                                  └──► ai_assistant/ (read-only DuckDB sandbox)
```

## Layers

| Layer | Code | Responsibility | Guarantees |
|---|---|---|---|
| Ingestion | `src/ingestion/` | download and load the 7 raw data files | raw files are never written to; SHA-256 manifest is checked by a test |
| Cleaning | `src/cleaning/pipeline.py` | deduplicate, fix time zones (legacy POS UTC rows), normalise cities, flag tests and cancellations | every raw row is accounted for in `reports/data_quality/audit_log.csv` |
| Economics | `src/economics/` | order P&L, store-night allocation, break-even, sensitivity | totals reconcile to the cost sheet to the rupee |
| Analysis engines | `src/experiments/`, `src/forecasting/`, `src/bonus/`, `src/decision/` | experiment, forecast, customers, simulator, recommendations, demand portability, weekly monitor | each writes its outputs to `reports/tables/`, nothing else |
| Validation | `src/validation/checks.py`, `evidence_sql.py`, `claims.py`, `powerbi/validate_measures.py`, `ai_assistant/eval_suite.py` | cross-checks between independent implementations, and between the text and the tables | a failing check stops `run_all.py` |
| Serving | `src/metrics/dashboard_bundle.py`, `dashboard/app.py`, `ai_assistant/`, `powerbi/` | dashboard, copilot, Power BI layer | read-only: none of them recompute business logic of their own |
| Reporting | `src/reporting/` | facts register, figures, final report PDF, CFO memo PDF, slide deck | built from the same tables; the pipeline stops if a quoted figure has no source |

## Design decisions

- **Two implementations of the core numbers.** Cleaning and the 12 answers exist once in pandas and once in DuckDB SQL; `answers.py` fails unless they match. The Power BI DAX measures are emulated in pandas and checked against both (`powerbi/validation_report.md`).
- **Labelled evidence.** Figures are tagged OBSERVED, CAUSAL, FORECAST, HYPOTHETICAL or JUDGEMENT. Simulator output is never mixed into observed tables.
- **The dashboard reads a bundle, not the raw data.** `dashboard/data/` is committed so Streamlit Cloud and a fresh clone run without the restricted raw files. It holds no order or customer rows: orders are added up into 38 tables of group totals with at least 10 orders per group (`src/metrics/totals.py`), customers are counts, and the rest are result tables. Each group also carries sums of squares, so averages and rates keep the 95% margins the rows would give. The build stops if a group is too small or a table does not add up to the total.
- **The cost of that choice:** a question that would show smaller groups (for example store × hour × week) is declined, and basket limits work only at ₹200, ₹400 and ₹700.
- **The AI copilot cannot touch files or the network.** DuckDB runs in memory with `enable_external_access=false`, a 1 GB memory limit and 2 threads, and the configuration is locked. Queries pass a policy check, then a SQL guard (single SELECT, whitelisted tables and real columns only, no system functions, LIMIT ≤ 1000). See [AI_JUDGMENT.md](AI_JUDGMENT.md) and `reports/ai_eval_report.md`.
- **Offline first.** Without `ANTHROPIC_API_KEY` the copilot uses a rule-based parser and prepared decision answers, and says so. With a key, the model can write SQL. The same guard, a numeric grounding check and a cross-check against the parser apply. That live mode is covered by mocked tests only.
- **Two routes to the plan's value.** The risk engine rebuilds the plan from per-customer sums and must equal the simulator to the paisa (tested), so its intervals describe the same number the memo quotes.
- **Words are tested too.** `claims.py` compares every figure in the memo, README, script, Q&A, slides and hand-typed page text with the tables. Short figures must match a named value, its unit and the words around it. The test changes figures by 3–25% and measures how often the check notices (about 96%).
- **Fail loudly.** `run_all.py` stops at the first failed step and writes `reports/pipeline_profile.json` (time and memory per step) and a log in `reports/logs/`.

## Runtime profile (last full run)

`run_all.py`: 35 steps, 278 s with the laptop in power-saving mode (its processor ran at about 40% speed), peak resident memory about 0.9 GB (Windows, Python 3.11.9). Per-step figures are in `reports/pipeline_profile.json`.

## Related documents

[DATA_LINEAGE.md](DATA_LINEAGE.md) · [DATA_AUDIT.md](DATA_AUDIT.md) · [METRICS.md](METRICS.md) · [EXPERIMENT_METHODOLOGY.md](EXPERIMENT_METHODOLOGY.md) · [DASHBOARD.md](DASHBOARD.md) · [../powerbi/README.md](../powerbi/README.md) · [DEPLOYMENT.md](DEPLOYMENT.md)
