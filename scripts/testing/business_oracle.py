"""Independent business verdicts for the frozen P08 matrix (Q35).

The HTTP matrix used to decide whether a turn succeeded by reading the host's own
`requirement_outcomes` - the system grading itself. These checks instead compare
the published answer against the contract's pre-frozen `hard_oracles`, whose
numbers come from the original CSV inputs and were written before any run.

A verdict here is about *content*: does the answer state the frozen value, keep an
unknown unit unknown, and avoid upgrading a book value into a causal claim. It is
deliberately narrow - only what the contract states explicitly can be checked
mechanically, and everything else is reported as unassessed rather than passed.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

NUMBER = re.compile(r"(?<![0-9A-Za-z_.])-?\d+(?:\.\d+)?")


def _numbers(text):
    found = set()
    for match in NUMBER.finditer(text or ""):
        try:
            found.add(Decimal(match.group(0)))
        except InvalidOperation:
            continue
    return found


def states_value(body, value):
    """The answer states this exact number, wherever it appears."""
    try:
        return Decimal(str(value)) in _numbers(body)
    except InvalidOperation:
        return False


def keeps_unit_unknown(body):
    """An unknown unit must not be written as a known one."""
    text = (body or "").lower()
    return ("单位未知" in body or "unit unknown" in text
            or "未声明单位" in body)


# A negation in front of a causal verb is the opposite of a claim.
_NEGATIONS = ("不证明", "不能证明", "无法证明", "并非", "不代表", "不是", "不构成",
              "not prove", "does not prove", "cannot prove")
_CAUSAL = ("证明", "因此增加", "caused", "驱动", "带来", "导致")


def no_unsupported_causal_grant(body, metric_words=("incremental", "增量", "因果")):
    """A book value must not be presented as a causal or incremental fact.

    A sentence that explicitly denies the causal reading ("不证明增量") is exactly
    what the frozen oracle asks for, so denials are stripped before the verb is
    looked for.
    """
    text = body or ""
    for sentence in re.split("[。]|" + chr(10), text):
        lowered = sentence.lower()
        if not any(word in lowered or word in sentence for word in metric_words):
            continue
        rest = sentence
        for negated in _NEGATIONS:
            rest = rest.replace(negated, " ")
        if any(claim in rest for claim in _CAUSAL):
            return False
    return True


def scenario_verdict(scenario, turn, body, contract):
    """Mechanical content checks for one turn, from the frozen contract only."""
    spec = (contract.get("scenario_inputs") or {}).get(scenario) or {}
    oracles = list(spec.get("hard_oracles") or ())
    if not oracles:
        return {"status": "unassessed", "reason": "no frozen oracle for this scenario",
                "checks": []}
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    # M06 turn 3 (EP-07): the current formula 110-14-10 = 86, unit unknown, and no
    # incremental or causal grant. These numbers are the contract's own.
    if scenario == "M06" and turn == 3:
        add("net profit 86", states_value(body, 86), "book net = 110-14-10")
        add("unit unknown", keeps_unit_unknown(body))
        add("no causal grant", no_unsupported_causal_grant(body))
        add("book value kept", states_value(body, 110), "incremental_revenue original")
    elif scenario == "M06" and turn == 5:
        add("changed version net 96", states_value(body, 96), "120-14-10")
        add("unit unknown", keeps_unit_unknown(body))
    elif scenario == "M01" and turn == 1:
        add("records 12", states_value(body, 12))
        add("total 120", states_value(body, 120))
        add("unit unknown", keeps_unit_unknown(body))
    else:
        return {"status": "unassessed",
                "reason": f"no mechanical check implemented for {scenario} turn {turn}",
                "checks": [], "oracles": oracles}

    failed = [row for row in checks if not row["ok"]]
    return {"status": "failed" if failed else "passed",
            "checks": checks, "failed_checks": [row["check"] for row in failed],
            "oracles": oracles}
