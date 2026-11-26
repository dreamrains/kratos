from tests.support.source_units import external_source_write
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_inputs import verified_dispatch_original
"""Exact JSON and Excel exports, download identity, and atomic recovery."""

import hashlib
import json
from copy import deepcopy

import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    read_sse_events,
    native_method_result,
    kernel_request_frame,
)
from tests.test_trusted_publication_semantics import engine


@pytest.mark.parametrize("tool", ["export_data"])
def test_json_export_exact_finite_time_missing_and_native_values(engine, tool):
    from pathlib import Path
    from datetime import date, datetime, time, timezone
    import pandas as pd
    from data_agent.tools.registry import registry
    loop, cfg = engine
    stamp = pd.Timestamp("2026-10-11T12:34:56.123456789+08:00")
    frame = pd.DataFrame({"value": [0.423456789012345, 1.2345678901234567, 5e-324],
        "integer": pd.Series([9007199254740993, -9007199254740993, None], dtype="Int64"),
        "time": [stamp, pd.NaT, stamp], "flag": pd.Series([True, False, None], dtype="boolean"),
        "text": ["中文", "", None], "object": [date(2026, 10, 11), datetime(2026, 10, 11, 12, 34, 56, 123456, tzinfo=timezone.utc), time(12, 34, 56, 123456, tzinfo=timezone.utc)]})
    persist_original_data(loop,"exact", frame)
    args = {"name": "exact", "path": str(cfg.workspace_resolved / "data/exact.json"), "fmt": "json"}
    result = native_method_result(loop,tool,args); data = result.data or json.loads(result.summary)
    assert "error" not in data, data
    expected = [{"value": float(frame.iloc[i]["value"]), "integer": [9007199254740993, -9007199254740993, None][i],
        "time": None if i == 1 else stamp.isoformat(), "flag": [True, False, None][i], "text": ["中文", "", None][i],
        "object": ["2026-10-11", "2026-10-11T12:34:56.123456+00:00", "12:34:56.123456+00:00"][i]} for i in range(3)]
    original = Path(data["destination"]).read_bytes()
    assert json.loads(original) == expected
    assert (cfg.sessions_resolved.parent / data["artifact_path"]).read_bytes() == original
    assert data["sha256"] == "sha256:" + hashlib.sha256(original).hexdigest()
    assert frame.equals(loop.context.workspace.get("exact"))


@pytest.mark.parametrize("tool", ["export_data"])
@pytest.mark.parametrize("case", ["positive_inf", "negative_inf", "decimal", "complex", "bytes", "column_type", "duplicate_columns"])
def test_json_export_refuses_lossy_values_before_file_or_download(engine, tool, case):
    from decimal import Decimal
    from pathlib import Path
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.session.history import load_session
    loop, cfg = engine
    values = {"positive_inf": float("inf"), "negative_inf": -float("inf"), "decimal": Decimal("1.234567890123456789"), "complex": 1+2j, "bytes": b"abc"}
    frame = pd.DataFrame({"value": [values.get(case, 1)]})
    if case == "column_type": frame.columns = [1]
    if case == "duplicate_columns": frame = pd.DataFrame([[1, 2]], columns=["value", "value"])
    destination = cfg.workspace_resolved / "data/existing.json"; destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(b"old immutable working contents")
    if case in {'column_type','duplicate_columns'}:
        # Invalid identities belong to the original JSON codec rule, before
        # native field admission can describe a unique source field at all.
        from data_agent.tools.data_io import _serialize_json_export
        before = deepcopy(load_session(loop.session_id))
        with pytest.raises(ValueError,match='JSON'):
            _serialize_json_export(frame)
        assert destination.read_bytes()==b'old immutable working contents'
        assert not list((cfg.sessions_resolved/loop.session_id/'output').glob('export_*'))
        assert load_session(loop.session_id)==before
        return
    persist_original_data(loop,"lossy", frame)
    args = {"name": "lossy", "path": str(destination), "fmt": "json"}
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.turns import admit_native_call,bind_turn_owner
    call=ToolCall('lossy_export',tool,args)
    dispatch=kernel_request_frame(loop,[tool],proposed=[call])
    admit_native_call(loop,dispatch,call,registry.get(tool),args)
    before = deepcopy(load_session(loop.session_id))
    with bind_turn_owner(loop,dispatch):
        result = registry.execute(tool, args)
    data = result.data or json.loads(result.summary)
    assert "error" in data and "JSON" in data["error"], data
    assert destination.read_bytes() == b"old immutable working contents"
    assert not list((cfg.sessions_resolved / loop.session_id / "output").glob("export_*"))
    assert load_session(loop.session_id) == before


