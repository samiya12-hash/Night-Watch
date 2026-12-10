"""Offline phrase-grammar compiler (section 9.5, item 3): no LLM, no network.

parse(text) returns {"when", "then", "stop"} (leaves carry "quote") or None. It abstains
(None) unless it understood every part of the text, so a None is "I don't know", never a
guess. The caller still runs the verifier and accepts the result only with zero problems.

Pipeline: protect quoted strings, parentheses, lists of event types and the boundary words
("or more", "or less", "missing or null") as tokens; remove the outcome words, which RL 1.7
fixes; split the condition by its grouping words; read each leaf as subject + comparator +
value; link the subject to exactly one keyword, or to "undefined" only when a feature
matches on every point except a window the table does not have.
"""
import re

from ..features import FEATURES
from .outcome import parse_outcome


class Abstain(Exception):
    pass


# ---------------- tokens ----------------

class Tokens:
    def __init__(self):
        self.items = []                         # (token, original text, payload)

    def add(self, kind, original, payload=None):
        token = f"⟦{kind}{len(self.items)}⟧"
        self.items.append((token, original, payload))
        return token

    def payload(self, token):
        for t, _, p in self.items:
            if t == token:
                return p
        raise Abstain(f"unknown token {token}")

    def restore(self, s):
        for _ in range(3):                      # tokens can nest (a list of quoted strings)
            for t, original, _ in self.items:
                s = s.replace(t, original)
        return s


_TYPE_WORDS = [
    (r"outgoing payments?", ("TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY")),
    (r"(?:mfs )?cash-?outs?", ("MFS_CASHOUT",)),
    (r"card payments?", ("CARD_TXN",)),
    (r"bill payments?", ("BILL_PAY",)),
    (r"transfers?", ("TRANSFER",)),
    (r"log-?ins?", ("LOGIN",)),
]
_TYPE_ALT = "|".join(w for w, _ in _TYPE_WORDS[1:])
_TYPE_LIST = re.compile(rf"\b(?:an? )?(?:{_TYPE_ALT})(?:(?:,\s*(?:an? )?|\s+or\s+(?:an? )?|,\s*or\s+(?:an? )?)(?:{_TYPE_ALT}))+\b",
                        re.I)


def _types_of(s):
    found = []
    for pattern, types in _TYPE_WORDS[1:]:
        if re.search(rf"\b{pattern}\b", s, re.I):
            found.extend(types)
    return tuple(found)


_VERBS = [
    (r"logged in", ("LOGIN",)),
    (r"(?:sent|made) transfers?", ("TRANSFER",)),
    (r"(?:made|took) (?:mfs )?cash-?outs?|(?:taken|took|takes|take) cash out", ("MFS_CASHOUT",)),
    (r"(?:made|used) card payments?", ("CARD_TXN",)),
    (r"(?:made|paid) bill payments?|paid\s+(?:(?:at least|at most|more than|fewer than|less than|\d+|or|more|fewer|⟦cmp⟧)\s+)*bills?", ("BILL_PAY",)),
]
_VERB_ALT = "|".join(v for v, _ in _VERBS)
_VERB_LIST = re.compile(rf"\b(?:{_VERB_ALT})(?:(?:,\s*|\s+or\s+|,\s*or\s+)(?:{_VERB_ALT}))+\b", re.I)


def _verb_types(s):
    return tuple(t for v, ts in _VERBS if re.search(rf"\b{v}\b", s, re.I) for t in ts)


