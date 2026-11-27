"""Real diagnostic failures replayed across their actual host owners."""
from tests.support.publication_inputs import persist_original_data
from data_agent.agent.confirmation import runtime as confirmation_runtime
from tests.support.component_drafts import component_snapshot
from copy import deepcopy
from types import SimpleNamespace
import importlib.util
import json
from pathlib import Path

import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_shared_contract_normal_chains import engine as http_engine


def test_aggregate_result_rows_describe_the_child_not_the_original_source(engine):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.deliveries import catalogue, matches
    loop, _ = engine
    persist_original_data(loop,"orders", pd.DataFrame({"channel": ["all"] * 12, "amount": [10] * 12}))
    rid, result = execute(loop, "transform_data", {"name": "orders", "operation": "group_aggregate",
        "group_by": ["channel"], "aggregations": [{"column": "amount", "functions": ["sum"]}], "save_as": "totals"})
    claims = resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
    row = next(r for r in catalogue(claims) if r["quantity"] == "rows" and next(
        c for c in claims if c["id"] == r["id"])["basis_refs"][0]["result_path"] == ["rows"])
    original = {"id": "original_count", "kind": "measurement", "scope": {"datasets": ["orders"], "quantity": "rows"}}
    child = {"id": "child_count", "kind": "measurement", "scope": {"datasets": [result["dataset"]], "quantity": "rows"}}
    identity = loop.context.workspace._publication_data_identity
    assert not matches(original, row, {"orders": identity("orders")}, explicit=True)
    assert matches(child, row, {result["dataset"]: identity(result["dataset"])}, explicit=True)
    original_rid, _ = execute(loop, "describe_dataset", {"name": "orders"})
    original_claims = resolve_native_products(session_id=loop.session_id, receipt_id=original_rid)[0]
    source = next(c for c in original_claims if c["label"] == "记录数")
    assert source["value"] == 12
    source_row = next(r for r in catalogue(original_claims) if r["id"] == source["id"])
    assert matches(original, source_row, {"orders": identity("orders")}, explicit=True)
    component_snapshot(loop)  # HostSnapshot must accept the same subject proof.


def test_operation_identity_binding_does_not_require_a_model_data_read_grant(engine, monkeypatch):
    from data_agent.agent.operation_effects import capture_operation_binding
    loop, _ = engine
    identity = loop.context.workspace._publication_data_identity("orders")
    monkeypatch.setattr(loop.context.workspace, "get_data_identity", lambda _name: {})
    binding = capture_operation_binding(loop.context, "transform_data", {"name": "orders", "operation": "select", "columns": ["amount"]})
    assert binding["source_data_identities"] == {"orders": identity}
    # Capturing metadata cannot grant a data-plane read.
    assert loop.context.workspace.get_data_identity("orders") == {}


