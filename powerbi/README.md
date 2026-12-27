# Power BI layer

An additional BI layer on the same validated data as the Streamlit dashboard. It does not
replace the dashboard: Streamlit is the intended dashboard for submission. Hosting is pending.

> **Status, stated plainly.** No `.pbix` file is included. Power BI Desktop (a free Windows app)
> is not installed in the environment this project was built in, so the report could not be built
> or screenshotted here. A PBIX that could not be opened and checked
> would be a fake deliverable. What *is* included and tested:
> - the star-schema export (the data itself has order rows, so it is made on your machine and not published);
> - the DAX;
> - the themes;
> - a page-by-page build specification;
> - a validation script showing the DAX logic reproduces the SQL and Python numbers (76 of 76 checks pass).
>
> Building the PBIX from these files takes about 1–2 hours in Power BI Desktop.

## Contents

| File | What it is |
|---|---|
| `export_data.py` | Writes the star schema to `data/*.parquet` (about 13 MB, git-ignored). `--csv` also writes `data/csv/`. Needs the competition dataset. Runs inside `run_all.py`. |
| `data/` (not in the repository) | 7 fact tables, 6 dimensions, 4 lookups. See `data_model.md`. |
| `data_model.md` | Tables, grains, keys, relationships (all single-direction), the store-night cost rule, timezone. |
| `measures.dax` | All measures, paste-ready. |
| `dax_measures.md` | What each measure means, its denominator and its expected value; field parameter; calculation group. |
| `validate_measures.py` | Emulates each numeric DAX measure in pandas and checks it against SQL, Python and the what-if simulator; includes a synthetic zero-order store-night test. |
| `validation_report.md`, `validation_results.json` | Output of the script above. |
| `theme.json`, `theme_dark.json` | Report themes (validated colour-blind-safe palette, light and dark). |
| `dashboard_design.md` | Six-page build specification: visuals, drill-through, tooltips, bookmarks, what-if parameters. |

## Build the PBIX (Power BI Desktop, Windows)

1. `python run_all.py`, or `python -m powerbi.export_data --csv` if the pipeline outputs already exist.
2. Power BI Desktop → Get data → Folder → `powerbi/data` → combine, or load each Parquet file.
   Load all 17 tables.
3. Model view: create the relationships in `data_model.md`, all *single* direction. Mark
   `DimDate` as the date table (column `date`). Hide key columns.
4. Create a table `_Measures` (Enter data), then paste the measures from `measures.dax` one by one.
   Tabular Editor can paste them in bulk.
5. Modeling → New parameter → Numeric range for Night Fee, Share Free, Night Stores and
   Demand Retention (ranges in `measures.dax`). Create the field parameter and, with Tabular
   Editor, the calculation group (`dax_measures.md`).
6. View → Themes → Browse → `theme.json`.
7. Build the pages in `dashboard_design.md`.
8. **Check these ten numbers** on cards. All must match:

   | Card (filter) | Expected |
   |---|---|
   | Delivered Orders (all 16 weeks) | 316,981 |
   | Night Order Share (since launch) | 16.89% |
   | CM per Order, night / day (since launch) | −21.52 / 97.17 |
   | Contribution Margin, night (since launch) | −6,31,513.43 |
   | Night Store Cost (since launch) | 20,60,800 |
   | CM per Order, Hyderabad night | −52.14 |
   | Repeat Rate, night | 85.72% |
   | Refund Rate, night | 2.72% |
   | Experiment Lift % | 14.85% |
   | Break-even Orders per Store-Night | 47.22 |

9. Save as `powerbi/Zippto_Night_Owl.pbix` .
   Do not publish it: it contains one row per order.

## Same source as Streamlit

```
raw CSVs ─► src/cleaning ─► data/processed/*.parquet ─► src/economics, experiments, ... ─► reports/tables/*
                                    │                                                         │
                                    ├──► dashboard/data (Streamlit bundle) ◄──────────────────┤
                                    └──► powerbi/export_data.py ─► powerbi/data (star schema) ◄┘
```

Both layers read the outputs of one pipeline run, and neither recalculates economics. On every
pipeline run, `validate_measures.py` checks that the Power BI logic gives the same answers as
`reports/tables/answers.json`, which is already reconciled between SQL and pandas. See
`docs/BI_PLATFORM_EVALUATION.md` for why Streamlit stays the primary dashboard.
