from __future__ import annotations

from data_agent.session.history import committed_answer_refs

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
    def __init__(self, payload: str, *, finish_reason='stop',tool_calls=(),error=None):
        self._payload = payload
        self.finish_reason=finish_reason
        self.tool_calls=tool_calls
        self.error=error
        self.calls=[]

    def chat(self, messages, tools=None, system=None):
        from data_agent.llm.client import Response

        self.calls.append({'messages':messages,'tools':tools,'system':system})
        if self.error is not None:raise self.error
        return Response(text=self._payload,finish_reason=self.finish_reason,tool_calls=list(self.tool_calls))


def test_judge_absolute_parses_scores(monkeypatch):
    payload = '{"insight_depth": {"score": 4, "rationale": "解读到位"}, "rigor": {"score": 3, "rationale": "口径略缺"}}'
    out = qj.judge_absolute(
        answer_text="买卡后消费+50%，主要来自复购。",
        question="省钱卡表现如何？",
        data_brief={"datasets": [], "relationships": []},
        dimensions=["insight_depth", "rigor"],
        client=_StubClient(payload),
    )
    assert out["dimensions"]["insight_depth"]["score"] == 4
    assert out["dimensions"]["rigor"]["score"] == 3


def test_judge_absolute_preserves_garbage_as_unassessed_original():
    out = qj.judge_absolute(
        answer_text="x",
        question="q",
        data_brief={"datasets": []},
        dimensions=["insight_depth"],
        client=_StubClient("not json at all"),
    )
    assert out['dimensions']=={'insight_depth':{'status':'not_evaluated','reason':'invalid_json'}}
    assert out['response']['text']=='not json at all'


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
    assert out["dimensions"]["insight_depth"]["verdict"] == "worse"


def test_judge_preserves_old_malformed_score_without_clamping_or_accepting_extra_fields():
    # Original malformed response stays as data; neither 9 nor a second mode
    # becomes a checked score or verdict.
    payload = '{"insight_depth": {"verdict": "Better", "score": 9, "rationale": "x"}}'
    out = qj.judge_absolute(
        answer_text="ans",
        question="q",
        data_brief={"datasets": []},
        dimensions=["insight_depth"],
        client=_StubClient(payload),
    )
    assert out['dimensions']['insight_depth']=={'status':'not_evaluated','reason':'invalid_dimension_shape'}
    assert out['response']['text']==payload


def test_judge_unknown_worsen_variant_is_not_a_valid_worse_or_same():
    payload = '{"insight_depth": {"verdict": "Worsen", "rationale": "更浅"}}'
    out = qj.judge_pairwise(
        baseline_answer="深",
        new_answer="浅",
        question="q",
        data_brief={"datasets": []},
        dimensions=["insight_depth"],
        client=_StubClient(payload),
    )
    assert out['dimensions']['insight_depth']=={'status':'not_evaluated','reason':'invalid_verdict'}
    assert out['response']['text']==payload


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
    assert out["soft"]["absolute"]["dimensions"]["insight_depth"]["score"] == 2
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
    assert out["soft"]["pairwise"]["dimensions"]["insight_depth"]["verdict"] == "worse"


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
    assert out["soft"]["absolute"]["dimensions"]["insight_depth"]["score"] == 1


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
    assert out["soft"]["pairwise"]["dimensions"]["insight_depth"]["verdict"] == "worse"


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
    original_evaluate=gar.evaluate_answer
    def evaluate(answer,*args,**kwargs):
        evaluated.append(answer)
        return original_evaluate(answer,*args,**kwargs)
    monkeypatch.setattr(gar,'evaluate_answer',evaluate)
    no_judge=_StubClient('Unused: no soft dimensions are requested.')
    result=gar.run_golden_manifest(manifest,data,tmp_path/'results',agent_client=object(),judge_client=no_judge)
    payload=json.loads(result.read_bytes())
    assert reached==['blocked','independent'] and evaluated==['actual independent answer']
    assert [s['status'] for s in payload['scenarios']]==['needs_confirmation','evaluated']
    assert payload['scenarios'][0]['confirmation_id']=='original_card'
    assert no_judge.calls==[] and payload['run']['judge_model'] is None
    assert payload['summary']=={'checked':0,'failed':0,'not_evaluated':2}
    assert payload['soft_summary']=={mode:{'checked':0,'not_evaluated':0} for mode in ('absolute','pairwise')}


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
    from data_agent.agent import answer_quality
    monkeypatch.setattr(answer_quality, 'committed_answer_refs', lambda sid: [ref] if sid == state.session_id else [])
    product={'id':'actual_growth','value':value,'target':{'tool':'compare_periods','statistic':'relative_change'},
             'basis_refs':[{'receipt_id':'receipt_exact','result_path':['metrics','growth']} ]}
    answer={'body':answer_text,'source_snapshot':{'data_identities':{},'requirements':[]},'requirement_outcomes':[]}
    monkeypatch.setattr(answers,'read_answer',lambda session,reference:answer if reference==ref else None)
    monkeypatch.setattr(sources,'_baseline_product_views',lambda *args,**kwargs:{'claim':{'actual_growth':product},'artifact':{},'effect':{}})
    monkeypatch.setattr(sources,'build_view',lambda *args,**kwargs:({'claims':[{'id':product['id'],'value':value}], 'body':answer_text},{}))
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
    assert result['status']=='not_evaluated' and not result['checked'] and result['formal_members'] is None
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
    assert result['status']=='failed' and result['failed'][0]['reason']=='answer_digest' and result['formal_members'] is None
    assert result['not_evaluated'][0]['reason']=='accepted_original_unavailable'


