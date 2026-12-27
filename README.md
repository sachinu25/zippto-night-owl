<h1 align="center">Zippto Night Owl</h1>
<p align="center"><strong>Should Zippto keep delivering after midnight?</strong><br>
Delivery economics and a randomised pricing experiment across four Indian cities<br>
Created by <a href="https://github.com/sachinu25"><strong>Sachin Upadhyay</strong></a><br>
<sub>India AI Open · Round 2 · Data Analyst (Gen AI)</sub></p>

<p align="center">
  <a href="https://github.com/sachinu25/zippto-night-owl/actions/workflows/ci.yml"><img src="https://github.com/sachinu25/zippto-night-owl/actions/workflows/ci.yml/badge.svg?branch=main" alt="GitHub Actions checks on main"></a>
  <img src="assets/readme/python.svg" alt="Python 3.11">
  <img src="assets/readme/duckdb.svg" alt="SQL in DuckDB">
  <a href="https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/"><img src="assets/readme/streamlit.svg" alt="Open the live Streamlit dashboard"></a>
</p>

<p align="center">
  <a href="https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/"><strong>Open live dashboard ↗</strong></a> ·
  <a href="reports/Zippto_Night_Owl_Final_Report.pdf"><strong>Final report</strong></a> ·
  <a href="reports/Zippto_Night_Owl_CFO_Memo.pdf">CFO memo</a> ·
  <a href="reports/Zippto_Night_Owl_Deck.pptx">Presentation</a> ·
  <a href="#run-the-dashboard">Run locally</a> ·
  <a href="docs/ANSWERS.md">SQL answers</a> ·
  <a href="notebooks/01_end_to_end_analysis.ipynb">Notebook</a>
</p>

<p align="center">
  <a href="#the-decision">Business case</a> ·
  <a href="#financial-impact-and-assumptions">Financial scenarios</a> ·
  <a href="#dashboard-tour">Dashboard tour</a> ·
  <a href="#architecture-and-technology">Architecture</a> ·
  <a href="#testing-and-validation">Validation</a>
</p>

[![Open the live CFO Control Tower to explore the observed loss, city plan and demand assumption](assets/readme/01_cfo_control_tower.png)](https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/)

## The decision

Zippto tested free night delivery to bring in more orders. The CFO needed to know whether the extra orders covered the fees waived and whether each city could support its overnight stores. This analysis follows eight weeks of operations from 28 September to 22 November 2026.

| Night contribution · observed | Per night order · observed | Order lift · experiment | Night contribution · modelled |
|:---:|:---:|:---:|:---:|
| **−₹6.32 lakh** | **−₹21.52** | **+14.85%** | **+₹1.70 lakh** |
| 8 weeks | After fixed store costs | Free delivery vs ₹25 | 8 weeks, base case |

**Recommendation** — Charge ₹25 for night delivery and keep 11 of 16 night stores open. Keep 4 in Bengaluru, 3 in Mumbai and 2 each in Hyderabad and Gurugram. Before closing any stores, move the delivery promise from 15 minutes to 20–25 minutes. Review each city weekly.

### Why nights lose money

| Metric | Day | Night |
|---|---:|---:|
| Average order value | ₹575.30 | ₹475.08 |
| Contribution per order | +₹97.17 | −₹21.52 |
| Delivered on time by day and night | 66.58% | 80.31% |
| Refund rate | 1.81% | 2.72% |

A night order contributes **₹48.71** before store costs. Each store costs **₹2,300** per night and needs **47 orders** to break even. The average is only **32.7**. Hyderabad and Gurugram account for **84%** of the loss. Day contribution is incremental because the cost sheet assigns no fixed costs to daytime operations.

[Explore the unit economics](docs/screenshots/06_hourly_unit_economics.png) · [Review the city recommendations](docs/BUSINESS_RECOMMENDATIONS.md) · [See all 12 answers and queries](docs/ANSWERS.md)

### The free delivery experiment

The randomised test included all 42,000 assigned customers, including those who placed no orders. Customers offered free delivery averaged **0.7467** night orders each, compared with **0.6501** in the ₹25 control group. The lift was **14.85%** (95% CI, 10.0% to 19.7%).

The lift fell from 32% in weeks 9–10 to 3.7% in weeks 15–16. Zippto gave up **₹193 in fees per extra order**. A paid order earns **₹62** before store costs. Free delivery would need a **66%** lift to pay for itself.

