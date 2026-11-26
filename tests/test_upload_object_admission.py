from tests.support.publication_inputs import read_original_frame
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


def _external_upload_input(loop, amount, filename):
    """An independent real writer, through the current upload and input owners."""
    from contextvars import Context
    from data_agent.agent.loop import AgentLoop
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from tests.test_upload_object_binding import _single_business_upload
    def ingest():
        writer=AgentLoop(client=object(),session_id=loop.session_id,auxiliary_llm_client=object())
        writer._restore_workspace()
        ticket=_single_business_upload(writer,amount,filename)
        args={'source':'upload:'+ticket.upload_id,'name':'external_input'}
        native_operation_request(writer,'Load the independent external-input.csv as external_input; preserve every prior source.',['load_data'])
        author=authorize_existing_request(writer,permitted=('load_data',),
            files=[{'path':args['source'],'sha256':ticket.sha256}],
            proposed=[ToolCall('independent_input','load_data',args)])
        receipt,result=native_tool_receipt(writer,'registry','load_data',args)
        assert receipt and result['status']=='loaded' and len(author.requests)==1,result
        # Materialize the independent writer's actual new durable objects in
        # the live host; this grants no access to the active model request.
        before=loop.context.workspace._publication_source_identities()
        for name,identity in writer.context.workspace._publication_source_identities().items():
            if name in before:assert before[name]==identity
            else:assert loop.context.workspace._restore_persisted_snapshot(name)
        assert loop.context.workspace._restore_persisted_namespace_metadata()
        original,=[row for row in writer.context.analysis_state.tool_receipts if row['id']==receipt]
        return ticket,deepcopy(original),result
    return Context().run(ingest)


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
    with pytest.raises(ContractError) as refused:
        _reload_producer(route, {'source': str(tickets[0].path), 'name': 'm06_promo'})
    assert refused.value.code=='request_frame'
    assert _unchanged_state(loop, cfg) == before


@pytest.mark.parametrize('fault',['wrong_target','other_ticket'])
def test_selected_upload_guard_rejects_other_actual_ticket_target_pair(engine,tmp_path,fault):
    from data_agent.agent.publication.turns import bind_turn_owner
    from data_agent.session.uploads import guard_upload_object_replacement
    from data_agent.agent.publication.contracts import ContractError,digest
    import hashlib
    loop,cfg,frame,candidate,tickets=binding_case(engine,tmp_path,upload_count=2)
    select_binding(loop,candidate,['m06_promo','other'])
    before=_unchanged_state(loop,cfg)
    ticket=tickets[1] if fault=='other_ticket' else tickets[0]
    target='m06_promo' if fault=='other_ticket' else 'other'
    raw=ticket.path.read_bytes()
    assert ticket.sha256=='sha256:'+hashlib.sha256(raw).hexdigest()
    with bind_turn_owner(loop,frame),pytest.raises(ContractError) as rejected:
        guard_upload_object_replacement(loop.context,tool_name='reload_data',
            arguments={'source':'upload:'+ticket.upload_id,'name':target},frame=frame,
            input_file={'path':str(ticket.path),'source_id':digest(str(ticket.path.resolve())),
                        'sha256':ticket.sha256,'size':len(raw)})
    assert rejected.value.code=='upload_object_target'
    assert _unchanged_state(loop,cfg)==before
    (tmp_path/'actual-source-guard.json').write_text(json.dumps(rejected.value.as_tool_error(phase='admission'),ensure_ascii=False,indent=2),encoding='utf8')


def test_real_reload_receipt_consumes_choice_before_the_original_business_replacement(engine, tmp_path):
    from data_agent.agent.publication.contracts import digest
    from data_agent.agent.operation_effects import resolve_operation_effect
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


def _original_dispatches(loop):
    """Actual immutable receipt/dispatch originals, not a task cursor."""
    from data_agent.config import get_config
    from tests.support.publication_inputs import verified_dispatch_original
    root=get_config().sessions_resolved/loop.session_id
    result={}
    for receipt in loop.context.analysis_state.tool_receipts:
        if not receipt.get('execution_binding_ref'):continue
        verified_dispatch_original(loop,receipt)
        result[receipt['id']]={'receipt':deepcopy(receipt),'path':root/receipt['execution_binding_ref']['path'],
            'raw':(root/receipt['execution_binding_ref']['path']).read_bytes()}
    assert result
    return result


