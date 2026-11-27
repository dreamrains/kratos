"""Original hypothesis receipts, competing explanations, evidence, and current plans."""

from __future__ import annotations
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from data_agent.tools.registry import registry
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

from tests.support.publication_runtime import _NativeProductModel as _NativeOriginalModel
from tests.support.slice3_original_inputs import declare_hypothesis_duties
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.test_trusted_publication_semantics import engine


def _h_original_cold_answer(loop, answer, texts):
    """Observe exact historical AA and evidence through actual cold HTTP."""
    from contextvars import Context
    from data_agent.config import get_config
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    cfg=get_config()
    message,=[m for m in load_session(loop.session_id)['messages'] if m.get('answer_id')==answer['answer_id']]
    path=cfg.sessions_resolved/loop.session_id/message['answer_ref']['path'];raw=path.read_bytes()
    receipts=encode(loop.context.analysis_state.tool_receipts)
    app=create_app();app.config['agent_manager']=AgentManager(client_factory=lambda **_:object(),auxiliary_client_factory=lambda:object())
    def cold_read():
        with app.test_client() as http:
            restored=http.get('/api/sessions/'+loop.session_id).get_json()
            saved,=[m for m in restored['messages'] if m.get('answer_id')==answer['answer_id']]
            assert saved['answer_ref']==message['answer_ref'] and saved['content']==answer['body']
            response=http.get('/api/sessions/'+loop.session_id+'/replies/'+saved['reply_id']+'/evidence')
            assert response.status_code==200 and response.get_json()==build_view(answer,'turn')[0]
            assert response.headers['X-Accepted-Answer-SHA256']==message['answer_ref']['sha256']
        return read_answer(loop.session_id,message['answer_ref'])
    cold=Context().run(cold_read)
    assert cold==answer and all(text in cold['body'] for text in texts)
    assert app.config['agent_manager'].get(loop.session_id) is None
    assert path.read_bytes()==raw and encode(loop.context.analysis_state.tool_receipts)==receipts
    return cold



@pytest.mark.parametrize('route,source',[('direct','current'),('registry','current'),('registry','changed_version'),('registry','missing_original')])
def test_original_q14_real_hypothesis_producer_and_unresolved_explanations(engine,tmp_path,route,source):
    from data_agent.agent.hypotheses import persist_hypothesis_set,hydrate_hypothesis_refs
    from tests.support.source_units import unit_request as request
    from tests.support.publication_inputs import load_original_input
    loop,cfg=engine;path=cfg.workspace_resolved/'sales.csv';path.parent.mkdir(parents=True,exist_ok=True);path.write_text('day,amount\n2026-09-01,10\n2026-09-02,20\n2026-09-03,30\n',encoding='utf-8');loaded,result=load_original_input(loop,path,'sales');assert loaded,result;assert loop.context.workspace._publication_data_identity('sales')
    state=loop.context.analysis_state;content='请提出并检验至少两种竞争性假设，分析sales的amount描述性趋势；没有对照时原因保持未决。'
    declaration={'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['amount']}}
    request(loop,content)
    _h_bind_original_business(loop,route,['sales'],content,declarations=[declaration],proposals=[
        ('propose_hypotheses',{'data':'sales','candidates':amount_candidates(statement='amount has a directional trend over time in sales.')}),
        ('analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'})])
    assert_hypothesis_duties(loop,content)
    payload=register_amount_candidates(loop,route,'sales',statement='amount has a directional trend over time in sales.');assert len(payload['hypotheses'])>=2
    rid,raw,summary=_p1_original_call(loop,route,'analyze_time_series',{'name':'sales','date_col':'day','value_col':'amount'})
    assert rid and raw and not raw.get('error'),summary
    if source=='changed_version':
        from tests.support.source_units import external_source_write
        external_source_write(loop,'sales',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=3),'amount':[90.,80.,70.]}))
    elif source=='missing_original':
        original=cfg.sessions_resolved/loop.session_id/next(r['detail_ref']['path'] for r in state.tool_receipts if r['id']==rid);original_raw=original.read_bytes();original.rename(original.with_suffix('.preserved'));assert original.with_suffix('.preserved').read_bytes()==original_raw and not original.exists()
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
            assert not loop.context.workspace._receipt_identity_matches('sales',hypotheses['source_data_identity'])
            assert not current_parts and not relations
        else:
            assert original.with_suffix('.preserved').is_file() and not original.exists()
            assert any(g.get('receipt_id')==rid for g in loop._publication_runtime[3])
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
        terminal_content=[{'purpose':'limitation','text':'渠道与噪声是未决的竞争解释；当前描述比较未执行因果识别，原因仍未完成。'}], authorization_permissions='all')
    model.hypothesis_relations={descriptive:'supported',causal:'unresolved',noise:'unresolved'}
    reviewer=_HOriginalPublicReview(content,texts=['渠道与噪声是未决的竞争解释；当前描述比较未执行因果识别，原因仍未完成。'],expected_result_available=False, authorization_permissions=('load_data','start_analysis','propose_hypotheses','compare_periods','tool_search'))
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
    assert [n for n in model.calls if n not in {'tool_search','load_data'}]==['propose_hypotheses','compare_periods'] and not loop.context.analysis_state.pending_confirmations
    assert len(reviewer.audit_requests)==1 and not model.audit_requests


