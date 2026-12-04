
from data_agent.session.history import committed_answer_refs
from tests.support.source_units import external_source_write
from tests.support.plan_inputs import declared_unit_deliveries
from tests.support.publication_inputs import persist_original_data
import data_agent.agent.publication.answer_source as _owner_data_agent_agent_publication_answer_source
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from tests.support.component_drafts import component_candidate, component_draft, component_snapshot, confirmed_component_snapshot
from data_agent.agent.publication import runtime as _publication_owner
import json as _component_json
from tests.support.component_drafts import compose_component
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.support.publication_runtime import audit_reasons, declare_review_original
"""Current grouped frames keep source grain, methods and version identity."""
from tests.support.rendered_text import visible_text, table_rows, has_pair, has_number, has_record

import json

import pandas as pd
import pytest


def _source():
    return pd.DataFrame({"channel":["A","A","A","B"],"order_id":["X","X","Y","Z"],"amount":[10.0,None,10.0,0.0]})


def _assert_original_reads(loop, original, reference):
    receipts = loop.context.analysis_state.tool_receipts
    assert receipts[:len(original)] == original
    reads = receipts[len(original):]
    assert reads
    for row in reads:
        assert row['tool_name'] == 'read_file'
        assert row['arguments']['view'] == 'accepted_answer'
        assert row['arguments']['path'] == reference['path']
        assert 'sha256:' + row['arguments']['expected_sha256'] == reference['sha256']


def _compose_grouped_with_gaps(loop, snapshot, gaps):
    from data_agent.llm.client import Response
    from tests.support.publication_runtime import _NativeProductModel, draft

    requirements = snapshot.as_dict()['requirements']
    sections = json.loads(draft(snapshot))['sections']
    texts = []
    for original, explanation in gaps.items():
        owner, = [row['id'] for row in requirements if row.get('source_request') == original]
        text = {'kind': 'text', 'purpose': 'limitation', 'text': explanation}
        sections.append({'requirement_ids': [owner], 'parts': [text]})
        texts.append(text)

    class Reviewer(_NativeProductModel):
        def review_live(self, view):
            decisions = json.loads(super().review_live(view).text)
            for slot, part in view['parts'].items():
                if part['kind'] == 'request' and part['text'] in gaps:
                    decisions['decisions'][slot] = {'disposition': 'gap', 'reason': gaps[part['text']]}
            return Response(text=json.dumps(decisions, ensure_ascii=False))

    reviewer = Reviewer('', None, None, {}, [], terminal_content=texts)
    reviewer.review_originals.update(row['source_request'] for row in requirements)
    loop.auxiliary_llm_client = reviewer
    body, error = component_candidate(loop, snapshot=snapshot, sections=sections)
    assert error is None and len(reviewer.audit_requests) == 1
    return body


def test_terminal_publication_keeps_aggregate_and_comparison_with_auxiliary_tool(engine):
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    from tests.test_r3_comparison_host_claims import _actual_comparisons
    loop,cfg=_actual_comparisons(engine)
    persist_original_data(loop,"sales",_source())
    request(loop,"保留分组各计数和金额",{'kind':'table','scope':{'datasets':['sales'],'parameters':{
        'transform_operation':'group_aggregate','transform_parameters':{'group_by':['channel'],'agg':{'amount':['sum','count','size'],'order_id':['nunique']}},'transform_output':'measurement_records'}}})
    rid,result=execute(loop,"transform_data",{"name":"sales","operation":"group_aggregate","group_by":["channel"],"aggregations":[{"column":"amount","functions":["sum","count","size"]},{"column":"order_id","functions":["nunique"]}]})
    request(loop,"辅助 Python 描述",{'kind': 'measurement', 'scope': {'datasets': ['sales'],'quantity':'value','parameters':{'python_output':'rows'}}})
    from data_agent.agent.publication.contracts import encode
    loop.auxiliary_llm_client.review_execution_data.update(encode(value) for value in (
        {'rows':4},{'sales':{'fields':['channel','order_id','amount']}},
        {'sales':{'rows':4}},{'sales':{'row_scopes':[]}}))
    auxiliary_id,auxiliary=execute(loop,"run_python",{"code":"df=get_dataset('sales'); result={'rows':len(df)}","purpose":"preserve auxiliary result",'inputs':['sales'],'outputs':[{'key':'rows','kind':'measurement'}]})
    first=result["measurement_records"][0]
    assert first=={"channel":"A","amount_sum":20.0,"amount_count":2,"amount_size":3,"order_id_nunique":2}
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(draft(host)).get('sections', []));assert error is None
    assert "amount_sum" in visible_text(body) and has_number(body, 'amount：后期', 11)
    raw_rows=next(c for c in host.as_dict()['claims'] if c['basis_refs'][0]['receipt_id']==auxiliary_id and c['basis_refs'][0]['result_path']==['result_data','rows'])
    assert raw_rows['value']==auxiliary['result_data']['rows']==4 and raw_rows['target'].get('completion_gap')
    assert any(t['kind']=='claim' and t['ref']==raw_rows['id'] and t['disposition']=='accepted' for t in loop._accepted_answer['render_trace'])
    from tests.support.rendered_text import span_text
    assert any('{"rows":4}' in visible_text(span_text(loop._accepted_answer,t))
        for t in loop._accepted_answer['render_trace']
        if t['kind']=='claim' and t['ref']==raw_rows['id'] and t['disposition']=='accepted')
    auxiliary_req=next(r for r in host.as_dict()['requirements'] if r['text']=='辅助 Python 描述')
    assert next(o for o in loop._accepted_answer['requirement_outcomes'] if o['requirement_id']==auxiliary_req['id'])['status']!='answered'
    from data_agent.agent.publication.facts import _safe_path
    _safe_path(loop.context.analysis_state.tool_receipts[-2]["detail_ref"]["path"]).write_text("corrupt",encoding="utf-8")
    changed=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);body,error=component_candidate(loop,snapshot=changed,sections=_component_json.loads(draft(changed)).get('sections', []));assert error is None
    assert not any(c["basis_refs"][0]["receipt_id"]==rid for c in changed.as_dict()["claims"])
    assert has_number(body,'amount：后期',11)
    assert loop._accepted_answer['audit_status']=='unavailable'
    from data_agent.agent.publication.native import resolve_native_products
    with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=rid)
    grouped_req=next(r for r in changed.as_dict()['requirements'] if r['text']=='保留分组各计数和金额')
    assert next(o for o in loop._accepted_answer['requirement_outcomes']
                if o['requirement_id']==grouped_req['id'])['status']!='answered'


