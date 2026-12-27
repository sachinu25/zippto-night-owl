# Upgrade changelog: analysis → decision-intelligence platform

## Public release (26 Dec)

| Area | What changed | Where |
|---|---|---|
| Data | Order and customer rows replaced by group totals of at least 10 orders; 106 unchanged CSV and JSON results plus the same console output after normalizing line endings | `src/metrics/totals.py`, `dashboard/data/` |
| Copilot | Parser writes SQL on the totals with the same 95% margins; "and week" as a second breakdown is no longer ignored | `ai_assistant/semantic.py` |
| Assumption | The 90% demand assumption is explained at the top of the README, dashboard, memo, report and slides, with the result at 60 to 100% | `whatif_demand_follow.csv` |
| Demo | Synthetic data generator that runs cleaning to answers without the dataset | `scripts/run_demo.py` |
| Safety | History filtered before publication; every version of every file is scanned | `scripts/release_audit.py`, `docs/PUBLIC_RELEASE_AUDIT.md` |

## 26 Dec 2026, second upgrade: evidence for the open questions

The plan and its numbers did not change. What changed is how well it is supported, what it costs in service, and which accounting answers can overturn it.

**Changed advice**
- Loosen the 15-minute night promise to 20–25 minutes **before** closing stores: with two stores only 28–50% of orders would arrive within 15 minutes.
- The service guardrail is now "90% within 25 minutes". The old one, "70% on time", would have stopped the plan for doing its job.
- Ask finance three questions first. If Zippto pays promo discounts in full, Gurugram and Hyderabad should close at night.
- NIGHT15 gets its own test in Bengaluru.

| Area | Added or changed | Where |
|---|---|---|
| Will demand follow? | Routing test, a natural experiment on stores that stay shut at night, effect of slow deliveries, delivery promise and load with fewer stores | `src/decision/portability.py` |
| Margin drivers | Order size, minimum order, NIGHT15, same customers by night and by day, one lever at a time | `src/economics/drivers.py` |
| Experiment | 200,000 shuffles, 17 specifications, limits for repeated looks, power, lasting lift, price of an extra order | `src/experiments/robustness.py` |
| Customers | Churn tested on later weeks and against pure chance | `src/bonus/churn.py` |
| Forecast | Rolling test against simple rules, interval for the 4-week total, scenarios, riders and load | `src/forecasting/validation.py` |
| Risk | Control limits and trip-wires per city; best plan per city for each accounting answer | `src/decision/monitor.py`, `src/decision/risk.py` |
| Dashboard | 19 pages in 4 groups, rebuilt simulator, guided tour, three new pages (Risk Monitor, Demand & Capacity, Margin Drivers), new Ask page | `dashboard/` |
| Copilot | Rule-based parser for free questions, follow-ups, key figures, next questions, stricter SQL guard | `ai_assistant/` |
| Report, memo, slides | Report rebuilt as problem → evidence → money → plan → risks → rollout; one-page memo; 12-slide deck with speaker notes | `src/reporting/` |
| Privacy | Random stand-in ids in the Power BI export; the public repository holds no order or customer rows at all | `src/privacy.py` |
| Verification | 32 evidence figures recounted in SQL from the raw file; every figure in documents, slides and page text checked against the tables; five Power BI measures that had never been checked | `src/validation/` |
| Speed | Per-customer Python functions replaced by column sums; same results (customer step 94 s → 3 s on the same machine) | `src/bonus/customers.py`, `src/economics/intelligence.py` |

Errors corrected: numbers 21–27 in `docs/AI_JUDGMENT.md`, and five wrong statements found by the figure check: the night margin without outliers (−₹21.94, correct −₹22.04), "75% of demand" in the submission text (74%), "differences below 0.03" on the experiment page (largest 0.031), "worsened week by week" in the report (it did not fall steadily), and two different paid break-evens per city (now one).

Simulator bug fixed: a city set to 0 night stores kept 90% of its orders without any store cost. It now counts as closed. The dashboard sliders never allowed 0 stores and no published number used it.

