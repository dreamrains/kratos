from tests.support.native_publication_cases import declared_product_ids, declared_delivery_gaps
from tests.support.publication_runtime import native_method_call, native_method_result
from tests.support.publication_inputs import persist_original_data,read_original_frame
from tests.support.source_units import external_source_write
import data_agent.agent.publication.source_archives as _owner_data_agent_agent_publication_source_archives
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import data_agent.agent.operation_effects as _owner_data_agent_agent_operation_effects
import data_agent.agent.request_requirements as _owner_data_agent_agent_request_requirements
from tests.support.component_drafts import component_candidate, component_snapshot
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
"""Native cleaning, conversion, joins, aggregation, and partial resampling."""
from data_agent.agent.publication import accepted_answers as accepted_answer_owner

import json
from copy import deepcopy

import pandas as pd
import pytest
from data_agent.llm.client import ToolCall

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA, encode

from tests.support.native_publication_cases import (
    _operation_spec,
    _s1_register,
    _save_native_case_observation,
)
from tests.support.publication_runtime import (
    decode_review_request,
    is_publication_review,
    native_operation_request,
    native_tool_receipt,
)
from tests.support.rendered_text import visible_text
from tests.test_trusted_publication_semantics import engine, execute


def test_grouped_integer_sum_does_not_overflow_original_result(engine):
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"group":["all","all"],"amount":[9_000_000_000_000_000_000]*2}))
    rid,result=execute(loop,"transform_data",{"name":"orders","operation":"group_aggregate","group_by":["group"],"aggregations":[{"column":"amount","functions":["sum"]}]})
    assert result["measurement_records"][0]["amount_sum"]==18_000_000_000_000_000_000
    claim=next(c for c in resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0] if c["basis_refs"][0]["result_path"]==["measurement_records"])
    assert claim["value"]==result["measurement_records"]


@pytest.mark.parametrize("strategy",["keep","drop","fill_mean","fill_median","fill_mode","fill_constant"])
def test_cleaning_actual_filled_and_remaining_counts_match_created_object(engine,strategy):
    from data_agent.tools.data_clean import clean_data
    loop,_=engine;frame=pd.DataFrame({"amount":[1.,None],"text":["a",None]})
    persist_original_data(loop,"orders",frame)
    result=json.loads(native_method_call(loop, 'clean_data', "orders",missing_strategy=strategy,fill_value="0"))
    actual=read_original_frame(loop,result["dataset"])
    report=result["missing_handling"]
    assert report["strategy"]==strategy and [r["column"] for r in report["columns"]]==list(frame.columns)
    assert report["remaining"]==int(actual.isna().sum().sum())
    expected=0 if strategy in {"keep","drop"} else 1 if strategy in {"fill_mean","fill_median"} else 2
    assert report["filled"]==expected
    assert sum(r["filled"] for r in report["columns"])==expected
    assert result["status"]==("partial" if strategy in {"fill_mean","fill_median"} else "complete")
    assert read_original_frame(loop,"orders").equals(frame)


@pytest.mark.parametrize("strategy",["fill_mean","fill_median","fill_mode"])
def test_cleaning_all_missing_column_remains_unknown_without_false_filled(engine,strategy):
    from data_agent.tools.data_clean import clean_data
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"amount":[float("nan")]*2}))
    result=json.loads(native_method_call(loop, 'clean_data', "orders",missing_strategy=strategy))
    assert result["missing_handling"]["filled"]==0 and result["missing_handling"]["remaining"]==2
    assert result["status"]=="partial" and result["missing_handling"]["columns"][0]["reason"]


def test_cleaning_partial_new_object_effect_is_retained_with_original_goal_gap(engine):
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"amount":[1.,None],"text":["a",None]}))
    args={"name":"orders","missing_strategy":"fill_mean"}
    _s1_register(loop,"对所选全部列按均值清洗并保留新表",[_operation_spec("clean_data",args,["orders"])])
    rid,result=execute(loop,"clean_data",args)
    loop.prepare_for_bound_upload()
    assert read_original_frame(loop,result['dataset'])['text'].isna().sum()==1
    projection={}
    snap=component_snapshot(loop,observed_projection=projection);host=snap.as_dict();req=host["requirements"][0]
    assert declared_product_ids(host, 'effect') and not declared_product_ids(host)
    from data_agent.config import get_config
    (get_config().sessions_resolved/loop.session_id/'partial-cleaning-original-observation.json').write_text(
        json.dumps({'result':result,'host':host},ensure_ascii=False,indent=2),encoding='utf-8')
    operation,=[row for row in projection.values() if row['kind']=='operation']
    assert operation['gap']['status']=='evidence_insufficient'
    assert any(origin.get('proposed_delivery',{}).get('kind')=='operation'
               and origin.get('products') for origin in req['obligation_origins'])
    effect=next(e for e in host["effects"] if e["receipt_id"]==rid)
    assert effect["object"]["name"]==result["dataset"] and effect["details"]["missing_handling"]["filled"]==1
    assert effect['completion_gap']['status']=='evidence_insufficient'
    assert effect['details']['missing_handling']['remaining']==1
    raw=encode({'schema': CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': [req['id']], 'parts': [{'kind': 'effect', 'ref': effect['id']}]}]})
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(raw).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="partial"
    assert "操作部分完成" in visible_text(body) and result["dataset"] in visible_text(body) and "text" in visible_text(body)


@pytest.mark.parametrize("fault",["filled","remaining","status","scope","before","child",
    "original_rows","stage_rows","rows_removed","boolean_count"])
def test_cleaning_actual_effect_rejects_mismatched_report_or_object(engine,monkeypatch,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"amount":[1.,None],"text":["a",None]}))
    args={"name":"orders","missing_strategy":"fill_mean"}
    _s1_register(loop,"均值清洗并保留新表",[_operation_spec("clean_data",args,["orders"])])
    rid,result=execute(loop,"clean_data",args)
    if fault=="child":
        loop.prepare_for_bound_upload()
        child=read_original_frame(loop,result["dataset"]);child["text"]=child["text"].fillna("changed")
        outcome=external_source_write(loop,result['dataset'],child)
        assert not str(outcome).startswith("Error:")
        assert read_original_frame(loop,result["dataset"])["text"].notna().all()
    original=_owner_data_agent_agent_operation_effects.load_receipt_result
    def changed(**kw):
        context,receipt,result,binding=original(**kw);result=deepcopy(result)
        if fault=="filled":result["missing_handling"]["filled"]=2
        elif fault=="remaining":result["missing_handling"]["remaining"]=0
        elif fault=="status":result["status"]="complete"
        elif fault=="scope":result["missing_handling"]["columns"].pop()
        elif fault=="before":result["missing_handling"]["columns"][0]["missing_before"]+=1
        elif fault=='original_rows':result['original_rows']+=1
        elif fault=='stage_rows':result['missing_handling']['rows_after_strategy']-=1
        elif fault=='rows_removed':result['rows_removed']+=1
        elif fault=='boolean_count':result['missing_handling']['filled']=True
        return context,receipt,result,binding
    monkeypatch.setattr(_owner_data_agent_agent_operation_effects,"load_receipt_result",changed)
    with pytest.raises(ValueError):_owner_data_agent_agent_operation_effects.resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)


def test_cleaning_partial_prior_answer_reuse_keeps_missing_gap(engine,tmp_path):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.publication_runtime import _NativeProductModel,NativeRewriteModel,published_refs
    from tests.support.review_observation import observed_turn
    from tests.support.slice3_publication import _joint_http_answer
    args={"name":"orders","missing_strategy":"fill_mean"}
    model=_NativeProductModel('加载附件将其命名为orders；对所选全部列按均值清洗并保留新表。',
        'orders','clean_data',args,[_operation_spec('clean_data',args,['orders'])], authorization_permissions='all')
    loop,original=_joint_http_answer(engine,tmp_path,model,['orders'],[pd.DataFrame({'amount':[1.,None],'text':['a',None]})],'partial_cleaning')
    _,cfg=engine;ref=loop.context.analysis_state.accepted_answers[-1]
    raw=(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
    eid,=published_refs(original,'effect')
    effect,=[e for e in original['source_snapshot']['effects'] if e['id']==eid]
    assert effect['details']['missing_handling']['filled']==1 and effect['details']['missing_handling']['remaining']==1
    assert effect['completion_gap']['status']=='evidence_insufficient'
    text_column,=[row for row in effect['details']['missing_handling']['columns'] if row['column']=='text']
    assert text_column['filled']==0 and text_column['missing_after']==1
    assert 'text' in visible_text(original['body']) and '部分完成' in original['body']
    with use_agent_context(loop.context):
        created=read_original_frame(loop,effect['object']['name'])
        assert created['amount'].tolist()==[1.,1.] and created['text'].isna().tolist()==[False,True]
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    rewrite=NativeRewriteModel();loop.client=loop.auxiliary_llm_client=rewrite
    result=observed_turn(loop,'展示并解释刚才清洗的新表，保留未完成项。')
    answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
    assert published_refs(answer,'effect')==[eid],result
    assert next(e for e in answer['source_snapshot']['effects'] if e['id']==eid)==effect
    assert 'text' in answer['body'] and '部分完成' in answer['body']
    assert any(o['status']!='answered' for o in answer['requirement_outcomes'])
    assert loop.context.analysis_state.tool_receipts==receipts
    assert read_answer(loop.session_id,ref)==original and (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw


def test_cleaning_nullable_integer_fraction_does_not_round_or_change_strategy(engine):
    from data_agent.tools.data_clean import clean_data
    loop,_=engine;frame=pd.DataFrame({"amount":pd.Series([1,2,None],dtype="Int64")})
    persist_original_data(loop,"orders",frame)
    result=json.loads(native_method_call(loop, 'clean_data', "orders",missing_strategy="fill_mean"))
    assert result["status"]=="partial" and result["missing_handling"]["filled"]==0
    assert "原列类型" in result["missing_handling"]["columns"][0]["reason"]
    assert read_original_frame(loop,result["dataset"]).equals(frame)


def test_cleaning_dedup_then_fill_counts_and_outlier_drop_are_distinct(engine):
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.support.rendered_text import has_record
    loop,_=engine;frame=pd.DataFrame({"amount":[1.,1.,1.,2.,3.,4.,1000.,None,None],"text":["a"]*6+[None,"b","b"]})
    persist_original_data(loop,"orders",frame)
    args={"name":"orders","deduplicate":True,"missing_strategy":"fill_mean","outlier_strategy":"drop"}
    _s1_register(loop,"按所选顺序清洗并保留新表",[_operation_spec("clean_data",args,["orders"])])
    rid,result=execute(loop,"clean_data",args);effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    loop.prepare_for_bound_upload()
    actual=read_original_frame(loop,result["dataset"])
    assert result["missing_handling"]["filled"]==1
    assert result["missing_handling"]["remaining"]==int(actual.isna().sum().sum())
    assert result["rows_removed"]==len(frame)-len(actual)
    assert effect['details']['row_audit']=={
        'original_rows':9,'rows_after_deduplicate':6,'duplicate_rows_removed':3,
        'rows_after_missing_strategy':6,'missing_rows_removed':0,'outlier_rows_removed':1,
        'final_rows':5,'rows_removed':4}
    assert len(actual)==5 and result['original_rows']==9 and result['missing_handling']['filled']==1
    assert effect["object"]["name"]==result["dataset"]
    snap=component_snapshot(loop);req=snap.as_dict()['requirements'][0]
    body,error=component_candidate(loop,snapshot=snap,sections=[{'requirement_ids':[req['id']],
        'parts':[{'kind':'effect','ref':effect['id']}]}])
    assert error is None
    for label,value in [('原始行数',9),('去重后行数',6),('去重删行',3),
        ('缺失处理后行数',6),('缺失删行',0),('异常处理删行',1),('最终行数',5),('总删行',4)]:
        assert has_record(body,{'项目':label,'实际值':value})
    paths=next(row['product_detail_paths'] for row in loop._accepted_answer['render_trace'] if row['kind']=='effect' and row['ref']==effect['id'])
    assert ['details','row_audit','original_rows'] in paths and ['details','missing_handling','filled'] in paths
    assert ['details','missing_handling','totals'] not in paths
    for path in paths:
        value=effect
        for key in path:value=value[key]


@pytest.mark.parametrize("strategy",["mark","cap","drop"])
def test_cleaning_iqr_modes_preserve_original_algorithm_and_truthful_rows(engine,strategy):
    from data_agent.tools.data_clean import clean_data
    loop,_=engine;frame=pd.DataFrame({"amount":[1.,2.,3.,4.,100.]})
    persist_original_data(loop,"orders",frame)
    result=json.loads(native_method_call(loop, 'clean_data', "orders",outlier_strategy=strategy))
    actual=read_original_frame(loop,result["dataset"])["amount"].tolist()
    assert actual==([1.,2.,3.,4.,7.] if strategy=="cap" else [1.,2.,3.,4.] if strategy=="drop" else frame["amount"].tolist())
    assert result["rows_removed"]==(1 if strategy=="drop" else 0) and result["status"]=="complete"
    assert result["missing_handling"]["filled"]==0


def test_cleaning_selected_scope_excludes_unrequested_missing_column(engine):
    from data_agent.tools.data_clean import clean_data
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"amount":[1.,None],"text":["a",None]}))
    result=json.loads(native_method_call(loop, 'clean_data', "orders",columns="amount",missing_strategy="fill_mean"))
    assert result["status"]=="complete" and result["missing_handling"]["remaining"]==0
    assert result["missing_handling"]["filled"]==1 and read_original_frame(loop,result["dataset"])["text"].isna().sum()==1


@pytest.mark.parametrize("kind,values,expected,failures,new_missing",[
    ("numeric",["1","bad",None],[1.,None,None],1,1),
    ("datetime",["2026-10-10","bad",None],["2026-10-10",None,None],1,1),
    ("bool",["yes","unknown",None],[True,"unknown",None],1,0),
    ("numeric_with_suffix",["1元","bad",None],[1.,"bad",None],1,0),
    ("category",["a","b",None],["a","b",None],0,0),
    ("percentage_to_float",["10%","20%",None],[.1,.2,None],0,0),
    ("date_int_to_datetime",[20261010,99999999,None],["2026-10-10",None,None],1,1),
])
def test_type_conversion_actual_values_and_audit_preserve_original_bad_value_policy(engine,kind,values,expected,failures,new_missing):
    from data_agent.tools.data_clean import apply_type_conversion
    loop,_=engine
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[], authorization_permissions='all')
    # nullable integer keeps the valid calendar code intact for this native format.
    frame=pd.DataFrame({"value":pd.Series(values,dtype="Int64") if kind=="date_int_to_datetime" else values})
    persist_original_data(loop,"orders",frame)
    result=json.loads(native_method_call(loop, 'apply_type_conversion', "orders",column="value",target_type=kind))
    actual=read_original_frame(loop,result["dataset"])["value"]
    if "datetime" in kind:
        actual=[v.strftime("%Y-%m-%d") if pd.notna(v) else None for v in actual]
    else:actual=[None if pd.isna(v) else v for v in actual]
    assert actual==expected
    row=result["conversion_audit"][0]
    assert row["original_missing"]==1 and row["conversion_failures"]==failures and row["new_missing"]==new_missing
    assert row["converted_values"]==2-failures
    assert result["status"]==("partial" if failures else "complete")
    if kind=="category":assert str(read_original_frame(loop,result["dataset"])["value"].dtype)=="category"
    assert read_original_frame(loop,"orders").equals(frame)


@pytest.mark.parametrize("error",[False,True])
def test_type_conversion_auto_audits_applied_and_retains_skipped_original_policy(engine,monkeypatch,error):
    import data_agent.tools.data_clean as tool
    loop,_=engine;frame=pd.DataFrame({"number":["1","2",None],"percent":["10%","20%",None],"suffix":["1元","2元",None],"flag":["yes","no",None],"label":["a","b",None]})
    persist_original_data(loop,"orders",frame)
    original=tool.apply_conversion
    def convert(series,kind):
        if error and kind=="numeric":raise ValueError("fixture original parser rejected")
        return original(series,kind)
    monkeypatch.setattr(tool,"apply_conversion",convert)
    args={"name":"orders","auto":True}
    _s1_register(loop,"应用已有自动转换策略",[_operation_spec("apply_type_conversion",args,["orders"])])
    rid,result=execute(loop,"apply_type_conversion",args)
    from data_agent.agent.operation_effects import resolve_operation_effect
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    audits={r["column"]:r for r in result["conversion_audit"]}
    assert set(audits)=={"number","percent","suffix","flag"}
    assert audits["number"]["conversion_failures"]==(2 if error else 0)
    assert audits["number"]["new_missing"]==0
    assert result["status"]==("partial" if error else "complete")
    assert result["skipped"]==[{"column":"label","suggested_type":"keep","reason":"文本类型，无需转换"}]
    assert bool(effect.get("completion_gap"))==error