def tokenize(text):
    tk = Tokens()
    s = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r'"([^"]*)"', lambda m: tk.add("Q", m.group(0), m.group(1)), s)
    s = re.sub(r"\(([^()]*)\)", lambda m: tk.add("P", m.group(0), _types_of(m.group(1))), s)
    s = _TYPE_LIST.sub(lambda m: tk.add("T", m.group(0), _types_of(m.group(0))), s)
    s = re.sub(r"\b((?:one|none) of(?: these)?:?\s*)(-?\d+(?:\s*,\s*(?:or |and )?-?\d+|\s+(?:or|and)\s+-?\d+)+)\b",
               lambda m: m.group(1) + tk.add("L", m.group(2), [int(n) for n in re.findall(r"-?\d+", m.group(2))]),
               s, flags=re.I)
    s = _VERB_LIST.sub(lambda m: tk.add("T", m.group(0), _verb_types(m.group(0))), s)
    s = re.sub(r"\bmissing or null\b", lambda m: tk.add("MN", m.group(0)), s, flags=re.I)
    s = re.sub(r"\bor more\b", lambda m: tk.add("OM", m.group(0)), s, flags=re.I)
    s = re.sub(r"\bor less\b", lambda m: tk.add("OL", m.group(0)), s, flags=re.I)
    q = r"⟦Q\d+⟧"
    s = re.sub(rf"{q}(?:(?:\s*,\s*(?:and |or )?|\s+(?:and|or)\s+){q})+",
               lambda m: tk.add("L", m.group(0), [tk.payload(t) for t in re.findall(q, m.group(0))]), s)
    return s, tk


# ---------------- outcome removal ----------------

_PIECE = (r"(?:(?:approve|hold|decline)\s+it(?:\s+for\s+(?:the\s+)?analysts)?"
          r"|as\s+(?:an?\s+)?(?:account takeover|mule activity|social engineering scam|card testing|dormant reactivation)"
          r"|with\s+no\s+fraud\s+reason"
          r"|freeze\s+the\s+account"
          r"|(?:don't|do not)\s+check\s+any\s+further\s+rules"
          r"|keep\s+checking\s+the\s+rest)")
_RUN = re.compile(rf"{_PIECE}(?:\s*(?:,\s*)?(?:and\s+|then\s+)?{_PIECE})*", re.I)
_FILLER = re.compile(r"\b(?:once|when|if)\s+(?:that|it|this)\s+matches\s*,?\s*|\s+after that(?=\s*[.;]|\s*$)", re.I)


