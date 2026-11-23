from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.support.real_data_manifest import REFERENCE_DATA_AVAILABLE, REFERENCE_DATA_DIR

from data_agent.agent.golden_answer_runner import (
    load_golden_manifest,
    GoldenManifestError,
)

WORKTREE_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REFERENCE_DATA_DIR
MANIFEST = WORKTREE_ROOT / "tests" / "real_data" / "golden_answer_manifest.json"


def test_load_golden_manifest_valid():
    manifest = load_golden_manifest(MANIFEST)
    assert manifest["schema_version"] == "golden_answer_scenarios.v1"
    ids = [s["id"] for s in manifest["scenarios"]]
    assert ids == [
        "savings_card_business_overview",
        "game_a_multimetric_synthesis",
        "game_b_retention_depth",
        "unrelated_files_false_join_prevention",
    ]
    for scenario in manifest["scenarios"]:
        assert scenario["business_question"]
        assert isinstance(scenario["required_files"], list) and scenario["required_files"]


def test_load_golden_manifest_rejects_missing_schema(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"scenarios": []}), encoding="utf-8")
    with pytest.raises(GoldenManifestError):
        load_golden_manifest(bad)


def test_load_golden_manifest_rejects_empty_required_files(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "schema_version": "golden_answer_scenarios.v1",
                "scenarios": [
                    {"id": "s1", "required_files": [], "business_question": "q?"},
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(GoldenManifestError):
        load_golden_manifest(bad)


@pytest.mark.skipif(not REFERENCE_DATA_AVAILABLE, reason="canonical reference data is not installed")
def test_golden_manifest_files_exist():
    manifest = load_golden_manifest(MANIFEST)
    for scenario in manifest["scenarios"]:
        for name in scenario["required_files"]:
            assert (DATA_DIR / name).is_file(), f"missing {name} for {scenario['id']}"


from data_agent.agent import answer_quality as aq


def test_soft_dimensions_complete():
    keys = set(aq.SOFT_DIMENSIONS)
    assert keys == {"rigor", "insight_depth", "guidance", "data_explanation", "direction_expansion"}
    for spec in aq.SOFT_DIMENSIONS.values():
        assert all(k in spec for k in ("name", "what", "anchor_1", "anchor_3", "anchor_5"))


def test_extract_material_claims_marks_numeric_sentences():
    text = "整体收入增长了20%。其中复购贡献最大。请注意数据范围。"
    claims = aq.extract_material_claims(text)
    material = [c for c in claims if c["material"]]
    non_material = [c for c in claims if not c["material"]]
    assert any("20%" in c["text"] for c in material)
    assert any("数据范围" in c["text"] for c in non_material)
    assert all("claim_key" in c and "text" in c for c in claims)


def test_is_supported_by_evidence():
    evidence = [{"claim": "复购贡献最大", "result_summary": "老客收入+18%"}]
    assert aq.is_supported_by_evidence("复购贡献最大", evidence) is True
    assert aq.is_supported_by_evidence("优惠券导致复购提升", evidence) is False


class _FakeState:
    def __init__(self, evidence, verification_reports=None):
        self.evidence_records = evidence
        self.verification_reports = verification_reports or []
        self.route_proposals = []
        self.cleaning_logs = []
        self.file_relationships = []
        self.data_understanding_bundles = []


def test_evaluate_fatal_blocks_unsupported_material_claim():
    state = _FakeState(evidence=[{"claim": "留存下降", "result_summary": "D7 较低"}])
    result = aq.evaluate_fatal(
        "买卡后消费提升了50%，是省钱卡直接导致的。", state
    )
    assert result["claim_delivery_ready"] is False
    assert any(b.startswith("unsupported_material_claim") for b in result["blockers"])


def test_evaluate_fatal_passes_when_claim_supported():
    state = _FakeState(evidence=[{"claim": "买卡后消费提升50%", "result_summary": "前后对比 +50%"}])
    result = aq.evaluate_fatal("买卡后消费提升了50%。", state)
    assert result["claim_delivery_ready"] is True
    assert result["blockers"] == []


def test_evaluate_fatal_folds_in_failed_agent_verification():
    state = _FakeState(
        evidence=[{"claim": "x", "result_summary": "x"}],
        verification_reports=[{"overall_status": "fail", "failed_count": 1, "downgraded_count": 0}],
    )
    result = aq.evaluate_fatal("x。", state)
    assert result["claim_delivery_ready"] is False
    assert "agent_verification_failed" in result["blockers"]


def test_evaluate_fatal_no_unsupported_blockers_when_no_evidence():
    # Diagnostic / rejection scenarios legitimately produce no EvidenceRecords;
    # the unsupported-material-claim gate must not fire en masse when there is
    # nothing to check support against (the soft 'rigor' dimension still judges).
    state = _FakeState(evidence=[])
    result = aq.evaluate_fatal("两个文件没有关联键，不能合并。收入增长20%。", state)
    assert result["claim_delivery_ready"] is True
    assert not any(b.startswith("unsupported_material_claim") for b in result["blockers"])


from data_agent.agent import quality_judge as qj


class _StubClient:
    def __init__(self, payload: str):
        self._payload = payload

    def chat(self, messages, tools=None, system=None):
        from data_agent.llm.client import Response

        return Response(text=self._payload)


def test_judge_absolute_parses_scores(monkeypatch):
    payload = '{"insight_depth": {"score": 4, "rationale": "解读到位"}, "rigor": {"score": 3, "rationale": "口径略缺"}}'
    out = qj.judge_absolute(
        answer_text="买卡后消费+50%，主要来自复购。",
        question="省钱卡表现如何？",
        data_brief={"datasets": [], "relationships": []},
        dimensions=["insight_depth", "rigor"],
        client=_StubClient(payload),
    )
    assert out["insight_depth"]["score"] == 4
    assert out["rigor"]["score"] == 3


def test_judge_absolute_returns_empty_on_garbage():
    out = qj.judge_absolute(
        answer_text="x",
        question="q",
        data_brief={"datasets": []},
        dimensions=["insight_depth"],
        client=_StubClient("not json at all"),
    )
    assert out == {}


def test_judge_pairwise_parses_verdicts():
    payload = '{"insight_depth": {"verdict": "worse", "rationale": "新答案更浅"}}'
    out = qj.judge_pairwise(
        baseline_answer="深答案",
        new_answer="浅答案",
        question="q",
        data_brief={"datasets": []},
        dimensions=["insight_depth"],
        client=_StubClient(payload),
    )
    assert out["insight_depth"]["verdict"] == "worse"


def test_judge_normalizes_verdict_casing_and_clamps_score():
    # Live judges sometimes return "Better" / out-of-range scores (e.g. 9).
    payload = '{"insight_depth": {"verdict": "Better", "score": 9, "rationale": "x"}}'
    out = qj.judge_absolute(
        answer_text="ans",
        question="q",
        data_brief={"datasets": []},
        dimensions=["insight_depth"],
        client=_StubClient(payload),
    )
    assert out["insight_depth"]["verdict"] == "better"
    assert out["insight_depth"]["score"] == 5
    assert out["insight_depth"]["rationale"] == "x"


def test_judge_normalizes_worsen_variant_to_worse():
    payload = '{"insight_depth": {"verdict": "Worsen", "rationale": "更浅"}}'
    out = qj.judge_pairwise(
        baseline_answer="深",
        new_answer="浅",
        question="q",
        data_brief={"datasets": []},
        dimensions=["insight_depth"],
        client=_StubClient(payload),
    )
    assert out["insight_depth"]["verdict"] == "worse"


from data_agent.agent import golden_answer_runner as gar


def test_evaluate_answer_composes_fatal_and_soft():
    state = _FakeState(evidence=[{"claim": "买卡后消费提升50%", "result_summary": "前后对比 +50%"}])
    payload = '{"insight_depth": {"score": 2, "rationale": "基本是数值描述"}}'
    out = gar.evaluate_answer(
        answer_text="买卡后消费提升了50%。",
        state=state,
        question="省钱卡表现？",
        dimensions=["insight_depth"],
        judge_client=_StubClient(payload),
    )
    assert out["fatal"]["claim_delivery_ready"] is True
    assert out["soft"]["absolute"]["insight_depth"]["score"] == 2
    assert out["soft"]["pairwise"] is None


def test_evaluate_answer_pairwise_when_baseline_given():
    state = _FakeState(evidence=[{"claim": "x", "result_summary": "x"}])
    payload = '{"insight_depth": {"verdict": "worse", "rationale": "更浅"}}'
    out = gar.evaluate_answer(
        answer_text="新答案",
        state=state,
        question="q",
        dimensions=["insight_depth"],
        baseline_answer="旧答案",
        judge_client=_StubClient(payload),
    )
    assert out["soft"]["pairwise"]["insight_depth"]["verdict"] == "worse"


def test_baseline_roundtrip(tmp_path):
    assert gar.read_baseline(tmp_path, "s1") is None
    gar.write_baseline(tmp_path, "s1", "旧答案")
    assert gar.read_baseline(tmp_path, "s1") == "旧答案"


import subprocess
import sys


@pytest.mark.skipif(not REFERENCE_DATA_AVAILABLE, reason="canonical reference data is not installed")
def test_cli_help_exits_zero():
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.run_golden_answer_quality", "--help"],
        cwd=WORKTREE_ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert "--manifest" in proc.stdout
    assert "--update-baseline" in proc.stdout


# --- Task 8: deterministic regression meta-tests (no live LLM) ---


def test_shallow_answer_scores_low_on_insight_depth():
    state = _FakeState(evidence=[{"claim": "消费提升50%", "result_summary": "+50%"}])
    shallow = "买卡后消费提升了50%。代金券使用1075次。订单71单。"
    payload = '{"insight_depth": {"score": 1, "rationale": "纯数值描述"}}'
    out = gar.evaluate_answer(
        shallow, state, "省钱卡表现？", ["insight_depth"], judge_client=_StubClient(payload)
    )
    assert out["soft"]["absolute"]["insight_depth"]["score"] == 1


def test_unsupported_causal_claim_is_fatal():
    state = _FakeState(evidence=[{"claim": "留存", "result_summary": "留存下降"}])
    out = gar.evaluate_answer(
        "省钱卡直接导致了复购提升30%。", state, "q", ["insight_depth"],
        judge_client=_StubClient('{"insight_depth": {"score": 5, "rationale": "x"}}'),
    )
    assert out["fatal"]["claim_delivery_ready"] is False


def test_pairwise_detects_regression():
    state = _FakeState(evidence=[{"claim": "x", "result_summary": "x"}])
    out = gar.evaluate_answer(
        "浅答案", state, "q", ["insight_depth"],
        baseline_answer="深答案",
        judge_client=_StubClient('{"insight_depth": {"verdict": "worse", "rationale": "新答案更浅"}}'),
    )
    assert out["soft"]["pairwise"]["insight_depth"]["verdict"] == "worse"


# --- Task 8: live smoke (OPT-IN, deviations from brief per controller) ---
# Brief gated on DATA_DIR + config.api_key, but this repo's .env ships a real
# API_KEY, so that gate would fire a live multi-minute full-agent turn inside
# the default pytest run. Gate on an explicit env var instead so the smoke
# only runs when a developer opts in.


@pytest.mark.skipif(
    os.environ.get("GOLDEN_LIVE_SMOKE") != "1",
    reason="live agent smoke; set GOLDEN_LIVE_SMOKE=1 to run",
)
def test_live_smoke_single_scenario():
    """Live LLM smoke: drives the real agent on one scenario. Opt-in only."""
    manifest = load_golden_manifest(MANIFEST)
    scenario = manifest["scenarios"][2]  # game_b_retention_depth (single file, cheapest)
    answer_text, state, _model_id = gar.drive_agent_for_scenario(scenario, DATA_DIR)
    assert answer_text
    out = gar.evaluate_answer(
        answer_text, state, scenario["business_question"], scenario["soft_dimension_focus"]
    )
    assert "fatal" in out and "soft" in out
    assert isinstance(out["soft"]["absolute"], dict)



def test_retained_driver_stages_tickets_without_parsing_or_guessing_a_card(tmp_path,monkeypatch):
    from data_agent.config import get_config
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    from data_agent.tools import registry as tool_registry
    import pandas as pd
    cfg=get_config();monkeypatch.setattr(cfg,'workspace_dir',tmp_path/'workspace')
    monkeypatch.setattr(cfg,'sessions_dir',tmp_path/'sessions')
    source=tmp_path/'input'/'original.csv';source.parent.mkdir();source.write_bytes(b'amount\n12\n45\n')
    original=source.read_bytes();observed=[];routing=tool_registry.get_read_only_tools
    def forbidden(*args,**kwargs):raise AssertionError('Ticket staging cannot parse a table or choose a business answer')
    monkeypatch.setattr(pd,'read_csv',forbidden)
    monkeypatch.setattr(AgentLoop,'resume_turn',forbidden)
    def pause(loop,question):
        assert not loop.context.workspace._publication_source_identities()
        assert question.startswith('Compare the original amount values.')
        tickets=loop._current_uploads['uploads'];assert len(tickets)==1
        assert tickets[0]['filename']=='original.csv'
        observed.append(loop.session_id)
        return SuspendedForConfirmation(suspension_id='exact_original_card',confirmation_id='exact_original_card',
            question='选择真实业务口径',options=[{'value':'net','label':'净额'},{'value':'gross','label':'毛额'}],
            context='independent original scope',snapshot={})
    monkeypatch.setattr(AgentLoop,'run_turn_structured',pause)
    scenario={'id':'ticket_boundary','required_files':['original.csv'],
        'business_question':'Compare the original amount values.'}
    with pytest.raises(gar.ScenarioNeedsConfirmation) as blocked:
        gar.drive_agent_for_scenario(scenario,source.parent,client=object())
    assert observed==[blocked.value.details['session_id']]
    assert blocked.value.details['confirmation_id']=='exact_original_card'
    assert [o['value'] for o in blocked.value.details['options']]==['net','gross']
    assert source.read_bytes()==original and tool_registry.get_read_only_tools is routing


def test_blocked_measurement_does_not_judge_an_unresolved_card_and_keeps_independent_cases(tmp_path,monkeypatch):
    from data_agent.agent.confirmation.models import SuspendedForConfirmation
    manifest=tmp_path/'manifest.json';data=tmp_path/'data';data.mkdir();(data/'x.csv').write_bytes(b'x\n1\n')
    scenarios=[{'id':name,'required_files':['x.csv'],'business_question':name,'soft_dimension_focus':[]}
               for name in ['blocked','independent']]
    manifest.write_text(json.dumps({'schema_version':gar.GOLDEN_MANIFEST_SCHEMA,'scenarios':scenarios}),encoding='utf-8')
    reached=[]
    def drive(scenario,*args,**kwargs):
        reached.append(scenario['id'])
        if scenario['id']=='blocked':
            card=SuspendedForConfirmation(suspension_id='original_card',question='原口径未选',options=[],context='',snapshot={})
            raise gar.ScenarioNeedsConfirmation('blocked','owned_session',card,model_id='fixture')
        return 'actual independent answer',_FakeState(evidence=[]),'fixture'
    monkeypatch.setattr(gar,'drive_agent_for_scenario',drive)
    evaluated=[]
    def evaluate(answer,*args,**kwargs):evaluated.append(answer);return {'controlled':'independent'}
    monkeypatch.setattr(gar,'evaluate_answer',evaluate)
    result=gar.run_golden_manifest(manifest,data,tmp_path/'results',agent_client=object(),judge_client=object())
    payload=json.loads(result.read_bytes())
    assert reached==['blocked','independent'] and evaluated==['actual independent answer']
    assert [s['status'] for s in payload['scenarios']]==['needs_confirmation','evaluated']
    assert payload['scenarios'][0]['confirmation_id']=='original_card'


@pytest.mark.parametrize('status,expected',[('evaluated',0),('needs_confirmation',1),('failed',1),('missing_required_files',1)])
def test_measurement_cli_outer_exit_distinguishes_undelivered_scenarios(tmp_path,monkeypatch,status,expected):
    from types import SimpleNamespace
    import scripts.run_golden_answer_quality as command
    path=tmp_path/'result.json';path.write_text(json.dumps({'scenarios':[{'id':'original','status':status}]}),encoding='utf-8')
    args=SimpleNamespace(manifest=tmp_path/'manifest.json',data_dir=tmp_path/'data',
        output_root=tmp_path/'output',baseline_dir=tmp_path/'baseline',update_baseline=False)
    monkeypatch.setattr(command,'_parse_args',lambda:args)
    monkeypatch.setattr(gar,'run_golden_manifest',lambda **kwargs:path)
    assert command.main()==expected
    assert not args.baseline_dir.exists()
