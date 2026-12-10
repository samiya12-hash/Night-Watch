"""Compiler tests with a fake LLM: no network. The fake replaces llm._call, so hedging,
fallback, batching, repair, caching and the deadline all run for real."""
import asyncio
import json
import logging

import pytest

from app import compiler
from app.compiler import llm
from app.compiler.outcome import parse_outcome
from app.compiler.prompt import EXAMPLES
from app.compiler.verify import verify

N0_TEXT, N0_ANSWER = EXAMPLES[2]          # Night 0 R-ATO-03: hold, keep checking
CARD_TEXT, CARD_ANSWER = EXAMPLES[3]      # undefined window

TEXT_A = ("If the customer has failed to log in 3 or more times in the 30 minutes before this event, hold it for "
          "the analysts as an account takeover and keep checking the rest.")
GOOD_A = {"when": {"fact": "f.failed_logins_30m", "op": "gte", "value": 3,
                   "quote": "failed to log in 3 or more times in the 30 minutes before this event"},
          "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False}, "stop": False}
WRONG_WINDOW_A = {"when": {"fact": "f.failed_logins_20m", "op": "gte", "value": 3,
                           "quote": "failed to log in 3 or more times in the 30 minutes before this event"},
                  "then": GOOD_A["then"], "stop": False}


def ruleset(*texts, enabled=True):
    return {"version": "T", "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [{"id": f"R{i}", "priority": i, "enabled": enabled, "text": t} for i, t in enumerate(texts)]}


class FakeLLM:
    """answers: {text: [answer for call 1, answer for call 2 (repair), ...]}.
    behaviour: {model: "ok" | "429" | seconds to sleep before answering}."""

    def __init__(self, answers, behaviour=None):
        self.answers = {t: list(a) for t, a in answers.items()}
        self.behaviour = behaviour or {}
        self.calls = []

    def _next(self, text):
        queue = self.answers[text]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    async def __call__(self, model, base, key, messages, max_tokens, timeout):
        self.calls.append((model, len(messages)))
        how = self.behaviour.get(model, "ok")
        if how == "429":
            raise llm.LLMError(f"{model}: HTTP 429 quota", 429)
        if how == "503-once":
            self.behaviour[model] = "ok"
            raise llm.LLMError(f"{model}: HTTP 503 busy", 503)
        if how == "503":
            raise llm.LLMError(f"{model}: HTTP 503 busy", 503)
        if isinstance(how, (int, float)):
            await asyncio.sleep(how)
        payload = json.loads(messages[1]["content"].rsplit("\n", 1)[1])
        if isinstance(payload, str):                                   # single (or its repair)
            return "```json\n" + json.dumps(self._next(payload)) + "\n```"
        out = {}
        for k, v in payload.items():                                   # batch or batch repair
            out[k] = self._next(v["text"] if isinstance(v, dict) else v)
        return json.dumps(out)


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "primary")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "fallback")
    monkeypatch.setenv("LLM_HEDGE_S", "2.5")
    monkeypatch.setenv("LLM_BATCH", "1")
    monkeypatch.setenv("COMPILE_DEADLINE_S", "6.5")
    monkeypatch.setenv("COMPILER_ORDER", "llm_only")     # these tests are about the LLM path
    compiler.CACHE.clear()
    compiler.INFLIGHT.clear()
    yield
    compiler.CACHE.clear()
    compiler.INFLIGHT.clear()


def use(monkeypatch, fake):
    monkeypatch.setattr(llm, "_call", fake)
    return fake


# ---------------- outcome parser ----------------

