# Experiment methodology: free night delivery

**Design.** On 28-Sep-2026, 42,000 customers were randomised at user level: 21,098 to free night delivery (₹0 night fee) and 20,902 to control (₹25 night fee). The day fee is ₹15 for both groups. Window: weeks 9–16 (28 Sep – 22 Nov, 56 nights). Code: `src/experiments/analysis.py` and `src/experiments/advanced.py`. Outputs: `reports/tables/experiment_*.csv|json`.

## 1. Population and estimand

- **Intention to treat (ITT).** Every assigned user counts, including the 79% who never ordered at night. The denominator is the randomised group, so the comparison stays randomised.
- **Primary metric (pre-specified):** night orders per assigned user over the window.
- **Secondary metrics:** night conversion, any-order conversion, total and day orders, night repeat, night net revenue and variable CM per user, total CM per user, retention proxy, night AOV, night CM per order. Holm–Bonferroni across the secondaries.
- **Ratio metrics** (AOV, CM per order) use the delta method, because orders are clustered within users.

## 2. Integrity checks (all pass)

| Check | Result |
|---|---|
| Sample-ratio mismatch | 50.23% treated, χ² = 0.91, p = 0.34 |
| Duplicates / missing group / off-day assignment | 0 / 0 / none (all assigned 28 Sep) |
| Fee actually charged as assigned | 0 mismatches over 29,343 night orders |
| City balance | p = 0.49 |
| Pre-period balance, standardised mean differences | all \|d\| ≤ 0.031 (threshold 0.1) |

Two pre-period covariates differ statistically but trivially: share active before launch (86.8% vs 85.8%, p = 0.002, d = 0.031) and tenure (254 vs 257 days, p = 0.009, d = −0.026). With 42,000 users, tiny differences are significant. Regression adjustment for pre-period covariates gives a lift of 14.9%, the same as the unadjusted 14.85%, so the imbalance does not drive the result.

## 3. Results (ITT)

| Metric | Free | Control | Lift (95% CI) | Holm p |
|---|---|---|---|---|
| **Night orders per assigned user** | 0.7467 | 0.6501 | **+14.85% (+10.0% to +19.7%)** | 1.7 × 10⁻¹⁰ |
| Night conversion (≥ 1 night order) | 21.5% | 21.2% | +1.7% (−2.1% to +5.4%) | 1.0 |
| Day orders per user | 3.454 | 3.421 | +0.95% (n.s.) | 1.0 |
| Night variable CM per user | ₹27.82 | ₹40.30 | **−31.0%** (−34.4% to −27.6%) | < 10⁻⁴⁶ |
| Total variable CM per user | ₹364.37 | ₹371.84 | −2.0% | 0.16 |

Robustness: bootstrap CI 10.2% to 19.7%; Poisson rate ratio 1.149; including cancelled orders, 15.2%.

## 4. Correlation, significance and causation

The evidence for each claim is graded in `experiment_evidence.csv`, and the dashboard shows it as a table.

- **Causal (randomised):** the night-order lift; the fall in night variable CM per user; no detectable change in day orders. Because day orders did not change, absence of evidence is reported, not proof of zero.
- **Descriptive only:** "converted users order more often" (+13% frequency among night buyers). It conditions on conversion, which treatment itself affects, so it is not causal. The decomposition shows the lift is mostly frequency, not new night buyers (conversion +1.7%, n.s.).
- **Statistically significant but not decision-relevant:** the pre-period imbalances above.
- **Not supported:** long-term habit or loyalty. See section 6.

## 5. Heterogeneous treatment effects (exploratory)

Subgroups: city, tenure cohort, customer type (existing vs new to ordering), each with its own CI. Cochran's Q then tests whether the lift really differs across a dimension, with Holm across the three dimensions:

| Dimension | Q | df | p | Holm p | Different? |
|---|---|---|---|---|---|
| City | 3.50 | 3 | 0.32 | 0.32 | no |
| Tenure cohort | 6.30 | 3 | 0.10 | 0.20 | no |
| Customer type | 4.91 | 1 | 0.027 | 0.080 | no, after Holm |

Hyderabad's subgroup CI includes zero, while the other three cities exclude it. That is a power difference, not evidence of a different effect (Q p = 0.32). **No subgroup should be targeted on this evidence.** The pooled ITT is the confirmatory result.

## 6. Novelty versus habit

The weekly ITT lift falls from +32% (weeks 9–10) to +3.7% (weeks 15–16), and the week-16 CI includes zero. The treatment × week slope is significant (p < 10⁻¹³). The repeat rate among night customers (85.7%) is what order frequency alone predicts. A zero-truncated Poisson with λ = 3.13 orders per 8 weeks implies 85.68% repeat vs 85.72% observed (χ² = 4.6 on 8 df, p = 0.80). **Conclusion: novelty, not habit.** Persistence after week 16 is unobserved.

## 7. Attempts to break the result

Code: `src/experiments/robustness.py`; outputs `reports/tables/robust_*.csv`; page Experiment Analysis, tab "Could it be wrong?".

- **Chance.** The 42,000 group labels were re-shuffled 200,000 times. No shuffle gave a gap as large as the real one, so p < 0.00001 without any assumption about the distribution.
- **Analysis choices.** 17 ways to analyse the same test (adjusted, stratified, Poisson, heavy buyers capped or removed, each city left out, launch weeks left out). 15 intervals exclude zero. The two that do not are "any night order, yes or no" (+1.7%) and "last two weeks only" (+3.7%). The highest upper bound of all 17 is 23%, against the 66% needed.
- **Peeking.** Someone reading the test every week looks eight times. The limit that stays valid for eight looks is 2.32 standard errors instead of 1.96; the total still passes it.
- **Power.** With 80% power the test can see a lift of 6.5% over eight weeks, but only 8.5% over the last two. "No longer significant at the end" is therefore not proof of zero. A decay curve puts the lasting lift at about 2%, and at most 7.8% (95% limit).
- **Price of an extra order.** ₹193 of fees given up over eight weeks (₹151 to ₹270) and ₹360 over the last four, for an order that earns ₹62.

## 8. Contamination sensitivity

If some users were exposed to the other arm's fee (shared devices, households, support overrides), the measured ITT would understate the true effect. `experiment_contamination.csv` simulates misclassification: with 5% contaminated users, the measured lift would be 13.4%, implying a true lift of 16.5%. With 10%, the implied true lift is 18.6%. Even the largest implied lift is far below the 66% that free delivery needs to pay for itself (section 9), so contamination cannot change the decision.

## 9. Financial verdict

Free delivery gives up the ₹25 fee on every night order, and each free order earns ₹37 of variable margin instead of ₹62. It would break even only with a lift of about 66%. The observed lift is 15% and falling towards 4%. At full scale (everyone free, using the full-window lift), the 8-week night CM would be −₹8.96 L, against −₹3.64 L if everyone paid (steady-state lift).

## 10. Spillover (observational, not causal)

A difference-in-differences comparison of night-active vs other users' day orders, pre and post launch, is in `spillover_summary.json`. It is observational: night-active users self-select. The randomised result (no change in day orders) is the one to rely on.

## Limitations

8 weeks only; one fee level tested (₹0 vs ₹25), so effects at other fees are extrapolated in the simulator; no store-level randomisation, so the store-consolidation response is not tested by this experiment.
