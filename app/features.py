from dataclasses import dataclass
from datetime import date

OUT = ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")
TR, CASH, CARD, LOGIN = ("TRANSFER",), ("MFS_CASHOUT",), ("CARD_TXN",), ("LOGIN",)
ACC, CUST, CARDK, DEV, PAYEE = ("account_id", "customer.id", "card_id",
                                "device_id", "counterparty.account_id")

def get(ev, path):
    """Dotted lookup. None means missing or null. Never raises."""
    for part in path.split("."):
        if not isinstance(ev, dict):
            return None
        ev = ev.get(part)
    return ev

@dataclass(frozen=True)
class F:
    agg: str                  # count | sum | max | distinct | mins_since | last
    types: tuple              # event types that count
    key: str                  # must be equal on the past and the current event
    window: int | None = None # minutes, both ends included; None = whole night
    field: str | None = None  # for sum / max / distinct / last
    where: tuple | None = None# (field, op, value): op in eq, gte, lte, null
    inc: bool = False         # does the current event also count?

FAILED, OK = ("success", "eq", False), ("success", "eq", True)

FEATURES = {
    "f.agents_90m":        F("distinct", CASH, ACC, 90, "agent_id", inc=True),
    "f.bills_20m":         F("count", ("BILL_PAY",), ACC, 20),
    "f.card_30m":          F("count", CARD, CARDK, 30),
    "f.card_cnt_5m":       F("count", CARD, CARDK, 5),
    "f.card_count_10m":    F("count", CARD, CARDK, 10),
    "f.card_max_120m":     F("max", CARD, CARDK, 120, "amount", inc=True),
    "f.card_max_30m":      F("max", CARD, CARDK, 30, "amount"),
    "f.card_txn_15m":      F("count", CARD, CARDK, 15),
    "f.cash_count_60m":    F("count", CASH, CUST, 60),
    "f.cash_max_45m":      F("max", CASH, ACC, 45, "amount"),
    "f.cashouts_10m":      F("count", CASH, ACC, 10),
    "f.cp_senders_30m":    F("distinct", TR, PAYEE, 30, "account_id", inc=True),
    "f.cust_amt_60m":      F("sum", ("TRANSFER", "LOGIN"), CUST, 60, "amount"),
    "f.dev_big_60m":       F("count", ("TRANSFER", "MFS_CASHOUT"), DEV, 60, where=("amount", "gte", 10000)),
    "f.dev_fail_30m":      F("count", LOGIN, DEV, 30, where=FAILED),
    "f.dev_people_60m":    F("distinct", ("LOGIN", "TRANSFER"), DEV, 60, "customer.id"),
    "f.devices_60m":       F("distinct", LOGIN, CUST, 60, "device_id"),
    "f.failed_25m":        F("count", LOGIN, CUST, 25, where=FAILED),
    "f.last_memo":         F("last", TR, ACC, field="memo"),
    "f.last_out_memo":     F("last", ("TRANSFER", "MFS_CASHOUT"), ACC, field="memo"),
    "f.last_reset_method": F("last", ("PASSWORD_RESET",), CUST, field="method"),
    "f.mins_since_device_change": F("mins_since", ("DEVICE_CHANGE",), CUST),
    "f.mins_since_fail":   F("mins_since", LOGIN, CUST, where=FAILED),
    "f.mins_since_login":  F("mins_since", LOGIN, CUST, where=OK),
    "f.mins_since_out":    F("mins_since", OUT, ACC),
    "f.mins_since_reset":  F("mins_since", ("PASSWORD_RESET",), CUST),
    "f.mins_since_sim_swap": F("mins_since", ("SIM_SWAP",), CUST),
    "f.new_device":        F("last", ("DEVICE_CHANGE",), CUST, field="new_device_id"),
    "f.out_cnt_60m":       F("count", OUT, ACC, 60),
    "f.out_new_sum_90m":   F("sum", TR, ACC, 90, "amount", where=("counterparty.first_seen", "null", None)),
    "f.out_sum_30m_inc":   F("sum", OUT, ACC, 30, "amount", inc=True),
    "f.payers_60m":        F("distinct", TR, PAYEE, 60, "account_id"),
    "f.senders_15m":       F("distinct", TR, PAYEE, 15, "account_id", inc=True),
    "f.senders_to_cp_60m": F("distinct", TR, PAYEE, 60, "account_id", inc=True),
    "f.small_card_10m":    F("count", CARD, CARDK, 10, where=("amount", "lte", 100)),
    "f.tr_max_60m":        F("max", TR, ACC, 60, "amount"),
}
for n in (20, 30, 45, 60):
    FEATURES[f"f.failed_logins_{n}m"] = F("count", LOGIN, CUST, n, where=FAILED)
