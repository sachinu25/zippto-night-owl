# Judge Q&A preparation

Every answer below is backed by a file in this repo; the file is named in brackets.

## The three walkthrough questions

### 1. "Walk us through one cleaning decision."
**UTC vs IST timestamps.**
- **What we saw:** `created_at` comes in two formats. 102,224 rows end in `Z` (ISO UTC); the rest are naive local time.
- **Evidence it's UTC:** the `Z` rows are exactly the `legacy_pos` rows (0 exceptions). The decisive test: after adding 5:30, the number of night orders *before* night delivery launched is exactly 0. Without the conversion there are 3,490, which is impossible.
- **Why it matters:** night is defined in IST. Unconverted, 17,710 orders switch between night and day, and night CM looks like −₹33.33 instead of −₹21.52.
- **Knock-on decision:** duplicates are detected *after* conversion. 2,569 of the 3,702 duplicates are the same order re-sent with a UTC timestamp or a different city spelling, so a `DISTINCT *` would keep them.
[docs/DATA_AUDIT.md, reports/tables/cleaning_impact.csv, src/cleaning/pipeline.py `parse_timestamps`]

### 2. "How did you compute margin?"
- **Per order:** CM = 0.22 × (GMV − discount) + delivery fee − rider cost for that IST hour (₹58 at 00–03, ₹42 at 04/05/22/23, ₹34 otherwise) − ₹7 packaging − store-cost share.
- **Store-cost share:** build a grid of every night-enabled store (16) × every night since launch (56) = 896 store-nights, each costing ₹2,300. Divide each store-night's cost equally across its delivered night orders. A store-night with zero orders still costs ₹2,300; it goes to an "unabsorbed" line that is included in all totals. (There were 0 such nights, but a test enforces the logic.)
- **Reconciliation:** allocated + unabsorbed = 16 × 56 × 2,300 = ₹20,60,800 exactly.
- **Night total:** variable CM ₹14,29,287 − ₹20,60,800 = −₹6,31,513 → −₹21.52 per order.
- **Refunds:** the official definition doesn't deduct them, so the headline doesn't. As a sensitivity check, reversing the margin on refunded orders gives −₹24.36, and a full write-off gives −₹34.44.
[src/economics/unit_economics.py, tests/test_economics.py]

### 3. "Could your experiment result be wrong?"
Things we checked:
1. **Randomisation:** 21,098 vs 20,902; SRM χ² p = 0.34. Balance on pre-launch orders, GMV, CM and city is fine. Pre-period activity and tenure differ statistically (p = 0.002 / 0.009), but the standardised differences are ≤ 0.031. Regression adjustment for them moves the lift from 14.85% to 14.92%.
2. **Denominator:** we divide by all 42,000 *assigned* users (LEFT JOIN, zeros included). Dividing by orderers would condition on a post-treatment outcome.
3. **Chance:** p ≈ 2×10⁻¹⁰. Bootstrap CI 10.2–19.7%; Poisson rate ratio 1.149; including cancelled orders, 15.2%.
4. **Arm labels:** the fee policy matches the arms on 100% of night orders (₹0 free, ₹25 control).
5. **Multiple testing:** Holm across 14 metrics. The primary survives; total orders, repeat and night revenue survive; conversion does not.

**What *is* fragile: duration.** The 14.85% is an 8-week average of a decaying effect: 32% in weeks 9–10, 3.7% in weeks 15–16, with the weekly CI including 0 by week 16. Promising "+15% forever" would be wrong; plan with about 4%. Longer-run effects (habit, churn, day orders) are not measurable in 8 weeks.
[src/experiments/analysis.py, reports/tables/experiment_summary.json]

## Technical questions

