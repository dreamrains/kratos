from tests.support.publication_inputs import persist_original_data
from tests.support.publication_inputs import verified_dispatch_original
"""Original data previews, diagnostics, and the boundary of method readiness."""
from data_agent.tools.registry import registry

import hashlib
import json

import pytest

from tests.support.publication_runtime import (
    _NativeProductModel,
    app_with_manager,
    published_refs,
    read_sse_events,
    upload_csv,
)
from tests.support.review_observation import observe_review
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_shared_contract_normal_chains import engine as http_engine


@pytest.mark.parametrize('tool,case,compact', [('quick_profile', 'unused_missing', False), ('quick_profile', 'infinite', True), ('assess_readiness', 'infinite', False), ('assess_readiness', 'regular', False)])
def test_normal_app_diagnostic_actual_columns_method_boundary_sse_save_refresh_export(http_engine, tool, case, compact):
    import hashlib, pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    frame = pd.DataFrame({'amount': [1.0, 2.0, 3.0]})
    if case == 'infinite':
        frame.loc[1, 'amount'] = float('inf')
    if case == 'unused_missing':
        frame['unused'] = None
    args = {'name': 'experiment', **({'compact': compact} if tool == 'quick_profile' else {'intent': 'classification'})}
    params = {'profile_compact': compact} if tool == 'quick_profile' else {'readiness_intent': 'classification'}
    status_key = 'readiness' if tool == 'quick_profile' else 'overall'
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'parameters': dict(params, diagnostic_output=key)}} for key in ['column_diagnostics', status_key]]
    content = '请载入上传数据为experiment，交付列级基础诊断和检查状态；无关列问题不能阻断独立分析，诊断不代表任何方法前提已验证。'
    model = _NativeProductModel(content, 'experiment', tool, args, specs)
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = 's3_diagnostic49_' + tool + '_' + case
    data = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = upload_csv(http, data, 'experiment.csv')
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(data).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][0]['status'] == 'answered', answer
    req = answer['source_snapshot']['requirements'][0]
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in published_refs(answer, 'claim')]
    values = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in claims}
    assert values[status_key] == 'ready_with_warnings'
    assert values['column_diagnostics']['amount']['source_rows'] == 3
    assert values['column_diagnostics']['amount']['nonfinite_count'] == (1 if case == 'infinite' else 0)
    if case == 'unused_missing':
        assert values['column_diagnostics']['unused']['missing_count'] == 3
    assert '具体可行性由所选方法' in answer['body'] and '不授予统计、预测或因果验证' in answer['body']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == tool))
    assert verified_dispatch_original(manager.get(sid), receipt)[0]['requirement_ids'] and (not {'plan_id', 'plan_sha256', 'step_id', 'task_id'}.intersection(receipt)) and (receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']])


@pytest.mark.parametrize("n", [-1, 0, 51, 100, True, 1.5, "10", None])
def test_preview_rejects_unsupported_requested_row_count_before_reading(engine, monkeypatch, n):
    from data_agent.tools import data_understand
    called = []
    monkeypatch.setattr(data_understand, "get_df", lambda name: called.append(name))
    result = registry.execute("preview_data", {"name": "orders", "n": n})
    assert (result.data or {}).get("error"), result.summary
    assert called == []


@pytest.mark.parametrize("case,n,total,expected", [("default", None, 60, 10), ("one", 1, 60, 1), ("ten", 10, 60, 10), ("limit", 50, 60, 50), ("short", 50, 3, 3), ("empty", 10, 0, 0)])
def test_preview_original_values_order_and_explicit_requested_returned_source_scope(engine, case, n, total, expected):
    import pandas as pd
    loop, _ = engine
    frame = pd.DataFrame({"row_id": range(total), "amount": [0.423456789012345] * total})
    persist_original_data(loop,"preview_source", frame)
    identity = loop.context.workspace._publication_data_identity("preview_source")
    assert identity and identity["version_id"]
    args = {"name": "preview_source"}
    if n is not None: args["n"] = n
    from tests.support.publication_runtime import native_method_result
    result = native_method_result(loop,"preview_data",args)
    data = result.data
    assert not (data or {}).get("error"), result.summary
    assert data["data"] == frame.head(expected).to_dict("records")
    assert data["rows"] == expected and data["shape"] == {"rows": total, "columns": 2}
    assert data["observation"] == {"requested_rows": 10 if n is None else n, "returned_rows": expected, "source_rows": total, "preview_limit": 50, "row_order": "current_dataset_order", "scope": "first_rows"}
    assert "预览" in result.summary and "请求" in result.summary and "实际" in result.summary and "源表" in result.summary
    pd.testing.assert_frame_equal(loop.context.workspace.get("preview_source"), frame)
    assert loop.context.workspace._publication_data_identity("preview_source") == identity


@pytest.mark.parametrize("fault", ["value", "order", "rows", "columns", "shape", "requested", "returned", "total"])
def test_preview_closed_adapter_rejects_changed_records_or_scope(engine, monkeypatch, fault):
    from copy import deepcopy
    from data_agent.agent.publication import native
    loop, _ = engine
    rid, _ = execute(loop, "preview_data", {"name": "orders", "n": 2})
    original = native.load_receipt_result
    def changed(**kwargs):
        context, receipt, result, binding = original(**kwargs); result = deepcopy(result)
        if fault == "value": result["data"][0]["amount"] = 999
        elif fault == "order": result["data"].reverse()
        elif fault == "rows": result["rows"] = 99
        elif fault == "columns": result["columns"] = ["other"]
        elif fault == "shape": result["shape"]["rows"] = 999
        else: result.setdefault("observation", {})[{"requested": "requested_rows", "returned": "returned_rows", "total": "source_rows"}[fault]] = 999
        return context, receipt, result, binding
    monkeypatch.setattr(native, "load_receipt_result", changed)
    with pytest.raises(ValueError): native.resolve_native_products(session_id=loop.session_id, receipt_id=rid)[0]


@pytest.mark.parametrize("phase", ["idle", "error"])
def test_preview_cannot_read_record_values_in_forbidden_scope(engine, phase):
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot, ensure_tool_allowed_for_scope
    loop, _ = engine
    loop._reset_turn_tracking()
    scope = WorkspaceScopeSnapshot(phase=phase, session_id=loop.session_id,
                                   project_name=loop.context.project_name)
    assert not ensure_tool_allowed_for_scope(registry,scope,"preview_data",{"name":"orders","n":2}).allowed
    with loop.context.bind_workspace_scope(scope):
        assert loop.context.workspace.get("orders") is None


@pytest.mark.parametrize('case', ['default','one','two','short','limit','empty','rejected','mismatched_count'])
def test_normal_app_preview_original_count_sse_review_save_and_refresh(http_engine, case):
    import pandas as pd
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    _, cfg = http_engine
    total = 0 if case == 'empty' else 3 if case == 'short' else 60
    n = 1 if case == 'one' else 50 if case in {'limit', 'short'} else 100 if case == 'rejected' else 10
    if case in {'two','mismatched_count'}:
        n = 2
    requested = 1 if case == 'mismatched_count' else n
    expected = min(n, total)
    frame = pd.DataFrame({'row_id': range(total), 'amount': range(total)})
    content = '预览上传数据，将其命名为experiment；按源表当前顺序提供前' + str(requested) + '行，并说明请求行数、实际返回数和源表总行数，不能把预览说成全表交付。'
    if case == 'two':
        content = '交付当前前两行预览'
    params = {} if case == 'rejected' else {'preview_n': n}
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'parameters': dict(params, preview_output=output)}} for output in ['data', 'observation']]
    args = {'name': 'experiment'}
    if case != 'default':
        args['n'] = n

    class PreviewReviewModel(_NativeProductModel):

        def observe_host_review(self, review):
            super().observe_host_review(review)
            part, = [p for p in review['parts'] if p.get('request_root')]
            assert part['text'] == content
            previews = [c for c in review['claims'] if c.get('target', {}).get('tool') == 'preview_data']
            if case == 'rejected':
                assert n == 100 and (not previews)
            else:
                products = [c for c in previews if c['target'].get('business_product', {}).get('kind') == 'table']
                assert len(products) == 2
                values = {c['target']['business_product']['parameters']['preview_output']: c['value'] for c in products}
                assert all((c['target']['dataset'] == 'experiment' and c['target']['parameters'] == registry.get(c['target']['tool']).effective_arguments(args) and (c['target']['business_product']['parameters']['preview_n'] == n) for c in products))
                assert values['data'] == [{'row_id': i, 'amount': i} for i in range(expected)]
                assert values['observation'] == {'preview_limit': 50, 'requested_rows': n, 'returned_rows': expected, 'row_order': 'current_dataset_order', 'scope': 'first_rows', 'source_rows': total}

        def review_live(self, view):
            part, = [p for p in view['parts'].values() if p.get('kind') == 'request']
            assert part['text'] == content
            products = [c for c in view['claims'] if c['id'] in
                        {row['source'] for row in view['products'].values() if row['kind']=='claim'}]
            counts = [c['value'] for c in products if isinstance(c['value'],dict)
                      and 'requested_rows' in c['value']]
            if case == 'rejected':
                assert not counts
            else:
                assert counts and counts[0]['requested_rows'] == n
                assert (counts[0]['requested_rows'] == requested) == (case != 'mismatched_count')
            if expected and case not in {'rejected', 'mismatched_count'}:
                rows, = [row for row in view['parts'].values()
                         if row.get('presentation_position', {}).get('readonly')]
                assert json.loads(rows['text']) == frame.head(expected).to_dict('records')
                self.review_execution_data.add(rows['text'])
            response = super().review_live(view)
            if case in {'rejected','mismatched_count'}:
                doc = json.loads(response.text)
                for row in doc['decisions'].values():
                    row['reason'] = ('本次前100行预览未计算；数据载入不代替所请求的预览结果。'
                                     if case == 'rejected' else '原问要求一行，实际选入的预览是两行。')
                response.text = json.dumps(doc, ensure_ascii=False)
            return response
    model = PreviewReviewModel(content, 'experiment', 'preview_data', args, specs, expected_result_available=case not in {'rejected','mismatched_count'})
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = app_with_manager(manager)
    sid = 's3_preview_' + case
    raw = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http, observe_review(model):
        ticket = upload_csv(http, raw, 'preview.csv')
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = read_sse_events(response)
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    status = answer['requirement_outcomes'][0]['status']
    if case == 'rejected':
        assert status == 'failed', answer
    elif case == 'mismatched_count':
        assert status in {'partial','failed'}, answer
    else:
        assert status == 'answered', answer
    assert answer['audit_status'] == 'reviewed' and len(model.audit_requests) == 1
    if case == 'rejected':
        coverage = [t for t in answer['render_trace'] if t['kind'] == 'request']
        assert len(coverage) == 1 and coverage[0]['disposition'] in {'reject','gap'}
        assert not published_refs(answer,'claim')
        assert '100' in model.audit_requests[0]['parts'][next(iter(model.audit_requests[0]['parts']))]['text']
        rejected = [m for m in load_session(sid)['messages'] if m.get('role') == 'tool' and m.get('name') == 'preview_data']
        assert len(rejected) == 1
        issue, _ = json.JSONDecoder().raw_decode(rejected[0]['content'])
        assert issue['code'] == 'invalid_tool_arguments' and issue['phase'] == 'admission' and (issue['path'] == ['n'])
        assert any((error['path'] == ['n'] and '100' in error['message'] and ('50' in error['message']) for error in json.loads(issue['error'])))
        assert not any((c['target']['tool'] == 'preview_data' for c in answer['source_snapshot']['claims']))
        assert not any((r['tool_name'] == 'preview_data' for r in manager.get(sid).context.analysis_state.tool_receipts))
    else:
        values = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in answer['source_snapshot']['claims'] if c['target']['tool'] == 'preview_data'}
        assert values['data'] == frame.head(expected).to_dict('records')
        assert values['observation']['requested_rows'] == n and values['observation']['returned_rows'] == expected and (values['observation']['source_rows'] == total)
        if case != 'mismatched_count':
            assert '预览' in answer['body'] and '全表' in answer['body']
        receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'preview_data'))
        assert verified_dispatch_original(manager.get(sid), receipt)[0]['requirement_ids'] and (not {'plan_id', 'plan_sha256', 'step_id', 'task_id'}.intersection(receipt)) and (receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']])
    assert [name for name in model.calls if name != 'tool_search'] == ['load_data', 'preview_data']
    if case not in {'rejected','mismatched_count'}:
        selected = published_refs(answer, 'claim')
        assert any(c['id'] in selected and c['value'] == frame.head(expected).to_dict('records')
                   for c in answer['source_snapshot']['claims'])
    loaded = [r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'load_data']
    assert len(loaded) == 1 and loaded[0]['arguments'] == {'source': 'upload:' + ticket['upload_id'], 'name': 'experiment'}
    assert ticket['filename'] == 'preview.csv'
    upload_directory = cfg.sessions_resolved / sid / 'uploads' / ticket['upload_id']
    upload_path = upload_directory / ticket['filename']
    record_path = upload_directory / 'upload.json'
    assert upload_directory.resolve().is_relative_to((cfg.sessions_resolved / sid).resolve())
    assert not upload_directory.is_symlink() and (not upload_path.is_symlink()) and (not record_path.is_symlink())
    original_record = json.loads(record_path.read_text(encoding='utf-8'))
    assert original_record['status'] == 'claimed' and original_record['session_id'] == sid
    assert original_record['upload_id'] == ticket['upload_id'] and original_record['filename'] == ticket['filename']
    assert upload_path.read_bytes() == raw
    assert original_record['size'] == ticket['size'] == len(raw)
    assert original_record['sha256'] == ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
    source_id = 'sha256:' + hashlib.sha256(str(upload_path.resolve()).encode('utf-8')).hexdigest()
    assert loaded[0]['operation_binding']['input_file']['source_id'] == source_id
    assert loaded[0]['data_identities']['experiment']['source_origins'] == [{'kind': 'uploaded_file', 'file_sha256': ticket['sha256'], 'source_id': source_id, 'session_id': sid}]
    assert loaded[0]['operation_binding']['input_file']['sha256'] == ticket['sha256']
    assert loaded[0]['data_identities']['experiment']['source_origins'][0]['file_sha256'] == ticket['sha256']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
