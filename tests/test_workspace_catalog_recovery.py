"""UNAPPLIED bounded catalog-persistence qualification; not a numeric matrix."""
from copy import deepcopy
import hashlib
import inspect
import json

import pandas as pd
import pytest

from tests.test_shared_contract_normal_chains import engine
from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.session.workspace import Workspace, workspace


def _metadata(path):
    from data_agent.session.workspace_metadata import decode_workspace_metadata
    return decode_workspace_metadata(json.loads(path.read_bytes()))


def _persist_all(store, sid):
    for name in store.list_datasets():
        assert store.persist_dataset(sid, name)
    store.save_meta(sid)


def _restore_objects(sid, names):
    cold = Workspace()
    for name in names:
        assert cold.restore_persisted_snapshot(sid, name)
    return cold


def test_fresh_upload_narrow_autosave_known_catalog_reopens_and_rechecks_history(engine, tmp_path, monkeypatch):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import _NativeProductModel, published_refs
    from tests.support.slice3_publication import _joint_http_answer
    _, cfg = engine
    sid = 'catalog_fresh_recovery'
    saves, restored = [], []
    original_save = Workspace.save_meta
    original_restore = Workspace.restore_persisted_namespace_metadata

    def observe_save(store, actual_sid, *args, **kwargs):
        bound = inspect.signature(original_save).bind(store, actual_sid, *args, **kwargs)
        bound.apply_defaults()
        value = original_save(store, actual_sid, *args, **kwargs)
        if actual_sid == sid:
            datasets, state = _metadata(cfg.sessions_resolved / sid / 'workspace_meta.json')
            saves.append({'names': bound.arguments['dataset_names'], 'all_names': list(store.list_datasets()),
                'known': state is not None and state['lineage_known'], 'persisted': deepcopy(state),
                'actual_ram_known': store._lineage_known,
                'actual_lineage': deepcopy(store._derived_lineage), 'actual_log': deepcopy(store._transform_log)})
        return value

    def observe_restore(store, actual_sid):
        value = original_restore(store, actual_sid)
        if actual_sid == sid:
            restored.append((store, value))
        return value

    monkeypatch.setattr(Workspace, 'save_meta', observe_save)
    monkeypatch.setattr(Workspace, 'restore_persisted_namespace_metadata', observe_restore)
    content = '加载附件将其命名为orders；计算真实记录数，并列出当前允许范围的完整字段目录和变换历史。'
    specs = [{'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}}]
    specs += [{'kind': 'table', 'scope': {'datasets': [], 'parameters': {
        'catalog_scope': 'current_visible', 'catalog_output': output}}} for output in ('datasets', 'transform_history')]
    # Capture the authorized metadata before the factual task completes; this
    # does not force the later synthesis window to grant raw/metadata reads.
    args = {'name': 'orders', 'record_count': True}
    # The original full visible catalog includes this same upload's raw and
    # analysis objects. Select both through the existing public business call;
    # the numerical method below still reads only orders, never raw values.
    business_sources = ['orders','orders__raw']
    precalls=[('start_analysis',{'datasets':business_sources}),('list_data',{})]
    selection=[{'kind':'claim','tool':'describe_dataset','dataset':'orders'},
        {'kind':'claim','tool':'list_data','parameters':{'catalog_scope':'current_visible','catalog_output':'datasets'}},
        {'kind':'claim','tool':'list_data','parameters':{'catalog_scope':'current_visible','catalog_output':'transform_history'}}]
    main = _NativeProductModel(content, 'orders', 'describe_dataset', args, specs, precalls,product_filters=selection)
    class CatalogAuthor(_NativeProductModel):
        def chat(self,messages,system='',tools=None,**kwargs):
            from tests.support.execution_authorization import is_authorization_request
            response=super().chat(messages,system=system,tools=tools,**kwargs)
            if is_authorization_request(tools):
                original=json.loads(messages[-1]['content'])
                upload,=original['current_uploads']['uploads']
                assert upload['filename']=='orders.csv'
                call,=response.tool_calls
                permission=call.arguments['business_scope']
                permission['sources'].append({'source_ref':'upload:'+upload['upload_id'],
                    'operations':list(permission['operations']),'fields':None,'row_scope':None,'allow_derived':True})
                call.raw_arguments=json.dumps(call.arguments,ensure_ascii=False)
            return response
    auxiliary = CatalogAuthor(content, 'orders', 'describe_dataset', args, specs, precalls)
    loop, answer = _joint_http_answer(engine, tmp_path, main, ['orders'],
        [pd.DataFrame({'amount': [1, 2]})], sid, auxiliary_client=auxiliary)
    assert not main.audit_requests and len(auxiliary.audit_requests) == 1 and main is not auxiliary
    assert saves and saves[0]['known']  # Actual fresh ingestion starts known.
    # This one-step factual task is complete before its final auto-save, so
    # synthesis correctly does not write metadata. The genuine unchanged
    # narrow _auto_save obligation is tested below in BOTH real scoped-derive
    # components before their derive, under an actual in-progress host task.
    upload_contexts = [m['content'] for m in loop.messages if m.get('role') == 'system'
        and '<uploaded_data_context>' in m.get('content', '')]
    assert len(upload_contexts) == 1
    assert "orders.csv" in upload_contexts[0] and "Their contents have not been read or loaded" in upload_contexts[0]
    assert 'sha256:' + hashlib.sha256(pd.DataFrame({'amount': [1, 2]}).to_csv(index=False).encode('utf8')).hexdigest() in upload_contexts[0]
    actual_catalogs = [c for c in answer['source_snapshot']['claims']
        if c['target'].get('tool') == 'list_data' and isinstance(c['value'], dict)]
    assert len(actual_catalogs) == 1 and set(actual_catalogs[0]['value']) == set(business_sources)
    root = next(req for req in loop.context.analysis_state.answer_requirements if req.get('request_root'))
    assert set(root['source_data_identities']) == set(business_sources)
    from tests.support.publication_inputs import verified_dispatch_original
    receipt,=[r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
    dispatch,_=verified_dispatch_original(loop,receipt)
    assert set(dispatch['input_data_identities'])=={'orders'}
    path = cfg.sessions_resolved / sid / 'workspace_meta.json'
    datasets, expected = _metadata(path)
    assert expected['lineage_known'] and len(datasets) >= 2 and expected['lineage'] and expected['transform_log']
    assert root['source_data_identities']=={name:expected['data_identities'][name] for name in business_sources}
    assert expected['data_identities']['orders']['parent_version_ids'] == [expected['data_identities']['orders__raw']['version_id']]
    assert expected['data_identities']['orders']['source_origins'] == expected['data_identities']['orders__raw']['source_origins']
    assert any(c['target'].get('statistic') == 'rows' and c['value'] == 2 for c in answer['source_snapshot']['claims'])
    ids = {c['id'] for c in answer['source_snapshot']['claims']
        if c['basis_refs'][0]['tool_name'] == 'list_data'} & set(published_refs(answer, 'claim'))
    assert ids
    original_message = next(m for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))
    body_before = read_answer(sid, original_message['answer_ref'])['body']
    originals = list((cfg.sessions_resolved / sid / 'analyses').glob('answer_*.json'))
    markdown = list((cfg.sessions_resolved / sid / 'reports').glob('*.md'))
    assert markdown and any(body_before in p.read_text('utf8') for p in markdown)
    immutable = {p: p.read_bytes() for p in originals + markdown}
    calls = list(main.calls)
    manager = AgentManager(client_factory=lambda **kw: main, auxiliary_client_factory=lambda: auxiliary)
    app = create_app()
    app.config['agent_manager'] = manager
    with app.test_client() as http:
        cold_view = http.get('/api/sessions/' + sid + '/trust').get_json()
    assert manager.get(sid) is None and main.calls == calls  # Read-only consumer cannot create a Loop.
    assert ids <= {c['id'] for c in cold_view['workbench']['verified_conclusions']}
    cold_loop = manager.get_or_create(sid)  # Actual supported Manager cold owner.
    assert cold_loop is not loop and cold_loop.context is not loop.context and main.calls == calls
    assert restored and restored[-1][1] is True
    store = restored[-1][0]  # Transparent observation of the real restored owner, not an injected workspace.
    assert store._lineage_known and store._derived_lineage == expected['lineage']
    assert store.get_transform_log() == expected['transform_log']
    assert {n: store.get_data_identity(n) for n in datasets} == expected['data_identities']
    receipt = next(r for r in cold_loop.context.analysis_state.tool_receipts if r['tool_name'] == 'list_data')
    assert receipt['catalog_binding']['scope']['phase'] == 'execution'  # Actual fresh pre-analysis capture, no scope injection.
    from data_agent.tools.result_reference import load_result_reference
    from data_agent.agent.publication.products import read_products
    with use_agent_context(cold_loop.context):
        payload, binding = load_result_reference(receipt['detail_ref']['path'], expected_receipt_id=receipt['id'])
    assert binding['receipt_id'] == receipt['id'] and payload['datasets']['orders']['rows'] == 2
    # Real host-side mutation of catalog history with unchanged frame identities.
    # This is a fault at the currentness boundary, not a model raw-data grant.
    before_ids = deepcopy(expected['data_identities'])
    store.log_transform('orders', 'new_real_catalog_history', 'orders')
    store.save_meta(sid)
    assert {n: store.get_data_identity(n) for n in datasets} == before_ids
    with use_agent_context(cold_loop.context):
        with pytest.raises(ValueError, match='目录快照或当前授权可见对象已变化'):
            load_result_reference(receipt['detail_ref']['path'], expected_receipt_id=receipt['id'])
    with app.test_client() as http:
        changed = http.get('/api/sessions/' + sid + '/trust').get_json()
    assert not ids & {c['id'] for c in changed['workbench']['verified_conclusions']}
    cold_manager = AgentManager(client_factory=lambda **kw: main, auxiliary_client_factory=lambda: auxiliary)
    app.config['agent_manager'] = cold_manager
    # No same-session live context: original consumer must restore/recheck the
    # actual changed asset and reach the catalog freshness guard, not an early error.
    from data_agent.agent.context import get_current_context
    current = get_current_context()
    assert current is None or current.session_id != sid
    with pytest.raises(ValueError, match='目录快照或当前授权可见对象已变化'):
        read_products(cold_loop.context.analysis_state, receipt)
    with app.test_client() as http:
        changed_cold = http.get('/api/sessions/' + sid + '/trust').get_json()
    assert cold_manager.get(sid) is None and main.calls == calls
    assert not ids & {c['id'] for c in changed_cold['workbench']['verified_conclusions']}
    # Compatibility fixture: real old flat metadata retains dataset originals
    # but has no persisted graph. Unknown must not hide the historical AA or
    # invalidate independent current row arithmetic.
    from data_agent.agent.publication.contracts import ContractError
    current_datasets, _ = _metadata(path)
    path.write_text(json.dumps(current_datasets, ensure_ascii=False), 'utf8')
    with pytest.raises(ContractError) as unavailable:
        read_products(cold_loop.context.analysis_state, receipt)
    assert unavailable.value.code == 'product_currentness_unknown'
    with app.test_client() as http:
        old_flat = http.get('/api/sessions/' + sid + '/trust').get_json()
    assert not ids & {c['id'] for c in old_flat['workbench']['verified_conclusions']}
    assert ids <= {c['id'] for c in old_flat['workbench']['pending_findings'] if c['status'] == 'unassessed'}
    rows = {c['id'] for c in answer['source_snapshot']['claims']
        if c['target'].get('statistic') == 'rows' and c['target'].get('tool') == 'describe_dataset'}
    assert rows and rows <= {c['id'] for c in old_flat['workbench']['verified_conclusions']}
    assert read_answer(sid, original_message['answer_ref'])['body'] == body_before
    assert all(p.read_bytes() == raw for p, raw in immutable.items())
    (tmp_path / 'catalog-recovery-currentness.json').write_text(json.dumps({
        'saved_known_namespace': expected, 'saves': saves, 'cold': cold_view, 'changed': changed,
        'changed_cold': changed_cold, 'old_flat': old_flat,
        'claim_ids': sorted(ids), 'Provider': 0}, ensure_ascii=False, indent=2), 'utf8')


@pytest.mark.parametrize('multi', [False, True])
def test_scoped_real_derive_keeps_complete_namespace_known(engine, tmp_path, monkeypatch, multi):
    _, cfg = engine
    from data_agent.agent.loop import AgentLoop
    sid = 'catalog_scoped_derive'
    saves, actual_owners = [], []
    original_save = Workspace.save_meta
    def observe_save(store, actual_sid, *args, **kwargs):
        bound = inspect.signature(original_save).bind(store, actual_sid, *args, **kwargs)
        bound.apply_defaults()
        value = original_save(store, actual_sid, *args, **kwargs)
        if actual_sid == sid:
            _, state = _metadata(cfg.sessions_resolved / sid / 'workspace_meta.json')
            actual_owners.append(store)  # Observe the actual owner, never inject a context/store.
            saves.append({'names': bound.arguments['dataset_names'], 'all_names': list(store.list_datasets()),
                'known': state is not None and state['lineage_known'], 'persisted': deepcopy(state),
                'actual_ram_known': store._lineage_known,
                'actual_lineage': deepcopy(store._derived_lineage), 'actual_log': deepcopy(store._transform_log)})
        return value
    monkeypatch.setattr(Workspace, 'save_meta', observe_save)
    frame = pd.DataFrame({'row':[1,2],'amount': [1, 2]})
    # Construct the independent complete host input before binding the live
    # controller. Idle model scope cannot create this baseline namespace.
    store = Workspace()
    store.add('left', frame)
    store.add('hidden', pd.DataFrame({'secret': [17]}))
    if multi:
        store.add('right', pd.DataFrame({'row':[1,2],'amount': [3, 4]}))
    _persist_all(store, sid)
    from contextvars import Context
    loop = Context().run(AgentLoop,client=object(),session_id=sid)
    Context().run(loop._restore_workspace)
    saves.clear()
    actual_owners.clear()
    path = cfg.sessions_resolved / sid / 'workspace_meta.json'
    old_datasets, old = _metadata(path)
    from tests.support.publication_runtime import native_operation_request,native_tool_receipt
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.tools.registry import EXECUTION_DOMAINS
    from data_agent.llm.client import ToolCall
    names=['left','right'] if multi else ['left']
    args=({'name':'left','operation':'merge','other_name':'right','merge_on':'row','save_as':'merged'} if multi
          else {'name':'left','operation':'filter','condition':'row >= 1','save_as':'child'})
    with use_agent_context(loop.context):
        native_operation_request(loop,'Use only the selected parent objects; retain hidden objects without exposing them.',[])
        authorize_existing_request(loop,permitted='all',proposed=[ToolCall('actual_transform','transform_data',args)],
            business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':sorted(set(EXECUTION_DOMAINS.values())),'fields':None,'row_scope':None,'allow_derived':True} for _source_name in names],
        'operations':sorted(set(EXECUTION_DOMAINS.values())),
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]})
        from data_agent.agent.execution_authorization import require_tool_permission
        require_tool_permission(loop,'transform_data',args)
    with use_agent_context(loop.context) as ctx:
        ctx.refresh_workspace_scope()
        assert ctx.workspace_scope.phase == 'execution' and workspace.get('hidden') is None
        assert set(ctx.workspace_scope.allowed_datasets) == set(['left', 'right'] if multi else ['left'])
        loop._auto_save()  # Actual unchanged narrow host checkpoint before any derive.
        assert actual_owners and all(owner is actual_owners[0] for owner in actual_owners)
        store = actual_owners[0]
        narrow = [s for s in saves if s['names'] is not None and set(s['names']) < set(s['all_names'])]
        assert narrow and all(s['known'] and s['actual_ram_known'] for s in narrow)
        assert all(s['persisted']['lineage'] == s['actual_lineage']
            and s['persisted']['transform_log'] == s['actual_log'] for s in narrow)
        unchanged_datasets, unchanged_state = _metadata(path)
        assert unchanged_datasets == old_datasets and unchanged_state == old
        assert actual_owners[-1] is store and store is actual_owners[0]
        rid,result=native_tool_receipt(loop,'registry','transform_data',args)
        assert rid and not result.get('error'),result
        if multi:
            rid,result=native_tool_receipt(loop,'registry','derive_field',{'name':'merged','field_name':'amount_sum','expression':'amount_x + amount_y'})
            assert rid and not result.get('error'),result
        child='merged_amount_sum' if multi else 'child'
        require_tool_permission(loop,'preview_data',{'name':child,'n':2})
        visible=workspace.list_datasets()
        assert child in visible and 'hidden' not in visible
        if multi:assert workspace.get(child)['amount_sum'].tolist()==[4,6]
    saved, state = _metadata(path)
    assert state['lineage_known'] and set(saved) == set(old_datasets)|({'merged','merged_amount_sum'} if multi else {'child'})
    assert state['lineage'] == store._derived_lineage and state['transform_log'] == store.get_transform_log()
    assert saved['hidden'] == old_datasets['hidden'] and state['data_identities']['hidden'] == old['data_identities']['hidden']
    cold = _restore_objects(sid, saved)
    assert cold.restore_persisted_namespace_metadata(sid)
    assert cold._derived_lineage == state['lineage'] and cold.get_transform_log() == state['transform_log']
    pd.testing.assert_frame_equal(cold.get(child),store.get(child))