def test_outcome_parser_forms():
    assert parse_outcome("Decline it as an account takeover, freeze the account, and don't check any further rules.") \
        == {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True, "stop": True}
    assert parse_outcome("Once that matches, don’t check any further rules: it is declined as card testing.") \
        == {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": False, "stop": True}
    assert parse_outcome("hold it for the analysts with no fraud reason, and keep checking the rest") \
        == {"decision": "HOLD", "reason": "NONE", "freeze": False, "stop": False}
    assert parse_outcome("Approve it as a dormant reactivation and keep checking the rest.")["decision"] == "APPROVE"


def test_outcome_parser_masks_quoted_strings_and_refuses_to_guess():
    text = ('If the memo contains any of these, ignoring case: "hold", "decline it", "freeze the account", '
            'approve it as mule activity and keep checking the rest.')
    assert parse_outcome(text) == {"decision": "APPROVE", "reason": "MULE_ACTIVITY", "freeze": False, "stop": False}
    unclear = parse_outcome("hold or decline, keep checking the rest and don't check any further rules")
    assert unclear["decision"] is None and unclear["stop"] is None and unclear["reason"] is None


# ---------------- verifier ----------------

def leaf(fact, op, value, quote):
    return {"fact": fact, "op": op, "value": value, "quote": quote}


def body(when, decision="HOLD", reason="NONE"):
    return {"when": when, "then": {"decision": decision, "reason": reason, "freeze": False}, "stop": False}


def test_verifier_accepts_every_prompt_example():
    for text, answer in EXAMPLES:
        assert verify(text, answer) == ([], []), text


def test_verifier_structure_is_fatal():
    fatal, _ = verify("x", body(leaf("event.amount", "gte", "5", "x")))
    assert fatal and "whole number" in fatal[0]
    assert verify("x", body({"all": {}}))[0]
    assert verify("x", body(leaf("event.memo", "contains_any", "bonus", "x")))[0]
    assert verify("x", body(leaf("event.amount", "between", 1, "x")))[0]
    assert verify("x", {"when": {"all": []}, "then": {"decision": "BLOCK", "reason": "NONE"}, "stop": True})[0]


def test_verifier_checks_2_to_8():
    t = 'Hold it when the risk score is more than 80 and keep checking the rest.'
    assert any("keyword table" in p for p in verify(t, body(leaf("risk.score", "gt", 80, "the risk score is more than 80")))[1])
    assert any("does not occur" in p for p in verify(t, body(leaf("undefined", "gt", 80, "risk is high")))[1])
    assert any("has no quote" in p for p in verify(t, body({"fact": "undefined", "op": "gt", "value": 80}))[1])

    _, problems = verify(TEXT_A, WRONG_WINDOW_A)                                         # 4 windows
    assert any("20-minute window" in p for p in problems)
    assert any("number 30" in p for p in problems)                                      # 5 numbers
    t5 = 'Hold it if the amount is 5000 Taka or more and keep checking the rest.'
    assert any("value 6000 is not said" in p for p in verify(t5, body(leaf("event.amount", "gte", 6000, "the amount is 5000 Taka or more")))[1])

    t6 = 'Hold it if the memo contains any of these, ignoring case: "bKash", "লটারি", and keep checking the rest.'
    _, problems = verify(t6, body(leaf("event.memo", "contains_any", ["bkash", "লটারি"],
                                       'the memo contains any of these, ignoring case: "bKash", "লটারি"')))
    assert any('"bKash" is not used' in p for p in problems) and any('"bkash" does not appear' in p for p in problems)
    t6b = "Hold it if the customer is elderly and the rail is RTGS, and keep checking the rest."
    t6c = "Hold it if the customer is aged 60 or more, and keep checking the rest."
    assert verify(t6c, body(leaf("event.customer.age_band", "eq", "60+", "the customer is aged 60 or more"))) == ([], [])
    assert verify(t6b, body({"all": [leaf("event.customer.segment", "eq", "ELDERLY", "the customer is elderly"),
                                     leaf("event.rail", "eq", "RTGS", "the rail is RTGS")]})) == ([], [])

    _, problems = verify(t5, body(leaf("event.amount", "gt", 5000, "the amount is 5000 Taka or more")))  # 7
    assert any("implies gte" in p for p in problems)
    t7 = "Hold it if this device was used for 2 or more transfers or MFS cash-outs of at least 10000 Taka in the 60 minutes before this one, and keep checking the rest."
    assert verify(t7, body(leaf("f.dev_big_60m", "gte", 2, t7[11:-29]))) == ([], [])  # filter wording ignored

    t8 = "Hold it when it is not the case that the amount is 10 or more, and keep checking the rest."
    _, problems = verify(t8, body(leaf("event.amount", "lt", 10, "the amount is 10 or more")))
    assert any("not node" in p for p in problems)


# ---------------- compile flow ----------------

async def test_compiles_and_caches_clean_translations(monkeypatch):
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}))
    out = await compiler.compile_ruleset(ruleset(N0_TEXT))
    assert out["rules"][0]["when"]["all"][0] == {"fact": "f.failed_logins_45m", "op": "gte", "value": 2}
    assert out["rules"][0]["id"] == "R0" and out["rules"][0]["stop"] is False
    assert out["default"] == {"decision": "APPROVE", "reason": "NONE"}
    assert len(fake.calls) == 1
    await compiler.compile_ruleset(ruleset(N0_TEXT))
    assert len(fake.calls) == 1                                       # cache hit