def split_outcome(s):
    if not _RUN.search(s):
        raise Abstain("no outcome words")
    s = _FILLER.sub(" ", s)
    s = _RUN.sub(" ⟦OUT⟧ ", s)
    if re.search(r"\b(?:approve|hold|decline|freeze)\b", s, re.I):
        raise Abstain("outcome word left in the condition")
    s = re.sub(r"⟦OUT⟧", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(4):
        s = re.sub(r"^(?:[,.;:]\s*|(?:and|then|if|when|whenever)\b\s*)", "", s, flags=re.I).strip()
        s = re.sub(r"(?:\s*[,.;:]|\s+(?:and|then))$", "", s, flags=re.I).strip()
    if not s:
        raise Abstain("empty condition")
    return s


# ---------------- grouping ----------------

_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_ALL_COLON = re.compile(r"^(?:all of (?:these|the following)(?: (?:are|is) (?:true|met)| hold| apply)?"
                        r"|(?:these |the following )?(two|three|four|five|six) things(?: [a-z ]+?)?)\s*:\s*(.+)$", re.I)
_ANY_COLON = re.compile(r"^any (?:one )?of (?:these|the following)(?: (?:is|are) (?:true|met)| holds| applies)?\s*:\s*(.+)$",
                        re.I)
_LEAD = re.compile(r"^(?:(?:and|also|then)\s+|on top of (?:both|all|each) of (?:those|these|that)\s*,?\s*"
                   r"|on top of that\s*,?\s*|as well as\s+)+", re.I)


def _strip_lead(p):
    return _LEAD.sub("", p.strip()).strip()


def _top_split(s, word):
    return [p.strip() for p in re.split(rf"\s+{word}\s+", s)]


_CONTINUATION = re.compile(r"^(?:(?:not )?counting this|including this|excluding this|this (?:one|transfer|payment|"
                          r"event|cash-out) (?:included|excluded|too)|with this (?:one|transfer|payment|event|cash-out) "
                          r"(?:included|counted)|is\b|equals\b|which is\b|does not\b|ignoring case|"
                          r"adds? up to\b|amounts? to\b|comes? to\b)", re.I)


def split_items(s, allow_or=False):
    """Comma / semicolon separated items, merging 'either A, or B' and 'both A, and B'.
    allow_or: inside 'any one of these:', where 'or' before the last item is the list's own."""
    raw = [p.strip() for p in re.split(r"\s*[,;]\s*", s) if p.strip()]
    out = []
    for p in raw:
        low = p.lower()
        prev = re.sub(r"^it is not the case that\s+", "", out[-1].lower()) if out else ""
        if out and _CONTINUATION.match(low):
            out[-1] += ", " + p                 # a clause of the same leaf, not a new item
        elif out and low.startswith("or ") and prev.startswith("either ") and " or " not in prev:
            out[-1] += " " + p
        elif out and low.startswith("and ") and prev.startswith("both ") and " and " not in prev:
            out[-1] += " " + p
        elif low.startswith("or ") and allow_or:
            out.append(_strip_lead(p[3:]))
        elif low.startswith("or "):
            raise Abstain("bare 'or' between items")
        else:
            out.append(_strip_lead(p))
    return [p for p in out if p]


def parse_condition(s, ctx, depth=0):
    if depth > 5:
        raise Abstain("too deep")
    s = _strip_lead(s.strip().rstrip(".,;"))
    low = s.lower()
    if re.fullmatch(r"all of an empty list of conditions (?:are|is) met,? which is always true", low):
        return {"all": []}
    if re.fullmatch(r"any (?:one )?of an empty list of conditions (?:are|is) met,? which is never true", low):
        return {"any": []}
    m = _ALL_COLON.match(s)
    if m:
        items = split_items(m.group(2))
        if m.group(1) and _NUMBER_WORDS[m.group(1).lower()] != len(items):
            raise Abstain("item count differs from the number said")
        return {"all": [parse_condition(i, ctx, depth + 1) for i in items]}
    m = _ANY_COLON.match(s)
    if m:
        items = split_items(m.group(1), allow_or=True)
        return {"any": [parse_condition(i, ctx, depth + 1) for i in items]}
    m = re.match(r"^it is not the case that\s+((?:all|any) (?:one )?of (?:these|the following).*)$", s, re.I)
    if m:                                       # a not over a colon group: the group owns the commas
        return {"not": parse_condition(m.group(1), ctx, depth + 1)}
    items = split_items(s)
    if len(items) > 1:                          # commas first: a not / both / either covers one item only
        return {"all": [parse_condition(i, ctx, depth + 1) for i in items]}
    m = re.match(r"^it is not the case that\s+(.+)$", s, re.I)
    if m:
        inner = m.group(1)
        if not re.match(r"^(?:both|either|all of|any (?:one )?of)\b", inner, re.I) and re.search(r"\s(?:and|or)\s", inner):
            raise Abstain("scope of 'not' is unclear")
        return {"not": parse_condition(inner, ctx, depth + 1)}
    m = re.match(r"^both\s+(.+)$", s, re.I)
    if m:
        parts = _top_split(m.group(1), "and")
        if len(parts) != 2:
            raise Abstain("'both' needs exactly two parts")
        if any(re.search(r"\s+or\s+", p, re.I) and not re.match(r"^either\b", p, re.I) for p in parts):
            raise Abstain("'or' inside a both without 'either'")
        return {"all": [parse_condition(p, ctx, depth + 1) for p in parts]}
    m = re.match(r"^either\s+(.+)$", s, re.I)
    if m:
        parts = _top_split(m.group(1), "or")
        if len(parts) != 2:
            raise Abstain("'either' needs exactly two parts")
        if any(re.search(r"\s+and\s+", p, re.I) and not re.match(r"^both\b", p, re.I) for p in parts):
            raise Abstain("'and' inside an either without 'both'")
        return {"any": [parse_condition(p, ctx, depth + 1) for p in parts]}
    if ":" in re.sub(r"\b(?:of these|of the following|ignoring case)\s*:", " ", s, flags=re.I):
        raise Abstain("a colon outside a known group")
    parts = _top_split(s, "and")
    if len(parts) > 1:
        for p in parts:
            if re.search(r"\s+or\s+", p, re.I) and not re.match(r"^(?:it is not the case that\s+)?either\b", p, re.I):
                raise Abstain("bare 'or' next to 'and'")
        return {"all": [parse_condition(p, ctx, depth + 1) for p in parts]}
    if re.search(r"\s+or\s+", s, re.I):
        raise Abstain("bare 'or'")
    return leaf(s, ctx)


# ---------------- leaves ----------------

_WINDOW = re.compile(r"\b(?:in|during) the (?:last |past )?(\d+) minutes(?: (?:before|leading up to|prior to) "
                     r"(?:this|the current|it)(?: one| event| transfer| payment| transaction| cash-out)?)?", re.I)
_INC_TRUE = re.compile(r"(?<!not )\b(?:counting|including) this (?:one|transfer|payment|event|cash-out)(?: too| as well)?"
                       r"|\b(?:this|the current) (?:one|transfer|payment|event|cash-out) (?:included|too|counts too|also counts)"
                       r"|\bwith (?:this|the current) (?:one|transfer|payment|event|cash-out) (?:included|counted)",
                       re.I)
_INC_FALSE = re.compile(r"\bnot counting this (?:one|transfer|payment|event|cash-out)|\bexcluding this (?:one|transfer|"
                        r"payment|event|cash-out)|\b(?:this|the current) (?:one|transfer|payment|event|cash-out) "
                        r"(?:excluded|not counted|does not count)", re.I)

_NUM = r"(-?\d+)"
_NUMERIC = [
    (re.compile(rf"\bat least (?:the number )?{_NUM}", re.I), "gte"),
    (re.compile(rf"\bno more than (?:the number )?{_NUM}", re.I), "lte"),
    (re.compile(rf"(?<!no )\bmore than (?:the number )?{_NUM}", re.I), "gt"),
    (re.compile(rf"\bno (?:less|fewer) than (?:the number )?{_NUM}", re.I), "gte"),
    (re.compile(rf"(?<!no )\b(?:less|fewer) than (?:the number )?{_NUM}", re.I), "lt"),
    (re.compile(rf"{_NUM}((?:\s+[A-Za-z'-]+){{0,3}}?)\s+⟦OM\d+⟧", re.I), "gte"),
    (re.compile(rf"{_NUM}((?:\s+[A-Za-z'-]+){{0,3}}?)\s+⟦OL\d+⟧", re.I), "lte"),
]
_VALUE = r"(the number -?\d+|the string ⟦Q\d+⟧|⟦Q\d+⟧|true|false|null|-?\d+)"


def _value(tk, v):
    v = v.strip()
    m = re.fullmatch(r"the number (-?\d+)", v)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"(?:the string )?(⟦Q\d+⟧)", v)
    if m:
        return tk.payload(m.group(1))
    if v in ("true", "false"):
        return v == "true"
    if v == "null":
        return None
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    raise Abstain(f"unknown value {v!r}")


