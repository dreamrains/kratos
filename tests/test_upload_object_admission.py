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
        if route == 'registry':
            from data_agent.agent.publication.contracts import ContractError
            with pytest.raises(ContractError) as rejected:
                _reload_producer(route, {'source': 'upload:' + ticket.upload_id, 'name': target})
            result = rejected.value.as_tool_error(phase='admission')
            assert result['code'] == 'execution_not_authorized'
        else:
            result = _reload_producer(route, {'source': 'upload:' + ticket.upload_id, 'name': target})
            assert result['code'] == 'upload_object_target'
    assert result['phase'] == 'admission' and result['recoverability'] == 'correct_proposal'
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
    # Both exact operations belong to this one decision. A later kernel call
    # cannot expand a C14 which approved only the reload.
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import kernel_request_frame
    kernel_request_frame(loop, ['reload_data', 'replace_current_analysis_source'], proposed=[
        ToolCall('replace_input', 'reload_data', {'source': str(ticket.path), 'name': 'm06_promo'}),
        ToolCall('replace_business', 'replace_current_analysis_source',
                 {'data': 'm06_promo', 'replacement': 'm06_promo'}),
    ])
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
    assert replacement_id and replacement['status'] == 'source_replaced', replacement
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


def _assert_native_plan_task_cursor(loop, native_plan):
    """Observe the original two owners and their actual receipt/task binding."""
    from data_agent.session.task_manager import task_manager
    cursor = task_manager.get_active_plan_id(loop.session_id, loop.context.project_name or '')
    assert native_plan and cursor
    tasks = task_manager._session_project_tasks(loop.session_id, loop.context.project_name or '', include_stale=True)
    active = [task for task in tasks if task['plan_id']==cursor]
    assert active
    steps = {step['step_id']:step for step in native_plan['method_plan']}
    assert {task['step_id'] for task in active}==set(steps)
    for task in active:
        step = steps[task['step_id']]
        assert task['analysis_plan_id']==task['analysis_spec_id']==native_plan['id']
        assert task['plan_sha256']==native_plan['plan_sha256']
        assert task['requirement_ids']==step['requirement_ids']
        assert task['required_delivery_ids']==[delivery['id'] for delivery in step['required_deliveries']]
        assert task['dataset_inputs']==step['dataset_inputs']
        assert task['dataset_contract_ids']==step['dataset_contract_ids']
        bound = [r for r in loop.context.analysis_state.tool_receipts
                 if r.get('task_id')==task['id'] and r.get('task_plan_id')==cursor
                 and r.get('plan_id')==native_plan['id'] and r.get('step_id')==step['step_id']]
        assert bound
        assert all(r['plan_sha256']==native_plan['plan_sha256']
                   and r['requirement_ids']==task['requirement_ids']
                   and r['required_delivery_ids']==task['required_delivery_ids'] for r in bound)
    return cursor


def _authorize_existing_plan_input(loop, tool, arguments):
    from data_agent.llm.client import ToolCall
    from data_agent.session.task_manager import task_manager
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_tool_receipt

    scope = loop.context.workspace_scope
    owner = loop.context.analysis_state.active_business_requirement_id
    assert scope.phase == 'synthesis' and owner
    authorize_existing_request(loop, permitted=('tool_search', 'continue_analysis', tool), proposed=[
        ToolCall('continue_original', 'continue_analysis', {'task_id': owner}),
        ToolCall('actual_input', tool, arguments),
    ])
    rid, result = native_tool_receipt(loop, 'automatic', 'continue_analysis', {'task_id': owner})
    assert rid and result['status'] == 'continued'
    assert result['business_requirement_id'] == owner
    assert task_manager.get_active_plan_id(loop.session_id, scope.project_name) == scope.plan_id
    assert loop.context.workspace_scope == scope


