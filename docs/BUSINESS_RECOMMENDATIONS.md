# Business recommendations

**Decision:** charge ₹25 at night in every city and loosen the 15-minute night promise to 20–25 minutes. Keep Bengaluru's 4 night stores. Move Mumbai to 3 night stores and Gurugram and Hyderabad to 2 each now, then review after 8 weeks and close nights in any city that retains too little demand.

**The plan rests on one assumption nobody has measured:** when night stores close, 90% of that city's night orders still come. The 90% is our judgement; no night store has ever closed. If 80% follow, the plan makes +₹0.61 L; if 70% follow, −₹0.49 L; it breaks even at 74%.

All P&L figures for the plan are **HYPOTHETICAL** (8 weeks of night contribution margin after store cost). Observed figures are labelled. Sources: `reports/tables/city_recommendations.csv`, `whatif_presets.csv`, `decision_*.csv`, `pilot_*.csv`.

## Where we are (OBSERVED, 28 Sep – 22 Nov 2026)

- Night CM: **−₹6.32 L** over 8 weeks, **−₹21.52 per night order**. Day orders earn +₹97.17 each, but the cost sheet gives day operations no fixed cost, so the day figure is incremental margin, not a fully loaded profit.
- A night order earns ₹48.71 before store cost. The ₹2,300 store-night needs **47.2 orders** to break even at today's fee mix, or **37.1** if everyone pays ₹25. Stores average 32.7. **15 of 16 night stores lose money.** With everyone paying, 8 would still be below break-even.
- Free delivery raised night orders by 14.85% (CAUSAL), but the lift fell from 32% to 3.7% within 8 weeks, and it cut night margin per user by 31%.

## The plan and its range

| Case | Assumptions | 8-week night CM |
|---|---|---|
| Observed | as recorded | −₹6.32 L |
| Conservative | 80% of demand follows consolidation, rider cost +10%, demand −5%, 5% of customers lost | **−₹2.08 L** |
| **Base** | 90% of demand follows consolidation, costs as observed | **+₹1.70 L** (95% sampling interval +₹1.20 L to +₹2.20 L) |
| Optimistic | all demand follows, rider cost −5%, demand +5% | +₹4.48 L |

In the conservative case the plan still beats today by ₹4.24 L, but it loses money, and closing nights entirely (₹0) would be better.

**The base case leaves refunds out**, because the official margin does. That is the largest risk in the plan:

| How refunds are booked | Plan, 8 weeks | Cities below zero |
|---|---|---|
| Not deducted (official definition) | +₹1.70 L | none |
| Goods margin on refunds reversed | +₹0.98 L | Gurugram |
| Refunds written off in full | −₹1.60 L | all four: close nights |

**Who pays for promo discounts is the second question.** The official margin charges Zippto 22% of each discount:

| Share of each discount Zippto bears | Plan, refunds not deducted | Plan, goods margin on refunds reversed |
|---|---|---|
| 22% (official definition) | +₹1.70 L | +₹0.98 L |
| 61% | +₹0.63 L | −₹0.10 L |
| 100% | −₹0.45 L | −₹1.18 L |

The plan breaks even when Zippto bears 83.6%. In all nine combinations of refund and discount treatment it beats 4 paid stores per city by at least ₹5.34 L, so the direction does not depend on the accounting. Whether a smaller night business is worth keeping does.

## Will customers follow? (OBSERVED, supports the 90% assumption, does not prove it)

- **Customers are not tied to a store.** The next night order comes from the same store 25.1% of the time; picking among 4 stores at random gives 25.0%.
- **Customers whose usual stores are shut at night order as much at night as the others:** 106% of their level (95% interval 98% to 113%, 36,244 customers).
- **Slower delivery has not cost orders so far:** −0.05% later orders per extra minute (95% interval −0.58% to +0.47%).
- **What breaks is the promise.** With 2 stores (HYPOTHETICAL, no distances in the data), 28–50% of night orders would arrive within 15 minutes instead of 80%, but 92–99% within 25. Change the promise before closing a store.
- **Capacity is enough, tightest in Mumbai:** up to 31 orders in the busiest store-hour, against a record of 36.

## Per city

| City | Decision | Confidence | Night stores | Base case | Beats 4 stores if | Beats closing if |
|---|---|---|---|---|---|---|
| Bengaluru | **Maintain** | Medium | 4 | +₹83,232 | (no change) | orders per store-night stay ≥ 37 |
| Mumbai | **Optimize** | Medium | 3 | +₹69,914 | 75% of demand follows | 76% follows |
| Gurugram | **Optimize** | Low | 2 | +₹3,186 | 11% follows | 89% follows |
| Hyderabad | **Optimize** | Low | 2 | +₹14,098 | 15% follows | 85% follows |

Rules (`src/decision/recommendations.py`): *Expand* = profitable with 4 paid stores in both base and conservative cases and utilisation ≥ 110% of paid break-even; *Maintain* = profitable in the base case with 4 stores; *Optimize* = the smallest consolidation that is profitable in the base case; *Restrict* = nothing is profitable. Confidence is Low when the retention needed is within 5 percentage points of the assumed 90%. No city qualifies for Expand.

Gurugram is close to a coin toss between 2 stores and closing. Closing it straight away is a fair alternative.

## Why move now instead of piloting first

