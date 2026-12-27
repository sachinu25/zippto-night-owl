# MEMO: Zippto Night Owl, eight weeks in

**To:** CFO  **From:** Analytics  **Re:** Are late-night orders making or losing money?  **Data:** 28 Sep – 22 Nov 2026 (56 nights), 316,981 cleaned delivered orders

## Bottom line

**Night delivery is losing money: −₹6.32 lakh in 8 weeks (−₹21.52 per order).** Day orders earn +₹97.17 each. Free night delivery made the loss worse, and the extra demand it bought is fading.

**Recommendation:**
1. End free night delivery and charge everyone ₹25.
2. Keep Bengaluru's 4 night stores. Go to 3 in Mumbai and 2 each in Hyderabad and Gurugram, and review after 8 weeks.
3. Before any store closes, loosen the 15-minute night promise to 20–25 minutes.

Modelled result (hypothetical): **+₹1.70 lakh per 8 weeks instead of −₹6.32 lakh**, with a range from −₹2.08 lakh (conservative) to +₹4.48 lakh (optimistic).

**This rests on one assumption nobody has measured: when night stores close, 90% of the city's night orders still come.** No night store has ever closed. If 80% follow, the plan makes +₹0.61 lakh; if 70% follow, −₹0.49 lakh. It breaks even at 74%.

## Why nights lose money

- **The store cost is the problem, not the order.** Each night order makes ₹48.71 before store cost: ₹102 goods margin + ₹12 fee − ₹58 rider − ₹7 packaging. The fixed ₹2,300 per store per night then costs ₹70.23 per order. Break-even is **47 orders per store-night**; stores average **32.7**. 15 of 16 night stores lose money.
- **Hyderabad (−₹52.14 per order) and Gurugram (−₹50.65) carry 84% of the loss**, with about 23 orders per store-night. If everyone paid ₹25, Bengaluru would earn ₹83,232 with 4 stores; Mumbai would still lose ₹8,184, so it needs one store fewer.
- **Two limits of the comparison.** The cost sheet gives day operations no fixed cost, so +₹97.17 is not a fully loaded profit. Service is not the cause: 80.3% of night orders arrive on time.

## The free-delivery experiment: real lift, wrong economics

- **It raised night orders per assigned user by 14.85%** (95% CI 10.0% to 19.7%) in a clean randomised test of 42,000 customers. It holds in 200,000 random re-shuffles. It did not bring in new night customers or raise day orders.
- **The lift is a novelty effect.** It was 32% in weeks 9–10 and 3.7% in weeks 15–16.
- **It costs more than it brings.** Each extra order gives up ₹193 in fees; a paid night order makes ₹62 before store cost. Free delivery would pay only with a **66% lift**.

## Options (8-week night contribution margin)

| Option | Night CM, 8 weeks |
|---|---|
| Today (50% free) | −₹6.32 lakh |
| All free | −₹8.96 lakh |
| All pay ₹25, 16 stores | −₹3.64 lakh |
| **Recommended: all pay ₹25, 11 stores** | **+₹1.70 lakh** (−₹2.08 to +₹4.48 lakh) |
| All pay ₹25, close Hyderabad and Gurugram nights | +₹0.75 lakh |
| Close all nights | ₹0 |

All options except "Today" are hypothetical.

## Risks, and how confident we are

- **High confidence:** the loss and its cause. SQL and Python give the same answers, and the store cost matches the cost sheet to the rupee.
- **Medium to low confidence: will demand follow?** To beat closing nights, Mumbai needs 76%, Hyderabad 85% and Gurugram 89%. The data is encouraging, not proof: the app sends customers to stores as good as at random, and they show no loyalty to one.
- **Your accounting can flip the result.** The official margin charges Zippto 22% of each promo discount and ignores refunds. If Zippto pays discounts in full, the plan makes −₹0.45 lakh; if refunds are written off in full, −₹1.60 lakh. It still beats today either way, but then closing nights is better.
- **Slower delivery.** With 2 stores, only 28–50% of orders would arrive within 15 minutes, but 92–99% within 25 (modelled).
- **Waiting costs about ₹67,000 a week** once everyone pays, so we advise moving now and reviewing instead of piloting first.

**Decisions requested:** (1) from next week, charge everyone ₹25, change the night promise, and run 11 night stores; (2) confirm who pays for promo discounts, how refunds are booked, and that closing a store at night saves ₹2,300; (3) after 8 weeks, close nights in any city below its bar.