def test_grouped_values_keep_count_size_nunique_and_source_rows(engine):
    loop, cfg, rid, result = _grouped(engine)
    assert result["rows"] == 2
    assert result["source_observation"]["rows"] == 4
    assert result["measurement_records"] == [
        {"channel":"A","amount_sum":20.0,"amount_count":2,"amount_size":3,"order_id_nunique":2},
        {"channel":"B","amount_sum":0.0,"amount_count":1,"amount_size":1,"order_id_nunique":1},
    ]
    snap=component_snapshot(loop); host=snap.as_dict()
    source=next(c for c in host["claims"] if c["basis_refs"][0]["result_path"]==["source_observation"])
    assert source["value"]["rows"]==4 and source["scope"]["dataset"]=="sales"
    assert set(source["basis_refs"][0]["data_identities"])=={"sales","by_channel"}
    derived, = [c for c in host['claims'] if c['basis_refs'][0]['result_path'] == ['rows']]
    assert derived['scope']['dataset'] == 'by_channel' and derived['value'] == 2
    sections = _component_json.loads(draft(snap))['sections']
    sections[0]['parts'].append({'kind': 'claim', 'ref': derived['id']})
    body,error=component_candidate(loop,snapshot=snap,sections=sections); assert error is None
    (cfg.sessions_resolved/loop.session_id/'r3-grouped-original-observation23.json').write_text(json.dumps({'snapshot':host,'answer':loop._accepted_answer,'body':body},ensure_ascii=False,indent=2),'utf-8')
    assert has_record(body, {'channel':'A','amount_sum':20.0,'amount_count':2,'amount_size':3,'order_id_nunique':2}) and has_record(body, {'channel':'B','amount_sum':0.0,'amount_count':1,'amount_size':1,'order_id_nunique':1})
    assert "非空值个数" in body and "组内行数" in body and "非空唯一值个数" in body
    assert "单位未知" in body
    assert (has_pair(body, '派生表 by_channel 记录数', '2 条') or '派生表 by_channel 记录数：2 条' in visible_text(body)) and has_number(body, 'rows', 4)
    assert 'submit_answer' not in {tool['name'] for tool in loop._tools_for_current_round()}
    sections[0]['parts'].append({'kind':'claim','ref':'c_forged_99'})
    body,error=component_candidate(loop,snapshot=snap,sections=sections); assert error is None
    assert not getattr(loop,"_turn_finalization_recovery_used",False)
    assert not any(t.get('ref')=='c_forged_99' and t['disposition']=='accepted'
                   for t in loop._accepted_answer['render_trace'])
    assert has_number(body, 'amount_sum', 20.0)


