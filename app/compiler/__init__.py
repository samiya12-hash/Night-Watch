"""Rule compiler (section 9): English rule text -> exact compiled rule.

compile_ruleset(ruleset) returns {"default", "rules": [{id, priority, enabled, when, then, stop}]},
or None (the caller answers 422) when no enabled rule has a structurally valid translation
by COMPILE_DEADLINE_S. Untranslated rules are left out (logged as ERROR) and never cached.

Per enabled rule: cache hit on exact text, or share an identical text already in flight, or
LLM -> deterministic outcome -> verifier -> one repair call if problems remain and time allows.
The candidate with the fewest problems wins. Only clean translations are cached.
LLM_BATCH=1 sends all uncached rules of a ruleset in one call; LLM_BATCH=0 one call per rule.

COMPILER_ORDER chooses how the offline grammar (grammar.py) is used:
  llm_first (default)  the LLM; the grammar only for a text the LLM gave no usable translation
  grammar_first        the grammar; the LLM only for a text the grammar abstains on
  grammar_only         never call the LLM
  llm_only             never use the grammar
A grammar answer is accepted only when the verifier finds no problem at all.
"""
import asyncio
import logging
import os
import time
from dataclasses import dataclass, field

from . import grammar, llm, prompt
from .outcome import parse_outcome
from .verify import strip_quotes, verify

log = logging.getLogger("nightwatch.compiler")

MAX_TOKENS_ONE = 8192         # thinking ("low") plus one rule's JSON
MAX_TOKENS_PER_RULE = 4096    # added per rule in a batch
MIN_REPAIR_S = 1.0            # do not start a repair with less time than this left


@dataclass
class Translation:
    body: dict                # {"when", "then", "stop"}, without quotes
    raw: dict                 # the model's answer, with quotes, for a repair call
    fatal: list
    problems: list
    model: str
    seconds: float

    @property
    def usable(self):
        return not self.fatal


@dataclass
class Job:
    """One distinct rule text being compiled. Shared by every ruleset that contains it."""
    text: str
    started: float
    done: asyncio.Future
    best: Translation | None = None
    history: list = field(default_factory=list)

    def offer(self, tr):
        self.history.append(tr)
        if tr.usable and (self.best is None or len(tr.problems) < len(self.best.problems)):
            self.best = tr


CACHE: dict[str, Translation] = {}
INFLIGHT: dict[str, Job] = {}
_TASKS: set = set()               # strong references to running compiles


def _short(text, n=90):
    return text if len(text) <= n else text[:n] + "..."


def translate(text, answer, model, started):
    """Checks one model answer for one text. The deterministic outcome wins where it decides."""
    seconds = time.monotonic() - started
    if not isinstance(answer, dict):
        return Translation({}, {}, ["the answer for this rule is not a JSON object"], [], model, seconds)
    raw = dict(answer)
    then = dict(raw.get("then") or {}) if isinstance(raw.get("then"), dict) else raw.get("then")
    if isinstance(then, dict):
        then.setdefault("freeze", False)
        parsed = parse_outcome(text)
        for part in ("decision", "reason", "freeze"):
            if parsed[part] is not None:
                then[part] = parsed[part]
        raw["then"] = then
        if parsed["stop"] is not None:
            raw["stop"] = parsed["stop"]
    fatal, problems = verify(text, raw)
    body = {"when": strip_quotes(raw.get("when")), "then": raw.get("then"), "stop": raw.get("stop")}
    return Translation(body, raw, fatal, problems, model, seconds)


def one_answer(obj):
    """A single-rule answer; tolerates a one-element array."""
    return obj[0] if isinstance(obj, list) and len(obj) == 1 else obj


def batch_answers(obj):
    """{"0": answer, ...} from a batch reply; tolerates a positional array or one wrapper key."""
    if isinstance(obj, dict) and "0" not in obj and len(obj) == 1:
        obj = next(iter(obj.values()))
    if isinstance(obj, list):
        return {str(i): a for i, a in enumerate(obj)}
    return obj if isinstance(obj, dict) else {}


def _remaining(deadline):
    return deadline - asyncio.get_running_loop().time()


async def _one(job, deadline):
    try:
        answer, model = await llm.ask(prompt.single_messages(job.text), MAX_TOKENS_ONE, deadline)
    except llm.LLMError as e:
        log.error("compile: no answer for %r: %s", _short(job.text), e)
        return
    job.offer(translate(job.text, one_answer(answer), model, job.started))
    await _repair_one(job, deadline)


async def _repair_one(job, deadline):
    last = job.history[-1] if job.history else None
    if last is None or not (last.fatal or last.problems) or _remaining(deadline) < MIN_REPAIR_S:
        return
    issues = last.fatal + last.problems
    log.info("compile: repairing %r: %s", _short(job.text), issues)
    try:
        answer, model = await llm.ask(prompt.repair_messages(job.text, last.raw, issues), MAX_TOKENS_ONE, deadline)
    except llm.LLMError as e:
        log.error("compile: repair failed for %r: %s", _short(job.text), e)
        return
    job.offer(translate(job.text, one_answer(answer), model, job.started))


