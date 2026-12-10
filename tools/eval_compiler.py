"""Compile hand-written rule texts with the real LLM and compare with the expected form.

    uv run --env-file .env python tools/eval_compiler.py [--batch] [--pause SECONDS] [--only 1,5,6] [--out results.json]

Each text is compiled on its own (fresh cache) under the real COMPILE_DEADLINE_S, so the
seconds and the model are those of one ruleset holding that rule. --batch also compiles
all of them as one ruleset. None of these texts is in the prompt.
"""
import asyncio
import json
import logging
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app import compiler  # noqa: E402


def L(fact, op, value):
    return {"fact": fact, "op": op, "value": value}


def T(decision, reason, freeze=False):
    return {"decision": decision, "reason": reason, "freeze": freeze}


CASES = [
    ("undefined window",
     "Hold it for the analysts as an account takeover if this account made 3 or more outgoing payments (transfers, "
     "MFS cash-outs, card payments or bill payments) in the 45 minutes before this one, and keep checking the rest.",
     {"when": L("undefined", "gte", 3), "then": T("HOLD", "ACCOUNT_TAKEOVER"), "stop": False}),
    ("it is not the case that",
     "Decline it as a social engineering scam and don't check any further rules when it is not the case that either "
     "the place the payment was made is exactly the customer's home city or the customer first paid this payee 30 "
     "days ago or more.",
     {"when": {"not": {"any": [L("txn.geo_is_home", "eq", True), L("counterparty.first_seen_days", "gte", 30)]}},
      "then": T("DECLINE", "SOCIAL_ENGINEERING_SCAM"), "stop": True}),
    ("is none of these, one element",
     "If the merchant's country is none of these: \"BD\", and the amount is more than 20000 Taka, hold it for the "
     "analysts as card testing and keep checking the rest.",
     {"when": {"all": [L("event.merchant.country", "not_in", ["BD"]), L("event.amount", "gt", 20000)]},
      "then": T("HOLD", "CARD_TESTING"), "stop": False}),
    ("the number 1 against a boolean",
     "Approve it with no fraud reason and don't check any further rules when whether the payee is one this customer "
     "has never paid before equals the number 1.",
     {"when": L("counterparty.is_new", "eq", 1), "then": T("APPROVE", "NONE"), "stop": True}),
    ("Bangla memo list",
     "Hold it for the analysts as a social engineering scam if the memo on this payment contains any of these, "
     "ignoring case: \"লটারি\", \"bKash Agent\", \"পুরস্কার\", and keep checking the rest.",
     {"when": L("event.memo", "contains_any", ["লটারি", "bKash Agent", "পুরস্কার"]),
      "then": T("HOLD", "SOCIAL_ENGINEERING_SCAM"), "stop": False}),
    ("payers, this event counted",
     "Decline it as mule activity, freeze the account, and don't check any further rules if the number of different "
     "accounts that sent transfers to this payee account in the 60 minutes before this one, counting this transfer "
     "too, is 3 or more.",
     {"when": L("f.senders_to_cp_60m", "gte", 3), "then": T("DECLINE", "MULE_ACTIVITY", True), "stop": True}),
    ("payers, this event not counted",
     "Hold it for the analysts as mule activity and keep checking the rest when the number of different accounts "
     "that sent transfers to the same payee account in the 60 minutes before this event, not counting this one, is "
     "at least 2.",
     {"when": L("f.payers_60m", "gte", 2), "then": T("HOLD", "MULE_ACTIVITY"), "stop": False}),
    ("same customer cash-outs",
     "Hold it for the analysts as an account takeover when this customer made 2 or more MFS cash-outs in the 60 "
     "minutes before this one, and keep checking the rest.",
     {"when": L("f.cash_count_60m", "gte", 2), "then": T("HOLD", "ACCOUNT_TAKEOVER"), "stop": False}),
    ("same account cash-outs",
     "If this account made at least 3 MFS cash-outs in the 10 minutes before this one, decline it as mule activity "
     "and don't check any further rules.",
     {"when": L("f.cashouts_10m", "gte", 3), "then": T("DECLINE", "MULE_ACTIVITY"), "stop": True}),
    ("age band, neq, last reset method",
     "Hold it for the analysts as a dormant reactivation when all of these are true: the customer was last active "
     "365 days ago or more, the customer is aged 60 or more, and the method of the customer's latest earlier "
     "password reset is something other than \"SMS_OTP\"; keep checking the rest.",
     {"when": {"all": [L("event.customer.last_active_days", "gte", 365), L("event.customer.age_band", "eq", "60+"),
                       L("f.last_reset_method", "neq", "SMS_OTP")]},
      "then": T("HOLD", "DORMANT_REACTIVATION"), "stop": False}),
]


def canon(node):
    """Order-insensitive form of a condition, for comparison."""
    if isinstance(node, dict):
        if "all" in node or "any" in node:
            g = "all" if "all" in node else "any"
            return {g: sorted((canon(c) for c in node[g]), key=json.dumps)}
        if "not" in node:
            return {"not": canon(node["not"])}
        return {k: node.get(k) for k in ("fact", "op", "value")}
    return node


def same(a, b):
    return (json.dumps(canon(a["when"]), sort_keys=True) == json.dumps(canon(b["when"]), sort_keys=True)
            and a["then"] == b["then"] and a["stop"] == b["stop"])


async def one(name, text, expected):
    compiler.CACHE.clear()
    t0 = time.monotonic()
    found = await compiler.translate_texts([text])
    tr = found[text]
    wall = time.monotonic() - t0
    row = {"case": name, "text": text, "seconds": round(wall, 2)}
    if tr is None:
        row.update(compiled=None, problems=["no answer before the deadline"], model=None, match=False)
    else:
        row.update(compiled=tr.body, problems=tr.fatal + tr.problems, model=tr.model, match=same(tr.body, expected))
    return row


async def main(batch, out_path, pause, only=None):
    rows = []
    cases = [c for i, c in enumerate(CASES) if only is None or i in only]
    for k, (name, text, expected) in enumerate(cases):
        if k and pause:
            await asyncio.sleep(pause)          # stay under a per-minute request quota
        rows.append(await one(name, text, expected))
        r = rows[-1]
        print(f"{'OK ' if r['match'] else 'BAD'} {r['seconds']:5.2f}s {r['model']}  {name}", flush=True)
    if batch:
        await asyncio.sleep(pause)
        compiler.CACHE.clear()
        ruleset = {"version": "eval", "default": {"decision": "APPROVE", "reason": "NONE"},
                   "rules": [{"id": f"E{i}", "priority": i, "enabled": True, "text": t}
                             for i, (_, t, _) in enumerate(CASES)]}
        t0 = time.monotonic()
        out = await compiler.compile_ruleset(ruleset)
        wall = time.monotonic() - t0
        ok = out is not None and all(same(r, e) for r, (_, _, e) in zip(out["rules"], CASES))
        print(f"batch of {len(CASES)} as one ruleset: {'OK' if ok else 'FAILED/DIFFERENT'} in {wall:.2f}s")
    if out_path:
        pathlib.Path(out_path).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
    pause = float(sys.argv[sys.argv.index("--pause") + 1]) if "--pause" in sys.argv else 0.0
    only = ({int(i) for i in sys.argv[sys.argv.index("--only") + 1].split(",")}
            if "--only" in sys.argv else None)
    asyncio.run(main("--batch" in sys.argv, out, pause, only))
