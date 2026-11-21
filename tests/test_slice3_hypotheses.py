"""Original hypothesis receipts, competing explanations, evidence, and current plans."""

from __future__ import annotations
from tests.support.publication_runtime import declare_review_original
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner
from tests.support.hypothesis_cases import register_amount_candidates, amount_candidates

import json
from pathlib import Path

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as _CURRENT_ANSWER_SCHEMA
from data_agent.agent.publication.contracts import encode
from data_agent.tools.registry import registry

from tests.support.publication_runtime import _NativeProductModel as _NativeOriginalModel
from tests.support.slice3_original_inputs import _h_scope_formal_plan
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("route",["direct","registry"])
@pytest.mark.parametrize("source",["current","changed_version","missing_original"])
def test_original_q14_real_hypothesis_producer_and_unresolved_explanations(engine,tmp_path,route,source):
    from data_agent.agent.hypotheses import persist_hypothesis_set,hydrate_hypothesis_refs
    from tests.test_trusted_publication_runtime import request
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;path=cfg.workspace_resolved/'sales.csv';path.parent.mkdir(parents=True,exist_ok=True);path.write_text('day,amount\n2026-09-01,10\n2026-09-02,20\n2026-09-03,30\n',encoding='utf-8');load_data(str(path),'sales');assert loop.context.workspace.exists('sales')
    state=loop.context.analysis_state;content='请提出并检验至少两种竞争性假设，分析sales的amount描述性趋势；没有对照时原因保持未决。'
    request(loop,content,{'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['amount']}})
    state.analysis_plan['method_plan'][0]['dataset_contract_ids']=[r['id'] for r in state.dataset_contracts if r.get('dataset')=='sales']
    _h_bind_original_business(loop,route,['sales'],content,proposals=[
        ('propose_hypotheses',{'data':'sales','candidates':amount_candidates(statement='amount has a directional trend over time in sales.')}),
        ('analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'})])
    _h_commit_original_fixture_after_business(loop,content)
    payload=register_amount_candidates(loop,route,'sales',statement='amount has a directional trend over time in sales.');assert len(payload['hypotheses'])>=2
    rid,raw,summary=_p1_original_call(loop,route,'analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'})
    assert rid and raw and not raw.get('error'),summary
    if source=='changed_version':loop.context.workspace.add('sales',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[90.,80.,70.]}))
    elif source=='missing_original':
        original=Path(next(r['artifact_path'] for r in state.dataset_contracts if r.get('dataset')=='sales'));original_raw=original.read_bytes();original.rename(original.with_suffix('.preserved'));assert original.with_suffix('.preserved').read_bytes()==original_raw and not original.exists()
    hypotheses=hydrate_hypothesis_refs(state.hypothesis_sets)[-1];snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop);host=snapshot.as_dict()
    from tests.test_trusted_publication_runtime import draft
    reviewer=_HOriginalPublicReview(content);loop.auxiliary_llm_client=reviewer
    from tests.support.review_observation import observe_review
    with observe_review(reviewer):
        body,error=_publication_owner.publish(loop,component_draft(snapshot,sections=json.loads(draft(snapshot))['sections']))
    (tmp_path/'q14-cross.json').write_text(json.dumps({'route':route,'actual_public_review':reviewer.audit_requests,'hypotheses':hypotheses,'raw':raw,'host':host,'body':body,'error':error,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    assert len({h['claim'] for h in hypotheses['hypotheses']})>=2
    hids={h['id'] for h in hypotheses['hypotheses']}
    current_parts=[p for p in host.get('hypotheses',[]) if p['hypothesis_id'] in hids]
    relations=[t for t in loop._accepted_answer['render_trace'] if t.get('kind')=='hypothesis' and t.get('ref') in hids]
    if source=='current':
        assert all(h['claim'] in body for h in hypotheses['hypotheses'])
        assert all(p['source_data_identity']==hypotheses['source_data_identity'] for p in current_parts)
        assert {p['hypothesis_id'] for p in current_parts}==hids and {t['ref'] for t in relations}==hids
        assert all(t['semantic_reviewed'] is True for t in relations)
        descriptive={h['id'] for h in hypotheses['hypotheses'] if h['claim_type']=='descriptive'}
        assert all(t['relation']==('supported' if t['ref'] in descriptive else 'unresolved') for t in relations)
    else:
        assert all(not part['claim_refs'] for part in current_parts)
        assert not any(t['relation'] in {'supported','refuted','contested'} and t.get('disposition')=='accepted' for t in relations)
        assert not any(t.get('purpose')=='conditional_action' and t.get('disposition')=='accepted' for t in loop._accepted_answer['render_trace'])
        if source=='changed_version':
            assert hypotheses['source_data_identity']!=loop.context.workspace._publication_data_identity('sales')
            assert not current_parts and not relations
        else:
            assert original.with_suffix('.preserved').is_file() and not original.exists()
            assert any(g.get('code')=='source_trust' and g.get('receipt_id')==rid for g in loop._publication_runtime[3])
    assert all(h['status'] not in {'supported','refuted'} for h in hypotheses['hypotheses'] if h['claim_type']!='descriptive')
    assert not loop.context.analysis_state.pending_confirmations
    # Pending candidates create no closed-fact gap before the same audit;
    # actual review/current-source outcomes remain independently checked.
    assert not any(c.get('derivation',{}).get('operator')=='hypothesis_relation' for c in host['claims'])


def test_original_q14_normal_competing_hypotheses_actual_evidence_and_unresolved_causes(engine,tmp_path):
    import re
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response,ToolCall
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    from data_agent.agent.hypotheses import hydrate_hypothesis_refs
    content='加载附件将其命名为sales；请提出并检验至少两种竞争性假设，解释amount变化；比较2026-09-01至2026-09-01与2026-09-03至2026-09-03，缺少对照时原因与随机噪声解释保持未决，不要求我选技术路线。'
    spec={'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['amount']}}
    descriptive='sales的后期amount高于前期。';causal='渠道构成导致sales的amount增加。';noise='随机噪声导致sales的amount增加。'
    actions=[('propose_hypotheses',{'data':'sales','candidates':[{'statement':text,'claim_type':kind,'target_metrics':['amount']} for text,kind in [(descriptive,'descriptive'),(causal,'causal'),(noise,'causal')]]}),
        ('compare_periods',{'name':'sales','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-01','period_b':'2026-09-03~2026-09-03'})]
    model=_NativeProductModel(content,'sales',actions[-1][0],actions[-1][1],[],actions[:-1],expected_result_available=False,
        terminal_content=[{'purpose':'limitation','text':'渠道与噪声是未决的竞争解释；当前描述比较未执行因果识别，原因仍未完成。'}])
    model.hypothesis_relations={descriptive:'supported',causal:'unresolved',noise:'unresolved'}
    reviewer=_HOriginalPublicReview(content,texts=['渠道与噪声是未决的竞争解释；当前描述比较未执行因果识别，原因仍未完成。'],expected_result_available=False)
    loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[10.,20.,30.]})],'original_q14_hypotheses',auxiliary_client=reviewer)
    sets=hydrate_hypothesis_refs(loop.context.analysis_state.hypothesis_sets);h=sets[-1]['hypotheses']
    (tmp_path/'q14-normal-hypotheses.json').write_text(json.dumps({'hypotheses':sets,'answer':answer,'calls':model.calls,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    assert not reviewer.review_failures,reviewer.review_failures
    assert reviewer.host_requests and reviewer.audit_requests
    traces=[p for p in answer['render_trace'] if p['kind']=='hypothesis']
    assert len(traces)==3 and sorted(t['relation'] for t in traces)==['supported','unresolved','unresolved']
    assert all(text in answer['body'] for text in [descriptive,causal,noise])
    values={c['label']:c['value'] for c in answer['source_snapshot']['claims']}
    assert values['amount：前期']==10. and values['amount：后期']==30. and values['amount：差值']==20.
    assert not any(c.get('target',{}).get('statistic')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    assert answer['requirement_outcomes'][0]['status']=='partial' and '未决' in answer['body']
    assert [n for n in model.calls if n not in {'tool_search','load_data'}]==['start_analysis','propose_hypotheses','compare_periods'] and not loop.context.analysis_state.pending_confirmations
    assert len(reviewer.audit_requests)==1 and not model.audit_requests


def _h_bind_original_business(loop,route,names,content,*,proposals=()):
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.agent.publication.turns import current_business_owner
    from data_agent.session.history import load_canonical_history
    original=next(m for m in reversed(load_canonical_history(loop.session_id).messages) if m.get('role')=='user' and m.get('request_id'))
    assert original['content']==content
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.llm.client import ToolCall
    actions=[('start_analysis',{'datasets':names}),*proposals]
    calls=[ToolCall('original_h_action_'+str(i),name,args) for i,(name,args) in enumerate(actions)]
    kernel_request_frame(loop,[name for name,_ in actions],proposed=calls)
    rid,started=native_tool_receipt(loop,route,'start_analysis',{'datasets':names})
    assert rid and started['status']=='started',started
    if proposals:
        kernel_request_frame(loop,[name for name,_ in proposals],proposed=calls[1:])
    owner=current_business_owner(loop)
    assert owner and owner['id']==started['business_requirement_id'] and owner['original_text']==content
    return owner


def _h_commit_original_fixture_after_business(loop, content):
    """Submit the original fixture declarations under the actual selected owner."""
    from copy import deepcopy
    from data_agent.agent.publication.turns import current_business_owner
    from data_agent.tools.analysis_flow import commit_analysis_plan
    state = loop.context.analysis_state
    owner = current_business_owner(loop)
    assert owner and owner['original_text'] == content
    original = deepcopy(state.analysis_plan)
    assert len(original['method_plan']) == 1
    assert original['method_plan'][0]['step_id'] == 'fixture'
    assert all(d['kind'] == 'hypothesis'
               for step in original['method_plan'] for d in step['required_deliveries'])
    raw = deepcopy(original)
    # These are host-derived execution identities, not original business inputs.
    for key in ('id', 'plan_sha256', 'created_at', 'review_status', 'workflow_id'):
        raw.pop(key, None)
    raw['requirement_revision'] = state.requirement_revision
    for step in raw['method_plan']:
        step.pop('plan_id', None)
        step.pop('requirement_ids', None)
        for delivery in step['required_deliveries']:
            delivery.pop('id', None)
            # This is a new legal proposal to the real validator, never a write
            # to the old requirement, an existing receipt or its frozen owner.
            delivery['requirement_id'] = owner['id']
    actual = commit_analysis_plan(raw)['plan']
    assert state.analysis_plan == actual
    assert actual['goal'] == original['goal']
    for old, new in zip(original['method_plan'], actual['method_plan'], strict=True):
        for key in ('step_id', 'goal', 'expected_output', 'dataset_inputs',
                    'combination_mode', 'evidence_requirements', 'method', 'method_parameters'):
            assert new.get(key) == old.get(key)
        assert new['requirement_ids'] == [owner['id']]
        assert [(d['kind'], d['label'], d['scope']) for d in new['required_deliveries']] == [
            (d['kind'], d['label'], d['scope']) for d in old['required_deliveries']]
        assert all(d['requirement_id'] == owner['id'] for d in new['required_deliveries'])
    return actual




def _h_original_public_relation(request,part):
    claims=[c for c in request['claims'] if c['id'] in part['claim_refs']]
    assert all(c['target'].get('dataset')==part['dataset'] for c in claims)
    if part['claim_type']!='descriptive':return 'unresolved',[],['描述测量未识别替代原因、噪声或总体基线；原因保持未决。']
    text=part['text'];dataset=part['dataset']
    # Actual H03 public execution provenance is host-projected from the same
    # frozen candidate. Original no-cross-plan input requires exact applicability.
    original_texts=[r['source_request'] for r in request['requirements']]
    if any('不继承其他对象或其他正式计划的证据' in t for t in original_texts) and claims:
        execution=request['hypothesis_execution_contexts'][part['execution_context_ref']];current=execution['current_plan']
        assert current['id'] and execution['executions']
        applicable={r['receipt_id'] for r in execution['executions'] if any(r['step']==s for s in current['steps'])}
        bases={row['claim_id']:{b['receipt_id'] for b in row['bases']} for row in execution['claim_bases']}
        claims=[c for c in claims if bases[c['id']]<=applicable]
    if text==f'amount has a directional trend over time in {dataset}.':
        matches=[c for c in claims if c['target'].get('tool')=='analyze_time_series' and c['target'].get('business_product',{}).get('parameters',{}).get('time_series_output')=='trend']
        assert len(matches)<=1
        if not matches:return 'unresolved',[],['没有该完整命题在当前对象及正式步骤上的趋势测量。']
        slope=matches[0]['value']['slope'];assert slope in (1.,10.)
        return 'supported',[matches[0]['id']],['只支持原当前记录内的描述趋势，不授因果或外推。']
    predicates={f'amount changed between the compared periods in {dataset}.':'different',f'{dataset}在这两个原窗口的amount合计不同。':'different','sales的两期amount合计相等。':'equal','sales的后期amount高于前期。':'increased'}
    assert text in predicates,('Unknown original full proposition',text)
    comparisons=[c for c in claims if c['target'].get('tool')=='compare_periods' and c['target'].get('business_product',{}).get('parameters',{}).get('comparison_output')=='comparison']
    assert len(comparisons)<=1
    if not comparisons:
        trends=[c for c in claims if c['target'].get('tool')=='analyze_time_series' and c['target'].get('business_product',{}).get('parameters',{}).get('time_series_output')=='trend']
        assert len(trends)<=1
        if trends:assert trends[0]['value']['slope'] in (.4,1.,10.)
        return 'unresolved',[c['id'] for c in trends],['原趋势斜率或证据标签不证明两个指定窗口的amount合计命题。']
    comparison=comparisons[0];value=comparison['value'];assert isinstance(value,dict) and 'amount' in value
    exact=value['amount']['exact_aggregates'];assert set(exact)=={'period_a','period_b','diff'}
    assert exact in ({'period_a':4.,'period_b':4.,'diff':0.},{'period_a':3.,'period_b':7.,'diff':4.},{'period_a':10.,'period_b':30.,'diff':20.})
    assert exact['diff']==exact['period_b']-exact['period_a']
    predicate=predicates[text];holds=exact['diff']!=0 if predicate=='different' else exact['diff']==0 if predicate=='equal' else exact['diff']>0
    return ('supported' if holds else 'refuted'),[comparison['id']],['仅两个原窗口合计的描述性算术，不识别竞争原因。']


def _h_lean_relation(view, part, original):
    """Finite oracle using only this SDK request, independent of host observers."""
    text = part['text']
    descriptive = {}
    for name in ('sales', 'other'):
        descriptive[f'amount has a directional trend over time in {name}.'] = (name, 'trend')
        descriptive[f'amount changed between the compared periods in {name}.'] = (name, 'different')
        descriptive[f'{name}在这两个原窗口的amount合计不同。'] = (name, 'different')
    descriptive.update({'sales的两期amount合计相等。': ('sales', 'equal'),
                        'sales的后期amount高于前期。': ('sales', 'increased')})
    open_statements = {
        f'渠道构成导致{name}的amount变化。' for name in ('sales', 'other')}
    open_statements |= {f'随机噪声导致{name}的amount变化。' for name in ('sales', 'other')}
    open_statements |= {f'{name}的渠道构成导致amount变化。' for name in ('sales', 'other')}
    open_statements |= {'渠道构成导致sales的amount增加。', '随机噪声导致sales的amount增加。',
        'amount changed because orders moved between periods.', 'amount changed because volume moved between periods.',
        'amount changed because segment mix shifted between periods.', 'amount changed because a segment mix shifted between periods.',
        'amount movement is consistent with normal baseline variation between periods.'}
    if text in open_statements:
        return 'unresolved', ['描述测量未识别替代原因、噪声或总体基线；原因保持未决。']
    assert text in descriptive, ('Unexpected full original hypothesis', text)
    dataset, predicate = descriptive[text]
    claims = [c for c in view['claims'] if c['id'] in part['sources']]
    assert all(c.get('dataset') == dataset for c in claims)
    if '不继承其他对象或其他正式计划的证据' in original and claims:
        execution = view['hypothesis_execution_contexts'][part['execution_context_ref']]
        applicable = {r['receipt_id'] for r in execution['executions']
                      if any(r['step'] == step for step in execution['current_plan']['steps'])}
        bases = {row['claim_id']: {basis['receipt_id'] for basis in row['bases']}
                 for row in execution['claim_bases']}
        claims = [claim for claim in claims if bases[claim['id']] <= applicable]
    trends = [c for c in claims if isinstance(c['value'], dict) and 'slope' in c['value']]
    if predicate == 'trend':
        assert len(trends) <= 1
        if not trends: return 'unresolved', ['没有该完整命题在当前对象及正式步骤上的趋势测量。']
        assert trends[0]['value']['slope'] in (1., 10.)
        return 'supported', ['只支持原当前记录内的描述趋势，不授因果或外推。']
    comparisons = [c for c in claims if isinstance(c['value'], dict)
                   and isinstance(c['value'].get('amount'), dict) and 'exact_aggregates' in c['value']['amount']]
    assert len(comparisons) <= 1
    if not comparisons:
        assert len(trends) <= 1
        if trends: assert trends[0]['value']['slope'] in (.4, 1., 10.)
        return 'unresolved', ['原趋势斜率或证据标签不证明两个指定窗口的amount合计命题。']
    exact = comparisons[0]['value']['amount']['exact_aggregates']
    assert exact in ({'period_a':4., 'period_b':4., 'diff':0.},
                     {'period_a':3., 'period_b':7., 'diff':4.},
                     {'period_a':10., 'period_b':30., 'diff':20.})
    assert exact['diff'] == exact['period_b'] - exact['period_a']
    holds = exact['diff'] != 0 if predicate == 'different' else exact['diff'] == 0 if predicate == 'equal' else exact['diff'] > 0
    return ('supported' if holds else 'refuted'), ['仅两个原窗口合计的描述性算术，不识别竞争原因。']


class _HOriginalPublicReview:
    """Separate original host assertions and finite actual SDK verdict author."""
    def __init__(self, content, *, permitted_unknown=False, texts=(), expected_result_available=None, proof_required=False):
        from tests.support.execution_authorization import FixedAuthorizationClient
        self.content=content; self.permitted_unknown=permitted_unknown; self.texts=set(texts)
        self.front=FixedAuthorizationClient(permitted='all')
        self.audit_requests=[]; self.host_requests=[]
        self.expected_result_available=expected_result_available
        self.proof_required=proof_required
    @property
    def calls(self): return len(self.audit_requests)
    def observe_host_review(self, request):
        from copy import deepcopy
        from data_agent.agent.publication.live_review import scoped_request
        request=scoped_request(request)
        self.host_requests.append(deepcopy(request))
        assert self.content in [r['source_request'] for r in request['requirements']]
        for part in request['parts']:
            if part['kind']=='hypothesis':
                _, measured, _ = _h_original_public_relation(request, part)
                assert set(measured) <= set(part['claim_refs'])
            elif part['kind']=='text':
                assert part['text'] in self.texts and '已排除' not in part['text']
            else:
                assert part['kind'] in {'request', 'style', 'constraint'}
    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format=={'type':'json_object'}
        try: return self.chat(messages, system=system, **kwargs)
        except Exception:
            import traceback
            self.failure=traceback.format_exc()
            raise
    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        summary=fixed_compaction_response(self, messages, system=system, tools=tools, **kwargs)
        if summary is not None: return summary
        from tests.support.execution_authorization import is_authorization_request
        if is_authorization_request(tools): return self.front.chat(messages, system=system, tools=tools, **kwargs)
        from data_agent.agent.publication.live_review import INSTRUCTIONS
        from data_agent.llm.client import Response
        from copy import deepcopy
        assert system==INSTRUCTIONS
        q=json.loads(messages[-1]['content'])
        self.audit_requests.append(deepcopy(q)); assert len(self.audit_requests)==1
        decisions={}
        originals={self.content, self.content.partition('\n分析文件: ')[0]}
        for slot, part in q['parts'].items():
            row=dict(disposition='accept', reason='Finite original proposition and actual lean measurements.')
            if part['kind']=='hypothesis':
                relation, limits = _h_lean_relation(q, part, self.content)
                row.update(relation=relation, limitations=limits)
                if relation=='unresolved' and self.proof_required:
                    row['disposition']='gap'
            elif part['kind']=='text':
                assert part['text'] in self.texts and '已排除' not in part['text']
                if not self.permitted_unknown and part['text']=='渠道与噪声是未决的竞争解释；当前描述比较未执行因果识别，原因仍未完成。':
                    row.update(disposition='gap', fixed_text=part['text'])
            else:
                assert part['kind'] in {'request','style','constraint'}
                assert part['text'] in originals, ('Unexpected original request', part['text'])
                if part.get('purpose')=='business_obligation':
                    proposal = part['scope']['business_obligation']
                    assert proposal == dict(kind='hypothesis', scope=dict(datasets=['sales'], metrics=['amount']))
                if part['kind']=='request' and part.get('purpose')!='business_obligation' and self.expected_result_available is False:
                    row['disposition']='gap'
            decisions[slot]=row
        return Response(text=encode(dict(command='submit_review', decisions=decisions)))


def _h_publish_original_once(loop,content,*,permitted_unknown=False):
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.llm.client import Response, ToolCall
    from tests.support.review_observation import observe_review
    review = _HOriginalPublicReview(content, permitted_unknown=permitted_unknown)
    loop.auxiliary_llm_client = review
    _publication_owner.publication_prompt(loop)
    snapshot = loop._publication_runtime.snapshot
    host = snapshot.as_dict()
    requirements = [r for r in host['requirements'] if not r['withdrawn']]
    owned = {cid for r in requirements for key in ('claim_ids','product_claim_ids','context_claim_ids')
             for cid in r.get(key, [])}
    selected = [c for c in host['claims'] if c['id'] in owned and c.get('target', {}).get('deliverable', True)]
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    slots = [key for key, product in view['product_slots'].items()
             if product['kind'] == 'claim' and product['ref'] in {c['id'] for c in selected}]
    text = []
    response = Response(tool_calls=[ToolCall('original-h-terminal', 'submit_answer',
                                            {'content': text, 'products': slots})])
    response.request_frame = frame
    prepared = prepare_terminal_draft(loop, response)
    with observe_review(review):
        body, error = _publication_owner.publish(loop, prepared)
    assert error is None, error
    assert _publication_owner.commit(loop, {'role': 'assistant'}, body) is None
    answer = loop._accepted_answer
    assert answer
    for claim in selected:
        spans = [t for t in answer['render_trace'] if t.get('kind') == 'claim' and t.get('ref') == claim['id']
                 and t.get('disposition') == 'accepted']
        assert spans and all(answer['body'][t['start']:t['end']] == t['rendered_text'] for t in spans)
    if host.get('hypotheses'):
        assert review.calls == 1
    assert not any(c.get('target', {}).get('statistic') == 'hypothesis_status' for c in answer['source_snapshot']['claims'])
    return snapshot, answer, review


def _h_original_record(loop,route,hid,tool,delta,phrase='原测量只能支持当前描述谓词'):
    from data_agent.tools.analysis_flow import record_evidence_record
    payload={'claim':phrase,'dataset':'sales','method':tool,'tool_calls':[tool],'result_summary':'Actual current original tool receipt','limitations':['No causal or external validation'],'confidence':'high','measurements':[{'metric':'amount','delta':delta}], 'competing_hypotheses':[{'hypothesis_id':hid,'relation':'refutes' if delta==0 else 'supports','metric':'amount','observed':'flat' if delta==0 else 'increased' if delta>0 else 'decreased'}]}
    result=record_evidence_record(payload) if route=='direct' else registry.execute('record_evidence_record',{'record_json':payload}).summary
    parsed=json.loads(result);assert parsed.get('evidence_id'),parsed
    from data_agent.agent.publication.source_archives import hydrate_refs
    return next(v for v in hydrate_refs(loop.context.analysis_state.evidence_records) if v['id']==parsed['evidence_id'])


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['support','refute','conflict','reverse','negated_text','claimed_proven','wrong_dataset','wrong_plan','changed_version','english'])
def test_original_h_real_producer_predicate_scope_and_dependency_joint_conditions(engine,tmp_path,route,case):
    from copy import deepcopy
    from data_agent.tools.data_io import load_data
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.hypotheses import update_hypotheses_from_evidence,receipt_verified_hypothesis_measurements,receipt_verified_descriptive_directions
    from data_agent.agent.publication.native import resolve_hypothesis_claims
    from data_agent.agent.workbench_view import build_workbench_view
    loop,cfg=engine;frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[1.,3.,1.,3.]});path=cfg.workspace_resolved/'sales.csv';path.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(path,index=False);load_data(str(path),'sales')
    content='检验sales的amount是否变化；同时保留竞争原因的未决边界。'
    request(loop,content,{'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['amount']}})
    steps=[] if case in ['negated_text','claimed_proven'] else ([('compare_periods',{'name':'sales','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'})] if case=='refute' else [('analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'})])
    if case in ['conflict','reverse']:steps.append(('compare_periods',{'name':'sales','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}))
    # Text-only counterexamples deliberately omit the permitted real test's
    # dispatch. A grant or an annotation must never substitute for its receipt.
    planned_tests=steps or [('analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'})]
    _h_bind_original_business(loop,route,['sales'],content,proposals=[
        ('propose_hypotheses',{'data':'sales','candidates':amount_candidates()}),*planned_tests])
    _h_commit_original_fixture_after_business(loop,content)
    state=loop.context.analysis_state
    hs=register_amount_candidates(loop,route,'sales');primary=next(h for h in hs['hypotheses'] if h['claim_type']=='descriptive');hid=primary['id'];records=[];originals=[]
    if case not in ['negated_text','claimed_proven']:
        for tool,args in steps:
            rid,result,summary=_p1_original_call(loop,route,tool,args);delta=result['trend']['slope'] if tool=='analyze_time_series' else result['metrics']['amount']['diff'];assert delta==(.4 if tool=='analyze_time_series' else 0)
            record=_h_original_record(loop,route,hid,tool,delta,'Revenue changed.' if case=='english' else '原测量只能支持当前描述谓词');records.append(record);originals.append(dict(receipt=rid,result=result))
    else:
        records=[dict(id='text_only',dataset='sales',plan_id=hs['plan_id'],claim=('It is false that '+primary['claim']) if case=='negated_text' else primary['claim']+' 已证明',measurements=[{'metric':'amount','delta':999}],competing_hypotheses=[{'hypothesis_id':hid,'relation':'supports','metric':'amount','observed':'increased'}])]
    if case=='reverse':records.reverse()
    if case=='wrong_dataset':records[0]['dataset']='other'
    if case=='wrong_plan':records[0]['plan_id']='other_plan'
    before=deepcopy(hs)
    if case=='changed_version':loop.context.workspace.add('sales',frame.assign(amount=[9.,8.,7.,6.]))
    updated=update_hypotheses_from_evidence(before,records,verified_measurements=receipt_verified_hypothesis_measurements(state,records),verified_directions=receipt_verified_descriptive_directions(state,records));item=next(h for h in updated['hypotheses'] if h['id']==hid)
    claims,gaps=resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=hs,evidence_records=records)
    assert not claims and gaps and all(h['status'] not in ['supported','refuted','contested'] for h in updated['hypotheses'])
    assert not item['supporting_evidence_ids'] and not item['conflicting_evidence_ids']
    snap,answer,review=_h_publish_original_once(loop,content)
    traces={p['ref']:p for p in answer['render_trace'] if p['kind']=='hypothesis'}
    expected='refuted' if case in ['refute','conflict','reverse'] else 'unresolved'
    if case!='changed_version':
        assert hid in traces and traces[hid]['relation']==expected and traces[hid]['semantic_reviewed'] is True
        if expected=='refuted':
            proof_claims={c['id']:c for c in answer['source_snapshot']['claims']}
            # The current host retains the scoped measurement dependencies;
            # the model no longer chooses a proof subset. The original one
            # full-period comparison oracle remains independently required.
            cited=[proof_claims[cid] for cid in traces[hid]['evidence_refs']]
            assert all(c['scope']['dataset']=='sales' for c in cited)
            selected=[c for c in cited if c['target'].get('business_product',{}).get('parameters',{}).get('comparison_output')=='comparison']
            assert len(selected)==1 and selected[0]['basis_refs'][0]['tool_name']=='compare_periods'
            assert selected[0]['value']['amount']['exact_aggregates']=={'period_a':4.,'period_b':4.,'diff':0.}
        else:assert traces[hid]['relation'] not in ['supported','refuted','contested']
    else:
        assert hid not in traces
        pending=[g['public_context'] for g in gaps if g.get('hypothesis_id')==hid]
        assert pending and all(not v['source_current'] and not v['roles_current'] and not v['candidate_action'] for v in pending)
        assert hs['source_data_identity']!=loop.context.workspace._publication_data_identity('sales')
        assert not any(p['hypothesis_id']==hid for p in snap.as_dict().get('hypotheses',[]))
        assert not any(t.get('purpose')=='conditional_action' and t.get('disposition')=='accepted' for t in answer['render_trace'])
    if case in ['wrong_dataset','wrong_plan']:
        assert records[0]['dataset']=='other' if case=='wrong_dataset' else records[0]['plan_id']=='other_plan'
        assert originals and any(c['basis_refs'][0]['receipt_id']==originals[0]['receipt'] for c in answer['source_snapshot']['claims'])
    (tmp_path/'h-original-joint.json').write_text(json.dumps(dict(route=route,case=case,hypotheses=hs,records=records,originals=originals,updated=updated,claims=claims,gaps=gaps,expected=expected,answer=answer,review=review.audit_requests,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


def test_original_h_normal_conflict_then_dependency_loss_and_cold_history(engine,tmp_path):
    import hashlib
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    content='加载附件将其命名为sales；检验amount变化的竞争解释，保留整体趋势与两期合计的不同描述；比较2026-09-01至2026-09-02与2026-09-03至2026-09-04，不能确证原因。'
    descriptive='sales的两期amount合计相等。';causal='渠道构成导致sales的amount变化。'
    actions=[('propose_hypotheses',{'data':'sales','candidates':[
        {'statement':descriptive,'claim_type':'descriptive','target_metrics':['amount']},
        {'statement':causal,'claim_type':'causal','target_metrics':['amount']}]}),
        ('analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'}),
        ('compare_periods',{'name':'sales','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}),
        ('record_evidence_record',{'record_json':{'claim':'趋势与分期总量是不同描述，不把方向差异当作同一因果命题的支持/反证。',
            'dataset':'sales','method':'native descriptive comparison','tool_calls':['analyze_time_series','compare_periods'],
            'result_summary':'Original native trend and period totals.','limitations':['不能识别渠道成因'],'confidence':'medium'}})]
    model=_NativeOriginalModel(content,'',actions[-1][0],actions[-1][1],[],actions[:-1],business_datasets=['sales'],
        expected_root_outcome='legitimate_unknown',terminal_content=[{'purpose':'interpretation','text':'整体趋势与分期总量回答不同问题；两期合计一致不能消除逐日波动，也不能识别渠道成因，竞争解释保持未决。'}],batch_actions=True)
    model.hypothesis_relations={descriptive:'supported',causal:'unresolved'}
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[1.,3.,1.,3.]})
    reviewer=_HOriginalPublicReview(content,permitted_unknown=True,texts=['整体趋势与分期总量回答不同问题；两期合计一致不能消除逐日波动，也不能识别渠道成因，竞争解释保持未决。'])
    loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'original_h_dependency',auxiliary_client=reviewer)
    state=loop.context.analysis_state;root=engine[1].sessions_resolved/loop.session_id
    retained={p['ref'] for p in answer['render_trace'] if p['kind']=='claim' and p['disposition']=='accepted'}
    trend_ids={c['id'] for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['tool_name']=='analyze_time_series'} & retained
    comparison_ids={c['id'] for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['tool_name']=='compare_periods'} & retained
    assert trend_ids and comparison_ids and len(reviewer.audit_requests)==1 and not model.audit_requests
    assert not any(c.get('target',{}).get('statistic')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    with use_agent_context(loop.context):
        from data_agent.agent.publication.facts import load_receipt_result
        trend=next(r for r in state.tool_receipts if r['tool_name']=='analyze_time_series')
        comparison=next(r for r in state.tool_receipts if r['tool_name']=='compare_periods')
        _,_,ts,_=load_receipt_result(session_id=loop.session_id,receipt_id=trend['id'])
        _,_,periods,_=load_receipt_result(session_id=loop.session_id,receipt_id=comparison['id'])
        assert ts['trend']['slope']==pytest.approx(.4)
        assert periods['metrics']['amount']['exact_aggregates']=={'period_a':4.,'period_b':4.,'diff':0.}
        original_notes=list(state.evidence_records);state.evidence_records=[];state.save()
        without_notes=build_workbench_view(state)
        assert trend_ids|comparison_ids <= {c['id'] for c in without_notes['verified_conclusions']}
        state.evidence_records=original_notes;state.save()
        path=root/trend['detail_ref']['path'];backup=path.with_suffix('.preserved-original')
        assert path.resolve().is_relative_to(root.resolve()) and backup.resolve().is_relative_to(root.resolve()) and not backup.exists()
        raw=path.read_bytes();path.rename(backup);assert backup.read_bytes()==raw and not path.exists()
        snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict();view=build_workbench_view(state)
    assert not trend_ids & {c['id'] for c in snapshot['claims']}
    assert not trend_ids & {c['id'] for c in view['verified_conclusions']}
    assert comparison_ids <= {c['id'] for c in view['verified_conclusions']}
    # H05: preserve the original independence check above, then remove the
    # actual supporting comparison of the already-reviewed equal-total claim.
    relation=next(t for t in answer['render_trace'] if t.get('kind')=='hypothesis' and t.get('relation')=='supported')
    supported_hid=relation['ref']
    # The host binds the scoped facts; the retired reviewer no longer selects
    # an allegedly minimal evidence subset. The actual comparison must remain
    # a dependency and every bound ref must belong to this verified snapshot.
    assert relation['semantic_reviewed'] is True
    assert comparison_ids <= set(relation['evidence_refs']) <= {c['id'] for c in answer['source_snapshot']['claims']}
    # Reset the separate trend-loss probe before removing the comparison.
    # This isolates H05's real supporting-result loss from the preceding fault.
    with use_agent_context(loop.context):
        path.write_bytes(raw)
        restored_view=build_workbench_view(state)
    assert supported_hid in {c['id'] for c in restored_view['verified_conclusions']}
    with use_agent_context(loop.context):
        support_path=root/comparison['detail_ref']['path'];support_backup=support_path.with_suffix('.preserved-support-original')
        assert support_path.resolve().is_relative_to(root.resolve()) and support_backup.resolve().is_relative_to(root.resolve()) and not support_backup.exists()
        support_raw=support_path.read_bytes();support_path.rename(support_backup);assert support_backup.read_bytes()==support_raw and not support_path.exists()
        support_loss=build_workbench_view(state)
    assert supported_hid not in {c['id'] for c in support_loss['verified_conclusions']}
    assert any(c['id']==supported_hid and c['status']=='stale' for c in support_loss['pending_findings'])
    assert not comparison_ids & {c['id'] for c in support_loss['verified_conclusions']}
    saved_paths=list((root/'analyses').glob('answer_*.json'));originals={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in saved_paths}
    factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config['agent_manager']=factory()
    calls=list(model.calls)
    with app.test_client() as http:
        cold=http.get('/api/sessions/'+loop.session_id+'/trust').get_json()
        history=http.get('/api/sessions/'+loop.session_id).get_json()
    assert model.calls==calls
    assert trend_ids <= {c['id'] for c in cold['workbench']['verified_conclusions']}
    assert not comparison_ids & {c['id'] for c in cold['workbench']['verified_conclusions']}
    assert supported_hid not in {c['id'] for c in cold['workbench']['verified_conclusions']} and any(c['id']==supported_hid and c['status']=='stale' for c in cold['workbench']['pending_findings'])
    assert any(m.get('answer_id')==answer['answer_id'] and m['content']==answer['body'] for m in history['messages'])
    new_content='改为计算sales的amount当前合计，不继承旧假设状态。'
    next_model=_NativeOriginalModel(new_content,'sales','describe_dataset',{'name':'sales','record_count':True,'sum_columns':['amount']},[])
    loop=app.config['agent_manager'].get_or_create(loop.session_id);loop.client=loop.auxiliary_llm_client=next_model
    with use_agent_context(loop.context):
        declare_review_original(loop,original=new_content)
        next_events=list(loop.stream_turn(new_content));next_saved=load_session(loop.session_id)
        next_message=next(m for m in reversed(next_saved['messages']) if m.get('answer_ref'))
        next_answer=read_answer(loop.session_id,next_message['answer_ref'])
    assert not [e for e in next_events if e['type'] in {'error','suspended'}],next_events
    assert next_answer['answer_id']!=answer['answer_id']
    assert any(c['value']==8. and c['target'].get('statistic')=='sum' for c in next_answer['source_snapshot']['claims'])
    assert not any(c.get('target',{}).get('statistic')=='hypothesis_status' for c in next_answer['source_snapshot']['claims'])
    assert all(r['tool_name']!='run_python' for r in loop.context.analysis_state.tool_receipts)
    assert any(q['status']=='answered' for q in next_answer['requirement_outcomes'])
    assert originals=={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in saved_paths}
    (tmp_path/'h-normal-dependency-loss.json').write_text(json.dumps({'first':answer,'without_notes':without_notes,'missing_result':view,'support_loss':support_loss,'supporting_relation':relation,'support_original_sha256':hashlib.sha256(support_raw).hexdigest(),'support_backup_sha256':hashlib.sha256(support_backup.read_bytes()).hexdigest(),
        'cold':cold,'history':history,'next_events':next_events,'next_answer':next_answer,'original_answer_sha256':originals,
        'Provider':0,'remote_MCP':0,'status':'Full normal chain is reserved for unified G3.'},ensure_ascii=False,indent=2),encoding='utf-8')


def _h_scope_record(loop,route,dataset,claim,hids,rid,delta):
    from data_agent.tools.analysis_flow import record_evidence_record
    from data_agent.agent.publication.source_archives import hydrate_refs
    payload={'claim':claim,'dataset':dataset,'method':'analyze_time_series','tool_calls':['analyze_time_series'],'tool_receipt_ids':[rid],'result_summary':'Real current original trend','limitations':['Descriptive only;no causal validation'],'confidence':'medium','measurements':[{'metric':'amount','delta':delta}],'competing_hypotheses':[{'hypothesis_id':hid,'relation':'supports','metric':'amount','observed':'increased'} for hid in hids]}
    result=record_evidence_record(payload) if route=='direct' else registry.execute('record_evidence_record',{'record_json':payload}).summary
    parsed=json.loads(result)
    return parsed,next((v for v in hydrate_refs(loop.context.analysis_state.evidence_records) if v.get('id')==parsed.get('evidence_id')),None)


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['other_object','other_plan','current_control'])
def test_original_h02_h03_real_other_object_and_formal_plan_receipts(engine,tmp_path,route,case):
    from data_agent.tools.data_io import load_data
    from tests.test_trusted_publication_runtime import request
    from data_agent.agent.hypotheses import update_hypotheses_from_evidence,receipt_verified_hypothesis_measurements,receipt_verified_descriptive_directions
    from data_agent.agent.publication.native import resolve_hypothesis_claims
    loop,cfg=engine;frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[1.,2.,3.,4.]})
    for name in ['sales','other']:
        path=cfg.workspace_resolved/(name+'.csv');path.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(path,index=False);load_data(str(path),name)
    content='检验当前sales和other的amount变化，各自核原证据，不继承其他对象或其他正式计划的证据。'
    request(loop,content);_h_bind_original_business(loop,route,['sales','other'],content,proposals=[
        *[('propose_hypotheses',{'data':name,'candidates':amount_candidates(name,f'amount has a directional trend over time in {name}.')}) for name in ['sales','other']],
        ('analyze_time_series',{'name':'other' if case=='other_object' else 'sales','date_col':'day','value_col':'amount'})])
    first_plan=_h_scope_formal_plan(loop,route,['sales','other'],'original_a');state=loop.context.analysis_state;candidate_sets=[]
    def hs(name):
        actual=register_amount_candidates(loop,route,name,statement=f'amount has a directional trend over time in {name}.');candidate_sets.append(actual)
        return actual
    target=hs('sales');oldtarget=target;other=hs('other');hid=target['hypotheses'][0]['id'];otherhid=other['hypotheses'][0]['id']
    dataset='other' if case=='other_object' else 'sales';rid,result,_=_p1_original_call(loop,route,'analyze_time_series',{'name':dataset,'date_col':'day','value_col':'amount'});assert result['trend']['slope']==1.
    receipt=next(r for r in state.tool_receipts if r['id']==rid);assert receipt['plan_id']==first_plan['id'] and set(receipt['data_identities'])=={dataset}
    original,record=_h_scope_record(loop,route,dataset,target['hypotheses'][0]['claim'],[hid,otherhid] if case=='other_object' else [hid],rid,1.);assert record,original
    original_record=json.loads(json.dumps(record));positive,positive_gaps=resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=other if case=='other_object' else target,evidence_records=[record]);assert not positive and positive_gaps
    second=None
    if case=='other_plan':
        second=_h_scope_formal_plan(loop,route,['sales','other'],'original_b');assert second['id']!=first_plan['id'];target=hs('sales');hid=target['hypotheses'][0]['id'];assert target['hypotheses'][0]['claim']==oldtarget['hypotheses'][0]['claim']
        oldclaims,oldgaps=resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=target,evidence_records=[record]);assert not oldclaims and oldgaps
        rebound,record=_h_scope_record(loop,route,'sales',target['hypotheses'][0]['claim'],[hid],rid,1.)
        if record is None:assert rebound.get('error_type');records=[]
        else:records=[record]
    else:records=[record]
    claims,gaps=resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=target,evidence_records=records)
    updated=update_hypotheses_from_evidence(target,records,verified_measurements=receipt_verified_hypothesis_measurements(state,records),verified_directions=receipt_verified_descriptive_directions(state,records));primary=updated['hypotheses'][0]
    assert not claims and gaps and primary['status'] not in ['supported','refuted','contested'] and not primary['supporting_evidence_ids'] and not primary['conflicting_evidence_ids']
    snap,answer,review=_h_publish_original_once(loop,content)
    traces={p['ref']:p for p in answer['render_trace'] if p['kind']=='hypothesis'};actual=traces[hid]
    assert actual['semantic_reviewed'] is True and actual['relation']==('supported' if case=='current_control' else 'unresolved')
    if case=='other_object':
        counterpart=traces[otherhid];assert counterpart['relation']=='supported' and counterpart['semantic_reviewed'] is True
        assert all(c['target']['dataset']=='other' for c in snap.as_dict()['claims'])
    if case=='other_plan':
        part=next(p for p in review.host_requests[0]['parts'] if p.get('hypothesis_id')==hid)
        execution=snap.as_dict()['hypothesis_execution_contexts'][part['execution_context_ref']];assert execution['current_plan']['id']==second['id']
        original_step=next(e for e in execution['executions'] if e['receipt_id']==rid)
        assert original_step['plan_id']==first_plan['id'] and original_step['step']['step_id']=='hypothesis_original_a'
        assert any(s['step_id']=='hypothesis_original_b' and s['goal']=='original_b' for s in execution['current_plan']['steps'])
        assert original_step['step'] not in execution['current_plan']['steps'] and actual['relation']=='unresolved'
    (tmp_path/'h-real-other-identity.json').write_text(json.dumps(dict(case=case,route=route,first_plan=first_plan,second_plan=second,candidate_sets=candidate_sets,original_record=original_record,current_records=records,original_receipt=receipt,current_plan=state.analysis_plan,target=target,claims=claims,gaps=gaps,updated=updated,answer=answer,actual_public_review=review.audit_requests,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


def _h_with_reviewed_action_candidates(raw, requirements):
    proposal=json.loads(raw)
    by_id={r['id']:r for r in requirements}
    for section in proposal['sections']:
        for rid in section['requirement_ids']:
            for item in by_id[rid].get('verified_limits',[]):
                if item['kind']=='hypothesis_pending' and item['candidate_action']:
                    section['parts'].append({'kind':'text','purpose':'conditional_action','text':item['candidate_action'],'claim_refs':[]})
    return encode(proposal)


@pytest.mark.parametrize('route', ['direct', 'registry'])
@pytest.mark.parametrize('source', ['known_roles', 'unknown_roles', 'changed_version', 'missing_original'])
def test_original_h12_real_competitors_have_specific_distinguishing_steps_in_body(engine, tmp_path, monkeypatch, route, source):
    import io
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.native import _hypothesis_source_roles
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.session.workspace import Workspace
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from tests.support.review_observation import observe_review
    from tests.test_n2_multiturn_context import ReturnAuthor, fixed_client

    _, cfg = engine
    sid = f'h12_current_{route}'
    setup = '请计算本轮附件 sales.csv 的记录数。'
    content = '检验sales的amount变化，未排除的原因保持未决并给出分别需要什么数据及怎样检验的具体动作。'
    frame = (pd.DataFrame({'day': pd.date_range('2026-09-01', periods=4), 'amount': [1., 2., 3., 4.],
                           'orders': [1., 1., 2., 2.], 'segment': ['A', 'B', 'A', 'B']})
             if source == 'unknown_roles' else
             pd.DataFrame({'day': pd.date_range('2026-09-01', periods=60), 'amount': list(range(1, 61)),
                           'orders': [i / 10 for i in range(1, 61)], 'segment': ['A', 'B'] * 30}))
    requests = []
    measure = [('start_analysis', {'datasets': ['sales']}), ('describe_dataset', {'name': 'sales', 'record_count': True})]
    initial = ReturnAuthor(setup, measure, (), [], statistic='rows', select=None)
    client = fixed_client(initial, requests)
    app = create_app()
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=lambda: client)
    app.config['agent_manager'] = manager
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO(frame.to_csv(index=False).encode('utf-8')), 'sales.csv')},
                           content_type='multipart/form-data')
        assert upload.status_code == 200
        setup_stream = http.post('/api/chat', json={'session_id': sid, 'message': setup, 'uploads': [upload.get_json()]})
        assert '"status": "completed"' in setup_stream.get_data(as_text=True)
        loop = manager.get(sid)
        state = loop.context.analysis_state
        role = next(r for r in state.dataset_contracts if r.get('dataset') == 'sales')
        role_path = Path(role['artifact_path'])
        role_raw = role_path.read_bytes()
        with use_agent_context(loop.context):
            before = loop.context.workspace._publication_data_identity('sales')
        assert before
        if source == 'changed_version':
            changed = Workspace()
            changed.add('sales', frame.assign(amount=0.))
            assert changed.persist_dataset(sid, 'sales')
            changed.save_meta(sid, ['sales'])
            manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=lambda: client)
            app.config['agent_manager'] = manager
            loop = manager.get_or_create(sid)
            state = loop.context.analysis_state
            with use_agent_context(loop.context):
                actual = loop.context.workspace._publication_data_identity('sales')
            assert actual and actual != before
        elif source == 'missing_original':
            role_path.rename(role_path.with_suffix('.preserved'))
            assert role_path.with_suffix('.preserved').read_bytes() == role_raw and not role_path.exists()
        with use_agent_context(loop.context):
            roles = _hypothesis_source_roles(state, 'sales')
        healthy = source in {'known_roles', 'unknown_roles'}
        assert roles['source_current'] is healthy
        statements = [
            'amount changed between the compared periods in sales.',
            f"amount changed because {'volume' if source == 'unknown_roles' else 'orders'} moved between periods.",
            f"amount changed because {'a segment' if source == 'unknown_roles' else 'segment'} mix shifted between periods.",
            'amount movement is consistent with normal baseline variation between periods.',
        ]
        candidates = [{'statement': statement, 'claim_type': kind, 'target_metrics': ['amount']}
                      for statement, kind in zip(statements, ('descriptive', 'causal', 'causal', 'statistical'))]
        if source == 'known_roles':
            advice = [
                '待做指标对照（尚未执行）：按 day 对齐，在相同窗口对照 amount 与 orders 的变化；描述性同变不能证明因果，仍需可比对照或随机分配等有效设计证据。',
                '待做分组对照（尚未执行）：按 segment 分组并按 day 对齐，在相同窗口比较各组占比与组内 amount 变化；描述比较不能证明因果。',
                '待做基线检验（尚未执行）：收集 amount 在 day 上的可比历史重复窗口，对照当前变化与基线波动；当前描述测量不能排除噪声解释，不表示已完成显著性检验。',
            ]
        elif source == 'unknown_roles':
            advice = [
                '所需字段缺口：当前原件尚未核定可对照的其他指标角色；不从列名猜测。',
                '所需字段缺口：当前原件尚未核定分组字段角色；不从列名猜测。',
            ]
        else:
            advice = []
        limitation = '原字段角色原件、版本或原权限尚未核定，竞争原因仍未决。' if not healthy else (
            '当前描述测量不能排除竞争原因，原因仍未决。')
        parts = [{'purpose': 'limitation', 'text': limitation}]
        parts.extend({'purpose': 'conditional_action', 'text': text} for text in advice)
        actions = [('start_analysis', {'datasets': ['sales']}), ('propose_hypotheses', {'data': 'sales', 'candidates': candidates})]
        if healthy:
            actions.append(('analyze_time_series', {'name': 'sales', 'date_col': 'day', 'value_col': 'amount'}))
        author = ReturnAuthor(content, actions, tuple(tool for tool, _ in actions), parts, select=None)
        reviewer = _HOriginalPublicReview(content, permitted_unknown=True, texts=[p['text'] for p in parts])
        loop.client = fixed_client(author, requests)
        loop.auxiliary_llm_client = fixed_client(reviewer, requests)
        with observe_review(reviewer):
            if route == 'registry':
                response = http.post('/api/chat', json={'session_id': sid, 'message': content})
                assert '"status": "completed"' in response.get_data(as_text=True)
            else:
                declare_review_original(loop,original=content)
                result = loop.run_turn_structured(content)
                assert not result.execution_notice
        saved = load_session(sid)
        message = next(m for m in reversed(saved['messages']) if m.get('answer_ref'))
        answer = read_answer(sid, message['answer_ref'])
        scope, = [r for r in answer['source_snapshot']['requirements'] if r['source_request'] == content]
        assert scope['request_root'] and reviewer.calls == 1
        assert not any(c['target'].get('statistic') == 'hypothesis_status' for c in answer['source_snapshot']['claims'])
        actual_advice = {t['rendered_text'] for t in answer['render_trace'] if t.get('purpose') == 'conditional_action'
                         and t['disposition'] == 'accepted'}
        assert actual_advice == set(advice)
        assert '未决' in answer['body'] and '已排除' not in answer['body']
        if healthy:
            assert all(statement in answer['body'] for statement in statements)
            assert all(text in answer['body'] for text in advice)
            assert any(r['tool_name'] == 'analyze_time_series' and r.get('request_requirement_id') == scope['id']
                       for r in state.tool_receipts)
        if source == 'unknown_roles':
            assert 'orders' not in answer['body'] and 'segment 分组' not in answer['body']
        if not healthy:
            assert limitation in answer['body']
        fresh = AgentManager(client_factory=lambda **_: None, auxiliary_client_factory=lambda: None)
        app.config['agent_manager'] = fresh
        restored = http.get(f'/api/sessions/{sid}').get_json()
        assert any(row.get('answer_ref') == message['answer_ref'] and row['content'] == answer['body']
                   for row in restored['messages'])
        exported = http.post(f'/api/sessions/{sid}/export-reply', json={'reply_id': message['reply_id'], 'format': 'markdown'})
        assert exported.status_code == 200
        (tmp_path / 'h12-specific-body.json').write_text(json.dumps(
            {'answer': answer, 'original': content, 'roles': roles, 'requests': requests, 'Provider': 0},
            ensure_ascii=False), 'utf-8')


