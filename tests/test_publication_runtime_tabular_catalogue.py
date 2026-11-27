from data_agent.llm.client import ToolCall
from tests.support.source_units import unit_request as request,external_source_write
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_tool_receipt
"""Visible dataset catalogues, metadata, and namespace validation."""
from data_agent.agent import operation_effects
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer

import json
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    draft,
    published_refs,
    read_sse_events,
)
from tests.test_trusted_publication_semantics import engine, execute


def _list_catalog_fixture(loop):
    import pandas as pd
    from data_agent.session.workspace import Workspace
    frame = pd.DataFrame({f"c_{i:02d}": [i, i + 1] for i in range(12)})
    persist_original_data(loop,"catalog", frame)
    # Construct the original namespace as host-owned input before any request;
    # its metadata/history is data, not a model execution or permission grant.
    store=Workspace()
    for name in loop.context.workspace._publication_source_identities():
        assert store.restore_persisted_snapshot(loop.session_id,name)
    assert store.restore_persisted_namespace_metadata(loop.session_id)
    for i in range(12):
        assert not store.derive("catalog",f"derived_{i:02d}",frame,"fixture transformation "+str(i)).startswith('Error:')
    for name in store.list_datasets():assert store.persist_dataset(loop.session_id,name)
    store.save_meta(loop.session_id)
    loop._reset_turn_tracking()
    loop.context.workspace=store
    return frame


def test_list_data_full_columns_history_and_receipt_scope(engine):
    from data_agent.tools.registry import registry
    loop, _ = engine
    frame = _list_catalog_fixture(loop)
    rid, result = execute(loop, "list_data", {})
    assert isinstance(result, dict), result
    assert result["datasets"]["catalog"]["column_names"] == list(frame.columns)
    assert len(result["transform_history"]) == 12
    assert result["transform_history"][0] == {"from": "catalog", "op": "derive", "to": "derived_00"}
    assert result["transform_history"][-1]["to"] == "derived_11"
    receipt = loop.context.analysis_state.tool_receipts[-1]
    assert set(receipt["dataset_refs"]) == set(result["datasets"]) == set(receipt["data_identities"])
    from data_agent.agent.publication.native import resolve_native_products
    facts = resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
    assert {tuple(c["basis_refs"][0]["result_path"]) for c in facts} == {("datasets",), ("transform_history",)}
    assert all(c["target"]["business_product"]["kind"] == "table" for c in facts)
    assert facts[0]["basis_refs"][0]["data_identities"] == receipt["data_identities"]


@pytest.mark.parametrize("phase", ["idle", "execution", "error"])
def test_list_data_keeps_existing_visibility_and_never_leaks_hidden_parent(engine, phase):
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    loop, _ = engine
    _list_catalog_fixture(loop)
    persist_original_data(loop,"secret", pd.DataFrame({"secret_column": [999]}))
    scope = WorkspaceScopeSnapshot(phase=phase, session_id=loop.session_id, allowed_datasets=frozenset({"derived_11"}))
    prior=loop.context.workspace_scope
    loop._AgentLoop__context_operation('bind_dispatch',scope)
    try:
        # Independent component input; no model/C14 grant is inferred here.
        from data_agent.session.workspace import _catalog_result
        result = _catalog_result(loop.context.workspace.list_datasets(),loop.context.workspace.get_transform_log())
    finally:
        loop._AgentLoop__context_operation('bind_dispatch',prior)
    assert isinstance(result, dict), result
    expected = {"derived_11"} if phase == "execution" else set()
    assert set(result["datasets"]) == expected
    assert result["transform_history"] == []
    assert "secret" not in encode(result) and "catalog" not in encode(result)
    if expected:
        assert result["datasets"]["derived_11"]["derived_from"] is None
        assert "data_identity" not in result["datasets"]["derived_11"] and "metadata" not in result["datasets"]["derived_11"]


