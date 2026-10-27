"""Actual input producers consume the original record-only object choice."""
from copy import deepcopy
import json

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_upload_object_binding import binding_case, select_binding


def _original_answers(loop, cfg):
    from data_agent.session.history import load_session
    references = [m['answer_ref'] for m in load_session(loop.session_id)['messages']
                  if m.get('answer_ref')]
    assert references, 'The setup must retain its real previously published answer.'
    return {r['path']: (cfg.sessions_resolved / loop.session_id / r['path']).read_bytes()
            for r in references}


def _unchanged_state(loop, cfg):
    state = loop.context.analysis_state
    return (deepcopy(loop.context.workspace._publication_source_identities()),
            deepcopy(state.answer_requirements), deepcopy(state.tool_receipts),
            _original_answers(loop, cfg))


def _reload_producer(route, arguments):
    if route == 'direct':
        from data_agent.tools.data_io import reload_data
        return json.loads(reload_data(**arguments))
    from data_agent.tools.registry import registry
    result = registry.execute('reload_data', arguments)
    return result.data or json.loads(result.summary)


@pytest.mark.parametrize('route', ['direct', 'registry'])
def test_resolved_object_card_cannot_authorize_an_unowned_input_producer(engine, tmp_path, route):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.turns import current_turn_owner
    loop, cfg, _, candidate, tickets = binding_case(engine, tmp_path)
    select_binding(loop, candidate, ['m06_promo'])
    before = _unchanged_state(loop, cfg)
    with pytest.raises(ContractError, match='当前主响应归属'):
        current_turn_owner()
    result = _reload_producer(route, {'source': str(tickets[0].path), 'name': 'm06_promo'})
    assert result['code'] == 'upload_object_origin' and result['phase'] == 'admission'
    assert _unchanged_state(loop, cfg) == before


@pytest.mark.parametrize('fault,route', [('wrong_target', 'direct'), ('other_ticket', 'registry')])
def test_input_producer_checks_the_actual_selected_ticket_and_target(engine, tmp_path, fault, route):
    from data_agent.agent.publication.turns import bind_turn_owner
    loop, cfg, frame, candidate, tickets = binding_case(
        engine, tmp_path, upload_count=2 if fault == 'other_ticket' else 1)
    select_binding(loop, candidate, ['m06_promo', 'other'] if fault == 'other_ticket' else ['m06_promo'])
    before = _unchanged_state(loop, cfg)
    ticket = tickets[1] if fault == 'other_ticket' else tickets[0]
    target = 'm06_promo' if fault == 'other_ticket' else 'other'
    with bind_turn_owner(loop, frame):
        result = _reload_producer(route, {'source': 'upload:' + ticket.upload_id, 'name': target})
    assert result['code'] == 'upload_object_target' and result['phase'] == 'admission'
    assert _unchanged_state(loop, cfg) == before


def test_real_reload_receipt_consumes_choice_before_the_original_business_replacement(engine, tmp_path):
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.publication.native import resolve_operation_effect
    from tests.support.publication_runtime import native_tool_receipt
    loop, cfg, _, candidate, tickets = binding_case(engine, tmp_path)
    before = _unchanged_state(loop, cfg)
    selected = select_binding(loop, candidate, ['m06_promo'])
    # Answering the actual card has no data, business or publication effect.
    assert _unchanged_state(loop, cfg) == before
    identities, requirements, _, originals = before
    old_owner = [r for r in requirements if r.get('request_root')
                 and r.get('business_requirement_id') == r['id']
                 and r.get('source_data_identities', {}).get('m06_promo') == identities['m06_promo']]
    assert len(old_owner) == 1
    ticket = tickets[0]
    rid, result = native_tool_receipt(loop, 'automatic', 'reload_data',
                                    {'source': str(ticket.path), 'name': 'm06_promo'})
    assert rid and result['status'] == 'loaded'
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == rid)
    binding = receipt['operation_binding']
    assert binding['upload_object_binding'] == {
        'confirmation_id': selected.confirmation_id, 'response_id': selected.response_id,
        'binding_sha256': selected.data_version, 'upload_id': ticket.upload_id,
        'dataset': 'm06_promo', 'old_identity': identities['m06_promo']}
    assert binding['target_before'] == identities['m06_promo']
    assert binding['input_file'] == {'sha256': ticket.sha256,
                                   'source_id': digest(str(ticket.path.resolve()))}
    effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=rid)
    assert effect['before'] == binding and effect['object']['name'] == 'm06_promo'
    new_identity = loop.context.workspace._publication_data_identity('m06_promo')
    assert effect['object']['identity'] == result['data_identity'] == new_identity != identities['m06_promo']
    assert result['source_writes'][result['archived_dataset']] == identities['m06_promo']
    assert loop.context.workspace._publication_data_identity('other') == identities['other']
    assert _original_answers(loop, cfg) == originals

    replacement_id, replacement = native_tool_receipt(loop, 'automatic', 'replace_current_analysis_source',
                                                      {'data': 'm06_promo', 'replacement': 'm06_promo'})
    assert replacement_id and replacement['status'] == 'source_replaced'
    assert replacement['business_requirement_id'] == old_owner[0]['id']
    owner = next(r for r in loop.context.analysis_state.answer_requirements if r['id'] == old_owner[0]['id'])
    assert owner['source_data_identities']['m06_promo'] == new_identity
    change = owner['business_changes'][-1]
    assert change['old_identity'] == identities['m06_promo'] and change['new_identity'] == new_identity
    assert change['reload_receipt_id'] == rid
    assert loop.context.workspace._publication_data_identity('other') == identities['other']
    assert _original_answers(loop, cfg) == originals
    current = next(r for r in loop.context.analysis_state.answer_requirements
                   if r['id'] == receipt['request_requirement_id'])
    assert not current.get('source_answer_id') and current.get('lifecycle_status') == 'active'
    current_receipts = [r for r in loop.context.analysis_state.tool_receipts
                        if r.get('request_requirement_id') == current['id']]
    assert {r['tool_name'] for r in current_receipts} == {'reload_data', 'replace_current_analysis_source'}
