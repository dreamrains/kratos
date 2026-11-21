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

from tests.support.native_publication_cases import _operation_spec, _s1_register
from tests.support.publication_runtime import native_operation_request, native_tool_receipt, native_terminal_draft
from tests.test_trusted_publication_semantics import engine, execute


@pytest.mark.parametrize("tool,args",[
    ("derive_features",{"name":"orders","feature_type":"lag_features","columns":"amount","params":'{"lag_periods":[1]}',"save_as":"features"}),
    ("clean_data",{"name":"orders","deduplicate":True}),
    ("apply_type_conversion",{"name":"orders","column":"amount","target_type":"numeric"}),
    ("derive_field",{"name":"orders","field_name":"double","expression":"amount * 2"}),
    ("write_file",{"path":"note.txt","content":"中文效果"}),
])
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
    if datasets:assert effect["id"] in req["effect_ids"]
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



@pytest.mark.parametrize("fault",["parameters","parent","changed_object","missing_predispatch","foreign_session"])
def test_operation_effect_rejects_mismatched_parameters_parent_object_and_authority(engine,fault):
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,_=engine;args={"name":"orders","feature_type":"lag_features","columns":"amount","save_as":"features"}
    declared=dict(args,feature_type="rolling_features") if fault=="parameters" else args
    _s1_register(loop,"只创建指定派生对象",[_operation_spec("derive_features",declared,["orders"])])
    if fault=="parameters":
        assert json.loads(loop._current_task_scope_guard("derive_features",args))["error_type"]=="operation_plan_required"
        assert not loop.context.workspace._publication_dataset_exists("features");return
    rid,result=execute(loop,"derive_features",args)
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    if fault=="parent":receipt["operation_binding"]["source_data_identities"]["orders"]["version_id"]="foreign_parent"
    if fault=="missing_predispatch":receipt.pop("operation_binding",None)
    if fault=="changed_object":
        loop.prepare_for_bound_upload()
        loop.context.workspace.add("features",pd.DataFrame({"amount":[1]}))
    with pytest.raises(ValueError):resolve_operation_effect(session_id="other" if fault=="foreign_session" else loop.session_id,receipt_id=rid)


def test_operation_plan_allows_no_dataset_only_for_exact_nondata_operation(engine):
    from data_agent.agent.analysis_plan_contracts import analysis_plan_schema
    from jsonschema import Draft7Validator
    loop,_=engine
    _s1_register(loop,"写入指定内容",[_operation_spec("write_file",{"path":"note.txt","content":"hello"})])
    step=loop.context.analysis_state.analysis_plan["method_plan"][0]
    assert step["dataset_inputs"]==[]
    bad=dict(loop.context.analysis_state.analysis_plan)
    bad["method_plan"]=[dict(step,required_deliveries=[dict(step["required_deliveries"][0],kind="table",scope={"datasets":["orders"]})])]
    assert not Draft7Validator(analysis_plan_schema()).is_valid(bad)


@pytest.mark.parametrize("action",["load_skill","unload_skill","enable_skill","disable_skill","delete_skill"])
def test_operation_skill_effect_uses_actual_configured_state_without_dataset(engine,tmp_path,monkeypatch,action):
    from data_agent.skills.loader import SkillLoader
    import data_agent.tools.skill_tools as skill_tools
    loop,_=engine;directory=tmp_path/"isolated_skills";file=directory/"fixture"/"SKILL.md";file.parent.mkdir(parents=True)
    file.write_text("---\nname: fixture\nenabled: true\n---\nfixture instructions",encoding="utf-8")
    loader=SkillLoader(directory);loader.discover();monkeypatch.setattr(skill_tools,"_loader",lambda:loader)
    if action in {"unload_skill","disable_skill","delete_skill"}:loader.load("fixture")
    if action=="enable_skill":loader.set_enabled("fixture",False)
    args={"name":"fixture"};native_operation_request(loop,"执行指定扩展管理操作",[action])
    rid,result=native_tool_receipt(loop,"registry",action,args);host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict();req=host["requirements"][0]
    assert not req["gap"] and not req["claim_ids"] and req["request_root"]
    assert not req["effect_ids"] and len(host["effects"])==1
    effect=next(e for e in host["effects"] if e["receipt_id"]==rid)
    assert effect["object"]["identity"]==result["state"] and effect["permission_scope"]==("current_session_skills" if action in {"load_skill","unload_skill"} else "configured_global_skills")
    assert not effect["data_identities"]
    if action=="delete_skill":assert not file.exists() and not result["state"]["exists"]


