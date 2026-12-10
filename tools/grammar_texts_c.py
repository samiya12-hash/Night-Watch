"""Third set of labelled texts (supplied by the user, 10 Dec). Scored with the others."""
from tools.grammar_texts import L, R, T

BATCH_C = [
    ("C1 agents 90 inc",
     "If the same account has taken cash out through 3 or more different MFS agents in the 90 minutes before this "
     "event, this one included, hold it as mule activity and keep checking the rest.",
     R(L("f.agents_90m", "gte", 3), T("HOLD", "MULE_ACTIVITY"), False)),
    ("C2 bills 20",
     "Hold it as an account takeover when the same account paid at least 4 bills in the 20 minutes before this one, "
     "and keep checking the rest.",
     R(L("f.bills_20m", "gte", 4), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("C3 card max 120",
     "If the largest card payment on the same card in the 120 minutes before this event, counting this one, is "
     "40000 Taka or more, decline it as card testing and don't check any further rules.",
     R(L("f.card_max_120m", "gte", 40000), T("DECLINE", "CARD_TESTING"), True)),
    ("C4 devices 60",
     "Decline it as an account takeover and freeze the account if the customer has logged in from 3 or more "
     "different devices in the 60 minutes before this event. Don't check any further rules after that.",
     R(L("f.devices_60m", "gte", 3), T("DECLINE", "ACCOUNT_TAKEOVER", True), True)),
    ("C5 out new sum 90",
     "When this account's transfers to payees the customer had never paid before add up to more than 70000 Taka in "
     "the 90 minutes before this one, hold it as a social engineering scam and keep checking the rest.",
     R(L("f.out_new_sum_90m", "gt", 70000), T("HOLD", "SOCIAL_ENGINEERING_SCAM"), False)),
    ("C6 mins since login missing",
     "If the customer's last successful login is missing or null in minutes, or rather the number of minutes since "
     "it is missing or null, hold it as an account takeover and keep checking the rest.",
     R(L("f.mins_since_login", "is_missing", None), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("C7 all colon elderly",
     "Hold it as a social engineering scam if all of these are true: the customer is elderly, the payee is new to "
     "them, and the amount is no less than 25000 Taka; keep checking the rest.",
     R({"all": [L("event.customer.segment", "eq", "ELDERLY"), L("counterparty.is_new", "eq", True),
                L("event.amount", "gte", 25000)]}, T("HOLD", "SOCIAL_ENGINEERING_SCAM"), False)),
    ("C8 balance",
     "If what the customer could still spend from the account just before this event is less than 5000 Taka, "
     "approve it with no fraud reason and keep checking the rest.",
     R(L("account.balance", "lt", 5000), T("APPROVE", "NONE"), False)),
    ("C9 dev big 60",
     "Hold it as mule activity when the same device was used for 2 or more transfers or MFS cash-outs of at least "
     "10000 Taka each in the 60 minutes before this one, and keep checking the rest.",
     R(L("f.dev_big_60m", "gte", 2), T("HOLD", "MULE_ACTIVITY"), False)),
    ("C10 reset method and mins",
     "If the customer's latest password reset was done by \"CALL_CENTER\" and it happened 45 minutes ago or less, "
     "decline it as an account takeover, freeze the account, and don't check any further rules.",
     R({"all": [L("f.last_reset_method", "eq", "CALL_CENTER"), L("f.mins_since_reset", "lte", 45)]},
       T("DECLINE", "ACCOUNT_TAKEOVER", True), True)),
    ("C11 risk score undefined",
     "If this customer's risk score is 80 or more, hold it as an account takeover and keep checking the rest.",
     R(L("undefined", "gte", 80), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
]
