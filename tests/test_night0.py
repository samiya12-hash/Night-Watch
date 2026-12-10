import asyncio
import copy
import json
import random

from tests.conftest import NIGHT0
from tools.replay import compare, play


async def test_night0_in_grader_order(client):
    _, failures = await play(client, NIGHT0)
    assert failures == []


async def test_night0_shuffled_concurrent_and_duplicated(client):
    """Everything after SESSION_START arrives at once in random order, then again as duplicates."""
    sid = "T-shuffle"
    deliveries = copy.deepcopy(NIGHT0["deliveries"])
    for d in deliveries:
        d["event"]["session_id"] = sid
    first, rest = deliveries[0], deliveries[1:]

    async def post(d):
        r = await client.post("/decide", content=json.dumps(d["event"]).encode())
        return d, r.status_code, r.json()

    _, status, body = await post(first)
    assert compare(first["status"], first["body"], status, body) == []
    for _ in range(2):                      # second round: every event is a duplicate
        random.shuffle(rest)
        for d, status, body in await asyncio.gather(*(post(d) for d in rest)):
            assert compare(d["status"], d["body"], status, body) == [], d["event"]["seq"]