- **Waiting is the expensive option.** With everyone paying, 4 stores still lose ₹28,578 a week more than the plan in Gurugram, ₹28,426 in Hyderabad and ₹9,762 in Mumbai.
- **The first question is already answered.** Two stores beat four in Gurugram and Hyderabad unless more than 85% of demand disappears.
- **The second question, 2 stores or closing, is one a pilot can barely answer.** If retention is near 90%, 8 weeks can detect a gap of about 6 points, but the expected gap is 1.1 points in Gurugram and 4.7 in Hyderabad. The two options are then worth nearly the same, so a wrong choice costs little.
- Mumbai's gap is 13.8 points, so 8 weeks will settle it.

## What not to do

- **Do not extend free delivery** to drive habit. The lift is novelty (CAUSAL weekly decline; repeat rate explained by frequency alone, Poisson p = 0.80).
- **Do not keep a free-delivery holdout for this decision.** The control group already measures demand at ₹25, and the plan's value does not depend on the lift.
- **Do not target free delivery at a subgroup.** No dimension shows a different effect after multiple-testing correction.
- **Do not plan on fees above ₹25 from this data.** Only ₹0 vs ₹25 was tested; the simulator extrapolates linearly above ₹25.
- **Do not shorten hours as the first lever.** Every night hour earns about ₹48–49 per order before store cost, so an hour closed is margin lost. Scenario E (close Hyderabad and Gurugram at 03:00) looks better only because it assumes store cost falls pro rata with hours, which the cost sheet does not say.
- **Do not set a minimum order once the fee is charged.** A ₹300 minimum gains ₹48,117 on free orders but loses ₹31,735 on paid ones (HYPOTHETICAL, 8 weeks, nobody tops up their basket). The fee already fixes the small orders.
- **Do not spend on win-back discounts.** 22.1% of customers went silent for 4 weeks, but 21.8% would by chance alone. Poor service did not predict who stopped.
- **Do not widen NIGHT15 before testing it.** It gave away ₹3.18 L in 8 weeks, baskets with it are no larger, and it pays only if more than 26% of its orders are extra.
- **Do not go below the recommended store counts yet.** Bengaluru on 2 or 3 stores and Mumbai on 2 look better on paper, but would run stores above any city's current average load (45 orders per store-night).

---

# WHAT WE WOULD DO NEXT AT ZIPPTO

## 30 days: stop the loss

- Charge the ₹25 night fee everywhere.
- **Change the night promise to 20–25 minutes before any store closes.**
- Move Gurugram and Hyderabad to 2 night stores and Mumbai to 3.
- Ask finance three questions: who pays for promo discounts, how are refunds booked, and does closing a store for the night really save the whole ₹2,300? The first two can overturn the plan.
- Give NIGHT15 to a random half of Bengaluru's customers. Its stores do not change, so the test does not blur the retention review elsewhere.
- Put the weekly scorecard live: demand retained by city, orders per store-night vs the paid break-even (≈ 37), night CM per order, on-time %.

## 60 days: review on evidence

- Measure **demand retention**: night orders in the city divided by the orders expected at ₹25 from the control group.
- **Stopping rule:** use cumulative retention over 8 weeks. Close nights in a city that is below its bar (Gurugram 89%, Hyderabad 85%, Mumbai 76%). Stop earlier only below the weekly trip-wire, which allows for repeated looks: after 2 weeks 1,475 orders in Mumbai, 968 in Gurugram and 949 in Hyderabad (`reports/tables/monitor_tripwires.csv`, Risk Monitor page).
- Do not use "two bad weeks in a row". It would wrongly close Gurugram 38% of the time and Hyderabad 7% even if retention were 90%; the 8-week rule does so 33% and 2% of the time.
- **Service guardrail:** act if fewer than 90% of night orders arrive within 25 minutes (92–99% expected with 2 stores). Do not use the old 15-minute on-time rate: fewer stores lower it by design, and our earlier 70% limit would have stopped the plan for doing what it was meant to do.

## 90 days: test the next lever

- **Bengaluru on 3 night stores.** Modelled at ₹68,957 better than 4 over 8 weeks if 90% of demand follows; it needs 78%. It would run at 51 orders per store-night, so check picking capacity first (the busiest single store-night so far was 66).
- Run a **randomised fee test (₹25 vs ₹35)** in one city, to replace the simulator's extrapolation with evidence.
- Ask finance for **day-side fixed costs**, so night and day can be compared fully loaded.
- Re-forecast with the new network and refresh the board pack from the same pipeline.

## What would change the recommendation

| If we learn | Then |
|---|---|
| Refunds are written off in full | close nights in all four cities |
| Zippto pays promo discounts in full | close nights in Gurugram and Hyderabad; Bengaluru (4 stores, +₹3,192) and Mumbai (3 stores, +₹7,761) roughly break even (`reports/tables/decision_accounting_city.csv`) |
| Refunds reverse the goods margin | close Gurugram; the bars rise to 80% (Mumbai) and 89% (Hyderabad) |
| Cumulative retention after 8 weeks is below a city's bar | close nights in that city (₹0 beats a loss) |
| Closing a store at night saves less than ₹2,300 | consolidation is worth less; re-run `src/decision/risk.py` with the real figure |
| Night customers are worth more over time than their night orders | keeping a break-even city open may pay |
| Night orders keep falling ≈ 1–2% a week (the current trend) | the bars get harder to clear; bring the review forward |

Not modelled: the cost of closing or reopening a store, actual delivery distances, customer lifetime value and competitor response.
