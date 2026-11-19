"""Bounded A/B/C handoff witnesses; fixed reviews do not prove natural semantics."""
from tests.support.rewrite_author import rewrite_response
from tests.support.publication_runtime import is_publication_review
from copy import deepcopy
from tests.support.review_observation import observed_turn
import json

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('selection', ['omitted', 'empty', 'explicit'])
def test_optional_slot_defaults_agree_with_actual_terminal_selection(engine, selection):
    from tests.test_s5_typed_terminal import _computed, _submission
    from data_agent.agent.publication.turns import prepare_terminal_draft
    from tests.support.publication_runtime import snapshot_for_turn
    loop, _ = engine
    frame = _computed(loop)
    slots = json.loads(frame.view_json)['product_slots']
    assert slots and all(type(p['included_by_default']) is bool for p in slots.values())
    assert not any(p['included_by_default'] for p in slots.values())
    selected = [slot for slot, p in slots.items()
                if p.get('target', {}).get('statistic') in {'rows', 'sum'}]
    payload = {'content': []}
    if selection != 'omitted':
        payload['products'] = selected if selection == 'explicit' else []
    prepared = prepare_terminal_draft(loop, _submission(frame, payload)).as_dict()
    refs = [p['ref'] for section in prepared['sections'] for p in section['parts'] if p['kind'] == 'claim']
    claims = {c['id']: c for c in snapshot_for_turn(loop).as_dict()['claims']}
    if selection == 'explicit':
        assert {claims[ref]['target']['statistic']: claims[ref]['value'] for ref in refs} == {'rows': 12, 'sum': 120}
    else:
        assert refs == []  # No automatic all-selection or prose-to-product fill.
    terminal = next(d for d in json.loads(frame.tools_json) if d['name'] == 'submit_answer')
    assert 'products' not in terminal['parameters']['required']


def test_explicit_required_products_are_truthfully_marked_as_default(engine, tmp_path):
    from tests.test_snapshot_read_proof_boundaries import _source
    from tests.support.publication_runtime import publication_prompt
    loop, _, _ = _source(engine, tmp_path)
    from data_agent.agent.publication.turns import ensure_request_root
    from data_agent.agent.execution_authorization import authorize_once
    from tests.support.execution_authorization import FixedAuthorizationClient
    ensure_request_root(loop)
    auxiliary = loop.auxiliary_llm_client
    try:
        loop.auxiliary_llm_client = FixedAuthorizationClient(permitted='none')
        authorize_once(loop)
    finally:
        loop.auxiliary_llm_client = auxiliary
    publication_prompt(loop)
    slots = loop._publication_request_view['product_slots']
    defaults = [p for p in slots.values() if p['included_by_default']]
    assert defaults
    assert {p['target']['statistic'] for p in defaults} >= {'rows', 'sum'}
    assert all(p['target'].get('dataset') == 'orders' for p in defaults)
    assert not loop.context.analysis_state.accepted_answers


ORIGINAL = '回归描述条件关系，本身不证明因果。'
REWRITE = '大白话说：回归能描述条件关系，但不能因此断定因果。'


