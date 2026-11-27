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
from tests.test_shared_contract_normal_chains import engine as http_engine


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
def test_normal_app_export_format_exact_download_sse_refresh_and_saved_identity(http_engine, tool, case):
    from pathlib import Path
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response
    _, cfg = http_engine
    denied = case in {'positive_inf', 'negative_inf', 'excel_bytes'}
    fmt = 'json' if case in {'positive_inf', 'negative_inf'} else 'excel' if case.startswith('excel_') else case
    content = '只将当前experiment完整导出为指定格式文件，提供本次下载。'
    args = {'name': 'experiment', 'path': 'output/current.' + {'excel': 'xlsx'}.get(fmt, fmt), 'fmt': fmt}
    specs = [{'kind': 'artifact', 'scope': {'datasets': ['experiment']}}]
    ExportModel = _NativeProductModel
    model = ExportModel(content, 'experiment', tool, args, specs,
        authorization_permissions=('export_data','tool_search'),product_filters=[{'kind':'artifact'}],
        expected_result_available=not denied)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = 's3_export_' + tool + '_' + case
    loop = manager.get_or_create(sid)
    frame = pd.DataFrame({'amount': [0.423456789012345, 2.5], 'text': ['中文', 'original']})
    if fmt == 'json':
        frame['amount'] = [1.2345678901234567, 5e-324]
        frame['when'] = [pd.Timestamp('2026-10-11T12:34:56.123456789+08:00'), pd.NaT]
    if case == 'excel_high':
        frame['amount'] = [1.2345678901234567, 2.5]
        frame['large'] = pd.Series([9007199254740993, 42], dtype='Int64')
        frame['text'] = ['=1+1', 'plain']
    if case == 'excel_time':
        frame['when'] = [pd.Timestamp('2026-10-11T12:34:56.123456789+08:00'), pd.NaT]
        frame['elapsed'] = [pd.Timedelta('1 days 00:00:00.123456789'), pd.NaT]
    if case == 'excel_bytes':
        frame['raw_bytes'] = [b'abc', b'def']
    if case in {'positive_inf', 'negative_inf'}:
        frame['amount'] = [float('inf') if case == 'positive_inf' else -float('inf'), 2.5]
    with use_agent_context(loop.context):
        persist_original_data(loop, 'experiment', frame)
        identity = loop.context.workspace._publication_data_identity('experiment')
        from data_agent.tools.data_io import _record_trust_workflow
        _record_trust_workflow(session_id=sid, state=loop.context.analysis_state, dataset='experiment', df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    app = app_with_manager(manager)
    with app.test_client() as http:
        response = http.post('/api/chat', json={'session_id': sid, 'message': content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        if denied:
            assert len(ends) == 1 and ends[0]['status'] == 'failed', events
            assert not loop.context.analysis_state.accepted_answers
            assert not list((cfg.sessions_resolved / sid / 'output').glob('export_*'))
            assert any((m.get('role') == 'tool' and ('Excel导出拒绝' if case == 'excel_bytes' else 'JSON导出拒绝') in m.get('content', '') for m in loop.messages))
            assert not any((r['tool_name'] == tool for r in loop.context.analysis_state.tool_receipts))
            assert not any((m.get('answer_ref') for m in http.get('/api/sessions/' + sid).get_json()['messages']))
            return
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        saved = load_session(sid)['messages'][-1]
        answer = read_answer(sid, saved['answer_ref'])
        assert answer['body'] == saved['content'] == ends[0]['reply_content']
        assert answer['requirement_outcomes'][0]['status'] == 'answered', answer
        req = next((r for r in answer['source_snapshot']['requirements'] if not r['withdrawn']))
        assert published_refs(answer, 'artifact') and (not req['claim_ids'])
        artifact = next((a for a in answer['source_snapshot']['artifacts'] if a['id'] == published_refs(answer, 'artifact')[0]))
        download = http.get('/api/files/sessions/' + sid + '/' + artifact['path'])
        assert download.status_code == 200, artifact
        actual = cfg.sessions_resolved / sid / artifact['path']
        assert download.data == actual.read_bytes()
        if fmt == 'json':
            records = json.loads(download.data)
            assert [r['amount'] for r in records] == frame['amount'].tolist()
            assert [r['when'] for r in records] == [frame.iloc[0]['when'].isoformat(), None]
        elif case == 'excel_time':
            from openpyxl import load_workbook
            workbook = load_workbook(actual, data_only=False)
            sheet = workbook.active
            assert sheet['C2'].value == frame['when'].iloc[0].isoformat() and sheet['C2'].data_type == 's'
            assert sheet['D2'].value == frame['elapsed'].iloc[0].isoformat() and sheet['D2'].data_type == 's'
            assert sheet['C3'].value is None and sheet['D3'].value is None
            assert '时间或时长转文本' in answer['body'] and 'when' in answer['body'] and ('elapsed' in answer['body'])
            workbook.close()
        elif case == 'excel_high':
            from openpyxl import load_workbook
            workbook = load_workbook(actual, data_only=False)
            sheet = workbook.active
            assert sheet['A2'].value == '1.2345678901234567' and sheet['A2'].data_type == 's'
            assert sheet['C2'].value == '9007199254740993' and sheet['C2'].data_type == 's'
            assert sheet['B2'].value == '=1+1' and sheet['B2'].data_type == 's'
            assert sheet['A3'].value == 2.5 and sheet['A3'].data_type == 'n'
            assert '数值转文本' in answer['body'] and 'amount' in answer['body'] and ('large' in answer['body'])
            workbook.close()
        else:
            restored = pd.read_csv(actual) if fmt == 'csv' else pd.read_excel(actual)
            assert restored['amount'].tolist() == frame['amount'].tolist()
            assert restored['text'].tolist() == frame['text'].tolist()
        refreshed = http.get('/api/sessions/' + sid).get_json()
        assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
        working = cfg.sessions_resolved / sid / 'output' / ('current.' + {'excel': 'xlsx'}.get(fmt, fmt))
        working.write_bytes(b'later working file overwrite')
        assert http.get('/api/files/sessions/' + sid + '/' + artifact['path']).data == download.data
    assert [n for n in model.calls if n != 'tool_search'] == ['start_analysis', tool]
    receipt = next((r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == tool))
    assert verified_dispatch_original(loop, receipt)[0]['requirement_ids'] and (not {'plan_id', 'plan_sha256', 'step_id', 'task_id'}.intersection(receipt))
    assert receipt['data_identities']['experiment'] == identity
    if case == 'excel_high':
        from data_agent.agent.publication.facts import load_receipt_result
        with use_agent_context(loop.context):
            _, _, raw, _ = load_receipt_result(session_id=sid, receipt_id=receipt['id'])
        assert raw['format_audit']['numeric_as_text_total'] == 2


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
def test_normal_app_failed_export_keeps_old_download_after_version_change_refresh_and_restart(http_engine, monkeypatch, tool, fmt, phase):
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.tools.data_io import _record_trust_workflow
    _, cfg = http_engine
    content = '只将当前experiment完整导出为指定格式文件，提供本次下载。'
    args = {'name': 'experiment', 'path': 'output/current.' + {'excel': 'xlsx'}.get(fmt, fmt), 'fmt': fmt}
    ExportModel = _NativeProductModel
    model = ExportModel(content, 'experiment', tool, args, [{'kind': 'artifact', 'scope': {'datasets': ['experiment']}}],
        authorization_permissions=('export_data','tool_search'),product_filters=[{'kind':'artifact'}])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    sid = 's3_atomic_' + tool + '_' + fmt + '_' + phase
    loop = manager.get_or_create(sid)

    def install(values):
        frame = pd.DataFrame({'amount': values, 'text': ['中文', 'original']})
        with use_agent_context(loop.context):
            if not loop.context.workspace._publication_data_identity('experiment'):
                persist_original_data(loop, 'experiment', frame)
            else:
                from tests.support.publication_inputs import load_original_input
                source = cfg.workspace_resolved / 'inbox' / 'experiment-version.csv'
                source.parent.mkdir(parents=True, exist_ok=True)
                frame.to_csv(source, index=False)
                loaded, result = load_original_input(loop, source, 'experiment', action='reload_data')
                assert loaded and result['status'] == 'loaded', result
            _record_trust_workflow(session_id=sid, state=loop.context.analysis_state, dataset='experiment', df=frame, applied=[], needs_confirm=[], quality={}, interpretation_data={}, detail_path='')
    install([10, 20])
    app = app_with_manager(manager)

    def turn(http):
        response = http.post('/api/chat', json={'session_id': sid, 'message': model.content})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        saved = load_session(sid)['messages'][-1]
        answer = read_answer(sid, saved['answer_ref'])
        assert answer['body'] == saved['content'] == ends[0]['reply_content']
        return (saved, answer)
    own = cfg.sessions_resolved / sid
    working = own / 'output' / ('current.' + {'excel': 'xlsx'}.get(fmt, fmt))
    with app.test_client() as http:
        first_saved, first = turn(http)
        assert first['requirement_outcomes'][-1]['status'] == 'answered', first
        artifact = first['source_snapshot']['artifacts'][0]
        download_url = '/api/files/sessions/' + sid + '/' + artifact['path']
        old_download = http.get(download_url).data
        old_working = working.read_bytes()
        manifest = (own / 'artifacts.json').read_bytes()
        published = {p.name: p.read_bytes() for p in (own / 'output').glob('export_*')}
        prior_receipts = {r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == tool}
        install([30, 40])
        current_identity = loop.context.workspace.get_data_identity('experiment')
        model = _NativeProductModel('将当前experiment新版重新完整导出为指定格式文件，提供本次下载。', 'experiment', tool, args, [{'kind': 'artifact', 'scope': {'datasets': ['experiment']}}],
            authorization_permissions=('export_data','tool_search'),product_filters=[{'kind':'artifact'}],expected_result_available=False)
        loop.client = loop.auxiliary_llm_client = model
        accepted = deepcopy(loop.context.analysis_state.accepted_answers)
        with monkeypatch.context() as fault:
            fired = _export_failure(fault, working, own / 'output', fmt, phase)
            response = http.post('/api/chat', json={'session_id': sid, 'message': model.content})
            events = read_sse_events(response)
        assert fired == [phase] and [d['status'] for e, d in events if e == 'turn_end'] == ['failed'], events
        assert loop.context.analysis_state.accepted_answers == accepted
        assert working.read_bytes() == old_working
        current_manifest = json.loads((own / 'artifacts.json').read_bytes())
        previous_manifest = json.loads(manifest)
        assert all((entry in current_manifest for entry in previous_manifest))
        assert [entry for entry in current_manifest if entry['type'] == 'file'] == [entry for entry in previous_manifest if entry['type'] == 'file']
        additions = [entry for entry in current_manifest if entry not in previous_manifest]
        assert all((entry['type'] not in {'accepted_answer', 'file'} for entry in additions))
        assert {p.name: p.read_bytes() for p in (own / 'output').glob('export_*')} == published
        assert not list((own / 'output').glob('.atomic-*.tmp'))
        assert http.get(download_url).data == old_download
        assert read_answer(sid, first_saved['answer_ref']) == first
        assert [n for n in model.calls if n != 'tool_search'] == ['start_analysis', tool]
        assert {r['id'] for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == tool} == prior_receipts
        assert loop.context.workspace.get_data_identity('experiment') == current_identity
        refreshed = http.get('/api/sessions/' + sid).get_json()
        assert {m.get('answer_ref', {}).get('path') for m in refreshed['messages'] if m.get('answer_ref')} >= {first_saved['answer_ref']['path']}
    restarted = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app.config['agent_manager'] = restarted
    with app.test_client() as http:
        assert http.get(download_url).data == old_download
        assert any((m.get('answer_ref') == first_saved['answer_ref'] for m in http.get('/api/sessions/' + sid).get_json()['messages']))
    assert read_answer(sid, first_saved['answer_ref']) == first


from tests.support.execution_authorization import business_scope as scope
from tests.support.publication_runtime import native_tool_receipt
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('fmt',['csv','excel','json'])
@pytest.mark.parametrize('mode,visible',[
    ('unrestricted',True),('all_fields',True),('amount_only',False),
    ('aggregate_only',False),('window_union',True),('window_excludes_last',False),('unknown_date',False)])
def test_data_export_disclosure_uses_actual_complete_fields_and_each_original_row(core_engine,monkeypatch,tmp_path,fmt,mode,visible):
    import hashlib
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import collect_products,tool_display_projection
    from data_agent.agent.execution_authorization import receipt_output_scope
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.session.public_messages import public_artifacts
    from data_agent.session.history import list_artifacts
    from data_agent.web.app import create_app
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    original=pd.DataFrame({'when':['2026-09-01','2026-09-10','2026-09-10'],
                           'person':['Alice','Bob','Carol'],'amount':[10,20,30]})
    if mode=='unknown_date':original.loc[1,'when']=None
    persist_original_data(loop,'export_source',original)
    native_operation_request(loop,'Export the authorized original table; disclose only the selected complete output scope.',
                             ['export_data'])
    permission=scope(datasets=('export_source',),operations=('data_export',))
    if mode!='unrestricted':
        row_scope=None
        if mode.startswith('window_') or mode=='unknown_date':
            row_scope={'period_a':'2026-09-01~2026-09-01',
                       'period_b':'2026-09-02~2026-09-02' if mode=='window_excludes_last' else '2026-09-10~2026-09-10',
                       'filters':{'date_column':'when'}}
        permission['output_limits']=[{'source_ref':'export_source',
            'fields':['amount'] if mode=='amount_only' else list(original.columns),
            'row_scope':row_scope,'granularities':['aggregate'] if mode=='aggregate_only' else ['records']}]
    args={'name':'export_source','path':'output/working.'+{'excel':'xlsx'}.get(fmt,fmt),'fmt':fmt}
    author=authorize_existing_request(loop,permitted=('export_data',),business_scope=permission,
        proposed=[ToolCall('export_original','export_data',args)])
    rid,result=native_tool_receipt(loop,'registry','export_data',args)
    assert rid and result['shape']=={'rows':3,'columns':3}
    assert result['output_scope']=={'granularity':'records','fields':list(original.columns),'row_scope':None}
    root=cfg.sessions_resolved/loop.session_id
    path=cfg.sessions_resolved.parent/result['artifact_path']
    raw=path.read_bytes()
    assert result['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    actual=pd.read_csv(path) if fmt=='csv' else pd.read_excel(path) if fmt=='excel' else pd.read_json(path)
    assert actual['amount'].tolist()==[10,20,30] and actual['person'].tolist()==['Alice','Bob','Carol']
    assert len(actual)==3 and actual['when'].notna().sum()==(2 if mode=='unknown_date' else 3)
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,
        receipt_ids={rid},_with_rows=True)
    artifact,=artifacts
    assert artifact['target']['output_scope']==result['output_scope']
    scope_original,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(scope_original,grants,authorization,rows,claims,artifacts,effects)
    assert (artifact['id'] not in excluded) is visible
    public=tool_display_projection(loop.context,receipt,{'summary':json.dumps(result,ensure_ascii=False)})
    assert (result['artifact_path'] in public['summary']) is visible
    loop._auto_save()
    state=(root/'analysis_state.json').read_bytes()
    warm=public_artifacts(loop.session_id,context=loop.context)
    cold=Context().run(lambda:public_artifacts(loop.session_id))
    for reader,projected in (('warm',warm),('cold',cold)):
        assert any(row.get('id')==artifact['id'] for row in projected) is visible,(reader,projected)
    with create_app().test_client() as http:
        for url in ('/api/artifacts/'+loop.session_id,'/api/sessions/'+loop.session_id+'/artifacts-list'):
            response=http.get(url)
            assert response.status_code==200
            assert any(row.get('id')==artifact['id'] for row in response.get_json()) is visible
        downloaded=http.get('/api/files/'+result['artifact_path'])
        assert downloaded.status_code==(200 if visible else 403)
        if visible:assert downloaded.data==raw
        from urllib.parse import urlencode
        query=urlencode({'session_id':loop.session_id,'receipt_id':rid})
        from pathlib import Path
        working_reference='sessions/'+loop.session_id+'/output/'+Path(result['destination']).name
        for reference in (working_reference,working_reference.replace('/output/','/output/../output/')):
            assert http.get('/api/files/'+reference).status_code==403
            working=http.get('/api/files/'+reference+'?'+query)
            assert working.status_code==(200 if visible else 403)
            if visible:assert working.data==raw
        assert http.get('/api/files/'+working_reference+'?'+urlencode({'session_id':loop.session_id,'receipt_id':'missing'})).status_code==403
    assert path.read_bytes()==raw and (root/'analysis_state.json').read_bytes()==state
    assert len(author.requests)==1 and len(list_artifacts(loop.session_id))==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'export_source'),original)
    (tmp_path/'export-disclosure-original.json').write_text(json.dumps({
        'result':result,'public':cold,'expected_visible':visible,'original_sha256':result['sha256']},ensure_ascii=False),encoding='utf-8')


@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('limit,allowed',[
    ('all_fields',True),('amount_only',False),('window_union',True),
    ('window_excludes_last',False),('unknown_date',False)])
def test_export_source_acl_checks_all_copied_columns_and_each_row_before_writing(core_engine,limit,allowed,route):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    original=pd.DataFrame({'when':['2026-09-01','2026-09-10','2026-09-10'],
                           'person':['Alice','Bob','Carol'],'amount':[10,20,30]})
    if limit=='unknown_date':original.loc[1,'when']=None
    persist_original_data(loop,'copy_source',original)
    native_operation_request(loop,'Export the complete original table only if all copied columns and rows are within the source ACL.',
                             ['export_data'])
    permission=scope(datasets=('copy_source',),operations=('data_export',))
    grant=permission['sources'][0]
    grant['fields']=['amount'] if limit=='amount_only' else list(original.columns)
    if limit.startswith('window_') or limit=='unknown_date':
        grant['row_scope']={'period_a':'2026-09-01~2026-09-01',
            'period_b':'2026-09-02~2026-09-02' if limit=='window_excludes_last' else '2026-09-10~2026-09-10',
            'filters':{'date_column':'when'}}
    args={'name':'copy_source','path':'output/source_acl.csv','fmt':'csv'}
    author=authorize_existing_request(loop,permitted=('export_data',),business_scope=permission,
        proposed=[ToolCall('copy_all','export_data',args)])
    entered=[]
    rid,result=native_tool_receipt(loop,route,'export_data',args,before_execute=lambda:entered.append('actual export'))
    assert bool(rid) is allowed and bool(entered) is allowed
    if allowed:
        file=cfg.sessions_resolved.parent/result['artifact_path']
        exported=pd.read_csv(file)
        assert exported['amount'].tolist()==[10,20,30] and exported['person'].tolist()==['Alice','Bob','Carol']
        assert result['output_scope']['fields']==list(original.columns)
    else:
        assert result['error_type']=='execution_not_authorized'
        assert not (cfg.sessions_resolved/loop.session_id/'output'/'source_acl.csv').exists()
        assert not [r for r in loop.context.analysis_state.tool_receipts if r['tool_name']=='export_data']
    assert len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'copy_source'),original)