def _list(tk, token):
    p = tk.payload(token)
    return list(p) if isinstance(p, list) else [p]


def comparator(s, tk):
    """Returns (op, value, rest_without_comparator, filter_numbers)."""
    low = s
    m = re.search(r"\bis ⟦MN\d+⟧", low)
    if m:
        return "is_missing", None, low[:m.start()] + low[m.end():], []
    m = re.search(r"\b(?:is )?(one|none) of an empty list of values,? which is (?:never|always) true", low, re.I)
    if m:
        return ("in" if m.group(1).lower() == "one" else "not_in"), [], low[:m.start()] + low[m.end():], []
    m = re.search(r"\bcontains any of these,? ignoring case:?\s*(⟦[LQ]\d+⟧)", low, re.I)
    if m:
        return "contains_any", _list(tk, m.group(1)), low[:m.start()] + low[m.end():], []
    m = re.search(r"\bis (one|none) of(?: these)?:?\s*(⟦[LQ]\d+⟧)", low, re.I)
    if m:
        return ("in" if m.group(1).lower() == "one" else "not_in"), _list(tk, m.group(2)), low[:m.start()] + low[m.end():], []
    m = re.search(rf"\b(?:is not equal to|is something other than|does not equal)\s+{_VALUE}", low, re.I)
    if m:
        return "neq", _value(tk, m.group(1)), low[:m.start()] + low[m.end():], []
    if re.search(r"\bnot\b|n't\b|\bnever\b(?! paid)", low, re.I):
        raise Abstain("negation inside a leaf")
    found = []
    for pattern, op in _NUMERIC:
        for m in pattern.finditer(low):
            units = m.group(2) if m.lastindex and m.lastindex >= 2 else ""
            found.append((m.start(), m.end(), op, int(m.group(1)), units or ""))
    found.sort()
    for a, b in zip(found, found[1:]):
        if b[0] < a[1]:
            raise Abstain("overlapping comparators")
    filters = []
    if len(found) == 2:
        consts = {10000, 100}
        flt = [f for f in found if f[3] in consts]
        if len(flt) == 1:
            filters = [(flt[0][2], flt[0][3])]
            found = [f for f in found if f is not flt[0]]
    if len(found) > 1:
        raise Abstain("several comparators in one leaf")
    if found:
        a, b, op, n, units = found[0]
        rest = low[:a] + " ⟦CMP⟧" + units + " " + low[b:]
        return op, n, rest, filters
    m = re.search(rf"\b(?:equals|is equal to|is exactly|is)\s+{_VALUE}\s*$", low, re.I)
    if m:
        return "eq", _value(tk, m.group(1)), low[:m.start()], []
    return None, None, low, []