[Experiment design and robustness checks](docs/EXPERIMENT_METHODOLOGY.md) · [Sensitivity results](docs/screenshots/20_experiment_robustness.png)

## Financial impact and assumptions

> [!IMPORTANT]
> **The plan assumes 90% of night demand follows the remaining stores.** No night store has ever closed in the study period. The next night order comes from the same store 25.1% of the time, close to 25.0% by chance. That tells us customers already switch stores. It cannot tell us how many would accept permanently slower delivery.

| Demand that follows | 60% | 70% | 80% | **90% assumed** | 100% |
|---|--:|--:|--:|--:|--:|
| 8-week plan | −₹1.59 lakh | −₹0.49 lakh | +₹0.61 lakh | **+₹1.70 lakh** | +₹2.80 lakh |

The plan breaks even at **74%** overall. To beat closing nights entirely, Mumbai needs 76%, Hyderabad 85% and Gurugram 89%. The separate conservative and optimistic scenarios vary demand and rider costs as well, giving a range of **−₹2.08 lakh to +₹4.48 lakh**.

**Accounting can reverse the decision.** The official calculation leaves refunds out and assigns Zippto 22% of promotional discounts. Writing refunds off in full gives **−₹1.60 lakh**. Funding discounts in full gives **−₹0.45 lakh**. Each sensitivity changes one accounting rule at a time.

| Report · Why nights lose money | Report · Options and recommendation |
|:---:|:---:|
| [![Report page 6 with cost breakdowns by shift and hour](assets/readme/report-page-6.png)](reports/Zippto_Night_Owl_Final_Report.pdf) | [![Report page 14 comparing store and fee scenarios](assets/readme/report-page-14.png)](reports/Zippto_Night_Owl_Final_Report.pdf) |

[Read the full report](reports/Zippto_Night_Owl_Final_Report.pdf) · [Read the one-page memo](docs/CFO_MEMO.md) · [Download the slides](reports/Zippto_Night_Owl_Deck.pptx) · [Presentation notes](docs/PRESENTATION.md)

## Dashboard tour

Open the [live dashboard](https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/) without signing in. Start in [CFO Control Tower](docs/screenshots/01_cfo_control_tower.png) for the recommendation. Select **Executive Overview** in the sidebar to filter by city, week, hour band or experiment group. Use the simulator to see how much demand must follow the remaining stores.

| Experiment Analysis | What-if Simulator |
|:---|:---|
| [![Experiment estimates and confidence intervals](assets/readme/10_experiment.png)](docs/screenshots/10_experiment.png) | [![Simulator controls for fees, stores and demand](assets/readme/11_whatif.png)](docs/screenshots/11_whatif.png) |
| Inspect lift, uncertainty and the decline over time. | Change fees, store counts and the share of demand retained. |
| **Decision Risk & Pilots** | **Ask the Data** |
| [![City options and break-even thresholds](assets/readme/16_decision_risk.png)](docs/screenshots/16_decision_risk.png) | [![Offline copilot explaining why night orders lose money](assets/readme/15_ask_the_data.png)](docs/screenshots/15_ask_the_data.png) |
| Compare city options under different refund treatments. | Trace an answer back to its query and result table. |

[Guide to all 19 pages](docs/DASHBOARD.md) · [Executive Overview preview](docs/screenshots/02_executive_overview.png) · [Full screenshot gallery](docs/screenshots/)

### GenAI copilot

**Ask the Data** works offline with a rule-based parser and vetted queries. In optional model mode, the assistant proposes a read-only SQL query. A guard checks it before execution in a DuckDB sandbox. The assistant checks numerical claims against the returned table and can withhold an unsupported explanation. The live model API was mocked during testing.

[Copilot evaluation](reports/ai_eval_report.md) · [How AI-assisted work was checked](docs/AI_JUDGMENT.md) · [Red-team review](docs/RED_TEAM_REVIEW.md)

## Architecture and technology

```mermaid
flowchart TD
    A["Authorised competition data · private"] --> B["Python · cleaning and unit economics"]
    A --> C["DuckDB · independent SQL answers"]
    B --> D["Reconciliation"]
    C --> D
    B --> E["Experiments, forecasts and city scenarios"]
    D --> F["Validated aggregate tables · public"]
    E --> F
    F --> G["Streamlit and Plotly"]
    F --> H["Read-only SQL copilot"]
    F --> I["Report, CFO memo and slides"]
```