@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('target',['proof','transcript','answer','registered_copy','download','lost_download'])
def test_export_working_destination_cannot_replace_originals_and_later_legal_export_keeps_same_c14(core_engine,route,target):
    import hashlib
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.compact import write_transcript
    from data_agent.session.history import list_artifacts,register_artifact
    from data_agent.web.app import create_app
    from tests.test_completed_business_continuation import completed_original
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    original_answer=None
    if target=='answer':
        _,_,reference,accepted,raw=completed_original(loop,cfg)
        original_answer=(reference,accepted,raw)
    persist_original_data(loop,'export_source',pd.DataFrame({'amount':[10,20]}))
    native_operation_request(loop,'Export the exact two original amount rows to a legal working file, preserving all published downloads and private proof originals.', ['export_data'])
    permission=scope(datasets=('export_source',),operations=('data_export',))
    arguments={'name':'export_source','path':'output/working.csv','fmt':'csv'}
    author=authorize_existing_request(loop,permitted=['export_data'],business_scope=permission,
        proposed=[ToolCall('first_working_copy','export_data',arguments)])
    rid,result=native_tool_receipt(loop,'registry','export_data',arguments)
    assert rid and result['output_scope']=={'granularity':'records','fields':['amount'],'row_scope':None}
    own=cfg.sessions_resolved/loop.session_id
    published=cfg.sessions_resolved.parent/result['artifact_path'];published_raw=published.read_bytes()
    assert pd.read_csv(published)['amount'].tolist()==[10,20]
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    if target=='proof':path=own/receipt['detail_ref']['path']
    elif target=='transcript':path=write_transcript(loop.session_id,loop.messages)
    elif target=='answer':path=own/original_answer[0]['path']
    elif target=='registered_copy':
        path=own/'output'/'working.csv'
        register_artifact(loop.session_id,'sessions/'+loop.session_id+'/output/working.csv','file','Registered original')
    else:path=published
    before=path.read_bytes();manifest=own/'artifacts.json';manifest_raw=manifest.read_bytes()
    identity=loop.context.workspace._publication_data_identity('export_source')
    try:
        if target=='lost_download':
            manifest.write_text(json.dumps([row for row in list_artifacts(loop.session_id) if row['path']!=result['artifact_path']]),encoding='utf-8')
            with create_app().test_client() as http:
                assert http.get('/api/files/'+result['artifact_path']).status_code==403
        entered=[]
        refused,failed=native_tool_receipt(loop,route,'export_data',{
            'name':'export_source','path':'sessions/'+loop.session_id+'/'+path.relative_to(own).as_posix(),'fmt':'csv'},
            before_execute=lambda:entered.append('export producer'))
        assert not refused and not entered and failed['error_type']=='execution_not_authorized'
        assert path.read_bytes()==before and published.read_bytes()==published_raw
        assert loop.context.workspace._publication_data_identity('export_source')==identity
    finally:manifest.write_bytes(manifest_raw)
    working=cfg.project_resolved/'independent_working.csv'
    working.parent.mkdir(parents=True,exist_ok=True);working.write_bytes(b'amount\n999\n')
    later,exported=native_tool_receipt(loop,route,'export_data',{'name':'export_source','path':str(working),'fmt':'csv'})
    assert later and pd.read_csv(working)['amount'].tolist()==[10,20]
    assert exported['artifact_path']!=result['artifact_path']
    assert published.read_bytes()==published_raw and 'sha256:'+hashlib.sha256(published_raw).hexdigest()==result['sha256']
    assert path.read_bytes()==before
    assert read_original_frame(loop,'export_source')['amount'].tolist()==[10,20]
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='export_data'])==2
    assert len(author.requests)==1
    if original_answer:
        from data_agent.agent.publication.accepted_answers import read_answer
        reference,accepted,raw=original_answer
        assert (own/reference['path']).read_bytes()==raw and read_answer(loop.session_id,reference)==accepted


