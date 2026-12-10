"""Development texts for the offline grammar: written to RL 1.7, labelled by hand.
None of them is a hidden-night text. Add a text here before teaching the grammar a new form."""


def L(fact, op, value):
    return {"fact": fact, "op": op, "value": value}


def T(decision, reason, freeze=False):
    return {"decision": decision, "reason": reason, "freeze": freeze}


def R(when, then, stop):
    return {"when": when, "then": then, "stop": stop}


DEV = [
    ("card count, 5 min",
     "If the same card was used for 3 or more card payments in the 5 minutes before this one, decline it as card "
     "testing and don't check any further rules.",
     R(L("f.card_cnt_5m", "gte", 3), T("DECLINE", "CARD_TESTING"), True)),
    ("small card payments",
     "Hold it for the analysts as card testing when this card made 4 or more card payments of 100 Taka or less in "
     "the 10 minutes before this one, and keep checking the rest.",
     R(L("f.small_card_10m", "gte", 4), T("HOLD", "CARD_TESTING"), False)),
    ("largest card payment, 120 min, counted",
     "Decline it as card testing and don't check any further rules when the largest card payment on this card in the "
     "120 minutes before this one, this payment included, is 30000 Taka or more.",
     R(L("f.card_max_120m", "gte", 30000), T("DECLINE", "CARD_TESTING"), True)),
    ("largest MFS cash-out of the account",
     "If the largest MFS cash-out from this account in the 45 minutes before this one is more than 25000 Taka, hold "
     "it for the analysts as mule activity and keep checking the rest.",
     R(L("f.cash_max_45m", "gt", 25000), T("HOLD", "MULE_ACTIVITY"), False)),
    ("different agents",
     "Hold it for the analysts as mule activity and keep checking the rest if the number of different agents who paid "
     "MFS cash-outs from this account in the 90 minutes before this one, counting this cash-out too, is 3 or more.",
     R(L("f.agents_90m", "gte", 3), T("HOLD", "MULE_ACTIVITY"), False)),
    ("sum of outgoing, 60 min",
     "Decline it as an account takeover and don't check any further rules when the total of the outgoing payments "
     "(transfers, MFS cash-outs, card payments or bill payments) from this account in the 60 minutes before this "
     "one is at least 100000 Taka.",
     R(L("f.out_sum_60m", "gte", 100000), T("DECLINE", "ACCOUNT_TAKEOVER"), True)),
    ("sum of outgoing, 30 min, counted",
     "Hold it for the analysts as an account takeover when the total of the outgoing payments (transfers, MFS "
     "cash-outs, card payments or bill payments) from this account in the 30 minutes before this one, including "
     "this one, is more than 70000 Taka, and keep checking the rest.",
     R(L("f.out_sum_30m_inc", "gt", 70000), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("largest transfer, 60 min",
     "If the largest transfer from this account in the 60 minutes before this one is less than 500 Taka, approve it "
     "with no fraud reason and keep checking the rest.",
     R(L("f.tr_max_60m", "lt", 500), T("APPROVE", "NONE"), False)),
    ("device change minutes",
     "Hold it for the analysts as an account takeover if the customer's latest device change was 30 minutes ago or "
     "less, and keep checking the rest.",
     R(L("f.mins_since_device_change", "lte", 30), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("password reset minutes and method",
     "Decline it as an account takeover, freeze the account and don't check any further rules when both the "
     "customer's latest password reset was 20 minutes ago or less and the method of that latest password reset is "
     "one of these: \"CALL_CENTER\", \"EMAIL\".",
     R({"all": [L("f.mins_since_reset", "lte", 20), L("f.last_reset_method", "in", ["CALL_CENTER", "EMAIL"])]},
       T("DECLINE", "ACCOUNT_TAKEOVER", True), True)),
    ("failed logins on device",
     "If this device had 3 or more failed logins in the 30 minutes before this one, hold it for the analysts as an "
     "account takeover and keep checking the rest.",
     R(L("f.dev_fail_30m", "gte", 3), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("failed logins of customer, 25 min",
     "Hold it for the analysts as an account takeover when the customer failed to log in 3 or more times in the 25 "
     "minutes before this event, and keep checking the rest.",
     R(L("f.failed_25m", "gte", 3), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("different devices of logins",
     "Hold it for the analysts as an account takeover and keep checking the rest when the customer logged in from 3 "
     "or more different devices in the 60 minutes before this one.",
     R(L("f.devices_60m", "gte", 3), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("big transfers on device",
     "If this device was used for 2 or more transfers or MFS cash-outs of at least 10000 Taka in the 60 minutes "
     "before this one, decline it as mule activity and don't check any further rules.",
     R(L("f.dev_big_60m", "gte", 2), T("DECLINE", "MULE_ACTIVITY"), True)),
    ("senders, 15 min",
     "Decline it as mule activity, freeze the account and don't check any further rules when the number of different "
     "accounts that sent transfers to this payee account in the 15 minutes before this one, this transfer included, "
     "is 4 or more.",
     R(L("f.senders_15m", "gte", 4), T("DECLINE", "MULE_ACTIVITY", True), True)),
    ("bill payments, 20 min",
     "Hold it for the analysts with no fraud reason if this account made 5 or more bill payments in the 20 minutes "
     "before this one, and keep checking the rest.",
     R(L("f.bills_20m", "gte", 5), T("HOLD", "NONE"), False)),
    ("minutes since outgoing",
     "If the latest outgoing payment (a transfer, MFS cash-out, card payment or bill payment) from this account was "
     "2 minutes ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.mins_since_out", "lte", 2), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("confirmed fraud payee",
     "Decline it as mule activity and don't check any further rules when the payee has been confirmed as a fraudster "
     "by the bank's analysts.",
     R(L("counterparty.confirmed_fraud", "eq", True), T("DECLINE", "MULE_ACTIVITY"), True)),
    ("beneficiary added minutes",
     "Hold it for the analysts as a social engineering scam if this customer added this payee as a beneficiary 10 "
     "minutes ago or less, and keep checking the rest.",
     R(L("counterparty.mins_since_beneficiary_add", "lte", 10), T("HOLD", "SOCIAL_ENGINEERING_SCAM"), False)),
    ("hour and percent of average",
     "Hold it for the analysts as an account takeover when both the hour on a Dhaka clock when it happened is 2 or "
     "less and the amount as a percent of the customer's average monthly outgoing amount is 300 or more, and keep "
     "checking the rest.",
     R({"all": [L("txn.hour", "lte", 2), L("txn.amount_pct_of_monthly_avg", "gte", 300)]},
       T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("balance and rail",
     "Decline it as an account takeover and don't check any further rules if it is sent by RTGS and the amount is "
     "more than the number 90000 and the balance the customer could still spend before this event is 100000 Taka or "
     "less.",
     R({"all": [L("event.rail", "eq", "RTGS"), L("event.amount", "gt", 90000), L("account.balance", "lte", 100000)]},
       T("DECLINE", "ACCOUNT_TAKEOVER"), True)),
    ("any one of these: biller and entry mode",
     "Approve it with no fraud reason and keep checking the rest when any one of these is true: the bill category is "
     "one of these: \"ELECTRICITY\", \"GAS\", or the card was used at a point of sale.",
     R({"any": [L("event.biller_category", "in", ["ELECTRICITY", "GAS"]), L("event.entry_mode", "eq", "POS")]},
       T("APPROVE", "NONE"), False)),
    ("first seen date missing",
     "Hold it for the analysts as a social engineering scam and keep checking the rest when the date this customer "
     "first paid this payee is missing or null.",
     R(L("event.counterparty.first_seen", "is_missing", None), T("HOLD", "SOCIAL_ENGINEERING_SCAM"), False)),
    ("all of an empty list",
     "Approve it with no fraud reason and keep checking the rest when all of an empty list of conditions are met, "
     "which is always true.",
     R({"all": []}, T("APPROVE", "NONE"), False)),
    ("elderly and last memo",
     "If the customer is elderly and the memo of the latest earlier transfer from this account contains any of "
     "these, ignoring case: \"gift card\", \"OTP\", hold it for the analysts as a social engineering scam and keep "
     "checking the rest.",
     R({"all": [L("event.customer.segment", "eq", "ELDERLY"),
                L("f.last_memo", "contains_any", ["gift card", "OTP"])]},
       T("HOLD", "SOCIAL_ENGINEERING_SCAM"), False)),
    ("dormant: account age and inactivity",
     "Decline it as a dormant reactivation, freeze the account, and don't check any further rules when three things "
     "come together: the customer was last active 180 days ago or more, the account was opened 1000 days ago or "
     "more, and the amount is at least 40000 Taka.",
     R({"all": [L("event.customer.last_active_days", "gte", 180), L("event.customer.account_age_days", "gte", 1000),
                L("event.amount", "gte", 40000)]}, T("DECLINE", "DORMANT_REACTIVATION", True), True)),
]

# Paraphrases: hidden nights say the same rules in other words (RL 1.7).
DEV += [
    ("para: SIM swap, outcome first",
     "Hold it for the analysts as an account takeover and keep checking the rest whenever a SIM swap for this "
     "customer happened 30 minutes ago or less.",
     R(L("f.mins_since_sim_swap", "lte", 30), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("para: once that matches",
     "When the amount is at least 75000 Taka and the payee is one this customer has never paid before, decline it as "
     "an account takeover. Once that matches, don't check any further rules.",
     R({"all": [L("event.amount", "gte", 75000), L("counterparty.is_new", "eq", True)]},
       T("DECLINE", "ACCOUNT_TAKEOVER"), True)),
    ("para: then, freeze last",
     "If either the memo contains any of these, ignoring case: \"invest\", \"bonus\" or the payee has been confirmed "
     "as a fraudster, then decline it as a social engineering scam, freeze the account, and don't check any further "
     "rules.",
     R({"any": [L("event.memo", "contains_any", ["invest", "bonus"]), L("counterparty.confirmed_fraud", "eq", True)]},
       T("DECLINE", "SOCIAL_ENGINEERING_SCAM", True), True)),
    ("para: outgoing count 15, the same account",
     "Hold it for the analysts as mule activity if the same account made 6 or more outgoing payments (transfers, "
     "MFS cash-outs, card payments or bill payments) in the 15 minutes before this one, and keep checking the rest.",
     R(L("f.out_count_15m", "gte", 6), T("HOLD", "MULE_ACTIVITY"), False)),
    ("para: outgoing count 60",
     "Decline it as mule activity and don't check any further rules when this account made 10 or more outgoing "
     "payments (transfers, MFS cash-outs, card payments or bill payments) in the 60 minutes before this one.",
     R(L("f.out_cnt_60m", "gte", 10), T("DECLINE", "MULE_ACTIVITY"), True)),
    ("para: successful login minutes",
     "Hold it for the analysts as an account takeover when the customer's latest successful login was 5 minutes ago "
     "or less, and keep checking the rest.",
     R(L("f.mins_since_login", "lte", 5), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("para: failed login minutes",
     "If the customer's latest failed login was 10 minutes ago or less, hold it for the analysts as an account "
     "takeover and keep checking the rest.",
     R(L("f.mins_since_fail", "lte", 10), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
    ("para: neq rail and not over either",
     "Decline it as mule activity and don't check any further rules when the rail is something other than "
     "\"INTERNAL\" and it is not the case that either the customer is a business customer or the amount is less than "
     "1000 Taka.",
     R({"all": [L("event.rail", "neq", "INTERNAL"),
                {"not": {"any": [L("event.customer.segment", "eq", "BUSINESS"), L("event.amount", "lt", 1000)]}}]},
       T("DECLINE", "MULE_ACTIVITY"), True)),
    ("para: merchant category none of, online",
     "Hold it for the analysts as card testing and keep checking the rest if the card was used online and the "
     "merchant category is none of these: \"GROCERY\", \"PHARMACY\".",
     R({"all": [L("event.entry_mode", "eq", "ONLINE"),
                L("event.merchant.category", "not_in", ["GROCERY", "PHARMACY"])]}, T("HOLD", "CARD_TESTING"), False)),
    ("para: new-payee sum 90",
     "Decline it as an account takeover and don't check any further rules when the total of the transfers from this "
     "account to payees this customer had never paid before in the 90 minutes before this one is more than 150000 "
     "Taka.",
     R(L("f.out_new_sum_90m", "gt", 150000), T("DECLINE", "ACCOUNT_TAKEOVER"), True)),
    ("para: people on a device",
     "Hold it for the analysts as mule activity and keep checking the rest when 3 or more different customers used "
     "this device for logins or transfers in the 60 minutes before this one.",
     R(L("f.dev_people_60m", "gte", 3), T("HOLD", "MULE_ACTIVITY"), False)),
    ("para: customer sum of transfers and logins",
     "If the sum of the amounts of this customer's transfers or logins in the 60 minutes before this one is 80000 "
     "Taka or more, hold it for the analysts as an account takeover and keep checking the rest.",
     R(L("f.cust_amt_60m", "gte", 80000), T("HOLD", "ACCOUNT_TAKEOVER"), False)),
]