@pytest.mark.parametrize("fault",[None,"changed_file","wrong_session_path","no_plan","forged_ref"])
def test_operation_file_effect_requires_actual_bytes_scope_and_dispatch(engine,fault):
    from data_agent.tools.file_ops import write_file
    from data_agent.agent.operation_effects import resolve_operation_effect
    loop,cfg=engine
    from tests.support.publication_runtime import _NativeProductModel
    loop.auxiliary_llm_client=_NativeProductModel('explicit fact mechanism review',None,None,{},[])
    if fault=="no_plan":
        assert json.loads(loop._current_task_scope_guard("write_file",{"path":"x.txt","content":"hello"}))["error_type"]=="operation_plan_required";return
    path="output/x.txt" if fault!="wrong_session_path" else "sessions/other/output/x.txt"
    if fault!="wrong_session_path":write_file("x.txt","before\n")
    args={"path":path,"old_text":"before","new_text":"after"}
    native_operation_request(loop,"编辑指定文件",["edit_file"])
    if fault=="wrong_session_path":
        with pytest.raises(ValueError):native_tool_receipt(loop,"registry","edit_file",args)
        return
    rid,result=native_tool_receipt(loop,"registry","edit_file",args);file=cfg.sessions_resolved/loop.session_id/"output/x.txt"
    assert file.read_text(encoding="utf-8")=="after\n"
    if fault=="changed_file":
        file.write_text("tampered",encoding="utf-8")
        with pytest.raises(ValueError):resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
        assert not _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()["effects"]
        return
    snap=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop);req=snap.as_dict()["requirements"][0]
    effect=next(e for e in snap.as_dict()["effects"] if e["receipt_id"]==rid)
    if fault=="forged_ref":
        from data_agent.agent.publication.contracts import ContractError
        with pytest.raises(ContractError) as rejected:
            native_terminal_draft(loop,product_refs=[('effect',effect['id'])],extra_slots=['unoffered_effect'])
        assert rejected.value.code=='typed_terminal_schema'
        assert not loop.context.analysis_state.accepted_answers
        assert file.read_text(encoding='utf-8')=='after\n'
        return
    body,error=_publication_owner.publish(loop,native_terminal_draft(loop,product_refs=[('effect',effect['id'])]))
    assert error is None and loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"



def test_operation_file_changed_after_publication_cannot_commit_success(engine):
    loop,cfg=engine;args={"path":"x.txt","content":"before"}
    native_operation_request(loop,"写入指定内容",["write_file"])
    rid,_=native_tool_receipt(loop,"registry","write_file",args);snap=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    req=snap.as_dict()["requirements"][0];effect=next(e for e in snap.as_dict()["effects"] if e["receipt_id"]==rid)
    body,error=_publication_owner.publish(loop,native_terminal_draft(loop,product_refs=[('effect',effect['id'])]));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    (cfg.sessions_resolved/loop.session_id/"output/x.txt").write_text("changed",encoding="utf-8")
    assert _publication_owner.commit(loop,{"role":"assistant"},body) and not loop.context.analysis_state.accepted_answers


def test_operation_invalid_or_nonexistent_skill_cannot_produce_success_receipt(engine,tmp_path,monkeypatch):
    from data_agent.skills.loader import SkillLoader
    from data_agent.tools.registry import registry
    import data_agent.tools.skill_tools as skill_tools
    loop,_=engine;loader=SkillLoader(tmp_path/"empty_skills");monkeypatch.setattr(skill_tools,"_loader",lambda:loader)
    for action in ("load_skill","unload_skill","enable_skill","disable_skill","delete_skill"):
        result=registry.execute(action,{"name":"missing"})
        assert result.data.get("error") and not result.data.get("state")


def test_operation_effect_producers_are_serialized_write_capabilities():
    from data_agent.tools.registry import registry,get_read_only_tools
    from data_agent.agent.operation_contracts import OPERATION_TOOLS
    overlap = OPERATION_TOOLS & get_read_only_tools(registry)
    assert not overlap, sorted(overlap)


def test_auto_type_conversion_effect_default_schema_roundtrip(engine):
    loop,_=engine;args={"name":"orders","auto":True}
    _s1_register(loop,"自动类型转换",[_operation_spec("apply_type_conversion",args,["orders"])])
    execute(loop,"apply_type_conversion",args)
    assert component_snapshot(loop).as_dict()["requirements"][0]["effect_ids"]