def _assert_completed_original_input_snapshot(loop, cfg, identity):
    """Keep synthesis raw denial; inspect the original owned durable snapshot."""
    import hashlib
    from data_agent.session.workspace import _read_persisted_snapshot
    state, ws = loop.context.analysis_state, loop.context.workspace
    assert loop.context.workspace_scope.phase=='synthesis'
    assert ws.get('m06_promo') is None
    persisted = _read_persisted_snapshot(loop.session_id, 'm06_promo', sessions_root=cfg.sessions_resolved)
    assert persisted is not None
    saved_meta, saved_frame = persisted
    owner = next(r for r in state.answer_requirements if r['id']==state.active_business_requirement_id)
    assert (saved_meta['data_identity']==identity==owner['source_data_identities']['m06_promo']
            ==ws._publication_data_identity('m06_promo'))
    descriptions = [r for r in state.tool_receipts if r['tool_name']=='describe_dataset'
                    and r.get('data_identities',{}).get('m06_promo')==identity]
    assert descriptions
    for receipt in descriptions:
        raw = (cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']).read_bytes()
        assert 'sha256:'+hashlib.sha256(raw).hexdigest()==receipt['detail_ref']['sha256']
        detail = json.loads(raw)
        amount, = [field for field in detail['field_statistics'] if field['name']=='amount']
        assert detail['shape']['rows']==1 and amount['stats']['sum']==100
    assert saved_frame['amount'].tolist()==[100]


@pytest.mark.parametrize('tool,route', [('load_data','direct'), ('reload_data','registry'), ('load_sql','automatic')])
@pytest.mark.parametrize('failed_input', [False, True])
def test_existing_plan_input_success_or_real_failure_preserves_original_authority(engine, tmp_path, tool, route, failed_input):
    import sqlite3
    from data_agent.session.task_manager import task_manager
    from data_agent.agent.publication.native import resolve_operation_effect
    from tests.support.publication_runtime import native_tool_receipt, prepare_original_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    state = loop.context.analysis_state
    original_plan = deepcopy(state.analysis_plan)
    original_task_plan_id = _assert_native_plan_task_cursor(loop, original_plan)
    original_tasks = deepcopy(task_manager._session_project_tasks(loop.session_id, '', include_stale=True))
    original_identities = deepcopy(loop.context.workspace._publication_source_identities())
    originals = _original_answers(loop, cfg)
    source = cfg.workspace_resolved/'input-transaction.csv'
    source.write_bytes(b'' if failed_input else b'amount\n200\n')
    target = 'm06_promo' if tool=='reload_data' else 'input_query' if tool=='load_sql' else 'input_new'
    if tool=='load_sql':
        database = cfg.workspace_resolved/'input-transaction.sqlite'
        with sqlite3.connect(database) as connection:
            connection.execute('CREATE TABLE input_values(amount INTEGER)')
            connection.execute('INSERT INTO input_values VALUES (200)')
        arguments = {'connection_string':'sqlite:///'+database.as_posix(),
                     'query':'SELECT amount FROM missing_values' if failed_input else 'SELECT amount FROM input_values', 'name':target}
    else:
        arguments = {'source':str(source), 'name':target}
    named_input = database.name+': '+arguments['query'] if tool=='load_sql' else source.name
    content = 'Continue the original m06_promo business, then '+tool+' '+named_input+' into '+target+'; keep all original data, versions and answers.'
    current = prepare_original_request(loop, content)
    _authorize_existing_plan_input(loop, tool, arguments)
    receipt_id, result = native_tool_receipt(loop, route, tool, arguments)
    assert _original_answers(loop, cfg) == originals
    if failed_input:
        expected_error = 'tool_execution_error' if tool=='load_sql' else 'data_load_error'
        assert not receipt_id and result['error_type']==expected_error
        assert state.analysis_plan == original_plan
        assert task_manager.get_active_plan_id(loop.session_id, '') == original_task_plan_id
        assert task_manager._session_project_tasks(loop.session_id, '', include_stale=True)==original_tasks
        assert loop.context.workspace._publication_source_identities() == original_identities
        _assert_completed_original_input_snapshot(loop, cfg, original_identities['m06_promo'])
        assert not any(r['tool_name']==tool and r.get('request_requirement_id')==current['id'] for r in state.tool_receipts)
    else:
        assert receipt_id and result['status']=='loaded' and result['dataset']==target
        assert loop.context.workspace.get(target)['amount'].tolist() == [200]
        assert state.analysis_plan is None and not task_manager.get_active_plan_id(loop.session_id, '')
        receipt = next(r for r in state.tool_receipts if r['id']==receipt_id)
        assert receipt['arguments']==arguments and receipt['request_requirement_id']==current['id']
        effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt_id)
        assert effect['action']==tool and effect['object']['name']==target
        assert effect['object']['identity']==loop.context.workspace._publication_data_identity(target)
        if tool=='reload_data':
            assert loop.context.workspace._publication_data_identity(result['archived_dataset']) == original_identities['m06_promo']
        else:
            assert loop.context.workspace._publication_data_identity('m06_promo') == original_identities['m06_promo']
    assert first.path.read_bytes()==b'amount\n100\n'


