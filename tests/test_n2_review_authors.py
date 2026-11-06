"""Current fixture-wire ownership and historical read-only qualifications."""
from copy import deepcopy
import hashlib
from types import SimpleNamespace

import pytest

from data_agent.agent.publication.audit import (
    AUDIT_INSTRUCTIONS, AUDIT_REQUEST_SCHEMA, json_review_schema, review_parts,
)
from data_agent.agent.publication.contracts import ContractError, digest, encode
from tests.support.audit_return import bind, document
from tests.test_single_review_v8 import request, operands


def _decision(q):
    return {'part_id': 'p', 'disposition': 'accept',
            'reason': 'Fixed wire witness; independent numerical oracle remains in the test.',
            'evidence_refs': ['r']}


def test_current_fixed_author_uses_v2_quotes_and_same_public_contract():
    from jsonschema import Draft7Validator
    q = request('完整解释原问题并保留限制。', curve=False, root=True)
    rows = [_decision(q), {'part_id': 'root', 'disposition': 'accept',
        'reason': 'The frozen explanation and its limitation are retained.', 'evidence_refs': ['p'],
        'obligation_checks': [{'source': {'start': 0, 'end': len(q['parts'][1]['text'])},
            'kind': 'explanation', 'outcome': 'satisfied', 'support_refs': ['p'],
            'reason': 'Original explanation obligation.'}]}]
    raw = document(q, rows)
    before = deepcopy(raw)
    Draft7Validator(json_review_schema(q)).validate(raw)
    result, status = review_parts(q, lambda actual: bind(actual, raw))
    assert set(raw) == {'command', 'decisions', 'coverage'}
    assert raw['coverage']['request']['obligation_checks'][0]['source'] == {'start': 0, 'end': len(q['parts'][1]['text'])}
    assert 'evidence_refs' not in raw['coverage']['request']
    assert status == 'reviewed' and result['root']['disposition'] == result['p']['disposition'] == 'accept'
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
    raw = document(q, [_decision(q)])
    result, status = review_parts(q, lambda actual: bind(actual, raw))
    assert 'quantity_bindings' not in raw['decisions']['part_0']
    assert 'numeric_bindings' not in raw['decisions']['part_0']
    assert status == 'reviewed' and result['p']['disposition'] == 'accept'
    assert q == before and q['claims'][0]['value'][6]['y'] == .1


def test_current_fixed_author_never_converts_a_stale_numeric_response():
    q = request('D7/D1约为18.2%。')
    row = dict(_decision(q), numeric_bindings=[])
    original = deepcopy(row)
    with pytest.raises(ValueError, match='explicitly migrate'):
        document(q, [row])
    assert row == original


