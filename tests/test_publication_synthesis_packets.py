from tests.support.publication_inputs import persist_original_data
"""Publication packet facts, omissions, original receipts, and rendered receipt summaries."""
from tests.support.publication_runtime import declare_review_original
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from data_agent.agent.publication import runtime as _publication_owner

import json
from datetime import date, timedelta

import pytest

from data_agent.agent.analysis_state import AnalysisSessionState

from tests.support.plan_inputs import comparison_goal_deliveries
from tests.support.rendered_text import has_number, has_pair, has_record, table_rows, visible_text
from tests.support.synthesis_publication import _host_answer, _python_result, _v2_compare_args
from tests.test_trusted_publication_runtime import draft as _v2_draft, request as _v2_request
from tests.test_trusted_publication_semantics import engine, execute as _v2_execute


def test_packet_carries_curve_values_that_the_final_model_must_not_reconstruct_from_history(engine):
    import numpy as np
    import pandas as pd
    from scipy.optimize import brentq
    loop,cfg=engine
    x=np.arange(1,63,dtype=float); design=np.column_stack([np.ones(62),x])
    wave=np.sin(x); noise=wave-design@np.linalg.lstsq(design,wave,rcond=None)[0]
    fitted=.18800129*np.exp(-.01*x)
    def score(scale):
        observed=fitted*np.exp(scale*noise)
        return 1-np.sum((observed-fitted)**2)/np.sum((observed-observed.mean())**2)
    scale=brentq(lambda scale:score(scale)-.98240474,0,.1)
    persist_original_data(loop,"curve",pd.DataFrame({"x":x,"y":fitted*np.exp(scale*noise)}))
    _v2_request(loop,"拟合留存曲线并说明边界",[{'kind':k,'scope':{'datasets':['curve'],**({'quantity':'count'} if k=='measurement' else {})}} for k in ['series','fit','measurement']])
    rid,result=_v2_execute(loop,"curve_fitting",{"name":"curve","x_col":"x","y_col":"y"})
    fit=next(f for f in result["fits"] if f["family"]=="exponential")
    assert fit["parameters"]["a"]==.18800129 and fit["r_squared"]==.98240474 and result["effective_n"]==62
    snapshot=component_snapshot(loop)
    exact=next(c for c in snapshot.as_dict()["claims"] if c["basis_refs"][0]["result_path"]==["fits"])
    assert exact["value"]==result["fits"] and exact["basis_refs"][0]["receipt_id"]==rid
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(_v2_draft(snapshot)).get('sections', []));assert error is None
    assert "0.18800129" in body and "0.98240474" in body and has_number(body,'纳入坐标点数',62)


def test_packet_renders_period_comparison_anchors_from_receipts_not_model_text(engine):
    loop,cfg,rid,result=_v2_full_period(engine)
    assert result["combined"]=={"row_count":71,"day_count":30}
    snapshot=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(_v2_draft(snapshot)).get('sections', []));assert error is None
    assert has_number(body, 'revenue：前期', 1818) and has_number(body, 'revenue：后期', 684) and has_number(body, 'revenue：差值', -1134)
    assert (has_pair(body, '合并范围记录数', '71 条') or '合并范围记录数：71 条' in visible_text(body)) and (has_pair(body, '合并范围日历日数', '30 天') or '合并范围日历日数：30 天' in visible_text(body))
    claims=[c for c in snapshot.as_dict()["claims"] if c["basis_refs"][0]["result_path"][0]=="combined"]
    assert [c["value"] for c in claims]==[71,30] and all(c["basis_refs"][0]["receipt_id"]==rid for c in claims)


def test_metric_period_totals_outscore_calendar_detail_in_the_fact_budget(engine):
    loop,cfg,rid,result=_v2_full_period(engine)
    snapshot=component_snapshot(loop);claims=snapshot.as_dict()["claims"]
    values=[c["value"] for c in claims if c["basis_refs"][0]["result_path"][:2]==["metrics","revenue"]]
    assert values==[1818,684,-1134,-62.38]
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(_v2_draft(snapshot)).get('sections', []));assert error is None
    assert all(str(v) in body for v in [1818,684,-1134])
    assert all(c["basis_refs"][0]["result_path"][0]!="replay" for c in claims)