def test_real_external_upload_after_frame_rejects_input_without_another_transition(engine):
    from data_agent.llm.client import ToolCall
    from data_agent.session.task_manager import task_manager
    from tests.support.publication_runtime import prepare_original_request, kernel_request_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    source = cfg.workspace_resolved/'input-transaction.csv';source.write_bytes(b'amount\n200\n')
    prepare_original_request(loop, 'Continue the original business and reload m06_promo from '+source.name+' and retain every original answer.')
    _authorize_existing_plan_input(loop, 'reload_data', {'source':str(source),'name':'m06_promo'})
    frame = kernel_request_frame(loop, ['reload_data'])
    external = _single_business_upload(loop, 300, 'external-input.csv')
    identities = deepcopy(loop.context.workspace._publication_source_identities())
    history = deepcopy(loop.context.analysis_state.regression_history)
    originals = _original_answers(loop, cfg)
    call = ToolCall('original_stale_input','reload_data',{'source':str(source),'name':'m06_promo'})
    events = loop._invoke_tool(call, 0, frame)
    assert [e['code'] for e in events if e['type']=='error']==['stale_admission']
    assert loop.context.workspace._publication_source_identities()==identities
    assert loop.context.analysis_state.regression_history==history
    assert not task_manager.get_active_plan_id(loop.session_id, '')
    assert not any(r.get('tool_call_id')==call.id for r in loop.context.analysis_state.tool_receipts)
    assert _original_answers(loop, cfg)==originals
    assert external.path.read_bytes()==b'amount\n300\n' and first.path.read_bytes()==b'amount\n100\n'


