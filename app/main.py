import asyncio
import json
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .compiler import compile_ruleset
from .night import Night
from .validate import ApiError, parse, validate

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("nightwatch")
app = FastAPI(title="Night Watch", docs_url=None, redoc_url=None, openapi_url=None)
nights: dict[str, Night] = {}

@app.exception_handler(ApiError)
async def api_error(_: Request, e: ApiError):
    return JSONResponse({"error": e.code}, e.status)

@app.exception_handler(Exception)
async def crash(_: Request, e: Exception):
    return JSONResponse({"error": "INTERNAL"}, 500)

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.post("/decide")
async def decide(request: Request):          # raw Request on purpose: no Pydantic body model
    raw = await request.body()
    # From here to submit() there is no await, so two copies cannot race.
    ev = validate(parse(raw), nights)
    canon = json.dumps(ev, sort_keys=True, ensure_ascii=False)
    sid, seq, kind = ev["session_id"], ev["seq"], ev["type"]
    night = nights.get(sid)
    if night is None:                        # validate() lets only SESSION_START get here
        night = nights[sid] = Night(ev["config"])
    compiling = None
    if (kind in ("SESSION_START", "RULES_UPDATE") and seq not in night.slots
            and seq >= max(night.next_seq, night.lost_below)):
        rules = ev["config"]["rules"] if kind == "SESSION_START" else ev["rules"]
        compiling = asyncio.create_task(compile_ruleset(rules))
    # shield: a client that disconnects must not cancel the event for its retry
    status, body = await asyncio.shield(night.submit(ev, canon, compiling))
    log.info("%s seq=%s %s -> %s %s", sid, seq, kind, status, body.get("decision") or body.get("error"))
    return JSONResponse(body, status)