## 26 Dec 2026: how sure is the plan?

**The advice changed.** It was "pilot the consolidations first". It is now "move now, review after 8 weeks", because keeping 4 stores is the worst option in Hyderabad and Gurugram and costs about ₹28,500 a week in each. Store counts and the base case (+₹1.70 L) are unchanged.

| Area | Added or changed | Where |
|---|---|---|
| Risk engine | Sampling intervals, three refund treatments, retention thresholds, tornado, Monte Carlo with a stated prior, cost of waiting, test power, stopping rules, store-load limit | `src/decision/risk.py`, `tests/test_risk.py` |
| Dashboard | New Decision Risk & Pilots page; navigation grouped into Decide / Analyse / Data & AI; the address bar follows the open page; filters collapse where they do not apply; the Ask page shows the answer first | `dashboard/app.py` |
| Copilot | 4 new intents (plan risk, refunds in the plan, pilot design, cost of waiting), 6 new tables, 46-question evaluation | `ai_assistant/` |
| Report and memo | New section 14 "How sure is the plan?"; memo adds refunds, the cost of waiting and three decisions | `src/reporting/`, `docs/CFO_MEMO.md` |
| Tooling | GitHub Actions workflow (not run yet); faster screenshots and fresh-clone check; README cut to about one screen | `.github/`, `scripts/` |

