import asyncio
import logging
from datetime import datetime
from .features import BUILTINS, FEATURES, OUT, builtin, feature, get
from .rules import combine, facts_read, holds

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
GRACE_MS = 150   # covers event-loop jitter; late copies come at least 4 s after give-up

class Slot:
    def __init__(self, ev, canon, arrived, compiling):
        self.ev, self.canon, self.arrived, self.compiling = ev, canon, arrived, compiling
        self.done = asyncio.get_running_loop().create_future()   # (status, body)

class Night:
    """One session. Everything below runs on one event loop without awaits, so each
    event is applied atomically and no lock is needed."""

    def __init__(self, config):
        self.gap = (config["gap_timeout_ms"] + GRACE_MS) / 1000
        self.capacity = config["hold_capacity_per_hour"]
        self.balance = {a["account_id"]: a["balance"] for a in config["accounts"]}
        self.ruleset = {"default": config["rules"]["default"], "rules": []}
        self.frozen, self.fraud_payees = set(), set()
        self.holds_in_hour, self.open_holds = {}, {}
        self.history, self.processed = [], {}
        self.slots, self.next_seq, self.lost_below, self.timer = {}, 1, 0, None

    # ---------- ordering ----------
    def submit(self, ev, canon, compiling=None):
        """ev is valid. compiling: asyncio.Task giving a compiled ruleset or None (failed).
        Returns a future of (status, body). The caller must await asyncio.shield(it)."""
        loop = asyncio.get_running_loop()
        seq, old = ev["seq"], self.slots.get(ev["seq"])
        if old:
            if old.canon == canon:
                return old.done                      # answered or still waiting: same answer
            return self._now(409, {"error": "PAYLOAD_MISMATCH"})
        if seq < max(self.next_seq, self.lost_below):
            return self._now(409, {"error": "STALE_SEQ"})
        slot = self.slots[seq] = Slot(ev, canon, loop.time(), compiling)
        if compiling:
            compiling.add_done_callback(lambda _: self.pump())
        self.pump()
        return slot.done

    @staticmethod
    def _now(status, body):
        f = asyncio.get_running_loop().create_future()
        f.set_result((status, body))
        return f

    def _waiting(self):
        return sorted(s for s in self.slots if s >= self.next_seq)

    def pump(self):
        while True:
            slot = self.slots.get(self.next_seq)
            if slot is None:
                if self.next_seq >= self.lost_below:
                    break
                self.next_seq = min(self._waiting(), default=self.lost_below)
                continue
            if slot.compiling and not slot.compiling.done():
                break                                # present, just not ready: not a gap
            self.next_seq += 1
            try:
                result = self.process(slot)
            except Exception:                        # a bug must never stall the night
                logging.exception("seq %s failed", slot.ev.get("seq"))
                result = (500, {"error": "INTERNAL"})
            slot.done.set_result(result)
        self._arm()

    def _arm(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None
        base = max(self.next_seq, self.lost_below)
        ahead = [s for s in self._waiting() if s >= base]
        blocked = [self.slots[s].arrived for i, s in enumerate(ahead) if s - base > i]
        if blocked:
            self.timer = asyncio.get_running_loop().call_at(min(blocked) + self.gap, self._give_up)

    def _give_up(self):
        """Every seq still missing below an event that has waited the full gap is lost."""
        self.timer = None
        limit = asyncio.get_running_loop().time() - self.gap + 0.002
        due = [s for s in self._waiting() if self.slots[s].arrived <= limit]
        if due:
            self.lost_below = max(self.lost_below, max(due))
        self.pump()

    # ---------- bank ----------
    def process(self, slot):
        ev = slot.ev
        t = int(datetime.fromisoformat(ev["ts"]).timestamp())
        kind, result = ev["type"], (200, ACK)
        if kind in ("SESSION_START", "RULES_UPDATE"):
            try:
                compiled = slot.compiling.result()
            except (Exception, asyncio.CancelledError):
                compiled = None
            if compiled is None:
                result = (422, {"error": "COMPILATION_FAILED"})
            else:
                self.ruleset = compiled
        elif kind == "ANALYST_VERDICT":
            self.verdict(ev)
        elif kind in ("SALARY_CREDIT", "REMITTANCE_IN"):
            self.balance[ev["account_id"]] += ev["amount"]
            result = (200, self.reply(ev, "APPROVE", ["NONE"]))
        elif kind in OUT:
            result = (200, self.money_out(ev, t))
        self.history.append((t, ev))
        self.processed[ev["seq"]] = ev
        return result

    def verdict(self, ev):
        ref = self.processed.get(ev["ref_seq"])
        if ref is None:
            return                                   # lost, future or unknown
        held = self.open_holds.pop(ev["ref_seq"], None)
        if held:
            if ev["verdict"] == "FRAUD":
                self.balance[held["account_id"]] += held["amount"]
            else:
                self.credit_internal(held)
        if ev["verdict"] == "FRAUD" and ref["type"] == "TRANSFER":
            self.fraud_payees.add(ref["counterparty"]["account_id"])

    def credit_internal(self, ev):
        if ev["type"] == "TRANSFER" and ev["rail"] == "INTERNAL":
            self.balance[ev["counterparty"]["account_id"]] += ev["amount"]

    def money_out(self, ev, t):
        acc, amount = ev["account_id"], ev["amount"]
        if acc in self.frozen:
            return self.reply(ev, "DECLINE", ["ACCOUNT_FROZEN"])
        if self.balance[acc] < amount:
            return self.reply(ev, "DECLINE", ["INSUFFICIENT_FUNDS"])

        cache = {}
        def read(name):
            if name not in cache:
                if name.startswith("event."):
                    cache[name] = get(ev, name[6:])
                elif name in FEATURES:
                    cache[name] = feature(name, ev, t, self.history)
                elif name in BUILTINS:
                    cache[name] = builtin(name, ev, t, self.history, self.balance[acc], self.fraud_payees)
                else:
                    cache[name] = None               # not in the keyword table: missing
            return cache[name]

        rules = sorted((r for r in self.ruleset["rules"] if r["enabled"]),
                       key=lambda r: (r["priority"], r["id"]))
        facts = {n: read(n) for r in rules for n in facts_read(r["when"])
                 if n in FEATURES or n in BUILTINS}  # all enabled rules, even after a stop
        matched = []
        for r in rules:
            if holds(r["when"], read):
                matched.append(r)
                if r["stop"]:
                    break
        decision, reasons = combine(matched, self.ruleset["default"])

        hour = ev["ts"][:13]                         # date and Dhaka hour
        if decision == "HOLD":
            if self.holds_in_hour.get(hour, 0) >= self.capacity:
                decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            else:
                self.holds_in_hour[hour] = self.holds_in_hour.get(hour, 0) + 1
                self.open_holds[ev["seq"]] = ev
        actions = []
        if decision == "DECLINE" and any(r["then"]["decision"] == "DECLINE" and r["then"].get("freeze")
                                         for r in matched):
            self.frozen.add(acc)
            actions = [{"type": "FREEZE", "account_id": acc}]
        if decision in ("APPROVE", "HOLD"):
            self.balance[acc] -= amount
        if decision == "APPROVE":
            self.credit_internal(ev)
        return self.reply(ev, decision, reasons, [r["id"] for r in matched], actions, facts)

    def reply(self, ev, decision, reasons, matched=(), actions=(), facts=None):
        why = f"{decision} ({', '.join(reasons)})"
        why += f" by {', '.join(matched)}" if matched else "; no rule matched or rules not evaluated"
        if facts:
            why += "; facts: " + ", ".join(f"{k}={v}" for k, v in facts.items())
        return {"decision": decision, "reason_codes": list(reasons), "matched_rules": list(matched),
                "actions": list(actions), "balance_after": self.balance[ev["account_id"]],
                "facts": facts or {}, "explanation": why}