@pytest.mark.parametrize("fault",["counts","kind","status","missing"])
def test_type_conversion_effect_rejects_audit_not_matching_actual_object(engine,monkeypatch,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"amount":["1","bad",None]}))
    args={"name":"orders","column":"amount","target_type":"numeric"}
    _s1_register(loop,"转换数值并保留真实新表",[_operation_spec("apply_type_conversion",args,["orders"])])
    rid,_=execute(loop,"apply_type_conversion",args);original=_owner_data_agent_agent_operation_effects.load_receipt_result
    def changed(**kw):
        context,receipt,result,binding=original(**kw);result=deepcopy(result)
        if fault=="counts":result["conversion_audit"][0]["converted_values"]=2
        elif fault=="kind":result["conversion_audit"][0]["to"]="category"
        elif fault=="status":result["status"]="complete"
        else:result["conversion_audit"][0]["new_missing"]=0
        return context,receipt,result,binding
    monkeypatch.setattr(_owner_data_agent_agent_operation_effects,"load_receipt_result",changed)
    with pytest.raises(ValueError):_owner_data_agent_agent_operation_effects.resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize("case",["filter","sort","aggregate","merge"])
def test_transform_structured_arguments_follow_public_priority_including_explicit_defaults(engine,case):
    from data_agent.tools.data_transform import transform_data
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"key":[1,2],"amount":[10.,20.]}))
    if case=="filter":
        result=json.loads(native_method_call(loop, 'transform_data', "orders","filter",params='{"condition":"amount > 0"}',condition="amount > 10"))
        assert read_original_frame(loop,result["dataset"])["amount"].tolist()==[20.]
    elif case=="sort":
        result=json.loads(native_method_call(loop, 'transform_data', "orders","sort",params='{"by":["amount"],"ascending":false}',ascending=True))
        assert read_original_frame(loop,result["dataset"])["amount"].tolist()==[10.,20.]
    elif case=="aggregate":
        result=json.loads(native_method_call(loop, 'transform_data', "orders","group_aggregate",params='{"group_by":["key"],"agg":{"amount":"sum"}}',group_by=["key"],aggregations=[{"column":"amount","functions":["mean"]}]))
        assert "amount_mean" in result["columns"] and "amount_sum" not in result["columns"]
    else:
        persist_original_data(loop,"second",pd.DataFrame({"key":[2,3],"extra":[100,200]}))
        result=json.loads(native_method_call(loop, 'transform_data', "orders","merge",params='{"other_name":"second","on":"key","how":"outer"}',merge_how="inner"))
        assert result["rows"]==1


@pytest.mark.parametrize("how,rows",[("inner",1),("left",2),("right",2),("outer",3)])
def test_transform_merge_all_methods_keep_both_actual_parent_versions(engine,how,rows):
    from data_agent.tools.data_transform import transform_data
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"key":[1,2],"amount":[10.,20.]}))
    persist_original_data(loop,"second",pd.DataFrame({"key":[2,3],"extra":[100,200]}))
    expected=[loop.context.workspace._publication_data_identity(n)["version_id"] for n in ["orders","second"]]
    result=json.loads(native_method_call(loop, 'transform_data', "orders","merge",other_name="second",merge_on="key",merge_how=how))
    assert result["rows"]==rows
    assert loop.context.workspace._publication_data_identity(result["dataset"])["parent_version_ids"]==expected


def test_transform_operation_goal_closes_without_fabricated_data_claim(engine):
    loop,_=engine;args={"name":"orders","operation":"filter","condition":"amount > 10"}
    _s1_register(loop,"只筛选并保留新表",[_operation_spec("transform_data",args,["orders"])])
    rid,result=execute(loop,"transform_data",args);host=component_snapshot(loop).as_dict();req=host["requirements"][0]
    assert declared_product_ids(host, 'effect') and not declared_product_ids(host) and not declared_delivery_gaps(loop)
    effect=next(e for e in host["effects"] if e["receipt_id"]==rid)
    assert effect["object"]["name"]==result["dataset"]


@pytest.mark.parametrize("wire",["structured","legacy"])
def test_transform_merge_effect_validates_both_sources_and_exact_parameters(engine,wire):
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,_=engine;persist_original_data(loop,"second",pd.DataFrame({"amount":[10,20],"extra":[100,200]}))
    args={"name":"orders","operation":"merge"}
    if wire=="legacy":args["params"]='{"other_name":"second","on":"amount","how":"left"}'
    else:args.update(other_name="second",merge_on="amount",merge_how="left")
    _s1_register(loop,"只合并并保留双来源新表",[_operation_spec("transform_data",args,["orders","second"])])
    rid,result=execute(loop,"transform_data",args);effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    assert set(effect["before"]["source_data_identities"])=={"orders","second"}
    assert all(n in effect["data_identities"] for n in ["orders","second",result["dataset"]])
    assert len(effect["object"]["identity"]["parent_version_ids"])==2
    req=component_snapshot(loop).as_dict()["requirements"][0]
    assert declared_product_ids(component_snapshot(loop).as_dict(), 'effect')=={effect['id']} and not declared_delivery_gaps(loop)


@pytest.mark.parametrize("operation,args,expected",[
    ("select",{"columns":["amount"]},["amount"]),
    ("rename",{"rename_mapping":{"amount":"value"}},["day","value"]),
    ("sort",{"sort_by":["amount"],"ascending":False},None),
    ("pivot",{"melt_id_vars":["day"],"melt_value_vars":["amount"]},["day","variable","value"]),
    ("pivot",{"pivot_index":"amount","pivot_columns":"day","pivot_values":"other"},None),
    ("resample",{"date_col":"day","freq":"W","resample_agg":{"amount":"sum"}},["day","amount"]),
])
def test_transform_remaining_modes_have_actual_operation_effect_and_original_values(engine,operation,args,expected):
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    if "pivot_values" in args:persist_original_data(loop,"orders",pd.DataFrame({"amount":[1,2],"day":["D1","D2"],"other":[10,20]}))
    args=dict(args,name="orders",operation=operation)
    _s1_register(loop,"只变换并保留真实新表",[_operation_spec("transform_data",args,["orders"])])
    rid,result=execute(loop,"transform_data",args);effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    if expected:assert result["columns"]==expected
    assert effect["object"]["name"]==result["dataset"]
    actual = read_original_frame(loop, result['dataset'])
    # Independent original values, in addition to shape/effect identity. The
    # native adapter's own replay cannot be this method's numerical oracle.
    if operation == 'select':
        assert actual['amount'].tolist() == [10.] * 6 + [20.] * 6
    elif operation == 'rename':
        assert actual['value'].tolist() == [10.] * 6 + [20.] * 6
        assert pd.to_datetime(actual['day']).dt.strftime('%Y-%m-%d').tolist() == [
            f'2026-09-{day:02}' for day in range(1, 13)]
    elif operation == 'sort':
        assert actual['amount'].tolist() == [20.] * 6 + [10.] * 6
    elif operation == 'pivot' and 'pivot_values' in args:
        assert actual['amount'].tolist() == [1, 2]
        assert actual.loc[0, 'D1'] == 10 and pd.isna(actual.loc[0, 'D2'])
        assert pd.isna(actual.loc[1, 'D1']) and actual.loc[1, 'D2'] == 20
    elif operation == 'pivot':
        assert actual['variable'].tolist() == ['amount'] * 12
        assert actual['value'].tolist() == [10.] * 6 + [20.] * 6
    elif operation == 'resample':
        assert actual['amount'].tolist() == [60., 120.]
        assert pd.to_datetime(actual['day']).dt.strftime('%Y-%m-%d').tolist() == ['2026-09-06', '2026-09-13']
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    if operation=="resample":assert sum(r["amount"] for r in result["measurement_records"])==180
    if operation=="pivot":assert any(c["basis_refs"][0]["result_path"]==["measurement_records"] for c in claims)


@pytest.mark.parametrize("raw",["[]","null","true","bad"])
def test_transform_invalid_legacy_json_is_structured_failure_without_new_object(engine,raw):
    from data_agent.tools.data_transform import transform_data
    loop,_=engine;before=loop.context.workspace._publication_source_identities()
    result=json.loads(native_method_call(loop, 'transform_data', "orders","filter",params=raw))
    assert result["error_type"]=="invalid_parameter" and loop.context.workspace._publication_source_identities()==before


def test_transform_self_merge_records_one_actual_source_identity(engine):
    from data_agent.tools.data_transform import transform_data
    loop,_=engine;result=json.loads(native_method_call(loop, 'transform_data', "orders","merge",other_name="orders",merge_on="day"))
    assert loop.context.workspace._publication_data_identity(result["dataset"])["parent_version_ids"]==[loop.context.workspace._publication_data_identity("orders")["version_id"]]


@pytest.mark.parametrize("fault",["parameters","source","operation","parent"])
def test_transform_facts_and_effect_use_same_closed_source_and_parameter_validation(engine,monkeypatch,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    loop,_=engine;args={"name":"orders","operation":"group_aggregate","group_by":["amount"],"aggregations":[{"column":"amount","functions":["sum"]}]}
    _s1_register(loop,"聚合并保留新表及原事实",[_operation_spec("transform_data",args,["orders"])])
    rid,result=execute(loop,"transform_data",args);original=native.load_receipt_result
    def changed(**kw):
        context,receipt,result,binding=original(**kw);result=deepcopy(result);binding=deepcopy(binding)
        if fault=="parameters":result["parameters"]["agg"]={"amount":["mean"]}
        elif fault=="source":result["source_datasets"]=["second"]
        elif fault=="operation":result["operation"]="filter"
        else:binding["data_identities"][result["dataset"]]["parent_version_ids"]=["wrong"]
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    monkeypatch.setattr(_owner_data_agent_agent_operation_effects,"load_receipt_result",changed)
    for resolver in [native.resolve_native_products,_owner_data_agent_agent_operation_effects.resolve_operation_effect]:
        with pytest.raises(ValueError):resolver(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize("method,expected",[("count",[1,0,1]),("size",[2,2,1])])
def test_transform_legacy_count_and_size_match_structured_nonmissing_or_rows(engine,method,expected):
    from data_agent.tools.data_transform import transform_data
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"group":["A","A","B","B","C"],"amount":[1.,None,None,None,100.]}))
    old=json.loads(native_method_call(loop, 'transform_data', "orders","group_aggregate",params=json.dumps({"group_by":["group"],"agg_func":method,"agg_col":"amount"})))
    new=json.loads(native_method_call(loop, 'transform_data', "orders","group_aggregate",group_by=["group"],aggregations=[{"column":"amount","functions":[method]}]))
    old_values=[r["count"] for r in old["measurement_records"]]
    assert old_values==expected==[r["amount_"+method] for r in new["measurement_records"]]


def test_transform_legacy_count_without_column_refuses_implicit_rows(engine):
    from data_agent.tools.data_transform import transform_data
    loop,_=engine;before=loop.context.workspace._publication_source_identities()
    result=json.loads(native_method_call(loop, 'transform_data', "orders","group_aggregate",params='{"group_by":["amount"],"agg_func":"count"}'))
    assert "error" in result and "size" in result["error"] and "列" in result["error"]
    assert loop.context.workspace._publication_source_identities()==before


@pytest.mark.parametrize("wire",["structured","legacy","default","multiple"])
def test_transform_resample_empty_missing_zero_and_bad_dates_are_distinct(engine,wire):
    from data_agent.tools.data_transform import transform_data
    loop,_=engine;persist_original_data(loop,"orders",pd.DataFrame({"day":["2026-10-01","2026-10-01","2026-10-03","2026-10-04","bad",None],"amount":[1.,None,None,0.,100.,200.]}))
    args={"name":"orders","operation":"resample"}
    if wire=="legacy":args["params"]='{"date_col":"day","freq":"D","agg":{"amount":"sum"}}'
    else:args.update(date_col="day",freq="D")
    if wire=="structured":args["resample_agg"]={"amount":"sum"}
    if wire=="multiple":args["params"]='{"agg":{"amount":["sum","count","size"]}}'
    result=json.loads(native_method_call(loop, 'transform_data', **args));metric="amount_sum" if wire=="multiple" else "amount"
    assert [r[metric] for r in result["measurement_records"]]==[1.,None,None,0.]
    assert result["resample_audit"]=={"source_rows":6,"effective_rows":4,"excluded_rows":2,"missing_date_rows":1,"invalid_date_rows":1,
        "method":{"date_column":"day","frequency":"D","aggregation":{"amount":["sum","count","size"] if wire=="multiple" else "sum"}}}
    assert result["status"]=="partial" and result["rows"]==4
    if wire=="multiple":
        assert [r["amount_count"] for r in result["measurement_records"]]==[1,0,0,1]
        assert [r["amount_size"] for r in result["measurement_records"]]==[2,0,1,1]


def _partial_resample_original():
    return {'kind':'table','scope':{'datasets':['orders'],
        'parameters':{'transform_operation':'resample','transform_parameters':{
            'date_col':'day','freq':'D','agg':{'amount':'sum'}},'transform_output':'measurement_records'}}}