@pytest.mark.parametrize("fault", ["missing_column", "missing_history", "invented_rows", "extra_dataset", "old_version", "foreign_session"])
def test_list_data_receipt_rejects_incomplete_forged_or_stale_catalog(engine, fault):
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _list_catalog_fixture(loop)
    request(loop,"List the complete allowed catalogue, retaining original source versions.")
    rid,result=native_tool_receipt(loop,'registry','list_data',{})
    assert rid and isinstance(result,dict)
    if fault == "missing_column": result["datasets"]["catalog"]["column_names"].pop()
    elif fault == "missing_history": result["transform_history"].pop(0)
    elif fault == "invented_rows": result["datasets"]["catalog"]["rows"] = 999
    elif fault == "extra_dataset": result["datasets"]["invented"] = deepcopy(result["datasets"]["catalog"])
    from tests.test_r3_comparison_host_claims import _tamper
    _tamper(loop,engine[1],rid,result)
    if fault == "old_version": external_source_write(loop,"catalog", pd.DataFrame({"changed": [1]}))
    with pytest.raises((ValueError, OSError)):
        resolve_native_products(session_id="foreign" if fault == "foreign_session" else loop.session_id, receipt_id=rid)[0]


def test_list_data_existing_table_delivery_is_complete_and_explicit(engine):
    loop, _ = engine
    _list_catalog_fixture(loop)
    names = sorted(loop.context.workspace._publication_source_identities())
    specs = [{"kind": "table", "scope": {"datasets": names, "parameters": {"catalog_scope":"current_visible","catalog_output": key}}} for key in ("datasets", "transform_history")]
    request(loop, "列出当前授权数据集的全部字段和完整变换历史", specs)
    execute(loop, "list_data", {})
    snapshot = component_snapshot(loop)
    body, error = component_candidate(loop,snapshot=snapshot,sections=_component_json.loads(draft(snapshot)).get('sections', []))
    from tests.support.rendered_text import visible_text
    visible = visible_text(body)
    assert error is None
    assert all("c_" + str(i).zfill(2) in visible for i in range(12))
    assert all("derived_" + str(i).zfill(2) in visible for i in range(12))
    assert loop._accepted_answer["requirement_outcomes"][0]["status"] == "answered"
    assert len(snapshot.as_dict()["requirements"][0]["claim_ids"]) == 2