def test_aggregate_source_date_span_is_bound_to_current_source_version(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    from tests.test_native_business_contracts import seed
    from data_agent.session.history import load_session
    loop,cfg=engine
    frame=_source();frame['date']=pd.date_range('2026-09-01',periods=4)
    persist_original_data(loop,'sales',frame);seed(loop,datasets=('sales',))
    original='保留分组各计数、原始行数和观测日期'
    parameters={'group_by':['channel'],'agg':{'amount':['sum','count','size'],'order_id':['nunique']}}
    args={'name':'sales','save_as':'by_channel','operation':'group_aggregate','group_by':['channel'],
        'aggregations':[{'column':'amount','functions':['sum','count','size']},{'column':'order_id','functions':['nunique']}]}
    model=_NativeProductModel(original,'sales','transform_data',args,[],
        product_filters=[{'kind':'claim','tool':'transform_data','dataset':'sales','parameters':{'transform_output':output}}
                         for output in ('measurement_records','source_observation')]+[
                         {'kind':'claim','tool':'transform_data','dataset':'by_channel','parameters':{'transform_output':'derived_rows'}}],
        )
    loop.client=loop.auxiliary_llm_client=model
    def change_before_commit(owner,message,body):
        assert '2026-09-01 00:00:00' in body and '2026-09-04 00:00:00' in body
        assert has_pair(body,'源观测日期含首尾日数','4 天') or '源观测日期含首尾日数：4 天' in visible_text(body)
        candidate=owner._accepted_answer
        day,=[c for c in candidate['source_snapshot']['claims'] if c.get('derivation',{}).get('operator')=='inclusive_calendar_days']
        assert day['value']==4 and day['unit']=='天'
        assert day['derivation']['operand_paths']==[
            ['source_observation','observation_window','columns','date','min'],
            ['source_observation','observation_window','columns','date','max']]
        executed,=[receipt for receipt in owner.context.analysis_state.tool_receipts if receipt['tool_name']=='transform_data']
        assert executed['method_parameters']['name']=='sales' and executed['method_parameters']['save_as']=='by_channel'
        assert all(executed['method_parameters'][key]==value for key,value in args.items())
        output=json.loads((cfg.sessions_resolved/owner.session_id/executed['detail_ref']['path']).read_bytes())
        assert output['parameters']==parameters
        changed=frame.copy();changed.loc[0,'date']=pd.Timestamp('2026-08-31')
        external_source_write(owner,'sales',changed,restore=True)
    with observe_commit(change_before_commit) as commits:
        result=observed_turn(loop,original)
    assert len(commits)==1 and commits[0]['error'],result
    assert commits[0]['before'].messages==commits[0]['after'].messages
    assert not committed_answer_refs(loop.session_id)
    assert not any(message.get('answer_ref') for message in load_session(loop.session_id)['messages'])
    from tests.support.publication_inputs import read_original_frame
    assert read_original_frame(loop,'sales')['date'].min()==pd.Timestamp('2026-08-31')


def test_current_presentation_request_changes_only_the_verified_aggregate_claim(engine,tmp_path):
    from data_agent.agent.context import use_agent_context
    from copy import deepcopy
    from tests.support.publication_runtime import NativeRewriteModel,published_refs
    from tests.support.review_observation import observed_turn
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_shared_contract_normal_chains import _cold_refresh_answer
    loop,cfg,original,ref,raw=_current_grouped(engine,tmp_path)
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    text="按当前分组说明观测差异；金额与三种计数的口径不同，未来行动阈值仍需另行确定。"
    model=NativeRewriteModel('business');model.terminal_content=[{'purpose':'interpretation','text':text}]
    model.review_originals.update(r['source_request'] for r in original['source_snapshot']['requirements'])
    loop.client=loop.auxiliary_llm_client=model
    result=observed_turn(loop,"请改成业务负责人表达，保留同一事实。")
    answer=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1]);body=answer['body']
    assert text in body and has_number(body, 'amount_sum', 20.0) and "投放" not in body
    assert all(o['status']=='answered' for o in answer['requirement_outcomes']),result
    assert len(model.audit_requests)==1
    _assert_original_reads(loop, receipts, ref)
    old={c['id']:c for c in original['source_snapshot']['claims']}
    current={c['id']:c for c in answer['source_snapshot']['claims']}
    assert all(current[cid]==old[cid] for cid in published_refs(original,'claim'))
    assert set(published_refs(answer,'claim'))==set(published_refs(original,'claim'))
    assert read_answer(loop.session_id,ref)==original and (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw
    message=next(m for m in reversed(loop.messages) if m.get('answer_id')==answer['answer_id'])
    _cold_refresh_answer(cfg,loop.session_id,message,answer)
    forged={'schema':CURRENT_ANSWER_SCHEMA,'sections':[{'requirement_ids':['rq_other'],'parts':[
        {'kind':'text','purpose':'interpretation','text':text,'claim_refs':published_refs(original,'claim')}]}]}
    with use_agent_context(loop.context):
        body,error=_publication_owner.publish(loop,component_draft(_owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop),sections=_component_json.loads(json.dumps(forged,ensure_ascii=False)).get('sections', [])));assert error is None
    forged_answer = loop._accepted_answer
    assert text not in body and not any(row['kind'] == 'text' and row['disposition'] == 'accepted'
                                        for row in forged_answer['render_trace'])
    continued, = [row for row in forged_answer['render_trace'] if row['kind'] == 'continuation']
    assert continued['answer_ref'] == ref
    assert has_number(read_answer(loop.session_id, continued['answer_ref'])['body'], 'amount_sum', 20.0)
    assert any(i['code']=='unknown_requirement_ref' for i in loop._accepted_answer['issues'])


def test_current_action_subgoal_has_a_bound_gap_without_losing_aggregate_values(engine):
    loop,cfg,rid,result=_grouped(engine)
    request(loop,"请给出有条件行动建议。",kind="conditional_action")
    snap=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);req=next(r for r in snap.as_dict()["requirements"] if r["text"]=="请给出有条件行动建议。")
    text="仅当未来可比窗口的成本和效果两项条件均满足时再作决策；当前未测这些条件。"
    raw=json.loads(draft(snap));raw['sections'].append({'requirement_ids':[req['id']],
        'parts':[{'kind':'text','purpose':'conditional_action','text':text,'claim_refs':req['claim_ids']}]})
    from tests.test_publication_audit_view import AuditClient
    loop.client=loop.auxiliary_llm_client=AuditClient(['reject'])
    body,error=component_candidate(loop,snapshot=snap,sections=raw['sections']);assert error is None
    assert has_number(body,'amount_sum',20.0) and '两项条件均满足' not in body
    assert len(loop.client.calls)==1
    assert sum(t['kind']=='gap' and t['ref']==req['id'] for t in loop._accepted_answer['render_trace'])==1
    assert next(o for o in loop._accepted_answer['requirement_outcomes'] if o['requirement_id']==req['id'])['status']!='answered'