_SEGMENTS = {"student": "STUDENT", "salaried": "SALARIED", "business": "BUSINESS", "elderly": "ELDERLY",
             "expat family": "EXPAT_FAMILY", "general": "GENERAL"}
_ENUM_LEAVES = [
    (r"(?:the )?customer is aged 60 or more", lambda m: ("event.customer.age_band", "60+")),
    (r"(?:the )?customer is aged (18-25|26-35|36-45|46-59)", lambda m: ("event.customer.age_band", m.group(1))),
    (r"(?:the )?customer(?:'s)? age band is (18-25|26-35|36-45|46-59|60\+)",
     lambda m: ("event.customer.age_band", m.group(1))),
    (r"(?:the )?customer is (?:an? )?(student|salaried|business|elderly|expat family|general)(?: customer)?",
     lambda m: ("event.customer.segment", _SEGMENTS[m.group(1)])),
    (r"(?:the )?customer(?:'s)? segment is (student|salaried|business|elderly|expat family|general)",
     lambda m: ("event.customer.segment", _SEGMENTS[m.group(1)])),
    (r"(?:it(?:'s| is)|the (?:transfer|payment) is|it was) sent (?:by|over|via|on) (npsb|beftn|rtgs|internal)",
     lambda m: ("event.rail", m.group(1).upper())),
    (r"the (?:transfer )?rail is (npsb|beftn|rtgs|internal)", lambda m: ("event.rail", m.group(1).upper())),
    (r"the card (?:was )?used online", lambda m: ("event.entry_mode", "ONLINE")),
    (r"the card (?:was )?used at a point of sale", lambda m: ("event.entry_mode", "POS")),
]


def enum_leaf(quote):
    low = re.sub(r"\s+", " ", quote.strip().lower())
    for pattern, build in _ENUM_LEAVES:
        m = re.fullmatch(pattern, low)
        if m:
            fact, value = build(m)
            return {"fact": fact, "op": "eq", "value": value, "quote": quote.strip()}
    return None


