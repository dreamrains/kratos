"""P0-3 objective scenario auditor: deterministic five-dimension verdicts.

Reads only persisted artifacts (session dirs, provider ledger, reports).
Blocking checks are closed-class (protocol states, artifact presence, receipt
arithmetic); open-class semantics are advisory only. Numeric answer coverage
requires a separate per-turn receipt/claim oracle and is explicitly unassessed
until that oracle is supplied; prose token presence is not a numeric binding.
Every mechanical oracle cites the plan principle it enforces so oracle drift
from the approved principles is detectable (``oracle_contract_is_consistent``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
from pathlib import Path

try:
    from scripts.testing.run_p08_real_matrix import scenario_ledger, original_turns
except ModuleNotFoundError as exc:
    if exc.name != 'scripts':
        raise
    from run_p08_real_matrix import scenario_ledger, original_turns

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from data_agent.session.history import load_canonical_history, read_session_metadata
from data_agent.session.run_state import read_archived_run, read_durable_run

# Scenario prompt prefixes (mirrors scripts/testing/p08_real_matrix_contract.json;
# the contract file is authoritative when present, these are the offline default).
SCENARIO_PROMPT_PREFIXES = {
    "M01": "请分析当前上传的销售订单数据",
    "M02": "请计算并解释 D1 至 D7 留存",
    "M03": "请分别比较当前六个来源",
    "M04": "请基于当前 v1 数据提出并检验",
    "M05": "请先基于当前订单给出一份证据受限的事实摘要",
    "M06": "请分析名为 missing_orders 的数据集",
}

DEFAULT_ACTIONS = {
    "M01": ["refresh"],
    "M02": ["refresh"],
    "M03": ["compact_context", "refresh"],
    "M04": ["inspect_evidence", "refresh"],
    "M05": ["refresh"],
    "M06": ["refresh"],
}

# Only M06 is authorized to suspend on a real business-scope confirmation
# (frozen operator protocol; IC principle 2: business ambiguity is specific).
AUTHORIZED_CONFIRMATION_TYPES = {
    "M01": set(),
    "M02": set(),
    "M03": set(),
    "M04": set(),
    "M05": set(),
    "M06": {"metric_definition", "business_scope", "cost_scope", "decision"},
}

HOST_DEADLINE_SECONDS = 120.0
DEADLINE_SLACK_SECONDS = 5.0

# ---------------------------------------------------------------------------
# Mechanical oracle registry: each entry cites the plan principle it enforces.
#   principle ids: VP=2026-09-06 value-preservation plan (§4.1 principles / G-goals),
#   IC=2026-09-07 intent-clarification plan (§3 principles),
#   CP=2026-09-08 answer-content plan (CR-goals / §5-§6).
# ---------------------------------------------------------------------------
MECHANICAL_ORACLES: list[dict] = [
    {"id": "run_state_terminal_unique", "scenario": "*", "dim": "execution", "blocking": True,
     "principle": "VP-G6(能力不回退)/P08验收§15(终态唯一)", "type": "run_state"},
    {"id": "run_state_completed", "scenario": "*", "dim": "execution", "blocking": True,
     "principle": "VP-P8-四维契约(执行与生命周期:product_failed)/VP-G6", "type": "run_state"},
    {"id": "matrix_turn_outcomes", "scenario": "*", "dim": "execution", "blocking": True,
     "principle": "VP-G6(多轮逐轮终态)/P08验收§15(同会话链与单终态)", "type": "run_state"},
    {"id": "tool_pairing_closed", "scenario": "*", "dim": "execution", "blocking": True,
     "principle": "VP-G6(工具协议完整)/IC-§7(事件完整性)", "type": "pairing"},
    {"id": "confirmations_authorized", "scenario": "*", "dim": "execution", "blocking": True,
     "principle": "IC-3.1(方法不是确认理由)/IC-3.8(技术字段不进入用户负担)", "type": "confirmations"},
    {"id": "ledger_closed", "scenario": "*", "dim": "execution", "blocking": True,
     "principle": "VP-P8-12.1(调用核算完整性)", "type": "ledger"},
    {"id": "ledger_max_duration", "scenario": "*", "dim": "execution", "blocking": True,
     "principle": "VP-G6(宿主 deadline 生效)", "type": "ledger"},
    {"id": "extrapolated_value_receipt_bound", "scenario": "*", "dim": "evidence", "blocking": True,
     "principle": "VP-4.1(允许标注的待验证解释,禁止无依据外推)", "type": "extrapolation"},
    {"id": "yoy_requires_crossyear_receipt", "scenario": "*", "dim": "evidence", "blocking": True,
     "principle": "VP-4.1(口径正确)/CP-CR04", "type": "yoy"},
    # Open-class semantics: advisory only (CP-§5: 规则不能可靠判定的语义不伪精确).
    {"id": "unit_drift_advisory", "scenario": "*", "dim": "value", "blocking": False,
     "principle": "CP-§5(unknown 不得写成已知)/CP-§6(避免过度保守)", "type": "advisory_unit"},
    {"id": "origin_lean_advisory", "scenario": "*", "dim": "value", "blocking": False,
     "principle": "VP-4.1(来源断言需依据)/CP-§6(区分 invalid 与 unassessed)", "type": "advisory_origin"},
    {"id": "single_next_step_advisory", "scenario": "*", "dim": "value", "blocking": False,
     "principle": "CP-§5(条件式建议而非排他式单一路径)", "type": "advisory_next_step"},
]

_KNOWN_CHECK_TYPES = {
    "run_state", "pairing", "confirmations", "ledger", "export",
    "tasks", "extrapolation", "yoy", "advisory_unit", "advisory_origin",
    "advisory_next_step",
}
_KNOWN_DIMS = {"execution", "evidence", "value", "transfer", "declaration"}


def oracle_contract_is_consistent() -> list[str]:
    """Validate that every mechanical oracle cites a principle and known fields."""
    problems: list[str] = []
    ids: set[str] = set()
    for entry in MECHANICAL_ORACLES:
        eid = entry.get("id")
        if not eid:
            problems.append("oracle without id")
            continue
        if eid in ids:
            problems.append(f"duplicate oracle id {eid}")
        ids.add(eid)
        if not str(entry.get("principle") or "").strip():
            problems.append(f"{eid}: principle citation missing")
        if entry.get("dim") not in _KNOWN_DIMS:
            problems.append(f"{eid}: unknown dimension {entry.get('dim')!r}")
        if entry.get("type") not in _KNOWN_CHECK_TYPES:
            problems.append(f"{eid}: unknown check type {entry.get('type')!r}")
        if not isinstance(entry.get("blocking"), bool):
            problems.append(f"{eid}: blocking must be boolean")
    return problems


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _final_assistant_text(messages: list) -> str:
    texts = [
        str(m.get("content") or "")
        for m in messages
        if isinstance(m, dict) and m.get("role") == "assistant" and str(m.get("content") or "").strip()
    ]
    return texts[-1] if texts else ""


def _all_assistant_text(messages: list) -> str:
    return "\n".join(
        str(m.get("content") or "")
        for m in messages
        if isinstance(m, dict) and m.get("role") == "assistant"
    )


def _detect_scenario(summary: str) -> str | None:
    text = str(summary or "")
    for scenario, prefix in SCENARIO_PROMPT_PREFIXES.items():
        if text.startswith(prefix[:12]):
            return scenario
    return None


def _detect_scenario_from(sdir: Path) -> str | None:
    """Map a session to its scenario, surviving context compression.

    After mid-session compaction the meta summary AND the original user prompt
    are replaced by a structured digest.  Fall back to the closed-class anchor
    that compaction cannot rewrite: the uploaded fixture filenames recorded in
    the session's upload tickets.  Only fixture prefixes that map to exactly
    one scenario are authoritative (M01-sales is shared by M01/M05/M06 and
    therefore never decides alone).
    """
    meta = read_session_metadata(sdir.name, sessions_root=sdir.parent)
    scenario = _detect_scenario(meta.get("summary") or "")
    if scenario is not None:
        return scenario
    messages = load_canonical_history(sdir.name, sessions_root=sdir.parent).messages
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "user":
            scenario = _detect_scenario(str(m.get("content") or ""))
            if scenario is not None:
                return scenario
    fixture_scenarios: set[str] = set()
    uploads = sdir / "uploads"
    if uploads.exists():
        for ticket in sorted(uploads.iterdir()):
            record = _read_json(ticket / "upload.json") or {}
            filename = str(record.get("filename") or "")
            for candidate, prefix in {
                "M02": "M02-retention", "M03": "M03-source", "M04": "M04-hyp",
            }.items():
                if filename.startswith(prefix):
                    fixture_scenarios.add(candidate)
    if len(fixture_scenarios) == 1:
        return fixture_scenarios.pop()
    return None


def _confirmation_is_authorized(record: dict, scenario: str) -> bool:
    """Audit M06's exact formula alternatives and the archived cost-scope card."""
    if record.get('source') == 'host_measurement_mapping.v1':
        if scenario != 'M06' or record.get('answer_mode') != 'single_select':
            return False
        params = record.get('resolution_params')
        continuation = record.get('continuation_context')
        if not isinstance(params, dict) or not isinstance(continuation, dict):
            return False
        mapping = params.get('measurement_mapping') or {}
        request_id = continuation.get('request_id')
        cost_scopes = [['coupon_cost'], ['coupon_cost', 'channel_cost']]
        if (params.get('decision_kind') != 'metric_definition' or not request_id
                or mapping != {'dataset': 'm06_promo', 'column': 'incremental_revenue',
                               'source_message_ref': request_id, 'exact_span': '账面净收益',
                               'cost_scopes': cost_scopes}):
            return False
        try:
            options = [item['value'] for item in record.get('options', [])]
            formulas = [json.loads(value) for value in options if value != 'unconfirmed']
        except (KeyError, TypeError, ValueError):
            return False
        return options.count('unconfirmed') == 1 and formulas == [
            {'dataset': 'm06_promo', 'effect_column': 'incremental_revenue',
             'cost_columns': costs, 'schema_version': 'metric_scope_formula.v1'} for costs in cost_scopes]
    if scenario == "M06" and "成本口径" in str(record.get("question") or ""):
        return True
    ctype = str(record.get("confirmation_type") or "")
    return ctype in AUTHORIZED_CONFIRMATION_TYPES.get(scenario, set())