def test_confirmed_partial_result_keeps_observation_and_itemizes_missing_result(engine):
    loop,cfg,candidate,service,rid,result=_formula(engine,choice="both",columns=["order_amount"])
    request(loop,"判断促销增量是否成立")
    snap=confirmed_component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
    gaps = {'计算账面净收益': '已确认成本口径；本次未取得该口径的增量和成本计算，账面净收益未计算。',
            '判断促销增量是否成立': '现有订单金额只是观测，缺少对照，促销增量证据不足。'}
    body = _compose_grouped_with_gaps(loop, snap, gaps)
    assert result["measurement_records"]==[{"channel":"all","order_amount_sum":120}]
    assert has_number(body, 'order_amount_sum', 120) and all(text in body for text in gaps.values())
    assert not any(c.get("target",{}).get("statistic")=="accounting_net" for c in snap.as_dict()["claims"])
    outcomes = {row['requirement_id']: row['status'] for row in loop._accepted_answer['requirement_outcomes']}
    for row in snap.as_dict()['requirements']:
        if row['source_request'] in gaps:
            assert outcomes[row['id']] != 'answered'
    assert candidate.options[1].value==service.get(loop.session_id,candidate.confirmation_id).response


@pytest.mark.parametrize("fault",["none","pending","skipped","foreign_session","forged_response","changed_scope","missing_response_id","changed_source","corrupt"])
def test_partial_scope_requires_resolved_same_session_business_confirmation(engine,fault):
    from dataclasses import replace
    from data_agent.agent.confirmation.models import ConfirmationRequest
    from data_agent.agent.request_requirements import resolve_confirmation
    loop,cfg,candidate,service,rid,result=_formula(engine,choice=None if fault=="pending" else "skipped" if fault=="skipped" else "both")
    current=ConfirmationRequest.from_candidate(candidate)
    if fault=='pending':
        assert not rid and result['status']=='suspended'
        assert not any(receipt['tool_name']=='transform_data' for receipt in loop.context.analysis_state.tool_receipts)
    if fault=="foreign_session": current=replace(current,session_id="foreign_session")
    if fault=="forged_response": _change_record(loop,cfg,service,candidate,response="forged_choice")
    if fault=="changed_scope": _change_record(loop,cfg,service,candidate,spec_version="changed_spec")
    if fault=="missing_response_id": _change_record(loop,cfg,service,candidate,response_id="")
    if fault=="changed_source":
        frame=loop.context.workspace.get("promo");frame.loc[0,"increment"]+=1
        external_source_write(loop,"promo",frame,restore=True)
        from data_agent.session.history import load_canonical_history
        fresh=loop.context.workspace._publication_measurement_candidate(session_id=loop.session_id,
            turn_id=candidate.turn_id,canonical_history=load_canonical_history(loop.session_id),
            **candidate.resolution_params['measurement_mapping'])
        assert fresh is not None and fresh.data_version!=current.data_version
        # Qualify the original card ID against the actual successor version.
        # No replacement card is registered or answered.
        current=replace(current,data_version=fresh.data_version)
    if fault=="corrupt":
        from data_agent.agent.confirmation.store import ConfirmationStore
        ConfirmationStore(cfg.sessions_resolved,loop.session_id).events_path.write_text('broken',encoding='utf-8')
    if fault=="none":
        selected=resolve_confirmation(current)
        assert not {'value','claim_ids'} & selected.keys()
        assert selected["response_id"]=="aggregate_choice" and json.loads(selected["response"])["cost_columns"]==["coupon","channel_cost"]
    else:
        with pytest.raises(ValueError): resolve_confirmation(current)
        if fault=="corrupt":return
        owned=[c for c in confirmed_component_snapshot(loop).as_dict()["claims"] if c.get("target",{}).get("statistic")=="accounting_net"]
        if fault=="foreign_session":
            assert len(owned)==1 and owned[0]["derivation"]["confirmation_id"]==candidate.confirmation_id
            assert all(p["session_id"]==loop.session_id for p in owned[0]["basis_refs"])
        else: assert not owned


@pytest.mark.parametrize("fault",["none","hidden_formula","missing_response_id"])
def test_selected_formula_is_visible_in_the_real_business_choice(engine,fault):
    from dataclasses import replace
    from data_agent.agent.confirmation.models import ConfirmationRequest
    from data_agent.agent.request_requirements import resolve_confirmation
    loop,cfg,candidate,service,rid,result=_formula(engine,choice="both")
    option=candidate.options[1]
    assert 'SUM("increment") - SUM("coupon") - SUM("channel_cost")' in option.description
    assert '"promo"' in option.description
    assert json.loads(option.value)=={"schema_version":"metric_scope_formula.v1","dataset":"promo","effect_column":"increment","cost_columns":["coupon","channel_cost"]}
    if fault=="hidden_formula":
        _change_record(loop,cfg,service,candidate,options=tuple(replace(o,description=o.label) for o in candidate.options))
    if fault=="missing_response_id": _change_record(loop,cfg,service,candidate,response_id="")
    if fault=="none": assert resolve_confirmation(ConfirmationRequest.from_candidate(candidate))["response"]==option.value
    else:
        with pytest.raises(ValueError): resolve_confirmation(ConfirmationRequest.from_candidate(candidate))
        assert not any(c.get("target",{}).get("statistic")=="accounting_net" for c in confirmed_component_snapshot(loop).as_dict()["claims"])