def test_tool_round_prose_is_private_in_history_and_grouped_export():
    from data_agent.session.public_messages import public_messages, assistant_replies
    private_arguments=json.dumps({'name':'orders','expression':'amount > 10',
        'code':'# UNSELECTED_CALL_Alice\nresult=150','outputs':[{'key':'total','kind':'measurement'}]})
    messages = [{"role": "user", "content": "Compute the original total"},
        {"role": "assistant", "content": "Internal plan and guard JSON", "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "transform_data", "arguments": private_arguments}}], "reply_id": "r1"},
        {"role": "tool", "tool_call_id": "t1", "content": "Internal receipt"},
        {"role": "assistant", "content": "This turn failed internally.", "reply_id": "r1"}]
    original = deepcopy(messages)
    public = public_messages(messages, "history")
    assert all("Internal plan" not in m.get("content", "") for m in public)
    call,=public[1]['tool_calls']
    assert call=={'id':'t1','type':'function','function':{'name':'transform_data'}}
    assert 'UNSELECTED_CALL_Alice' not in json.dumps(public)
    assert [r["content"] for r in assistant_replies(messages, "history")] == ["This turn failed internally."]
    assert messages == original


def test_failed_turn_keeps_original_details_without_sse_history_or_export_leak(engine, monkeypatch):
    from data_agent.web.blueprints.chat import _feed_events
    from data_agent.web.event_bus import EventQueue
    from data_agent.session.public_messages import public_messages, assistant_replies
    from data_agent.session.history import load_session
    import data_agent.web.blueprints.chat as chat
    from data_agent.llm.client import ToolCall
    loop, _ = engine
    monkeypatch.setattr(chat, "_token_usage", lambda loop: None)
    detail = '{"error_type":"delivery_business_change","error":"Internal guard details"}'
    arguments={'code':'# UNSELECTED_CALL_Alice\nresult=150','inputs':['orders'],
        'outputs':[{'key':'total','kind':'measurement'}]}
    call=ToolCall('failed-private-call','run_python',arguments)
    progress=loop._tool_progress_event(call,3)
    assert progress['tool_call_id']==call.id and progress['name']=='run_python' and progress['round']==3
    assert 'arguments' not in progress and call.arguments==arguments
    # A public adapter also projects its known progress fields; an internal
    # producer cannot turn an extra execution field into a new public contract.
    progress=dict(progress,arguments=arguments)
    eq = EventQueue()
    _feed_events(eq, loop, "failed_original", iter([progress,{"type": "error", "message": detail}]))
    wire = "".join(eq.iter())
    saved = load_session(loop.session_id)
    assert "Internal guard details" not in wire and '"status": "failed"' in wire
    assert 'UNSELECTED_CALL_Alice' not in wire and '"arguments"' not in wire and 'failed-private-call' in wire
    assert any(m.get("execution_error", {}).get("messages") == [detail] for m in saved["messages"])
    assert "Internal guard details" not in json.dumps(public_messages(saved["messages"], loop.session_id))
    assert "Internal guard details" not in json.dumps(assistant_replies(saved["messages"], loop.session_id))


def _script(name):
    path = Path(__file__).parents[1] / "scripts" / "testing" / name
    spec = importlib.util.spec_from_file_location("integrity_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_resolved_option_keeps_raw_protocol_and_projects_exact_question_label_and_description():
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.confirmation.models import ConfirmationOption
    from data_agent.session.public_messages import public_messages, assistant_replies
    raw = '{"dataset":"orders","costs":["coupon","channel"]}'
    record = SimpleNamespace(response=raw, question="确认扣哪些成本？", options=[
        ConfirmationOption(label="两种成本", value=raw, description="扣代金券及渠道成本")])
    loop = SimpleNamespace(session_id="projection", messages=[{"role":"user", "content":"计算净收益"},
        {"role":"assistant", "content":"内部执行散文", "tool_calls":[{"id":"c"}]}])
    susp = SimpleNamespace(confirmation_id="confirmation-exact", suspension_id="confirmation-exact", version=2, question=record.question)
    AgentLoop._append_confirmation_response(loop, susp, raw, record)
    before = deepcopy(loop.messages)
    projected = public_messages(loop.messages, "projection")
    assert projected[-1]["content"] == "确认扣哪些成本？\n两种成本：扣代金券及渠道成本"
    assert projected[-1]["is_confirmation_response"] is True
    assert raw in loop.messages[-1]["content"] and loop.messages == before
    assert assistant_replies(loop.messages, "projection") == []
    record.response = "另一个自由输入"
    AgentLoop._append_confirmation_response(loop, susp, record.response, record)
    assert public_messages(loop.messages, "projection")[-1]["content"].endswith("另一个自由输入")


def test_m06_diagnostic_preflight_does_not_require_a_legacy_supplement(tmp_path, monkeypatch):
    driver = _script("run_p08_http_matrix.py")
    freeze = {"source_commit": "head", "http_driver_digest": "driver", "batch_kind": "diagnostic", "call_cap": 20, "scenario_call_caps": {"M06": 20},
        "diagnostic_identity": {}, "source_snapshot": {"path": "candidate.zip", "sha256": "archive", "files": {}},
        "source_inventory": {}, "runtime_environment": {}, "execution_scope": ["M06"], "matrix": ["M01", "M02", "M03", "M04", "M05", "M06"],
        "diagnostic_selection": {"M06": 5}, "supplement_of": None, "fixtures": {},
        "operator_protocol": {"control_route": "combined_http_api_browser", "visual_checkpoint": "closed_ledger_stdin_v2", "service_port": 8912}}
    (tmp_path / "freeze.json").write_text(json.dumps(freeze), encoding="utf-8")
    (tmp_path / "sessions").mkdir()
    monkeypatch.setattr(driver.subprocess, "check_output", lambda *a, **k: "head")
    monkeypatch.setattr(driver, "_sha", lambda p: "archive" if p.name == "candidate.zip" else "driver")
    monkeypatch.setattr(driver, "_json", lambda *a: freeze)
    from scripts.testing.run_p08_real_matrix import diagnostic_call_caps
    launcher = SimpleNamespace(diagnostic_call_caps=diagnostic_call_caps, _diagnostic_identity=lambda p: {},
                               _source_inventory=lambda p: {}, _runtime_environment=lambda: {})
    monkeypatch.setattr(importlib.util, "spec_from_file_location", lambda *a: SimpleNamespace(loader=SimpleNamespace(exec_module=lambda m: None)))
    monkeypatch.setattr(importlib.util, "module_from_spec", lambda s: launcher)
    assert driver._preflight(tmp_path, tmp_path, "http://127.0.0.1:8912") == freeze


def test_serving_initializes_isolation_before_any_contract_config_read(tmp_path, monkeypatch):
    import builtins
    import hashlib
    import os
    from scripts.testing.run_regression import EVIDENCE_ENVIRONMENT_NAMES
    launcher = _script("run_p08_real_matrix.py")
    names = (*EVIDENCE_ENVIRONMENT_NAMES, "WORKSPACE_DIR", "SESSIONS_DIR",
        "DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED", "MAX_TOKENS",
        "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE", "GIT_OPTIONAL_LOCKS")
    for name in names:
        monkeypatch.setenv(name, os.environ.get(name, ""))
    run = tmp_path / "serving"
    run.mkdir()
    frozen = {"evidence_environment": launcher._configure_isolation(run)}
    (run / "workspace").mkdir()
    (run / "sessions").mkdir()
    (run / "freeze.json").write_text(json.dumps(frozen), encoding="utf-8")
    original_manifest = (run / "evidence-env.json").read_bytes()
    inherited = tmp_path / "unisolated"
    inherited.mkdir()
    for name in EVIDENCE_ENVIRONMENT_NAMES:
        path = inherited / name
        path.mkdir()
        monkeypatch.setenv(name, str(path))
    monkeypatch.setenv("WORKSPACE_DIR", str(inherited / "workspace"))
    monkeypatch.setenv("SESSIONS_DIR", str(inherited / "sessions"))
    monkeypatch.setenv("DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED", "1")
    monkeypatch.setattr(launcher, "_git_head", lambda p: "head")
    monkeypatch.setattr(launcher, "_diagnostic_identity", lambda p: {})
    events = []
    def observe(label):
        saved = json.loads((run / "evidence-env.json").read_text(encoding="utf-8"))
        assert len(saved) == len(EVIDENCE_ENVIRONMENT_NAMES) and set(saved) == set(EVIDENCE_ENVIRONMENT_NAMES)
        assert saved == frozen["evidence_environment"]["variables"]
        assert {name: os.environ[name] for name in EVIDENCE_ENVIRONMENT_NAMES} == saved
        paths = [Path(value) for value in saved.values()]
        assert len({path.resolve() for path in paths}) == len(EVIDENCE_ENVIRONMENT_NAMES)
        assert all(path.is_dir() and path.resolve().is_relative_to(run.resolve()) for path in paths)
        assert Path(os.environ["WORKSPACE_DIR"]) == run / "workspace"
        assert Path(os.environ["SESSIONS_DIR"]) == run / "sessions"
        assert os.environ["DATA_AGENT_REAL_PROVIDER_NETWORK_ENABLED"] == "0"
        assert (run / "evidence-env.json").read_bytes() == original_manifest
        assert frozen["evidence_environment"]["manifest_sha256"] == "sha256:" + hashlib.sha256(original_manifest).hexdigest()
        events.append(label)
    def get_config():
        observe("get_config")
        raise RuntimeError("checked first configuration read")
    config = SimpleNamespace(get_config=get_config)
    original_import = builtins.__import__
    def intercepted(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "data_agent.config" and level == 0:
            observe("config_import")
            return config
        return original_import(name, globals, locals, fromlist, level)
    monkeypatch.setattr(builtins, "__import__", intercepted)
    with pytest.raises(RuntimeError, match="checked first configuration read"):
        launcher._load_frozen_preflight(Path(__file__).parents[1], run, 20, 8912,
            diagnostic_turns={"M06": 5})
    assert events == ["config_import", "get_config"]
    assert not (run / "provider-calls.jsonl").exists() and not (run / "provider-requests").exists()
    assert not list((run / "sessions").iterdir())


def test_public_evidence_schema_exposes_executable_conditional_fields(engine):
    from jsonschema import Draft7Validator
    from data_agent.tools.registry import registry
    from data_agent.agent.evidence_contracts import MEASUREMENT_FIELDS
    validator = Draft7Validator(registry._tools["record_evidence_record"].parameters)
    ordinary = {"claim": "Original", "dataset": "orders", "method": "group_aggregate", "tool_calls": ["transform_data"],
        "result_summary": "Original receipt", "limitations": ["Descriptive"], "confidence": "high"}
    assert validator.is_valid({"record_json": ordinary})
    assert not validator.is_valid({"record_json": dict(ordinary, plan_id="current")})
    executable = {**ordinary, 'business_requirement_id':'current', 'sample_size':12,
        'measurements':[{k:'original' for k in MEASUREMENT_FIELDS}]}
    assert validator.is_valid({"record_json": executable})




@pytest.mark.parametrize("malformed_scope", [False, True, "persist_fail", "version_change"])
def test_current_upload_alias_and_original_requirement_share_one_transaction_identity(http_engine, malformed_scope, monkeypatch):
    import io,inspect
    from copy import deepcopy
    import pandas as pd
    from functools import wraps
    from tests.support.publication_runtime import _NativeProductModel
    from data_agent.tools.registry import registry
    from data_agent.agent.context import get_current_context
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    before=[];after=[];original=registry.get('start_analysis').func
    @wraps(original)
    def observed(*args,**kwargs):
        context=get_current_context();state=context.analysis_state
        before.append(deepcopy(state.to_dict()))
        if malformed_scope=='version_change':context.workspace.add('experiment',pd.DataFrame({'amount':[99,100]}))
        try:return original(*args,**kwargs)
        finally:after.append(deepcopy(state.to_dict()))
    monkeypatch.setattr(registry.get('start_analysis'),'func',observed)
    if malformed_scope=='persist_fail':
        save=AnalysisSessionState.save
        def failed_save(self,*args,**kwargs):
            if any(f.function=='_commit_business_change' for f in inspect.stack()):raise OSError('fixed original business persistence failure')
            return save(self,*args,**kwargs)
        monkeypatch.setattr(AnalysisSessionState,'save',failed_save)
    actions=[]
    if malformed_scope is True:
        actions.append(('start_analysis',{'datasets':['experiment'],'scope_resolutions':[{'parameters':{'detail':True}}]}))
    actions += [('start_analysis',{'datasets':['experiment']}),('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})]
    content='加载附件将其命名为experiment，报告当前真实记录数。'
    from data_agent.llm.client import ToolCall

    class AliasAuthor(_NativeProductModel):
        def chat(self, *args, **kwargs):
            response = super().chat(*args, **kwargs)
            if response.tool_calls and response.tool_calls[0].name == 'load_data':
                # One proposal names the ticket, alias registration and exact
                # calculation. The host still checks each after loading.
                for index, (name, params) in enumerate(self.actions):
                    self.calls.append(name)
                    response.tool_calls.append(ToolCall(f'after_load_{index}', name, params))
                self.actions.clear()
            return response

    model=AliasAuthor(content,'experiment',actions[-1][0],actions[-1][1],[],actions[:-1], authorization_permissions='all')
    manager=AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model)
    app=create_app();app.config['agent_manager']=manager;sid='exact_alias'
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'amount\n10\n20\n'),'M04-hyp-v1.csv')},content_type='multipart/form-data').get_json()
        model.ticket=ticket
        response=http.post('/api/chat',json={'session_id':sid,'message':content,'uploads':[ticket]})
        rows=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    state=manager.get(sid).context.analysis_state;saved=load_session(sid)
    assert len(before)==len(after)==1, (model.calls, [m['tool_issue'] for m in manager.get(sid).messages if m.get('tool_issue')])
    assert state.answer_requirements[0]['original_text']==content
    assert not state.answer_requirements[0].get('necessary_deliveries') and 'record_analysis_plan' not in model.calls
    if malformed_scope in {'persist_fail','version_change'}:
        # Loading is its own committed input transaction. The optional explicit
        # start must roll back to that actual prior state, including its owner.
        assert before==after
        receipts=state.tool_receipts
        assert not any(r['tool_name']=='start_analysis' for r in receipts)
        loaded,=[r for r in receipts if r['tool_name']=='load_data']
        root=state.answer_requirements[0]
        assert root['business_requirement_id']==before[0]['answer_requirements'][0]['business_requirement_id']
        assert root['source_data_identities']['experiment']==loaded['data_identities']['experiment']
        issues=[m['tool_issue'] for m in manager.get(sid).messages if m.get('tool_issue')]
        assert issues
        owner=next(m for m in reversed(saved['messages']) if m.get('answer_ref'))
        answer=read_answer(sid,owner['answer_ref'])
        published={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
        actual=[c for c in answer['source_snapshot']['claims'] if c['id'] in published and c['target'].get('statistic')=='rows']
        if malformed_scope=='persist_fail':
            # Ordinary authorized calculation remains valid without start.
            assert any(c['value']==2 for c in actual)
            assert answer['requirement_outcomes'][0]['status']=='answered'
        else:
            assert not actual and answer['requirement_outcomes'][0]['status']!='answered'
        assert [v['status'] for k,v in rows if k=='turn_end']==['completed']
        return
    assert state.answer_requirements[0]['business_scope']=={'datasets':['experiment']}
    assert state.active_business_requirement_id==state.answer_requirements[0]['id']
    assert all(m.get('content')!=content or m.get('request_id') for m in saved['messages'] if m.get('role')=='user')
    owner=next(m for m in reversed(saved['messages']) if m.get('answer_ref'))
    answer=read_answer(sid,owner['answer_ref'])
    assert [v['status'] for k,v in rows if k=='turn_end']==['completed'] and answer['body']==owner['content']
    assert any(c['value']==2 and c['target'].get('statistic')=='rows' for c in answer['source_snapshot']['claims'])
    if malformed_scope is True:
        issues=[m['tool_issue'] for m in manager.get(sid).messages if m.get('tool_issue')]
        assert any(i['code']=='invalid_tool_arguments' and i['recoverability']=='correct_proposal' for i in issues)
        assert model.calls.count('start_analysis')==2


@pytest.mark.parametrize("fault", [None, "sha", "revision", "origin", "source", "metric", "parameter", "old_request"])
def test_scope_resolution_retains_original_authority_and_is_atomic(engine, fault):
    from data_agent.agent.confirmation.models import ConfirmationRecord
    import hashlib
    from tests.test_necessary_scope import scope_request, answer, effective
    from tests.support.publication_runtime import native_operation_request
    from data_agent.agent.confirmation.runtime import confirmation_binding_is_current
    from data_agent.agent.confirmation.service import ConfirmationVersionConflict
    from data_agent.agent.publication.contracts import ContractError, digest, encode
    from data_agent.agent.request_requirements import necessary_scope_binding_version
    content = "Use orders amount in the original window; preserve the complete goal."
    scope = {"datasets": ["orders"], "metrics": ["amount"], "quantity": "rows", "parameters": {"period_a": "original"}}
    # The current owner is the real original request/business and record-only
    # scope card. The retired malformed-plan repair is not a source grant.
    loop, cfg, frame, proposal, signal = scope_request(engine, content=content,
        results=[{"meaning": content, "scope": deepcopy(scope)}])
    state = loop.context.analysis_state
    service = confirmation_runtime.confirmation_service(loop)
    store = service._store(loop.session_id)
    directory = cfg.sessions_resolved / loop.session_id
    def originals():
        return {p.relative_to(directory).as_posix(): p.read_bytes()
            for p in directory.rglob("*") if p.is_file()}
    original_signal = signal.necessary_scope
    malformed = deepcopy(proposal)
    malformed["results"][0]["scope"]["parameters"]["detail"] = True
    signal.necessary_scope = json.dumps(malformed)
    before = deepcopy(state.to_dict()); before_files = originals()
    with pytest.raises(ContractError) as rejected:
        confirmation_runtime.suspend_confirmation(loop, signal, turn_id="malformed_scope", frame=frame)
    assert rejected.value.code == "necessary_scope_proposal"
    assert state.to_dict() == before and originals() == before_files
    signal.necessary_scope = original_signal
    active = confirmation_runtime.suspend_confirmation(loop, signal, turn_id="original_scope", frame=frame)
    pending = store.read_only().records[active.confirmation_id]
    assert pending.source == "host_necessary_scope.v1" and pending.spec_version == "necessary_scope.v2"
    assert not any(r.get("confirmed_necessary_scope") for r in effective(loop))
    if fault == "revision":
        before = deepcopy(state.to_dict()); before_files = originals()
        with pytest.raises(ConfirmationVersionConflict):
            service.respond(session_id=loop.session_id, confirmation_id=active.confirmation_id,
                expected_version=active.version - 1, idempotency_key="old_scope_revision", answer="confirm_scope")
        assert state.to_dict() == before and originals() == before_files
    record = answer(loop, active, "confirm_scope")
    payload = record.resolution_params["necessary_scope"]
    binding = record.resolution_params["necessary_scope_binding"]
    identity = loop.context.workspace._publication_data_identity("orders")
    source_file = cfg.workspace_resolved / "inbox" / "scope-original.csv"
    source_sha = "sha256:" + hashlib.sha256(source_file.read_bytes()).hexdigest()
    assert binding["objects"] == {"orders": identity}
    assert any(origin.get("file_sha256") == source_sha for origin in identity["source_origins"])
    assert binding["proposal_sha256"] == digest(encode(payload))
    assert record.data_version == necessary_scope_binding_version(binding)
    assert payload["request_source"]["original_text"] == content
    assert payload["results"][0]["source"] == payload["request_source"]
    assert payload["results"][0]["scope"] == scope
    original = next(r for r in effective(loop) if r["id"] == payload["requirement_id"])
    assert original["business_requirement_id"] == payload["business_requirement_id"]
    assert original["confirmed_necessary_scope"]["confirmation_id"] == record.confirmation_id
    assert [d["scope"] for d in original["necessary_deliveries"]] == [scope]
    # Negative replay candidates are copies of the actual durable choice.
    # They cannot replace its original bytes or acquire authority from new hashes.
    # Detach primitive values through the record's own serialization contract.
    # The immutable record contains mappingproxy fields and is not deepcopyable.
    record_original = encode(record.to_dict())
    candidate_dict = json.loads(record_original)
    candidate_payload = candidate_dict["resolution_params"]["necessary_scope"]
    if fault == "sha": candidate_dict["resolution_params"]["necessary_scope_binding"]["proposal_sha256"] = "sha256:" + "0" * 64
    if fault == "revision": candidate_dict["version"] = record.version - 1
    if fault == "origin": candidate_payload["request_source"]["source_end"] -= 1
    if fault == "source": candidate_payload["results"][0]["scope"]["datasets"] = ["other"]
    if fault == "metric": candidate_payload["results"][0]["scope"]["metrics"] = []
    if fault == "parameter": candidate_payload["results"][0]["scope"]["parameters"] = {}
    candidate = record if fault is None else ConfirmationRecord.from_dict(candidate_dict)
    assert encode(record.to_dict()) == record_original
    if fault == "old_request": native_operation_request(loop, "Another request", ["ask_user_question"])
    before = deepcopy(state.to_dict()); before_files = originals()
    assert confirmation_binding_is_current(candidate, context=loop.context,
        scope=loop.context.workspace_scope) is (fault is None)
    assert state.to_dict() == before and originals() == before_files
    restored = store.read_only()
    assert restored.integrity_status == "ok" and restored.records[record.confirmation_id] == record
    assert encode(record.to_dict()) == record_original
    retained = next(r for r in effective(loop) if r["id"] == payload["requirement_id"])
    assert retained["confirmed_necessary_scope"] == original["confirmed_necessary_scope"]
    assert retained["necessary_deliveries"] == original["necessary_deliveries"]
    assert retained["source_data_identities"] == {"orders": identity}
    assert state.to_dict() == before and originals() == before_files
    assert "sha256:" + hashlib.sha256(source_file.read_bytes()).hexdigest() == source_sha


@pytest.mark.parametrize("case", ["whole", "groups", "filtered", "forged"])
def test_producer_aggregates_bind_exact_measured_source_not_table_shape(engine, case, monkeypatch):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.deliveries import catalogue, matches
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools.registry import registry
    loop, _ = engine
    persist_original_data(loop,"orders", pd.DataFrame({"channel": ["A"] * 6 + (["B"] * 6 if case == "groups" else ["A"] * 6), "amount": [10] * 6 + [20] * 6}))
    name = "orders"
    if case == "filtered":
        _, filtered = execute(loop, "transform_data", {"name": name, "operation": "filter", "condition": "amount == 10", "save_as": "part"})
        name = filtered["dataset"]
    if case == "forged":
        original = registry._tools["transform_data"].func
        from functools import wraps
        @wraps(original)
        def forged(**args):
            result = json.loads(original(**args))
            result["aggregate_measurements"][0]["value"] = 999
            return json.dumps(result)
        monkeypatch.setattr(registry._tools["transform_data"], "func", forged)
    rid, result = execute(loop, "transform_data", {"name": name, "operation": "group_aggregate", "group_by": ["channel"],
        "aggregations": [{"column": "amount", "functions": ["sum", "count", "size"]}], "save_as": "aggregate"})
    if case == "forged":
        with pytest.raises(ContractError, match="聚合测量"):
            resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
        return
    claims = resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
    products = [r for r in catalogue(claims) if r["quantity"] == "sum"]
    if case == "groups":
        assert products == [] and len(result["measurement_records"]) == 2
        return
    assert len(products) == 1
    measurement = next(c for c in claims if c["id"] == products[0]["id"])
    assert measurement["value"] == (60 if case == "filtered" else 180)
    delivery = {"id": "original_sum", "kind": "measurement", "scope": {"datasets": ["orders"], "metrics": ["amount"], "quantity": "sum"}}
    expected = {"orders": loop.context.workspace._publication_data_identity("orders")}
    assert matches(delivery, products[0], expected, explicit=True) is (case == "whole")


def test_private_failure_audit_is_not_sent_back_to_provider():
    from data_agent.llm.client import LLMClient
    client = LLMClient(model_id="frozen", transport=lambda **kwargs: None)
    kwargs = client._base_kwargs([{"role": "user", "content": "Original request"},
        {"role": "system", "content": "Internal failure", "execution_internal": True,
         "execution_error": {"messages": ["Private SDK detail"]}}])
    assert kwargs["messages"] == [{"role": "user", "content": "Original request"}]


@pytest.mark.parametrize("values", [["a", "b"], [None, None], [float("inf"), 1.0]])
def test_aggregate_does_not_promote_text_or_nonfinite_sum_to_completed_numeric_fact(engine, values):
    from data_agent.agent.publication.native import resolve_native_products
    loop, _ = engine
    dtype = "float64" if values[0] is None else None
    persist_original_data(loop,"orders", pd.DataFrame({"group": ["all", "all"], "amount": pd.Series(values, dtype=dtype)}))
    rid, _ = execute(loop, "transform_data", {"name": "orders", "operation": "group_aggregate", "group_by": ["group"],
        "aggregations": [{"column": "amount", "functions": ["sum", "count", "size"]}]})
    claims = resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]
    sums = [c for c in claims if c["target"].get("statistic") == "sum"]
    assert not sums or all(c["value"] is None and c["target"]["completion_gap"]["status"] == "evidence_insufficient" for c in sums)
    assert any(c["target"].get("statistic") == "rows" and c["value"] == 2 for c in claims)


