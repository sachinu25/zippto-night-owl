"""Semantic catalog given to the LLM: tables, columns, validated metric definitions."""

from src.metrics import totals

_LIST = "\n".join(f"  {n}: {', '.join(totals.columns_of(c))}" for n, c in totals.NAMES.items())
SCHEMA = """
DuckDB database (read-only). All money in INR. All timestamps IST. Data = cleaned DELIVERED orders,
16 weeks (2026-08-03 .. 2026-11-22). Night launched 2026-09-28 (week 9).

ORDER DATA EXISTS ONLY AS GROUP TOTALS (at least 10 orders per group; there are no order or customer rows)
Every table below holds ALL delivered orders, split differently. Use exactly one, the first that has the columns you need;
never join or add two of them. Number of orders = SUM(orders), never COUNT(*). Mean of x = SUM(x) / SUM(orders).
Measures in each table: orders, gmv, discount, delivery_fee, refund_amount, goods_margin (= 22% x (gmv - discount)), net_revenue,
  rider_cost, packaging_cost, variable_cm, store_cost_alloc, cm (= variable_cm - store_cost_alloc), delivered_minutes (sum),
  on_time_orders, refunded_orders, promo_orders. Columns ending in _sq or containing _x_ are sums of squares and products for error margins only.
Columns to split and filter by: city ('Bengaluru','Mumbai','Gurugram','Hyderabad'), store_id, order_date (IST), week_num (1-16; 9-16 = since launch),
  month (8-11), weekday (1 = Monday), hour_ist (0-23), hour_band ('00-04 Night','06-12 Morning','12-17 Afternoon','17-22 Evening','22-24 Late'),
  period ('Night','Day'), is_night, is_post_launch, experiment_group ('free_delivery','control'), promo_code ('No code','SAVE15','NIGHT15'),
  signup_cohort ('<3m','3-6m','6-12m','12m+'), basket ('Under 200','200-399','400-699','700+')
@LIST@

TABLE customer_counts  -- distinct customers, which cannot be added up over time, stores or promo codes
  time_window ('since launch','before launch','all 16 weeks','weeks 9-10', ...), period ('All','Night','Day'), split_by ('' = no split, 'city', 'city, experiment_group', ...),
  city, store_id, experiment_group, signup_cohort, week_num, month, hour_ist, weekday, is_weekend, hour_band, promo_code, basket, customers, repeat_customers (2+ orders), orders
  Always filter time_window, period and split_by to one value each.

TABLE store_nights  -- one row per night-enabled store x night since launch (896 rows, incl. zero-order nights)
  store_id, city, night_date, week_num, weekday, n_orders, gmv, store_cost (2300), cost_per_order, unabsorbed_cost

TABLE experiment_groups  -- the 42,000 assigned users as totals per group, city and signup_cohort (users without orders included)
  experiment_group, city, signup_cohort, assigned_users, night_orders, night_buyers, night_repeaters, day_orders, night_variable_cm, total_variable_cm, total_net_revenue

VIEW city_night_pnl     city, night_orders, gmv, net_revenue, rider_cost, packaging_cost, variable_cm, store_cost, cm, cm_per_order
VIEW hourly_pnl         hour_ist, period, orders, aov, net_revenue, rider_cost, store_cost, cm, cm_per_order   (since launch)
VIEW experiment_summary experiment_group, assigned_users, night_orders, night_orders_per_user, night_conversion,
                        day_orders_per_user, night_variable_cm_per_user, total_variable_cm_per_user

VALIDATED ANALYSIS TABLES (outputs of the tested pipeline - prefer them over recomputing)
TABLE store_break_even      store_id, city, orders, avg_orders_per_night, vcm_po, vcm_po_paid, break_even_orders,
                            break_even_orders_if_all_paid, gap_orders_per_night, night_cm (8 weeks), cm_po,
                            share_nights_above_be, status
TABLE city_recommendations  city, category ('Expand','Maintain','Optimize','Restrict'), confidence, recommended_night_stores,
                            action, observed_night_cm_8wk, observed_cm_per_night_order, observed_orders_per_store_night,
                            paid_break_even_orders, weekly_night_order_trend_pct, cm_all_pay_4_stores_base,
                            cm_recommended_conservative, cm_recommended_base, cm_recommended_optimistic (HYPOTHETICAL),
                            retention_break_even (vs closing), retention_to_beat_waiting (vs 4 paid stores), evidence, assumptions
TABLE experiment_results    metric, treatment_mean, control_mean, abs_diff, ci_low, ci_high, p_value, rel_lift_pct,
                            rel_lift_ci_low, rel_lift_ci_high, n_t, n_c   (Welch tests, ITT, 95% CI)
TABLE experiment_weekly     week_num (9-16), treatment_mean, control_mean, rel_lift_pct, rel_lift_ci_low, rel_lift_ci_high,
                            p_value, n_t, n_c   (night orders per assigned user, by week)
TABLE forecast_daily        date, series ('Total' or a city), model, forecast, lo80, hi80, lo95, hi95, label ('FORECAST')
                            -- 28 days after the data ends (2026-11-23 .. 2026-12-20). Always call it a forecast.
TABLE forecast_accuracy     backtest scores per series and model (MAE, RMSE, WAPE, bias)
TABLE scenario_presets      scenario, kind ('OBSERVED'/'HYPOTHETICAL'), assumptions, night_orders, net_revenue,
                            total_operating_cost, cm, break_even_orders_per_store_night, cm_vs_observed, cm_<city>
TABLE scenarios             scenario, night_orders, night_cm_8wk, cm_per_order, cm_<city>   (HYPOTHETICAL what-ifs A-H)
TABLE customer_segments     segment, customers, avg_orders, avg_night_orders, avg_night_share, avg_discount_share,
                            total_cm, avg_cm, night_cm_total, share_of_customers, share_of_cm, recommended_action
TABLE segment_validation    segment, rule, customers, holdout_metric, segment_mean, comparison_mean, comparison,
                            p_holm, validated   (only validated segments should be presented as real)
TABLE cost_waterfall        period, step, total_inr, per_order_inr   (since launch)

DECISION RISK TABLES (HYPOTHETICAL; 8 weeks, everyone pays INR 25, 90% retention after consolidation unless stated)
refund_treatment is 'none' (official CM), 'margin' (goods margin on refunds reversed) or 'full' (refund written off):
filter on one value, never sum across them.
TABLE decision_city_options    city, refund_treatment, stores (4,3,2,0 = close), option, recommended, cm, cm_lo95, cm_hi95,
                               p_positive, p_best, best_point, orders_per_store_night, load_observed (false = load never
                               observed on average, do not recommend), busiest_city_average_load, max_observed_store_night
TABLE decision_tornado         driver, low_setting, high_setting, cm_low, cm_high, basis, base_cm, swing, sign_can_flip
TABLE decision_monte_carlo     prior ('central','pessimistic'; judgement, not data), refund_treatment, mean, p05, p50, p95,
                               p_positive, retention_min, retention_mode, retention_max
TABLE decision_cost_of_waiting city, refund_treatment, stores, cm_wait_8wk, cm_plan_8wk, cost_of_waiting_per_week,
                               retention_to_beat_waiting, retention_to_beat_closing
TABLE pilot_precision          city, stores, pilot_weeks (4,8,12,26), break_even_retention, break_even_retention_refund_margin,
                               assumed_retention, gap_pp, se_pp, smallest_detectable_gap_pp, conclusive, weeks_needed
TABLE pilot_rules              city, true_retention, rule, p_stop, p_wrong
TABLE plan_accounting          refund_treatment, discount_share, zippto_bears_pct (22, 61, 100), refund_label, discount_label, plan_cm, plan_lo95, plan_hi95,
                               p_positive, all_pay_4_stores_cm, gain_vs_4_stores   (one row per accounting view: never sum)
TABLE accounting_by_city       refund_treatment ('none','margin','full'), refund_label, zippto_bears_pct (22, 61, 100), city, plan_stores, plan_cm, best_stores (0 = close nights), best_cm
TABLE plan_break_even_conditions  lever, label, unit, setting, break_even, profitable_when ('higher'/'lower'), no_effect, cm_now

EVIDENCE TABLES (outputs of tested engines; 'evidence' says OBSERVED, CAUSAL, FORECAST, HYPOTHETICAL or JUDGEMENT)
TABLE facts                    topic, fact, statement, value, low, high, range_type, unit, evidence, source   -- one row per headline number; look here first
TABLE store_routing            period, city, stores, repeat_pairs, same_store_pct, expected_if_random_pct, diff_pp, ci_low_pp, ci_high_pp
TABLE demand_as_if_closure     exposure, customers, pre_orders, night_orders (per customer, 8 weeks), night_active_pct, se
TABLE delivery_promise         stores, travel_share, mean_minutes, extra_minutes, within_15_min_pct, within_18_min_pct, within_20_min_pct, within_25_min_pct   (HYPOTHETICAL below 4 stores)
TABLE demand_by_delivery_speed band (minutes), customers, later_night_orders, reordered_pct, se
TABLE break_even_basket        fee_status, fee, orders, break_even_basket, loss_making_orders, loss_making_pct, loss_on_those_orders
TABLE order_size_margin        fee_status, band, orders, vcm_per_order, variable_cm, loss_making_pct, share_of_orders_pct
TABLE minimum_order            fee_status, minimum_basket, orders_lost, orders_lost_pct, margin_change
TABLE one_lever                basis, lever, unit, needed, current   (change that brings the night margin to zero on its own)
TABLE churn_by_orders          orders_in_4_weeks, customers, expected_silent_pct (if nobody ever leaves), actual_silent_pct, se_pp
TABLE churn_drivers            feature, label, odds_ratio, lo95, hi95, p_value, effect_size
TABLE churn_models             model, auc, auc_lo95, auc_hi95, brier, log_loss, predicted_silent_pct, actual_silent_pct
TABLE experiment_checks        spec, family, lift_pct, lo95, hi95, p_value, n_users, reported, excludes_zero   (17 analyses of the same experiment)
TABLE experiment_peeking       week, week_num, weekly_lift_pct, cumulative_lift_pct, lo95, hi95, all_looks_lo, all_looks_hi, lift_needed_to_pay_pct
TABLE experiment_price_of_order time_window, free_orders_per_user, paid_orders_per_user, users_per_extra_order, fee_given_up_per_extra_order, lo95, hi95, margin_of_a_paid_order
TABLE forecast_totals          series, model, forecast_28d, lo80, hi80, lo95, hi95, error_pct, bias_pct, origins_used, last_28d
TABLE forecast_vs_simple       series, chosen, simple_rule, origins, wape_chosen_pct, wape_simple_pct, gain_pp, gain_lo95, gain_hi95, clearly_better
TABLE forecast_scenarios       scenario, kind, orders_28d, cm_28d, orders_<city>
TABLE capacity_plan            city, scenario, stores, peak_hour_orders, peak_per_store, peak_per_store_p95, most_handled_so_far, riders_needed_average, riders_needed_p95, riders_active_per_night_now
TABLE monitor_weekly           city, week_num, measure, label, value, centre, lower, upper, orders, status
TABLE monitor_status           city, measure, label, latest_week, latest, average, action_line, breached, signal, trend_per_week, trend_p, status ('OK','Watch','Action')
TABLE monitor_tripwires        city, stores, week (1-8 after the change), orders_if_all_follow, orders_if_90_follow, break_even_orders, stop_below, stop_below_share_pct

RULES
- There are no customer or order ids. Never SELECT *.
- Label simulator and recommendation P&L as HYPOTHETICAL and forecasts as FORECAST.
- "since launch" => WHERE is_post_launch. Night => is_night.
- Contribution margin per night order must include the FULL store cost: use city_night_pnl, or
  (SUM(variable_cm) - SUM(store_cost) from store_nights) / orders. SUM(cm) from an orders_by_ table gives the same total
  because every store-night had orders.
- Experiment metrics per user must use experiment_groups or experiment_summary (all assigned users are the denominator).
- Repeat rate = repeat_customers / customers from customer_counts.
- Refund rate = SUM(refund_amount)/SUM(gmv). On-time % = SUM(on_time_orders) / SUM(orders).
""".replace("@LIST@", _LIST)

EXAMPLES = [
    ("Which city loses the most money at night?",
     "SELECT city, night_orders, ROUND(cm, 0) AS night_cm_inr, ROUND(cm_per_order, 2) AS cm_per_night_order "
     "FROM city_night_pnl ORDER BY cm_per_order"),
    ("What is the night repeat rate?",
     "SELECT customers AS night_customers, repeat_customers AS repeaters, ROUND(100.0 * repeat_customers / customers, 2) AS repeat_rate_pct "
     "FROM customer_counts WHERE time_window = 'since launch' AND period = 'Night' AND split_by = ''"),
]
