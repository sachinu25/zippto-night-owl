"""Rule-based semantic parser: one metric, up to two breakdowns, any filters -> one validated SQL query. No model, no cost.

"Refund rate by city at night in October" becomes Query(metric='refund_rate', dims=['city'], filters={night, October}). Safety rules:

  * Only the metrics, breakdowns and filter values listed here can reach the SQL; the user's words never do.
  * Every word must be understood. If a word is left over ("refund rate for perishables"), the assistant says which word it could
    not use and asks, instead of silently answering a different question.
  * Averages and rates carry a 95% margin, and the text says when a gap between groups is no bigger than chance.

The data holds group totals, not orders. Each group also carries sums of squares, so a mean, a rate and a share get exactly the
margin the order rows would give. build() picks the smallest published table that has every column the question needs.

Follow-ups ("and in Mumbai?", "by hour") change the previous query; `why` questions split a margin gap into its P&L lines.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field, replace

import pandas as pd
from scipy.stats import norm

from src.metrics import totals

CITY = {"bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru", "mumbai": "Mumbai", "bombay": "Mumbai", "gurugram": "Gurugram", "gurgaon": "Gurugram",
        "hyderabad": "Hyderabad", "hyd": "Hyderabad"}
MONTHS = {"august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTH_NAME = {8: "August", 9: "September", 10: "October", 11: "November"}


# ----------------------------------------------------------------------------- what can be measured
def _mean(x):
    return f"SUM({x}) / SUM(orders)", f"SQRT(GREATEST(SUM({x}_sq) - SUM({x}) * SUM({x}) / SUM(orders), 0) / NULLIF(SUM(orders) - 1, 0) / SUM(orders))"


def _rate(x, y):
    """100 * SUM(x) / SUM(y) with its delta-method standard error."""
    r = f"(SUM({x}) / SUM({y}))"
    return f"100.0 * SUM({x}) / SUM({y})", (f"100.0 * SQRT(GREATEST(SUM({x}_sq) - 2 * {r} * SUM({x}_x_{y}) + {r} * {r} * SUM({y}_sq), 0) / NULLIF(SUM(orders) - 1, 0) * SUM(orders)) / SUM({y})")


def _share(count, n="orders"):
    """A share of all orders (or customers) and its standard error; `count` is a column or expression counting those that qualify."""
    p = f"(SUM({count}) * 1.0 / SUM({n}))"
    return f"100.0 * {p}", f"100.0 * SQRT({p} * (1 - {p}) / NULLIF(SUM({n}) - 1, 0))"


@dataclass(frozen=True)
class Metric:
    label: str
    pattern: str
    value: str
    se: str = ""                 # standard error; empty for totals, which are full counts
    unit: str = "INR"            # INR | % | n | min
    good: str = "high"           # which direction is good: high | low | ""
    additive: bool = False       # parts add up to the total, so shares make sense
    how: str = ""
    source: str = "orders"


def _m(label, pattern, pair, **kw):
    return Metric(label, pattern, pair[0], pair[1], **kw)


STORE = "store cost is INR 2,300 per store-night, spread over that night's orders"
METRICS: dict[str, Metric] = {
    "orders_per_store_night": Metric("Orders per store-night", r"(orders|volume)( delivered)? (per|a|each|every) (night )?store.?(night|per night)?|store utili[sz]ation", "AVG(n_orders)",
                                     "STDDEV_SAMP(n_orders) / SQRT(COUNT(*))", "n", "high", how="Mean delivered orders per open store and night, nights without orders included.", source="store_nights"),
    "orders_per_day": Metric("Orders per day", r"orders? (delivered |placed )?(per|a|each|every) (night|day)|(daily|nightly) (order(s)?|volume)( volume)?", "SUM(orders) * 1.0 / COUNT(DISTINCT order_date)", "", "n", "high",
                             how="Delivered orders divided by the number of dates in this scope."),
    "cm_per_day": Metric("Margin per day", r"(los(e|es|ing|s)|earn(s|ing)?|mak(e|es|ing)|margin|profit|cm)( money| profit)? (in |on )?(per|an?|each|every|on an average) (average )?(night|day)(?! order)", "SUM(cm) / COUNT(DISTINCT order_date)",
                         how="Contribution margin divided by the number of dates in this scope; " + STORE + "."),
    "cm_pct": _m("Margin as % of net revenue", r"(contribution |profit |net )?margin (percentage|percent|%|pct|rate)|(percentage|percent|%) (profit |contribution )?margin", _rate("cm", "net_revenue"), unit="%", how="Contribution margin divided by net revenue; " + STORE + "."),
    "repeat_rate": Metric("Repeat rate", r"repeat (rate|share|purchase\w*|orders?|customers?|buyers?)|\brepeat\b|re-?order(ing)?( rate)?", "", "", "%", "high",
                          how="Of the customers with at least one order in this scope, the share with two or more.", source="customers"),
    "orders_per_customer": Metric("Orders per customer", r"orders? per (active )?(customer|user|person|shopper)|(order|purchase|buying) frequency|\bfrequency\b|how often( do)?( customers| people| users)?( order)?",
                                  "SUM(orders) * 1.0 / SUM(customers)", "", "n", "high", how="Delivered orders divided by customers with at least one order in this scope.", source="customers"),
    "night_share": _m("Night share of orders", r"night (order )?share|(share|proportion|percent(age)?|part|fraction) of (all )?(orders?|volume)?\s*(that |which )?(are |is |come |comes |placed )?(at |from |in )?(the )?night( orders)?|how much of .* at night",
                      _share("CASE WHEN is_night THEN orders ELSE 0 END"), unit="%", good="", how="Night orders divided by all delivered orders."),
    "refund_amount": Metric("Refunded amount", r"refund(ed|s)? (amount|value|total|cost)s?|(amount|value|total|money|cost) (of |in |for )?(the )?refund(ed|s)?|how much (was |is |did we |do we )?(money )?(was )?refund(ed)?", "SUM(refund_amount)",
                            unit="INR", good="low", additive=True, how="Refunds counted in the hour, city and group of the original order."),
    "refunded_orders": _m("Orders refunded", r"refunded orders|orders? (that |which )?(were|was|got|are) refunded|share of orders refunded", _share("refunded_orders"), unit="%", good="low", how="Orders with a refund divided by delivered orders."),
    "refund_rate": _m("Refund rate (refunds as % of GMV)", r"refund(s|ed)?( rate| percentage| ratio| share| %)?|money back", _rate("refund_amount", "gmv"), unit="%", good="low", how="Refunded value divided by GMV; refunds follow the original order."),
    "promo_share": _m("Orders with a promo code", r"(share|proportion|percent(age)?) of (orders )?(with |using )?(a )?(promo\w*|discount(ed)?|codes?)( orders| codes?)?|(promo\w*( code)?|code|coupon|discount|discounted orders?) (use|usage|share|uptake)|how many (orders )?(use|used) (a )?(promo|code|coupon)( code)?",
                      _share("promo_orders"), unit="%", good="", how="Orders with a discount divided by delivered orders."),
    "discount_total": Metric("Discounts given", r"(total|amount|value|cost|money) (of |in |on |spent on )?(the )?(discounts?|promos?|promotions)|discounts? (amount|value|total|cost|given|spend)|how much (do we |did we |is |was )?(give |given |spend |spent )?(in |on )?(discounts?|promos?)",
                             "SUM(discount)", unit="INR", good="low", additive=True, how="Face value of promo discounts. Who pays for them is not in the data."),
    "discount_rate": _m("Discount rate (discounts as % of GMV)", r"discount( rate| percentage| share| %)?s?|promo\w* rate", _rate("discount", "gmv"), unit="%", good="low", how="Discounts divided by GMV."),
    "aov": _m("Average order value", r"\baov\b|average (order|basket|ticket|bill)( value| size)?|basket( size| value)?s?|(order|ticket) (size|value)|spend(ing)?( per order)?|bill size", _mean("gmv"), how="Mean GMV per delivered order, before discount."),
    "late_rate": _m("Orders delivered late", r"late (rate|share|orders?|deliver\w+)|(orders?|deliver\w+) (that |which )?(are |were |arrive[sd]? |is )?late|\blate\b(?! night)|delay(s|ed)?|missed (the )?promise", _share("orders - on_time_orders"), unit="%", good="low",
                    how="Orders delivered after the promised time (15 minutes at night, 10 by day)."),
    "on_time": _m("On-time rate", r"on.?time( rate| share| delivery| deliveries| performance| %| percentage)?|punctual\w*|\bsla\b|promise kept|service level", _share("on_time_orders"), unit="%", good="high",
                  how="Orders delivered within the promised time (15 minutes at night, 10 by day)."),
    "delivery_minutes": _m("Delivery time", r"(average )?deliver\w* (time|minutes|speed|duration)s?|(time|minutes) to deliver|how (long|fast|quick\w*|slow)( (does|do|is|are))?( (a |the )?deliver\w*)?( take)?|(fast|slow)(est|er)?( deliver\w*)?", _mean("delivered_minutes"), unit="min", good="low",
                           how="Mean minutes from order to delivery."),
    "variable_cm_per_order": _m("Margin per order before store cost", r"variable (contribution )?(margin|cm)( per order)?|(margin|profit|cm) (per order )?(before|without|excluding|ex) (the )?store costs?", _mean("variable_cm"),
                                how="Net revenue minus rider and packaging cost, per order. Store cost is left out."),
    "cm_per_order": _m("Contribution margin per order", r"(contribution )?(margin|profit\w*|cm|loss(es)?|economics) (on |for )?(per|an?|each|every) (average )?(night |day )?order|(lose|loses|losing|earn|earns|make|makes)( money)? (per|on each|on every|on an?) (night |day )?order|unit economics|(margin|profit) per order",
                       _mean("cm"), how="Net revenue minus rider, packaging and night store cost, per order; " + STORE + "."),
    "cm": Metric("Contribution margin", r"(contribution |profit )margins?|\bcm\b|margins?|profit(s|able|ability)?|unprofitable|(los(e|es|ing|t)|mak(e|es|ing)|earn(s|ing)?|made) (the )?(most |least |more |less )?(money|profit)?|loss.?making|loss(es)?|p&l|bottom line", "SUM(cm)", unit="INR", additive=False,
                 how="Net revenue minus rider, packaging and night store cost; " + STORE + "."),
    "net_revenue_per_order": _m("Net revenue per order", r"(net )?revenue (per|an?|each) order", _mean("net_revenue"), how="22% of GMV after discount, plus the delivery fee, per order."),
    "net_gmv": Metric("Net GMV", r"net gmv|gmv (net of|after|minus|less) refunds", "SUM(gmv) - SUM(refund_amount)", additive=True, how="GMV minus refunds."),
    "net_revenue": Metric("Net revenue", r"(net )?revenue|income", "SUM(net_revenue)", additive=True, how="22% of GMV after discount, plus delivery fees."),
    "gmv": Metric("GMV", r"\bgmv\b|(gross )?(sales|turnover|merchandise value)", "SUM(gmv)", additive=True, how="Basket value of delivered orders before discount."),
    "rider_cost_per_order": _m("Rider cost per order", r"(rider|courier|delivery|last.?mile) costs?( per order)?", _mean("rider_cost"), good="low", how="Cost sheet rate for the order's hour."),
    "store_cost_per_order": _m("Store cost per order", r"(night )?(store|fixed) costs?( per order)?", _mean("store_cost_alloc"), good="low", how="INR 2,300 per store-night, spread over that night's orders; zero by day."),
    "fee_per_order": _m("Delivery fee per order", r"(average )?(delivery )?fees?( collected| income| revenue)?( per order)?", _mean("delivery_fee"), how="Fee charged, free deliveries counted as zero."),
    "customers": Metric("Customers", r"(number of |how many |active |unique |distinct )*(customers|users|buyers|shoppers|people)( ordered| order| shop)?", "SUM(customers)", unit="n", how="Customers with at least one delivered order in this scope. A customer can appear in several groups.", source="customers"),
    "orders": Metric("Delivered orders", r"(number of |how many |total )*(delivered |night |day )?(orders?|volumes?|demand)( volume| count| numbers?)?( (do|did) we (get|have|deliver))?|busy|busiest|quiet(est)?", "SUM(orders)", "SQRT(SUM(orders))", unit="n", additive=True,
                     how="Cleaned delivered orders. margin_95 is the random variation of a count this size."),
}


# ----------------------------------------------------------------------------- how it can be broken down
@dataclass(frozen=True)
class Dim:
    label: str
    pattern: str
    sql: str
    order: str = ""              # natural order for time-like breakdowns; empty = sort by the metric
    store_sql: str = ""          # expression on store_nights, if the breakdown exists there


_BY = r"(by|per|each|every|across|between|for each|for every|split by|broken down by|within|among|over)"
_DOW = "CASE {c} WHEN 1 THEN 'Mon' WHEN 2 THEN 'Tue' WHEN 3 THEN 'Wed' WHEN 4 THEN 'Thu' WHEN 5 THEN 'Fri' WHEN 6 THEN 'Sat' ELSE 'Sun' END"
DIMS: dict[str, Dim] = {
    "weekend": Dim("Part of week", r"weekends? (vs\.?|versus|and|or|compared (to|with)|against|than) (on )?(weekdays?|week days)|weekdays? (vs\.?|versus|and|or|compared (to|with)|against|than) (on )?weekends?",
                   "CASE WHEN weekday >= 6 THEN 'Weekend' ELSE 'Weekday' END", "", "CASE WHEN ISODOW(night_date) >= 6 THEN 'Weekend' ELSE 'Weekday' END"),
    "weekday": Dim("Day of the week", r"(day|days) of (the )?week|" + _BY + r" weekdays?|\band (weekday|day of the week)\b|" + _BY + r" day\b|(which|what) (week)?days?", _DOW.format(c="weekday"), "MIN(weekday)", _DOW.format(c="ISODOW(night_date)")),
    "hour_band": Dim("Time of day", r"(time|part)s? of (the )?day|(day|time).?(part|band|slot)s?", "hour_band", "MIN(hour_band)"),
    "city": Dim("City", _BY + r" (city|cities)|(which|what) (city|cities)|\bcit(y|ies)\b|city.?wise", "city", "", "city"),
    "store": Dim("Store", _BY + r" (dark |night )?(stores?|outlets?)(?!.?night)|(which|what) (dark |night )?(stores?|outlets?)|\bstores?\b(?!.?night)(?! cost)|store.?wise", "store_id", "", "store_id"),
    "hour": Dim("Hour", _BY + r" hours?|(which|what) (hours?|time)|hourly|hour.?wise|\bhours?\b", "LPAD(CAST(hour_ist AS VARCHAR), 2, '0') || ':00'", "MIN(hour_ist)"),
    "week": Dim("Week", _BY + r" weeks?|\band weeks?\b(?! ?\d)|(which|what) weeks?|weekly|week (by|on|over) week|over time|trend(ed|ing|s)?|evol\w+|chang(e|ed|ing)( over)?|(go|gone|went|going) (up|down)|increas\w+|decreas\w+|gr[eo]w\w*|ris(e|en|ing)|rose|fall(en|ing)?|fell|drop(ped|ping)?|declin\w+|improv\w+|worsen\w*", "week_num", "MIN(week_num)", "week_num"),
    "period": Dim("Period", r"(late.?)?nights?( time| orders?)? (vs\.?|versus|and|or|compared (to|with)|against|than|with) (the |in the |during the )?(day|daytime|days)( time| orders?)?|day(time)?s?( orders?)? (vs\.?|versus|and|or|compared (to|with)|against|than|with) (the |at )?nights?|" + _BY + r" period", "period", ""),
    "group": Dim("Experiment group", _BY + r" (experiment |test )?(group|arm)s?|free( delivery)?( customers| orders| users| group)? (vs\.?|versus|and|or|compared (to|with)|against|than) (paid|paying|control|charged)( delivery| customers| orders| users| group)?|(paid|paying)( delivery| customers| orders| users)? (vs\.?|versus|and|or|against|than) free( delivery| customers| orders| users)?|(treatment|test group) (vs\.?|versus|and) control",
                 "CASE WHEN experiment_group = 'control' THEN 'Pays INR 25' ELSE 'Free delivery' END", ""),
    "promo": Dim("Promo code", _BY + r" (promo\w*( codes?)?|codes?|coupons?)|(which|what) (promo\w*|code|coupon)( code)?|with (and|or|vs\.?|versus) without (a )?(promo|code|coupon|discount)( code)?", "promo_code", ""),
    "tenure": Dim("Time since sign-up", _BY + r" (tenure|sign.?up( cohort| date)?|customer age|cohort)|new(er)? (vs\.?|versus|and|or|compared (to|with)|against|than) (old|older|existing|established|long.?standing|loyal)( customers| users)?|\btenure\b", "CASE signup_cohort WHEN '<3m' THEN 'Under 3 months' WHEN '3-6m' THEN '3-6 months' WHEN '6-12m' THEN '6-12 months' ELSE 'Over a year' END",
                  "MIN(CASE signup_cohort WHEN '<3m' THEN 1 WHEN '3-6m' THEN 2 WHEN '6-12m' THEN 3 ELSE 4 END)"),
    "month": Dim("Month", _BY + r" months?|\band months?\b|monthly|(which|what) months?", "CASE month WHEN 8 THEN 'Aug' WHEN 9 THEN 'Sep' WHEN 10 THEN 'Oct' ELSE 'Nov' END", "MIN(month)", "STRFTIME(night_date, '%b')"),
    "basket": Dim("Basket (INR)", _BY + r" (basket|order) (size|value)s?( band)?s?", "basket", "MIN(CASE basket WHEN 'Under 200' THEN 1 WHEN '200-399' THEN 2 WHEN '400-699' THEN 3 ELSE 4 END)"),
}

UP = r"highest|most|best|top|largest|biggest|greatest|maximum|max|leading|strongest"
DOWN = r"lowest|least|worst|bottom|smallest|fewest|minimum|min|weakest|poorest"
STOP = set("""a an the of in on at to for from by with and or is are was were be been am do does did done has have had how what which who when where why whose that this these those there
it its we our us you your i me my they their them he she his her show give tell list find get see compare comparison compared versus vs between among across please can could would should 
may might much many more less than then as about into over under per each every all any some average mean total overall number rate figure figures value values level levels data result results
order orders customer customers zippto company business app now currently current so far still also just only same like look looks looking break broken down split breakdown rank ranked ranking sorted sort
delivery deliver delivered deliveries placed place made make come comes coming came happen happens happened during while since launch launched period time times percent percentage pct proportion share ratio
high low higher lower bigger smaller better worse good bad great large small different difference differ gap vary varies variation chart graph plot table report kpi metric metrics inr rs rupees money
hi hello thanks ok okay want need know let lets think there's what's whats performance performing perform go goes going up amount group groups if even night nights day days city store hour week exactly roughly
""".split())


@dataclass
class Query:
    metric: str = ""
    dims: list = field(default_factory=list)
    filters: dict = field(default_factory=dict)      # field -> (sql condition, words, sql condition for store_nights or None)
    direction: str = ""                              # "", "high", "low"
    top: int = 0
    why: bool = False
    leftover: list = field(default_factory=list)
    corrected: dict = field(default_factory=dict)
    follow_up: bool = False
    loss: bool = False                               # "lost the most money" ranks the most negative first

    def to_dict(self):
        return dict(metric=self.metric, dims=list(self.dims), filters={k: list(v) for k, v in self.filters.items()}, direction=self.direction, top=self.top, why=self.why)


# ----------------------------------------------------------------------------- reading the question
def _vocab() -> list[str]:
    words = set(CITY) | {w for w in MONTHS if len(w) > 4}
    words |= set("refund refunds refunded revenue margin profit profitable discount discounts basket weekend weekday weekly hourly delivery minutes orders customers repeat contribution promo store stores "
                 "hour hours city cities night average experiment forecast frequency tenure punctual turnover".split())
    return sorted(words)


VOCAB = _vocab()


def _correct(q: str) -> tuple[str, dict]:
    """Fix obvious typing mistakes in the words that matter ('gurugrm' -> 'gurugram'); the reading is always shown."""
    fixed = {}
    for w in set(re.findall(r"[a-z]{5,}", q)):
        if w in VOCAB or w in STOP:
            continue
        hit = difflib.get_close_matches(w, VOCAB, 1, 0.86)
        if hit and hit[0].rstrip("s") != w.rstrip("s") and not hit[0].startswith(w) and not w.startswith(hit[0]):
            fixed[w] = hit[0]
            q = re.sub(rf"\b{w}\b", hit[0], q)
    return q, fixed


USED = "¦"                                                          # marks words already understood; never matches a pattern


class _Text:
    """The question with understood parts blanked out, so whatever is left was not understood."""

    def __init__(self, q):
        self.q, self.left = q, q

    def take(self, pattern, blank=True):
        m = re.search(pattern, self.left)
        if m and m.group(0).strip():
            if blank:                                               # keep the spaces around it, so neighbours still match
                a, b = m.span()
                while self.left[a] == " ":
                    a += 1
                while self.left[b - 1] == " ":
                    b -= 1
                self.left = self.left[:a] + USED * (b - a) + self.left[b:]
            return m
        return None


def _clock(h, half):
    h = int(h)
    if half == "am":
        return h % 12
    if half == "pm":
        return h % 12 + 12
    return h


_WORDNUM = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "couple": 2, "couple of": 2, "few": 3}


def _filters(t: _Text) -> tuple[dict, list]:
    """Filters found in the text, and breakdowns implied by naming several values ('Mumbai vs Hyderabad')."""
    f, dims = {}, []
    # scope of weeks and dates
    m = t.take(r"(all|whole|full|entire) (16 weeks|period|data( ?set)?|16 week period)|all.?time|(over|across) all weeks|(including|and) (before|pre).?launch|entire 16 weeks")
    if m:
        f["scope"] = ("", "all 16 weeks", None)
    if t.take(r"(before|prior to|until) (the )?(night |night.?delivery )?(launch|night delivery( existed| started)?)|pre.?launch"):
        f["scope"] = ("NOT is_post_launch", "before the night launch (weeks 1-8)", None)
    if t.take(r"(since|after|post) (the )?(night )?launch|post.?launch"):
        f["scope"] = ("is_post_launch", "since launch", "")
    m = t.take(r"\b(after|since|from|starting|before|until|till|up to) week (\d{1,2})\b(?!\s*(to|-|–|until|through|till)\s*(week )?\d)")
    if m:
        n, a, b = int(m[2]), 1, 16
        a, b = (n + 1, 16) if m[1] == "after" else (n, 16) if m[1] in ("since", "from", "starting") else (1, n - 1) if m[1] == "before" else (1, n)
        f["weeks"] = (f"week_num BETWEEN {a} AND {b}", f"weeks {a}-{b}", f"week_num BETWEEN {a} AND {b}")
    m = None if m else t.take(r"(from |between )?weeks? (\d{1,2})\s*(to|-|–|until|through|and|till)\s*(weeks? )?(\d{1,2})\b")
    if m:
        a, b = sorted((int(m[2]), int(m[5])))
        if m[3] == "and" and not (m[1] or "").startswith("between"):
            f["weeks"] = (f"week_num IN ({a}, {b})", f"weeks {a} and {b}", f"week_num IN ({a}, {b})")
        else:
            f["weeks"] = (f"week_num BETWEEN {a} AND {b}", f"weeks {a}-{b}", f"week_num BETWEEN {a} AND {b}")
    elif "weeks" not in f:
        w = []
        while (m := t.take(r"(vs\.?|versus|against|and|with|to)?\s*(in |for |during |of )?weeks? (\d{1,2})\b")) is not None:
            w.append(int(m[3]))
        if w:
            w = sorted(set(w))
            c = f"week_num IN ({', '.join(map(str, w))})"
            f["weeks"] = (c, "week " + str(w[0]) if len(w) == 1 else "weeks " + " and ".join(map(str, w)), c)
            if len(w) > 1:
                dims.append("week")
    if "weeks" not in f:
        m = t.take(r"(in |over |for |during )?(the )?(last|latest|past|most recent|final) (\d{1,2}|two|three|four|five|six|couple of|couple|few)? ?weeks?")
        if m:
            n = _WORDNUM.get(m[4], None) or int(m[4] or 1)
            n = max(1, min(16, n))
            c = f"week_num BETWEEN {17 - n} AND 16" if n > 1 else "week_num = 16"
            f["weeks"] = (c, f"the last {n} weeks of data ({17 - n}-16)" if n > 1 else "the latest week in the data (week 16)", c)
        elif t.take(r"(in |during )?(the )?(launch|first|opening) (week|fortnight|two weeks)"):
            c = "week_num IN (9, 10)" if re.search("fortnight|two weeks", t.q) else "week_num = 9"
            f["weeks"] = (c, "the first two weeks after launch" if "IN" in c else "the launch week (week 9)", c)
    m = t.take(r"(on )?(the )?(\d{1,2})(st|nd|rd|th)?( of)? (aug|sep|oct|nov)[a-z]*\b") or t.take(r"(on )?(the )?(aug|sep|oct|nov)[a-z]* (\d{1,2})(st|nd|rd|th)?\b")
    if m:
        g = m.groups()
        day, mon = (int(g[2]), MONTHS[g[5]]) if g[2].isdigit() else (int(g[3]), MONTHS[g[2]])
        lo, hi = pd.Timestamp("2026-08-03"), pd.Timestamp("2026-11-22")
        try:
            d = pd.Timestamp(year=2026, month=mon, day=day)
        except ValueError:
            d = pd.NaT
        if pd.isna(d) or not lo <= d <= hi:
            f["error"] = ("", "The data covers 3 August to 22 November 2026, so that date cannot be answered.", None)
        else:
            f["date"] = (f"order_date = DATE '{d.date()}'", f"{day} {MONTH_NAME[mon]} 2026", f"night_date = DATE '{d.date()}'")
    else:
        months = []
        while (m := t.take(r"(vs\.?|versus|against|and|with|to|than)?\s*(in |for |during |of )?\b(august|september|october|november|aug|sept|sep|oct|nov)\b")) is not None:
            months.append(MONTHS[m[3]])
        if months:
            months = sorted(set(months))
            c = ", ".join(map(str, months))
            f["month"] = (f"month IN ({c})", " and ".join(MONTH_NAME[x] for x in months), f"MONTH(night_date) IN ({c})")
            if len(months) > 1:
                dims.append("month")
    t.take(r"\b2026\b")
    # place
    cities = []
    while (m := t.take(r"(vs\.?|versus|against|and|or|than|with|,)?\s*(in |for |of |at |from )?\b(" + "|".join(CITY) + r")('s)?\b")) is not None:
        cities.append(CITY[m[3]])
    if cities:
        cities = list(dict.fromkeys(cities))
        c = "city IN (" + ", ".join(f"'{x}'" for x in cities) + ")"
        f["city"] = (c, " and ".join(cities), c)
        if len(cities) > 1:
            dims.append("city")
    stores = []
    while (m := t.take(r"(vs\.?|versus|against|and|,)?\s*(in |for |of |at )?(store )?\b(s(?:ben|mum|gur|hyd)0\d)\b")) is not None:
        stores.append(m[4].upper())
    if stores:
        stores = list(dict.fromkeys(stores))
        c = "store_id IN (" + ", ".join(f"'{x}'" for x in stores) + ")"
        f["store"] = (c, "store " + " and ".join(stores), c)
        if len(stores) > 1:
            dims.append("store")
    # hours of the clock
    m = t.take(r"(between |from )?(\d{1,2})(:00)?\s*(am|pm)?\s*(to|and|-|–|until|till)\s*(\d{1,2})(:00)?\s*(am|pm)\b") or t.take(r"(between |from )?(\d{1,2})(:00)\s*(am|pm)?\s*(to|and|-|–|until|till)\s*(\d{1,2})(:00)\s*(am|pm)?")
    if m:
        a, b = _clock(m[2], m[4] or m[8]), _clock(m[6], m[8])
        hrs = [h % 24 for h in range(a, b if b > a else b + 24)] or [a]
        f["hour"] = (f"hour_ist IN ({', '.join(map(str, hrs))})", f"{a:02d}:00-{(hrs[-1]):02d}:59 IST", None)
    else:
        m = t.take(r"(at |around |during |in )?(the )?\b(\d{1,2})(:00)?\s*(am|pm)\b( hour)?") or t.take(r"(at |around |during )?(the )?\b(\d{1,2})(:00)()\b( hour)?") or t.take(r"(at |in )?(the )?hour (\d{1,2})()()\b")
        if m:
            h = _clock(m[3], m[5]) % 24
            f["hour"] = (f"hour_ist = {h}", f"{h:02d}:00-{h:02d}:59 IST", None)
    days = []
    while (m := t.take(r"(vs\.?|versus|against|and|or|than|with|,)?\s*(in |for |of |at |on )?\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b")) is not None:
        days.append(DAYS.index(m[3]) + 1)
    if days:
        days = sorted(set(days))
        c = ", ".join(map(str, days))
        f["dow"] = (f"weekday IN ({c})", " and ".join(DAYS[x - 1].title() + "s" for x in days), f"ISODOW(night_date) IN ({c})")
        if len(days) > 1:
            dims.append("weekday")
    # kind of order or customer
    if t.take(r"\bnight ?15\b"):
        f["promo"] = ("promo_code = 'NIGHT15'", "orders with NIGHT15", None)
    elif t.take(r"\bsave ?15\b"):
        f["promo"] = ("promo_code = 'SAVE15'", "orders with SAVE15", None)
    elif t.take(r"without (a |any )?(promo\w*|code|coupon|discount)( code)?|undiscounted( orders)?|full.?price( orders)?"):
        f["promo"] = ("promo_code = 'No code'", "orders without a discount", None)
    elif t.take(r"with (a |any )?(promo\w*|code|coupon|discount)( code)?|discounted orders"):
        f["promo"] = ("promo_code <> 'No code'", "orders with a discount", None)
    if t.take(r"(in |for |from |among )?(the )?(free.?delivery|treatment|test) (group|customers|users|arm|orders)|(customers |users |people )?(who |that )?(get|got|had|with|have) free delivery|free (night )?orders"):
        f["group"] = ("experiment_group = 'free_delivery'", "customers given free night delivery", None)
    elif t.take(r"(in |for |from |among )?(the )?(control|paying|paid|charged) (group|customers|users|arm|orders)|(customers |users |people )?(who |that )(pay|paid)( the)?( fee| inr 25)?"):
        f["group"] = ("experiment_group = 'control'", "customers who pay INR 25 at night", None)
    if t.take(r"\bnew(er)? (customers|users)|(customers|users) (who )?(joined|signed up) (recently|in the last (3|three) months)|recent sign.?ups"):
        f["tenure"] = ("signup_cohort = '<3m'", "customers who joined under 3 months before launch", None)
    elif t.take(r"(old|older|existing|established|long.?standing) (customers|users)|(customers|users) (who )?(joined|signed up) (over|more than) (a|one) year ago"):
        f["tenure"] = ("signup_cohort = '12m+'", "customers who joined over a year before launch", None)
    size = r"(above|over|more than|greater than|at least|worth more than|worth over|below|under|less than|smaller than|worth less than)"
    m = t.take(rf"(orders? |baskets? )?{size} (?:inr|rs\.?|₹) ?(\d{{2,5}})") or t.take(rf"(orders? |baskets? )?{size} (\d{{2,5}}) (?:rupees|inr|rs)\b") or t.take(rf"(orders? |baskets? ){size} (\d{{3,5}})\b")
    if m:                                                           # an amount needs a currency or "orders above"; "more than 40 orders" is a count
        more = m[2] in ("above", "over", "more than", "greater than", "at least", "worth more than", "worth over")
        size, cuts = int(m[3]), [200, 400, 700]
        if size not in cuts:
            f["error"] = ("", f"The published totals split baskets at INR 200, 400 and 700, so a limit of INR {size:,} cannot be answered. Please use one of those three.", None)
            return f, dims
        keep = totals.BASKETS[cuts.index(size) + 1:] if more else totals.BASKETS[:cuts.index(size) + 1]
        f["basket"] = ("basket IN (" + ", ".join(f"'{b}'" for b in keep) + ")", f"baskets {'of at least' if more else 'below'} INR {int(m[3]):,}", None)
    return f, dims


def parse(question: str, previous: dict | None = None) -> Query:
    q = " " + re.sub(r"[?!;\"“”’`]+", " ", question.lower().replace("’", "'")).replace("%", " % ") + " "
    q = re.sub(r"\s+", " ", re.sub(r"(?<!\d)[.,](?!\d)", " ", q))
    q, corrected = _correct(q)
    t = _Text(q)
    out = Query(corrected=corrected)
    out.why = bool(t.take(r"\bwhy\b|what (explains|drives|causes|is behind)|reasons? (for|behind)|how come"))
    # breakdowns written as comparisons must be read before the filters they contain
    for d in ("weekend", "period", "group", "tenure", "promo"):
        if t.take(DIMS[d].pattern):
            out.dims.append(d)
    if t.take(METRICS["promo_share"].pattern):                      # otherwise "orders with a promo code" would be read as a filter
        out.metric = "promo_share"
    out.filters, implied = _filters(t)
    for name in ("orders_per_day", "cm_per_day"):                   # "orders per day" is a rate, "orders by day of the week" a breakdown
        if not out.metric and t.take(rf"({METRICS[name].pattern})(?! of )"):
            out.metric = name
    if not {"period", "weekday"} & set(out.dims):
        m = t.take(DIMS["weekday"].pattern)
        if m:
            out.dims.append("weekday")
    # rankings: "top 3", "the 5 worst", "highest"
    m = t.take(rf"\b({UP}|{DOWN}) (\d{{1,2}}|two|three|four|five)\b|\b(\d{{1,2}}|two|three|four|five) (?=({UP}|{DOWN})\b)|(?<=which )(\d|two|three|four|five) (?=(stores|cities|hours|weeks|days)\b)")
    if m:
        n = m[2] or m[3] or m[5]
        out.top = _WORDNUM.get(n) or int(n)
        out.direction = m[1] or ""
    m = t.take(r"\b(busiest|quietest|peak) (?=(week|hour|city|store|day|month|time)s?\b)")
    if m:
        out.metric, out.direction = out.metric or "orders", "lowest" if m[1] == "quietest" else "highest"
        x = t.take(r"\b(week|hour|city|store|day|month|time)s?\b")
        out.dims.append({"day": "weekday", "time": "hour"}.get(x[1], x[1]))
    m = t.take(rf"\b({UP}|{DOWN}) (week|hour|city|store|month|weekday|day of the week)s?\b")
    if m:
        out.direction = out.direction or m[1]
        out.dims.append({"day of the week": "weekday"}.get(m[2], m[2]))
    for d in ("hour_band", "week", "month", "basket", "hour", "store", "city"):
        hold = re.search(METRICS["orders_per_store_night"].pattern + "|" + METRICS["variable_cm_per_order"].pattern, t.left) if d == "store" else None
        if hold:                                                    # the word "store" inside a metric's name is not a breakdown
            rest = t.left[:hold.start()] + USED * (hold.end() - hold.start()) + t.left[hold.end():]
            m = re.search(DIMS[d].pattern, rest)
            if m:
                out.dims.append(d)
                t.left = t.left[:m.start()] + USED * (m.end() - m.start()) + t.left[m.end():]
            continue
        if t.take(DIMS[d].pattern):
            out.dims.append(d)
    for name, m in METRICS.items():
        if out.metric:
            break
        if t.take(m.pattern):
            out.metric = name
            break
    if out.why and not out.metric and (out.filters or out.dims):
        out.metric = "cm_per_order"
    if not out.metric and re.search(r"\borders?\b", q) and (out.filters or out.dims):
        out.metric = "orders"
    # night / day as a filter, unless the question compares them
    if out.metric in ("orders_per_day", "cm_per_day") and re.search(r"night(ly)?", re.search(METRICS[out.metric].pattern, q)[0]):
        out.filters["period"] = ("is_night", "night (00:00-03:59 IST)", "")
    elif "period" not in out.dims:
        n = t.take(r"(in |at |during |for )?(the )?\b(late.?nights?|nights?( time)?|after midnight|midnight|past midnight)\b( orders?)?") or re.search(r"\bnight (orders?|customers?|demand|volume)\b", q)
        d = t.take(r"(in |during |by |for )?(the )?\b(day.?time|days?)\b( orders?)?")
        if n and d:
            out.dims.insert(0, "period")
        elif n:
            out.filters["period"] = ("is_night", "night (00:00-03:59 IST)", "")
        elif d:
            out.filters["period"] = ("NOT is_night", "day (04:00-23:59 IST)", None)
    m = t.take(rf"\b({UP})\b") or t.take(rf"\b({DOWN})\b")
    if m and not out.direction:
        out.direction = m[1]
    if not out.direction:
        m = re.search(r"\b(more|higher|less|lower|worse|better)\b", t.left)
    if t.take(r"\b(weekends?)\b") and "weekend" not in out.dims:
        out.filters["weekend"] = ("weekday >= 6", "weekends", "ISODOW(night_date) >= 6")
    elif t.take(r"\b(weekdays?)\b") and "weekend" not in out.dims and "weekday" not in out.dims:
        out.filters["weekend"] = ("weekday < 6", "weekdays", "ISODOW(night_date) < 6")
    out.dims += [d for d in implied if d not in out.dims]
    # night hours and the night code only make sense against other night orders
    hrs = [int(x) for x in re.findall(r"\d+", out.filters["hour"][0])] if "hour" in out.filters else []
    if "period" not in out.filters and "period" not in out.dims:
        if hrs and max(hrs) < 4 or out.filters.get("promo", ("",))[0].endswith("'NIGHT15'"):
            out.filters["period"] = ("is_night", "night (00:00-03:59 IST)", "")
        elif hrs and min(hrs) >= 4:
            out.filters["period"] = ("NOT is_night", "day (04:00-23:59 IST)", None)
    unit = re.search(r"\b(per|each) (customer|user|order|night|day|rider|km|kilomet\w+|item|minute|month)s?\b", t.left)
    out.leftover = ([unit[0]] if unit else []) + [w for w in re.findall(r"[a-z][a-z'&-]{2,}|\d+", t.left) if w not in STOP and w.strip("'") not in STOP]
    out.loss = out.metric in ("cm", "cm_per_order", "cm_per_day") and bool(re.search(r"\blos(e|es|ing|t|s|ses)\b", q))
    if out.loss and not out.direction and re.search(r"\b(most|biggest|largest|highest|top)\b", q):
        out.direction = "most"
    cue = re.match(r"^\s*(and|what about|how about|same|now|but|only|also|then|ok|by|in|for|at|on(?!.time)|why)\b", q) or len(q.split()) <= 2
    if previous and not out.leftover and cue:
        out = _merge(out, previous, q)
    out.dims = list(dict.fromkeys(out.dims))[:3]
    # one selected value is a filter, not a breakdown
    for d in ("city", "store", "week", "month"):
        cond = out.filters.get({"week": "weeks"}.get(d, d))
        if d in out.dims and cond and (" IN (" in cond[0] and "," not in cond[0] or " = " in cond[0]):
            out.dims.remove(d)
    return out


def _merge(new: Query, prev: dict, q: str) -> Query:
    one = lambda c: " = " in c or (" IN (" in c and "," not in c)                       # "by city" after a question about one city asks for all of them
    f = {k: tuple(v) for k, v in prev["filters"].items() if not (k in new.dims and one(v[0]))}
    f.update(new.filters)
    dims = new.dims or [d for d in prev["dims"]]
    if "period" in new.filters:
        dims = [d for d in dims if d != "period"]
    if "period" in dims:
        f.pop("period", None)
    return replace(new, metric=new.metric or prev["metric"], dims=dims, filters=f, direction=new.direction or prev.get("direction", ""), follow_up=True)


# ----------------------------------------------------------------------------- from query to SQL
SPECIFIC = ("store", "city", "promo", "group", "tenure", "basket", "weekend", "dow", "hour")     # a single group that deserves a comparison with the rest
REST = {"city": "Other cities", "store": "Other stores", "promo": "All other orders", "group": "The other group", "tenure": "Other customers", "basket": "Other baskets", "weekend": "Rest of the week", "dow": "Other days",
        "hour": "Other hours"}


def scope_of(qr: Query) -> list[tuple[str, tuple]]:
    """Filters in a fixed order, with the default scope 'since launch' unless the question reaches before it."""
    f = dict(qr.filters)
    early = "month" in f and re.search(r"\(8|, 8|\(9", f["month"][0]) or "weeks" in f and any(int(x) < 9 for x in re.findall(r"\d+", f["weeks"][0])) or "date" in f
    if "scope" not in f and not early and "weeks" not in f and "month" not in f:
        f = {"scope": ("is_post_launch", "since launch (28 Sep - 22 Nov 2026)", ""), **f}
    return [(k, v) for k, v in f.items() if k != "error"]


FIELDS = re.compile(r"\b(" + "|".join(totals.DIMENSIONS) + r")\b")


def _fields(*sql) -> set[str]:
    """Columns that these SQL fragments use, ignoring quoted values."""
    return {c for s in sql if s for c in FIELDS.findall(re.sub(r"'[^']*'", "", s))}


HOUR_BANDS = {(0, 1, 2, 3): "00-04 Night", tuple(range(6, 12)): "06-12 Morning", tuple(range(12, 17)): "12-17 Afternoon", tuple(range(17, 22)): "17-22 Evening", (22, 23): "22-24 Late"}
CUSTOMER_COL = {"city": "city", "store": "store_id", "group": "experiment_group", "tenure": "signup_cohort", "week": "week_num", "weeks": "week_num", "month": "month", "hour": "hour_ist",
                "weekday": "weekday", "dow": "weekday", "weekend": "is_weekend", "hour_band": "hour_band", "promo": "promo_code", "basket": "basket"}
ADDS_UP = ("city", "group", "tenure")                               # every customer has exactly one of these, so counts may be added


def _customer_scope(qr: Query, scope) -> dict:
    """Window, period and row filters on customer_counts. Raises NotPublished when the count would need the customer rows."""
    no = totals.NotPublished("Different customers cannot be added up from group totals, and this combination was not counted in advance. Please drop one of the filters.")
    f, window, period, rows = dict(scope), "all 16 weeks", "All", {}
    s = f.pop("scope", ("",))[0]
    if s:
        window = "before launch" if s.startswith("NOT") else "since launch"
    if "period" in f:
        period = "Day" if f.pop("period")[0].startswith("NOT") else "Night"
    for k, (cond, *_) in f.items():
        nums = [int(x) for x in re.findall(r"\d+", cond)] if k in ("weeks", "month", "hour", "dow") else []
        if k == "date":
            raise no
        if k == "weeks" and len(nums) > 1:
            span = tuple(range(nums[0], nums[-1] + 1))
            if "BETWEEN" not in cond and len(span) != len(nums):
                raise no
            window = next((w for w, (a, b) in totals.WINDOWS.items() if (a, b) == (span[0], span[-1])), "")
            if not window:
                raise no
        elif k == "month" and len(nums) > 1:
            window = "all 16 weeks" if len(nums) == 4 else "months " + ", ".join(map(str, nums))
        elif k == "hour" and len(nums) > 1:
            if tuple(sorted(nums)) == (0, 1, 2, 3):
                period = "Night"
            elif tuple(nums) in HOUR_BANDS:
                rows["hour_band"] = f"hour_band = '{HOUR_BANDS[tuple(nums)]}'"
            else:
                raise no
        elif k == "weekend":
            rows["is_weekend"] = "is_weekend" if ">=" in cond else "NOT is_weekend"
        else:
            many = len(nums) > 1 or k in ("store", "promo", "basket") and ("," in cond or "<>" in cond)
            if many:
                raise no
            rows[CUSTOMER_COL[k]] = cond
    return dict(window=window, period=period, rows=rows)


def problem(qr: Query) -> str:
    """Reason this query cannot be answered, or an empty string."""
    return _problem(qr) or _unpublished(qr)


def _unpublished(qr: Query) -> str:
    try:
        build(qr)
    except totals.NotPublished as e:
        return str(e)
    return ""


def _problem(qr: Query) -> str:
    if "error" in qr.filters:
        return qr.filters["error"][1]
    m = METRICS[qr.metric]
    if m.source == "store_nights":
        bad = [DIMS[d].label.lower() for d in qr.dims if not DIMS[d].store_sql] + [v[1] for _, v in scope_of(qr) if v[2] is None]
        if bad:
            return f"Orders per store-night exist only for night stores since launch, so they cannot be split or filtered by {', '.join(bad)}."
    if len(qr.dims) > 2:
        return "Pick at most two breakdowns at a time."
    if qr.metric == "repeat_rate" and {"hour", "week", "weekday", "weekend", "month", "hour_band", "basket", "promo"} & set(qr.dims):
        return "A repeat rate describes customers over a period, so it can be split by city, store, experiment group or time since sign-up, not by time or basket."
    if {"period", "hour", "store", "city"} & set(qr.dims) == {"period"} and qr.metric in ("night_share",):
        return "The night share already compares night with day."
    return ""


def build(qr: Query) -> tuple[str, dict]:
    """SQL plus facts the explanation needs. Row 1 is the overall figure, so every group can be read against it."""
    m = METRICS[qr.metric]
    st = m.source == "store_nights"
    scope = scope_of(qr)
    if qr.metric == "night_share":
        scope = [(k, v) for k, v in scope if k != "period"]
    dims, against = list(qr.dims), None
    if not dims:                                                    # "in Mumbai" is more useful next to the other cities
        for k in SPECIFIC:
            v = dict(scope).get(k)
            if v and not (st and v[2] is None) and (m.source != "customers" or k in ADDS_UP):
                against = (k, v)
                break
    where = [(v[2] if st else v[0]) for k, v in scope if not (against and k == against[0])]
    where = " AND ".join(w for w in where if w)
    exprs = [(DIMS[d].label, DIMS[d].store_sql if st else DIMS[d].sql, DIMS[d].order) for d in dims]
    if against:
        name = against[1][1][0].upper() + against[1][1][1:]
        exprs = [("Group", f"CASE WHEN {against[1][2] if st else against[1][0]} THEN '{name}' ELSE '{REST[against[0]]}' END", "")]
    cols = [re.sub(r"\W+", "_", x[0].lower()).strip("_") for x in exprs]
    table = "store_nights" if st else "orders"
    n_name = "store_nights" if st else "customers" if qr.metric == "repeat_rate" else "orders"
    src, value, se = "", m.value, m.se
    if qr.metric == "repeat_rate":
        value, se = _share("repeat_customers", "customers")
    if m.source == "customers":
        c = _customer_scope(qr, [(k, v) for k, v in scope if not (against and k == against[0])])
        split = [CUSTOMER_COL[d] for d in dims if d != "period"] + ([CUSTOMER_COL[against[0]]] if against else [])
        published = {frozenset(x): ", ".join(x) for x in totals.CUSTOMER_SPLITS}
        total_split, group_split = published.get(frozenset(c["rows"])), published.get(frozenset([*c["rows"], *split]))
        if total_split is None or group_split is None:
            raise totals.NotPublished("Customers can be counted by one or two of these at a time: city, store, experiment group, time since sign-up, week, month, hour, day of the week or promo code. "
                                      "Finer combinations are not published. Please drop one of them.")
        if "period" in dims:
            total_row, group_row = f"split_by = '{total_split}' AND period = 'All'", f"split_by = '{group_split}' AND period <> 'All'"
        else:
            total_row, group_row = f"split_by = '{total_split}' AND period = '{c['period']}'", f"split_by = '{group_split}' AND period = '{c['period']}'"
        is_total = f"(split_by = '{total_split}'" + (" AND period = 'All')" if "period" in dims else ")")
        exprs = [(l, e.replace("weekday >= 6", "is_weekend"), o.replace("weekday >= 6", "is_weekend")) for l, e, o in exprs]
        where = " AND ".join([f"time_window = '{c['window']}'", f"(({total_row}) OR ({group_row}))" if cols else total_row, *c["rows"].values()])
        frm, sel = f"customer_counts WHERE {where}", [f"CASE WHEN {is_total} THEN 'All' ELSE CAST({e} AS VARCHAR) END" for _, e, _ in exprs]
    else:
        if not st:
            need = _fields(where, *[e for _, e, _ in exprs], *[o for _, _, o in exprs]) | ({"order_date"} if qr.metric in ("orders_per_day", "cm_per_day") else set())
            table = totals.pick(need | ({"is_night"} if qr.metric == "night_share" else set()))
        frm, sel = table + (f" WHERE {where}" if where else ""), [e for _, e, _ in exprs]
    digits = 4 if qr.metric in ("orders_per_customer",) else 2
    counted = m.source == "customers"
    parts = [f"{e} AS {c}" if counted else f"COALESCE(CAST({e} AS VARCHAR), 'All') AS {c}" for c, e in zip(cols, sel)]
    parts.append(f"ROUND({value}, {digits}) AS {qr.metric}")
    if se:
        parts.append(f"ROUND(1.96 * {se}, {digits}) AS margin_95")
    if m.additive and cols:
        parts.append(f"ROUND(100.0 * {value} / (SELECT {value} FROM {frm}), 1) AS share_pct")
    if qr.metric != "orders":
        parts.append("COUNT(*) AS store_nights" if st else "SUM(customers) AS customers" if qr.metric == "repeat_rate" else "SUM(orders) AS orders")
    if qr.metric == "cm":
        parts.append("ROUND(SUM(cm) / SUM(orders), 2) AS cm_per_order")
    sql = src + "SELECT " + ", ".join(parts) + f" FROM {frm}"
    want = qr.direction
    low = bool(re.fullmatch(DOWN, want)) if want else False
    if want in ("worst", "weakest", "poorest"):
        low = m.good != "low"
    elif want in ("best", "leading", "strongest"):
        low = m.good == "low"
    if qr.loss and want and re.fullmatch(UP, want):
        low = True
    natural = [o for _, _, o in exprs if o]
    if cols:
        sql += f" GROUP BY {', '.join(sel)}" if counted else f" GROUP BY GROUPING SETS (({', '.join(sel)}), ())"
        by_value = f"{qr.metric} {'ASC' if low else 'DESC'}"
        first = f"MAX(CASE WHEN {is_total} THEN 1 ELSE 0 END) DESC" if counted else f"GROUPING({sel[0]}) DESC"
        order = [first] + ([by_value] if want or not natural else natural + ([cols[-1]] if len(cols) > len(natural) else []))
        sql += " ORDER BY " + ", ".join(order)
        if qr.top:
            sql += f" LIMIT {qr.top + 1}"
    return sql, dict(cols=cols, low=low, against=against, ordered=bool(natural) and not want, n=n_name, scope=scope)


# ----------------------------------------------------------------------------- from result to words
def fmt(v, unit):
    v = float(v)
    if unit == "INR":
        s = f"{abs(v):,.0f}" if abs(v) >= 1000 else f"{abs(v):,.2f}"
        return ("-" if v < 0 else "") + "INR " + s
    if unit == "%":
        return f"{v:.2f}%"
    if unit == "min":
        return f"{v:.1f} minutes"
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


def label_of(qr):
    if qr.metric in ("orders_per_day", "cm_per_day") and qr.filters.get("period", ("",))[0] == "is_night":
        return METRICS[qr.metric].label.replace("day", "night")
    return METRICS[qr.metric].label


def _lower(label):
    return label if label.startswith(("GMV", "Net GMV")) else label[0].lower() + label[1:]


def words(qr: Query, info: dict | None = None) -> str:
    """The reading of the question, shown with every answer."""
    s = label_of(qr)
    if qr.dims:
        s += " by " + " and ".join(DIMS[d].label.lower() for d in qr.dims)
    s += "; " + ", ".join(v[1] for _, v in scope_of(qr) if v[1])
    if qr.corrected:
        s += ". Read " + ", ".join(f"'{a}' as '{b}'" for a, b in qr.corrected.items())
    if qr.follow_up:
        s += ". Follow-up: the rest was kept from the previous question"
    return s + "."


def _gap(a, b, pairs) -> bool | None:
    """Is the gap between two groups larger than chance, allowing for all pairs one could have picked?"""
    if pd.isna(a.margin_95) or pd.isna(b.margin_95):
        return None
    se = ((a.margin_95 / 1.96) ** 2 + (b.margin_95 / 1.96) ** 2) ** .5
    return bool(se > 0 and abs(a.v - b.v) > norm.ppf(1 - .025 / max(1, pairs)) * se)


CAUTION = {"group": "Groups were randomised, but only customers who ordered are counted here; for the effect on ordering, ask whether free delivery increased night orders.",
           "promo": "Codes were not handed out at random, so a gap may reflect who uses them.", "tenure": "An association: older customers may differ in other ways.",
           "basket": "Baskets are not assigned at random; read this as arithmetic, not cause and effect."}


def explain(qr: Query, df: pd.DataFrame, info: dict) -> tuple[str, list[dict]]:
    m, cols, label = METRICS[qr.metric], info["cols"], label_of(qr)
    d = df.rename(columns={qr.metric: "v"}).copy()
    if "margin_95" not in d:
        d["margin_95"] = float("nan")
    n = info["n"]
    if d.empty or d.v.isna().all() or (n in d and int(d[n].iloc[0]) == 0) or (qr.metric in ("orders", "customers") and float(d.v.iloc[0]) == 0):
        return "No orders match this question, so there is no figure to report.", []
    scope = ", ".join(v[1] for k, v in info["scope"] if v[1] and not (info["against"] and k == info["against"][0]))
    f = lambda v: fmt(v, m.unit)  # noqa: E731
    pm = lambda r: f" (give or take {f'{r.margin_95:.2f} minutes' if m.unit == 'min' else fmt(r.margin_95, m.unit).replace('INR ', '')})" if pd.notna(r.margin_95) and not m.additive else ""  # noqa: E731
    n_words = {"orders": "orders", "customers": "customers", "store_nights": "store-nights"}[n]
    base = lambda r: "" if qr.metric == "orders" else f", from {int(r[n]):,} {n_words}"  # noqa: E731
    total = d.iloc[0]
    if not cols:
        return f"{label}, {scope}: {f(total.v)}{pm(total)}{base(total)}.", [dict(label=label, value=f(total.v), note=pm(total).strip(" ()"))]
    g = d.iloc[1:].copy()
    if "week" in g:
        g["week"] = "week " + g.week.astype(str)
    g["name"] = g[cols].astype(str).agg(", ".join, axis=1)
    g = g[g.v.notna()]
    if info["against"]:
        me = g[~g.name.str.startswith(tuple(REST.values()))]
        if me.empty:
            return "No orders match this question, so there is no figure to report.", []
        me, rest = me.iloc[0], g[g.name.str.startswith(tuple(REST.values()))]
        text = f"{me['name']}: {_lower(label)} {f(me.v)}{pm(me)}{base(me)}. "
        kp = [dict(label=str(me["name"]), value=f(me.v), note=pm(me).strip(" ()"))]
        if m.additive:
            text += f"That is {me.share_pct:.1f}% of {f(total.v)} in total. "
            kp.append(dict(label="Share of total", value=f"{me.share_pct:.1f}%", note=""))
        elif len(rest):
            r = rest.iloc[0]
            text += f"{r['name']}: {f(r.v)}. "
            kp.append(dict(label=str(r["name"]), value=f(r.v), note=pm(r).strip(" ()")))
            real = _gap(me, r, 1)
            if real is not None:
                text += "The gap is larger than chance would explain. " if real else "The gap is no bigger than chance would produce. "
        text += f"Scope: {scope}."
        return text + (" " + CAUTION[info["against"][0]] if info["against"][0] in CAUTION else ""), kp
    k = len(g)
    if k == 1:
        r = g.iloc[0]
        return f"Only one group matches: {r['name']}, {f(r.v)}{pm(r)}{base(r)}.", [dict(label=str(r["name"]), value=f(r.v), note="")]
    hi, lo = g.loc[g.v.idxmax()], g.loc[g.v.idxmin()]
    a, b = (lo, hi) if info["low"] else (hi, lo)
    what = label
    kp = [dict(label="Overall", value=f(total.v), note=pm(total).strip(" ()")), dict(label=f"{'Lowest' if info['low'] else 'Highest'}: {a['name']}", value=f(a.v), note=pm(a).strip(" ()")),
          dict(label=f"{'Highest' if info['low'] else 'Lowest'}: {b['name']}", value=f(b.v), note=pm(b).strip(" ()"))]
    thin = g[g[n] < 30] if n in g else g.iloc[:0]
    if info["ordered"] and len(cols) == 1:
        s, e = g.iloc[0], g.iloc[-1]
        text = f"{what}: from {f(s.v)} ({s['name']}) to {f(e.v)} ({e['name']}); highest {f(hi.v)} in {hi['name']}, lowest {f(lo.v)} in {lo['name']}. " if qr.dims[0] in ("week", "month") else \
            f"{what}: highest at {hi['name']} ({f(hi.v)}), lowest at {lo['name']} ({f(lo.v)}), overall {f(total.v)}. "
    elif qr.top:
        text = f"{what}, {'lowest' if info['low'] else 'highest'} first: " + "; ".join(f"{r['name']} {f(r.v)}" for _, r in g.head(10).iterrows()) + f". Overall: {f(total.v)}. "
    elif k <= 5:
        text = f"{what}: " + "; ".join(f"{r['name']} {f(r.v)}{f' ({r.share_pct:.1f}%)' if m.additive else ''}" for _, r in g.iterrows()) + f". Overall: {f(total.v)}. "
    else:
        text = f"{what}: {'lowest' if info['low'] else 'highest'} in {a['name']} ({f(a.v)}), {'highest' if info['low'] else 'lowest'} in {b['name']} ({f(b.v)}), overall {f(total.v)}. "
    if not qr.top:
        fair = qr.metric != "orders" or set(qr.dims) <= {"week", "weekday"}                    # counts only compare where every group had equal time
        real = _gap(hi, lo, k * (k - 1) / 2) if fair else None
        if real is not None:
            text += "The gap between the top and the bottom is larger than chance would explain. " if real else f"The gap between the top and the bottom is no bigger than chance would produce among {k} groups, so do not act on the ranking. "
    if len(thin):
        text += f"Careful: {len(thin)} group(s) have fewer than 30 {n_words}. "
    if qr.metric in ("on_time", "late_rate") and {"hour", "hour_band", "period"} & set(qr.dims) and "period" not in dict(info["scope"]):
        text += "Not like for like: night orders are promised in 15 minutes, day orders in 10. "
    if "month" in qr.dims:
        text += "The months are not whole: August starts on the 3rd, night delivery starts on 28 September and the data ends on 22 November. "
    if "week" in qr.dims and dict(info["scope"]).get("group", (0,))[0]:
        text += "Free delivery had a launch effect that faded. "
    text += f"Scope: {scope}."
    return text + "".join(" " + CAUTION[x] for x in qr.dims if x in CAUTION), kp


# ----------------------------------------------------------------------------- why is this margin different?
LINES = [("goods margin", "goods_margin"), ("delivery fee", "delivery_fee"), ("rider cost", "-rider_cost"), ("packaging", "-packaging_cost"), ("store cost", "-store_cost_alloc")]


def why_sql(qr: Query) -> tuple[str, dict] | None:
    """Split the gap in margin per order between a group and its comparison into P&L lines that add up exactly."""
    f = dict(scope_of(qr))
    c = f.get("city")
    names = re.findall(r"'(\w+)'", c[0]) if c else []
    if len(names) == 2:
        a, b, f = (names[0], f"city = '{names[0]}'"), (names[1], f"city = '{names[1]}'"), {k: v for k, v in f.items() if k != "city"}
    else:
        key = next((k for k in SPECIFIC + ("weeks",) if k in f), None)
        if not key:
            return None
        v = f.pop(key)
        a, b = (v[1][0].upper() + v[1][1:], v[0]), (REST.get(key, "Other weeks since launch"), f"NOT ({v[0]})")
        if key == "weeks":
            f = {"scope": ("is_post_launch", "since launch", ""), **f}
    if "period" not in f and a[0] not in ("NIGHT15",):
        f["period"] = ("is_night", "night (00:00-03:59 IST)", "")
    where = " AND ".join(v[0] for v in f.values() if v[0])
    rows = [("margin per order", "cm")] + LINES
    try:
        table = totals.pick(_fields(where, a[1], b[1]))
    except totals.NotPublished:
        return None
    pick = lambda e, cond: f"SUM(CASE WHEN {cond} THEN {e} ELSE 0 END) / NULLIF(SUM(CASE WHEN {cond} THEN orders ELSE 0 END), 0)"  # noqa: E731
    sql = " UNION ALL ".join(f"SELECT {i} AS line_no, '{n}' AS line, ROUND({pick(e, a[1])}, 2) AS group_a, ROUND({pick(e, b[1])}, 2) AS group_b, ROUND({pick(e, a[1])} - {pick(e, b[1])}, 2) AS gap FROM {table} WHERE {where}"
                             for i, (n, e) in enumerate(rows)) + " ORDER BY line_no"
    return sql, dict(a=a[0], b=b[0], scope=", ".join(v[1] for v in f.values() if v[1]))


def why_text(df: pd.DataFrame, info: dict) -> tuple[str, list[dict]]:
    t, lines = df.iloc[0], df.iloc[1:]
    if pd.isna(t.gap):
        return "No orders match this question, so there is no figure to report.", []
    worse = t.gap < 0
    push = lines[(lines.gap < 0) == worse].reindex(lines[(lines.gap < 0) == worse].gap.abs().sort_values(ascending=False).index)
    back = lines[((lines.gap < 0) != worse) & (lines.gap.abs() >= .5)]
    i = lambda v: fmt(v, "INR")  # noqa: E731
    text = f"{info['a']}: margin {i(t.group_a)} per order against {i(t.group_b)} for {info['b'][0].lower() + info['b'][1:] if info['b'].startswith(('Other', 'All', 'The', 'Rest')) else info['b']}, a gap of {i(t.gap)}. "
    if abs(t.gap) < 1:
        return text + "That is less than INR 1 per order, so there is nothing to explain. Scope: " + info["scope"] + ".", [dict(label="Gap per order", value=i(t.gap), note="")]
    top = push.head(3)
    top = top[top.gap.abs() >= .5]
    text += "What drives it: " + "; ".join(f"{r.line} {i(r.gap)}" for r in top.itertuples()) + ". "
    if len(back):
        text += "Working the other way: " + "; ".join(f"{r.line} {i(r.gap)}" for r in back.itertuples()) + ". "
    if len(top) and top.iloc[0].line == "store cost":
        text += f"Store cost is a fixed INR 2,300 a night, so this is about {'too few' if worse else 'more'} orders per store, not about the orders themselves. "
    return text + f"Scope: {info['scope']}.", [dict(label=info["a"], value=i(t.group_a), note="margin per order"), dict(label=info["b"], value=i(t.group_b), note="margin per order"),
                                                dict(label="Biggest driver: " + str(top.iloc[0].line) if len(top) else "Gap", value=i(top.iloc[0].gap if len(top) else t.gap), note="per order")]


# ----------------------------------------------------------------------------- next questions
def tail_of(qr: Query) -> str:
    """The breakdowns and simple filters of a query as words the parser reads back, for suggested questions."""
    say = {"period": "night vs day", "weekend": "weekend vs weekday", "group": "free vs paid", "weekday": "by weekday", "hour_band": "by time of day"}
    out = [say.get(d, f"by {d}") for d in qr.dims]
    for k, v in qr.filters.items():
        if k == "period":
            out.append("at night" if v[0] == "is_night" else "by day time")
        elif k in ("city", "month", "weeks") and "(" not in v[1]:
            out.append("in " + v[1])
        elif k in ("weekend", "dow"):
            out.append("on " + v[1])
    return " ".join(out)


def suggestions(qr: Query) -> list[str]:
    m = METRICS[qr.metric]
    name = m.label.split(" (")[0].lower().replace("gmv", "GMV")
    where = [v[1] for k, v in qr.filters.items() if k in ("city", "store")]
    at = " at night" if qr.filters.get("period", ("",))[0] == "is_night" and "period" not in qr.dims else ""
    tail = at + (f" in {where[0]}" if where and " and " not in where[0] and not where[0].startswith("store") else "")
    pool = [("city", f"{name} by city{at}"), ("hour", f"{name} by hour{tail}"), ("week", f"{name} by week{tail}"), ("store", f"{name} by store{tail}"), ("weekend", f"{name} weekend vs weekday{tail}")]
    out = []
    for d, s in pool:
        if d in qr.dims or (d == "city" and "city" in qr.filters) or (m.source == "customers" and d in ("hour", "week", "weekend")) or (m.source == "store_nights" and d == "hour"):
            continue
        out.append(s[0].upper() + s[1:])
    return out[:3]
