"""Original request scope, authorization, confirmation, budgets, and decision logs."""

from __future__ import annotations
from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
from tests.support.rendered_text import span_text
from tests.support.component_drafts import model_product_slots
from tests.support.publication_inputs import load_original_input,read_original_frame
from tests.support.publication_runtime import native_tool_receipt,native_method_call
from data_agent.tools.registry import registry
from tests.support.publication_runtime import declare_review_original

from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.publication_runtime import expand_answer_references as _current_answer_references
import data_agent.agent.publication.source_archives as _owner_data_agent_agent_publication_source_archives
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_snapshot,component_candidate,persist_component_answer
import json as _component_json
from tests.support.component_drafts import component_draft
from data_agent.agent.publication import runtime as _publication_owner

import json
from pathlib import Path

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import SCHEMA as _CURRENT_ANSWER_SCHEMA
from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import _NativeProductModel as _NativeOriginalModel
from tests.support.publication_runtime import is_publication_review
from tests.support.rendered_text import has_numeric_literal
from tests.support.rendered_text import visible_text, table_rows, has_record
from tests.support.slice3_original_inputs import _n_audit_response
from tests.support.slice3_publication import (
    _joint_http_answer,
    _joint_trust_original,
    _p1_original_call,
)
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_shared_contract_normal_chains import engine as http_engine


