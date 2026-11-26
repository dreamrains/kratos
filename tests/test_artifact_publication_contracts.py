from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Artifact, publication, chart, and sandbox contracts; no Provider required."""
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pandas as pd
import pytest
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data, read_original_frame
from tests.support.publication_runtime import native_operation_request, native_tool_receipt, native_method_result


@pytest.fixture
def context(tmp_path, monkeypatch):
    from data_agent.agent.context import AgentContext, use_agent_context
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.config import get_config
    from data_agent.session.workspace import Workspace
    cfg = get_config()
    monkeypatch.setattr(cfg, "sessions_dir", tmp_path / "sessions")
    monkeypatch.setattr(cfg, "workspace_dir", tmp_path / "workspace")
    ctx = AgentContext(session_id="artifact-contracts", workspace=Workspace())
    ctx.analysis_state = AnalysisSessionState(session_id=ctx.session_id)
    with use_agent_context(ctx):
        yield ctx


def test_stdout_dictionary_and_nested_details_remain_annotations_without_a_typed_result():
    from data_agent.tools.evidence_statistics import _project_computed_statistics
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    # Keep the original NumPy repr and numbers. Stdout is retained verbatim,
    # never parsed into a typed result or a proof of these measurements.
    stdout = "{'rows': np.int64(71), 'total': np.float64(1818.0)}\n"
    values = [('run_python', {'output':stdout}, {'receipt_id':'r1'}, {'code':'print(result)'}),
              ('quick_profile', {'shape':[71,7],'quality':{'missing':0}}, {'receipt_id':'r2'}, {'name':'orders'})]
    payload = {'statistical_details':{'sample_size':999,'significance':'p<0.01'}}
    _project_computed_statistics(payload,values)
    _mark_statistical_detail_status(payload)
    assert 'run_python' not in payload['metrics']
    assert payload['metrics']['quick_profile']['shape']==[71,7]
    assert payload['reported_statistical_details']=={'sample_size':999,'significance':'p<0.01'}
    assert 'significance' not in payload['statistical_detail_required_fields']
    assert payload.get('sample_size')!=999
    assert payload['statistical_inference'] is False
    assert payload['statistical_detail_status']=='missing'
    assert values[0][1]['output']==stdout


def test_untyped_stdout_stays_unverified_with_actionable_detail():
    from data_agent.tools.evidence_statistics import _project_computed_statistics
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    payload = {'metrics':{'invented':999},'statistical_details':{'metrics':{'invented':999}}}
    _project_computed_statistics(payload,[('run_python',{'output':'rows=71\ntotal=1818\n'},
        {'receipt_id':'r'},{'code':"print('rows=71')"})])
    _mark_statistical_detail_status(payload)
    assert payload['statistical_detail_status']=='missing'
    assert not payload.get('metrics')
    assert payload['statistical_projection_gaps'][0]['reason']=='untyped_sandbox_output'


def test_evidence_paths_are_immutable_and_registration_is_atomic(context):
    from data_agent.tools.analysis_flow import _write_analysis_artifact
    from data_agent.session.history import list_artifacts
    from data_agent.tools.file_ops import _safe_path
    from contextvars import copy_context
    payloads = [{"id": f"ev-{i}", "claim": f"claim {i}"} for i in range(12)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = [pool.submit(copy_context().run, _write_analysis_artifact, 'evidence_record', p)
                   for p in payloads]
        results = [future.result() for future in pending]
    assert len({r["saved"] for r in results}) == 12
    for result, payload in zip(results, payloads):
        assert json.loads(_safe_path(result["saved"]).read_text(encoding="utf8")) == payload
    assert len(list_artifacts(context.session_id)) == 12
    repeated = _write_analysis_artifact("evidence_record", payloads[0])
    assert repeated["saved"] == results[0]["saved"]
    assert len(list_artifacts(context.session_id)) == 12
    revised = _write_analysis_artifact("evidence_record", {**payloads[0], "claim": "revision"})
    assert revised["saved"] != repeated["saved"]
    assert json.loads(_safe_path(repeated["saved"]).read_text(encoding="utf8")) == payloads[0]


def test_read_file_pages_survive_agent_compaction_without_recursive_refs(engine):
    from data_agent.tools.registry import ToolResult
    loop, cfg = engine
    native_operation_request(loop, '运行封闭的长文本构造并完整分页读取其本会话工具原件，不读取数据表。',
                             ['run_python', 'read_file'])
    receipt, result = native_tool_receipt(loop, 'registry', 'run_python',
        {'code': "result={'payload': {'output': 'long-data-' * 2500}}", 'inputs': [],
         'outputs': [{'key': 'payload', 'kind': 'table'}]})
    assert receipt and result['result_data']['payload']['output'] == 'long-data-' * 2500
    saved = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt)
    reference = saved['detail_ref']['path']
    raw = (cfg.sessions_resolved / loop.session_id / reference).read_bytes()
    original = raw.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
    offset, parts, expected_sha = 0, [], ''
    while True:
        read, page = native_tool_receipt(loop, 'registry', 'read_file',
            {'path': reference, 'offset': offset, 'max_chars': 2000, 'expected_sha256': expected_sha})
        assert read, page
        delivered = loop._compact_tool_output(ToolResult(summary=json.dumps(page), data=page),
                                              SimpleNamespace(id=f'read{offset}', name='read_file'))
        parsed = json.loads(delivered)
        parts.append(parsed['content'])
        assert parsed['path'] == reference and parsed['returned_chars'] <= 2000
        expected_sha = parsed['sha256']
        if parsed['next_offset'] is None:
            break
        assert parsed['next_offset'] > offset
        offset = parsed['next_offset']
    assert ''.join(parts) == original
    assert (cfg.sessions_resolved / loop.session_id / reference).read_bytes() == raw


def test_generated_output_loads_through_same_isolated_reference(engine):
    from data_agent.tools.file_ops import _safe_path
    from data_agent.tools.data_io import _resolve_source
    loop, _ = engine
    original = pd.DataFrame({'cohort': ['2026-02'], 'users': [45]})
    persist_original_data(loop, 'cohort', original)
    native_operation_request(loop, '将 cohort 原值导出为 output/cohort_paid_active.csv。', ['export_data'])
    receipt, exported = native_tool_receipt(loop, 'registry', 'export_data',
        {'name': 'cohort', 'path': 'output/cohort_paid_active.csv'})
    assert receipt and 'error' not in exported, exported
    short = 'output/cohort_paid_active.csv'
    assert _resolve_source(short) == _safe_path(short)
    assert _resolve_source(f'sessions/{loop.session_id}/{short}') == _safe_path(short)
    pd.testing.assert_frame_equal(pd.read_csv(_resolve_source(short)), original)
    with pytest.raises(ValueError):
        _resolve_source('sessions/another-session/output/cohort_paid_active.csv')


def test_reply_identity_uses_persisted_text_and_rejects_cross_session(context):
    from data_agent.session.history import save_session, load_session
    from data_agent.session.public_messages import assistant_replies
    from data_agent.tools.report import export_assistant_reply
    save_session([{"role": "user", "content": "analyze"},
                  {"role": "assistant", "content": "Intermediate"},
                  {"role": "tool", "content": "computed"},
                  {"role": "assistant", "content": "Final"}], context.session_id)
    reply = assistant_replies(load_session(context.session_id)["messages"])[0]
    assert reply["reply_id"]
    result = export_assistant_reply(context.session_id, "IntermediateFinal", reply_id=reply["reply_id"])
    assert result.get("status") == "exported", result
    assert export_assistant_reply("other", "", reply_id=reply["reply_id"])["error_type"] == "unbound_reply"


@pytest.mark.parametrize('mode',['raw','normalize'])
def test_actual_chart_scale_and_open_title_are_reviewed_once(engine,monkeypatch,mode):
    from plotly.graph_objects import Figure
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.live_review import review_view
    from data_agent.agent.request_context import current_request_root
    from tests.support.audit_return import bind,document
    loop,_=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    persist_original_data(loop,'series',pd.DataFrame({'date':pd.date_range('2021-03-01',periods=3),
        'purchase':[1142.,571.,2284.],'banner':[424.77,200.,500.],'video':[312.93,400.,300.]}))
    native_operation_request(loop,'绘制 series 三项收入首日=100的折线图，标题和比例声明须一致。',
        ['describe_dataset','create_chart'])
    measured,_=native_tool_receipt(loop,'registry','describe_dataset',{'name':'series'})
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==measured)
    claims,_=read_products(loop.context.analysis_state,receipt)
    evidence=claims[0]['id']
    from data_agent.agent.publication.runtime import publication_prompt
    publication_prompt(loop)  # Offer and pin the actual receipt product before the chart call.
    result=native_method_result(loop,'create_chart',{'chart_type':'line','data':'series',
        'title':'三项收入（首日=100）','x_col':'date','y_col':'purchase,banner,video',
        'purpose':'evidence','evidence_ids':evidence,'scale_mode':mode})
    assert not result.is_error and result.artifacts
    snapshot=component_snapshot(loop);host=snapshot.as_dict()
    artifact=next(row for row in host['artifacts'] if row['target']['parameters']['title']=='三项收入（首日=100）')
    presentation=artifact['target']['chart_binding']['presentation']
    assert presentation['scale_mode']==mode
    assert presentation['scale_series'][0]['raw']==[1142.,571.,2284.]
    observed=[]
    def review(request):
        view=review_view(request);observed.append(view)
        title=next(part for part in request['parts'] if part.get('purpose')=='chart_presentation')
        actual=title['chart_presentation']
        assert {key:value for key,value in actual.items() if key not in {'series','axes'}}=={
            key:value for key,value in presentation.items() if key not in {'series','axes'}}
        assert [str(value)[:10] for value in actual['series'][0]['x']]==['2021-03-01','2021-03-02','2021-03-03']
        assert actual['series'][0]['y']==pytest.approx([1142.,571.,2284.] if mode=='raw' else [50.,25.,100.])
        assert title['chart_artifact']['metadata_sha256']==artifact['target']['chart_binding']['metadata_sha256']
        return bind(request,document(request,[{'part_id':part['part_id'],
            'disposition':'gap' if part.get('purpose')=='chart_presentation' else 'accept',
            'reason':'标题首日100与实际尺度矛盾' if part.get('purpose')=='chart_presentation' else '保独立结果'}
            for part in request['parts']]))
    rid=current_request_root(loop.context.analysis_state,loop.messages)['id']
    aid=artifact['id']
    answer=compose_component(PublicationService(snapshot,auditor=review),
        sections=[{'requirement_ids':[rid],'parts':[{'kind':'artifact','ref':aid},{'kind':'claim','ref':evidence}]}],
        selected={('artifact',aid):[rid],('claim',evidence):[rid]}).as_dict()
    assert len(observed)==1
    assert not any(row['kind']=='artifact' and row.get('ref')==aid and row['disposition']=='accepted' for row in answer['render_trace'])
    assert any(row['kind']=='claim' and row.get('ref')==evidence and row['disposition']=='accepted' for row in answer['render_trace'])
    assert next(row for row in answer['requirement_outcomes'] if row['requirement_id']==rid)['status']!='answered'


def test_quarter_and_amount_title_does_not_imply_index100(engine,monkeypatch):
    from plotly.graph_objects import Figure
    from data_agent.tools.visualization import _save_chart
    loop,_=engine;captured=[]
    def save(fig,*args,**kwargs):captured.append(fig);return _save_chart(fig,*args,**kwargs)
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr('data_agent.tools.visualization._save_chart',save)
    monkeypatch.setattr(Figure,'to_image',unavailable)
    persist_original_data(loop,'series',pd.DataFrame({'day':[1,2,3],'amount':[1142.,571.,2284.]}))
    native_operation_request(loop,'绘制第一季度订单金额超过100元的分布，使用原值。',['create_chart'])
    result=native_method_result(loop,'create_chart',{'chart_type':'line','data':'series','x_col':'day','y_col':'amount',
        'scale_mode':'raw','title':'第一季度订单金额超过100元的分布'})
    assert not result.is_error and result.artifacts
    assert list(captured[0].data[0].y)==[1142.,571.,2284.]


def test_generated_chart_family_pins_metadata_and_png_for_cold_readers(engine,monkeypatch):
    """Byte-integrity witness; the controlled PNG is not a visual-rendering pass."""
    import hashlib
    from plotly.graph_objects import Figure
    from data_agent.session.history import list_artifacts
    from data_agent.tools.report import _validated_chart_entries
    from data_agent.tools.visualization import get_chart_entries
    from data_agent.web.app import create_app
    from tests.test_publication_runtime_chart_artifact_writes import _S3_WRITE_PNG
    loop,cfg=engine
    monkeypatch.setattr(Figure,'to_image',lambda *a,**kw:_S3_WRITE_PNG)
    result=native_method_result(loop,'create_chart',{'chart_type':'scatter',
        'data_json':'[{"x":2,"y":20},{"x":1,"y":10},{"x":3,"y":30}]',
        'scatter_mode':'lines+markers','title':'Actual profit',
        'chart_text':{'exploratory_note':'Exploratory; not verified.'}})
    assert not result.is_error and result.artifacts
    loop._auto_save()  # Cold public readers require the actual receipt to be durable.
    root=cfg.sessions_resolved/loop.session_id
    meta_path=root/result.data['chart_metadata_ref']
    meta=json.loads(meta_path.read_text(encoding='utf-8'))
    png=meta_path.with_suffix('.png'); html=meta_path.with_suffix('.html')
    original_meta=meta_path.read_bytes(); original_html=html.read_bytes(); original_png=png.read_bytes()
    records=[row for row in list_artifacts(loop.session_id) if row['type']=='chart']
    assert len(records)==1
    assert records[0]['chart_files']=={'.json':'sha256:'+hashlib.sha256(original_meta).hexdigest(),
        '.png':'sha256:'+hashlib.sha256(original_png).hexdigest()}
    assert meta['static_image']['sha256']==records[0]['chart_files']['.png']
    assert get_chart_entries(loop.session_id)
    client=create_app().test_client()
    assert client.get('/api/files/'+records[0]['path']).data==original_html
    assert client.get('/api/files/'+records[0]['path'].removesuffix('.html')+'.png').data==original_png
    before=_validated_chart_entries(loop.session_id)
    assert len(before)==1 and 'Exploratory; not verified.' in before[0]['html']
    png.write_bytes(original_png+b'changed')
    assert client.get('/api/files/'+records[0]['path'].removesuffix('.html')+'.png').status_code==409
    degraded=_validated_chart_entries(loop.session_id)
    assert len(degraded)==1 and 'data:image/png' not in degraded[0]['markdown']
    assert client.get('/api/files/'+records[0]['path']).data==original_html
    changed=json.loads(original_meta); changed['figure']['layout']['title']['text']='Forged chart'
    meta_path.write_text(json.dumps(changed),encoding='utf-8')
    assert _validated_chart_entries(loop.session_id)==[]
    assert client.get('/api/files/'+records[0]['path'].removesuffix('.html')+'.json').status_code==409
    assert html.read_bytes()==original_html



def test_index100_line_scales_arrays_and_preserves_source(engine, monkeypatch):
    from data_agent.tools.visualization import _save_chart
    from plotly.graph_objects import Figure
    loop, _ = engine
    source = pd.DataFrame({'day': [1, 2, 3], 'a': [1142., 571., 2284.], 'b': [424.77, 849.54, 212.385]})
    persist_original_data(loop, 'series', source)
    captured = []
    def save(fig, *args, **kwargs):
        captured.append(fig)
        return _save_chart(fig, *args, **kwargs)
    def unavailable(*args, **kwargs):
        raise OSError('Optional PNG unavailable')
    monkeypatch.setattr('data_agent.tools.visualization._save_chart', save)
    monkeypatch.setattr(Figure, 'to_image', unavailable)
    native_operation_request(loop, '绘制 series 的 a/b 按首日=100归一化折线图，保原值。', ['create_chart'])
    result = native_method_result(loop, 'create_chart', {'chart_type': 'line', 'data': 'series',
        'x_col': 'day', 'y_col': 'a,b', 'scale_mode': 'index100'})
    assert not result.is_error and result.artifacts
    assert list(captured[0].data[0].y) == pytest.approx([100, 50, 200])
    assert list(captured[0].data[1].y) == pytest.approx([100, 200, 50])
    pd.testing.assert_frame_equal(read_original_frame(loop, 'series'), source)


def test_top_n_schema_and_argument_validation_agree(engine):
    from data_agent.tools.registry import registry
    loop, _ = engine
    persist_original_data(loop, 'values', pd.DataFrame({'amount': [5, 1, 8]}))
    native_operation_request(loop, '按 values.amount 降序取前2项；参数类型错误须在派发前拒绝。', ['top_n'])
    schema = registry.get('top_n').parameters['properties']
    assert schema['n']['type'] == 'integer' and schema['ascending']['type'] == 'boolean'
    for args in ({'n': '2'}, {'ascending': 'false'}, {'n': True}):
        receipt, result = native_tool_receipt(loop, 'automatic', 'top_n',
            {'name': 'values', 'sort_by': 'amount', **args})
        assert not receipt and result['error_type'] == 'invalid_tool_arguments'
    receipt, result = native_tool_receipt(loop, 'registry', 'top_n',
        {'name': 'values', 'sort_by': 'amount', 'n': 2, 'ascending': False})
    assert receipt and [row['amount'] for row in result['records']] == [8, 5]


def test_autosave_and_reconstruction_preserve_derived_values_and_identity(context):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.agent.loop import AgentLoop
    from data_agent.config import get_config
    from data_agent.session.workspace import Workspace, _read_persisted_snapshot
    # Explicit storage-owner input for autosave, not a model execution witness.
    store = Workspace()
    store.add('source', pd.DataFrame({'x': [1, 2, 3]}))
    frame = pd.DataFrame({'x': [4, 6]}, index=[1, 2])
    store.derive('source', 'derived', frame, expression='filtered double')
    expected_identity = store.get_data_identity('derived')
    for name in ('source', 'derived'):
        store.persist_dataset(context.session_id, name)
    store.save_meta(context.session_id)
    loop = AgentLoop(client=object(), session_id=context.session_id)
    loop.context.workspace = store
    loop._AgentLoop__context_operation('bind_dispatch', WorkspaceScopeSnapshot(
        phase='execution', session_id=loop.session_id, allowed_datasets=frozenset({'source', 'derived'})))
    with use_agent_context(loop.context):
        loop.messages = [{'role': 'user', 'content': 'derive'}, {'role': 'assistant', 'content': 'computed'}]
        loop._auto_save()
    meta = get_config().sessions_resolved / context.session_id / 'workspace_meta.json'
    from data_agent.session.workspace_metadata import workspace_metadata_datasets
    assert 'derived' in workspace_metadata_datasets(json.loads(meta.read_text(encoding='utf8')))
    restored = AgentLoop(client=object(), session_id=context.session_id)
    restored._restore_workspace()
    pd.testing.assert_frame_equal(_read_persisted_snapshot(context.session_id, 'derived')[1], frame)
    with use_agent_context(restored.context):
        assert restored.context.workspace._publication_data_identity('derived') == expected_identity
        assert restored.context.workspace_scope.phase == 'idle' and not restored.context.workspace.list_datasets()


def test_autosave_without_workspace_scope_still_persists_session(context):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.session.history import load_session
    loop = AgentLoop(client=object(), session_id=context.session_id)
    loop.messages = [{'role': 'user', 'content': 'compact'}]
    with use_agent_context(loop.context):
        loop.context.refresh_workspace_scope()
        assert loop.context.workspace_scope.phase == 'idle'
        loop._auto_save()
    saved = load_session(context.session_id)
    assert saved is not None and saved['messages'] == loop.messages


def test_publication_scope_rejects_unperformed_test_and_fit_extrapolation(engine):
    from tests.test_trusted_publication_semantics import execute
    from tests.test_trusted_publication_runtime import request,draft
    from data_agent.agent.publication.service import PublicationService
    loop,_=engine
    persist_original_data(loop,"orders",pd.DataFrame({"day":range(1,8),"retention":[.4,.3,.25,.2,.15,.12,.1]}))
    request(loop,"拟合当前观测",{'kind': 'series', 'scope': {'datasets': ['orders']}})
    execute(loop,"curve_fitting",{"name":"orders","x_col":"day","y_col":"retention"})
    snapshot=component_snapshot(loop)
    facts=snapshot.as_dict()["claims"]
    assert next(c["value"] for c in facts if c["label"]=="curve_fitting：claim_ceiling")=="descriptive"
    assert not any(c["target"]["tool"] in {"ab_test","forecast"} for c in facts)
    raw=json.loads(draft(snapshot))
    allowed=set(snapshot.as_dict()["requirements"][0]["claim_ids"])
    raw["sections"][0]["parts"]=[p for p in raw["sections"][0]["parts"] if p.get("ref") in allowed]
    raw["sections"][0]["parts"] += [{"kind":"claim","ref":"unperformed_test"},{"kind":"claim","ref":"future_d60"}]
    from tests.test_trusted_publication_pipeline import accept_all
    answer=compose_component(PublicationService(snapshot,auditor=accept_all), sections=_component_json.loads(json.dumps(raw)).get('sections', [])).as_dict()
    assert [i["code"] for i in answer["issues"]]==["unknown_claim_ref"]*2
    assert any(t["kind"]=="claim" and t["disposition"]=="accepted" for t in answer["render_trace"])
    assert answer["requirement_outcomes"][0]["status"]=="answered"


def test_paired_test_sign_matches_reported_difference(engine):
    loop, _ = engine
    persist_original_data(loop, 'paired', pd.DataFrame({'user_id': [1, 2, 3, 1, 2, 3],
        'group': [1, 1, 1, 2, 2, 2], 'amount': [10, 20, 30, 8, 19, 26]}))
    native_operation_request(loop, '按 paired 的 user_id 配对比较 group 1与2的 amount，保差值方向和检验符号。',
                             ['ab_test'])
    receipt, result = native_tool_receipt(loop, 'registry', 'ab_test',
        {'name': 'paired', 'group_col': 'group', 'metric_col': 'amount', 'unit_col': 'user_id'})
    assert receipt and result['difference']['absolute'] < 0
    assert result['test']['statistic'] < 0 and result['test']['difference_direction'] == 'second_minus_first'


def test_sandbox_internal_import_error_explains_supported_subset():
    from data_agent.tools.sandbox import _build_safe_globals
    # Exercise the lazy-import boundary directly; numpy may already have
    # cached this module after other tests, so array.sum is order-dependent.
    with pytest.raises(ImportError, match="native analysis tool") as exc:
        _build_safe_globals({})["__builtins__"]["__import__"]("numpy._core._methods")
    assert "numpy._core._methods" in str(exc.value)


def test_formal_chart_rejects_unrelated_or_stale_evidence(engine, monkeypatch):
    from plotly.graph_objects import Figure
    from tests.support.source_units import changed_original_data
    loop, _ = engine
    def png_unavailable(*args, **kwargs):
        raise OSError('Optional PNG unavailable; the evidence-bound chart still requires HTML.')
    monkeypatch.setattr(Figure, 'to_image', png_unavailable)
    persist_original_data(loop, 'series', pd.DataFrame({'x': [1, 2], 'y': [5, 8]}))
    native_operation_request(loop, '描述 series 的 x/y 并绘制同源证据折线图；研究备注不得代原回执。',
                             ['describe_dataset', 'record_evidence_record', 'create_chart'])
    state = loop.context.analysis_state
    state.add_evidence_record({'id': 'ev', 'claim': 'series'})  # Deliberately unbound research prose.
    args = dict(chart_type='line', data='series', x_col='x', y_col='y', purpose='evidence', evidence_ids='ev')
    refused = native_method_result(loop, 'create_chart', args)
    assert refused.data['error_code'] == 'chart_evidence_binding_mismatch'
    measured, original = native_tool_receipt(loop, 'registry', 'describe_dataset', {'name': 'series'})
    assert measured and original['shape']['rows'] == 2
    recorded, record = native_tool_receipt(loop, 'registry', 'record_evidence_record', {'record_json': {
        'id': 'ev', 'claim': 'series', 'dataset': 'series', 'method': 'description',
        'tool_calls': ['describe_dataset'], 'result_summary': 'x/y original values',
        'limitations': [], 'confidence': 'medium'}})
    assert recorded and record['evidence_id'] == 'ev', record
    current = native_method_result(loop, 'create_chart', args)
    assert current.to_cli().startswith('Chart saved:') and current.artifacts
    assert current.data['chart_metadata_sha256'].startswith('sha256:')
    with changed_original_data(loop, 'series', pd.DataFrame({'x': [1, 2], 'y': [50, 80]})) as changed:
        native_operation_request(changed, '为新版本 series 绘制证据图，禁止旧版备注补证。', ['create_chart'])
        refused = native_method_result(changed, 'create_chart', args)
        assert refused.data['error_code'] == 'chart_evidence_binding_mismatch'


def test_explicit_output_write_and_load_share_the_same_reference(engine):
    from data_agent.tools.data_io import _resolve_source
    from tests.support.publication_inputs import load_original_input
    loop, _ = engine
    original = pd.DataFrame({'period': ['A', 'B'], 'revenue': [1818, 684]})
    persist_original_data(loop, 'period_source', original)
    native_operation_request(loop, '将 period_source 原值导出为 output/period_summary.csv。', ['export_data'])
    exported, written = native_tool_receipt(loop, 'registry', 'export_data',
        {'name': 'period_source', 'path': 'output/period_summary.csv'})
    assert exported and written['destination'].replace('\\', '/').endswith('/output/period_summary.csv')
    path = _resolve_source('output/period_summary.csv')
    loaded, result = load_original_input(loop, path, 'period_summary')
    assert loaded and 'error' not in result, result
    pd.testing.assert_frame_equal(read_original_frame(loop, 'period_summary'), original)


def test_retired_execution_metadata_is_read_only_historical_answer_data(context):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import SCHEMA, digest
    from data_agent.config import get_config
    import hashlib
    body='原已接受答案保持原文，不恢复已退出的执行。'
    answer={'schema':SCHEMA,'session_id':context.session_id,'answer_id':'historical-retired',
            'body':body,'content_sha256':digest(body),
            'source_snapshot':{'claims':[{'basis_refs':[{'mcp_binding':{'historical':'unchanged'},
                'skills_binding':{'schema_version':'skills_catalog_binding.v1'}}]}],
                'effects':[{'object':{'kind':kind},'historical':'unchanged'}
                           for kind in ('task','memory','skill')]}}
    raw=json.dumps(answer,ensure_ascii=False).encode('utf-8')
    path=get_config().sessions_resolved/context.session_id/'analyses/historical-retired.json'
    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
    reference={'path':'analyses/'+path.name,'answer_id':answer['answer_id'],
               'sha256':'sha256:'+hashlib.sha256(raw).hexdigest(),'content_sha256':digest(body)}
    assert read_answer(context.session_id,reference)==answer
    assert path.read_bytes()==raw
    from data_agent.tools.registry import registry
    assert registry.get('call_mcp_tool') is None and registry.get('load_skill') is None


@pytest.mark.parametrize('kind', ['task', 'memory', 'skill'])
def test_current_effect_contract_rejects_retired_object_kinds_after_real_effect(engine, kind):
    from copy import deepcopy
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.snapshots import freeze_host_snapshot
    loop, _ = engine
    native_operation_request(loop, '选取orders.amount原值生成child，保原来源和实际作用。', ['transform_data'])
    receipt, actual = native_tool_receipt(loop, 'registry', 'transform_data',
        {'name': 'orders', 'operation': 'select', 'columns': ['amount'], 'save_as': 'child'})
    assert receipt and actual['dataset'] == 'child' and actual['rows'] == 12
    host = component_snapshot(loop).as_dict()
    fields = ('session_id', 'turn_id', 'history_revision', 'requirement_revision', 'mode',
              'requirements', 'claims', 'artifacts', 'data_identities', 'uses_result_context',
              'confirmation_refs', 'effects', 'hypotheses', 'current_use_views',
              'current_use_requirements', 'hypothesis_execution_contexts')
    original = {key: deepcopy(host[key]) for key in fields if key in host}
    assert any(e['action'] == 'transform_data' and e['object']['kind'] == 'dataset' for e in original['effects'])
    freeze_host_snapshot(**original)  # Same real current inputs are valid before the single fault.
    changed = deepcopy(original)
    effect = next(e for e in changed['effects'] if e['action'] == 'transform_data')
    effect['object']['kind'] = kind
    with pytest.raises(ContractError) as rejected:
        freeze_host_snapshot(**changed)
    assert rejected.value.code == 'effect_object'


@pytest.mark.parametrize('unknown_note,accepted',[
    ('Unknown is not zero.',True),('Unknown coefficients equal zero.',False)])
def test_heatmap_review_receives_actual_coefficients_hover_counts_and_sealed_identity(engine,monkeypatch,unknown_note,accepted):
    from plotly.graph_objects import Figure
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.live_review import review_view
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.request_context import current_request_root
    from tests.support.audit_return import bind,document
    loop,cfg=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    persist_original_data(loop,'observations',pd.DataFrame({'a':[1.,2.,3.],'b':[2.,4.,6.],'c':[5.,5.,5.]}))
    native_operation_request(loop,'Plot the actual Pearson matrix; constant-column coefficients remain unknown, not zero.',
        ['describe_dataset','create_chart'])
    rid,_=native_tool_receipt(loop,'registry','describe_dataset',{'name':'observations'})
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt);evidence=claims[0]['id']
    from data_agent.agent.publication.runtime import publication_prompt
    publication_prompt(loop)
    result=native_method_result(loop,'create_chart',{'chart_type':'heatmap','data':'observations','y_col':'a,b,c',
        'title':'Observed Pearson coefficients','purpose':'evidence','evidence_ids':evidence,
        'chart_text':{'unknown_not_zero_note':unknown_note,'pairwise_count_label':'Valid pairs'}})
    assert not result.is_error and result.artifacts
    snapshot=component_snapshot(loop)
    artifact,=[row for row in snapshot.as_dict()['artifacts'] if row['target']['tool']=='create_chart']
    original=encode(artifact)
    binding=artifact['target']['chart_binding']
    meta=cfg.sessions_resolved/loop.session_id/binding['metadata_ref'];raw=meta.read_bytes()
    observed=[]
    def review(request):
        view=review_view(request);observed.append(view)
        part,=[p for p in view['parts'].values() if p.get('purpose')=='chart_presentation']
        trace,=part['chart_presentation']['series']
        assert trace['x']==trace['y']==['a','b','c']
        assert trace['z'][0][:2]==pytest.approx([1.,1.]) and trace['z'][1][:2]==pytest.approx([1.,1.])
        assert [row[2] for row in trace['z']]==[None,None,None] and trace['z'][2]==[None,None,None]
        assert trace['customdata']==[[3,3,3],[3,3,3],[3,3,3]]
        assert 'Pearson=%{z}' in trace['hovertemplate'] and 'Valid pairs=%{customdata}' in trace['hovertemplate']
        assert part['chart_presentation']['axes']['xaxis']['type']=='category'
        assert part['chart_presentation']['axes']['yaxis']['type']=='category'
        assert part['chart_presentation']['audits']['correlation_audit']['method']=='pearson'
        assert part['chart_presentation']['chart_text']['unknown_not_zero_note']==unknown_note
        assert part['chart_artifact']['metadata_ref']==binding['metadata_ref']
        assert part['chart_artifact']['metadata_sha256']==binding['metadata_sha256']
        assert unknown_note in ''.join(p['text'].replace('<br>','') for p in part['chart_presentation']['annotations'])
        return bind(request,document(request,[{'part_id':p['part_id'],
            'disposition':'gap' if p.get('purpose')=='chart_presentation' and not accepted else 'accept',
            'reason':'Unknown coefficients remain unknown; fixed original chart-text oracle.'} for p in request['parts']]))
    owner=current_request_root(loop.context.analysis_state,loop.messages)['id']
    answer=compose_component(PublicationService(snapshot,auditor=review),
        sections=[{'requirement_ids':[owner],'parts':[{'kind':'artifact','ref':artifact['id']},{'kind':'claim','ref':evidence}]}],
        selected={('artifact',artifact['id']):[owner],('claim',evidence):[owner]}).as_dict()
    assert len(observed)==1
    assert any(t['kind']=='artifact' and t.get('ref')==artifact['id'] and t['disposition']=='accepted'
               for t in answer['render_trace']) is accepted
    assert any(t['kind']=='claim' and t.get('ref')==evidence and t['disposition']=='accepted' for t in answer['render_trace'])
    assert meta.read_bytes()==raw and encode(artifact)==original


@pytest.mark.parametrize('fault',['content_drift','manifest_alias','duplicate_id','outside_session','manifest_write'])
def test_artifact_id_delete_preserves_other_files_and_rolls_back_partial_writes(context,monkeypatch,fault):
    import hashlib
    from data_agent.config import get_config
    from data_agent.session.history import session_charts_dir,register_artifact,list_artifacts,delete_artifact
    from tests.test_publication_runtime_chart_artifact_writes import _S3_WRITE_PNG
    cfg=get_config();root=cfg.sessions_resolved/context.session_id
    chart=session_charts_dir(context.session_id)/'owned.html'
    chart.write_bytes(b'<html>Original registered output</html>')
    chart.with_suffix('.json').write_bytes(b'{"original":"owned metadata"}')
    chart.with_suffix('.png').write_bytes(_S3_WRITE_PNG)
    register_artifact(context.session_id,'sessions/'+context.session_id+'/charts/owned.html','chart','Owned',
                      chart_files=('.json','.png'))
    entry,=list_artifacts(context.session_id)
    manifest=root/'artifacts.json'
    victim=root/'reports'/'different.html';victim.parent.mkdir(exist_ok=True)
    victim.write_bytes(chart.read_bytes())
    foreign=cfg.sessions_resolved/'other_artifact_owner'/'reports'/'original.html'
    foreign.parent.mkdir(parents=True,exist_ok=True);foreign.write_bytes(chart.read_bytes())
    target=entry['id']
    if fault=='content_drift':chart.write_bytes(b'New bytes are not the requested original identity')
    elif fault=='manifest_alias':
        entry['path']='sessions/'+context.session_id+'/reports/different.html'
        manifest.write_text(json.dumps([entry]),encoding='utf-8')
    elif fault=='duplicate_id':manifest.write_text(json.dumps([entry,entry]),encoding='utf-8')
    elif fault=='outside_session':
        entry['path']='sessions/other_artifact_owner/reports/original.html'
        # Independent registered identity formula; reach the actual owner-path
        # boundary rather than failing only because an ID was left stale.
        entry['id']='artifact_'+hashlib.sha256((entry['path']+entry['sha256']).encode()).hexdigest()[:24]
        target=entry['id'];manifest.write_text(json.dumps([entry]),encoding='utf-8')
    else:
        from data_agent.utils import atomic_files
        original_write=atomic_files.write_text_atomic
        def fail_manifest(path,*args,**kwargs):
            if path==manifest:raise OSError('Controlled manifest commit failure')
            return original_write(path,*args,**kwargs)
        monkeypatch.setattr(atomic_files,'write_text_atomic',fail_manifest)
    files=[manifest,chart,chart.with_suffix('.json'),chart.with_suffix('.png'),victim,foreign]
    original={path:path.read_bytes() for path in files}
    if fault=='duplicate_id':assert delete_artifact(context.session_id,target) is False
    else:
        with pytest.raises((ValueError,OSError)):delete_artifact(context.session_id,target)
    assert all(path.is_file() and path.read_bytes()==raw for path,raw in original.items())


@pytest.mark.parametrize('counts_only',[True,False])
def test_funnel_label_words_do_not_decide_count_meaning_before_the_original_one_review(engine,monkeypatch,counts_only):
    import json
    from plotly.graph_objects import Figure
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.service import PublicationService
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.request_context import current_request_root
    from tests.support.audit_return import bind,document
    loop,cfg=engine
    def unavailable(*args,**kwargs):raise OSError('Optional PNG unavailable')
    monkeypatch.setattr(Figure,'to_image',unavailable)
    source=pd.DataFrame({'stage':['曝光次数','有效点击','卖量收入'],
                         'count':[430785712,5217534,451287],
                         'unit':['times','times','times' if counts_only else 'CNY']})
    persist_original_data(loop,'funnel_source',source)
    original=('核对原表并给出阶段计数漏斗；名为卖量收入的按钮记录451287次点击，三项都是可比较次数。' if counts_only else
              '核对原表并检查阶段漏斗：前两项是次数，卖量收入为451287元，不能把金额当作可比较计数正式发布。')
    native_operation_request(loop,original,['preview_data','create_chart'])
    rid,preview=native_tool_receipt(loop,'registry','preview_data',{'name':'funnel_source','n':3})
    assert rid and preview['data']==source.to_dict('records')
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,_=read_products(loop.context.analysis_state,receipt)
    evidence=next(claim for claim in claims if claim['basis_refs'][0]['result_path']==['data'])
    from data_agent.agent.publication.runtime import publication_prompt
    publication_prompt(loop)
    chart_id,result=native_tool_receipt(loop,'registry','create_chart',{
        'chart_type':'funnel','data':'funnel_source','x_col':'stage','y_col':'count',
        'title':'Stage counts','purpose':'evidence','evidence_ids':evidence['id']},result_kind='tool')
    assert chart_id and not result.is_error and result.artifacts
    meta=cfg.sessions_resolved/loop.session_id/result.data['chart_metadata_ref']
    raw=meta.read_bytes();metadata=json.loads(raw)
    assert metadata['figure']['data'][0]['x']==[430785712.0,5217534.0,451287.0]
    assert metadata['figure']['data'][0]['y']==source['stage'].tolist()
    snapshot=component_snapshot(loop);host=snapshot.as_dict()
    artifact=next(item for item in host['artifacts'] if item['target']['receipt_id']==chart_id)
    original_product=encode(artifact);observed=[]
    def review(view):
        observed.append(view)
        assert original in json.dumps(view,ensure_ascii=False)
        part,=[item for item in view['parts'] if item.get('purpose')=='chart_presentation']
        trace,=part['chart_presentation']['series']
        assert trace['x']==[430785712.0,5217534.0,451287.0] and trace['y']==source['stage'].tolist()
        # Independent fixture verdict from the original count/currency inputs.
        return bind(view,document(view,[{'part_id':item['part_id'],
            'disposition':'gap' if item.get('purpose')=='chart_presentation' and not counts_only else 'accept',
            'reason':'Original units are times/times/CNY; currency is not a count.' if not counts_only else
                     'Original units are all event counts; the stage name does not change their type.'}
            for item in view['parts']]))
    owner=current_request_root(loop.context.analysis_state,loop.messages)['id']
    answer=compose_component(PublicationService(snapshot,auditor=review),
        sections=[{'requirement_ids':[owner],'parts':[{'kind':'artifact','ref':artifact['id']},
                                                    {'kind':'claim','ref':evidence['id']}]}],
        selected={('artifact',artifact['id']):[owner],('claim',evidence['id']):[owner]}).as_dict()
    assert len(observed)==1
    assert any(row['kind']=='artifact' and row.get('ref')==artifact['id'] and row['disposition']=='accepted'
               for row in answer['render_trace']) is counts_only
    assert any(row['kind']=='claim' and row.get('ref')==evidence['id'] and row['disposition']=='accepted'
               for row in answer['render_trace'])
    assert meta.read_bytes()==raw and encode(artifact)==original_product
    assert len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='create_chart'])==1