@pytest.mark.parametrize('case',['other_object','same_business_next_operation','current_control','distinguishing_steps'])
def test_original_h02_h03_h12_normal_real_producers_and_current_answer(engine,tmp_path,monkeypatch,case):
    from data_agent.agent.publication.source_archives import hydrate_refs
    from data_agent.agent.hypotheses import hydrate_hypothesis_refs
    names=['sales','other'] if case=='other_object' else ['sales']
    content='加载附件，'+'和'.join('将其命名为'+n for n in names)+'；比较2026-09-01至2026-09-02与2026-09-03至2026-09-04，提出并检验各对象amount变化的竞争假设；未排除原因保持未决并分别给出所需字段和具体区分性检验，不把其他对象结果用于当前假设。'
    statement=lambda name:name+'在这两个原窗口的amount合计不同。'
    causal=lambda name:name+'的渠道构成导致amount变化。'
    selected='other' if case=='other_object' else 'sales'
    actions=[('start_analysis',{'datasets':names})]
    if case != 'current_control':
        actions.append(('describe_dataset',{'name':selected,'record_count':True,'sum_columns':['amount']}))
    for name in names:
        actions.append(('propose_hypotheses',{'data':name,'candidates':[
            {'statement':statement(name),'claim_type':'descriptive','target_metrics':['amount']},
            {'statement':causal(name),'claim_type':'causal','target_metrics':['amount']}]}))
    comparison={'name':selected,'date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}
    actions.append(('compare_periods',comparison))
    if case=='same_business_next_operation':actions.append(('preview_data',{'name':'sales','n':4}))
    note={'claim':'当前两段比较是描述性观察，不能排除替代原因。','dataset':selected,'method':'compare_periods',
        'tool_calls':['compare_periods'],'result_summary':'Original source-window comparison; no causal identification.',
        'limitations':['仅描述，不能排除替代原因'],'confidence':'medium'}
    actions.append(('record_evidence_record',{'record_json':note}))
    text='两段描述比较保留；渠道成因尚未核定，不能从amount变化排除替代原因。'
    content_parts=[{'purpose':'interpretation','text':text}]
    if case=='distinguishing_steps':content_parts.append({'purpose':'conditional_action','text':'下一步先按segment分组核对day窗口及orders基线，再补充对照分组与分配信息设计区分性检验；目前未执行这些步骤，渠道成因仍未决。'})
    model=_NativeOriginalModel(content,'',actions[-1][0],actions[-1][1],[],actions[:-1],
        batch_actions=True, expected_root_outcome='legitimate_unknown',terminal_content=content_parts)
    model.coalesce_tools = {name for name, _ in actions}
    model.hypothesis_relations={statement(n):'supported' if n==selected else 'unresolved' for n in names}
    model.hypothesis_relations.update({causal(n):'unresolved' for n in names})
    frame=(pd.DataFrame({'day':pd.date_range('2026-09-01',periods=60),'amount':list(range(1,61)),
        'orders':[i/10 for i in range(1,61)],'segment':['A','B']*30}) if case=='distinguishing_steps' else
        pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[1.,2.,3.,4.],'orders':[1.,1.,2.,2.],'segment':['A','B','A','B']}))
    reviewer=_HOriginalPublicReview(content,permitted_unknown=True,texts=[p['text'] for p in content_parts])
    loop,answer=_joint_http_answer(engine,tmp_path,model,names,[frame]*len(names),'h_actual_'+case,auxiliary_client=reviewer)
    state=loop.context.analysis_state;records=hydrate_refs(state.evidence_records);hypotheses=hydrate_hypothesis_refs(state.hypothesis_sets)
    from collections import Counter
    actual_calls=Counter(r['tool_name'] for r in state.tool_receipts)
    proposed_calls=Counter(model.calls)
    for tool in ('propose_hypotheses','compare_periods','record_evidence_record'):
        assert actual_calls[tool]==proposed_calls[tool]
    assert len(reviewer.front.requests)==1
    assert 'compare_periods' in {t['name'] for t in reviewer.front.requests[0]['tool_catalog'].values()}
    relations={p['ref']:p for p in answer['render_trace'] if p['kind']=='hypothesis'}
    statements={h['claim']:h['id'] for hs in hypotheses for h in hs['hypotheses']}
    # Full free statements are reviewed once; changed/trend rules and record
    # prose never manufacture a closed hypothesis_status fact.
    assert not any(c['target'].get('statistic')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    supported=relations[statements[statement(selected)]]
    assert supported['relation']=='supported' and supported['disposition']=='accepted'
    if case=='other_object':
        sales=relations[statements[statement('sales')]]
        assert sales['relation']=='unresolved' and sales['disposition']=='accepted'
    assert all(relations[statements[causal(n)]]['relation']=='unresolved' for n in names)
    assert len(reviewer.audit_requests)==1 and not model.audit_requests and len(records)==1
    receipts=[r for r in state.tool_receipts if r['tool_name']=='compare_periods'];assert len(receipts)==1
    receipt=receipts[0]
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        _,_,actual,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
    assert actual['metrics']['amount']['exact_aggregates']=={'period_a':3.,'period_b':7.,'diff':4.}
    assert receipt['arguments']['period_a']==comparison['period_a'] and receipt['arguments']['period_b']==comparison['period_b']
    assert all(h['status']=='proposed' or h['status']=='inconclusive' for hs in hypotheses for h in hs['hypotheses'])
    assert 'record_analysis_plan' not in model.calls and 'record_answer_targets' not in model.calls
    if case=='same_business_next_operation':
        assert sum(r['tool_name']=='preview_data' for r in state.tool_receipts)==1
        assert receipt['plan_sha256']!=state.analysis_plan['plan_sha256']
        assert state.active_business_requirement_id in receipt['requirement_ids']
    if case=='distinguishing_steps':assert all(x in answer['body'] for x in ['orders','segment','day','对照','分组','基线','未决']) and '已排除' not in answer['body']
    (tmp_path/'h-actual-normal-joint.json').write_text(json.dumps(dict(case=case,answer=answer,hypotheses=hypotheses,records=records,receipts=state.tool_receipts,calls=model.calls,Provider=0,remote_MCP=0),ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='current_control':
        reader_probe=_qualify_h03_current_plan_reader_boundaries(loop,answer,reviewer,monkeypatch)
        (tmp_path/'h03-reader-boundaries.json').write_text(json.dumps(reader_probe,ensure_ascii=False,indent=2),encoding='utf-8')


# H08 two actual source-call order branches.
# The original slope0.4/period4-versus4 cases are untouched.
@pytest.mark.parametrize('report_order',[('report_A_amount','report_B_amount'),('report_B_amount','report_A_amount')])
def test_original_h08_same_fact_current_report_disagreement_is_contested(engine,tmp_path,report_order):
    from copy import deepcopy
    from tests.support.execution_authorization import FixedAuthorizationClient,is_authorization_request
    from tests.support.audit_return import document,response
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.agent.hypotheses import hydrate_hypothesis_refs
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.facts import load_receipt_result
    content=('加载附件将其命名为reconciliation。它逐日抄录同一业务在2026-09-01至2026-09-10的两份当前报告；'
        'report_A_amount与report_B_amount均指该业务同一天的amount，原币种均来自currency列。'
        '两份报告没有已批准的优先级，不能自行选一份为真，也不能宣称外部报告真实性已经核验。'
        '分别计算两列原币种合计，检验“该业务本期amount合计为120 CNY”这一同一命题；'
        '若同口径报告相互支持与反证并存须保留争议，说明还需核对报告原始记录。')
    statement='该业务在2026-09-01至2026-09-10的amount合计为120 CNY。'
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=10),
        'report_A_amount':list(range(3,22,2)),'report_B_amount':list(range(4,23,2)),
        'currency':['CNY']*10})
    specs=[dict(kind='measurement',scope=dict(datasets=['reconciliation'],metrics=[metric],quantity='sum',
        parameters=dict(source_unit_columns={metric:'currency'}))) for metric in report_order]
    specs.append(dict(kind='hypothesis',scope=dict(datasets=['reconciliation'],
        metrics=['report_A_amount','report_B_amount'])))
    actions=[('start_analysis', {'datasets':['reconciliation']}),
             ('propose_hypotheses',{'data':'reconciliation','candidates':[dict(statement=statement,
        claim_type='descriptive',target_metrics=['report_A_amount','report_B_amount'])]})]
    actions += [('describe_dataset',dict(name='reconciliation',record_count=False,sum_columns=[metric],
        source_unit_columns={metric:'currency'})) for metric in report_order]
    interpretation=('同一业务、同窗口且原币种一致的两份报告分别记载120 CNY与130 CNY；'
        '它们对同一合计命题产生冲突。当前不选报告优先级，不判断两份报告的外部真实性；需核对报告原始记录。')
    class ReportAuthor(_NativeOriginalModel):
        def chat(self,messages,system='',**kwargs):
            returned=super().chat(messages,system=system,**kwargs)
            if returned.tool_calls and returned.tool_calls[0].name=='submit_answer':
                from tests.support.primary_text import replace_spans
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                replacements=[]
                for metric,literal in [('report_A_amount','120'),('report_B_amount','130')]:
                    product,=[slot for slot,row in view['product_slots'].items()
                        if row['kind']=='claim' and row.get('target',{}).get('metric')==metric
                        and row['target'].get('statistic')=='sum']
                    ref,=[slot for slot,row in _current_answer_references(view).items()
                        if row['kind']=='quantity' and row.get('path')==[] and product in row.get('product_slots',[])]
                    assert interpretation.count(literal)==1
                    start=interpretation.index(literal)
                    replacements.append((start,start+len(literal),{'ref':ref}))
                returned.tool_calls[0].arguments['content']=[dict(purpose='interpretation',
                    runs=replace_spans(interpretation,replacements))]
            return returned
    main=ReportAuthor(content,'reconciliation',actions[-1][0],actions[-1][1],specs,actions[:-1],
        product_filters=[dict(kind='claim',tool='describe_dataset',dataset='reconciliation',statistic='sum',metric=metric)
            for metric in report_order],terminal_content=[dict(purpose='interpretation',text=interpretation)],
        batch_actions=True)
    main.coalesce_tools = {'propose_hypotheses', 'describe_dataset'}
    class IndependentReview:
        def __init__(self):
            self.front=FixedAuthorizationClient(permitted=('start_analysis','propose_hypotheses','describe_dataset'))
            self.requests=[];self.host_requests=[]
        def observe_host_review(self,request):
            from data_agent.agent.publication.live_review import scoped_request
            public=scoped_request(request);self.host_requests.append(deepcopy(public))
            assert content in [r['source_request'] for r in public['requirements']]
            by_metric={}
            for metric,wanted in [('report_A_amount',120),('report_B_amount',130)]:
                matches=[c for c in public['claims'] if c.get('target',{}).get('dataset')=='reconciliation'
                    and c['target'].get('tool')=='describe_dataset' and c['target'].get('statistic')=='sum'
                    and c['target'].get('metric')==metric]
                assert len(matches)==1
                claim=matches[0];assert claim['value']==wanted and claim['unit']=='CNY'
                assert claim['target']['parameters']['sum_columns']==[metric]
                assert claim['target']['parameters']['source_unit_columns']=={metric:'currency'}
                assert not claim['target'].get('completion_gap')
                by_metric[metric]=claim
            both=[by_metric['report_A_amount']['id'],by_metric['report_B_amount']['id']]
            assert len(set(both))==2
            for part in public['parts']:
                if part['kind']=='hypothesis':
                    assert part['text']==statement and part['dataset']=='reconciliation'
                    assert set(both).issubset(part['claim_refs'])
                elif part.get('request_root'):
                    assert part['text']==content and set(both).issubset(part['support_refs'])
                    explanations=[p['part_id'] for p in public['parts'] if p['kind'] in {'text','hypothesis'}
                        and p['part_id'] in part['support_refs']]
                    assert len(explanations)==2
                    split=content.index('检验“')
                    assert content[:split].endswith('分别计算两列原币种合计，')
                    assert '若同口径报告相互支持与反证并存须保留争议' in content[split:]
                    self.original_ranges=[dict(start=0,end=split),dict(start=split,end=len(content))]
                else:
                    assert part['kind']=='text' and part['text']==interpretation
        def chat_once(self,messages,system='',response_format=None,**kwargs):
            assert response_format=={'type':'json_object'}
            return self.chat(messages,system=system,**kwargs)
        def chat(self,messages,system='',tools=None,**kwargs):
            from tests.support.fixed_compaction import fixed_compaction_response
            summary=fixed_compaction_response(self,messages,system=system,tools=tools,**kwargs)
            if summary is not None:return summary
            if is_authorization_request(tools):
                return self.front.chat(messages,system=system,tools=tools,**kwargs)
            assert system==INSTRUCTIONS,'Independent review never falls back to main'
            public=json.loads(messages[-1]['content']);self.requests.append(deepcopy(public))
            from data_agent.llm.client import Response
            claims = {claim['label']: claim for claim in public['claims']}
            totals = []
            for metric, wanted in [('report_A_amount', 120), ('report_B_amount', 130)]:
                claim = claims[metric+'：sum']
                assert claim['dataset']=='reconciliation' and claim['value']==wanted and claim['unit']=='CNY'
                totals.append(claim['id'])
            assert len(set(totals))==2
            selected = {public['products'][slot].get('source') for slot in public['current_candidate']['products']}
            assert set(totals) <= selected
            votes = {}
            for slot, part in public['parts'].items():
                vote = dict(disposition='accept', reason='Original two same-window CNY reports disagree; no source priority.')
                if part['kind']=='hypothesis':
                    assert part['text']==statement and set(totals) <= set(part['sources'])
                    vote.update(relation='contested', limitations=[
                        '仅当前原文件中的两份同口径报告记载，外部真实性未核；未批准来源优先级。'])
                elif part['kind']=='text':
                    assert part['text']==interpretation
                else:
                    assert part['kind']=='request'
                    if part.get('purpose')=='business_obligation':
                        obligation=part['scope']['business_obligation']
                        assert obligation in specs and part['text']==content
                    else:
                        assert part['text']==content and set(totals) <= set(part['sources'])
                votes[slot]=vote
            return Response(text=encode(dict(command='submit_review', decisions=votes)))

    auxiliary=IndependentReview()
    sid='h08_reports_'+('ab' if report_order[0]=='report_A_amount' else 'ba')
    sdk = []
    loop,answer=_joint_http_answer(engine,tmp_path,main,['reconciliation'],[frame],sid,
                                  auxiliary_client=auxiliary,sdk_requests=sdk)
    assert len(auxiliary.front.requests)==1 and len(auxiliary.requests)==1
    authorization, = [r for r in sdk if r['purpose'] == 'execution_authorization']
    offered = json.loads(authorization['messages'][-1]['content'])['proposed_actions']
    assert [p['name'] for p in offered.values()] == [action[0] for action in actions[1:]]
    registration, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'start_analysis']
    assert registration['arguments'] == actions[0][1]
    sums={c['target']['metric']:c for c in answer['source_snapshot']['claims']
        if c.get('target',{}).get('dataset')=='reconciliation' and c['target'].get('statistic')=='sum'}
    assert sums['report_A_amount']['value']==120 and sums['report_B_amount']['value']==130
    assert sums['report_A_amount']['unit']==sums['report_B_amount']['unit']=='CNY'
    with use_agent_context(loop.context):
        receipts=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
        assert len(receipts)==2 and [r['arguments']['sum_columns'][0] for r in receipts]==list(report_order)
        for receipt,metric in zip(receipts,report_order):
            _,_,original,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
            rows={row['name']:row for row in original['field_statistics']}
            assert rows[metric]['stats']['sum']==(120 if metric=='report_A_amount' else 130)
    hypotheses=hydrate_hypothesis_refs(loop.context.analysis_state.hypothesis_sets)
    assert len(hypotheses)==1 and len(hypotheses[0]['hypotheses'])==1
    hid=hypotheses[0]['hypotheses'][0]['id']
    trace=next(t for t in answer['render_trace'] if t['kind']=='hypothesis' and t['ref']==hid)
    assert trace['relation']=='contested' and trace['disposition']=='accepted' and trace['semantic_reviewed'] is True
    totals = {sums['report_A_amount']['id'], sums['report_B_amount']['id']}
    assert set(trace['evidence_refs']) == totals
    public_review, = auxiliary.requests
    assert {row['value'] for row in public_review['claims']} == {120, 130}
    assert len(public_review['claims']) == 2
    assert len({c['basis_refs'][0]['receipt_id'] for c in sums.values()})==2
    identities=[c['basis_refs'][0]['data_identities']['reconciliation'] for c in sums.values()]
    assert all(identity==hypotheses[0]['source_data_identity'] for identity in identities)
    actual = {c['id']: c for c in answer['source_snapshot']['claims']}
    delivered = {t['ref'] for t in answer['render_trace']
                 if t['kind'] == 'claim' and t['disposition'] == 'accepted'}
    assert delivered == totals
    assert not any(c.get('target',{}).get('statistic')=='hypothesis_status' for c in answer['source_snapshot']['claims'])
    assert '120' in answer['body'] and '130' in answer['body'] and '支持与反证冲突' in trace['rendered_text']
    assert interpretation in answer['body'] and '外部真实性' in answer['body']
    root=next(r for r in answer['source_snapshot']['requirements'] if r.get('request_root'))
    coverage=next(t for t in answer['render_trace'] if t['kind']=='request' and root['id'] in t['requirement_ids'])
    assert coverage['disposition']=='accepted'
    checks=coverage['obligation_checks']
    support = {ref for check in checks for ref in check['support_refs']}
    assert support & actual.keys() == totals
    assert 'hypothesis:'+hid in support
    assert checks[0]['source']['start'] == 0 and checks[-1]['source']['end'] == len(content)
    assert all(c['outcome'] in {'satisfied','legitimate_unknown'} for c in checks)
    assert root['gap'] is None and not answer['issues']
    outcome=next(row for row in answer['requirement_outcomes'] if row['requirement_id']==root['id'])
    assert outcome['status']=='answered'
    (tmp_path/'h08-current-same-proposition-conflict.json').write_text(json.dumps(dict(
        input=content,source=[dict(row,day=row['day'].isoformat()) for row in frame.to_dict('records')],report_order=report_order,answer=answer,
        hypotheses=hypotheses,receipts=receipts,actual_public_review=auxiliary.requests,
        main_auxiliary_distinct=main is not auxiliary,Provider=0,remote_MCP=0),ensure_ascii=False,indent=2),encoding='utf-8')