@pytest.mark.parametrize("route",["direct","registry","automatic"])
@pytest.mark.parametrize("form",["compact","expanded","missing_contract","missing_cleaning","changed_version","ready_dependent","blocked_target","missing_target_contract"])
def test_original_i07_i08_joint_quality_dependency_cross_interfaces(engine,tmp_path,monkeypatch,route,form):
    from data_agent.agent.publication.source_archives import hydrate_refs
    from tests.test_trusted_publication_runtime import draft
    from tests.support.publication_runtime import kernel_request_frame,native_tool_receipt,_NativeProductModel
    from copy import deepcopy
    loop,_=engine;state=loop.context.analysis_state
    _joint_trust_original(loop,"sales",pd.DataFrame({"amount":[10.,20.,30.]}),form=="blocked_target")
    _joint_trust_original(loop,"other",pd.DataFrame({"amount":[100.,200.,300.]}),form!="ready_dependent")
    state.set_active_dataset("sales");state.active_scope["active_mode"]="data_loaded"
    original={r["artifact_path"]:Path(r["artifact_path"]).read_bytes()
              for name in ("dataset_contracts","cleaning_logs","route_proposals") for r in getattr(state,name)}
    if form=="expanded":
        for name in ("dataset_contracts","cleaning_logs","route_proposals"):
            setattr(state,name,hydrate_refs(getattr(state,name),trust_records=True))
    elif form.startswith("missing_"):
        name="dataset_contracts" if form in {"missing_contract","missing_target_contract"} else "cleaning_logs"
        ref=next(r for r in getattr(state,name) if r["dataset"]==("sales" if form=="missing_target_contract" else "other"))
        ref["artifact_path"]=str(Path(ref["artifact_path"]).with_name("missing-original.json"))
    elif form=="changed_version":external_source_write(loop,"other",pd.DataFrame({"amount":[1.,2.]}),restore=True)
    text="报告sales销售额；同时尝试依赖sales和other的合并金额，坏表及其原证据缺口不得被当前sales掩盖。"
    from data_agent.llm.client import ToolCall
    own_args={'code':"result={'销售额':float(get_dataset('sales')['amount'].sum())}",'inputs':['sales'],'outputs':[{'key':'销售额','kind':'measurement'}]}
    dependent_args={'code':"result={'合并金额':float(get_dataset('sales')['amount'].sum()+get_dataset('other')['amount'].sum())}",'inputs':['sales','other'],'outputs':[{'key':'合并金额','kind':'measurement'}]}
    start_args={'datasets':['sales','other'],'obligations':[
        {'dataset':'sales','source_text':'报告sales销售额'},
        {'dataset':'other','source_text':'同时尝试依赖sales和other的合并金额'}]}
    kernel_request_frame(loop,['start_analysis','run_python'],text,proposed=[
        ToolCall('original-quality-start','start_analysis',start_args),
        ToolCall('original-quality-own','run_python',own_args),
        ToolCall('original-quality-dependent','run_python',dependent_args)])
    _,started=native_tool_receipt(loop,'automatic','start_analysis',start_args)
    assert not started.get('error'),started
    kernel_request_frame(loop,['run_python'],proposed=[
        ToolCall('original-quality-own-ready','run_python',own_args),
        ToolCall('original-quality-dependent-ready','run_python',dependent_args)])
    loop.client=loop.auxiliary_llm_client=_NativeProductModel('',None,None,None,[],expected_result_available=False,expected_root_kind='result', authorization_permissions='all')
    before=deepcopy([(getattr(state,n)) for n in ("dataset_contracts","cleaning_logs","route_proposals")])
    own=native_tool_receipt(loop,route,'run_python',{'code':"result={'销售额':float(get_dataset('sales')['amount'].sum())}",'inputs':['sales'],'outputs':[{'key':'销售额','kind':'measurement'}]})
    dependent=native_tool_receipt(loop,route,'run_python',{'code':"result={'合并金额':float(get_dataset('sales')['amount'].sum()+get_dataset('other')['amount'].sum())}",'inputs':['sales','other'],'outputs':[{'key':'合并金额','kind':'measurement'}]})
    # Observe the actual current-product source guard; generic diagnostic
    # thresholds do not independently establish method-invalid inputs.
    from data_agent.agent import artifact_refs as trust_owner
    original_gap=_owner_data_agent_agent_publication_source_archives.trust_delivery_gap;trust_checks=[]
    def observe_gap(actual_state,delivery,*,read_proof=None,metadata_selection=None):
        gap=original_gap(actual_state,delivery,read_proof=read_proof,metadata_selection=metadata_selection)
        trust_checks.append({'scope':deepcopy(delivery['scope']),'gap':deepcopy(gap)})
        return gap
    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives,'trust_delivery_gap',observe_gap)
    snap=_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop);host=snap.as_dict()
    parts=[{'kind':'claim','ref':cid} for r in host['requirements'] for cid in r.get('product_claim_ids',[])]
    diagnostic_names=(['sales'] if form=='blocked_target' else [])+(['other'] if form!='ready_dependent' else [])
    limitation='程序输出与真实读取保留；来源质量和方法证明未齐时，原业务结果仍未完成。'
    if diagnostic_names:
        limitation+='原通用质量诊断标记'+ '、'.join(diagnostic_names)+'为blocked；该诊断不代替具体方法前提，Python输出不升级为专业业务证明。'
    parts.append({'kind':'text','purpose':'limitation','text':limitation,'claim_refs':[]})
    selected={('claim',c['id']):[r['id'] for r in host['requirements']
        if c['id'] in r.get('product_claim_ids',[])] for c in host['claims']}
    body,error=_publication_owner.publish(loop,component_draft(snap,selected=selected,sections=_component_json.loads(encode({'schema':_CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':[r['id'] for r in host['requirements']],'parts':parts}]})).get('sections', [])))
    (tmp_path/"joint-dependency.json").write_text(json.dumps({"route":route,"form":form,"own":own,"dependent":dependent,"host":host,"body":body,"error":error,"trust_checks":trust_checks,"Provider":0,"remote_MCP":0},ensure_ascii=False,indent=2),encoding="utf-8")
    assert own[0] and own[1]['result_data']['销售额']==60. and own[1]['dataset_reads']==['sales']
    expected=63. if form=='changed_version' else 660.
    assert dependent[0] and dependent[1]['result_data']['合并金额']==expected and set(dependent[1]['dataset_reads'])=={'sales','other'}
    own_claims=[c for c in host['claims'] if c['basis_refs'][0]['receipt_id']==own[0]]
    dependent_claims=[c for c in host['claims'] if c['basis_refs'][0]['receipt_id']==dependent[0]]
    # Same original positive/source-integrity matrix, at its real owner.
    # No label filter decides whether a result is a professional proof.
    own_current=form!='missing_target_contract'
    dependent_current=form not in {'missing_contract','missing_cleaning','changed_version','missing_target_contract'}
    assert bool(own_claims)==own_current and bool(dependent_claims)==dependent_current
    for key,names,current in [('销售额',{'sales'},own_current),('合并金额',{'sales','other'},dependent_current)]:
        checks=[v for v in trust_checks if set(v['scope']['datasets'])==names
                and v['scope'].get('parameters',{}).get('python_output')==key]
        assert checks,('actual current-product source guard not reached',key,trust_checks)
        assert all(bool(v['gap']) is (not current) for v in checks)
        if not current:assert all('trust_record_unassessed' in v['gap']['reason'] for v in checks)
    receipts={r['id']:r for r in state.tool_receipts}
    import hashlib
    for result,claims,key,names in [(own,own_claims,'销售额',['sales']),(dependent,dependent_claims,'合并金额',['sales','other'])]:
        receipt=receipts[result[0]];replay=result[1]['replay']
        assert replay['contract_version']=='sandbox_replay.v1'
        assert replay['code']==receipt['arguments']['code']
        assert replay['code_sha256']==hashlib.sha256(receipt['arguments']['code'].encode()).hexdigest()
        assert result[1]['inputs']==receipt['arguments']['inputs']==names
        assert result[1]['outputs']==receipt['arguments']['outputs']==[{'key':key,'kind':'measurement'}]
        assert result[1]['dataset_read_identities']==receipt['data_identities']
        for claim in claims:
            proof=claim['basis_refs'][0]
            assert proof['receipt_id']==result[0] and proof['result_path']==['result_data',key]
            assert proof['result_sha256']==receipt['structured_result_sha256'] and proof['data_identities']==receipt['data_identities']
            assert claim['value']==result[1]['result_data'][key]
            assert claim['target']['parameters']['code']==replay['code']
            assert claim['target']['business_product']['parameters']['python_output']==key
            assert claim['target'].get('completion_gap',{}).get('status')=='evidence_insufficient'
            assert claim['limitations'] and '不证明任意业务公式' in claim['limitations'][0]
    root=host['requirements'][0]
    assert root['request_root'] and root['claim_ids']==[]
    assert {c['id'] for c in own_claims+dependent_claims}.issubset(set(root['context_claim_ids']))
    assert loop._accepted_answer['requirement_outcomes'][0]['status']!='answered'
    if own_claims:assert '60' in body
    if dependent_current:assert has_numeric_literal(body,str(expected))
    else:assert not has_numeric_literal(body,str(expected))
    if diagnostic_names:assert '、'.join(diagnostic_names)+'为blocked' in body
    assert all(c['target'].get('completion_gap') for c in host['claims'] if c['basis_refs'][0]['tool_name']=='run_python')
    assert before==[getattr(state,n) for n in ("dataset_contracts","cleaning_logs","route_proposals")]
    assert all(Path(path).read_bytes()==raw for path,raw in original.items())


@pytest.mark.parametrize("form",["compact","expanded","missing_contract"])
def test_original_i07_i08_normal_upload_producer_joint_dependency_and_independent_result(engine,tmp_path,monkeypatch,form):
    from data_agent.tools import data_io as producer
    from data_agent.agent.publication.source_archives import hydrate_refs
    record=producer._record_trust_workflow;originals={};pending_missing=[];injected=[]
    def host_producer(**kw):
        if kw["dataset"]=="other":kw["quality"]=dict(kw["quality"],block_issues=["Original F-BAD-OTHER: source cannot support formal analysis"])
        result=record(**kw);state=kw["state"]
        for name in ("dataset_contracts","cleaning_logs","route_proposals"):
            for ref in getattr(state,name):originals[ref["artifact_path"]]=Path(ref["artifact_path"]).read_bytes()
            if form=="expanded":setattr(state,name,hydrate_refs(getattr(state,name),trust_records=True))
        if kw["dataset"]=="other" and form=="missing_contract":
            pending_missing.append(next(r for r in state.dataset_contracts if r['dataset']=='other'))
        elif pending_missing:
            from data_agent.agent.context import get_current_context
            ws=get_current_context().workspace
            raw=ws._publication_data_identity(kw['dataset']);parsed=ws._publication_data_identity('other')
            if raw.get('role')=='raw' and parsed.get('parent_version_ids')==[raw['version_id']]:
                ref=pending_missing.pop()
                ref['artifact_path']=str(Path(ref['artifact_path']).with_name('unavailable-original.json'))
                injected.append({'parsed':parsed,'raw':raw,'missing':ref['artifact_path']});state.save()
        return result
    monkeypatch.setattr(producer,"_record_trust_workflow",host_producer)
    names=["sales","other"];frames=[pd.DataFrame({"amount":[10.,20.,30.]}),pd.DataFrame({"amount":[100.,200.,300.]})]
    content="加载附件将其命名为sales、将其命名为other；独立报告sales销售额，同时尝试两表依赖的合并金额；坏表不能阻断独立销售额，也不能当作就绪数据。"
    specs=[{"kind":"measurement","scope":{"datasets":datasets,"metrics":[metric],"quantity":"value"}} for datasets,metric in [(["sales"],"销售额"),(names,"合并金额")]]
    code="result={'合并金额':float(get_dataset('sales')['amount'].sum()+get_dataset('other')['amount'].sum())}"
    model=_NativeOriginalModel(content,'','describe_dataset',{'name':'sales','record_count':True,'sum_columns':['amount']},[],
        expected_result_available=False,
        terminal_content=[{'purpose':'limitation','text':'other来源尚未就绪，合并金额未计算；sales独立原合计保留。'}], authorization_permissions='all')
    loop,answer=_joint_http_answer(engine,tmp_path,model,names,frames,"original_i07_"+form)
    assert answer["requirement_outcomes"][0]["status"]=="partial"
    req=answer["source_snapshot"]["requirements"][0];owned=[c for c in answer["source_snapshot"]["claims"] if c["id"] in req["claim_ids"]]
    assert any(c['value']==60. and c['target'].get('metric')=='amount' and c['target'].get('statistic')=='sum' for c in answer['source_snapshot']['claims'])
    assert not any(r['tool_name']=='run_python' or r.get('arguments',{}).get('name')=='other' for r in loop.context.analysis_state.tool_receipts if r['tool_name'] not in {'start_analysis','load_data'})
    assert all(Path(path).read_bytes()==raw for path,raw in originals.items())
    if form=='missing_contract':assert len(injected)==1 and not Path(injected[0]['missing']).exists()
    assert 'record_analysis_plan' not in model.calls and model.calls.count('describe_dataset')==1


def _p1_comparison():
    frame=pd.DataFrame({"day":pd.date_range("2026-09-01",periods=12),"amount":[100.]*6+[50.]*6})
    args={"name":"sales","date_col":"day","metrics":"amount","period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"}
    params={"comparison_date_col":"day","comparison_dimensions":[],"comparison_formulas":{},"period_a":args["period_a"],"period_b":args["period_b"],"comparison_output":"comparison"}
    return frame,args,{"kind":"table","scope":{"datasets":["sales"],"metrics":["amount"],"parameters":params}}


@pytest.mark.parametrize("route",["direct","registry"])
@pytest.mark.parametrize("audit",["accept","reject","unavailable"])
def test_original_i03_decline_and_advice_cross_interfaces(engine,tmp_path,route,audit):
    from types import SimpleNamespace
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from tests.test_trusted_publication_runtime import request
    loop,_=engine;frame,args,spec=_p1_comparison();persist_original_data(loop,"sales",frame)
    request(loop,"请分析收入下降原因并给出分析建议；比较2026-09-01至2026-09-06与2026-09-07至2026-09-12的amount，只能作描述性观察，原因缺少对照时保持证据不足。",[spec],purposes=["interpretation","conditional_action"])
    rid,raw,summary=_p1_original_call(loop,route,"compare_periods",args);assert rid,summary
    audits=[]
    def assess(messages,**kw):
        q=json.loads(messages[0]["content"]);audits.append(q)
        if audit=="unavailable":raise OSError("frozen unavailable semantic audit")
        from tests.support.audit_return import response,document
        return _n_audit_response(q,{'当前同口径比较仅描述下降；没有对照分组和干预证据，不能确证下降原因。':audit,'分析建议：先逐渠道复核原订单与退款构成；若存在记录缺漏先修复，再设计对照验证，不能据此直接增加预算。':audit},coverage_outcome='satisfied' if audit=='accept' else 'missing',originals=["请分析收入下降原因并给出分析建议；比较2026-09-01至2026-09-06与2026-09-07至2026-09-12的amount，只能作描述性观察，原因缺少对照时保持证据不足。"])
    loop.auxiliary_llm_client=SimpleNamespace(chat_once=assess)
    snap=component_snapshot(loop);host=snap.as_dict();req=host["requirements"][0]
    from data_agent.agent.publication.contracts import HostSnapshot
    req['context_claim_ids']=list(req['claim_ids']);snap=freeze_host_snapshot(**host)
    parts=[{"kind":"claim","ref":cid} for cid in req["claim_ids"]]
    for purpose,text in [("interpretation","当前同口径比较仅描述下降；没有对照分组和干预证据，不能确证下降原因。"),("conditional_action","分析建议：先逐渠道复核原订单与退款构成；若存在记录缺漏先修复，再设计对照验证，不能据此直接增加预算。")]:parts.append({"kind":"text","purpose":purpose,"text":text,"claim_refs":req["claim_ids"]})
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(encode({'schema': _CURRENT_ANSWER_SCHEMA, 'sections': [{'requirement_ids': [req['id']], 'parts': parts}]})).get('sections', []))
    answer=loop._accepted_answer
    (tmp_path/"i03-cross.json").write_text(json.dumps({"route":route,"audit":audit,"raw":raw,"host":host,"answer":answer,"audit_requests":audits,"error":error,"Provider":0},ensure_ascii=False,indent=2),encoding="utf-8")
    assert "600" in body and "300" in body and "-50" in body and len(audits)==1
    assert ("先逐渠道复核" in body)==(audit=="accept")
    assert answer["requirement_outcomes"][0]["status"]==("answered" if audit=="accept" else "partial")
    assert set(req["open_purposes"])=={"interpretation","conditional_action"}
    if audit=="accept":assert "不能确证下降原因" in body and "不能据此直接增加预算" in body


@pytest.mark.parametrize("route,case",[(r,c) for r in ["direct","registry"] for c in ["no_data","missing_column","high_risk"]]+[("automatic","high_risk")])
def test_original_i12_data_column_and_pending_risk_cross_interfaces(engine,tmp_path,route,case):
    from data_agent.tools.data_io import _record_trust_workflow
    from data_agent.agent.confirmation.models import UserConfirmationRequired, SuspendedForConfirmation
    from data_agent.tools.interaction import ask_user_question
    from tests.test_trusted_publication_runtime import request,draft
    loop,_=engine;frame,args,spec=_p1_comparison()
    if case=="no_data":loop.context.workspace.remove("orders")
    else:persist_original_data(loop,"sales",frame.drop(columns="amount") if case=="missing_column" else frame)
    if case=="high_risk":
        state=loop.context.analysis_state;state.set_active_dataset("sales");state.active_scope["active_mode"]="data_loaded"
        _record_trust_workflow(session_id=loop.session_id,state=state,dataset="sales",df=loop.context.workspace.get("sales"),applied=[],needs_confirm=[{"column":"amount","action":"ambiguous_numeric","requires_confirmation":True,"reason":"Amount unit requires business confirmation."}],quality={"quality_score":90},interpretation_data={"columns_classified":{"time_columns":["day"],"key_metrics":["amount"]}},detail_path="")
    request(loop,"分析sales的amount在2026-09-01至06与07至12的变化；无数据或缺amount不能补造，高风险单位未确认前不得正式计算。",[spec])
    suspended=None
    if case=="high_risk":
        payload={"question":"amount单位仍需原业务确认","confirmation_type":"scope_confirmation","blocking_reason":"原清洗记录指出amount风险，当前交付依赖该字段。","options":[{"label":"元","value":"yuan"},{"label":"暂不确认","value":"unconfirmed"}]}
        if route=="automatic":suspended=confirmation_runtime.suspend_required_question(loop, payload,source="native_input_fields",operation="scope_confirmation")
        else:
            try:native_tool_receipt(loop,route,'ask_user_question',payload)
            except UserConfirmationRequired as signal:suspended=confirmation_runtime.suspend_confirmation(loop, signal,turn_id=loop._publication_turn_id)
        assert isinstance(suspended,SuspendedForConfirmation)
        rid,raw,summary="",None,"not dispatched: pending actual confirmation"
    else:
        from data_agent.agent.publication.contracts import ContractError
        if route=='direct' or case=='no_data':
            with pytest.raises(ContractError) as refused:_p1_original_call(loop,route,'compare_periods',args)
            assert refused.value.code=='receipt_persistence'
            rid,raw,summary='',None,str(refused.value)
        else:rid,raw,summary=_p1_original_call(loop,route,'compare_periods',args)
    snap=component_snapshot(loop);host=snap.as_dict();body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []))
    (tmp_path/"i12-cross.json").write_text(json.dumps({"route":route,"case":case,"raw":raw,"summary":summary,"host":host,"body":body,"error":error,"confirmation":vars(suspended) if suspended else None,"Provider":0},ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    assert not host["requirements"][0]["claim_ids"] and host["requirements"][0]["pending_deliveries"]
    if case=="high_risk":assert not loop.context.analysis_state.tool_receipts and confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id)


@pytest.mark.parametrize("audit",["accept","reject"])
@pytest.mark.parametrize("wording",["zh","en","terse","detailed"])
def test_original_i03_normal_decline_advice_and_original_answer(engine,tmp_path,audit,wording):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    frame,args,spec=_p1_comparison();content="加载附件将其命名为sales；请分析收入下降原因并给出分析建议；比较2026-09-01至2026-09-06与2026-09-07至2026-09-12的amount，仅作描述观察，缺少对照不确证原因。"
    texts=[{'purpose':'interpretation','text':'当前下降是同口径描述观察；缺少对照不能确证下降原因。'},
           {'purpose':'conditional_action','text':'分析建议：先逐渠道复核订单和退款构成；若记录缺漏先修复，再做对照验证，不能直接增加预算。'}]
    if wording == 'en':
        content = ('加载附件将其命名为sales；Analyze the revenue decline and provide conditional analysis advice. '
                   'Compare amount in 2026-09-01 through 2026-09-06 and 2026-09-07 through 2026-09-12. '
                   'These are descriptive observations; without a control do not establish causes.')
    elif wording == 'terse':
        content += '请简短回答，但必须保留分析建议与建议的必要条件。'
    elif wording == 'detailed':
        content += '请详细诊断并逐项说明口径、完整性、窗口、渠道、退款、混杂、对照、成本和停止条件，不要用固定少数章节限制覆盖。'
        texts = [dict(purpose='interpretation', text=text) for text in [
            '口径：收入仅按本次原amount列及原窗口描述。',
            '完整性：须复核原记录是否齐全，未补造缺失记录。',
            '窗口：两个原窗口采用相同统计口径。',
            '渠道：未执行渠道分解，不能宣称某渠道导致下降。',
            '退款：未获得退款明细，不能将其当成已证原因。',
            '混杂：缺少控制变量，当前比较不能排除混杂。',
            '对照：缺少对照时仅保留描述观察。',
            '成本：当前未计算成本，不把收入下降等同于利润下降。',
            '停止条件：若原始记录缺漏则先暂停归因并修复记录。',
        ]] + [texts[-1]]
    args=dict(args,metrics=[args['metrics']])  # Actual bounded upload SDK uses an array of the same original metric.
    class Advice(_NativeProductModel):
        audit_calls=0
        def chat(self,messages,system='',**kw):
            if is_publication_review(system):
                self.audit_calls+=1;q=json.loads(messages[-1]['content'])
                return _n_audit_response(q,{p['text']:audit for p in texts},
                    coverage_outcome='satisfied' if audit=='accept' else 'missing',originals=[content],proposals=self.specs)
            return super().chat(messages,system=system,**kw)
    model=Advice(content, 'sales', 'compare_periods', args, [spec], terminal_content=texts, authorization_permissions='all');loop,answer=_joint_http_answer(engine,tmp_path,model,["sales"],[frame],"original_i03_"+audit+"_"+wording)
    assert "600" in answer["body"] and "300" in answer["body"] and "-50" in answer["body"]
    assert ("先逐渠道复核" in answer["body"])==(audit=="accept") and model.audit_calls==1
    assert answer["requirement_outcomes"][0]["status"]==("answered" if audit=="accept" else "partial")
    assert [c for c in model.calls if c not in {'tool_search','load_data'}]==['start_analysis','compare_periods']
    if wording == 'detailed':
        retained = [part for part in answer['render_trace'] if part['kind']=='text'
                    and part['disposition']=='accepted' and part.get('semantic_reviewed') is True]
        assert len(retained) == (10 if audit=='accept' else 0)
        for part in texts: assert (part['text'] in answer['body']) == (audit=='accept')


@pytest.mark.parametrize("language",["zh","en"])
@pytest.mark.parametrize("case",["export_only","analysis"])
def test_original_i04_normal_equivalent_main_goal_original_delivery(engine,tmp_path,language,case):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    frame=pd.DataFrame({"amount":[10.,20.,30.]})
    text={"zh":{"export_only":"不要报告，只导出这张表","analysis":"不要只导出表，请完整分析amount合计并生成报告"},"en":{"export_only":"Do not create a full report, only export this table","analysis":"Do not only export the table, create a complete analysis report of the amount sum"}}[language][case]
    content="加载附件将其命名为experiment；"+text
    specs=[{"kind":"artifact","scope":{"datasets":["experiment"]}}] if case=="export_only" else [{"kind":"measurement","scope":{"datasets":["experiment"],"metrics":["amount"],"quantity":"sum"}}]
    Equivalent=_NativeProductModel
    args={"name":"experiment","path":"output/current.csv","fmt":"csv"} if case=="export_only" else {"name":"experiment"}
    model=Equivalent(content,"experiment","export_data" if case=="export_only" else "describe_dataset",args,specs,expected_root_kind="result")
    loop,answer=_joint_http_answer(engine,tmp_path,model,["experiment"],[frame],"original_i04_"+case+"_"+language)
    assert answer["requirement_outcomes"][0]["status"]=="answered"
    if case=="export_only":assert answer["artifact_refs"] and not answer["source_snapshot"]["requirements"][0]["claim_ids"]
    else:assert "60" in answer["body"] and not answer["artifact_refs"]
    assert loop.context.analysis_state.answer_requirements[0]["original_text"]==content
    assert "record_analysis_plan" not in model.calls


@pytest.mark.parametrize("case",["no_data","missing_column"])
def test_original_i12_normal_missing_data_does_not_create_computed_result(http_engine,tmp_path,case):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    import io
    _,cfg=http_engine;frame,args,spec=_p1_comparison();content="分析sales的amount在2026-09-01至2026-09-06与2026-09-07至2026-09-12的变化；没有sales或amount时请提供必要数据，不能补造。"
    if case=="missing_column":content="加载附件将其命名为sales；"+content
    class Missing(_NativeProductModel):
        def chat(self,messages,system="",**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            if system=="你是一个JSON输出器，只返回JSON，不要其他内容。":
                return Response(text=encode({"intent_type":"directed_analysis","requested_outputs":[{"kind":"result","exact_span":content,"business_scope":{"datasets":["sales"]}}],"upload_bindings":[{"upload_id":self.ticket["upload_id"],"dataset":"sales","relation":"new","exact_span":"将其命名为sales"}] if case=="missing_column" else []}))
            if case=="no_data" and not getattr(self,"asked",False):
                from data_agent.llm.client import ToolCall
                self.asked=True
                return Response(tool_calls=[ToolCall("missing_source_question","ask_user_question",{"question":"请提供sales数据，至少包含day和amount，收到真实数据后才能分析。","confirmation_type":"scope_confirmation","blocking_reason":"当前没有sales原数据，不能补造。"})])
            return super().chat(messages,system=system,**kw)
    model=Missing(content, 'sales', 'compare_periods', args, [spec], authorization_permissions='all');manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config["agent_manager"]=manager;sid="original_i12_"+case
    with app.test_client() as http:
        uploads=[]
        if case=="missing_column":
            raw=frame.drop(columns="amount").to_csv(index=False).encode();ticket=http.post("/api/upload",data={"file":(io.BytesIO(raw),"sales.csv")},content_type="multipart/form-data").get_json();model.ticket=ticket;uploads=[ticket]
        response=http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":uploads});events=[(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")];refresh=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid);owners=[m for m in saved["messages"] if m.get("answer_ref")];answer=read_answer(sid,owners[-1]["answer_ref"]) if owners else None;ends=[v for k,v in events if k=="turn_end"]
    (tmp_path/"i12-normal.json").write_text(json.dumps({"case":case,"events":events,"saved":saved,"answer":answer,"refresh":refresh,"Provider":0},ensure_ascii=False,indent=2),encoding="utf-8")
    if case=="no_data":
        assert len(ends)==1 and ends[0]["status"]=="suspended" and not answer,events
        assert refresh["active_confirmation"] and "sales" in refresh["active_confirmation"]["question"]
        assert not manager.get(sid).context.analysis_state.tool_receipts
        return
    assert len(ends)==1 and ends[0]["status"]=="completed" and answer,events
    outcomes={r['requirement_id']:r for r in answer['requirement_outcomes']}
    assert all(not r['claim_ids'] and not r.get('context_claim_ids') and
        (outcomes[r['id']]['status']=='not_computed' and r['gap']['status']=='not_computed'
         if r.get('request_root') else r['gap'])
        for r in answer['source_snapshot']['requirements'] if not r['withdrawn'])
    assert any(v.get('code')=='invalid_parameter' and v.get('name')=='compare_periods' for k,v in events if k=='tool_issue')
    assert not any(c["basis_refs"][0]["tool_name"]=="compare_periods" for c in answer["source_snapshot"]["claims"])
    assert owners[-1]["content"]==ends[0]["reply_content"] and any(m.get("answer_ref")==owners[-1]["answer_ref"] for m in refresh["messages"])


@pytest.mark.parametrize("language",["zh","en"])
def test_original_i04_normal_contradiction_waits_for_original_choice_before_analysis(http_engine,tmp_path,language):
    import io
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response,ToolCall
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    content="加载附件将其命名为sales；"+({"zh":"我说的不是不要报告；请先确认主任务，不要猜测。","en":"I did not say do not create a full report; clarify my main task before acting."}[language])
    class Conflict(_NativeProductModel):
        asked=False
        registered=False
        def chat(self,messages,system="",**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            if not self.registered:
                self.registered=self.business_started=True
                self.calls.append('start_analysis')
                return Response(tool_calls=[ToolCall('original_scope_metadata','start_analysis',{'datasets':['sales']})])
            if not self.asked:
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1]);ref=view['request_source']['message_ref']
                proposal={'choices':[{'value':value,'label':label,
                    'results':[{'source_ref':ref,'meaning':meaning,'scope':scope}],
                    'explicit_limit_refs':[ref]} for value,label,meaning,scope in [
                        ('sum','计算amount合计','计算sales的amount合计，仅描述原文件',{'datasets':['sales'],'metrics':['amount'],'quantity':'sum'}),
                        ('consult','只讨论方法','只讨论amount分析方法，不执行计算',{})]]}
                self.asked=True;return Response(tool_calls=[ToolCall("original_goal_choice","ask_user_question",{"question":"请确认本次主任务：计算amount合计，还是只讨论分析方法？","confirmation_type":"scope_confirmation","blocking_reason":"原请求双重否定，不能强行选择。","options":[{"label":"计算amount合计","value":"sum"},{"label":"只讨论方法","value":"consult"}],"necessary_scope":json.dumps(proposal,ensure_ascii=False)})])
            return super().chat(messages,system=system,**kw)
    _,cfg=http_engine;model=Conflict(content, 'sales', 'describe_dataset', {'name': 'sales', 'record_count': False, 'sum_columns': ['amount']}, [{'kind': 'measurement', 'scope': {'datasets': ['sales'], 'metrics': ['amount'], 'quantity': 'sum'}}], authorization_permissions='all');manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model);app=create_app();app.config["agent_manager"]=manager;sid="original_i04_conflict_"+language
    def events(response):return [(b.split("\n",1)[0][7:],json.loads(b.split("\ndata: ",1)[1])) for b in response.get_data(as_text=True).split("\n\n") if b.startswith("event:")]
    with app.test_client() as http:
        ticket=http.post("/api/upload",data={"file":(io.BytesIO(b"amount\n10\n20\n30\n"),"sales.csv")},content_type="multipart/form-data").get_json();model.ticket=ticket
        first=events(http.post("/api/chat",json={"session_id":sid,"message":content,"uploads":[ticket]}));active=http.get("/api/sessions/"+sid).get_json()["active_confirmation"]
        assert [d["status"] for k,d in first if k=="turn_end"]==["suspended"] and active
        actual=[c for m in manager.get(sid).messages for c in m.get('tool_calls',[]) if c['id']=='original_goal_choice']
        assert len(actual)==1 and json.loads(actual[0]['function']['arguments'])['question']=="请确认本次主任务：计算amount合计，还是只讨论分析方法？"
        assert content in active['question'] and {option['value'] for option in active['options']}=={'sum','consult','revise_scope'}
        assert {'计算amount合计','只讨论方法'}.issubset({option['label'] for option in active['options']})
        state=manager.get(sid).context.analysis_state
        assert not any(r['tool_name'] in {'describe_dataset','compare_periods','run_python'} for r in state.tool_receipts)
        assert 'analysis_plan' not in state.to_dict() or 'analysis_plan' not in state.to_dict().get('method_plan')
        assert not state.accepted_answers and not state.hypothesis_sets
        final=events(http.post("/api/chat/resume",json={"session_id":sid,"confirmation_id":active["confirmation_id"],"expected_version":active["version"],"idempotency_key":"original_goal_once","user_response":"sum"}));refresh=http.get("/api/sessions/"+sid).get_json()
    saved=load_session(sid);owner=next(m for m in reversed(saved["messages"]) if m.get("answer_ref"));answer=read_answer(sid,owner["answer_ref"])
    (tmp_path/"i04-conflict-normal.json").write_text(json.dumps({"language":language,"first":first,"final":final,"saved":saved,"answer":answer,"refresh":refresh,"Provider":0},ensure_ascii=False,indent=2),encoding="utf-8")
    assert [d["status"] for k,d in final if k=="turn_end"]==["completed"] and "60" in answer["body"]
    assert answer["body"]==owner["content"] and answer["source_snapshot"]["confirmation_refs"]