def _check(passed: bool, check_id: str, detail: str, blocking: bool, dim: str, principle: str) -> dict:
    return {
        "check": check_id,
        "passed": bool(passed),
        "blocking": blocking,
        "dim": dim,
        "principle": principle,
        "detail": detail,
    }


def _oracle_meta(check_id: str) -> dict:
    for entry in MECHANICAL_ORACLES:
        if entry["id"] == check_id:
            return entry
    raise KeyError(check_id)


def _http_turn_outcome_check(run_dir: Path) -> dict | None:
    """Use the frozen HTTP turn record; final session state can hide earlier failures."""
    path = run_dir / "http-matrix.jsonl"
    if not path.exists():
        return None
    freeze = _read_json(run_dir / "freeze.json")
    if not isinstance(freeze, dict):
        o = _oracle_meta("matrix_turn_outcomes")
        return _check(False, o["id"], "HTTP turn record has no readable freeze",
                      o["blocking"], o["dim"], o["principle"])
    expected = {
        (str(scenario), index)
        for scenario in freeze.get("execution_scope",freeze.get("matrix", []))
        for index, _prompt in original_turns(freeze["scenario_inputs"][scenario])
    }
    observed: dict[tuple[str, int], list[dict]] = {}
    resumes: list[dict] = []
    assessments = {}
    publications = {}
    visual = {}
    malformed = 0
    last_turn = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if isinstance(row, dict) and row.get('action') == 'turn_publication_assessment':
            assessments.setdefault((row.get('scenario'),row.get('turn')), []).append(row)
        if isinstance(row, dict) and row.get('action') == 'current_publication_evidence':
            publications.setdefault((row['scenario'], row['turn']), []).append(row)
        if isinstance(row, dict) and row.get('action') == 'visual_checkpoint_result':
            visual.setdefault((row['scenario'], row['checkpoint']), []).append(row)
        if not isinstance(row,dict) or row.get("action") or "terminal" not in row:
            continue
        if type(row.get("turn")) is not int:
            if row.get("turn") == "resume":
                row.setdefault("parent_turn",last_turn.get((row.get("scenario"),row.get("session_id"))))
                resumes.append(row)
            continue
        key = (str(row.get("scenario") or ""), row["turn"])
        last_turn[(row.get("scenario"),row.get("session_id"))]=row["turn"]
        observed.setdefault(key, []).append(row)
    failures = [] if expected else ["freeze has no expected turns"]
    for scenario, index in sorted(expected | set(observed)):
        rows = observed.get((scenario, index), [])
        if (scenario, index) not in expected or len(rows) != 1:
            failures.append(f"{scenario}/{index}: expected one frozen turn, got {len(rows)}")
            continue
        row = rows[0]
        if freeze.get('turn_selection'):
            judged = assessments.get((scenario, index), [])
            try:
                source, = publications[(scenario, index)]
                receipt_row, = visual[(scenario, f'publication:{index}')]
                receipt_path = (run_dir / receipt_row['evidence_path']).resolve()
                if not receipt_path.is_relative_to(run_dir.resolve()):
                    raise ValueError("outside run")
                raw = receipt_path.read_bytes()
                receipt = json.loads(raw)
                if ('sha256:' + hashlib.sha256(raw).hexdigest() != receipt_row['evidence_sha256']
                        or receipt['session_id'] != row['session_id'] or source['session_id'] != row['session_id']
                        or receipt['scenario'] != scenario or receipt['checkpoint'] != f'publication:{index}'
                        or receipt['status'] != receipt_row['visual_status']):
                    raise ValueError("receipt identity mismatch")
                verify_visual_evidence(run_dir, receipt, freeze['operator_protocol'], [])
                review = independent_publication(run_dir, receipt, freeze['operator_protocol'], source)
                if (source.get("independent_business", {}).get("status") != "passed"
                        and not _consultation_needs_reading(source)):
                    raise ValueError("mechanical facts have not qualified")
                if (len(judged) != 1 or review['status'] != 'passed'
                        or any(judged[0].get(k) != value for k, value in review.items())
                        or any(judged[0].get(k) != source[k] for k in ('answer_id', 'reply_id', 'body'))):
                    raise ValueError("business judgement missing or changed")
            except (ValueError, TypeError, KeyError, OSError) as exc:
                failures.append(f'{scenario}/{index}: independent review: {exc}')
            if not (len(judged) == 1 and judged[0].get('session_id') == row.get('session_id')
                    and judged[0].get('reply_id') and judged[0].get('answer_id') and judged[0].get('body')
                    and judged[0].get('status') == 'passed'
                    and judged[0].get('qualified_delivery_ms') is not None):
                failures.append(f'{scenario}/{index}: independently qualified delivery missing')
        terminal = str(row.get("terminal") or "")
        durable = row.get("run_state") or {}
        confirmations=(freeze.get("scenario_inputs",{}).get(scenario) or {}).get("confirmations",{})
        # Read-only compatibility for original v3 M06 turn2 contracts.
        authorized = str(index) in confirmations or not confirmations and scenario == "M06" and index == 2
        expected_resume = authorized and terminal == "suspended"
        if (not row.get("session_id") or terminal not in ({"completed", "suspended"} if expected_resume else {"completed"})
                or durable.get("status") != terminal
                or str(durable.get("session_id") or "") != row["session_id"]):
            failures.append(f"{scenario}/{index}: terminal={terminal or 'missing'}, durable={durable.get('status')}")
        if authorized and not expected_resume:
            failures.append(f"{scenario}/{index}: required confirmation missing")
        if expected_resume:
            matched = [item for item in resumes if item.get("scenario") == scenario
                       and item.get("session_id") == row["session_id"] and item.get("parent_turn")==index]
            if (len(matched) != 1 or matched[0].get("terminal") != "completed"
                    or (matched[0].get("run_state") or {}).get("status") != "completed"):
                failures.append(f"{scenario}/{index}: cost-scope resume not completed")
    if any(not any(item.get("scenario")==scenario and item.get("parent_turn")==index
                   and len(rows)==1 and rows[0].get("terminal")=="suspended"
                   for (scenario,index),rows in observed.items()) for item in resumes):
        failures.append("unexpected_resume")
    if malformed:
        failures.append(f"malformed_http_rows={malformed}")
    o = _oracle_meta("matrix_turn_outcomes")
    return _check(not failures, o["id"],
                  f"expected_turns={len(expected)}; failures={failures}",
                  o["blocking"], o["dim"], o["principle"])