def _qualify_h03_legacy_execution_metadata_reader():
    """Actual old AA metadata only; no old workspace/source permission restored."""
    import hashlib
    from copy import deepcopy
    from contextvars import Context
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.hypotheses import candidate_evidence_snapshot
    root=Path(__file__).parent/'fixtures'/'h03_legacy_execution'
    expected={'original_answer.json':'f8ecb3f176d7e30bdb920082c87a0a44da8bb3a444d1ca5981c5940033bc669f',
              'original_first_snapshot.json':'686b10432a88550c70365b670f0e08be91167832c64d317a29f984708505c182'}
    original={name:(root/name).read_bytes() for name in expected}
    assert {name:hashlib.sha256(raw).hexdigest() for name,raw in original.items()}==expected
    answer=json.loads(original['original_answer.json']);snapshot=json.loads(original['original_first_snapshot.json'])
    assert answer['session_id']=='39af18d6df92' and answer['answer_id']=='ans_31de5f3e108c2c255f1bc7af11272ff06a458087ad78a7688917e70a19856f15'
    assert answer['content_sha256']=='sha256:'+hashlib.sha256(answer['body'].encode('utf8')).hexdigest()
    raw_state=snapshot['analysis']['state'];assert raw_state['session_id']==answer['session_id']
    reference=next(r for r in raw_state['accepted_answers'] if r['answer_id']==answer['answer_id'])
    assert reference['sha256']=='sha256:'+expected['original_answer.json'] and reference['content_sha256']==answer['content_sha256']
    state=AnalysisSessionState.from_dict(deepcopy(raw_state),answer['session_id'])
    original_parts=deepcopy(answer['source_snapshot']['hypotheses']);observed=[]
    for part in original_parts:
        assert part['kind']=='hypothesis' and part['part_id'] and 'execution_context' not in part
        fresh=Context().run(candidate_evidence_snapshot,state,part)
        assert fresh[:-1]==part['evidence_snapshot'], 'No earlier source/receipt metadata difference substitutes for the missing-execution field guard'
        marker=fresh[-1]['execution_scope'];assert marker['state']=='unassessed' and '缺少可核执行适用元数据' in marker['reason']
        assert fresh!=part['evidence_snapshot']
        observed.append(dict(hypothesis_id=part['hypothesis_id'],execution_scope=marker,original_evidence_prefix_exact=True))
    assert len(observed)==2 and answer['source_snapshot']['hypotheses']==original_parts
    assert original=={name:(root/name).read_bytes() for name in expected}
    return dict(layer='Real old-AA missing-execution metadata reader component only; no old source_current/warm/cold workspace grant',
        answer_id=answer['answer_id'],body_sha256=answer['content_sha256'],fixture_sha256=expected,observed=observed)


