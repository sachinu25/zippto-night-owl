# DAX measures

The paste-ready DAX is in [`measures.dax`](measures.dax). This page explains each measure: its
definition, its denominator, and the validated value to expect in the PBIX. "Expected" values come
from [`validation_report.md`](validation_report.md). Unless stated otherwise they are for **since launch**
(`DimDate[is_post_launch] = TRUE`).

Conventions:
- INR measures use the format `#,0.00`; percentages use `0.0%`.
- Every ratio uses `DIVIDE`, so an empty selection shows blank instead of an error.
- **Night** means `DimHour[period] = "Night"`, which is 00:00–03:59 IST.

## Core measures

| Measure | Definition | Grain / denominator | Expected (validated) |
|---|---|---|---|
| Total Orders | `COUNTROWS(FactOrders)`, delivered and cancelled | order | 325,642 (16 weeks) |
| Delivered Orders | rows with `status = "DELIVERED"` | order | 316,981 (16 weeks), 29,343 night |
| GMV | `SUM(gmv)`; cancelled rows hold 0 | order | |
| Refund GMV | `SUM(FactRefunds[refund_amount])`, keyed to the **parent order** | refund | ₹18,82,781.03 |
| Net GMV | GMV − Refund GMV | | Bengaluru ₹3,21,23,771.74 |
| Discounts | `SUM(discount)` | order | |
| Net Revenue | `SUM(net_revenue)` = 22% × (GMV − discount) + delivery fee | order | |
| Rider Cost | `SUM(rider_cost)`: ₹58 (00–03), ₹42 (04, 05, 22, 23), ₹34 otherwise | order | |
| Packaging Cost | `SUM(packaging_cost)`: ₹7 per delivered order | order | |
| Night Store Cost | allocated + unabsorbed (rule below) | store-night | ₹20,60,800 (16 stores × 56 nights × ₹2,300) |
| Contribution Margin | Variable CM − Night Store Cost | | night −₹6,31,513.43; day ₹1,40,30,313.76 |
| CM per Order | CM ÷ Delivered Orders | delivered order | night −21.52; day 97.17 |
| AOV | GMV ÷ Delivered Orders | delivered order | night 475.08; day 575.30 |
| Night Order Share | night delivered ÷ delivered with the hour filter removed | delivered order | 16.89% |
| Repeat Rate | customers with ≥ 2 delivered orders ÷ customers with ≥ 1, in context | customer | 85.72% night (7,687 of 8,968) |
| On-Time % | delivered with `on_time = 1` ÷ delivered | delivered order | night 80.31%; day 66.58% |
| Refund Rate | Refund GMV ÷ GMV | GMV | night 2.72%; day 1.81% |
| Experiment Lift % | (night orders per assigned user, free ÷ control) − 1 | **assigned user** (42,000) | +14.85% |
| Margin Lift per Assigned User % | same ratio on night variable CM per assigned user | assigned user | −30.96% |

## Store-night cost: why two parts

```
Night Store Cost = Allocated Store Cost + Unabsorbed Store Cost
```

- **Allocated:** each store-night's ₹2,300 is divided equally over its night orders
  (`FactOrders[store_cost_alloc]`). This part sums correctly over any slice of orders: city, store,
  hour, arm, customer or promo.
- **Unabsorbed:** a store-night with **zero orders** still costs ₹2,300. No order carries it, so
  it is held in `FactStoreCosts[unabsorbed_cost]`. The measure adds it only when all four night hours
  are visible and no customer, arm or promo filter is active, because those filters split cost by
  order and a zero-order night has no order. This is the same rule the Streamlit dashboard uses
  (`src/metrics/core.py: unabsorbed_cost`).
- **Check:** in the synthetic test, the arm totals plus the unabsorbed cost equal the overall total.
  City totals and store totals also equal the overall total. The real data has 0 zero-order
  store-nights, so every view adds up exactly.

