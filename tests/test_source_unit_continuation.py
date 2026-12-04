
from data_agent.session.history import committed_answer_refs
from tests.support.plan_inputs import declared_unit_deliveries
from tests.support.source_units import unit_request
from tests.support.source_units import source_unit_disclosures
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
"""Original unit evidence across plan replacement, follow-ups, and multiple sources."""
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import json

import pandas as pd
import pytest

from tests.support.publication_runtime import published_refs, _NativeProductModel, draft, request
from tests.support.rendered_text import has_numeric_literal
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.support.source_units import _Ac25Continue, _Ac25MultiInitial, declare_unit_deliveries
from tests.test_trusted_publication_semantics import engine


def _compose_unit_case(loop, snapshot, original, *, gap=None):
    sections = _component_json.loads(draft(snapshot))['sections']
    content = [{'purpose': 'limitation', 'text': gap}] if gap else []
    sections[0]['parts'].extend(dict(part, kind='text') for part in content)
    loop.auxiliary_llm_client = _NativeProductModel(
        original, None, None, {}, [], review_original=original,
        expected_result_available=not gap, terminal_content=content)
    return component_candidate(loop, snapshot=snapshot, sections=sections)


def _assert_current_unit_business_prefix(loop, first, names, *, tool='describe_dataset'):
    state=loop.context.analysis_state
    owner=state.active_business_requirement_id
    assert owner and any(r['id']==owner for r in first['source_snapshot']['requirements']), first
    actual={r['arguments']['name'] for r in state.tool_receipts
            if r['tool_name']==tool and r.get('required_delivery_ids')}
    assert set(names)<=actual, (names,actual,first)


@pytest.mark.parametrize('change',['same','unrelated','source_changed'])
def test_ac25_current_unit_delivery_and_original_bytes_survive_normal_reuse(engine,tmp_path,change):
    from tests.support.review_observation import observed_turn
    from tests.support.slice3_publication import _joint_trust_original
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;frame=pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']))
    _joint_trust_original(loop,'sales',frame)
    loop.context.workspace.persist_dataset(loop.session_id,'sales')
    loop.context.workspace.save_meta(loop.session_id)
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',
        parameters=dict(source_unit_columns={'amount':'currency'})))
    original='amount原币种来自currency，交付同币总额。'
    model=_NativeProductModel(original,'sales','describe_dataset',{'name':'sales'},[spec])
    loop.client=loop.auxiliary_llm_client=model
    first=observed_turn(loop,original)
    assert '30.0 CNY' in first.content
    reference=committed_answer_refs(loop.session_id)[-1]
    old=read_answer(loop.session_id,reference)
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json')
        if p.parent.name in {'analyses','analysis_flow','tool_outputs'}}
    receipts=len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset'])
    if change=='unrelated':
        from tests.support.source_units import external_source_write
        external_source_write(loop,'other',pd.DataFrame({'x':[999.]}))
    elif change=='source_changed':
        path,=list((cfg.sessions_resolved/loop.session_id/'data').glob('sales.*'))
        changed=frame.assign(currency=['USD','USD'])
        if path.suffix=='.parquet':changed.to_parquet(path,index=False)
        else:changed.to_pickle(path)
    followup_text='沿用原amount合计，保留原单位字段；仅重新安排正式步骤。'
    followup=_NativeProductModel(followup_text,None,'continue_analysis',{
        'readback':{'answer_ref':reference['answer_id'],'product_refs':sorted(published_refs(old,'claim')),'source_ref':'$original_message'}},[],
        expected_result_available=False if change=='source_changed' else None,
        terminal_content=[{'purpose':'limitation','text':'当前来源原件已变化，旧口径不能当作本轮结果；需重新确认来源。'}]
            if change=='source_changed' else [])
    followup.authorization_answer_refs=[{'answer_ref':reference['answer_id'],'product_refs':sorted(published_refs(old,'claim'))}]
    loop.client=loop.auxiliary_llm_client=followup
    result=observed_turn(loop,followup_text)
    current=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
    assert result.content==current['body']
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset'])==receipts
    assert 'continue_analysis' in followup.calls
    assert all(p.read_bytes()==raw for p,raw in originals.items())
    assert read_answer(loop.session_id,reference)==old
    assert len(followup.audit_requests) == 1
    if change=='source_changed':
        refused, = [json.loads(row['content']) for row in loop.messages
                    if row.get('role') == 'tool' and 'stale_answer_baseline' in row['content']]
        assert refused['code'] == 'stale_answer_baseline' and refused['fault_scope'] == 'call'
        assert all(o['status']!='answered' for o in current['requirement_outcomes'])
        assert not any(t['kind']=='claim' and t.get('disposition')=='accepted' for t in current['render_trace'])
        assert '当前来源原件已变化' in current['body']
    else:
        assert all(o['status']=='answered' for o in current['requirement_outcomes'])
        from data_agent.session.history import load_session
        terminal=next(m for m in load_session(loop.session_id)['messages'] if m.get('answer_ref')==reference)
        assert any(row['kind'] == 'continuation' and row.get('reply_id') == terminal['reply_id']
                   and row.get('answer_ref') == reference for row in current['render_trace'])
        assert '30.0 CNY' in old['body']
        assert any(c['value']==30 and c['unit']=='CNY' for c in current['source_snapshot']['claims'])


