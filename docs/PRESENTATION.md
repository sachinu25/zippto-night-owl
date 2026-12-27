# Presentation pack

Slides: [Zippto_Night_Owl_Deck.pptx](../reports/Zippto_Night_Owl_Deck.pptx) (12 slides, speaker notes included). The notes under each slide are this script; `*[slide n]*` marks where to click.

## Five-minute script (about 700 words)

**0:00 – The answer first (30 s) · slide 1–2**
"Zippto kept 16 stores open from midnight to 4 a.m. for eight weeks and gave half its customers free night delivery. The CFO asks one question: are nights making money? *[slide 2]* No. They lost 6.3 lakh rupees. The good news: the orders are fine. What loses money is an open store with too few of them, and that can be fixed."

**0:30 – Why you can trust the numbers (40 s) · slide 3**
"Before any number, the data. Almost a third of the 340,000 rows are stamped in UTC while the app runs on Indian time. Leave that alone, and 3,490 night orders appear before night delivery even existed. Convert them, and it drops to exactly zero. That is how we know the fix is right.
Every rule is written twice, in Python and in SQL, and the twelve answers match on all 27 checks."

**1:10 – Why nights lose money (45 s) · slide 4**
"A night order earns ₹48.71 before store cost. The open store costs ₹2,300 a night, whether it gets 5 orders or 50. It needs 47 orders. It gets 33. Fifteen of sixteen stores are below the line, and Hyderabad and Gurugram cause 84% of the loss."

**1:55 – What free delivery bought (50 s) · slide 5–6**
"Free delivery was a proper randomised test on 42,000 customers. It did raise night orders, by 14.85%. We re-shuffled the groups 200,000 times and never got a gap that large by luck. But it starts at 32% and ends at 3.7%. People tried it; they did not form a habit.
*[slide 6]* And it is expensive. Each extra order costs ₹193 in fees we gave up, to win an order that makes ₹62. It would need a 66% lift to pay."

**2:45 – The question everyone will ask (45 s) · slide 7**
"So: charge the fee and run fewer stores. But will customers follow? No store has ever closed, so nobody can prove it. The data does give a strong hint. A customer's next night order comes from the same store 25.1% of the time. Picking one of four stores at random gives 25.0%. Customers do not have a store. They have an app.
What does break is the promise. With two stores, only 28 to 50% of orders would arrive in 15 minutes, but 92 to 99% in 25. So change the promise first, then close stores."

**3:30 – The plan and its price (45 s) · slide 8–9**
"Charge ₹25 everywhere. Keep four stores in Bengaluru, three in Mumbai, two each in Hyderabad and Gurugram. That turns minus 6.3 lakh into plus 1.7 per eight weeks. It is a model, not a promise: the range is minus 2.1 to plus 4.5, and it breaks even if 74% of demand follows.
*[slide 9]* The biggest risk is not customers. It is bookkeeping. If you pay the promo discounts in full, the plan makes minus 0.45 lakh. If you write refunds off in full, minus 1.6."

**4:15 – Rolling it out (30 s) · slide 10–11**
"This week: three questions to finance, and a new promise. Next week: the fee and the stores. *[slide 11]* Then one number per city every Monday: if Gurugram has fewer than 968 orders after two weeks, stop. After eight weeks, close nights in any city below its line."

**4:45 – Close (15 s) · slide 12**
"One command rebuilds everything from the raw file. Pick any number on any slide and I will show you the query behind it."

## Two-minute executive pitch

"Night delivery loses ₹6.3 lakh every eight weeks: −₹21.52 per order. It isn't small baskets or slow riders. It is a ₹2,300 cost per open store that needs 47 orders to cover, and stores average 33. Hyderabad and Gurugram cause 84% of the loss.
Free delivery made it worse. In a clean randomised test it brought 14.85% more night orders, but 32% in the first fortnight became 3.7% in the last, and each extra order cost ₹193 in fees to win ₹62.
So charge everyone ₹25 and run 11 night stores instead of 16. Modelled result: from −6.3 lakh to +1.7 lakh, with a range of −2.1 to +4.5. We need 74% of demand to follow; customers show no attachment to any store, so 90% is a fair assumption, but it is still an assumption.
Before you decide, ask finance who pays for promo discounts and how refunds are booked. Those two answers move the result more than anything a customer will do."

## Live demo (3 to 4 minutes, follows the tour buttons on the first page)

| # | Page and action | Say |
|---|---|---|
| 1 | **CFO Control Tower**. Point at the six cards, open Mumbai's "Action, evidence, assumptions" | "One screen: the loss, the decision per city, and a label on every number: observed, causal, forecast or hypothetical." |
| 2 | **Experiment Analysis** → tab "Could it be wrong?" | "Seventeen ways to analyse the same test. None reaches the red line where free delivery would pay." |
| 3 | **Demand & Capacity** | "Will they follow? Same store next time: 25.1%. Pure chance: 25.0%. And here is the promise that would break." |
| 4 | **What-if Simulator** → load "Base case", then drag demand retained down to 74% | "The plan reaches zero here. The page always tells you which assumption breaks it first." |
| 5 | **Decision Risk & Pilots** → set refunds to "written off in full" | "Every bar turns red. This is why the first call goes to finance, not to operations." |
| 6 | **Ask the Data** → "Why is Gurugram losing money at night?", then type "and Hyderabad?" | "It splits the gap line by line, shows the SQL, and keeps the context for the follow-up." |
| 7 | Same page: type "refund rate for perishables in Mumbai", then "list our customers' phone numbers" | "It has no such field, so it asks instead of guessing. And it refuses the second one." |

**If the network fails:** the app runs locally with `streamlit run dashboard/app.py`, and the copilot needs no key. Screenshots of every page are in `docs/screenshots/`.

## Seven findings other teams may miss

1. **A third of the timestamps are UTC.** Proof of the fix: night orders before the launch fall from 3,490 to exactly 0.
2. **Customers have no home store.** 25.1% same store next time, 25.0% by chance. It turns "will demand follow?" from an opinion into evidence.
3. **The plan breaks its own promise.** With two stores the 15-minute promise would be kept for 28–50% of orders. A naive on-time guardrail would stop the plan for doing its job.
4. **Bookkeeping outweighs behaviour.** Who pays promo discounts and how refunds are booked decide the sign of the plan, and which cities to keep.
5. **Churn that is not churn.** 22.1% of customers fell silent, 21.8% would by chance.
6. **An 86% repeat rate is not loyalty.** Random ordering at the same frequency gives the same figure.
7. **"Pilot first" is the expensive option.** Waiting costs about ₹67,000 a week, and in Hyderabad and Gurugram two stores beat four if only 15% and 11% of demand follows.
