"""Development texts for the offline grammar: written to RL 1.7, labelled by hand.
None of them is a hidden-night text. Add a text here before teaching the grammar a new form."""


def L(fact, op, value):
    return {"fact": fact, "op": op, "value": value}


def T(decision, reason, freeze=False):
    return {"decision": decision, "reason": reason, "freeze": freeze}


DEV = []
