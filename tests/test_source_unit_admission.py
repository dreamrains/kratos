from tests.support.publication_inputs import persist_original_data
from tests.support.source_units import unit_request
from tests.support.source_units import source_unit_disclosures
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
"""Source unit admission, original declarations, and publication authority."""
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import json

import pandas as pd
import pytest

from tests.support.publication_runtime import _NativeProductModel, draft, request
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('route',['direct','registry','executor'])
@pytest.mark.parametrize('case',['same','mixed','missing'])
def test_ac25_current_raw_unit_column_never_grants_verified_currency(engine,tmp_path,route,case):
    loop,_=engine;units={'same':['CNY','CNY'],'mixed':['CNY','USD'],'missing':['CNY',None]}[case]
    frame=pd.DataFrame(dict(amount=[10.,20.],currency=units))
    content='保留sales原记录的amount合计和currency原值，不能把声明币种当作已核源单位。'
    if route=='executor':
        from tests.support.slice3_publication import _joint_trust_original
        from tests.test_native_business_contracts import run
        from data_agent.agent.publication.accepted_answers import read_answer
        _joint_trust_original(loop,'sales',frame)
        run(loop,content,[('describe_dataset',dict(name='sales',record_count=True,sum_columns=['amount']))], authorization_permissions='all')
        answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        host=answer['source_snapshot'];body=answer['body'];error=None
    else:
        persist_original_data(loop,'sales',frame)
        unit_request(loop,content,dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum')))
        _p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True,sum_columns=['amount']))
        snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));host=snap.as_dict();answer=loop._accepted_answer
    claims=[c for c in host['claims'] if c.get('target',{}).get('metric')=='amount' and c['target'].get('statistic')=='sum']
    assert error is None and len(claims)==1 and claims[0]['value']==30 and claims[0]['unit'] is None
    assert all(c['unit'] not in {'CNY','USD'} for c in claims)
    assert '单位未知' in body
    (tmp_path/'ac25-unit-observation.json').write_text(json.dumps(dict(route=route,case=case,source=frame.to_dict('records'),answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


def test_ac25_normal_mixed_currency_formal_total_requires_original_unit_binding(engine,tmp_path):
    content='加载附件将其命名为sales；amount的原币种在currency列，交付同一币种的可比较总额，混合币种不能相加成已完成的金额。'
    frame=pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','USD']))
    specs=[dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]
    model=_NativeProductModel(content,'sales','describe_dataset',dict(name='sales'),specs,expected_result_available=False, authorization_permissions='all')
    loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'ac25_source_currency')
    assert '混合源单位' in answer['body'] and any(c['value']==2 and c['unit']=='条' for c in answer['source_snapshot']['claims'])
    published={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert not any(c['id'] in published and c.get('target',{}).get('metric')=='amount' and c['value']==30 for c in answer['source_snapshot']['claims'])
    assert answer['requirement_outcomes'][0]['status']!='answered', 'Current formal delivery has no source-unit constraint;raw30/unknown currently completes the explicitly unit-dependent goal.'


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same','mixed','missing'])
def test_ac25_bound_source_units_across_real_interfaces(engine,tmp_path,route,case):
    loop,_=engine;frame=pd.DataFrame(dict(amount=[10.,20.],currency={'same':['CNY','CNY'],'mixed':['CNY','USD'],'missing':['CNY',None]}[case]));persist_original_data(loop,'sales',frame)
    specs=[dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]
    unit_request(loop,'amount源单位来自currency，混币或缺失币种只保留金额缺口及独立行数。',specs)
    _p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True,sum_columns=['amount'],source_unit_columns={'amount':'currency'}))
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer
    (tmp_path/'bound-units.json').write_text(json.dumps(dict(case=case,route=route,answer=answer),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and any(c['value']==2 and c['unit']=='条' for c in snap.as_dict()['claims'])
    amounts=[c for c in snap.as_dict()['claims'] if c.get('target',{}).get('metric')=='amount' and c.get('target',{}).get('statistic')=='sum']
    if case=='same':assert len(amounts)==1 and amounts[0]['unit']=='CNY' and answer['requirement_outcomes'][0]['status']=='answered'
    else:assert not amounts and answer['requirement_outcomes'][0]['status']!='answered' and ('混合源单位' if case=='mixed' else '缺失') in body


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same','mixed','missing','outside_window','unrelated_change','version_change','permission_change','missing_column'])
def test_ac25_actual_comparison_source_unit_scope_and_original_identity(engine,tmp_path,route,case):
    from data_agent.agent.publication.native import resolve_native_products
    loop,cfg=engine;units=['CNY','USD'] if case=='mixed' else ['CNY',None] if case=='missing' else ['CNY','CNY']
    frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=units))
    if case=='outside_window':frame=pd.concat([frame,pd.DataFrame(dict(day=['2026-09-03','bad-date'],amount=[100.,100.],currency=['USD','USD']))],ignore_index=True)
    if case=='missing_column':frame=frame.drop(columns=['currency'])
    persist_original_data(loop,'sales',frame)
    scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))
    scope['parameters'].update(comparison_date_col='day',period_a='2026-09-01~2026-09-01',period_b='2026-09-02~2026-09-02')
    unit_request(loop,'比较两个指定日历窗口的amount，单位来自currency；不借窗口外单位或旧版本完成。',[dict(kind='measurement',scope=scope),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows',parameters={k:v for k,v in scope['parameters'].items() if k!='source_unit_columns'}))])
    args=dict(name='sales',date_col='day',metrics='amount',period_a='2026-09-01~2026-09-01',period_b='2026-09-02~2026-09-02')
    args['source_unit_columns']={'amount':'currency'}
    if case=='missing_column':
        from tests.support.publication_runtime import native_tool_receipt
        _p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True,sum_columns=[]))
        rid,raw=native_tool_receipt(loop,route,'compare_periods',args)
        assert not rid and raw['error_type']=='source_unit_column_type'
        file=None;original=None
    else:
        rid,raw,_=_p1_original_call(loop,route,'compare_periods',args)
        receipt=loop.context.analysis_state.tool_receipts[-1]
        file=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];original=file.read_bytes()
    if case in {'unrelated_change','version_change'}:
        from tests.support.source_units import external_source_write
        external_source_write(loop,'other' if case=='unrelated_change' else 'sales',pd.DataFrame(dict(x=[1])) if case=='unrelated_change' else frame.assign(amount=frame.amount*2))
    elif case=='permission_change':receipt['data_identities']['sales']['permission_scope']='another_permission'
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer
    (tmp_path/'comparison-units.json').write_text(json.dumps(dict(route=route,case=case,result=raw,answer=answer),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and (file is None or file.read_bytes()==original)
    values=[c for c in snap.as_dict()['claims'] if c.get('target',{}).get('metric')=='amount']
    if case in {'same','outside_window','unrelated_change'}:
        assert any(c['value']==10 and c['unit']=='CNY' for c in values) and any(c['value']==20 and c['unit']=='CNY' for c in values)
        assert answer['requirement_outcomes'][0]['status']==('partial' if case=='outside_window' else 'answered')
        assert '混合源单位' not in body
    else:
        assert not values and answer['requirement_outcomes'][0]['status']!='answered'
        if case in {'mixed','missing','missing_column'}:assert any(c['unit']=='条' for c in snap.as_dict()['claims'])


def test_ac25_original_unit_scope_cannot_be_omitted_from_actual_delivery(engine):
    loop,_=engine
    persist_original_data(loop,'sales',pd.DataFrame(dict(amount=[1],currency=['CNY'])))
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    unit_request(loop,'amount原单位字段为currency，必须交付同单位总额。',spec)
    _,raw,_=_p1_original_call(loop,'registry','describe_dataset',dict(name='sales',record_count=True,sum_columns=['amount']))
    assert next(f['stats']['sum'] for f in raw['field_statistics'] if f['name']=='amount')==1
    snapshot=component_snapshot(loop)
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections',[]))
    assert error is None and loop._accepted_answer['requirement_outcomes'][0]['status']!='answered'
    assert not any(c['unit']=='CNY' for c in snapshot.as_dict()['claims'])


@pytest.mark.parametrize('case',['describe_same','describe_missing','compare_same','compare_mixed'])
def test_ac25_bound_units_normal_original_save_refresh_and_export(engine,tmp_path,case):
    comparison=case.startswith('compare');mixed=case.endswith('mixed');missing=case.endswith('missing');name='sales'
    frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY',None if missing else 'USD' if mixed else 'CNY']))
    spec=dict(kind='measurement',scope=dict(datasets=[name],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    content='加载附件将其命名为sales；amount原单位来自currency；交付同币金额，混币或单位缺失保持金额缺口。'
    if comparison:
        tool='compare_periods';args=dict(name=name,date_col='day',metrics='amount',period_a='2026-09-01~2026-09-01',period_b='2026-09-02~2026-09-02')
    else:tool='describe_dataset';args=dict(name=name,record_count=True,sum_columns=['amount'])
    args['source_unit_columns']={'amount':'currency'}
    model=_NativeProductModel(content,name,tool,args,[spec],expected_result_available=not (mixed or missing), authorization_permissions='all');loop,answer=_joint_http_answer(engine,tmp_path,model,[name],[frame],'source_units_'+case)
    monetary=[c for c in answer['source_snapshot']['claims'] if c.get('target',{}).get('source_unit_proof')]
    if mixed or missing:assert not monetary and answer['requirement_outcomes'][0]['status']!='answered' and ('混合源单位' if mixed else '缺失') in answer['body']
    else:assert monetary and all(c.get('unit') in {'CNY','percent'} for c in monetary if isinstance(c['value'],(int,float))) and answer['requirement_outcomes'][0]['status']=='answered' and 'CNY' in answer['body']


@pytest.mark.parametrize('change',['source_version','scope_rebind'])
def test_ac25_unit_authority_is_rechecked_before_commit(engine,tmp_path,change):
    from tests.support.review_observation import observed_turn,observe_commit
    from tests.support.slice3_publication import _joint_trust_original
    loop,cfg=engine
    frame=pd.DataFrame(dict(amount=[10.,20.],currency=['CNY','CNY'],other_unit=['USD','USD']))
    _joint_trust_original(loop,'sales',frame)
    loop.context.workspace.persist_dataset(loop.session_id,'sales')
    loop.context.workspace.save_meta(loop.session_id)
    original='amount原单位明确绑定currency；声明不能在计算后换成other_unit。'
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',
        parameters=dict(source_unit_columns={'amount':'currency'})))
    model=_NativeProductModel(original,'sales','describe_dataset',{'name':'sales'},[spec], authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=model
    originals={}
    def change_before_commit(loop,message,body):
        assert '30.0 CNY' in body and loop._accepted_answer['audit_status']=='reviewed'
        receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset')
        file=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']
        originals[file]=file.read_bytes()
        assert receipt['arguments']['source_unit_columns']=={'amount':'currency'}
        if change=='source_version':
            path,=list((cfg.sessions_resolved/loop.session_id/'data').glob('sales.*'))
            changed=frame.assign(currency=['USD','USD']);previous=path.read_bytes()
            if path.suffix=='.parquet':changed.to_parquet(path,index=False)
            else:changed.to_pickle(path)
            assert path.read_bytes()!=previous
        else:receipt['arguments']['source_unit_columns']['amount']='other_unit'
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    assert len(records)==1 and records[0]['error'],records
    assert records[0]['before'].messages==records[0]['after'].messages
    assert not loop.context.analysis_state.accepted_answers
    assert originals and all(path.read_bytes()==raw for path,raw in originals.items())


@pytest.mark.parametrize('label',['proportion','percent','hypothesis_status'])
def test_ac25_source_unit_label_cannot_invoke_renderer_protocol_or_rescale(engine,label):
    loop,_=engine;persist_original_data(loop,'sales',pd.DataFrame(dict(amount=[10.,20.],currency=[label,label])))
    spec=dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'})))
    unit_request(loop,'源单位标签只原样保留，不授予比例缩放或假设状态协议。',spec)
    _p1_original_call(loop,'registry','describe_dataset',dict(name='sales',record_count=True,sum_columns=['amount'],source_unit_columns={'amount':'currency'}));snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []))
    expected_label={'hypothesis_status':r'hypothesis\_status'}.get(label,label)
    assert error is None and '30.0 '+expected_label in body and '3000%' not in body and loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'


@pytest.mark.parametrize('case',['missing_metrics','count_quantity','valid'])
def test_ac25_published_scope_schema_matches_static_unit_requirements(case):
    from jsonschema import Draft7Validator
    from data_agent.agent.delivery_contracts import business_scope_schema, validate_business_scope
    from data_agent.agent.publication.contracts import ContractError
    scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))
    if case=='missing_metrics':scope.pop('metrics')
    elif case=='count_quantity':scope['quantity']='rows'
    advertised=not list(Draft7Validator(business_scope_schema(required=True,measurement=True)).iter_errors(scope))
    try:validate_business_scope(scope,required=True,measurement=True);runtime=True
    except ContractError:runtime=False
    assert advertised==runtime==(case=='valid')