def test_external_upload_during_input_is_retained_without_restoring_old_plan_authority(engine, monkeypatch):
    from functools import wraps
    from contextvars import Context
    from io import BytesIO
    import hashlib
    import data_agent.tools.data_io as data_io
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.session.task_manager import task_manager
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import native_tool_receipt, prepare_original_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    originals = _original_answers(loop, cfg)
    source = cfg.workspace_resolved/'input-transaction.csv';source.write_bytes(b'amount\n200\n')
    prepare_original_request(loop, 'Continue the original business and reload m06_promo from '+source.name+' and retain every original answer.')
    _authorize_existing_plan_input(loop, 'reload_data', {'source':str(source),'name':'m06_promo'})
    definition = registry.get('reload_data');producer = definition.func;external=[];loaded=[]
    read_csv = data_io.pd.read_csv
    @wraps(read_csv)
    def with_external_upload(source_buffer, *args, **kwargs):
        parsed = read_csv(source_buffer, *args, **kwargs)
        if not isinstance(source_buffer, BytesIO) or source_buffer.getvalue()!=b'amount\n200\n':
            return parsed
        current_loop, frame = current_turn_owner()
        assert current_loop is loop and get_current_context() is loop.context
        assert definition.func is producer and not external
        assert frame.request_id==loop._active_request_frame.request_id
        assert parsed['amount'].tolist()==[200]
        # Enter at the real producer's read dependency, keeping the already
        # authorized registered callable unchanged. This independent host call
        # still performs original HTTP/ticket ingestion in its own ContextVars.
        ticket = Context().run(_single_business_upload, loop, 300, 'external-input.csv')
        external.append(ticket)
        record_bytes = ticket.record_path.read_bytes()
        record = json.loads(record_bytes)
        assert record['status']=='loaded' and record['sha256']==ticket.sha256
        assert ticket.sha256=='sha256:'+hashlib.sha256(ticket.path.read_bytes()).hexdigest()
        namespace = deepcopy(loop.context.workspace._publication_source_identities())
        name = record['dataset_name'];identity = namespace[name]
        assert identity==loop.context.workspace._publication_data_identity(name)
        assert loop.context.workspace.get(name)['amount'].tolist()==[300]
        assert any(o.get('file_sha256')==ticket.sha256 for o in identity['source_origins'])
        parents = {n:i for n,i in namespace.items() if i['version_id'] in identity['parent_version_ids']}
        assert parents
        for parent in parents:
            assert loop.context.workspace.get(parent)['amount'].tolist()==[300]
        snapshots = {p: p.read_bytes() for p in (cfg.sessions_resolved/loop.session_id/'data').iterdir()
                     if p.is_file() and p.stem in {name, *parents}}
        assert {p.stem for p in snapshots}=={name, *parents}
        loaded.append((record_bytes, name, deepcopy(identity), namespace, snapshots))
        return parsed
    monkeypatch.setattr(data_io.pd, 'read_csv', with_external_upload)
    with pytest.raises(ContractError) as stopped:
        native_tool_receipt(loop, 'registry', 'reload_data', {'source':str(source),'name':'m06_promo'})
    assert stopped.value.code=='input_rollback_unknown_effect'
    assert definition.func is producer
    assert len(external)==len(loaded)==1 and external[0].path.read_bytes()==b'amount\n300\n'
    record_bytes, external_name, external_identity, namespace, snapshots = loaded[0]
    assert external[0].record_path.read_bytes()==record_bytes
    assert loop.context.workspace._publication_source_identities()==namespace
    assert loop.context.workspace._publication_data_identity(external_name)==external_identity
    assert loop.context.workspace.get(external_name)['amount'].tolist()==[300]
    assert all(p.read_bytes()==raw for p,raw in snapshots.items())
    assert loop.context.workspace.get('m06_promo')['amount'].tolist()==[100]
    assert loop.context.analysis_state.analysis_plan is None and not task_manager.get_active_plan_id(loop.session_id, '')
    assert _original_answers(loop, cfg)==originals and first.path.read_bytes()==b'amount\n100\n'



