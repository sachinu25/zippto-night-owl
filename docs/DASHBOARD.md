# Dashboard guide

Streamlit + Plotly, `dashboard/app.py`. Run locally with `streamlit run dashboard/app.py`. Deployment: [DEPLOYMENT.md](DEPLOYMENT.md). Screenshots of every page: `docs/screenshots/`.

## Pages

19 pages in 4 groups. The first page has a six-step tour that follows the argument from the loss to the plan.

| Group | Page | Question it answers | Sidebar filters |
|---|---|---|---|
| **Decide** | CFO Control Tower | What is the decision, per city, and how sure are we? | no |
| | What-if Simulator | What happens to the night margin if fee, demand, rider cost, refunds, store count or loyalty change? Compares conservative, base and optimistic, and says which assumption breaks the plan first | no (hypothetical) |
| | Decision Risk & Pilots | What would overturn the plan? Refund and discount accounting, retention, cost of waiting, stopping rules | no (hypothetical) |
| | Risk Monitor | Is anything out of control this week, and when do we stop? Control charts and trip-wires per city | no |
| | Executive Overview | Headline P&L, night against day, weekly trend | yes |
| **Economics** | Night vs Day | Where do night economics differ? | yes |
| | City Profitability | Which cities and stores lose money? | yes |
| | Margin Drivers | Which orders lose money, does NIGHT15 pay, what does each accounting answer mean per city? | no |
| | Profitability Intelligence | City × hour and store × hour margins, cost structure, leakage, customer value | no |
| | Hourly Unit Economics | Margin and cost stack by hour | yes |
| **Customers & demand** | Experiment Analysis | What did free delivery cause, and could the result be wrong? | no |
| | Demand & Capacity | Will demand follow a closed store, can the stores carry it, what happens to the promise? | no |
| | Demand Forecast | Night orders for the next 28 nights, tested against simple rules | no |
| | Customer Intelligence | Segments tested on later weeks, cohorts, churn against pure chance | no |
| | Customer Behaviour & Retention | Night cohorts, repeat rate, frequency | yes |
| | Delivery Performance | On-time share and minutes by hour and city | yes |
| **Data & AI** | Ask the Data (AI) | Any question on the data, answered with checked SQL | no |
| | Data Quality | What was cleaned, and do SQL and Python agree? | no |
| | Metric Definitions | Definition, formula, grain and source of every KPI | no |

Pages marked "no" read validated pipeline outputs and say so under their title. When filters remove all rows, filtered pages show an empty-state message instead of a broken chart.

## Filters (sidebar)

Since-launch toggle, city, date range, week, hour band, night/day, experiment group, store (narrowed by city), customer tenure cohort. The filters are collapsed on pages that do not use them, and keep their values. The data is group totals of at least 10 orders, so a combination that would show smaller groups (for example store with hour and week) gives a short explanation instead of a chart, and customer counts show "not published" for combinations that were not counted. Deep links: `?page=<page name prefix>`, e.g. `?page=experiment`; the address bar updates as you move, so any page can be shared.

## Labelling and conventions

- Figures carry a tag: **OBSERVED**, **CAUSAL**, **FORECAST**, **HYPOTHETICAL** or **JUDGEMENT**. The simulator carries a HYPOTHETICAL banner and shows observed values beside each output.
- Amounts in INR; ₹1 L = 1,00,000; ₹1 Cr = 1,00,00,000. Night = 00:00–03:59 IST. There are no orders between 04:00 and 05:59.
- Colour: blue = positive / primary, red = negative, grey = observed baseline; city colours are fixed per city and never re-assigned by rank.

## Downloads

Every table has a CSV download button. The sidebar has the CFO memo PDF and the final report PDF. The Control Tower exports the city recommendations.

## Reliability

- Each page renders inside an error boundary: a failure shows an error message for that page and the rest of the app keeps working.
- The sidebar shows data freshness (data window and build time from `build_info.json`) and the validation result (25/25 checks).
- `python scripts/smoke_dashboard.py --ask` opens all 19 pages in Streamlit's AppTest, fails on any exception, and works through the copilot: every suggested question, a typed question, a follow-up and a refused request.
- Numbers typed into the page text are compared with the tables on every build (`src/validation/claims.py`).
- `python scripts/capture_screenshots.py <dir>` captures every page with headless Chrome, for visual review.

## Ask the Data

- 16 suggested questions in 4 groups, free typing, and follow-ups such as "and Hyderabad?" that keep the earlier filters.
- Each answer shows key figures, the SQL, the checks it passed, its limits and next questions.
- It works without an API key. Questions outside the data are refused or answered with a question back, never guessed.
