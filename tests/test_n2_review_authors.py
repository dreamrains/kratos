"""Current fixture-wire ownership and historical read-only qualifications.

v6 migration (P4): fixed authors return {command, decisions} verdicts on
the scoped request; the retired numeric/professional/coverage echo fields
are witnessed as rejected, never filtered. Sealed historical answers stay
byte-readable without new permissions.
"""
from copy import deepcopy
import hashlib
from types import SimpleNamespace

import pytest

from data_agent.agent.publication.review_contract import AUDIT_REQUEST_SCHEMA
from tests.support.audit_return import review_parts
from data_agent.agent.publication.contracts import ContractError, digest, encode
from tests.support.audit_return import bind, document
from tests.test_single_review_v8 import request, operands


def _decision(q):
    return {'part_id': 'p', 'disposition': 'accept',
            'reason': 'Fixed wire witness; independent numerical oracle remains in the test.',
            'evidence_refs': ['r']}


def _scoped(text, **kwargs):
    from data_agent.agent.publication.live_review import scoped_request
    return scoped_request(request(text, **kwargs))


def test_current_fixed_author_envelope_is_verdicts_only_and_coverage_is_host_settled():
    q = _scoped('完整解释原问题并保留限制。', curve=False, root=True)
    raw = document(q, [_decision(q)])
    before = deepcopy(raw)
    assert set(raw) == {'command', 'decisions'} and set(raw['decisions']) == {'part_0'}
    assert set(raw['decisions']['part_0']) <= {'disposition', 'reason'}
    old_result, old_status = review_parts(q, lambda actual: bind(actual, raw))
    assert old_status == 'incomplete' and old_result['p']['disposition'] == 'accept'
    assert old_result['root']['issue']['code'] == 'audit_missing_decision'
    # The semantic original vote is explicit; member binding and settlement
    # remain host-owned. The old text-only envelope above stays a negative.
    current = document(q, [_decision(q), {'part_id': 'root', 'disposition': 'accept',
        'reason': 'Explicit fixed vote on the complete original and retained text.'}])
    current_before = deepcopy(current)
    result, status = review_parts(q, lambda actual: bind(actual, current))
    assert status == 'reviewed' and result['root']['disposition'] == result['p']['disposition'] == 'accept'
    assert current == current_before
    assert raw == before and q['parts'][0]['text'] == '完整解释原问题并保留限制。'


def test_current_fixed_author_does_not_reprove_compiled_host_quantities():
    from data_agent.agent.publication.answer_references import compile_runs, part_reference_catalog
    q = request('D7/D1约为18.2%。')
    references = operands(q)
    compiled = compile_runs([
        {'text': 'D7/D1约为'},
        {'expression': {'op': 'ratio', 'inputs': [{'ref': references[7]}, {'ref': references[1]}]},
         'display': {'style': 'percent', 'decimals': 1}},
        {'text': '。'},
    ], part_reference_catalog(q, q['parts'][0]))
    assert compiled['text'] == q['parts'][0]['text'] == 'D7/D1约为18.2%。'
    q['parts'][0]['host_bindings'] = deepcopy(compiled['host_bindings'])
    before = deepcopy(q)
    from data_agent.agent.publication.live_review import scoped_request
    q = scoped_request(q)  # Carry the actual compiled host bindings, not just their text.
    raw = document(q, [_decision(q)])
    assert 'quantity_bindings' not in raw['decisions']['part_0']
    assert 'numeric_bindings' not in raw['decisions']['part_0']
    result, status = review_parts(q, lambda actual: bind(actual, raw))
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert [b['run'].get('expression', b['run']) for b in result['p']['host_bindings']] == [
        b['run'].get('expression', b['run']) for b in compiled['host_bindings']]
    assert result['p']['host_bindings'][-1]['literal'] == '18.2%'
    assert q['claims'][0]['value'][6]['y'] == .1 and before['claims'][0] == q['claims'][0]


def test_current_fixed_author_never_converts_a_stale_numeric_response():
    q = _scoped('D7/D1约为18.2%。')
    row = {'disposition': 'accept', 'reason': 'Fixed author.', 'numeric_bindings': []}
    raw = {'command': 'submit_review', 'decisions': {'part_0': deepcopy(row)}}
    original = deepcopy(row)
    result, status = review_parts(q, lambda actual: bind(actual, raw))
    assert status != 'reviewed' and result['p']['disposition'] != 'accept'
    assert row == original and 'numeric_bindings' not in document(q, [_decision(q)])['decisions']['part_0']