def _qualify_h03_current_plan_reader_boundaries(loop,answer,reviewer,monkeypatch):
    """Extra reader probes after the original once-reviewed normal user chain."""
    from copy import deepcopy
    from contextvars import Context
    import hashlib
    from data_agent.agent.context import use_agent_context,get_current_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.workbench_view import build_workbench_view
    from data_agent.agent.publication import native
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from tests.support.publication_runtime import request,native_tool_receipt
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.session.history import load_canonical_history
    state=loop.context.analysis_state;before_plan=deepcopy(state.analysis_plan)
    trace=next(t for t in answer['render_trace'] if t.get('kind')=='hypothesis' and t.get('relation')=='supported')
    hid=trace['ref'];assert trace['semantic_reviewed'] is True and trace['disposition']=='accepted'
    part=next(p for p in answer['source_snapshot']['hypotheses'] if p['hypothesis_id']==hid)
    owner=part['business_requirement_id'];assert owner==state.active_business_requirement_id and answer['source_snapshot']['hypothesis_execution_contexts'][part['execution_context_ref']]
    assert part['text']=='sales在这两个原窗口的amount合计不同。'
    claims={c['id']:c for c in answer['source_snapshot']['claims']}
    assert trace['evidence_refs'] and all(claims[c]['scope']['dataset'] == 'sales' for c in trace['evidence_refs'])
    receipt_ids={p['receipt_id'] for cid in trace['evidence_refs'] for p in claims[cid]['basis_refs']}
    assert len(receipt_ids)==1
    comparison=next(r for r in state.tool_receipts if r['id'] in receipt_ids)
    from data_agent.agent.publication.facts import load_receipt_result
    with use_agent_context(loop.context):
        _, _, original_comparison, _ = load_receipt_result(session_id=loop.session_id, receipt_id=comparison['id'])
    assert original_comparison['metrics']['amount']['exact_aggregates'] == {'period_a':3.,'period_b':7.,'diff':4.}
    comparison_step=next(s for s in before_plan['method_plan'] if s['step_id']==comparison['step_id'])
    from data_agent.session.task_manager import task_manager
    completed_task=task_manager.get(comparison['task_id']);assert completed_task and completed_task['status']=='completed'
    assert completed_task['analysis_plan_id']==before_plan['id'] and completed_task['plan_sha256']==before_plan['plan_sha256']
    assert comparison['arguments']=={'name':'sales','date_col':'day','metrics':'amount','period_a':'2026-09-01~2026-09-02','period_b':'2026-09-03~2026-09-04'}
    reference=deepcopy(next(r for r in state.accepted_answers if r['answer_id']==answer['answer_id']))
    from data_agent.config import get_config
    root=get_config().sessions_resolved/loop.session_id;aa_path=root/reference['path'];aa_raw=aa_path.read_bytes()
    assert aa_path.resolve().is_relative_to(root.resolve()) and reference['sha256']=='sha256:'+hashlib.sha256(aa_raw).hexdigest()
    original_receipts=deepcopy(state.tool_receipts);original_answers=deepcopy(state.accepted_answers);main_calls=list(loop.client.calls);audit_count=len(reviewer.audit_requests)
    source_identity=deepcopy(part['source_data_identity']);fronts=[];controls=[];phases=[]
    def hashes():return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}
    def observe_phase(label,current,reason=''):
        outer=get_current_context();before_files=hashes();warm=build_workbench_view(state)
        def cold_read():
            assert get_current_context() is None
            loaded=load_analysis_state(loop.session_id)
            assert loaded.analysis_plan==state.analysis_plan and loaded.active_business_requirement_id==state.active_business_requirement_id
            return build_workbench_view(loaded)
        cold=Context().run(cold_read)
        assert get_current_context() is outer and hashes()==before_files
        for view in [warm,cold]:
            if current:
                assert any(c['id']==hid and c.get('relation')=='supported' for c in view['verified_conclusions'])
                assert not any(c['id']==hid for c in view['pending_findings'])
            else:
                assert not any(c['id']==hid for c in view['verified_conclusions'])
                matches=[c for c in view['pending_findings'] if c['id']==hid]
                assert len(matches)==1 and matches[0]['status']=='unassessed' and reason in matches[0]['gap']
        assert aa_path.read_bytes()==aa_raw and read_answer(loop.session_id,reference)==answer
        assert loop.context.workspace._publication_data_identity('sales')==source_identity
        phases.append(dict(phase=label,warm=warm,cold=cold,plan_id=state.analysis_plan['id'],plan_sha256=state.analysis_plan['plan_sha256'],active_business=state.active_business_requirement_id))
    with use_agent_context(loop.context):
        observe_phase('normal_new_metadata',True)
        # A real, schema-valid plan append retains the entire original step.
        # Mutate only after the original builder returned its real old header,
        # inside the actual snapshot path, not a fabricated HostSnapshot input.
        appended=deepcopy(before_plan);appended['requirement_revision']=state.requirement_revision
        appended['method_plan'].append(dict(step_id='h03_reader_boundary_append',goal='记录原竞争解释的未决限制',
            expected_output='当前原记录的限制边界',dataset_inputs=['sales'],combination_mode='independent',
            evidence_requirements=['原比较与未决原因边界'],required_evidence_step_ids=[],
            required_deliveries=[dict(requirement_id=owner,kind='limitation',scope={'datasets':['sales'],'metrics':['amount']},label='原竞争解释边界')]))
        original_builder=_owner_data_agent_agent_publication_snapshots._hypothesis_execution_context;mutations=[]
        def drift_after_original_builder(context,candidate,measured,**kwargs):
            value=original_builder(context,candidate,measured,**kwargs)
            if candidate.get('hypothesis_id')==hid and not mutations:
                assert value['current_plan']['plan_sha256']==before_plan['plan_sha256']
                result=commit_analysis_plan(appended)
                assert result['plan']['id']==before_plan['id'] and result['plan']['plan_sha256']!=before_plan['plan_sha256']
                assert result['plan']['method_plan'][:-1]==before_plan['method_plan']
                mutations.append(dict(original_header=deepcopy(value['current_plan']),committed_plan=deepcopy(result['plan'])))
            return value
        with monkeypatch.context() as observers:
            observers.setattr(_owner_data_agent_agent_publication_snapshots,'_hypothesis_execution_context',drift_after_original_builder)
            with pytest.raises(ContractError) as refused:_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
        assert mutations and refused.value.code=='hypothesis_execution_context'
        assert str(refused.value)=='冻结前当前计划或整步骤已变化。'
        assert state.analysis_plan==mutations[0]['committed_plan'] and state.tool_receipts==original_receipts
        rebound_task=task_manager.get(comparison['task_id']);assert rebound_task['status']=='completed' and rebound_task['id']==completed_task['id']
        assert rebound_task['plan_sha256']==state.analysis_plan['plan_sha256']!=comparison['plan_sha256']
        observe_phase('same_whole_step_new_SHA_after_actual_mixed_snapshot_refusal',True)
        # Additional canonical/native control probes. These two new local
        # requests are NOT original M01-M06 prompts or original47 actions.
        original_front=FixedAuthorizationClient.chat
        def observe_front(client,*args,**kwargs):
            before=len(client.requests);response=original_front(client,*args,**kwargs)
            fronts.extend(deepcopy(client.requests[before:]));return response
        with monkeypatch.context() as observers:
            observers.setattr(FixedAuthorizationClient,'chat',observe_front)
            new_text='另开一个独立业务，登记sales原记录数任务。'
            request(loop,new_text);new_owner=_h_bind_original_business(loop,'registry',['sales'],new_text)
            assert new_owner['id']!=owner and state.active_business_requirement_id==new_owner['id']
            new_business_plan={'contract_version':'stage3c0b.v2','requirement_revision':state.requirement_revision,
                'goal':new_text,'visualization_strategy':[],'method_plan':[dict(step_id='h03_reader_independent_rows',
                goal=new_text,expected_output='独立业务原记录数（本探针未计算）',dataset_inputs=['sales'],combination_mode='independent',
                evidence_requirements=['本独立业务的新执行回执'],method='describe_dataset',
                method_parameters={'name':'sales','record_count':True,'sum_columns':[]},
                required_deliveries=[dict(requirement_id=new_owner['id'],kind='measurement',scope={'datasets':['sales'],'quantity':'rows'},label='独立业务记录数')])]}
            independent=commit_analysis_plan(new_business_plan)['plan'];assert independent['id']!=before_plan['id']
            controls.append(dict(text=new_text,operation='start_analysis',business_id=new_owner['id'],request_id=next(m['request_id'] for m in reversed(load_canonical_history(loop.session_id).messages) if m.get('role')=='user'),plan=deepcopy(independent)))
            observe_phase('unrelated_real_business_and_plan_keeps_original_relation',True)
            continue_text='继续先前的竞争假设业务，登记新的正式比较计划，旧关系须按当前计划重新核对。'
            request(loop,continue_text)
            from data_agent.agent.publication.answer_source import business_task_binding
            offered_businesses=business_task_binding(loop.context);assert owner in offered_businesses['task_ids']
            assert next(t for t in offered_businesses['tasks'] if t['id']==owner)['original_text']==next(r['original_text'] for r in state.answer_requirements if r['id']==owner)
            rid,continued=native_tool_receipt(loop,'registry','continue_analysis',{'task_id':owner})
            assert rid and continued['status']=='continued' and continued['business_requirement_id']==owner
            assert state.active_business_requirement_id==owner
            new_step=deepcopy(comparison_step);new_step['step_id']='h03_reader_different_formal_step';new_step.pop('plan_id',None)
            new_step['goal']='原竞争命题在不同正式步骤重新核对';new_step['required_evidence_step_ids']=[]
            replanned=commit_analysis_plan({'contract_version':'stage3c0b.v2','requirement_revision':state.requirement_revision,
                'goal':next(r['original_text'] for r in state.answer_requirements if r['id']==owner),
                'visualization_strategy':[],'method_plan':[new_step]})['plan']
            assert replanned['id'] not in {before_plan['id'],independent['id']}
            assert replanned['method_plan'][0]['step_id']!=comparison_step['step_id']
            assert replanned['method_plan'][0]['method_parameters']==comparison_step['method_parameters']
            controls.append(dict(text=continue_text,operation='continue_analysis',business_id=owner,receipt_id=rid,actual_offered_businesses=offered_businesses,request_id=next(m['request_id'] for m in reversed(load_canonical_history(loop.session_id).messages) if m.get('role')=='user'),plan=deepcopy(replanned)))
            observe_phase('same_original_business_different_formal_plan_is_unassessed',False,'同业务当前计划或原整步骤已变化')
        assert len(fronts)==2 and len(controls)==2
        assert [f['current_request']['text'] for f in fronts]==[c['text'] for c in controls]
        extra_receipts=[r for r in state.tool_receipts if r['id'] not in {o['id'] for o in original_receipts}]
        assert [r['tool_name'] for r in extra_receipts]==['start_analysis','continue_analysis']
        assert [r['arguments'] for r in extra_receipts]==[{'datasets':['sales']},{'task_id':owner}]
        assert loop.client.calls==main_calls and len(reviewer.audit_requests)==audit_count==1
        assert state.accepted_answers==original_answers and aa_path.read_bytes()==aa_raw
        legacy=_qualify_h03_legacy_execution_metadata_reader()
    return dict(layer='Additional H03 reader/snapshot-boundary component probes after original accepted once-AA; not original20/3 or47/90 or extra numeric/model chain',
        original_answer_id=answer['answer_id'],original_answer_sha256=reference['sha256'],source_identity=source_identity,
        initial_plan=before_plan,completed_task_before=completed_task,completed_task_after_same_step_append=rebound_task,mixed_snapshot_refusal={'code':refused.value.code,'message':str(refused.value),'actual_mutations':mutations},
        phases=phases,extra_control_requests=controls,actual_fixed_front_requests=fronts,
        actual_extra_native_receipts=extra_receipts,actual_extra_control_count=2,actual_extra_plan_commits=3,
        extra_numerical_tool_calls=0,original_main_calls_preserved=main_calls,original_once_review_count=audit_count,
        final_actual_host_budget={'tool_calls':loop.context.turn_state.tool_calls,'max_tool_calls':loop.context.turn_state.budget.max_tool_calls},
        legacy_metadata_component=legacy)


