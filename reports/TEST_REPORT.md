# Test report

The public checkout passed **146 of 146 applicable checks** under pytest. Another 74 cases require private inputs or local exports and skipped as expected. The full suite passed **220 of 220** when those inputs were available locally. The two runs use the same analysis and dashboard code.

Windows · Python 3.11.9 · PyArrow 22.0.0 · Offline copilot. The virtual environments were installed separately for runtime and QA. The public checkout needs no competition rows. See the [release audit](../docs/PUBLIC_RELEASE_AUDIT.md).

| Test file | Tests | Area |
|---|---:|---|
| `test_cleaning.py` | 11 | duplicates, UTC→IST, midnight and launch boundaries, refunds, raw immutability, row accounting |
| `test_economics.py` | 5 | CM formula, store-night allocation, zero-order nights, reconciliation |
| `test_questions_reconciliation.py` | 4 | SQL vs pandas on all 27 checks |
| `test_experiment.py` | 3 | denominator, Welch vs scipy, Holm |
| `test_forecast.py` | 2 | leakage, backtest horizon |
| `test_whatif.py` | 2 | simulator reproduces the observed P&L; closing everything costs ₹0 |
| `test_dashboard_reconciliation.py` | 3 | dashboard KPIs = validated answers; all 38 tables add up; 154 filter combinations and 58 customer counts equal a recount of the order rows |
| `test_ai_assistant.py` | 23 | SQL guard, sandbox, offline answers, mocked LLM, grounding |
| `test_ai_eval.py` | 14 | evaluation suite size and categories, 32 attacks, sandbox, LIMIT capping, provenance, FORECAST / HYPOTHETICAL labels |
| `test_upgrade.py` | 16 | break-even reconciliation, recommendations, presets = recommendations, new levers, retention break-even, HTE and Holm, evidence ledger, integrity, hold-out segments, forecast leakage, quality and hourly coherence, validation framework catches corruption, Power BI measures |
| `test_risk.py` | 11 | risk engine = simulator, lift-independence, refund ordering, retention thresholds, load limit, intervals, stopping rules, reproducibility |
| `test_evidence.py` | 26 | each new statistical method finds a planted effect and stays quiet without one: routing, shuffles, churn against chance, AUC, forecast comparison; accounting table adds up; the simulator survives extreme settings, and a city without stores earns and costs nothing |
| `test_monitor.py` | 5 | control limits, false alarms, trip-wires |
| `test_semantic.py` | 64 | the copilot's parser against an independent pandas recount of every metric, breakdown and filter; follow-ups; refusals; SQL guard; mocked model answers |
| `test_privacy.py` | 6 | no table with order or customer rows, no small groups, no key or local path in published files |
| `test_consistency.py` | 14 | report, memo, slides, README and dashboard state the same loss, plan, range, accounting cases and 90% assumption |
| `test_claims.py` | 11 | every figure in documents, slides and page text has a source; share of wrong figures noticed; slides have notes, native charts and alt text |

## Coverage of the required QA areas