def test_ac25_normal_reuse_continues_original_unit_without_recomputation(engine, tmp_path):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.llm.client import Response, ToolCall, StreamTextDelta, StreamComplete
    from data_agent.agent.publication.contracts import encode
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    content = '加载附件将其命名为sales；amount原币种来自currency，交付同币总额。'
    spec = dict(kind='measurement', scope=dict(datasets=['sales'], metrics=['amount'], quantity='sum', parameters=dict(source_unit_columns={'amount': 'currency'})))
    first_model = _NativeProductModel(content, 'sales', 'describe_dataset', dict(name='sales'), [spec])
    loop, first = _joint_http_answer(engine, tmp_path, first_model, ['sales'], [pd.DataFrame(dict(amount=[10.0, 20.0], currency=['CNY', 'CNY']))], 'unit_plan_normal')
    _assert_current_unit_business_prefix(loop, first, ['sales'])
    _, cfg = engine
    root = cfg.sessions_resolved / loop.session_id
    originals = {p: p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses', 'analysis_flow', 'tool_outputs'}}
    model = _Ac25Continue(['sales'])
    model.review_originals.add(content)
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        response = http.post('/api/chat', json=dict(session_id=loop.session_id, message=model.content))
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = http.get('/api/sessions/' + loop.session_id).get_json()
    loop = app.config['agent_manager'].get(loop.session_id)
    with use_agent_context(loop.context):
        saved = load_session(loop.session_id)
        message = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
        answer = read_answer(loop.session_id, message['answer_ref'])
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + loop.session_id).get_json()
    assert model.calls == ['continue_analysis'] and (not any((k in {'error', 'suspended', 'confirmation_required'} for k, v in events)))
    assert len([v for k, v in events if k == 'turn_end']) == 1 and next((v for k, v in events if k == 'turn_end'))['reply_content'] == answer['body']
    assert answer['source_snapshot']['requirements'][0]['id'] == first['source_snapshot']['requirements'][0]['id']
    assert all((p.read_bytes() == raw for p, raw in originals.items()))
    assert any((m.get('answer_ref') == message['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))
    assert answer['requirement_outcomes'][0]['status'] == 'answered'
    assert len(model.audit_requests) == 1 and answer['audit_status'] == 'reviewed'
    first_message = next((m for m in saved['messages'] if m.get('answer_ref', {}).get('answer_id') == first['answer_id']))
    assert '30.0 CNY' in first['body'] and read_answer(loop.session_id, first_message['answer_ref']) == first
    assert any(row['kind'] == 'continuation' and row.get('reply_id') == first_message['reply_id']
               and row.get('answer_ref') == first_message['answer_ref'] for row in answer['render_trace'])
    assert any((m.get('answer_ref') == first_message['answer_ref'] and m['content'] == first['body'] for m in cold['messages']))


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['missing','changed','rehashed','missing_ref','wrong_method','rebind','new_goal'])
def test_ac25_reuse_requires_actual_dispatch_scope_and_original_goal(engine,tmp_path,route,fault):
    import hashlib
    from copy import deepcopy
    from data_agent.agent.tool_execution import load_execution_binding
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine
    _joint_trust_original(loop,'sales',pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'],other_currency=['USD','USD'])))
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    unit_request(loop,'amount源单位绑定currency，保留原目标。',spec)
    original_goal=loop.context.turn_requirement_ids[0]
    rid,_,_=_p1_original_call(loop,route,'describe_dataset',dict(name='sales',sum_columns=['amount'],source_unit_columns={'amount':'currency'}))
    state=loop.context.analysis_state
    receipt=next(r for r in state.tool_receipts if r['id']==rid)
    dispatch=load_execution_binding(loop.context,receipt)
    assert dispatch['method_parameters']['source_unit_columns']=={'amount':'currency'}
    from data_agent.agent.publication.native import resolve_native_products
    before=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    assert any(c['value']==30 and c['unit']=='CNY' for c in before)
    old=cfg.sessions_resolved/loop.session_id/receipt['execution_binding_ref']['path']
    raw=old.read_bytes();(tmp_path/'dispatch-original.json').write_bytes(raw)
    if fault in {'missing','changed','rehashed'}:
        old.rename(old.with_suffix('.preserved'))
        if fault!='missing':
            payload=json.loads(raw)
            payload['method_parameters']['source_unit_columns']['amount']='other_currency'
            old.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        if fault=='rehashed':receipt['execution_binding_ref']['sha256']='sha256:'+hashlib.sha256(old.read_bytes()).hexdigest()
    elif fault=='missing_ref':receipt.pop('execution_binding_ref')
    elif fault=='wrong_method':receipt['tool_name']='distribution_analysis'
    elif fault=='rebind':
        # A changed receipt argument cannot borrow the original sealed dispatch.
        receipt['arguments']['source_unit_columns']['amount']='other_currency'
    elif fault=='new_goal':
        unit_request(loop,'新增另一目标的amount同币合计，不能借旧交付ID完成。',deepcopy(spec))
        assert loop.context.turn_requirement_ids[0]!=original_goal
    snapshot=component_snapshot(loop)
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    answer=loop._accepted_answer
    (tmp_path/'unit-original-dispatch-guard.json').write_text(json.dumps(dict(route=route,fault=fault,original_goal=original_goal,snapshot=snapshot.as_dict(),answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None
    if fault=='new_goal':
        target=next(q for q in answer['source_snapshot']['requirements'] if q['id']==loop.context.turn_requirement_ids[0])
        assert not target['claim_ids']
        assert next(q for q in answer['requirement_outcomes'] if q['requirement_id']==target['id'])['status']!='answered'
        assert old.read_bytes()==raw
        assert any(c['value']==30 and c['unit']=='CNY' for c in before)
    else:
        assert not any(c.get('target',{}).get('metric')=='amount' and c['target'].get('statistic')=='sum' for c in snapshot.as_dict()['claims'])
        assert answer['requirement_outcomes'][0]['status']!='answered'


@pytest.mark.parametrize('route',['direct','registry'])
def test_ac25_append_keeps_original_unit_proof_without_granting_new_delivery(engine,tmp_path,route):
    from data_agent.agent.publication.native import resolve_native_products
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;_joint_trust_original(loop,'sales',pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'])))
    original = '在同一sales范围逐步交付amount统计，币种字段为currency。'
    unit_request(loop,original);state=loop.context.analysis_state;rid=loop.context.turn_requirement_ids[0]
    scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))
    declare_unit_deliveries(loop,[dict(requirement_id=rid,kind='measurement',label='Original sum',scope=scope)])
    old_id,_,_=_p1_original_call(loop,route,'describe_dataset',dict(name='sales',sum_columns=['amount'],source_unit_columns={'amount':'currency'}));before=resolve_native_products(session_id=loop.session_id,receipt_id=old_id)[0]
    old=declared_unit_deliveries(loop,state.answer_requirements[0]['id'])[0];old_copy=json.loads(json.dumps(old));deliveries=[{'id':old['id']},dict(requirement_id=rid,kind='measurement',label='Appended bounded mean',scope=dict(scope,quantity='mean',parameters=dict(source_unit_columns={'amount':'currency'},start_date='2026-09-01',end_date='2026-09-02')))]
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json') if p.parent.name in {'analysis_flow','tool_outputs'}}
    declare_unit_deliveries(loop,deliveries)
    snap=component_snapshot(loop)
    body,error=_compose_unit_case(loop,snap,original,gap='同口径均值尚未计算，保留已有合计。')
    answer=loop._accepted_answer
    after=resolve_native_products(session_id=loop.session_id,receipt_id=old_id)[0]
    (tmp_path/'unit-append-before-compute.json').write_text(json.dumps(dict(route=route,before=before,after=after,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and all(p.read_bytes()==raw for p,raw in originals.items()) and old_copy in declared_unit_deliveries(loop,state.answer_requirements[0]['id'])
    assert any(c.get('target',{}).get('statistic')=='sum' and c['value']==30 and c['unit']=='CNY' for c in after)
    accepted={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'}
    assert any(c['id'] in accepted and c.get('target',{}).get('statistic')=='sum' and c['value']==30 for c in answer['source_snapshot']['claims'])
    assert not any(c['target'].get('statistic') == 'mean' and c['id'] in accepted for c in answer['source_snapshot']['claims'])
    assert not any(r['tool_name'] == 'distribution_analysis' for r in state.tool_receipts)
    assert '同口径均值尚未计算' in body and answer['audit_status'] == 'reviewed'
    assert answer['requirement_outcomes'][0]['status']!='answered'


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same_field','different_field','second_mixed'])
def test_ac25_multisource_units_preserve_each_original_delivery(engine,tmp_path,route,case):
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;col='currency' if case=='same_field' else 'unit_b'
    _joint_trust_original(loop,'sales_a',pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'])))
    _joint_trust_original(loop,'sales_b',pd.DataFrame({'amount':[1.,3.],col:['USD','CNY' if case=='second_mixed' else 'USD']}))
    original = '分别交付sales_a和sales_b的amount同币合计，各用原单位字段；不合并金额。'
    unit_request(loop,original);state=loop.context.analysis_state;rid=loop.context.turn_requirement_ids[0]
    deliveries=[dict(requirement_id=rid,kind='measurement',label='Separate '+name,scope=dict(datasets=[name],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':unit}))) for name,unit in [('sales_a','currency'),('sales_b',col)]]
    declare_unit_deliveries(loop,deliveries)
    receipts=[_p1_original_call(loop,route,'describe_dataset',dict(name=name,sum_columns=['amount'],source_unit_columns={'amount':'currency' if name=='sales_a' else col}))[0] for name in ['sales_a','sales_b']]
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json') if p.parent.name in {'analysis_flow','tool_outputs'}}
    declare_unit_deliveries(loop,[{'id':d['id']} for d in declared_unit_deliveries(loop,state.answer_requirements[0]['id'])])
    snap=component_snapshot(loop)
    gap = 'sales_b 有 CNY 和 USD 两种混合源单位，未换汇，不交付合计。' if case=='second_mixed' else None
    body,error=_compose_unit_case(loop,snap,original,gap=gap)
    answer=loop._accepted_answer
    (tmp_path/'unit-multisource.json').write_text(json.dumps(dict(route=route,case=case,receipts=receipts,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and all(p.read_bytes()==raw for p,raw in originals.items())
    accepted={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'}
    sums=[c for c in answer['source_snapshot']['claims'] if c['id'] in accepted and c.get('target',{}).get('statistic')=='sum']
    assert any(c['scope']['dataset']=='sales_a' and c['value']==30 and c['unit']=='CNY' and c['basis_refs'][0]['receipt_id']==receipts[0] for c in sums)
    if case=='second_mixed':
        assert {'kind':'source_unit','code':'unit_mixed','dataset':'sales_b','metric':'amount','units':['CNY','USD']} in source_unit_disclosures(loop)
        assert not any(c['scope']['dataset']=='sales_b' and c['target'].get('statistic')=='sum' for c in snap.as_dict()['claims'])
        assert not any(c['scope']['dataset']=='sales_b' for c in sums) and answer['requirement_outcomes'][0]['status']!='answered' and gap in body
    else:assert any(c['scope']['dataset']=='sales_b' and c['value']==4 and c['unit']=='USD' and c['basis_refs'][0]['receipt_id']==receipts[1] for c in sums) and answer['requirement_outcomes'][0]['status']=='answered'


@pytest.mark.parametrize('case', ['append', 'multisource'])
def test_ac25_normal_append_and_multisource_original_unit_continuity(engine, tmp_path, case):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.session.history import load_session
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    names = ['sales'] if case == 'append' else ['sales_a', 'sales_b']
    frames = [pd.DataFrame(dict(amount=[10.0, 20.0], currency=['CNY', 'CNY']))] + ([] if case == 'append' else [pd.DataFrame(dict(amount=[1.0, 3.0], unit_b=['USD', 'CNY']))])
    specs = [dict(kind='measurement', scope=dict(datasets=[name], metrics=['amount'], quantity='sum', parameters=dict(source_unit_columns={'amount': 'currency' if i == 0 else 'unit_b'}))) for i, name in enumerate(names)]
    content = '加载附件将其命名为sales；沿原范围交付amount统计，币种字段currency，先交付合计。' if case == 'append' else '加载两附件将其命名为sales_a；将其命名为sales_b；分别交付amount同币合计，不合并金额；各单位字段currency和unit_b。'
    initial = _NativeProductModel(content, names[0], 'describe_dataset', {'name': names[0]}, specs) if case == 'append' else _Ac25MultiInitial(content, specs)
    loop, first = _joint_http_answer(engine, tmp_path, initial, names, frames, 'units_continuity_' + case)
    _, cfg = engine
    root = cfg.sessions_resolved / loop.session_id
    _assert_current_unit_business_prefix(loop, first, names)
    originals = {p: p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses', 'analysis_flow', 'tool_outputs'}}
    receipts = [r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'describe_dataset' and r.get('required_delivery_ids')]
    addition = dict(kind='measurement', scope=dict(specs[0]['scope'], quantity='mean')) if case == 'append' else None
    model = _Ac25Continue(names, addition, expected_result_available=case == 'append')
    model.review_originals.add(content)
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        response = http.post('/api/chat', json=dict(session_id=loop.session_id, message=model.content))
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = http.get('/api/sessions/' + loop.session_id).get_json()
    loop = app.config['agent_manager'].get(loop.session_id)
    with use_agent_context(loop.context):
        saved = load_session(loop.session_id)
        message = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
        answer = read_answer(loop.session_id, message['answer_ref'])
        old_claims = [c for rid in receipts for c in resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]]
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + loop.session_id).get_json()
    assert all((p.read_bytes() == raw for p, raw in originals.items())) and loop.context.analysis_state.active_business_requirement_id == first['source_snapshot']['requirements'][0]['id']
    assert len([v for k, v in events if k == 'turn_end']) == 1 and next((v for k, v in events if k == 'turn_end'))['reply_content'] == answer['body']
    assert not any((k in {'error', 'confirmation_required', 'suspended'} for k, v in events))
    assert any((m.get('answer_ref') == message['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))
    assert any((c['scope']['dataset'] == names[0] and c.get('target', {}).get('statistic') == 'sum' and (c['value'] == 30) and (c['unit'] == 'CNY') for c in old_claims))
    first_message = next((m for m in saved['messages'] if m.get('answer_ref', {}).get('answer_id') == first['answer_id']))
    first_raw = (root / first_message['answer_ref']['path']).read_bytes()
    import hashlib
    assert 'sha256:' + hashlib.sha256(first_raw).hexdigest() == first_message['answer_ref']['sha256']
    assert json.loads(first_raw) == first and read_answer(loop.session_id, first_message['answer_ref']) == first
    assert '30.0 CNY' in first['body']
    view = model.pre_compute
    slot, = [slot for slot, aid in view['answer_slots'].items() if aid == first['answer_id']]
    detail = view['answer_details'][slot]
    assert detail == {'path': first_message['answer_ref']['path'], 'expected_sha256': hashlib.sha256(first_raw).hexdigest(), 'source_view': {'view': 'accepted_answer', 'source_answer': slot, 'scopes': ['turn', 'session']}}
    carried, = [a for a in view['reusable_answers'] if a['answer_id'] == first['answer_id']]
    assert carried['content_sha256'] == first['content_sha256']
    assert carried['original_requests'] == [initial.content]
    business, = [b for b in view['business_tasks']['tasks'] if b['id'] == loop.context.analysis_state.active_business_requirement_id]
    assert business['original_text'] == initial.content and business['source_data_identities'] == view['business_tasks']['sources']
    if case == 'append':
        assert [c for c in model.calls if c != 'tool_search'] == ['continue_analysis', 'distribution_analysis'] and answer['requirement_outcomes'][0]['status'] == 'answered' and ('15.0 CNY' in answer['body'])
        means = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'distribution_analysis']
        assert len(means) == 1 and means[0]['arguments']['source_unit_columns'] == {'amount': 'currency'}
        with use_agent_context(loop.context):
            mean_claims = resolve_native_products(session_id=loop.session_id, receipt_id=means[0]['id'])[0]
        assert any((c['value'] == 15 and c['unit'] == 'CNY' and (c['target'].get('statistic') == 'mean') for c in mean_claims))
    else:
        assert model.calls == ['continue_analysis'] and '混合源单位' in answer['body'] and (answer['requirement_outcomes'][0]['status'] != 'answered')
        assert any(row['kind'] == 'continuation' and row.get('reply_id') == first_message['reply_id']
               and row.get('answer_ref') == first_message['answer_ref'] for row in answer['render_trace'])
        assert all((not (c['scope']['dataset'] == 'sales_b' and c.get('target', {}).get('statistic') == 'sum' and (c['value'] is not None)) for c in old_claims))


def _ac25_window_inputs(case):
    names=['sales_a','sales_b'];column='currency' if case=='same_field' else 'unit_b'
    frames=[pd.DataFrame(dict(day=['2026-09-01','2026-09-02','2026-10-01'],amount=[10.,20.,900.],currency=['CNY','CNY','USD'])),pd.DataFrame({'day':['2026-10-01','2026-10-02','2026-09-01'],'amount':[2.,6.,800.],column:['USD','CNY' if case=='second_mixed' else 'USD','CNY']} )]
    args=[dict(name=n,date_col='day',metrics='amount',period_a=a+'~'+a,period_b=b+'~'+b) for n,a,b in [('sales_a','2026-09-01','2026-09-02'),('sales_b','2026-10-01','2026-10-02')]]
    specs=[dict(kind='measurement',scope=dict(datasets=[n],metrics=['amount'],quantity=q,parameters=dict(source_unit_columns={'amount':unit},comparison_date_col='day',period_a=a['period_a'],period_b=a['period_b']))) for n,unit,a in zip(names,['currency',column],args) for q in ['sum','difference','relative_change']]
    return names,frames,args,specs


def _ac25_assert_window_proofs(answer,receipts,mixed=False):
    accepted={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in accepted and c.get('target',{}).get('source_unit_proof')]
    for name,values,unit,rid in [('sales_a',[10.,20.,10.],'CNY',receipts[0]),('sales_b',[2.,6.,4.],'USD',receipts[1])]:
        local=[c for c in claims if c['scope']['dataset']==name]
        if mixed and name=='sales_b':assert not local;continue
        tables=[c for c in local if c['basis_refs'][0]['result_path']==['metrics']]
        if tables:
            assert len(tables)==1
            row=tables[0]['value']['amount']
            assert [row['exact_aggregates'][key] for key in ('period_a','period_b','diff')]==values
            assert row['change_pct']==(100. if name=='sales_a' else 200.)
            assert unit in answer['body'] and all(has_numeric_literal(answer['body'],v) for v in values)
        else:
            for path,value in zip(['period_a','period_b','diff'],values):
                matches=[c for c in local if c['basis_refs'][0]['result_path']==['metrics','amount','exact_aggregates',path]]
                assert len(matches)==1 and matches[0]['value']==value and matches[0]['unit']==unit
        for c in local:
            proof=c['target']['source_unit_proof'];assert proof['verified'] and proof['valid_rows']==2 and proof['units']==[unit] and proof['receipt_id']==rid
            assert c['basis_refs'][0]['receipt_id']==rid
            expected_start='2026-09-01' if name=='sales_a' else '2026-10-01';expected_end='2026-09-02' if name=='sales_a' else '2026-10-02'
            assert proof['scope']['datasets']==[name] and proof['scope']['parameters']['period_a']==expected_start+'~'+expected_start and proof['scope']['parameters']['period_b']==expected_end+'~'+expected_end
            assert proof['source_identity']==c['basis_refs'][0]['data_identities'][name]
        assert tables or any(c['unit']=='percent' and c['value']==(100. if name=='sales_a' else 200.) for c in local)
    if mixed:assert '混合源单位' in answer['body'] and answer['requirement_outcomes'][0]['status']!='answered'
    else:assert '混合源单位' not in answer['body']


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same_field','different_field','second_mixed'])
def test_ac25_compare_multisource_windows_replan_keeps_exact_original_proofs(engine,tmp_path,route,case):
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;names,frames,args,specs=_ac25_window_inputs(case)
    for n,f in zip(names,frames):_joint_trust_original(loop,n,f)
    original = '分别比较两个来源各自明确日期窗口，按各自原单位列核同币金额，不合并来源或借窗口外币种。'
    unit_request(loop,original);state=loop.context.analysis_state;rid=loop.context.turn_requirement_ids[0]
    declare_unit_deliveries(loop,[dict(s,requirement_id=rid,label='Own windows '+str(i)) for i,s in enumerate(specs)])
    receipts=[_p1_original_call(loop,route,'compare_periods',dict(a,source_unit_columns=spec['scope']['parameters']['source_unit_columns']))[0] for a,spec in zip(args,[next(spec for spec in specs if spec['scope']['datasets']==[a['name']]) for a in args])]
    gap = 'sales_b 的两个日期窗口有 CNY 和 USD 两种混合源单位，未换汇，不比较其金额。' if case=='second_mixed' else None
    if gap:
        assert {'kind':'source_unit','code':'unit_mixed','dataset':'sales_b','metric':'amount','units':['CNY','USD']} in source_unit_disclosures(loop)
    snap=component_snapshot(loop);_,error=_compose_unit_case(loop,snap,original,gap=gap);assert error is None;first=json.loads(json.dumps(loop._accepted_answer))
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json') if p.parent.name in {'analysis_flow','tool_outputs'}}
    declare_unit_deliveries(loop,[{'id':d['id']} for d in declared_unit_deliveries(loop,state.answer_requirements[0]['id'])])
    snap=component_snapshot(loop);_,error=_compose_unit_case(loop,snap,original,gap=gap);answer=loop._accepted_answer
    (tmp_path/'compare-multisource-original.json').write_text(json.dumps(dict(route=route,case=case,receipts=receipts,first=first,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and all(p.read_bytes()==raw for p,raw in originals.items())
    assert answer['source_snapshot']['requirements'][0]['id']==first['source_snapshot']['requirements'][0]['id']
    assert state.active_business_requirement_id==rid
    _ac25_assert_window_proofs(first,receipts,case=='second_mixed');_ac25_assert_window_proofs(answer,receipts,case=='second_mixed')


def test_ac25_normal_compare_multisource_window_proofs_survive_original_replan(engine, tmp_path):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    names, frames, args, specs = _ac25_window_inputs('second_mixed')
    content = '加载两附件将其命名为sales_a；将其命名为sales_b；分别比较sales_a九月1/2日及sales_b十月1/2日amount，各单位来自currency和unit_b；交付原期值、金额差和相对变化，混币保留缺口，不合并来源。'

    class Compare(_Ac25MultiInitial):

        def __init__(self):
            super().__init__(content, specs, tool='compare_periods', args=args[1], preparatory_calls=[('compare_periods', args[0])])
    model = Compare()
    loop, first = _joint_http_answer(engine, tmp_path, model, names, frames, 'ac25_multi_compare')
    _, cfg = engine
    root = cfg.sessions_resolved / loop.session_id
    _assert_current_unit_business_prefix(loop, first, names, tool='compare_periods')
    assert [c for c in model.calls if c not in {'tool_search', 'load_data'}] == ['start_analysis', 'compare_periods', 'compare_periods']
    originals = {p: p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses', 'analysis_flow', 'tool_outputs'}}
    receipts = [r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'compare_periods' and r.get('required_delivery_ids')]
    continued = _Ac25Continue(names, expected_result_available=False)
    factory = lambda: AgentManager(client_factory=lambda **kw: continued, auxiliary_client_factory=lambda: continued)
    app = create_app()
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        response = http.post('/api/chat', json=dict(session_id=loop.session_id, message=continued.content))
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = http.get('/api/sessions/' + loop.session_id).get_json()
    loop = app.config['agent_manager'].get(loop.session_id)
    with use_agent_context(loop.context):
        message = next((m for m in reversed(load_session(loop.session_id)['messages']) if m.get('answer_ref')))
        answer = read_answer(loop.session_id, message['answer_ref'])
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + loop.session_id).get_json()
    assert continued.calls == ['continue_analysis'] and all((p.read_bytes() == raw for p, raw in originals.items()))
    assert loop.context.analysis_state.active_business_requirement_id == first['source_snapshot']['requirements'][0]['id']
    _ac25_assert_window_proofs(first, receipts, True)
    first_message = next((m for m in cold['messages'] if m.get('answer_ref', {}).get('answer_id') == first['answer_id']))
    assert first_message['content'] == first['body']
    assert any(row['kind'] == 'continuation' and row.get('reply_id') == first_message['reply_id']
               and row.get('answer_ref') == first_message['answer_ref'] for row in answer['render_trace'])
    from data_agent.agent.publication.native import resolve_native_products
    with use_agent_context(loop.context):
        assert read_answer(loop.session_id, first_message['answer_ref']) == first
        current_claims = {c['id']: c for rid in receipts for c in resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]}
    for claim in first['source_snapshot']['claims']:
        if claim.get('target', {}).get('source_unit_proof'):
            assert current_claims[claim['id']] == claim
    assert '混合源单位' in answer['body'] and all((o['status'] != 'answered' for o in answer['requirement_outcomes']))
    ends = [v for k, v in events if k == 'turn_end']
    assert len(ends) == 1 and ends[0]['status'] == 'completed' and (ends[0]['reply_content'] == answer['body'])
    assert not any((k in {'error', 'confirmation_required', 'suspended'} for k, v in events))
    assert any((m.get('answer_ref') == message['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))