@pytest.mark.parametrize('case', ['permitted_unknown', 'proof_unresolved', 'refuted', 'audit_unavailable'])
def test_current_hypothesis_mode_formal_delivery_keeps_original_strength_and_exact_cold_answer(engine, tmp_path, case):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    statement = 'sales的两期amount合计相等。' if case=='refuted' else '渠道构成导致sales的amount变化。'
    question = ('检验两期合计相等的命题，允许有据反驳。' if case=='refuted' else
                '证明渠道构成导致变化，未决时必须保留未完成。' if case=='proof_unresolved' else
                '检验渠道构成解释，允许未决但不得声称原因成立。')
    content = ('加载附件将其命名为sales；比较2026-09-01至2026-09-02与2026-09-03至2026-09-04的amount；'+question)
    args = dict(name='sales', date_col='day', metrics='amount', period_a='2026-09-01~2026-09-02', period_b='2026-09-03~2026-09-04')
    declaration = dict(kind='hypothesis', scope=dict(datasets=['sales'], metrics=['amount']))
    actions = [('propose_hypotheses', dict(data='sales', candidates=[dict(statement=statement,
        claim_type='descriptive' if case=='refuted' else 'causal', target_metrics=['amount'])]))]
    author = _NativeOriginalModel(content, 'sales', 'compare_periods', args, [declaration], actions)
    class Review(_HOriginalPublicReview):
        def chat(self, messages, system='', tools=None, **kwargs):
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            if case=='audit_unavailable' and system==INSTRUCTIONS:
                raise OSError('Original single review unavailable')
            return super().chat(messages, system=system, tools=tools, **kwargs)
    review = Review(content, permitted_unknown=case!='proof_unresolved', proof_required=case=='proof_unresolved',
                    expected_result_available=False if case=='proof_unresolved' else None)
    loop, answer = _joint_http_answer(engine, tmp_path, author, ['sales'],
        [pd.DataFrame(dict(day=pd.date_range('2026-09-01', periods=4), amount=[1.,2.,3.,4.]))],
        'hypothesis_formal_'+case, auxiliary_client=review)
    root = next(row for row in answer['source_snapshot']['requirements'] if row.get('request_root'))
    outcome = next(row for row in answer['requirement_outcomes'] if row['requirement_id']==root['id'])
    relation = next(row for row in answer['render_trace'] if row['kind']=='hypothesis')
    if case in {'permitted_unknown','refuted'}:
        assert outcome['status']=='answered'
        assert relation['disposition']=='accepted' and relation['semantic_reviewed'] is True
        assert relation['relation']==('refuted' if case=='refuted' else 'unresolved')
        assert relation['delivery_ids']
    else:
        assert outcome['status']!='answered' and relation['disposition']!='accepted'
        assert not relation.get('delivery_ids')
    assert len(author.authorization_requests)==0 and len(review.front.requests)==1
    assert [name for name in author.calls if name not in {'tool_search','load_data'}]==['start_analysis','propose_hypotheses','compare_periods']
    assert not any(claim.get('derivation',{}).get('operator')=='hypothesis_relation' for claim in answer['source_snapshot']['claims'])
    _, cfg = engine
    saved = next(message for message in reversed(load_session(loop.session_id)['messages']) if message.get('answer_ref'))
    raw = (cfg.sessions_resolved/loop.session_id/saved['answer_ref']['path']).read_bytes()
    assert read_answer(loop.session_id, saved['answer_ref'])==answer
    app = create_app(); app.config['agent_manager']=AgentManager(client_factory=lambda **_:object(), auxiliary_client_factory=lambda:object())
    with app.test_client() as http:
        cold = http.get('/api/sessions/'+loop.session_id).get_json()
    assert any(message.get('answer_ref')==saved['answer_ref'] and message['content']==answer['body'] for message in cold['messages'])
    with use_agent_context(loop.context):
        for fmt in ('md','html'):
            result = export_assistant_reply(loop.session_id, answer['body'], fmt, reply_id=saved['reply_id'])
            assert result['status']=='exported'
            exported = (cfg.sessions_resolved/loop.session_id/'reports'/result['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
            assert statement in exported
    assert (cfg.sessions_resolved/loop.session_id/saved['answer_ref']['path']).read_bytes()==raw