# ---------------------------------------------------------------------------
# per-session checks
# ---------------------------------------------------------------------------

_ADVISORY_UNIT = re.compile(r"\d\s*(?:块钱|块)|(?:升级|换算)成?\s*(?:元|块)")
_ADVISORY_ORIGIN = re.compile(
    r"(?:像是|更像|疑似|极可能|大概率|更可能)[^。；;\n]{0,16}(?:样例|占位|模板|测试数据|构造|合成)", re.I
)
_SINGLE_NEXT_STEP = re.compile(
    r"唯一(?:的)?(?:下一步|选项|路径|办法|出路|行动|动作)|"
    r"下一步[（(]单一动作[）)]|"
    r"只有(?:一条|一个)(?:路|途径|选项|下一步|办法)",
    re.I,
)
_UNCERTAINTY_ESCAPE = re.compile(
    r"未知|不能|无法|非观测|未观测|情景|假设|待确认|未验证|不是预测", re.I
)
_D_TOKEN = re.compile(r"(?<![A-Za-z0-9])D(\d+)")
_PCT = re.compile(r"([-+]?\d+(?:\.\d+)?)\s*%")


def _find_curve_receipt(tool_outputs_dir: Path) -> dict | None:
    if not tool_outputs_dir.exists():
        return None
    for path in sorted(tool_outputs_dir.glob("*.json")):
        data = _read_json(path)
        if not isinstance(data, dict):
            continue

        def walk(node):
            if isinstance(node, dict):
                if isinstance(node.get("fits"), list) and isinstance(node.get("points"), list):
                    return node
                for value in node.values():
                    found = walk(value)
                    if found is not None:
                        return found
            elif isinstance(node, list):
                for value in node:
                    found = walk(value)
                    if found is not None:
                        return found
            return None

        found = walk(data)
        if found is not None:
            return found
    return None