@pytest.mark.parametrize("overlap",[False,True])
@pytest.mark.parametrize("fault",[None,"wrong_calendar_union","impossible_row_count"])
def test_combined_period_scope_is_retained_in_the_bounded_fact_budget(engine,monkeypatch,overlap,fault):
    if fault:
        from data_agent.tools import eda
        actual=eda._period_comparison_result
        def bad_producer(*args,**kwargs):
            result=actual(*args,**kwargs)
            result['combined']['day_count' if fault=='wrong_calendar_union' else 'row_count']=(
                36 if fault=='wrong_calendar_union' else result['period_a']['rows']+result['period_b']['rows']+1)
            return result
        monkeypatch.setattr(eda,'_period_comparison_result',bad_producer)
    loop,cfg,rid,result=_v2_full_period(engine,overlap=overlap,allow_error=bool(fault))
    if fault:
        assert not rid and result['code']=='receipt_persistence'
        assert not loop.context.analysis_state.accepted_answers
        originals=[]
        for path in (cfg.sessions_resolved/loop.session_id/'tool_outputs').glob('result-*_detail.json'):
            payload=json.loads(path.read_bytes())
            if 'combined' in payload:originals.append((path,payload))
        path,payload=originals[0];assert len(originals)==1
        assert payload['combined']['day_count' if fault=='wrong_calendar_union' else 'row_count']==(
            36 if fault=='wrong_calendar_union' else payload['period_a']['rows']+payload['period_b']['rows']+1)
        receipt,=loop.context.analysis_state.tool_receipts
        assert receipt['tool_name']=='compare_periods' and receipt['detail_ref']['path']=='tool_outputs/'+path.name
        assert not receipt.get('product_ref')
        from data_agent.agent.publication.native import resolve_native_products
        with pytest.raises(ValueError) as refused:resolve_native_products(session_id=loop.session_id,receipt_id=receipt['id'])
        assert refused.value.code=='result_contract_mismatch'
        import hashlib
        (cfg.sessions_resolved.parent/'comparison-extent-refusal.original.json').write_text(json.dumps({
            'fault':fault,'overlap':overlap,'notice':result,'original_path':str(path),
            'original_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'result':payload},
            ensure_ascii=False,indent=2),encoding='utf-8')
        return
    snapshot=component_snapshot(loop)
    combined={c["basis_refs"][0]["result_path"][-1]:c["value"] for c in snapshot.as_dict()["claims"] if c["basis_refs"][0]["result_path"][0]=="combined"}
    assert combined=={"row_count":71,"day_count":30}
    if overlap:
        assert result["period_a"]["rows"]+result["period_b"]["rows"]>71
        assert result["period_a"]["day_count"]+result["period_b"]["day_count"]==36
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(_v2_draft(snapshot)).get('sections', []));assert error is None
    assert (has_pair(body, '合并范围记录数', '71 条') or '合并范围记录数：71 条' in visible_text(body)) and (has_pair(body, '合并范围日历日数', '30 天') or '合并范围日历日数：30 天' in visible_text(body))


def test_structured_result_preview_does_not_duplicate_raw_json_into_publication(engine):
    loop,cfg,rid,result=_v2_full_period(engine)
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    assert 'result_preview' not in receipt
    snapshot=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snapshot,sections=json.loads(_v2_draft(snapshot))['sections']);assert error is None
    assert not has_record(body,{'rows':46}) and '2026-04-07' not in ' '.join(cell for table in table_rows(body) for row in table for cell in row)
    assert has_number(body,'revenue：前期',1818) and has_number(body,'revenue：后期',684)
    # A late invented preview cannot modify the sealed receipt into authority.
    # Keep the independent original guard instead of making its metadata mutable.
    receipt['result_preview']='{"period_a":{"rows":46,"dates":["2026-04-07"]}}'
    assert component_snapshot(loop).as_dict()['claims']==[]