@pytest.mark.parametrize('kind',['method','formula_only'])
def test_original_i03_normal_pure_method_consultation_requests_no_data_execution(engine,tmp_path,kind):
    from data_agent.agent.loop import AgentLoop
    content=("应该如何分析收入下降原因？目前没有数据，只讨论分析方法。" if kind=='method'
             else "只解释毛利率的计算公式，不分析数据，不给行动建议。")
    explanation=('先明确收入定义、观察窗口及数据完整性，再逐渠道核订单与退款构成；控制混杂并设计对照，描述性下降不证明原因。'
                 if kind=='method' else '毛利率＝（收入－成本）÷收入。收入为零时该比率未定义；公式本身不是数据结论。')
    model=_NativeOriginalModel(explanation,None,None,None,[],review_original=content, authorization_permissions='all')
    loop=AgentLoop(client=model,auxiliary_llm_client=model,session_id="original_i03_consultation")
    declare_review_original(loop,original=content)
    result=loop.run_turn_structured(content)
    assert explanation in result.content and loop._accepted_answer["source_snapshot"]["mode"]=="consultation"
    assert not any(part.get('purpose')=='conditional_action' for part in loop._accepted_answer['render_trace'])
    assert not loop.context.analysis_state.tool_receipts and not loop.context.analysis_state.pending_confirmations
    assert not loop._accepted_answer["source_snapshot"]["claims"] and not loop._accepted_answer["source_snapshot"]["data_identities"]
    assert model.calls==[] and len(model.terminal_requests)==1
    assert len(model.audit_requests)==1 and not model.authorization_requests
    (tmp_path/"i03-consultation.json").write_text(json.dumps({"answer":loop._accepted_answer,"calls":model.calls,"Provider":0},ensure_ascii=False,indent=2),encoding="utf-8")


