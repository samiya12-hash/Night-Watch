"""The keyword table of RL section 2, for the prompt and the verifier.

Event fields and built-in facts are copied from the PDF. Feature descriptions are
generated from features.FEATURES, so the prompt and the engine cannot drift apart.
"""
from ..features import BUILTINS, FEATURES

EVENT_TYPES = {
    "LOGIN": "login: the customer tried to log in, on a device, from a place; success says whether it worked",
    "DEVICE_CHANGE": "device change: the customer moved the account from an old device to a new one",
    "SIM_SWAP": "SIM swap: the customer's SIM card was replaced",
    "PASSWORD_RESET": "password reset: the customer's password was reset, by a method such as SMS_OTP or CALL_CENTER",
    "BENEFICIARY_ADD": "beneficiary add: the customer saved a new payee (beneficiary)",
    "TRANSFER": "transfer: money sent from the customer's account to a payee account, at this bank or another, over a rail",
    "MFS_CASHOUT": "MFS cash-out: cash taken out of the customer's account through a mobile financial services agent",
    "CARD_TXN": "card payment: a payment with the customer's card at a merchant, online or at a point of sale",
    "BILL_PAY": "bill payment: a bill paid from the customer's account (electricity, gas, ...)",
    "SALARY_CREDIT": "salary credit: salary paid into the customer's account",
    "REMITTANCE_IN": "incoming remittance: money sent into the customer's account from abroad",
    "ANALYST_VERDICT": "analyst verdict: the bank's analysts' verdict (FRAUD or LEGIT) on an earlier event",
}

EVENT_FIELDS = {
    "event.type": "The event type, one of the event types above.",
    "event.amount": "The amount in whole Taka (money events).",
    "event.account_id": "The customer's own account at the bank (money events).",
    "event.customer.id": "The customer.",
    "event.customer.segment": "The customer's segment: STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY or GENERAL.",
    "event.customer.age_band": "The customer's age band: 18-25, 26-35, 36-45, 46-59 or 60+.",
    "event.customer.account_age_days": "Days since the customer's account was opened.",
    "event.customer.last_active_days": "Days since the customer was last active before tonight.",
    "event.customer.avg_monthly_out": "The customer's average monthly outgoing amount in Taka.",
    "event.customer.home_geo": "The customer's usual city or district.",
    "event.geo": "Where this event was made (transfer, MFS cash-out, login).",
    "event.device_id": "The device used (transfer, login, password reset).",
    "event.rail": "The transfer rail: NPSB, BEFTN, RTGS or INTERNAL.",
    "event.memo": "Free text the customer wrote on a transfer or MFS cash-out; may be absent or null.",
    "event.counterparty.account_id": "The payee's account (transfer).",
    "event.counterparty.bank": "The payee's bank (transfer).",
    "event.counterparty.name": "The payee's name (transfer).",
    "event.counterparty.first_seen": "The date this customer first paid this payee, or null if never (transfer).",
    "event.agent_id": "The MFS agent who paid the cash out.",
    "event.card_id": "The card used (card payment).",
    "event.merchant.id": "The merchant (card payment).",
    "event.merchant.category": "What the merchant sells, e.g. GROCERY (card payment).",
    "event.merchant.country": "The merchant's country, e.g. BD (card payment).",
    "event.entry_mode": "How the card was used: ONLINE or POS.",
    "event.biller_category": "What kind of bill, e.g. ELECTRICITY (bill payment).",
    "event.source": "Who paid the salary (salary credit).",
    "event.source_country": "Where the remittance came from (incoming remittance).",
    "event.success": "Whether the login worked (login).",
    "event.old_device_id": "The device before the change (device change).",
    "event.new_device_id": "The device after the change (device change).",
    "event.method": "How the password was reset, e.g. SMS_OTP or CALL_CENTER (password reset).",
    "event.beneficiary.account_id": "The account saved as a payee (beneficiary add).",
    "event.beneficiary.bank": "The saved payee's bank (beneficiary add).",
    "event.beneficiary.name": "The saved payee's name (beneficiary add).",
    "event.ref_seq": "The seq of the earlier event the verdict is about (analyst verdict).",
    "event.verdict": "FRAUD or LEGIT (analyst verdict).",
}

BUILTIN_FACTS = {
    "account.balance": "What the customer could still spend from account_id just before this event. Money-out events only.",
    "txn.hour": "The hour a clock in Dhaka showed when the event happened, 0-23. Money-out events only.",
    "txn.geo_is_home": "Whether geo is exactly customer.home_geo. Money-out events that carry a geo; missing on the others.",
    "txn.amount_pct_of_monthly_avg": "floor(amount x 100 / max(1, avg_monthly_out)). Money-out events only.",
    "counterparty.is_new": "Whether this is a transfer to a payee this customer has never paid before: first_seen is null. Transfers only; missing on every other event.",
    "counterparty.first_seen_days": "How many days ago, counted on a calendar in Dhaka, the customer first paid this payee. Missing if first_seen is null. Transfers only.",
    "counterparty.confirmed_fraud": "Whether the bank's analysts have confirmed this payee as a fraudster (a FRAUD verdict on an earlier transfer to it). Transfers only.",
    "counterparty.mins_since_beneficiary_add": "Full minutes that had passed, when this event happened, since this customer last added this payee as a beneficiary (beneficiary.account_id equal to counterparty.account_id). Missing if never. Transfers only.",
}
assert set(BUILTIN_FACTS) == set(BUILTINS)