def test_loop_persists_packet_without_exposing_receipts_after_finalization(engine, monkeypatch):
    from tests.test_trusted_publication_runtime import AppClient
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    loop, _ = engine
    content = '计算当前记录数'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    loop.client = AppClient(loop, 'describe_dataset', {'name': 'orders'}, authorization_permissions='all')
    declare_review_original(loop, original=content)
    body = loop.run_turn_structured(content).content
    message = load_session(loop.session_id)['messages'][-1]
    answer = read_answer(loop.session_id, message['answer_ref'])
    assert body == answer['body'] == message['content'] and '12' in body
    assert '本轮计算收据' not in body and 'snapshot_digest' not in body
    assert len(loop.context.analysis_state.accepted_answers) == 1


def test_packet_digest_changes_when_validation_or_result_content_changes(engine):
    loop,_=_python_result(engine,{'metric':'收入','value':10},content='分析收入')
    first=component_snapshot(loop)
    loop.context.analysis_state.verification_reports=[{'overall_status':'fail'}]
    assert component_snapshot(loop).digest==first.digest  # old parallel prose verdict is no longer authority
    receipt=loop.context.analysis_state.tool_receipts[-1]
    receipt['detail_ref']['sha256']='sha256:changed'
    changed=component_snapshot(loop)
    assert changed.digest!=first.digest and not changed.as_dict()['claims']
    body,error=component_candidate(loop,snapshot=changed,sections=json.loads(_v2_draft(changed))['sections']);assert error is None
    assert loop._accepted_answer['requirement_outcomes'][0]['status']=='evidence_insufficient'


def test_python_business_output_outranks_replay_metadata_and_keeps_tail_lines(engine):
    import pandas as pd
    loop,cfg=engine
    persist_original_data(loop,"weighted",pd.DataFrame({"rate":[.17080,.16803]}))
    _v2_request(loop,"比较原普通与加权D1均值",[{'kind':'measurement','scope':{'datasets':['weighted'],'quantity':'value','parameters':{'python_output':key}}} for key in ['ordinary','weighted','weighted_delta']])
    from data_agent.agent.publication.contracts import encode
    expected={'ordinary':.17080,'weighted':.16803,'weighted_delta':.17080-.16803}
    loop.auxiliary_llm_client.review_execution_data.update(encode(value) for value in
        [expected,*[{key:value} for key,value in expected.items()]])
    rid,result=_v2_execute(loop,"run_python",{"code":"df=get_dataset('weighted'); result={'ordinary':float(df['rate'].iloc[0]),'weighted':float(df['rate'].iloc[1]),'weighted_delta':float(df['rate'].iloc[0]-df['rate'].iloc[1])}; print('概览完成\\nD1普通均值=17.080%\\nD1加权均值=16.803%\\nweighted_delta=0.00277')","purpose":"actual weighted means",'inputs':['weighted'],'outputs':[{'key':key,'kind':'measurement'} for key in ['ordinary','weighted','weighted_delta']]})
    snapshot=component_snapshot(loop);claims=snapshot.as_dict()['claims']
    values={c['basis_refs'][0]['result_path'][-1]:c['value'] for c in claims if c['basis_refs'][0]['receipt_id']==rid}
    assert values==result['result_data'] and values['weighted_delta']==pytest.approx(.00277)
    assert all(c['target']['completion_gap']['status']=='evidence_insufficient' for c in claims)
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(_v2_draft(snapshot)).get('sections', []));assert error is None
    assert "weighted_delta" in visible_text(body) and "replay" not in visible_text(body) and "code_sha256" not in visible_text(body) and "risk_level" not in visible_text(body)


