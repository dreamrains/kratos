"""Original file and SQL sources, bound delivery, replacement, and restart."""
from data_agent.agent.publication.runtime import model_product_slots
from data_agent.tools.registry import registry
from tests.support.publication_runtime import declare_review_original
from data_agent.agent import operation_effects

import hashlib
import json
from copy import deepcopy

import pytest

from data_agent.agent.publication.contracts import encode

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    is_publication_review,
    published_refs,
    read_sse_events,
    request,
)
from tests.test_shared_contract_normal_chains import engine as detached_engine
from tests.test_trusted_publication_semantics import engine


def test_current_model_view_preserves_exact_shared_scope_and_parameters(engine):
    from data_agent.agent.publication.runtime import publication_prompt
    from tests.support.publication_runtime import native_tool_receipt, kernel_request_frame
    loop, _ = engine
    kernel_request_frame(loop, ['start_analysis','describe_dataset'], '报告当前orders的记录数和amount合计。')
    native_tool_receipt(loop, 'automatic', 'start_analysis', {'datasets':['orders']})
    native_tool_receipt(loop, 'automatic', 'describe_dataset',
                        {'name':'orders','record_count':True,'sum_columns':['amount']})
    view=json.loads(publication_prompt(loop).split('</accepted_answer_contract>\n',1)[1])
    assert view['model_view_schema']=='publication_model_view.v4'
    rows=[dict(zip(view['claim_fields'], values)) for values in view['claims']]
    sums=[row for row in rows if row['label']=='amount：sum']
    assert len(sums)==1
    row=sums[0]
    scope=view['catalog_context']['scopes'][row['scope_ref']]
    assert scope['dataset']=='orders'
    target=view['catalog_context']['targets'][row['target_ref']]
    assert target['tool']=='describe_dataset' and target['statistic']=='sum' and target['metric']=='amount'
    if 'parameters_ref' in target:
        assert view['catalog_context']['parameters'][target['parameters_ref']]['sum_columns']==['amount']


