from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
"""Terminal and streaming publication, presentation follow-ups, and validator failures."""
from tests.support.publication_runtime import declare_review_original
from data_agent.agent.confirmation import runtime as confirmation_runtime
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot
from data_agent.agent.publication import runtime as _publication_owner
from tests.support.rewrite_author import rewrite_response

import json

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.plan_inputs import comparison_goal_deliveries
from tests.support.publication_runtime import decode_review_request, is_publication_review
from tests.support.rendered_text import has_number, has_numeric_literal
from tests.support.synthesis_publication import _host_answer, _v2_compare_args
from tests.test_trusted_publication_runtime import draft as _v2_draft, request as _v2_request
from tests.test_trusted_publication_semantics import engine, execute as _v2_execute


def test_terminal_publication_prepares_the_packet_and_rejects_unbound_comparison(engine):
    loop,_=_v2_comparison(engine)
    proposal=json.loads(_v2_draft(component_snapshot(loop)))
    proposal["sections"][0]["parts"].append({"kind":"claim","ref":"foreign_comparison"})
    body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(json.dumps(proposal)).get('sections', []))
    assert error is None and has_number(body, 'amount：前期', 60) and has_number(body, 'amount：后期', 120) and has_number(body, 'amount：差值', 60)
    assert any(i["code"]=="unknown_claim_ref" for i in loop._accepted_answer["issues"])
    assert not loop.context.analysis_state.accepted_answers


def test_confirmed_result_cannot_finish_without_a_current_computation_receipt(engine):
    _v2_confirmed_without_result(engine,"促销净收益")


def test_confirmed_analysis_goal_is_guarded_when_semantic_output_is_unavailable(engine):
    _v2_confirmed_without_result(engine,"evaluate the requested result")