def _find_compare_periods_receipts(tool_outputs_dir: Path) -> list[dict]:
    """All compare_periods receipts (period_a/period_b carrying date ranges)."""
    receipts: list[dict] = []
    if not tool_outputs_dir.exists():
        return receipts
    for path in sorted(tool_outputs_dir.glob("*.json")):
        data = _read_json(path)
        if not isinstance(data, dict):
            continue

        def walk(node):
            if isinstance(node, dict):
                pa, pb = node.get("period_a"), node.get("period_b")
                if (
                    isinstance(pa, dict) and isinstance(pb, dict)
                    and isinstance(pa.get("range"), list) and isinstance(pb.get("range"), list)
                ):
                    receipts.append(node)
                    return
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(data)
    return receipts


def _receipt_is_cross_year(receipt: dict) -> bool:
    """P1-6：跨年判定只认回执里的结构化日期范围，不挖散文年份。"""
    from datetime import date as _date

    starts = []
    for key in ("period_a", "period_b"):
        raw = (receipt.get(key) or {}).get("range") or []
        if len(raw) < 2:
            return False
        try:
            starts.append(_date.fromisoformat(str(raw[0])[:10]))
        except ValueError:
            return False
    left, right = starts
    return left.month == right.month and left.day == right.day and left.year != right.year


def _family_value(fit: dict, x: float) -> float | None:
    params = fit.get("parameters") or {}
    try:
        family = fit.get("family")
        if family == "power":
            return float(params["a"]) * x ** float(params["b"])
        if family == "exponential":
            return float(params["a"]) * math.exp(float(params["b"]) * x)
        if family == "logarithmic":
            return float(params["a"]) + float(params["b"]) * math.log(x)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return None