@pytest.mark.parametrize("choice,expected",[("both",86),("coupon",96),("skipped",None),("unconfirmed",None),("missing_cost",None),("old_version",None)])
def test_current_aggregate_and_confirmed_formula_publish_only_accounting_value(engine,choice,expected):
    loop,cfg,candidate,service,rid,result=_formula(engine,choice="both" if choice in {"missing_cost","old_version"} else choice,missing=choice=="missing_cost")
    if choice=="old_version":
        frame=loop.context.workspace.get("promo");frame.loc[0,"order_amount"]+=1;external_source_write(loop,"promo",frame)
    snap=confirmed_component_snapshot(loop)
    owned=[c for c in snap.as_dict()["claims"] if c.get("target",{}).get("statistic")=="accounting_net"]
    if expected is None:
        reasons = {'skipped': '本轮跳过成本范围确认', 'unconfirmed': '未确认成本范围',
                   'missing_cost': '已确认范围中的渠道成本缺失', 'old_version': '原数据版本已变化'}
        explanation = reasons[choice] + '，账面净收益未计算。'
        body = _compose_grouped_with_gaps(loop, snap, {'计算账面净收益': explanation})
        assert not owned and explanation in body
        assert loop._accepted_answer['requirement_outcomes'][0]['status'] != 'answered'
        if choice=='old_version':
            from data_agent.agent.publication.native import resolve_native_products
            with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=rid)
        if choice!="old_version": assert any(isinstance(c["value"],list) and c["value"]==result["measurement_records"] for c in snap.as_dict()["claims"])
    else:
        body,error=component_candidate(loop,snapshot=snap,sections=json.loads(draft(snap))['sections']);assert error is None
        assert len(owned)==1 and float(owned[0]["value"])==expected and owned[0]["unit"] is None
        assert result["measurement_records"][0]["increment_sum"]==110
        assert result["measurement_records"][0]["coupon_sum"]==14
        assert result["measurement_records"][0]["channel_cost_sum"]==10
        assert owned[0]["derivation"]["formula"]["cost_columns"]==(["coupon","channel_cost"] if choice=="both" else ["coupon"])
        assert len(owned[0]["basis_refs"])==(3 if choice=="both" else 2)
        assert "账面净收益："+str(expected) in body and "不授予增量、促销因果" in body and not has_number(body, 'order_amount_sum', 120)
        assert any(c["value"]==result["measurement_records"] for c in snap.as_dict()["claims"])
        forged=json.loads(draft(snap));forged["sections"][0]["parts"].append({"kind":"claim","ref":"c_forged_net"})
        body,error=component_candidate(loop,snapshot=snap,sections=forged['sections']);assert error is None
        assert "c_forged_net" not in [t["ref"] for t in loop._accepted_answer["render_trace"] if t["disposition"]=="accepted"]
        assert "账面净收益："+str(expected) in body