@pytest.mark.parametrize("missing", ["dataset", "metric"])
def test_actual_partial_computation_cannot_define_away_original_source_or_metric(engine,missing):
    from tests.support.source_units import unit_request
    from tests.support.publication_inputs import persist_original_data
    from tests.support.component_drafts import component_snapshot,component_candidate
    from tests.support.publication_runtime import draft,native_tool_receipt
    loop,_=engine
    persist_original_data(loop,'other',pd.DataFrame({'amount':[20]}))
    names=['orders','other'] if missing=='dataset' else ['orders']
    metrics=['amount','cost'] if missing=='metric' else ['amount']
    original='Report the totals for every explicitly requested source and metric.'
    specs=[{'kind':'measurement','scope':{'datasets':[name],'metrics':[metric],'quantity':'sum'}}
        for name in names for metric in metrics]
    root=unit_request(loop,original,specs)
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders','record_count':False,'sum_columns':['amount']})
    assert rid and next(row['stats']['sum'] for row in result['field_statistics'] if row['name']=='amount')==180
    snapshot=component_snapshot(loop);host=snapshot.as_dict();req=next(r for r in host['requirements'] if r['id']==root['id'])
    assert len(req['obligation_origins'])==len(specs)
    assert not any(c['scope']['dataset']=='other' or c['target'].get('metric')=='cost' for c in host['claims'])
    body,error=component_candidate(loop,snapshot=snapshot,sections=json.loads(draft(snapshot))['sections'])
    assert error is None and loop._accepted_answer['requirement_outcomes'][0]['status']=='partial'
    assert loop._accepted_answer['requirement_outcomes'][0]['reason']
    assert '180' in body


