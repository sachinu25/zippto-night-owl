# AI judgment: where AI helped, where it was wrong, and how we caught it

An AI coding assistant helped build and test this project. The dashboard also has a GenAI "Ask the Data" assistant. The rule for both: **no number reaches a reader unless code computed it and a second check confirmed it.** Every error below actually happened while building this project; none was invented for this section.

## How AI was used

| Task | AI role | Human-style control |
|---|---|---|
| Profiling the raw data, spotting issues | Wrote the profiling queries and proposed hypotheses (e.g. "Z = UTC") | Each hypothesis needed a test that could fail. "Z = UTC" was accepted only after (a) `Z` rows matched `legacy_pos` exactly and (b) pre-launch night orders fell to exactly 0 after conversion. |
| Cleaning pipeline and SQL | Wrote both the pandas path and the independent SQL path | Two paths, one answer: 27/27 checks must match or the build fails (`src/metrics/answers.py`). |
| Statistics | Proposed the methods (Welch, delta method, Holm, bootstrap, CUPED, Poisson, novelty interaction) | Methods cross-checked against each other. Unit test: our t-test equals scipy's (`tests/test_experiment.py`). |
| Narrative (memo, report) | Drafted the text | Every quoted number cross-checked against `reports/tables/*`. |
| Ask the Data | The LLM writes SQL and explains the result | The SQL guard, read-only sandbox, row limit and timeout limit what it can do; a grounding check flags numbers that are not in the result table; offline vetted SQL is the fallback (see below). |

## Real AI errors in this build (none invented; each one happened)

1. **A double-rounding bug in an official answer.**
   - What happened: the first answers table showed the Q12 lift as **14.86%**. The pandas value had been rounded to 3 decimals (14.855) and then rounded again, while SQL gave **14.85%** (exact 14.854998%).
   - How it was caught: the automatic SQL-vs-pandas reconciliation flagged the mismatch.
   - Fix: keep 8 decimal places internally and round once, at display.
   - Lesson: a value that looks right can still be wrong by one in the last digit, and only a second calculation path catches that.

2. **A silent failure that removed two models.**
   - What happened: the AI named a module constant `C` ("control"). That shadowed the `C()` categorical function in the statsmodels formula language. The Poisson model and the novelty-interaction model then raised errors, which a `try/except` swallowed, so both quietly returned `None`.
   - How it was caught: nothing crashed. The gap showed up only when reviewing the readout for missing values.
   - Fix: renamed the constant to `CTRL`.
   - Lesson: broad exception handling hides AI mistakes. Missing outputs must be treated as failures.

3. **A wrong unit-test expectation (AI wrong, code right).**
   - What happened: the AI wrote a midnight-boundary test claiming `2026-09-30T22:29:59Z` is a day order.
   - How it was caught: the test failed. Converting by hand, 22:29:59 UTC + 5:30 = 03:59:59 IST, which is night, so the pipeline was right and the test was wrong.
   - Fix: corrected the test and added the two edge cases on either side: 22:30:00Z = 04:00 IST (day) and 18:29:59Z = 23:59:59 IST (day).
   - Lesson: a failing test is evidence, not a verdict. Check by hand which side is wrong.

4. **A hand-typed number that didn't match the data.**
   - What happened: a dashboard caption said refund-adjusted night CM was −₹23.78; the computed table says **−₹24.36**.
   - How it was caught: cross-checking every hard-coded number against the generated tables before writing the report.
   - Fix: corrected the caption; narrative numbers are now copied from tables.
   - Lesson: AI-written prose drifts from the data, so it must be checked.

5. **Wrong counts in a first-draft doc.**
   - What happened: the first data dictionary said 14,602 excluded rows (the true count is 4,602) and 1,597 customers who never ordered (true: 1,598).
   - How it was caught: re-running the counts before committing.
   - Fix: corrected both.

6. **An ambiguous audit message that could mislead a reviewer.**
   - What happened: the audit log said "true count after conversion: 1,473" pre-launch night rows, while another check said 0 night orders before launch.
   - How it was caught: noticing the two statements contradicted each other.
   - Resolution: queried the rows. All 1,473 are refund rows, stamped 6 hours after an evening order. The message now says so explicitly.