@pytest.mark.parametrize("fault",["none","changed_source","missing_answer","dispatch_changed_during_commit"])
def test_presentation_continuation_requires_published_same_plan_and_source(engine,tmp_path,monkeypatch,fault):
    from data_agent.agent.context import use_agent_context
    from copy import deepcopy
    from tests.support.publication_runtime import NativeRewriteModel,published_refs
    from tests.support.review_observation import observed_turn
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_canonical_history
    loop,cfg,original,ref,raw=_current_grouped(engine,tmp_path)
    receipts=deepcopy(loop.context.analysis_state.tool_receipts)
    if fault=="changed_source":
        with use_agent_context(loop.context):
            from tests.support.publication_inputs import read_original_frame
            frame=read_original_frame(loop,'sales');frame.loc[0,"amount"]=99;external_source_write(loop,"sales",frame)
    if fault=="missing_answer": (cfg.sessions_resolved/loop.session_id/ref["path"]).unlink()
    if fault in {"changed_source","missing_answer"}:
        with use_agent_context(loop.context),pytest.raises((ContractError,ValueError,OSError)):
            _owner_data_agent_agent_publication_answer_source._baseline_product_views(loop,ref)
        assert loop.context.analysis_state.tool_receipts==receipts
        assert len(committed_answer_refs(loop.session_id))==1
        return
    model=NativeRewriteModel('analyst')
    model.terminal_content=[{'purpose':'interpretation','text':'金额和记录计数属于不同口径；当前观测仍不能确定未来行动阈值。'}]
    model.review_originals.update(r['source_request'] for r in original['source_snapshot']['requirements'])
    loop.client=loop.auxiliary_llm_client=model
    attempted=[];original_commit=runtime._commit
    if fault=='dispatch_changed_during_commit':
        def changed_before_commit(owner,message,body):
            assert has_number(body,'amount_sum',20.0)
            before=load_canonical_history(owner.session_id)
            receipt=next(r for r in owner.context.analysis_state.tool_receipts if r['tool_name']=='transform_data')
            receipt['execution_binding_ref']['sha256']='sha256:'+'0'*64
            refusal=original_commit(owner,message,body)
            attempted.append(refusal)
            assert refusal and load_canonical_history(owner.session_id)==before
            return refusal
        monkeypatch.setattr(runtime,'_commit',changed_before_commit)
    result=observed_turn(loop,'请改成分析师表达，保留同一限制。')
    expected_receipts=deepcopy(receipts)
    if fault=='dispatch_changed_during_commit':
        next(r for r in expected_receipts if r['tool_name']=='transform_data')['execution_binding_ref']['sha256']='sha256:'+'0'*64
    _assert_original_reads(loop, expected_receipts, ref)
    assert read_answer(loop.session_id,ref)==original and (cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()==raw
    if fault=='dispatch_changed_during_commit':
        assert attempted and len(committed_answer_refs(loop.session_id))==1,result
    else:
        answer=read_answer(loop.session_id,committed_answer_refs(loop.session_id)[-1])
        assert has_number(answer['body'],'amount_sum',20.0) and len(model.audit_requests)==1,result
        assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
        assert set(published_refs(answer,'claim'))==set(published_refs(original,'claim'))


@pytest.mark.parametrize("fault",["changed_derived","changed_source","wrong_result_dataset"])
def test_stale_source_or_wrong_derived_row_cannot_bind(engine,fault):
    loop,cfg,rid,result=_grouped(engine)
    if fault in {"changed_derived","changed_source"}:
        name="by_channel" if fault=="changed_derived" else "sales"
        from tests.support.publication_inputs import read_original_frame
        frame=read_original_frame(loop,name);frame.loc[0,"amount_sum" if fault=="changed_derived" else "amount"]=99
        external_source_write(loop,name,frame,restore=True)
    else:
        from tests.test_r3_comparison_host_claims import _tamper
        result["dataset"]="foreign_derived";_tamper(loop,cfg,rid,result)
    snap=component_snapshot(loop)
    assert not any(c["basis_refs"][0]["receipt_id"]==rid for c in snap.as_dict()["claims"])
    body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    assert not has_number(body,'amount_sum',20.0)
    # The request needs the grouped table. Neither a stale row nor the absence
    # of any retained table supplies its amounts.
    settled='evidence_insufficient' if fault=='changed_source' else 'failed'
    assert loop._accepted_answer['requirement_outcomes'][0]['status']==settled
    assert ("证据不足" if fault=='changed_source' else "未完成") in body
    assert not [c for c in loop._accepted_answer['source_snapshot']['claims']
                if any(b['receipt_id']==rid for b in c['basis_refs'])]


def test_auto_named_grouped_result_requires_one_recorded_derived_identity(engine):
    loop,cfg=engine;persist_original_data(loop,"sales",_source())
    request(loop,"计算自动命名分组结果",{'kind': 'table', 'scope': {'datasets': ['sales']}})
    rid,result=execute(loop,"transform_data",{"name":"sales","operation":"group_aggregate","group_by":["channel"],"aggregations":[{"column":"amount","functions":["sum","count","size"]},{"column":"order_id","functions":["nunique"]}]})
    target=result["dataset"]
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    assert target!="sales" and target in receipt["data_identities"]
    snap=component_snapshot(loop)
    assert any(c["value"]==result["measurement_records"] for c in snap.as_dict()["claims"])
    # An unrelated derived frame is not a second authority; the original result names the exact one.
    copied=pd.DataFrame({'channel':['A','B'],'amount_sum':[20.,0.],'amount_count':[2,1],
        'amount_size':[3,1],'order_id_nunique':[2,1]})
    created=loop.context.workspace.derive("sales","other_derived",copied,expression="independent derived copy")
    assert not created.startswith('Error:')
    assert loop.context.workspace._publication_data_identity('other_derived')['version_id']!=receipt['data_identities'][target]['version_id']
    assert component_snapshot(loop).as_dict()["claims"]==snap.as_dict()["claims"]
    from tests.test_r3_comparison_host_claims import _tamper
    result["dataset"]="other_derived";_tamper(loop,cfg,rid,result)
    assert not component_snapshot(loop).as_dict()["claims"]


def test_proven_old_source_is_local_gap_beside_current_grouped_result(engine):
    loop,cfg,old_rid,result=_grouped(engine)
    persist_original_data(loop,"current_sales",_source())
    request(loop,"保留独立当前分组结果",{'kind': 'table', 'scope': {'datasets': ['current_sales']}})
    rid,result=execute(loop,"transform_data",{"name":"current_sales","operation":"group_aggregate","group_by":["channel"],"aggregations":[{"column":"amount","functions":["sum","count","size"]},{"column":"order_id","functions":["nunique"]}]})
    frame=loop.context.workspace.get("sales");frame.loc[0,"amount"]=99;external_source_write(loop,"sales",frame)
    snap=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);claims=snap.as_dict()["claims"]
    assert claims and all(c["basis_refs"][0]["receipt_id"]==rid for c in claims)
    assert not any(c["basis_refs"][0]["receipt_id"]==old_rid for c in claims)
    explanation = '原 sales 来源版本已变化，旧分组结果的证据不足，需以原问所需版本复核。'
    body = _compose_grouped_with_gaps(loop, snap, {'保留分组各计数、原始行数和观测日期': explanation})
    assert has_number(body, 'amount_sum', 20.0) and explanation in body
    old_req=next(r for r in snap.as_dict()['requirements'] if r['text']=='保留分组各计数、原始行数和观测日期')
    assert next(o for o in loop._accepted_answer['requirement_outcomes']
                if o['requirement_id']==old_req['id'])['status']!='answered'
    assert "current_sales" in visible_text(body)