@pytest.mark.parametrize('scoped', [False, True])
def test_normal_app_list_data_sse_saved_refresh_and_exact_evidence(engine, scoped):
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response, ToolCall
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    origin, cfg = engine
    origin._reset_turn_tracking()
    names = ['catalog'] if scoped else ['catalog'] + [f'derived_{i:02d}' for i in range(12)]
    content = '列出指定数据集的全部字段和完整变换历史：' + ','.join(names)
    authorized_names=['catalog',*[f'derived_{i:02d}' for i in range(12)]]
    scope = {'datasets': names}
    specs = [{'kind': 'table', 'scope': dict(scope, parameters={'catalog_scope': 'current_visible', 'catalog_output': key})} for key in ('datasets', 'transform_history')]
    CatalogModel = _NativeProductModel
    model = CatalogModel(content, None, 'list_data', {}, specs)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = 's3_list_' + str(scoped)
    loop = manager.get_or_create(sid)
    with use_agent_context(loop.context):
        frame = _list_catalog_fixture(loop)
        persist_original_data(loop, 'secret', pd.DataFrame({'hidden_marker': [999]}))
        from tests.test_native_business_contracts import seed
        seed(loop,datasets=authorized_names)
    model.product_filters=[{'kind':'claim','tool':'list_data','parameters':{'catalog_output':key}} for key in ('datasets','transform_history')]
    model.authorization_scope = {'decision': 'allow', 'businesses': [], 'sources': [{'source_ref': _source_name, 'operations': ['reference'], 'fields': None, 'row_scope': None, 'allow_derived': True} for _source_name in authorized_names], 'operations': ['reference'], 'parameter_limits': [], 'files': [], 'method_limits': [], 'answer_refs': [], 'output_limits': []}
    app = app_with_manager(manager)
    with app.test_client() as http:
        response = http.post('/api/chat', json={'session_id': sid, 'message': content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        saved = load_session(sid)['messages'][-1]
        answer = read_answer(sid, saved['answer_ref'])
        assert answer['body'] == saved['content'] == ends[0]['reply_content']
        assert answer['requirement_outcomes'][0]['status'] == 'answered', answer
        from tests.support.rendered_text import visible_text
        visible = visible_text(answer['body'])
        assert 'c_11' in visible and 'hidden_marker' not in visible and ('secret' not in visible)
        req = next((r for r in answer['source_snapshot']['requirements'] if not r['withdrawn']))
        facts = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')}
        assert set(facts['datasets']) == {'catalog', *[f'derived_{i:02d}' for i in range(12)]}
        assert len(facts['transform_history']) == 12 and facts['transform_history'][0]['to'] == 'derived_00'
        refreshed = http.get('/api/sessions/' + sid).get_json()
        assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
    assert [n for n in model.calls if n != 'tool_search'] == ['list_data']
    receipt = next((r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'list_data'))
    assert not {'step_id', 'plan_id'}.intersection(receipt)
    assert receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    assert set(receipt['data_identities']) == set(facts['datasets'])


def test_list_data_empty_visible_scope_does_not_assert_empty_session(engine):
    from data_agent.tools.registry import registry
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    loop, _ = engine
    assert loop.context.workspace.exists("orders")
    with loop.context.bind_workspace_scope(WorkspaceScopeSnapshot(phase="execution", session_id=loop.session_id)):
        from data_agent.session.workspace import _catalog_result
        result = _catalog_result(loop.context.workspace.list_datasets(),loop.context.workspace.get_transform_log())
    assert result == {"scope": "current_visible_datasets", "datasets": {}, "transform_history": []}


def test_list_data_same_alias_in_other_session_cannot_leak_or_reuse_catalog(engine):
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _list_catalog_fixture(loop)
    rid, before = execute(loop, "list_data", {})
    loop._reset_turn_tracking()
    other = AgentLoop(client=object(), auxiliary_llm_client=_NativeProductModel('',None,None,{},[],authorization_permissions=('list_data',)), session_id="catalog_other_session")
    with use_agent_context(other.context):
        persist_original_data(other,'catalog',pd.DataFrame({'foreign_marker':[123]}))
        _,current=execute(other,'list_data',{})
        assert set(current["datasets"]) == {"catalog"} and current["datasets"]["catalog"]["column_names"] == ["foreign_marker"]
        with pytest.raises(ValueError):
            resolve_native_products(session_id=other.session_id, receipt_id=rid)[0]
    from contextvars import Context
    def original_catalog():
        with use_agent_context(loop.context):
            return execute(loop,'list_data',{})[1]
    current=Context().run(original_catalog)
    assert current==before


def test_list_data_host_rechecks_changed_history_without_changing_frame_version(engine):
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    _list_catalog_fixture(loop)
    rid, result = execute(loop, "list_data", {})
    loop.context.workspace.log_transform("catalog", "later_operation", "derived_00")
    loop.context.workspace.save_meta(loop.session_id)
    with pytest.raises(ValueError, match="目录"):
        resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]


def _catalog_metadata_specs():
    return [{"kind":"table","scope":{"datasets":[],"parameters":{"catalog_scope":"current_visible","catalog_output":key}}} for key in ("datasets","transform_history")]


def test_catalog_metadata_empty_formal_delivery_uses_session_scope(engine):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.session.history import load_session
    loop,cfg=engine
    request(loop,"列出当前授权可见数据",_catalog_metadata_specs())
    from tests.support.execution_authorization import authorize_existing_request
    authorize_existing_request(loop,proposed=[ToolCall('empty_selected_catalogue','list_data',{})],permitted=['list_data'],business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['reference'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in []],
        'operations':['reference'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]})
    rid,result=execute(loop,"list_data",{})
    assert result["datasets"]=={} and loop.context.workspace._publication_dataset_exists("orders")
    receipt=loop.context.analysis_state.tool_receipts[-1]
    assert receipt["catalog_binding"]["session_id"]==loop.session_id
    assert receipt["catalog_binding"]["scope_fingerprint"]==receipt["scope_fingerprint"]
    snapshot=component_snapshot(loop)
    host=snapshot.as_dict()
    parts=[dict(kind='claim',ref=claim['id']) for claim in host['claims']
        if claim['target'].get('tool')=='list_data' and claim['target']['business_product']['parameters']['catalog_output'] in {'datasets','transform_history'}]
    assert len(parts)==2
    body,error=component_candidate(loop,snapshot=snapshot,sections=[dict(
        requirement_ids=[row['id'] for row in host['requirements']],parts=parts)])
    assert error is None and "单位未知" not in body and "授权可见" in body
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    assert snapshot.as_dict()["data_identities"]=={}
    persist_component_answer(loop,{'role':'assistant'},body)
    from contextvars import Context
    from unittest.mock import patch
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.session.workspace import Workspace
    saved=load_session(loop.session_id)['messages'][-1]
    answer=read_answer(loop.session_id,saved['answer_ref'])
    original=(cfg.sessions_resolved/loop.session_id/saved['answer_ref']['path']).read_bytes()
    metadata=cfg.sessions_resolved/loop.session_id/'workspace_meta.json'
    namespace=metadata.read_bytes()
    expected={claim['id'] for claim in answer['source_snapshot']['claims']}
    assert expected and loop.context.workspace._publication_dataset_exists('orders')
    with patch.object(Workspace,'restore_persisted_snapshot',side_effect=AssertionError('An empty captured scope must not read hidden data')):
        cold=Context().run(lambda:build_view(read_answer(loop.session_id,saved['answer_ref']),'turn')[0])
    assert expected<={claim['id'] for claim in cold['claims']}
    assert metadata.read_bytes()==namespace
    assert (cfg.sessions_resolved/loop.session_id/saved['answer_ref']['path']).read_bytes()==original
    assert read_answer(loop.session_id,saved['answer_ref'])['body']==body
    assert all(c["scope"]["dataset"] is None and c["basis_refs"][0]["catalog_binding"] for c in snapshot.as_dict()["claims"])
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1]
    assert read_answer(loop.session_id,saved["answer_ref"])["body"]==body


