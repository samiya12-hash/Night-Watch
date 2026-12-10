import asyncio
import json

import app.main
from tests.helpers import customer, event, rule, ruleset, send, start, transfer

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
ALWAYS = {"all": []}


async def test_health(client):
    r = await client.get("/health")
    assert (r.status_code, r.json()) == (200, {"status": "ok"})


# ---------------- validation ----------------

async def test_validation_errors_change_no_state(client):
    assert (await send(client, start("V", {"A-1": 1000})))[0] == 200
    night = app.main.nights["V"]
    good = transfer("V", 2, 1, 100)

    async def raw(body):
        r = await client.post("/decide", content=body)
        return r.status_code, r.json()

    assert await raw(b"{not json") == (400, {"error": "MALFORMED_JSON"})
    assert await raw(b"[1, 2]") == (400, {"error": "MALFORMED_JSON"})
    assert await raw(b'{"a": NaN}') == (400, {"error": "MALFORMED_JSON"})

    def variant(**changes):
        e = json.loads(json.dumps(good))
        for path, value in changes.items():
            target, *keys = path.split("__")
            obj = e
            for k in [target, *keys][:-1]:
                obj = obj[k]
            last = [target, *keys][-1]
            if value is KeyError:
                del obj[last]
            else:
                obj[last] = value
        return e

    cases = [
        (variant(type=KeyError), "MISSING_FIELD"),
        (variant(type=5), "INVALID_FIELD"),
        (variant(type="WIRE"), "UNKNOWN_TYPE"),
        (variant(amount=KeyError), "MISSING_FIELD"),
        (variant(amount=None), "MISSING_FIELD"),
        (variant(customer__home_geo=None), "MISSING_FIELD"),
        (variant(counterparty__first_seen=KeyError), "MISSING_FIELD"),
        (variant(amount="100"), "INVALID_FIELD"),
        (variant(amount=True), "INVALID_FIELD"),
        (variant(amount=100.0), "INVALID_FIELD"),
        (variant(amount=0), "INVALID_FIELD"),
        (variant(rail="SWIFT"), "INVALID_FIELD"),
        (variant(ts="2026-12-10T22:31:00Z"), "INVALID_FIELD"),
        (variant(ts="2026-02-30T22:31:00+06:00"), "INVALID_FIELD"),
        (variant(memo=5), "INVALID_FIELD"),
        (variant(session_id="NOPE"), "UNKNOWN_SESSION"),
        (variant(account_id="A-404"), "UNKNOWN_ACCOUNT"),
        (variant(rail="INTERNAL", counterparty__account_id="A-404"), "UNKNOWN_ACCOUNT"),
    ]
    for ev, code in cases:
        assert await send(client, ev) == (400, {"error": code}), code
    assert night.next_seq == 2 and night.slots.keys() == {1} and night.balance == {"A-1": 1000}

    status, body = await send(client, good)      # the valid event with the same seq still works
    assert status == 200 and body["decision"] == "APPROVE" and body["balance_after"] == 900


async def test_memo_may_be_absent_null_or_empty(client):
    await send(client, start("M", {"A-1": 1000}))
    for seq, memo in ((2, None), (3, ""), (4, "টাকা")):
        assert (await send(client, transfer("M", seq, seq, 10, memo=memo)))[0] == 200
    e = transfer("M", 5, 5, 10)
    assert "memo" not in e and (await send(client, e))[0] == 200


async def test_failed_compile_is_422_and_night_uses_default(client):
    bad = start("C", {"A-1": 1000}, ruleset({"id": "R", "priority": 1, "enabled": True, "text": "unknown"},
                                             default=("HOLD", "NONE")))
    assert await send(client, bad) == (422, {"error": "COMPILATION_FAILED"})
    assert await send(client, bad) == (422, {"error": "COMPILATION_FAILED"})   # duplicate: same 422
    status, body = await send(client, transfer("C", 2, 1, 100))
    assert body["decision"] == "HOLD" and body["matched_rules"] == []


# ---------------- idempotency and ordering ----------------

async def test_duplicate_and_payload_mismatch(client):
    await send(client, start("D", {"A-1": 1000}))
    first = await send(client, transfer("D", 2, 1, 100))
    assert await send(client, transfer("D", 2, 1, 100)) == first
    assert await send(client, transfer("D", 2, 1, 999)) == (409, {"error": "PAYLOAD_MISMATCH"})
    assert app.main.nights["D"].balance["A-1"] == 900
    assert await send(client, start("D", {"A-1": 1000})) == (200, ACK)       # duplicate start


