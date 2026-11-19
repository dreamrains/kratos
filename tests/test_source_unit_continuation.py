"""Original unit evidence across plan replacement, follow-ups, and multiple sources."""

import json

import pandas as pd
import pytest

from tests.support.publication_runtime import _NativeProductModel, draft, request
from tests.support.rendered_text import has_numeric_literal
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.support.source_units import _Ac25Continue, _Ac25MultiInitial, _ac25_unit_plan
from tests.test_trusted_publication_semantics import engine


def _ac25_register_same_deliveries(loop,route,marker):
    from data_agent.tools.registry import registry
    from data_agent.tools.analysis_flow import commit_analysis_plan
    state=loop.context.analysis_state
    deliveries=[{'id':d['id']} for q in state.answer_requirements if q.get('lifecycle_status')=='active' for d in q.get('necessary_deliveries',[])]
    raw=dict(contract_version='stage3c0b.v2',requirement_revision=state.requirement_revision,goal=marker,visualization_strategy=[],method_plan=[dict(step_id=marker,goal=marker,expected_output='Same original source-unit delivery',dataset_inputs=['sales'],dataset_contract_ids=[c['id'] for c in state.dataset_contracts if c.get('dataset')=='sales'],evidence_requirements=['original receipt'],required_deliveries=deliveries)])
    assert registry.get('record_analysis_plan') is None
    result=commit_analysis_plan(raw)['plan']
    assert result['id']
    return result


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('change',['same','unrelated','source_changed'])
def test_ac25_original_unit_delivery_survives_same_scope_plan_replacement(engine,tmp_path,route,change):
    from pathlib import Path
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish, commit
    from data_agent.session.history import save_session,load_canonical_history
    loop,cfg=engine;frame=pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']));
    from tests.support.slice3_publication import _joint_trust_original
    _joint_trust_original(loop,'sales',frame)
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    request(loop,'amount原币种来自currency，交付同币总额。',spec);rid=loop.context.turn_requirement_ids[0]
    first_plan=_ac25_register_same_deliveries(loop,route,'unit_original')
    _p1_original_call(loop,route,'describe_dataset',dict(name='sales'))
    snap=snapshot_for_turn(loop);body,error=publish(loop,draft(snap));assert error is None and 'CNY' in body
    assert commit(loop,dict(role='assistant'),body) is None
    originals={str(p):p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json') if p.parent.name in {'analyses','analysis_flow','tool_outputs'}}
    content='沿用原amount同币总额，保留原单位字段；仅重新安排正式步骤。';msgid='unit_reuse_'+change
    loop._reset_turn_tracking()
    loop.messages.append(dict(role='user',content=content,request_id=msgid));save_session(loop.messages,loop.session_id,extra_meta={'publication_schema':'answer_bindings.v2'},merge_protect=False);loop._last_jsonl_idx=len(loop.messages)
    state=loop.context.analysis_state
    history=load_canonical_history(loop.session_id)
    owner=next(r for r in state.answer_requirements if r['id']==rid)
    owner.setdefault('continuation_refs',[]).append(dict(source_message_ref=msgid,source_start=0,source_end=len(content),
        original_text=content,source_history_revision=history.revision,source_history_digest=history.sha256))
    state.requirement_revision+=1
    loop.context.turn_requirement_ids=[rid]
    if change in {'unrelated','source_changed'}:
        loop.prepare_for_bound_upload()
        result=loop.context.workspace.add('other',pd.DataFrame(dict(x=[999.]))) if change=='unrelated' else loop.context.workspace.add('sales',frame.assign(currency=['USD','USD']))
        assert not result.startswith('Error:'),result
        if change=='source_changed':assert loop.context.workspace._publication_data_identity('sales')!=state.answer_requirements[0]['source_data_identities']['sales']
    if change=='source_changed':
        next_plan=None
    else:next_plan=_ac25_register_same_deliveries(loop,route,'unit_replacement')
    after=snapshot_for_turn(loop);next_body,error=publish(loop,draft(after));assert error is None
    claims=[c for c in after.as_dict()['claims'] if c.get('target',{}).get('metric')=='amount' and c['target'].get('statistic')=='sum']
    evidence=dict(route=route,change=change,first_plan=first_plan,next_plan=next_plan,snapshot=after.as_dict(),answer=loop._accepted_answer,Provider=0)
    (tmp_path/'unit-plan-replacement.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(Path(p).read_bytes()==raw for p,raw in originals.items())
    if change=='source_changed':assert not claims and loop._accepted_answer['requirement_outcomes'][0]['status']!='answered'
    else:
        assert next_plan['id']!=first_plan['id']
        assert len(claims)==1 and claims[0]['value']==30 and claims[0]['unit']=='CNY' and loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'


def test_ac25_normal_reuse_continues_original_unit_without_recomputation(engine,tmp_path):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.llm.client import Response,ToolCall,StreamTextDelta,StreamComplete
    from data_agent.agent.publication.contracts import encode
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    from data_agent.tools.report import export_assistant_reply
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    content='加载附件将其命名为sales；amount原币种来自currency，交付同币总额。'
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    first_model=_NativeProductModel(content,'sales','describe_dataset',dict(name='sales'),[spec])
    loop,first=_joint_http_answer(engine,tmp_path,first_model,['sales'],[pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']))],'unit_plan_normal')
    _,cfg=engine;root=cfg.sessions_resolved/loop.session_id;originals={p:p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses','analysis_flow','tool_outputs'}}
    model=_Ac25Continue(['sales']);factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config['agent_manager']=factory()
    with app.test_client() as http:
        response=http.post('/api/chat',json=dict(session_id=loop.session_id,message=model.content))
        events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh=http.get('/api/sessions/'+loop.session_id).get_json()
    loop=app.config['agent_manager'].get(loop.session_id)
    with use_agent_context(loop.context):
        saved=load_session(loop.session_id);message=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer(loop.session_id,message['answer_ref']);export=export_assistant_reply(loop.session_id,answer['body'],'md',reply_id=message['reply_id'])
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+loop.session_id).get_json()
    (tmp_path/'unit-normal-replan.json').write_text(json.dumps(dict(first=first,events=events,answer=answer,export=export,cold=cold,calls=model.calls,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert model.calls==['continue_analysis'] and not any(k in {'error','suspended','confirmation_required'} for k,v in events)
    assert len([v for k,v in events if k=='turn_end'])==1 and next(v for k,v in events if k=='turn_end')['reply_content']==answer['body']
    assert answer['source_snapshot']['requirements'][0]['id']==first['source_snapshot']['requirements'][0]['id']
    assert all(p.read_bytes()==raw for p,raw in originals.items())
    assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (root/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
    assert answer['requirement_outcomes'][0]['status']=='answered' and '30.0 CNY' in answer['body']


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['missing','changed','rehashed','unregistered','wrong_step','rebind','new_goal'])
def test_ac25_old_plan_reuse_requires_original_registration_scope_and_goal(engine,tmp_path,route,fault):
    import hashlib
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;_joint_trust_original(loop,'sales',pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'],other_currency=['USD','USD'])))
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    request(loop,'amount源单位绑定currency，保留原目标。',spec);original_goal=loop.context.turn_requirement_ids[0]
    first=_ac25_register_same_deliveries(loop,route,'unit_original')
    _p1_original_call(loop,route,'describe_dataset',dict(name='sales'))
    _ac25_register_same_deliveries(loop,route,'unit_replacement')
    from data_agent.session.history import list_artifacts
    original=next(a for a in list_artifacts(loop.session_id) if a['type']=='analysis_plan'
        and json.loads((cfg.sessions_resolved.parent/a['path']).read_bytes()).get('id')==first['id'])
    original_path=original['path']
    old=cfg.sessions_resolved.parent/original_path;raw=old.read_bytes();(tmp_path/'plan-original.json').write_bytes(raw)
    manifest=cfg.sessions_resolved/loop.session_id/'artifacts.json';manifest_raw=manifest.read_bytes();(tmp_path/'manifest-original.json').write_bytes(manifest_raw)
    if fault in {'missing','changed','rehashed'}:
        old.rename(old.with_suffix('.preserved'))
        if fault!='missing':
            payload=json.loads(raw);payload['method_plan'][0]['required_deliveries'][0]['scope']['parameters']['source_unit_columns']['amount']='other_currency';old.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        if fault=='rehashed':
            items=json.loads(manifest_raw)
            for item in items:
                if item['path']==original_path:item['sha256']='sha256:'+hashlib.sha256(old.read_bytes()).hexdigest()
            manifest.write_text(json.dumps(items,ensure_ascii=False),encoding='utf-8')
    elif fault=='unregistered':manifest.write_text(json.dumps([item for item in json.loads(manifest_raw) if item['path']!=original_path],ensure_ascii=False),encoding='utf-8')
    elif fault=='wrong_step':loop.context.analysis_state.tool_receipts[-1]['step_id']='another_original_step'
    elif fault=='rebind':loop.context.analysis_state.answer_requirements[0]['necessary_deliveries'][0]['scope']['parameters']['source_unit_columns']['amount']='other_currency'
    elif fault=='new_goal':
        request(loop,'新增另一目标的amount同币合计，不能借旧交付ID完成。',spec)
        assert loop.context.turn_requirement_ids[0]!=original_goal
        _ac25_register_same_deliveries(loop,route,'unit_new_goal')
    snapshot=snapshot_for_turn(loop);body,error=publish(loop,draft(snapshot));answer=loop._accepted_answer
    (tmp_path/'unit-original-plan-guard.json').write_text(json.dumps(dict(route=route,fault=fault,original_goal=original_goal,snapshot=snapshot.as_dict(),answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None
    if fault=='new_goal':
        target=next(q for q in answer['source_snapshot']['requirements'] if q['id']==loop.context.turn_requirement_ids[0]);assert not target['claim_ids']
        assert next(q for q in answer['requirement_outcomes'] if q['requirement_id']==target['id'])['status']!='answered'
        assert any(c.get('target',{}).get('statistic')=='sum' and c['value']==30 and c['unit']=='CNY' for c in answer['source_snapshot']['claims'])
    else:
        assert not any(c.get('target',{}).get('metric')=='amount' and c['target'].get('statistic')=='sum' for c in snapshot.as_dict()['claims'])
        assert answer['requirement_outcomes'][0]['status']!='answered'


@pytest.mark.parametrize('route',['direct','registry'])
def test_ac25_append_keeps_original_unit_proof_without_granting_new_delivery(engine,tmp_path,route):
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    from data_agent.agent.publication.native import resolve_native_products
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;_joint_trust_original(loop,'sales',pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'])))
    request(loop,'在同一sales范围逐步交付amount统计，币种字段为currency。');state=loop.context.analysis_state;rid=loop.context.turn_requirement_ids[0]
    scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))
    _ac25_unit_plan(loop,route,['sales'],[dict(requirement_id=rid,kind='measurement',label='Original sum',scope=scope)],'unit_sum')
    old_id,_,_=_p1_original_call(loop,route,'describe_dataset',dict(name='sales'));before=resolve_native_products(session_id=loop.session_id,receipt_id=old_id)[0]
    old=state.answer_requirements[0]['necessary_deliveries'][0];old_copy=json.loads(json.dumps(old));deliveries=[{'id':old['id']},dict(requirement_id=rid,kind='measurement',label='Appended mean',scope=dict(scope,quantity='mean'))]
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json') if p.parent.name in {'analysis_flow','tool_outputs'}}
    _ac25_unit_plan(loop,route,['sales'],deliveries,'unit_append')
    snap=snapshot_for_turn(loop);body,error=publish(loop,draft(snap));answer=loop._accepted_answer
    after=resolve_native_products(session_id=loop.session_id,receipt_id=old_id)[0]
    (tmp_path/'unit-append-before-compute.json').write_text(json.dumps(dict(route=route,before=before,after=after,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and all(p.read_bytes()==raw for p,raw in originals.items()) and old_copy in state.answer_requirements[0]['necessary_deliveries']
    assert any(c.get('target',{}).get('statistic')=='sum' and c['value']==30 and c['unit']=='CNY' for c in after)
    accepted={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'}
    assert any(c['id'] in accepted and c.get('target',{}).get('statistic')=='sum' and c['value']==30 for c in answer['source_snapshot']['claims'])
    assert answer['requirement_outcomes'][0]['status']!='answered'


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same_field','different_field','second_mixed'])
def test_ac25_multisource_units_preserve_each_original_delivery(engine,tmp_path,route,case):
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;col='currency' if case=='same_field' else 'unit_b'
    _joint_trust_original(loop,'sales_a',pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'])))
    _joint_trust_original(loop,'sales_b',pd.DataFrame({'amount':[1.,3.],col:['USD','CNY' if case=='second_mixed' else 'USD']}))
    request(loop,'分别交付sales_a和sales_b的amount同币合计，各用原单位字段；不合并金额。');state=loop.context.analysis_state;rid=loop.context.turn_requirement_ids[0]
    deliveries=[dict(requirement_id=rid,kind='measurement',label='Separate '+name,scope=dict(datasets=[name],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':unit}))) for name,unit in [('sales_a','currency'),('sales_b',col)]]
    _ac25_unit_plan(loop,route,['sales_a','sales_b'],deliveries,'units_original')
    receipts=[_p1_original_call(loop,route,'describe_dataset',dict(name=name))[0] for name in ['sales_a','sales_b']]
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json') if p.parent.name in {'analysis_flow','tool_outputs'}}
    _ac25_unit_plan(loop,route,['sales_a','sales_b'],[{'id':d['id']} for d in state.answer_requirements[0]['necessary_deliveries']],'units_replan')
    snap=snapshot_for_turn(loop);body,error=publish(loop,draft(snap));answer=loop._accepted_answer
    (tmp_path/'unit-multisource.json').write_text(json.dumps(dict(route=route,case=case,receipts=receipts,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and all(p.read_bytes()==raw for p,raw in originals.items())
    accepted={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'}
    sums=[c for c in answer['source_snapshot']['claims'] if c['id'] in accepted and c.get('target',{}).get('statistic')=='sum']
    assert any(c['scope']['dataset']=='sales_a' and c['value']==30 and c['unit']=='CNY' and c['basis_refs'][0]['receipt_id']==receipts[0] for c in sums)
    if case=='second_mixed':assert not any(c['scope']['dataset']=='sales_b' for c in sums) and answer['requirement_outcomes'][0]['status']!='answered' and '混合源单位' in body
    else:assert any(c['scope']['dataset']=='sales_b' and c['value']==4 and c['unit']=='USD' and c['basis_refs'][0]['receipt_id']==receipts[1] for c in sums) and answer['requirement_outcomes'][0]['status']=='answered'


@pytest.mark.parametrize('case',['append','multisource'])
def test_ac25_normal_append_and_multisource_original_unit_continuity(engine,tmp_path,case):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    names=['sales'] if case=='append' else ['sales_a','sales_b']
    frames=[pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']))]+([] if case=='append' else [pd.DataFrame(dict(amount=[1.,3.],unit_b=['USD','CNY']))])
    specs=[dict(kind='measurement',scope=dict(datasets=[name],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency' if i==0 else 'unit_b'}))) for i,name in enumerate(names)]
    content='加载附件将其命名为sales；沿原范围交付amount统计，币种字段currency，先交付合计。' if case=='append' else '加载两附件将其命名为sales_a；将其命名为sales_b；分别交付amount同币合计，不合并金额；各单位字段currency和unit_b。'
    initial=_NativeProductModel(content,names[0],'describe_dataset',{'name':names[0]},specs) if case=='append' else _Ac25MultiInitial(content,specs)
    loop,first=_joint_http_answer(engine,tmp_path,initial,names,frames,'units_continuity_'+case);_,cfg=engine;root=cfg.sessions_resolved/loop.session_id
    originals={p:p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses','analysis_flow','tool_outputs'}}
    receipts=[r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset' and r.get('required_delivery_ids')]
    addition=dict(kind='measurement',scope=dict(specs[0]['scope'],quantity='mean')) if case=='append' else None;model=_Ac25Continue(names,addition,expected_result_available=case=='append');factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=factory()
    with app.test_client() as http:
        response=http.post('/api/chat',json=dict(session_id=loop.session_id,message=model.content));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+loop.session_id).get_json()
    loop=app.config['agent_manager'].get(loop.session_id)
    with use_agent_context(loop.context):
        saved=load_session(loop.session_id);message=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer(loop.session_id,message['answer_ref']);export=export_assistant_reply(loop.session_id,answer['body'],'md',reply_id=message['reply_id']);old_claims=[c for rid in receipts for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]]
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+loop.session_id).get_json()
    (tmp_path/'unit-continuity-normal.json').write_text(json.dumps(dict(case=case,first=first,answer=answer,old_claims=old_claims,pre_compute=model.pre_compute,calls=model.calls,events=events,refresh=refresh,cold=cold,export=export,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(p.read_bytes()==raw for p,raw in originals.items()) and loop.context.analysis_state.active_business_requirement_id==first['source_snapshot']['requirements'][0]['id']
    assert len([v for k,v in events if k=='turn_end'])==1 and next(v for k,v in events if k=='turn_end')['reply_content']==answer['body']
    assert not any(k in {'error','confirmation_required','suspended'} for k,v in events)
    assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (root/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
    assert any(c['scope']['dataset']==names[0] and c.get('target',{}).get('statistic')=='sum' and c['value']==30 and c['unit']=='CNY' for c in old_claims)
    if case=='append':
        visible=[dict(zip(model.pre_compute['claim_fields'],row)) for row in model.pre_compute['claims']]
        assert any(c['value']==30 and c['unit']=='CNY' for c in visible)
        assert [c for c in model.calls if c!='tool_search']==['continue_analysis','distribution_analysis'] and answer['requirement_outcomes'][0]['status']=='answered' and '15.0 CNY' in answer['body']
    else:assert model.calls==['continue_analysis'] and '30.0 CNY' in answer['body'] and '混合源单位' in answer['body'] and answer['requirement_outcomes'][0]['status']!='answered'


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
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;names,frames,args,specs=_ac25_window_inputs(case)
    for n,f in zip(names,frames):_joint_trust_original(loop,n,f)
    request(loop,'分别比较两个来源各自明确日期窗口，按各自原单位列核同币金额，不合并来源或借窗口外币种。');state=loop.context.analysis_state;rid=loop.context.turn_requirement_ids[0]
    _ac25_unit_plan(loop,route,names,[dict(s,requirement_id=rid,label='Own windows '+str(i)) for i,s in enumerate(specs)],'multi_windows_original')
    receipts=[_p1_original_call(loop,route,'compare_periods',a)[0] for a in args]
    snap=snapshot_for_turn(loop);_,error=publish(loop,draft(snap));assert error is None;first=json.loads(json.dumps(loop._accepted_answer))
    originals={p:p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json') if p.parent.name in {'analysis_flow','tool_outputs'}}
    _ac25_unit_plan(loop,route,names,[{'id':d['id']} for d in state.answer_requirements[0]['necessary_deliveries']],'multi_windows_replan')
    snap=snapshot_for_turn(loop);_,error=publish(loop,draft(snap));answer=loop._accepted_answer
    (tmp_path/'compare-multisource-original.json').write_text(json.dumps(dict(route=route,case=case,receipts=receipts,first=first,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and all(p.read_bytes()==raw for p,raw in originals.items())
    assert answer['source_snapshot']['requirements'][0]['id']==first['source_snapshot']['requirements'][0]['id']
    assert not state.active_business_requirement_id  # An isolated internal plan cannot register a user business.
    _ac25_assert_window_proofs(first,receipts,case=='second_mixed');_ac25_assert_window_proofs(answer,receipts,case=='second_mixed')


def test_ac25_normal_compare_multisource_window_proofs_survive_original_replan(engine,tmp_path):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from data_agent.tools.report import export_assistant_reply
    names,frames,args,specs=_ac25_window_inputs('second_mixed')
    content='加载两附件将其命名为sales_a；将其命名为sales_b；分别比较sales_a九月1/2日及sales_b十月1/2日amount，各单位来自currency和unit_b；交付原期值、金额差和相对变化，混币保留缺口，不合并来源。'
    class Compare(_Ac25MultiInitial):
        def __init__(self):
            super().__init__(content,specs,tool='compare_periods',args=args[1],preparatory_calls=[('compare_periods',args[0])])
    model=Compare();loop,first=_joint_http_answer(engine,tmp_path,model,names,frames,'ac25_multi_compare');_,cfg=engine;root=cfg.sessions_resolved/loop.session_id
    assert [c for c in model.calls if c not in {'tool_search','load_data'}]==['start_analysis','compare_periods','compare_periods']
    originals={p:p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses','analysis_flow','tool_outputs'}}
    receipts=[r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='compare_periods' and r.get('required_delivery_ids')]
    continued=_Ac25Continue(names,expected_result_available=False);factory=lambda:AgentManager(client_factory=lambda **kw:continued,auxiliary_client_factory=lambda:continued);app=create_app();app.config['agent_manager']=factory()
    with app.test_client() as http:
        response=http.post('/api/chat',json=dict(session_id=loop.session_id,message=continued.content));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+loop.session_id).get_json()
    loop=app.config['agent_manager'].get(loop.session_id)
    with use_agent_context(loop.context):
        message=next(m for m in reversed(load_session(loop.session_id)['messages']) if m.get('answer_ref'));answer=read_answer(loop.session_id,message['answer_ref']);export=export_assistant_reply(loop.session_id,answer['body'],'md',reply_id=message['reply_id'])
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+loop.session_id).get_json()
    (tmp_path/'compare-multisource-normal.json').write_text(json.dumps(dict(first=first,answer=answer,events=events,refresh=refresh,cold=cold,export=export,calls=continued.calls,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert continued.calls==['continue_analysis'] and all(p.read_bytes()==raw for p,raw in originals.items())
    assert loop.context.analysis_state.active_business_requirement_id==first['source_snapshot']['requirements'][0]['id']
    _ac25_assert_window_proofs(first,receipts,True);_ac25_assert_window_proofs(answer,receipts,True)
    ends=[v for k,v in events if k=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed' and ends[0]['reply_content']==answer['body']
    assert not any(k in {'error','confirmation_required','suspended'} for k,v in events)
    assert any(m.get('answer_ref')==message['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (root/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')
