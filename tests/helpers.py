"""Builders for synthetic events. All times are minutes after 22:30 on the contest night."""
import json
from datetime import datetime, timedelta

from tests.stub_compiler import TABLE

BASE = datetime.fromisoformat("2026-12-10T22:30:00+06:00")


def ts(minute, second=0):
    return (BASE + timedelta(minutes=minute, seconds=second)).isoformat()


def customer(cid="C-1", **kw):
    c = {"id": cid, "segment": "SALARIED", "age_band": "26-35", "account_age_days": 1000,
         "last_active_days": 1, "avg_monthly_out": 30000, "home_geo": "Rajshahi"}
    c.update(kw)
    return c


def rule(rid, text, when, decision, reason="NONE", freeze=False, stop=False, priority=10, enabled=True):
    """Registers text in the stub compiler and returns the English rule as the grader sends it."""
    TABLE[text] = {"when": when, "then": {"decision": decision, "reason": reason, "freeze": freeze},
                   "stop": stop}
    return {"id": rid, "priority": priority, "enabled": enabled, "text": text}


def ruleset(*rules, default=("APPROVE", "NONE")):
    return {"version": "T", "default": {"decision": default[0], "reason": default[1]}, "rules": list(rules)}


def start(sid, accounts, rules=None, capacity=5):
    return {"session_id": sid, "seq": 1, "type": "SESSION_START", "ts": ts(0), "received_at": ts(0),
            "config": {"night_start": ts(0), "night_end": ts(330), "hold_capacity_per_hour": capacity,
                       "gap_timeout_ms": 1500,
                       "accounts": [{"account_id": a, "customer_id": "C" + a[1:], "balance": b}
                                    for a, b in accounts.items()],
                       "rules": rules or ruleset()}}


def event(sid, seq, kind, minute, second=0, **fields):
    e = {"session_id": sid, "seq": seq, "type": kind, "ts": ts(minute, second), "received_at": ts(minute, second)}
    e.update(fields)
    return e


def transfer(sid, seq, minute, amount, account="A-1", cp="X-9", rail="NPSB", first_seen=None, second=0, **kw):
    fields = dict(customer=customer("C" + account[1:]), account_id=account, amount=amount, rail=rail,
                  device_id="D-1", geo="Dhaka",
                  counterparty={"account_id": cp, "bank": "B", "name": "N", "first_seen": first_seen})
    fields.update(kw)
    return event(sid, seq, "TRANSFER", minute, second, **fields)


async def send(client, ev):
    r = await client.post("/decide", content=json.dumps(ev).encode())
    return r.status_code, r.json()
