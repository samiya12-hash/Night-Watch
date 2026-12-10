from datetime import datetime

from app.features import builtin, feature
from tests.helpers import customer, ts


def at(minute, second=0):
    return int(datetime.fromisoformat(ts(minute, second)).timestamp())


def ev(kind, minute, second=0, **kw):
    e = {"type": kind, "ts": ts(minute, second), "customer": customer(), "account_id": "A-1"}
    e.update(kw)
    return e


def hist(*events):
    return [(int(datetime.fromisoformat(e["ts"]).timestamp()), e) for e in events]


def test_window_edges_and_current_event():
    h = hist(ev("TRANSFER", 0, amount=100), ev("TRANSFER", 0, 59, amount=200), ev("BILL_PAY", 5, amount=7))
    now = ev("TRANSFER", 10, amount=50, counterparty={"account_id": "X"})
    t = at(10)
    assert feature("f.out_count_10m", now, t, h) == 3                            # edge at exactly t-600 counts
    assert feature("f.out_sum_15m", now, t, h) == 307
    assert feature("f.out_sum_30m_inc", now, t, h) == 357                         # current event counts
    assert feature("f.tr_max_60m", now, t, h) == 200
    assert feature("f.mins_since_out", now, t, h) == 5
    assert feature("f.out_count_10m", now, at(10, 1), h) == 2                     # one second outside


def test_missing_key_is_null_and_empty_values():
    card = ev("CARD_TXN", 1, amount=10, card_id="K")
    assert feature("f.dev_big_60m", card, at(1), []) is None
    assert feature("f.payers_60m", card, at(1), []) is None
    assert feature("f.card_max_30m", card, at(1), []) is None
    assert feature("f.card_max_120m", card, at(1), []) == 10
    assert feature("f.card_30m", card, at(1), []) == 0


def test_failed_logins_and_last():
    login = lambda m, ok, dev="D": ev("LOGIN", m, success=ok, device_id=dev)
    h = hist(login(0, False), login(5, True), login(6, False, "E"),
             ev("TRANSFER", 7, memo="first"), ev("TRANSFER", 8, memo=None))
    now = ev("TRANSFER", 20, device_id="D", memo="x")
    assert feature("f.failed_logins_20m", now, at(20), h) == 2
    assert feature("f.dev_fail_30m", now, at(20), h) == 1
    assert feature("f.mins_since_login", now, at(20), h) == 15
    assert feature("f.last_memo", now, at(20), h) is None                         # latest event's memo is null
    assert feature("f.devices_60m", now, at(20), h) == 2


def test_builtins():
    tr = ev("TRANSFER", 10, amount=45000, geo="Rajshahi",
            counterparty={"account_id": "X-1", "first_seen": "2026-12-08"})
    h = hist(ev("BENEFICIARY_ADD", 2, 30, beneficiary={"account_id": "X-1"}))
    args = (tr, at(10), h, 5000, {"X-1"})
    assert builtin("txn.hour", *args) == 22
    assert builtin("txn.geo_is_home", *args) is True
    assert builtin("txn.amount_pct_of_monthly_avg", *args) == 150
    assert builtin("counterparty.is_new", *args) is False
    assert builtin("counterparty.first_seen_days", *args) == 2
    assert builtin("counterparty.confirmed_fraud", *args) is True
    assert builtin("counterparty.mins_since_beneficiary_add", *args) == 7
    assert builtin("account.balance", *args) == 5000
