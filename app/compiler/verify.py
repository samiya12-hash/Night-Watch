"""Deterministic checks on one translation (section 9.4).

verify() returns (fatal, problems). `fatal` lists structural defects: the candidate
cannot be run at all. `problems` lists everything else the eight checks find, written
so it can be pasted into a repair call. A soft problem is a reason to retry, never a 422:
the desk's wording is free, so the checker can be wrong where the translation is right.
"""
import re

from .keywords import (DECISIONS, ENUM_VALUES, FILTER_CONSTANTS, KEYWORDS, OPERATORS, REASONS,
                       UNDEFINED, WINDOWS)
from .outcome import mask

MAX_DEPTH = 5
_NUMBER = re.compile(r"(?<![\w\-+.])-?\d+(?!\d)")
_QUOTED = re.compile(r'"([^"]*)"|“([^”]*)”')


def _num(v):
    return type(v) is int


def _norm(s):
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


# ---------------- check 1: structure ----------------

def _structure(node, path, depth, fatal, problems):
    if not isinstance(node, dict):
        fatal.append(f"{path}: a condition must be an object, got {type(node).__name__}")
        return
    groups = [k for k in ("all", "any", "not") if k in node]
    if groups:
        if len(groups) > 1 or "fact" in node:
            fatal.append(f"{path}: a node is exactly one of all, any, not or a leaf")
            return
        g = groups[0]
        if depth + 1 > MAX_DEPTH:
            problems.append(f"{path}: nested deeper than {MAX_DEPTH} levels")
        if g == "not":
            _structure(node["not"], f"{path}.not", depth + 1, fatal, problems)
        elif not isinstance(node[g], list):
            fatal.append(f"{path}.{g} must be a list")
        else:
            for i, child in enumerate(node[g]):
                _structure(child, f"{path}.{g}[{i}]", depth + 1, fatal, problems)
        return
    fact, op, value = node.get("fact"), node.get("op"), node.get("value")
    if type(fact) is not str or not fact:
        fatal.append(f"{path}: a leaf needs a fact string")
    if op not in OPERATORS:
        fatal.append(f"{path}: unknown operator {op!r}")
        return
    if op != "is_missing" and "value" not in node:
        fatal.append(f"{path}: operator {op} needs a value")
    elif op in ("in", "not_in") and not isinstance(value, list):
        fatal.append(f"{path}: operator {op} needs a list value")
    elif op == "contains_any" and not (isinstance(value, list) and all(type(v) is str for v in value)):
        fatal.append(f"{path}: contains_any needs a list of strings")
    elif op in ("gt", "gte", "lt", "lte") and not _num(value):
        fatal.append(f"{path}: operator {op} needs a whole number, got {value!r}")
    elif op in ("eq", "neq") and isinstance(value, (list, dict)):
        fatal.append(f"{path}: operator {op} needs a single value, not {type(value).__name__}")


def _outcome(body, fatal):
    then = body.get("then")
    if not isinstance(then, dict):
        fatal.append("then must be an object")
        return
    if then.get("decision") not in DECISIONS:
        fatal.append(f"then.decision must be one of {DECISIONS}")
    if then.get("reason") not in REASONS:
        fatal.append(f"then.reason must be one of {REASONS}")
    if type(then.get("freeze", False)) is not bool:
        fatal.append("then.freeze must be true or false")
    if type(body.get("stop")) is not bool:
        fatal.append("stop must be true or false")


def leaves(node):
    if not isinstance(node, dict):
        return []
    if "all" in node or "any" in node:
        children = node.get("all", node.get("any"))
        return [x for c in (children if isinstance(children, list) else []) for x in leaves(c)]
    if "not" in node:
        return leaves(node["not"])
    return [node]


def count_not(node):
    if not isinstance(node, dict):
        return 0
    if "not" in node:
        return 1 + count_not(node["not"])
    children = node.get("all", node.get("any"))
    return sum(count_not(c) for c in children) if isinstance(children, list) else 0


# ---------------- check 7: boundaries ----------------

_PHRASES = [
    (r"(-?\d+)\s*(?:taka\s+|minutes\s+|days\s+|times\s+)?or more\b", "gte"),
    (r"\bat least\s+(?:the number\s+)?(-?\d+)", "gte"),
    (r"(-?\d+)\s*(?:taka\s+|minutes\s+|days\s+|times\s+)?or less\b", "lte"),
    (r"\bno more than\s+(?:the number\s+)?(-?\d+)", "lte"),
    (r"(?<!no )\bmore than\s+(?:the number\s+)?(-?\d+)", "gt"),
    (r"\bno (?:less|fewer) than\s+(?:the number\s+)?(-?\d+)", "gte"),
    (r"(?<!no )\b(?:less|fewer) than\s+(?:the number\s+)?(-?\d+)", "lt"),
]