async def test_identical_texts_in_flight_share_one_call(monkeypatch):
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}, {"primary": 0.2}))
    a, b = await asyncio.gather(compiler.compile_ruleset(ruleset(N0_TEXT)),
                                compiler.compile_ruleset(ruleset(N0_TEXT, N0_TEXT)))
    assert a["rules"][0]["when"] == b["rules"][1]["when"] and len(fake.calls) == 1


async def test_disabled_rules_are_skipped(monkeypatch):
    fake = use(monkeypatch, FakeLLM({}))
    out = await compiler.compile_ruleset(ruleset("anything at all", enabled=False))
    assert out == {"default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []} and fake.calls == []


async def test_batch_mode_one_call_and_parallel_mode_one_per_rule(monkeypatch):
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER], CARD_TEXT: [CARD_ANSWER]}))
    out = await compiler.compile_ruleset(ruleset(N0_TEXT, CARD_TEXT))
    assert [r["then"]["reason"] for r in out["rules"]] == ["ACCOUNT_TAKEOVER", "CARD_TESTING"]
    assert len(fake.calls) == 1
    compiler.CACHE.clear()
    monkeypatch.setenv("LLM_BATCH", "0")
    await compiler.compile_ruleset(ruleset(N0_TEXT, CARD_TEXT))
    assert len(fake.calls) == 3


async def test_repair_fixes_a_wrong_window(monkeypatch):
    fake = use(monkeypatch, FakeLLM({TEXT_A: [WRONG_WINDOW_A, GOOD_A]}))
    out = await compiler.compile_ruleset(ruleset(TEXT_A))
    assert out["rules"][0]["when"]["fact"] == "f.failed_logins_30m"
    assert [n for _, n in fake.calls] == [2, 4]                       # first call, then the repair turn
    assert TEXT_A in compiler.CACHE


async def test_batch_repair_is_one_call(monkeypatch):
    monkeypatch.setenv("LLM_BATCH", "1")
    fake = use(monkeypatch, FakeLLM({TEXT_A: [WRONG_WINDOW_A, GOOD_A], N0_TEXT: [N0_ANSWER]}))
    out = await compiler.compile_ruleset(ruleset(TEXT_A, N0_TEXT))
    assert out["rules"][0]["when"]["fact"] == "f.failed_logins_30m" and len(fake.calls) == 2


async def test_unrepaired_problems_still_run_but_are_not_cached(monkeypatch):
    use(monkeypatch, FakeLLM({TEXT_A: [WRONG_WINDOW_A]}))
    out = await compiler.compile_ruleset(ruleset(TEXT_A))
    assert out["rules"][0]["when"]["fact"] == "f.failed_logins_20m" and TEXT_A not in compiler.CACHE


async def test_deterministic_outcome_overrides_the_model(monkeypatch):
    wrong = dict(N0_ANSWER, then={"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": True}, stop=True)
    use(monkeypatch, FakeLLM({N0_TEXT: [wrong]}))
    rule = (await compiler.compile_ruleset(ruleset(N0_TEXT)))["rules"][0]
    assert rule["then"] == {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False} and rule["stop"] is False


async def test_structurally_invalid_answer_gives_none_and_logs_why(monkeypatch, caplog):
    use(monkeypatch, FakeLLM({TEXT_A: [{"when": {"fact": "f.failed_logins_30m", "op": "gte", "value": "3"},
                                        "then": GOOD_A["then"], "stop": False}]}))
    with caplog.at_level(logging.INFO):
        assert await compiler.compile_ruleset(ruleset(TEXT_A)) is None
    assert "rule R0 left out, no valid translation" in caplog.text and "whole number" in caplog.text


async def test_fallback_on_429(monkeypatch):
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}, {"primary": "429"}))
    found = await compiler.translate_texts([N0_TEXT])
    assert found[N0_TEXT].model == "fallback" and [m for m, _ in fake.calls] == ["primary", "fallback"]