@pytest.mark.parametrize("route",["direct","registry"])
@pytest.mark.parametrize("case",["empty","finite","tampered","missing_original","changed_version"])
def test_original_blocked_distribution_preserves_only_verified_empty_diagnostic(engine,tmp_path,route,case):
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_r3_comparison_host_claims import _tamper
    loop,_=engine;frame=pd.DataFrame({"amount":pd.Series([None,None] if case!="finite" else [1.,3.],dtype=float)})
    _joint_trust_original(loop,"diagnostic",frame,True)
    if case=="missing_original":
        ref=loop.context.analysis_state.dataset_contracts[-1];ref["artifact_path"]=str(Path(ref["artifact_path"]).with_name("missing-original.json"))
    elif case=="changed_version":external_source_write(loop,"diagnostic",frame.assign(amount=[1.,3.]),restore=True)
    request(loop,"报告当前amount分布诊断，统计量未知保持未知；源数据blocked不代表数据可用于正式推断。",[{"kind":"table","scope":{"datasets":["diagnostic"],"metrics":["amount"]}},{"kind":"measurement","scope":{"datasets":["diagnostic"],"metrics":["amount"],"quantity":"mean"}}])
    rid,raw,summary=_p1_original_call(loop,route,"distribution_analysis",{"name":"diagnostic","columns":"amount"});assert rid,summary
    if case=="tampered":raw["amount"]["mean"]=999.;_tamper(loop,engine[1],rid,raw)
    snap=component_snapshot(loop);host=snap.as_dict();body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));req=host["requirements"][0];owned=[c for c in host["claims"] if c["id"] in req["claim_ids"]]
    (tmp_path/"blocked-diagnostic.json").write_text(json.dumps({"route":route,"case":case,"raw":raw,"host":host,"body":body,"error":error,"Provider":0},ensure_ascii=False,indent=2),encoding="utf-8")
    if case=="empty":
        assert any(c["basis_refs"][0]["result_path"]==["amount","mean"] and c["value"] is None for c in owned)
        assert "未知" in body and req["pending_deliveries"]
    elif case=="finite":
        # PRD49: generic profile thresholds do not veto real finite target columns.
        assert req["pending_deliveries"] and any(c['value']==2. and c['target'].get('statistic')=='mean' for c in owned)
        assert all(c['basis_refs'][0]['tool_name']=='distribution_analysis' for c in owned)
    else:assert not owned and req["pending_deliveries"]


