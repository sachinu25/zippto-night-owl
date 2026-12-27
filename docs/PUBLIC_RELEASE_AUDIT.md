# Public release audit

27 December 2026 · Public release · [Hosted dashboard](https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/)

## Scope

The public repository contains the analysis, documentation, aggregate results, dashboard, notebook and presentation. The organizers' source files remain private. No written permission to redistribute order rows was supplied.

| Excluded from the entire public history | What readers can use |
|---|---|
| Organizer archive, source data, question sheet, source README and download links | [Authorized rebuild instructions](../data/README.md), file sizes and SHA-256 checksums |
| Raw or cleaned transactions, refunds, assignments, rider and customer records, rankings, identifier keys and local databases | Group totals, customer counts and analytical results |
| Power BI exports, including pseudonymous order and customer tables | Export code, DAX, model specifications, themes and validation results |
| Personal author details, private addresses, credentials, machine paths, local logs, caches and generated demo files | Project attribution, empty credential template and reproducible checks |

The string `C_TEST_QA` marks internal test traffic. The SQL and Python cleaning rules use it to exclude test orders. It identifies no customer. Field names in code describe the input schema.

## History and files

This repository starts with a single import of the completed public project. The commit date records when the files were imported. The development history is archived separately. The [AI review notes](AI_JUDGMENT.md) document how assisted work was checked.

The scan walks all committed trees, including alternate paths for identical content. It checks paths, authors, messages, text, tables, notebooks, PDFs, slide XML, notes, embedded workbooks and image metadata. It flags unreadable files. Screenshots were reviewed visually. The local release check also compares against identifiers in the private orders, customers, experiment assignments and rider files.

## Results and limits

- All 106 pre-existing CSV and JSON result files in `reports/tables/` matched the working project byte for byte before Git line-ending normalization. The console summary matches after line-ending normalization. The additional demand sensitivity table contains hypothetical results.
- The 38 order groupings in `dashboard/data/order_totals.parquet` each cover the delivered population. The smallest group has 10 orders. Customer counts use a minimum group of 10. These thresholds apply to group sizes, not every outcome within a group.
- Exact overlapping aggregates can reveal smaller subtotals by subtraction. These checks do not establish formal anonymity or permission to redistribute source data.
- The dashboard, report, memo and slides use the competition analysis. The optional synthetic demonstration writes to the ignored `demo_output/` folder and labels its results.
- The dashboard opened without sign-in and both hosted PDFs matched the published files. Live paid API calls remain untested. See [test coverage and limitations](../reports/TEST_REPORT.md).

## Repeat the checks

Use Python 3.11, `requirements-dev.txt` and a full Git checkout.

```bash
git fsck --strict --full --no-reflogs --unreachable
git status --short --ignored
git ls-tree -r --name-only HEAD
python scripts/release_audit.py
python scripts/verify_fresh_clone.py
python -m src.validation.claims
```

With authorized access, pass `--raw PATH_TO_PRIVATE_RAW_DIRECTORY` to the release audit to check against real identifiers. Keep those inputs outside the public folder. The audit and clone scripts write local JSON results under `reports/`. They are ignored so the check can refer to the exact commit it tested. Recheck changed files before any subsequent release.