def test_terminal_publication_rebuilds_a_ready_preview_after_late_evidence(engine):
    loop,_=engine
    _v2_request(loop,"计算当前记录数",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    early,_=_v2_execute(loop,"describe_dataset",{"name":"orders"})
    preview=component_snapshot(loop)
    _v2_request(loop,"比较两期金额",comparison_goal_deliveries('orders',['amount'],'2026-09-01~2026-09-06','2026-09-07~2026-09-12'))
    late,_=_v2_execute(loop,"compare_periods",_v2_compare_args())
    loop.context.analysis_state.evidence_records.append({"id":"ev_annotation","claim":"自报高置信度","confidence":"high"})
    final=component_snapshot(loop)
    assert final.digest!=preview.digest
    body,error=component_candidate(loop,snapshot=final,sections=_component_json.loads(_v2_draft(final)).get('sections', []));assert error is None
    assert "12" in body and has_number(body, 'amount：前期', 60) and has_number(body, 'amount：后期', 120)
    assert {p["receipt_id"] for c in final.as_dict()["claims"] for p in c["basis_refs"]}=={early,late}
    assert "自报高置信度" not in body


def test_explicit_subquestion_requires_visible_result_or_specific_gap(engine):
    from tests.test_trusted_publication_pipeline import accept_all
    loop,_=_income_actual(engine)
    _v2_request(loop,'复购率',{'kind': 'table', 'scope': {'datasets': ['original'], 'metrics': ['复购率']}})
    host=component_snapshot(loop);answer=_host_answer(host,auditor=accept_all)
    outcomes=answer['requirement_outcomes']
    assert [r['status'] for r in outcomes]==['answered','not_computed']
    assert '100' in answer['body'] and '复购率：未计算' in answer['body']
    assert host.as_dict()['requirements'][1]['claim_ids']==[]
    assert '复购率为20%' not in answer['body']


def test_streaming_finalization_persists_without_exposing_the_verified_appendix(engine, monkeypatch):
    from tests.test_trusted_publication_runtime import AppClient
    from data_agent.session.history import load_session
    loop, _ = engine
    content = '计算当前记录数'
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    loop.client = AppClient(loop, 'describe_dataset', {'name': 'orders'}, authorization_permissions='all')
    declare_review_original(loop, original=content)
    events = list(loop.stream_turn(content))
    body = ''.join((e['text'] for e in events if e['type'] == 'text_delta'))
    assert not [e for e in events if e['type'] == 'error']
    assert body == load_session(loop.session_id)['messages'][-1]['content'] and '12' in body
    assert '本轮计算收据' not in body and 'answer_bindings' not in body


def test_streaming_corrects_one_invalid_proposal_and_never_projects_rejected_narrative(engine,monkeypatch):
    from tests.test_trusted_publication_runtime import AppClient
    from data_agent.session.public_messages import assistant_replies
    from data_agent.llm.client import Response
    loop,_=engine;content="计算当前记录数"
    class RepairClient(AppClient):
        def chat(self,*a,**k):
            from data_agent.agent.compact import COMPACTION_INSTRUCTIONS
            # Delegate the exact purpose before business repair selection. The
            # original AppClient owns all-purpose counting, including failures.
            if (k.get('system', a[1] if len(a)>1 else '') or '') == COMPACTION_INSTRUCTIONS:
                return super().chat(*a,**k)
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(k.get('tools')):
                return super().chat(*a,**k)
            if self.called-len(self.native.authorization_requests)==1:
                self.called+=1;self.invalid_proposals=getattr(self,'invalid_proposals',0)+1
                return Response(text="这6个零值均为未观测值而非真实零，可用于LTV预测。")
            return super().chat(*a,**k)
    loop.client=RepairClient(loop,"describe_dataset",{"name":"orders"}, authorization_permissions='all')
    declare_review_original(loop,original=content)
    events=list(loop.stream_turn(content));body="".join(e["text"] for e in events if e["type"]=="text_delta")
    assert loop.client.invalid_proposals==1 and "12" in body and "这6个零值" not in body
    assert "这6个零值" not in "\n".join(r["content"] for r in assistant_replies(loop.messages,loop.session_id))
    assert not [e for e in events if e["type"]=="error"]

    assert len(loop.client.native.audit_requests)==1
    assert len([r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset'])==1


def test_presentation_followup_reuses_only_current_bound_publication_snapshot(engine,monkeypatch):
    _v2_presentation_with_unit_rejection(engine,monkeypatch,"请用大白话重述，但不要改变事实",check_stale=True)


def test_presentation_followup_outside_followup_phrases_still_validates(engine,monkeypatch):
    _v2_presentation_with_unit_rejection(engine,monkeypatch,"请把刚才的结论整理成一份正式的书面汇报")


def test_r1_publication_validator_exception_never_releases_candidate(engine):
    from data_agent.llm.client import Response
    loop,_=engine
    _v2_request(loop,"解释当前记录",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}},kind="result",purposes=["interpretation"])
    _v2_execute(loop,"describe_dataset",{"name":"orders"})
    host=component_snapshot(loop);raw=json.loads(_v2_draft(host));raw["sections"][0]["parts"].append({"kind":"text","purpose":"interpretation","text":"收入为999。","claim_refs":host.as_dict()["requirements"][0]["claim_ids"]})
    class BrokenAudit:
        def chat_once(self, messages, system='', response_format=None, **kwargs):
            assert response_format == {'type': 'json_object'}
            return self.chat(messages, system=system, **kwargs)
        def chat(self,*a,**k): raise ZeroDivisionError("unavailable audit")
    loop.client=BrokenAudit()
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(json.dumps(raw)).get('sections', []));assert error is None
    assert not has_numeric_literal(body, '999') and "12" in body and loop._accepted_answer["audit_status"]=="unavailable"