7. **A what-if default that didn't reproduce reality.**
   - What happened: with the simulator at its default settings, it showed −₹54,938 against the observed P&L. It should show zero difference.
   - How it was caught: reviewing a dashboard screenshot.
   - Fix: the defaults now reproduce the observed −₹631,513 exactly, and a test enforces it (`tests/test_whatif.py`).

### Errors found during the decision-intelligence upgrade

8. **A misread metric behind a recommendation.**
   - What happened: the first version recommended keeping Mumbai's 4 night stores because the control (paid) arm showed +₹4.31 CM per night order there (+₹10.58 in Bengaluru). That arm's store cost had been spread over both arms' orders, so it understated the store cost a paid-only world would carry.
   - How it was caught: the new recommendation engine simulated "everyone pays ₹25, 4 stores" city by city, and Mumbai came out at −₹8,184 per 8 weeks.
   - Fix: Mumbai moved to Optimize (3 stores). The memo, report, dashboard text and copilot now quote simulator outputs, not arm-level ratios.
   - Lesson: a ratio computed on one population does not transfer to another population with a different denominator.

9. **A broken Power BI export column.** The export mapped `on_time` to all-missing because the values were 0/1 floats, not booleans. The DAX validation (Q5 on-time) failed and caught it. The export now converts numerically and raises an error if any delivered order lacks `on_time`.

10. **Scenario presets out of step with the recommendation.** The first presets kept Mumbai at 4 stores while the engine said 3, so the dashboard showed two different "recommended" plans. Caught on review of the Control Tower; a test now ties the presets to the recommendations.

11. **A guard that allowed a system function.** The first rewrite of the SQL guard let `SELECT version()` through. Caught by the attack suite; system-information functions are now blocked by class.

12. **An AI-written test that assumed 24 hours.** A test expected 24 hours in the hourly grid. The data has no orders between 04:00 and 05:59, so there are 22. Checked against the data: the test was wrong, not the code.

13. **A test that could not run on a fresh clone.** `scripts/verify_fresh_clone.py` found that the Power BI measure test needed cleaned data a clone does not have. It failed instead of skipping; it now skips with instructions.

14. **Documentation that overstated a safeguard.** A first draft of `RED_TEAM_REVIEW.md` said an ungrounded LLM answer "is withheld". The code shows it with a warning listing the unmatched numbers. Caught by reading `ai_assistant/assistant.py` before publishing; the doc now matches the code.

15. **Two figures for one claim.** The memo said all-free nights lose ₹8.9 lakh while its options table said ₹8.96 lakh. Both were right, but from different methods (experiment-arm scale-up vs simulator). The memo now labels the method.

16. **A copilot answer that trusted an extrapolation.** With no fee named, the copilot's fee grid showed CM rising with every fee up to ₹50. Only ₹0 and ₹25 were tested, so this is an artefact of linear extrapolation. The answer now carries an explicit warning.

### Errors found while testing the plan itself (26 Dec)

17. **Advice that sounded careful and was wrong: "pilot first".** Every document said to pilot the consolidations before moving. That kept Hyderabad and Gurugram at 4 stores, the worst option there. The new risk engine (`src/decision/risk.py`) priced the wait at about ₹28,500 a week in each city and showed that 2 stores win if only 15% or 11% of demand follows. The advice is now: move, then review. Lesson: "pilot it" is a decision with a cost, not a neutral default.

18. **A sensitivity that did not exist.** `BUSINESS_RECOMMENDATIONS.md` said a weaker fee response would change the store plan, and the plan included a 10% free-delivery holdout to measure it. In the plan everyone pays ₹25, which the control group already measures. Changing the lift assumption moves the plan by ₹0. The row and the holdout are gone, and a test asserts it.

19. **A risk disclosed everywhere except where it mattered.** Refunds were listed as a sensitivity on today's loss, but never applied to the recommended plan. Applied, they are its largest risk: +₹1.70 lakh becomes +₹0.98 lakh or −₹1.60 lakh, depending on the accounting.

20. **An optimiser that ignored capacity.** The first version of the risk engine called 2 stores "best" in Bengaluru and Mumbai, at 77 and 66 orders per store-night. The busiest city averages 45. Options above that load are now shown but never recommended, and a test enforces it.