@pytest.mark.parametrize('fault', ['none', 'source_map', 'invented_kind', 'old_proof'])
def test_live_review_anchors_semantic_verdict_without_model_proofs(fault):
    from data_agent.agent.publication.review_contract import decision_slots
    from tests.support.publication_runtime import reference_slots
    from data_agent.agent.publication.review_contract import PROTOCOL
    from data_agent.agent.publication.live_review import scoped_request, review_view

    q = request('比较之前应先核对分组和观察口径。', curve=False, root=True)
    q = scoped_request(dict(q, answer_context={'nodes': []}))
    view = review_view(q)
    root_slot = next(slot for slot, part in decision_slots(q).items() if part.get('request_root'))
    assert 'duties' not in view  # Retired view shape is not an online authority.
    assert view['parts'][root_slot]['text'] == '说明所需字段和限制。'
    assert view['parts'][root_slot]['segments'] == ['part_0']
    refs = {identity: slot for slot, identity in reference_slots(q).items()}
    row = {'disposition': 'accept', 'reason': '固定作者核对本段原义务。'}
    raw = {'command': 'submit_review', 'decisions': {'part_0': row,
        root_slot: {'disposition': 'accept', 'reason': 'Explicit original semantic coverage vote.'}}}
    if fault == 'source_map':
        row['semantic_sources'] = {refs['r']: True}
    elif fault == 'old_proof':
        row['professional_checks'] = []
    elif fault == 'invented_kind':
        raw['coverage'] = {'request': {'outcomes': {'r0': {'kind': 'limitation', 'outcome': 'satisfied'}}}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    assert (status == 'reviewed') == (fault == 'none'), decisions
    assert (decisions['root']['disposition'] == 'accept') == (fault == 'none')


@pytest.mark.parametrize('fault', ['none', 'prior_array', 'bare_expression', 'unbound', 'wrong_literal'])
def test_live_review_uses_authored_curve_binding_and_rejects_old_proof_returns(fault):
    from data_agent.agent.publication.answer_references import compile_runs, part_reference_catalog
    from data_agent.agent.publication.review_contract import PROTOCOL
    from data_agent.agent.publication.live_review import review_view

    q = request('D1为0.55。D7与D1比值约18.2%。')
    q.update(answer_context={'nodes': []}, shared_user_requests=[], wire_protocol=PROTOCOL)
    refs = operands(q)
    part = q['parts'][0]
    expression = {'op': 'ratio', 'inputs': [{'ref': refs[7]}, {'ref': refs[1]}]}
    compiled = compile_runs([{'text': 'D1为'}, {'ref': refs[1]},
        {'text': '。D7与D1比值约'},
        {'expression': expression, 'display': {'style': 'percent', 'decimals': 1}},
        {'text': '。'}], part_reference_catalog(q, part))
    assert compiled['text'] == part['text']
    part['host_bindings'] = compiled['host_bindings'][:1] if fault in {'unbound', 'wrong_literal'} else compiled['host_bindings']
    if fault == 'wrong_literal':
        part['text'] = part['text'].replace('18.2%', '19.2%')
        part['host_bindings'][0]['text_sha256'] = digest(part['text'])
    from data_agent.agent.publication.live_review import scoped_request
    if fault == 'unbound':
        incomplete = scoped_request(q)
        old_raw = {'command': 'submit_review', 'decisions': {'part_0': {'disposition': 'accept'}}}
        refused, old_status = review_parts(incomplete, lambda actual: bind(actual, old_raw))
        assert old_status == 'incomplete' and refused['p']['issue']['code'] == 'audit_numeric_coverage'
        assert len(incomplete['parts'][0]['host_bindings']) == 1
        # Separate legal author input: reuse its already-compiled explicit
        # expression. Never infer a ratio from the unbound literal on review.
        part['host_bindings'] = deepcopy(compiled['host_bindings'])
    q = scoped_request(q)
    view = review_view(q)
    assert not {'reference_catalog', 'quantity_binding_examples'} & view.keys()
    assert view['response_contract']['decision_slots'] == ['part_0']
    assert not {'quantities', 'professional_quantities'} & view['parts']['part_0'].keys()
    row = {'disposition': 'accept'}
    if fault == 'prior_array':
        row['quantity_bindings'] = []
    elif fault == 'bare_expression':
        row['quantity_bindings'] = {'n0': expression}
    raw = {'command': 'submit_review', 'decisions': {'part_0': row}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    assert (status == 'reviewed') == (fault in {'none', 'unbound'}), decisions
    if fault == 'none':
        assert decisions['p']['host_bindings'] == compiled['host_bindings']
    elif fault == 'unbound':
        assert decisions['p']['host_bindings'][-1]['proof']['operation'] == 'ratio'
        assert decisions['p']['host_bindings'][-1]['literal'] == '18.2%'


@pytest.mark.parametrize('keep', ['b0', 'b99'])
def test_live_correction_keeps_exact_proven_ratio_without_reauthoring_it(keep):
    from data_agent.agent.publication.answer_references import compile_runs, part_reference_catalog
    from data_agent.agent.publication.review_contract import PROTOCOL
    from data_agent.agent.publication.live_review import review_view

    q = request('D7与D1比值约18.2%，可以验证未来留存。')
    q.update(answer_context={'nodes': []}, shared_user_requests=[], wire_protocol=PROTOCOL)
    refs = operands(q)
    part = q['parts'][0]
    compiled = compile_runs([{'text': 'D7与D1比值约'},
        {'expression': {'op': 'ratio', 'inputs': [{'ref': refs[7]}, {'ref': refs[1]}]},
         'display': {'style': 'percent', 'decimals': 1}},
        {'text': '，可以验证未来留存。'}], part_reference_catalog(q, part))
    assert compiled['text'] == part['text']
    part['host_bindings'] = compiled['host_bindings']
    from data_agent.agent.publication.live_review import scoped_request
    q = scoped_request(q)
    view = review_view(q)
    row = view['parts']['part_0']
    assert row['retained_bindings']['b0'] == '18.2%'
    raw = {'command': 'submit_review', 'decisions': {'part_0': {
        'disposition': 'fix', 'fixed_text': '当前观测比值为{{' + keep + '}}，未来留存未知。'}}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    if keep == 'b0':
        assert status == 'reviewed', decisions
        assert decisions['p']['correction']['text'] == '当前观测比值为18.2%，未来留存未知。'
        assert decisions['p']['host_bindings'][0]['run'] == part['host_bindings'][0]['run']
    else:
        assert status != 'reviewed'


@pytest.mark.parametrize('route', ['direct_json', 'sdk_author'])
def test_permission_author_routes_the_actual_current_review_once(route):
    from data_agent.agent.publication.live_review import INSTRUCTIONS
    from data_agent.llm.client import Response
    from tests.test_execution_authorization import PermissionClient
    client = PermissionClient()
    request_body = {'schema': AUDIT_REQUEST_SCHEMA, 'parts': []}
    messages = [{'role': 'user', 'content': encode(request_body)}]
    calls = []
    expected = Response(text='{"frozen_transport":"same response"}')
    def review(actual, system='', tools=None, **kwargs):
        calls.append((deepcopy(actual), system, tools))
        return expected
    client.review = SimpleNamespace(chat=review)
    if route == 'direct_json':
        returned = client.chat_once(messages, system=INSTRUCTIONS,
                                    response_format={'type': 'json_object'})
    else:
        returned = client.chat(messages, system=INSTRUCTIONS, tools=None)
    assert returned is expected and calls == [(messages, INSTRUCTIONS, None)]
    assert not client.authorizations and not client.main_views and not client.offered_views
    with pytest.raises(AssertionError):
        client.chat_once(messages, system=INSTRUCTIONS, response_format={'type': 'text'})
    assert len(calls) == 1


@pytest.mark.parametrize('schema', ['answer_bindings.v2', 'answer_bindings.v3'])
def test_historical_answer_bytes_remain_readable_without_new_write_permission(tmp_path, monkeypatch, schema):
    import json
    from data_agent.config import get_config
    from data_agent.agent.publication.service import PublicationService
    from tests.test_trusted_publication_pipeline import snapshot
    from data_agent.agent.publication.runtime import is_read_only_session
    from data_agent.agent.publication.accepted_answers import read_answer
    cfg = get_config()
    monkeypatch.setattr(cfg, 'sessions_dir', tmp_path / 'sessions')
    sid, aid = 'historical_n2_reader', 'historical_answer'
    body = '历史原文：记录数12；来源与限制保留。'
    value = {'schema': schema, 'session_id': sid, 'answer_id': aid,
             'body': body, 'content_sha256': digest(body)}
    raw = encode(value).encode('utf-8')
    path = cfg.sessions_resolved / sid / 'analyses' / 'original.json'
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    reference = {'path': 'analyses/original.json', 'answer_id': aid,
                 'sha256': 'sha256:' + hashlib.sha256(raw).hexdigest(), 'content_sha256': digest(body)}
    assert json.loads(path.read_bytes()) == value and path.read_bytes() == raw
    with pytest.raises(ContractError,match='身份'):
        read_answer(sid, reference)
    assert is_read_only_session({'publication_schema': schema, 'messages': []})
    with pytest.raises(ContractError):
        PublicationService(snapshot(mode='consultation')).publish(encode({'schema': schema, 'sections': []}))
    path.write_bytes(raw + b'\n')
    with pytest.raises(ContractError, match='摘要'):
        read_answer(sid, reference)


@pytest.mark.parametrize('fault', ['same_digest_new_object', 'missing_response_frame', 'missing_expected_frame',
    'foreign_frame', 'main_purpose', 'authorization_purpose', 'changed_request', 'old_echo'])
def test_current_review_frame_is_host_identity_captured_at_response_creation(fault):
    from tests.support.audit_return import admit_review
    from data_agent.agent.publication.audit import review_frame
    from data_agent.llm.client import Response, bind_request_frame, bind_request_purpose
    q = _scoped('完整咨询。', curve=False)
    raw = document(q, [_decision(q)])
    frame = review_frame(q)
    expected = frame
    bound = frame
    purpose = 'publication_review'
    actual = deepcopy(q)
    if fault == 'same_digest_new_object':
        bound = review_frame(q)
        assert bound.request_digest == frame.request_digest and bound is not frame
    elif fault == 'missing_response_frame': bound = None
    elif fault == 'missing_expected_frame': expected = None
    elif fault == 'foreign_frame': bound = review_frame(_scoped('另一咨询。', curve=False))
    elif fault == 'main_purpose': purpose = 'main'
    elif fault == 'authorization_purpose': purpose = 'execution_authorization'
    elif fault == 'changed_request': actual['parts'][0]['text'] = '被改写的请求。'
    else: raw.update(schema='publication_review_return.v4', request_digest=digest(encode(q)))
    with bind_request_purpose(purpose), bind_request_frame(bound):
        returned = Response(text=encode(raw))
    before = returned.text
    with pytest.raises(ContractError) as error:
        admit_review(actual, returned, expected_frame=expected)
    assert error.value.code == ('invalid_fields' if fault == 'old_echo' else 'audit_identity')
    assert returned.text == before and returned.request_frame is bound
    # Independent valid construction in the same test, then context restoration.
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        correct = Response(text=encode(document(q, [_decision(q)])))
    assert admit_review(q, correct, expected_frame=frame).request_digest == digest(encode(q))
    after = Response(text='outside')
    assert after.request_frame is None and after.request_purpose == 'main'


@pytest.mark.parametrize('retired', ['threshold', 'verdict', 'path', 'value', 'unit'])
def test_retired_professional_echo_fields_are_not_silently_filtered(retired):
    q = _scoped('方法条件仅由宿主规则目录承载。', curve=False)
    check = {'kind': 'action_threshold', 'quantity': {'token': 'n0'}, 'asserted_as': 'applicable_rule'}
    check[retired] = {'value': 2, 'unit': 'distinct_groups'} if retired == 'threshold' else 'old echo'
    row = {'disposition': 'accept', 'reason': '固定作者。', 'professional_checks': [check]}
    raw = {'command': 'submit_review', 'decisions': {'part_0': deepcopy(row)}}
    original = deepcopy(raw)
    result, status = review_parts(q, lambda actual: bind(actual, raw))
    assert status != 'reviewed' and result['p']['disposition'] != 'accept'
    assert raw == original  # The retired field rides the return untouched; the host rejects it.


def test_same_number_method_necessity_does_not_validate_reliability_semantics():
    q = _scoped('至少2个自然月才可靠。', curve=False)
    # The fixed author's independent semantic oracle gaps this misuse even
    # though a method rule also contains 2; host arithmetic is not that oracle.
    row = {'disposition': 'gap', 'reason': 'Groups needed for comparison do not establish months of reliability.'}
    raw = {'command': 'submit_review', 'decisions': {'part_0': row}}
    result, status = review_parts(q, lambda actual: bind(actual, raw))
    assert result['p']['disposition'] == 'reject' and status == 'reviewed'
    assert q['parts'][0]['text'] == '至少2个自然月才可靠。'