def leaf(phrase, ctx):
    tk, text = ctx
    s = phrase.strip()
    quote = tk.restore(s)
    plain = enum_leaf(quote)
    if plain:
        return plain
    window = None
    m = _WINDOW.search(s)
    if m:
        window = int(m.group(1))
        s = s[:m.start()] + " " + s[m.end():]
    inc = None
    if _INC_FALSE.search(s):
        inc, s = False, _INC_FALSE.sub(" ", s)
    elif _INC_TRUE.search(s):
        inc, s = True, _INC_TRUE.sub(" ", s)
    op, value, subject, filters = comparator(s, tk)
    fact = resolve(subject, tk, window, inc, op, value, filters)
    if op is None:
        if fact in _IMPLICIT_TRUE:
            op, value = "eq", True
        else:
            raise Abstain(f"no comparator in {phrase!r}")
    check_types(fact, op, value, quote)
    return {"fact": fact, "op": op, "value": value, "quote": quote}


_BOOL_FACTS = {"counterparty.is_new", "txn.geo_is_home", "counterparty.confirmed_fraud", "event.success"}
_STRING_FACTS = {"event.memo", "event.merchant.country", "event.merchant.category", "event.biller_category",
                 "event.customer.segment", "event.customer.age_band", "event.rail", "event.entry_mode",
                 "event.counterparty.name", "event.counterparty.bank", "event.counterparty.first_seen",
                 "event.source_country", "f.last_memo", "f.last_out_memo", "f.last_reset_method", "f.new_device"}


def _kind(fact):
    if fact in _BOOL_FACTS:
        return bool
    if fact in _STRING_FACTS:
        return str
    return int                                   # counts, sums, maxima, minutes, amounts, days, hour, balance


def check_types(fact, op, value, quote):
    """A leaf must read its fact with a fitting operator. A value of another type is kept only
    when the text names its type ("the number 1", "the string "7000""), as RL 1.7 requires."""
    if fact == "undefined" or op == "is_missing":
        return
    kind = _kind(fact)
    if op in ("gt", "gte", "lt", "lte") and kind is not int:
        raise Abstain(f"numeric comparison on {fact}")
    if op == "contains_any" and kind is not str:
        raise Abstain(f"contains_any on {fact}")
    values = value if isinstance(value, list) else [value]
    for v in values:
        actual = bool if type(v) is bool else int if type(v) is int else str if type(v) is str else None
        if op in ("gt", "gte", "lt", "lte") or actual is kind:
            continue
        low = quote.lower()
        if actual is int and "the number" in low or actual is str and "the string" in low:
            continue
        raise Abstain(f"{fact} compared with an unnamed {actual.__name__ if actual else 'null'}")


_IMPLICIT_TRUE = {"counterparty.is_new", "txn.geo_is_home", "counterparty.confirmed_fraud"}


def _has(s, pattern):
    return re.search(pattern, s, re.I) is not None


def resolve(s, tk, window, inc, op, value, filters):
    """Links a leaf subject to one keyword. Raises Abstain when unsure."""
    low = tk.restore(re.sub(r"⟦[PT]\d+⟧", " ", s)).lower()     # lists of event types are read from tokens
    tokens_types = []
    for t, _, p in tk.items:
        if t in s and t[1] in "TP" and p:
            tokens_types.extend(p)
    history = (window is not None or inc is not None
               or _has(low, r"\b(?:number of|different|sum|total|largest|biggest|highest|minutes ago|minutes since|"
                            r"latest|previous|most recent|earlier|made|sent|used for|failed|times|sim|swap|"
                            r"password|device change|changed|was reset)\b")
               or _has(low, r"\blast (?:earlier )?(?:transfer|cash-out|mfs|outgoing|password|device|log|card|bill)"))
    # built-in facts first: their wording is specific
    if (_has(low, r"never paid|\b(?:payee|recipient|beneficiary|counterparty) is new\b")
            and not _has(low, r"\b(?:sum|total|days|date)\b")):
        return _only(window, inc, "counterparty.is_new")
    if _has(low, r"first paid") and _has(low, r"\bdays?\b"):
        return _only(window, inc, "counterparty.first_seen_days")
    if _has(low, r"first paid") and _has(low, r"\bdate\b"):
        return _only(window, inc, "event.counterparty.first_seen")
    if _has(low, r"\bhome (?:city|district|town)\b") and _has(low, r"\b(?:where|made|place|happened)\b"):
        return _only(window, inc, "txn.geo_is_home")
    if _has(low, r"\bconfirmed\b") and _has(low, r"\bfraud"):
        return _only(window, inc, "counterparty.confirmed_fraud")
    if _has(low, r"\bbeneficiar") and _has(low, r"\bminutes?\b"):
        return _only(window, inc, "counterparty.mins_since_beneficiary_add")
    if _has(low, r"\bbalance\b"):
        return _only(window, inc, "account.balance")
    if _has(low, r"\bper ?cent\b|%"):
        return _only(window, inc, "txn.amount_pct_of_monthly_avg")
    if _has(low, r"\bhour\b"):
        return _only(window, inc, "txn.hour")
    if history:
        return feature(low, tokens_types, window, inc, op, value, filters)
    return event_field(low, window, inc)