@pytest.mark.parametrize('tool,case', [('export_data', 'csv'), ('export_data', 'excel'), ('export_data', 'json'), ('export_data', 'positive_inf'), ('export_data', 'negative_inf'), ('export_data', 'excel_high'), ('export_data', 'excel_time'), ('export_data', 'excel_bytes')])
def test_normal_app_export_format_exact_download_sse_refresh_and_saved_identity(engine, tool, case):
    from pathlib import Path
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    _, cfg = engine
    denied = case in {"positive_inf", "negative_inf", "excel_bytes"}
    fmt = "json" if case in {"positive_inf","negative_inf"} else "excel" if case.startswith("excel_") else case
    content = "只将当前experiment完整导出为指定格式文件，提供本次下载。"
    args = {"name": "experiment", "path": "output/current." + {"excel": "xlsx"}.get(fmt, fmt), "fmt": fmt}
    specs = [{"kind": "artifact", "scope": {"datasets": ["experiment"]}}]
    ExportModel=_NativeProductModel
    model = ExportModel(content, "experiment", tool, args, specs)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = "s3_export_" + tool + "_" + case
    loop = manager.get_or_create(sid)
    frame = pd.DataFrame({"amount": [0.423456789012345, 2.5], "text": ["中文", "original"]})
    if fmt == "json":
        frame["amount"] = [1.2345678901234567, 5e-324]
        frame["when"] = [pd.Timestamp("2026-10-11T12:34:56.123456789+08:00"), pd.NaT]
    if case == "excel_high":
        frame["amount"] = [1.2345678901234567, 2.5]
        frame["large"] = pd.Series([9007199254740993, 42], dtype="Int64")
        frame["text"] = ["=1+1", "plain"]
    if case == "excel_time":
        frame["when"] = [pd.Timestamp("2026-10-11T12:34:56.123456789+08:00"), pd.NaT]
        frame["elapsed"] = [pd.Timedelta("1 days 00:00:00.123456789"), pd.NaT]
    if case == "excel_bytes": frame["raw_bytes"] = [b"abc", b"def"]
    if case in {"positive_inf","negative_inf"}: frame["amount"] = [float("inf") if case == "positive_inf" else -float("inf"), 2.5]
    with use_agent_context(loop.context):
        persist_original_data(loop,"experiment", frame)
        identity = loop.context.workspace._publication_data_identity("experiment")
        from data_agent.tools.data_io import _record_trust_workflow
        _record_trust_workflow(session_id=sid, state=loop.context.analysis_state, dataset="experiment", df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path="")
    app = app_with_manager(manager)
    with app.test_client() as http:
        response = http.post("/api/chat", json={"session_id": sid, "message": content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == "turn_end"]
        if denied:
            assert len(ends)==1 and ends[0]["status"]=="failed",events
            assert not loop.context.analysis_state.accepted_answers
            assert not list((cfg.sessions_resolved/sid/"output").glob("export_*"))
            assert any(m.get("role")=="tool" and ("Excel导出拒绝" if case=="excel_bytes" else "JSON导出拒绝") in m.get("content","") for m in loop.messages)
            assert not any(r["tool_name"]==tool for r in loop.context.analysis_state.tool_receipts)
            assert not any(m.get("answer_ref") for m in http.get("/api/sessions/"+sid).get_json()["messages"])
            return
        assert len(ends)==1 and ends[0]["status"]=="completed",events
        saved=load_session(sid)["messages"][-1];answer=read_answer(sid,saved["answer_ref"])
        assert answer["body"]==saved["content"]==ends[0]["reply_content"]
        assert answer["requirement_outcomes"][0]["status"] == "answered", answer
        req = next(r for r in answer["source_snapshot"]["requirements"] if not r["withdrawn"])
        assert published_refs(answer,"artifact") and not req["claim_ids"]
        artifact = next(a for a in answer["source_snapshot"]["artifacts"] if a["id"] == published_refs(answer,"artifact")[0])
        download = http.get("/api/files/sessions/" + sid + "/" + artifact["path"])
        assert download.status_code == 200, artifact
        actual = cfg.sessions_resolved / sid / artifact["path"]
        assert download.data == actual.read_bytes()
        if fmt == "json":
            records = json.loads(download.data)
            assert [r["amount"] for r in records] == frame["amount"].tolist()
            assert [r["when"] for r in records] == [frame.iloc[0]["when"].isoformat(), None]
        elif case == "excel_time":
            from openpyxl import load_workbook
            workbook = load_workbook(actual,data_only=False);sheet=workbook.active
            assert sheet["C2"].value==frame["when"].iloc[0].isoformat() and sheet["C2"].data_type=="s"
            assert sheet["D2"].value==frame["elapsed"].iloc[0].isoformat() and sheet["D2"].data_type=="s"
            assert sheet["C3"].value is None and sheet["D3"].value is None
            assert "时间或时长转文本" in answer["body"] and "when" in answer["body"] and "elapsed" in answer["body"]
            workbook.close()
        elif case == "excel_high":
            from openpyxl import load_workbook
            workbook = load_workbook(actual, data_only=False); sheet = workbook.active
            assert sheet['A2'].value == '1.2345678901234567' and sheet['A2'].data_type == 's'
            assert sheet['C2'].value == '9007199254740993' and sheet['C2'].data_type == 's'
            assert sheet['B2'].value == '=1+1' and sheet['B2'].data_type == 's'
            assert sheet['A3'].value == 2.5 and sheet['A3'].data_type == 'n'
            assert '数值转文本' in answer['body'] and 'amount' in answer['body'] and 'large' in answer['body']
            workbook.close()
        else:
            restored = pd.read_csv(actual) if fmt == "csv" else pd.read_excel(actual)
            assert restored["amount"].tolist() == frame["amount"].tolist()
            assert restored["text"].tolist() == frame["text"].tolist()
        refreshed = http.get("/api/sessions/" + sid).get_json()
        assert any(m.get("answer_ref") == saved["answer_ref"] for m in refreshed["messages"])
        working = cfg.sessions_resolved / sid / "output" / ("current." + {"excel": "xlsx"}.get(fmt, fmt))
        working.write_bytes(b"later working file overwrite")
        assert http.get("/api/files/sessions/" + sid + "/" + artifact["path"]).data == download.data
    assert [n for n in model.calls if n!="tool_search"]==["start_analysis",tool]
    receipt = next(r for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == tool)
    assert verified_dispatch_original(loop,receipt)[0]['requirement_ids'] and not {'plan_id','plan_sha256','step_id','task_id'}.intersection(receipt)
    assert receipt["data_identities"]["experiment"] == identity
    if case == "excel_high":
        from data_agent.agent.publication.facts import load_receipt_result
        with use_agent_context(loop.context):
            _, _, raw, _ = load_receipt_result(session_id=sid, receipt_id=receipt['id'])
        assert raw['format_audit']['numeric_as_text_total'] == 2
    exported = export_assistant_reply(sid, answer["body"], "md")
    assert answer["body"] in (cfg.sessions_resolved / sid / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")


@pytest.mark.parametrize("tool", ["export_data"])
def test_excel_export_numeric_text_mapping_and_literal_strings(engine, tool):
    from pathlib import Path
    from decimal import Decimal
    import pandas as pd
    from openpyxl import load_workbook
    from data_agent.tools.registry import registry
    loop, cfg = engine
    frame = pd.DataFrame({"amount": [1.2345678901234567, 2.5, -0.0],
        "large": pd.Series([9007199254740993, 42, None], dtype="Int64"),
        "text": ["=1+1", "plain", "中文"], "decimal": [Decimal("1.234567890123456789"), Decimal("2.5"), None]})
    persist_original_data(loop,"excel_exact", frame)
    args = {"name": "excel_exact", "path": str(cfg.workspace_resolved / "data/exact.xlsx"), "fmt": "excel"}
    result = native_method_result(loop,tool,args); data = result.data or json.loads(result.summary)
    assert "error" not in data, data
    workbook = load_workbook(data["destination"], data_only=False); sheet = workbook.active
    assert [(sheet[f"A{i}"].value, sheet[f"A{i}"].data_type) for i in range(2, 5)] == [("1.2345678901234567", "s"), (2.5, "n"), ("-0.0", "s")]
    assert [(sheet[f"B{i}"].value, sheet[f"B{i}"].data_type) for i in range(2, 4)] == [("9007199254740993", "s"), (42, "n")]
    assert sheet['C2'].value == '=1+1' and sheet['C2'].data_type == 's'
    assert sheet['D2'].value == '1.234567890123456789' and sheet['D2'].data_type == 's'
    assert sheet['D3'].value == 2.5 and sheet['D3'].data_type == 'n'
    audit = data['format_audit']; assert audit['numeric_as_text_total'] == 4
    assert [(c['column'], c['numeric_as_text_count'], c['literal_string_count']) for c in audit['columns']] == [('amount', 2, 0), ('large', 1, 0), ('text', 0, 3), ('decimal', 1, 0)]
    assert '不能直接' in audit['limitation'] and '数值转文本' in data['message']
    workbook.close()
    cached = load_workbook(data['destination'], data_only=True);assert cached.active['C2'].value == '=1+1';cached.close()
    original = Path(data['destination']).read_bytes()
    assert (cfg.sessions_resolved.parent / data['artifact_path']).read_bytes() == original
    assert data['sha256'] == 'sha256:' + hashlib.sha256(original).hexdigest()
    assert loop.context.workspace.get('excel_exact').equals(frame)


@pytest.mark.parametrize("tool", ["export_data"])
def test_excel_export_refuses_silent_text_truncation_before_overwrite(engine, tool):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop, cfg = engine
    persist_original_data(loop,'long_text', pd.DataFrame({'text': ['x' * 33000]}))
    destination = cfg.workspace_resolved / 'data/old.xlsx';destination.parent.mkdir(parents=True, exist_ok=True);destination.write_bytes(b'old contents')
    args = {'name': 'long_text', 'path': str(destination), 'fmt': 'excel'}
    result = native_method_result(loop,tool,args);data = result.data or json.loads(result.summary)
    assert 'error' in data and 'Excel' in data['error'], data
    assert destination.read_bytes() == b'old contents'
    assert not list((cfg.sessions_resolved / loop.session_id / 'output').glob('export_*'))


@pytest.mark.parametrize("tool", ["export_data"])
@pytest.mark.parametrize("case", ["nanoseconds", "aware", "microseconds", "time", "duration", "native_datetime", "native_date", "native_time", "missing", "bytes", "complex", "period"])
def test_excel_temporal_roundtrip_and_undefined_type_refusal(engine, tmp_path, tool, case):
    from datetime import datetime,date,time
    from openpyxl import load_workbook
    from data_agent.tools.registry import registry
    import pandas as pd
    loop,cfg=engine
    values={"nanoseconds":pd.Timestamp("2026-10-11T12:34:56.123456789"),"aware":pd.Timestamp("2026-10-11T12:34:56.123456789+08:00"),"microseconds":datetime(2026,10,11,12,34,56,123456),"time":time(12,34,56,123456),"duration":pd.Timedelta("1 days 00:00:00.123456789"),"native_datetime":datetime(2026,10,11,12,34,56,123000),"native_date":date(2026,10,11),"native_time":time(12,34,56,123000),"missing":None,"bytes":b"abc","complex":1+2j,"period":pd.Period("2026-10",freq="M")}
    value=values[case];frame=pd.DataFrame({"value":pd.Series([value],dtype=object)})
    persist_original_data(loop,"temporal",frame)
    destination=cfg.workspace_resolved/"data/temporal.xlsx";destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(b"old destination")
    args={"name":"temporal","path":str(destination),"fmt":"excel"}
    result=native_method_result(loop,tool,args)
    if case in {"bytes","complex","period"}:
        assert result.data["error_type"]=="tool_execution_error" and "Excel导出拒绝" in result.data["error"]
        assert destination.read_bytes()==b"old destination"
        assert not list((cfg.sessions_resolved/loop.session_id/"output").glob("export_*"))
        return
    info=json.loads(result.summary);book=load_workbook(destination,data_only=False);cell=book.active.cell(2,1)
    text=case in {"nanoseconds","aware","microseconds","time","duration"}
    if text:assert cell.value==value.isoformat() and cell.data_type=="s"
    elif case=="missing":assert cell.value is None
    elif case=="native_date":assert cell.value.date()==value and cell.data_type=="d"
    else:assert cell.value==value and cell.data_type=="d"
    audit=info["format_audit"]
    assert audit["temporal_as_text_total"]==int(text)
    assert audit["columns"][0]["temporal_as_text_count"]==int(text)
    if text:assert "时间或时长转文本" in info["message"]
    book.close();pd.testing.assert_frame_equal(loop.context.workspace.get("temporal"),frame)


def _export_failure(monkeypatch, destination, output, fmt, phase):
    """Inject one storage/encoding failure; retain actual partial bytes."""
    from pathlib import Path
    from data_agent.tools import data_io
    from data_agent.session import history
    import pandas as pd
    fired = []
    previous_destination = destination.read_bytes() if destination.exists() else None
    if phase == "serialize":
        if fmt == "csv":
            original = pd.DataFrame.to_csv
            def fail(frame, path_or_buf=None, *args, **kwargs):
                if not fired:
                    fired.append(phase)
                    if isinstance(path_or_buf, (str, Path)):
                        Path(path_or_buf).write_bytes(b"partial CSV")
                    elif path_or_buf is not None:
                        path_or_buf.write(b"partial CSV")
                    raise OSError("injected export serialize failure")
                return original(frame, path_or_buf, *args, **kwargs)
            monkeypatch.setattr(pd.DataFrame, "to_csv", fail)
        else:
            method = "_serialize_json_export" if fmt == "json" else "_serialize_excel_export"
            original = getattr(data_io, method)
            def fail(*args, **kwargs):
                value = original(*args, **kwargs)
                if not fired:
                    fired.append(phase)
                    raise OSError("injected export serialize failure")
                return value
            monkeypatch.setattr(data_io, method, fail)
    elif phase in {"temporary", "snapshot"}:
        original = Path.write_bytes
        def fail(path, data):
            committed_destination = destination.exists() and destination.read_bytes() != previous_destination
            selected = (path.parent == destination.parent and path.name.startswith(".atomic-")) if phase == "temporary" else (committed_destination and path.parent == output and (path.name.startswith("export_") or path.name.startswith(".atomic-")))
            if selected and not fired:
                fired.append(phase)
                original(path, b"partial export bytes")
                raise OSError("injected export " + phase + " failure")
            return original(path, data)
        monkeypatch.setattr(Path, "write_bytes", fail)
    elif phase in {"replace", "after_replace"}:
        original = Path.replace
        def fail(path, target):
            if Path(target).resolve() == destination.resolve() and not fired:
                fired.append(phase)
                if phase == "after_replace": original(path, target)
                raise OSError("injected export " + phase + " failure")
            return original(path, target)
        monkeypatch.setattr(Path, "replace", fail)
    else:
        assert phase == "manifest"
        original = history.register_artifact
        def fail(*args, **kwargs):
            value = original(*args, **kwargs)
            if not fired:
                fired.append(phase)
                raise OSError("injected export manifest failure")
            return value
        monkeypatch.setattr(history, "register_artifact", fail)
    return fired


@pytest.mark.parametrize("tool", ["export_data"])
@pytest.mark.parametrize("fmt", ["csv", "json", "excel"])
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("phase", ["serialize", "temporary", "replace", "after_replace", "snapshot", "manifest"])
def test_export_failure_preserves_previous_bytes_artifacts_and_source(engine, monkeypatch, tool, fmt, existing, phase):
    from pathlib import Path
    from data_agent.tools.registry import registry
    import pandas as pd
    loop, cfg = engine
    destination = cfg.workspace_resolved / "data" / ("existing." + {"excel": "xlsx"}.get(fmt, fmt))
    destination.parent.mkdir(parents=True, exist_ok=True)
    args = {"name": "orders", "path": str(destination), "fmt": fmt}
    own = cfg.sessions_resolved / loop.session_id
    if existing:
        prior = native_method_result(loop,tool,args)
        assert not (prior.data or {}).get("error"), prior.summary
    previous = destination.read_bytes() if existing else None
    changed = loop.context.workspace.get("orders").copy(deep=True)
    changed["amount"] += 1
    external_source_write(loop,"orders", changed,restore=True)
    frame = loop.context.workspace.get("orders").copy(deep=True)
    identity = loop.context.workspace.get_data_identity("orders")
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.turns import admit_native_call,bind_turn_owner
    from tests.support.publication_runtime import native_operation_request
    native_operation_request(loop,'导出当前新版本orders；故障不得改写原文件或下载原件。',[tool])
    call=ToolCall('export_original_failure',tool,args)
    dispatch=kernel_request_frame(loop,[tool],proposed=[call])
    admit_native_call(loop,dispatch,call,registry.get(tool),args)
    before = {p.relative_to(own).as_posix(): p.read_bytes() for p in own.rglob("*") if p.is_file()}
    with monkeypatch.context() as fault:
        fired = _export_failure(fault, destination, own / "output", fmt, phase)
        with bind_turn_owner(loop,dispatch):
            result = registry.execute(tool, args)
    assert fired == [phase]
    assert (result.data or {}).get("error"), result.summary
    assert destination.read_bytes() == previous if existing else not destination.exists()
    assert {p.relative_to(own).as_posix(): p.read_bytes() for p in own.rglob("*") if p.is_file()} == before
    assert not list(destination.parent.glob(".atomic-*.tmp"))
    assert loop.context.workspace.get_data_identity("orders") == identity
    pd.testing.assert_frame_equal(loop.context.workspace.get("orders"), frame)


@pytest.mark.parametrize('tool,fmt,phase', [('export_data', 'csv', 'temporary'), ('export_data', 'json', 'snapshot'), ('export_data', 'excel', 'manifest'), ('export_data', 'csv', 'manifest'), ('export_data', 'json', 'temporary'), ('export_data', 'excel', 'snapshot')])
def test_normal_app_failed_export_keeps_old_download_after_version_change_refresh_and_restart(engine, monkeypatch, tool, fmt, phase):
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.tools.report import export_assistant_reply
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.tools.data_io import _record_trust_workflow
    _, cfg = engine
    content = "只将当前experiment完整导出为指定格式文件，提供本次下载。"
    args = {"name": "experiment", "path": "output/current." + {"excel": "xlsx"}.get(fmt, fmt), "fmt": fmt}
    ExportModel=_NativeProductModel
    model = ExportModel(content, "experiment", tool, args, [{"kind": "artifact", "scope": {"datasets": ["experiment"]}}])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = "s3_atomic_" + tool + "_" + fmt + "_" + phase
    loop = manager.get_or_create(sid)
    def install(values):
        frame = pd.DataFrame({"amount": values, "text": ["中文", "original"]})
        with use_agent_context(loop.context):
            if not loop.context.workspace._publication_data_identity('experiment'):
                persist_original_data(loop,"experiment",frame)
            else:
                from tests.support.publication_inputs import load_original_input
                source=cfg.workspace_resolved/'inbox'/'experiment-version.csv'
                source.parent.mkdir(parents=True,exist_ok=True);frame.to_csv(source,index=False)
                loaded,result=load_original_input(loop,source,'experiment',action='reload_data')
                assert loaded and result['status']=='loaded',result
            _record_trust_workflow(session_id=sid, state=loop.context.analysis_state, dataset="experiment", df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path="")
    install([10, 20])
    app = app_with_manager(manager)
    def turn(http):
        response = http.post("/api/chat", json={"session_id": sid, "message": model.content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == "turn_end"]
        assert len(ends) == 1 and ends[0]["status"] == "completed", events
        saved = load_session(sid)["messages"][-1]
        answer = read_answer(sid, saved["answer_ref"])
        assert answer["body"] == saved["content"] == ends[0]["reply_content"]
        return saved, answer
    own = cfg.sessions_resolved / sid; working = own / "output" / ("current." + {"excel": "xlsx"}.get(fmt, fmt))
    with app.test_client() as http:
        first_saved, first = turn(http)
        assert first["requirement_outcomes"][-1]["status"] == "answered", first
        artifact = first["source_snapshot"]["artifacts"][0]
        download_url = "/api/files/sessions/" + sid + "/" + artifact["path"]
        old_download = http.get(download_url).data; old_working = working.read_bytes()
        manifest = (own / "artifacts.json").read_bytes()
        published = {p.name: p.read_bytes() for p in (own / "output").glob("export_*")}
        prior_receipts = {r["id"] for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == tool}
        install([30, 40]); current_identity = loop.context.workspace.get_data_identity("experiment")
        model=_NativeProductModel("将当前experiment新版重新完整导出为指定格式文件，提供本次下载。",
            "experiment",tool,args,[{"kind":"artifact","scope":{"datasets":["experiment"]}}])
        loop.client=loop.auxiliary_llm_client=model
        accepted=deepcopy(loop.context.analysis_state.accepted_answers)
        with monkeypatch.context() as fault:
            fired=_export_failure(fault,working,own/"output",fmt,phase)
            response=http.post("/api/chat",json={"session_id":sid,"message":model.content})
            events = read_sse_events(response)
        assert fired==[phase] and [d["status"] for e,d in events if e=="turn_end"]==["failed"],events
        assert loop.context.analysis_state.accepted_answers==accepted
        assert working.read_bytes() == old_working
        current_manifest = json.loads((own / "artifacts.json").read_bytes())
        previous_manifest = json.loads(manifest)
        assert all(entry in current_manifest for entry in previous_manifest)
        assert [entry for entry in current_manifest if entry["type"] == "file"] == [entry for entry in previous_manifest if entry["type"] == "file"]
        additions = [entry for entry in current_manifest if entry not in previous_manifest]
        assert all(entry["type"] not in {"accepted_answer","file"} for entry in additions)
        assert {p.name: p.read_bytes() for p in (own / "output").glob("export_*")} == published
        assert not list((own / "output").glob(".atomic-*.tmp"))
        assert http.get(download_url).data == old_download
        assert read_answer(sid, first_saved["answer_ref"]) == first
        assert [n for n in model.calls if n!="tool_search"]==["start_analysis",tool]
        assert {r["id"] for r in loop.context.analysis_state.tool_receipts if r["tool_name"] == tool} == prior_receipts
        assert loop.context.workspace.get_data_identity("experiment") == current_identity
        refreshed = http.get("/api/sessions/" + sid).get_json()
        assert {m.get("answer_ref", {}).get("path") for m in refreshed["messages"] if m.get("answer_ref")} >= {first_saved["answer_ref"]["path"]}
        exported = export_assistant_reply(sid, first["body"], "md")
        assert first["body"] in (own / "reports" / exported["artifact_path"].split("/")[-1]).read_text(encoding="utf-8")
    restarted = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app.config["agent_manager"] = restarted
    with app.test_client() as http:
        assert http.get(download_url).data == old_download
        assert any(m.get("answer_ref") == first_saved["answer_ref"] for m in http.get("/api/sessions/" + sid).get_json()["messages"])
    assert read_answer(sid, first_saved["answer_ref"]) == first
