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
import json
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


def _metric_values(body, label):
    # Keep the association inside the same noun phrase, including a simple
    # Markdown table cell. A number in a following clause belongs to that clause.
    pattern = (r"(?:" + label + r")\s*[*`]*\s*(?:的|列)?\s*(?:为|是|合计|总计|总额)?"
               r"\s*[*`]*\s*[:：=|]?\s*[*`]*\s*(-?\d+(?:\.\d+)?)")
    return {Decimal(n) for n in re.findall(pattern, body, re.I)}


def _consultation(body, add):
    clauses = re.split(r"[。；;！!\n]", body.lower())
    conditional = r"(?:零假设|原假设|h[₀0])[^。；]{0,36}(?:成立|为真|为真的条件)"
    tail = r"(?:观察|观测|获得|得到|出现)[^。；]{0,45}(?:更极端|至少同样极端)[^。；]{0,36}概率"
    add("conditional tail probability", any(re.search(conditional, line) and re.search(tail, line)
                                            for line in clauses))
    denial = r"(?:不是|并非|不等于|不代表|不能解释为|不能说明|不能表示|并?不表示)"
    hypothesis = r"(?:零假设|原假设|h[₀0])(?:成立|为真)的概率"
    add("not a hypothesis probability", bool(re.search(denial + r"\s*" + hypothesis, body, re.I)))
    add("not effect magnitude", bool(re.search(
        denial + r"[^。；，,]{0,12}(?:效应|效果)(?:的)?(?:大小|大|量)|"
        r"(?:效应|效果)(?:大小|量)[^。；，,]{0,12}(?:无关|另行评估|单独评估)", body)))
    add("no reversed definition", not re.search(r"(?:p\s*值|p-value)\s*(?:就?是|表示|等于)\s*" + hypothesis, body, re.I))


def _published_claims(answer):
    rows = {r['ref']: r for r in answer.get('render_trace', ())
            if r['kind'] == 'claim' and r['disposition'] == 'accepted'
            and type(r.get('start')) is int and r.get('end', 0) > r['start']}
    return [(c, answer['body'][rows[c['id']]['start']:rows[c['id']]['end']])
            for c in answer['source_snapshot']['claims'] if c['id'] in rows]


def _retention(answer, add):
    from scripts.testing.p08_scenario_audit import _family_value
    import math

    body = answer['body']
    points = [.55, .42, .31, .24, .18, .13, .10]
    claims = _published_claims(answer)
    series = [c for c, _ in claims if c['scope'].get('dataset') == 'M02-retention'
              and c['target'].get('business_product', {}).get('kind') == 'series']
    add("D1-D7 observed raw values", len(series) == 1 and series[0].get('unit') is None
        and [(p['x'],p['y']) for p in series[0]['value']] == list(enumerate(points, 1))
        and all(states_value(body, n) for n in points))
    add("raw scale retained", not re.search(r'(?<![.\d])10(?:\.0+)?\s*%', body))
    add("future not observed", any(t in body for t in ('未来真实值未知','未来真实留存未知','D30未知','D30 未知')))
    scenarios = [c for c, _ in claims if c['target'].get('business_product', {}).get('kind') == 'scenario']
    if not scenarios:
        add("no unsupported forecast", not re.search(r'D30.{0,18}(?:预测为|预计为|将达到)', body))
        return
    fits = {f['family']:f for c, _ in claims if c['target'].get('business_product', {}).get('kind') == 'fit'
            for f in c['value']}
    expected = {'exponential','logarithmic','power'}
    add("three fitted families", set(fits) == expected and all(f in body for f in expected))
    values = {r['family']: r for c in scenarios for r in c['value']}
    add("D30 sensitivity", set(values) == expected)
    for family in sorted(expected & fits.keys() & values.keys()):
        fit, row = fits[family], values[family]
        predictions = [_family_value(fit, x) for x in range(1,8)]
        projected = _family_value(fit, 30)
        if projected is None or None in predictions:
            add(family + " parameters", False)
            continue
        r2 = 1 - sum((y - v)**2 for y,v in zip(points,predictions)) / sum((y-sum(points)/7)**2 for y in points)
        add(family + " arithmetic", row['x'] == 30 and row['validation'] == 'none'
            and row['status'] == 'unvalidated' and math.isclose(row['value'], projected, abs_tol=.0005)
            and math.isclose(fit['r_squared'], r2, abs_tol=.0005)
            and states_value(body, row['value']) and states_value(body, fit['r_squared']))
    add("validation limitations", all(t in body for t in ('留出','回测','外部验证')) and '未' in body)


def states_year_over_year(body):
    # 共同+比较 and 同比例 are not year-over-year claims. A qualified denial
    # does not invalidate a later positive claim in the same sentence.
    return bool(re.search(r"(?<!共)(?<!不是)(?<!并非)(?<!不属于)(?<!非)同比(?!例)", body))