def _only(window, inc, fact):
    if window is not None or inc is not None:
        raise Abstain(f"{fact} has no window")
    return fact


_EVENT_FIELDS = [
    (r"\bthe (?:payment |transfer |transaction )?amount\b|\bamount of (?:this|the) ", "event.amount"),
    (r"\bmerchant'?s? country\b|\bcountry of the merchant\b", "event.merchant.country"),
    (r"\bmerchant(?:'s)? category\b|\bmerchant sells\b|\bcategory of the merchant\b", "event.merchant.category"),
    (r"\bbill(?:er)? category\b|\bkind of bill\b|\bcategory of the bill\b", "event.biller_category"),
    (r"\bmemo\b", "event.memo"),
    (r"\bsegment\b", "event.customer.segment"),
    (r"\bage band\b", "event.customer.age_band"),
    (r"\blast active\b", "event.customer.last_active_days"),
    (r"\baccount was opened\b|\baccount age\b|\bdays since the (?:customer's )?account was opened\b",
     "event.customer.account_age_days"),
    (r"\baverage monthly\b", "event.customer.avg_monthly_out"),
    (r"\bentry mode\b", "event.entry_mode"),
    (r"\brail\b", "event.rail"),
    (r"\bpayee'?s? name\b|\bname of the payee\b", "event.counterparty.name"),
    (r"\bpayee'?s? bank\b|\bbank of the payee\b", "event.counterparty.bank"),
    (r"\bsource country\b|\bcountry the remittance came from\b", "event.source_country"),
]


def event_field(low, window, inc):
    if window is not None or inc is not None:
        raise Abstain("a window on an event field")
    hits = {fact for pattern, fact in _EVENT_FIELDS if re.search(pattern, low)}
    if len(hits) != 1:
        raise Abstain(f"event field unclear: {sorted(hits)}")
    return hits.pop()


