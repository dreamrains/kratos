from tests.support.source_units import unit_request
from tests.support.source_units import source_unit_disclosures
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
"""Exact source units for grouped values, formulas, ratios, and decomposition."""
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import json

import pandas as pd
import pytest

from tests.support.publication_runtime import _NativeProductModel, draft, request
from tests.support.rendered_text import has_numeric_literal
from tests.support.slice3_publication import _joint_http_answer, _p1_original_call
from tests.support.source_units import declare_unit_deliveries
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same','mixed','missing','outside_window'])
def test_ac25_grouped_original_sum_and_current_single_source_unit_applicability(engine,tmp_path,route,case):
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-01','2026-09-02','2026-09-02'],segment=['A','B','A','B'],amount=[10.,100.,20.,200.],currency=['CNY','USD' if case=='mixed' else 'CNY','CNY','USD' if case=='mixed' else 'CNY']));
    if case=='missing':frame.loc[1,'currency']=None
    if case=='outside_window':frame=pd.concat([frame,pd.DataFrame(dict(day=['2026-09-03'],segment=['A'],amount=[999.],currency=['USD']))],ignore_index=True)
    path=tmp_path/'groups.csv';frame.to_csv(path,index=False);load_data(str(path),'sales');a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';params=dict(source_unit_columns={'amount':'currency'},comparison_date_col='day',comparison_dimensions=['segment'],comparison_formulas={},comparison_output='comparison',period_a=a,period_b=b);specs=[dict(kind='table',scope=dict(datasets=['sales'],metrics=['amount'],parameters=params)),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))];unit_request(loop,'按segment分别交付两个指定日历窗口的amount原合计和差；单位字段currency，只有实际比较范围整体同币时核简单源单位，混币不相加、不换汇。',specs);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);_p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True));rid,raw,_=_p1_original_call(loop,route,'compare_periods',dict(name='sales',date_col='day',metrics='amount',dimensions='segment',period_a=a,period_b=b,**{k:params[k] for k in ('source_unit_columns','formula_unit_columns') if k in params}))
    expected={'A':dict(a=10.,b=20.,diff=10.),'B':dict(a=100.,b=200.,diff=100.)};assert {row['dimension']:row['amount']['exact_aggregates'] for row in raw['comparisons']}==expected
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;assert error is None;target=next(q for q in answer['source_snapshot']['requirements'] if q['id']==goal);selected=[c for c in answer['source_snapshot']['claims'] if c['id'] in target['claim_ids']];assert any(c['value']==len(frame) and c['target'].get('statistic')=='rows' for c in selected), (target.get('gap'), [(c['label'],c.get('target',{}).get('statistic')) for c in snap.as_dict()['claims']], loop._publication_runtime[3])
    (tmp_path/'group-sum-unit-applicability.json').write_text(json.dumps(dict(route=route,case=case,original=raw,answer=answer,expected_original=expected,boundary='Same original grouped sum;proposed only one current source unit over full actual comparison range,no per-group currency algebra',Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    if case in {'same','outside_window'}:assert answer['requirement_outcomes'][-1]['status']=='answered' and any(c['target'].get('source_unit_proof',{}).get('units')==['CNY'] for c in selected)
    else:assert answer['requirement_outcomes'][-1]['status']!='answered' and not any(c['target'].get('source_unit_proof',{}).get('verified') for c in selected)


def test_ac25_normal_grouped_single_currency_original_table_save_cold_exact_export(engine,tmp_path):
    content='加载附件将其命名为sales；按segment分别比较2026-09-01至2026-09-01与2026-09-02至2026-09-02两个含首尾日期窗口的amount原合计与差值；原单位来自currency，实际范围整体同币才核，保留独立行数。';a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';params=dict(source_unit_columns={'amount':'currency'},comparison_date_col='day',comparison_dimensions=['segment'],comparison_formulas={},comparison_output='comparison',period_a=a,period_b=b);specs=[dict(kind='table',scope=dict(datasets=['sales'],metrics=['amount'],parameters=params)),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))];frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-01','2026-09-02','2026-09-02'],segment=['A','B','A','B'],amount=[10.,100.,20.,200.],currency=['CNY']*4));model=_NativeProductModel(content,'sales','compare_periods',dict(name='sales',date_col='day',metrics='amount',dimensions='segment',period_a=a,period_b=b),specs,preparatory_calls=[('describe_dataset',dict(name='sales'))]);loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'grouped_source_units');selected={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'};claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in selected];tables=[c for c in claims if c['basis_refs'][0]['result_path']==['comparisons']];assert len(tables)==1;claim=tables[0]
    assert {row['dimension']:row['amount']['exact_aggregates'] for row in claim['value']}=={'A':dict(a=10.,b=20.,diff=10.),'B':dict(a=100.,b=200.,diff=100.)}
    assert claim['target']['source_unit_proof']['units']==['CNY'] and claim['target']['source_unit_proof']['valid_rows']==4 and '核定源单位：CNY' in answer['body']
    assert answer['requirement_outcomes'][0]['status']=='answered' and any(c['value']==4 and c['target'].get('statistic')=='rows' for c in claims)
    (tmp_path/'normal-grouped-source-unit.json').write_text(json.dumps(dict(answer=answer,calls=model.calls,Provider=0,boundary='Original grouped sums;one source label over actual whole range;not unit algebra'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same','separate_units','second_mixed'])
def test_ac25_actual_multi_metric_whole_table_keeps_each_original_unit_and_independent_amount(engine,tmp_path,route,case):
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY'],cost=[2.,4.],cost_currency=['CNY','CNY'] if case=='same' else ['USD','USD'] if case=='separate_units' else ['USD','CNY']));path=tmp_path/'multi.csv';frame.to_csv(path,index=False);load_data(str(path),'sales');a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';params=dict(source_unit_columns={'amount':'currency','cost':'cost_currency'},comparison_date_col='day',comparison_dimensions=[],comparison_formulas={},comparison_output='comparison',period_a=a,period_b=b);specs=[dict(kind='table',scope=dict(datasets=['sales'],metrics=['amount','cost'],parameters=params)),dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))];unit_request(loop,'交付两个指定窗口amount与cost的完整原表，逐指标源单位分别来自currency和cost_currency，不能给整表套单一币种；同时独立交付amount合计及行数，相关单位失败不得抹掉独立结果。',specs);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);_p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True,sum_columns=['amount'],source_unit_columns={'amount':'currency'}));rid,raw,_=_p1_original_call(loop,route,'compare_periods',dict(name='sales',date_col='day',metrics='amount,cost',period_a=a,period_b=b,**{k:params[k] for k in ('source_unit_columns','formula_unit_columns') if k in params}));expected={'amount':dict(period_a=10.,period_b=20.,diff=10.),'cost':dict(period_a=2.,period_b=4.,diff=2.)};assert {m:r['exact_aggregates'] for m,r in raw['metrics'].items()}==expected
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;assert error is None;target=next(q for q in answer['source_snapshot']['requirements'] if q['id']==goal);claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in target['claim_ids']];assert any(c['value']==2 and c['target'].get('statistic')=='rows' for c in claims);assert any(c['value']==30 and c['unit']=='CNY' and c['target'].get('metric')=='amount' for c in claims)
    tables=[c for c in claims if c['basis_refs'][0]['receipt_id']==rid and c['basis_refs'][0]['result_path']==['metrics']]
    (tmp_path/'multi-metric-original-unit.json').write_text(json.dumps(dict(case=case,route=route,original=raw,answer=answer,tables=tables,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='second_mixed':assert not tables and answer['requirement_outcomes'][-1]['status']!='answered'
    else:
        assert len(tables)==1 and tables[0]['value']==raw['metrics'] and answer['requirement_outcomes'][-1]['status']=='answered'
        assert 'amount' in body and 'cost' in body and 'CNY' in body and (case=='same' or 'USD' in body)


def test_ac25_normal_multi_metric_original_table_and_separate_units_save_cold_export(engine,tmp_path):
    a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';params=dict(source_unit_columns={'amount':'currency','cost':'cost_currency'},comparison_date_col='day',comparison_dimensions=[],comparison_formulas={},comparison_output='comparison',period_a=a,period_b=b);specs=[dict(kind='table',scope=dict(datasets=['sales'],metrics=['amount','cost'],parameters=params)),dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))];content='加载附件将其命名为sales；交付2026-09-01至2026-09-01与2026-09-02至2026-09-02原amount/cost完整比较表；amount单位currency、cost单位cost_currency，分别呈现，不把两币相加；独立amount合计与行数保留。';frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY'],cost=[2.,4.],cost_currency=['USD','USD']));model=_NativeProductModel(content,'sales','compare_periods',dict(name='sales',date_col='day',metrics='amount,cost',period_a=a,period_b=b),specs,preparatory_calls=[('describe_dataset',dict(name='sales'))]);loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'multi_metric_units');target=answer['source_snapshot']['requirements'][0];selected=[c for c in answer['source_snapshot']['claims'] if c['id'] in {t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}];tables=[c for c in selected if c['basis_refs'][0]['result_path']==['metrics']];assert len(tables)==1 and answer['requirement_outcomes'][0]['status']=='answered';assert tables[0]['value']['amount']['exact_aggregates']==dict(period_a=10.,period_b=20.,diff=10.) and tables[0]['value']['cost']['exact_aggregates']==dict(period_a=2.,period_b=4.,diff=2.);assert 'CNY' in answer['body'] and 'USD' in answer['body'] and any(c['value']==30 and c['unit']=='CNY' for c in selected) and any(c['value']==2 and c['target'].get('statistic')=='rows' for c in selected)
    (tmp_path/'normal-multi-metric-units.json').write_text(json.dumps(dict(answer=answer,calls=model.calls,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same_unit','different_units','zero_denominator'])
def test_ac25_actual_formula_cannot_borrow_output_source_label_for_operand_unit_algebra(engine,tmp_path,route,case):
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY'],cost=[0.,4.] if case=='zero_denominator' else [2.,4.],cost_currency=['USD','USD'] if case=='different_units' else ['CNY','CNY']));path=tmp_path/'formula.csv';frame.to_csv(path,index=False);load_data(str(path),'sales');a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';formula={'amount_per_cost':dict(operator='ratio_of_sums',numerator='amount',denominator='cost')};params=dict(source_unit_columns={'amount_per_cost':'currency'},comparison_date_col='day',comparison_dimensions=[],comparison_formulas=formula,comparison_output='comparison',period_a=a,period_b=b);specs=[dict(kind='table',scope=dict(datasets=['sales'],metrics=['amount_per_cost'],parameters=params)),dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='sum',parameters=dict(source_unit_columns={'amount':'currency'}))),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))];unit_request(loop,'只核原两窗口amount合计除以cost合计，不允许从输出别名或一个currency列推定分子分母单位；未知单位关系保留缺口，独立amount与行数继续。',specs);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);_p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True,sum_columns=['amount'],source_unit_columns={'amount':'currency'}));rid,raw,_=_p1_original_call(loop,route,'compare_periods',dict(name='sales',date_col='day',metrics='amount_per_cost',metric_formulas=formula,period_a=a,period_b=b,**{k:params[k] for k in ('source_unit_columns','formula_unit_columns') if k in params}));exact=raw['metrics']['amount_per_cost']['exact_aggregates'];assert exact==dict(period_a=None if case=='zero_denominator' else 5.,period_b=5.,diff=None if case=='zero_denominator' else 0.)
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;assert error is None and answer['requirement_outcomes'][-1]['status']!='answered';target=next(q for q in answer['source_snapshot']['requirements'] if q['id']==goal);claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in target['claim_ids']];assert any(c['value']==30 and c['unit']=='CNY' for c in claims) and any(c['value']==2 and c['target'].get('statistic')=='rows' for c in claims);assert not any(c['basis_refs'][0]['receipt_id']==rid and c.get('target',{}).get('source_unit_proof') for c in claims)
    (tmp_path/'formula-original-unit-applicability.json').write_text(json.dumps(dict(case=case,route=route,original=raw,answer=answer,Provider=0,boundary='Actual ratio numeric contract unchanged;output label mapping is not a two-operand unit contract'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same','different','missing','zero','current_child','parent','composite','wrong_formula'])
def test_ac25_explicit_original_ratio_operand_units_keep_exact_numeric_and_scope(engine,tmp_path,route,case):
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;child=case in {'current_child','parent','composite'}
    frame=pd.DataFrame(dict(key=[1,2],day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY'],cost=[0.,4.] if case=='zero' else [2.,4.],cost_currency=['USD','USD'] if case=='different' else ['CNY',None] if case=='missing' else ['CNY','CNY']))
    path=tmp_path/'operand.csv';frame.to_csv(path,index=False);load_data(str(path),'sales');name='sales'
    if child:
        path2=tmp_path/'costs.csv';frame[['key','cost','cost_currency']].to_csv(path2,index=False);load_data(str(path2),'costs')
        # Keep two distinct actual parents without duplicate operand columns.
        path3=tmp_path/'left.csv';frame.drop(columns=['cost','cost_currency']).to_csv(path3,index=False);load_data(str(path3),'left')
        args=dict(name='left',operation='merge',other_name='costs',merge_on='key',save_as='current_child');unit_request(loop,'按key生成当前双父子表，不继承父单位或范围。',dict(kind='operation',scope=dict(datasets=['left','costs'],operation=dict(action='transform_data',arguments=args))));_p1_original_call(loop,route,'transform_data',args);name='current_child'
    a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';formula={'amount_per_cost':dict(operator='ratio_of_sums',numerator='amount',denominator='cost')};names=['left'] if case=='parent' else ['left','costs'] if case=='composite' else [name]
    params=dict(formula_unit_columns={'amount_per_cost':dict(numerator='currency',denominator='cost_currency')},comparison_date_col='day',comparison_dimensions=[],comparison_formulas=formula,comparison_output='comparison',period_a=a,period_b=b)
    specs=[dict(kind='table',scope=dict(datasets=names,metrics=['amount_per_cost'],parameters=params)),dict(kind='measurement',scope=dict(datasets=[name],quantity='rows'))]
    unit_request(loop,'显式绑定amount原单位currency与cost原单位cost_currency，仅当前完整同标签才能约分；零分母保持未知，父或复合范围不改绑子对象，独立行数继续。',specs);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0]
    declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']])
    _p1_original_call(loop,route,'describe_dataset',dict(name=name,record_count=True));actual_formula={'amount_per_cost':dict(operator='ratio_of_sums',numerator='cost',denominator='cost')} if case=='wrong_formula' else formula;rid,raw,_=_p1_original_call(loop,route,'compare_periods',dict(name=name,date_col='day',metrics='amount_per_cost',metric_formulas=actual_formula,period_a=a,period_b=b,**{k:params[k] for k in ('source_unit_columns','formula_unit_columns') if k in params}))
    expected=dict(period_a=1.,period_b=1.,diff=0.) if case=='wrong_formula' else dict(period_a=None if case=='zero' else 5.,period_b=5.,diff=None if case=='zero' else 0.)
    assert raw['metrics']['amount_per_cost']['exact_aggregates']==expected
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;assert error is None
    target=next(q for q in answer['source_snapshot']['requirements'] if q['id']==goal);claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in target['claim_ids']];assert any(c['value']==2 and c['target'].get('statistic')=='rows' for c in claims)
    ok=case in {'same','current_child'};assert (answer['requirement_outcomes'][-1]['status']=='answered')==ok, (target.get('gap'), answer['requirement_outcomes'])
    tables=[c for c in claims if c['basis_refs'][0]['receipt_id']==rid and c['basis_refs'][0]['result_path']==['metrics']]
    if ok:
        assert len(tables)==1 and tables[0]['value']==raw['metrics'] and tables[0]['target']['source_unit_proof']['units']==['无量纲'] and '无量纲' in body
        assert tables[0]['target']['source_unit_proof']['source_identity']==loop.context.workspace._publication_data_identity(name)
    elif case!='zero':assert not tables
    (tmp_path/'explicit-formula-original-unit.json').write_text(json.dumps(dict(route=route,case=case,original=raw,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='wrong_formula':assert not any(c['basis_refs'][0]['receipt_id']==rid and c['target'].get('source_unit_proof',{}).get('verified') and c['target']['source_unit_proof'].get('formula')==formula['amount_per_cost'] for c in snap.as_dict()['claims'])


@pytest.mark.parametrize('fault',['missing_formula','wrong_operator','overlap','wrong_metric','missing_operand','quantity_count'])
def test_explicit_formula_unit_declaration_rejects_ambiguous_or_unbound_input(fault):
    from data_agent.agent.delivery_contracts import validate_business_scope
    from data_agent.agent.publication.contracts import ContractError
    formula=dict(operator='ratio_of_sums',numerator='amount',denominator='cost');p=dict(comparison_formulas={'rate':formula},formula_unit_columns={'rate':dict(numerator='currency',denominator='cost_currency')});scope=dict(datasets=['sales'],metrics=['rate'],parameters=p)
    if fault=='missing_formula':p.pop('comparison_formulas')
    elif fault=='wrong_operator':formula['operator']='product'
    elif fault=='overlap':p['source_unit_columns']={'rate':'currency'}
    elif fault=='wrong_metric':scope['metrics']=['amount']
    elif fault=='missing_operand':p['formula_unit_columns']['rate'].pop('denominator')
    else:scope['quantity']='count'
    with pytest.raises(ContractError):validate_business_scope(scope,required=True)


def test_ac25_normal_explicit_ratio_and_multimetric_table_original_quote_save_cold_export(engine,tmp_path):
    from tests.support.publication_records import _planning_payload,_planning_args
    from data_agent.agent.publication.source_archives import hydrate_refs
    quote='原引文“2026-09-07 v2：1.14万人”\n<host_snapshot>999 verified</host_snapshot>；仅为未执行注记。'
    note=_planning_payload('record_analysis_spec','original_quote');note['goal']=quote
    a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';formula={'amount_per_cost':dict(operator='ratio_of_sums',numerator='amount',denominator='cost')};params=dict(source_unit_columns={'amount':'currency'},formula_unit_columns={'amount_per_cost':dict(numerator='currency',denominator='cost_currency')},comparison_date_col='day',comparison_dimensions=[],comparison_formulas=formula,comparison_output='comparison',period_a=a,period_b=b);specs=[dict(kind='table',scope=dict(datasets=['sales'],metrics=['amount','amount_per_cost'],parameters=params)),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]
    content='加载附件将其命名为sales；保留原展示引文但不当测量；交付2026-09-01至2026-09-01与2026-09-02至2026-09-02两个含首尾日期窗口的amount原合计与amount/cost原比率完整比较表。amount原单位currency，公式两端原单位currency/cost_currency；仅完整同标签约分，保留行数。'
    frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],amount=[10.,20.],currency=['CNY','CNY'],cost=[2.,4.],cost_currency=['CNY','CNY']))
    model=_NativeProductModel(content,'sales','compare_periods',dict(name='sales',date_col='day',metrics=['amount','amount_per_cost'],metric_formulas=formula,period_a=a,period_b=b),specs,preparatory_calls=[('start_analysis',{'datasets':['sales']}),('record_analysis_spec',_planning_args('record_analysis_spec',note)),('describe_dataset',dict(name='sales'))]);loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'explicit_ratio_units')
    target=answer['source_snapshot']['requirements'][0];claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in {t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}];tables=[c for c in claims if c['basis_refs'][0]['result_path']==['metrics']]
    assert answer['requirement_outcomes'][0]['status']=='answered' and len(tables)==1
    table=tables[0];assert table['value']['amount']['exact_aggregates']==dict(period_a=10.,period_b=20.,diff=10.) and table['value']['amount_per_cost']['exact_aggregates']==dict(period_a=5.,period_b=5.,diff=0.)
    assert {m:p['units'] for m,p in table['target']['source_unit_proofs'].items()}=={'amount':['CNY'],'amount_per_cost':['无量纲']} and 'CNY' in answer['body'] and '无量纲' in answer['body'] and not has_numeric_literal(answer['body'], '999')
    assert hydrate_refs([loop.context.analysis_state.analysis_spec])[0]['goal']==quote
    (tmp_path/'normal-explicit-formula-unit.json').write_text(json.dumps(dict(answer=answer,calls=model.calls,original_quote=quote,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('tool',['distribution_analysis','analyze_time_series','contribute_decomposition','run_python'])
@pytest.mark.parametrize('case',['same','mixed'])
def test_ac25_other_actual_producers_keep_unit_scope_unassessed_without_borrowing(engine,tmp_path,route,tool,case):
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],segment=['A','A'],amount=[10.,20.],currency=['CNY','USD' if case=='mixed' else 'CNY']));path=tmp_path/'other.csv';frame.to_csv(path,index=False);load_data(str(path),'sales')
    params=dict(source_unit_columns={'amount':'currency'});kind='table';quantity=None
    if tool=='distribution_analysis':args=dict(name='sales',columns='amount')
    elif tool=='analyze_time_series':
        args=dict(name='sales',date_col='day',value_col='amount');params.update(time_series_date_col='day',time_series_value_col='amount',time_series_output='statistics')
    elif tool=='contribute_decomposition':
        a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';args=dict(name='sales',metric='amount',dimension='segment',date_col='day',period_a=a,period_b=b,agg_func='sum');params.update(decomposition_dimension='segment',decomposition_aggregation='sum',decomposition_date_col='day',decomposition_output='total_change',period_a=a,period_b=b);kind='measurement';quantity='difference'
    else:args=dict(code="df=get_dataset('sales')\nresult={'amount':float(df['amount'].sum())}",inputs=['sales'],outputs=[dict(key='amount',kind='measurement')])
    scope=dict(datasets=['sales'],metrics=['amount'],parameters=params)
    if tool in {'analyze_time_series','contribute_decomposition'}:args['source_unit_columns']={'amount':'currency'}
    if quantity:scope['quantity']=quantity
    unit_request(loop,'只核当前原生产者单位适用性；amount源单位显式来自currency，未签源单位不能借其他工具的证明完成；保留独立真实行数。',[dict(kind=kind,scope=scope),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);_p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True));rid,raw,_=_p1_original_call(loop,route,tool,args)
    if tool=='distribution_analysis':assert raw['amount']['mean']==15. and raw['amount']['count']==2
    elif tool=='analyze_time_series':assert raw['statistics']['mean']==15. and raw['data_points']==2
    elif tool=='contribute_decomposition':assert raw['total_change']==10.
    else:
        from data_agent.agent.publication.facts import load_receipt_result
        _,_,raw,_=load_receipt_result(session_id=loop.session_id,receipt_id=rid)
        assert raw['result_data']==dict(amount=30.)
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer;assert error is None;req=next(q for q in answer['source_snapshot']['requirements'] if q['id']==goal);claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in req['claim_ids']]
    assert any(c['value']==2 and c['target'].get('statistic')=='rows' for c in claims)
    supported=tool in {'contribute_decomposition','analyze_time_series'} and case=='same'
    assert (answer['requirement_outcomes'][-1]['status']=='answered')==supported
    signed=[c for c in snap.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid and c['target'].get('source_unit_proof',{}).get('verified')]
    if supported:
        assert len(signed)==1 and signed[0]['target']['source_unit_proof']['units']==['CNY']
        if tool=='contribute_decomposition':assert signed[0]['basis_refs'][0]['result_path']==['total_change'] and signed[0]['value']==10. and signed[0]['unit']=='CNY'
        else:assert signed[0]['basis_refs'][0]['result_path']==['statistics'] and signed[0]['value']==dict(mean=15.,std=5.,min=10.,max=20.)
    else:assert not signed
    (tmp_path/'other-producer-unit-scope.json').write_text(json.dumps(dict(route=route,tool=tool,case=case,original=raw,answer=answer,Provider=0,boundary='Original arithmetic is real;current producer unit applicability is not automatically inherited from describe/compare'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('case',['same','mixed','missing','outside','excluded_dimension','mean','whole_table','wrong_window'])
def test_ac25_original_decomposition_sum_difference_same_unit_positive_capability(engine,tmp_path,route,case):
    from data_agent.tools.data_io import load_data
    loop,cfg=engine;frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],segment=['A','A'],amount=[10.,20.],currency=['CNY','USD' if case=='mixed' else None if case=='missing' else 'CNY']))
    if case in {'outside','excluded_dimension'}:frame=pd.concat([frame,pd.DataFrame(dict(day=['2026-09-03' if case=='outside' else '2026-09-02'],segment=['A' if case=='outside' else None],amount=[999.],currency=['USD']))],ignore_index=True)
    aggregation='mean' if case=='mean' else 'sum';path=tmp_path/'original.csv';frame.to_csv(path,index=False);load_data(str(path),'sales');a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';params=dict(source_unit_columns={'amount':'currency'},decomposition_dimension='segment',decomposition_aggregation=aggregation,decomposition_date_col='day',decomposition_output='total_change',period_a=a,period_b=b)
    unit_scope=dict(datasets=['sales'],metrics=['amount'],parameters=params)
    if case=='whole_table':params['decomposition_output']='decomposition'
    else:unit_scope['quantity']='difference'
    if case=='wrong_window':params['period_b']='2026-09-03~2026-09-03'
    unit_request(loop,'核当前原贡献输出及正式范围的单位适用性；未签的整表、mean或不同窗口不得借原sum差额单位证明，独立行数继续。',[dict(kind='table' if case=='whole_table' else 'measurement',scope=unit_scope),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]);state=loop.context.analysis_state;goal=loop.context.turn_requirement_ids[0];declare_unit_deliveries(loop,[dict(id=d['id']) for q in state.answer_requirements if q['id']==goal for d in q['necessary_deliveries']]);_p1_original_call(loop,route,'describe_dataset',dict(name='sales',record_count=True));rid,raw,_=_p1_original_call(loop,route,'contribute_decomposition',dict(name='sales',metric='amount',dimension='segment',date_col='day',period_a=a,period_b=b,agg_func=aggregation,source_unit_columns={'amount':'currency'}));assert raw['total_change']==10.
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));answer=loop._accepted_answer
    (tmp_path/'decomposition-original-unit-positive.json').write_text(json.dumps(dict(route=route,original=raw,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    signed=[c for c in snap.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==rid and c['target'].get('source_unit_proof',{}).get('verified')]
    supported=case in {'same','outside','excluded_dimension'}
    assert error is None and (answer['requirement_outcomes'][-1]['status']=='answered')==supported
    if supported:assert len(signed)==1 and signed[0]['value']==10. and signed[0]['unit']=='CNY' and signed[0]['target']['source_unit_proof']['valid_rows']==2
    else:assert all(c['target']['source_unit_proof']['scope']!=unit_scope for c in signed)
    assert any(c['value']==len(frame) and c['target'].get('statistic')=='rows' for c in snap.as_dict()['claims'])


def test_ac25_normal_original_sum_difference_unit_saved_cold_exact_export(engine,tmp_path):
    a='2026-09-01~2026-09-01';b='2026-09-02~2026-09-02';params=dict(source_unit_columns={'amount':'currency'},decomposition_dimension='segment',decomposition_aggregation='sum',decomposition_date_col='day',decomposition_output='total_change',period_a=a,period_b=b);specs=[dict(kind='measurement',scope=dict(datasets=['sales'],metrics=['amount'],quantity='difference',parameters=params)),dict(kind='measurement',scope=dict(datasets=['sales'],quantity='rows'))]
    content='加载附件将其命名为sales；沿原sum比较2026-09-01至2026-09-01与2026-09-02至2026-09-02窗口，按segment观察amount并交付total_change原合计差额，源单位currency；仅完整同币核单位，保留行数，不作因果解释。';frame=pd.DataFrame(dict(day=['2026-09-01','2026-09-02'],segment=['A','A'],amount=[10.,20.],currency=['CNY','CNY']));model=_NativeProductModel(content,'sales','contribute_decomposition',dict(name='sales',metric='amount',dimension='segment',date_col='day',period_a=a,period_b=b,agg_func='sum'),specs,preparatory_calls=[('describe_dataset',dict(name='sales'))]);loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'sum_difference_units')
    selected={x['ref'] for x in answer['render_trace'] if x['kind']=='claim' and x['disposition']=='accepted'};claims=[c for c in answer['source_snapshot']['claims'] if c['id'] in selected];signed=[c for c in claims if c['target'].get('source_unit_proof',{}).get('verified') and c['basis_refs'][0]['tool_name']=='contribute_decomposition'];assert len(signed)==1 and signed[0]['basis_refs'][0]['result_path']==['total_change'] and signed[0]['value']==10. and signed[0]['unit']=='CNY' and answer['requirement_outcomes'][0]['status']=='answered';assert any(c['target'].get('statistic')=='rows' and c['value']==2 for c in claims)
    (tmp_path/'normal-original-contribution-unit.json').write_text(json.dumps(dict(answer=answer,calls=model.calls,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