from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('selected',[False,True])
def test_measurement_reads_normal_saved_aa_and_an_independent_original_value(engine,selected):
    from copy import deepcopy
    from data_agent.agent.answer_quality import measure_evidence
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_native_business_contracts import run,seed
    loop,cfg=engine
    seed(loop)
    model,result=run(loop,'报告orders的amount原合计。',[
        ('describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})],
        product_filters=[{'kind':'claim','tool':'describe_dataset','statistic':'sum','metric':'amount'}] if selected else [],
        )
    state=loop.context.analysis_state
    reference=deepcopy(committed_answer_refs(state.session_id)[-1])
    answer=read_answer(loop.session_id,reference)
    path=cfg.sessions_resolved/loop.session_id/reference['path']
    original=path.read_bytes()
    oracle={'id':'original-amount-total','kind':'claim',
        'target':{'tool':'describe_dataset','statistic':'sum','metric':'amount'},
        'path':['value'],'expected':180}
    evidence=measure_evidence(answer['body'],state,answer_ref=reference,oracles=[oracle])
    if not selected:
        assert any(c['value']==180 and c['target'].get('metric')=='amount'
                   for c in answer['source_snapshot']['claims'])
        assert evidence['status']=='failed' and evidence['formal_members']['claims']==[]
        assert any(row['reason']=='required_member_missing_or_ambiguous' for row in evidence['failed'])
        assert path.read_bytes()==original
        return
    assert evidence['status']=='checked',evidence
    # The existing soft judge receives actual selected 180 and its source
    # identity, not only a product hash. It still cannot replace the oracle.
    members=evidence['formal_members']
    assert any(row['value']==180 and row['target'].get('metric')=='amount' for row in members['claims'])
    assert 'body' not in members and 'source_snapshot' not in members
    assert members['answer_id']==answer['answer_id'] and members['source_versions']
    judge=_StubClient('{"rigor":{"score":4,"rationale":"Fixed soft assessment, not a truth oracle."}}')
    evaluated=gar.evaluate_answer(answer['body'],state,'报告orders的amount原合计。',['rigor'],
        judge_client=judge,answer_ref=reference,oracles=[oracle])
    assert evaluated['evidence']['status']=='checked' and len(judge.calls)==1
    from data_agent.agent.answer_quality import build_judge_context
    context=build_judge_context(state,'报告orders的amount原合计。',evidence=evaluated['evidence'])
    assert context['data_brief']['evidence_diagnostics']['formal_members']==members
    actual=json.loads(judge.calls[0]['messages'][0]['content'].split('Data brief (not raw rows): ',1)[1].split('\nAnswer to assess:',1)[0])
    assert actual['evidence_diagnostics']['formal_members']==members

    failed=measure_evidence(answer['body'],state,answer_ref=reference,oracles=[{**oracle,'expected':181}])
    assert failed['status']=='failed',failed
    unknown=measure_evidence(answer['body'],state,answer_ref=reference)
    assert unknown['status']=='not_evaluated',unknown
    assert path.read_bytes()==original
    assert len([r for r in state.tool_receipts if r['tool_name']=='describe_dataset'])==1


@pytest.mark.parametrize('score',[True,None,'4',4.0,4.4,0,9,float('nan'),float('inf'),float('-inf'),{},[]])
def test_invalid_soft_score_preserves_a_valid_sibling_and_exact_response(score):
    payload=json.dumps({'insight_depth':{'score':score,'rationale':'invalid original score'},
                        'rigor':{'score':4,'rationale':'checked sibling'}},ensure_ascii=False)
    client=_StubClient(payload)
    out=qj.judge_absolute('original answer','original question',{},['insight_depth','rigor'],client=client)
    assert out['dimensions']['insight_depth']=={'status':'not_evaluated','reason':'invalid_score'}
    assert out['dimensions']['rigor']=={'status':'checked','score':4,'rationale':'checked sibling'}
    assert out['response']['text']==payload and len(client.calls)==1
    assert out['request']=={'system':client.calls[0]['system'],'user':client.calls[0]['messages'][0]['content']}
    json.dumps(out,allow_nan=False)  # Invalid numerals are original text, never checked/report numeric values.


@pytest.mark.parametrize('verdict,canonical',[
    ('Better','better'),('SAME','same'),('worse','worse'),('Worsen',None),('tie',None),
    ('neutral',None),('good',None),('unknown',None),(None,None),(1,None),(True,None)])
def test_pairwise_only_normalizes_the_closed_verdict_enum(verdict,canonical):
    payload=json.dumps({'insight_depth':{'verdict':verdict,'rationale':'original rationale'},
                        'rigor':{'verdict':'worse','rationale':'valid independent dimension'}})
    client=_StubClient(payload)
    out=qj.judge_pairwise('baseline','new answer','question',{},['insight_depth','rigor'],client=client)
    row=out['dimensions']['insight_depth']
    if canonical is None:
        assert row=={'status':'not_evaluated','reason':'invalid_verdict'}
    else:
        assert row=={'status':'checked','verdict':canonical,'rationale':'original rationale'}
    assert out['dimensions']['rigor']['verdict']=='worse' and out['dimensions']['rigor']['status']=='checked'
    assert out['response']['text']==payload and len(client.calls)==1


@pytest.mark.parametrize('bad_dimension',[
    {},None,3,{'rationale':'no score'},{'score':3},{'score':3,'rationale':''},
    {'score':3,'rationale':False},{'score':3,'rationale':'text','unexpected':'raw metadata'}])
def test_malformed_and_missing_soft_dimensions_do_not_hide_valid_measurements(bad_dimension):
    payload=json.dumps({'rigor':{'score':5,'rationale':'valid'},'insight_depth':bad_dimension,
                        'unsolicited_dimension':{'score':5,'rationale':'not requested'}})
    out=qj.judge_absolute('answer','question',{},['rigor','insight_depth','guidance'],client=_StubClient(payload))
    assert set(out['dimensions'])=={'rigor','insight_depth','guidance'}
    assert out['dimensions']['rigor']['status']=='checked' and out['dimensions']['rigor']['score']==5
    assert out['dimensions']['insight_depth']['status']=='not_evaluated'
    assert out['dimensions']['guidance']=={'status':'not_evaluated','reason':'missing_dimension'}
    assert out['response']['text']==payload


@pytest.mark.parametrize('payload',[
    '{"rigor":{"score":1,"rationale":"first"},"rigor":{"score":5,"rationale":"second"}}',
    '{"rigor":{"score":1,"score":5,"rationale":"duplicate"}}',
    '{"rigor":{"score":5,"rationale":"ok"}} {"rigor":{"score":1,"rationale":"second JSON"}}',
    'preface {"rigor":{"score":5,"rationale":"ok"}}',
    '```json\n{"rigor":{"score":5,"rationale":"ok"}}\n```',
    '{"rigor":{"score":5,"rationale":"truncated"}', '[]'])
def test_soft_judge_requires_one_complete_unambiguous_json_object(payload):
    client=_StubClient(payload)
    out=qj.judge_absolute('answer','question',{},['rigor'],client=client)
    assert out['dimensions']['rigor']['status']=='not_evaluated'
    assert 'score' not in out['dimensions']['rigor']
    assert out['response']['text']==payload and len(client.calls)==1


@pytest.mark.parametrize('finish_reason',['length','content_filter',None,'tool_calls'])
def test_nonfinal_judge_response_never_becomes_a_checked_measurement(finish_reason):
    payload='{"rigor":{"score":5,"rationale":"Complete JSON alone is insufficient."}}'
    client=_StubClient(payload,finish_reason=finish_reason)
    out=qj.judge_absolute('answer','question',{},['rigor'],client=client)
    assert out['dimensions']['rigor']=={'status':'not_evaluated','reason':'incomplete_response'}
    assert out['response']['text']==payload and out['response']['finish_reason']==finish_reason
    assert len(client.calls)==1


def test_unavailable_or_tool_calling_judge_keeps_originals_without_a_retry():
    from data_agent.llm.client import ToolCall
    for client,reason in [(_StubClient('',error=TimeoutError('controlled fixture timeout')),'judge_unavailable'),
            (_StubClient('{"rigor":{"score":5,"rationale":"not a final score"}}',
                tool_calls=[ToolCall('unexpected','calculate',{},raw_arguments='{}')]),'unexpected_tool_calls')]:
        out=qj.judge_absolute('answer','question',{},['rigor'],client=client)
        assert out['dimensions']['rigor']=={'status':'not_evaluated','reason':reason}
        assert len(client.calls)==1 and out['request']
    assert out['response']['tool_calls']==[{'name':'calculate','raw_arguments':'{}'}]


def test_empty_or_unknown_soft_dimensions_do_not_initialize_or_call_a_judge(monkeypatch):
    def forbidden():raise AssertionError('No valid requested dimension needs a model request')
    monkeypatch.setattr(qj,'_get_judge_client',forbidden)
    assert qj.judge_absolute('answer','question',{},[])=={'dimensions':{},'request':None,'response':None}
    out=qj.judge_absolute('answer','question',{},['unknown'])
    assert out=={'dimensions':{'unknown':{'status':'not_evaluated','reason':'unknown_dimension'}},
                'request':None,'response':None}


def test_soft_judge_receives_original_expression_with_the_same_analysis_rubric():
    # This checks supplied material and transport, not natural semantic scores.
    originals=[('Margin declined by 20%; the amount unit is unknown.','Explain the observed change.'),
               ('利润率下降20%；金额单位未知。','解释观测变化。')]
    systems=[]
    for answer,question in originals:
        client=_StubClient('{"rigor":{"score":4,"rationale":"fixed transport observation"}}')
        out=qj.judge_absolute(answer,question,{'unit':None},['rigor'],client=client)
        assert len(client.calls)==1 and out['dimensions']['rigor']['status']=='checked'
        actual=client.calls[0];systems.append(actual['system'])
        assert answer in actual['messages'][0]['content'] and question in actual['messages'][0]['content']
        assert qj._rubric_block(['rigor']) in actual['messages'][0]['content']
    assert systems==[qj._SYSTEM,qj._SYSTEM]


def test_golden_v2_serializes_partial_soft_measurements_and_actual_judge_originals(tmp_path,monkeypatch):
    manifest=tmp_path/'manifest.json';data=tmp_path/'data';data.mkdir();(data/'x.csv').write_bytes(b'x\n1\n')
    manifest.write_text(json.dumps({'schema_version':gar.GOLDEN_MANIFEST_SCHEMA,'scenarios':[
        {'id':'partial_soft','required_files':['x.csv'],'business_question':'Assess observed values.',
         'soft_dimension_focus':['rigor','insight_depth']}]}),encoding='utf-8')
    monkeypatch.setattr(gar,'drive_agent_for_scenario',lambda *args,**kwargs:
        ('Observed value, unknown source unit.',_FakeState(evidence=[]),'fixed-analysis-author'))
    payload='{"rigor":{"score":4,"rationale":"valid original"},"insight_depth":{"score":NaN,"rationale":"invalid original"}}'
    judge=_StubClient(payload);judge.model_id='fixed-reviewer'
    path=gar.run_golden_manifest(manifest,data,tmp_path/'results',agent_client=object(),judge_client=judge)
    report=json.loads(path.read_bytes())
    assert report['schema_version']=='golden_quality_results.v2'
    assert report['summary']=={'checked':0,'failed':0,'not_evaluated':1}
    assert report['soft_summary']=={'absolute':{'checked':1,'not_evaluated':1},
                                    'pairwise':{'checked':0,'not_evaluated':0}}
    measured=report['scenarios'][0]['evaluation']['soft']['absolute']
    assert measured['dimensions']['rigor']['score']==4
    assert measured['dimensions']['insight_depth']=={'status':'not_evaluated','reason':'invalid_score'}
    assert measured['response']['text']==payload and report['run']['judge_model']=='fixed-reviewer'
    assert measured['request']=={'system':judge.calls[0]['system'],'user':judge.calls[0]['messages'][0]['content']}
    assert len(judge.calls)==1
    json.dumps(report,allow_nan=False)