def test_all_group_request_uses_natural_order_and_retains_twelve_complete_groups(engine):
    import pandas as pd
    loop,cfg=engine
    persist_original_data(loop,"groups",pd.DataFrame({"name":[f"segment_{i}" for i in range(12)],"revenue":[i*100 for i in range(12)],"count":[i*10 for i in range(12)]}))
    _v2_request(loop,"逐一列出全部分组",{'kind': 'table', 'scope': {'datasets': ['groups']}})
    from data_agent.agent.publication.contracts import encode
    expected=[{'name':f'segment_{i}','revenue':i*100,'count':i*10} for i in range(12)]
    loop.auxiliary_llm_client.review_execution_data.add(encode({'groups':expected}))
    rid,result=_v2_execute(loop,"run_python",{"code":"df=get_dataset('groups'); result={'groups':df.to_dict('records')}","purpose":"all twelve original groups",'inputs':['groups'],'outputs':[{'key':'groups','kind':'table'}]})
    snapshot=component_snapshot(loop);claim=snapshot.as_dict()["claims"][0]
    assert [r["name"] for r in claim["value"]]==[f"segment_{i}" for i in range(12)]
    assert claim["value"]==result["result_data"]["groups"]
    assert [(r["revenue"],r["count"]) for r in claim["value"]]==[(i*100,i*10) for i in range(12)]
    body,error=component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(_v2_draft(snapshot)).get('sections', []));assert error is None
    assert visible_text(body).index("segment_2")<visible_text(body).index("segment_10") and "segment_11" in visible_text(body)


def test_packet_is_incomplete_without_a_successful_substantive_receipt(engine):
    loop,_=engine;_v2_request(loop,'分析数据',[{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'sum'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'difference'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'relative_change'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}}, {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'calendar_days'}}])
    host=component_snapshot(loop)
    assert host.as_dict()['claims']==[]
    body,error=component_candidate(loop,snapshot=host,sections=json.loads(_v2_draft(host))['sections']);assert error is None
    assert loop._accepted_answer['requirement_outcomes'][0]['status']=='not_computed'


def test_packet_uses_only_current_turn_receipts_and_state_roundtrip_preserves_it(engine):
    loop,_=engine
    old_args=dict(_v2_compare_args(),period_a="2026-09-01~2026-09-01",period_b="2026-09-02~2026-09-02")
    old,_=_v2_execute(loop,"compare_periods",old_args)
    loop.context.turn_receipt_ids=[]
    selector={"dataset":"orders","tool":"compare_periods","parameters":{"period_a":"2026-09-01~2026-09-06","period_b":"2026-09-07~2026-09-12"}}
    _v2_request(loop,"比较当前两期",[{"kind":"measurement","scope":{"datasets":["orders"],"quantity":q,"parameters":selector["parameters"]}} for q in ["sum","difference","relative_change","rows","calendar_days"]])
    current,_=_v2_execute(loop,"compare_periods",_v2_compare_args())
    host=component_snapshot(loop)
    assert {p["receipt_id"] for c in host.as_dict()["claims"] for p in c["basis_refs"]}=={current}
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    restored=AnalysisSessionState.from_dict(loop.context.analysis_state.to_dict(),loop.session_id)
    assert restored.accepted_answers==loop.context.analysis_state.accepted_answers


# ── P4 (D03): evidence coverage and recoverable packet selection (E01–E05, E09–E10) ──