async def _batch(jobs, deadline):
    texts = [j.text for j in jobs]
    try:
        answer, model = await llm.ask(prompt.batch_messages(texts),
                                      MAX_TOKENS_ONE + MAX_TOKENS_PER_RULE * len(jobs), deadline)
    except llm.LLMError as e:
        # No fan-out to one call per rule: when the batch failed on a rate limit that would
        # multiply the requests. ask() has already tried the fallback model and a retry.
        log.error("compile: batch of %d rules got no answer: %s", len(jobs), e)
        return
    for i, job in enumerate(jobs):
        job.offer(translate(job.text, batch_answers(answer).get(str(i)), model, job.started))

    todo = [j for j in jobs if j.history[-1].fatal or j.history[-1].problems]
    if not todo or _remaining(deadline) < MIN_REPAIR_S:
        return
    items = [(j.text, j.history[-1].raw, j.history[-1].fatal + j.history[-1].problems) for j in todo]
    log.info("compile: repairing %d of %d rules in one call", len(todo), len(jobs))
    try:
        answer, model = await llm.ask(prompt.batch_repair_messages(items),
                                      MAX_TOKENS_ONE + MAX_TOKENS_PER_RULE * len(todo), deadline)
    except llm.LLMError as e:
        log.error("compile: batch repair failed: %s", e)
        return
    for i, job in enumerate(todo):
        job.offer(translate(job.text, batch_answers(answer).get(str(i)), model, job.started))


async def _run(jobs, deadline):
    try:
        work = (_batch(jobs, deadline) if os.environ.get("LLM_BATCH", "1") == "1" and len(jobs) > 1
                else asyncio.gather(*(_one(j, deadline) for j in jobs)))
        await asyncio.wait_for(work, timeout=max(0.0, _remaining(deadline)))
    except TimeoutError:
        log.error("compile: deadline reached with %d rule(s) in flight", len(jobs))
    except Exception:
        log.exception("compile: unexpected failure")
    finally:
        for job in jobs:
            if INFLIGHT.get(job.text) is job:
                del INFLIGHT[job.text]
            best = job.best
            if best is not None and not best.problems:
                CACHE[job.text] = best
            elif best is not None:
                log.warning("compile: using %r with problems %s", _short(job.text), best.problems)
            if not job.done.done():
                job.done.set_result(best)


ORDERS = ("llm_first", "grammar_first", "grammar_only", "llm_only")


def _order():
    order = os.environ.get("COMPILER_ORDER", "llm_first")
    if order not in ORDERS:
        log.error("compile: unknown COMPILER_ORDER %r; using llm_first", order)
        return "llm_first"
    return order


def from_grammar(text):
    """The offline grammar's translation if it is complete and verifies cleanly, else None."""
    started = time.monotonic()
    try:
        answer = grammar.parse(text)
    except Exception:                                  # a grammar bug must never break a compile
        log.exception("compile: grammar crashed on %r", _short(text))
        return None
    if answer is None:
        return None
    tr = translate(text, answer, "grammar", started)
    if not tr.usable or tr.problems:
        log.warning("compile: grammar answer for %r rejected: %s", _short(text), tr.fatal + tr.problems)
        return None
    return tr


def _deadline_s():
    return float(os.environ.get("COMPILE_DEADLINE_S", "6.5"))


async def translate_texts(texts, deadline=None):
    """Compiles distinct texts. Returns {text: Translation or None}. Used by compile_ruleset and tools."""
    loop = asyncio.get_running_loop()
    deadline = deadline if deadline is not None else loop.time() + _deadline_s()
    order = _order()
    found, waits, new = {}, {}, []
    for text in dict.fromkeys(texts):
        if text in CACHE:
            found[text] = CACHE[text]
            continue
        if order in ("grammar_first", "grammar_only"):
            tr = from_grammar(text)
            if tr is not None or order == "grammar_only":
                found[text] = tr
                if tr is not None:
                    CACHE[text] = tr
                continue
        job = INFLIGHT.get(text)
        if job is None:
            job = INFLIGHT[text] = Job(text, time.monotonic(), loop.create_future())
            new.append(job)
        waits[text] = job
    if new:
        task = asyncio.create_task(_run(new, deadline))   # belongs to the jobs, not to this caller
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)
    if waits:
        await asyncio.wait([j.done for j in waits.values()], timeout=max(0.0, deadline - loop.time()))
    for text, job in waits.items():
        found[text] = job.best
        if job.best is None and order == "llm_first":
            tr = from_grammar(text)
            if tr is not None:
                log.info("compile: LLM gave nothing for %r; using the grammar", _short(text))
                CACHE[text] = found[text] = tr
    return found


async def compile_ruleset(ruleset):
    """ruleset: the English ruleset as received. Returns the compiled ruleset or None."""
    started = time.monotonic()
    enabled = [r for r in ruleset["rules"] if r.get("enabled") is True]   # disabled rules are never read
    results = await translate_texts([r["text"] for r in enabled])
    rules, failed = [], []
    for r in enabled:
        tr = results.get(r["text"])
        if tr is None or not tr.usable:
            failed.append(r["id"])
            log.error("compile: rule %s left out, no valid translation: %r", r["id"], r["text"])
            continue
        rules.append({"id": r["id"], "priority": r["priority"], "enabled": True, **tr.body})
        log.info("compiled %s (%s, %.2fs%s): %r -> %s", r["id"], tr.model, tr.seconds,
                 f", problems {tr.problems}" if tr.problems else "", r["text"], tr.body)
    version = ruleset.get("version")
    if enabled and not rules:
        log.error("compile: ruleset %s FAILED after %.2fs: no enabled rule could be translated %s",
                  version, time.monotonic() - started, failed)
        return None
    if failed:
        # RL 1.8: a missing rule costs marks only through the decisions it touches; keep the rest.
        log.error("compile: ruleset %s compiled WITHOUT %s (untranslated, left out)", version, failed)
    log.info("compile: ruleset %s ready in %.2fs (%d enabled rules)", version, time.monotonic() - started,
             len(rules))
    return {"default": ruleset["default"], "rules": rules}