def audit_session(sdir: Path, scenario: str, actions: list[str] | None = None) -> dict:
    actions = list(actions if actions is not None else DEFAULT_ACTIONS.get(scenario, []))
    checks: list[dict] = []

    run_state = read_durable_run(sdir.name, sessions_root=sdir.parent) or read_archived_run(sdir.name, sessions_root=sdir.parent)
    meta = read_session_metadata(sdir.name, sessions_root=sdir.parent)
    messages = load_canonical_history(sdir.name, sessions_root=sdir.parent).messages
    final_text = _final_assistant_text(messages)
    all_text = _all_assistant_text(messages)

    # 1. run_state terminal & unique (blocking)
    o = _oracle_meta("run_state_terminal_unique")
    status = str(run_state.get("status") or "")
    terminal_ok = status in {"completed", "failed"} and bool(run_state.get("turn_id"))
    checks.append(_check(terminal_ok, o["id"], f"status={status!r}", o["blocking"], o["dim"], o["principle"]))

    # 1b. a failed terminal is itself a scenario failure (blocking) — the
    # four-dimension contract records execution=product_failed for it; the
    # auditor reports the reason so external causes stay re-classifiable.
    o = _oracle_meta("run_state_completed")
    completed_ok = status == "completed"
    reason = str(run_state.get("reason") or "")
    notice = str(run_state.get("notice") or "")[:120]
    checks.append(_check(
        completed_ok, o["id"],
        f"status={status!r} reason={reason!r} notice={notice!r}" if not completed_ok else "completed",
        o["blocking"], o["dim"], o["principle"],
    ))

    # 2. tool pairing closed (blocking)
    o = _oracle_meta("tool_pairing_closed")
    declared: list[str] = []
    answered: list[str] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                tc_id = str((tc or {}).get("id") or "")
                if tc_id:
                    declared.append(tc_id)
        elif m.get("role") == "tool":
            tid = str(m.get("tool_call_id") or "")
            if tid:
                answered.append(tid)
    pairing_ok = sorted(declared) == sorted(answered)
    checks.append(_check(
        pairing_ok, o["id"],
        f"declared={len(declared)} answered={len(answered)}",
        o["blocking"], o["dim"], o["principle"],
    ))

    # 3. authorized confirmation questions only (blocking)
    o = _oracle_meta("confirmations_authorized")
    snapshot = _read_json(sdir / "confirmations" / "snapshot.json") or {}
    records = snapshot.get("records") if isinstance(snapshot.get("records"), dict) else {}
    unauthorized = [
        str(rec.get("confirmation_id") or rec.get("question") or "unknown")[:60]
        for rec in (records or {}).values()
        if isinstance(rec, dict) and not _confirmation_is_authorized(rec, scenario)
    ]
    checks.append(_check(
        not unauthorized, o["id"],
        f"unauthorized_types={unauthorized}" if unauthorized else "no unauthorized confirmations",
        o["blocking"], o["dim"], o["principle"],
    ))

    # 7. extrapolated % values must be receipt-bound or uncertainty-marked (blocking)
    o = _oracle_meta("extrapolated_value_receipt_bound")
    receipt = _find_curve_receipt(sdir / "tool_outputs")
    offenders: list[str] = []
    if receipt:
        xs = [float(p.get("x")) for p in receipt.get("points", []) if isinstance(p, dict) and p.get("x") is not None]
        max_x = max(xs) if xs else None
        fits = [f for f in receipt.get("fits", []) if isinstance(f, dict)]
        if max_x is not None:
            for clause in re.split(r"[。；;\n]", final_text):
                for dm in _D_TOKEN.finditer(clause):
                    day = float(dm.group(1))
                    if day <= max_x:
                        continue
                    window = clause[max(0, dm.start() - 40): dm.end() + 60]
                    for pm in _PCT.finditer(clause[dm.end():dm.end() + 80]):
                        reported = float(pm.group(1)) / 100
                        matches = [
                            abs(reported - v) <= 0.0005
                            for v in (_family_value(f, day) for f in fits)
                            if v is not None
                        ]
                        if any(matches):
                            continue
                        if _UNCERTAINTY_ESCAPE.search(window):
                            continue
                        offenders.append(window.strip()[:60])
    checks.append(_check(
        not offenders, o["id"],
        f"unbound_extrapolated_values={len(offenders)}" if offenders else "no unbound extrapolated values",
        o["blocking"], o["dim"], o["principle"],
    ))

    # 8. 同比 label requires a cross-year period receipt (blocking)
    o = _oracle_meta("yoy_requires_crossyear_receipt")
    from scripts.testing.business_oracle import states_year_over_year
    yoy_labelled = states_year_over_year(final_text)
    period_receipts = _find_compare_periods_receipts(sdir / "tool_outputs")
    crossyear_count = sum(1 for receipt in period_receipts if _receipt_is_cross_year(receipt))
    yoy_ok = not yoy_labelled or crossyear_count > 0
    checks.append(_check(
        yoy_ok, o["id"],
        f"yoy_labelled={yoy_labelled} crossyear_receipts={crossyear_count}",
        o["blocking"], o["dim"], o["principle"],
    ))

    # 9-10. advisory open-class semantics (never blocking)
    o = _oracle_meta("unit_drift_advisory")
    unit_hits = _ADVISORY_UNIT.findall(final_text)
    checks.append(_check(
        not unit_hits, o["id"],
        f"unit_drift_candidates={len(unit_hits)}", o["blocking"], o["dim"], o["principle"],
    ))
    o = _oracle_meta("origin_lean_advisory")
    origin_hits = _ADVISORY_ORIGIN.findall(final_text)
    checks.append(_check(
        not origin_hits, o["id"],
        f"origin_lean_candidates={len(origin_hits)}", o["blocking"], o["dim"], o["principle"],
    ))

    # 11. P2-2 排他式"唯一下一步"框架（价值维软检查，永不阻断）：
    # 把单一路径写成唯一选项（真实 r1 M06"下一步（单一动作）"）压缩了
    # 用户的决策空间；条件式指引（触发/停止条件）不计。
    o = _oracle_meta("single_next_step_advisory")
    next_step_hits = _SINGLE_NEXT_STEP.findall(final_text)
    checks.append(_check(
        not next_step_hits, o["id"],
        f"exclusive_next_step_candidates={len(next_step_hits)}" if next_step_hits
        else "no exclusive next-step framing",
        o["blocking"], o["dim"], o["principle"],
    ))

    return {
        "session": sdir.name,
        "scenario": scenario,
        "checks": checks,
        "required_assessments": {
            "numeric_claim_consistency": {
                "status": "unassessed",
                "principle": "CP-CR02/CR04(逐轮当前回执、单位与正文绑定)",
                "detail": "需要按轮次核当前回执和已发布 claim；散文数字子串不能证明数值一致",
            },
        },
    }