@pytest.mark.parametrize('fault', ['metadata', 'derive'])
def test_hidden_ram_mutation_does_not_leak_through_real_scoped_save(engine, tmp_path, monkeypatch, fault):
    _, cfg = engine
    sid = 'catalog_hidden_mutation'
    store = Workspace()
    store.add('bound', pd.DataFrame({'amount': [1, 2]}))
    store.add('hidden', pd.DataFrame({'secret': [17]}))
    _persist_all(store, sid)
    path = cfg.sessions_resolved / sid / 'workspace_meta.json'
    before_datasets, before = _metadata(path)
    snapshots = {p: p.read_bytes() for p in (path.parent / 'data').glob('*') if p.is_file()}
    from tests.support.scoped_context import scoped_context
    with scoped_context(AgentContext(session_id=sid,workspace=store),datasets=['bound']) as ctx:
        assert workspace.get('hidden') is None
        # An actual privileged-owner fault, after scope exists; not an early denied proposal.
        if fault == 'metadata':
            store.set_metadata('hidden', 'context', 'NEVER_PERSIST_NEW_HIDDEN_DETAIL')
            assert store.get_metadata('hidden', 'context') == 'NEVER_PERSIST_NEW_HIDDEN_DETAIL'
        else:
            assert not store.derive('hidden', 'NEVER_PERSIST_HIDDEN_CHILD', store.get('hidden'), 'NEVER_PERSIST_NEW_HIDDEN_DETAIL').startswith('Error:')
            assert 'NEVER_PERSIST_HIDDEN_CHILD' in store._derived_lineage
        workspace.save_meta(sid)  # Actual facade computes permitted_names and partial writer.
        assert 'hidden' not in workspace.list_datasets() and workspace.get('hidden') is None
    after_datasets, state = _metadata(path)
    assert state is not None and state['lineage_known'] is False
    assert after_datasets == before_datasets
    assert state['lineage'] == before['lineage'] and state['transform_log'] == before['transform_log']
    assert state['data_identities'] == before['data_identities']
    assert b'NEVER_PERSIST' not in path.read_bytes()
    assert all(p.read_bytes() == raw for p, raw in snapshots.items())
    cold = _restore_objects(sid, after_datasets)
    assert not cold.restore_persisted_namespace_metadata(sid)
    with pytest.raises(ValueError, match='workspace_lineage_unavailable'):
        cold.get_transform_log()