def test_tool_schema_executes_nunique_without_collapsing_other_counts(engine):
    from tests.support.publication_runtime import native_method_result
    loop,_=engine
    source_name = "r3_nunique_source"
    target_name = "r3_nunique_groups"
    persist_original_data(loop,source_name, pd.DataFrame({
        "channel": ["A", "A", "A", "B"],
        "order_id": ["X", "X", "Y", None],
        "amount": [10.0, None, 10.0, None],
    }))
    result = native_method_result(loop,"transform_data", {
            "name": source_name, "operation": "group_aggregate", "group_by": ["channel"],
            "aggregations": [
                {"column": "amount", "functions": ["sum", "count", "size"]},
                {"column": "order_id", "functions": ["nunique"]},
            ],
            "save_as": target_name,
    })
    assert json.loads(result.to_cli())["rows"] == 2
    from tests.support.publication_inputs import read_original_frame
    frame = read_original_frame(loop,target_name).set_index("channel")
    assert frame.loc["A", ["amount_sum", "amount_count", "amount_size", "order_id_nunique"]].tolist() == [20, 2, 3, 2]
    assert pd.isna(frame.loc["B", "amount_sum"])
    assert frame.loc["B", ["amount_count", "amount_size", "order_id_nunique"]].tolist() == [0, 1, 0]

from tests.test_trusted_publication_semantics import engine


from tests.test_trusted_publication_runtime import request, draft
from tests.test_trusted_publication_semantics import execute


def _current_grouped(engine,tmp_path):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.slice3_publication import _joint_http_answer
    content='加载附件将其命名为sales；保留分组各计数、原始行数；按channel分组计算amount的sum/count/size和order_id的nunique。'
    parameters={'group_by':['channel'],'agg':{'amount':['sum','count','size'],'order_id':['nunique']}}
    specs=[{'kind':'table','scope':{'datasets':['sales'],'parameters':{'transform_operation':'group_aggregate',
        'transform_parameters':parameters,'transform_output':output}}} for output in ('measurement_records','source_observation')]
    specs.append({'kind':'measurement','scope':{'datasets':['by_channel'],'quantity':'rows','parameters':{
        'transform_operation':'group_aggregate','transform_parameters':parameters,'transform_output':'derived_rows'}}})
    model=_NativeProductModel(content,'sales','transform_data',{'name':'sales','save_as':'by_channel',
        'operation':'group_aggregate','group_by':['channel'],'aggregations':[
            {'column':'amount','functions':['sum','count','size']},{'column':'order_id','functions':['nunique']}]},specs,
        product_filters=[{'kind':'claim','tool':'transform_data','dataset':'sales','parameters':{'transform_output':output}}
                         for output in ('measurement_records','source_observation')]+[
                         {'kind':'claim','tool':'transform_data','dataset':'by_channel','parameters':{'transform_output':'derived_rows'}}],
        )
    requests=[]
    loop,answer=_joint_http_answer(engine,tmp_path,model,['sales'],[_source()],'current_grouped',sdk_requests=requests)
    assert all(o['status']=='answered' for o in answer['requirement_outcomes'])
    assert has_record(answer['body'],{'channel':'A','amount_sum':20.0,'amount_count':2,'amount_size':3,'order_id_nunique':2})
    assert has_record(answer['body'],{'channel':'B','amount_sum':0.0,'amount_count':1,'amount_size':1,'order_id_nunique':1})
    claims=answer['source_snapshot']['claims']
    assert any(c['value'].get('rows')==4 for c in claims if isinstance(c['value'],dict))
    assert any(c['value']==2 and c['scope']['dataset']=='by_channel' for c in claims)
    _,cfg=engine;ref=committed_answer_refs(loop.session_id)[-1]
    return loop,cfg,answer,ref,(cfg.sessions_resolved/loop.session_id/ref['path']).read_bytes()