async def test_hedge_starts_fallback_when_primary_is_slow(monkeypatch):
    monkeypatch.setenv("LLM_HEDGE_S", "0.1")
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}, {"primary": 1.0, "fallback": 0.05}))
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    found = await compiler.translate_texts([N0_TEXT])
    assert found[N0_TEXT].model == "fallback" and loop.time() - t0 < 0.5
    assert [m for m, _ in fake.calls] == ["primary", "fallback"]


async def test_primary_wins_when_it_answers_first(monkeypatch):
    monkeypatch.setenv("LLM_HEDGE_S", "0.1")
    use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}, {"primary": 0.2, "fallback": 1.0}))
    assert (await compiler.translate_texts([N0_TEXT]))[N0_TEXT].model == "primary"


async def test_deadline_is_a_hard_stop(monkeypatch, caplog):
    monkeypatch.setenv("COMPILE_DEADLINE_S", "0.3")
    use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}, {"primary": 5, "fallback": 5}))
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    with caplog.at_level(logging.INFO):
        assert await compiler.compile_ruleset(ruleset(N0_TEXT)) is None
    assert loop.time() - t0 < 0.45
    await asyncio.sleep(0.05)
    assert compiler.INFLIGHT == {}


async def test_no_repair_when_time_is_short(monkeypatch):
    monkeypatch.setenv("COMPILE_DEADLINE_S", "1.2")
    fake = use(monkeypatch, FakeLLM({TEXT_A: [WRONG_WINDOW_A, GOOD_A]}, {"primary": 0.4}))
    out = await compiler.compile_ruleset(ruleset(TEXT_A))
    assert out["rules"][0]["when"]["fact"] == "f.failed_logins_20m" and len(fake.calls) == 1


def test_parse_json_strips_fences_and_prose():
    assert llm.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.parse_json('Here you go: {"a": 1} done') == {"a": 1}
    assert llm.parse_json("[1, 2]") == [1, 2]
    with pytest.raises(llm.LLMError):
        llm.parse_json('"just a string"')
    assert compiler.batch_answers([{"a": 1}, {"b": 2}]) == {"0": {"a": 1}, "1": {"b": 2}}
    assert compiler.batch_answers({"rules": [{"a": 1}]}) == {"0": {"a": 1}}
    assert compiler.batch_answers({"0": {"a": 1}, "1": {}}) == {"0": {"a": 1}, "1": {}}
    assert compiler.one_answer([{"a": 1}]) == {"a": 1}


async def test_missing_key_fails_cleanly(monkeypatch, caplog):
    monkeypatch.setenv("LLM_API_KEY", "")
    with caplog.at_level(logging.INFO):
        assert await compiler.compile_ruleset(ruleset(N0_TEXT)) is None
    assert "LLM_MODEL or LLM_API_KEY is not set" in caplog.text


async def test_transient_503_on_both_models_is_retried_once(monkeypatch):
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}, {"primary": "503-once", "fallback": "503-once"}))
    found = await compiler.translate_texts([N0_TEXT])
    assert found[N0_TEXT].model == "primary"
    assert [m for m, _ in fake.calls] == ["primary", "fallback", "primary"]


async def test_quota_429_is_not_retried(monkeypatch, caplog):
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER]}, {"primary": "429", "fallback": "503"}))
    with caplog.at_level(logging.INFO):
        assert await compiler.compile_ruleset(ruleset(N0_TEXT)) is None
    assert [m for m, _ in fake.calls] == ["primary", "fallback", "fallback"]
    assert "HTTP 429 quota" in caplog.text


async def test_failed_batch_does_not_fan_out(monkeypatch):
    fake = use(monkeypatch, FakeLLM({N0_TEXT: [N0_ANSWER], CARD_TEXT: [CARD_ANSWER]}, {"primary": "429", "fallback": "429"}))
    assert await compiler.compile_ruleset(ruleset(N0_TEXT, CARD_TEXT)) is None
    assert len(fake.calls) == 2


def test_error_summary_is_one_line():
    import httpx
    r = httpx.Response(429, json=[{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                             "message": "Quota exceeded.\n* limit: 5"}}])
    assert llm._error_summary(r) == "RESOURCE_EXHAUSTED Quota exceeded. * limit: 5"