def test_existing_plan_real_persistence_failure_rolls_back_input_files_state_and_scope(engine, monkeypatch):
    from pathlib import Path
    from data_agent.session.task_manager import task_manager
    from data_agent.utils import atomic_files
    from tests.support.publication_runtime import native_tool_receipt, prepare_original_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    state = loop.context.analysis_state
    original_plan, original_spec = deepcopy(state.analysis_plan), deepcopy(state.analysis_spec)
    original_task_plan_id = _assert_native_plan_task_cursor(loop, original_plan)
    original_history = deepcopy(state.regression_history)
    original_tasks = deepcopy(task_manager._session_project_tasks(loop.session_id, '', include_stale=True))
    original_scope = loop.context.workspace_scope
    original_identities = deepcopy(loop.context.workspace._publication_source_identities())
    originals = _original_answers(loop, cfg)
    source = cfg.workspace_resolved/'input-persistence.csv';source.write_bytes(b'amount\n200\n')
    current = prepare_original_request(loop, 'Continue the original business and reload m06_promo from '+source.name+'; keep the original source, plan and answers if persistence fails.')
    _authorize_existing_plan_input(loop, 'reload_data', {'source':str(source),'name':'m06_promo'})
    sdir = cfg.sessions_resolved/loop.session_id
    trust_fields = ('dataset_contracts','cleaning_logs','preview_digests','route_proposals',
                    'data_understanding_bundles','data_requirements','data_pool','dataset_bundles','file_relationships')
    original_trust = {key:deepcopy(getattr(state,key)) for key in trust_fields}
    def ingestion_files():
        paths = list((sdir/'data').glob('*')) + [sdir/'workspace_meta.json']
        paths += list((sdir/'tool_outputs').glob('trust_*'))
        paths += [sdir/'tool_outputs'/'load_m06_promo_detail.json']
        return {p:p.read_bytes() for p in paths if p.is_file()}
    original_files = ingestion_files()
    original_write = atomic_files.write_text_atomic
    faults = []
    def fail_after_real_trust_state_write(destination, content):
        original_write(destination, content)
        if (Path(destination)==sdir/'analysis_state.json' and not faults
                and state.dataset_contracts!=original_trust['dataset_contracts']):
            written = json.loads(Path(destination).read_text(encoding='utf-8'))
            assert written['dataset_contracts']==state.dataset_contracts
            assert written['dataset_contracts']!=original_trust['dataset_contracts']
            assert state.analysis_plan is None and not task_manager.get_active_plan_id(loop.session_id, '')
            assert loop.context.workspace.get('m06_promo')['amount'].tolist()==[200]
            identity = deepcopy(loop.context.workspace._publication_data_identity('m06_promo'))
            assert identity!=original_identities['m06_promo']
            assert all(i in loop.context.workspace._publication_source_identities().values()
                       for i in [original_identities['m06_promo'], identity])
            persisted = [p for p in (sdir/'data').glob('m06_promo.*') if p.is_file()]
            assert persisted
            import pandas as pd
            for path in persisted:
                stored = pd.read_parquet(path) if path.suffix=='.parquet' else pd.read_pickle(path)
                assert stored['amount'].tolist()==[200]
            assert ingestion_files()!=original_files
            faults.append({'identity':identity,'state_bytes':Path(destination).read_bytes(),
                           'files':ingestion_files()})
            raise OSError('injected failure after the actual ingestion state persistence')
    monkeypatch.setattr(atomic_files, 'write_text_atomic', fail_after_real_trust_state_write)
    rid, result = native_tool_receipt(loop, 'automatic', 'reload_data', {'source':str(source),'name':'m06_promo'})
    assert not rid and result['error_type']=='data_load_error'
    assert len(faults)==1
    assert loop.context.workspace._publication_source_identities()==original_identities
    _assert_completed_original_input_snapshot(loop, cfg, original_identities['m06_promo'])
    assert ingestion_files()==original_files
    assert {key:getattr(state,key) for key in trust_fields}==original_trust
    persisted_state = json.loads((sdir/'analysis_state.json').read_text(encoding='utf-8'))
    assert {key:persisted_state[key] for key in trust_fields}==original_trust
    assert state.analysis_plan==persisted_state['analysis_plan']==original_plan
    assert state.analysis_spec==persisted_state['analysis_spec']==original_spec
    assert state.regression_history==original_history
    assert task_manager.get_active_plan_id(loop.session_id, '')==original_task_plan_id
    assert task_manager._session_project_tasks(loop.session_id, '', include_stale=True)==original_tasks
    assert loop.context.workspace_scope.phase==original_scope.phase
    assert loop.context.workspace_scope.plan_id==original_scope.plan_id==original_task_plan_id
    assert not any(r['tool_name']=='reload_data' and r.get('request_requirement_id')==current['id']
                   for r in state.tool_receipts)
    assert _original_answers(loop, cfg)==originals and first.path.read_bytes()==b'amount\n100\n'
