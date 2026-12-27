# Metric definitions

Generated from `src/metrics/definitions.py`, the single source used by the dashboard, the AI assistant catalog and the Power BI measures. Money in INR; times in IST; night = 00:00-03:59 IST; since launch = from 2026-09-28.

| Metric | Power BI measure | Grain | Definition | Formula | Source |
|---|---|---|---|---|---|
| Delivered orders | `Delivered Orders` | order | Cleaned orders with status DELIVERED (duplicates and test orders removed). | `COUNT(order_id) over order_economics` | order_economics / FactOrders |
| Total orders | `Total Orders` | order | Delivered + cancelled cleaned orders (refund rows are not orders). | `COUNT(order_id) over orders_clean` | orders_clean / FactOrders (incl. cancelled) |
| GMV | `GMV` | order | Basket value of delivered orders, INR, before discount. | `SUM(gmv)` | FactOrders[gmv] |
| Refund GMV | `Refund GMV` | refund | Refunded amount, attributed to the parent order's IST time, city and arm. | `SUM(refund_amount)` | FactRefunds[refund_amount] (= FactOrders[refund_amount]) |
| Net GMV | `Net GMV` | order | GMV minus refunds. | `SUM(gmv) - SUM(refund_amount)` | FactOrders |
| Discounts | `Discounts` | order | Promo discount (SAVE15 / NIGHT15). | `SUM(discount)` | FactOrders[discount] |
| Net revenue | `Net Revenue` | order | Zippto's revenue: 22% goods margin on (GMV - discount) plus the delivery fee. | `0.22 * (gmv - discount) + delivery_fee` | FactOrders[net_revenue] |
| Rider cost | `Rider Cost` | order | Per-order rider cost by IST hour: INR 58 (00-03), 42 (04, 05, 22, 23), 34 otherwise. | `SUM(rider_cost)` | cost_rider_by_hour.csv |
| Packaging cost | `Packaging Cost` | order | INR 7 per delivered order. | `7 * orders` | cost_sheet.json |
| Night store cost | `Night Store Cost` | store-night | INR 2,300 per night-enabled store per night since launch (16 x 56 = INR 20,60,800), allocated equally to that store-night's delivered orders; store-nights with zero orders keep their cost as 'unabsorbed' so the total always reconciles. | `SUM(store_cost_alloc) + unabsorbed (when no order-level filter applies)` | FactStoreCosts (store-night grain), FactOrders[store_cost_alloc] |
| Variable contribution margin | `Variable CM` | order | Net revenue - rider cost - packaging (before the fixed night store cost). | `net_revenue - rider_cost - packaging_cost` | FactOrders[variable_cm] |
| Contribution margin (CM) | `Contribution Margin` | order | Variable CM minus the night store cost. Official headline metric; refunds not deducted. | `variable_cm - store_cost_alloc (- unabsorbed)` | FactOrders[cm] |
| CM per order | `CM per Order` | order | Contribution margin / delivered orders. | `[Contribution Margin] / [Delivered Orders]` | measure |
| Average order value (AOV) | `AOV` | order | GMV / delivered orders. | `[GMV] / [Delivered Orders]` | measure |
| Night order share | `Night Order Share` | order | Night (00:00-03:59 IST) delivered orders / all delivered orders, since launch. | `[Delivered Orders](night) / [Delivered Orders]` | measure |
| Night repeat rate | `Repeat Rate` | customer | Of customers with >= 1 delivered night order since launch, the share with >= 2. | `COUNT(customers with >= 2) / COUNT(customers with >= 1)` | FactOrders by customer |
| On-time % | `On-Time %` | order | Share of delivered orders with delivered_minutes <= promised_minutes (10 day, 15 night). | `AVG(on_time)` | FactOrders[on_time] |
| Refund rate | `Refund Rate` | order | Refunded GMV / GMV. | `SUM(refund_amount) / SUM(gmv)` | measure |
| Night orders per assigned user | `Night Orders per Assigned User` | assigned user | Experiment primary metric: night delivered orders since launch / ALL users assigned to the arm (zero-order users included). | `SUM(night_orders) / COUNT(assigned users)` | FactExperiment (one row per assigned user) |
| Experiment lift | `Experiment Lift %` | assigned user | Free-delivery mean / control mean - 1 for a per-assigned-user metric. | `[metric](free_delivery) / [metric](control) - 1` | measure |
| Margin per assigned user | `Night Variable CM per Assigned User` | assigned user | Night variable CM since launch / assigned users (store cost is shared, so it is excluded per user). | `SUM(night_variable_cm) / COUNT(assigned users)` | FactExperiment |
| Break-even orders per store-night | `Break-even Orders per Store-Night` | store-night | INR 2,300 / variable CM per night order. | `2300 / ([Variable CM] / [Delivered Orders])` | measure |