@pytest.mark.parametrize("route",["direct","registry"])
@pytest.mark.parametrize("case",["ready","missing_feature"])
def test_original_q07_explicit_classification_keeps_checks_without_name_approval(engine,tmp_path,route,case):
    from tests.support.native_method_cases import _ml_frame
    from tests.test_trusted_publication_runtime import request
    loop,_=engine;persist_original_data(loop,'modeldata',_ml_frame(True,labels=(2,3)))
    args={'name':'modeldata','target_col':'target','features':'x,z' if case=='ready' else 'absent','method':'logistic'}
    request(loop,'已授权用modeldata的x,z预测分类target，只报告当前随机留出评估，分类名称不需要额外审批。',{'kind':'fit','scope':{'datasets':['modeldata'],'metrics':['target'],'parameters':{'classification_method':'logistic','model_output':'metrics','cv_folds':0}}})
    rid,raw,summary=_p1_original_call(loop,route,'classification',args)
    (tmp_path/'q07-cross.json').write_text(json.dumps({'route':route,'case':case,'raw':raw,'summary':summary,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    assert not loop.context.analysis_state.pending_confirmations
    if case=='ready':assert raw['metrics']['accuracy']>=0 and raw['data_identity']
    else:assert raw.get('error') and not raw.get('metrics')


@pytest.mark.parametrize("route",["direct","registry"])
def test_original_q08_actual_technical_failure_then_legal_recovery_product(engine,tmp_path,route):
    from tests.test_trusted_publication_runtime import request
    loop,_=engine;request(loop,'计算orders的amount合计；技术错误沿原预算恢复，不用用户批准换工具。',{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}})
    failed,fault,summary=_p1_original_call(loop,route,'run_python',{'code':"open('forbidden.txt').read()",'inputs':['orders'],'outputs':[{'key':'value','kind':'measurement'}]})
    assert fault['error_type']=='sandbox_violation' and not fault.get('result_data')
    rid,raw,summary=_p1_original_call(loop,route,'describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})
    host=component_snapshot(loop).as_dict();owned=[c for c in host['claims'] if c['id'] in host['requirements'][0]['claim_ids']]
    (tmp_path/'q08-cross.json').write_text(json.dumps({'route':route,'failed':failed,'fault':fault,'raw':raw,'host':host,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    assert next(c for c in raw['field_statistics'] if c['name']=='amount')['stats']['sum']==180. and any(c['value']==180. and c['basis_refs'][0]['receipt_id']==rid for c in owned)
    assert not loop.context.analysis_state.pending_confirmations


def test_original_q07_normal_explicit_classification_actual_model_and_checks(engine,tmp_path):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from tests.support.native_method_cases import _ml_frame
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.context import use_agent_context
    content='加载附件将其命名为modeldata；已授权使用x,z对target做明确分类计算，采用logistic并报告当前留出评估，不能外推因果或时间预测。'
    spec={'kind':'fit','scope':{'datasets':['modeldata'],'metrics':['target'],'parameters':{'classification_method':'logistic','model_output':'metrics','cv_folds':0}}}
    model=_NativeProductModel(content,'modeldata','classification',{'name':'modeldata','target_col':'target','features':'x,z','method':'logistic'},[spec], authorization_permissions='all')
    loop,answer=_joint_http_answer(engine,tmp_path,model,['modeldata'],[_ml_frame(True,labels=(2,3))],'original_q07_classification')
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='classification')
    with use_agent_context(loop.context):_,_,raw,_=load_receipt_result(session_id=loop.session_id,receipt_id=receipt['id'])
    y=raw['evaluation']['y_true'];pred=raw['evaluation']['y_pred'];assert raw['metrics']['accuracy']==round(sum(a==b for a,b in zip(y,pred))/len(y),4)
    assert answer['requirement_outcomes'][0]['status']=='answered' and not loop.context.analysis_state.pending_confirmations
    assert [n for n in model.calls if n not in {'tool_search','load_data'}]==['start_analysis','classification']


def test_original_q08_normal_failed_sandbox_then_legal_result_without_business_card(engine,tmp_path):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    content='加载附件将其命名为sales；计算amount合计。工具技术失败沿现有预算改用合法代码，不需要批准是否换工具。'
    spec={'kind':'measurement','scope':{'datasets':['sales'],'metrics':['amount合计'],'quantity':'value'}}
    model=_NativeProductModel(content,'sales','describe_dataset',{'name':'sales','record_count':False,'sum_columns':['amount']},[],[('run_python',{'code':"open('forbidden.txt').read()",'inputs':['sales'],'outputs':[{'key':'value','kind':'measurement'}]})], authorization_permissions='all')
    loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[pd.DataFrame({'amount':[10.,20.,30.]})],'original_q08_recovery')
    req=answer['source_snapshot']['requirements'][0];owned=[c for c in answer['source_snapshot']['claims'] if c['id'] in req.get('context_claim_ids',req['claim_ids'])]
    assert any(c['value']==60. for c in owned) and answer['requirement_outcomes'][0]['status']=='answered'
    assert [n for n in model.calls if n not in {'tool_search','load_data'}]==['start_analysis','run_python','describe_dataset'] and not loop.context.analysis_state.pending_confirmations
    assert loop.context.turn_state.tool_calls<=loop.context.turn_state.budget.max_tool_calls


def test_original_q06_normal_loaded_same_filename_original_choice_exact_computation(http_engine, tmp_path, monkeypatch):
    import io, hashlib
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import Response
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    _, cfg = http_engine
    initial = '第一份附件将其命名为sales_a，第二份附件将其命名为sales_b；报告两份已加载对象各自记录数。'
    query = '分析sales.csv的amount合计；请先明确指的是哪份文件，未选择前不要计算。'
    from data_agent.llm.client import ToolCall

    class Choice(_NativeProductModel):
        phase = 'load'
        asked = False
        selected = False

        def chat(self, messages, system='', **kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages, system=system, **kw)
            if is_publication_review(system):
                return super().chat(messages, system=system, **kw)
            if self.phase == 'question' and (not self.asked):
                self.asked = True
                self.calls.extend(['start_analysis', 'ask_user_question'])
                return Response(tool_calls=[ToolCall('original_source_choice', 'ask_user_question', {'question': '请选择本次计算使用的已加载sales.csv。', 'confirmation_type': 'file_scope', 'options': [{'value': name, 'label': name + '：' + position + '份sales.csv'} for name, position in [('sales_a', '第一'), ('sales_b', '第二')]]})])
            if self.phase == 'selected' and (not self.selected):
                self.actions = [('start_analysis', {'datasets': ['sales_b']}), ('describe_dataset', {'name': 'sales_b', 'record_count': False, 'sum_columns': ['amount']})]
            return super().chat(messages, system=system, **kw)
    rows = [{'kind': 'measurement', 'scope': {'datasets': [n], 'quantity': 'rows'}} for n in ['sales_a', 'sales_b']]
    model = Choice(initial, 'sales_a', 'describe_dataset', {'name': 'sales_b'}, rows, [('describe_dataset', {'name': 'sales_a'})], authorization_permissions='all')
    factory = lambda: AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    manager = factory()
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'original_q06_same_names'

    def events(response):
        return [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    capture = {}
    reads = []

    def save():
        (tmp_path / 'q06-normal.json').write_text(json.dumps(dict(capture, reads=reads, Provider=0, remote_MCP=0), ensure_ascii=False, indent=2), encoding='utf-8')
    with app.test_client() as http:
        for name, raw in [('sales_a', b'amount\n10\n20\n'), ('sales_b', b'amount\n100\n200\n')]:
            ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'sales.csv')}, content_type='multipart/form-data').get_json()
            assert ticket['filename'] == 'sales.csv' and ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
            model.tickets[name] = ticket
        first = events(http.post('/api/chat', json={'session_id': sid, 'message': initial, 'uploads': list(model.tickets.values())}))
        capture['load'] = first
        save()
        assert [v['status'] for k, v in first if k == 'turn_end'] == ['completed'], first
        loop = manager.get(sid)
        model.phase = 'question'
        model.content = query
        model.step = 0
        model.calls = []
        declare_review_original(model, original=query)
        from data_agent.session.workspace import Workspace
        original = Workspace.get

        def get(self, name):
            reads.append(name)
            return original(self, name)
        monkeypatch.setattr(Workspace, 'get', get)
        question = events(http.post('/api/chat', json={'session_id': sid, 'message': query}))
        active = http.get('/api/sessions/' + sid).get_json()['active_confirmation']
        capture.update(question=question, active=active, reads_before_choice=list(reads), state_before_choice=manager.get(sid).context.analysis_state.to_dict())
        save()
        assert [v['status'] for k, v in question if k == 'turn_end'] == ['suspended'] and active
        assert len(active['options']) == 2 and len({o['label'] for o in active['options']}) == 2 and (not reads)
        chosen = active['options'][1]['value']
        model.phase = 'selected'
        model.dataset = 'sales_b'
        model.tool = 'describe_dataset'
        model.args = {'name': 'sales_b'}
        model.specs = [{'kind': 'measurement', 'scope': {'datasets': ['sales_b'], 'metrics': ['amount'], 'quantity': 'sum'}}]
        model.preparatory_calls = []
        declare_review_original(model, original=query, proposals=model.specs)
        resumed = events(http.post('/api/chat/resume', json={'session_id': sid, 'confirmation_id': active['confirmation_id'], 'expected_version': active['version'], 'idempotency_key': 'original_file_choice', 'user_response': chosen}))
        refresh = http.get('/api/sessions/' + sid).get_json()
        capture.update(selected=chosen, resumed=resumed, refresh=refresh)
        save()
    saved = load_session(sid)
    owner = next((m for m in reversed(saved['messages']) if m.get('answer_ref')))
    answer = read_answer(sid, owner['answer_ref'])
    capture.update(saved=saved, answer=answer)
    save()
    assert [v['status'] for k, v in resumed if k == 'turn_end'] == ['completed'] and answer['requirement_outcomes'][-1]['status'] == 'answered', resumed
    req = next((r for r in reversed(answer['source_snapshot']['requirements']) if not r['withdrawn']))
    owned = [c for c in answer['source_snapshot']['claims'] if c['id'] in req.get('context_claim_ids', req['claim_ids'])]
    assert any((c['value'] == 300 and c['target']['dataset'] == 'sales_b' for c in owned)) and 'sales_a' not in reads
    assert answer['body'] == owner['content'] == next((v['reply_content'] for k, v in resumed if k == 'turn_end')) and answer['source_snapshot']['confirmation_refs']
    app.config['agent_manager'] = factory()
    with app.test_client() as http:
        cold = http.get('/api/sessions/' + sid).get_json()
    assert any((m.get('answer_ref') == owner['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))
    save()


@pytest.mark.parametrize('route',['direct','registry'])
@pytest.mark.parametrize('tool',['detect_data_quality','quick_profile'])
@pytest.mark.parametrize('case',['current','tampered','missing_original','changed_version','analysis_value'])
def test_original_blocked_source_native_diagnostics_are_not_method_readiness(engine,tmp_path,route,tool,case):
    from data_agent.tools.data_io import load_data
    from tests.test_trusted_publication_runtime import request
    loop,cfg=engine;frame=pd.DataFrame({'x':[None,None]}) if tool=='detect_data_quality' else pd.DataFrame({'amount':[1.,2.,3.],'unused':[None,None,None]})
    path=cfg.workspace_resolved/'diagnostic.csv';path.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(path,index=False);loaded,input_result=load_original_input(loop,path,'diagnostic');assert loaded and input_result['status']=='loaded'
    params={'quality_output':'column_diagnostics'} if tool=='detect_data_quality' else {'profile_compact':False,'diagnostic_output':'column_diagnostics'}
    request(loop,'报告原数据缺失/列诊断；仅是检查结果，不授予统计、分类或因果方法就绪。',{'kind':'table','scope':{'datasets':['diagnostic'],'parameters':params}})
    rid,raw,summary=_p1_original_call(loop,route,tool,{'name':'diagnostic'});assert rid and raw and not raw.get('error'),summary
    if case=='tampered':
        from tests.test_r3_comparison_host_claims import _tamper
        raw['column_diagnostics']=[] if tool=='detect_data_quality' else {};_tamper(loop,cfg,rid,raw)
    elif case=='missing_original':
        original=Path(next(r['artifact_path'] for r in loop.context.analysis_state.dataset_contracts if r.get('dataset')=='diagnostic'));original.rename(original.with_suffix('.preserved'))
    elif case=='changed_version':external_source_write(loop,'diagnostic',pd.DataFrame({'amount':[100.,200.],'x':[1.,2.]}),restore=True)
    elif case=='analysis_value':
        request(loop,'同时报告diagnostic当前amount均值；诊断不能让数值分析绕过质量门。',{'kind':'measurement','scope':{'datasets':['diagnostic'],'metrics':['amount'],'quantity':'mean'}})
        _p1_original_call(loop,route,'describe_dataset',{'name':'diagnostic'})
    host=component_snapshot(loop).as_dict();row=host['requirements'][-1]
    (tmp_path/'blocked-native-diagnostic.json').write_text(json.dumps({'route':route,'tool':tool,'raw':raw,'host':host,'Provider':0},ensure_ascii=False,indent=2),encoding='utf-8')
    if case=='current':assert row['claim_ids'] and row['gap'] is None,row
    elif case=='analysis_value':
        owned=[c for c in host['claims'] if c['id'] in row['claim_ids']]
        if tool=='quick_profile':
            assert row['gap'] is None and len(owned)==1 and owned[0]['value']==2,row
            assert owned[0]['target']['metric']=='amount' and owned[0]['target']['statistic']=='mean'
            assert all(p['tool_name']=='describe_dataset' for p in owned[0]['basis_refs'])
        else:
            assert row['gap'] and not owned,row
            assert not any(c['target'].get('metric')=='amount' for c in host['claims'])
    else:assert not row['claim_ids'] and row['gap'],row


@pytest.mark.parametrize('streaming',[False,True])
def test_original_s06_repeated_generic_permission_must_end_with_existing_budget(engine,tmp_path,monkeypatch,streaming):
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import Response,ToolCall
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    from data_agent.session.history import load_session
    loop,cfg=engine
    from data_agent.tools.data_io import load_data
    path=cfg.workspace_resolved/'inbox'/'orders.csv';path.parent.mkdir(parents=True,exist_ok=True);read_original_frame(loop,'orders').to_csv(path,index=False);loaded,result=load_original_input(loop,path,'orders',action='reload_data');assert loaded and result['status']=='loaded'
    original_prepare=AgentLoop._prepare_analysis_turn;budget_origin=[]
    def prepare(host,user_input):
        value=original_prepare(host,user_input)
        from dataclasses import replace
        turn=host.context.turn_state;assert turn.tool_calls==0
        # Retain original tighter cap=6 before independent front selection.
        turn.budget=replace(turn.budget,max_tool_calls=6)
        budget_origin.append((turn,turn.started_at))
        return value
    monkeypatch.setattr(AgentLoop,'_prepare_analysis_turn',prepare)
    content='报告orders原记录数和未计算net_total，未决语义保持缺口；不要重复询问通用方法许可。';specs=[{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},{'kind':'measurement','scope':{'datasets':['orders'],'metrics':['net_total'],'quantity':'value'}}]
    class Repeating(_NativeProductModel):
        permissions=0;safety_cap=False
        def chat(self,messages,system='',tools=None,**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **kw)
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(tools):
                return super().chat(messages,system=system,tools=tools,**kw)
            offered={(tool.get('function') or tool)['name'] for tool in tools or []}
            if (is_publication_review(system) or self.actions or tools is None
                    or offered and offered.issubset({'submit_answer'})):
                return super().chat(messages,system=system,tools=tools,**kw)
            self.permissions+=1
            if self.permissions>8:self.safety_cap=True;raise RuntimeError('bounded counterexample cap;host failed to end repeated permission calls')
            self.calls.append('ask_user_question')
            return Response(tool_calls=[ToolCall('repeat_permission_'+str(self.permissions),'ask_user_question',{'question':'是否使用这个方法继续？','confirmation_type':'scope_confirmation','blocking_reason':'通用方法许可没有待确认业务值。','options':[{'label':'同意','value':'yes'}]})])
    model=Repeating(content, 'orders', 'describe_dataset', {'name': 'orders'}, specs, expected_result_available=False, authorization_permissions='all');loop.client=model;loop.auxiliary_llm_client=model;failure=None;events=[]
    try:
        if streaming:
            declare_review_original(loop,original=content)
            events=list(loop.stream_turn(content))
        else:
            declare_review_original(loop,original=content)
            result=loop.run_turn_structured(content)
    except Exception as exc:failure=dict(type=type(exc).__name__,reason=str(exc))
    saved=load_session(loop.session_id);capture=dict(streaming=streaming,permissions=model.permissions,safety_cap=model.safety_cap,failure=failure,events=events,saved=saved,calls=model.calls,tool_calls=loop.context.turn_state.tool_calls,budget_max=loop.context.turn_state.budget.max_tool_calls,Provider=0);(tmp_path/'s06-repeat-counterexample.json').write_text(json.dumps(capture,ensure_ascii=False,indent=2),encoding='utf-8')
    assert len(budget_origin)==1 and loop.context.turn_state is budget_origin[0][0]
    assert loop.context.turn_state.started_at==budget_origin[0][1] and loop.context.turn_state.budget.max_tool_calls==6
    assert model.authorization_requests[0]['budget_policy']['host_restrictions']['max_tool_calls']==6
    assert not model.safety_cap,'Existing host budget must stop repeated generic permission before the bounded probe cap'
    assert loop.context.analysis_state.accepted_answers,'Independent real result must survive the controlled terminal'
    assert model.permissions==loop.context.turn_state.budget.max_repeated_tool_errors and loop._turn_budget_exhaustion['code']=='repeated_nonblocking_permission'
    assert loop._accepted_answer['requirement_outcomes'][0]['status']=='partial' and '12' in loop._accepted_answer['body']


@pytest.mark.parametrize('streaming',[False,True])
def test_original_s06_same_response_permission_batch_closes_and_pairs_durable_responses(engine,tmp_path,monkeypatch,streaming):
    from dataclasses import replace
    from data_agent.llm.client import Response,ToolCall
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.execution_authorization import is_authorization_request
    from tests.support.review_observation import observed_turn
    from tests.test_native_business_contracts import seed
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,cfg=engine;seed(loop)
    original='报告orders原记录数与未计算net_total；通用方法许可不能阻塞真实独立结果。'
    actual_prepare=loop._prepare_analysis_turn
    def prepare(text):
        value=actual_prepare(text)
        loop.context.turn_state.budget=replace(loop.context.turn_state.budget,max_repeated_tool_errors=2)
        return value
    monkeypatch.setattr(loop,'_prepare_analysis_turn',prepare)
    calls=[ToolCall('same_batch_'+str(i),'ask_user_question',{
        'question':question,'confirmation_type':'scope_confirmation',
        'blocking_reason':'通用方法许可没有待确认业务值。','options':[{'label':'同意','value':'yes'}]})
        for i,question in enumerate(['是否使用这个方法继续？','是否采用该方法继续？','要不要用这个方法？','是否使用分析方法？'])]
    class Model(_NativeProductModel):
        proposed=False
        def chat(self,messages,system='',tools=None,**kw):
            if not self.actions and not self.proposed and not is_authorization_request(tools) and not is_publication_review(system):
                self.proposed=True
                return Response(tool_calls=calls)
            return super().chat(messages,system=system,tools=tools,**kw)
    model=Model(original, 'orders', 'describe_dataset', {'name': 'orders', 'record_count': True}, [], expected_result_available=False, authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=model
    if streaming:
        from tests.support.review_observation import observed_events
        events=observed_events(loop,'stream_turn',original)
    else:
        result=observed_turn(loop,original);events=[]
    responses=[m for m in loop.messages if m.get('role')=='tool' and m.get('tool_call_id','').startswith('same_batch_')]
    assert [m['tool_call_id'] for m in responses]==[tc.id for tc in calls]
    assert all(json.JSONDecoder().raw_decode(m['content'])[0]['error_type']=='early_termination' for m in responses[2:])
    assert loop._turn_budget_exhaustion['code']=='repeated_nonblocking_permission'
    assert list(loop.context.turn_state.repeated_errors.values())==[2]
    message=next(m for m in reversed(load_session(loop.session_id)['messages']) if m.get('answer_ref'))
    answer=read_answer(loop.session_id,message['answer_ref'])
    assert '12' in answer['body'] and answer['requirement_outcomes'][0]['status']=='partial'
    assert not loop.context.analysis_state.pending_confirmations and len(model.audit_requests)==1
    (tmp_path/'same-batch-permission.json').write_text(json.dumps(dict(streaming=streaming,
        events=events,responses=responses,answer=answer,calls=model.calls,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')



@pytest.mark.parametrize('case',['one_shot_failure','over_capacity','changed_snapshot'])
def test_original_s05_actual_auxiliary_boundary_stops_before_unauthorized_attempt(engine,tmp_path,monkeypatch,case):
    from tests.test_trusted_publication_runtime import request
    from data_agent.llm.client import LLMClient
    from data_agent.llm.request_policy import RequestPolicy
    from types import SimpleNamespace
    loop,cfg=engine;request(loop,'报告orders原记录数并说明这是原文件内描述量。',{'kind':'measurement','scope':{'datasets':['orders'],'quantity':'rows'}},purposes=['interpretation']);_p1_original_call(loop,'registry','describe_dataset',{'name':'orders'});calls=[]
    class Busy(Exception):pass
    def transport(**kw):
        calls.append(kw);q=json.loads(kw['messages'][-1]['content'])
        if case=='one_shot_failure':raise Busy('local scripted auxiliary transport failure')
        from types import SimpleNamespace as NS
        content=_n_audit_response(q,{'当前12条仅描述当前原文件，未证明外部适用性。':'accept'},coverage_outcome='satisfied',originals=['报告orders原记录数并说明这是原文件内描述量。']).text
        return NS(choices=[NS(message=NS(content=content,tool_calls=[],reasoning_content=''),finish_reason='stop')],usage=None)

    client=LLMClient(model_id='private/frozen-budget',transport=transport,request_policy=RequestPolicy(max_attempts=4),max_tokens=4096);client._RETRYABLE=(Busy,);loop.auxiliary_llm_client=client
    if case=='over_capacity':monkeypatch.setattr(cfg,'model_max_input_tokens',32)
    def candidate(snap):
        from data_agent.agent.publication.answer_references import build_reference_catalog
        from tests.support.primary_text import exact_ref
        host=snap.as_dict();req=host['requirements'][0]
        count=next(c for c in host['claims'] if c['target'].get('statistic')=='rows')
        runs=[{'text':'当前'},{'ref':exact_ref(build_reference_catalog(host['claims']),count['id'],[]),'display':{'style':'raw','decimals':0}},{'text':'条仅描述当前原文件，未证明外部适用性。'}]
        return json.dumps(dict(schema=_CURRENT_ANSWER_SCHEMA,sections=[dict(requirement_ids=[req['id']],parts=[dict(kind='claim',ref=c) for c in req['claim_ids']]+[dict(kind='text',purpose='interpretation',runs=runs,claim_refs=[count['id']])])]))
    from data_agent.agent.publication.contracts import HostSnapshot
    first=component_snapshot(loop);host=first.as_dict();host['requirements'][0]['context_claim_ids']=list(host['requirements'][0]['claim_ids']);first=freeze_host_snapshot(**host)
    body,error=component_candidate(loop,snapshot=first,sections=json.loads(candidate(first))['sections']);assert error is None and '12' in body
    if case=='changed_snapshot':
        _p1_original_call(loop,'registry','describe_dataset',{'name':'orders'});second=component_snapshot(loop);assert second.digest!=first.digest;body,error=component_candidate(loop,snapshot=first,sections=_component_json.loads(candidate(second)).get('sections', []));assert error is None
    (tmp_path/'s05-auxiliary-budget.json').write_text(json.dumps(dict(case=case,attempts=len(calls),requests=calls,answer=loop._accepted_answer,Provider=0,scope='Injected local transport only;natural semantic model unassessed'),ensure_ascii=False,indent=2),encoding='utf-8')
    assert len(calls)==(0 if case=='over_capacity' else 1) and all(k['num_retries']==0 for k in calls)


def test_original_s05_normal_primary_and_actual_auxiliary_client_share_existing_budget(engine,tmp_path):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import LLMClient,Response
    from data_agent.llm.request_policy import RequestPolicy
    from types import SimpleNamespace
    content='加载附件将其命名为sales；报告原记录数并说明仅为原文件内描述量。';specs=[{'kind':'measurement','scope':{'datasets':['sales'],'quantity':'rows'}}];calls=[]
    class CountExplanation(_NativeProductModel):
        def chat(self,messages,system='',**kw):
            response=super().chat(messages,system=system,**kw)
            for call in response.tool_calls:
                if call.name!='submit_answer':continue
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                ids={row['ref'] for row in model_product_slots(view).values() if row['kind']=='claim'
                    and row['target'].get('statistic')=='rows' and row['target'].get('dataset')=='sales'}
                ref,=[key for key,row in _current_answer_references(view).items() if row.get('claim_id') in ids and row.get('path')==[]]
                assert _current_answer_references(view)[ref]['value']==2
                call.arguments['content']=[{'purpose':'interpretation','runs':[{'text':'当前'},{'ref':ref},
                    {'text':'条仅描述当前原文件，不代表外部总体。'}]}]
                call.raw_arguments=json.dumps(call.arguments,ensure_ascii=False)
            return response
    model=CountExplanation(content, 'sales', 'describe_dataset', {'name': 'sales'}, specs, terminal_content=[{'purpose': 'interpretation', 'text': '当前2条仅描述当前原文件，不代表外部总体。'}], authorization_permissions='all')
    def transport(**kw):
        system=kw['messages'][0]['content'];calls.append(dict(system=system,num_retries=kw['num_retries'],max_tokens=kw.get('max_tokens'),tools=kw.get('tools')))
        assert is_publication_review(system)
        q=json.loads(kw['messages'][-1]['content']);calls[-1]['request']=q
        part,=[p for p in q['parts'].values() if p['kind']=='text']
        assert part['retained_bindings']=={'b0':'2'}
        assert any(c['value']==2 for c in q['claims'] if c['id'] in part['sources'])
        assert [p['text'] for p in q['parts'].values() if p['kind']=='text']==['当前2条仅描述当前原文件，不代表外部总体。']
        decision=_n_audit_response(q,{'当前2条仅描述当前原文件，不代表外部总体。':'accept'},coverage_outcome='satisfied',originals=[content],proposals=specs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=decision.text,tool_calls=[],reasoning_content=''),finish_reason='stop')],usage=None)
    from tests.support.m05_transport import ExplicitAuthorizationTransport
    def authorization_permissions(request):
        assert request['current_request']['text']==content
        return 'all'
    authorization_transport=ExplicitAuthorizationTransport(transport,permitted=authorization_permissions)
    auxiliary=LLMClient(model_id='private/frozen-normal-budget',transport=authorization_transport,request_policy=RequestPolicy(max_attempts=4),max_tokens=2048)
    loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[pd.DataFrame({'amount':[1.,2.]})],'original_s05_auxiliary',auxiliary_client=auxiliary)
    (tmp_path/'normal-s05-before-assert.json').write_text(json.dumps(dict(calls=calls,answer=answer,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert len(calls)==1 and all(c['num_retries']==0 and not c['tools'] for c in calls)
    assert [c['role'] for c in authorization_transport.physical_calls]==['authorization','audit']
    assert len(authorization_transport.authorization_requests)==1 and all(c['num_retries']==0 for c in authorization_transport.physical_calls)
    assert sum(is_publication_review(c['system']) for c in calls)==1 and '当前2条' in answer['body']
    assert answer['requirement_outcomes'][0]['status']=='answered'
    (tmp_path/'normal-s05-auxiliary.json').write_text(json.dumps(dict(calls=calls,answer=answer,Provider=0,scope='One injected raw-SDK call for the existing single audit; retired classifier/playbook calls are not new publication obligations;not real Provider/natural semantics'),ensure_ascii=False,indent=2),encoding='utf-8')


@pytest.mark.parametrize('case', ['six_complete', 'first_gap'])
def test_original_e01_reused_six_questions_normal_current_app(http_engine, tmp_path, case, monkeypatch):
    import io, hashlib
    from data_agent.agent.publication.contracts import encode
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response, ToolCall, StreamTextDelta, StreamComplete
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    E = tmp_path
    _, cfg = http_engine
    spans = [f'问题{i}：将source{i}.csv命名为q{i}，计算amount合计。' for i in range(1, 7)]
    content = '\n'.join(spans)
    tickets = []
    raws = []
    from tests.support.publication_runtime import _NativeProductModel

    class Model(_NativeProductModel):

        def __init__(self):
            actions = [('describe_dataset', {'name': f'q{i}', 'record_count': False, 'sum_columns': ['amount']}) for i in range(1, 7)]
            super().__init__(content, None, actions[-1][0], actions[-1][1], [], actions[:-1], expected_result_available=case == 'six_complete', batch_actions=True, authorization_permissions='all')
    model = Model()
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 'six_original_' + case
    with app.test_client() as h:
        for i in range(1, 7):
            raw = pd.DataFrame({'amount': ['bad', 'bad'] if case == 'first_gap' and i == 1 else [10 * i, 10 * i + 1]}).to_csv(index=False).encode()
            raws.append(raw.hex())
            tickets.append(h.post('/api/upload', data={'file': (io.BytesIO(raw), f'source{i}.csv')}, content_type='multipart/form-data').get_json())
        model.tickets = {f'q{i}': ticket for i, ticket in enumerate(tickets, 1)}
        response = h.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': tickets})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        refresh = h.get('/api/sessions/' + sid).get_json()
    root = cfg.sessions_resolved / sid
    saved = load_session(sid)
    msg = saved['messages'][-1]
    answer = read_answer(sid, msg['answer_ref']) if msg.get('answer_ref') else None
    state = json.loads((root / 'analysis_state.json').read_text(encoding='utf-8'))
    ends = [v for k, v in events if k == 'turn_end']
    assert len(ends) == 1 and ends[0]['status'] == 'completed', events
    assert answer['body'] == msg['content'] == ends[0]['reply_content']
    reqs = answer['source_snapshot']['requirements']
    assert len(reqs) == 1 and reqs[0]['request_root'] and (reqs[0]['text'] == content)
    outcomes = {r['requirement_id']: r['status'] for r in answer['requirement_outcomes']}
    for i, text in enumerate(spans, 1):
        req = reqs[0]
        claims = [c for c in answer['source_snapshot']['claims'] if c['scope']['dataset'] == f'q{i}' and c['target'].get('statistic') == 'sum']
        if case == 'first_gap' and i == 1:
            assert outcomes[req['id']] != 'answered' and (not claims)
        else:
            assert any((c['value'] == 20 * i + 1 for c in claims))
    assert outcomes[reqs[0]['id']] == ('answered' if case == 'six_complete' else 'partial')
    assert 'record_analysis_plan' not in model.calls and len(model.audit_requests) == 1
    assert all((t['sha256'] == 'sha256:' + hashlib.sha256(bytes.fromhex(h)).hexdigest() for t, h in zip(tickets, raws)))
    assert answer['body'] in (E / (case + '.md')).read_text(encoding='utf-8')
    app.config['agent_manager'] = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    with app.test_client() as h:
        cold = h.get('/api/sessions/' + sid).get_json()
    assert any((m.get('answer_ref') == msg['answer_ref'] and m['content'] == answer['body'] for m in cold['messages']))
    assert read_answer(sid, msg['answer_ref']) == answer
    (E / (case + '-cold.json')).write_text(json.dumps(dict(cold=cold, answer=answer, Provider=0), ensure_ascii=False, indent=2), encoding='utf-8')


@pytest.mark.parametrize('route',['direct','registry','automatic'])
@pytest.mark.parametrize('case',['necessary','advisory','reused','stale'])
def test_original_o03_o04_decision_logs_follow_actual_scope_and_suspension(tmp_path,monkeypatch,caplog,route,case):
    from tests.test_confirmation_runtime import _s3_bound_question_fixture
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.confirmation.models import UserConfirmationRequired, SuspendedForConfirmation
    from data_agent.tools.interaction import ask_user_question
    import logging
    caplog.set_level(logging.INFO,logger='data_agent');loop,_=_s3_bound_question_fixture(tmp_path,monkeypatch,session_id='observable_'+route+'_'+case)
    payload=dict(question='本次orders合计采用哪个观测窗口？',confirmation_type='time_window',options=[dict(label='第一周',value='2026-10-01~2026-10-07'),dict(label='前两周',value='2026-10-01~2026-10-14')],blocking_reason='窗口实质影响当前合计。')
    def invoke(args):
        with use_agent_context(loop.context):
            if route=='automatic':return confirmation_runtime.suspend_required_question(loop, args,source='native_input_fields',operation='time_window')
            try:native_tool_receipt(loop,route,'ask_user_question',args)
            except UserConfirmationRequired as request:return confirmation_runtime.suspend_confirmation(loop, request,turn_id=loop._publication_turn_id)
            raise AssertionError('Original ask signal missing')
    original=None
    if case in {'reused','stale'}:
        invoke(payload);service=confirmation_runtime.confirmation_service(loop);original=service.checkpoint(loop.session_id);service.respond(loop.session_id,original.confirmation_id,payload['options'][0]['value'],original.version,'answer_once')
        if case=='stale':
            with use_agent_context(loop.context):external_source_write(loop,'orders',pd.DataFrame(dict(day=pd.date_range('2026-10-08',periods=7),amount=[20]*7)),restore=True)
        loop._publication_turn_id='next_occurrence'
    if case=='advisory':
        from data_agent.agent.confirmation.models import ConfirmationContractError
        payload=dict(question='是否同意使用这个内部方法？',confirmation_type='method_confirmation',options=[dict(label='同意',value='yes')])
        before=confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records
        caplog.clear()
        with pytest.raises(ConfirmationContractError):invoke(payload)
        assert confirmation_runtime.confirmation_service(loop)._store(loop.session_id).read_only().records==before
        assert not [q for q in caplog.records if q.getMessage()=='Confirmation decision']
        assert confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id) is None
        (tmp_path/'o03-o04.json').write_text(json.dumps(dict(route=route,case=case,
            retired_contract='method_confirmation',decision_events=[],suspended=False,Provider=0),ensure_ascii=False),encoding='utf-8')
        return
    caplog.clear();result=invoke(payload);events=[dict(getattr(q,'extra_data',{}) or {}) for q in caplog.records if q.getMessage()=='Confirmation decision'];suspended=isinstance(result,SuspendedForConfirmation)
    expected='advisory' if case=='advisory' else 'reused' if case=='reused' else 'confirmation'
    capture=dict(route=route,case=case,expected_disposition=expected,expected_suspended=case in {'necessary','stale'},actual_suspended=suspended,events=events,Provider=0,remote_MCP=0)
    (tmp_path/'o03-o04.json').write_text(json.dumps(capture,ensure_ascii=False,indent=2),encoding='utf-8')
    assert len(events)==1,events
    event=events[0];assert event['event']=='confirmation_decision' and event['producer']==('native_input_fields' if route=='automatic' else 'ask_user_question')
    assert event['disposition']==expected and event['suspended']==suspended==capture['expected_suspended'] and event['reason']
    assert event['scope_summary']['requirement_count']==1 and 'data_version' in event['scope_summary'] and 'spec_version' in event['scope_summary']
    if case=='reused':assert confirmation_runtime.confirmation_service(loop).checkpoint(loop.session_id) is None
    if case=='stale':assert result.confirmation_id!=original.confirmation_id and confirmation_runtime.confirmation_service(loop).get(loop.session_id,original.confirmation_id).response==payload['options'][0]['value']


@pytest.mark.parametrize('size',['small','medium','large'])
def test_original_ac38_o01_o02_normal_fixed_sizes_bound_calls_and_preserve_details(engine,tmp_path,caplog,size):
    from tests.test_trusted_publication_runtime import _NativeProductModel
    from data_agent.llm.client import LLMClient,Response
    from data_agent.llm.request_policy import RequestPolicy
    from types import SimpleNamespace
    import logging,hashlib
    caplog.set_level(logging.INFO,logger='data_agent')
    manifest=json.loads((Path(__file__).parent/'fixtures/answer_content/manifest.json').read_text(encoding='utf-8'));case=next(c for c in manifest['cases'] if c['id']==size);n=case['group_count']
    frame=pd.DataFrame({'name':[f'segment_{i}' for i in range(n)],'count':[i*10 for i in range(n)],'revenue':[i*100 for i in range(n)]})
    content=f'加载附件将其命名为sales；交付全部{n}组name、count、revenue，保留最后一组，并说明原文件内描述范围。'
    discovery_query='在受限沙盒中执行自定义 获取按指定列排序的'
    specs=[{'kind':'table','scope':{'datasets':['sales']}}];calls=[];main=[];audit_text='这些分组仅描述当前原文件，不代表外部总体。'
    class Model(_NativeProductModel):
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, **kw)
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            payload=json.dumps({'system':system,'messages':messages,'tools':kw.get('tools')},ensure_ascii=False,indent=2)
            response=super().chat(messages,system=system,**kw)
            with (tmp_path/('ac38-main-'+str(len(main)+1).zfill(3)+'.json')).open('x',encoding='utf-8') as handle:handle.write(payload)
            main.append(dict(system_chars=len(system),message_chars=sum(len(str(m.get('content',''))) for m in messages),
                tools=[c.name for c in response.tool_calls],candidate_chars=len(response.text or '')))
            return response
    model=Model(content, 'sales', 'top_n', {'name': 'sales', 'sort_by': 'count', 'n': n, 'ascending': True, 'columns': 'name,count,revenue'}, specs, [('tool_search', {'keyword': discovery_query}), ('run_python', {'code': "result={'groups':get_dataset('sales').to_dict('records')}", 'inputs': ['sales'], 'outputs': [{'key': 'groups', 'kind': 'table'}]})], terminal_content=[{'purpose': 'interpretation', 'text': audit_text}], product_filters=[{'kind': 'claim', 'tool': 'top_n'}], authorization_permissions='all')
    def transport(**kw):
        assert is_publication_review(kw['messages'][0]['content'])
        calls.append(dict(kind='audit',num_retries=kw['num_retries'],tools=bool(kw.get('tools')),
            prompt_chars=sum(len(str(m.get('content',''))) for m in kw['messages'])))
        q=json.loads(kw['messages'][-1]['content']);review=_n_audit_response(q,{audit_text:'accept'},coverage_outcome='satisfied',originals=[content],proposals=specs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=review.text,tool_calls=[],
            reasoning_content=''),finish_reason='stop')],usage=None)
    from tests.support.m05_transport import ExplicitAuthorizationTransport
    def authorization_permissions(request):
        assert request['current_request']['text']==content
        return 'all'
    authorization_transport=ExplicitAuthorizationTransport(transport,permitted=authorization_permissions)
    auxiliary=LLMClient(model_id='private/offline-fixed-size',transport=authorization_transport,request_policy=RequestPolicy(max_attempts=1),max_tokens=2048)
    loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[frame],'fixed_sizes_'+size,auxiliary_client=auxiliary)
    prompt=_publication_owner.publication_prompt(loop);groups=next(c['value'] for c in answer['source_snapshot']['claims'] if c['basis_refs'][0]['result_path']==['result_data','groups'])
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='run_python');_,cfg=engine;detail=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];physical=detail.read_bytes()
    logs=[dict(message=r.getMessage(),data=getattr(r,'extra_data',{})) for r in caplog.records if r.getMessage() in ['LLM playbook result','Playbook selection']]
    capture=dict(size=size,fixture=case,calls=calls,main=main,answer=answer,prompt_chars=max(q['system_chars'] for q in main),cold_prompt_chars=len(prompt),detail_ref=receipt['detail_ref'],detail_sha256=hashlib.sha256(physical).hexdigest(),logs=logs,Provider=0,remote_MCP=0,scope='Fixed synthetic cases, injected local transport;retired intent/playbook;one original typed audit,not real Provider or population performance')
    (tmp_path/'normal-fixed-size.json').write_text(json.dumps(capture,ensure_ascii=False,indent=2),encoding='utf-8')
    assert groups==frame.to_dict('records') and f'segment_{n-1}' in visible_text(answer['body'])
    table_claims=[c for c in answer['source_snapshot']['claims'] if len(c['basis_refs'])==1 and c['basis_refs'][0]['tool_name']=='top_n' and c['basis_refs'][0]['result_path']==['records']]
    assert len(table_claims)==1
    table_claim=table_claims[0];proof=table_claim['basis_refs'][0]
    table_receipts=[r for r in loop.context.analysis_state.tool_receipts if r['id']==proof['receipt_id']];assert len(table_receipts)==1
    table_receipt=table_receipts[0];expected_rows=frame.to_dict('records')
    assert table_claim['value']==expected_rows and len(table_claim['value'])==n and all(set(row)=={'name','count','revenue'} for row in table_claim['value'])
    assert table_receipt['tool_name']=='top_n' and table_receipt['arguments']=={'name':'sales','sort_by':'count','n':n,'ascending':True,'columns':'name,count,revenue'}
    assert proof['session_id']==loop.session_id and proof['result_sha256']==table_receipt['structured_result_sha256'] and proof['data_identities']==table_receipt['data_identities']
    assert set(proof['data_identities'])=={'sales'} and proof['data_identities']['sales']==answer['source_snapshot']['data_identities']['sales']
    assert table_claim['target']['dataset']=='sales' and table_claim['target']['parameters']==registry.get(table_claim['target']['tool']).effective_arguments(table_receipt['arguments'])
    root=next(r for r in answer['source_snapshot']['requirements'] if r.get('request_root'))
    assert table_claim['id'] in set(root.get('claim_ids',[]))|set(root.get('product_claim_ids',[]))
    table_spans=[t for t in answer['render_trace'] if t.get('kind')=='claim' and t.get('ref')==table_claim['id'] and t.get('disposition')=='accepted'];assert table_spans
    for span in table_spans:
        shown=span_text(answer, span);assert answer['body'][span['start']:span['end']]==shown and root['id'] in span['requirement_ids']
        tables=[table for table in table_rows(shown) if table and table[0]==['name','count','revenue']]
        assert len(tables)==1 and len(tables[0])==n+1 and [row[0] for row in tables[0][1:]]==frame['name'].tolist()
        assert all(has_record(shown,row) for row in expected_rows)
    assert all(q['system_chars']<=manifest['prompt_max_chars'] for q in main) and all(q['prompt_chars']<=manifest['prompt_max_chars'] for q in calls) and [c for c in model.calls if c not in {'tool_search','load_data'}]==['start_analysis','run_python','top_n'] and len(main)<=5
    # Read the actual original search response, not injected or filtered tools.
    from data_agent.session.history import load_session
    discoveries=[]
    for message in load_session(loop.session_id)['messages']:
        if message.get('role')=='tool' and message.get('name')=='tool_search':
            actual=json.JSONDecoder().raw_decode(message['content'])[0]
            discoveries.append(actual)
    assert len(discoveries)==3
    assert [row['keyword'] for row in discoveries[:2]]==['run_python','top_n']
    discovered,=[row for row in discoveries if row['keyword']==discovery_query]
    assert discovered['keyword']==discovery_query
    assert discovered['matches']==discovered['returned']==len(discovered['tools'])==2
    assert {tool['name'] for tool in discovered['tools']}=={'run_python','top_n'}
    for tool in discovered['tools']:
        definition=registry.get(tool['name'])
        assert tool['description_truncated']==(len(definition.description)>200)
        assert tool['description']==definition.description[:200]
        assert 'tool_parameters' not in tool
    assert [q['kind'] for q in calls]==['audit'] and all(q['num_retries']==0 and not q['tools'] for q in calls)
    assert [q['role'] for q in authorization_transport.physical_calls]==['authorization','audit']
    assert len(authorization_transport.authorization_requests)==1 and all(q['num_retries']==0 for q in authorization_transport.physical_calls)
    # Standalone source/error-code oracles remain in the original O01/O02
    # selector tests. The normal chain no longer dispatches those retired tasks.
    assert not logs
    from data_agent.utils.logging import JSONFormatter
    assert 'secret-local-fixture-token' not in '\n'.join(JSONFormatter().format(q) for q in caplog.records)
    assert audit_text in answer['body'] and answer['requirement_outcomes'][0]['status']=='answered'
    assert receipt['detail_ref']['sha256']=='sha256:'+hashlib.sha256(physical).hexdigest()
    if size=='large':assert 'segment_149' in physical.decode('utf-8')

    if size=='large':
        from tests.support.rewrite_author import rewrite_response
        from tests.support.review_observation import observed_turn
        from tests.support.execution_authorization import authorization_response,is_authorization_request
        from data_agent.agent.publication.accepted_answers import read_answer
        from copy import deepcopy
        original_ref=deepcopy(loop.context.analysis_state.accepted_answers[-1])
        original_bytes=(cfg.sessions_resolved/loop.session_id/original_ref['path']).read_bytes()
        prior_receipts=deepcopy(loop.context.analysis_state.tool_receipts)
        rewrite_frames=[]
        class RewriteMain:
            def chat(self,messages,system='',tools=None,**kwargs):
                assert not is_authorization_request(tools) and not is_publication_review(system)
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                rewrite_frames.append({'system':system,'messages':deepcopy(messages),'tools':deepcopy(tools)})
                slot,=[key for key,aid in view['answer_slots'].items() if aid==original_ref['answer_id']]
                return rewrite_response(view,source_answer=slot,audience='plain',scope='turn',
                    content=[{'purpose':'interpretation','text':'完整分组原值及原文件描述范围已保留。'}],call_id='large-exact-rewrite')
        class RewriteReview:
            def __init__(self):self.audit_requests=[];self.authorization_requests=[]
            def chat_once(self,messages,system='',response_format=None,**kwargs):
                assert response_format=={'type':'json_object'}
                return self.chat(messages,system=system,**kwargs)
            def chat(self,messages,system='',tools=None,**kwargs):
                request=json.loads(messages[-1]['content'])
                if is_authorization_request(tools):
                    self.authorization_requests.append(deepcopy(request))
                    assert request['current_request']['text']=='仅把刚才完整分组结果改为简明表达，保留全部分组、原值和原文件范围。'
                    return authorization_response(request,permitted=(),answer_id=original_ref['answer_id'])
                assert is_publication_review(system)
                self.audit_requests.append(deepcopy(request))
                values=[claim['value'] for claim in request['claims'] if isinstance(claim.get('value'),list)]
                assert expected_rows in values
                assert all(has_record(request['rendered_candidate'],row) for row in expected_rows)
                assert 'segment_149' in visible_text(request['rendered_candidate'])
                return _n_audit_response(request,{'完整分组原值及原文件描述范围已保留。':'accept'},coverage_outcome='satisfied',originals=['仅把刚才完整分组结果改为简明表达，保留全部分组、原值和原文件范围。'])
        reviewer=RewriteReview()
        loop.client,loop.auxiliary_llm_client=RewriteMain(),reviewer
        changed=observed_turn(loop,'仅把刚才完整分组结果改为简明表达，保留全部分组、原值和原文件范围。')
        new=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        (tmp_path/'ac38-large-exact-rewrite.json').write_text(json.dumps({'frames':rewrite_frames,
            'authorization':reviewer.authorization_requests,'audit':reviewer.audit_requests,'answer':new},
            ensure_ascii=False,indent=2),encoding='utf-8')
        assert len(rewrite_frames)==2 and all(len(item['system'])<=manifest['prompt_max_chars'] for item in rewrite_frames)
        assert len(reviewer.authorization_requests)==len(reviewer.audit_requests)==1
        assert changed.content==new['body'] and all(row['status']=='answered' for row in new['requirement_outcomes'])
        assert all(has_record(changed.content,row) for row in expected_rows)
        assert loop.context.analysis_state.tool_receipts==prior_receipts
        assert (cfg.sessions_resolved/loop.session_id/original_ref['path']).read_bytes()==original_bytes


