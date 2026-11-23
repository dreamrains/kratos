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






class _FakeState:
    def __init__(self, evidence, verification_reports=None):
        self.evidence_records = evidence
        self.verification_reports = verification_reports or []
        self.route_proposals = []
        self.cleaning_logs = []
        self.file_relationships = []
        self.data_understanding_bundles = []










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


def test_evaluate_answer_separates_unassessed_evidence_and_soft():
    state = _FakeState(evidence=[{"claim": "买卡后消费提升50%", "result_summary": "前后对比 +50%"}])
    payload = '{"insight_depth": {"score": 2, "rationale": "基本是数值描述"}}'
    out = gar.evaluate_answer(
        answer_text="买卡后消费提升了50%。",
        state=state,
        question="省钱卡表现？",
        dimensions=["insight_depth"],
        judge_client=_StubClient(payload),
    )
    assert out["evidence"]["status"]=="not_evaluated"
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


def test_soft_preference_cannot_certify_an_unsupported_causal_claim():
    state = _FakeState(evidence=[{"claim": "留存", "result_summary": "留存下降"}])
    out = gar.evaluate_answer(
        "省钱卡直接导致了复购提升30%。", state, "q", ["insight_depth"],
        judge_client=_StubClient('{"insight_depth": {"score": 5, "rationale": "x"}}'),
    )
    assert out["evidence"]["status"]=="not_evaluated"
    assert out["evidence"]["checked"]==[]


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
    assert "evidence" in out and "soft" in out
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
    path=tmp_path/'result.json';path.write_text(json.dumps({'schema_version':'golden_quality_results.v2','scenarios':[{'id':'original','status':status,
        'evaluation':{'evidence':{'status':'checked'}}}]}),encoding='utf-8')
    args=SimpleNamespace(manifest=tmp_path/'manifest.json',data_dir=tmp_path/'data',
        output_root=tmp_path/'output',baseline_dir=tmp_path/'baseline',update_baseline=False)
    monkeypatch.setattr(command,'_parse_args',lambda:args)
    monkeypatch.setattr(gar,'run_golden_manifest',lambda **kwargs:path)
    assert command.main()==expected
    assert not args.baseline_dir.exists()


def _checked_measurement_unit(monkeypatch,answer_text,value):
    """Independent numerical diagnostic input; production qualification is stubbed explicitly."""
    from data_agent.agent.publication.contracts import digest
    import data_agent.agent.publication.accepted_answers as answers
    import data_agent.agent.publication.answer_source as sources
    state=_FakeState(evidence=[])
    state.session_id='quality-unit';state.project_name='quality-unit'
    ref={'answer_id':'aa_exact','path':'analyses/exact.json','sha256':'sha256:'+'0'*64,
         'content_sha256':digest(answer_text)}
    state.accepted_answers=[ref]
    product={'id':'actual_growth','value':value,'target':{'tool':'compare_periods','statistic':'relative_change'},
             'basis_refs':[{'receipt_id':'receipt_exact','result_path':['metrics','growth']} ]}
    answer={'body':answer_text,'source_snapshot':{'data_identities':{}},'requirement_outcomes':[]}
    monkeypatch.setattr(answers,'read_answer',lambda session,reference:answer if reference==ref else None)
    monkeypatch.setattr(sources,'_baseline_product_views',lambda *args,**kwargs:{'claim':{'actual_growth':product},'artifact':{},'effect':{}})
    return state,{'id':'independent_growth','kind':'claim','product_ref':'actual_growth','path':['value'],'expected':20}


@pytest.mark.parametrize('wording,value,expected',[
    ('收入增长20%。',-20,'failed'),
    ('收入增长20%。',50,'failed'),
    ('较基期多出五分之一。',20,'checked'),
])
def test_lexical_similarity_cannot_certify_evidence_support(tmp_path,monkeypatch,wording,value,expected):
    state,oracle=_checked_measurement_unit(monkeypatch,wording,value)
    result=aq.measure_evidence(wording,state,oracles=[oracle])
    assert result['status']==expected
    assert bool(result['failed'])==(expected=='failed')
    assert not result['not_evaluated']
    assert not {'global_publish_gate','claim_delivery_ready','fatal'}&result.keys()


def test_quality_report_marks_missing_witness_as_not_evaluated():
    state=_FakeState(evidence=[{'claim':'收入增长20%','result_summary':'收入增长20%'}])
    result=aq.measure_evidence('收入增长20%。',state)
    assert result['status']=='not_evaluated' and not result['checked']
    assert {row['check'] for row in result['not_evaluated']}=={'accepted_answer','independent_oracles'}


def test_real_verification_failure_survives_missing_quality_original():
    state=_FakeState(evidence=[],verification_reports=[{'overall_status':'fail','failed_count':1}])
    result=aq.measure_evidence('无数字关键词的必要结论。',state)
    assert result['status']=='failed'
    assert result['failed']==[{'check':'agent_verification','reason':'fail','report_index':0}]
    assert result['not_evaluated']


def test_independent_required_member_missing_is_a_failure(monkeypatch):
    state,oracle=_checked_measurement_unit(monkeypatch,'所需结论。',20)
    oracle['product_ref']='necessary_but_omitted'
    result=aq.measure_evidence('所需结论。',state,oracles=[oracle])
    assert result['status']=='failed'
    assert result['failed'][0]['reason']=='required_member_missing_or_ambiguous'


def test_registered_quality_original_failure_is_not_an_empty_pass(monkeypatch):
    from data_agent.agent.publication.contracts import ContractError
    import data_agent.agent.publication.accepted_answers as answers
    state,oracle=_checked_measurement_unit(monkeypatch,'收入增长20%。',20)
    def bad_original(*args):raise ContractError('answer_digest','wrong SHA')
    monkeypatch.setattr(answers,'read_answer',bad_original)
    result=aq.measure_evidence('收入增长20%。',state,oracles=[oracle])
    assert result['status']=='failed' and result['failed'][0]['reason']=='answer_digest'
    assert result['not_evaluated'][0]['reason']=='accepted_original_unavailable'


from tests.test_trusted_publication_semantics import engine


def test_measurement_reads_normal_saved_aa_and_an_independent_original_value(engine):
    from copy import deepcopy
    from data_agent.agent.answer_quality import measure_evidence
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import run,seed
    loop,cfg=engine
    seed(loop)
    model,result=run(loop,'报告orders的amount原合计。',[
        ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})])
    state=loop.context.analysis_state
    reference=deepcopy(state.accepted_answers[-1])
    answer=read_answer(loop.session_id,reference)
    path=cfg.sessions_resolved/loop.session_id/reference['path']
    original=path.read_bytes()
    oracle={'id':'original-amount-total','kind':'claim',
        'target':{'tool':'describe_dataset','statistic':'sum','metric':'amount'},
        'path':['value'],'expected':180}
    evidence=measure_evidence(answer['body'],state,answer_ref=reference,oracles=[oracle])
    assert evidence['status']=='checked',evidence
    failed=measure_evidence(answer['body'],state,answer_ref=reference,oracles=[{**oracle,'expected':181}])
    assert failed['status']=='failed',failed
    unknown=measure_evidence(answer['body'],state,answer_ref=reference)
    assert unknown['status']=='not_evaluated',unknown
    assert path.read_bytes()==original
    assert len(model.authorization_requests)==len(model.audit_requests)==1
    assert len([r for r in state.tool_receipts if r['tool_name']=='describe_dataset'])==1