@pytest.mark.parametrize("fmt,replace,fault", [(f, r, "") for f in ["csv", "tsv", "excel", "json", "jsonl"] for r in [False, True]] + [("csv", True, f) for f in ["clean", "derive", "persist", "meta", "trust", "state"]])
def test_normal_app_file_formats_reload_before_plan_preserve_exact_sources_and_delivery(detached_engine, monkeypatch, fmt, replace, fault):
    import io
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    _, cfg = detached_engine
    suffix = {"excel": "xlsx"}.get(fmt, fmt)
    def payload(frame):
        if fmt == "excel":
            stream = io.BytesIO(); frame.to_excel(stream, index=False); return stream.getvalue()
        if fmt in {"csv", "tsv"}: return frame.to_csv(index=False, sep="\t" if fmt == "tsv" else ",").encode("utf-8")
        return frame.to_json(orient="records", lines=fmt == "jsonl", force_ascii=False).encode("utf-8")
    data = payload(pd.DataFrame({"amount": [11, 29], "label": ["甲", "乙"]}))
    second = cfg.workspace_resolved / "inbox" / ("replacement." + suffix)
    second.parent.mkdir(parents=True, exist_ok=True)
    second_bytes = payload(pd.DataFrame({"amount": [7, 13, 22], "label": ["新甲", "新乙", "新丙"]}))
    second.write_bytes(second_bytes)
    content = "载入上传数据，将其命名为experiment；报告当前实际记录数。"
    class FileModel(_NativeProductModel):
        phase=0;reconfigured=False
        def chat(self,messages,system='',**kw):
            from tests.support.fixed_compaction import fixed_compaction_response
            _summary_response = fixed_compaction_response(self, messages, system=system, tools=kw.get('tools'), **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
            if _summary_response is not None:
                return _summary_response
            from tests.support.execution_authorization import is_authorization_request
            if is_authorization_request(kw.get('tools')):
                return super().chat(messages,system=system,**kw)
            if not is_publication_review(system) and self.phase==1 and not self.reconfigured:
                self.actions=[('reload_data',{'name':'experiment','source':'replacement.'+suffix})]
                if not fault:self.actions += [('replace_current_analysis_source',{'data':'experiment','replacement':'experiment'}),('quick_profile',{'name':'experiment'}),('describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]})]
                self.reconfigured=True
            response=super().chat(messages,system=system,**kw)
            if not is_publication_review(system) and response.tool_calls and response.tool_calls[0].name=='submit_answer':
                view=json.loads(system.split('</accepted_answer_contract>\n',1)[1])
                response.tool_calls[0].arguments['products']=[slot for slot,p in model_product_slots(view).items() if p['kind']=='claim' and p.get('target',{}).get('tool')=='describe_dataset' and p['target'].get('statistic')=='rows']
                response.tool_calls[0].raw_arguments=json.dumps(response.tool_calls[0].arguments,ensure_ascii=False)
            return response
    model=FileModel(content,'experiment','describe_dataset',{'name':'experiment','record_count':True,'sum_columns':[]},
        [{'kind':'measurement','scope':{'datasets':['experiment'],'quantity':'rows'}}],
        [('quick_profile',{'name':'experiment'}),('start_analysis',{'datasets':['experiment']})])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = "s3_file_" + fmt + ("_reload" if replace else "_load")
    with app.test_client() as http:
        ticket = http.post("/api/upload", data={"file": (io.BytesIO(data), "experiment." + suffix)}, content_type="multipart/form-data").get_json()
        assert ticket["sha256"] == "sha256:" + hashlib.sha256(data).hexdigest(); model.ticket = ticket
        response = http.post("/api/chat", json={"session_id": sid, "message": content, "uploads": [ticket]})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        prior_saved = load_session(sid)["messages"][-1]
        prior_answer = read_answer(sid, prior_saved["answer_ref"])
        assert prior_answer["requirement_outcomes"][0]["status"] == "answered"
        if replace:
            model.phase = 1; model.step = 0
            model.authorization_files=[{'path':str(second),'sha256':'sha256:'+hashlib.sha256(second.read_bytes()).hexdigest()}]
            model.content = "明确加载replacement新版并替换原目标，报告experiment新版实际记录数。"
            declare_review_original(model,original=model.content,proposals=model.specs)
            fault_invocations=[]
            if fault:
                import data_agent.tools.data_clean as clean
                from data_agent.session.workspace import Workspace
                from data_agent.tools import data_io
                from data_agent.agent.analysis_state import AnalysisSessionState
                owner, method = ((clean, "auto_clean") if fault == "clean" else
                                 (Workspace, "derive") if fault == "derive" else
                                 (Workspace, "persist_dataset") if fault == "persist" else
                                 (Workspace, "save_meta") if fault == "meta" else
                                 (data_io, "_persist_trust_record") if fault == "trust" else
                                 (AnalysisSessionState, "save"))
                original = getattr(owner, method)
                def fail(*a, **kw):
                    if fault in {"persist", "meta", "state"}:
                        import inspect
                        if not any(f.function == "commit" and f.filename.endswith("data_io.py") for f in inspect.stack()):
                            return original(*a, **kw)
                    fault_invocations.append(True)
                    if fault != "clean": original(*a, **kw)
                    raise RuntimeError("injected app ingestion " + fault)
                monkeypatch.setattr(owner, method, fail)
            response = http.post("/api/chat", json={"session_id": sid, "message": model.content})
            events = read_sse_events(response)
            ends = [d for e, d in events if e == "turn_end"]
            assert len(ends)==1 and ends[0]['status']==('failed' if fault else 'completed'),events
            assert read_answer(sid,prior_saved['answer_ref'])==prior_answer
            if fault:
                assert fault_invocations, 'The intended ingestion failure must reach its real owner.'
                host=manager.get(sid);state=host.context.analysis_state
                assert state.accepted_answers==[prior_saved['answer_ref']]
                assert not any(r['tool_name']=='reload_data' for r in state.tool_receipts)
                from contextvars import Context
                from data_agent.agent.context import use_agent_context
                def check_rollback_sources():
                    with use_agent_context(host.context):
                        assert host.context.workspace._publication_data_identity('experiment')['source_origins'][0]['file_sha256']==ticket['sha256']
                        assert not host.context.workspace._publication_data_identity('experiment__history')
                Context().run(check_rollback_sources)
                assert [n for n in model.calls if n not in {'tool_search','load_data'}]==['quick_profile','start_analysis','describe_dataset','reload_data']
                refreshed=http.get('/api/sessions/'+sid).get_json()
                assert any(m.get('answer_ref')==prior_saved['answer_ref'] for m in refreshed['messages'])
                (cfg.sessions_resolved/sid/'rollback-original.json').write_text(json.dumps({'fault':fault,'events':events,'answer':prior_answer,'state':state.to_dict(),'Provider':0},ensure_ascii=False,indent=2),'utf-8')
                return
        refreshed = http.get("/api/sessions/" + sid).get_json()
    saved = load_session(sid)["messages"][-1]; answer = read_answer(sid, saved["answer_ref"])
    assert answer["body"] == saved["content"] == ends[0]["reply_content"]
    req = next(r for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"])
    assert next(o for o in answer["requirement_outcomes"] if o["requirement_id"] == req["id"])["status"] == ("evidence_insufficient" if fault else "answered"), answer
    assert [c["value"] for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim')] == ([] if fault else [3 if replace else 2])
    from data_agent.agent.context import use_agent_context
    with use_agent_context(manager.get(sid).context):
        ws = manager.get(sid).context.workspace
        identity = ws._publication_data_identity("experiment")
        assert identity["source_origins"][0]["file_sha256"] == "sha256:" + hashlib.sha256(second_bytes if replace and not fault else data).hexdigest()
        from data_agent.session.workspace_metadata import workspace_metadata_datasets
        meta = workspace_metadata_datasets(json.loads((cfg.sessions_resolved / sid / "workspace_meta.json").read_text(encoding="utf-8")))
        parents = [item["data_identity"] for item in meta.values() if item["data_identity"]["version_id"] in identity["parent_version_ids"]]
        assert len(parents) == 1 and parents[0]["role"] == "raw"
        assert parents[0]["source_origins"] == identity["source_origins"]
        if replace and not fault:
            assert ws._publication_data_identity("experiment__history")["source_origins"][0]["file_sha256"] == ticket["sha256"]
            assert ws._publication_data_identity("experiment__history")["version_id"] != identity["version_id"]
    chain = ["quick_profile", "start_analysis", "describe_dataset"]
    assert [n for n in model.calls if n not in {'tool_search','load_data'}]==chain+(['reload_data','replace_current_analysis_source','quick_profile','describe_dataset'] if replace else [])
    if replace:
        active=manager.get(sid).context.analysis_state.answer_requirements[0]
        assert active['business_changes'][-1]['operation']=='replace_source' and active['business_changes'][-1]['data']=='experiment'
    receipt = next(r for r in reversed(manager.get(sid).context.analysis_state.tool_receipts) if r["tool_name"] == "describe_dataset")
    assert receipt["execution_binding_ref"] and receipt["request_requirement_id"] in receipt["requirement_ids"]
    assert any(m.get("answer_ref") == saved["answer_ref"] for m in refreshed["messages"])
    exported = export_assistant_reply(sid, answer["body"], "md",reply_id=saved["reply_id"])
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


def test_pending_multisource_replacement_only_requires_load_for_attempted_source(engine):
    import pandas as pd
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.facts import load_execution_binding
    loop, cfg = engine; ws = loop.context.workspace; state = loop.context.analysis_state
    from data_agent.tools.data_io import load_data, reload_data
    # Materialize only the original fixture inputs through the existing loader.
    # This setup is separate from the two finite-authorized canonical turns below.
    initial_frames = {"orders": ws.get("orders").copy(deep=True), "stable": pd.DataFrame({"amount": [5, 6]})}
    for name, frame in initial_frames.items():
        initial_source = cfg.workspace_resolved / "inbox" / ("original_" + name + ".csv")
        initial_source.parent.mkdir(parents=True, exist_ok=True)
        initial_source.write_bytes(frame.to_csv(index=False).encode("utf-8"))
        from tests.support.publication_inputs import input_original_result
        input_result=input_original_result(loop,"reload_data" if name=="orders" else "load_data",{"source":str(initial_source),"name":name})
        assert not input_result.is_error,input_result.summary
        loaded=input_result.data
        assert loaded["status"] == "loaded" and loaded["dataset"] == name
        assert ws.get(name).shape == frame.shape and ws.get(name)["amount"].tolist() == frame["amount"].tolist()
    ws=loop.context.workspace;state=loop.context.analysis_state
    stable = deepcopy(ws._publication_data_identity("stable"))
    original_orders = deepcopy(ws._publication_data_identity("orders"))
    specs = [{"kind": "measurement", "scope": {"datasets": [n], "quantity": "rows"}} for n in ["orders", "stable"]]
    actions = [("start_analysis", {"datasets": ["orders", "stable"]})]
    actions += [("describe_dataset", {"name": name, "record_count": True, "sum_columns": []}) for name in ["orders", "stable"]]
    initial = _NativeProductModel("", None, None, None, specs, actions, expected_root_kind="result", terminal_content=[],
        product_filters=[{"kind": "claim", "tool": "describe_dataset", "quantity": "rows"}],
        authorization_permissions=("tool_search", "start_analysis", "describe_dataset"))
    loop.client = loop.auxiliary_llm_client = initial
    declare_review_original(loop,original="统计两表记录数")
    first = loop.run_turn_structured("统计两表记录数")
    assert first.content and len(state.accepted_answers) == 1
    prior_ref = deepcopy(state.accepted_answers[0]); prior_answer = read_answer(loop.session_id, prior_ref)
    prior_path = cfg.sessions_resolved / loop.session_id / prior_ref["path"]; prior_bytes = prior_path.read_bytes()
    prior_claims = [c for c in prior_answer["source_snapshot"]["claims"] if c["id"] in published_refs(prior_answer, "claim")]
    assert {(c["target"]["dataset"], c["value"]) for c in prior_claims} == {("orders", 12), ("stable", 2)}
    assert prior_answer["audit_status"] == "reviewed" and len(initial.audit_requests) == len(initial.authorization_requests) == 1
    assert all(o["status"] == "answered" for o in prior_answer["requirement_outcomes"])
    owner_id = state.active_business_requirement_id
    owner = next(r for r in state.answer_requirements if r["id"] == owner_id)
    assert owner["business_requirement_id"] == owner_id and owner["original_text"] == "统计两表记录数"
    assert owner["source_data_identities"] == {"orders": original_orders, "stable": stable}
    content = "加载orders新版替换原目标，保留stable同版并统计两表记录数。"
    source = cfg.workspace_resolved / "inbox" / "orders_new.csv"; source.parent.mkdir(parents=True, exist_ok=True); source.write_text("amount\n99\n", encoding="utf-8")
    args = {"source": str(source), "name": "orders"}
    before_receipts = {r["id"] for r in state.tool_receipts}
    actions = [("reload_data", args), ("replace_current_analysis_source", {"data": "orders", "replacement": "orders"})]
    actions += [("describe_dataset", {"name": name, "record_count": True, "sum_columns": []}) for name in ["orders", "stable"]]
    replacement = _NativeProductModel("", None, None, None, specs, actions, expected_root_kind="result", terminal_content=[],
        product_filters=[{"kind": "claim", "tool": "describe_dataset", "quantity": "rows"},
            {"kind": "effect", "action": "reload_data"}, {"kind": "effect", "action": "replace_current_analysis_source"}],
        authorization_permissions=("tool_search", "reload_data", "replace_current_analysis_source", "describe_dataset"))
    replacement.authorization_files=[{'path':str(source),'sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}]
    declare_review_original(replacement,original='统计两表记录数',proposals=specs)
    loop.client = loop.auxiliary_llm_client = replacement
    declare_review_original(loop,original=content)
    final = loop.run_turn_structured(content)
    assert final.content and len(state.accepted_answers) == 2
    answer = read_answer(loop.session_id, state.accepted_answers[-1])
    selected = [c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer, "claim")]
    assert {(c["target"]["dataset"], c["value"]) for c in selected} == {("orders", 1), ("stable", 2)}
    assert answer["audit_status"] == "reviewed" and len(replacement.audit_requests) == len(replacement.authorization_requests) == 1
    assert all(o["status"] == "answered" for o in answer["requirement_outcomes"])
    assert prior_path.read_bytes() == prior_bytes and read_answer(loop.session_id, prior_ref) == prior_answer
    assert state.active_business_requirement_id == owner_id
    owner = next(r for r in state.answer_requirements if r["id"] == owner_id)
    assert owner["source_data_identities"]["stable"] == stable == ws._publication_data_identity("stable")
    assert owner["source_data_identities"]["orders"] == ws._publication_data_identity("orders")
    assert owner["source_data_identities"]["orders"]["fingerprint"] != original_orders["fingerprint"]
    # No task completion phase closes legal later rounds. Cold originals
    # remain independently tied to the exact current business versions.
    assert loop.context.workspace_scope.phase == "execution"
    from data_agent.session.workspace import _read_persisted_snapshot
    for name, expected_values in (("orders", [99]), ("stable", [5, 6])):
        persisted = _read_persisted_snapshot(loop.session_id, name, sessions_root=cfg.sessions_resolved)
        assert persisted is not None
        saved_meta, saved_frame = persisted
        current_receipts = [r for r in state.tool_receipts if r["id"] not in before_receipts
                            and r["tool_name"] == "describe_dataset" and r["arguments"]["name"] == name]
        assert len(current_receipts) == 1
        assert (saved_meta["data_identity"] == current_receipts[0]["data_identities"][name]
                == owner["source_data_identities"][name] == ws._publication_data_identity(name))
        assert saved_frame["amount"].tolist() == expected_values
    new_receipts = [r for r in state.tool_receipts if r["id"] not in before_receipts]
    loaded = [r for r in new_receipts if r["tool_name"] in {"load_data", "reload_data"}]
    assert len(loaded) == 1 and loaded[0]["tool_name"] == "reload_data" and loaded[0]["arguments"] == args
    assert [name for name in replacement.calls if name != "tool_search"] == ["reload_data", "replace_current_analysis_source", "describe_dataset", "describe_dataset"]
    change = owner["business_changes"][-1]
    assert change["operation"] == "replace_source" and change["data"] == change["replacement"] == "orders"
    assert change["reload_receipt_id"] == loaded[0]["id"] and change["old_identity"] == original_orders
    assert change["new_identity"] == ws._publication_data_identity("orders")
    measurements = [r for r in new_receipts if r["tool_name"] == "describe_dataset"]
    assert {r["arguments"]["name"] for r in measurements} == {"orders", "stable"} and len(measurements) == 2
    for receipt in measurements:
        dispatch = load_execution_binding(loop.context, receipt)
        assert dispatch['method']=='describe_dataset' and dispatch['method_parameters']==registry.get(dispatch['method']).effective_arguments(receipt['arguments'])
        assert set(dispatch['input_data_identities'])=={receipt['arguments']['name']}
        assert receipt["required_delivery_ids"] == [d["id"] for d in receipt["execution_deliveries"]]
        assert receipt["required_delivery_ids"] and receipt["request_requirement_id"] in receipt["requirement_ids"]


@pytest.mark.parametrize("case", ["select", "with", "empty", "collision"])
def test_normal_app_sql_snapshot_plan_delivery_and_failed_replacement(detached_engine, tmp_path, case):
    import sqlalchemy
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.context import use_agent_context
    _, cfg = detached_engine
    database = tmp_path / "app.sqlite"
    connection = "sqlite:///" + str(database)
    db = sqlalchemy.create_engine(connection)
    with db.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE incoming (amount INTEGER, code TEXT)")
        conn.exec_driver_sql("INSERT INTO incoming VALUES (7, '12%'), (13, '2026-10-11'), (22, 'raw')")
    db.dispose()
    query = "WITH observed AS (SELECT * FROM incoming) SELECT * FROM observed" if case == "with" else "SELECT * FROM incoming"
    if case == "empty": query += " WHERE 1=0"
    content = "从指定数据库载入查询结果，命名为experiment，报告本次查询实际记录数。"
    specs = [{"kind":"measurement","scope":{"datasets":["experiment"],"quantity":"rows"}}]
    model=_NativeProductModel(content,"experiment","describe_dataset",{"name":"experiment"},specs,
        preparatory_calls=[("load_sql",{"name":"experiment","connection_string":connection,"query":query})],
        product_filters=[{"kind":"claim","tool":"describe_dataset","dataset":"experiment","statistic":"rows"}])
    model.authorization_sql_connections=(connection,)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = "s3_sql_" + case
    def finish(response):
        assert response.status_code == 200
        events = read_sse_events(response)
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        saved = load_session(sid)["messages"][-1]
        answer = read_answer(sid, saved["answer_ref"])
        assert answer["body"] == saved["content"] == ends[0]["reply_content"]
        return saved, answer
    with app.test_client() as http:
        saved, answer = finish(http.post("/api/chat", json={"session_id": sid, "message": content}))
        assert answer["requirement_outcomes"][0]["status"] == "answered", answer
        active = next(r for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"])
        row_claim = next(c for c in answer["source_snapshot"]["claims"] if c["id"] in published_refs(answer,'claim'))
        assert row_claim["value"] == (0 if case == "empty" else 3)
        with use_agent_context(manager.get(sid).context):
            ws = manager.get(sid).context.workspace
            original_identity = ws._publication_data_identity("experiment")
            origin = original_identity["source_origins"][0]
            assert origin["kind"] == "sql_query" and origin["query_sha256"] == "sha256:" + hashlib.sha256(query.encode()).hexdigest()
            import pandas as pd
            backup = cfg.sessions_resolved / sid / "data" / "experiment.parquet"
            frame = pd.read_parquet(backup) if backup.exists() else pd.read_pickle(backup.with_suffix(".pkl"))
            assert frame["code"].tolist() == ([] if case == "empty" else ["12%", "2026-10-11", "raw"])
            from data_agent.session.workspace_metadata import workspace_metadata_datasets
            meta = workspace_metadata_datasets(json.loads((cfg.sessions_resolved / sid / "workspace_meta.json").read_text(encoding="utf-8")))
            assert meta["experiment"]["data_identity"] == original_identity
            parents = [d["data_identity"] for d in meta.values() if d["data_identity"]["version_id"] in original_identity["parent_version_ids"]]
            assert len(parents) == 1 and parents[0]["role"] == "raw" and parents[0]["source_origins"] == original_identity["source_origins"]
        assert [n for n in model.calls if n!="tool_search"]==["load_sql","describe_dataset"]
        receipt = next(r for r in manager.get(sid).context.analysis_state.tool_receipts if r["tool_name"] == "describe_dataset")
        assert receipt["execution_binding_ref"] and receipt["request_requirement_id"] in receipt["requirement_ids"]
        if case == "collision":
            prior = deepcopy(answer)
            accepted=deepcopy(manager.get(sid).context.analysis_state.accepted_answers)
            model=_NativeProductModel("尝试重新载入同名SQL对象，不得覆盖既有来源。",None,"load_sql",
                {"name":"experiment","connection_string":connection,"query":query},[],expected_root_kind="operation")
            model.authorization_sql_connections=(connection,)
            manager.get(sid).client=manager.get(sid).auxiliary_llm_client=model
            response=http.post("/api/chat",json={"session_id":sid,"message":model.content})
            failed = read_sse_events(response)
            assert [d["status"] for e,d in failed if e=="turn_end"]==["failed"],failed
            assert read_answer(sid,saved["answer_ref"])==prior
            assert manager.get(sid).context.analysis_state.accepted_answers==accepted
            with use_agent_context(manager.get(sid).context):
                assert ws._publication_data_identity("experiment")==original_identity
                assert not ws._publication_data_identity("experiment__history")
            assert [n for n in model.calls if n!="tool_search"]==["load_sql"]
        refreshed = http.get("/api/sessions/" + sid).get_json()
        assert any(m.get("answer_ref") for m in refreshed["messages"])
    exported = export_assistant_reply(sid, answer["body"], "md")
    assert exported["status"] == "exported"
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    database.unlink()  # Restoring an accepted query snapshot never re-queries a live database.
    restored_manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    restored = restored_manager.get_or_create(sid)
    with use_agent_context(restored.context):
        assert restored.context.workspace._publication_data_identity("experiment") == original_identity
    original_answer = read_answer(sid, saved["answer_ref"])
    assert original_answer["body"] == saved["content"]


@pytest.mark.parametrize("case", ["write", "unsupported"])
def test_normal_app_sql_read_only_refusal_has_exact_visible_reason(engine, tmp_path, case):
    import sqlite3
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    _, cfg = engine
    database = tmp_path / "refusal.sqlite"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE incoming(amount INTEGER)")
        conn.executemany("INSERT INTO incoming VALUES (?)", [(7,), (13,), (22,)])
    connection = "sqlite:///" + str(database) if case == "write" else "postgresql://user:secret@example.test/db"
    query = "WITH observed AS (SELECT 1) DELETE FROM incoming RETURNING amount" if case == "write" else "SELECT 1"
    content = "从指定数据库查询载入experiment，报告本次查询记录数。"
    model=_NativeProductModel(content,None,"load_sql",
        {"name":"experiment","connection_string":connection,"query":query},[],expected_root_kind="operation")
    model.authorization_sql_connections=(connection,)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = "s3_sql_refusal_" + case
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": sid, "message": content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends)==1 and ends[0]["status"]=="failed",events
        assert not manager.get(sid).context.analysis_state.accepted_answers
        assert "secret" not in ends[0]["execution_notice"]
        assert [n for n in model.calls if n!="tool_search"]==["load_sql"]
        diagnostic="\n".join(m.get("content","") for m in manager.get(sid).messages if m.get("role")=="tool")
        assert "只读" in diagnostic and ("拒绝数据变更" if case=="write" else "未支持") in diagnostic
        refreshed=http.get("/api/sessions/"+sid).get_json()
        assert not any(m.get("answer_ref") for m in refreshed["messages"])
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT amount FROM incoming ORDER BY amount").fetchall() == [(7,), (13,), (22,)]


@pytest.mark.parametrize("other_failed", [False, True])
def test_sql_source_failure_clears_on_verified_retry_only_for_same_source(engine, other_failed):
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.publication.requirements import project_requirements
    from data_agent.session.history import load_canonical_history
    loop, _ = engine
    from tests.support.publication_runtime import kernel_request_frame,native_tool_receipt
    from tests.support.execution_authorization import FixedAuthorizationClient
    from data_agent.agent.execution_authorization import authorize_once,require_tool_permission
    from data_agent.agent.request_context import current_request_root
    from data_agent.llm.client import ToolCall
    from tests.support.plan_inputs import declare_goal_deliveries
    kernel_request_frame(loop,['load_sql'],'载入指定SQL来源并报告记录数')
    req=current_request_root(loop.context.analysis_state,loop.messages)
    names=['sql_retry']+(['second'] if other_failed else [])
    req['business_scope']={'datasets':names}
    declare_goal_deliveries(loop,[(req['id'],'measurement',{'datasets':[name],'quantity':'rows'}) for name in names])
    author=FixedAuthorizationClient(permitted=('load_sql',),sql_connections=('postgresql://unused/db','sqlite://'))
    loop.auxiliary_llm_client=author
    authorize_once(loop,proposed=[ToolCall('sql-first','load_sql',
        {'name':'sql_retry','connection_string':'postgresql://unused/db','query':'SELECT 1'}),
        ToolCall('known-sql-correction','load_sql',{'name':'sql_retry','connection_string':'sqlite://','query':'SELECT 7 AS amount'})])
    def run(name, connection, query):
        return native_tool_receipt(loop,'registry','load_sql',
            {'name':name,'connection_string':connection,'query':query})[0]
    assert not run("sql_retry", "postgresql://unused/db", "SELECT 1")
    failure=req['source_binding']['load_failures']['sql_retry']
    assert failure['error_type']=='sql_read_only_unsupported' and failure['reason']
    if other_failed: assert not run("second", "postgresql://unused/db", "SELECT 1")
    receipt=run("sql_retry", "sqlite://", "SELECT 7 AS amount")
    assert receipt
    assert set(req["source_binding"]["load_failures"]) == ({"second"} if other_failed else set())
    if other_failed:
        assert req['source_binding']['load_failures']['second']['error_type']=='sql_read_only_unsupported'
    else:
        from tests.test_native_publication_statistics import _declared_delivery_gap
        assert _declared_delivery_gap(loop)=='not_computed'
    from data_agent.agent.publication.contracts import ContractError
    with pytest.raises(ContractError) as failure:
        resolve_native_products(session_id=loop.session_id,receipt_id=receipt)
    assert failure.value.code=='native_unsupported'
    require_tool_permission(loop,'load_sql',{'name':'sql_retry','connection_string':'sqlite://','query':'SELECT 7 AS amount'})
    assert loop.context.workspace.get("sql_retry")["amount"].tolist() == [7]


    assert len(author.requests)==1


@pytest.mark.parametrize("case", ["persist", "meta", "state"])
def test_normal_app_sql_persistence_failure_has_no_ghost_dataset_after_restart(detached_engine, tmp_path, monkeypatch, case):
    import sqlite3
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.llm.client import Response, ToolCall
    _, cfg = detached_engine
    database = tmp_path / "refusal.sqlite"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE incoming(amount INTEGER)")
        conn.executemany("INSERT INTO incoming VALUES (?)", [(7,), (13,), (22,)])
    connection = "sqlite:///" + str(database)
    query = "SELECT * FROM incoming"
    content = "从指定数据库查询载入experiment，报告本次查询记录数。"
    model=_NativeProductModel(content,None,"load_sql",
        {"name":"experiment","connection_string":connection,"query":query},[],expected_root_kind="operation")
    model.authorization_sql_connections=(connection,)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = "s3_sql_refusal_" + case
    from data_agent.session.workspace import Workspace
    from data_agent.agent.analysis_state import AnalysisSessionState
    owner,method=(AnalysisSessionState,"save") if case=="state" else (Workspace,"save_meta") if case=="meta" else (Workspace,"persist_dataset")
    original=getattr(owner,method);attempted=[]
    def fail(*a,**kw):
        import inspect
        value=original(*a,**kw)
        if any(f.function=="commit" and f.filename.endswith("data_io.py") for f in inspect.stack()):
            attempted.append(True)
            raise OSError("injected SQL ingestion durable write failure")
        return value
    monkeypatch.setattr(owner,method,fail)
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": sid, "message": content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends)==1 and ends[0]["status"]=="failed",events
        assert not manager.get(sid).context.analysis_state.accepted_answers
        assert "secret" not in ends[0]["execution_notice"]
        assert [n for n in model.calls if n!="tool_search"]==["load_sql"]
        assert attempted
        refreshed=http.get("/api/sessions/"+sid).get_json()
        assert not any(m.get("answer_ref") for m in refreshed["messages"])
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT amount FROM incoming ORDER BY amount").fetchall() == [(7,), (13,), (22,)]
    from data_agent.agent.context import use_agent_context
    for current in [manager.get(sid), AgentManager(client_factory=lambda **kw:model,auxiliary_client_factory=lambda:model).get_or_create(sid)]:
        with use_agent_context(current.context):
            assert not current.context.workspace.exists("experiment")
            assert not current.context.workspace.exists("experiment__raw")
        assert not current.context.analysis_state.dataset_contracts
    data_dir=cfg.sessions_resolved/sid/"data"
    assert not data_dir.exists() or not list(data_dir.iterdir())