@pytest.mark.parametrize('mode', ['fresh_known_empty', 'legacy_empty', 'legacy_nonempty', 'unknown'])
def test_old_flat_or_unknown_is_not_promoted_to_known_empty(engine, mode):
    from data_agent.session.workspace_metadata import encode_workspace_metadata
    _, cfg = engine
    sid = 'catalog_old_' + mode
    store = Workspace()
    if mode in {'legacy_nonempty', 'unknown'}:
        store.add('bound', pd.DataFrame({'amount': [1, 2]}))
        assert not store.derive('bound', 'child', store.get('bound'), 'original child').startswith('Error:')
    _persist_all(store, sid)
    path = cfg.sessions_resolved / sid / 'workspace_meta.json'
    datasets, original = _metadata(path)
    if mode.startswith('legacy_'):
        path.write_text(json.dumps(datasets, ensure_ascii=False), 'utf8')  # Actual old flat format, no invented graph.
    elif mode == 'unknown':
        path.write_text(json.dumps(encode_workspace_metadata(datasets, original['lineage'], original['transform_log'],
            lineage_known=False, data_identities=original['data_identities']), ensure_ascii=False), 'utf8')
    cold = _restore_objects(sid, datasets)
    known = cold.restore_persisted_namespace_metadata(sid)
    assert known == (mode == 'fresh_known_empty')
    if known:
        assert cold.get_transform_log() == [] and cold._derived_lineage == {}
    else:
        with pytest.raises(ValueError, match='workspace_lineage_unavailable'):
            cold.get_transform_log()
        cold.save_meta(sid)
        after, state = _metadata(path)
        assert after == datasets and (state is None or state['lineage_known'] is False)
        if mode == 'unknown':
            assert state['lineage'] == original['lineage'] and state['transform_log'] == original['transform_log']