for n in (10, 15, 20, 25, 30):
    FEATURES[f"f.out_count_{n}m"] = F("count", OUT, ACC, n)
for n in (15, 30, 60, 90):
    FEATURES[f"f.out_sum_{n}m"] = F("sum", OUT, ACC, n, "amount")

def _passes(ev, where):
    if where is None:
        return True
    path, op, want = where
    v = get(ev, path)
    if op == "null":
        return v is None
    if v is None:
        return False
    return {"eq": lambda: v is want, "gte": lambda: v >= want, "lte": lambda: v <= want}[op]()

def feature(name, ev, t, history):
    """history: [(epoch_seconds, event)] already processed, in seq order.
    The current event (ev at t) is NOT in history yet."""
    f = FEATURES[name]
    key = get(ev, f.key)
    if key is None:
        return None                                  # key absent: missing, not 0
    rows = history + [(t, ev)] if f.inc else history
    hits = [(ts, e) for ts, e in rows
            if e["type"] in f.types and get(e, f.key) == key
            and (f.window is None or t - f.window * 60 <= ts <= t)
            and _passes(e, f.where)]
    if f.agg == "count":
        return len(hits)
    if f.agg == "mins_since":
        return (t - hits[-1][0]) // 60 if hits else None
    if f.agg == "last":                              # latest event, even if its field is null
        return get(hits[-1][1], f.field) if hits else None
    vals = [v for _, e in hits if (v := get(e, f.field)) is not None]
    if f.agg == "sum":
        return sum(vals)
    if f.agg == "max":
        return max(vals) if vals else None
    return len({(type(v), v) for v in vals})         # distinct

BUILTINS = ("account.balance", "txn.hour", "txn.geo_is_home", "txn.amount_pct_of_monthly_avg",
            "counterparty.is_new", "counterparty.first_seen_days",
            "counterparty.confirmed_fraud", "counterparty.mins_since_beneficiary_add")

def builtin(name, ev, t, history, balance, fraud_payees):
    """Only called for money-out events that reached the rule engine."""
    if name == "account.balance":
        return balance                               # available, before this event
    if name == "txn.hour":
        return int(ev["ts"][11:13])                  # ts is always +06:00
    if name == "txn.geo_is_home":
        return None if ev.get("geo") is None else ev["geo"] == ev["customer"]["home_geo"]
    if name == "txn.amount_pct_of_monthly_avg":
        return ev["amount"] * 100 // max(1, ev["customer"]["avg_monthly_out"])
    if ev["type"] != "TRANSFER":
        return None
    cp = ev["counterparty"]
    if name == "counterparty.is_new":
        return cp["first_seen"] is None
    if name == "counterparty.first_seen_days":
        if cp["first_seen"] is None:
            return None
        return (date.fromisoformat(ev["ts"][:10]) - date.fromisoformat(cp["first_seen"])).days
    if name == "counterparty.confirmed_fraud":
        return cp["account_id"] in fraud_payees
    if name == "counterparty.mins_since_beneficiary_add":
        for ts, e in reversed(history):
            if (e["type"] == "BENEFICIARY_ADD" and e["customer"]["id"] == ev["customer"]["id"]
                    and e["beneficiary"]["account_id"] == cp["account_id"]):
                return (t - ts) // 60
    return None
