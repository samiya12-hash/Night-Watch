"""Second set of labelled texts (supplied by the user, 10 Dec). Scored with the others."""
from tools.grammar_texts import L, R, T

BATCH_B = [
    ("B1 cp senders 30",
     "Hold it for the analysts as mule activity, and keep checking the rest, if 3 or more different accounts have "
     "sent transfers to the same payee account in the 30 minutes before this event, counting this transfer too.",
     R(L("f.cp_senders_30m", "gte", 3), T("HOLD", "MULE_ACTIVITY"), False)),
    ("B2 out sum 30 inc",
     "When the total amount of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the "
     "same account in the 30 minutes before this one, with this payment included, is more than 90000 Taka, decline "
     "it as an account takeover, freeze the account, and don't check any further rules.",
     R(L("f.out_sum_30m_inc", "gt", 90000), T("DECLINE", "ACCOUNT_TAKEOVER", True), True)),
    ("B3 out sum 30 not counted",
     "If outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from the same account in the 30 "
     "minutes before this one, not counting this one, add up to at least 60000 Taka, hold it as mule activity and "
     "keep checking the rest.",
     R(L("f.out_sum_30m", "gte", 60000), T("HOLD", "MULE_ACTIVITY"), False)),
    ("B4 small card and amount",
     "Decline it as card testing and don't check any further rules when both the same card has made 3 or more card "
     "payments of 100 Taka or less in the 10 minutes before this one and the amount of this payment is more than "
     "5000 Taka.",
     R({"all": [L("f.small_card_10m", "gte", 3), L("event.amount", "gt", 5000)]}, T("DECLINE", "CARD_TESTING"), True)),
    ("B5 failed logins 50 undefined",
     "If the customer has failed to log in 3 or more times in the 50 minutes before this event, hold it as an "
     "account takeover and keep checking the rest.",
     R(L("undefined", "gte", 3), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("B6 dormant with either",
     "Hold it as a dormant reactivation if the customer was last active 180 days ago or more, and either their "
     "device was changed 30 minutes ago or less or their password was reset 30 minutes ago or less. Keep checking "
     "the rest.",
     R({"all": [L("event.customer.last_active_days", "gte", 180),
                {"any": [L("f.mins_since_device_change", "lte", 30), L("f.mins_since_reset", "lte", 30)]}]},
       T("HOLD", "DORMANT_REACTIVATION"), False)),
    ("B7 not both rail and first seen",
     "If it is not the case that both the transfer is sent by RTGS and the customer first paid this payee 90 days "
     "ago or more, approve it with no fraud reason and keep checking the rest.",
     R({"not": {"all": [L("event.rail", "eq", "RTGS"), L("counterparty.first_seen_days", "gte", 90)]}},
       T("APPROVE", "NONE"), False)),
    ("B8 last out memo",
     "When the memo on this account's latest earlier transfer or MFS cash-out contains any of these, ignoring case: "
     "\"লটারি\", \"Prize\", hold it as a social engineering scam, and keep checking the rest.",
     R(L("f.last_out_memo", "contains_any", ["লটারি", "Prize"]), T("HOLD", "SOCIAL_ENGINEERING_SCAM"), False)),
    ("B9 pct and beneficiary missing",
     "Hold it as a social engineering scam if the amount is 200 percent or more of the customer's average monthly "
     "outgoing amount and the number of minutes since this customer last added this payee as a beneficiary is "
     "missing or null, and keep checking the rest.",
     R({"all": [L("txn.amount_pct_of_monthly_avg", "gte", 200),
                L("counterparty.mins_since_beneficiary_add", "is_missing", None)]},
       T("HOLD", "SOCIAL_ENGINEERING_SCAM"), False)),
    ("B10 confirmed fraudster",
     "If the bank's analysts have confirmed this payee as a fraudster, decline it as mule activity, freeze the "
     "account, and don't check any further rules.",
     R(L("counterparty.confirmed_fraud", "eq", True), T("DECLINE", "MULE_ACTIVITY", True), True)),
    ("B11 hour list and not home",
     "When the hour on the Dhaka clock is one of 0, 1, 2, 3 and the payment was not made in the customer's home city "
     "(that is false), hold it as an account takeover and keep checking the rest.",
     R({"all": [L("txn.hour", "in", [0, 1, 2, 3]), L("txn.geo_is_home", "eq", False)]},
       T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("B12 people on device",
     "Decline it as mule activity if at least 3 different customers have logged in or sent transfers from the same "
     "device in the 60 minutes before this event, not counting this one, and don't check any further rules.",
     R(L("f.dev_people_60m", "gte", 3), T("DECLINE", "MULE_ACTIVITY"), True)),
]