def _assert_dispatches_unchanged(loop,originals):
    for rid,original in originals.items():
        assert next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)==original['receipt']
        assert original['path'].read_bytes()==original['raw']


def _authorize_existing_business_input(loop, tool, arguments):
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_tool_receipt

    import hashlib
    from pathlib import Path
    scope=loop.context.workspace_scope
    owner=loop.context.analysis_state.active_business_requirement_id
    assert scope.phase=='idle' and not scope.allowed_datasets and owner
    files=[]
    if tool in {'load_data','reload_data'}:
        path=Path(arguments['source'])
        files=[{'path':str(path),'sha256':'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()}]
    authorize_existing_request(loop,permitted=('tool_search','continue_analysis',tool),files=files,
        sql_connections=[arguments['connection_string']] if tool=='load_sql' else [],proposed=[
            ToolCall('continue_original','continue_analysis',{'task_id':owner}),
            ToolCall('actual_input',tool,arguments)])
    rid,result=native_tool_receipt(loop,'automatic','continue_analysis',{'task_id':owner})
    assert rid and result['status']=='continued' and result['business_requirement_id']==owner
    assert loop.context.workspace_scope.phase=='execution'
    assert 'm06_promo' in loop.context.workspace_scope.allowed_datasets
    assert not hasattr(loop.context.analysis_state,'analysis_plan')


def _assert_completed_original_input_snapshot(loop, cfg, identity):
    """Keep synthesis raw denial; inspect the original owned durable snapshot."""
    import hashlib
    from data_agent.session.workspace import _read_persisted_snapshot
    state, ws = loop.context.analysis_state, loop.context.workspace
    assert loop.context.workspace_scope.phase=='execution'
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
def test_existing_business_input_success_or_real_failure_preserves_original_authority(engine, tmp_path, tool, route, failed_input):
    import sqlite3
    from data_agent.agent.operation_effects import resolve_operation_effect
    from tests.support.publication_runtime import native_tool_receipt, prepare_original_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    state = loop.context.analysis_state
    original_dispatches=_original_dispatches(loop)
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
    _authorize_existing_business_input(loop, tool, arguments)
    state=loop.context.analysis_state
    receipt_id, result = native_tool_receipt(loop, route, tool, arguments)
    assert _original_answers(loop, cfg) == originals
    if failed_input:
        expected_error = 'tool_execution_error' if tool=='load_sql' else 'data_load_error'
        assert not receipt_id and result['error_type']==expected_error
        _assert_dispatches_unchanged(loop,original_dispatches)
        assert loop.context.workspace._publication_source_identities() == original_identities
        _assert_completed_original_input_snapshot(loop, cfg, original_identities['m06_promo'])
        assert not any(r['tool_name']==tool and r.get('request_requirement_id')==current['id'] for r in state.tool_receipts)
    else:
        assert receipt_id and result['status']=='loaded' and result['dataset']==target
        assert read_original_frame(loop,target)['amount'].tolist() == [200]
        assert not hasattr(state,'analysis_plan')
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
    from tests.support.publication_runtime import prepare_original_request, kernel_request_frame
    from tests.support.execution_authorization import authorize_existing_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    source = cfg.workspace_resolved/'input-transaction.csv';source.write_bytes(b'amount\n200\n')
    prepare_original_request(loop, 'Continue the original business and reload m06_promo from '+source.name+' and retain every original answer.')
    _authorize_existing_business_input(loop, 'reload_data', {'source':str(source),'name':'m06_promo'})
    state=loop.context.analysis_state
    frame = kernel_request_frame(loop, ['reload_data'])
    external,external_receipt,external_result = _external_upload_input(loop, 300, 'external-input.csv')
    assert external_receipt['tool_name']=='load_data' and external_result['status']=='loaded'
    identities = deepcopy(loop.context.workspace._publication_source_identities())
    history = deepcopy(loop.context.analysis_state.regression_history)
    originals = _original_answers(loop, cfg)
    call = ToolCall('original_stale_input','reload_data',{'source':str(source),'name':'m06_promo'})
    events = loop._invoke_tool(call, 0, frame)
    assert [e['issue']['code'] for e in events if e['type']=='tool_issue']==['stale_request_source']
    assert loop.context.workspace._publication_source_identities()==identities
    assert loop.context.analysis_state.regression_history==history
    assert not any(r.get('tool_call_id')==call.id for r in loop.context.analysis_state.tool_receipts)
    assert _original_answers(loop, cfg)==originals
    assert external.path.read_bytes()==b'amount\n300\n' and first.path.read_bytes()==b'amount\n100\n'


def test_external_upload_during_input_is_retained_without_restoring_old_business_authority(engine, monkeypatch):
    from functools import wraps
    from contextvars import Context
    from io import BytesIO
    import hashlib
    import data_agent.tools.data_io as data_io
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.turns import current_turn_owner
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry
    from tests.support.publication_runtime import native_tool_receipt, prepare_original_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    originals = _original_answers(loop, cfg)
    source = cfg.workspace_resolved/'input-transaction.csv';source.write_bytes(b'amount\n200\n')
    prepare_original_request(loop, 'Continue the original business and reload m06_promo from '+source.name+' and retain every original answer.')
    _authorize_existing_business_input(loop, 'reload_data', {'source':str(source),'name':'m06_promo'})
    state=loop.context.analysis_state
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
        ticket,external_receipt,external_result = _external_upload_input(loop, 300, 'external-input.csv')
        external.append(ticket)
        record_bytes = ticket.record_path.read_bytes()
        record = json.loads(record_bytes)
        assert record['status']=='claimed' and record['sha256']==ticket.sha256
        assert external_receipt['tool_name']=='load_data' and external_result['status']=='loaded'
        assert ticket.sha256=='sha256:'+hashlib.sha256(ticket.path.read_bytes()).hexdigest()
        namespace = deepcopy(loop.context.workspace._publication_source_identities())
        name = external_result['dataset'];identity = namespace[name]
        assert external_receipt['data_identities'][name]==external_result['data_identity']==identity
        assert identity==loop.context.workspace._publication_data_identity(name)
        assert read_original_frame(loop,name)['amount'].tolist()==[300]
        assert loop.context.workspace.get(name) is None
        assert any(o.get('file_sha256')==ticket.sha256 for o in identity['source_origins'])
        parents = {n:i for n,i in namespace.items() if i['version_id'] in identity['parent_version_ids']}
        assert parents
        for parent in parents:
            assert read_original_frame(loop,parent)['amount'].tolist()==[300]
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
    assert read_original_frame(loop,external_name)['amount'].tolist()==[300]
    assert loop.context.workspace.get(external_name) is None
    assert all(p.read_bytes()==raw for p,raw in snapshots.items())
    assert read_original_frame(loop,'m06_promo')['amount'].tolist()==[100]
    assert not hasattr(loop.context.analysis_state,'analysis_plan')
    assert _original_answers(loop, cfg)==originals and first.path.read_bytes()==b'amount\n100\n'



def test_existing_business_real_persistence_failure_rolls_back_input_files_state_and_scope(engine, monkeypatch):
    from pathlib import Path
    from data_agent.utils import atomic_files
    from tests.support.publication_runtime import native_tool_receipt, prepare_original_request
    from tests.test_upload_object_binding import _single_business_upload, _single_business_publish
    loop, cfg = engine
    first = _single_business_upload(loop, 100, 'original-input.csv')
    _single_business_publish(loop, first, 100, initial=True)
    state = loop.context.analysis_state
    original_spec=deepcopy(state.analysis_spec)
    original_dispatches=_original_dispatches(loop)
    original_history = deepcopy(state.regression_history)
    original_scope = loop.context.workspace_scope
    original_identities = deepcopy(loop.context.workspace._publication_source_identities())
    originals = _original_answers(loop, cfg)
    source = cfg.workspace_resolved/'input-persistence.csv';source.write_bytes(b'amount\n200\n')
    current = prepare_original_request(loop, 'Continue the original business and reload m06_promo from '+source.name+'; keep the original source, plan and answers if persistence fails.')
    _authorize_existing_business_input(loop, 'reload_data', {'source':str(source),'name':'m06_promo'})
    state=loop.context.analysis_state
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
            assert not hasattr(state,'analysis_plan')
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
    assert not hasattr(state,'analysis_plan') and 'analysis_plan' not in persisted_state
    _assert_dispatches_unchanged(loop,original_dispatches)
    assert state.analysis_spec==persisted_state['analysis_spec']==original_spec
    assert state.regression_history==original_history
    assert loop.context.workspace_scope.phase==original_scope.phase
    assert not any(r['tool_name']=='reload_data' and r.get('request_requirement_id')==current['id']
                   for r in state.tool_receipts)
    assert _original_answers(loop, cfg)==originals and first.path.read_bytes()==b'amount\n100\n'