async def test_duplicate_after_rules_update_repeats_first_answer(client):
    hold = rule("H", "hold everything (test)", ALWAYS, "HOLD", "MULE_ACTIVITY")
    await send(client, start("U", {"A-1": 1000}))
    first = await send(client, transfer("U", 2, 1, 100))
    assert first[1]["decision"] == "APPROVE"
    assert (await send(client, event("U", 3, "RULES_UPDATE", 2, rules=ruleset(hold))))[0] == 200
    assert await send(client, transfer("U", 2, 1, 100)) == first
    assert (await send(client, transfer("U", 4, 3, 100)))[1]["decision"] == "HOLD"


async def test_gap_is_given_up_then_late_copy_is_stale(client):
    await send(client, start("G", {"A-1": 1000}))
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    status, body = await send(client, transfer("G", 3, 2, 100))
    waited = loop.time() - t0
    assert status == 200 and body["balance_after"] == 900
    assert 1.5 <= waited < 2.5
    assert await send(client, transfer("G", 2, 1, 100)) == (409, {"error": "STALE_SEQ"})
    assert await send(client, transfer("G", 2, 1, 100)) == (409, {"error": "STALE_SEQ"})
    end = event("G", 4, "SESSION_END", 3)
    assert await send(client, end) == (200, ACK)
    assert await send(client, end) == (200, ACK)                                # after SESSION_END


async def test_two_gaps_do_not_add_up(client):
    await send(client, start("G2", {"A-1": 1000}))
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    results = await asyncio.gather(send(client, transfer("G2", 3, 2, 10)),
                                   send(client, transfer("G2", 5, 4, 10)))
    assert loop.time() - t0 < 2.5
    assert [r[1]["balance_after"] for r in results] == [990, 980]


async def test_out_of_order_wave_fills_in(client):
    await send(client, start("O", {"A-1": 1000}))
    later = asyncio.create_task(send(client, transfer("O", 3, 2, 300)))
    await asyncio.sleep(0.05)
    earlier = await send(client, transfer("O", 2, 1, 800))
    assert earlier[1]["decision"] == "APPROVE" and earlier[1]["balance_after"] == 200
    status, body = await later
    assert body["reason_codes"] == ["INSUFFICIENT_FUNDS"] and body["balance_after"] == 200


async def test_disconnect_does_not_cancel_the_event(client):
    await send(client, start("X", {"A-1": 1000}))
    waiting = asyncio.create_task(send(client, transfer("X", 3, 2, 100)))
    await asyncio.sleep(0.05)
    waiting.cancel()                                                             # client gives up
    await asyncio.sleep(0.05)
    await send(client, transfer("X", 2, 1, 100))
    status, body = await send(client, transfer("X", 3, 2, 100))                  # retry
    assert status == 200 and body["balance_after"] == 800


# ---------------- money ----------------

async def test_rush_never_overspends(client):
    await send(client, start("R", {"A-1": 100000}))
    events = [transfer("R", s, 1, 10000, second=s) for s in range(2, 32)]
    results = await asyncio.gather(*(send(client, e) for e in reversed(events)))
    decisions = [b["decision"] for _, b in results]
    assert decisions.count("APPROVE") == 10 and decisions.count("DECLINE") == 20
    assert app.main.nights["R"].balance["A-1"] == 0
    by_seq = {e["seq"]: b for e, (_, b) in zip(reversed(events), results)}
    assert [by_seq[s]["decision"] for s in range(2, 32)] == ["APPROVE"] * 10 + ["DECLINE"] * 20


async def test_amount_equal_to_balance_is_approved(client):
    await send(client, start("E", {"A-1": 500}))
    assert (await send(client, transfer("E", 2, 1, 500)))[1]["balance_after"] == 0