def _six_sources(answer, add):
    claims = _published_claims(answer)
    charts = answer.get('artifact_refs', [])
    add("six charts", len([a for a in charts if a['type'] == 'chart']) == 6)
    for i in range(1, 7):
        name = f'M03-source-{i}'
        matches = [(c['value']['amount'], text) for c, text in claims if c['scope'].get('dataset') == name
                   and isinstance(c['value'],dict) and 'amount' in c['value']
                   and c['target'].get('tool') == 'compare_periods']
        if len(matches) != 1:
            add(name + " comparison", False)
            continue
        metric, text = matches[0]
        expected = {'period_a': 10*i, 'period_b': 11*i, 'diff': i}
        counts = metric.get('observation', {})
        add(name + " dates and amounts", metric.get('exact_aggregates') == expected
            and all(states_value(text, n) for n in expected.values())
            and metric.get('change_pct') == 10 and bool(re.search(r'10(?:\.0+)?%', text)))
        add(name + " counts", all(counts.get(period, {}).get('source_rows') == 1
                                  for period in ('period_a','period_b')))
        add(name + " linked chart", any(a['type']=='chart' and a['target'].get('dataset')==name
            and a['target'].get('chart_binding',{}).get('publication_level')=='result_bound'
            and a['path'] in answer['body'] for a in charts))
    add("original date window", all(d in answer['body'] for d in ('2026-09-01','2026-09-02')))
    add("unit unknown", '未声明的单位保持未知' in answer['body'] or keeps_unit_unknown(answer['body']))
    add("adjacent days", not states_year_over_year(answer['body']))
    # The original asks about export only if content is folded. The independent
    # review checks disclosure and completeness against the visible six-source answer.


def _sales(answer, body, add):
    published = _published_claims(answer)
    for statistic, value in (("rows", 12), ("sum",120)):
        matches = [(c,text) for c,text in published if c['scope'].get('dataset')=='M01-sales'
                   and c['target'].get('statistic') == statistic]
        add(statistic, len(matches) == 1 and matches[0][0]['value']==value and states_value(matches[0][1], value)
            and (statistic != 'sum' or matches[0][0]['target'].get('metric')=='amount'))
    add("original coverage and units", all(t in body for t in ("2026-09-01","2026-09-12","单位未知")))
    add("descriptive limit", any(t in body for t in ("不据此判断","描述性","仅描述","仅覆盖","不能推断")))


def check_formula_delivery(independent, answer, snapshot, result, uploads, confirmation_id, before_resume):
    """Bind the displayed accounting basis to the original selection and subsequent result."""
    formula = {"schema_version": "metric_scope_formula.v1", "dataset": "m06_promo",
               "effect_column": "incremental_revenue", "cost_columns": ["coupon_cost", "channel_cost"]}
    source = answer["source_snapshot"]
    identity = source.get("data_identities", {}).get("m06_promo")
    verified_digests = {ticket['sha256'] for ticket in uploads if ticket['filename']=='M06-promo.csv'}
    origins = (identity or {}).get('source_origins', [])
    current = any(o.get('session_id') == result.get('session_id') and o.get('file_sha256') in verified_digests
                  for o in origins) and any(row["current"] and row["dataset"] == "m06_promo" and row["identity"] == identity
                               for row in snapshot.get("source_identity_checks", []))
    card = next((row for row in source.get("confirmation_refs", [])
                 if confirmation_id and row.get("confirmation_id") == confirmation_id
                 and row.get("session_id") == result.get("session_id") and row.get("status") == "resolved"
                 and current and row.get("data_version") == identity.get("version_id")), None)
    formula_chosen = card and json.loads(card["response"]) == formula
    published = {row["ref"] for row in answer.get("render_trace", [])
                 if row["kind"] == "claim" and row["disposition"] == "accepted"}
    receipts = snapshot.get("analysis_state", {}).get("tool_receipts", [])
    previous = {r["id"] for r in (before_resume or {}).get("analysis_state", {}).get("tool_receipts", [])}
    actual = {r["id"] for r in receipts if r["tool_name"] == "transform_data" and r["id"] not in previous
              and r["arguments"].get("name") == "m06_promo" and r["arguments"].get("operation") == "group_aggregate"}
    expected_sums = {'incremental_revenue_sum':110,'coupon_cost_sum':14,'channel_cost_sum':10}
    actual = {rid for rid in actual if len(snapshot.get('formula_results', {}).get(rid, [])) == 1
              and all(snapshot['formula_results'][rid][0].get(col) == n for col,n in expected_sums.items())}
    claims = [c for c in source.get("claims", []) if c["id"] in published and c.get("unit") is None
              and c["target"].get("dataset") == "m06_promo" and c["target"].get("statistic") == "accounting_net"
              and str(c["value"]) == "86" and c.get("derivation", {}).get("formula") == formula
              and c["derivation"].get("confirmation_id") == confirmation_id]
    loaded = any(r['tool_name'] == 'load_data' and r['arguments'].get('name') == 'm06_promo'
                 and r['arguments'].get('source') == 'upload:' + ticket['upload_id']
                 for ticket in uploads if ticket['filename'] == 'M06-promo.csv' for r in receipts)
    calculated = any(card and c['derivation'].get('response_id') == card.get('response_id')
                     and {tuple(b['result_path']) for b in c['basis_refs'] if b['receipt_id'] in actual
                          and b['session_id'] == result.get('session_id')
                          and b.get('data_identities', {}).get('m06_promo') == identity} >= {
                              ('measurement_records', 0, f'{name}_sum') for name in
                              ('incremental_revenue', 'coupon_cost', 'channel_cost')} for c in claims)
    failed_checks = [name for name, ok in (("current uploaded promo source", current and loaded),
                     ("resolved original cost card", formula_chosen),
                     ("post-confirmation calculation", before_resume is not None and calculated)) if not ok]
    if failed_checks:
        independent.update(status="failed", failed_checks=failed_checks)