@pytest.mark.parametrize('fault', ['none', 'source_map', 'invented_kind', 'old_proof'])
def test_live_review_anchors_semantic_verdict_without_model_proofs(fault):
    from data_agent.agent.publication.audit import reference_slots
    from data_agent.agent.publication.live_review import PROTOCOL, scoped_request, review_view

    base = request('比较之前应先核对分组和观察口径。', curve=False, root=True)
    base['answer_context'] = {'nodes': []}
    obligation = review_view(scoped_request(deepcopy(base)))['coverage']['request']['obligations'][0]['id']
    q = deepcopy(base)
    q['wire_protocol'] = PROTOCOL
    refs = {identity: slot for slot, identity in reference_slots(q).items()}
    row = {'disposition': 'accept', 'reason': '固定作者按宿主义务作答。'}
    if fault == 'source_map':
        row['semantic_sources'] = {refs['r']: True}
    elif fault == 'old_proof':
        row['professional_checks'] = []
    answer = {'kind': 'limitation' if fault == 'invented_kind' else 'explanation',
              'outcome': 'satisfied'}
    raw = {'command': 'submit_review', 'decisions': {'part_0': row},
           'coverage': {'request': {'outcomes': {obligation: answer}}}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    assert (status == 'reviewed') == (fault == 'none'), decisions
    assert (decisions['root']['disposition'] == 'accept') == (fault == 'none')


@pytest.mark.parametrize('fault', ['none', 'prior_array', 'bare_expression', 'unbound', 'wrong_literal'])
def test_live_review_uses_authored_curve_binding_and_rejects_old_proof_returns(fault):
    from data_agent.agent.publication.answer_references import compile_runs, part_reference_catalog
    from data_agent.agent.publication.live_review import PROTOCOL, review_view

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
    view = review_view(q)
    assert not {'reference_catalog', 'quantity_binding_examples', 'response_contract'} & view.keys()
    assert not {'quantities', 'professional_quantities'} & view['parts']['part_0'].keys()
    row = {'disposition': 'accept'}
    if fault == 'prior_array':
        row['quantity_bindings'] = []
    elif fault == 'bare_expression':
        row['quantity_bindings'] = {'n0': expression}
    raw = {'command': 'submit_review', 'decisions': {'part_0': row}, 'coverage': {}}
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
    from data_agent.agent.publication.live_review import PROTOCOL, review_view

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
    view = review_view(q)
    from tests.support.gate_evidence import gate1_numbers
    count, _, _ = gate1_numbers(view)
    assert count <= 20, 'M02-curve-dispatch claims over bound'
    row = view['parts']['part_0']
    assert row['retained_bindings']['b0'] == '18.2%'
    raw = {'command': 'submit_review', 'coverage': {}, 'decisions': {'part_0': {
        'disposition': 'correct', 'text': '当前观测比值为{{' + keep + '}}，未来留存未知。'}}}
    decisions, status = review_parts(q, lambda actual: bind(actual, raw))
    if keep == 'b0':
        assert status == 'reviewed', decisions
        assert decisions['p']['correction']['text'] == '当前观测比值为18.2%，未来留存未知。'
        assert decisions['p']['host_bindings'][0]['run'] == part['host_bindings'][0]['run']
    else:
        assert status != 'reviewed'


@pytest.mark.parametrize('route', ['direct_json', 'sdk_author'])
def test_permission_author_routes_the_actual_current_review_once(route):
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
        returned = client.chat_once(messages, system=AUDIT_INSTRUCTIONS,
                                    response_format={'type': 'json_object'})
    else:
        returned = client.chat(messages, system=AUDIT_INSTRUCTIONS, tools=None)
    assert returned is expected and calls == [(messages, AUDIT_INSTRUCTIONS, None)]
    assert not client.authorizations and not client.main_views and not client.offered_views
    with pytest.raises(AssertionError):
        client.chat_once(messages, system=AUDIT_INSTRUCTIONS, response_format={'type': 'text'})
    assert len(calls) == 1


@pytest.mark.parametrize('schema', ['answer_bindings.v2', 'answer_bindings.v3'])
def test_historical_answer_bytes_remain_readable_without_new_write_permission(tmp_path, monkeypatch, schema):
    from data_agent.config import get_config
    from data_agent.agent.publication.contracts import parse_draft
    from data_agent.agent.publication.runtime import is_read_only_session, read_answer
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
    assert read_answer(sid, reference) == value and path.read_bytes() == raw
    assert is_read_only_session({'publication_schema': schema, 'messages': []})
    with pytest.raises(ContractError):
        parse_draft(encode({'schema': schema, 'sections': []}), 'current-host')
    path.write_bytes(raw + b'\n')
    with pytest.raises(ContractError, match='摘要'):
        read_answer(sid, reference)


@pytest.mark.parametrize('fault', ['same_digest_new_object', 'missing_response_frame', 'missing_expected_frame',
    'foreign_frame', 'main_purpose', 'authorization_purpose', 'changed_request', 'old_echo'])
def test_current_review_frame_is_host_identity_captured_at_response_creation(fault):
    from data_agent.agent.publication.audit import admit_review, review_frame
    from data_agent.llm.client import Response, bind_request_frame, bind_request_purpose
    q=request('完整咨询。',curve=False)
    raw=document(q,[_decision(q)])
    frame=review_frame(q)
    expected=frame
    bound=frame
    purpose='publication_review'
    actual=deepcopy(q)
    if fault=='same_digest_new_object':
        bound=review_frame(q)
        assert bound.request_digest==frame.request_digest and bound is not frame
    elif fault=='missing_response_frame':bound=None
    elif fault=='missing_expected_frame':expected=None
    elif fault=='foreign_frame':bound=review_frame(request('另一咨询。',curve=False))
    elif fault=='main_purpose':purpose='main'
    elif fault=='authorization_purpose':purpose='execution_authorization'
    elif fault=='changed_request':actual['parts'][0]['text']='被改写的请求。'
    else:raw.update(schema='publication_review_return.v4',request_digest=digest(encode(q)))
    with bind_request_purpose(purpose), bind_request_frame(bound):
        returned=Response(text=encode(raw))
    before=returned.text
    with pytest.raises(ContractError) as error:
        admit_review(actual,returned,expected_frame=expected)
    assert error.value.code==('invalid_fields' if fault=='old_echo' else 'audit_identity')
    assert returned.text==before and returned.request_frame is bound
    # Independent valid construction in the same test, then context restoration.
    with bind_request_purpose('publication_review'), bind_request_frame(frame):
        correct=Response(text=encode(document(q,[_decision(q)])))
    assert admit_review(q,correct,expected_frame=frame).request_digest==digest(encode(q))
    after=Response(text='outside')
    assert after.request_frame is None and after.request_purpose=='main'


@pytest.mark.parametrize('retired', ['threshold', 'verdict', 'path', 'value', 'unit'])
def test_retired_professional_echo_fields_are_not_silently_filtered(retired):
    from tests.test_single_review_v8 import rule_row
    q=request('方法至少需要2组。',curve=False)
    row=rule_row(q,'method_condition','comparison_multiple_groups',2,'distinct_groups')
    row['part_id']='p'
    row['professional_checks'][0][retired]={'value':2,'unit':'distinct_groups'} if retired=='threshold' else 'old echo'
    raw=document(q,[row])
    assert retired in raw['decisions']['part_0']['units'][0]['professional_checks'][0]
    result,status=review_parts(q,lambda actual:bind(actual,raw))
    assert status!='reviewed' and result['p']['disposition']!='accept'


def test_same_number_method_necessity_does_not_validate_reliability_semantics():
    from tests.test_single_review_v8 import rule_row
    q=request('至少2个自然月才可靠。',curve=False)
    row=rule_row(q,'method_condition','comparison_multiple_groups',2,'自然月')
    # The model's independent semantic oracle rejects this misuse even though
    # the method catalog also contains 2. Host arithmetic is not that oracle.
    row.update(part_id='p',disposition='reject',reason='Groups needed for comparison do not establish months of reliability.')
    raw=document(q,[row])
    result,status=review_parts(q,lambda actual:bind(actual,raw))
    assert result['p']['disposition']=='reject' and status=='reviewed'
    assert q['parts'][0]['text']=='至少2个自然月才可靠。'