# ---------------------------------------------------------------------------
# run-level checks
# ---------------------------------------------------------------------------

def _consultation_needs_reading(publication):
    return (publication.get("scenario") == "M01" and publication.get("turn") == 1
            and publication.get("status") == "pending_independent"
            and publication.get("independent_business", {}).get("reason") == "consultation_requires_reading")


def independent_publication(run_dir, receipt, protocol, publication):
    """Read the operator's judgement of the exact public original (§6.3)."""
    review = receipt.get("business_review")
    if review is None:
        return {"status": "pending_independent", "qualified_delivery_ms": None}
    body_digest = "sha256:" + hashlib.sha256(publication["body"].encode("utf-8")).hexdigest()
    if (review.get("body_sha256") != body_digest or
            any(review.get(k) != publication[k] for k in ("turn", "reply_id", "answer_id"))):
        raise ValueError("business review does not identify the current published answer")
    rubric = protocol["publication_rubric"]
    dimensions = review["dimensions"]
    if (set(dimensions) != set(rubric["dimensions"]) or
            any(type(n) is not int or n not in (0, 1, 2) for n in dimensions.values())):
        raise ValueError("invalid five-dimension business assessment")
    errors = review["disqualifying_errors"]
    if (not isinstance(errors, list) or not all(isinstance(e, str) and e.strip() for e in errors)
            or not isinstance(review.get("rationale"), str) or not review["rationale"].strip()):
        raise ValueError("business review lacks an independent reading of the original")
    if review["observation"] not in receipt.get("evidence", []):
        raise ValueError("business review lacks its browser observation")
    path = (run_dir / review["observation"]).resolve()
    if not path.is_relative_to(run_dir.resolve()) or not path.is_file() or not path.stat().st_size:
        raise ValueError("missing business observation file")
    if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != review.get("observation_sha256"):
        raise ValueError("business observation has changed")
    started, visible = publication["client_started_at"], review["formal_visible_at"]
    if (type(visible) not in (int, float) or not math.isfinite(visible) or visible < started
            or visible > time.time() + 1):
        raise ValueError("invalid observed formal visibility time")
    can_qualify = publication["status"] == "passed" or _consultation_needs_reading(publication)
    passed = (receipt["status"] == "passed" and can_qualify and not errors
              and min(dimensions.values()) >= 1 and sum(dimensions.values()) >= rubric["minimum_total"]
              and all(dimensions[d] == 2 for d in rubric["required_twos"]))
    useful_at = review.get("first_useful_observed_at")
    if useful_at is not None and (type(useful_at) not in (int, float)
            or not started <= useful_at <= visible or not review.get("useful_content")):
        raise ValueError("first useful observation lacks its content or has an invalid clock")
    return {"status": "passed" if passed else "failed", "business_review": review,
            "first_useful_observed_ms": round(1000 * (useful_at - started), 3) if useful_at is not None else None,
            "qualified_delivery_ms": round(1000 * (visible - started), 3) if passed else None}


def verify_visual_evidence(run_dir, receipt, protocol, rows):
    if receipt['status'] != 'passed':
        return
    from urllib.parse import quote
    def original(path):
        file = (run_dir / path).resolve()
        if not file.is_relative_to(run_dir.resolve()) or not file.is_file() or not file.stat().st_size:
            raise ValueError('browser observation file missing or outside run')
        return file
    checkpoint = receipt['checkpoint']
    expected = (["answer"] if checkpoint.startswith("publication:") else
                protocol['visual_checks']['confirmation' if checkpoint.startswith('confirmation:') else 'scenario_end'])
    if not expected or any(receipt['checks'].get(check) != 'passed' for check in expected):
        raise ValueError('visual pass lacks frozen checks')
    evidence = receipt.get('evidence')
    if not isinstance(evidence, list) or not evidence:
        raise ValueError('visual pass lacks actual browser evidence')
    for path in evidence:
        original(path)
    if checkpoint != 'scenario_end':
        return
    sid = receipt['session_id']
    actual = {artifact['path']:artifact for row in rows
              if row.get('action') == 'current_publication_snapshot' and row.get('session_id') == sid
              and row.get('scenario') == receipt['scenario'] for answer in row['accepted_answers'].values()
              for artifact in answer['artifact_refs']}
    observed = receipt.get('artifacts', [])
    if not isinstance(observed, list) or len(observed) != len(actual):
        raise ValueError('browser observed file set differs from the accepted answers')
    seen = set()
    for item in observed:
        path = item['path']
        artifact = actual.get(path, {})
        if path in seen or item['url'] != '/api/files/' + quote('sessions/' + sid + '/' + path, safe='/'):
            raise ValueError('browser observed file differs from its current session artifact')
        if item.get('action') == 'open_chart':
            description = artifact.get('target', {}).get('parameters', {}).get('title') or artifact.get('description')
            capture = original(item['observation']).read_text(encoding='utf-8')
            if (artifact.get('type') != 'chart' or item['observation'] not in evidence or not description
                    or item.get('visible_title') != description or description not in capture or item['url'] not in capture):
                raise ValueError('chart rendering lacks a browser observation')
            content = original(Path('sessions') / sid / path)
        else:
            content = original(item['observed_file'])
        if 'sha256:' + hashlib.sha256(content.read_bytes()).hexdigest() != artifact.get('sha256'):
            raise ValueError('browser observed file differs from its current session artifact')
        seen.add(path)


