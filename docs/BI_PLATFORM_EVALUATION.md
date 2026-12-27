# BI platform evaluation: Streamlit, Power BI, Tableau Public, Metabase, Superset

**Decision:** Streamlit stays the primary, submitted dashboard. Power BI is added as a second layer
for finance teams that live in Microsoft tools. Both read the same validated pipeline outputs.

## What the competition needs

1. A live link that opens **without login**.
2. It must show the validated answers, the experiment readout and the CFO view.
3. Reviewers must be able to reproduce it from a public repo.
4. No paid licences and no private data exposure.

## Comparison

| Criterion | Streamlit (Community Cloud) | Power BI | Tableau Public | Metabase | Apache Superset |
|---|---|---|---|---|---|
| Public link without login | **Yes** (public app) | Only via *Publish to web*, which needs a Power BI work account and tenant admin permission | **Yes** (all workbooks are public) | Public sharing links, but needs a hosted server | Needs a hosted server and guest-role setup |
| Cost for this project | Free | Desktop free; Service sharing needs Pro or a tenant | Free | Free (open source), hosting not free | Free (open source), hosting not free |
| Python analytics in the app (experiment tests, simulator, AI assistant) | **Native** | Python visuals are limited and not supported in Publish to web | No | No | No |
| What-if / scenario modelling | Full simulator (any lever) | What-if parameters (numeric ranges), fine for 4–6 levers | Parameters | Limited | Limited |
| AI "Ask the data" with guarded SQL | **Yes** (built) | Copilot needs Fabric capacity; Q&A visual is not SQL-transparent | No | No (basic NL query) | No |
| Version control / diffable | **Plain Python in git** | PBIX is binary (PBIP format helps) | Binary workbook | Config in database | Config in database |
| Reproducible from a fresh clone | **Yes** (tested) | Needs Desktop on Windows | Needs Desktop | Needs server | Needs server |
| Enterprise familiarity (CFO office) | Medium | **High** | Medium | Medium | Low |
| Governance: row-level security, certified datasets | Manual | **Strong** | Weak (public) | Medium | Medium |
| Available in this build environment | Yes | Desktop not installed | Not installed | Not installed | Not installed |

## Why both layers, and how they stay consistent

- **Streamlit** carries the competition requirements: a public link, Python statistics, the
  simulator and the AI assistant.
- **Power BI** is how a CFO's team would take the work in-house: a governed star schema, DAX
  measures, row-level security later. It is shipped as data, model, DAX, themes and a page
  specification, with **no PBIX**, because Desktop was not available to build and check one (see
  `powerbi/README.md`).
- **Single source of truth.** `run_all.py` produces `data/processed/*` and `reports/tables/*`. The
  Streamlit bundle (`dashboard/data/`) and the Power BI star schema (`powerbi/data/`) are both copied
  from these in the same run. Neither layer recalculates economics.
- **Consistency checks.** `powerbi/validate_measures.py` emulates every numeric DAX measure on the star schema
  and checks it against the SQL/pandas answers, an independent DuckDB query and the what-if
  simulator. It passed 76 of 76 checks, including a zero-order store-night test.

## Streamlit vs Power BI on the same numbers

| Number | Streamlit (Overview page / answers.json) | Power BI measure (emulated) |
|---|---|---|
| Night CM per order (since launch) | −21.52 | `[CM per Order]`, Night: −21.52 |
| Night contribution margin | −₹6,31,513.43 | `[Contribution Margin]`, Night: −₹6,31,513.43 |
| Night store cost | ₹20,60,800 | `[Night Store Cost]`: ₹20,60,800 |
| Hyderabad night CM per order | −52.14 | −52.14 |
| Night repeat rate | 85.72% | `[Repeat Rate]`: 85.72% |
| Experiment lift (ITT) | +14.85% | `[Experiment Lift %]`: +14.85% |
| Break-even orders per store-night | 47.22 | 47.22 |

Source: `powerbi/validation_report.md`. These are emulated DAX values. Re-check them on cards once
the PBIX is built.

## Not chosen

- **Tableau Public:** free and public, but every workbook is public, including the data. It has no
  Python statistics or AI layer, and the environment has no Tableau Desktop.
- **Metabase and Superset:** good self-hosted options for a company, but both need a running server
  to give a public link. That means hosting cost and operations work, with no gain over Streamlit for
  this brief.