| Layer | Tools and implementation |
|---|---|
| Data preparation | Python, pandas, PyArrow, [DuckDB SQL](sql/) |
| Statistical analysis | NumPy, SciPy, statsmodels, [experiment code](src/experiments/) |
| Decision support | [Streamlit](dashboard/app.py), Plotly, [Power BI schema and DAX](powerbi/README.md) |
| Query validation | SQLGlot, DuckDB, [copilot](ai_assistant/) |
| Reporting and checks | Matplotlib, ReportLab, python-pptx, pytest, GitHub Actions |

[Architecture](docs/ARCHITECTURE.md) · [Data lineage](docs/DATA_LINEAGE.md) · [Data quality](docs/DATA_AUDIT.md)

<details>
<summary><strong>Repository structure</strong></summary>

```text
zippto-night-owl/
├── .github/workflows/    Automated checks
├── .streamlit/           Dashboard configuration
├── ai_assistant/         Copilot, SQL guard and evaluation
├── assets/readme/        Dashboard previews, report pages and badges
├── dashboard/            Streamlit app and aggregate inputs
├── data/                 Data access and rebuild guidance
├── docs/                 Methods, decisions and screenshots
├── notebooks/            End-to-end analysis
├── powerbi/              Data model and measures
├── reports/              Report, memo, deck and validation evidence
├── scripts/              Demo, smoke tests and release checks
├── sql/                  Independent analysis queries
├── src/                  Python pipeline and report builders
├── tests/                Regression and consistency checks
├── requirements.txt      Pinned runtime dependencies
└── run_all.py            Authorised full rebuild
```

</details>

## Run the dashboard

Use `Python 3.11`. The public dashboard reads aggregate results and needs no competition download or API key.

```bash
git clone https://github.com/sachinu25/zippto-night-owl.git
cd zippto-night-owl
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in Windows PowerShell. Then run these commands from the repository root.

```bash
python -m pip install -r requirements.txt
python -m streamlit run dashboard/app.py --server.address localhost
```

Open the local URL printed by Streamlit. See [deployment and optional model configuration](docs/DEPLOYMENT.md) for hosting instructions.

## Testing and validation

| Check | Result | Evidence |
|---|---|---|
| SQL and Python reconciliation | All 27 checks agree across 12 answers | [Answer guide](docs/ANSWERS.md) |
| Dashboard smoke test | 19 of 19 pages loaded | [Smoke test](scripts/smoke_dashboard.py) |
| Offline copilot | 95 of 95 questions passed | [Evaluation](reports/ai_eval_report.md) |
| Query protections | 32 of 32 attacks and 5 of 5 sandbox checks blocked | [Guard tests](reports/ai_eval_report.md) |
| Public workflow | Tests, synthetic rebuild, dashboard and history scan | [Latest runs](https://github.com/sachinu25/zippto-night-owl/actions/workflows/ci.yml) |

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
python scripts/smoke_dashboard.py --ask
python scripts/release_audit.py
python scripts/run_demo.py
```

Tests requiring private inputs skip in public clones. The demo generates **synthetic data** in an ignored folder. All business findings above and in the dashboard, report, memo and slides come from the competition analysis.

**Data boundary** — The repository excludes raw and cleaned order rows, customer lists and rider records. Published order groups contain at least 10 orders. Subtracting overlapping totals can reveal smaller groups. Follow the [authorised rebuild instructions](data/README.md) only in a separate private checkout.

[Test report](reports/TEST_REPORT.md) · [Release audit](docs/PUBLIC_RELEASE_AUDIT.md) · [Competition evidence](docs/RUBRIC_MAPPING.md)

## Limitations and future work

The study covers eight weeks. The experiment tested only ₹0 and ₹25 fees, so higher prices require extrapolation. Delivery projections use a rule of thumb because travel distances are unavailable.

A phased pilot could measure demand migration and delivery times before wider changes. Compare each city with its threshold weekly, and confirm refund and discount treatment with Finance before using the modelled margin for budgeting.

---

## Project creator

**[Sachin Upadhyay](https://github.com/sachinu25)**

**Project:** Zippto Night Owl<br>
**Focus:** Data Analytics | SQL | Python | Experimentation | GenAI | Business Intelligence