async def test_holds_capacity_and_verdicts(client):
    hold = rule("H", "hold transfers (test)", ALWAYS, "HOLD", "MULE_ACTIVITY")
    await send(client, start("H", {"A-1": 10000, "A-2": 0}, ruleset(hold), capacity=2))
    b2 = (await send(client, transfer("H", 2, 31, 1000, cp="X-bad")))[1]
    b3 = (await send(client, transfer("H", 3, 32, 2000, cp="A-2", rail="INTERNAL")))[1]
    b4 = (await send(client, transfer("H", 4, 33, 500, cp="A-2", rail="INTERNAL")))[1]
    assert (b2["decision"], b2["balance_after"]) == ("HOLD", 9000)
    assert (b3["decision"], b3["balance_after"]) == ("HOLD", 7000)
    assert b4["decision"] == "APPROVE" and b4["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert b4["matched_rules"] == ["H"] and b4["balance_after"] == 6500
    night = app.main.nights["H"]
    assert night.balance["A-2"] == 500                                           # approved INTERNAL credits

    verdict = lambda seq, ref, v: event("H", seq, "ANALYST_VERDICT", 40 + seq, ref_seq=ref, verdict=v)
    assert (await send(client, verdict(5, 2, "FRAUD")))[1] == ACK
    assert night.balance["A-1"] == 7500                                          # released
    assert (await send(client, verdict(6, 3, "LEGIT")))[1] == ACK
    assert night.balance == {"A-1": 7500, "A-2": 2500}                           # captured, receiver credited
    await send(client, verdict(7, 3, "FRAUD"))                                   # already resolved
    await send(client, verdict(8, 99, "LEGIT"))                                  # future seq
    assert night.balance == {"A-1": 7500, "A-2": 2500}
    assert "X-bad" in night.fraud_payees

    # capacity is per Dhaka hour of ts: a new hour has room again
    b9 = (await send(client, transfer("H", 9, 95, 100)))[1]
    assert b9["decision"] == "HOLD"


async def test_confirmed_fraud_fact_after_verdict(client):
    r = rule("CF", "decline confirmed fraud payees (test)",
             {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True}, "DECLINE", "MULE_ACTIVITY",
             stop=True)
    await send(client, start("F", {"A-1": 10000}, ruleset(r)))
    first = (await send(client, transfer("F", 2, 1, 100, cp="X-7")))[1]
    assert first["decision"] == "APPROVE" and first["facts"] == {"counterparty.confirmed_fraud": False}
    await send(client, event("F", 3, "ANALYST_VERDICT", 2, ref_seq=2, verdict="FRAUD"))
    second = (await send(client, transfer("F", 4, 3, 100, cp="X-7")))[1]
    assert second["decision"] == "DECLINE" and second["facts"] == {"counterparty.confirmed_fraud": True}
    assert second["actions"] == [] and second["balance_after"] == 9900


async def test_freeze_declines_later_money_out_but_credits_still_land(client):
    r = rule("FZ", "decline and freeze big ones (test)", {"fact": "event.amount", "op": "gte", "value": 5000},
             "DECLINE", "ACCOUNT_TAKEOVER", freeze=True, stop=True)
    await send(client, start("Z", {"A-1": 10000}, ruleset(r)))
    b = (await send(client, transfer("Z", 2, 1, 6000)))[1]
    assert b["decision"] == "DECLINE" and b["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert b["balance_after"] == 10000
    b = (await send(client, transfer("Z", 3, 2, 10)))[1]
    assert b["reason_codes"] == ["ACCOUNT_FROZEN"] and b["facts"] == {} and b["matched_rules"] == []
    credit = event("Z", 4, "SALARY_CREDIT", 3, customer=customer(), account_id="A-1", amount=500, source="Co")
    b = (await send(client, credit))[1]
    assert b["decision"] == "APPROVE" and b["reason_codes"] == ["NONE"] and b["balance_after"] == 10500


async def test_default_decline_does_not_freeze(client):
    await send(client, start("DD", {"A-1": 1000}, ruleset(default=("DECLINE", "NONE"))))
    b = (await send(client, transfer("DD", 2, 1, 10)))[1]
    assert b["decision"] == "DECLINE" and b["actions"] == []
    assert (await send(client, transfer("DD", 3, 2, 10)))[1]["reason_codes"] == ["NONE"]


async def test_facts_cover_all_enabled_rules_even_after_stop(client):
    r1 = rule("A", "stop rule (test)", ALWAYS, "APPROVE", stop=True, priority=1)
    r2 = rule("B", "later rule (test)", {"all": [{"fact": "f.out_count_10m", "op": "gte", "value": 1},
                                                {"fact": "event.rail", "op": "eq", "value": "NPSB"},
                                                {"fact": "risk.score", "op": "gt", "value": 5}]},
              "HOLD", priority=2)
    r3 = rule("C", "disabled rule (test)", {"fact": "f.tr_max_60m", "op": "gte", "value": 1}, "HOLD",
              priority=3, enabled=False)
    await send(client, start("FA", {"A-1": 1000}, ruleset(r1, r2, r3)))
    b = (await send(client, transfer("FA", 2, 1, 10)))[1]
    assert b["matched_rules"] == ["A"] and b["facts"] == {"f.out_count_10m": 0}


async def test_isolation_between_nights_with_same_accounts(client):
    await asyncio.gather(*(send(client, start(f"I{n}", {"A-1": 1000})) for n in range(10)))
    await asyncio.gather(*(send(client, transfer(f"I{n}", 2, 1, 100 * (n + 1))) for n in range(10)))
    assert [app.main.nights[f"I{n}"].balance["A-1"] for n in range(10)] == [1000 - 100 * (n + 1) for n in range(10)]