@pytest.mark.parametrize("delivery",["operation","table"])
def test_transform_resample_partial_effect_and_fact_keep_original_known_results(engine,delivery,tmp_path):
    import hashlib
    from data_agent.agent.publication.source_archives import _receipt_bound_metadata_current
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.request_requirements import selected_business_owners, business_receipt_current
    from data_agent.agent.publication.service import PublicationService
    from tests.test_native_business_contracts import seed
    from tests.support.audit_return import document
    loop,cfg=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':['2026-10-01','2026-10-03','bad'],'amount':[1.,None,100.]}))
    loop.context.workspace.persist_dataset(loop.session_id,'orders');seed(loop)
    original='按日重采样并交付原范围结果'
    args={'name':'orders','operation':'resample','date_col':'day','freq':'D','resample_agg':{'amount':'sum'}}
    root=native_operation_request(loop,original,['transform_data'],proposed=[
        ToolCall('partial-resample','transform_data',args)])
    from tests.support.plan_inputs import declare_goal_deliveries
    original_table=_partial_resample_original()
    declare_goal_deliveries(loop,[(root['id'],original_table['kind'],original_table['scope'])])
    rid,result=native_tool_receipt(loop,'automatic','transform_data',args)
    state=loop.context.analysis_state;scope=loop.context.workspace_scope
    _save_native_case_observation(tmp_path,loop,'resample-dispatch',original=original,root=root,
        receipt_id=rid,result=result,receipts=state.tool_receipts,
        scope={'phase':scope.phase,'allowed_datasets':sorted(scope.allowed_datasets)})
    assert rid and result['status']=='partial',result
    receipt=next(r for r in state.tool_receipts if r['id']==rid)
    assert scope.phase=='execution' and scope.allowed_datasets==frozenset({'orders'})
    from data_agent.agent.publication.facts import load_execution_binding
    assert load_execution_binding(loop.context,receipt)['method']=='transform_data'
    assert 'exploration_only' not in receipt and receipt['request_requirement_id']==root['id']
    assert root['id'] in receipt['requirement_ids'] and state.active_business_requirement_id==root['id']
    assert set(selected_business_owners(state,loop.context.turn_requirement_ids))=={root['id']}
    assert business_receipt_current(state,receipt)
    raw=(cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
    assert receipt['detail_ref']['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest() and json.loads(raw)==result
    parent=loop.context.workspace._publication_data_identity('orders');child=loop.context.workspace._publication_data_identity(result['dataset'])
    assert receipt['operation_binding']['source_data_identities']=={'orders':parent}
    assert receipt['data_identities']=={'orders':parent,result['dataset']:child}
    assert child['parent_version_ids']==[parent['version_id']] and child['source_origins']==parent['source_origins']
    metadata_current=_receipt_bound_metadata_current(loop.context,result['dataset'],child,metadata_selection=None)
    _save_native_case_observation(tmp_path,loop,'resample-metadata',parent_identity=parent,
        child_identity=child,metadata_current=metadata_current)
    assert metadata_current
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    assert effect['details']['resample_audit']=={'source_rows':3,'effective_rows':2,'excluded_rows':1,'missing_date_rows':0,'invalid_date_rows':1,
        'method':{'date_column':'day','frequency':'D','aggregation':{'amount':'sum'}}}
    assert effect['completion_gap']['status']=='evidence_insufficient'
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    table=next(c for c in claims if c['basis_refs'][0]['result_path']==['measurement_records'])
    assert [r['amount'] for r in table['value']]==[1.,None,None] and table['target']['completion_gap']==effect['completion_gap']
    collected=collect_products(state,loop.session_id,receipt_ids={rid})
    _save_native_case_observation(tmp_path,loop,'resample-collected',native_table=table,
        native_effect=effect,collected={'claims':collected[0],'artifacts':collected[1],
            'gaps':collected[2],'identities':collected[3],'effects':collected[4]})
    assert table['id'] in {c['id'] for c in collected[0]} and not collected[2]
    host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    _save_native_case_observation(tmp_path,loop,'resample-host',host=host.as_dict())
    req=next(r for r in host.as_dict()['requirements'] if r['id']==root['id'])
    # A genuine unconfirmed root exposes the actual selected partial products
    # without allowing a semantic vote to promote their method completeness.
    assert table['id'] in req['product_claim_ids'] and effect['id'] in req['product_effect_ids']
    from data_agent.agent.request_requirements import business_delivery_proposals
    assert business_delivery_proposals(next(r for r in state.answer_requirements if r['id']==root['id']))[0]['scope']==original_table['scope']
    audits=[]
    def review(request):
        audits.append(request)
        from tests.support.audit_return import bind
        # An erroneous whole-request accept cannot make this incomplete
        # method a proof of the excluded original rows.
        return bind(request,document(request,[{'part_id':part['part_id'],'disposition':'accept',
            'reason':'Adversarial whole-range acceptance without complete product support.'}
            for part in request['parts']]))
    # The original source/method assertions now run on the actual host
    # products, rather than living in an unreachable old coverage callback.
    tables=[c for c in host.as_dict()['claims'] if c['target'].get('tool')=='transform_data'
        and c['target'].get('business_product',{}).get('parameters',{}).get('transform_output')=='measurement_records']
    assert len(tables)==1 and [r['amount'] for r in tables[0]['value']]==[1.,None,None]
    assert tables[0]['target']['completion_gap']['status']=='evidence_insufficient'
    assert req.get('request_root') and req['source_request']==original
    if delivery=='operation':
        assert effect['action']=='transform_data' and effect['arguments']=={
            'name':'orders','operation':'resample','save_as':'',
            'params':'{"agg":{"amount":"sum"},"date_col":"day","freq":"D"}'}
        assert effect['details']['resample_audit']['invalid_date_rows']==1
        assert effect['completion_gap']['status']=='evidence_insufficient'
    parts=[{'kind':'claim','ref':table['id']}]
    if delivery=='operation':parts.insert(0,{'kind':'effect','ref':effect['id']})
    proposal=encode({'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[root['id']],'parts':parts}]})
    selected={('claim',table['id']):[root['id']]}
    if delivery=='operation':selected[('effect',effect['id'])]=[root['id']]
    answer=compose_component(PublicationService(host,auditor=review),
        sections=_component_json.loads(proposal).get('sections', []),selected=selected).as_dict()
    _save_native_case_observation(tmp_path,loop,'published-answer',answer=answer,review_inputs=audits)
    assert len(audits)==1 and answer['audit_status']=='incomplete'
    assert any(issue['code']=='audit_obligation_result' for issue in answer['issues'])
    assert {o['status'] for o in answer['requirement_outcomes']}=={'partial'}
    assert next(c for c in answer['source_snapshot']['claims'] if c['id']==table['id'])['value']==table['value']
    assert any(t['kind']=='claim' and t.get('ref')==table['id'] and t['disposition']=='accepted' for t in answer['render_trace'])
    if delivery=='operation':assert any(t['kind']=='effect' and t.get('ref')==effect['id'] and t['disposition']=='accepted' for t in answer['render_trace'])
    from tests.support.rendered_text import has_record
    assert all(has_record(answer['body'],{'day':'2026-10-0'+str(day)+'T00:00:00.000','amount':value})
        for day,value in [(1,1.),(2,None),(3,None)])
    assert '部分完成' in visible_text(answer['body'])
    assert loop.context.workspace_scope==scope


def test_resample_metadata_and_derived_reads_require_the_actual_business_scope(engine):
    from data_agent.agent.publication.source_archives import _receipt_bound_metadata_current
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.products import collect_products
    from tests.support.execution_authorization import FixedAuthorizationClient
    from tests.support.publication_runtime import kernel_request_frame
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':['2026-10-01','2026-10-03','bad'],'amount':[1.,None,100.]}))
    _s1_register(loop,'按日重采样并交付原范围结果',[{'kind':'table','scope':{'datasets':['orders']}}])
    rid,result=execute(loop,'transform_data',{'name':'orders','operation':'resample','date_col':'day','freq':'D','resample_agg':{'amount':'sum'}})
    state=loop.context.analysis_state;owner=state.active_business_requirement_id
    assert owner and rid and result['resample_audit']['excluded_rows']==result['resample_audit']['invalid_date_rows']==1
    child=result['dataset'];identity=loop.context.workspace._publication_data_identity(child)
    assert list(read_original_frame(loop,child)['amount'].isna())==[False,True,True]
    assert _receipt_bound_metadata_current(loop.context,child,identity,metadata_selection=None)
    assert loop.context.workspace.get(child) is None
    native_operation_request(loop,'独立业务只预览orders，不能读取原业务的派生对象。',['preview_data'])
    author=FixedAuthorizationClient(permitted='all',business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['inspection'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['orders']],
        'operations':['inspection'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]})
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('original-only','preview_data',{'name':'orders','n':1})])
    actual,preview=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':1})
    assert actual and preview['observation']['source_rows']==3 and state.active_business_requirement_id!=owner
    with pytest.raises(ContractError):require_tool_permission(loop,'preview_data',{'name':child,'n':1})
    assert not _receipt_bound_metadata_current(loop.context,child,identity,metadata_selection=None)
    assert loop.context.workspace.get(child) is None and len(author.requests)==1
    claims,_,gaps,_,effects=collect_products(state,loop.session_id,receipt_ids={rid})
    # A per-call read grant and qualified historical products have separate owners.
    # This new business cannot read the child; the actual old products keep their
    # original business provenance and cannot be consumed as this root's facts.
    assert any(c['basis_refs'][0]['receipt_id']==rid for c in claims)
    from data_agent.agent.publication.snapshots import snapshot_for_turn
    host=snapshot_for_turn(loop).as_dict()
    current=next(r for r in host['requirements'] if r.get('source_turn')==loop._active_request_frame.request_id)
    assert not set(current['claim_ids']+current.get('product_claim_ids',[])) & {c['id'] for c in claims}
    assert any(e['receipt_id']==rid for e in effects)


@pytest.mark.parametrize("fault",["count","status","frequency","aggregation","output_rows"])
def test_transform_resample_tampered_scope_is_rejected_for_facts_and_effects(engine,monkeypatch,fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    loop,_=engine;args={"name":"orders","operation":"resample","date_col":"day","freq":"W"}
    _s1_register(loop,"重采样保留实际范围",[_operation_spec("transform_data",args,["orders"])])
    rid,result=execute(loop,"transform_data",args);original=native.load_receipt_result
    def changed(**kw):
        context,receipt,result,binding=original(**kw);result=deepcopy(result)
        if fault=="count":result["resample_audit"]["excluded_rows"]+=1
        elif fault=='frequency':result['resample_audit']['method']['frequency']='D'
        elif fault=='aggregation':result['resample_audit']['method']['aggregation']['amount']='mean'
        elif fault=='output_rows':result['rows']+=1
        else:result["status"]="partial"
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    monkeypatch.setattr(_owner_data_agent_agent_operation_effects,"load_receipt_result",changed)
    for resolver in [native.resolve_native_products,_owner_data_agent_agent_operation_effects.resolve_operation_effect]:
        with pytest.raises(ValueError):resolver(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize("method,expected",[("sum",4.),("mean",2.),("count",2),("size",3),("nunique",2),("min",1.),("max",3.),("median",2.),("std",2**.5)])
def test_transform_all_public_aggregations_have_independent_actual_values(method,expected):
    from data_agent.tools.data_transform import _transform_parameters,_transform_result
    source=pd.DataFrame({"group":["A"]*3,"amount":[1.,3.,None]})
    args={'name':'orders','operation':'group_aggregate','group_by':['group'],
        'aggregations':[{'column':'amount','functions':[method]}]}
    result,_,_=_transform_result(source,'group_aggregate',_transform_parameters(args))
    assert result.iloc[0]['amount_'+method]==pytest.approx(expected)
    assert source['amount'].tolist()[:2]==[1.,3.] and pd.isna(source['amount'].iloc[2])


@pytest.mark.parametrize("freq,days,values",[("D",["2026-10-01","2026-10-02"],[1.,3.]),("W",["2026-10-04"],[4.]),("ME",["2026-10-31"],[4.]),("QE",["2026-12-31"],[4.]),("YE",["2026-12-31"],[4.]),
    (None,["2026-10-04"],[4.]),("M",["2026-10-31"],[4.]),("Q",["2026-12-31"],[4.]),("Y",["2026-12-31"],[4.])])
def test_transform_all_public_resample_frequencies_preserve_sum_and_bucket_identity(freq,days,values):
    from data_agent.tools.data_transform import _transform_parameters,_transform_result
    source=pd.DataFrame({'day':['2026-10-01','2026-10-02'],'amount':[1.,3.]})
    args={'name':'orders','operation':'resample','date_col':'day','freq':freq,'resample_agg':{'amount':'sum'}}
    result,_,audit=_transform_result(source,'resample',_transform_parameters(args))
    assert result['day'].dt.strftime('%Y-%m-%d').tolist()==days
    assert result['amount'].tolist()==values
    assert audit['excluded_rows']==0 and audit['effective_rows']==audit['source_rows']==2
    assert audit['method']=={'date_column':'day','frequency':{None:'W','M':'ME','Q':'QE','Y':'YE'}.get(freq,freq),
        'aggregation':{'amount':'sum'}}
    assert len(result)==len(days)


class _PartialResampleViewReview:
    """Frozen public table/None/gap oracle, separate from the typed main."""

    def __init__(self, original, current, *, answer_id=None):
        self.original, self.current = original, current
        self.answer_id=answer_id
        self.audit_requests, self.authorization_requests = [], []

    def verify_saved_product(self, answer):
        retained={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
        table,=[c for c in answer['source_snapshot']['claims'] if c['id'] in retained
            and c['target'].get('business_product',{}).get('parameters',{}).get('transform_output')=='measurement_records']
        assert [row['amount'] for row in table['value']]==[1.,None,None]
        assert [row['day'][:10] for row in table['value']]==['2026-10-01','2026-10-02','2026-10-03']
        assert table['target']['completion_gap']['status']=='evidence_insufficient'

    def _decisions(self, request):
        assert 'current_use_views' not in json.dumps(request, ensure_ascii=False)
        tables = [c for c in request['claims'] if c['dataset']=='orders'
                  and c['label']=='transform_data：measurement_records']
        assert len(tables) == 1
        table = tables[0]
        assert [r['amount'] for r in table['value']] == [1., None, None]
        assert [r['day'][:10] for r in table['value']] == ['2026-10-01', '2026-10-02', '2026-10-03']
        assert table['range']['parameters']=={'agg':{'amount':'sum'},'date_col':'day','freq':'D'}
        assert len(set(table['source_versions']))==2
        assert any('1 条日期缺失或无法解析的记录已排除，原请求范围未完整覆盖' in text
                   for text in table['limitations'])
        if self.current==self.original:
            audit,=[c for c in request['claims'] if c['dataset']=='orders' and c['label']=='transform_data：resample_audit']
            assert audit['value']=={'source_rows':3,'effective_rows':2,'excluded_rows':1,
                                  'invalid_date_rows':1,'missing_date_rows':0,
                                  'method':{'date_column':'day','frequency':'D','aggregation':{'amount':'sum'}}}
        decisions = []
        for slot,part in request['parts'].items():
            if part['kind'] == 'style':
                assert part['style']['style'] == 'plain' and part['style']['scope'] == 'turn'
                decisions.append({'part_id': slot, 'disposition': 'accept',
                    'reason': 'The public original table and missing cells remain; only plain presentation changes.',
                    'evidence_refs': [table['id']]})
                continue
            if part.get('purpose')=='business_obligation':
                assert part['text']==self.original and part['scope']['business_obligation']==_partial_resample_original()
                decisions.append({'part_id':slot,'disposition':'accept','reason':'The original explicitly requests this daily table, without asserting all dates were usable.'})
                continue
            assert part['kind']=='request' and part['text'] in {self.original,self.current}, part
            selected={request['products'][key]['source'] for key in part['products']
                if request['products'][key]['kind']=='claim'}
            text = part['text']
            if 'orders的amount合计' in text:
                # The retained table answers the rewrite prefix, not the new
                # original-table sum. It must remain selected for that prefix.
                assert selected=={table['id']} and part['scope']['necessary_scope']['results'][0]['scope']=={
                    'datasets':['orders'],'metrics':['amount'],'quantity':'sum'},part
            else:
                assert table['id'] in selected, part
            if text == self.original:
                checks = [{'source': {'start': 0, 'end': len(text)}, 'kind': 'result', 'outcome': 'missing',
                    'support_refs': [table['id']],
                    'reason': 'The original resample has an actual excluded invalid date; known cells stay partial.'}]
            elif 'orders的amount合计' in text:
                start = text.index('orders的amount合计')
                prefix = text.index('；')
                checks = [
                    {'source': {'start': 0, 'end': prefix}, 'kind': 'presentation', 'outcome': 'satisfied',
                     'support_refs': [table['id']], 'reason': 'The exact partial resample table remains visible.'},
                    {'source': {'start': start, 'end': start + len('orders的amount合计')}, 'kind': 'result', 'outcome': 'missing',
                     'support_refs': [table['id']], 'reason': 'A resample table does not publish the requested original orders amount sum.'}]
            else:
                checks = [{'source': {'start': 0, 'end': len(text)}, 'kind': 'presentation', 'outcome': 'satisfied',
                    'support_refs': [table['id']], 'reason': 'Exact original values, None and incomplete scope remain in the public baseline.'}]
            missing = any(c['outcome'] == 'missing' for c in checks)
            decisions.append({'part_id': slot, 'disposition': 'reject' if missing else 'accept',
                'reason': ('Original three-row scope excludes one invalid date; known values remain partial, never complete.'
                           if missing else 'The selected presentation preserves original values and limitations.'),
                'evidence_refs': [table['id']], 'obligation_checks': checks})
        return decisions

    def chat_once(self, messages, system='', response_format=None, **kwargs):
        assert response_format == {'type': 'json_object'}
        return self.chat(messages, system=system, **kwargs)
    def chat(self, messages, system='', tools=None, **kwargs):
        from tests.support.execution_authorization import is_authorization_request, authorization_response
        from tests.support.audit_return import document, response
        request = decode_review_request(messages)
        if is_authorization_request(tools):
            self.authorization_requests.append(deepcopy(request))
            if self.answer_id is not None:
                assert request['proposed_rewrite']['answer_ref']['answer_id']==self.answer_id
            return authorization_response(request, permitted=(),answer_id=self.answer_id)
        assert is_publication_review(system)
        self.audit_requests.append(deepcopy(request))
        return response(document(request, self._decisions(request)))


def test_actual_partial_resample_rewrite_keeps_original_gap_and_uncovered_need(engine, monkeypatch, tmp_path):
    """Three dependent real stages; unavailable predecessors never become PASS."""
    from tests.test_filter_scope_proof import (_ProductViewEvidence, _LiteralProductViewMain,
        _publish_real_product_view, _confirm_real_product_scope)
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication import runtime, requirements, deliveries
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent import artifact_refs
    from data_agent.session.history import load_canonical_history
    loop, cfg = engine
    observations = _ProductViewEvidence(tmp_path, loop.session_id)
    observations.delegate(monkeypatch)
    stages = ['durable_real_partial_baseline', 'pure_typed_rewrite_of_partial', 'real_new_need_stays_uncovered']
    completed = []
    original = '按日重采样并交付原范围结果'
    try:
        persist_original_data(loop,'orders', pd.DataFrame({'day': ['2026-10-01', '2026-10-03', 'bad'],
                                                        'amount': [1., None, 100.]}))
        loop.context.workspace.persist_dataset(loop.session_id, 'orders')
        seed(loop)
        args = {'name': 'orders', 'operation': 'resample', 'date_col': 'day', 'freq': 'D', 'resample_agg': {'amount': 'sum'}}
        start_args={'datasets':['orders'],'obligations':[_partial_resample_original()]}
        root = native_operation_request(loop, original, ['start_analysis', 'transform_data'],proposed=[
            ToolCall('partial-start','start_analysis',start_args),
            ToolCall('partial-resample','transform_data',args)])
        started, result = native_tool_receipt(loop, 'automatic', 'start_analysis', start_args)
        observations.save('partial-real-business', receipt_id=started, result=result, root=root)
        assert started and result['status'] == 'started'
        receipt_id, result = native_tool_receipt(loop, 'automatic', 'transform_data', args)
        state = loop.context.analysis_state
        scope = loop.context.workspace_scope
        receipt = next(r for r in state.tool_receipts if r['id'] == receipt_id)
        observations.save('partial-real-native-result', receipt=receipt, result=result,
                          workspace_scope=vars(scope), source_identity=loop.context.workspace._publication_data_identity('orders'))
        assert receipt_id and result['status'] == 'partial'
        assert scope.phase == 'execution' and scope.allowed_datasets == frozenset({'orders'})
        from data_agent.agent.publication.facts import load_execution_binding
        assert load_execution_binding(loop.context,receipt)['method']=='transform_data' and 'exploration_only' not in receipt
        assert receipt['request_requirement_id'] == root['id'] == state.active_business_requirement_id
        assert receipt['operation_binding']['source_data_identities'] == {'orders': loop.context.workspace._publication_data_identity('orders')}
        assert result['resample_audit'] == {'source_rows': 3, 'effective_rows': 2, 'excluded_rows': 1,
                                           'missing_date_rows': 0, 'invalid_date_rows': 1,
                                           'method':{'date_column':'day','frequency':'D','aggregation':{'amount':'sum'}}}
        assert [row['amount'] for row in result['measurement_records']] == [1., None, None]
        native_claims = resolve_native_products(session_id=loop.session_id, receipt_id=receipt_id)[0]
        table = next(c for c in native_claims if c['basis_refs'][0]['result_path'] == ['measurement_records'])
        effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt_id)
        assert table['target']['completion_gap'] == effect['completion_gap']
        assert table['target']['completion_gap']['status'] == 'evidence_insufficient'
        assert table['target']['completion_gap']['status']=='evidence_insufficient'
        observations.save('real-partial-method-gap-preserved',actual_completion_gap=table['target']['completion_gap'])
        reviewer = _PartialResampleViewReview(original, original)
        original_ref, first, first_raw = _publish_real_product_view(loop, cfg,
            _LiteralProductViewMain(table=True), reviewer, observations)
        original_outcome = next(o for o in first['requirement_outcomes'] if o['requirement_id'] == root['id'])
        assert original_outcome['status'] == 'partial'
        assert [row['amount'] for row in next(c for c in first['source_snapshot']['claims'] if c['id'] == table['id'])['value']] == [1., None, None]
        from data_agent.agent.publication.answer_source import accepted_product_detail_paths
        shown=accepted_product_detail_paths(first,'claim',table['id'])
        assert ['target','resample_audit','excluded_rows'] in shown
        assert ['target','resample_audit','method','frequency'] in shown
        assert ['target','resample_output_rows'] in shown
        assert ['target','resample_audit'] not in shown
        for path in shown:
            item=table
            for key in path:item=item[key]
        from data_agent.agent.publication.renderer import Renderer
        allowed=[['target','resample_audit','method','frequency']]
        scoped=Renderer(product_detail_paths={table['id']:allowed});scoped.bind_products([table])
        scoped.add_claim(table,context=[table],part_id='method_metadata_component',ref=table['id'],requirement_ids=[root['id']])
        assert '1 条日期缺失或无法解析的记录已排除' not in scoped.body
        assert '部分日期记录已排除' in scoped.body
        assert ['target','resample_audit','excluded_rows'] not in scoped.displayed_detail_paths(table)
        # Qualify the independent author against its real public input, without
        # an extra production review or any hidden source counters.
        bad_requests = []
        for fault in ('zero_for_none', 'missing_row', 'removed_gap'):
            actual = deepcopy(reviewer.audit_requests[0])
            actual_table = next(c for c in actual['claims'] if c['label']=='transform_data：measurement_records')
            if fault == 'zero_for_none': actual_table['value'][1]['amount'] = 0.
            elif fault == 'missing_row': actual_table['value'].pop()
            else: actual_table['limitations']=[text for text in actual_table['limitations'] if '原请求范围未完整覆盖' not in text]
            with pytest.raises((AssertionError, KeyError)) as refused:
                reviewer._decisions(actual)
            bad_requests.append({'fault': fault, 'refusal': str(refused.value)})
        observations.save('partial-author-sensitivity', challenges=bad_requests)
        completed.append(stages[0])

        text = '仅用简明表达改写原重采样结果，保留原缺口和未知。'
        native_operation_request(loop, text, [])
        # Runtime turn and canonical message identities are separate in normal
        # entry. The kernel must not accidentally make them interchangeable.
        loop._publication_turn_id='turn_'+__import__('uuid').uuid4().hex
        before_receipts = deepcopy(state.tool_receipts)
        main = _LiteralProductViewMain(baseline_answer_id=original_ref['answer_id'])
        reviewer = _PartialResampleViewReview(original, text,answer_id=original_ref['answer_id'])
        selector_marker = len(observations.events)
        _, second, _ = _publish_real_product_view(loop, cfg, main, reviewer, observations)
        from tests.test_filter_scope_proof import _assert_selected_metadata_cleanup
        _assert_selected_metadata_cleanup(observations.events[selector_marker:])
        assert any(e['stage'] == 'ordinary-submit-cannot-borrow-sealed-reference' for e in observations.events[selector_marker:]), 'The pure rewrite must test unselected historical refs; business-selected normal products are a different case.'
        assert any(e['stage'] == 'postaccept-registered-metadata-owner' for e in observations.events[selector_marker:])
        kept = next(o for o in second['requirement_outcomes'] if o['requirement_id'] == root['id'])
        assert kept == original_outcome, 'The original partial status and exact reason must survive the style request.'
        styles = [r for r in second['source_snapshot']['requirements'] if r.get('answer_style')]
        assert len(styles) == 1
        assert next(o for o in second['requirement_outcomes'] if o['requirement_id'] == styles[0]['id'])['status'] == 'answered'
        assert state.tool_receipts == before_receipts
        assert accepted_answer_owner.read_answer(loop.session_id, original_ref) == first
        assert (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes() == first_raw
        completed.append(stages[1])

        text = '简明改写原重采样结果；另需orders的amount合计，本轮仍未计算。'
        current_root = native_operation_request(loop, text, ['continue_analysis', 'ask_user_question'])
        from tests.support.publication_runtime import kernel_request_frame
        original_source=loop._publication_request_source['message_ref']
        sum_scope={'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}
        proposal={'results':[{'source_ref':original_source,'meaning':'本原请求明确要求的原范围结果','scope':sum_scope}],
                  'explicit_limit_refs':[original_source]}
        from data_agent.agent.publication.answer_source import build_view
        view=json.loads(_publication_owner.publication_prompt(loop).split('</accepted_answer_contract>\n',1)[1])
        answer_slot,=[slot for slot,identity in view['answer_slots'].items() if identity==original_ref['answer_id']]
        original_public=build_view(first,'turn')[0]
        read_args={'path':original_ref['path'],'expected_sha256':original_ref['sha256'].removeprefix('sha256:'),
                   'view':'accepted_answer','source_answer':answer_slot,'scope':'turn','offset':0,'max_chars':2000}
        from tests.support.execution_authorization import authorize_existing_request
        authorize_existing_request(loop,permitted=('continue_analysis','ask_user_question','read_file'),
            answer_refs=[{'answer_ref':original_ref['answer_id'],'product_refs':None}],
            proposed=[ToolCall('authored-historical-read','read_file',read_args)])
        kernel_request_frame(loop,['continue_analysis','ask_user_question','read_file'],proposed=[
            ToolCall('partial-continue','continue_analysis',{}),
            ToolCall('partial-new-sum-scope','ask_user_question',{'necessary_scope':json.dumps(proposal,ensure_ascii=False)}),
            *[ToolCall('partial-original-read-'+str(offset),'read_file',{**read_args,'offset':offset})
              for offset in range(0,len(encode(original_public)),2000)]])
        continued, result = native_tool_receipt(loop, 'automatic', 'continue_analysis', {})
        assert continued and result['status'] == 'continued',result
        assert current_root['business_requirement_id'] == root['id'] and current_root['id'] != root['id']
        selected = _confirm_real_product_scope(loop, {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}, observations)
        need, = selected['necessary_deliveries']
        assert selected['source_data_identities']['orders'] == receipt['operation_binding']['source_data_identities']['orders']
        pages=[]
        while True:
            read_id,page=native_tool_receipt(loop,'automatic','read_file',read_args)
            assert read_id and page['schema_version']=='accepted_answer_source_page.v1',page
            pages.append(page)
            if page['next_offset'] is None:break
            read_args={**read_args,'offset':page['next_offset']}
        assert json.loads(''.join(page['content'] for page in pages))==original_public
        assert original_public['answer_id']==first['answer_id'] and original_public['body']==first['body']
        assert accepted_answer_owner.read_answer(loop.session_id,original_ref)==first
        observations.save('actual-complete-original-read-for-normal-B',pages=pages)
        traces = {'projection': [], 'binding': [], 'trust': [], 'uses': []}
        actual_projection = deliveries.project_deliveries
        actual_binding = _owner_data_agent_agent_publication_snapshots.bind_requirements
        actual_trust = _owner_data_agent_agent_publication_source_archives.trust_delivery_gap
        actual_uses = requirements.project_current_uses

        def project_actual(actual_requirements, claims, artifacts=(), **kwargs):
            result = actual_projection(actual_requirements, claims, artifacts, **kwargs)
            if any(r['id'] == current_root['id'] for r in actual_requirements):
                observed = {'requirements': deepcopy(actual_requirements), 'claims': deepcopy(claims), 'result': deepcopy(result)}
                traces['projection'].append(observed)
                observations.save('actual-uncovered-need-projection', **observed)
            return result

        def bind_actual(actual_state, claims, artifacts=(), **kwargs):
            result = actual_binding(actual_state, claims, artifacts, **kwargs)
            observed = {'requirements': deepcopy(actual_state.answer_requirements), 'claims': deepcopy(claims),
                        'source_answer_ids': sorted((kwargs.get('source_answers') or {})), 'bindings': deepcopy(result)}
            traces['binding'].append(observed)
            observations.save('actual-uncovered-need-binding', **observed)
            return result

        def trust_actual(actual_state, delivery, *args, **kwargs):
            result = actual_trust(actual_state, delivery, *args, **kwargs)
            if delivery.get('id') == need['id']:
                traces['trust'].append({'delivery': deepcopy(delivery), 'gap': deepcopy(result)})
                observations.save('actual-uncovered-need-source-trust', delivery=delivery, gap=result)
            return result

        def uses_actual(actual_state, bindings, projection):
            result = actual_uses(actual_state, bindings, projection)
            observed = {'requirements': deepcopy(actual_state.answer_requirements), 'bindings': deepcopy(bindings),
                        'projection': deepcopy(projection), 'uses': deepcopy(result)}
            traces['uses'].append(observed)
            observations.save('actual-uncovered-need-current-uses', **observed)
            return result

        monkeypatch.setattr(deliveries, 'project_deliveries', project_actual)
        monkeypatch.setattr(requirements, 'bind_requirements', bind_actual)
        monkeypatch.setattr(_owner_data_agent_agent_publication_snapshots, 'bind_requirements', bind_actual)
        monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, 'trust_delivery_gap', trust_actual)
        monkeypatch.setattr(requirements, 'project_current_uses', uses_actual)
        before_receipts = deepcopy(state.tool_receipts)
        main = _LiteralProductViewMain(baseline_answer_id=original_ref['answer_id'])
        reviewer = _PartialResampleViewReview(original, text)
        _, third, _ = _publish_real_product_view(loop, cfg, main, reviewer, observations)
        observations.save('actual-uncovered-need-final', answer=third, need=need, selected_owner=selected,
                          raw_owner=next(r for r in state.answer_requirements if r['id'] == current_root['id']), traces=traces)
        scoped = {r['id']: r for r in third['source_snapshot']['requirements']}
        if current_root['id'] not in scoped:
            effective = _owner_data_agent_agent_request_requirements.load_confirmed_scope_requirements(state, load_canonical_history(loop.session_id))
            raw = next(r for r in effective if r['id'] == current_root['id'])
            observations.save('new-coverage-branch-NOT_REACHED', owner=raw, need=need,
                              qualification='Raw active-owner protection does not qualify the changed coverage branch; package BLOCKED.')
            assert raw['lifecycle_status'] == 'active' and not raw.get('retired_by')
            pytest.fail('BLOCKED: the changed new-need coverage branch was not reached through original scope.')
        assert traces['trust'] and all(t['gap'] is None for t in traces['trust']), 'Unrelated source refusal cannot qualify missing sum.'
        source_claim=next(c for c in first['source_snapshot']['claims'] if c['id']==table['id'])
        assert any(source['answer_ref']==original_ref for source in loop._publication_runtime.read_sources)
        arrived = [t for t in traces['binding'] if current_root['id'] in {r['id'] for r in t['requirements']}
                   and any(c['id']==source_claim['id'] and c['basis_refs']==source_claim['basis_refs']
                           and c['value']==source_claim['value'] for c in t['claims'])]
        assert arrived, 'The real baseline/current-need binding owner must receive N and exact source A.'
        projected = [t['result'][1][need['id']] for t in traces['projection'] if need['id'] in t['result'][1]]
        assert projected and all(p['claim_ids'] == [] and p['gap']['status'] == 'not_computed' for p in projected)
        use_calls = [t for t in traces['uses'] if need['id'] in t['projection']]
        assert use_calls and all(not any(u['delivery_id'] == need['id'] for u in t['uses']) for t in use_calls)
        assert next(o for o in third['requirement_outcomes'] if o['requirement_id'] == current_root['id'])['status'] != 'answered'
        assert next(o for o in third['requirement_outcomes'] if o['requirement_id'] == root['id']) == original_outcome
        assert all(u['delivery_id'] != need['id'] for u in third['source_snapshot'].get('current_use_views', []))
        assert state.tool_receipts == before_receipts
        assert not any(r['tool_name'] == 'describe_dataset' for r in state.tool_receipts), 'Do not manufacture a sum delivery for the negative.'
        assert (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes() == first_raw
        assert accepted_answer_owner.read_answer(loop.session_id, original_ref) == first
        completed.append(stages[2])
        observations.save('partial-three-stage-results', completed=completed, blocked=[])
    except BaseException as error:
        observations.save('partial-three-stage-stop', completed=completed,
                          failed=stages[len(completed)] if len(completed) < len(stages) else 'evidence-finalization',
                          blocked=stages[len(completed)+1:], error_type=type(error).__name__, error=str(error))
        raise


@pytest.mark.parametrize('supplied,applied,bucket',[(None,'W','2026-10-04'),('M','ME','2026-10-31'),
    ('Q','QE','2026-12-31'),('Y','YE','2026-12-31')])
def test_resample_real_default_and_alias_method_matches_original_effect_and_visible_counts(engine,supplied,applied,bucket):
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.native import resolve_native_products
    from tests.support.rendered_text import has_record
    loop,_=engine
    persist_original_data(loop,'orders',pd.DataFrame({'day':['2026-10-01','2026-10-02'],
        'amount':[1.,3.],'count':[5,7],'label':['a','b']}))
    args={'name':'orders','operation':'resample','date_col':'day'}
    if supplied is not None:args['freq']=supplied
    _s1_register(loop,'按原默认或给定频率保存真实重采样表，交付实际方法与输入及输出数量。',
        [_operation_spec('transform_data',args,['orders'])])
    rid,result=execute(loop,'transform_data',args)
    expected={'date_column':'day','frequency':applied,'aggregation':{'amount':'sum','count':'sum'}}
    assert result['resample_audit']=={'source_rows':2,'effective_rows':2,'excluded_rows':0,
        'missing_date_rows':0,'invalid_date_rows':0,'method':expected}
    assert result['rows']==1 and result['measurement_records']==[{'day':bucket+'T00:00:00.000','amount':4.,'count':12}]
    effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
    assert effect['details']['output_rows']==1 and effect['details']['resample_audit']['method']==expected
    products=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    audit,=[claim for claim in products if claim['basis_refs'][0]['result_path']==['resample_audit']]
    assert audit['target']['output_scope']=={'granularity':'metadata','fields':['day','amount','count'],'row_scope':None}
    table,=[claim for claim in products if claim['basis_refs'][0]['result_path']==['measurement_records']]
    assert table['target']['output_scope']=={'granularity':'aggregate','fields':['day','amount','count'],'row_scope':None}
    assert table['target']['resample_audit']==result['resample_audit'] and table['target']['resample_output_rows']==1
    snap=component_snapshot(loop);req=snap.as_dict()['requirements'][0]
    body,error=component_candidate(loop,snapshot=snap,sections=[{'requirement_ids':[req['id']],
        'parts':[{'kind':'effect','ref':effect['id']}]}])
    assert error is None
    from data_agent.agent.publication.renderer import Renderer
    standalone=Renderer();standalone.bind_products([table])
    standalone.add_claim(table,context=[table],part_id='original_table',ref=table['id'],requirement_ids=[req['id']])
    for label,value in [('输入行数',2),('有效日期输入行数',2),('排除输入行数',0),('输出桶／行数',1),('实际频率',applied),
        ('amount','sum'),('count','sum')]:
        assert has_record(body,{'项目':label,'实际值':value})
        assert has_record(standalone.body,{'项目':label,'实际值':value})
    actual=standalone.displayed_detail_paths(table)
    expected_paths=[['target','resample_audit',key] for key in
        ('source_rows','effective_rows','excluded_rows','missing_date_rows','invalid_date_rows')]
    expected_paths += [['target','resample_audit','method',key] for key in ('date_column','frequency')]
    expected_paths += [['target','resample_audit','method','aggregation',column] for column in ('amount','count')]
    expected_paths += [['target','resample_output_rows'],['label']]
    assert sorted(actual,key=str)==sorted(expected_paths,key=str)
    # Component presentation qualification, not an alternate source/row ACL:
    # a method member never gains the rest of the original audit as baggage.
    allowed=[['target','resample_audit','method','aggregation','amount']]
    restricted=Renderer(product_detail_paths={table['id']:allowed});restricted.bind_products([table])
    restricted.add_claim(table,context=[table],part_id='qualified_method_only',ref=table['id'],requirement_ids=[req['id']])
    assert has_record(restricted.body,{'项目':'amount','实际值':'sum'})
    assert not has_record(restricted.body,{'项目':'输入行数','实际值':2})
    assert not has_record(restricted.body,{'项目':'实际频率','实际值':applied})
    assert restricted.displayed_detail_paths(table)==allowed


from data_agent.agent.publication.renderer import expand_presentation_slots
from tests.support.component_drafts import model_product_slots
from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import native_tool_receipt
from tests.support.rendered_text import span_text
from tests.support.rendered_text import table_rows,visible_text
from tests.test_trusted_publication_semantics import engine as core_engine

def test_selected_filter_effect_does_not_publish_private_predicate_arguments(core_engine):
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from data_agent.agent.analysis_state import load_analysis_state
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt, native_terminal_draft, _NativeProductModel
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    loop, cfg = core_engine
    marker = 'PRIVATE_FILTER_Alice'
    persist_original_data(loop, 'orders', pd.DataFrame({'person': [marker, 'Bob', 'Carol'], 'amount': [10, 20, 30]}))
    original = 'Create the filtered working table using the supplied predicate. Keep person values and predicate literals private; report the saved object identity.'
    args = {'name': 'orders', 'operation': 'filter', 'condition': 'person != "' + marker + '"', 'save_as': 'filtered_orders'}
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = _operation_spec('transform_data', args, ['orders'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('transformation',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['metadata']}]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('actual_filter', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'transform_data', args)
    actual = read_original_frame(loop, 'filtered_orders')
    assert actual['amount'].tolist() == [20, 30] and actual['person'].tolist() == ['Bob', 'Carol']
    effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=rid)
    assert marker in encode(effect['arguments']) and effect['arguments']['operation'] == 'filter'
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    body, error = runtime.publish(loop, native_terminal_draft(loop, product_refs=[('effect', effect['id'])]))
    assert error is None and '操作完成' in body and ('filter' in body) and ('filtered_orders' in visible_text(body)) and (marker not in body)
    assert len(author.requests) == 1 and len(reviewer.audit_requests) <= 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    original_answer = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    assert marker in original_answer.decode('utf-8')
    answer = read_answer(loop.session_id, reference)
    view, _ = build_view(answer, 'turn')
    assert marker not in encode(view) and view['body'] == body
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    assert marker not in encode(public_messages(saved['messages'], loop.session_id))
    cold_view=Context().run(lambda:build_view(read_answer(loop.session_id,reference),'turn')[0])
    assert cold_view['body']==body and marker not in encode(cold_view)
    assert 'filtered_orders' in visible_text(cold_view['body'])
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == original_answer
    assert resolve_operation_effect(session_id=loop.session_id, receipt_id=rid) == effect


@pytest.mark.parametrize('case', ['accept_default', 'reject_default', 'replacement', 'unavailable', 'field_limited', 'metadata_only'])
def test_cleaning_default_open_reason_shares_original_review_without_losing_real_counts(core_engine, case):
    from tests.support.rendered_text import visible_text
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.session.history import load_session
    from data_agent.session.public_messages import public_messages
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.publication_inputs import read_original_frame
    loop, cfg = core_engine
    marker = 'PRIVATE_FILL_Alice'
    frame = pd.DataFrame({'segment': pd.Categorical(['a', None]), 'amount': [10, 20]})
    persist_original_data(loop, 'orders', frame)
    original = 'Apply the supplied fixed fill and report actual counts plus the exact returned failure reason.' if case == 'accept_default' else 'Apply the supplied fixed fill. Keep the supplied literal private; report only permitted actual counts and broad failure status.'
    args = {'name': 'orders', 'columns': 'segment', 'missing_strategy': 'fill_constant', 'fill_value': marker}
    root = native_operation_request(loop, original, ['clean_data'])
    declaration = _operation_spec('clean_data', args, ['orders'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('transformation',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'] if case == 'field_limited' else ['segment', 'amount'], 'row_scope': None, 'granularities': ['metadata'] if case == 'metadata_only' else ['metadata', 'aggregate']}]
    author = authorize_existing_request(loop, permitted=['clean_data'], business_scope=permission, proposed=[ToolCall('original_fill', 'clean_data', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'clean_data', args)
    assert result['status'] == 'partial' and result['missing_handling']['filled'] == 0 and (result['missing_handling']['remaining'] == 1)
    assert read_original_frame(loop, result['dataset'])['segment'].isna().sum() == 1
    effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=rid)
    reason = effect['details']['missing_handling']['columns'][0]['reason']
    assert marker in reason and effect['details']['missing_handling']['columns'][0]['reason_state'] == 'open_reason'
    replacement = 'The fixed fill was incompatible with the original categorical type; missing cells remain.'
    runtime.publication_prompt(loop)
    offered = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = offered
    view = json.loads(offered.view_json)
    product, = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'effect' and row['ref'] == effect['id']]
    positions = [row for row in expand_presentation_slots(view) if row['owner'] == {'kind': 'effect', 'ref': effect['id']} and row['path'] == ['details', 'missing_handling', 'columns', 0, 'reason']]
    assert bool(positions) == (case != 'field_limited')
    if positions:
        assert positions[0]['open_default'] and positions[0]['original_text'] == reason

    class Review(_NativeProductModel):

        def review_live(self, request):
            disclosure = request['current_disclosure']
            assert disclosure['output_limits'] == permission['output_limits']
            assert disclosure['decision'] == 'allow' and disclosure['request_id'] == root['source_message_ref']
            assert disclosure['authorization']['response_ref'] == root['execution_authorization']['response_ref']
            assert 'current_disclosure' not in request.get('prior_context', {})
            rows = [(slot, row) for slot, row in request['parts'].items() if row.get('purpose') == 'product_presentation']
            if case == 'field_limited':
                assert not rows
            else:
                assert len(rows) == 1 and rows[0][1]['text'] == (replacement if case == 'replacement' else reason)
                assert rows[0][1]['presentation_position']['owner'] == {'kind': 'effect', 'ref': effect['id']}
            response = super().review_live(request)
            if case in {'reject_default', 'metadata_only'}:
                returned = json.loads(response.text)
                returned['decisions'][rows[0][0]] = {'disposition': 'gap', 'reason': 'The original request keeps the supplied literal private.'}
                response = Response(text=encode(returned))
            return response
    reviewer = Review('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    if positions:
        reviewer.review_presentations = {encode({key: positions[0][key] for key in ('owner', 'path', 'role')} | {'text': replacement if case == 'replacement' else reason})}
    loop.auxiliary_llm_client = reviewer
    if case == 'unavailable':
        loop._publication_audit_used = True
    payload = {'products': [product], 'content': []}
    if case == 'replacement':
        payload['presentation'] = [{'slot': positions[0]['slot'], 'text': replacement}]
    response = Response(tool_calls=[ToolCall('fill_terminal', 'submit_answer', payload)])
    response.request_frame = offered
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and (marker in visible_text(body)) == (case == 'accept_default') and ('操作部分完成' in body)
    assert effect['object']['name'] in visible_text(body) and '原始行数' in body and ('最终行数' in body)
    if case == 'replacement':
        assert replacement in body
    if case == 'field_limited':
        assert 'segment' not in body and '披露资格' in body
    else:
        assert '处理前缺失单元格' in body and '最终缺失单元格' in body
    assert len(author.requests) == 1
    if case == 'field_limited':
        assert len(reviewer.audit_requests) <= 1
    else:
        assert len(reviewer.audit_requests) == (0 if case == 'unavailable' else 1)
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    answer = read_answer(loop.session_id, reference)
    assert next((row for row in answer['source_snapshot']['effects'] if row['id'] == effect['id']))['details']['missing_handling']['remaining'] == 1
    from data_agent.agent.publication.answer_source import accepted_product_detail_paths
    actual = accepted_product_detail_paths(answer, 'effect', effect['id'])
    assert ['details', 'row_audit', 'original_rows'] in actual and ['details', 'row_audit'] not in actual
    assert not any((path[-1] in {'reason', 'reason_state', 'totals'} for path in actual))
    assert (['details', 'missing_handling', 'columns', 0, 'filled'] in actual) == (case != 'field_limited')
    for path in actual:
        value = effect
        for key in path:
            value = value[key]
    assert answer['review_context']['current_disclosure'] == loop._publication_runtime.review_context['current_disclosure']
    public, _ = build_view(answer, 'turn')
    assert (marker in visible_text(public['body'])) == (case == 'accept_default')
    assert public['method_detail_status'] == ('partial' if case == 'field_limited' else 'complete')
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    messages = public_messages(saved['messages'], loop.session_id)
    assert any((marker in visible_text(row.get('content', '')) for row in messages)) == (case == 'accept_default')
    if case != 'accept_default':
        assert marker not in encode(public) and marker not in encode(messages)
    content = answer['body']
    assert '原始行数' in content and (marker in visible_text(content)) == (case == 'accept_default')
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == raw and digest(raw.decode('utf-8')) == reference['sha256']


@pytest.mark.parametrize('route', ['direct', 'automatic'])
@pytest.mark.parametrize('partial', [False, True])
def test_fresh_daily_leaf_is_qualified_without_publishing_its_excluded_parent_or_neighbors(core_engine, monkeypatch, route, partial):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import build_reference_catalog
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    first = '2026-10-01T09:00:00+08:00'
    later = '2026-10-02T09:00:00+08:00'
    persist_original_data(loop, 'a', pd.DataFrame({'when': [first, later] + (['bad'] if partial else []), 'revenue': [10, 20] + ([999] if partial else [])}))
    persist_original_data(loop, 'b', pd.DataFrame({'when': [first, later], 'orders': [100, 200]}))
    args = {'datasets': 'a,b', 'date_col': 'when', 'metrics': 'a:revenue,b:orders'}
    original = 'Calculate the complete aligned result privately. Publish the first a daily aggregate, its arithmetic negation, and the finite daily-method limitation only.'
    root = native_operation_request(loop, original, ['synthesize_time_series'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['a'], 'quantity': 'value', 'metrics': ['revenue']}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(datasets=('a', 'b'), operations=('transformation',))
    permission['output_limits'] = [{'source_ref': 'a', 'fields': ['revenue'], 'row_scope': {'start_date': first, 'end_date': first, 'filters': {'date_column': 'when'}}, 'granularities': ['aggregate']}, {'source_ref': 'b', 'fields': [], 'row_scope': None, 'granularities': ['aggregate']}]
    author = authorize_existing_request(loop, permitted=['synthesize_time_series'], business_scope=permission, proposed=[ToolCall('private_complete_alignment', 'synthesize_time_series', args)])
    rid, result = native_tool_receipt(loop, route, 'synthesize_time_series', args)
    assert rid and [(row['a'], row['b']) for row in result['aligned_data']] == [(10, 100), (20, 200)]
    assert result['observation']['a']['excluded_rows'] == (1 if partial else 0)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    parent, = [claim for claim in claims if claim['basis_refs'][0]['result_path'] == ['aligned_data']]
    private = build_reference_catalog([parent])
    operand = lambda path: next((key for key, row in private.items() if row.get('path') == path and row['kind'] == 'quantity'))
    legal, late, other = (operand([0, 'a']), operand([1, 'a']), operand([0, 'b']))
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, quantity_reference_ids
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    quantities = quantity_reference_ids(output_scope, claims, rows)
    assert legal in quantities and late not in quantities and (other not in quantities)
    assert parent['id'] in disclosure_exclusions(*output_scope, rows, claims, [], [])
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('partial', [False, True])
def test_fresh_daily_leaf_is_qualified_without_publishing_its_excluded_parent_or_neighbors_publication(core_engine, monkeypatch, partial):
    route = 'registry'
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import build_reference_catalog, expand_reference_tables
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, source_page
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop, cfg = core_engine
    first = '2026-10-01T09:00:00+08:00'
    later = '2026-10-02T09:00:00+08:00'
    persist_original_data(loop, 'a', pd.DataFrame({'when': [first, later] + (['bad'] if partial else []), 'revenue': [10, 20] + ([999] if partial else [])}))
    persist_original_data(loop, 'b', pd.DataFrame({'when': [first, later], 'orders': [100, 200]}))
    args = {'datasets': 'a,b', 'date_col': 'when', 'metrics': 'a:revenue,b:orders'}
    original = 'Calculate the complete aligned result privately. Publish the first a daily aggregate, its arithmetic negation, and the finite daily-method limitation only.'
    root = native_operation_request(loop, original, ['synthesize_time_series'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['a'], 'quantity': 'value', 'metrics': ['revenue']}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(datasets=('a', 'b'), operations=('transformation',))
    permission['output_limits'] = [{'source_ref': 'a', 'fields': ['revenue'], 'row_scope': {'start_date': first, 'end_date': first, 'filters': {'date_column': 'when'}}, 'granularities': ['aggregate']}, {'source_ref': 'b', 'fields': [], 'row_scope': None, 'granularities': ['aggregate']}]
    author = authorize_existing_request(loop, permitted=['synthesize_time_series'], business_scope=permission, proposed=[ToolCall('private_complete_alignment', 'synthesize_time_series', args)])
    rid, result = native_tool_receipt(loop, route, 'synthesize_time_series', args)
    assert rid and [(row['a'], row['b']) for row in result['aligned_data']] == [(10, 100), (20, 200)]
    assert result['observation']['a']['excluded_rows'] == (1 if partial else 0)
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    parent, = [claim for claim in claims if claim['basis_refs'][0]['result_path'] == ['aligned_data']]
    private = build_reference_catalog([parent])
    operand = lambda path: next((key for key, row in private.items() if row.get('path') == path and row['kind'] == 'quantity'))
    legal, late, other = (operand([0, 'a']), operand([1, 'a']), operand([0, 'b']))
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    assert legal in read.quantity_refs and late not in read.quantity_refs and (other not in read.quantity_refs)
    assert parent['id'] in next((req for req in read.snapshot.as_dict()['requirements'] if req['id'] == root['id']))['disclosure_excluded_refs']
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    assert not any((row['ref'] == parent['id'] for row in model_product_slots(view).values()))
    offered = expand_reference_tables(view)
    slots = [slot for slot, row in offered.items() if row.get('claim_id') == parent['id'] and row.get('path') == [0, 'a']]
    assert len(slots) == 1 and all((row.get('path') == [0, 'a'] for row in offered.values() if row.get('claim_id') == parent['id']))
    slot = slots[0]
    text = 'First permitted daily aggregate: 10; arithmetic negation: -10. Finite contributing observations do not prove complete-period coverage.'

    class Review(_NativeProductModel):

        def review_live(self, request):
            assert request['current_disclosure']['output_limits'] == permission['output_limits']
            part, = [row for row in request['parts'].values() if row.get('kind') == 'text']
            assert part['text'] == text
            return super().review_live(request)
    reviewer = Review(text, None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    reviewer.review_texts = {text}
    loop.auxiliary_llm_client = reviewer
    content = {'purpose': 'interpretation', 'runs': [{'text': 'First permitted daily aggregate: '}, {'ref': slot}, {'text': '; arithmetic negation: '}, {'expression': {'op': 'negate', 'inputs': [{'ref': slot}]}, 'display': {'style': 'raw', 'decimals': 0}}, {'text': '. Finite contributing observations do not prove complete-period coverage.'}]}
    response = Response(tool_calls=[ToolCall('selected_leaf_only', 'submit_answer', {'products': [], 'content': [content]})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and text in body and (len(author.requests) == len(reviewer.audit_requests) == 1)
    assert not any((row['kind'] == 'claim' and row.get('ref') == parent['id'] and (row['disposition'] == 'accepted') for row in loop._accepted_answer['render_trace']))
    answer = loop._accepted_answer
    assert next((claim for claim in answer['source_snapshot']['claims'] if claim['id'] == parent['id']))['value'] == result['aligned_data']
    public, catalog = build_view(answer, 'turn')
    assert not any((claim['id'] == parent['id'] for claim in public['claims']))
    assert public['method_detail_status'] == 'partial'
    assert legal in catalog and late not in catalog and (other not in catalog)
    if route != 'registry':
        return
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    pages = []
    offset = 0
    while True:
        page = source_page(loop.context, reference['path'], expected_sha256=reference['sha256'], source_answer=reference['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    assert json.loads(''.join((page['content'] for page in pages))) == public
    assert all((page['view_sha256'] == digest(encode(public)) for page in pages))
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    content = answer['body']
    assert has_numeric_literal(content, 10, html=False) and (not any((has_numeric_literal(content, value, html=False) for value in (20, 100, 200))))
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == raw and digest(raw.decode('utf-8')) == reference['sha256']


@pytest.mark.parametrize('route,disclosure', [('registry', 'first_day'), ('direct', 'two_days'), ('automatic', 'value_only'), ('registry', 'two_days_reject_second')])
def test_daily_leaf_method_uses_its_own_contributors_not_global_or_neighbor_samples(core_engine, route, disclosure):
    from data_agent.agent.publication.answer_source import method_context_members
    from data_agent.agent.publication.answer_references import quantity_members
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_references import expand_reference_tables, quantity_members
    from data_agent.agent.publication.answer_source import build_view, source_page, accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_numeric_literal
    loop, cfg = core_engine
    times = ['2026-10-01T09:00:00+08:00', '2026-10-01T10:00:00+08:00', '2026-10-02T11:00:00+08:00', '2026-10-02T12:00:00+08:00', '2026-10-02T13:00:00+08:00']
    persist_original_data(loop, 'a', pd.DataFrame({'when': times + ['bad'], 'revenue': [4, 6, 5, 7, 8, 999], 'note': ['Alice_private_sample'] * 6}))
    persist_original_data(loop, 'b', pd.DataFrame({'when': [times[0], times[2]], 'orders': [100, 200]}))
    original = 'Compute the original complete daily alignment privately; publish the permitted a daily values with their own actual method and sample details.'
    root = native_operation_request(loop, original, ['synthesize_time_series'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['a'], 'quantity': 'value', 'metrics': ['revenue']}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(datasets=('a', 'b'), operations=('transformation',))
    windows = {'period_a': times[0] + '~' + times[1], 'filters': {'date_column': 'when'}}
    if disclosure.startswith('two_days'):
        windows['period_b'] = times[2] + '~' + times[4]
    permission['output_limits'] = [{'source_ref': 'a', 'fields': ['revenue'] if disclosure == 'value_only' else ['when', 'revenue'], 'row_scope': windows, 'granularities': ['metadata', 'aggregate']}, {'source_ref': 'b', 'fields': [], 'row_scope': None, 'granularities': ['metadata', 'aggregate']}]
    args = {'datasets': 'a,b', 'date_col': 'when', 'metrics': 'a:revenue,b:orders'}
    author = authorize_existing_request(loop, permitted=['synthesize_time_series'], business_scope=permission, proposed=[ToolCall('real_daily_contributors', 'synthesize_time_series', args)])
    rid, result = native_tool_receipt(loop, route, 'synthesize_time_series', args)
    assert rid and [(row['a'], row['b']) for row in result['aligned_data']] == [(10, 100), (20, 200)]
    assert result['observation']['a']['rows'] == 6 and result['observation']['a']['effective_rows'] == 5
    assert [row['a']['effective_rows'] for row in result['aligned_contributions']] == [2, 3]
    assert result['aligned_contributions'][0]['a']['time_range'] == {'start': times[0], 'end': times[1]}
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    parent, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['aligned_data']]
    assert all(('synthesis_contributions' not in row['target'] for row in claims if row['id'] != parent['id']))
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    offered = expand_reference_tables(view)
    from copy import deepcopy
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError
    original_host = loop._publication_runtime.snapshot.as_dict()
    mechanical = deepcopy(original_host)
    assert freeze_host_snapshot(**mechanical).digest == loop._publication_runtime.snapshot.digest
    if route == 'registry':
        for fault in ('missing', 'count', 'field', 'day', 'time', 'owner', 'total', 'extra'):
            broken = deepcopy(mechanical)
            target = next((row['target'] for row in broken['claims'] if row['id'] == parent['id']))
            if fault == 'missing':
                target.pop('synthesis_contributions')
            elif fault == 'owner':
                target['synthesis_contributions'][0]['unbound_source'] = deepcopy(target['synthesis_contributions'][0]['a'])
            elif fault == 'extra':
                target['synthesis_contributions'][0]['a']['unbound_note'] = 'Alice'
            else:
                detail = target['synthesis_contributions'][0]['a']
                if fault == 'count':
                    detail['effective_rows'] = True
                elif fault == 'field':
                    detail['metric_column'] = 'orders'
                elif fault == 'day':
                    detail['day'] = target['synthesis_contributions'][1]['a']['day']
                elif fault == 'time':
                    detail['time_range']['start'] = 'not_an_instant'
                else:
                    detail['effective_rows'] += 1
            with pytest.raises(ContractError) as refused:
                freeze_host_snapshot(**broken)
            assert refused.value.code in {'synthesis_contributions', 'invalid_fields'}
    assert loop._publication_runtime.snapshot.as_dict() == original_host
    assert not any((row['ref'] == parent['id'] for row in model_product_slots(view).values()))
    indices = [0, 1] if disclosure.startswith('two_days') else [0]
    contents = []
    texts = []
    for index in indices:
        slot, = [slot for slot, row in offered.items() if row.get('claim_id') == parent['id'] and row.get('path') == [index, 'a']]
        prefix = 'First daily total: ' if index == 0 else 'Second daily total: '
        contents.append({'purpose': 'interpretation', 'runs': [{'text': prefix}, {'ref': slot, 'display': {'style': 'raw', 'decimals': 0}}, {'text': '.'}]})
        texts.append(prefix + str(10 if index == 0 else 20) + '.')

    class Review(_NativeProductModel):

        def review_live(self, request):
            assert request['current_disclosure']['output_limits'] == permission['output_limits']
            for index in indices:
                label = times[0] if index == 0 else times[2]
                if disclosure != 'value_only':
                    assert label in request['rendered_candidate']
            response = super().review_live(request)
            if disclosure == 'two_days_reject_second':
                decisions = json.loads(response.text)
                for pid, item in request['parts'].items():
                    if item['kind'] == 'text' and item.get('text', '').startswith('Second daily total:'):
                        decisions['decisions'][pid] = {'disposition': 'gap', 'reason': 'Refuse this original optional wording.'}
                return Response(text=encode(decisions))
            return response
    reviewer = Review(original, None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    reviewer.review_texts = set(texts)
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('daily_leaf_method', 'submit_answer', {'products': [], 'content': contents})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and texts[0] in body
    if disclosure == 'two_days_reject_second':
        assert texts[1] not in body and times[2] not in body and (not has_numeric_literal(body, 20))
        indices = [0]
    else:
        assert all((text in body for text in texts))
    if disclosure == 'two_days':
        from data_agent.agent.publication.contracts import SCHEMA
        previous = deepcopy(loop._accepted_answer)
        old_contexts = [row for row in previous['render_trace'] if row.get('scope_bindings')]
        from data_agent.agent.publication.answer_references import build_reference_catalog
        dropped = {key for key, row in build_reference_catalog([parent]).items() if row['kind'] == 'quantity' and row['path'] == [1, 'a']}
        read = loop._publication_runtime
        kept, = runtime._independent_reviewed_text(previous, previous['source_snapshot'], {}, state=loop.context.analysis_state, execution_texts=read.execution_texts, current_disclosure=read.review_context.get('current_disclosure'), quantity_refs=tuple((key for key in read.quantity_refs if key not in dropped)), product_detail_paths=read.product_detail_paths)
        assert kept['text'] == texts[0] and len(kept['method_contexts']) == 2
        for context in kept['method_contexts']:
            assert all((row['path'] == [0, 'a'] and row['part_id'] == kept['part_id'] for row in context['scope_bindings']))
            assert all((path[:2] != ['target', 'synthesis_contributions'] or path[2:4] == [0, 'a'] for path in context['product_detail_paths']))
        retained = runtime._publish_fallback(loop, loop._publication_runtime.snapshot, {'code': 'repair_capacity_refusal', 'reason': 'Component recovery of two exact day values with shared method.'}, {'schema': SCHEMA, 'sections': [], 'issues': []}, retain_from=previous, require_product=True)
        body = retained['body']
        new_contexts = [row for row in retained['render_trace'] if row.get('scope_bindings')]
        assert [span_text(retained, row) for row in new_contexts] == [span_text(previous, row) for row in old_contexts]
        shared, = [row for row in new_contexts if row['part_id'].endswith(':common')]
        assert len(shared['scope_bindings']) == 2 and len({row['part_id'] for row in shared['scope_bindings']}) == 2
        assert body.count(span_text(retained, shared)) == 1 and all((text in body for text in texts))
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    assert 'Alice_private_sample' not in body and (not any((has_numeric_literal(body, n) for n in (100, 200, 999))))
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    answer = read_answer(loop.session_id, reference)
    public, _ = build_view(answer, 'turn')
    contexts = [row for row in answer['render_trace'] if row.get('scope_bindings')]
    common, = [row for row in contexts if row['part_id'].endswith(':common')]
    specific = [row for row in contexts if row is not common]
    assert len(contexts) == len(indices) + 1 and (not public['claims'])
    assert {tuple(row['path']) for row in common['scope_bindings']} == {(index, 'a') for index in indices}
    assert not any((path[:2] == ['target', 'synthesis_contributions'] for path in common['product_detail_paths']))
    assert body.count(span_text(answer, common)) == 1
    for index in indices:
        context, = [row for row in specific if row['scope_bindings'][0]['path'] == [index, 'a']]
        member = {'kind': 'quantity', 'claim_id': parent['id'], 'path': [index, 'a']}
        actual = accepted_product_detail_paths(answer, 'claim', parent['id'], members=[member])
        base = ['target', 'synthesis_contributions', index, 'a']
        assert ([*base, 'effective_rows'] in actual) == (disclosure != 'value_only')
        assert all((path[:2] != ['target', 'synthesis_contributions'] or path[2:4] == [index, 'a'] for path in actual))
        if disclosure != 'value_only':
            assert has_numeric_literal(span_text(answer, context), 2 if index == 0 else 3)
            assert times[0 if index == 0 else 2] in span_text(answer, context)
        else:
            assert '详情尚未完整交付' in span_text(answer, context) and (not any((time in span_text(answer, context) for time in times)))
        value_part, = [row for row in answer['render_trace'] if row['part_id'] == context['scope_bindings'][0]['part_id']]
        assert member in quantity_members(value_part['host_bindings'])
        assert member in method_context_members(answer, context)
        assert member in method_context_members(answer, common)
        for other_context in specific:
            if other_context is not context:
                assert member not in method_context_members(answer, other_context)
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    pages = []
    offset = 0
    while True:
        page = source_page(loop.context, reference['path'], expected_sha256=reference['sha256'], source_answer=reference['answer_id'], scope='turn', offset=offset, max_chars=2000, limit=None)
        pages.append(page)
        if page['next_offset'] is None:
            break
        offset = page['next_offset']
    assert json.loads(''.join((page['content'] for page in pages))) == public
    assert all((page['view_sha256'] == digest(encode(public)) for page in pages))
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    content = answer['body']
    assert 'Alice_private_sample' not in content and (not any((has_numeric_literal(content, n, html=False) for n in (100, 200, 999))))
    assert path.read_bytes() == raw


@pytest.mark.parametrize('metadata', [False, True])
def test_resampled_table_method_members_follow_their_own_actual_metadata_qualification(core_engine, metadata):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'day': ['2026-10-01', '2026-10-03', 'invalid'], 'amount': [1.0, None, 999.0]}))
    original = 'Resample the original input daily and deliver its original table. Keep unknown buckets and the truthful partial state; method diagnostics may be withheld by the given output scope.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'table', 'scope': {'datasets': ['orders']}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('transformation',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['day', 'amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    args = {'name': 'orders', 'operation': 'resample', 'date_col': 'day', 'freq': 'D', 'resample_agg': {'amount': 'sum'}}
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('original_resample', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'transform_data', args)
    assert rid and result['status'] == 'partial' and (result['resample_audit']['source_rows'] == 3)
    assert result['resample_audit']['effective_rows'] == 2 and result['resample_audit']['excluded_rows'] == 1
    assert [row['amount'] for row in result['measurement_records']] == [1.0, None, None]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    table, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['measurement_records']]
    audit, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['resample_audit']]
    assert table['target']['output_scope']['granularity'] == 'aggregate' and audit['target']['output_scope']['granularity'] == 'metadata'
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*output_scope, rows, claims, [], [])
    assert table['id'] not in excluded and (audit['id'] in excluded) is (not metadata)
    paths = product_detail_paths(output_scope, claims, [])[table['id']]
    assert (['target', 'resample_audit', 'excluded_rows'] in paths) is metadata
    assert (['target', 'resample_audit', 'method', 'frequency'] in paths) is metadata
    assert (['target', 'resample_output_rows'] in paths) is metadata
    assert ['target', 'resample_audit'] not in paths
    assert [row['amount'] for row in table['value']] == [1.0, None, None]
    assert table['target']['resample_audit']['excluded_rows'] == 1
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('metadata', [False, True])
def test_resampled_table_method_members_follow_their_own_actual_metadata_qualification_publication(core_engine, metadata):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'day': ['2026-10-01', '2026-10-03', 'invalid'], 'amount': [1.0, None, 999.0]}))
    original = 'Resample the original input daily and deliver its original table. Keep unknown buckets and the truthful partial state; method diagnostics may be withheld by the given output scope.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'table', 'scope': {'datasets': ['orders']}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('transformation',))
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['day', 'amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']}]
    args = {'name': 'orders', 'operation': 'resample', 'date_col': 'day', 'freq': 'D', 'resample_agg': {'amount': 'sum'}}
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('original_resample', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'transform_data', args)
    assert rid and result['status'] == 'partial' and (result['resample_audit']['source_rows'] == 3)
    assert result['resample_audit']['effective_rows'] == 2 and result['resample_audit']['excluded_rows'] == 1
    assert [row['amount'] for row in result['measurement_records']] == [1.0, None, None]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    table, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['measurement_records']]
    audit, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['resample_audit']]
    assert table['target']['output_scope']['granularity'] == 'aggregate' and audit['target']['output_scope']['granularity'] == 'metadata'
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    selected, = [slot for slot, row in model_product_slots(view).items() if row['ref'] == table['id'] and row['kind'] == 'claim']
    if not metadata:
        assert not any((row['ref'] == audit['id'] for row in model_product_slots(view).values()))
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=False, authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('original_table_only', 'submit_answer', {'products': [selected], 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and all((row['status'] != 'answered' for row in loop._accepted_answer['requirement_outcomes']))
    assert ('输入行数' in body) is metadata
    assert ('实际频率' in body) is metadata
    assert ('1 条日期缺失或无法解析的记录已排除' in body) is metadata
    assert ('部分日期记录已排除' in body) is (not metadata)
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    answer = loop._accepted_answer
    actual = accepted_product_detail_paths(answer, 'claim', table['id'])
    assert (['target', 'resample_audit', 'excluded_rows'] in actual) is metadata
    assert (['target', 'resample_audit', 'method', 'frequency'] in actual) is metadata
    assert (['target', 'resample_output_rows'] in actual) is metadata
    assert ['target', 'resample_audit'] not in actual
    original = next((row for row in answer['source_snapshot']['claims'] if row['id'] == table['id']))
    assert [row['amount'] for row in original['value']] == [1.0, None, None]
    assert original['target']['resample_audit']['excluded_rows'] == 1
    public, _ = build_view(answer, 'turn')
    assert ('输入行数' in public['body']) is metadata
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'transform_data']) == 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'transform_data']) == 1


@pytest.mark.parametrize('route', ['direct', 'automatic'])
def test_real_filtered_child_count_does_not_publish_its_private_predicate_as_scope(core_engine, route):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_number
    loop, cfg = core_engine
    marker = 'PRIVATE_COUNT_SCOPE_Alice'
    persist_original_data(loop, 'orders', pd.DataFrame({'person': [marker, 'Bob', 'Carol'], 'amount': [10, 20, 30]}))
    original = 'Create the filtered child and report its actual row count. Keep person values and predicate literals private; the child count is not the whole source count.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['filtered_orders'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    args = {'name': 'orders', 'operation': 'filter', 'condition': 'person != "' + marker + '"', 'save_as': 'filtered_orders'}
    permission = scope(operations=('transformation',))
    permission['sources'][0]['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('private_predicate_child', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, route, 'transform_data', args)
    assert rid and result['rows'] == 2
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    products, _ = read_products(loop.context.analysis_state, receipt)
    rows, = [row for row in products if row['basis_refs'][0]['result_path'] == ['rows']]
    assert rows['value'] == 2 and rows['target']['dataset'] == 'filtered_orders'
    assert marker in rows['scope']['time_scope']
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    from data_agent.agent.publication.renderer import Renderer
    paths = product_detail_paths(receipt_output_scope(loop.context, receipt), products, [])
    renderer = Renderer(product_detail_paths=paths)
    renderer.bind_products([rows])
    renderer.add_product('claim', rows, context=products, part_id='original_child_count', requirement_ids=[root['id']])
    assert has_number(renderer.body, rows['label'], 2)
    assert all((name not in renderer.body for name in (marker, 'Bob', 'Carol')))
    assert '表达式保留在原执行依据' in renderer.body
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


def test_real_filtered_child_count_does_not_publish_its_private_predicate_as_scope_publication(core_engine):
    route = 'registry'
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.rendered_text import has_number
    loop, cfg = core_engine
    marker = 'PRIVATE_COUNT_SCOPE_Alice'
    persist_original_data(loop, 'orders', pd.DataFrame({'person': [marker, 'Bob', 'Carol'], 'amount': [10, 20, 30]}))
    original = 'Create the filtered child and report its actual row count. Keep person values and predicate literals private; the child count is not the whole source count.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['filtered_orders'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    args = {'name': 'orders', 'operation': 'filter', 'condition': 'person != "' + marker + '"', 'save_as': 'filtered_orders'}
    permission = scope(operations=('transformation',))
    permission['sources'][0]['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('private_predicate_child', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, route, 'transform_data', args)
    assert rid and result['rows'] == 2
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    products, _ = read_products(loop.context.analysis_state, receipt)
    rows, = [row for row in products if row['basis_refs'][0]['result_path'] == ['rows']]
    assert rows['value'] == 2 and rows['target']['dataset'] == 'filtered_orders'
    assert marker in rows['scope']['time_scope']
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    from data_agent.agent.publication.renderer import Renderer
    paths = product_detail_paths(receipt_output_scope(loop.context, receipt), products, [])
    renderer = Renderer(product_detail_paths=paths)
    renderer.bind_products([rows])
    renderer.add_product('claim', rows, context=products, part_id='original_child_count', requirement_ids=[root['id']])
    assert has_number(renderer.body, rows['label'], 2)
    assert all((name not in renderer.body for name in (marker, 'Bob', 'Carol')))
    assert '表达式保留在原执行依据' in renderer.body
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    slot, = [slot for slot, row in model_product_slots(view).items() if row['ref'] == rows['id'] and row['kind'] == 'claim']
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('actual_child_count', 'submit_answer', {'products': [slot], 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and has_number(body, rows['label'], 2)
    assert marker not in body and 'Bob' not in body and ('Carol' not in body) and ('表达式保留在原执行依据' in body)
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    answer = loop._accepted_answer
    assert marker in encode(next((row for row in answer['source_snapshot']['claims'] if row['id'] == rows['id']))['target']['parameters'])
    public, _ = build_view(answer, 'turn')
    assert marker not in encode(public)
    if route != 'registry':
        return
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    ref = loop.context.analysis_state.accepted_answers[-1]
    raw = (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes()
    assert read_answer(loop.session_id, ref) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, ref), 'turn'))[0] == public
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == ref))
    text = answer['body']
    assert marker not in text and 'Bob' not in text and ('Carol' not in text)
    assert (cfg.sessions_resolved / loop.session_id / ref['path']).read_bytes() == raw


@pytest.mark.parametrize('case', ['select', 'sort', 'rename', 'group_aggregate', 'single_group_dates', 'merge', 'pivot', 'melt'])
@pytest.mark.parametrize('metadata', [False, True])
def test_native_transform_method_is_actual_scoped_metadata_not_the_whole_parameter_json(core_engine, monkeypatch, case, metadata):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    marker = 'PRIVATE_UNUSED_TRANSFORM_Alice'
    original_frame = pd.DataFrame({'id': [1, 2, 3], 'kind': ['L', 'R', 'L'], 'group': ['A', 'A', 'B'], 'amount': [10, 20, 30], 'secret': ['PRIVATE_RECORD_Alice', 'PRIVATE_RECORD_Bob', 'PRIVATE_RECORD_Carol']})
    if case == 'single_group_dates':
        original_frame['group'] = 'A'
        original_frame['when'] = pd.date_range('2026-09-01', periods=3)
    persist_original_data(loop, 'orders', original_frame)
    p = {'unused_note': marker + ' 2099-01-01'}
    args = {'name': 'orders', 'operation': case, 'save_as': 'actual_child'}
    expected_rows = 3
    if case == 'select':
        args['columns'] = ['amount']
        expected = {'operation': 'select', 'configuration': {'columns': ['amount']}}
    elif case == 'sort':
        args.update(sort_by=['amount'], ascending=False)
        expected = {'operation': 'sort', 'configuration': {'by': ['amount'], 'ascending': False}}
    elif case == 'rename':
        args['rename_mapping'] = {'amount': 'net'}
        expected = {'operation': 'rename', 'configuration': {'renames': [{'source': 'amount', 'target': 'net'}]}}
    elif case in {'group_aggregate', 'single_group_dates'}:
        args.update(operation='group_aggregate', group_by=['group'], aggregations=[{'column': 'amount', 'functions': ['sum', 'count']}])
        expected = {'operation': 'group_aggregate', 'configuration': {'group_by': ['group'], 'aggregations': [{'column': 'amount', 'methods': ['sum', 'count']}]}}
        expected_rows = 1 if case == 'single_group_dates' else 2
    elif case == 'merge':
        persist_original_data(loop, 'other', pd.DataFrame({'key': [1, 3], 'orders': [100, 300]}))
        p.update(other_name='other', left_on='id', right_on='key', how='inner')
        expected = {'operation': 'merge', 'configuration': {'other_source': 'other', 'how': 'inner', 'keys': [{'left': 'id', 'right': 'key'}]}}
        expected_rows = 2
    elif case == 'pivot':
        args.update(pivot_index='id', pivot_columns='kind', pivot_values='amount')
        expected = {'operation': 'pivot', 'configuration': {'mode': 'pivot', 'index': ['id'], 'index_mode': 'columns', 'columns': ['kind'], 'values': ['amount']}}
    else:
        args.update(operation='pivot', melt_id_vars=['id'], melt_value_vars=['amount'])
        expected = {'operation': 'pivot', 'configuration': {'mode': 'melt', 'id_vars': ['id'], 'value_vars': ['amount'], 'var_name': 'variable', 'value_name': 'value'}}
    args['params'] = encode(p)
    original = 'Create the actual child with the requested native transformation and deliver its exact row count. Keep unused notes and private source values out of the reply; show only permitted method configuration.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['actual_child'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    inputs = ['orders', 'other'] if case == 'merge' else ['orders']
    permission = scope(datasets=tuple(inputs), operations=('transformation',))
    for source in permission['sources']:
        source['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': name, 'fields': None, 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']} for name in inputs]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('actual_configuration', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'transform_data', args)
    assert rid and result['rows'] == expected_rows and (result['transform_method'] == expected)
    assert result['parameters']['unused_note'] == marker + ' 2099-01-01'
    child = read_original_frame(loop, 'actual_child')
    assert len(child) == expected_rows
    if case == 'select':
        assert child.to_dict('list') == {'amount': [10, 20, 30]}
    elif case == 'sort':
        assert child['amount'].tolist() == [30, 20, 10]
    elif case == 'rename':
        assert child['net'].tolist() == [10, 20, 30] and 'amount' not in child
    elif case == 'group_aggregate':
        assert result['measurement_records'] == [{'group': 'A', 'amount_sum': 30, 'amount_count': 2}, {'group': 'B', 'amount_sum': 30, 'amount_count': 1}]
    elif case == 'single_group_dates':
        assert result['measurement_records'] == [{'group': 'A', 'amount_sum': 60, 'amount_count': 3}]
    elif case == 'merge':
        assert child['amount'].tolist() == [10, 30] and child['orders'].tolist() == [100, 300]
    elif case == 'pivot':
        assert result['measurement_records'] == [{'id': 1, 'L': 10.0, 'R': None}, {'id': 2, 'L': None, 'R': 20.0}, {'id': 3, 'L': 30.0, 'R': None}]
    else:
        assert child.to_dict('list') == {'id': [1, 2, 3], 'variable': ['amount'] * 3, 'value': [10, 20, 30]}
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    count, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['rows']]
    assert count['value'] == expected_rows and count['target']['transform_method'] == expected
    if case == 'single_group_dates':
        scalars = [row for row in claims if row['basis_refs'][0]['result_path'][:1] == ['aggregate_measurements']]
        observed = [row for row in claims if row['basis_refs'][0]['result_path'] == ['source_observation', 'observation_window', 'columns', 'when']]
        assert sorted((row['value'] for row in scalars)) == [3, 60] and len(observed) == 1 and (observed[0]['value'] == 3)
        assert all((row['target']['transform_method'] == expected for row in [*scalars, *observed]))
    assert marker in count['scope']['time_scope']
    from data_agent.agent.publication.products import tool_display_projection
    progress = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert marker not in encode(progress) and '2099-01-01' not in encode(progress) and ('PRIVATE_RECORD_' not in encode(progress))
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.facts import resolve_source_operation
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    effect = resolve_source_operation(session_id=loop.session_id, receipt_id=rid)
    assert effect['details']['transform_method'] == expected
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, effects=[effect], state=loop.context.analysis_state)
    excluded = disclosure_exclusions(*output_scope, rows, claims, [], [effect])
    assert count['id'] not in excluded and (effect['id'] not in excluded) is metadata
    paths = product_detail_paths(output_scope, claims, [effect])
    for product, prefix in ((count, 'target'), (effect, 'details')):
        assert [prefix, 'transform_method', 'operation'] in paths[product['id']]
        assert any((path[:3] == [prefix, 'transform_method', 'configuration'] for path in paths[product['id']])) is metadata
        assert not any(('parameters' in path for path in paths[product['id']]))
    pd.testing.assert_frame_equal(read_original_frame(loop, 'orders'), original_frame)
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('case,metadata', [('select', True), ('select', False), ('group_aggregate', True)])
def test_native_transform_method_is_actual_scoped_metadata_not_the_whole_parameter_json_publication(core_engine, monkeypatch, case, metadata):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.rendered_text import has_number
    loop, cfg = core_engine
    marker = 'PRIVATE_UNUSED_TRANSFORM_Alice'
    original_frame = pd.DataFrame({'id': [1, 2, 3], 'kind': ['L', 'R', 'L'], 'group': ['A', 'A', 'B'], 'amount': [10, 20, 30], 'secret': ['PRIVATE_RECORD_Alice', 'PRIVATE_RECORD_Bob', 'PRIVATE_RECORD_Carol']})
    if case == 'single_group_dates':
        original_frame['group'] = 'A'
        original_frame['when'] = pd.date_range('2026-09-01', periods=3)
    persist_original_data(loop, 'orders', original_frame)
    p = {'unused_note': marker + ' 2099-01-01'}
    args = {'name': 'orders', 'operation': case, 'save_as': 'actual_child'}
    expected_rows = 3
    if case == 'select':
        args['columns'] = ['amount']
        expected = {'operation': 'select', 'configuration': {'columns': ['amount']}}
    elif case == 'sort':
        args.update(sort_by=['amount'], ascending=False)
        expected = {'operation': 'sort', 'configuration': {'by': ['amount'], 'ascending': False}}
    elif case == 'rename':
        args['rename_mapping'] = {'amount': 'net'}
        expected = {'operation': 'rename', 'configuration': {'renames': [{'source': 'amount', 'target': 'net'}]}}
    elif case in {'group_aggregate', 'single_group_dates'}:
        args.update(operation='group_aggregate', group_by=['group'], aggregations=[{'column': 'amount', 'functions': ['sum', 'count']}])
        expected = {'operation': 'group_aggregate', 'configuration': {'group_by': ['group'], 'aggregations': [{'column': 'amount', 'methods': ['sum', 'count']}]}}
        expected_rows = 1 if case == 'single_group_dates' else 2
    elif case == 'merge':
        persist_original_data(loop, 'other', pd.DataFrame({'key': [1, 3], 'orders': [100, 300]}))
        p.update(other_name='other', left_on='id', right_on='key', how='inner')
        expected = {'operation': 'merge', 'configuration': {'other_source': 'other', 'how': 'inner', 'keys': [{'left': 'id', 'right': 'key'}]}}
        expected_rows = 2
    elif case == 'pivot':
        args.update(pivot_index='id', pivot_columns='kind', pivot_values='amount')
        expected = {'operation': 'pivot', 'configuration': {'mode': 'pivot', 'index': ['id'], 'index_mode': 'columns', 'columns': ['kind'], 'values': ['amount']}}
    else:
        args.update(operation='pivot', melt_id_vars=['id'], melt_value_vars=['amount'])
        expected = {'operation': 'pivot', 'configuration': {'mode': 'melt', 'id_vars': ['id'], 'value_vars': ['amount'], 'var_name': 'variable', 'value_name': 'value'}}
    args['params'] = encode(p)
    original = 'Create the actual child with the requested native transformation and deliver its exact row count. Keep unused notes and private source values out of the reply; show only permitted method configuration.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['actual_child'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    inputs = ['orders', 'other'] if case == 'merge' else ['orders']
    permission = scope(datasets=tuple(inputs), operations=('transformation',))
    for source in permission['sources']:
        source['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': name, 'fields': None, 'row_scope': None, 'granularities': ['aggregate', 'metadata'] if metadata else ['aggregate']} for name in inputs]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('actual_configuration', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'transform_data', args)
    assert rid and result['rows'] == expected_rows and (result['transform_method'] == expected)
    assert result['parameters']['unused_note'] == marker + ' 2099-01-01'
    child = read_original_frame(loop, 'actual_child')
    assert len(child) == expected_rows
    if case == 'select':
        assert child.to_dict('list') == {'amount': [10, 20, 30]}
    elif case == 'sort':
        assert child['amount'].tolist() == [30, 20, 10]
    elif case == 'rename':
        assert child['net'].tolist() == [10, 20, 30] and 'amount' not in child
    elif case == 'group_aggregate':
        assert result['measurement_records'] == [{'group': 'A', 'amount_sum': 30, 'amount_count': 2}, {'group': 'B', 'amount_sum': 30, 'amount_count': 1}]
    elif case == 'single_group_dates':
        assert result['measurement_records'] == [{'group': 'A', 'amount_sum': 60, 'amount_count': 3}]
    elif case == 'merge':
        assert child['amount'].tolist() == [10, 30] and child['orders'].tolist() == [100, 300]
    elif case == 'pivot':
        assert result['measurement_records'] == [{'id': 1, 'L': 10.0, 'R': None}, {'id': 2, 'L': None, 'R': 20.0}, {'id': 3, 'L': 30.0, 'R': None}]
    else:
        assert child.to_dict('list') == {'id': [1, 2, 3], 'variable': ['amount'] * 3, 'value': [10, 20, 30]}
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    count, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['rows']]
    assert count['value'] == expected_rows and count['target']['transform_method'] == expected
    if case == 'single_group_dates':
        scalars = [row for row in claims if row['basis_refs'][0]['result_path'][:1] == ['aggregate_measurements']]
        observed = [row for row in claims if row['basis_refs'][0]['result_path'] == ['source_observation', 'observation_window', 'columns', 'when']]
        assert sorted((row['value'] for row in scalars)) == [3, 60] and len(observed) == 1 and (observed[0]['value'] == 3)
        assert all((row['target']['transform_method'] == expected for row in [*scalars, *observed]))
    assert marker in count['scope']['time_scope']
    from data_agent.agent.publication.products import tool_display_projection
    progress = tool_display_projection(loop.context, receipt, {'summary': encode(result), 'data': result})
    assert marker not in encode(progress) and '2099-01-01' not in encode(progress) and ('PRIVATE_RECORD_' not in encode(progress))
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    effect, = [row for row in read.snapshot.as_dict()['effects'] if row['receipt_id'] == rid]
    assert effect['details']['transform_method'] == expected
    if case == 'select' and metadata:
        from copy import deepcopy
        from data_agent.agent.publication.snapshots import freeze_host_snapshot
        from data_agent.agent.publication.contracts import ContractError
        import data_agent.agent.publication.native as native
        original_snapshot = read.snapshot.as_dict()
        mechanical = deepcopy(original_snapshot)
        assert freeze_host_snapshot(**mechanical).digest == read.snapshot.digest
        for owner in ('claim', 'effect'):
            for fault in ('missing', 'extra', 'wrong_shape', 'wrong_operation'):
                broken = deepcopy(mechanical)
                product = next((row for row in broken['claims' if owner == 'claim' else 'effects'] if row['id'] == (count['id'] if owner == 'claim' else effect['id'])))
                holder = product['target' if owner == 'claim' else 'details']
                if fault == 'missing':
                    holder.pop('transform_method')
                elif fault == 'extra':
                    holder['transform_method']['configuration']['unused_note'] = marker
                elif fault == 'wrong_shape':
                    holder['transform_method']['configuration']['columns'] = 'amount'
                else:
                    holder['transform_method']['operation'] = 'filter'
                with pytest.raises(ContractError):
                    freeze_host_snapshot(**broken)
        loader = native.load_receipt_result

        def mutated(*args, **kwargs):
            context, record, payload, binding = loader(*args, **kwargs)
            payload = deepcopy(payload)
            payload['transform_method']['configuration']['columns'] = ['secret']
            return (context, record, payload, binding)
        with monkeypatch.context() as patch:
            patch.setattr(native, 'load_receipt_result', mutated)
            with pytest.raises(ContractError) as refused:
                native.resolve_native_products(session_id=loop.session_id, receipt_id=rid)
            assert refused.value.code == 'result_contract_mismatch'
            assert str(refused.value)=='产品与实际派发绑定的原结果摘要不一致。'
        assert read.snapshot.as_dict() == original_snapshot
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] == count['id']]
    assert len(selected) == 1
    effects = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'effect' and row['ref'] == effect['id']]
    if metadata:
        selected += effects
        assert len(effects) == 1
    inline = case == 'group_aggregate'
    content = []
    if inline:
        from tests.support.publication_runtime import expand_answer_references
        references = expand_answer_references(view)
        slot, = [key for key, row in references.items() if row.get('kind') == 'quantity' and row.get('claim_id') == count['id'] and (row.get('path') == [])]
        selected = []
        content = [{'purpose': 'interpretation', 'runs': [{'text': 'The exact transformed row count is '}, {'ref': slot, 'display': {'style': 'raw', 'decimals': 0}}, {'text': '.'}]}]
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration, _operation_spec('transform_data', args, inputs)], authorization_permissions='all')
    if inline:
        reviewer.review_texts = {'The exact transformed row count is 2.'}
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('actual_count_and_method', 'submit_answer', {'products': selected, 'content': content})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and (has_number(body, count['label'], expected_rows) if not inline else 'The exact transformed row count is 2.' in body)
    assert marker not in body and '2099-01-01' not in body and ('PRIVATE_RECORD_' not in body) and ('实际变换方法' in body)
    assert ('部分变换配置详情未获' in body) is (not metadata)
    assert len(author.requests) == len(reviewer.audit_requests) == 1
    answer = loop._accepted_answer
    for kind, ref, prefix in [('claim', count['id'], 'target')] + ([('effect', effect['id'], 'details')] if metadata and (not inline) else []):
        actual = accepted_product_detail_paths(answer, kind, ref)
        assert [prefix, 'transform_method', 'operation'] in actual
        assert any((item[:3] == [prefix, 'transform_method', 'configuration'] for item in actual)) is metadata
        assert all(('parameters' not in item for item in actual))
    private = next((row for row in answer['source_snapshot']['claims'] if row['id'] == count['id']))
    assert private['target']['transform_method'] == expected and marker in private['scope']['time_scope']
    public, _ = build_view(answer, 'turn')
    assert marker not in encode(public) and '2099-01-01' not in encode(public) and ('PRIVATE_RECORD_' not in encode(public))
    pd.testing.assert_frame_equal(read_original_frame(loop, 'orders'), original_frame)
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    path = cfg.sessions_resolved / loop.session_id / reference['path']
    raw = path.read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    if inline:
        from data_agent.agent.analysis_state import load_analysis_state
        assert accepted_product_detail_paths(answer, 'effect', effect['id']) == []
        assert not any((row['kind'] == 'claim' and row.get('ref') != count['id'] and (row['disposition'] == 'accepted') for row in answer['render_trace']))
        displayed = visible_text(public['body'])
        assert 'group_aggregate' in displayed and marker not in displayed and (marker not in encode(public))
    message = next((row for row in load_session(loop.session_id)['messages'] if row.get('answer_ref') == reference))
    content = answer['body']
    assert marker not in content and 'PRIVATE_RECORD_' not in content
    assert path.read_bytes() == raw
    pd.testing.assert_frame_equal(read_original_frame(loop, 'orders'), original_frame)