class TestESeriesPacket:


    def test_e01_all_primary_subquestion_sources_kept(self,engine):
        from tests.test_trusted_publication_pipeline import accept_all
        loop,receipts=_six_computed(engine)
        host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);answer=_host_answer(host,auditor=accept_all)
        assert {p['receipt_id'] for c in host.as_dict()['claims'] for p in c['basis_refs']}==set(receipts)
        assert len({c['scope']['dataset'] for c in host.as_dict()['claims']})==6
        assert {r['tool_name'] for r in loop.context.analysis_state.tool_receipts if r['id'] in receipts}=={'analyze_time_series','compare_periods','distribution_analysis','funnel_analysis','curve_fitting','correlation_analysis'}
        assert len(answer['requirement_outcomes'])==6 and all(o['status']=='answered' for o in answer['requirement_outcomes'])
        assert all(name in visible_text(answer['body']) for name in ['revenue_a','a_vs_b','long_tail','checkout','power','weak'])

    def test_e02_current_evidence_not_sliced_before_filter(self,engine):
        loop,receipts,values=_six_actual(engine)
        state=loop.context.analysis_state
        state.evidence_records=[{'id':'ev_current','claim':'A 渠道趋势上升','tool_receipt_ids':[receipts[0]],'limitations':[]}]+[{'id':f'ev_other_{i}','claim':'其它来源','tool_receipt_ids':[f'tr_q{i+8}'],'limitations':[]} for i in range(1,5)]
        host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);answer=_host_answer(host)
        assert answer['source_snapshot']['claims']==host.as_dict()['claims']
        assert host.as_dict()['claims'][0]['basis_refs'][0]['receipt_id']==receipts[0]
        assert state.evidence_records[0]['id']=='ev_current'  # EvidenceStore retained; metadata grants no new fact
        assert len(host.as_dict()['claims'])==6

    def test_e03_fourth_group_value_enters_facts_with_its_name(self,engine):
        data={'metric':'amount','groups':[{'channel':'A','amount':1},{'channel':'B','amount':2},{'channel':'C','amount':3},{'channel':'D','amount':999}]}
        loop,_=_python_result(engine,data,content='各渠道金额最高的是谁')
        host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
        body,error=component_candidate(loop,snapshot=host,sections=json.loads(_v2_draft(host))['sections']);assert error is None
        answer=loop._accepted_answer
        assert host.as_dict()['claims'][0]['value']==data
        assert host.as_dict()['claims'][0]['value']['groups'][3]=={'channel':'D','amount':999}
        original,_=json.JSONDecoder().raw_decode(visible_text(answer['body']).split('Python程序输出：',1)[1])
        assert original=={'published':data} and original['published']['groups'][3]=={'channel':'D','amount':999}

    def test_e04_comparison_fields_kept_as_a_group(self,engine):
        loop,_,rid,result=_v2_full_period(engine)
        host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);answer=_host_answer(host)
        facts=host.as_dict()['claims']
        for value,period in [(1818,'period_a'),(684,'period_b')]:
            assert any(c['value']==value and c['basis_refs'][0]['result_path']==['metrics','revenue','exact_aggregates',period] for c in facts)
            assert any(c['value']==15 and c['basis_refs'][0]['result_path']==[period,'day_count'] for c in facts)
        assert answer['source_snapshot']['claims']==facts  # context budget never splits or deletes host facts

    def test_e05_budget_omissions_are_recorded_with_references(self,engine):
        loop,receipts,values=_six_actual(engine)
        _v2_request(loop,'保留 source_1 的十个背景程序原输出，用于原包容量见证。',{'kind':'measurement','scope':{'datasets':['source_1'],'quantity':'value','parameters':{'python_output':'value'}}})
        for i in range(10):
            rid,result=_v2_execute(loop,'run_python',{'code':"df=get_dataset('source_1'); result={'value':"+str(i)+"}",'purpose':f'background calc {i}','inputs':['source_1'],'outputs':[{'key':'value','kind':'measurement'}]})
            receipts.append(rid)
        from tests.support.publication_runtime import kernel_request_frame
        kernel_request_frame(loop,[])
        host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);answer=_host_answer(host)
        assert {p['receipt_id'] for c in host.as_dict()['claims'] for p in c['basis_refs']}==set(receipts)
        assert len(host.as_dict()['claims'])==16 and answer['source_snapshot']['claims']==host.as_dict()['claims']
        from data_agent.llm.request_policy import resolve_request_budget
        from data_agent.config import get_config
        policy=resolve_request_budget(get_config().model_id,get_config(),get_config().max_tokens)
        assert policy.estimate([{'role':'system','content':_publication_owner.publication_prompt(loop)}])['tokens']<=policy.input_allowance

    def test_e09_packet_identity_changes_when_evidence_content_changes(self,engine):
        loop,receipts,values=_six_actual(engine)
        state=loop.context.analysis_state
        state.evidence_records=[{'id':'ev_1','claim':'A 渠道趋势上升 12%','tool_receipt_ids':[receipts[0]],'limitations':[]}]
        first=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
        state.evidence_records[0]['claim']='A 渠道趋势上升 15%'
        second=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
        assert first.digest==second.digest and '15%' not in _host_answer(second)['body']
        # Retired model prose annotations cannot mutate closed raw measurements.
        receipt=next(r for r in state.tool_receipts if r['id']==receipts[0]);receipt['detail_ref']['sha256']='sha256:changed'
        changed=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements])
        assert changed.digest!=first.digest and len(changed.as_dict()['claims'])==5

    def test_e10_search_terms_do_not_become_answer_gaps(self,engine):
        from tests.test_trusted_publication_pipeline import accept_all
        loop,_=_trend_actual(engine,name='original',content='分析A渠道趋势')
        host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]);answer=_host_answer(host,auditor=accept_all)
        assert len(answer['requirement_outcomes'])==1 and answer['requirement_outcomes'][0]['status']=='answered'
        assert '搜索' not in answer['body'] and '异常检测' not in answer['body']
        _v2_request(loop,'漏斗',{'kind': 'table', 'scope': {'datasets': ['original']}})
        _v2_request(loop,'留存曲线',{'kind': 'series', 'scope': {'datasets': ['original']}})
        projection={}
        host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements],observed_projection=projection)
        answer=_host_answer(host,auditor=accept_all,delivery_projection=projection)
        assert [o['status'] for o in answer['requirement_outcomes']]==['answered','not_computed','not_computed']