@pytest.mark.parametrize('fault,code', [('digest', 'workspace_metadata_digest'),
    ('wrong_known_ids', 'workspace_metadata_versions'), ('version', 'workspace_metadata_schema')])
def test_actual_metadata_codec_rejects_corruption_at_its_owner(engine, fault, code):
    from data_agent.session.workspace_metadata import decode_workspace_metadata
    _, cfg = engine
    sid = 'catalog_codec'
    store = Workspace()
    store.add('bound', pd.DataFrame({'amount': [1, 2]}))
    store.derive('bound', 'child', store.get('bound'), 'original child')
    _persist_all(store, sid)
    path = cfg.sessions_resolved / sid / 'workspace_meta.json'
    value = json.loads(path.read_bytes())
    assert decode_workspace_metadata(value)[1]['lineage_known'] is True
    if fault == 'digest':
        value['snapshot_sha256'] = 'sha256:' + '0' * 64
    else:
        if fault == 'version':
            value['schema'] = 'workspace_snapshot.v999'
        else:
            value['workspace_state']['data_identities']['bound']['version_id'] += '_foreign'
        body = {k: value[k] for k in ('schema', 'datasets', 'workspace_state')}
        value['snapshot_sha256'] = 'sha256:' + hashlib.sha256(json.dumps(body, sort_keys=True,
            ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf8')).hexdigest()
    with pytest.raises(ValueError, match=code):
        decode_workspace_metadata(value)


def test_reserved_looking_old_aliases_remain_datasets_not_envelope_markers(engine):
    from data_agent.session.workspace_metadata import decode_workspace_metadata
    _, cfg = engine
    sid = 'catalog_reserved'
    store = Workspace()
    names = ['schema', 'datasets', 'workspace_state', 'snapshot_sha256']
    for name in names:
        store.add(name, pd.DataFrame({'amount': [1, 2]}))
    _persist_all(store, sid)
    datasets, known = _metadata(cfg.sessions_resolved / sid / 'workspace_meta.json')
    assert set(datasets) == set(names) and known['lineage_known']
    assert decode_workspace_metadata(datasets) == (datasets, None)


def test_actual_restore_failure_rolls_back_namespace_and_availability(engine, monkeypatch):
    _, cfg = engine
    sid = 'catalog_restore_rollback'
    producer = Workspace()
    producer.add('bound', pd.DataFrame({'amount': [1, 2]}))
    _persist_all(producer, sid)
    root = cfg.sessions_resolved / sid
    originals = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    cold = Workspace()
    before = deepcopy((cold._metadata, cold._derived_lineage, cold._transform_log, cold._lineage_known))
    hit = []
    original_set = Workspace.set_metadata

    def fail_after_actual_identity(store, name, key, value):
        result = original_set(store, name, key, value)
        # add() first assigns a provisional identity while still known-empty.
        # Inject only at the later actual persisted-identity assignment, after
        # restore_persisted_snapshot marks its partial namespace unavailable.
        if store is cold and key == 'data_identity' and store._lineage_known is False:
            hit.append((name, deepcopy(value)))
            assert store._datasets and store._lineage_known is False
            raise RuntimeError('actual_restore_identity_fault')
        return result

    monkeypatch.setattr(Workspace, 'set_metadata', fail_after_actual_identity)
    with pytest.raises(RuntimeError, match='actual_restore_identity_fault'):
        cold.restore_persisted_snapshot(sid, 'bound')
    assert len(hit) == 1 and hit[0][1] == producer.get_data_identity('bound')
    assert not cold._datasets
    assert (cold._metadata, cold._derived_lineage, cold._transform_log, cold._lineage_known) == before
    assert all(p.read_bytes() == raw for p, raw in originals.items())