Errors corrected: the "pilot first" advice, a lift sensitivity that did not exist, refunds missing from the plan, and an optimiser that ignored store load (`docs/AI_JUDGMENT.md` #17–20).

Checks: 93 tests, 24/24 pipeline steps, 46/46 copilot questions, 16/16 pages, fresh clone 62 passed and 31 skipped.

# 25 Dec 2026

The original competition build (23 Dec 2026) was extended on 25 Dec 2026 without replacing any working feature. All 11 original dashboard pages, the 12 answers, the SQL/pandas reconciliation and the original tests are still there and still pass.

## Features added

| Area | Added | Where |
|---|---|---|
| BI engine | Profitability intelligence: break-even per store, marginal CM of one more order, fixed-cost share, rider-cost sensitivity, CM decomposition, discount and refund leakage, city × hour and store × hour CM, customer value concentration | `src/economics/intelligence.py` |
| Experiment | Integrity checks (duplicates, assignment day, fee as assigned), HTE by city, tenure and customer type with Cochran's Q and Holm across dimensions, conversion vs frequency decomposition, contamination sensitivity, evidence ledger (causal / descriptive / not supported) | `src/experiments/advanced.py`, `docs/EXPERIMENT_METHODOLOGY.md` |
| Forecast | 7-day moving average and Holt-Winters models (8 in total), bias metric, empirical interval coverage, hourly top-down forecast with its own backtest | `src/forecasting/forecast.py` |
| What-if | Packaging, discount and customer-retention levers; break-even and orders per store-night outputs; conservative/base/optimistic presets; recommended-plan scenario H | `src/bonus/whatif.py` |
| Decisions | Recommendation engine: Expand / Optimize / Maintain / Restrict per city, with confidence, store count, retention break-even, evidence and assumptions | `src/decision/recommendations.py` |
| Customers | Rule-based segments defined on weeks 1–14 and validated on weeks 15–16, segment stability, night cohort retention, k-means check (silhouette 0.35, so rules are used instead of clusters), Poisson goodness-of-fit for the repeat rate | `src/bonus/customers.py` |
| Validation | 24-check data validation framework that stops the pipeline on failure; per-step time and memory profile | `src/validation/checks.py`, `reports/data_quality/validation_report.md`, `reports/pipeline_profile.json` |
| Metrics | Metric catalogue with definition, formula, grain, DAX and source for every KPI | `src/metrics/definitions.py`, `docs/METRICS.md` |
| Dashboard | 4 new pages: CFO Control Tower, Profitability Intelligence, Customer Intelligence, Metric Definitions (15 in total) | `dashboard/app.py` |
| AI copilot | Policy layer (refuse / clarify / answer), schema-checked guard, 7 new CFO intents, provenance on every answer, 41-question evaluation suite run on every build | `ai_assistant/policy.py`, `guard.py`, `offline.py`, `eval_suite.py` |
| Power BI | Star schema export (17 tables), DAX measures, light and dark themes, data model and design spec, pandas emulation of the measures validated against SQL and Python (71/71), BI platform evaluation | `powerbi/`, `docs/BI_PLATFORM_EVALUATION.md` |
| Reliability | Exact dependency pins, dev requirements, `.python-version`, fresh-clone check, AppTest smoke script, screenshot script | `requirements*.txt`, `scripts/` |
| Docs | Architecture, data lineage, experiment methodology, dashboard guide, business recommendations with the 30/60/90-day plan, red-team review, this changelog, readiness report | `docs/`, root |

## Features improved

- **Recommendation changed after review:** Mumbai moved from "keep 4 night stores" to "Optimize: 3 stores". The earlier advice rested on a misread paid-arm metric (`docs/RED_TEAM_REVIEW.md` #1). The plan's modelled 8-week night CM moved from +₹0.92 L to +₹1.70 L (base), now shown with its range (−₹2.08 L to +₹4.48 L).
- Executive Overview text is generated from the recommendation table instead of being hand-written.
- Experiment page: new HTE, decomposition and evidence, and integrity and contamination tabs.
- What-if page: extra levers, a second KPI row, the presets chart and table.
- Forecast page: hourly section.
- Ask page: 9 CFO suggestion buttons, answer status (answered / refused / clarify), a provenance expander, formatted SQL.
- Sidebar: data freshness, validation status, memo and report PDF downloads. Each page runs inside an error boundary, and filtered pages show empty states.
- Charts: categorical hour axes (the 04:00–05:59 gap is visible), blank cells instead of "NaN" in cohort heatmaps, whole-rupee labels for large values, legends that no longer overlap the bars.
- SQL guard: column whitelist, no comments, file paths or URLs, system-information functions blocked, LIMIT ≤ 1000 also on UNION, raw ids blocked in output.
- Offline copilot: removed a false claim (Mumbai positive at ₹25) and other hard-coded numbers; derived values are computed in SQL so they can be grounded.
- Final report and memo: updated plan, range, kill rule, day-CM caveat, copilot and dashboard sections; the memo still fits one page.
- `run_all.py`: 23 steps (was 13), including validation, the Power BI export and DAX check, the AI evaluation gate and a final refresh of the dashboard bundle.

## Tests and results (all executed on 25 Dec 2026)

| Check | Result |
|---|---|
| pytest | 82 passed (was 52) |
| `run_all.py` from scratch (processed data deleted) | 23/23 steps OK, 79 s, peak memory about 1.06 GB; tables reproduced byte for byte |
| Data validation | 24/24 |
| Power BI DAX emulation | 71/71 |
| AI evaluation | 41/41 questions, 20/20 attacks, 5/5 sandbox |
| Dashboard AppTest | 15/15 pages, plus all 9 copilot suggestions |
| Fresh clone | hygiene OK; 56 passed, 26 skipped; 15/15 pages; AI gate OK |
| Notebook | re-executed, 0 errors |

## Limitations

The [hosted dashboard](https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/) runs in offline copilot mode. The live model API remains untested. No PBIX file is included. Demand retention after consolidation is unobserved, fees above ₹25 are extrapolated, and day fixed costs are unknown.

## Deployment requirements

Python 3.11 and `requirements.txt` (exact pins). Streamlit Cloud main file: `dashboard/app.py`. No secrets are required; `ANTHROPIC_API_KEY` is optional (LLM mode). Steps: `docs/DEPLOYMENT.md`.

## Rubric mapping and next steps

Rubric: `docs/RUBRIC_MAPPING.md`. Next steps for Zippto: `docs/BUSINESS_RECOMMENDATIONS.md` → "WHAT WE WOULD DO NEXT AT ZIPPTO".