@pytest.mark.parametrize("kind",["measurement","forecast","chart","fit","scenario"])
def test_catalog_metadata_cannot_replace_normal_data_identity(kind):
    from data_agent.agent.delivery_contracts import delivery_schema
    from jsonschema import Draft7Validator
    scope=_catalog_metadata_specs()[0]["scope"]
    if kind=="measurement":scope["quantity"]="rows"
    errors=list(Draft7Validator(delivery_schema()).iter_errors({"requirement_id":"rq","kind":kind,"label":"fake","scope":scope}))
    assert errors


@pytest.mark.parametrize("fault",["scope","session","digest","missing_binding","history"])
def test_catalog_metadata_rejects_tampered_scope_or_changed_namespace(engine,fault):
    import pandas as pd
    from data_agent.agent.publication.native import resolve_native_products
    loop,_=engine
    rid,_=execute(loop,"list_data",{})
    receipt=loop.context.analysis_state.tool_receipts[-1]
    if fault=="scope":receipt["catalog_binding"]["scope"]["allowed_datasets"]=["invented"]
    elif fault=="session":receipt["catalog_binding"]["session_id"]="foreign"
    elif fault=="digest":receipt["catalog_binding"]["snapshot_sha256"]="sha256:"+"0"*64
    elif fault=="missing_binding":receipt.pop("catalog_binding",None)
    else:
        loop.context.workspace.log_transform("orders","new_history","orders")
        loop.context.workspace.save_meta(loop.session_id)
    with pytest.raises((ValueError,OSError)):
        resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


