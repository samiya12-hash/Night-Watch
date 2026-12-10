import unicodedata

def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)

def _same(a, b):
    """Strict JSON equality: true is not 1, "1" is not 1."""
    if _num(a) and _num(b):
        return a == b
    return type(a) is type(b) and a == b

def _norm(s):
    return unicodedata.normalize("NFC", s).lower()

def leaf(fact, op, value):
    if op == "is_missing":
        return fact is None
    if fact is None:
        return False                                 # includes neq and not_in
    if op == "eq":
        return _same(fact, value)
    if op == "neq":                                  # a type mismatch is false, not "different"
        same_type = (_num(fact) and _num(value)) or type(fact) is type(value)
        return same_type and not _same(fact, value)
    if op in ("gt", "gte", "lt", "lte"):
        if not (_num(fact) and _num(value)):
            return False
        return {"gt": fact > value, "gte": fact >= value,
                "lt": fact < value, "lte": fact <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list):
            return False
        found = any(_same(fact, v) for v in value)
        return found if op == "in" else not found
    if op == "contains_any":
        if not isinstance(fact, str) or not isinstance(value, list):
            return False
        hay = _norm(fact)
        return any(isinstance(v, str) and _norm(v) in hay for v in value)
    return False

def holds(c, read):
    """read(keyword) -> value or None."""
    if "all" in c:
        return all(holds(x, read) for x in c["all"])
    if "any" in c:
        return any(holds(x, read) for x in c["any"])
    if "not" in c:
        return not holds(c["not"], read)
    return leaf(read(c["fact"]), c["op"], c.get("value"))

def facts_read(c):
    """Every fact the condition mentions, whether or not evaluation gets to it."""
    if "all" in c or "any" in c:
        return [f for x in c.get("all", c.get("any")) for f in facts_read(x)]
    if "not" in c:
        return facts_read(c["not"])
    return [c["fact"]]

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}

def combine(matched, default):
    """ASSUMPTION A1: the released documents do not say how several matches combine.
    Strictest decision wins; reasons of all matched rules, in evaluation order,
    without repeats, without NONE. Keep this the only place that knows."""
    if not matched:
        return default["decision"], [default["reason"]]
    decision = max((r["then"]["decision"] for r in matched), key=SEVERITY.get)
    reasons = list(dict.fromkeys(r["then"]["reason"] for r in matched
                                 if r["then"]["reason"] != "NONE"))
    return decision, reasons or ["NONE"]
