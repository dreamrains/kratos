from tests.support.source_units import external_source_write
import data_agent.agent.publication.answer_source as _owner_data_agent_agent_publication_answer_source
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_draft, component_snapshot
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
"""Native operation effects, file and skill ownership, and prior answer reuse."""

import json

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA, encode

from tests.support.native_publication_cases import _operation_spec, _s1_register, declared_product_ids, declared_delivery_gaps
from tests.support.publication_runtime import native_operation_request, native_tool_receipt, native_terminal_draft
from tests.test_trusted_publication_semantics import engine, execute


@pytest.mark.parametrize("tool,args",[('derive_features', {'name': 'orders', 'feature_type': 'lag_features', 'columns': 'amount', 'params': '{"lag_periods":[1]}', 'save_as': 'features'}), ('clean_data', {'name': 'orders', 'deduplicate': True}), ('apply_type_conversion', {'name': 'orders', 'column': 'amount', 'target_type': 'numeric'}), ('derive_field', {'name': 'orders', 'field_name': 'double', 'expression': 'amount * 2'})])
def test_operation_effect_closes_original_target_without_data_fact_claim(engine,tool,args):
    loop,_=engine
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[])
    datasets=["orders"] if "name" in args else []
    if datasets:
        _s1_register(loop,"只执行指定操作，不做统计分析",[_operation_spec(tool,args,datasets)])
        rid,result=execute(loop,tool,args)
    else:
        native_operation_request(loop,"只执行指定操作，不做统计分析",[tool])
        rid,result=native_tool_receipt(loop,"registry",tool,args)
    snapshot = component_snapshot(loop) if datasets else _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    host=snapshot.as_dict();req=host["requirements"][0]
    assert req["gap"] is None and req["claim_ids"]==[]
    assert len([e for e in host["effects"] if e["receipt_id"]==rid])==1
    effect=next(e for e in host["effects"] if e["receipt_id"]==rid)
    assert effect["action"]==tool and effect["session_id"]==loop.session_id
    if datasets:assert effect['id'] in declared_product_ids(host, 'effect')
    else:assert req["request_root"] and req["effect_ids"]==[]
    raw=encode({'schema': CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': [req['id']], 'parts': [{'kind': 'effect', 'ref': effect['id']}]}]})
    if datasets:
        # Explicit component obligations test the original effect settlement;
        # current canonical B is separately exercised below for actual requests.
        from data_agent.agent.publication.service import PublicationService
        from tests.test_trusted_publication_pipeline import accept_all
        answer=compose_component(PublicationService(snapshot,auditor=accept_all), sections=json.loads(raw)['sections']).as_dict()
        body=answer['body']
    else:
        body,error=_publication_owner.publish(loop,native_terminal_draft(loop,product_refs=[('effect',effect['id'])]))
        assert error is None
        answer=loop._accepted_answer
    assert answer["requirement_outcomes"][0]["status"]=="answered"
    assert any(t["kind"]=="effect" and t["disposition"]=="accepted" for t in answer["render_trace"])
    assert "操作完成" in body and "单位未知" not in body
    assert encode(effect['arguments']) not in body and effect['permission_scope'] not in body



@pytest.mark.parametrize("fault",["parameters","parent","changed_object","missing_predispatch","foreign_session"])
def test_operation_effect_rejects_mismatched_parameters_parent_object_and_authority(engine,fault):
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,_=engine;args={"name":"orders","feature_type":"lag_features","columns":"amount","save_as":"features"}
    declared=dict(args,feature_type="rolling_features") if fault=="parameters" else args
    _s1_register(loop,"只创建指定派生对象",[_operation_spec("derive_features",declared,["orders"])])
    rid,result=execute(loop,"derive_features",args)
    if fault=="parameters":
        row=component_snapshot(loop).as_dict()['requirements'][0]
        assert declared_delivery_gaps(loop) and not declared_product_ids(component_snapshot(loop).as_dict(), 'effect'),row
        assert resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)['arguments']==dict(args,params='')
        return
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    if fault=="parent":receipt["operation_binding"]["source_data_identities"]["orders"]["version_id"]="foreign_parent"
    if fault=="missing_predispatch":receipt.pop("operation_binding",None)
    if fault=="changed_object":
        from data_agent.agent.execution_authorization import require_tool_permission
        require_tool_permission(loop,'preview_data',{'name':'features'})
        external_source_write(loop,"features",pd.DataFrame({"amount":[1]}))
    with pytest.raises(ValueError):resolve_operation_effect(session_id="other" if fault=="foreign_session" else loop.session_id,receipt_id=rid)


def test_nondata_operation_delivery_does_not_require_an_invented_dataset(engine):
    from data_agent.agent.delivery_contracts import normalize_delivery
    delivery=normalize_delivery({'requirement_id':'original','kind':'operation','label':'export',
        'scope':{'operation':{'action':'export_conversation','arguments':{'title':'original','format':'markdown'}}}})
    assert not delivery['scope'].get('datasets')
    assert delivery['scope']['operation']['action']=='export_conversation'











def test_operation_effect_producers_are_serialized_write_capabilities():
    from data_agent.tools.registry import registry,get_read_only_tools
    from data_agent.agent.operation_contracts import OPERATION_TOOLS
    overlap = OPERATION_TOOLS & get_read_only_tools(registry)
    assert not overlap, sorted(overlap)


def test_auto_type_conversion_effect_default_schema_roundtrip(engine):
    loop,_=engine;args={"name":"orders","auto":True}
    _s1_register(loop,"自动类型转换",[_operation_spec("apply_type_conversion",args,["orders"])])
    execute(loop,"apply_type_conversion",args)
    assert declared_product_ids(component_snapshot(loop).as_dict(), 'effect')




def test_withdrawn_operation_effect_cannot_be_reassigned_by_draft(engine):
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.service import PublicationService
    loop,_=engine;args={"title":"original","format":"markdown"}
    native_operation_request(loop,"导出指定会话",["export_conversation"]);native_tool_receipt(loop,"registry","export_conversation",args)
    from tests.support.publication_runtime import finish_deferred_report
    finish_deferred_report(loop,"导出指定会话",args)
    host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict();req=host["requirements"][0];req["effect_ids"]=[host["effects"][0]["id"]];req["withdrawn"]=True
    host["requirements"].append(dict(req,id="other",text="导出另一会话",effect_ids=[],product_effect_ids=[],withdrawn=False,gap={"status":"not_computed","reason":"无对应效果"}))
    snap=freeze_host_snapshot(**host)
    answer=compose_component(PublicationService(snap), sections=_component_json.loads(encode({'schema': CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': ['other'], 'parts': [{'kind': 'effect', 'ref': req['effect_ids'][0]}]}]})).get('sections', [])).as_dict()
    assert any(i["code"]=="unbound_deliverable_ref" for i in answer["issues"])
    assert not any(t["kind"]=="effect" and t["disposition"]=="accepted" for t in answer["render_trace"])


def test_measurement_delivery_requires_its_actual_dataset(engine):
    from data_agent.agent.delivery_contracts import normalize_delivery
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError):
        normalize_delivery({'requirement_id':'original','kind':'measurement','label':'count',
            'scope':{'quantity':'rows'}})