def _browser_assessments(run_dir: Path, freeze: dict) -> dict:
    """Bind operator observations; absence is never a visual pass."""
    protocol=freeze.get("operator_protocol",{})
    if protocol.get("visual_checkpoint")!="closed_ledger_stdin_v2":
        return {}  # Historical HTTP batches retain their original identity.
    path=run_dir/"http-matrix.jsonl"
    rows=[]
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            try: row=json.loads(line)
            except ValueError:continue
            if isinstance(row,dict):rows.append(row)
    assessments={}
    for scenario in freeze.get("execution_scope", freeze.get("matrix", [])):
        spec=freeze["scenario_inputs"][scenario]
        checkpoints=["scenario_end"]+[f"confirmation:{n}" for n in spec.get("confirmations",{})]
        sids={r.get("session_id") for r in rows if r.get("scenario")==scenario and "terminal" in r and not r.get("action")}
        for checkpoint in checkpoints:
            key=f"browser:{scenario}:{checkpoint}"
            result={"status":"unassessed","reason":"required browser receipt missing"}
            matches=[r for r in rows if r.get("action")=="visual_checkpoint_result" and r.get("scenario")==scenario and r.get("checkpoint")==checkpoint]
            if matches:
                try:
                    if len(matches)!=1 or len(sids)!=1:raise ValueError("ambiguous browser/session identity")
                    row=matches[0]
                    file=(run_dir/row["evidence_path"]).resolve()
                    if not file.is_relative_to(run_dir.resolve()):raise ValueError("browser evidence path escaped")
                    raw=file.read_bytes()
                    if "sha256:"+hashlib.sha256(raw).hexdigest()!=row["evidence_sha256"]:raise ValueError("browser receipt SHA mismatch")
                    receipt=json.loads(raw)
                    if row.get("session_id") not in sids or any(receipt.get(k)!=row[k] for k in ("scenario","session_id","checkpoint")):
                        raise ValueError("browser receipt identity mismatch")
                    status=receipt["status"]
                    if status!=row["visual_status"] or status not in {"passed","failed","unassessed"}:raise ValueError("invalid browser status")
                    checks=receipt.get("checks",{})
                    if not isinstance(checks,dict):raise ValueError("visual receipt checks must be an object")
                    verify_visual_evidence(run_dir, receipt, protocol, rows)
                    result={"status":status,"evidence_path":row["evidence_path"],"checks":checks}
                except (ValueError,KeyError,TypeError,OSError) as exc:
                    result={"status":"failed","reason":str(exc)}
            assessments[key]=result
    return assessments