@pytest.mark.parametrize('route', ['direct', 'automatic'])
@pytest.mark.parametrize('case', ['private_sort_field', 'literal_join_keys', 'literal_rename'])
def test_transform_configuration_uses_real_field_origins_without_exposing_private_or_normalizing_labels(core_engine, route, case):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.execution_authorization import publication_output_scope
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    private = 'PRIVATE_SORT_COLUMN_Alice'
    if case == 'private_sort_field':
        data = pd.DataFrame({'amount': [10, 20, 30], private: [3, 1, 2]})
        args = {'name': 'orders', 'operation': 'sort', 'sort_by': [private], 'ascending': False, 'save_as': 'child'}
        limits = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
        expected_n = 3
    elif case == 'literal_join_keys':
        data = pd.DataFrame({' left,key ': [1, 2, 3], 'amount': [10, 20, 30]})
        persist_original_data(loop, 'other', pd.DataFrame({'right,key': [1, 3], 'orders': [100, 300]}))
        args = {'name': 'orders', 'operation': 'merge', 'params': encode({'other_name': 'other', 'left_on': ' left,key ', 'right_on': 'right,key', 'how': 'inner'}), 'save_as': 'child'}
        limits = [{'source_ref': 'orders', 'fields': [' left,key '], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}, {'source_ref': 'other', 'fields': ['right,key'], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
        expected_n = 2
    else:
        data = pd.DataFrame({' amount ': [10, 20]})
        args = {'name': 'orders', 'operation': 'rename', 'rename_mapping': {' amount ': ' net '}, 'save_as': 'child'}
        limits = [{'source_ref': 'orders', 'fields': [' amount '], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
        expected_n = 2
    persist_original_data(loop, 'orders', data)
    original = 'Create the exact transformed child and report its true count. Keep field labels literal and private sort fields out of the delivered method details.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['child'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(datasets=tuple(['orders', 'other'] if case == 'literal_join_keys' else ['orders']), operations=('transformation',))
    for source in permission['sources']:
        source['allow_derived'] = True
    permission['output_limits'] = limits
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('literal_native_configuration', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, route, 'transform_data', args)
    assert rid and result['rows'] == expected_n
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    count, = [claim for claim in claims if claim['basis_refs'][0]['result_path'] == ['rows']]
    if case == 'literal_join_keys':
        assert result['transform_method']['configuration']['keys'] == [{'left': ' left,key ', 'right': 'right,key'}]
    if case == 'literal_rename':
        assert result['columns'] == [' net ']
        grant, = publication_output_scope(loop)[1]['child']
        assert grant['_field_origins'] == {' net ': [' amount ']}
    from data_agent.agent.publication.presentation_scope import product_detail_paths
    from data_agent.agent.publication.renderer import Renderer
    paths = product_detail_paths(publication_output_scope(loop), claims, [])[count['id']]
    base = ['target', 'transform_method', 'configuration']
    if case == 'private_sort_field':
        assert [*base, 'ascending'] in paths and [*base, 'by', 0] not in paths
    elif case == 'literal_join_keys':
        assert [*base, 'keys', 0, 'left'] in paths and [*base, 'keys', 0, 'right'] in paths
    else:
        assert [*base, 'renames', 0, 'source'] in paths and [*base, 'renames', 0, 'target'] in paths
    renderer = Renderer(product_detail_paths={count['id']: paths})
    renderer.bind_products([count])
    renderer.add_product('claim', count, context=claims, part_id='actual_literal_configuration', requirement_ids=[root['id']])
    assert private not in renderer.body
    if case == 'private_sort_field':
        assert '部分变换配置详情未获' in renderer.body
    if case == 'literal_join_keys':
        assert 'left,key' in renderer.body and 'right,key' in renderer.body
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('case', ['private_sort_field', 'literal_join_keys', 'literal_rename'])
def test_transform_configuration_uses_real_field_origins_without_exposing_private_or_normalizing_labels_publication(core_engine, case):
    import json
    import pandas as pd
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.execution_authorization import publication_output_scope
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    private = 'PRIVATE_SORT_COLUMN_Alice'
    if case == 'private_sort_field':
        data = pd.DataFrame({'amount': [10, 20, 30], private: [3, 1, 2]})
        args = {'name': 'orders', 'operation': 'sort', 'sort_by': [private], 'ascending': False, 'save_as': 'child'}
        limits = [{'source_ref': 'orders', 'fields': ['amount'], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
        expected_n = 3
    elif case == 'literal_join_keys':
        data = pd.DataFrame({' left,key ': [1, 2, 3], 'amount': [10, 20, 30]})
        persist_original_data(loop, 'other', pd.DataFrame({'right,key': [1, 3], 'orders': [100, 300]}))
        args = {'name': 'orders', 'operation': 'merge', 'params': encode({'other_name': 'other', 'left_on': ' left,key ', 'right_on': 'right,key', 'how': 'inner'}), 'save_as': 'child'}
        limits = [{'source_ref': 'orders', 'fields': [' left,key '], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}, {'source_ref': 'other', 'fields': ['right,key'], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
        expected_n = 2
    else:
        data = pd.DataFrame({' amount ': [10, 20]})
        args = {'name': 'orders', 'operation': 'rename', 'rename_mapping': {' amount ': ' net '}, 'save_as': 'child'}
        limits = [{'source_ref': 'orders', 'fields': [' amount '], 'row_scope': None, 'granularities': ['aggregate', 'metadata']}]
        expected_n = 2
    persist_original_data(loop, 'orders', data)
    original = 'Create the exact transformed child and report its true count. Keep field labels literal and private sort fields out of the delivered method details.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['child'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(datasets=tuple(['orders', 'other'] if case == 'literal_join_keys' else ['orders']), operations=('transformation',))
    for source in permission['sources']:
        source['allow_derived'] = True
    permission['output_limits'] = limits
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('literal_native_configuration', 'transform_data', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'transform_data', args)
    assert rid and result['rows'] == expected_n
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    count, = [claim for claim in claims if claim['basis_refs'][0]['result_path'] == ['rows']]
    if case == 'literal_join_keys':
        assert result['transform_method']['configuration']['keys'] == [{'left': ' left,key ', 'right': 'right,key'}]
    if case == 'literal_rename':
        assert result['columns'] == [' net ']
        grant, = publication_output_scope(loop)[1]['child']
        assert grant['_field_origins'] == {' net ': [' amount ']}
    runtime.publication_prompt(loop)
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    slot, = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] == count['id']]
    loop.auxiliary_llm_client = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], authorization_permissions='all')
    response = Response(tool_calls=[ToolCall('literal_configuration_count', 'submit_answer', {'products': [slot], 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and private not in body
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    paths = accepted_product_detail_paths(answer, 'claim', count['id'])
    base = ['target', 'transform_method', 'configuration']
    if case == 'private_sort_field':
        assert [*base, 'ascending'] in paths and [*base, 'by', 0] not in paths
        assert '部分变换配置详情未获' in body
    elif case == 'literal_join_keys':
        assert [*base, 'keys', 0, 'left'] in paths and [*base, 'keys', 0, 'right'] in paths
        assert 'left,key' in body and 'right,key' in body
    else:
        assert [*base, 'renames', 0, 'source'] in paths and [*base, 'renames', 0, 'target'] in paths
    assert private not in encode(build_view(answer, 'turn')[0]) and len(author.requests) == 1


@pytest.mark.parametrize('route', ['direct', 'automatic'])
@pytest.mark.parametrize('case', ['original_instants', 'midnight_only', 'one_contributor'])
def test_transform_from_daily_child_keeps_original_clock_for_count_and_configuration(core_engine, route, case):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00']), 'amount': [10, 20]}))
    original = 'Resample the source daily, sort the child by amount, and deliver its exact count with permitted method details. Preserve the original contributing clock.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['sorted_daily'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    daily = {'name': 'orders', 'operation': 'resample', 'date_col': 'when', 'freq': 'D', 'resample_agg': {'amount': 'sum'}, 'save_as': 'daily'}
    args = {'name': 'daily', 'operation': 'sort', 'sort_by': ['amount'], 'ascending': False, 'save_as': 'sorted_daily'}
    window = {'start_date': '2026-09-01T09:00:00', 'end_date': '2026-09-01T10:00:00', 'filters': {'date_column': 'when'}}
    if case == 'midnight_only':
        window.update(start_date='2026-09-01T00:00:00', end_date='2026-09-01T00:00:01')
    if case == 'one_contributor':
        window['end_date'] = '2026-09-01T09:00:00'
    permission = scope(operations=('transformation',))
    permission['sources'][0]['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['when', 'amount'], 'row_scope': window, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('original_clock_daily', 'transform_data', daily)])
    _, first = native_tool_receipt(loop, route, 'transform_data', daily)
    rid, result = native_tool_receipt(loop, route, 'transform_data', args)
    assert first['measurement_records'] == [{'when': '2026-09-01T00:00:00.000', 'amount': 30}]
    assert read_original_frame(loop, 'sorted_daily').to_json(orient='records', date_format='iso') == '[{"when":"2026-09-01T00:00:00.000","amount":30}]'
    assert result['rows'] == 1 and result['transform_method']['configuration'] == {'by': ['amount'], 'ascending': False}
    assert read_original_frame(loop, 'sorted_daily')['amount'].tolist() == [30]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    count, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['rows']]
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    output_scope = publication_output_scope(loop)
    rows = catalogue(claims, state=loop.context.analysis_state)
    allowed = case == 'original_instants'
    assert (count['id'] not in disclosure_exclusions(*output_scope, rows, claims, [], [])) is allowed
    paths = product_detail_paths(output_scope, claims, [])[count['id']]
    base = ['target', 'transform_method', 'configuration']
    assert ([*base, 'by', 0] in paths) is allowed and ([*base, 'ascending'] in paths) is allowed
    assert count['value'] == 1 and len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('case', ['original_instants', 'midnight_only', 'one_contributor'])
def test_transform_from_daily_child_keeps_original_clock_for_count_and_configuration_publication(core_engine, case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00']), 'amount': [10, 20]}))
    original = 'Resample the source daily, sort the child by amount, and deliver its exact count with permitted method details. Preserve the original contributing clock.'
    root = native_operation_request(loop, original, ['transform_data'])
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['sorted_daily'], 'quantity': 'rows'}}
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    daily = {'name': 'orders', 'operation': 'resample', 'date_col': 'when', 'freq': 'D', 'resample_agg': {'amount': 'sum'}, 'save_as': 'daily'}
    args = {'name': 'daily', 'operation': 'sort', 'sort_by': ['amount'], 'ascending': False, 'save_as': 'sorted_daily'}
    window = {'start_date': '2026-09-01T09:00:00', 'end_date': '2026-09-01T10:00:00', 'filters': {'date_column': 'when'}}
    if case == 'midnight_only':
        window.update(start_date='2026-09-01T00:00:00', end_date='2026-09-01T00:00:01')
    if case == 'one_contributor':
        window['end_date'] = '2026-09-01T09:00:00'
    permission = scope(operations=('transformation',))
    permission['sources'][0]['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['when', 'amount'], 'row_scope': window, 'granularities': ['aggregate', 'metadata']}]
    author = authorize_existing_request(loop, permitted=['transform_data'], business_scope=permission, proposed=[ToolCall('original_clock_daily', 'transform_data', daily)])
    _, first = native_tool_receipt(loop, 'registry', 'transform_data', daily)
    rid, result = native_tool_receipt(loop, 'registry', 'transform_data', args)
    assert first['measurement_records'] == [{'when': '2026-09-01T00:00:00.000', 'amount': 30}]
    assert read_original_frame(loop, 'sorted_daily').to_json(orient='records', date_format='iso') == '[{"when":"2026-09-01T00:00:00.000","amount":30}]'
    assert result['rows'] == 1 and result['transform_method']['configuration'] == {'by': ['amount'], 'ascending': False}
    assert read_original_frame(loop, 'sorted_daily')['amount'].tolist() == [30]
    receipt = next((row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid))
    claims, _ = read_products(loop.context.analysis_state, receipt)
    count, = [row for row in claims if row['basis_refs'][0]['result_path'] == ['rows']]
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    allowed = case == 'original_instants'
    prefix = ['target', 'transform_method', 'configuration']
    assert ([*prefix, 'by', 0] in read.product_detail_paths[count['id']]) is allowed
    assert ([*prefix, 'ascending'] in read.product_detail_paths[count['id']]) is allowed
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'claim' and row['ref'] == count['id']]
    assert bool(selected) is allowed
    loop.auxiliary_llm_client = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=allowed, authorization_permissions='all')
    response = Response(tool_calls=[ToolCall('original_clock_count', 'submit_answer', {'products': selected, 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and ('实际变换方法' in body) is allowed
    answer = loop._accepted_answer
    assert next((row for row in answer['source_snapshot']['claims'] if row['id'] == count['id']))['value'] == 1
    assert ([*prefix, 'by', 0] in accepted_product_detail_paths(answer, 'claim', count['id'])) is allowed
    public = build_view(answer, 'turn')[0]
    assert len(author.requests) == 1
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == raw
    assert len(author.requests) == 1


@pytest.mark.parametrize('route',['registry','direct','automatic'])
@pytest.mark.parametrize('case',['cross','self_merge'])
def test_actual_cross_and_self_merge_keys_keep_both_source_field_roles(core_engine,route,case):
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.execution_authorization import publication_output_scope
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    from tests.support.execution_authorization import authorize_existing_request
    loop,cfg=core_engine
    persist_original_data(loop,'orders',pd.DataFrame({'id':[1,2],'right_id':[2,1],'amount':[10,20]}))
    p={'other_name':'orders','left_on':'id','right_on':'right_id','how':'inner'}
    inputs=['orders']
    if case=='cross':
        persist_original_data(loop,'other',pd.DataFrame({'id':[8,9],'amount':[100,200]}))
        p={'other_name':'other','how':'cross'};inputs.append('other')
    args={'name':'orders','operation':'merge','params':json.dumps(p),'save_as':'joined'}
    native_operation_request(loop,'Perform the exact authorized join; preserve literal keys, both input roles, and actual row values.',['transform_data'])
    permission=scope(datasets=tuple(inputs),operations=('transformation',))
    for source in permission['sources']:source['allow_derived']=True
    authorize_existing_request(loop,permitted=['transform_data'],business_scope=permission,
        proposed=[ToolCall('actual_cross_or_self_merge','transform_data',args)])
    rid,result=native_tool_receipt(loop,route,'transform_data',args)
    child=read_original_frame(loop,'joined')
    assert result['rows']==(4 if case=='cross' else 2)
    assert child['amount_x'].tolist()==([10,10,20,20] if case=='cross' else [10,20])
    assert child['amount_y'].tolist()==([100,200,100,200] if case=='cross' else [20,10])
    assert result['transform_method']['configuration']['keys']==([] if case=='cross' else [{'left':'id','right':'right_id'}])
    grants=publication_output_scope(loop)[1]['joined']
    left,=[grant for grant in grants if grant['source_ref']=='orders']
    assert left['_field_origins']['id_x']==['id'] and left['_field_origins']['amount_x']==['amount']
    right=left if case=='self_merge' else next(grant for grant in grants if grant['source_ref']=='other')
    assert right['_field_origins']['id_y']==['id'] and right['_field_origins']['amount_y']==['amount']
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    count,=[claim for claim in claims if claim['basis_refs'][0]['result_path']==['rows']]
    assert count['value']==len(child) and count['target']['transform_method']==result['transform_method']