| Required check | Test(s) | What is asserted |
|---|---|---|
| Duplicate handling | `test_cleaning::test_duplicates` | 3,702 removed (3,579 orders + 123 refunds); order_id unique after cleaning; equals raw rows − distinct ids |
| Timestamp conversion | `test_utc_converted_to_ist_with_date_rollover`, `test_utc_row_count` | `Z` → +5:30 with date rollover; 102,224 UTC rows = exactly the legacy_pos rows |
| Midnight boundary | `test_midnight_window_boundaries` | 00:00:00 and 03:59:59 are night; 04:00:00 and 23:59:59 are day; the same holds for UTC inputs either side (18:29:59Z / 18:30:00Z / 22:29:59Z / 22:30:00Z); the cleaned flag equals hour < 4 |
| Launch boundary | `test_launch_boundary` | since-launch flag equals IST ≥ 2026-09-28 00:00; no night order before launch |
| Refunds | `test_refunds_linked_and_attributed_to_parent`, `test_refund_rate_uses_parent_classification` | every refund has a delivered parent; refund ≤ parent GMV; refund rows are parent + 6h; Q9 uses the parent's period |
| Discounts | `test_discount_not_double_counted_and_refund_excluded`, `test_order_formula_by_hand` | net revenue = 0.22 × (GMV − discount) + fee on every row; a hand-computed discounted night order matches |
| Store-night allocation | `test_store_cost_reconciles_exactly`, `test_zero_order_store_nights_are_charged` | 896 store-nights; allocated + unabsorbed = ₹20,60,800 exactly; every store-night's orders sum to ₹2,300; a toy store with zero orders is still charged 56 × ₹2,300 |
| Contribution margin | `test_order_formula_by_hand`, `test_q6_matches_economics` | CM formula by hand; Q6 equals the economics engine |
| Repeat rate | `test_repeat_rate_definition` | customers with ≥ 2 delivered night orders since launch / night customers |
| Experiment denominator | `test_experiment_denominator_includes_zero_order_users`, `test_readout_consistent_with_q12` | 42,000 assigned users (21,098 free); readout lift = Q12; SRM p > 0.01; lift inside bootstrap CI |
| Statistics | `test_compare_means_matches_scipy_welch`, `test_holm_monotone` | our Welch p equals scipy's; Holm-adjusted ≥ raw and ≤ 1 |
| Forecast leakage | `test_forecast::test_no_future_leakage`, `test_backtest_horizon` | corrupting all values after day 30 leaves the day-28-origin forecasts unchanged, for all 8 models |
| Dashboard reconciliation | `test_dashboard_matches_answers`, `test_every_table_adds_up_to_the_same_totals`, `test_filters_equal_a_recount_of_the_order_rows` | dashboard KPIs (orders, night share, repeat, CM, AOV, on-time, refund rate, per-city CM and net GMV) equal the validated answers; every single filter and every pair equals a recount of the rows |
| SQL vs Python | `test_sql_and_pandas_agree_on_every_answer` | all 27 checks match (SQL path starts from the raw table) |
| Raw data immutability | `test_raw_files_unchanged`, `test_published_cost_assumptions_equal_the_cost_sheet` | SHA-256 manifest matches; the published cost parameters equal those in the cost sheet |
| Row accounting | `test_every_raw_row_accounted_for` | clean + refunds + excluded = 340,249, with no id appearing twice |
| AI SQL guard | `test_guard_blocks` ×17, `test_guard_allows_and_limits`, `test_all_sql_attacks_blocked` (32 attacks), `test_union_gets_limit`, `test_large_limit_is_capped` | DROP/DELETE/UPDATE/INSERT/COPY/ATTACH/PRAGMA/SET/INSTALL, read_csv/read_parquet/file paths, getenv, information_schema, unknown tables and multi-statement inputs are all blocked; valid SELECTs pass with LIMIT 1000 |
| AI sandbox | `test_sandbox_blocks_files_even_without_guard` | the DuckDB engine itself refuses file reads and settings changes |
| AI answers | `test_offline_answers_match_validated_numbers`, `test_llm_path_with_mock`, `test_llm_malicious_sql_refused`, `test_grounding_check_flags_invented_numbers` | offline answers equal Q7/Q8/Q12; what-if answers are labelled HYPOTHETICAL; off-topic questions are refused rather than answered; mocked LLM SQL runs; malicious LLM SQL is refused; invented numbers are flagged |
| What-if | `test_baseline_reproduces_observed`, `test_closing_everything_costs_nothing`, `test_presets_follow_recommendation_engine`, `test_retention_break_even_gives_zero_cm` | default scenario = 29,343 orders and −₹6,31,513; presets use the recommended store counts; at Hyderabad's break-even retention, 2-store CM = 0 (within ₹1) |
| Validation framework | `test_validation_framework_catches_corruption` | the checks pass on clean data and fail on corrupted copies (a duplicated order_id; a night order flagged as day) |
| Power BI | `test_powerbi_measures_match_sql_and_python` | 76 emulated DAX checks pass against answers.json, DuckDB on the star schema, the simulator and a synthetic zero-order store-night |

## Validation evidence

The table combines saved pipeline results with release checks. Document rendering and notebook execution refer to the original build. The release review inspected the saved outputs.

| Check | Result |
|---|---|
| SQL against Python on the 12 answers (`src/metrics/answers.py`) | 27/27 match |
| New evidence recounted in SQL from the raw file (`src/validation/evidence_sql.py`) | 32/32 match |
| Data validation framework (`src/validation/checks.py`) | 25/25 pass |
| Figures in documents, slides and page text (`src/validation/claims.py`) | more than 900 checked, 0 without a source |
| Power BI DAX emulation (`powerbi/validate_measures.py`) | 76/76 PASS |
| Copilot evaluation (`ai_assistant/eval_suite.py`, offline) | 95/95 questions; 32/32 attacks blocked; 5/5 sandbox checks blocked |
| Every dashboard page and copilot suggestion (`scripts/smoke_dashboard.py --ask`) | 19 of 19 pages, 0 problems |
| Fresh clone (`scripts/verify_fresh_clone.py`) | all checks pass |
| Synthetic demo (`scripts/run_demo.py`) | finds exactly the planted problems; SQL = Python on 27 of 27 |
| Release audit of every commit (`scripts/release_audit.py`) | See the [audit procedure](../docs/PUBLIC_RELEASE_AUDIT.md) |
| Notebook `notebooks/01_end_to_end_analysis.ipynb` | re-executed, 0 cell errors |
| Screenshots of every page (`scripts/capture_screenshots.py`) | reviewed by eye |
| PDF report and memo | 27 PDF pages and 1 page, reviewed by eye |
| Slides | 12 slides, opened and rendered in PowerPoint without a repair message, reviewed by eye |

## Public deployment

The [Streamlit dashboard](https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/) opened in an incognito window without signing in. All 19 pages loaded in anonymous session tests. The downloaded CFO memo and final report matched the repository PDFs byte for byte. The hosted copilot uses offline mode.

The [GitHub Actions workflow](https://github.com/sachinu25/zippto-night-owl/actions/workflows/ci.yml) runs on Linux with Python 3.11. Each run records its test, dashboard, copilot and privacy checks.

## Not tested

- LLM mode of the copilot against the live Anthropic API: no key was used, to avoid paid calls. It is covered by mocked tests only.
- A Power BI `.pbix` file: none exists, because Power BI Desktop was not available. The DAX is validated by emulation, not in the Power BI engine.
