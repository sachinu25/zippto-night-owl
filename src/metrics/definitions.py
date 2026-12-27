"""Single source of truth for metric definitions.

Used by: the dashboard (Metric definitions page), docs/METRICS.md (generated), the Power BI DAX
documentation (powerbi/dax_measures.md names each measure after `dax`), and the AI assistant catalog.
"""
from __future__ import annotations

from src.config import ROOT

METRICS = [
    dict(name="Delivered orders", dax="Delivered Orders", grain="order",
         definition="Cleaned orders with status DELIVERED (duplicates and test orders removed).",
         formula="COUNT(order_id) over order_economics", source="order_economics / FactOrders"),
    dict(name="Total orders", dax="Total Orders", grain="order",
         definition="Delivered + cancelled cleaned orders (refund rows are not orders).",
         formula="COUNT(order_id) over orders_clean", source="orders_clean / FactOrders (incl. cancelled)"),
    dict(name="GMV", dax="GMV", grain="order", definition="Basket value of delivered orders, INR, before discount.",
         formula="SUM(gmv)", source="FactOrders[gmv]"),
    dict(name="Refund GMV", dax="Refund GMV", grain="refund",
         definition="Refunded amount, attributed to the parent order's IST time, city and arm.",
         formula="SUM(refund_amount)", source="FactRefunds[refund_amount] (= FactOrders[refund_amount])"),
    dict(name="Net GMV", dax="Net GMV", grain="order", definition="GMV minus refunds.",
         formula="SUM(gmv) - SUM(refund_amount)", source="FactOrders"),
    dict(name="Discounts", dax="Discounts", grain="order", definition="Promo discount (SAVE15 / NIGHT15).",
         formula="SUM(discount)", source="FactOrders[discount]"),
    dict(name="Net revenue", dax="Net Revenue", grain="order",
         definition="Zippto's revenue: 22% goods margin on (GMV - discount) plus the delivery fee.",
         formula="0.22 * (gmv - discount) + delivery_fee", source="FactOrders[net_revenue]"),
    dict(name="Rider cost", dax="Rider Cost", grain="order",
         definition="Per-order rider cost by IST hour: INR 58 (00-03), 42 (04, 05, 22, 23), 34 otherwise.",
         formula="SUM(rider_cost)", source="cost_rider_by_hour.csv"),
    dict(name="Packaging cost", dax="Packaging Cost", grain="order", definition="INR 7 per delivered order.",
         formula="7 * orders", source="cost_sheet.json"),
    dict(name="Night store cost", dax="Night Store Cost", grain="store-night",
         definition=("INR 2,300 per night-enabled store per night since launch (16 x 56 = INR 20,60,800), "
                     "allocated equally to that store-night's delivered orders; store-nights with zero orders keep "
                     "their cost as 'unabsorbed' so the total always reconciles."),
         formula="SUM(store_cost_alloc) + unabsorbed (when no order-level filter applies)",
         source="FactStoreCosts (store-night grain), FactOrders[store_cost_alloc]"),
    dict(name="Variable contribution margin", dax="Variable CM", grain="order",
         definition="Net revenue - rider cost - packaging (before the fixed night store cost).",
         formula="net_revenue - rider_cost - packaging_cost", source="FactOrders[variable_cm]"),
    dict(name="Contribution margin (CM)", dax="Contribution Margin", grain="order",
         definition="Variable CM minus the night store cost. Official headline metric; refunds not deducted.",
         formula="variable_cm - store_cost_alloc (- unabsorbed)", source="FactOrders[cm]"),
    dict(name="CM per order", dax="CM per Order", grain="order", definition="Contribution margin / delivered orders.",
         formula="[Contribution Margin] / [Delivered Orders]", source="measure"),
    dict(name="Average order value (AOV)", dax="AOV", grain="order", definition="GMV / delivered orders.",
         formula="[GMV] / [Delivered Orders]", source="measure"),
    dict(name="Night order share", dax="Night Order Share", grain="order",
         definition="Night (00:00-03:59 IST) delivered orders / all delivered orders, since launch.",
         formula="[Delivered Orders](night) / [Delivered Orders]", source="measure"),
    dict(name="Night repeat rate", dax="Repeat Rate", grain="customer",
         definition="Of customers with >= 1 delivered night order since launch, the share with >= 2.",
         formula="COUNT(customers with >= 2) / COUNT(customers with >= 1)", source="FactOrders by customer"),
    dict(name="On-time %", dax="On-Time %", grain="order",
         definition="Share of delivered orders with delivered_minutes <= promised_minutes (10 day, 15 night).",
         formula="AVG(on_time)", source="FactOrders[on_time]"),
    dict(name="Refund rate", dax="Refund Rate", grain="order", definition="Refunded GMV / GMV.",
         formula="SUM(refund_amount) / SUM(gmv)", source="measure"),
    dict(name="Night orders per assigned user", dax="Night Orders per Assigned User", grain="assigned user",
         definition="Experiment primary metric: night delivered orders since launch / ALL users assigned to the arm "
                    "(zero-order users included).", formula="SUM(night_orders) / COUNT(assigned users)",
         source="FactExperiment (one row per assigned user)"),
    dict(name="Experiment lift", dax="Experiment Lift %", grain="assigned user",
         definition="Free-delivery mean / control mean - 1 for a per-assigned-user metric.",
         formula="[metric](free_delivery) / [metric](control) - 1", source="measure"),
    dict(name="Margin per assigned user", dax="Night Variable CM per Assigned User", grain="assigned user",
         definition="Night variable CM since launch / assigned users (store cost is shared, so it is excluded "
                    "per user).", formula="SUM(night_variable_cm) / COUNT(assigned users)", source="FactExperiment"),
    dict(name="Break-even orders per store-night", dax="Break-even Orders per Store-Night", grain="store-night",
         definition="INR 2,300 / variable CM per night order.", formula="2300 / ([Variable CM] / [Delivered Orders])",
         source="measure"),
]


def to_markdown() -> str:
    lines = ["# Metric definitions", "",
             "Generated from `src/metrics/definitions.py`, the single source used by the dashboard, the AI assistant "
             "catalog and the Power BI measures. Money in INR; times in IST; night = 00:00-03:59 IST; "
             "since launch = from 2026-09-28.", "",
             "| Metric | Power BI measure | Grain | Definition | Formula | Source |", "|---|---|---|---|---|---|"]
    lines += [f"| {m['name']} | `{m['dax']}` | {m['grain']} | {m['definition']} | `{m['formula']}` | {m['source']} |"
              for m in METRICS]
    return "\n".join(lines) + "\n"


def write_docs():
    (ROOT / "docs" / "METRICS.md").write_text(to_markdown(), encoding="utf-8")


if __name__ == "__main__":
    write_docs()