def feature(low, tokens_types, window, inc, op, value, filters):
    types = set(tokens_types)
    for pattern, ts in _TYPE_WORDS:
        if re.search(rf"\b{pattern}\b", low):
            types.update(ts)
    types.update(_verb_types(low))
    if _has(low, r"\bfail(?:ed)? to log in\b|\blog(?:ged)? in\b|\blogins?\b"):
        types.add("LOGIN")
    if _has(low, r"\bsim\b"):
        types.add("SIM_SWAP")
    if _has(low, r"\bdevice change|\bchanged? (?:their |the )?device|\bmoved .* new device|"
                 r"\bdevice (?:was|were|has been) changed"):
        types.add("DEVICE_CHANGE")
    if _has(low, r"\bpassword reset|\breset (?:their |the )?password|\bpassword (?:was|has been) reset"):
        types.add("PASSWORD_RESET")
    if not types:
        raise Abstain("no event types")

    if _has(low, r"\bdifferent\b"):
        agg = "distinct"
    elif _has(low, r"\b(?:sum|total|adds? up|added up|altogether)\b"):
        agg = "sum"
    elif _has(low, r"\b(?:largest|biggest|highest|maximum)\b"):
        agg = "max"
    elif _has(low, r"\bminutes? (?:ago|since|have passed|passed)\b|\bminutes? .*\bsince\b|⟦cmp⟧ minutes ago"):
        agg = "mins_since"
    elif _has(low, r"\b(?:memo|method|new device)\b") and _has(low, r"\b(?:latest|last|previous|most recent)\b"):
        agg = "last"
    else:
        agg = "count"

    field = None
    if agg == "distinct":
        for pattern, f in ((r"different (?:mfs )?agents?", "agent_id"), (r"different (?:sending |paying )?accounts|different "
                           r"(?:senders|payers)", "account_id"), (r"different (?:customers|people|users)", "customer.id"),
                           (r"different devices", "device_id")):
            if re.search(pattern, low):
                field = f
        if field is None:
            raise Abstain("distinct of what")
    elif agg in ("sum", "max"):
        field = "amount"
    elif agg == "last":
        field = "memo" if "memo" in low else "method" if "method" in low else "new_device_id"

    where = None
    if "LOGIN" in types and _has(low, r"\bfail|unsuccessful"):
        where = ("success", "eq", False)
    elif "LOGIN" in types and _has(low, r"\bsuccessful|successfully"):
        where = ("success", "eq", True)
    elif agg == "sum" and _has(low, r"never paid"):
        where = ("counterparty.first_seen", "null", None)
    for f_op, n in filters:
        where = ("amount", f_op, n)

    if _has(low, r"\bcard\b") and "CARD_TXN" in types:
        key = "card_id"
    elif _has(low, r"\bdevice\b") and "DEVICE_CHANGE" not in types:
        key = "device_id"
    elif agg == "distinct" and field == "account_id" and _has(low, r"\bpayee"):
        key = "counterparty.account_id"
    elif _has(low, r"\baccount\b") and not _has(low, r"\bcustomer\b"):
        key = "account_id"
    elif _has(low, r"\bcustomer\b|\bthey\b|\btheir\b") and not _has(low, r"\baccount\b"):
        key = "customer.id"
    else:
        key = None

    def fits(f, check_window=True):
        return (f.agg == agg and set(f.types) == types and (key is None or f.key == key) and f.where == where
                and f.field == field and (not check_window or f.window == window))

    candidates = [n for n, f in FEATURES.items() if fits(f)]
    if inc is not None:
        candidates = [n for n in candidates if FEATURES[n].inc == inc]
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        raise Abstain(f"several features fit: {candidates}")
    near = [n for n, f in FEATURES.items() if fits(f, check_window=False) and (inc is None or f.inc == inc)]
    if window is not None and near and all(FEATURES[n].window is not None for n in near) and key is not None:
        return "undefined"                     # every point fits except a window the table lacks
    raise Abstain(f"no feature fits agg={agg} types={sorted(types)} key={key} window={window} inc={inc}")


# ---------------- entry point ----------------

def parse(text):
    """Returns {"when", "then", "stop"} with quotes on the leaves, or None (abstain)."""
    try:
        outcome = parse_outcome(text)
        if None in (outcome["decision"], outcome["reason"], outcome["stop"]):
            raise Abstain("outcome not fully said")
        s, tk = tokenize(text)
        cond = split_outcome(s)
        when = parse_condition(cond, (tk, text))
    except Abstain:
        return None
    then = {"decision": outcome["decision"], "reason": outcome["reason"], "freeze": outcome["freeze"]}
    return {"when": when, "then": then, "stop": outcome["stop"]}


def explain(text):
    """Like parse, but returns the reason when it abstains. For tools and tests."""
    try:
        outcome = parse_outcome(text)
        if None in (outcome["decision"], outcome["reason"], outcome["stop"]):
            raise Abstain("outcome not fully said")
        s, tk = tokenize(text)
        when = parse_condition(split_outcome(s), (tk, text))
        return {"when": when, "then": {k: outcome[k] for k in ("decision", "reason", "freeze")},
                "stop": outcome["stop"]}, None
    except Abstain as e:
        return None, str(e)