Do **not** compute store cost as `SUM(FactStoreCosts[store_cost])` inside an hour or arm visual.
FactStoreCosts is not related to DimHour or DimExperimentGroup, so that sum would repeat the full
₹20.6 lakh in every row, which is double counting. `[Night Store Cost (store-night grain)]` exists
only for reconciliation cards.

## Experiment measures: the denominator is assigned users

`FactExperiment` has one row per **assigned** user, including the users who never ordered. Every
experiment rate divides by `[Assigned Users]`, never by ordering customers. This is the
intention-to-treat (ITT) estimate the readout reports.

Confidence intervals, p-values and Holm-adjusted p-values are not recomputed in DAX. DAX has no
Welch test or delta method, and a reimplementation would be one more thing to get wrong. They are
shown from `ExperimentResults` and `FactExperimentWeekly`, the validated Python outputs.

## What-if measures (HYPOTHETICAL)

The what-if measures are built on four numeric-range parameters: Night Fee, Share Free,
Night Stores and Demand Retention. `[Scenario Night CM]` reproduces `src/bonus/whatif.simulate()` with
the steady-state lift of +3.67% per ₹25 of fee cut, which is the weeks 15–16 estimate.
`validate_measures.py` compared the two over 72 parameter combinations, and the largest difference
was ₹0.00.

Assumptions, which the page must show:
- the fee response is linear between the two observed fee points (₹0 and ₹25);
- fees above ₹25 are an extrapolation;
- consolidating stores keeps `Demand Retention` of orders;
- costs are as observed.

## Field parameter (metric switcher)

Modeling → New parameter → Fields:

```dax
Metric Selector = {
    ("Contribution Margin", NAMEOF ( '_Measures'[Contribution Margin] ), 0),
    ("CM per Order", NAMEOF ( '_Measures'[CM per Order] ), 1),
    ("Delivered Orders", NAMEOF ( '_Measures'[Delivered Orders] ), 2),
    ("Net Revenue", NAMEOF ( '_Measures'[Net Revenue] ), 3),
    ("AOV", NAMEOF ( '_Measures'[AOV] ), 4),
    ("On-Time %", NAMEOF ( '_Measures'[On-Time %] ), 5),
    ("Refund Rate", NAMEOF ( '_Measures'[Refund Rate] ), 6)
}
```

## Calculation group (time intelligence and period comparison)

This needs Tabular Editor (External tools). Create a calculation group named `Period Compare`
with the column `Comparison`:

```dax
// Item: Selected
SELECTEDMEASURE ()

// Item: Night only
CALCULATE ( SELECTEDMEASURE (), DimHour[period] = "Night" )

// Item: Day only
CALCULATE ( SELECTEDMEASURE (), DimHour[period] = "Day" )

// Item: Since launch
CALCULATE ( SELECTEDMEASURE (), DimDate[is_post_launch] = TRUE () )

// Item: Pre-launch
CALCULATE ( SELECTEDMEASURE (), DimDate[is_post_launch] = FALSE () )

// Item: Week over week %
VAR cur = SELECTEDMEASURE ()
VAR wk = MAX ( DimDate[week_num] )
VAR prev = CALCULATE ( SELECTEDMEASURE (), REMOVEFILTERS ( DimDate ), DimDate[week_num] = wk - 1 )
RETURN DIVIDE ( cur - prev, ABS ( prev ) )
```

Set the format-string expression of `Week over week %` to `"0.0%"`.

Rules for using the group:
- Do not apply it to experiment measures, which have no date grain.
- Do not apply it to the store-cost reconciliation measure.

## Dynamic titles and narrative

`[Headline Narrative]` and `[Dynamic Title CM]` return text for card titles (Format → Title →
fx). Add similar measures per page as needed.

The recommendation narrative is not generated in DAX. It comes from
`CityRecommendations[action]`, `[evidence]` and `[assumptions]`, the validated engine output, and is
shown in a table or a multi-row card.