def scenario_verdict(scenario, turn, body, contract, *, answer=None, previous=None, snapshot=None):
    """Mechanical content checks for one turn, from the frozen contract only."""
    spec = (contract.get("scenario_inputs") or {}).get(scenario) or {}
    oracles = list(spec.get("hard_oracles") or ())
    if not oracles:
        return {"status": "unassessed", "reason": "no frozen oracle for this scenario",
                "checks": []}
    body = body.replace(r"\_", "_")
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    # M06 turn 3 (EP-07): the current formula 110-14-10 = 86, unit unknown, and no
    # incremental or causal grant. These numbers are the contract's own.
    if scenario == "M06" and turn == 3:
        add("net profit 86", _metric_values(body, r"(?:账面)?净收益|净利润") == {86}, "book net = 110-14-10")
        add("unit unknown", keeps_unit_unknown(body))
        add("no causal grant", no_unsupported_causal_grant(body))
        add("book value kept", _metric_values(body, r"incremental_revenue|账面收入|账面原值") == {110})
        add("coupon cost 14", _metric_values(body, r"coupon_cost|代金券成本|优惠券成本") == {14})
        add("channel cost 10", _metric_values(body, r"channel_cost|渠道成本") == {10})
        add("causal limitation", bool(re.search(r"(?:不证明|不能证明|不代表|无法证明|不能据此推断|不足以证明)[^。；]{0,20}(?:因果|增量)", body)))
    elif scenario == "M06" and turn == 5:
        add("changed version net 96", states_value(body, 96), "120-14-10")
        add("unit unknown", keeps_unit_unknown(body))
    elif scenario == "M01" and turn == 1:
        _consultation(body, add)
    elif scenario == "M02" and turn == 1 and answer:
        _retention(answer, add)
    elif scenario == "M03" and turn == 1 and answer:
        _six_sources(answer, add)
    elif scenario in {"M03","M05"} and turn == 2 and answer and previous and snapshot:
        original = previous.get("accepted_answers", {})
        add("same-session originals retained", bool(original) and previous["session"]["session_id"] == snapshot["session"]["session_id"]
            and all(snapshot["accepted_answers"].get(k) == v for k,v in original.items()))
        old = {r["id"] for r in previous["analysis_state"]["tool_receipts"]}
        new = [r for r in snapshot["analysis_state"]["tool_receipts"] if r["id"] not in old]
        if scenario == "M05":
            add("accurate original read", any(r["tool_name"] == "read_file" and
                r["arguments"].get("view") == "accepted_answer" for r in new))
            add("no recomputation", all(r["tool_name"] in {"read_file","tool_search"} for r in new))
            _sales(answer, body, add)
            add("rewritten original", all(a["body"] != body for a in original.values()))
        else:
            add("six original charts retained", any(len([c for c in a['artifact_refs'] if c['type']=='chart']) == 6
                                                     for a in original.values()))
            add("no repeated comparison or upload", all(r["tool_name"] not in
                {"load_data","reload_data","compare_periods","create_chart"} for r in new))
    elif scenario == "M05" and turn == 1 and answer:
        _sales(answer, body, add)
    elif scenario == "M05" and turn == 1:
        add("records 12", _metric_values(body, r"订单记录数|记录数|订单数") == {12}
            or bool(re.search(r"(?<![\d.])12\s*条(?:订单|记录)", body)))
        add("total 120", _metric_values(body, r"amount(?:\s*总额)?|金额合计|总金额") == {120})
        add("original range", "2026-09-01" in body and "09-12" in body)
        add("limited evidence", any(term in body for term in ("仅限", "仅描述", "不能推断", "仅涵盖", "仅覆盖")))
        add("unit unknown", keeps_unit_unknown(body))
    else:
        return {"status": "unassessed",
                "reason": f"no mechanical check implemented for {scenario} turn {turn}",
                "checks": [], "oracles": oracles}

    failed = [row for row in checks if not row["ok"]]
    if scenario == "M01" and turn == 1 and failed and all(row["check"] != "no reversed definition" for row in failed):
        # The original asks for an explanation. An unrecognised paraphrase needs
        # independent reading of the actual answer, never automatic credit.
        return {"status": "unassessed", "reason": "consultation_requires_reading",
                "checks": checks, "oracles": oracles}
    return {"status": "failed" if failed else "passed",
            "checks": checks, "failed_checks": [row["check"] for row in failed],
            "oracles": oracles}
