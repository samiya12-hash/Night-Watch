"""Rule compiler (section 9).

Phase 1 placeholder: it compiles nothing, so every SESSION_START and RULES_UPDATE
answers 422 COMPILATION_FAILED (RL 1.8) and the night runs on the ruleset's default.
Phase 3 replaces this with cache > LLM > verifier > repair.
"""


async def compile_ruleset(ruleset):
    """ruleset: the English ruleset as received. Returns
    {"default": {...}, "rules": [{id, priority, enabled, when, then, stop}]} or None."""
    return None