# ── P7-L3/B03: publication receipt renderer (sources/omissions/pending) ──

def test_b03_render_publication_receipt_markdown_covers_sources_omissions_pending(engine):
    loop,receipts,values=_six_actual(engine)
    _v2_request(loop,'收入变化由订单量驱动；补齐区分性证据：orders',{'kind': 'table', 'scope': {'datasets': ['source_1'], 'metrics': ['orders']}})
    projection={}
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements],observed_projection=projection)
    body,error=component_candidate(loop,snapshot=host,delivery_projection=projection,sections=json.loads(_v2_draft(host))['sections']);assert error is None
    answer=loop._accepted_answer
    pending=host.as_dict()['requirements'][-1]
    assert sum(row['kind']=='gap' and row['ref']==pending['id'] for row in answer['render_trace'])==1
    assert [c['value'] for c in host.as_dict()['claims']]==values
    assert pending['text']=='收入变化由订单量驱动；补齐区分性证据：orders' and 'orders' in visible_text(answer['body']) and answer['requirement_outcomes'][-1]['status']=='not_computed'
    assert 'artifact_path' not in answer['body'] and 'publication_rejected' not in answer['body'] and 'tool_receipt_ids' not in answer['body']
    assert {p['receipt_id'] for c in answer['source_snapshot']['claims'] for p in c['basis_refs']}==set(receipts)


def test_b03_render_includes_omitted_refs_and_requirement_delivery_state(engine):
    loop,receipts,values=_six_actual(engine)
    _v2_request(loop,'异常检测',{'kind': 'measurement', 'scope': {'datasets': ['source_1'], 'quantity': 'value'}})
    projection={}
    host=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements],observed_projection=projection)
    body,error=component_candidate(loop,snapshot=host,delivery_projection=projection,sections=json.loads(_v2_draft(host))['sections']);assert error is None
    answer=loop._accepted_answer
    pending=host.as_dict()['requirements'][-1]
    assert sum(row['kind']=='gap' and row['ref']==pending['id'] for row in answer['render_trace'])==1
    assert pending['text']=='异常检测' and '未计算' in answer['body'] and answer['requirement_outcomes'][-1]['status']=='not_computed'
    duty,=[origin for origin in pending['obligation_origins'] if 'proposed_delivery' in origin]
    assert projection[duty['proposed_delivery']['id']]['gap']['status']=='not_computed'
    assert len(answer['source_snapshot']['claims'])==6
    raw=json.loads(_v2_draft(host));raw['sections'][0]['parts'].append({'kind':'claim','ref':'tr_extra_99'})
    changed=_host_answer(host,raw)
    assert any(i['code']=='unknown_claim_ref' for i in changed['issues']) and 'tr_extra_99' not in changed['body']


