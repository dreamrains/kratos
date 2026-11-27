"""Bounded A/B/C handoff witnesses; fixed reviews do not prove natural semantics."""
from tests.support.component_drafts import model_product_slots
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
from tests.support.component_drafts import component_snapshot
from data_agent.agent.publication import runtime as _publication_owner
from tests.support.rewrite_author import rewrite_response
from tests.support.publication_runtime import is_publication_review
from copy import deepcopy
from tests.support.review_observation import observed_turn
import json

import pytest

from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize('selection', ['omitted', 'empty', 'explicit'])
def test_required_slot_defaults_preserve_original_outputs_for_every_terminal_selection(engine, selection):
    from tests.test_s5_typed_terminal import _computed, _submission
    from data_agent.agent.publication.turns import prepare_terminal_draft
    loop, _ = engine
    frame = _computed(loop, declared_deliveries=(
        ('measurement', {'datasets':['M01-sales'], 'quantity':'rows'}),
        ('measurement', {'datasets':['M01-sales'], 'metrics':['amount'], 'quantity':'sum'})))
    slots = model_product_slots(json.loads(frame.view_json))
    assert slots and all(type(p['included_by_default']) is bool for p in slots.values())
    assert {p['target'].get('statistic') for p in slots.values()
            if p['included_by_default'] and p['kind']=='claim'
            and p['target'].get('statistic') is not None} == {'rows', 'sum'}
    selected = [slot for slot, p in slots.items()
                if p.get('target', {}).get('statistic') in {'rows', 'sum'}]
    payload = {'content': []}
    if selection != 'omitted':
        payload['products'] = selected if selection == 'explicit' else []
    prepared = prepare_terminal_draft(loop, _submission(frame, payload)).as_dict()
    refs = [p['ref'] for section in prepared['sections'] for p in section['parts'] if p['kind'] == 'claim']
    claims = {c['id']: c for c in loop._publication_runtime.snapshot.as_dict()['claims']}
    assert {claims[ref]['target']['statistic']: claims[ref]['value'] for ref in refs
            if claims[ref]['target'].get('statistic') is not None} == {'rows': 12, 'sum': 120}
    terminal = next(d for d in json.loads(frame.tools_json) if d['name'] == 'submit_answer')
    assert 'products' not in terminal['parameters']['required']