def _h_bind_original_business(loop,route,names,content,*,proposals=(),declarations=()):
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.request_requirements import request_business_owners
    from data_agent.session.history import load_canonical_history
    original=next(m for m in reversed(load_canonical_history(loop.session_id).messages) if m.get('role')=='user' and m.get('request_id'))
    assert original['content']==content
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.llm.client import ToolCall
    from data_agent.agent.request_context import request_source_view
    start={'datasets':names}
    if declarations:
        start['obligations']=[dict(item,source_ref=request_source_view(loop)['message_ref']) for item in declarations]
    actions=[('start_analysis',start),*proposals]
    calls=[ToolCall('original_h_action_'+str(i),name,args) for i,(name,args) in enumerate(actions)]
    kernel_request_frame(loop,[name for name,_ in actions],proposed=calls)
    rid,started=native_tool_receipt(loop,route,'start_analysis',start)
    assert rid and started['status']=='started',started
    if proposals:
        kernel_request_frame(loop,[name for name,_ in proposals],proposed=calls[1:])
    root=current_request_root(loop.context.analysis_state,loop.messages)
    assert root is not None
    owner,=request_business_owners(loop.context.analysis_state,root).values()
    assert owner and owner['id']==started['business_requirement_id'] and owner['original_text']==content
    return owner


def assert_hypothesis_duties(loop,content):
    from data_agent.agent.request_context import current_request_root
    from data_agent.agent.request_requirements import request_business_owners
    root=current_request_root(loop.context.analysis_state,loop.messages)
    assert root is not None
    owner,=request_business_owners(loop.context.analysis_state,root).values()
    assert owner and owner['original_text']==content
    assert not hasattr(loop.context.analysis_state,'analysis_plan')
    from data_agent.agent.request_requirements import business_delivery_proposals
    duties=[*owner.get('necessary_deliveries',[]),*business_delivery_proposals(owner)]
    assert duties and all(d['kind']=='hypothesis' for d in duties)


def _h_original_public_relation(request,part):
    claims=[c for c in request['claims'] if c['id'] in part['claim_refs']]
    assert all(c['target'].get('dataset')==part['dataset'] for c in claims)
    if part['claim_type']!='descriptive':return 'unresolved',[],['描述测量未识别替代原因、噪声或总体基线；原因保持未决。']
    text=part['text'];dataset=part['dataset']
    # H03 now checks the actual business and dispatch, never a plan/step vote.
    if claims:
        execution=request['hypothesis_execution_contexts'][part['execution_context_ref']]
        assert execution['business_requirement_id']==part['business_requirement_id']
        assert execution['source_data_identity']==part['source_data_identity']
        receipts={row['receipt_id'] for row in execution['executions']}
        bases={row['claim_id']:{b['receipt_id'] for b in row['bases']} for row in execution['claim_bases']}
        assert all(bases[claim['id']] and bases[claim['id']]<=receipts for claim in claims)
    if text==f'amount has a directional trend over time in {dataset}.':
        matches=[c for c in claims if c['target'].get('tool')=='analyze_time_series' and c['target'].get('business_product',{}).get('parameters',{}).get('time_series_output')=='trend']
        assert len(matches)<=1
        if not matches:return 'unresolved',[],['没有该完整命题在当前对象实际执行的趋势测量。']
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


def _h_lean_relation(view, part):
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
    if claims:
        execution = view['hypothesis_execution_contexts'][part['execution_context_ref']]
        assert execution['business_requirement_id'] and execution['source_data_identity']
        applicable = {r['receipt_id'] for r in execution['executions']}
        bases = {row['claim_id']: {basis['receipt_id'] for basis in row['bases']}
                 for row in execution['claim_bases']}
        assert all(bases[claim['id']] and bases[claim['id']]<=applicable for claim in claims)
    trends = [c for c in claims if isinstance(c['value'], dict) and 'slope' in c['value']]
    if predicate == 'trend':
        assert len(trends) <= 1
        if not trends: return 'unresolved', ['没有该完整命题在当前对象实际执行的趋势测量。']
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
    def __init__(self, content, *, permitted_unknown=False, texts=(), expected_result_available=None, proof_required=False,review_proposals=None, authorization_permissions='none'):
        from tests.support.execution_authorization import FixedAuthorizationClient
        self.review_proposals=review_proposals or [dict(kind='hypothesis',scope=dict(datasets=['sales'],metrics=['amount']))]
        self.content=content; self.permitted_unknown=permitted_unknown; self.texts=set(texts)
        self.front=FixedAuthorizationClient(permitted=authorization_permissions)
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
                relation, limits = _h_lean_relation(q, part)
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
                    assert proposal in self.review_proposals
                if part['kind']=='request' and part.get('purpose')!='business_obligation' and self.expected_result_available is False:
                    row['disposition']='gap'
            decisions[slot]=row
        return Response(text=encode(dict(command='submit_review', decisions=decisions)))