- **Why Welch, not a plain t-test?** The variances differ between arms (count data). Welch is robust to that and, with n ≈ 21,000 per arm, the CLT makes the mean comparison valid. A test checks it against scipy.
- **How do you get a CI on a relative lift?** Delta method on the ratio of means, checked against a 2,000-draw bootstrap (they agree to within 0.2 pp).
- **Why not CUPED for the primary metric?** Pre-period night orders are 0 for everyone (night didn't exist yet), so there is no pre-period covariate for night. CUPED is applied to total orders (θ = 0.64), and regression adjustment uses pre-period day behaviour.
- **What's the novelty test?** An OLS model of weekly night orders per user on treat × week, with user-clustered SEs. The slope is −0.0034 orders per week (p ≈ 5×10⁻¹⁴); the control trend is flat (p = 0.12). Separately, the early-vs-late lift difference is 28.2 pp (CI 21.1–36.1).
- **How do you prevent forecast leakage?** Rolling origins (days 28/35/42/49), and each model sees only data before its origin. A unit test corrupts all future values and asserts that the forecasts don't change. The model is chosen by backtest WAPE: SES at 3.04% vs the seasonal-naive baseline at 4.05%.
- **How is the SQL validated?** It is an independent implementation from the *raw* table (sql/01_clean_orders.sql: parse, dedupe with `row_number()`, refunds, store-night grid with `generate_series`). The build fails if any of the 27 checks differs from pandas.
- **How do you stop the AI assistant from doing damage?**
  - sqlglot parses the SQL: a single SELECT only, whitelisted tables, no file, settings or system functions, LIMIT added, 15-second timeout.
  - DuckDB runs in-memory with `enable_external_access=false` and the configuration locked, so `read_csv` fails even if the guard is bypassed.
  - The SQL is always shown, and numbers in the explanation are checked against the result table. LLM text that fails the check twice is withheld.
  - Every column is checked against the schema, so invented columns are rejected; customer and order ids cannot leave the query, not even through a cast, an alias, a CTE or a subquery.
  - A policy layer refuses injection, personal-data and unanswerable questions before any SQL, and asks for clarification on vague ones.
  - Offline mode when no key is set. Evaluation on every build: 95/95 questions, 32/32 hostile queries blocked, 5/5 sandbox escapes blocked. [reports/ai_eval_report.md]
- **Do the Power BI numbers match?** No PBIX exists (Power BI Desktop was not available). The star schema and every DAX measure are emulated in pandas and checked against the SQL answers, an independent DuckDB query, the simulator and a synthetic zero-order store-night: 76/76. [powerbi/validation_report.md]
- **Are the forecast intervals calibrated?** On the backtest, the total's 95% interval covered 94.3% of nights and the 80% interval 85.7%.
- **What about the dashboard numbers?** They are computed by the same metric engine (`src/metrics/core.py`), and a test asserts the dashboard KPIs equal the validated answers.

## Business questions

- **"Why not just raise the night fee?"** Each ₹1 of fee is worth about ₹1 of CM per order, but the store cost is ₹70 per order. Even everyone paying ₹25 leaves −₹3.6 lakh per 8 weeks. Utilisation (orders per store-night) is the lever; the fee alone isn't enough.
- **"Why not close nights entirely?"** That gives ₹0. The recommended plan gives +₹1.70 lakh per 8 weeks in the base case: Bengaluru alone earns +₹83,232 with everyone paying. But in the conservative case the plan loses ₹2.08 lakh, so closing would be better. That is why "close nights in that city" is the fallback after the 8-week review. (We do not use the paid arm's +₹10.58 / +₹4.31 per order for this. That arm's store cost is shared with the free arm's orders, so it overstates an all-pay world: Mumbai with 4 paid stores is −₹8,184 when simulated.)
- **"Does night bring customers who also order by day?"** We find no evidence. Free delivery's day-order effect is +0.95% (p = 0.28), and adopters vs matched non-adopters DiD is n.s.
- **"Is the 86% repeat rate proof of loyalty?"** No. Order counts fit a Poisson distribution (λ ≈ 3.1), and an 86% repeat rate is what that frequency produces. Segments built on weeks 9–14 have the same hold-out activity (about 53%).
- **"What's the risk in your recommendation?"** Bookkeeping first, behaviour second. The official margin does not deduct refunds and charges Zippto only 22% of each promo discount. A full write-off of refunds turns the plan to −₹1.60 lakh; paying discounts in full turns it to −₹0.45 lakh. On behaviour, the plan assumes 90% of demand follows and breaks even at 74%; to beat closing nights a city needs 76% (Mumbai), 85% (Hyderabad) or 89% (Gurugram). Range on the official margin: −₹2.08 lakh to +₹4.48 lakh. [Dashboard: Decision Risk & Pilots; src/decision/risk.py] [docs/BUSINESS_RECOMMENDATIONS.md]
- **"Why not pilot before closing stores?"** Because the pilot would test the wrong question. Staying at 4 stores is the worst option in Hyderabad and Gurugram: 2 stores win if only 15% or 11% of demand follows. Waiting costs about ₹28,500 a week in each. The open question is 2 stores or closing, and it is answered by running 2 stores.
- **"Can 8 weeks tell you whether 2 stores beats closing?"** In Mumbai (3 stores), yes. In Hyderabad and Gurugram, not if retention is near 90%: 8 weeks detects a gap of about 6 points, and the expected gaps are 4.7 and 1.1. A longer test barely helps, because the control-group baseline has its own error. The options are then worth nearly the same, so a wrong choice costs little. If retention is 10 points below the bar, the rule catches it almost every time.
- **"How sure are you that the plan makes money?"** At 90% retention the 95% sampling interval is +₹1.20 to +₹2.20 lakh. If you accept our prior on retention (70/90/100%), the chance is above 99% on the official margin, 97% if refunds reverse the goods margin, and below 1% if they are written off. The prior is judgement, and the page says so.
- **"Your own numbers show Bengaluru earning more on 2 stores. Why not?"** That needs 77 orders per store-night. The busiest city averages 45 and the busiest single night was 66. We do not recommend a load nobody has observed. Three stores (51 orders) is the next test.
- **"Why is Mumbai 'Optimize' if it is nearly break-even?"** With everyone paying ₹25 and 4 stores it still loses ₹8,184 per 8 weeks (modelled). With 3 stores it makes +₹69,914 if at least 76% of demand follows. The rules are in `src/decision/recommendations.py`.
- **"Does free delivery work better for some customers?"** New-to-ordering customers show a larger lift (Cochran's Q p = 0.027), but not after Holm across the three dimensions tested (p = 0.080). We treat it as exploratory and do not recommend targeting. [docs/EXPERIMENT_METHODOLOGY.md §5]
- **"What would change your mind?"** Evidence that night customers are more valuable over time (lifetime value or day spillover over more weeks), finance telling us refunds are written off in full, or the 8-week review showing that a city kept less demand than its bar.

## Hard cross-examination

- **"Your night CM includes a store cost; isn't that partly fixed anyway?"** The cost sheet defines it as a night-specific cost per store-night, which we follow. If part of it were sunk, nights would look better. We report variable CM (₹48.71 per order, positive) separately so the CFO can see both views.
- **"Hours 04:00–05:59 have no orders. Is that a data gap?"** The data has no orders at 04:00–05:59 in any of the 16 weeks, before or after launch, so it reads as a closed window between night and day service, not a gap. We report it rather than assume more.
- **"How did you handle refunds of orders placed before launch?"** Refunds are attributed to the parent order's timestamp, so a refund on 28 Sep of a 27 Sep order stays pre-launch.
- **"Why keep GMV outliers?"** The tail is smooth up to ₹4,088, which is plausible for grocery baskets. Excluding them changes night CM from −₹21.52 to −₹22.04: no conclusion changes.
- **"The pre-period imbalance is significant. Isn't the randomisation broken?"** With 21,000 per arm, tiny differences become 'significant'. The standardised differences are ≤ 0.031, and adjusting for them changes nothing.
- **"Where did AI get it wrong?"** 28 real cases are in docs/AI_JUDGMENT.md. Three good examples: "pilot first" advice that our own risk engine showed was the expensive option; a double-rounded Q12 answer (14.86% vs the true 14.85%), caught by the SQL-vs-Python reconciliation; and a recommendation to keep Mumbai's 4 stores, based on the paid arm's CM per order, which the city-by-city simulation overturned (−₹8,184).
- **"Isn't day CM of ₹97 unfair to nights?"** Yes, partly: the cost sheet gives day operations no fixed cost, so day CM is incremental. The night decision does not depend on the comparison: nights lose money on their own costs.

## Harder questions a sceptical judge may ask

**On the demand assumption**
- **"You assume 90% of demand follows. Where does 90% come from?"** It is a judgement, and it is labelled so. What we can show: (1) the next night order comes from the same store 25.1% of the time against 25.0% if stores were picked at random; (2) customers whose earlier orders all came from stores that are shut at night order as much at night as the others (106%, 95% interval 98% to 113%, p = 0.13); (3) slower deliveries were not followed by fewer orders (−0.05% per minute, −0.58% to +0.47%). None of this is a closed store. That is why there are weekly trip-wires. [src/decision/portability.py, Demand & Capacity page]
- **"Then your evidence has a hole: those customers were never cut off."** Yes. They were served by other stores from the first night, so we learn that people do not care *which* store serves them, not how they react when service gets slower for good. The speed result covers 4 to 26 minutes, and the plan stays inside that range.
- **"Won't fewer stores wreck delivery times?"** The 15-minute promise, yes: 28–50% of orders with two stores instead of 80%. A 25-minute promise would hold for 92–99%. These figures use a rule of thumb (travel grows with one over the square root of the number of stores) because the data has no distances. Change the promise first.
- **"Can two stores handle the load?"** If all demand follows, the busiest store-hour reaches 31 orders on a busy night (Mumbai, three stores). One store has already handled 36.

**On the statistics**
- **"You looked at the experiment every week. Isn't that peeking?"** We checked. Allowing for eight looks raises the limit from 1.96 to 2.32 standard errors, and the total is far beyond it. The robust check needs no model at all: in 200,000 random re-shuffles of the groups, none gave a gap as large. [src/experiments/robustness.py]
- **"How many ways did you try before you got significance?"** The primary metric was fixed by the brief. We then ran 17 specifications and publish all of them: 15 exclude zero. The two that do not are "ordered at night at all" and "last two weeks only", and both support our reading: no new customers, and a fading effect.
- **"Is the lift 14.85% or 3.7%?"** Both are right for different questions. 14.85% is what happened over 8 weeks. For planning we use the last two weeks, 3.7%. A fitted curve levels off near 2%, and nothing above 7.8% is compatible with the data.
- **"Your churn model has an AUC of 0.72. Why not use it?"** Because order count alone scores the same 0.72. A twelve-variable model that adds nothing is a cost, not an insight. And 21.8 of the 22.1% who went silent would have done so by chance.
- **"Does your forecast beat a simple average?"** No, and we say so. It beats "same night last week" clearly (1.2 points lower error) and a 14-night average not reliably (0.3 points, interval −0.1 to 0.8). Demand is flat.

**On the money**
- **"Who pays for the promo discounts?"** The cost sheet's formula charges Zippto 22% of each discount through the goods margin. If brands do not fund the rest, the plan makes −₹0.45 lakh. It breaks even when Zippto bears 84%. In that world Gurugram and Hyderabad should close and Bengaluru and Mumbai about break even. [reports/tables/decision_accounting_city.csv]
- **"Why not a minimum order value instead of a fee?"** While delivery is free, a ₹300 minimum would gain ₹48,117. Once customers pay ₹25 it loses ₹31,735, because small paid orders already earn money. The fee makes the minimum unnecessary.
- **"Is NIGHT15 worth it?"** Not shown. It gave away ₹3.18 lakh, baskets with it are no larger, and it pays only if more than 26% of its orders are extra. It was not randomised, so the honest answer is a test.
- **"Would closing at 2 or 3 a.m. help?"** No. Every night hour earns ₹48–49 per order before store cost, so an hour closed is margin lost unless the store's nightly cost falls with it.

**On the AI**
- **"What happens if I ask something the data cannot answer?"** Try "refund rate for perishables in Mumbai". It names the word it cannot use and asks back. An earlier version ignored such words and answered a different question; that is one of the errors in docs/AI_JUDGMENT.md.
- **"How do you know the copilot's SQL is right?"** Every metric is recounted in pandas, independently, for up to seven breakdowns with and without filters. That test found real bugs, for example "orders per day by city at night" answered for the whole day.
- **"Can I extract a customer's data?"** Not through any route we know. We attacked our own guard and seven of the new attacks got through, for example by casting an id to text. The guard now follows ids through every transformation, and those attacks are in the permanent test set. [tests/test_semantic.py, ai_assistant/eval_suite.py]
- **"Did you test it with a real model?"** No. LLM mode has only been run against a simulated model, because we used no paid key. The rule-based mode is what we demonstrate.
