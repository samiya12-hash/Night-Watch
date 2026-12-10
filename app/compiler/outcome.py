"""Deterministic outcome parser (section 9.2).

The outcome vocabulary is fixed by RL 1.7. Quoted strings are masked first, so a memo
word such as "hold" or "decline" inside quotes can never be taken for the outcome.
Each part is None when the pattern finds no value or several, and the LLM's value is used.
"""
import re

_QUOTED = re.compile(r'"[^"]*"|“[^”]*”')


def mask(text):
    """Replaces every double-quoted string by a neutral token, for matching only."""
    return _QUOTED.sub(" QUOTED ", text)


def normalise(text):
    return mask(text).replace("’", "'").replace("‘", "'").lower()


_DECISIONS = {
    "APPROVE": r"\bapprov(?:e|es|ed|ing)\b",
    "HOLD": r"\b(?:hold|holds|held|holding)\b",
    "DECLINE": r"\bdeclin(?:e|es|ed|ing)\b",
}
_REASONS = {
    "ACCOUNT_TAKEOVER": r"\baccount takeover\b",
    "MULE_ACTIVITY": r"\bmule activity\b",
    "SOCIAL_ENGINEERING_SCAM": r"\bsocial engineering scam\b",
    "CARD_TESTING": r"\bcard testing\b",
    "DORMANT_REACTIVATION": r"\bdormant reactivation\b",
    "NONE": r"\bno fraud reason\b",
}
_FREEZE = r"\bfreez(?:e|es|ing)\b[^.;,]{0,20}\baccount\b"
_STOP = r"\bcheck(?:s|ing)? any further rules\b|\bany further rules\b"
_CONTINUE = r"\bkeep(?:s|ing)? checking\b|\bcheck(?:s|ing)? the rest\b"


def _one(patterns, text):
    found = [value for value, pattern in patterns.items() if re.search(pattern, text)]
    return found[0] if len(found) == 1 else None


def parse_outcome(text):
    """Returns {"decision", "reason", "freeze", "stop"}; a part is None when undecided."""
    t = normalise(text)
    stop, cont = bool(re.search(_STOP, t)), bool(re.search(_CONTINUE, t))
    return {
        "decision": _one(_DECISIONS, t),
        "reason": _one(_REASONS, t),
        "freeze": bool(re.search(_FREEZE, t)),   # not said means false (RL 1.2)
        "stop": stop if stop != cont else None,
    }
