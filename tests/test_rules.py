from app.rules import combine, facts_read, holds, leaf


def test_operators():
    assert leaf(5, "eq", 5) and not leaf(True, "eq", 1) and not leaf("1", "eq", 1)
    assert leaf("a", "neq", "b") and not leaf(None, "neq", "b") and not leaf(1, "neq", "1")
    assert leaf(10, "gte", 10) and not leaf(10, "gt", 10) and leaf(9, "lt", 10) and leaf(10, "lte", 10)
    assert not leaf(True, "gte", 0) and not leaf("10", "gte", 1)
    assert leaf("RTGS", "in", ["NPSB", "RTGS"]) and not leaf("x", "in", [])
    assert leaf("x", "not_in", []) and not leaf(None, "not_in", ["a"]) and leaf(1, "not_in", ["1"])
    assert leaf("Invest BONUS", "contains_any", ["bonus"]) and not leaf("x", "contains_any", [])
    assert leaf("abc", "contains_any", [""]) and not leaf(5, "contains_any", ["5"])
    assert leaf("কো", "contains_any", ["কো"])           # NFC on both sides
    assert leaf(None, "is_missing", None) and not leaf(0, "is_missing", None)
    assert leaf(2**40, "gt", 2**39)


def test_groups_and_missing():
    read = {"a": 1}.get
    assert holds({"all": []}, read) and not holds({"any": []}, read)
    assert holds({"not": {"fact": "zzz", "op": "neq", "value": 1}}, read)
    nested = {"all": [{"fact": "a", "op": "eq", "value": 1}, {"not": {"any": [{"fact": "b", "op": "eq", "value": 2}]}}]}
    assert holds(nested, read) and facts_read(nested) == ["a", "b"]


def test_combine_assumption_a1():
    r = lambda d, reason: {"then": {"decision": d, "reason": reason}}
    assert combine([], {"decision": "APPROVE", "reason": "NONE"}) == ("APPROVE", ["NONE"])
    assert combine([r("HOLD", "MULE_ACTIVITY"), r("DECLINE", "CARD_TESTING"), r("APPROVE", "NONE")],
                   {"decision": "APPROVE", "reason": "NONE"}) == ("DECLINE", ["MULE_ACTIVITY", "CARD_TESTING"])
    assert combine([r("HOLD", "NONE"), r("HOLD", "NONE")], {}) == ("HOLD", ["NONE"])