def test_r1_missing_current_packet_never_releases_candidate(engine):
    loop,_=engine
    _v2_request(loop,"计算收入",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}})
    host=component_snapshot(loop);raw=json.loads(_v2_draft(host));raw["sections"][0]["parts"]=[{"kind":"claim","ref":"fabricated_income_999"}]
    body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(json.dumps(raw)).get('sections', []));assert error is None
    assert not has_numeric_literal(body, '999') and "未计算" in body and host.as_dict()["claims"]==[]


def test_r1_exhausted_revision_retains_only_selected_current_receipt_values(engine):
    from tests.test_trusted_publication_pipeline import accept_all
    loop,_=_income_actual(engine)
    _v2_request(loop,'复购率',{'kind': 'table', 'scope': {'datasets': ['original'], 'metrics': ['复购率']}})
    host=component_snapshot(loop);raw=json.loads(_v2_draft(host))
    raw['sections'][0]['parts'].append({'kind':'claim','ref':'invented-repeat-20-percent'})
    answer=_host_answer(host,raw,auditor=accept_all)
    assert '100' in answer['body'] and '复购率为20%' not in answer['body'] and '复购率：未计算' in answer['body']
    assert [o['status'] for o in answer['requirement_outcomes']]==['answered','not_computed']
    assert any(i['code']=='unknown_claim_ref' for i in answer['issues'])


def test_invalid_internal_draft_rejects_without_rewrite_and_typed_facts_survive(engine):
    loop,_=engine
    _v2_request(loop,"计算金额合计",{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}})
    _v2_execute(loop,"describe_dataset",{"name":"orders"})
    _v2_request(loop,"计算复购率",{'kind': 'table', 'scope': {'datasets': ['orders'], 'metrics': ['repurchase']}})
    raw="收入为100。复购率为20%。"
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as refused:
        _publication_owner.publish(loop,raw)
    assert refused.value.code=='request_terminal_draft'
    body,error=component_candidate(loop,snapshot=component_snapshot(loop),sections=_component_json.loads(_v2_draft(component_snapshot(loop))).get('sections', []));assert error is None
    assert has_number(body, 'amount：sum', 180) and "复购率为20%" not in body and "计算复购率：未计算" in body


def _v2_comparison(engine):
    loop,cfg=engine
    _v2_request(loop,"比较两期金额",comparison_goal_deliveries('orders',['amount'],'2026-09-01~2026-09-06','2026-09-07~2026-09-12'))
    _v2_execute(loop,"compare_periods",_v2_compare_args())
    return loop,cfg


def _v2_confirmed_without_result(engine,content):
    from data_agent.agent.confirmation.declared_measurements import build_measurement_mapping_candidate
    from data_agent.agent.confirmation.service import ConfirmationService
    from data_agent.agent.confirmation.store import ConfirmationStore
    from data_agent.session.history import load_canonical_history
    loop,cfg=engine
    _v2_request(loop,content,{'kind': 'series', 'scope': {'datasets': ['orders']}})
    history=load_canonical_history(loop.session_id)
    candidate=build_measurement_mapping_candidate(session_id=loop.session_id,turn_id="confirmed_without_result",workspace=loop.context.workspace,canonical_history=history,source_message_ref=history.messages[-1]["request_id"],exact_span=content,dataset="orders",column="amount")
    service=confirmation_runtime.confirmation_service(loop);service.request(candidate)
    record=service.checkpoint(loop.session_id)
    service.respond(loop.session_id,record.confirmation_id,record.options[0].value,expected_version=record.version,idempotency_key="confirmed_no_result")
    host=component_snapshot(loop);body,error=component_candidate(loop,snapshot=host,sections=_component_json.loads(_v2_draft(host)).get('sections', []));assert error is None
    assert host.as_dict()["confirmation_refs"] and host.as_dict()["claims"]==[]
    assert "未计算" in body and loop._accepted_answer["requirement_outcomes"][0]["status"]=="not_computed"