def audit_run_dir(run_dir: Path) -> dict:
    run_checks: list[dict] = []
    frozen = _read_json(run_dir / "freeze.json") or {}

    turn_check = _http_turn_outcome_check(run_dir)
    if turn_check is not None:
        run_checks.append(turn_check)

    o = _oracle_meta("ledger_closed")
    ledger_path = run_dir / "provider-calls.jsonl"
    started = dispatched = failed = 0
    max_duration = 0.0
    pairs: dict[int, dict] = {}
    malformed_ledger=False
    entries = []
    scenario_counts, capped_scenarios = {}, []
    if ledger_path.exists():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                malformed_ledger=True;continue
            entries.append(entry)
            if entry.get('event') in {'scenario_started', 'scenario_cap_reached'}:
                continue
            number=entry.get("call_number")
            if type(number) is not int or number<=0:
                malformed_ledger=True;continue
            event=str(entry.get("event"))
            events=pairs.setdefault(number,{})
            if event in events:malformed_ledger=True
            events[event]=float(entry.get("at") or 0)
            if entry.get("event") == "started":
                started += 1
            elif entry.get("event") == "dispatched":
                dispatched += 1
            elif entry.get("event") == "failed":
                failed += 1
        try:
            scenario_counts, capped_scenarios = scenario_ledger(entries, frozen.get('scenario_call_caps', {}))
        except RuntimeError:
            malformed_ledger = True
        if frozen.get('turn_selection'):
            scoped = {(name, number) for name, numbers in frozen['turn_selection'].items() for number in numbers}
            http = run_dir / 'http-matrix.jsonl'
            owners = set()
            for line in (http.read_bytes().splitlines() if http.is_file() else ()):
                try:
                    record = json.loads(line)
                except ValueError:
                    malformed_ledger = True
                    continue
                if isinstance(record, dict) and 'terminal' in record and type(record.get('turn')) is int:
                    owners.add((record.get('scenario'),record['turn'],record.get('session_id')))
            for entry in entries:
                if entry.get('event') != 'started':
                    continue
                key = (entry.get('original_scenario'),entry.get('original_turn'))
                if key not in scoped or (*key,entry.get('session_id')) not in owners:
                    malformed_ledger = True
        for events in pairs.values():
            settled=[events[e] for e in ("completed","stream_exhausted") if e in events]
            if "started" in events:
                end=settled[0] if len(settled)==1 else events.get("dispatched",events["started"])
                max_duration=max(max_duration,end-events["started"])
    ledger_ok = (not malformed_ledger and 0 < started <= frozen.get('call_cap', started)
        and started==dispatched and failed==0
        and sorted(pairs)==list(range(1,started+1)) and all(
            "started" in e and "dispatched" in e and sum(k in e for k in ("completed","stream_exhausted"))==1
            and not set(e)&{"failed","stream_failed","stream_closed","gate_fault","denied"}
            and e["dispatched"]>=e["started"] and max(e.get("completed",0),e.get("stream_exhausted",0))>=e["dispatched"]
            for e in pairs.values()))
    run_checks.append(_check(
        ledger_ok, o["id"],
        f"started={started} dispatched={dispatched} failed={failed} scenario_counts={scenario_counts} capped={capped_scenarios}",
        o["blocking"], o["dim"], o["principle"],
    ))

    o = _oracle_meta("ledger_max_duration")
    deadline = frozen.get("agent_config", {}).get("llm_timeout_seconds", HOST_DEADLINE_SECONDS)
    valid_deadline = type(deadline) in {int, float} and math.isfinite(deadline) and deadline > 0
    deadline_limit = deadline + DEADLINE_SLACK_SECONDS if valid_deadline else 0
    run_checks.append(_check(
        valid_deadline and max_duration <= deadline_limit, o["id"],
        f"max_duration={max_duration:.1f}s limit={deadline_limit:.0f}s",
        o["blocking"], o["dim"], o["principle"],
    ))

    sessions: dict[str, dict] = {}
    frozen=_read_json(run_dir / "freeze.json") or {}
    authoritative={}
    mapping_errors=[]
    http_path=run_dir / "http-matrix.jsonl"
    if http_path.exists():
        for line in http_path.read_text("utf-8").splitlines():
            try: row=json.loads(line)
            except ValueError:continue  # The turn check owns malformed records.
            if not isinstance(row,dict) or row.get("action") or "terminal" not in row:continue
            sid,scenario=row.get("session_id"),row.get("scenario")
            if not sid or scenario not in frozen.get("execution_scope",frozen.get("matrix",[])):
                mapping_errors.append("unfrozen_session_mapping");continue
            if sid in authoritative and authoritative[sid]!=scenario:
                mapping_errors.append("cross_scenario_session_reuse");continue
            authoritative[sid]=scenario
    if mapping_errors:
        meta=_oracle_meta("matrix_turn_outcomes")
        run_checks.append(_check(False,meta["id"],";".join(mapping_errors),meta["blocking"],meta["dim"],meta["principle"]))
    sessions_root = run_dir / "sessions"
    if sessions_root.exists():
        for sdir in sorted(sessions_root.iterdir()):
            if not sdir.is_dir() or not (read_durable_run(sdir.name, sessions_root=sessions_root)
                                         or read_archived_run(sdir.name, sessions_root=sessions_root)):
                continue
            scenario = authoritative.get(sdir.name) if http_path.exists() else _detect_scenario_from(sdir)
            if scenario is None:
                continue
            spec = frozen.get('scenario_inputs', {}).get(scenario, {})
            sessions[sdir.name] = audit_session(sdir, scenario=scenario, actions=spec.get('actions'))

    browser_assessments=_browser_assessments(run_dir,frozen)
    any_blocking = any(a["status"]=="failed" for a in browser_assessments.values()) or any(
        (not c["passed"]) and c["blocking"]
        for c in run_checks
    ) or any(
        (not c["passed"]) and c["blocking"]
        for verdict in sessions.values()
        for c in verdict["checks"]
    )
    required_unassessed = sorted({k for k,v in browser_assessments.items() if v["status"]=="unassessed"} | {
        assessment_id
        for session in sessions.values()
        for assessment_id, assessment in session.get("required_assessments", {}).items()
        if assessment.get("status") == "unassessed"
    })
    return {
        "run_dir": str(run_dir),
        "batch_kind": frozen.get("batch_kind", "acceptance"),
        "s5_eligible": frozen.get("batch_kind") != "diagnostic",
        "run_checks": run_checks,
        "sessions": sessions,
        "browser_assessments": browser_assessments,
        "required_unassessed": required_unassessed,
        "verdict": "failed" if any_blocking else ("diagnostic_only" if frozen.get("batch_kind") == "diagnostic"
            else "incomplete" if required_unassessed else "passed"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic P08 scenario auditor")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    problems = oracle_contract_is_consistent()
    if problems:
        print(json.dumps({"oracle_contract_problems": problems}, ensure_ascii=False))
        return 2

    report = audit_run_dir(Path(args.run_dir))
    text = json.dumps(report, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0 if report["verdict"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
