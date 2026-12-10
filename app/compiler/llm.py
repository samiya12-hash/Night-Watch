"""LLM client: an OpenAI-compatible /chat/completions endpoint (Gemini by default).

Settings come from the environment at call time. The API key is only ever placed in
the Authorization header; it is never logged and never part of an error message.

ask() calls LLM_MODEL. On an error (including 429), or with no answer after
LLM_HEDGE_S seconds, it also calls LLM_FALLBACK_MODEL and returns the first usable answer.
"""
import asyncio
import json
import logging
import os
import re
import time

import httpx

log = logging.getLogger("nightwatch.llm")


class LLMError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


RETRY_MIN_S = 1.0       # retry a transient failure only with at least this much time left
RETRY_BACKOFF_S = 0.3


def _error_summary(r):
    """One line from an error response: status and the provider's message, nothing else."""
    try:
        data = r.json()
        err = (data[0] if isinstance(data, list) else data).get("error", {})
        message = " ".join(str(err.get("message", "")).split())
        return f"{err.get('status', '')} {message}".strip()[:300] or r.text[:200]
    except (ValueError, AttributeError, IndexError, TypeError):
        return " ".join(r.text.split())[:200]


def settings():
    e = os.environ
    base = e.get("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
    key = e.get("LLM_API_KEY", "")
    temperature = e.get("LLM_TEMPERATURE")
    return {
        "primary": (e.get("LLM_MODEL", ""), base, key),
        "fallback": (e.get("LLM_FALLBACK_MODEL", ""), (e.get("LLM_FALLBACK_BASE_URL") or base).rstrip("/"),
                     e.get("LLM_FALLBACK_API_KEY") or key),
        "hedge": float(e.get("LLM_HEDGE_S", "2.5")),
        "effort": e.get("LLM_REASONING_EFFORT", "low"),
        "temperature": float(temperature) if temperature else None,
        "concurrency": int(e.get("LLM_CONCURRENCY", "16")),
    }


_client: httpx.AsyncClient | None = None
_semaphores: dict = {}


def client():
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0),
                                    limits=httpx.Limits(max_connections=32, max_keepalive_connections=16))
    return _client


def _semaphore(limit):
    loop = asyncio.get_running_loop()
    if loop not in _semaphores:
        _semaphores.clear()                    # one loop in production; tests make new ones
        _semaphores[loop] = asyncio.Semaphore(limit)
    return _semaphores[loop]


_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*|\s*```\s*$")


def parse_json(text):
    """Strips code fences and returns the JSON object (or array) in the reply."""
    if not isinstance(text, str):
        raise LLMError("empty reply")
    body = _FENCE.sub("", text.strip())
    try:
        obj = json.loads(body)
    except ValueError:
        start, end = body.find("{"), body.rfind("}")
        try:
            obj = json.loads(body[start:end + 1]) if 0 <= start < end else None
        except ValueError:
            obj = None
    if not isinstance(obj, (dict, list)):
        raise LLMError(f"reply is not a JSON object or array: {body[:200]!r}")
    return obj


async def _call(model, base, key, messages, max_tokens, timeout):
    """One request. Returns the reply text or raises LLMError."""
    s = settings()
    payload = {"model": model, "messages": messages, "max_tokens": max_tokens,
               "reasoning_effort": s["effort"], "response_format": {"type": "json_object"}}
    if s["temperature"] is not None:
        payload["temperature"] = s["temperature"]
    try:
        r = await client().post(f"{base}/chat/completions", json=payload, timeout=timeout,
                                headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as e:
        raise LLMError(f"{model}: {type(e).__name__}") from None
    if r.status_code != 200:
        raise LLMError(f"{model}: HTTP {r.status_code} {_error_summary(r)}", r.status_code)
    try:
        choice = r.json()["choices"][0]
        text = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise LLMError(f"{model}: unexpected response {' '.join(r.text.split())[:200]}") from None
    if not text:
        raise LLMError(f"{model}: empty content (finish_reason={choice.get('finish_reason')})")
    return text


async def ask(messages, max_tokens, deadline):
    """Returns (parsed JSON object or array, model). deadline is an event-loop time. Raises LLMError."""
    s = settings()
    loop = asyncio.get_running_loop()
    models = [m for m in (s["primary"], s["fallback"]) if m[0]]
    if not models or not models[0][2]:
        raise LLMError("LLM_MODEL or LLM_API_KEY is not set")

    async def attempt(model, base, key):
        remaining = deadline - loop.time()
        if remaining <= 0.05:
            raise LLMError(f"{model}: no time left")
        started = time.monotonic()
        async with _semaphore(s["concurrency"]):
            text = await _call(model, base, key, messages, max_tokens, remaining)
        obj = parse_json(text)
        log.info("llm %s answered in %.2fs", model, time.monotonic() - started)
        return obj, model

    pending = {asyncio.create_task(attempt(*models[0]))}
    waiting = models[1:]
    errors, retryable, retried = [], [], False
    try:
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            if not pending:
                # Every model failed. Retry once those that did not say 429 (quota), if time allows.
                if retried or not retryable or remaining < RETRY_MIN_S:
                    break
                retried = True
                await asyncio.sleep(RETRY_BACKOFF_S)
                log.info("llm: retrying %s", [m[0] for m in retryable])
                pending = {asyncio.create_task(attempt(*retryable[0]))}
                waiting, retryable = retryable[1:], []
                continue
            timeout = min(s["hedge"], remaining) if waiting else remaining
            done, pending = await asyncio.wait(pending, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                try:
                    return task.result()
                except LLMError as e:
                    errors.append(str(e))
                    log.warning("llm failure: %s", e)
                    model = next((m for m in models if str(e).startswith(m[0] + ":")), None)
                    if model and e.status != 429 and model not in retryable:
                        retryable.append(model)
            if waiting:                        # an error, or no answer after the hedge delay
                if not done:
                    log.info("llm %s has not answered after %.1fs; starting %s",
                             models[0][0], s["hedge"], waiting[0][0])
                pending.add(asyncio.create_task(attempt(*waiting.pop(0))))
    finally:
        for task in pending:
            task.cancel()
    raise LLMError("; ".join(errors) or "deadline reached before any answer")