def _v2_presentation_with_unit_rejection(engine, monkeypatch, text, check_stale=False):
    from tests.test_trusted_publication_runtime import AppClient
    from data_agent.llm.client import Response
    import pandas as pd
    loop, _ = engine
    from tests.test_native_business_contracts import seed as _qualify_original_inputs
    _qualify_original_inputs(loop, datasets=tuple(loop.context.workspace.list_datasets()))
    loop.client = AppClient(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}, authorization_permissions='all')
    declare_review_original(loop, original='计算当前金额')
    original_body = loop.run_turn_structured('计算当前金额').content
    original = loop.context.analysis_state.accepted_answers[-1]
    from data_agent.llm.client import ToolCall
    from tests.support.audit_return import document

    class FollowClient:

        def chat_once(self, messages, system='', response_format=None, **kwargs):
            assert response_format == {'type': 'json_object'}
            return self.chat(messages, system=system, **kwargs)

        def chat(self, messages, system='', **kwargs):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kwargs.get('tools'), **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request, authorization_response
            if is_authorization_request(kwargs.get('tools')):
                request = decode_review_request(messages)
                assert request['current_request']['text'] == text
                from copy import deepcopy
                self.authorization_requests = getattr(self, 'authorization_requests', []) + [deepcopy(request)]
                return authorization_response(request, permitted='none')
            if is_publication_review(system):
                data = decode_review_request(messages)
                bad = {p['part_id'] for p in data['parts'] if p.get('kind') == 'text' and p.get('text') == '订单合计180块钱。'}
                rows = []
                for part in data['parts']:
                    support = [r for r in part.get('support_refs', []) if r not in bad]
                    row = {'part_id': part['part_id'], 'disposition': 'reject' if part['part_id'] in bad else 'accept', 'reason': 'Original frozen unknown-unit oracle; no currency grant.', 'evidence_refs': support or part['requirement_ids'] + part.get('claim_refs', [])}
                    if part.get('request_root'):
                        row['obligation_checks'] = [{'source': {'start': 0, 'end': len(part['text'])}, 'kind': 'presentation', 'outcome': 'satisfied' if support else 'missing', 'support_refs': support, 'reason': 'Only the retained original baseline supports the requested rewrite.'}]
                        if not support:
                            row['disposition'] = 'reject'
                    rows.append(row)
                return Response(text=encode(document(data, rows)))
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            slots = view.get('answer_slots', {})
            if not slots:
                return Response(tool_calls=[ToolCall('stale_unit_baseline', 'submit_answer', {'content': [{'purpose': 'limitation', 'text': '原接受答案来源版本已变化，不能复用原事实。'}]})])
            return rewrite_response(view, source_answer=next((k for k, v in slots.items() if v == original['answer_id'])), audience='plain', scope='turn', content=[{'purpose': 'interpretation', 'text': '订单合计180块钱。'}], call_id='exact_unit_rewrite')
    loop.client = FollowClient()
    loop.auxiliary_llm_client = loop.client
    declare_review_original(loop, original=text)
    body = loop.run_turn_structured(text).content
    assert '180块钱' not in body and has_number(body, 'amount：sum', 180)
    assert loop.context.analysis_state.answer_requirements[-1]['source_answer_id'] == original['answer_id']
    if check_stale:
        loop.prepare_for_bound_upload()
        external_source_write(loop, 'orders', pd.DataFrame({'amount': [20, 20]}))
        declare_review_original(loop, original=text)
        second = loop.run_turn_structured(text).content
        assert '180块钱' not in second and (not _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()['claims'])


def _income_actual(engine):
    """The original 100 is actually summed; copied Python metadata is no proof."""
    import pandas as pd
    loop,cfg=engine;persist_original_data(loop,'original',pd.DataFrame({'收入':[100]}))
    _v2_request(loop,'收入',{'kind':'measurement','scope':{'datasets':['original'],'metrics':['收入'],'quantity':'sum'}})
    _,result=_v2_execute(loop,'describe_dataset',{'name':'original','sum_columns':['收入']})
    assert result['field_statistics'][0]['stats']['sum']==100
    return loop,cfg