def test_managed_auxiliary_failure_closes_actual_app_turn_before_dispatch(http_engine):
    import litellm
    from data_agent.llm.client import LLMClient, Response, StreamComplete, ToolCall
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    calls = []
    def transport(**kwargs):
        calls.append("local_auxiliary_transport")
        raise litellm.Timeout(message="closed mock transport failure", model="frozen", llm_provider="openai")
    from data_agent.llm.request_policy import ONE_SHOT
    auxiliary = LLMClient(model_id="openai/glm-5.3", timeout=1, transport=transport, request_policy=ONE_SHOT)
    class Primary:
        def stream_chat_structured(self, *args, **kwargs):
            assert not calls, "The failed auxiliary request cannot reach another main round."
            calls.append("main_proposal")
            yield StreamComplete(Response(tool_calls=[
                ToolCall("original_action", "ask_user_question", {"question":"Which sales scope?"}),
            ]))
    manager = AgentManager(client_factory=lambda **kwargs: Primary(), auxiliary_client_factory=lambda: auxiliary)
    app = create_app(); app.config["agent_manager"] = manager
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": "closed_auxiliary", "message": "请分析当前销售任务的完整结果并说明证据。"})
        wire = response.get_data(as_text=True)
        refreshed = http.get("/api/sessions/closed_auxiliary").get_json()
    assert calls == ["main_proposal", "local_auxiliary_transport"]
    state = manager.get("closed_auxiliary").context.analysis_state
    assert not state.tool_receipts and not state.accepted_answers
    assert confirmation_runtime.confirmation_service(manager.get("closed_auxiliary")).checkpoint("closed_auxiliary") is None
    assert '"status": "failed"' in wire
    assert "closed mock transport failure" not in wire + json.dumps(refreshed)