def _h_publish_original_once(loop,content,*,permitted_unknown=False,review_proposals=None):
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.llm.client import Response, ToolCall
    from tests.support.review_observation import observe_review
    review = _HOriginalPublicReview(content, permitted_unknown=permitted_unknown,review_proposals=review_proposals)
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
    slots = [key for key, product in model_product_slots(view).items()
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
        assert spans and all(answer['body'][t['start']:t['end']] == span_text(answer, t) for t in spans)
    if host.get('hypotheses'):
        assert review.calls == 1
    assert not any(c.get('target', {}).get('statistic') == 'hypothesis_status' for c in answer['source_snapshot']['claims'])
    return snapshot, answer, review


def _h_original_record(loop,route,hid,tool,delta,phrase='原测量只能支持当前描述谓词'):
    from tests.support.publication_runtime import native_tool_receipt
    payload={'claim':phrase,'dataset':'sales','method':tool,'tool_calls':[tool],'result_summary':'Actual current original tool receipt','limitations':['No causal or external validation'],'confidence':'high','measurements':[{'metric':'amount','delta':delta}], 'competing_hypotheses':[{'hypothesis_id':hid,'relation':'refutes' if delta==0 else 'supports','metric':'amount','observed':'flat' if delta==0 else 'increased' if delta>0 else 'decreased'}]}
    _,parsed=native_tool_receipt(loop,route,'record_evidence_record',{'record_json':payload});assert parsed.get('evidence_id'),parsed
    from data_agent.agent.publication.source_archives import hydrate_refs
    return next(v for v in hydrate_refs(loop.context.analysis_state.evidence_records) if v['id']==parsed['evidence_id'])


@pytest.mark.parametrize('route,case',[('direct','support'),*[( 'registry',case) for case in ['support','refute','conflict','reverse','negated_text','claimed_proven','wrong_dataset','wrong_business','changed_version','english']]])
def test_original_h_real_producer_predicate_scope_and_dependency_joint_conditions(engine, tmp_path, route, case):
    from copy import deepcopy
    from tests.support.publication_inputs import load_original_input
    from tests.support.source_units import unit_request as request
    from data_agent.agent.publication.native import resolve_hypothesis_claims
    loop, cfg = engine
    frame = pd.DataFrame({'day': pd.date_range('2026-09-01', periods=4), 'amount': [1.0, 3.0, 1.0, 3.0]})
    path = cfg.workspace_resolved / 'sales.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    loaded, result = load_original_input(loop, path, 'sales')
    assert loaded, result
    content = '检验sales的amount是否变化；同时保留竞争原因的未决边界。'
    declaration={'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['amount']}}
    request(loop,content)
    steps = [] if case in ['negated_text', 'claimed_proven'] else [('compare_periods', {'name': 'sales', 'date_col': 'day', 'metrics': 'amount', 'period_a': '2026-09-01~2026-09-02', 'period_b': '2026-09-03~2026-09-04'})] if case == 'refute' else [('analyze_time_series', {'name': 'sales', 'date_col': 'day', 'value_col': 'amount'})]
    if case in ['conflict', 'reverse']:
        steps.append(('compare_periods', {'name': 'sales', 'date_col': 'day', 'metrics': 'amount', 'period_a': '2026-09-01~2026-09-02', 'period_b': '2026-09-03~2026-09-04'}))
    planned_tests = steps or [('analyze_time_series', {'name': 'sales', 'date_col': 'day', 'value_col': 'amount'})]
    _h_bind_original_business(loop, route, ['sales'], content, declarations=[declaration], proposals=[('propose_hypotheses', {'data': 'sales', 'candidates': amount_candidates()}), *planned_tests])
    assert_hypothesis_duties(loop, content)
    state = loop.context.analysis_state
    hs = register_amount_candidates(loop, route, 'sales')
    primary = next((h for h in hs['hypotheses'] if h['claim_type'] == 'descriptive'))
    hid = primary['id']
    records = []
    originals = []
    if case not in ['negated_text', 'claimed_proven']:
        for tool, args in steps:
            rid, result, summary = _p1_original_call(loop, route, tool, args)
            delta = result['trend']['slope'] if tool == 'analyze_time_series' else result['metrics']['amount']['diff']
            assert delta == (0.4 if tool == 'analyze_time_series' else 0)
            record = _h_original_record(loop, route, hid, tool, delta, 'Revenue changed.' if case == 'english' else '原测量只能支持当前描述谓词')
            records.append(record)
            originals.append(dict(receipt=rid, result=result))
    else:
        records = [dict(id='text_only', dataset='sales', business_requirement_id=hs['business_requirement_id'], claim='It is false that ' + primary['claim'] if case == 'negated_text' else primary['claim'] + ' 已证明', measurements=[{'metric': 'amount', 'delta': 999}], competing_hypotheses=[{'hypothesis_id': hid, 'relation': 'supports', 'metric': 'amount', 'observed': 'increased'}])]
    if case == 'reverse':
        records.reverse()
    if case == 'wrong_dataset':
        records[0]['dataset'] = 'other'
    if case == 'wrong_business':
        records[0]['business_requirement_id'] = 'other_business'
    before = deepcopy(hs)
    if case == 'changed_version':
        from tests.support.source_units import external_source_write
        external_source_write(loop, 'sales', frame.assign(amount=[9.0, 8.0, 7.0, 6.0]))
    claims, gaps = resolve_hypothesis_claims(session_id=loop.session_id, hypothesis_set=hs, evidence_records=records)
    assert not claims and gaps
    assert hs == before
    assert all((h['status'] == 'proposed' and (not {'supporting_evidence_ids', 'conflicting_evidence_ids', 'evidence_relations', 'related_evidence_ids', 'distinguishing_test'}.intersection(h)) for h in hs['hypotheses']))
    snap, answer, review = _h_publish_original_once(loop, content)
    traces = {p['ref']: p for p in answer['render_trace'] if p['kind'] == 'hypothesis'}
    expected = 'refuted' if case in ['refute', 'conflict', 'reverse'] else 'unresolved'
    if case != 'changed_version':
        assert hid in traces and traces[hid]['relation'] == expected and (traces[hid]['semantic_reviewed'] is True)
        if expected == 'refuted':
            proof_claims = {c['id']: c for c in answer['source_snapshot']['claims']}
            cited = [proof_claims[cid] for cid in traces[hid]['evidence_refs']]
            assert all((c['scope']['dataset'] == 'sales' for c in cited))
            selected = [c for c in cited if c['target'].get('business_product', {}).get('parameters', {}).get('comparison_output') == 'comparison']
            assert len(selected) == 1 and selected[0]['basis_refs'][0]['tool_name'] == 'compare_periods'
            assert selected[0]['value']['amount']['exact_aggregates'] == {'period_a': 4.0, 'period_b': 4.0, 'diff': 0.0}
        else:
            assert traces[hid]['relation'] not in ['supported', 'refuted', 'contested']
    else:
        assert hid not in traces
        pending = [g['public_context'] for g in gaps if g.get('hypothesis_id') == hid]
        assert pending and all((not v['source_current'] and (not v['claim']) and (not {'roles_current', 'candidate_action'}.intersection(v)) for v in pending))
        assert not loop.context.workspace._receipt_identity_matches('sales', hs['source_data_identity'])
        assert not any((p['hypothesis_id'] == hid for p in snap.as_dict().get('hypotheses', [])))
        assert not any((t.get('purpose') == 'conditional_action' and t.get('disposition') == 'accepted' for t in answer['render_trace']))
    if case in ['wrong_dataset', 'wrong_business']:
        assert records[0]['dataset'] == 'other' if case == 'wrong_dataset' else records[0]['business_requirement_id'] == 'other_business'
        assert originals and any((c['basis_refs'][0]['receipt_id'] == originals[0]['receipt'] for c in answer['source_snapshot']['claims']))
    (tmp_path / 'h-original-joint.json').write_text(json.dumps(dict(route=route, case=case, hypotheses=hs, records=records, originals=originals, candidates=hs, claims=claims, gaps=gaps, expected=expected, answer=answer, review=review.audit_requests, Provider=0), ensure_ascii=False, indent=2), encoding='utf-8')


def test_original_h_normal_conflict_then_dependency_loss_and_cold_history(engine,tmp_path):
    import hashlib
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.products import read_products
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
    model=_NativeOriginalModel(content,'',actions[-1][0],actions[-1][1],[],actions[:-1],
        expected_root_outcome='legitimate_unknown',terminal_content=[{'purpose':'interpretation','text':'整体趋势与分期总量回答不同问题；两期合计一致不能消除逐日波动，也不能识别渠道成因，竞争解释保持未决。'}],
        product_filters=[dict(kind='claim',tool='analyze_time_series',dataset='sales',parameters={'time_series_output':'trend'}),
            dict(kind='claim',tool='compare_periods',dataset='sales',parameters={'comparison_output':'comparison'})],
        batch_actions=True, authorization_permissions='all')
    model.hypothesis_relations={descriptive:'supported',causal:'unresolved'}
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[1.,3.,1.,3.]})
    reviewer=_HOriginalPublicReview(content,permitted_unknown=True,texts=['整体趋势与分期总量回答不同问题；两期合计一致不能消除逐日波动，也不能识别渠道成因，竞争解释保持未决。'], authorization_permissions=('load_data','start_analysis','propose_hypotheses','analyze_time_series','compare_periods','record_evidence_record','tool_search'))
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
        without_notes=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
        assert trend_ids|comparison_ids <= {c['id'] for c in without_notes['claims']}
        state.evidence_records=original_notes;state.save()
        path=root/trend['detail_ref']['path'];backup=path.with_suffix('.preserved-original')
        assert path.resolve().is_relative_to(root.resolve()) and backup.resolve().is_relative_to(root.resolve()) and not backup.exists()
        raw=path.read_bytes();path.rename(backup);assert backup.read_bytes()==raw and not path.exists()
        snapshot=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict();view=snapshot
    assert not trend_ids & {c['id'] for c in snapshot['claims']}
    assert not trend_ids & {c['id'] for c in view['claims']}
    assert comparison_ids <= {c['id'] for c in view['claims']}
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
        restored_view=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    from data_agent.agent.publication.accepted_answers import hypothesis_fragment_current
    from data_agent.agent.hypotheses import candidate_execution_scope
    original_part=next(p for p in answer['source_snapshot']['hypotheses'] if p['hypothesis_id']==supported_hid)
    def current_relation(current):
        candidate=next((p for p in current['hypotheses'] if p['part_id']==original_part['part_id']),None)
        return hypothesis_fragment_current(relation,original_part,candidate,
            {c['id']:c for c in answer['source_snapshot']['claims']},{c['id']:c for c in current['claims']},
            execution_scope=candidate_execution_scope(state,original_part,answer['source_snapshot'].get('hypothesis_execution_contexts',{})))
    assert current_relation(restored_view)
    with use_agent_context(loop.context):
        support_path=root/comparison['detail_ref']['path'];support_backup=support_path.with_suffix('.preserved-support-original')
        assert support_path.resolve().is_relative_to(root.resolve()) and support_backup.resolve().is_relative_to(root.resolve()) and not support_backup.exists()
        support_raw=support_path.read_bytes();support_path.rename(support_backup);assert support_backup.read_bytes()==support_raw and not support_path.exists()
        support_loss=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    assert not current_relation(support_loss)
    assert not comparison_ids & {c['id'] for c in support_loss['claims']}
    saved_paths=list((root/'analyses').glob('answer_*.json'));originals={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in saved_paths}
    factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config['agent_manager']=factory()
    calls=list(model.calls)
    with app.test_client() as http:
        message=next(m for m in load_session(loop.session_id)['messages'] if m.get('answer_id')==answer['answer_id'])
        cold=http.get('/api/sessions/'+loop.session_id+'/replies/'+message['reply_id']+'/evidence').get_json()
        history=http.get('/api/sessions/'+loop.session_id).get_json()
    assert model.calls==calls
    from contextvars import Context
    assert cold['body']==answer['body'] and cold['answer_id']==answer['answer_id']
    assert trend_ids <= {c['id'] for c in Context().run(read_products,state,trend)[0]}
    with pytest.raises(FileNotFoundError):Context().run(read_products,state,comparison)
    assert any(m.get('answer_id')==answer['answer_id'] and m['content']==answer['body'] for m in history['messages'])
    new_content='改为计算sales的amount当前合计，不继承旧假设状态。'
    next_model=_NativeOriginalModel(new_content,'sales','describe_dataset',{'name':'sales','record_count':True,'sum_columns':['amount']},[],
        product_filters=[dict(kind='claim',tool='describe_dataset',dataset='sales',statistic='sum',metric='amount')],authorization_permissions=('describe_dataset','tool_search'))
    declare_review_original(next_model,original=content)
    next_model.review_hypotheses.update({descriptive,causal})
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
    from tests.support.publication_runtime import native_tool_receipt
    from data_agent.agent.publication.source_archives import hydrate_refs
    payload={'claim':claim,'dataset':dataset,'method':'analyze_time_series','tool_calls':['analyze_time_series'],'tool_receipt_ids':[rid],'result_summary':'Real current original trend','limitations':['Descriptive only;no causal validation'],'confidence':'medium','measurements':[{'metric':'amount','delta':delta}],'competing_hypotheses':[{'hypothesis_id':hid,'relation':'supports','metric':'amount','observed':'increased'} for hid in hids]}
    _,parsed=native_tool_receipt(loop,route,'record_evidence_record',{'record_json':payload})
    return parsed,next((v for v in hydrate_refs(loop.context.analysis_state.evidence_records) if v.get('id')==parsed.get('evidence_id')),None)


