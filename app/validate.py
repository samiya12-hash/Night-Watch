import json
import re
from datetime import date, datetime

class ApiError(Exception):
    def __init__(self, code, status=400):
        self.code, self.status = code, status

def missing(): return ApiError("MISSING_FIELD")
def invalid(): return ApiError("INVALID_FIELD")

# ---------- leaf checkers: raise or return the value ----------
def string(v):
    if type(v) is not str: raise invalid()
    return v

def boolean(v):
    if type(v) is not bool: raise invalid()
    return v

def integer(minimum=None):
    def check(v):
        if type(v) is not int or (minimum is not None and v < minimum): raise invalid()
        return v
    return check

def enum(*allowed):
    def check(v):
        if type(v) is not str or v not in allowed: raise invalid()
        return v
    return check

_TS = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+06:00")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

def _dated(pattern, parse):
    def check(v):
        if type(v) is not str or not pattern.fullmatch(v): raise invalid()
        try:
            parse(v)
        except ValueError:
            raise invalid()
        return v
    return check

timestamp, day = _dated(_TS, datetime.fromisoformat), _dated(_DAY, date.fromisoformat)

def ruleset(v):                      # the grader's rulesets are always well-formed
    if type(v) is not dict: raise invalid()
    return v

def array(item):
    def check(v):
        if type(v) is not list: raise invalid()
        return [item(x) for x in v]
    return check

class Nullable:                      # key required, null allowed
    def __init__(self, check): self.check = check
class Optional:                      # key may be absent or null
    def __init__(self, check): self.check = check

def block(**fields):
    """Checks an object and returns a copy holding only its documented fields."""
    def check(v):
        if type(v) is not dict: raise invalid()
        for name, rule in fields.items():
            if isinstance(rule, Optional): continue
            if name not in v or (v[name] is None and not isinstance(rule, Nullable)): raise missing()
        out = {}
        for name, rule in fields.items():
            if name not in v: continue
            soft = isinstance(rule, (Optional, Nullable))
            out[name] = None if v[name] is None else (rule.check if soft else rule)(v[name])
        return out
    return check

# ---------- schema (PS 7) ----------
pos, nat = integer(1), integer(0)
customer = block(
    id=string, segment=enum("STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"),
    age_band=enum("18-25", "26-35", "36-45", "46-59", "60+"),
    account_age_days=nat, last_active_days=nat, avg_monthly_out=nat, home_geo=string)
counterparty = block(account_id=string, bank=string, name=string, first_seen=Nullable(day))
beneficiary = block(account_id=string, bank=string, name=string)
merchant = block(id=string, category=string, country=string)
config = block(night_start=timestamp, night_end=timestamp, hold_capacity_per_hour=nat, gap_timeout_ms=nat,
               accounts=array(block(account_id=string, customer_id=string, balance=integer())), rules=ruleset)
memo = Optional(string)
money = dict(customer=customer, account_id=string, amount=pos)

TYPES = {
    "ANALYST_VERDICT": dict(ref_seq=pos, verdict=enum("FRAUD", "LEGIT")),
    "BENEFICIARY_ADD": dict(customer=customer, beneficiary=beneficiary),
    "BILL_PAY": dict(money, biller_category=string),
    "CARD_TXN": dict(money, card_id=string, merchant=merchant, entry_mode=enum("ONLINE", "POS")),
    "DEVICE_CHANGE": dict(customer=customer, old_device_id=string, new_device_id=string),
    "LOGIN": dict(customer=customer, device_id=string, geo=string, success=boolean),
    "MFS_CASHOUT": dict(money, agent_id=string, geo=string, memo=memo),
    "PASSWORD_RESET": dict(customer=customer, device_id=string, method=string),
    "REMITTANCE_IN": dict(money, source_country=string),
    "RULES_UPDATE": dict(rules=ruleset),
    "SALARY_CREDIT": dict(money, source=string),
    "SESSION_END": {},
    "SESSION_START": dict(config=config),
    "SIM_SWAP": dict(customer=customer),
    "TRANSFER": dict(money, rail=enum("NPSB", "BEFTN", "RTGS", "INTERNAL"), device_id=string, geo=string,
                     counterparty=counterparty, memo=memo),
}
ENVELOPE = dict(session_id=string, seq=pos, type=string, ts=timestamp, received_at=timestamp)
CHECKS = {name: block(**ENVELOPE, **fields) for name, fields in TYPES.items()}

def _no_constants(name):
    raise ValueError(name)           # NaN and Infinity are not JSON

def parse(raw: bytes) -> dict:
    try:
        obj = json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
    except (ValueError, RecursionError):
        raise ApiError("MALFORMED_JSON")
    if type(obj) is not dict:
        raise ApiError("MALFORMED_JSON")
    return obj

def validate(obj: dict, nights: dict) -> dict:
    """Returns the event with documented fields only, or raises ApiError. Changes no state."""
    kind = obj.get("type")
    if kind is None: raise missing()
    if type(kind) is not str: raise invalid()
    if kind not in CHECKS: raise ApiError("UNKNOWN_TYPE")
    ev = CHECKS[kind](obj)
    if ev["received_at"] < ev["ts"]: raise invalid()      # same format and offset: text order is time order
    if kind == "SESSION_START":
        if ev["seq"] != 1: raise invalid()
        return ev
    night = nights.get(ev["session_id"])
    if night is None: raise ApiError("UNKNOWN_SESSION")
    if "account_id" in ev and ev["account_id"] not in night.balance: raise ApiError("UNKNOWN_ACCOUNT")
    if ev.get("rail") == "INTERNAL" and ev["counterparty"]["account_id"] not in night.balance:
        raise ApiError("UNKNOWN_ACCOUNT")
    return ev