@pytest.mark.parametrize('route',['registry','direct'])
def test_shared_project_working_copies_require_their_exact_receipt_and_original_scope(http_engine,route):
    import hashlib
    import json
    import pandas as pd
    from contextvars import Context
    from types import SimpleNamespace
    from urllib.parse import urlencode
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    from data_agent.llm.client import ToolCall
    from data_agent.session.workspace import Workspace
    from data_agent.session.history import list_artifacts
    from data_agent.web.app import create_app
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    first,cfg=http_engine
    destination=cfg.project_resolved/'shared_export.csv'
    destination.parent.mkdir(parents=True,exist_ok=True)
    other=AgentLoop(client=object(),session_id='independent_export_session')
    other.context.workspace=Workspace()
    outputs=[];authors=[]
    for loop,restricted in ((first,True),(other,False)):
        with use_agent_context(loop.context):
            persist_original_data(loop,'export_source',pd.DataFrame({'amount':[10,20]}))
            args={'name':'export_source','path':str(destination),'fmt':'csv'}
            native_operation_request(loop,'Export this selected original table; preserve its independent disclosure scope.', ['export_data'])
            permission=scope(datasets=('export_source',),operations=('data_export',))
            if restricted:permission['output_limits']=[{'source_ref':'export_source','fields':None,'row_scope':None,'granularities':['aggregate']}]
            author=authorize_existing_request(loop,permitted=['export_data'],business_scope=permission,
                proposed=[ToolCall('shared_working_copy','export_data',args)])
            rid,result=native_tool_receipt(loop,route,'export_data',args)
            assert rid and result['shape']=={'rows':2,'columns':1}
            assert pd.read_csv(destination)['amount'].tolist()==[10,20]
            loop._auto_save();outputs.append((loop,rid,result));authors.append(author)
    raw=destination.read_bytes();assert outputs[0][2]['sha256']==outputs[1][2]['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()
    unrelated=cfg.project_resolved/'same_bytes_other_source.csv';unrelated.write_bytes(raw)
    original_manifest=list_artifacts(other.session_id)
    def check(warm):
        app=create_app()
        if warm:app.config['agent_manager']=SimpleNamespace(get=lambda sid:next((loop for loop in (first,other) if loop.session_id==sid),None))
        with app.test_client() as http:
            for loop,rid,result in outputs:
                query=urlencode({'session_id':loop.session_id,'receipt_id':rid})
                for name in ('shared_export.csv','./shared_export.csv','folder/../shared_export.csv'):
                    bare='/api/files/'+name
                    assert http.get(bare).status_code==403
                    response=http.get(bare+'?'+query)
                    assert response.status_code==(403 if loop is first else 200)
                    if loop is other:assert response.data==raw
                assert http.get('/api/files/same_bytes_other_source.csv?'+query).status_code==403
                other_rid=outputs[1 if loop is first else 0][1]
                assert http.get('/api/files/shared_export.csv?'+urlencode({'session_id':loop.session_id,'receipt_id':other_rid})).status_code==403
                formal=http.get('/api/files/'+result['artifact_path'])
                assert formal.status_code==(403 if loop is first else 200)
                if loop is other:assert formal.data==raw
            destination.write_bytes(b'amount\n999\n')
            try:
                second_query=urlencode({'session_id':other.session_id,'receipt_id':outputs[1][1]})
                assert http.get('/api/files/shared_export.csv?'+second_query).status_code==403
                formal=http.get('/api/files/'+outputs[1][2]['artifact_path'])
                assert formal.status_code==200 and formal.data==raw
            finally:destination.write_bytes(raw)
    check(True);Context().run(lambda:check(False))
    # Losing the exact formal registration never falls back to the mutable copy.
    index=cfg.sessions_resolved/other.session_id/'artifacts.json';index_raw=index.read_bytes()
    try:
        index.write_text('[]',encoding='utf-8')
        with create_app().test_client() as http:
            query=urlencode({'session_id':other.session_id,'receipt_id':outputs[1][1]})
            assert http.get('/api/files/shared_export.csv?'+query).status_code==403
            assert http.get('/api/files/'+outputs[1][2]['artifact_path']).status_code==403
    finally:index.write_bytes(index_raw)
    assert list_artifacts(other.session_id)==original_manifest and destination.read_bytes()==raw and unrelated.read_bytes()==raw
    assert all(len(author.requests)==1 for author in authors)
    assert all(len(loop.context.analysis_state.tool_receipts)==1 for loop in (first,other))