def test_b03_publication_packet_registers_receipt_artifact(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.test_trusted_publication_runtime import request,draft
    from tests.test_trusted_publication_semantics import execute
    from data_agent.session.history import list_artifacts,load_session
    from pathlib import Path
    loop,cfg=engine
    request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    execute(loop,"describe_dataset",{"name":"orders"})
    body,error=component_candidate(loop,snapshot=component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]),sections=_component_json.loads(draft(component_snapshot(loop,requirement_ids=[r['id'] for r in loop.context.analysis_state.answer_requirements]))).get('sections', []));assert error is None
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    artifacts=[a for a in list_artifacts(loop.session_id) if a["type"]=="accepted_answer"]
    assert len(artifacts)==1
    message=load_session(loop.session_id)["messages"][-1]
    reference=message["answer_ref"]
    assert artifacts[0]["path"]=="sessions/"+loop.session_id+"/"+reference["path"] and artifacts[0]["sha256"]==reference["sha256"]
    assert read_answer(loop.session_id,reference)["body"]==body
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    assert len([a for a in list_artifacts(loop.session_id) if a["type"]=="accepted_answer"])==1


def _v2_full_period(engine,*,overlap=False,allow_error=False):
    import pandas as pd
    loop,cfg=engine
    rows=[{"day":date(2026,4,7)+timedelta(days=i%15),"revenue":38 if i<46 else 70} for i in range(47)]
    rows += [{"day":date(2026,4,22)+timedelta(days=i%15),"revenue":28 if i<23 else 40} for i in range(24)]
    frame=pd.DataFrame(rows);frame["day"]=pd.to_datetime(frame["day"])
    persist_original_data(loop,"periods",frame)
    _v2_request(loop,"比较前后两个周期，保留合并范围",comparison_goal_deliveries('periods',['revenue'],'2026-04-07~2026-04-24' if overlap else '2026-04-07~2026-04-21','2026-04-19~2026-05-06' if overlap else '2026-04-22~2026-05-06'))
    args={"name":"periods","date_col":"day","metrics":"revenue","period_a":"2026-04-07~2026-04-21","period_b":"2026-04-22~2026-05-06"}
    if overlap: args.update(period_a="2026-04-07~2026-04-24",period_b="2026-04-19~2026-05-06")
    rid,result=_v2_execute(loop,"compare_periods",args,allow_error=allow_error)
    return loop,cfg,rid,result


def _six_actual(engine):
    import pandas as pd
    loop,cfg=engine
    values=[{'trend':'rising','metric':'revenue_a'},{'compare':'a_vs_b','delta':12},{'distribution':'long_tail','bins':9},{'funnel':'checkout','drop_off':.4},{'retention':'power','d7':.1},{'correlation':'weak','pairs':3}]
    topics=['A渠道趋势','B渠道对比','用户分布','漏斗','留存曲线','相关性'];receipts=[]
    for i,(topic,value) in enumerate(zip(topics,values),1):
        name=f'source_{i}';persist_original_data(loop,name,pd.DataFrame({k:[v] for k,v in value.items()}))
        _v2_request(loop,topic,{'kind': 'table', 'scope': {'datasets': [name]}})
        from data_agent.agent.publication.contracts import encode
        loop.auxiliary_llm_client.review_execution_data.update((encode(value),encode({'published':value})))
        rid,result=_v2_execute(loop,'run_python',{'code':f"df=get_dataset('{name}'); result={{'published':df.to_dict('records')[0]}}",'purpose':topic,'inputs':[name],'outputs':[{'key':'published','kind':'table'}]})
        assert result['result_data']['published']==value
        receipts.append(rid)
    return loop,receipts,values