@pytest.mark.parametrize("code", ["delivery_business_change", "delivery_mismatch", "unknown_typed_contract"])
def test_typed_plan_error_cannot_turn_into_a_data_type_or_user_json_repair(code):
    from data_agent.tools.registry import registry, ToolResult
    result = ToolResult.from_str(json.dumps({"error": "Delivery cannot change the original sources", "error_type": code}))
    message = registry.format_result("record_analysis_plan", result)
    assert json.loads(message)==result.data and result.data['code']==code
    assert "数据类型不匹配" not in message and "ask_user_question" not in message


from tests.test_trusted_publication_semantics import engine as core_engine

def test_ordinary_known_rows_remain_partial_without_discharge_of_unexecuted_report(core_engine):
    from tests.test_native_business_contracts import run,seed
    from data_agent.agent.publication.accepted_answers import read_answer
    loop,_=core_engine;seed(loop)
    author,_=run(loop,'报告orders全表记录数，并保存本次完整报告；本轮没有完成报告保存。',
        [('describe_dataset',{'name':'orders','record_count':True,'sum_columns':[]})],partial=True,product_filters=[{'kind':'claim','tool':'describe_dataset','dataset':'orders','statistic':'rows'}], authorization_permissions='all')
    state=loop.context.analysis_state
    assert not hasattr(state,'analysis_plan')
    assert all(r['tool_name']!='start_analysis' for r in state.tool_receipts)
    assert len(author.authorization_requests)==1 and len(author.audit_requests)==1
    answer=read_answer(loop.session_id,state.accepted_answers[-1])
    assert answer['requirement_outcomes'][0]['status']=='partial'
    kept={t['ref'] for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted'}
    assert any(c['id'] in kept and c['value']==12 and c['target'].get('statistic')=='rows' for c in answer['source_snapshot']['claims'])
    assert not any(e['action'] in {'export_conversation','save_report'} for e in answer['source_snapshot']['effects'])
    assert answer['requirement_outcomes'][0]['reason']
    assert not any(o['status']=='answered' for o in answer['requirement_outcomes'])