@pytest.mark.parametrize('route,case',[('direct','current_control'),('registry','other_object'),('registry','other_business'),('registry','current_control')])
def test_original_h02_h03_real_other_object_and_business_receipts(engine,tmp_path,route,case):
    from tests.support.publication_inputs import load_original_input
    from tests.support.source_units import unit_request as request
    from data_agent.agent.publication.native import resolve_hypothesis_claims
    from data_agent.agent.publication.facts import load_execution_binding
    loop,cfg=engine
    frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[1.,2.,3.,4.]})
    for name in ['sales','other']:
        path=cfg.workspace_resolved/(name+'.csv');path.parent.mkdir(parents=True,exist_ok=True)
        frame.to_csv(path,index=False);loaded,result=load_original_input(loop,path,name);assert loaded,result
    content='检验当前sales和other的amount变化，各自核原证据，不继承其他对象或其他业务的证据。'
    request(loop,content)
    owner=_h_bind_original_business(loop,route,['sales','other'],content)
    declare_hypothesis_duties(loop,route,['sales','other'],'original_a')
    target=register_amount_candidates(loop,route,'sales',statement='amount has a directional trend over time in sales.')
    other=register_amount_candidates(loop,route,'other',statement='amount has a directional trend over time in other.')
    hid=target['hypotheses'][0]['id'];otherhid=other['hypotheses'][0]['id']
    dataset='other' if case=='other_object' else 'sales'
    rid,result,_=_p1_original_call(loop,route,'analyze_time_series',{'name':dataset,'date_col':'day','value_col':'amount'})
    assert result['trend']['slope']==1.
    state=loop.context.analysis_state
    receipt=next(r for r in state.tool_receipts if r['id']==rid)
    assert load_execution_binding(loop.context,receipt)['method']=='analyze_time_series'
    assert set(receipt['data_identities'])=={dataset}
    original,record=_h_scope_record(loop,route,dataset,target['hypotheses'][0]['claim'],[hid,otherhid] if case=='other_object' else [hid],rid,1.)
    assert record,original
    if case=='other_business':
        content='独立业务B：重新检验sales的amount趋势，不能借业务A的测量完成。'
        request(loop,content)
        second=_h_bind_original_business(loop,route,['sales'],content,declarations=[
            {'kind':'hypothesis','scope':{'datasets':['sales'],'metrics':['amount']}}])
        assert second['id']!=owner['id']
        target=register_amount_candidates(loop,route,'sales',statement='amount has a directional trend over time in sales.')
        hid=target['hypotheses'][0]['id']
        assert target['business_requirement_id']==second['id']
        assert owner['id'] in receipt['requirement_ids']
    records=[record]
    claims,gaps=resolve_hypothesis_claims(session_id=loop.session_id,hypothesis_set=target,evidence_records=records)
    primary=target['hypotheses'][0]
    assert not claims and gaps and primary['status']=='proposed'
    assert not {'supporting_evidence_ids','conflicting_evidence_ids','evidence_relations','related_evidence_ids','distinguishing_test'}.intersection(primary)
    snap,answer,review=_h_publish_original_once(loop,content,review_proposals=[dict(kind='hypothesis',scope=dict(datasets=[name],metrics=['amount'])) for name in ['sales','other']])
    traces={part['ref']:part for part in answer['render_trace'] if part['kind']=='hypothesis'}
    actual=traces[hid]
    assert actual['semantic_reviewed'] is True and actual['relation']==('supported' if case=='current_control' else 'unresolved')
    if case=='other_object':
        assert traces[otherhid]['relation']=='supported' and traces[otherhid]['semantic_reviewed'] is True
        assert all(c['target']['dataset']=='other' for c in snap.as_dict()['claims'])
    if case=='other_business':assert not next(h for h in snap.as_dict()['hypotheses'] if h['hypothesis_id']==hid)['claim_refs']
    (tmp_path/'h-real-other-identity.json').write_text(json.dumps(dict(case=case,route=route,original_receipt=receipt,target=target,records=records,answer=answer,actual_public_review=review.audit_requests,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route,source',[('direct','known_roles'),('registry','known_roles'),('registry','unknown_roles'),('registry','changed_version'),('registry','missing_original')])
def test_original_h12_real_competitors_have_specific_distinguishing_steps_in_body(engine, tmp_path, monkeypatch, route, source):
    import io
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.session.workspace import Workspace
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app
    from tests.support.review_observation import observe_review
    from tests.test_n2_multiturn_context import ReturnAuthor, fixed_client

    fixture_loop, cfg = engine
    fixture_loop._reset_turn_tracking()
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
    initial = ReturnAuthor(setup, measure, ('load_data','start_analysis','describe_dataset','tool_search'), [], statistic='rows', select=None)
    client = fixed_client(initial, requests)
    app = create_app()
    manager = AgentManager(client_factory=lambda **_: client, auxiliary_client_factory=lambda: client)
    app.config['agent_manager'] = manager
    with app.test_client() as http:
        upload = http.post('/api/upload', data={'file': (io.BytesIO(frame.to_csv(index=False).encode('utf-8')), 'sales.csv')},
                           content_type='multipart/form-data')
        assert upload.status_code == 200
        initial.tickets={'sales':upload.get_json()}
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
            identity=loop.context.workspace._publication_data_identity('sales')
            assert identity and loop.context.workspace._receipt_identity_matches('sales',identity)
        healthy = source in {'known_roles', 'unknown_roles'}
        # Record metadata is an annotation original, not candidate authority.
        metadata_current=(role_path.is_file() and role['source_binding']['data_identity']==identity
            and __import__('hashlib').sha256(role_raw).hexdigest()==role['source_binding']['artifact_sha256'])
        assert metadata_current is healthy
        roles={'metadata_current':metadata_current,'actual_source_identity':identity}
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
        elif source in {'unknown_roles','missing_original'}:
            advice = [
                '所需字段缺口：当前原件尚未核定可对照的其他指标角色；不从列名猜测。',
                '所需字段缺口：当前原件尚未核定分组字段角色；不从列名猜测。',
            ]
        else:
            advice = []
        limitation = '字段语义或原元信息仍有待核项；已有描述测量不证明竞争原因，原因仍未决。' if not healthy else (
            '当前描述测量不能排除竞争原因，原因仍未决。')
        parts = [{'purpose': 'limitation', 'text': limitation}]
        parts.extend({'purpose': 'conditional_action', 'text': text} for text in advice)
        actions = [('start_analysis', {'datasets': ['sales']}), ('propose_hypotheses', {'data': 'sales', 'candidates': candidates})]
        if source!='changed_version':
            actions.append(('analyze_time_series', {'name': 'sales', 'date_col': 'day', 'value_col': 'amount'}))
        author = ReturnAuthor(content, actions, tuple(tool for tool, _ in actions), parts, select=None)
        reviewer = _HOriginalPublicReview(content, permitted_unknown=True, texts=[p['text'] for p in parts], authorization_permissions=('start_analysis','propose_hypotheses','analyze_time_series','tool_search'))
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
        actual_advice = {span_text(answer, t) for t in answer['render_trace'] if t.get('purpose') == 'conditional_action'
                         and t['disposition'] == 'accepted'}
        assert actual_advice == set(advice)
        assert '未决' in answer['body'] and '已排除' not in answer['body']
        assert all(statement in answer['body'] for statement in statements)
        assert all(not {'roles_current','candidate_action'}.intersection(item)
            for req in answer['source_snapshot']['requirements'] for item in req.get('verified_limits',[])
            if item['kind']=='hypothesis_pending')
        if source!='changed_version':
            assert all(text in answer['body'] for text in advice)
            assert any(r['tool_name'] == 'analyze_time_series' and r.get('request_requirement_id') == scope['id']
                       for r in state.tool_receipts)
        if source == 'unknown_roles':
            assert 'orders' not in answer['body'] and 'segment 分组' not in answer['body']
        if not healthy:
            assert limitation in answer['body']
        cold = _h_original_cold_answer(loop, answer, [*statements, *advice])
        from data_agent.agent.publication.renderer import accepted_render_rows,rendered_text
        assert {rendered_text(cold,row) for row in accepted_render_rows(cold,{'text'},visible=True) if row.get('purpose')=='conditional_action' and row.get('semantic_reviewed')}==set(advice)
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
        batch_actions=True, expected_root_outcome='legitimate_unknown',terminal_content=content_parts, authorization_permissions='all')
    model.coalesce_tools = {name for name, _ in actions}
    model.hypothesis_relations={statement(n):'supported' if n==selected else 'unresolved' for n in names}
    model.hypothesis_relations.update({causal(n):'unresolved' for n in names})
    frame=(pd.DataFrame({'day':pd.date_range('2026-09-01',periods=60),'amount':list(range(1,61)),
        'orders':[i/10 for i in range(1,61)],'segment':['A','B']*30}) if case=='distinguishing_steps' else
        pd.DataFrame({'day':pd.date_range('2026-09-01',periods=4),'amount':[1.,2.,3.,4.],'orders':[1.,1.,2.,2.],'segment':['A','B','A','B']}))
    reviewer=_HOriginalPublicReview(content,permitted_unknown=True,texts=[p['text'] for p in content_parts], authorization_permissions=('load_data','start_analysis','propose_hypotheses','describe_dataset','compare_periods','record_evidence_record','preview_data','tool_search'))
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
        from data_agent.agent.publication.facts import load_execution_binding
        from data_agent.agent.context import use_agent_context
        with use_agent_context(loop.context):assert load_execution_binding(loop.context,receipt)['method']=='compare_periods'
        assert state.active_business_requirement_id in receipt['requirement_ids']
    if case=='distinguishing_steps':assert all(x in answer['body'] for x in ['orders','segment','day','对照','分组','基线','未决']) and '已排除' not in answer['body']
    (tmp_path/'h-actual-normal-joint.json').write_text(json.dumps(dict(case=case,answer=answer,hypotheses=hypotheses,records=records,receipts=state.tool_receipts,calls=model.calls,Provider=0,remote_MCP=0),ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='current_control':
        reader_probe=qualify_hypothesis_receipt_boundaries(loop,answer,reviewer,monkeypatch)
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
        metrics=['report_A_amount','report_B_amount'],quantity='sum')))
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
                    product,=[slot for slot,row in model_product_slots(view).items()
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
        batch_actions=True, authorization_permissions='all')
    main.coalesce_tools = {'propose_hypotheses', 'describe_dataset'}
    class IndependentReview:
        def __init__(self):
            self.front=FixedAuthorizationClient(permitted=('load_data','start_analysis','propose_hypotheses','describe_dataset','tool_search'))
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
                elif part.get('purpose')=='business_obligation':
                    assert part['kind']=='request' and part['business_obligation'] in specs and part['text']==content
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
    authorization_input=json.loads(authorization['messages'][-1]['content'])
    offered=authorization_input['proposed_actions']
    upload,=authorization_input['current_uploads']['uploads']
    assert [p['name'] for p in offered.values()]==['load_data']
    assert next(iter(offered.values()))['action']=={'action':'load_data','arguments':{
        'name':'reconciliation','source':'upload:'+upload['upload_id'],'context':'','fmt':''}}
    from hashlib import sha256
    assert upload['filename']=='reconciliation.csv' and upload['sha256']=='sha256:'+sha256(frame.to_csv(index=False).encode('utf-8')).hexdigest()
    root=next(r for r in loop.context.analysis_state.answer_requirements if r.get('request_root'))
    assert {'inspection','hypotheses','business_change','data_input'}==set(root['execution_authorization']['business_scope']['operations'])
    assert len(auxiliary.front.requests)==1
    registration, = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'start_analysis']
    assert registration['arguments']['datasets'] == actions[0][1]['datasets']
    assert registration['arguments']['obligations'] == [
        {'kind':spec['kind'],'scope':spec['scope'],'source_ref':authorization_input['current_request']['message_ref']}
        for spec in specs]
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
    assert '120' in answer['body'] and '130' in answer['body'] and '支持与反证冲突' in span_text(answer, trace)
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
    cold = _h_original_cold_answer(loop, answer, [statement, interpretation, '120', '130'])
    conflict, = [row for row in cold['render_trace'] if row['kind']=='hypothesis' and row['ref']==hid]
    assert cold['answer_id']==answer['answer_id'] and conflict['relation']=='contested'
    assert statement in span_text(cold,conflict) and span_text(answer,trace)==span_text(cold,conflict)
    assert totals <= {row['ref'] for row in cold['render_trace'] if row['kind']=='claim' and row['disposition']=='accepted'}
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