def _boundary(leaf, quote):
    q = _norm(mask(quote))
    op, value, fact = leaf.get("op"), leaf.get("value"), leaf.get("fact")
    if type(value) is str and value in ENUM_VALUES:
        return None                                        # "aged 60 or more" is the age band "60+"
    if "missing or null" in q and op != "is_missing" and not _NUMBER.search(q):
        return f"quote {quote!r} says 'missing or null', which is is_missing, but op is {op}"
    found = set()
    for pattern, implied in _PHRASES:
        for m in re.finditer(pattern, q):
            n = int(m.group(1))
            if FILTER_CONSTANTS.get(fact) == n:
                continue                                   # the feature's own filter wording
            if _num(value) and n != value:
                continue                                   # belongs to another leaf in a wide quote
            found.add(implied)
    if found and op not in found:
        return f"quote {quote!r} implies {'/'.join(sorted(found))} but op is {op}"
    return None


# ---------------- all checks ----------------

def verify(text, body):
    fatal, problems = [], []
    if not isinstance(body, dict) or "when" not in body:
        return ["the answer needs when, then and stop"], []
    _structure(body["when"], "when", 0, fatal, problems)
    _outcome(body, fatal)
    if fatal:
        return fatal, problems

    norm_text = _norm(text)
    masked = mask(text)
    all_leaves = leaves(body["when"])

    used_numbers, used_strings, undefined_quotes = set(), set(), []
    for leaf in all_leaves:
        fact, op, value, quote = leaf["fact"], leaf["op"], leaf.get("value"), leaf.get("quote")
        # check 2: keywords
        if fact != UNDEFINED and fact not in KEYWORDS:
            problems.append(f"fact {fact!r} is not in the keyword table; if the text names something the "
                            f"table does not define, use the fact \"undefined\"")
        # check 3: quotes
        if type(quote) is not str or not quote.strip():
            problems.append(f"leaf {fact} {op} {value!r} has no quote")
            quote = ""
        elif _norm(quote) not in norm_text:
            problems.append(f"quote {quote!r} of leaf {fact} does not occur in the text")
        if fact == UNDEFINED:
            undefined_quotes.append(quote)
        # check 4: windows
        window = WINDOWS.get(fact)
        if window is not None and quote and str(window) not in _NUMBER.findall(mask(quote)):
            problems.append(f"fact {fact} has a {window}-minute window, but its quote {quote!r} does not say "
                            f"{window}; if no keyword has the window the text says, use \"undefined\"")
        # check 7: boundaries
        if quote:
            issue = _boundary(leaf, quote)
            if issue:
                problems.append(issue)
        # collect values for checks 5 and 6
        values = value if isinstance(value, list) else [value]
        for v in values:
            if _num(v):
                used_numbers.add(v)
            elif type(v) is str:
                used_strings.add(v)
                if v in ENUM_VALUES:
                    used_numbers.update(int(n) for n in re.findall(r"\d+", v))
        if window is not None:
            used_numbers.add(window)
        if fact in FILTER_CONSTANTS:
            used_numbers.add(FILTER_CONSTANTS[fact])

    # check 5: numbers accounted for
    text_numbers = {int(n) for n in _NUMBER.findall(masked)}
    undefined_numbers = {int(n) for q in undefined_quotes for n in _NUMBER.findall(mask(q))}
    for n in sorted(text_numbers - used_numbers - undefined_numbers):
        problems.append(f"the number {n} in the text is not used by any leaf")
    for n in sorted(used_numbers - text_numbers):
        if any(_num(leaf.get("value")) and leaf["value"] == n or
               isinstance(leaf.get("value"), list) and n in leaf["value"] for leaf in all_leaves):
            problems.append(f"the value {n} is not said in the text")

    # check 6: strings accounted for
    quoted = {a if a is not None else b for a, b in _QUOTED.findall(text)}
    in_undefined = " ".join(undefined_quotes)
    for s in sorted(quoted - used_strings):
        if f'"{s}"' not in in_undefined and f"“{s}”" not in in_undefined:
            problems.append(f'the quoted string "{s}" is not used as a value (copy it exactly)')
    for s in sorted(used_strings - quoted - ENUM_VALUES):
        problems.append(f'the string value "{s}" does not appear in double quotes in the text')

    # check 8: negation
    said = len(re.findall(r"\bnot the case\b", _norm(masked)))
    built = count_not(body["when"])
    if said != built:
        problems.append(f"the text says 'not the case' {said} time(s) but the condition has {built} not node(s)")
    return fatal, problems


def strip_quotes(node):
    """A copy of the condition without the quote fields."""
    if isinstance(node, dict):
        return {k: strip_quotes(v) for k, v in node.items() if k != "quote"}
    if isinstance(node, list):
        return [strip_quotes(x) for x in node]
    return node
