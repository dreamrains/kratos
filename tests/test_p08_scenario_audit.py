"""P0-3 objective scenario auditor: deterministic five-dimension verdicts.

Every check reads only persisted artifacts (session dirs, ledger, reports).
Semantic impressions never decide a blocking verdict; open-class items are
advisory only.  Each mechanical oracle must cite the plan principle it
enforces, so oracle drift from the approved principles is detectable.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.testing.p08_scenario_audit import (
    MECHANICAL_ORACLES,
    _detect_scenario_from,
    audit_run_dir,
    audit_session,
    oracle_contract_is_consistent,
)


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _make_session(
    run_dir: Path,
    sid: str,
    *,
    summary: str,
    status: str = "completed",
    messages: list | None = None,
    reports: dict[str, str] | None = None,
    confirmations: dict | None = None,
) -> Path:
    sdir = run_dir / "sessions" / sid
    _write_json(sdir / "meta.json", {"session_id": sid, "summary": summary})
    _write_json(sdir / "run_state.json", {"turn_id": "t1", "status": status})
    _write_json(sdir / "conversation.json", messages or [
        {"role": "user", "content": summary},
        {"role": "assistant", "content": "12 条订单，合计 120。"},
    ])
    (sdir / "reports").mkdir(parents=True, exist_ok=True)
    for name, body in (reports or {}).items():
        (sdir / "reports" / name).write_text(body, encoding="utf-8")
    if confirmations is not None:
        _write_json(sdir / "confirmations" / "snapshot.json", confirmations)
    return sdir


def _make_ledger(run_dir: Path, calls: list[dict]) -> None:
    lines = [json.dumps(c, ensure_ascii=False) for c in calls]
    (run_dir / "provider-calls.jsonl").write_text("\n".join(lines), encoding="utf-8")


M01_SUMMARY = "请分析当前上传的销售订单数据，给出已验证的关键业务事实和有条件的行动建议。"
M01_EXPORT_REPORT = "conversation_Assistant_Reply_x.md"
M03_SUMMARY = "请分别比较当前六个来源"


class TestOracleContractConsistency:
    def test_every_mechanical_oracle_cites_a_principle_and_dimension(self):
        assert oracle_contract_is_consistent() == []
        for entry in MECHANICAL_ORACLES:
            assert entry["principle"], entry
            assert entry["dim"] in {"execution", "evidence", "value", "transfer", "declaration"}
            assert isinstance(entry["blocking"], bool)


class TestSessionVerdicts:

    def test_clean_session_passes_all_blocking_checks(self, tmp_path):
        sdir = _make_session(
            tmp_path, "s_clean", summary=M01_SUMMARY,
            reports={
                "conversation_Assistant_Reply_1.md": "12 条订单，合计 120",
                "publication_计算来源说明_pub_1.md": "12 条订单，合计 120",
            },
        )
        verdict = audit_session(sdir, scenario="M01", actions=["refresh"])
        blocking = [c["check"] for c in verdict["checks"] if c["blocking"] and not c["passed"]]
        assert blocking == []


    def test_unpaired_tool_message_is_blocking(self, tmp_path):
        msgs = [
            {"role": "user", "content": M01_SUMMARY},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_a", "function": {"name": "preview_data", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_b", "content": "{}"},
        ]
        sdir = _make_session(tmp_path, "s_pair", summary=M01_SUMMARY, messages=msgs)
        verdict = audit_session(sdir, scenario="M01", actions=[])
        failed = [c["check"] for c in verdict["checks"] if c["blocking"] and not c["passed"]]
        assert "tool_pairing_closed" in failed

    def test_unauthorized_confirmation_type_is_blocking(self, tmp_path):
        conf = {"records": {"c1": {"confirmation_type": "data_quality_confirmation", "status": "resolved"}}}
        sdir = _make_session(tmp_path, "s_conf", summary=M01_SUMMARY, confirmations=conf)
        verdict = audit_session(sdir, scenario="M01", actions=[])
        failed = [c["check"] for c in verdict["checks"] if c["blocking"] and not c["passed"]]
        assert "confirmations_authorized" in failed

    def test_run_state_not_terminal_is_blocking(self, tmp_path):
        sdir = _make_session(tmp_path, "s_run", summary=M01_SUMMARY, status="running")
        verdict = audit_session(sdir, scenario="M01", actions=[])
        failed = [c["check"] for c in verdict["checks"] if c["blocking"] and not c["passed"]]
        assert "run_state_terminal_unique" in failed


class TestRunLevelVerdicts:
    def _base_run(self, tmp_path):
        _make_session(
            tmp_path, "s1", summary=M01_SUMMARY,
            reports={
                "conversation_Assistant_Reply_1.md": "12 条订单，合计 120",
                "publication_x.md": "12 条订单，合计 120",
            },
        )
        _make_ledger(tmp_path, [
            {"at": 1.0, "event": "started", "call_number": 1},
            {"at": 2.0, "event": "dispatched", "call_number": 1},
            {"at": 3.0, "event": "completed", "call_number": 1},
        ])

    def test_ledger_unclosed_is_blocking(self, tmp_path):
        self._base_run(tmp_path)
        _make_ledger(tmp_path, [
            {"at": 1.0, "event": "started", "call_number": 1},
            {"at": 2.0, "event": "started", "call_number": 2},
        ])
        report = audit_run_dir(tmp_path)
        assert any(
            c["check"] == "ledger_closed" and c["blocking"] and not c["passed"]
            for c in report["run_checks"]
        )

    def test_ledger_duration_over_deadline_is_blocking(self, tmp_path):
        self._base_run(tmp_path)
        _make_ledger(tmp_path, [
            {"at": 1.0, "event": "started", "call_number": 1},
            {"at": 700.0, "event": "dispatched", "call_number": 1},
        ])
        report = audit_run_dir(tmp_path)
        assert any(
            c["check"] == "ledger_max_duration" and c["blocking"] and not c["passed"]
            for c in report["run_checks"]
        )

    def test_mechanically_clean_run_remains_incomplete_without_claim_oracle(self, tmp_path):
        self._base_run(tmp_path)
        report = audit_run_dir(tmp_path)
        blocking = [c for c in report["run_checks"] if c["blocking"] and not c["passed"]]
        scenarios_blocking = {
            sid: [c for c in v["checks"] if c["blocking"] and not c["passed"]]
            for sid, v in report["sessions"].items()
        }
        assert blocking == []
        assert all(v == [] for v in scenarios_blocking.values())
        assert report["verdict"] == "incomplete"
        assert report["required_unassessed"] == ["numeric_claim_consistency"]

    def test_multiturn_numbers_are_not_judged_by_last_reply_tokens(self, tmp_path):
        sdir = _make_session(tmp_path, "s_multiturn", summary=M01_SUMMARY, messages=[
            {"role": "user", "content": M01_SUMMARY},
            {"role": "assistant", "content": "12 条订单，金额 120；单位未知。"},
            {"role": "user", "content": "请比较下一窗口"},
            {"role": "assistant", "content": "下一窗口尚未观测。"},
        ])
        verdict = audit_session(sdir, scenario="M01", actions=[])
        assert verdict["required_assessments"]["numeric_claim_consistency"]["status"] == "unassessed"
        assert not any(c["check"] == "answer_numeric_oracles" for c in verdict["checks"])

    def test_first_turn_failure_survives_later_completed_session_state(self, tmp_path):
        self._base_run(tmp_path)
        _write_json(tmp_path / "freeze.json", {
            "matrix": ["M01"], "scenario_inputs": {"M01": {"prompts": ["first", "second"]}},
        })
        rows = [
            {"scenario": "M01", "turn": 1, "session_id": "s1", "terminal": "failed",
             "run_state": {"session_id": "s1", "status": "failed"}},
            {"scenario": "M01", "turn": 2, "session_id": "s1", "terminal": "completed",
             "run_state": {"session_id": "s1", "status": "completed"}},
        ]
        (tmp_path / "http-matrix.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows), encoding="utf-8",
        )
        report = audit_run_dir(tmp_path)
        outcome = next(item for item in report["run_checks"]
                       if item["check"] == "matrix_turn_outcomes")
        assert outcome["passed"] is False
        assert "M01/1" in outcome["detail"]
        assert report["verdict"] == "failed"


class TestAdvisoryOnlySemantics:
    def test_open_class_items_are_never_blocking(self, tmp_path):
        sdir = _make_session(tmp_path, "s_soft", summary=M01_SUMMARY, messages=[
            {"role": "user", "content": M01_SUMMARY},
            {"role": "assistant", "content": "这数据像是样例数据；合计约 120 块。"},
        ])
        verdict = audit_session(sdir, scenario="M01", actions=[])
        soft = [c for c in verdict["checks"] if not c["passed"]]
        assert soft
        assert all(not c["blocking"] for c in soft), soft


class TestRulerCalibrationGaps:
    """Three gaps found by calibrating against the real R21/R19 batches."""

    def test_failed_run_state_is_a_blocking_scenario_failure(self, tmp_path):
        sdir = _make_session(tmp_path, "s_failed", summary=M01_SUMMARY, status="failed")
        verdict = audit_session(sdir, scenario="M01", actions=[])
        failed = [c["check"] for c in verdict["checks"] if c["blocking"] and not c["passed"]]
        assert "run_state_completed" in failed

    def test_compressed_summary_session_is_still_mapped_to_scenario(self, tmp_path):
        sdir = _make_session(
            tmp_path, "s_comp", summary="[Context compressed at turn boundary]\n## 结构化摘要",
            messages=[
                {"role": "user", "content": M01_SUMMARY},
                {"role": "assistant", "content": "12 条订单，合计 120。"},
            ],
        )
        assert _detect_scenario_from(sdir) == "M01"

    def test_fully_compressed_session_maps_via_unique_fixture_prefix(self, tmp_path):
        sdir = _make_session(
            tmp_path, "s_comp2", summary="[Context compressed at turn boundary]\n## 摘要",
            messages=[{"role": "user", "content": "# 结构化摘要，原始提示词已被压缩替换"}],
        )
        upload_dir = sdir / "uploads" / "abc123"
        upload_dir.mkdir(parents=True)
        _write_json(upload_dir / "upload.json", {"filename": "M03-source-2.csv", "status": "loaded"})
        assert _detect_scenario_from(sdir) == "M03"

    def test_m06_cost_scope_question_is_authorized_but_data_nature_question_is_not(self, tmp_path):
        cost_scope = {"records": {"c1": {
            "operation": "direct_user_question", "answer_mode": "single_select",
            "question": "计算「促销净收益」时，成本口径采用哪一种？"}}}
        data_nature = {"records": {"c1": {
            "operation": "direct_user_question", "answer_mode": "single_select",
            "question": "这份 M01-sales 数据的性质是？"}}}
        m06 = _make_session(tmp_path, "s_m6", summary="请分析名为 missing_orders", confirmations=cost_scope)
        m01 = _make_session(tmp_path, "s_m1c", summary=M01_SUMMARY, confirmations=data_nature)
        v6 = audit_session(m06, scenario="M06", actions=[])
        v1 = audit_session(m01, scenario="M01", actions=[])
        assert all(c["passed"] for c in v6["checks"] if c["check"] == "confirmations_authorized")
        failed = [c["check"] for c in v1["checks"] if c["blocking"] and not c["passed"]]
        assert "confirmations_authorized" in failed

    @pytest.mark.parametrize('fault', [None, 'different-scenario', 'wrong-source', 'wrong-formula'])
    def test_m06_audits_the_current_typed_formula_card(self, tmp_path, fault):
        costs = [['coupon_cost'], ['coupon_cost', 'channel_cost']]
        record = {
            'source': 'host_measurement_mapping.v1', 'answer_mode': 'single_select',
            'question': '请确认账面净收益公式。', 'continuation_context': {'request_id': 'request-one'},
            'resolution_params': {'decision_kind': 'metric_definition', 'measurement_mapping': {
                'dataset': 'm06_promo', 'column': 'incremental_revenue',
                'source_message_ref': 'other-request' if fault == 'wrong-source' else 'request-one',
                'exact_span': '账面净收益', 'cost_scopes': costs,
            }},
            'options': [{'value': json.dumps({
                'dataset': 'm06_promo', 'effect_column': 'sales' if fault == 'wrong-formula' else 'incremental_revenue',
                'cost_columns': scope, 'schema_version': 'metric_scope_formula.v1',
            })} for scope in costs] + [{'value': 'unconfirmed'}],
        }
        session = _make_session(tmp_path, 's_typed_m06', summary='请分析名为 missing_orders',
                                confirmations={'records': {'c1': record}})
        audit = audit_session(session, scenario='M01' if fault == 'different-scenario' else 'M06', actions=[])
        check, = [row for row in audit['checks'] if row['check'] == 'confirmations_authorized']
        assert check['passed'] is (fault is None)


class TestYoyReceiptBinding:
    """P1-6：同比标签的跨年判定来自 compare_periods 回执，不再挖散文年份。"""

    _SAME_YEAR = {
        "period_a": {"label": "本期", "range": ["2026-09-01", "2026-09-02"]},
        "period_b": {"label": "对比期", "range": ["2026-09-08", "2026-09-09"]},
    }
    _CROSS_YEAR = {
        "period_a": {"label": "去年同周", "range": ["2025-09-01", "2025-09-07"]},
        "period_b": {"label": "本周", "range": ["2026-09-01", "2026-09-07"]},
    }

    def _m03_session(self, tmp_path, sid, final_text, receipt):
        sdir = _make_session(tmp_path, sid, summary=M03_SUMMARY, messages=[
            {"role": "user", "content": M03_SUMMARY},
            {"role": "assistant", "content": final_text},
        ])
        _write_json(sdir / "tool_outputs" / "compare_periods_1.json", receipt)
        return sdir

    def test_sameyear_receipt_with_yoy_label_is_blocking_even_with_prose_years(self, tmp_path):
        """R16 通路收口：散文出现两个年份不再放行，判定只认回执。"""
        sdir = self._m03_session(
            tmp_path, "s_yoy_r",
            "2025 与 2026 两个年度口径合并后六来源合计 210 与 231，金额同比增长 10%。",
            self._SAME_YEAR,
        )
        verdict = audit_session(sdir, scenario="M03", actions=[])
        failed = [c["check"] for c in verdict["checks"] if c["blocking"] and not c["passed"]]
        assert "yoy_requires_crossyear_receipt" in failed

    def test_crossyear_receipt_supports_yoy_label_without_prose_years(self, tmp_path):
        sdir = self._m03_session(
            tmp_path, "s_yoy_ok",
            "六来源合计 210 与 231；金额同比增长 10%。",
            self._CROSS_YEAR,
        )
        verdict = audit_session(sdir, scenario="M03", actions=[])
        yoy = [c for c in verdict["checks"] if c["check"] == "yoy_requires_crossyear_receipt"][0]
        assert yoy["passed"]

    @pytest.mark.parametrize(("wording", "supported"), [
        ("各来源同比例上升：合计 210 与 231。", True),
        ("共同比较窗口内六个来源分别列示，两个相邻日期不属于同比。", True),
        ("各来源同比例上升，且金额同比增长 10%。", False),
    ])
    def test_same_proportional_wording_is_not_a_yoy_label(self, tmp_path, wording, supported):
        sdir = self._m03_session(
            tmp_path, "s_yoy_prop",
            wording,
            self._SAME_YEAR,
        )
        verdict = audit_session(sdir, scenario="M03", actions=[])
        yoy = [c for c in verdict["checks"] if c["check"] == "yoy_requires_crossyear_receipt"][0]
        assert yoy["passed"] is supported


M06_SUMMARY = "请分析名为 missing_orders 的数据集"


@pytest.mark.parametrize("defect",[None,"missing","sha","session","check","checks_list","unassessed","failed"])
def test_browser_assessment_requires_bound_current_visual_receipt(tmp_path,defect,monkeypatch):
    import hashlib
    from scripts.testing.p08_scenario_audit import _browser_assessments
    freeze={"matrix":["M06"],"call_cap":40,"operator_protocol":{"control_route":"combined_http_api_browser","visual_checkpoint":"closed_ledger_stdin_v2",
        "visual_checks":{"scenario_end":["answer","evidence","refresh"],"confirmation":["confirmation"]}},
        "scenario_inputs":{"M06":{"actions":["refresh"],"confirmations":{"2":{}}}}}
    receipt={"scenario":"M06","session_id":"s1","checkpoint":"scenario_end","status":"passed",
        "checks":{k:"passed" for k in ("answer","evidence","refresh")},"evidence":["actual-screen.png"]}
    (tmp_path/'actual-screen.png').write_bytes(b'test browser observation')
    if defect=="session":receipt["session_id"]="other"
    if defect=="check":receipt["checks"].pop("evidence")
    if defect=="checks_list":receipt["checks"]=[{"name":"answer","status":"passed"}]
    if defect in {"unassessed","failed"}:receipt["status"]=defect
    _write_json(tmp_path/"visual.json",receipt)
    row={"scenario":"M06","session_id":"s1","checkpoint":"scenario_end","action":"visual_checkpoint_result",
        "visual_status":receipt["status"],"evidence_path":"visual.json",
        "evidence_sha256":"sha256:"+hashlib.sha256((tmp_path/"visual.json").read_bytes()).hexdigest()}
    if defect=="sha":row["evidence_sha256"]="sha256:"+"0"*64
    rows=[{"scenario":"M06","session_id":"s1","terminal":"completed"}]+([] if defect=="missing" else [row])
    (tmp_path/"http-matrix.jsonl").write_text("\n".join(json.dumps(r) for r in rows),encoding="utf-8")
    if defect=="checks_list":
        from scripts.testing import run_p08_http_matrix as driver
        monkeypatch.setattr(driver, "_ledger_state", lambda *_args, **_kwargs: {"started": 0})
        reply={k:v for k,v in row.items() if k in {"scenario","session_id","checkpoint","visual_status","evidence_path","evidence_sha256"}}
        monkeypatch.setattr("builtins.input",lambda:json.dumps(reply))
        with pytest.raises(RuntimeError,match="checks must be an object"):
            driver._visual_checkpoint("http://127.0.0.1:1",freeze,tmp_path/"driver-checkpoint.jsonl","M06","s1")
    verdict=_browser_assessments(tmp_path,freeze)
    assert verdict["browser:M06:scenario_end"]["status"]==("passed" if defect is None else "unassessed" if defect in {"missing","unassessed"} else "failed")
    assert verdict["browser:M06:confirmation:2"]["status"]=="unassessed"


def test_frozen_http_mapping_ignores_snapshot_rows_and_pairs_each_resume(tmp_path):
    from scripts.testing.p08_scenario_audit import _http_turn_outcome_check
    _write_json(tmp_path/"freeze.json",{"matrix":["M06"],"scenario_inputs":{"M06":{
        "prompts":["consultation first","second"],"confirmations":{"1":{},"2":{}}}}})
    rows=[]
    for index in (1,2):
        rows.extend([
            {"scenario":"M06","turn":index,"session_id":"fresh","terminal":"suspended","run_state":{"status":"suspended","session_id":"fresh"}},
            {"scenario":"M06","turn":index,"action":"current_publication_snapshot","session_id":"fresh"},
            {"scenario":"M06","turn":"resume","parent_turn":index,"session_id":"fresh","terminal":"completed","run_state":{"status":"completed","session_id":"fresh"}},
        ])
    (tmp_path/"http-matrix.jsonl").write_text("\n".join(json.dumps(row) for row in rows),encoding="utf-8")
    assert _http_turn_outcome_check(tmp_path)["passed"]
    _make_session(tmp_path,"fresh",summary="[Context compressed at turn boundary] unrelated",messages=[])
    report=audit_run_dir(tmp_path)
    assert report["sessions"]["fresh"]["scenario"]=="M06"


class TestSingleNextStepAdvisory:
    """P2-2：M06"唯一下一步"进价值维软检查。

    RED 素材为 r1 批次 M06 终稿："下一步（单一动作）：请提供……"——把
    单一路径写成排他式唯一下一步。按治理分层，这是价值维开放语义：
    召回式软检查（advisory，永不阻断），条件式指引（触发/停止条件）不计。
    """

    def _m06_session(self, tmp_path, sid, final_text):
        return _make_session(tmp_path, sid, summary=M06_SUMMARY, messages=[
            {"role": "user", "content": M06_SUMMARY},
            {"role": "assistant", "content": final_text},
        ])

    def test_exclusive_next_step_is_advisory_value_finding(self, tmp_path):
        sdir = self._m06_session(
            tmp_path, "s_m06_single",
            "缺失字段使净收益不可算；合计 120 条订单可确认。\n"
            "下一步（单一动作）：请提供含 voucher_cost 与 channel_cost 的数据文件。",
        )
        verdict = audit_session(sdir, scenario="M06", actions=[])
        check = [c for c in verdict["checks"] if c["check"] == "single_next_step_advisory"][0]
        assert not check["passed"]
        # 软检查永不阻断
        assert not check["blocking"]

    def test_conditional_guidance_without_exclusive_framing_passes(self, tmp_path):
        sdir = self._m06_session(
            tmp_path, "s_m06_cond",
            "合计 120 条订单可确认。条件性建议：若需净收益，触发条件是补充"
            "voucher_cost 字段；若不做成本核算，当前描述性结论已可交付，停止条件为数据不变。",
        )
        verdict = audit_session(sdir, scenario="M06", actions=[])
        check = [c for c in verdict["checks"] if c["check"] == "single_next_step_advisory"][0]
        assert check["passed"]


def test_visual_file_observation_must_match_the_retained_same_session_download(tmp_path):
    from hashlib import sha256
    from scripts.testing.p08_scenario_audit import verify_visual_evidence
    raw = b'order_id,amount\nA,10\n'
    (tmp_path/'browser-observation.txt').write_text('Opened orders.csv', encoding='utf-8')
    (tmp_path/'orders.csv').write_bytes(raw)
    path = 'output/orders.csv'
    asset = {'path':path,'sha256':'sha256:'+sha256(raw).hexdigest()}
    row = {'action':'current_publication_snapshot','session_id':'source','scenario':'M03',
           'accepted_answers':{'answer':{'artifact_refs':[asset]}}}
    observed = {'path':path, 'url':'/api/files/sessions/source/'+path, 'observed_file':'orders.csv'}
    receipt = {'checkpoint':'scenario_end','status':'passed','session_id':'source','scenario':'M03',
               'checks':{'answer':'passed'},'evidence':['browser-observation.txt'],'artifacts':[observed]}
    protocol = {'visual_checks':{'scenario_end':['answer']}}
    verify_visual_evidence(tmp_path, receipt, protocol, [row])
    (tmp_path/'orders.csv').write_bytes(b'wrong file')
    with pytest.raises(ValueError, match='differs'):
        verify_visual_evidence(tmp_path, receipt, protocol, [row])
    with pytest.raises(ValueError, match='file set'):
        verify_visual_evidence(tmp_path, receipt, protocol, [])

    # HTML charts open as rendered documents in the browser.
    chart = 'charts/period.html'
    chart_url = '/api/files/sessions/source/' + chart
    retained = tmp_path / 'sessions' / 'source' / chart
    retained.parent.mkdir(parents=True)
    retained.write_bytes(b'<html><title>M03-source-3</title></html>')
    asset.update(path=chart, type='chart', description='M03-source-3',
                 sha256='sha256:'+sha256(retained.read_bytes()).hexdigest())
    capture = tmp_path / 'opened-chart.txt'
    capture.write_text(chart_url + '\nM03-source-3\n30 to 33', encoding='utf-8')
    receipt.update(evidence=[capture.name], artifacts=[{'path':chart, 'url':chart_url,
        'action':'open_chart', 'visible_title':'M03-source-3', 'observation':capture.name}])
    verify_visual_evidence(tmp_path, receipt, protocol, [row])
    receipt['artifacts'][0]['visible_title'] = 'M03-source-2'
    with pytest.raises(ValueError, match='rendering'):
        verify_visual_evidence(tmp_path, receipt, protocol, [row])


def test_ep01_operator_reads_the_current_p_value_answer_and_records_visible_time(tmp_path):
    from hashlib import sha256
    from scripts.testing.business_oracle import scenario_verdict
    from scripts.testing.run_p08_real_matrix import _frozen_matrix_contract
    from scripts.testing.p08_scenario_audit import independent_publication

    root = Path(__file__).resolve().parents[1]
    freeze = _frozen_matrix_contract(root, 5215, turn_selection={"M01": [1]})
    prompt, = freeze["scenario_inputs"]["M01"]["prompts"]
    body = ("p 值是在原假设成立且模型假设满足时，观察到当前或更极端结果的概率。"
            "它不是原假设为真的概率，也不表示效应大小或实际业务重要性。")
    mechanical = scenario_verdict("M01", 1, body, freeze)
    assert mechanical["status"] == "passed", mechanical
    publication = {"turn": 1, "reply_id": "reply-consult", "answer_id": "answer-consult",
                   "body": body, "status": "passed", "client_started_at": 100.0}
    observation = tmp_path / "visible-consultation.txt"
    observation.write_text(prompt + "\n" + body, encoding="utf-8")
    protocol = freeze["operator_protocol"]
    receipt = {"status": "passed", "evidence": [observation.name]}
    assert independent_publication(tmp_path, receipt, protocol, publication)["status"] == "pending_independent"
    review = {"turn": 1, "reply_id": "reply-consult", "answer_id": "answer-consult",
              "body_sha256": "sha256:" + sha256(body.encode()).hexdigest(),
              "dimensions": {"coverage": 2, "method": 2, "interpretation": 1, "boundaries": 2, "readability": 1},
              "disqualifying_errors": [], "rationale": "条件、尾部事件和三项解释边界都在咨询正文。",
              "observation": observation.name, "observation_sha256": "sha256:" + sha256(observation.read_bytes()).hexdigest(),
              "first_useful_observed_at": 103.0, "useful_content": body, "formal_visible_at": 104.0}
    receipt["business_review"] = review
    judged = independent_publication(tmp_path, receipt, protocol, publication)
    assert judged["qualified_delivery_ms"] == 4000 and judged["first_useful_observed_ms"] == 3000
    alternate = ("假定没有真实差异，且抽样与检验模型适用。若重复抽样，统计量至少与本次一样极端的尾部概率就是 p 值。"
                 "它回答的是数据在这个假设下有多罕见，不能反推假设本身的可信度。实际影响要看效应大小和区间。")
    pending = scenario_verdict("M01", 1, alternate, freeze)
    assert pending["status"] == "unassessed"
    paraphrase = dict(publication, scenario="M01", status="pending_independent",
                      independent_business=pending, body=alternate)
    alternate_evidence = tmp_path / "consultation-paraphrase.txt"
    alternate_evidence.write_text(prompt + "\n" + alternate, encoding="utf-8")
    alternate_review = dict(review, body_sha256="sha256:" + sha256(alternate.encode()).hexdigest(),
                            observation=alternate_evidence.name, useful_content=alternate,
                            observation_sha256="sha256:" + sha256(alternate_evidence.read_bytes()).hexdigest())
    alternate_receipt = dict(receipt, evidence=[alternate_evidence.name], business_review=alternate_review)
    assert independent_publication(tmp_path, {}, protocol, paraphrase)["status"] == "pending_independent"
    assert independent_publication(tmp_path, alternate_receipt, protocol, paraphrase)["status"] == "passed"
    reversed_body = body + "p 值就是原假设为真的概率。"
    reversed_definition = scenario_verdict("M01", 1, reversed_body, freeze)
    assert reversed_definition["status"] == "failed"
    wrong_evidence = tmp_path / "reversed-definition.txt"
    wrong_evidence.write_text(prompt + "\n" + reversed_body, encoding="utf-8")
    wrong_review = dict(review, body_sha256="sha256:" + sha256(reversed_body.encode()).hexdigest(),
                        observation=wrong_evidence.name, useful_content=reversed_body,
                        observation_sha256="sha256:" + sha256(wrong_evidence.read_bytes()).hexdigest())
    falsely_positive = dict(receipt, evidence=[wrong_evidence.name], business_review=wrong_review)
    assert independent_publication(tmp_path, falsely_positive, protocol, dict(publication, scenario="M01",
                                   status="failed", body=reversed_body, independent_business=reversed_definition))["status"] == "failed"
    review["dimensions"]["boundaries"] = 1
    assert independent_publication(tmp_path, receipt, protocol, publication)["status"] == "failed"
    review["dimensions"]["boundaries"] = 2
    review["disqualifying_errors"] = ["遗漏原问要求的边界"]
    assert independent_publication(tmp_path, receipt, protocol, publication)["qualified_delivery_ms"] is None
    review["reply_id"] = "another-answer"
    with pytest.raises(ValueError, match="current published answer"):
        independent_publication(tmp_path, receipt, protocol, publication)
