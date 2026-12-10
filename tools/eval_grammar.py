"""Score the offline grammar on every labelled rule text, with no LLM.

    uv run python tools/eval_grammar.py [-v]

CORRECT: same effect as the label (outcome, stop, condition up to child order).
WRONG:   the grammar answered and passed the verifier, but differs from the label.
REJECTED: the grammar answered but the verifier found problems (the compiler discards it).
ABSTAIN: the grammar said it does not know.
Only WRONG is dangerous: a REJECTED or ABSTAIN result falls through to "no translation".
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from app.compiler.grammar import explain  # noqa: E402
from app.compiler.prompt import EXAMPLES  # noqa: E402
from app.compiler.verify import strip_quotes, verify  # noqa: E402
from tools.eval_compiler import CASES, same  # noqa: E402
from tools.grammar_texts import DEV  # noqa: E402
from tools.grammar_texts_b import BATCH_B  # noqa: E402
from tools.grammar_texts_c import BATCH_C  # noqa: E402


def labelled():
    for text, answer in EXAMPLES:
        yield "prompt example", text, strip_quotes(answer)
    for name, text, expected in CASES:
        yield f"eval: {name}", text, expected
    for name, text, expected in DEV:
        yield f"dev: {name}", text, expected
    for name, text, expected in BATCH_B:
        yield f"batch B: {name}", text, expected
    for name, text, expected in BATCH_C:
        yield f"batch C: {name}", text, expected


def score(verbose=False):
    counts = {"CORRECT": 0, "WRONG": 0, "REJECTED": 0, "ABSTAIN": 0}
    for name, text, expected in labelled():
        got, why = explain(text)
        if got is None:
            verdict, detail = "ABSTAIN", why
        else:
            fatal, problems = verify(text, got)
            body = {"when": strip_quotes(got["when"]), "then": got["then"], "stop": got["stop"]}
            if fatal or problems:
                verdict, detail = "REJECTED", fatal + problems
            elif same(body, expected):
                verdict, detail = "CORRECT", None
            else:
                verdict, detail = "WRONG", body
        counts[verdict] += 1
        if verbose or verdict in ("WRONG", "REJECTED"):
            print(f"{verdict:8} {name}: {detail if detail else ''}")
    print(" ".join(f"{k}={v}" for k, v in counts.items()), f"of {sum(counts.values())}")
    return counts


if __name__ == "__main__":
    sys.exit(1 if score("-v" in sys.argv)["WRONG"] else 0)
