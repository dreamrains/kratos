from tests.support.source_units import unit_request
from tests.support.source_units import source_unit_disclosures
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
"""Original source units for distribution and time statistics."""
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import json

import pandas as pd
import pytest

from tests.support.publication_runtime import _NativeProductModel, draft, request
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.support.source_units import declare_unit_deliveries
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('tool',['distribution_analysis','analyze_time_series'])
def test_original_distribution_mean_and_time_statistics_positive_source_unit(engine,tmp_path,route,tool):
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY']));path=tmp_path/'source.csv';frame.to_csv(path,index=False);load_data(str(path),'sales');params=dict(source_unit_columns={'amount':'currency'})
    if tool=='distribution_analysis':kind='measurement';scope=dict(datasets=['sales'],metrics=['amount'],quantity='mean',parameters=params);args=dict(name='sales',columns='amount')
    else:kind='table';params.update(time_series_date_col='day',time_series_value_col='amount',time_series_output='statistics');scope=dict(datasets=['sales'],metrics=['amount'],parameters=params);args=dict(name='sales',date_col='day',value_col='amount')
    unit_request(loop,'原需求交付amount分布均值或当前时序四个描述统计；源单位currency，保留原数值与独立行数，同币原单位不能仅因生产者不同被丢弃。',[dict(kind=kind,scope=scope),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);rid,raw,summary=_p1_original_call(loop,route,tool,dict(args,source_unit_columns={'amount':'currency'}))
    (tmp_path/'actual-call.json').write_text(json.dumps(dict(receipt=rid,raw=raw,summary=summary),ensure_ascii=False,indent=2),encoding='utf-8')
    assert (raw['amount']['mean'] if tool=='distribution_analysis' else raw['statistics']['mean'])==15.
    _p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True,sum_columns=[]))
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;req=next(q for q in answer['source_snapshot']['requirements'] if q['id']==goal);claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in req['claim_ids']];signed=[c for c in claims if c['basis_refs'][0]['receipt_id']==rid and c['target'].get('source_unit_proof',{}).get('verified')]
    (tmp_path/'original-positive-unit.json').write_text(json.dumps(dict(route=route,tool=tool,result=raw,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert error is None and answer['requirement_outcomes'][-1]['status']=='answered' and signed
    if tool=='distribution_analysis':assert any(c['value']==15. and c['unit']=='CNY' for c in signed)
    else:assert any(c['value']==dict(mean=15.,std=5.,min=10.,max=20.) and c['target']['source_unit_proof']['units']==['CNY'] for c in signed)


@pytest.mark.parametrize('route',['direct','registry'])
def test_distribution_bound_original_scalar_statistics_do_not_label_count_or_inference(engine,tmp_path,route):
    from data_agent.tools.data_io import load_data
    loop,_=engine;frame=pd.DataFrame(dict(amount=[10.,20.,30.,40.],currency=['CNY']*4));path=tmp_path/'distribution.csv';frame.to_csv(path,index=False);load_data(str(path),'sales')
    expected={'mean':25.,'std':(125.)**.5,'min':10.,'25%':17.5,'50%':25.,'75%':32.5,'max':40.}
    specs=[dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity=q,parameters=dict(source_unit_columns={'amount':'currency'}))) for q in expected]
    unit_request(loop,'交付当前amount原分布七项同量纲描述统计，源单位currency；计数及正态性推断不能被附上金额单位。',specs);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);rid,raw,_=_p1_original_call(loop,route,'distribution_analysis',dict(name='sales',columns='amount',source_unit_columns={'amount':'currency'}))
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));claims=[c for c in snap.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid];signed=[c for c in claims if c['target'].get('source_unit_proof')]
    assert error is None and loop._accepted_answer['requirement_outcomes'][-1]['status']=='answered'
    assert {c['target']['statistic'] for c in signed}==set(expected)
    for c in signed:assert c['unit']=='CNY' and c['value']==pytest.approx(expected[c['target']['statistic']],abs=.0001)
    assert all(not c['target'].get('source_unit_proof') for c in claims if c['target'].get('statistic')=='count' or c['basis_refs'][0]['result_path']==['amount'])
    (tmp_path/'original-statistics-units.json').write_text(json.dumps(dict(original=raw,answer=loop._accepted_answer),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('tool',['distribution_analysis','analyze_time_series'])
@pytest.mark.parametrize('case',['mixed','missing','excluded','other_output'])
def test_original_distribution_time_unit_failures_keep_independent_rows_and_original_range(engine,tmp_path,route,tool,case):
    from data_agent.tools.data_io import load_data
    from data_agent.agent.publication.source_units import source_unit_observation
    loop,_=engine;frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','USD' if case=='mixed' else None if case=='missing' else 'CNY']))
    if case=='excluded':frame=pd.concat([frame,pd.DataFrame(dict(day=['bad' if tool=='analyze_time_series' else '2026-09-03'],amount=[999. if tool=='analyze_time_series' else float('inf')],currency=['USD']))],ignore_index=True)
    path=tmp_path/'original.csv';frame.to_csv(path,index=False);load_data(str(path),'sales');params=dict(source_unit_columns={'amount':'currency'});scope=dict(datasets=['sales'],metrics=['amount'],parameters=params)
    if tool=='distribution_analysis':kind='table' if case=='other_output' else 'measurement';args=dict(name='sales',columns='amount');scope.update({} if kind=='table' else dict(quantity='mean'))
    else:kind='table';args=dict(name='sales',date_col='day',value_col='amount');params.update(time_series_date_col='day',time_series_value_col='amount',time_series_output='trend' if case=='other_output' else 'statistics')
    unit_request(loop,'核当前原产物的实际有效范围与单位，未知或不适用的单位保留缺口，独立行数继续。',[dict(kind=kind,scope=scope),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);rid,raw,_=_p1_original_call(loop,route,tool,dict(args,source_unit_columns={'amount':'currency'}));assert raw is not None
    if case=='excluded':
        observation=source_unit_observation(frame,'amount','currency',tool,raw)
        assert observation==dict(reason=None,units=['CNY'],valid_rows=2)
        assert (raw['statistics']['mean'] if tool=='analyze_time_series' else raw['amount']['mean'])==15.
    _p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True,sum_columns=[]));snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer
    assert error is None and answer['requirement_outcomes'][-1]['status']!='answered'
    assert any(c['value']==len(frame) and c['target'].get('statistic')=='rows' for c in snap.as_dict()['claims'])
    if case not in {'excluded','other_output'}:assert not any(c['basis_refs'][0]['receipt_id']==rid and c['target'].get('source_unit_proof') for c in snap.as_dict()['claims'])
    if case=='other_output':assert all(c['target']['source_unit_proof']['scope']!=scope for c in snap.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid and c['target'].get('source_unit_proof'))
    (tmp_path/'original-unit-boundary.json').write_text(json.dumps(dict(case=case,original=raw,answer=answer),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('tool',['distribution_analysis','analyze_time_series'])
def test_normal_distribution_time_original_units_same_answer_save_cold_export(engine,tmp_path,tool):
    frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY']));params=dict(source_unit_columns={'amount':'currency'});scope=dict(datasets=['sales'],metrics=['amount'],parameters=params)
    if tool=='distribution_analysis':kind='measurement';scope['quantity']='mean';args=dict(name='sales',columns='amount')
    else:kind='table';params.update(time_series_date_col='day',time_series_value_col='amount',time_series_output='statistics');args=dict(name='sales',date_col='day',value_col='amount')
    specs=[dict(kind=kind,scope=scope),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))];content='加载附件将其命名为sales；交付amount的分布均值或日期day对应时序原四项描述统计，amount源单位currency；独立行数保留，不把统计值视为预测或因果。'
    model=_NativeProductModel(content,'sales','describe_dataset',dict(name='sales'),specs,preparatory_calls=[(tool,args)]);loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'native_units_'+tool)
    claims=[c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['tool_name']==tool and c['target'].get('source_unit_proof')]
    assert answer['requirement_outcomes'][0]['status']=='answered' and claims and 'CNY' in answer['body']
    assert all(c['target']['source_unit_proof']['units']==['CNY'] for c in claims)
    assert any(c['value']==15. if tool=='distribution_analysis' else c['value']==dict(mean=15.,std=5.,min=10.,max=20.) for c in claims)
    assert [c for c in model.calls if c not in {'tool_search','load_data'}]==[tool,'describe_dataset']
    (tmp_path/'normal-original-unit.json').write_text(json.dumps(dict(answer=answer,calls=model.calls,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