_PLURAL = {
    "TRANSFER": "transfers", "MFS_CASHOUT": "MFS cash-outs", "CARD_TXN": "card payments",
    "BILL_PAY": "bill payments", "LOGIN": "logins", "DEVICE_CHANGE": "device changes",
    "SIM_SWAP": "SIM swaps", "PASSWORD_RESET": "password resets",
}
_KEY = {
    "account_id": "the same account (account_id)",
    "customer.id": "the same customer (customer.id)",
    "card_id": "the same card (card_id)",
    "device_id": "the same device (device_id)",
    "counterparty.account_id": "the same payee account (counterparty.account_id)",
}


def _types(types):
    names = [_PLURAL[t] for t in types]
    words = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    return f"{words} ({', '.join(types)})"


def _filter(where):
    if where is None:
        return ""
    path, op, value = where
    if op == "null":
        return f" whose event.{path} is missing or null"
    if op == "eq":
        return f" whose event.{path} equals {str(value).lower()}"
    word = {"gte": "at least", "lte": "at most"}[op]
    return f" whose event.{path} is {word} {value}"


def describe(f):
    base = f"earlier {_types(f.types)} of {_KEY[f.key]}{_filter(f.where)}"
    window = (f", whose time is in the {f.window} minutes before this event (both ends of the window included)"
              if f.window else "")
    current = " The current event also counts if it qualifies." if f.inc else " The current event does not count."
    if f.agg == "count":
        return f"Number of {base}{window}.{current} 0 if none."
    if f.agg == "distinct":
        return (f"Number of different values of event.{f.field} (values of different types differ) "
                f"among the {base}{window}.{current} 0 if none.")
    if f.agg == "sum":
        return (f"Sum of event.{f.field} over the {base}{window}; events without event.{f.field} are skipped."
                f"{current} 0 if none.")
    if f.agg == "max":
        return f"Largest event.{f.field} among the {base}{window}.{current} Missing if none."
    latest = f"the latest earlier event among the {_types(f.types)} of {_KEY[f.key]}{_filter(f.where)}"
    if f.agg == "mins_since":
        return f"Whole minutes, rounded down, from {latest} to this event. Missing if there is none."
    if f.agg == "last":
        return (f"The event.{f.field} of {latest}. Missing if there is none, "
                f"or if that event has no event.{f.field}.")
    raise ValueError(f.agg)


FEATURE_FACTS = {name: describe(f) for name, f in sorted(FEATURES.items())}

KEYWORDS = {**EVENT_FIELDS, **BUILTIN_FACTS, **FEATURE_FACTS}
UNDEFINED = "undefined"

# Published enum values: the desk may say these in plain words (RL 1.7), so they need no quotes.
ENUM_VALUES = {
    "NPSB", "BEFTN", "RTGS", "INTERNAL",
    "STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL",
    "18-25", "26-35", "36-45", "46-59", "60+",
    "ONLINE", "POS", "FRAUD", "LEGIT", *EVENT_TYPES,
}

WINDOWS = {name: f.window for name, f in FEATURES.items() if f.window}
FILTER_CONSTANTS = {name: f.where[2] for name, f in FEATURES.items()
                    if f.where and type(f.where[2]) is int}

DECISIONS = ("APPROVE", "HOLD", "DECLINE")
REASONS = ("ACCOUNT_TAKEOVER", "MULE_ACTIVITY", "SOCIAL_ENGINEERING_SCAM", "CARD_TESTING",
           "DORMANT_REACTIVATION", "NONE")
OPERATORS = ("eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "contains_any", "is_missing")


def table_text():
    """The keyword table as it goes into the system prompt."""
    lines = ["EVENT TYPES (values of event.type)"]
    lines += [f"- {k}: {v}" for k, v in EVENT_TYPES.items()]
    lines += ["", "EVENT FIELDS (read from the current event; a field the event does not have is missing)"]
    lines += [f"- {k}: {v}" for k, v in EVENT_FIELDS.items()]
    lines += ["", "BUILT-IN FACTS"]
    lines += [f"- {k}: {v}" for k, v in BUILTIN_FACTS.items()]
    lines += ["", "FEATURES (computed from the night's history)"]
    lines += [f"- {k}: {v}" for k, v in FEATURE_FACTS.items()]
    return "\n".join(lines)