def _trend_actual(engine,*,name='revenue_a',content='A渠道趋势'):
    import pandas as pd
    loop,cfg=engine;frame=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':[10]*6+[20]*6})
    persist_original_data(loop,name,frame)
    _v2_request(loop,content,{'kind':'table','scope':{'datasets':[name],'metrics':['amount'],
        'parameters':{'time_series_date_col':'day','time_series_value_col':'amount','time_series_output':'trend'}}})
    rid,result=_v2_execute(loop,'analyze_time_series',{'name':name,'date_col':'day','value_col':'amount'})
    assert result['data_points']==12 and frame.amount.sum()==180 and result['trend']['slope']>0
    return loop,cfg


def _six_computed(engine):
    """Original six business topics need real methods, not literal dictionaries.

    The old copied outputs remain in _six_actual for execution/provenance
    negatives. These positives prove the requested six computations separately.
    """
    import pandas as pd
    loop,cfg=_trend_actual(engine);receipts=[loop.context.analysis_state.tool_receipts[-1]['id']]
    period=pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),'amount':[10]*6+[12]*6})
    persist_original_data(loop,'a_vs_b',period)
    _v2_request(loop,'B渠道对比',comparison_goal_deliveries('a_vs_b',['amount'],'2026-09-01~2026-09-06','2026-09-07~2026-09-12'))
    rid,result=_v2_execute(loop,'compare_periods',dict(_v2_compare_args(),name='a_vs_b'))
    assert result['metrics']['amount']['period_a']==60 and result['metrics']['amount']['period_b']==72 and result['metrics']['amount']['diff']==12
    receipts.append(rid)
    cases=[
        ('long_tail','用户分布',pd.DataFrame({'amount':[2**i for i in range(9)]}),'distribution_analysis',{'columns':'amount'},
            {'kind':'table','scope':{'datasets':['long_tail'],'metrics':['amount']}}),
        ('checkout','漏斗',pd.DataFrame({'step':['view','buy'],'count':[100,60]}),'funnel_analysis',{'mode':'aggregate','step_col':'step','count_col':'count','steps':'view,buy'},
            {'kind':'table','scope':{'datasets':['checkout']}}),
        ('power','留存曲线',pd.DataFrame({'day':list(range(1,8)),'retention':[.1*(7/i)**.4 for i in range(1,8)]}),'curve_fitting',{'x_col':'day','y_col':'retention'},
            [{'kind':k,'scope':{'datasets':['power']}} for k in ['series','fit']]),
        ('weak','相关性',pd.DataFrame({'x':[1,2,3],'y':[1,0,1]}),'correlation_analysis',{'columns':'x,y','method':'pearson'},
            {'kind':'table','scope':{'datasets':['weak'],'metrics':['x','y'],'parameters':{'correlation_method':'pearson'}}}),
    ]
    for name,content,frame,tool,args,spec in cases:
        persist_original_data(loop,name,frame);_v2_request(loop,content,spec)
        rid,result=_v2_execute(loop,tool,dict(args,name=name));receipts.append(rid)
        if name=='long_tail':
            assert result['amount']['count']==9 and result['amount']['quantiles']['max']==256 and result['amount']['quantiles']['50%']==16
        elif name=='checkout':
            assert result['steps']==[{'step':'view','count':100},{'step':'buy','count':60,'step_conversion':.6}]
            assert result['overall_conversion']==.6 and result['biggest_drop']['drop_rate']==.4
        elif name=='power':
            assert result['effective_n']==7 and result['points'][-1]['y']==pytest.approx(.1)
            assert any(f['family']=='power' and f['r_squared']==pytest.approx(1) for f in result['fits'])
        else:
            assert result['pairwise_counts']['x']['y']==3 and result['correlation_matrix']['x']['y']==0
    return loop,receipts