def qualify_hypothesis_receipt_boundaries(loop,answer,reviewer,monkeypatch):
    from contextvars import Context
    from copy import deepcopy
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_execution_binding,load_receipt_result
    from tests.support.source_units import unit_request
    from tests.support.publication_runtime import native_tool_receipt
    state=loop.context.analysis_state
    candidate=next(p for p in answer['source_snapshot']['hypotheses'] if p['claim_type']=='descriptive')
    hid=candidate['hypothesis_id'];owner=candidate['business_requirement_id']
    receipt=next(r for r in state.tool_receipts if r['tool_name']=='compare_periods')
    with use_agent_context(loop.context):
        dispatch=load_execution_binding(loop.context,receipt)
        _,_,original,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
    assert original['metrics']['amount']['exact_aggregates']==dict(period_a=3.,period_b=7.,diff=4.)
    assert dispatch['method']=='compare_periods' and dispatch['method_parameters']==registry.get(dispatch['method']).effective_arguments(receipt['arguments'])
    reference=deepcopy(next(ref for ref in state.accepted_answers if ref['answer_id']==answer['answer_id']))
    phases=[]
    def observe(label,current):
        state.save()
        from data_agent.agent.hypotheses import candidate_evidence_snapshot,candidate_execution_scope
        contexts=answer['source_snapshot'].get('hypothesis_execution_contexts',{})
        warm=candidate_evidence_snapshot(state,candidate,execution_contexts=contexts)
        cold=Context().run(lambda:candidate_evidence_snapshot(load_analysis_state(loop.session_id),candidate,execution_contexts=contexts))
        assert warm==cold
        assert (warm==candidate['evidence_snapshot']) is current
        assert candidate_execution_scope(state,candidate,contexts)['state']=='current'
        assert read_answer(loop.session_id,reference)==answer
        phases.append(dict(phase=label,warm=warm,cold=cold))
    with use_agent_context(loop.context):
        observe('original_actual_receipt',True)
        from tests.support.execution_authorization import FixedAuthorizationClient
        loop.auxiliary_llm_client=FixedAuthorizationClient(permitted=('describe_dataset',),source_refs=('sales',))
        unit_request(loop,'独立业务只核sales实际记录数，不改原假设关系。')
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'sales','record_count':True,'sum_columns':[]})
        assert rid and result['shape']['rows']==4
        assert state.active_business_requirement_id!=owner
        observe('different_business_actual_count',True)
        loop.auxiliary_llm_client=FixedAuthorizationClient(permitted=('continue_analysis','describe_dataset'),source_refs=('sales',))
        unit_request(loop,'继续原竞争假设业务，另测全表amount统计，旧关系按实际新增测量重核。')
        rid,result=native_tool_receipt(loop,'registry','continue_analysis',{'task_id':owner})
        assert rid and result['business_requirement_id']==owner
        rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'sales','record_count':False,'sum_columns':['amount']})
        assert rid and next(f['stats']['mean'] for f in result['field_statistics'] if f['name']=='amount')==2.5
        observe('same_business_new_actual_measurement',False)
    return dict(phases=phases,original_dispatch=dispatch,original_answer=reference,Provider=0)