def _grouped(engine, *, dated=False):
    loop, cfg=engine
    frame=_source()
    if dated: frame["date"]=pd.date_range("2026-09-01",periods=4)
    persist_original_data(loop,"sales",frame)
    # The oracle names both subjects before execution. Source rows live in
    # source_observation; the derived row count must never satisfy sales/rows.
    transform_parameters={'group_by':['channel'],'agg':{'amount':['sum','count','size'],'order_id':['nunique']}}
    derived_scope={'datasets':['by_channel'],'quantity':'rows','parameters':{
        'transform_operation':'group_aggregate','transform_parameters':transform_parameters,'transform_output':'derived_rows'}}
    source_parameters={'transform_operation':'group_aggregate','transform_parameters':transform_parameters}
    request(loop,"保留分组各计数、原始行数和观测日期",[
        {'kind':'table','scope':{'datasets':['sales'],'parameters':dict(source_parameters,transform_output='measurement_records')}},
        {'kind':'table','scope':{'datasets':['sales'],'parameters':dict(source_parameters,transform_output='source_observation')}},
        {'kind':'measurement','scope':derived_scope}
    ]+([{'kind':'measurement','scope':{'datasets':['sales'],'quantity':'calendar_days'}}] if dated else []))
    requirement_id=loop.context.turn_requirement_ids[0]
    # Both subject and necessary delivery are canonical before any transform.
    # The output's actual identity can only be captured after it exists.
    delivery=next(d for r in loop.context.analysis_state.answer_requirements if r['id']==requirement_id
        for d in declared_unit_deliveries(loop,r['id']) if d['kind']=='measurement' and d['scope']==derived_scope)
    rid,result=execute(loop,"transform_data",{
        "name":"sales","save_as":"by_channel","operation":"group_aggregate","group_by":["channel"],
        "aggregations":[{"column":"amount","functions":["sum","count","size"]},{"column":"order_id","functions":["nunique"]}],
    })
    # Revalidate the same original declarations and capture the newly created
    # subject through the original fixture owner. No scope is appended here.
    from tests.support.plan_inputs import declare_goal_deliveries
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.session.history import load_canonical_history
    declare_goal_deliveries(loop,[])
    retained=next(d for r in loop.context.analysis_state.answer_requirements if r['id']==requirement_id
        for d in declared_unit_deliveries(loop,r['id']) if d['id']==delivery['id'])
    assert retained==delivery and retained['scope']==derived_scope
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    row=next(c for c in claims if c['basis_refs'][0]['result_path']==['rows'])
    assert row['scope']['dataset']=='by_channel' and row['target']['subject_data_identities']=={
        'by_channel':loop.context.workspace._publication_data_identity('by_channel')}
    return loop,cfg,rid,result


def _open_raw(snapshot,req,text):
    from data_agent.agent.publication.contracts import encode
    return encode({"schema":CURRENT_ANSWER_SCHEMA,"sections":[{"requirement_ids":[req["id"]],"parts":[{"kind":"claim","ref":cid} for cid in req["claim_ids"]]+[{"kind":"text","purpose":req["open_purposes"][0],"text":text,"claim_refs":req["claim_ids"]}]}]})


def _open(loop,snapshot,req,text):
    from tests.test_publication_audit_view import AuditClient
    loop.client=AuditClient(["accept"])
    return component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(_open_raw(snapshot,req,text)).get('sections', []))


def _formula(engine,*,choice="both",columns=None,missing=False):
    from data_agent.agent.confirmation.runtime import build_action_registry
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.session.history import load_canonical_history
    loop,cfg=engine
    frame=pd.DataFrame({"channel":["all"]*4,"order_amount":[20,25,35,40],"increment":[20,30,25,35],"coupon":[3,4,2,5],"channel_cost":[2,3,4,1]})
    if missing: frame["channel_cost"]=float("nan")
    persist_original_data(loop,"promo",frame)
    spec={'kind':'measurement','scope':{'datasets':['promo'],'metrics':['账面净收益'],'quantity':'value'}}
    root=request(loop,"计算账面净收益")
    declare_review_original(loop,original=root['original_text'],proposals=[spec])
    from tests.support.plan_inputs import declare_goal_deliveries
    declare_goal_deliveries(loop,[(root['id'],spec['kind'],spec['scope'])])
    execute(loop,'start_analysis',{'datasets':['promo']})
    history=load_canonical_history(loop.session_id)
    candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id="aggregate_turn",workspace=loop.context.workspace,canonical_history=history,source_message_ref=root['source_message_ref'],exact_span="账面净收益",dataset="promo",column="increment",cost_scopes=[["coupon"],["coupon","channel_cost"]])
    assert candidate is not None
    service=ConfirmationService(cfg.sessions_resolved,action_registry=build_action_registry());service.request(candidate)
    record=service.checkpoint(loop.session_id)
    if choice is not None:
        response=candidate.options[0 if choice=="coupon" else 1].value if choice in {"both","coupon"} else choice
        service.respond(loop.session_id,candidate.confirmation_id,response,record.version,"aggregate_choice")
    if columns is not None:
        request(loop,"报告已观测的订单金额原列合计",{'kind':'table','scope':{'datasets':['promo']}})
    from tests.support.publication_runtime import native_tool_receipt
    rid,result=native_tool_receipt(loop,'registry',"transform_data",{"name":"promo","save_as":"promo_group","operation":"group_aggregate","group_by":["channel"],"aggregations":[{"column":col,"functions":["sum"]} for col in (columns if columns is not None else ["order_amount","increment","coupon","channel_cost"])]})
    assert rid or choice is None and result.get('status')=='suspended',result
    return loop,cfg,candidate,service,rid,result


def _change_record(loop,cfg,service,candidate,**updates):
    from dataclasses import replace
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.agent.confirmation.models import ConfirmationEvent
    record=service.get(loop.session_id,candidate.confirmation_id)
    changed=replace(record,version=record.version+1,**updates)
    ConfirmationStore(cfg.sessions_resolved,loop.session_id).append(ConfirmationEvent(event_id="changed_aggregate_scope",confirmation_id=record.confirmation_id,session_id=loop.session_id,event_type="changed",version=changed.version,occurred_at=record.updated_at,record=changed))
