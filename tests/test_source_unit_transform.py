from tests.support.publication_inputs import load_original_text,persist_original_data,read_original_frame
from tests.support.publication_runtime import native_tool_receipt
from tests.support.source_units import external_source_write
from tests.support.source_units import unit_request
from tests.support.source_units import source_unit_disclosures
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
"""Unit scope across derived data, rankings, transforms, and persisted lineage."""
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import json

import pandas as pd
import pytest

from tests.support.publication_runtime import _NativeProductModel, draft, request
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.support.source_units import (
    _Ac25MultiInitial,
    _ac25_remaining_transform_input,
    declare_unit_deliveries,
)
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['child_bound','ancestor_bound','composite','lookalike'])
def test_ac25_real_derived_lineage_and_composite_unit_scope_do_not_borrow_parent_authority(engine,tmp_path,route,case):
    from data_agent.tools.registry import registry
    loop,cfg=engine;raw=tmp_path/'source.csv';raw.write_text('amount,currency\n10,CNY\n20,CNY\n',encoding='utf-8');loaded=load_original_text(loop,str(raw),name='sales');assert 'Error:' not in loaded
    parent=loop.context.workspace._publication_data_identity('sales');assert parent['source_origins']
    args=dict(name='sales',sort_by='amount',n=2,save_as='ranked');unit_request(loop,'按sales.amount排序取前2行保存ranked，保原列、原值及真实父源。',dict(kind='operation',scope=dict(datasets=['sales'],operation=dict(action='top_n',arguments=args))));producer,result,_=_p1_original_call(loop,route,'top_n',args);assert producer and result.get('dataset')=='ranked',result
    child=loop.context.workspace._publication_data_identity('ranked');assert parent['version_id'] in child['ancestor_version_ids'] and child['source_origins']==parent['source_origins']
    name='ranked'
    if case=='lookalike':
        persist_original_data(loop,'lookalike',read_original_frame(loop,'ranked').copy());name='lookalike';copy=loop.context.workspace._publication_data_identity(name);assert parent['version_id'] not in copy['ancestor_version_ids'] and copy['fingerprint']==child['fingerprint']
    datasets=['ranked'] if case=='child_bound' else ['sales','ranked'] if case=='composite' else ['sales']
    spec=dict(kind='measurement',scope=dict(datasets=datasets,metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    unit_request(loop,'仅对正式交付明确绑定的当前对象核原currency；父对象或复合范围不借派生回执授予新单位。',spec);rid,_,_=_p1_original_call(loop,route,'describe_dataset',dict(name=name,record_count=True,sum_columns=['amount'],source_unit_columns={'amount':'currency'}));snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer
    (tmp_path/'source-unit-real-lineage.json').write_text(json.dumps(dict(route=route,case=case,parent=parent,child=child,receipt=rid,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None
    visible={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'};monetary=[c for c in answer['source_snapshot']['claims'] if c['id'] in visible and c.get('target',{}).get('statistic')=='sum']
    if case=='child_bound':
        assert len(monetary)==1 and monetary[0]['value']==30 and monetary[0]['unit']=='CNY' and monetary[0]['target']['source_unit_proof']['source_identity']==child
        assert answer['requirement_outcomes'][0]['status']=='answered'
    else:assert not monetary and answer['requirement_outcomes'][0]['status']!='answered'


def test_ac25_normal_real_derived_child_explicit_unit_scope_after_cold_restore(engine,tmp_path):
    from tests.support.slice3_publication import _joint_http_answer
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    args=dict(name='sales',sort_by='amount',n=2,save_as='ranked');spec=dict(kind='operation',scope=dict(datasets=['sales'],operation=dict(action='top_n',arguments=args)));content='加载附件将其命名为sales；仅按amount排序保存全部2条到ranked，保留原数据和派生关系。';initial=_NativeProductModel(content,'sales','top_n',args,[spec]);loop,first=_joint_http_answer(engine,tmp_path,initial,['sales'],[pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']))],'ac25_derived_child_normal');_,cfg=engine;root=cfg.sessions_resolved/loop.session_id;originals={p:p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses','analysis_flow','tool_outputs'}}
    class Child(_NativeProductModel):
        def __init__(self):super().__init__('仅计算当前ranked的amount合计，源单位明确为currency，不能用父对象的计划代替。','','describe_dataset',dict(name='ranked'),[dict(kind='measurement',scope=dict(datasets=['ranked'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))]);self.public_results=[]
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            self.public_results=[m.get('content','') for m in messages if m.get('role')=='tool'];result=super().chat(messages,system=system,**kw)
            return result
    model=Child();factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=factory()
    with app.test_client() as http:
        response=http.post('/api/chat',json=dict(session_id=loop.session_id,message=model.content));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+loop.session_id).get_json()
    saved=load_session(loop.session_id);last=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer(loop.session_id,last['answer_ref'])
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    with use_agent_context(app.config['agent_manager'].get(loop.session_id).context):export=export_assistant_reply(loop.session_id,answer['body'],'md',reply_id=last['reply_id'])
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+loop.session_id).get_json()
    (tmp_path/'derived-child-normal.json').write_text(json.dumps(dict(first=first,answer=answer,events=events,refresh=refresh,cold=cold,export=export,calls=model.calls,public_results=model.public_results,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(p.read_bytes()==raw for p,raw in originals.items())
    assert answer['requirement_outcomes'][-1]['status']=='answered' and '30.0 CNY' in answer['body'], (model.calls, answer['issues'], [(q['text'],q.get('gap')) for q in answer['source_snapshot']['requirements']])
    ends=[v for k,v in events if k=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed' and ends[0]['reply_content']==answer['body']
    assert any(m.get('answer_ref')==last['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (root/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',[False,True])
def test_ac25_single_parent_derived_snapshot_is_atomic_before_success_receipt(engine,tmp_path,monkeypatch,route,fault):
    import data_agent.session.workspace as storage
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine;frame=pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']))
    _joint_trust_original(loop,'sales',frame)
    args=dict(name='sales',sort_by='amount',n=2,save_as='ranked')
    unit_request(loop,'按sales.amount排序取前2行生成ranked，必须原子保存准确子快照后才成功。',
        dict(kind='operation',scope=dict(datasets=['sales'],operation=dict(action='top_n',arguments=args))))
    root=cfg.sessions_resolved/loop.session_id;read=storage._read_persisted_snapshot;observed=[];before={}
    def verify(sid,name):
        if name=='ranked':
            observed.append(name)
            if fault:return None
        return read(sid,name)
    monkeypatch.setattr(storage,'_read_persisted_snapshot',verify)
    def before_producer():
        before.update({p:p.read_bytes() for p in root.rglob('*') if p.is_file()
            and (p.name=='workspace_meta.json' or p.parent.name=='data' or p.name.startswith('trust_'))})
    error=None;result=None;receipt=''
    try:receipt,result=native_tool_receipt(loop,route,'top_n',args,before_execute=before_producer)
    except ValueError as exc:error=str(exc)
    assert observed and before,'The actual derived writer must reach durable verification after real admission'
    (tmp_path/'single-parent-durable.json').write_text(json.dumps(dict(route=route,fault=fault,result=result,
        error=error,receipt=receipt,observed=observed,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    if fault:
        assert error or result.get('error') or result.get('error_type')
        assert not receipt and not loop.context.workspace._publication_data_identity('ranked')
        assert all(p.read_bytes()==raw for p,raw in before.items())
        assert not list((root/'data').glob('ranked.*'))
    else:
        assert receipt and not error and result['dataset']=='ranked'
        saved=read(loop.session_id,'ranked');assert saved is not None
        assert saved[0]['data_identity']==loop.context.workspace._publication_data_identity('ranked')
        assert saved[1].equals(read_original_frame(loop,'ranked')) and list(saved[1]['amount'])==[20.,10.]


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['current','missing_receipt','changed_parent','missing_child_snapshot','contract_failure'])
def test_ac25_topn_current_contract_requires_owned_originals_and_never_inherits_method_roles(engine,tmp_path,monkeypatch,route,case):
    from tests.support.slice3_publication import _joint_trust_original
    from data_agent.agent.publication.source_archives import hydrate_refs
    from data_agent.tools import data_io
    loop,cfg=engine;frame=pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']));_joint_trust_original(loop,'sales',frame);loop.context.workspace.persist_dataset(loop.session_id,'sales');loop.context.workspace.save_meta(loop.session_id)
    args=dict(name='sales',sort_by='amount',n=2,save_as='ranked');spec=dict(kind='operation',scope=dict(datasets=['sales'],operation=dict(action='top_n',arguments=args)));unit_request(loop,'将当前sales排序生成ranked，当前子合同须独立检查，不能继承父对象字段角色或方法就绪。',spec)
    original=data_io._record_trust_workflow;fired=[]
    def fail(**kw):
        result=original(**kw)
        if kw.get('dataset')=='ranked':fired.append(True);raise OSError('child contract committed then device unavailable')
        return result
    with monkeypatch.context() as m:
        if case=='contract_failure':m.setattr(data_io,'_record_trust_workflow',fail)
        rid,raw,summary=_p1_original_call(loop,route,'top_n',args)
    state=loop.context.analysis_state;refs=[r for r in state.dataset_contracts if r.get('dataset')=='ranked'];assert rid and raw.get('dataset')=='ranked'
    if case=='contract_failure':
        assert fired and not refs and loop.context.workspace._publication_data_identity('ranked')
        assert not any('trust_ranked_' in p.name for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json'))
        return
    assert len(refs)==1 and refs[0]['source_binding']['producer_receipt_id']==rid
    child=loop.context.workspace._publication_data_identity('ranked');root=cfg.sessions_resolved/loop.session_id
    if case=='missing_receipt':
        receipt=next(r for r in state.tool_receipts if r['id']==rid);source=root/receipt['detail_ref']['path'];assert source.resolve().is_relative_to(root.resolve());source.rename(source.with_suffix('.preserved-original'))
    elif case=='changed_parent':external_source_write(loop,'sales',frame.assign(amount=[99.,99.]))
    elif case=='missing_child_snapshot':
        source=next(p for p in (root/'data').glob('ranked.*') if p.suffix in {'.pkl','.parquet'});source.rename(source.with_suffix(source.suffix+'.preserved-original'))
    current=hydrate_refs(refs,trust_records=True)[0];before=__import__('copy').deepcopy(state.to_dict())
    if case=='current':
        assert current['trust_resolution']['status']=='current' and current['row_count']==2 and current['grain']=='unknown'
        assert all(not values for values in current['field_roles'].values()) and current['source_binding']['data_identity']==child
        assert current['id']!=next(r for r in state.dataset_contracts if r.get('dataset')=='sales')['id']
    else:
        assert current['trust_resolution']['status']=='unassessed' and not loop.context.workspace._register_dataset_contract(rid) and state.to_dict()==before
    (tmp_path/'topn-contract-originals.json').write_text(json.dumps(dict(route=route,case=case,receipt_id=rid,child_identity=child,contract=current,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['select_drops_unit','merge_parent_scope','merge_composite_scope'])
def test_ac25_real_arbitrary_transform_and_multi_parent_scope_keep_unit_gap(engine,tmp_path,route,case):
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.source_archives import verified_dataset_contract_producer
    loop,cfg=engine
    for name,frame in [('left',pd.DataFrame(dict(key=[1,2],amount=[10.,20.],currency=['CNY','CNY']))),('right',pd.DataFrame(dict(key=[1,2],amount_other=[2.,4.],currency_other=['USD','USD'])))]:
        path=tmp_path/(name+'.csv');frame.to_csv(path,index=False);assert 'Error:' not in load_original_text(loop,str(path),name)
    parents={n:loop.context.workspace._publication_data_identity(n) for n in ['left','right']}
    args=dict(name='left',operation='select',columns=['key','amount'],save_as='changed') if case=='select_drops_unit' else dict(name='left',operation='merge',other_name='right',merge_on='key',save_as='changed')
    unit_request(loop,'按原参数从left与全部实际父源生成changed，保原值及血缘，不授复合金额单位。',dict(kind='operation',scope=dict(datasets=['left'] if case=='select_drops_unit' else ['left','right'],operation=dict(action='transform_data',arguments=args))));producer,result,_=_p1_original_call(loop,route,'transform_data',args);assert producer and result.get('dataset')=='changed',result
    child=loop.context.workspace._publication_data_identity('changed');assert parents['left']['version_id'] in child['ancestor_version_ids']
    if case!='select_drops_unit':assert parents['right']['version_id'] in child['ancestor_version_ids'] and len(child['source_origins'])==2
    assert loop.context.workspace._publication_persisted_identity_matches('changed',child)
    assert len([c for c in loop.context.analysis_state.dataset_contracts if c.get('dataset')=='changed'])==1, 'The real current child contract does not grant parent or composite monetary units'
    datasets=['changed'] if case=='select_drops_unit' else ['left'] if case=='merge_parent_scope' else ['left','right']
    scope=dict(datasets=datasets,metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}));unit_request(loop,'当前变换的金额不能借父范围或多父复合范围的单位完成；缺原单位字段保留缺口。',dict(kind='measurement',scope=scope));rid,raw,_=_p1_original_call(loop,route,'describe_dataset',dict(name='changed'));snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer
    assert error is None and answer['requirement_outcomes'][0]['status']!='answered'
    selected={c for q in answer['source_snapshot']['requirements'] for c in q['claim_ids']};assert not any(c['id'] in selected and c['target'].get('statistic')=='sum' and c.get('unit') in {'CNY','USD'} for c in answer['source_snapshot']['claims'])
    assert not verified_dataset_contract_producer(loop.context,'changed',rid)
    (tmp_path/'arbitrary-multi-parent-unit.json').write_text(json.dumps(dict(route=route,case=case,parents=parents,child=child,transform=result,answer=answer,boundary='durable actual transform;not granted118 child contract or parent/composite monetary authority',Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


def test_ac25_normal_multi_parent_merge_keeps_operation_rows_and_composite_unit_gap(engine,tmp_path):
    args=dict(name='sales_a',operation='merge',other_name='sales_b',merge_on='key',save_as='combined');content='加载两份附件，将其命名为sales_a和将其命名为sales_b；按key合并保存combined，同时保留各自原行数；多父复合金额没有单位运算证明，不能借父单位完成。'
    specs=[dict(kind='operation',scope=dict(datasets=['sales_a','sales_b'],operation=dict(action='transform_data',arguments=args))),dict(kind='measurement',scope=dict(datasets=['sales_a','sales_b'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))),*[dict(kind='measurement',scope=dict(datasets=[n],quantity='rows')) for n in ['sales_a','sales_b']]]
    model=_Ac25MultiInitial(content,specs,tool='transform_data',args=args,preparatory_calls=[('describe_dataset',dict(name=n)) for n in ['sales_a','sales_b']])
    frames=[pd.DataFrame(dict(key=[1,2],amount=[10.,20.],currency=['CNY','CNY'])),pd.DataFrame(dict(key=[1,2],amount_other=[2.,4.],currency_other=['USD','USD']))];loop,answer=_joint_http_answer(engine,tmp_path,model,['sales_a','sales_b'],frames,'ac25_multi_parent_normal')
    from data_agent.agent.context import use_agent_context
    with use_agent_context(loop.context):
        child=loop.context.workspace._publication_data_identity('combined');durable=loop.context.workspace._publication_persisted_identity_matches('combined',child)
    assert child and len(child['source_origins'])==2 and durable
    contracts=[c for c in loop.context.analysis_state.dataset_contracts if c.get('dataset')=='combined'];assert len(contracts)==1 and contracts[0]['source_binding']['producer_receipt_id'] in {r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='transform_data'}
    req=answer['source_snapshot']['requirements'][0];selected={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'};visible=[c for c in answer['source_snapshot']['claims'] if c['id'] in selected]
    assert answer['requirement_outcomes'][0]['status']=='partial' and any(x['kind']=='effect' and x['disposition']=='accepted' and x['ref'] in req['product_effect_ids'] for x in answer['render_trace'])
    assert {c['scope']['dataset'] for c in visible if c.get('target',{}).get('statistic')=='rows' and c['value']==2}=={'sales_a','sales_b'}
    assert not any(c.get('target',{}).get('statistic')=='sum' and c.get('unit') in {'CNY','USD'} for c in visible)
    (tmp_path/'ac25-multi-parent-normal.json').write_text(json.dumps(dict(answer=answer,child=child,calls=model.calls,Provider=0,boundary='original operation and independent rows delivered;composite units and arbitrary child contract not granted'),ensure_ascii=False,indent=2),encoding='utf-8')


def test_ac25_normal_select_preserved_amount_and_currency_current_child_after_cold_restore(engine,tmp_path):
    from tests.support.slice3_publication import _joint_http_answer
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    args=dict(name='sales',operation='select',columns=['amount','currency'],save_as='ranked');spec=dict(kind='operation',scope=dict(datasets=['sales'],operation=dict(action='transform_data',arguments=args)));content='加载附件将其命名为sales；仅选取amount与currency两列保存全部2条到ranked，保留原数据和派生关系。';initial=_NativeProductModel(content,'sales','transform_data',args,[spec]);loop,first=_joint_http_answer(engine,tmp_path,initial,['sales'],[pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']))],'ac25_select_contract_gap');_,cfg=engine;root=cfg.sessions_resolved/loop.session_id;originals={p:p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses','analysis_flow','tool_outputs'}}
    class Child(_NativeProductModel):
        def __init__(self):super().__init__('仅计算当前ranked的amount合计，源单位明确为currency，不能用父对象的计划代替。','','describe_dataset',dict(name='ranked'),[dict(kind='measurement',scope=dict(datasets=['ranked'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))]);self.public_results=[]
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            self.public_results=[m.get('content','') for m in messages if m.get('role')=='tool'];result=super().chat(messages,system=system,**kw)
            return result
    model=Child();factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=factory()
    with app.test_client() as http:
        response=http.post('/api/chat',json=dict(session_id=loop.session_id,message=model.content));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+loop.session_id).get_json()
    saved=load_session(loop.session_id);last=next(m for m in reversed(saved['messages']) if m.get('answer_ref'));answer=read_answer(loop.session_id,last['answer_ref'])
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    with use_agent_context(app.config['agent_manager'].get(loop.session_id).context):export=export_assistant_reply(loop.session_id,answer['body'],'md',reply_id=last['reply_id'])
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+loop.session_id).get_json()
    (tmp_path/'derived-child-normal.json').write_text(json.dumps(dict(first=first,answer=answer,events=events,refresh=refresh,cold=cold,export=export,calls=model.calls,public_results=model.public_results,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(p.read_bytes()==raw for p,raw in originals.items())
    assert answer['requirement_outcomes'][-1]['status']=='answered' and '30.0 CNY' in answer['body']
    ends=[v for k,v in events if k=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed' and ends[0]['reply_content']==answer['body']
    assert any(m.get('answer_ref')==last['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (root/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['current','missing_receipt','changed_parent','missing_child_snapshot','contract_failure'])
def test_ac25_select_current_contract_requires_owned_originals_and_independent_quality(engine,tmp_path,monkeypatch,route,case):
    from tests.support.slice3_publication import _joint_trust_original
    from data_agent.agent.publication.source_archives import hydrate_refs
    from data_agent.tools import data_io
    loop,cfg=engine;frame=pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY']));_joint_trust_original(loop,'sales',frame);loop.context.workspace.persist_dataset(loop.session_id,'sales');loop.context.workspace.save_meta(loop.session_id)
    args=dict(name='sales',operation='select',columns=['amount','currency'],save_as='ranked');spec=dict(kind='operation',scope=dict(datasets=['sales'],operation=dict(action='transform_data',arguments=args)));unit_request(loop,'将当前sales排序生成ranked，当前子合同须独立检查，不能继承父对象字段角色或方法就绪。',spec)
    original=data_io._record_trust_workflow;fired=[]
    def fail(**kw):
        result=original(**kw)
        if kw.get('dataset')=='ranked':fired.append(True);raise OSError('child contract committed then device unavailable')
        return result
    with monkeypatch.context() as m:
        if case=='contract_failure':m.setattr(data_io,'_record_trust_workflow',fail)
        rid,raw,summary=_p1_original_call(loop,route,'transform_data',args)
    state=loop.context.analysis_state;refs=[r for r in state.dataset_contracts if r.get('dataset')=='ranked'];assert rid and raw.get('dataset')=='ranked'
    if case=='contract_failure':
        assert fired and not refs and loop.context.workspace._publication_data_identity('ranked')
        assert not any('trust_ranked_' in p.name for p in (cfg.sessions_resolved/loop.session_id).rglob('*.json'))
        return
    assert len(refs)==1 and refs[0]['source_binding']['producer_receipt_id']==rid
    child=loop.context.workspace._publication_data_identity('ranked');root=cfg.sessions_resolved/loop.session_id
    if case=='missing_receipt':
        receipt=next(r for r in state.tool_receipts if r['id']==rid);source=root/receipt['detail_ref']['path'];assert source.resolve().is_relative_to(root.resolve());source.rename(source.with_suffix('.preserved-original'))
    elif case=='changed_parent':external_source_write(loop,'sales',frame.assign(amount=[99.,99.]))
    elif case=='missing_child_snapshot':
        source=next(p for p in (root/'data').glob('ranked.*') if p.suffix in {'.pkl','.parquet'});source.rename(source.with_suffix(source.suffix+'.preserved-original'))
    current=hydrate_refs(refs,trust_records=True)[0];before=__import__('copy').deepcopy(state.to_dict())
    if case=='current':
        assert current['trust_resolution']['status']=='current' and current['row_count']==2 and current['grain']=='unknown'
        assert all(not values for values in current['field_roles'].values()) and current['source_binding']['data_identity']==child
        assert current['id']!=next(r for r in state.dataset_contracts if r.get('dataset')=='sales')['id']
    else:
        assert current['trust_resolution']['status']=='unassessed' and not loop.context.workspace._register_dataset_contract(rid) and state.to_dict()==before
    (tmp_path/'select-contract-originals.json').write_text(json.dumps(dict(route=route,case=case,receipt_id=rid,child_identity=child,contract=current,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['filter','sort','rename','group','resample','pivot_wide','pivot_long','merge'])
def test_ac25_remaining_actual_transform_current_child_contract_and_own_unit_scope(engine,tmp_path,route,case):
    from data_agent.agent.publication.source_archives import hydrate_refs, verified_dataset_contract_producer
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,cfg=engine;names,frames,args,metric,unit=_ac25_remaining_transform_input(case)
    for name,frame in zip(names,frames):
        path=tmp_path/(name+'.csv');frame.to_csv(path,index=False);assert 'Error:' not in load_original_text(loop,str(path),name)
    unit_request(loop,'执行具名变换，当前子对象的结构与质量需独立核定；父单位和复合范围不能自动承接。',dict(kind='operation',scope=dict(datasets=names,operation=dict(action='transform_data',arguments=args))));rid,raw,_=_p1_original_call(loop,route,'transform_data',args);state=loop.context.analysis_state;child=loop.context.workspace._publication_data_identity('current_child');effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid);assert effect and effect['object']['identity']==child and set(effect['before']['source_data_identities'])==set(names)
    assert loop.context.workspace._publication_persisted_identity_matches('current_child',child)
    refs=[c for c in state.dataset_contracts if c.get('dataset')=='current_child'];verified=verified_dataset_contract_producer(loop.context,'current_child',rid)
    (tmp_path/'remaining-transform-contract.json').write_text(json.dumps(dict(case=case,route=route,operation=args,original=raw,effect=effect,child=child,contracts=refs,verified=verified,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert verified and len(refs)==1,'Actual current child is durable and owned, but its producer cannot register an independent current contract'
    contract=hydrate_refs(refs,trust_records=True)[0];assert contract['row_count']==raw['rows'] and contract['grain']=='unknown' and all(not values for values in contract['field_roles'].values())
    specs=[dict(kind='measurement',scope=dict(datasets=['current_child'],metrics=[metric],quantity='sum',parameters=dict(source_unit_columns={metric:unit}))),dict(kind='measurement',scope=dict(datasets=['current_child'],quantity='rows'))];unit_request(loop,'仅计算明确当前子对象的原金额与行数，不合并单位、不继承父方法；单位缺列或混合仅相关金额保留缺口。',specs);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']])
    _p1_original_call(loop,route,'describe_dataset',dict(name='current_child',record_count=True,sum_columns=[]))
    from tests.support.publication_runtime import native_tool_receipt
    receipt,measurement=native_tool_receipt(loop,route,'describe_dataset',dict(name='current_child',sum_columns=[metric],source_unit_columns={metric:unit}))
    if not receipt:assert measurement['error_type']=='source_unit_column_type'
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;assert error is None
    selected={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'};claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in selected];assert any(c['value']==raw['rows'] and c['target'].get('statistic')=='rows' for c in claims)
    monetary=[c for c in claims if c.get('target',{}).get('metric')==metric and c['target'].get('statistic')=='sum']
    if case=='filter':assert len(monetary)==1 and monetary[0]['value']==70 and monetary[0]['unit']=='USD'
    else:assert not monetary and answer['requirement_outcomes'][-1]['status']!='answered'
    (tmp_path/'remaining-transform-unit.json').write_text(json.dumps(dict(case=case,route=route,contract=contract,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('case',['sort','merge','merge_mixed'])
def test_ac25_normal_other_transform_cold_current_child_units_remain_independent(engine,tmp_path,case):
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.report import export_assistant_reply
    names=['sales'] if case=='sort' else ['sales_a','sales_b'];frames=[pd.DataFrame(dict(key=[1,2],amount=[10.,20.],currency=['CNY','CNY']))]+([] if case=='sort' else [pd.DataFrame(dict(key=[1,2],cost=[2.,4.],cost_currency=['USD','CNY' if case=='merge_mixed' else 'USD']))]);args=dict(name=names[0],operation='sort',sort_by=['amount'],ascending=False,save_as='current_child') if case=='sort' else dict(name='sales_a',operation='merge',other_name='sales_b',merge_on='key',save_as='current_child');spec=dict(kind='operation',scope=dict(datasets=names,operation=dict(action='transform_data',arguments=args)));content=('加载附件将其命名为sales；' if case=='sort' else '加载两附件，将其命名为sales_a和将其命名为sales_b；')+'按明确参数生成current_child，先保留实际变换原件和来源。'
    if case=='sort':initial=_NativeProductModel(content,'sales','transform_data',args,[spec])
    else:
        # This prefix creates the actual child for the independent cold unit
        # question below. It requests no parent descriptive measurements.
        content='加载两份附件，将其命名为sales_a和将其命名为sales_b；按key合并保存current_child；先保留实际变换原件和来源。'
        initial=_Ac25MultiInitial(content,[spec],tool='transform_data',args=args,preparatory_calls=[])
    loop,first=_joint_http_answer(engine,tmp_path,initial,names,frames,'other_child_'+case);_,cfg=engine;root=cfg.sessions_resolved/loop.session_id;originals={p:p.read_bytes() for p in root.rglob('*.json') if p.parent.name in {'analyses','analysis_flow','tool_outputs'}};pairs=[('amount','currency')]+([] if case=='sort' else [('cost','cost_currency')])
    class Child(_NativeProductModel):
        def __init__(self):super().__init__('仅核当前current_child的amount，单位字段currency；'+('同时独立核cost，单位字段cost_currency，不合并两种金额。' if case!='sort' else '不借父范围或父合同替代。'),'','describe_dataset',dict(name='current_child'),[dict(kind='measurement',scope=dict(datasets=['current_child'],metrics=[metric],quantity='sum',parameters=dict(source_unit_columns={metric:unit}))) for metric,unit in pairs],preparatory_calls=[('start_analysis',{'datasets':['current_child']})],expected_result_available=case!='merge_mixed');self.public_results=[]
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            self.public_results=[m.get('content','') for m in messages if m.get('role')=='tool'];response=super().chat(messages,system=system,**kw)
            return response
    model=Child();factory=lambda:AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config['agent_manager']=factory()
    with app.test_client() as http:
        response=http.post('/api/chat',json=dict(session_id=loop.session_id,message=model.content));events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')];refresh=http.get('/api/sessions/'+loop.session_id).get_json()
    last=next(m for m in reversed(load_session(loop.session_id)['messages']) if m.get('answer_ref'));answer=read_answer(loop.session_id,last['answer_ref'])
    with use_agent_context(app.config['agent_manager'].get(loop.session_id).context):export=export_assistant_reply(loop.session_id,answer['body'],'md',reply_id=last['reply_id'])
    app.config['agent_manager']=factory()
    with app.test_client() as http:cold=http.get('/api/sessions/'+loop.session_id).get_json()
    (tmp_path/'other-transform-cold-normal.json').write_text(json.dumps(dict(case=case,first=first,answer=answer,events=events,refresh=refresh,cold=cold,export=export,calls=model.calls,public_results=model.public_results,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert all(p.read_bytes()==raw for p,raw in originals.items())
    assert '30.0 CNY' in answer['body']
    assert answer['requirement_outcomes'][-1]['status']==('partial' if case=='merge_mixed' else 'answered')
    if case=='merge_mixed':assert '混合源单位' in answer['body'] and '6.0 USD' not in answer['body']
    if case=='merge':assert '6.0 USD' in answer['body'] and '36.0' not in answer['body']
    ends=[v for k,v in events if k=='turn_end'];assert len(ends)==1 and ends[0]['status']=='completed' and ends[0]['reply_content']==answer['body']
    assert any(m.get('answer_ref')==last['answer_ref'] and m['content']==answer['body'] for m in cold['messages'])
    assert export['status']=='exported' and answer['body'] in (root/'reports'/export['artifact_path'].split('/')[-1]).read_text(encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
def test_ac25_actual_auto_named_transform_child_contract_uses_original_effect_target(engine,tmp_path,route):
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,cfg=engine;path=tmp_path/'auto.csv';pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'])).to_csv(path,index=False);load_original_text(loop,str(path),'sales');args=dict(name='sales',operation='sort',sort_by=['amount'],ascending=False);unit_request(loop,'排序并保留工具实际自动命名的新表，其后独立核当前子对象，不凭模型自报名字。',dict(kind='operation',scope=dict(datasets=['sales'],operation=dict(action='transform_data',arguments=args))));rid,raw,_=_p1_original_call(loop,route,'transform_data',args);effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid);target=raw['dataset'];identity=loop.context.workspace._publication_data_identity(target);assert effect['object']['name']==target and effect['object']['identity']==identity and loop.context.workspace._publication_persisted_identity_matches(target,identity)
    refs=[c for c in loop.context.analysis_state.dataset_contracts if c.get('dataset')==target];(tmp_path/'auto-child-contract.json').write_text(json.dumps(dict(route=route,target=target,receipt_id=rid,effect=effect,contracts=refs,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8');assert len(refs)==1 and refs[0]['source_binding']['producer_receipt_id']==rid


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('fault',['second_parent_changed','second_parent_snapshot_missing','original_permission_changed','child_changed'])
def test_ac25_multi_parent_current_contract_rechecks_all_originals(engine,tmp_path,route,fault):
    from copy import deepcopy
    from data_agent.agent.publication.source_archives import hydrate_refs, verified_dataset_contract_producer
    loop,cfg=engine;names,frames,args,_,_=_ac25_remaining_transform_input('merge')
    for name,frame in zip(names,frames):
        path=tmp_path/(name+'.csv');frame.to_csv(path,index=False);load_original_text(loop,str(path),name)
    unit_request(loop,'真实双父原件核定当前子合同；任一父版本、原权限或子快照不能核时只保原记录。',dict(kind='operation',scope=dict(datasets=names,operation=dict(action='transform_data',arguments=args))));rid,_,_=_p1_original_call(loop,route,'transform_data',args);state=loop.context.analysis_state;refs=[c for c in state.dataset_contracts if c.get('dataset')=='current_child'];assert len(refs)==1;root=cfg.sessions_resolved/loop.session_id
    if fault=='second_parent_changed':external_source_write(loop,'costs',frames[1].assign(cost=[99.,99.,99.]))
    elif fault=='second_parent_snapshot_missing':
        p=next(p for p in (root/'data').glob('costs.*') if p.suffix in {'.pkl','.parquet'});p.rename(p.with_suffix(p.suffix+'.preserved-original'))
    elif fault=='original_permission_changed':next(r for r in state.tool_receipts if r['id']==rid)['operation_binding']['permission_scope']='another_permission'
    else:
        from tests.support.source_units import external_source_write
        from data_agent.session.workspace import _read_persisted_snapshot
        external_source_write(loop,'current_child',_read_persisted_snapshot(loop.session_id,'current_child')[1].assign(amount=999.))
    before=deepcopy(state.to_dict());files={p:p.read_bytes() for p in root.rglob('*') if p.is_file()};view=hydrate_refs(refs,trust_records=True)[0]
    assert view['trust_resolution']['status']=='unassessed' and not verified_dataset_contract_producer(loop.context,'current_child',rid) and not loop.context.workspace._register_dataset_contract(rid)
    assert state.to_dict()==before and all(p.read_bytes()==raw for p,raw in files.items())
    (tmp_path/'multi-parent-original-boundary.json').write_text(json.dumps(dict(route=route,fault=fault,contract=view,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['group','formula','parent','composite'])
def test_ac25_actual_merged_comparison_cannot_borrow_simple_or_parent_unit_proof(engine,tmp_path,route,case):
    loop,cfg=engine
    frames=[pd.DataFrame(dict(key=[1,2],day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY'],segment=['A','A'],orders=[1.,1.])),pd.DataFrame(dict(key=[1,2],cost=[2.,4.],cost_currency=['USD','USD']))]
    for name,frame in zip(['sales','costs'],frames):
        path=tmp_path/(name+'.csv');frame.to_csv(path,index=False);load_original_text(loop,str(path),name)
    args=dict(name='sales',operation='merge',other_name='costs',merge_on='key',save_as='current_child');unit_request(loop,'按明确key生成真实双父当前子表；独立当前合同不证明复合单位代数。',dict(kind='operation',scope=dict(datasets=['sales','costs'],operation=dict(action='transform_data',arguments=args))));_p1_original_call(loop,route,'transform_data',args)
    metric='cost_per_order' if case=='formula' else 'amount';formulas={metric:dict(operator='ratio_of_sums',numerator='cost',denominator='orders')} if case=='formula' else {};dimensions=['segment'] if case=='group' else [];names=['sales'] if case=='parent' else ['sales','costs'] if case=='composite' else ['current_child'];a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';params=dict(source_unit_columns={metric:'cost_currency' if case=='formula' else 'currency'},comparison_date_col='day',comparison_dimensions=dimensions,comparison_formulas=formulas,period_a=a,period_b=b)
    specs=[dict(kind='measurement',scope=dict(datasets=names,metrics=[metric],quantity='sum',parameters=params)),dict(kind='measurement',scope=dict(datasets=['current_child'],quantity='rows'))];unit_request(loop,'核指定双窗口的当前子表；分组、公式与父/复合范围不借简单单位合同，独立当前行数仍保留。',specs);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']])
    _p1_original_call(loop,route,'describe_dataset',dict(name='current_child',record_count=True,sum_columns=[]));rid,raw,_=_p1_original_call(loop,route,'compare_periods',dict(name='current_child',date_col='day',metrics=metric,dimensions=','.join(dimensions),metric_formulas=formulas,period_a=a,period_b=b,source_unit_columns={metric:'currency'}));assert not raw.get('error'),raw
    item=raw['comparisons'][0][metric] if case=='group' else raw['metrics'][metric];exact=item['exact_aggregates'];assert set(exact.values())==({2.,4.} if case=='formula' else {10.,20.}),exact
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;assert error is None
    assert (answer['requirement_outcomes'][-1]['status']=='answered')==(case=='group')
    target=next(q for q in answer['source_snapshot']['requirements'] if q['id']==goal);selected=[c for c in answer['source_snapshot']['claims'] if c['id'] in target['claim_ids']];assert any(c['target'].get('statistic')=='rows' and c['value']==2 for c in selected)
    monetary=[c for c in selected if c.get('unit') in {'CNY','USD'} and c.get('target',{}).get('metric')==metric]
    (tmp_path/'122-group-proof-detail.json').write_text(json.dumps(dict(receipt_id=rid,workspace_identity=loop.context.workspace._publication_data_identity('current_child'),monetary=monetary,answer=answer),ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='group':
        assert {c['value'] for c in monetary}=={10.,20.} and all(c['unit']=='CNY' for c in monetary)
        assert all(c['scope']['dataset']=='current_child' and c['target']['source_unit_proof']['source_identity']==loop.context.workspace._publication_data_identity('current_child') and all(b['receipt_id']==rid and b['tool_name']=='compare_periods' for b in c['basis_refs']) for c in monetary)
    else:assert not monetary
    (tmp_path/'merged-comparison-unit-boundary.json').write_text(json.dumps(dict(route=route,case=case,receipt_id=rid,result=raw,answer=answer,boundary='122 current-child grouped sum one original currency' if case=='group' else 'Actual arithmetic retained;formula/parent/composite unit authority remains unassessed,not conversion or algebra',Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