@pytest.mark.parametrize('selection', ['omitted', 'empty'])
@pytest.mark.parametrize('case', ['permitted_unknown', 'proof_unresolved', 'refuted', 'audit_unavailable'])
def test_current_hypothesis_mode_formal_delivery_keeps_original_strength_and_exact_cold_answer(engine, tmp_path, case, selection):
    statement = 'sales的两期amount合计相等。' if case=='refuted' else '渠道构成导致sales的amount变化。'
    question = ('检验两期合计相等的命题，允许有据反驳。' if case=='refuted' else
                '证明渠道构成导致变化，未决时必须保留未完成。' if case=='proof_unresolved' else
                '检验渠道构成解释，允许未决但不得声称原因成立。')
    content = ('加载附件将其命名为sales；比较2026-09-01至2026-09-02与2026-09-03至2026-09-04的amount；'+question)
    args = dict(name='sales', date_col='day', metrics='amount', period_a='2026-09-01~2026-09-02', period_b='2026-09-03~2026-09-04')
    declaration = dict(kind='hypothesis', scope=dict(datasets=['sales'], metrics=['amount']))
    actions = [('start_analysis',dict(datasets=['sales'],obligations=[dict(declaration,source_ref='$original_message')])),('propose_hypotheses', dict(data='sales', candidates=[dict(statement=statement,
        claim_type='descriptive' if case=='refuted' else 'causal', target_metrics=['amount'])]))]
    class Author(_NativeOriginalModel):
        def chat(self, messages, system='', **kwargs):
            returned = super().chat(messages, system=system, **kwargs)
            if returned.tool_calls and returned.tool_calls[0].name == 'submit_answer':
                terminal = returned.tool_calls[0].arguments
                assert terminal['products'] == []
                if selection == 'omitted':
                    del terminal['products']
            return returned
    author = Author(content, 'sales', 'compare_periods', args, [declaration], actions, authorization_permissions='all')
    class Review(_HOriginalPublicReview):
        def chat(self, messages, system='', tools=None, **kwargs):
            from data_agent.agent.publication.live_review import INSTRUCTIONS
            if case=='audit_unavailable' and system==INSTRUCTIONS:
                raise OSError('Original single review unavailable')
            return super().chat(messages, system=system, tools=tools, **kwargs)
    review = Review(content, permitted_unknown=case!='proof_unresolved', proof_required=case=='proof_unresolved',
                    expected_result_available=False if case=='proof_unresolved' else None, authorization_permissions=('load_data','start_analysis','propose_hypotheses','compare_periods','tool_search'))
    loop, answer = _joint_http_answer(engine, tmp_path, author, ['sales'],
        [pd.DataFrame(dict(day=pd.date_range('2026-09-01', periods=4), amount=[1.,2.,3.,4.]))],
        'hypothesis_formal_'+case, auxiliary_client=review)
    root = next(row for row in answer['source_snapshot']['requirements'] if row.get('request_root'))
    outcome = next(row for row in answer['requirement_outcomes'] if row['requirement_id']==root['id'])
    relation = next(row for row in answer['render_trace'] if row['kind']=='hypothesis')
    measurement, = [claim for claim in answer['source_snapshot']['claims']
                    if claim.get('target', {}).get('tool') == 'compare_periods'
                    and claim['basis_refs'][0]['result_path'] == ['metrics']]
    assert measurement['value']['amount']['exact_aggregates'] == dict(period_a=3., period_b=7., diff=4.)
    assert measurement['id'] in relation['claim_refs']
    assert measurement['id'] in {row['ref'] for row in answer['render_trace']
                                 if row['kind'] == 'claim' and row['disposition'] == 'accepted'}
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
    cold = _h_original_cold_answer(loop, answer, [statement] if case in {'permitted_unknown','refuted'} else [])
    # Rejected or unavailable open text stays in its original snapshot, not
    # in the published body. Every mode must retain the exact cold AA.
    assert any(row['text']==statement for row in cold['source_snapshot']['hypotheses'])
    if case in {'proof_unresolved','audit_unavailable'}:
        assert statement not in cold['body']
    members=[row for row in cold['render_trace'] if row['kind']=='hypothesis' and row['ref']==relation['ref']]
    assert len(members)==1 and cold['answer_id']==answer['answer_id']
    assert members[0]==relation