@pytest.mark.parametrize("changed",[False,True])
def test_operation_prior_answer_keeps_effect_identity_and_invalidates_changed_file(engine,changed):
    from copy import deepcopy
    from tests.support.publication_runtime import _NativeProductModel,NativeRewriteModel,published_refs
    from tests.support.review_observation import observed_turn
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,cfg=engine;args={"path":"note.txt","content":"original"}
    model=_NativeProductModel('',None,'write_file',args,[_operation_spec('write_file',args)])
    loop.client=loop.auxiliary_llm_client=model
    observed_turn(loop,'创建note.txt文件，内容为original。')
    ref=loop.context.analysis_state.accepted_answers[-1];original=read_answer(loop.session_id,ref)
    raw=(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()
    effect_id,=published_refs(original,'effect')
    effect,=[e for e in original['source_snapshot']['effects'] if e['id']==effect_id]
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    if changed:(cfg.sessions_resolved/loop.session_id/"output/note.txt").write_text("changed",encoding="utf-8")
    if changed:
        with pytest.raises(ValueError):_owner_data_agent_agent_publication_answer_source._baseline_product_views(loop,ref)
        assert len(loop.context.analysis_state.accepted_answers)==1
    else:
        rewrite=NativeRewriteModel();rewrite.terminal_content=[{'purpose':'interpretation','text':'文件保留刚才写入的原内容和来源，操作效果没有变化。'}]
        loop.client=loop.auxiliary_llm_client=rewrite
        result=observed_turn(loop,'展示并解释刚才创建的文件，保留同一效果。')
        answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert published_refs(answer,'effect')==[effect_id] and not published_refs(answer,'claim'),result
        assert next(e for e in answer['source_snapshot']['effects'] if e['id']==effect_id)==effect
        assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert loop.context.analysis_state.tool_receipts==receipts
    assert read_answer(loop.session_id,ref)==original and (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw


def test_withdrawn_operation_effect_cannot_be_reassigned_by_draft(engine):
    from data_agent.agent.publication.contracts import HostSnapshot
    from data_agent.agent.publication.service import PublicationService
    loop,_=engine;args={"path":"note.txt","content":"original"}
    native_operation_request(loop,"创建指定文件",["write_file"]);native_tool_receipt(loop,"registry","write_file",args)
    host=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict();req=host["requirements"][0];req["effect_ids"]=[host["effects"][0]["id"]];req["withdrawn"]=True
    host["requirements"].append(dict(req,id="other",text="创建另一文件",effect_ids=[],product_effect_ids=[],withdrawn=False,gap={"status":"not_computed","reason":"无对应效果"}))
    snap=freeze_host_snapshot(**host)
    answer=compose_component(PublicationService(snap), sections=_component_json.loads(encode({'schema': CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': ['other'], 'parts': [{'kind': 'effect', 'ref': req['effect_ids'][0]}]}]})).get('sections', [])).as_dict()
    assert any(i["code"]=="unbound_deliverable_ref" for i in answer["issues"])
    assert not any(t["kind"]=="effect" and t["disposition"]=="accepted" for t in answer["render_trace"])


def test_operation_plan_id_reuse_empty_dataset_input_keeps_existing_delivery(engine):
    from copy import deepcopy
    from data_agent.tools.registry import registry
    loop,_=engine
    _s1_register(loop,"只写指定文件",[_operation_spec("write_file",{"path":"note.txt","content":"original"})])
    plan=deepcopy(loop.context.analysis_state.analysis_plan)
    plan["requirement_revision"]=loop.context.analysis_state.requirement_revision
    plan["method_plan"][0]["required_deliveries"]=[{"id":d["id"]} for d in plan["method_plan"][0]["required_deliveries"]]
    from data_agent.tools.analysis_flow import commit_analysis_plan
    result=commit_analysis_plan(plan)
    assert not result.get("error"),result
    assert loop.context.analysis_state.analysis_plan["method_plan"][0]["dataset_inputs"]==[]


def test_nonoperation_delivery_id_still_requires_actual_dataset_inputs(engine):
    from copy import deepcopy
    from data_agent.tools.registry import registry
    loop,_=engine
    _s1_register(loop,"计算当前记录数",[{"kind":"measurement","scope":{"datasets":["orders"],"quantity":"rows"}}])
    plan=deepcopy(loop.context.analysis_state.analysis_plan)
    plan["requirement_revision"]=loop.context.analysis_state.requirement_revision
    step=plan["method_plan"][0];step["dataset_inputs"]=[]
    step["required_deliveries"]=[{"id":d["id"]} for d in step["required_deliveries"]]
    from data_agent.tools.analysis_flow import commit_analysis_plan
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as rejected:commit_analysis_plan(plan)
    assert rejected.value.code=='invalid_independent_binding'