def test_explicit_required_products_are_truthfully_marked_as_default(engine, tmp_path):
    from tests.test_snapshot_read_proof_boundaries import _source
    loop, _, _ = _source(engine, tmp_path, formal=False)
    from tests.support.publication_runtime import native_operation_request, native_tool_receipt
    from data_agent.llm.client import ToolCall
    proposals = [ToolCall('describe', 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})]
    root = native_operation_request(loop, '报告orders的amount合计和当前记录数，保持原始数值及未知单位边界。',
                             [p.name for p in proposals], proposed=proposals)
    from tests.support.plan_inputs import declare_goal_deliveries
    declare_goal_deliveries(loop, [(root['id'], 'measurement', {'datasets':['orders'], 'quantity':'rows'}),
        (root['id'], 'measurement', {'datasets':['orders'], 'metrics':['amount'], 'quantity':'sum'})])
    for call in proposals:
        receipt, result = native_tool_receipt(loop, 'automatic', call.name, call.arguments)
        assert receipt, result
    _publication_owner.publication_prompt(loop)
    slots = model_product_slots(loop._publication_request_view)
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

            self.review_texts.add(REWRITE)


        def chat(self, messages, system='', tools=None, **kwargs):
            if is_authorization_request(tools):
                from tests.support.execution_authorization import authorization_response
                request=json.loads(messages[-1]['content']);self.authorization_requests.append(deepcopy(request))
                return authorization_response(request,permitted=(),answer_id=self.source_answer_id)
            if is_publication_review(system):
                return super().chat(messages, system=system, tools=tools, **kwargs)
            view = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
            if view.get('reusable_answers'):
                baseline, = view['reusable_answers']
                assert 'body' not in baseline
                slot, = [s for s, aid in view['answer_slots'].items() if aid == baseline['answer_id']]
                from tests.support.rewrite_author import supplied_material
                material=supplied_material(view,messages,slot)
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
    from tests.support.publication_inputs import load_original_input, read_original_frame
    from tests.support.publication_runtime import native_operation_request
    # Preserve the real source through the current input transaction.
    source = tmp_path / 'orders-original.csv'
    read_original_frame(loop, 'orders').to_csv(source, index=False)
    load_receipt, loaded = load_original_input(loop, source, 'orders', action='reload_data')
    assert load_receipt, loaded
    assert loaded.get('status') == 'loaded' and 'error' not in loaded
    from data_agent.llm.client import ToolCall
    candidates = [
        {'statement': 'orders的amount合计为180。', 'claim_type': 'descriptive', 'target_metrics': ['amount']},
        {'statement': 'orders的amount合计为0。', 'claim_type': 'descriptive', 'target_metrics': ['amount']}]
    proposals = [ToolCall('describe', 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']}),
        ToolCall('candidates', 'propose_hypotheses', {'data': 'orders', 'candidates': candidates})]
    native_operation_request(loop, '基于orders记录两个竞争解释并报告amount合计及真实记录数，保持描述性边界。',
        [p.name for p in proposals], proposed=proposals)
    _, described = native_tool_receipt(loop, 'automatic', 'describe_dataset', {
        'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})
    assert 'error' not in described, described
    assert described['shape']['rows'] == 12
    assert next(c for c in described['field_statistics'] if c['name'] == 'amount')['stats']['sum'] == 180
    _, proposed = native_tool_receipt(loop, 'automatic', 'propose_hypotheses', {'data': 'orders', 'candidates': candidates})
    assert proposed['status'] == 'registered'
    snapshot = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    assert len(snapshot['hypotheses']) == 2
    part = snapshot['hypotheses'][0]
    assert 'execution_context' not in part and part['claim_refs']
    assert snapshot['hypothesis_execution_contexts'][part['execution_context_ref']]
    assert part['evidence_snapshot'][-1]['execution_scope']['state'] == 'current'
    claims = [c for c in snapshot['claims'] if c['id'] in part['claim_refs']]
    return snapshot, part, claims


def test_shared_hypothesis_context_keeps_each_candidates_exact_execution_bounds(engine, tmp_path):
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    from data_agent.agent.publication.contracts import ContractError

    loop, _ = engine
    host, part, _ = _measured_candidate(loop, tmp_path)
    assert len(host['hypotheses']) == 2 and len(host['hypothesis_execution_contexts']) == 1
    reference = part['execution_context_ref']
    assert {p['execution_context_ref'] for p in host['hypotheses']} == {reference}
    assert all('execution_context' not in p for p in host['hypotheses'])
    assert freeze_host_snapshot(**host).as_dict() == host

    def changed(kind):
        value = deepcopy(host)
        candidate = value['hypotheses'][0]
        context = value['hypothesis_execution_contexts'][reference]
        if kind == 'missing_ref':
            candidate['execution_context_ref'] = 'execution_context_99'
        elif kind == 'bool_ref':
            candidate['execution_context_ref'] = True
        elif kind == 'embedded':
            candidate['execution_context'] = context
        elif kind == 'business':
            context['business_requirement_id'] += '_other'
        elif kind == 'method':
            context['executions'][0]['method'] = 'invented_method'
        elif kind == 'dispatch_sha':
            context['executions'][0]['execution_binding_ref']['sha256'] = 'invalid'
        elif kind == 'source_version':
            identity = next(iter(context['executions'][0]['data_identities'].values()))
            identity['version_id'] += '_other'
        elif kind == 'result_sha':
            context['executions'][0]['result_sha256'] = 'sha256:' + '0' * 64
        elif kind == 'basis_path':
            context['claim_bases'][0]['bases'][0]['result_path'] = ['invented']
        elif kind == 'candidate_subset':
            candidate['claim_refs'] = candidate['claim_refs'][:-1]
        elif kind == 'extra_field':
            context['unverified'] = True
        else:
            value['hypothesis_execution_contexts']['execution_context_99'] = deepcopy(context)
        return value

    for kind in ('missing_ref', 'bool_ref', 'embedded', 'business', 'method', 'dispatch_sha',
                 'source_version', 'result_sha', 'basis_path', 'candidate_subset', 'extra_field', 'unused_context'):
        with pytest.raises(ContractError) as refused:
            freeze_host_snapshot(**changed(kind))
        assert refused.value.code in {'hypothesis_execution_context', 'invalid_fields'}, kind


def test_real_bound_upload_continue_keeps_history_but_no_current_execution_relation(engine, tmp_path):
    from tests.test_upload_object_binding import _single_business_upload
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.audit_return import review_parts
    from tests.support.audit_return import bind, document
    from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
    from data_agent.agent.publication.contracts import digest, encode
    from data_agent.agent.publication.live_review import scoped_request
    loop, _ = engine
    old, part, _ = _measured_candidate(loop, tmp_path)
    state = loop.context.analysis_state
    receipts=deepcopy(state.tool_receipts)
    candidate_files = deepcopy(state.hypothesis_sets)
    owner = state.active_business_requirement_id
    _single_business_upload(loop, 99, 'new-other-source.csv')
    assert 'analysis_plan' not in state.to_dict()
    assert state.tool_receipts==receipts
    loop._reset_turn_tracking()
    text = '继续原orders业务，保留已登记候选；先说明当前执行适用性，不把新附件当成原来源。'
    loop.messages.append({'role': 'user', 'content': text, 'request_id': 'abc_continue'})
    loop._prepare_analysis_turn(text)
    _, continued = native_tool_receipt(loop, 'automatic', 'continue_analysis', {'task_id': owner})
    assert continued['status'] == 'continued'
    assert 'analysis_plan' not in state.to_dict() and state.hypothesis_sets == candidate_files
    now = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop).as_dict()
    assert len(now['hypotheses']) == 2
    for candidate in now['hypotheses']:
        assert 'execution_context' not in candidate and candidate['execution_context_ref'] and candidate['claim_refs']
        marker = candidate['evidence_snapshot'][-1]['execution_scope']
        assert marker['state']=='current'
    assert {c['id'] for c in old['claims']} <= {c['id'] for c in now['claims']}
    _publication_owner.publication_prompt(loop)  # Next actual model request can be built, no Provider call.
    assert 'analysis_plan' not in state.to_dict() and not state.accepted_answers
    # A request lacking the shared execution originals cannot grant a closed
    # relation, even though the actual live snapshot above is current.
    candidate = dict(now['hypotheses'][0], requirement_ids=[owner])
    q = {'parts': [candidate], 'claims': now['claims'], 'requirements': now['requirements'], 'shared_user_requests': []}
    historical, historical_status = review_parts(q, lambda _: pytest.fail('Unprepared old request must not dispatch.'))
    assert historical_status == 'unavailable'
    assert historical[candidate['part_id']]['issue']['code'] == 'audit_request_version'
    q = scoped_request(dict(q, schema=AUDIT_REQUEST_SCHEMA,
        snapshot_digest=digest(encode(now)), draft_digest=digest(encode([candidate]))))
    from data_agent.agent.publication.live_review import review_view
    from data_agent.agent.publication.contracts import ContractError
    # The real dispatch builds this SDK view before the one review call. An
    # injected component verdict must not bypass that original-proof owner.
    with pytest.raises(ContractError) as refused:
        review_view(q)
    assert refused.value.code=='hypothesis_execution_context'
    # The two relation proposals exercise their actual local trace owner,
    # without rerunning this upload chain or bypassing the SDK preflight above.
    from data_agent.agent.publication.audit import _hypothesis_trace
    for relation in ('supported','unresolved'):
        row={'relation':relation,'limitations':[],'disposition':'accept'}
        decision={'evidence_refs':[]}
        if relation=='supported':
            with pytest.raises(ContractError) as missing:_hypothesis_trace(candidate,row,decision)
            assert missing.value.code=='audit_hypothesis_evidence'
        else:
            _hypothesis_trace(candidate,row,decision)
            assert decision['relation']=='unresolved' and decision['limitations']==[]


@pytest.mark.parametrize('fault',['missing_dispatch','damaged_dispatch','foreign_business','new_source_version'])
def test_actual_dispatch_business_and_source_proof_remain_required(engine,tmp_path,fault):
    import pandas as pd
    from data_agent.agent.publication.snapshots import _hypothesis_execution_context
    from data_agent.agent.publication.contracts import ContractError
    from tests.support.source_units import external_source_write
    loop,cfg=engine;_,part,claims=_measured_candidate(loop,tmp_path)
    candidate=dict(part);state=loop.context.analysis_state
    receipt=next(r for r in state.tool_receipts if r['id']==claims[0]['basis_refs'][0]['receipt_id'])
    before=deepcopy(receipt);path=cfg.sessions_resolved/loop.session_id/receipt['execution_binding_ref']['path'];raw=path.read_bytes()
    try:
        if fault=='missing_dispatch':receipt.pop('execution_binding_ref')
        elif fault=='damaged_dispatch':path.write_bytes(raw+b'\n')
        elif fault=='foreign_business':candidate['business_requirement_id']='unowned_business'
        else:external_source_write(loop,'orders',pd.DataFrame({'amount':[999]}))
        with pytest.raises(ContractError) as refused:_hypothesis_execution_context(loop.context,candidate,claims)
        assert refused.value.code in {'hypothesis_execution_context','execution_dispatch_binding'}
        assert not state.accepted_answers
    finally:receipt.clear();receipt.update(before);path.write_bytes(raw)