def test_catalog_metadata_commit_rechecks_namespace_after_render(engine):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    import pandas as pd
    loop,_=engine;original='列出当前授权可见目录'
    model=_NativeProductModel(original,None,'list_data',{},[_catalog_metadata_specs()[0]],
        product_filters=[{'kind':'claim','tool':'list_data','parameters':{'catalog_output':'datasets'}}], authorization_permissions=('list_data',))
    def change_before_commit(loop,message,body):
        assert loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'
        identity=loop.context.workspace._publication_data_identity('orders')
        external_source_write(loop,'orders',pd.DataFrame({'x':[1]}))
        assert not loop.context.workspace._receipt_identity_matches('orders',identity)
    loop.client=loop.auxiliary_llm_client=model
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    assert len(records)==1,records
    record,=records
    assert record['error'],record
    assert record['before'].messages==record['after'].messages
    assert not loop.context.analysis_state.accepted_answers



def test_normal_app_catalog_metadata_empty_sse_refresh_evidence(engine):
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.llm.client import Response, ToolCall
    from scripts.testing.run_p7_browser_rehearsal import ScriptedClient
    origin, cfg = engine
    origin._reset_turn_tracking()
    content = '列出当前授权可见的数据集和全部变换历史'
    specs = _catalog_metadata_specs()
    EmptyCatalogModel = _NativeProductModel
    model = EmptyCatalogModel(content, None, 'list_data', {}, specs,
        product_filters=[{'kind':'claim','tool':'list_data','parameters':{'catalog_output':key}} for key in ('datasets','transform_history')],authorization_permissions=('list_data',))
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = 's3_empty_catalog_metadata'
    loop = manager.get_or_create(sid)
    app = app_with_manager(manager)
    with app.test_client() as http:
        response = http.post('/api/chat', json={'session_id': sid, 'message': content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        saved = load_session(sid)['messages'][-1]
        answer = read_answer(sid, saved['answer_ref'])
        assert answer['body'] == saved['content'] == ends[0]['reply_content']
        assert answer['requirement_outcomes'][0]['status'] == 'answered', answer
        facts = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in answer['source_snapshot']['claims']}
        assert facts == {'datasets': {}, 'transform_history': []} and answer['source_snapshot']['data_identities'] == {}
        assert '单位未知' not in answer['body'] and '授权可见' in answer['body']
        assert any((m.get('answer_ref') == saved['answer_ref'] for m in http.get('/api/sessions/' + sid).get_json()['messages']))
    assert [n for n in model.calls if n != 'tool_search'] == ['list_data']
    receipt = next((r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'list_data'))
    assert not {'step_id', 'plan_id'}.intersection(receipt)
    assert receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    assert receipt['data_identities'] == {} and receipt['catalog_binding']['session_id'] == sid
    from unittest.mock import patch
    from data_agent.session.workspace import Workspace, workspace
    from data_agent.session.workspace_metadata import decode_workspace_metadata
    from data_agent.agent.context import use_agent_context
    path = cfg.sessions_resolved / sid / 'workspace_meta.json'
    original_meta = path.read_bytes()
    objects, namespace = decode_workspace_metadata(json.loads(original_meta))
    assert objects == {} and namespace['lineage_known'] is True
    assert namespace['lineage'] == {} and namespace['transform_log'] == []
    cold = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app.config['agent_manager'] = cold
    calls = list(model.calls)
    with app.test_client() as http:
        current=http.get('/api/sessions/'+sid+'/replies/'+next(m['reply_id'] for m in reversed(load_session(sid)['messages']) if m.get('answer_ref'))+'/evidence').get_json()
    assert cold.get(sid) is None and model.calls == calls
    expected = {c['id'] for c in answer['source_snapshot']['claims']}
    assert expected and expected <= {c['id'] for c in current['claims']}
    restores = []
    actual_restore = Workspace.restore_persisted_namespace_metadata

    def observe_empty_restore(owner, actual_sid):
        result = actual_restore(owner, actual_sid)
        if actual_sid == sid:
            restores.append((result, owner._lineage_known, owner.get_transform_log() if result else None))
        return result
    with patch.object(Workspace, 'restore_persisted_namespace_metadata', observe_empty_restore):
        restored = cold.get_or_create(sid)
    assert restores == [(True, True, [])] and restored is not loop and (model.calls == calls)
    with use_agent_context(restored.context):
        assert workspace.get_transform_log() == []
    assert path.read_bytes() == original_meta and read_answer(sid, saved['answer_ref'])['body'] == answer['body']


def test_catalog_metadata_error_scope_cannot_authorize_empty_facts(engine):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.agent.publication.source_scope import validate_catalog_binding
    loop,_=engine
    rid,_=execute(loop,'list_data',{})
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    binding=deepcopy(receipt['catalog_binding'])
    binding['scope']['phase']='error'
    binding['scope_fingerprint']=WorkspaceScopeSnapshot(**binding['scope']).fingerprint
    # Test the scope owner itself, beyond the separate immutable-receipt guard.
    with pytest.raises(ValueError) as failure:validate_catalog_binding(binding,loop.session_id)
    assert failure.value.code=='catalog_scope'


def test_catalog_snapshot_sees_a_later_object_in_its_explicit_captured_scope(engine):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    import pandas as pd
    loop,_=engine
    # The input scope independently includes the as-yet absent target. Adding
    # an object outside the captured scope cannot falsify that old catalogue.
    loop._AgentLoop__context_operation('bind_dispatch',WorkspaceScopeSnapshot(
        phase='execution',session_id=loop.session_id,allowed_datasets=frozenset({'orders','new_visible'})))
    before=loop.context.workspace._publication_catalog_result()
    assert set(before['result']['datasets'])=={'orders'}
    external_source_write(loop,'new_visible',pd.DataFrame({'amount':[17]}))
    assert loop.context.workspace._restore_persisted_snapshot('new_visible')
    assert loop.context.workspace._restore_persisted_namespace_metadata()
    after=loop.context.workspace._publication_catalog_result(before['binding'])
    assert set(after['result']['datasets'])=={'orders','new_visible'}
    assert after['result']['datasets']['new_visible']['rows']==1
    assert after['binding']['snapshot_sha256']!=before['binding']['snapshot_sha256']


def test_catalog_metadata_replays_exact_scope_without_leaking_hidden_parent(engine):
    import pandas as pd
    from data_agent.agent.publication.native import resolve_native_products
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    loop,_=engine
    _list_catalog_fixture(loop)
    native_operation_request(loop,'只列出本轮获准derived_11的目录，不披露未选父源及其他对象。',['list_data'])
    authorize_existing_request(loop,proposed=[ToolCall('derived_selected_catalogue','list_data',{})],permitted=['list_data'],business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':['reference'],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['derived_11']],
        'operations':['reference'],
        'parameter_limits':[],
        'files':[],
        'method_limits':[],
        'answer_refs':[],
        'output_limits':[]})
    rid,result=execute(loop,"list_data",{})
    external_source_write(loop,"unrelated_hidden",pd.DataFrame({"secret":[1]}))
    claims=resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    assert claims[0]["value"]==result["datasets"]
    assert set(result["datasets"])=={"derived_11"} and result["datasets"]["derived_11"]["derived_from"] is None
    assert "unrelated_hidden" not in encode(claims)


def test_catalog_metadata_does_not_allow_empty_identity_for_other_tool(engine):
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    rid,_=execute(loop,"describe_dataset",{"name":"orders"})
    receipt=loop.context.analysis_state.tool_receipts[-1]
    receipt["data_identities"]={};receipt["dataset_refs"]=[]
    receipt["catalog_binding"]=loop.context.workspace._publication_catalog_result()["binding"]
    with pytest.raises(ValueError):load_receipt_result(session_id=loop.session_id,receipt_id=rid)


@pytest.mark.parametrize("scope",[{"datasets":[]},{"parameters":{"catalog_output":"datasets"},"datasets":[]},{"parameters":{"catalog_scope":"current_visible"},"datasets":[]}])
def test_catalog_metadata_required_table_scope_needs_explicit_selector_and_output(scope):
    from data_agent.agent.delivery_contracts import validate_business_scope
    with pytest.raises(ValueError):validate_business_scope(scope,required=True,metadata=True)