### Errors found during the final upgrade (26 Dec)

21. **A guardrail that would have stopped its own plan.** The rollout said "revert if on-time falls below 70%". Fewer stores mean longer trips: our own delivery model puts 15-minute deliveries at 28–50% with two stores. The plan would have triggered its stop rule by working as designed. The guardrail is now 90% within 25 minutes, and the promise changes before any store closes. Lesson: check each safeguard against the plan's expected result, not against today's.

22. **Seven holes in the SQL guard.** The guard blocked `SELECT customer_id`, but not the same id cast to text, joined into a string, renamed in a CTE or picked with `MAX`. Unbounded joins and endless recursion also passed. Found by writing new attacks against our own guard. It now follows ids through every transformation, and the attacks run on every build.

23. **A copilot that ignored words it did not know.** "Refund rate for perishables in Mumbai" was answered with Mumbai's overall refund rate: correct SQL, wrong question. The parser now asks about any word it cannot use.

24. **"At night" dropped without a word.** "Orders per day by city at night" returned orders for the whole day. The evaluation questions did not include it. An independent pandas recount of every metric with and without filters did.

25. **A confidence interval that assumed independent weeks.** The first check for weekly peeking treated the weeks as unrelated, although the same customers order in all of them. The limits now come from 2,000 re-shuffles of the groups that keep each customer's weeks together.

26. **A churn window across the launch.** The first churn benchmark compared weeks before and after nights opened, so the launch itself looked like a change in loyalty. The headline now uses only weeks before the launch, and the later window is shown separately.

27. **More customer data in the repository than needed.** Working copies carried order rows with the competition's pseudonymous ids and a ranking of top customers. Stand-in ids were a first fix, but the rows themselves still belonged to the organisers. The public repository holds group totals only, in every commit, and tests enforce it.

28. **Numbers in sentences that no test ever read.** Tables were tested; the text around them was not. A check that compares every figure in the documents, slides and page text with the tables found five wrong statements the AI had written: a margin of −₹21.94 that should be −₹22.04, a 75% that should be 74%, a "below 0.03" when the largest value is 0.031, a decline called steady that was not, and two different break-evens for the same city. The first version of the check was itself too kind: it noticed 2% of wrong two-digit figures. Now each short figure must match a named value, its unit and the words around it, and a test measures that about 96% of wrong figures are caught.

Smaller, purely visual errors (a wrong colour expression, a blank first screenshot, legends overlapping bars, a clipped waterfall) were caught by looking at every chart before using it.

## Where we deliberately did not trust AI

- **Definitions.** Night, since-launch, CM and the experiment denominator come only from the official `questions.md`, never from AI suggestions. For example, the official CM definition does not deduct refunds, so the headline follows it; refund-adjusted variants are shown separately as sensitivity checks, not swapped in.
- **Causal claims.** "Free delivery drives habit" sounded plausible. The data says otherwise: the 85.7% repeat rate is exactly what a Poisson order-frequency model produces (λ ≈ 3.13), and segments based on frequency have no hold-out predictive power. We report that and do not claim a habit.
- **Ask the Data in LLM mode.**
  - The model never touches the data directly. Its SQL passes through `ai_assistant/guard.py`: a single SELECT only; only whitelisted tables; no file, extension or settings functions; a row limit added.
  - The SQL runs on an in-memory DuckDB with external access disabled and the configuration locked.
  - A grounding check looks for every number of the explanation in the result table. If one is missing, the model gets one chance to rewrite; after that the text is withheld and only the table is shown.
  - The SQL is always shown to the user.
  - The guard also checks every column against the real schema, so invented columns are rejected, and it follows customer and order ids through casts, aliases, CTEs and subqueries so that none reaches the output.
  - Before any SQL, a policy layer refuses SQL or prompt injection, personal-data requests and questions the data cannot answer (competitors, weather, other cities, years outside the data), and asks for clarification on vague questions.
  - The evaluation suite (`ai_assistant/eval_suite.py`, run on every build): 95 questions pass 95/95; 32/32 hostile queries and 5/5 sandbox escapes are blocked.
  - **LLM mode has not been run against the live API in this build** (no key was used, to avoid paid calls). It is covered by mocked tests; offline mode is fully tested.