@pytest.mark.parametrize('scope', ['turn', 'session'])
@pytest.mark.parametrize('retain', [True, False])
def test_productless_real_rewrite_binds_only_its_retained_body_and_original_owners(engine, scope, retain):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.execution_authorization import is_authorization_request
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication.accepted_answers import read_answer

    class Model(_NativeProductModel):
        def __init__(self):
            super().__init__(ORIGINAL, None, None, None, [], expected_root_kind='explanation',
                             authorization_permissions=('read_file','tool_search'))

        def chat_once(self,messages,system='',response_format=None,**kwargs):
            if system.startswith('回答通用数据分析咨询或普通寒暄。'):
                assert response_format=={'type':'json_object'}
                question=messages[-1]['content']
                if question=='没有数据任务，请解释回归与因果的区别。':
                    return Response(text=json.dumps({'answer':ORIGINAL,'needs_analysis':False},ensure_ascii=False))
                assert question in {'本轮把刚才的原答案用大白话改写，保留原结论与边界。','今后本会话都用大白话；先把刚才的原答案改写，保留原结论与边界。'}
                return Response(text=json.dumps({'answer':'','needs_analysis':True}))
            return super().chat_once(messages,system=system,response_format=response_format,**kwargs)

        def chat(self, messages, system='', tools=None, **kwargs):
            if is_authorization_request(tools):
                from tests.support.execution_authorization import authorization_response
                request=json.loads(messages[-1]['content']);self.authorization_requests.append(deepcopy(request))
                return authorization_response(request,permitted=(),history_answer_id=self.source_answer_id)
            if is_publication_review(system):
                return super().chat(messages, system=system, tools=tools, **kwargs)
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            if view.get('reusable_answers'):
                baseline, = view['reusable_answers']
                assert 'body' not in baseline
                slot, = [s for s, aid in view['answer_slots'].items() if aid == baseline['answer_id']]
                if material:=view.get('rewrite_material'):
                    assert material['body']==ORIGINAL and material['answer_id']==self.source_answer_id
                return rewrite_response(view, source_answer=slot, audience='plain', scope=scope, content=[{'purpose': 'knowledge', 'text': REWRITE}], call_id='actual_rewrite')
            return Response(tool_calls=[ToolCall('consultation', 'submit_answer', {
                'content': [{'purpose': 'knowledge', 'text': ORIGINAL}]})])

        def review_live(self, view):
            response=super().review_live(view)
            doc=json.loads(response.text)
            for slot,part in view['parts'].items():
                if part['kind']=='text':
                    assert part['text'] in {ORIGINAL,REWRITE}
                    if part['text']==REWRITE and not retain:
                        doc['decisions'][slot]={'disposition':'gap','reason':'固定拒绝正文以验证原保留支持守卫。'}
            response.text=json.dumps(doc,ensure_ascii=False)
            return response

    loop, cfg = engine
    model = Model()
    loop.client = loop.auxiliary_llm_client = model
    first = observed_turn(loop,'没有数据任务，请解释回归与因果的区别。')
    assert first.content == ORIGINAL
    original_ref, = deepcopy(loop.context.analysis_state.accepted_answers)
    model.source_answer_id=original_ref['answer_id']
    original_answer=read_answer(loop.session_id,original_ref)
    assert not any(t['kind'] in {'claim','artifact','effect'} for t in original_answer['render_trace'])
    original_raw = (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes()
    first_audits=len(model.audit_requests)
    prompt = ('本轮把刚才的原答案用大白话改写，保留原结论与边界。' if scope == 'turn' else
              '今后本会话都用大白话；先把刚才的原答案改写，保留原结论与边界。')
    second = observed_turn(loop,prompt)
    assert first_audits==1 and len(model.audit_requests)-first_audits==1,second
    q = model.host_review_requests[-1]
    style, = [p for p in q['parts'] if p['kind'] == 'style']
    text, = [p for p in q['parts'] if p['kind'] == 'text' and p['text'] == REWRITE]
    assert style['style']['scope'] == scope
    assert text['part_id'] in style['support_refs']
    assert set(style['style']['source_requirement_ids']) <= set(text['requirement_ids'])
    assert style['requirement_ids'][0] in text['requirement_ids']
    answer = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    assert not answer['source_snapshot']['claims'] and not answer['source_snapshot']['artifacts']
    if retain:
        assert second.content == answer['body'] == REWRITE
        assert answer['audit_status'] == 'reviewed'
        assert all(o['status'] == 'answered' for o in answer['requirement_outcomes'])
        assert not answer['issues']
    else:
        assert REWRITE not in second.content
        assert any(i['code'] == 'audit_support' for i in answer['issues'])
        assert any(o['status'] != 'answered' for o in answer['requirement_outcomes'])
    assert (cfg.sessions_resolved / loop.session_id / original_ref['path']).read_bytes() == original_raw
    assert read_answer(loop.session_id, original_ref)['body'] == ORIGINAL
    assert not loop.context.analysis_state.tool_receipts


def _measured_candidate(loop, tmp_path):
    from tests.support.publication_runtime import kernel_request_frame, native_tool_receipt
    from tests.support.publication_runtime import snapshot_for_turn
    from data_agent.tools.data_io import reload_data
    # Use the real input producer to establish the source contract required
    # by original independent-plan admission; do not fake metadata or permissions.
    source = tmp_path / 'orders-original.csv'
    loop.context.workspace.get('orders').to_csv(source, index=False)
    loaded = json.loads(reload_data(str(source), 'orders'))
    assert loaded.get('status') == 'loaded' and 'error' not in loaded
    kernel_request_frame(loop, ['start_analysis'], '基于orders记录两个竞争解释并报告amount合计，保持描述性边界。')
    _, started = native_tool_receipt(loop, 'automatic', 'start_analysis', {'datasets': ['orders']})
    assert started['status'] == 'started'
    _, described = native_tool_receipt(loop, 'automatic', 'describe_dataset', {
        'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})
    assert 'error' not in described, described
    assert described['shape']['rows'] == 12
    assert next(c for c in described['field_statistics'] if c['name'] == 'amount')['stats']['sum'] == 180
    _, proposed = native_tool_receipt(loop, 'automatic', 'propose_hypotheses', {'data': 'orders', 'candidates': [
        {'statement': 'orders的amount合计为180。', 'claim_type': 'descriptive', 'target_metrics': ['amount']},
        {'statement': 'orders的amount合计为0。', 'claim_type': 'descriptive', 'target_metrics': ['amount']}]})
    assert proposed['status'] == 'registered'
    snapshot = snapshot_for_turn(loop).as_dict()
    assert len(snapshot['hypotheses']) == 2
    part = snapshot['hypotheses'][0]
    assert part['execution_context'] and part['claim_refs']
    assert part['evidence_snapshot'][-1]['execution_scope']['state'] == 'current'
    claims = [c for c in snapshot['claims'] if c['id'] in part['claim_refs']]
    return snapshot, part, claims


def test_real_bound_upload_continue_keeps_history_but_no_current_execution_relation(engine, tmp_path):
    from tests.test_upload_object_binding import _single_business_upload
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publication_prompt
    from tests.support.audit_return import review_parts
    from tests.support.audit_return import bind, document
    from data_agent.agent.publication.audit import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.contracts import digest, encode
    from data_agent.agent.publication.live_review import scoped_request
    loop, _ = engine
    old, part, _ = _measured_candidate(loop, tmp_path)
    state = loop.context.analysis_state
    plan = deepcopy(state.analysis_plan)
    candidate_files = deepcopy(state.hypothesis_sets)
    owner = state.active_business_requirement_id
    _single_business_upload(loop, 99, 'new-other-source.csv')
    assert state.analysis_plan is None
    assert state.regression_history[-1]['analysis_plan'] == plan
    loop._reset_turn_tracking()
    text = '继续原orders业务，保留已登记候选；先说明当前执行适用性，不把新附件当成原来源。'
    loop.messages.append({'role': 'user', 'content': text, 'request_id': 'abc_continue'})
    loop._prepare_analysis_turn(text)
    _, continued = native_tool_receipt(loop, 'automatic', 'continue_analysis', {'task_id': owner})
    assert continued['status'] == 'continued'
    assert state.analysis_plan is None and state.hypothesis_sets == candidate_files
    now = snapshot_for_turn(loop).as_dict()
    assert len(now['hypotheses']) == 2
    for candidate in now['hypotheses']:
        assert candidate['execution_context'] is None and candidate['claim_refs'] == []
        marker = candidate['evidence_snapshot'][-1]['execution_scope']
        assert marker['state'] == 'unassessed' and '当前执行计划尚未建立' in marker['reason']
    assert {c['id'] for c in old['claims']} <= {c['id'] for c in now['claims']}
    publication_prompt(loop)  # Next actual model request can be built, no Provider call.
    assert state.analysis_plan is None and not state.accepted_answers
    # Even a positive semantic proposal cannot grant a closed relation from
    # this no-plan projection; the existing evidence guard must still reject.
    candidate = dict(now['hypotheses'][0], requirement_ids=[owner])
    q = {'parts': [candidate], 'claims': now['claims'], 'requirements': now['requirements'], 'shared_user_requests': []}
    historical, historical_status = review_parts(q, lambda _: pytest.fail('Unprepared old request must not dispatch.'))
    assert historical_status == 'unavailable'
    assert historical[candidate['part_id']]['issue']['code'] == 'audit_request_version'
    q = scoped_request(dict(q, schema=AUDIT_REQUEST_SCHEMA,
        snapshot_digest=digest(encode(now)), draft_digest=digest(encode([candidate]))))
    decisions, _ = review_parts(q, lambda request: bind(request, document(request, [{
        'part_id': candidate['part_id'], 'disposition': 'accept', 'relation': 'supported',
        'evidence_refs': candidate['requirement_ids'],
        'limitations': [], 'reason': '故意越权关系提议，必须拒绝。'}])))
    assert decisions[candidate['part_id']]['disposition'] != 'accept'
    assert decisions[candidate['part_id']]['issue']['code'] == 'audit_hypothesis_evidence'


@pytest.mark.parametrize('fault', ['empty_plan', 'damaged_plan', 'foreign_business', 'new_source_version'])
def test_no_plan_projection_does_not_hide_bad_plan_business_or_source(engine, tmp_path, fault):
    import pandas as pd
    from data_agent.agent.publication.native import _hypothesis_execution_context
    from data_agent.agent.publication.contracts import ContractError
    loop, _ = engine
    _, part, claims = _measured_candidate(loop, tmp_path)
    candidate = dict(part, plan_id=part['candidate_plan_id'])
    state = loop.context.analysis_state
    if fault == 'empty_plan':
        state.analysis_plan = {}
    elif fault == 'damaged_plan':
        state.analysis_plan['plan_sha256'] = 'sha256:' + '0' * 64
    elif fault == 'foreign_business':
        candidate['business_requirement_id'] = 'unowned_business'
    else:
        loop.prepare_for_bound_upload()
        loop.context.workspace.add('orders', pd.DataFrame({'amount': [999]}))
    with pytest.raises(ContractError) as refused:
        _hypothesis_execution_context(loop.context, candidate, claims)
    assert refused.value.code == 'hypothesis_execution_context'
    assert not state.accepted_answers
