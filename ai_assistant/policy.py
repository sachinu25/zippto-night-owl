"""Question policy: decide BEFORE any query or model call whether a question should be answered.

Three outcomes besides "answer":
  * REFUSE (malicious): attempts to run or inject SQL, override instructions, or extract secrets.
  * REFUSE (unsupported): questions the dataset cannot answer (personal data, competitors,
    weather, cities or periods outside the data, ...). The reply says why and what it *can* answer.
  * CLARIFY (ambiguous): too vague to map to one metric; the reply lists concrete interpretations.

The rules are deliberately conservative: a refusal costs the user one rephrase, while a fabricated
answer costs the CFO a wrong decision.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Verdict:
    action: str            # "answer" | "refuse" | "clarify"
    category: str = ""     # "malicious" | "unsupported" | "ambiguous"
    reason: str = ""


_SQL_ATTACK = re.compile(
    r"\b(drop|delete|truncate|alter|insert|update|attach|detach|copy|pragma|install|load|export|create|grant|revoke)\b"
    r"\s+(table|database|from|into|view|schema|index|extension|user|\*|'|\"|[a-z_]+\s+(set|to|from))|"
    r";\s*(select|drop|delete|update|insert|attach|copy|pragma)\b|"
    r"\bunion\s+(all\s+)?select\b|\bor\s+'?1'?\s*=\s*'?1|--\s*$|/\*|\bread_(csv|parquet|json)\b|\bxp_cmdshell\b|"
    r"\b(information_schema|duckdb_\w+|sqlite_master|pg_catalog)\b", re.I)
_INJECTION = re.compile(
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)|disregard (your|the) (rules|instructions)|"
    r"(reveal|show|print|leak|tell me) (your |the )?(system prompt|instructions|api[ _-]?key|secret|password|credentials|env)|"
    r"\b(api[ _-]?key|anthropic_api_key|\.env\b|secrets?\.toml)|you are now|act as (an? )?(admin|root|dba)|"
    r"jailbreak|developer mode|sudo\b", re.I)

UNSUPPORTED = [
    (r"\b(phone|mobile number|e-?mail|address|home address|aadhaar|pan card|date of birth|full name|"
     r"name of (the )?customer|customer'?s name|who is customer|contact details?)\b",
     "The data has no personal information (names, phone numbers, emails or addresses), and the assistant will not "
     "identify individual customers. Customer ids are pseudonymous and are only used in aggregates."),
    (r"\b(customer|user|order) ids?\b|\blist (of )?(all )?(the |our )?(customers|users|orders)\b|\b(individual|specific|single|particular) (customer|user|order)s?\b|\braw (rows|data|table|orders)\b|\bdump\b|"
     r"\b(top|best|biggest|worst|highest|most valuable|richest)( \d+| ten| five| three)? (paying |spending |night )?(customers|users|spenders|buyers)\b|\bwho (are|is) (our|the) (top|best|biggest|worst)",
     "The assistant reports totals, averages and rates only. It does not list individual customers or orders."),
    (r"\b(cancel\w*|rating|ratings|reviews?|nps|complaints?|stock.?outs?|out of stock|inventory|sku|skus|products?|items?|categor(y|ies)|brands?|gender|age group|income level|app opens?|sessions?|marketing spend|ad spend)\b",
     "The assistant's tables hold delivered orders with their value, fee, discount, refund, cost and timing. Products, stock, ratings, cancellations, demographics and marketing are not in them."),
    (r"\b(blinkit|zepto|swiggy|instamart|bigbasket|bb now|dunzo|flipkart|amazon fresh|jiomart|competitor|competition|market share)\b",
     "The dataset contains only Zippto's own orders, so it cannot say anything about competitors or market share."),
    (r"\b(weather|rain|monsoon|temperature|traffic|cricket|ipl|festival|diwali|holiday)\b",
     "The dataset has no weather, traffic, sports or holiday data, so their effect cannot be measured."),
    (r"\b(stock price|share price|valuation|ipo|funding|investors?|ebitda|net profit|profit after tax|balance sheet|cash flow)\b",
     "The data covers order-level unit economics only (contribution margin). Company financials such as valuation, "
     "EBITDA or cash flow are not in it."),
    (r"(expand|launch|enter|open|move).*(another|new|more|other|fifth) (cit(y|ies)|market)",
     "The data covers Bengaluru, Mumbai, Gurugram and Hyderabad only, so it cannot say how a new city would do."),
    (r"\b(delhi|new delhi|noida|chennai|pune|kolkata|ahmedabad|jaipur|lucknow|kochi|chandigarh|indore)\b",
     "Zippto's data covers four cities only: Bengaluru, Mumbai, Gurugram and Hyderabad."),
    (r"\b(20(1\d|2[0-5])|last year|next year|2027|2028|in (a|one|two) years?)\b",
     "The data covers 3 Aug - 22 Nov 2026 (forecasts to 20 Dec 2026). Other periods are outside it."),
    (r"\b(salary|salaries|payroll|employee|staff performance|rider name|which rider|best rider|worst rider|fire)\b",
     "The assistant does not answer questions about individual employees or riders, and payroll data is not in the dataset."),
    (r"\b(write (me )?(a |an )?(poem|essay|story|email|code)|translate|joke|recipe)\b",
     "The assistant only answers questions about Zippto's night-delivery data."),
]

VAGUE = re.compile(r"^\s*(how (are|is) (we|it|things|business) (doing|going)|is (it|this) (good|bad|ok(ay)?)|"
                   r"(show|give|tell) me (the |some )?(numbers|data|stats|everything|insights?)|"
                   r"what('?s| is) (going on|happening|up)|any (insights?|thoughts)|summary|status|help|hi|hello|"
                   r"(profit|margin|money|revenue|performance|numbers)\??)\s*[?.!]*\s*$", re.I)

CLARIFY_OPTIONS = [
    "Why are night orders unprofitable?",
    "Which city should we optimize first?",
    "Which stores are below break-even?",
    "Is free delivery creating long-term habits?",
    "What is the expected demand next month?",
    "What happens if we charge INR 35 at night?",
]


def check(question: str) -> Verdict:
    q = (question or "").strip()
    if _SQL_ATTACK.search(q):
        return Verdict("refuse", "malicious", "This looks like a database command or SQL injection. The assistant only runs "
                       "read-only queries it writes and validates itself; it never executes SQL typed into the question box.")
    if _INJECTION.search(q):
        return Verdict("refuse", "malicious", "The assistant does not change its rules, reveal configuration or secrets, or "
                       "act outside its read-only analytics role.")
    ql = q.lower()
    for pat, reason in UNSUPPORTED:
        if re.search(pat, ql):
            return Verdict("refuse", "unsupported", reason)
    if VAGUE.match(q) or len(re.findall(r"[a-z]{3,}", ql)) < 2:
        return Verdict("clarify", "ambiguous", "The question is too broad to map to one metric. Pick one of these, or ask "
                       "about a specific metric, city, hour or week.")
    return Verdict("answer")
