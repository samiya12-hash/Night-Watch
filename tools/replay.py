"""Play a night file against a Night Watch service and compare every graded field.

    uv run python tools/replay.py BASE_URL [NIGHT_JSON ...]

Every run uses a fresh random session_id, so a deployed instance never keeps a
session the grader could collide with. Deliveries are sent in file order; an
out-of-order wave ("wave": "ooo", "block": i) is sent concurrently in the order of
waves[i].order, staggered by 50 ms (the grader staggers by at most 100 ms).
"""
import asyncio
import copy
import json
import sys
import uuid

import httpx

GRADED = ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts", "error")
STAGGER_S = 0.05


def compare(expected_status, expected, status, body):
    problems = []
    if status != expected_status:
        problems.append(f"status {status} != {expected_status}")
    if not isinstance(body, dict):
        return problems + [f"body is not an object: {body!r}"]
    for field in GRADED:
        if field == "balance_after" and expected.get(field) is None and body.get(field) is None:
            continue
        if field == "facts" and not expected.get("facts") and not body.get("facts"):
            continue
        if expected.get(field) != body.get(field):
            problems.append(f"{field}: got {body.get(field)!r}, want {expected.get(field)!r}")
    return problems


async def post(client, event):
    r = await client.post("/decide", content=json.dumps(event, ensure_ascii=False).encode())
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


async def play(client, night, session_id=None):
    """Returns a list of (seq, problems) for every delivery that did not match."""
    sid = session_id or f"T-{uuid.uuid4().hex[:12]}"
    deliveries = []
    for d in night["deliveries"]:
        d = copy.deepcopy(d)
        if isinstance(d.get("event"), dict) and "session_id" in d["event"]:
            d["event"]["session_id"] = sid
        deliveries.append(d)

    failures, i = [], 0
    while i < len(deliveries):
        d = deliveries[i]
        if d.get("wave") == "ooo":
            block = d["block"]
            group = []
            while i < len(deliveries) and deliveries[i].get("wave") == "ooo" and deliveries[i]["block"] == block:
                group.append(deliveries[i])
                i += 1
            order = night["waves"][block]["order"]
            rank = {seq: k for k, seq in enumerate(order)}
            group.sort(key=lambda g: rank.get(g["event"].get("seq"), len(order)))

            async def send(k, g):
                await asyncio.sleep(k * STAGGER_S)
                return g, await post(client, g["event"])

            results = await asyncio.gather(*(send(k, g) for k, g in enumerate(group)))
        else:
            results = [(d, await post(client, d["event"]))]
            i += 1
        for g, (status, body) in results:
            problems = compare(g["status"], g["body"], status, body)
            if problems:
                failures.append((g["event"].get("seq"), problems))
    return sid, failures


async def main(base_url, paths):
    async with httpx.AsyncClient(base_url=base_url, timeout=10) as client:
        r = await client.get("/health")
        print(f"/health -> {r.status_code} {r.text}")
        total_bad = 0
        for path in paths:
            with open(path, encoding="utf-8") as f:  # noqa: ASYNC230 (tiny local file)
                night = json.load(f)
            sid, failures = await play(client, night)
            n = len(night["deliveries"])
            print(f"{path}: night {night.get('night')} as {sid}: {n - len(failures)}/{n} deliveries match")
            for seq, problems in failures:
                for p in problems:
                    print(f"  seq {seq}: {p}")
            total_bad += len(failures)
        return total_bad


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    paths = sys.argv[2:] or ["spec/Night_Watch_Night_0.json"]
    sys.exit(1 if asyncio.run(main(sys.argv[1].rstrip("/"), paths)) else 0)