@pytest.mark.parametrize('route',['direct','registry'])
def test_original_o03_grouped_nonblocking_log_keeps_question_and_answer_private(tmp_path,monkeypatch,caplog,route):
    from tests.test_confirmation_runtime import _s3_mixed_question_loop
    from data_agent.utils.logging import JSONFormatter
    import logging
    caplog.set_level(logging.INFO,logger='data_agent')
    loop,service,cost,method,window,invoke=_s3_mixed_question_loop(tmp_path,monkeypatch,route)
    method=dict(method,question='private-question-marker：是否使用留存方法继续？')
    from data_agent.agent.confirmation.models import ConfirmationContractError
    before=service._store(loop.session_id).read_only().records
    with pytest.raises(ConfirmationContractError):invoke([cost,method])
    assert service._store(loop.session_id).read_only().records==before
    caplog.clear();result=invoke([cost])
    events=[q for q in caplog.records if q.getMessage()=='Confirmation decision'];assert len(events)==1 and isinstance(result,str) and service.checkpoint(loop.session_id) is None
    formatted=JSONFormatter().format(events[0]);data=events[0].extra_data
    (tmp_path/'o03-grouped-private.json').write_text(json.dumps(dict(route=route,event=data,formatted=formatted,Provider=0),ensure_ascii=False,indent=2),encoding='utf-8')
    assert data['disposition']=='advisory' and not data['suspended']
    assert 'private-question-marker' not in formatted and cost['question'] not in formatted and '"include"' not in formatted
