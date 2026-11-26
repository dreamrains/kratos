from data_agent.llm.client import ToolCall
from data_agent.agent import operation_effects
import json as _component_json
from tests.support.component_drafts import component_candidate, component_snapshot, persist_component_answer
from tests.support.publication_runtime import is_publication_review
from tests.support.publication_runtime import published_refs
from tests.test_trusted_publication_semantics import engine
"""Publication contract tests: files. Shared fixtures have one owner."""
from copy import deepcopy
from data_agent.agent.publication.contracts import encode
from tests.test_trusted_publication_semantics import execute
from types import SimpleNamespace
import hashlib
import json
import pytest
from tests.support.publication_runtime import _NativeProductModel, draft, request, native_tool_receipt, native_operation_request, native_method_result, native_method_call
from tests.support.publication_inputs import persist_original_data, read_original_frame
from tests.support.source_units import external_source_write

def _forbidden_inspection(loop,tool,phase):
    """A real successful producer first; then the exact public admission fault."""
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.execution_scope import WorkspaceScopeSnapshot
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import kernel_request_frame
    native_operation_request(loop,'诊断orders，保方法原范围和真实观测，不改变数据。',[tool])
    receipt,positive=native_tool_receipt(loop,'registry',tool,{'name':'orders'})
    assert receipt and not positive.get('error')
    before=deepcopy(loop.context.analysis_state.tool_receipts)
    loop._reset_turn_tracking()
    if phase=='idle':
        assert loop.context.workspace_scope.phase=='idle'
        for entry in (lambda:registry.execute(tool,{'name':'orders'}),lambda:registry.get(tool).func(name='orders')):
            with pytest.raises(ContractError) as error:entry()
            assert error.value.code=='request_frame'
        result=error.value.as_tool_error(phase='admission')
    else:
        native_operation_request(loop,'诊断orders当前输入，不在读取域故障时继续。',[tool])
        call=ToolCall('failed_scope',tool,{'name':'orders'})
        frame=kernel_request_frame(loop,[tool],proposed=[call])
        loop._AgentLoop__context_operation('bind_dispatch',WorkspaceScopeSnapshot(
            phase='error',session_id=loop.session_id,project_name=loop.context.project_name or '',
            error_type='workspace_scope_guard_error',message='Injected authoritative read scope failure'))
        loop.messages.append({'role':'assistant','content':'','tool_calls':[{'id':call.id,'type':'function','function':{'name':tool,'arguments':json.dumps(call.arguments)}}]})
        events=loop._invoke_tool(call,0,frame)
        result=json.loads(next(m['content'] for m in reversed(loop.messages) if m.get('tool_call_id')==call.id))
        assert result['error_type']=='workspace_scope_guard_error' and any(e['type'] in {'tool_issue','error'} for e in events)
    assert loop.context.analysis_state.tool_receipts==before
    assert read_original_frame(loop,'orders')['amount'].tolist()==[10]*6+[20]*6
    return result


_QUALITY_CASES = ["clean", "constant", "all_missing", "empty", "non_finite", "tiny_bounds"]


def _quality_frame(case):
    import pandas as pd
    values = {"clean": [1.,2.,3.,4.,5.], "constant": [5.,5.,5.], "all_missing": [None,None],
        "empty": [], "non_finite": [1.,2.,float("inf"),float("-inf"),None],
        "tiny_bounds": [.00001,.00002,.00003,.00004,.00009]}[case]
    return pd.DataFrame({"x": pd.Series(values,dtype=float)})


@pytest.mark.parametrize("case", _QUALITY_CASES)
def test_quality_diagnostic_exact_scope_unknown_and_unrounded_iqr(engine, case):
    import pandas as pd
    import numpy as np
    from data_agent.tools.registry import registry
    loop,_=engine;frame=_quality_frame(case);persist_original_data(loop,"quality", frame)
    identity=loop.context.workspace._publication_data_identity("quality")
    native_operation_request(loop,"诊断quality的缺失、非有限值、常量和IQR异常；保原观测数、精确边界，不更改原表。",["detect_data_quality"])
    result=native_method_result(loop,"detect_data_quality", {"name":"quality"});data=result.data
    assert not (data or {}).get("error"),result.summary
    assert data["rows"]==len(frame) and data["observation"]["source_rows"]==len(frame)
    diag=data["column_diagnostics"][0];iqr=diag["iqr"]
    expected={"clean":(0,0,5,0),"constant":(0,0,3,None),"all_missing":(2,0,0,None),"empty":(0,0,0,None),"non_finite":(1,2,2,0),"tiny_bounds":(0,0,5,1)}[case]
    assert (diag["missing_count"],diag["non_finite_count"],iqr["effective_n"],iqr["outlier_count"])==expected
    assert diag["constant_status"]==("constant" if case=="constant" else "unknown" if case in {"empty","all_missing"} else "not_constant")
    assert data["total_issues"]==len(data["issues"])
    assert not any(i["type"]=="constant_column" for i in data["issues"]) if case in {"empty","all_missing"} else True
    if case=="non_finite":assert next(i for i in data["issues"] if i["type"]=="non_finite_values")["count"]==2
    if case in {"constant","all_missing","empty"}:
        assert iqr["status"]=="not_assessed" and iqr["bounds"] is None and iqr["outlier_count"] is None
    else:
        assert iqr["status"]=="computed" and iqr["quantile_interpolation"]=="linear"
        values=frame.x[np.isfinite(frame.x)];bounds=iqr["bounds"]
        assert int(((values<bounds["lower"])|(values>bounds["upper"])).sum())==iqr["outlier_count"]
        if case=="tiny_bounds":
            assert bounds["lower"]==pytest.approx(-.00001) and bounds["upper"]==pytest.approx(.00007)
            assert next(i for i in data["issues"] if i["type"]=="outliers")["bounds"]==bounds
    assert any("不表示" in text and "就绪" in text for text in data["limitations"])
    pd.testing.assert_frame_equal(read_original_frame(loop,"quality"),frame)
    assert loop.context.workspace._publication_data_identity("quality")==identity


@pytest.mark.parametrize("fault", ["issues","total","missing","non_finite","duplicates","bounds","effective_n","omit_diagnostic"])
def test_quality_closed_adapter_rejects_false_diagnostic_or_scope(engine,monkeypatch,fault):
    from data_agent.agent.publication import native
    loop,_=engine;persist_original_data(loop,"quality", _quality_frame("tiny_bounds"))
    native_operation_request(loop,"诊断quality的原范围、逐列质量和精确IQR边界，不据此宣称就绪。",["detect_data_quality"])
    rid,_=execute(loop,"detect_data_quality",{"name":"quality"});original=native.load_receipt_result
    def changed(**kwargs):
        context,receipt,result,binding=original(**kwargs);result=deepcopy(result)
        if fault=="issues":result["issues"]=[]
        elif fault=="total":result["total_issues"]=999
        elif fault=="duplicates":result.setdefault("observation",{})["duplicate_rows_count"]=999
        elif fault=="omit_diagnostic":result["column_diagnostics"]=[]
        else:
            diag=result.setdefault("column_diagnostics",[{"column":"x"}])[0]
            if fault in {"missing","non_finite"}:diag[fault+"_count"]=999
            else:diag.setdefault("iqr",{})["effective_n" if fault=="effective_n" else "bounds"]=999
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError):native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


@pytest.mark.parametrize("phase", ["idle","error"])
def test_quality_no_record_diagnostics_in_forbidden_scope(engine,phase):
    loop,_=engine
    result=_forbidden_inspection(loop,'detect_data_quality',phase)
    assert result['error'] and 'issues' not in result


@pytest.mark.parametrize("kind", ["table","measurement"])
def test_quality_declared_product_kind_does_not_guess_from_result_shape(engine,kind):
    loop,_=engine;scope={"datasets":["orders"],"parameters":{"quality_output":"issues"}}
    if kind=="measurement":scope["quantity"]="count"
    request(loop,"交付质量问题清单",[{"kind":kind,"scope":scope}])
    execute(loop,"detect_data_quality",{"name":"orders"})
    assert bool(component_snapshot(loop).as_dict()["requirements"][0]["claim_ids"])==(kind=="table")


@pytest.mark.parametrize('case', [case for case in _QUALITY_CASES if case != 'constant'])
def test_normal_app_quality_actual_upload_plan_diagnosis_sse_save_refresh_export(engine, case):
    import io
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    origin, cfg = engine
    origin._reset_turn_tracking()
    frame = _quality_frame(case)
    content = '检测上传数据的基础质量，将其命名为experiment；交付问题清单、逐列有效观测与IQR范围、原范围和问题总数，只作诊断，不宣称数据已就绪或记录必然错误。'
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'parameters': {'quality_output': key}}} for key in ['issues', 'column_diagnostics', 'observation']]
    specs.append({'kind': 'measurement', 'scope': {'datasets': ['experiment'], 'quantity': 'count', 'parameters': {'quality_output': 'total_issues'}}})
    model = _NativeProductModel(content, 'experiment', 'detect_data_quality', {'name': 'experiment'}, specs, product_filters=[{'kind': 'claim', 'tool': 'detect_data_quality', 'dataset': 'experiment', 'parameters': {'quality_output': 'issues'}}, {'kind': 'claim', 'tool': 'detect_data_quality', 'dataset': 'experiment', 'parameters': {'quality_output': 'column_diagnostics'}}, {'kind': 'claim', 'tool': 'detect_data_quality', 'dataset': 'experiment', 'parameters': {'quality_output': 'observation'}}, {'kind': 'claim', 'tool': 'detect_data_quality', 'dataset': 'experiment', 'parameters': {'quality_output': 'total_issues'}}], authorization_permissions='all')
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 's3_quality_' + case
    raw = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'quality.csv')}, content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][-1]['status'] == 'answered', answer
    values = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in answer['source_snapshot']['claims'] if c['target']['tool'] == 'detect_data_quality'}
    assert values['total_issues'] == len(values['issues'])
    assert values['observation']['source_rows'] == len(frame)
    assert values['column_diagnostics'][0]['iqr']['outlier_count'] == {'clean': 0, 'constant': None, 'empty': None, 'all_missing': None, 'non_finite': 0, 'tiny_bounds': 1}[case]
    assert '诊断' in answer['body'] and '就绪' in answer['body']
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'detect_data_quality'))
    from tests.support.publication_inputs import verified_dispatch_original
    assert verified_dispatch_original(manager.get(sid), receipt)
    assert receipt['execution_binding_ref'] and receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    assert [name for name in model.calls if name != 'tool_search'] == ['load_data', 'detect_data_quality']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))










@pytest.mark.parametrize("structured", [True,False])
def test_normal_app_upload_load_error_preserves_prior_objects_and_never_marks_loaded(engine,monkeypatch,structured):
    import io
    from data_agent.web.app import create_app
    from data_agent.tools import data_io
    from data_agent.session.workspace_metadata import workspace_metadata_datasets
    loop,cfg=engine
    before=loop.context.workspace._publication_data_identity('orders')
    original_orders=read_original_frame(loop,'orders')
    actual=data_io._load_data;observed=[]
    def fail_after_real_load(*args,**kwargs):
        result=actual(*args,**kwargs)
        parsed=json.loads(result)
        assert parsed['status']=='loaded' and len(read_original_frame(loop,'broken'))==3
        assert loop.context.workspace._publication_data_identity('broken')
        observed.append(deepcopy(parsed))
        error={'error':'injected structured load failure','error_type':'data_load_error'}
        return json.dumps(error) if structured else 'Error: injected structured load failure'
    monkeypatch.setattr(data_io,'_load_data',fail_after_real_load)
    content='载入本次broken.csv为broken后检测基础质量；载入失败保orders原件，准确说明未完成，不伪造质量结果。'
    model=_NativeProductModel(content,'broken',None,{},[],expected_root_kind='result',
        expected_result_available=False,expected_root_outcome='missing',review_original=content,terminal_content=[], authorization_permissions='all')
    loop.client=loop.auxiliary_llm_client=model
    app=create_app();app.config.update(TESTING=True,agent_manager=SimpleNamespace(get_or_create=lambda **kw:loop))
    with app.test_client() as http:
        ticket=http.post('/api/upload',data={'file':(io.BytesIO(b'x\n1\n2\n3\n'),'broken.csv')},content_type='multipart/form-data').get_json()
        model.ticket=ticket
        response=http.post('/api/chat',json={'session_id':loop.session_id,'message':content,'uploads':[ticket]})
        assert response.status_code==200
        events=[(b.split('\n',1)[0][7:],json.loads(b.split('\ndata: ',1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
    assert len(observed)==1 and model.calls.count('load_data')==1
    failures=[d for e,d in events if e=='tool_result' and d['name']=='load_data']
    assert len(failures)==1 and failures[0]['web']['status']=='failed',events
    record=json.loads((cfg.sessions_resolved/loop.session_id/'uploads'/ticket['upload_id']/'upload.json').read_bytes())
    assert record['status']=='claimed' and record['sha256']==ticket['sha256']
    assert loop.context.workspace._publication_data_identity('orders')==before
    import pandas as pd
    pd.testing.assert_frame_equal(read_original_frame(loop,'orders'),original_orders)
    metadata=workspace_metadata_datasets(json.loads((cfg.sessions_resolved/loop.session_id/'workspace_meta.json').read_bytes()))
    assert 'broken' not in metadata and 'broken__raw' not in metadata
    assert not any(r['tool_name'] in {'load_data','detect_data_quality'} for r in loop.context.analysis_state.tool_receipts)
    from data_agent.agent.publication.accepted_answers import read_answer
    ends=[d for e,d in events if e=='turn_end'];assert len(ends)==1,events
    for ref in loop.context.analysis_state.accepted_answers:
        answer=read_answer(loop.session_id,ref)
        assert all(row['status']!='answered' for row in answer['requirement_outcomes'])


@pytest.mark.parametrize("values,expected", [
    ([20260230,20261301],"category_maybe"),([20250229,20260228],"category_maybe"),
    ([20240229,20260301],"date_int_to_datetime"),([20260228,20260301],"date_int_to_datetime"),
])
def test_type_advice_integer_date_requires_valid_calendar(values,expected):
    import pandas as pd
    from data_agent.tools.data_clean import infer_column_type,apply_conversion
    source=pd.Series(values,name="event_date");info=infer_column_type(source)
    assert info["suggested_type"]==expected
    if expected=="date_int_to_datetime":assert apply_conversion(source,expected).notna().all()


_TYPE_ADVICE_CASES=[
    ("datetime",["2026-02-28","2026-03-01"],"datetime"),
    ("percentage",["12.5%","50%"],"percentage_to_float"),
    ("suffix",["2元","3元"],"numeric_with_suffix"),
    ("boolean",["yes","no"],"bool"),
    ("numeric_text",["12.5","25.2"],"numeric"),
    ("valid_integer_date",[20260228,20260301],"date_int_to_datetime"),
    ("invalid_integer_date",[20260230,20261301],"category_maybe"),
    ("category",[0,1],"category_maybe"),
    ("text",["hello","world"],None),
    ("missing",[None,None],None),
    ("non_finite",[float("inf"),float("-inf")],None),
    ("empty",[],None),
]


@pytest.mark.parametrize("case,values,expected", _TYPE_ADVICE_CASES)
def test_type_advice_exact_rules_sample_scope_and_no_mutation(engine,case,values,expected):
    import pandas as pd
    from data_agent.tools.data_clean import suggest_column_types
    from data_agent.tools.registry import registry
    loop,_=engine;frame=pd.DataFrame({"value":values});persist_original_data(loop,"advice", frame)
    identity=loop.context.workspace._publication_data_identity("advice")
    native_operation_request(loop,"只给advice的列类型候选及实际采样范围，不转换原数据。",["suggest_column_types"])
    direct=native_method_call(loop,"suggest_column_types","advice");assert isinstance(direct,str);result=json.loads(direct)
    assert result==native_method_result(loop,"suggest_column_types", {"name":"advice"}).data
    assert result["dataset"]=="advice" and result["columns_analyzed"]==1
    assert result["observation"]["source_rows"]==len(frame)
    assert result["observation"]["max_unique_values_per_column"]==20
    assert result["observation"]["max_displayed_values_per_column"]==8
    assert [i["suggested_type"] for i in result["suggestions"]]==([expected] if expected else [])
    assert "建议" in "；".join(result["limitations"]) and "样本" in "；".join(result["limitations"])
    pd.testing.assert_frame_equal(read_original_frame(loop,"advice"),frame)
    assert loop.context.workspace._publication_data_identity("advice")==identity


@pytest.mark.parametrize("fault", ["suggestion","confidence","sample","count","rows","sample_scope","limitations","dataset"])
def test_type_advice_closed_adapter_rejects_false_rule_scope_or_source(engine,monkeypatch,fault):
    import pandas as pd
    from data_agent.agent.publication import native
    loop,_=engine;persist_original_data(loop,"advice", pd.DataFrame({"value":[0,1]}))
    native_operation_request(loop,"给advice原列的类型候选、规则、采样范围和限制。",["suggest_column_types"])
    rid,_=execute(loop,"suggest_column_types",{"name":"advice"});original=native.load_receipt_result
    def changed(**kwargs):
        context,receipt,result,binding=original(**kwargs);result=deepcopy(result)
        if fault=="suggestion":result["suggestions"][0]["suggested_type"]="datetime"
        elif fault=="confidence":result["suggestions"][0]["confidence"]="high"
        elif fault=="sample":result["suggestions"][0]["sample"]=["forged"]
        elif fault=="count":result["columns_analyzed"]=999
        elif fault=="rows":result.setdefault("observation",{})["source_rows"]=999
        elif fault=="sample_scope":result.setdefault("observation",{})["max_unique_values_per_column"]=999
        elif fault=="dataset":result["dataset"]="orders"
        else:result["limitations"]=[]
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError):native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


@pytest.mark.parametrize("phase", ["idle","error"])
def test_type_advice_no_samples_in_forbidden_scope(engine,phase):
    loop,_=engine
    result=_forbidden_inspection(loop,'suggest_column_types',phase)
    assert result['error'] and 'suggestions' not in result


@pytest.mark.parametrize("kind", ["table","measurement"])
def test_type_advice_formal_kind_is_table(engine,kind):
    loop,_=engine;scope={"datasets":["orders"],"parameters":{"type_advice_output":"suggestions"}}
    if kind=="measurement":scope["quantity"]="count"
    request(loop,"交付类型建议",[{"kind":kind,"scope":scope}])
    execute(loop,"suggest_column_types",{"name":"orders"})
    assert bool(component_snapshot(loop).as_dict()["requirements"][0]["claim_ids"])==(kind=="table")


@pytest.mark.parametrize('case,values', [('category', [0, 1]), ('invalid_date', [20260230, 20261301]), ('valid_date', [20260228, 20260301]), ('empty', []), ('keep', [12.5, 25.2]), ('non_finite', [float('inf'), float('-inf')])])
def test_normal_app_type_advice_upload_plan_sse_save_refresh_export(engine, case, values):
    import io
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    origin, cfg = engine
    origin._reset_turn_tracking()
    frame = pd.DataFrame({'value': values})
    content = '分析上传数据的类型建议，将其命名为experiment；交付建议和建议所用样本范围。'
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'parameters': {'type_advice_output': key}}} for key in ['suggestions', 'observation']]
    model = _NativeProductModel(content, 'experiment', 'suggest_column_types', {'name': 'experiment'}, specs, product_filters=[{'kind': 'claim', 'tool': 'suggest_column_types', 'dataset': 'experiment', 'parameters': {'type_advice_output': 'suggestions'}}, {'kind': 'claim', 'tool': 'suggest_column_types', 'dataset': 'experiment', 'parameters': {'type_advice_output': 'observation'}}], authorization_permissions='all')
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 's3_type_advice_' + case
    raw = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'advice.csv')}, content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][-1]['status'] == 'answered', answer
    claims = [c for c in answer['source_snapshot']['claims'] if c['target']['tool'] == 'suggest_column_types']
    results = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in claims}
    assert results['observation']['source_rows'] == len(frame)
    expected = {'category': 'category_maybe', 'invalid_date': 'category_maybe', 'valid_date': 'date_int_to_datetime', 'empty': None, 'keep': None, 'non_finite': None}[case]
    assert [s['suggested_type'] for s in results['suggestions']] == ([expected] if expected else [])
    assert all((c['limitations'] for c in claims))
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'suggest_column_types'))
    from tests.support.publication_inputs import verified_dispatch_original
    assert verified_dispatch_original(manager.get(sid), receipt)
    assert receipt['execution_binding_ref'] and receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    assert [name for name in model.calls if name != 'tool_search'] == ['load_data', 'suggest_column_types']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))


def test_type_advice_bounded_unique_sample_and_visible_values(engine):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop,_=engine;frame=pd.DataFrame({"value":[str(i+0.5) for i in range(100)]*3+[None]})
    persist_original_data(loop,"advice", frame)
    native_operation_request(loop,"给advice类型候选，核301条观测及前20个不同值、最多展示8值的范围。",["suggest_column_types"])
    first=native_method_result(loop,"suggest_column_types", {"name":"advice"}).data
    second=native_method_result(loop,"suggest_column_types", {"name":"advice"}).data
    assert first==second
    assert first["observation"]["source_rows"]==301
    assert len(first["suggestions"][0]["sample"])==8
    assert set(first["suggestions"][0]["sample"])<=set(frame.value.dropna())
    assert first["suggestions"][0]["suggested_type"]=="numeric"


def test_type_advice_missing_dataset_is_error_without_data_or_suggestions(engine):
    loop,_=engine
    native_operation_request(loop,'只给does_not_exist的类型建议；没有该输入时准确拒绝，不借orders。',['suggest_column_types'])
    receipt,result=native_tool_receipt(loop,'automatic','suggest_column_types',{'name':'does_not_exist'})
    assert not receipt and result['error_type']=='execution_not_authorized' and 'suggestions' not in result
    assert not loop.context.analysis_state.tool_receipts


def test_type_advice_receipt_cannot_publish_after_source_replacement(engine):
    import pandas as pd
    from data_agent.agent.publication import native
    loop,_=engine;persist_original_data(loop,"advice", pd.DataFrame({"value":[0,1]}))
    native_operation_request(loop,"给当前advice类型候选，不转换数据。",["suggest_column_types"])
    rid,_=execute(loop,"suggest_column_types",{"name":"advice"})
    assert native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    external_source_write(loop,"advice", pd.DataFrame({"value":[20260228,20260301]}))
    with pytest.raises(ValueError):native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


def test_interpret_dataset_complete_metrics_and_true_count(engine):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop,_=engine;frame=pd.DataFrame({f"metric_{i}":[float(i+1),float(i+2),float(i+3)] for i in range(10)})
    persist_original_data(loop,"interpret", frame)
    native_operation_request(loop,"解释interpret全部10个指标列的候选角色及真实列数。",["interpret_dataset"])
    result=native_method_result(loop,"interpret_dataset", {"name":"interpret"}).data
    assert {m["column"] for m in result["columns_classified"]["key_metrics"]}==set(frame.columns)
    assert result["analysis_signals"]["metric_count"]==10


def test_interpret_dataset_time_range_keeps_hour_and_timezone(engine):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop,_=engine;dates=pd.date_range("2026-10-01 12:00",periods=3,freq="h",tz="Asia/Shanghai")
    persist_original_data(loop,"interpret", pd.DataFrame({"event_time":dates,"value":[1.,2.,3.]}))
    native_operation_request(loop,"解释interpret日期范围，保小时及Asia/Shanghai时区。",["interpret_dataset"])
    result=native_method_result(loop,"interpret_dataset", {"name":"interpret"}).data
    assert result["time_range"]["min"]==dates[0].isoformat()
    assert result["time_range"]["max"]==dates[-1].isoformat()


def test_interpret_dataset_complete_target_relationships(engine):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop,_=engine;persist_original_data(loop,"interpret", pd.DataFrame({"user_id":[1,2,3]}))
    for i in range(6):persist_original_data(loop,"peer_"+str(i), pd.DataFrame({"user_id":[1,2,3],"value":[i,i+1,i+2]}))
    native_operation_request(loop,"解释interpret与明确选定peer_0至peer_5的共享user_id候选关系，保六表全部线索，不据此确认关联键。",["interpret_dataset"])
    result=native_method_result(loop,"interpret_dataset", {"name":"interpret"}).data
    assert {h["other_dataset"] for h in result["cross_dataset_hints"]}=={"peer_"+str(i) for i in range(6)}


@pytest.mark.parametrize("case",["hourly","bad_date","threshold","missing","empty"])
def test_interpret_heuristics_preserve_original_and_audit_date_scope(engine,case):
    import pandas as pd
    from data_agent.tools.registry import registry
    loop,_=engine
    values={"hourly":["2026-10-01 01:00:00","2026-10-01 02:00:00","2026-10-01 03:00:00"],"bad_date":["2026-10-01"]*20+["bad"],"threshold":["2026-10-01"]*4+["bad"],"missing":[None,None],"empty":[]}[case]
    frame=pd.DataFrame({"event_time":pd.Series(values,dtype="object"),"amount":list(range(len(values)))})
    persist_original_data(loop,"interpret", frame);identity=loop.context.workspace._publication_data_identity("interpret")
    native_operation_request(loop,"解释interpret的原列、日期解析范围与候选依据，不转换原列或据此决定分析可行性。",["interpret_dataset"])
    result=native_method_result(loop,"interpret_dataset", {"name":"interpret"}).data
    audit=result["date_observation"]["event_time"]
    assert audit["source_rows"]==len(values) and audit["original_dtype"]=="object"
    assert audit["missing_count"]==(2 if case=="missing" else 0)
    assert audit["parse_failed_count"]==(1 if case in {"bad_date","threshold"} else 0)
    assert audit["sample_size"]==min(20,len([v for v in values if v is not None]))
    assert audit["time_candidate"]==(case in {"hourly","bad_date","threshold"})
    assert result["heuristic_status"]=="candidate_only"
    assert result["grain_basis"] and result["column_role_basis"] and result["theme_basis"]
    assert "不可做" not in result["grain_hint"] and "确认此为" not in result["grain_hint"]
    if case=="hourly":assert "01:00:00" in result["time_range"]["min"]
    if case in {"bad_date","threshold"}:assert result["time_range"]["range_complete"] is False
    assert result["limitations"] and all(a["status"]=="candidate_only" for a in result["suggested_analyses"])
    pd.testing.assert_frame_equal(read_original_frame(loop,"interpret"),frame)
    assert loop.context.workspace._publication_data_identity("interpret")==identity


@pytest.mark.parametrize("fault",["theme","grain","basis","date_count","shape","roles","limitations","peer"])
def test_interpret_closed_adapter_rejects_tampered_heuristic_or_range(engine,monkeypatch,fault):
    import pandas as pd
    from data_agent.agent.publication import native
    loop,_=engine;persist_original_data(loop,"interpret", pd.DataFrame({"event_time":["2026-10-01","2026-10-02"],"amount":[1,2]}))
    native_operation_request(loop,"解释interpret候选主题、粒度、日期范围和原列角色，保规则及限制。",["interpret_dataset"])
    rid,_=execute(loop,"interpret_dataset",{"name":"interpret"});original=native.load_receipt_result
    assert native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    def changed(**kwargs):
        context,receipt,result,binding=original(**kwargs);result=deepcopy(result)
        if fault=="theme":result["theme"]="forged"
        elif fault=="grain":result["grain"]="individual"
        elif fault=="basis":result["grain_basis"]={"forged":True}
        elif fault=="date_count":result["date_observation"]["event_time"]["parse_failed_count"]=999
        elif fault=="shape":result["data_shape"]["rows"]=999
        elif fault=="roles":result["columns_classified"]["time_columns"]=[]
        elif fault=="peer":result["cross_dataset_hints"]=[{"other_dataset":"hidden"}]
        else:result["limitations"]=[]
        return context,receipt,result,binding
    monkeypatch.setattr(native,"load_receipt_result",changed)
    with pytest.raises(ValueError):native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


def test_interpret_all_actual_peer_reads_bound_before_dispatch_and_peer_replacement_rejected(engine):
    import pandas as pd
    from data_agent.agent.publication import native
    loop,_=engine;persist_original_data(loop,"peer", pd.DataFrame({"channel":["A","B"],"extra":[1,2]}))
    from tests.support.source_units import unit_request
    from tests.support.publication_runtime import kernel_request_frame
    from data_agent.llm.client import ToolCall
    unit_request(loop,'解释orders与peer实际候选关系')
    kernel_request_frame(loop,['interpret_dataset'],proposed=[ToolCall('interpret_scope','interpret_dataset',{'name':'orders'})])
    from tests.support.publication_inputs import observed_dispatch_original
    seen=[]
    def actual_dispatch():
        binding=observed_dispatch_original(loop.context,'interpret_dataset',{'name':'orders'})['binding']
        assert set(binding['input_data_identities'])=={'orders','peer'}
        seen.append(binding)
    rid,_=native_tool_receipt(loop,'registry','interpret_dataset',{'name':'orders'},before_execute=actual_dispatch)
    assert rid and len(seen)==1
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r["id"]==rid)
    assert set(receipt["data_identities"])=={"orders","peer"}
    assert native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]
    external_source_write(loop,"peer", pd.DataFrame({"channel":["C"],"extra":[9]}))
    with pytest.raises(ValueError):native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


@pytest.mark.parametrize("phase",["idle","error"])
def test_interpret_forbidden_scope_leaks_no_candidates(engine,phase):
    loop,_=engine
    result=_forbidden_inspection(loop,'interpret_dataset',phase)
    assert result['error'] and 'columns_classified' not in result


@pytest.mark.parametrize('case', ['hourly', 'bad_date', 'empty'])
def test_normal_app_interpret_upload_plan_sse_save_refresh_export(engine, case):
    import io
    import pandas as pd
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    origin, cfg = engine
    origin._reset_turn_tracking()
    values = {'hourly': ['2026-10-01 01:00:00', '2026-10-01 02:00:00', '2026-10-01 03:00:00'], 'bad_date': ['2026-10-01'] * 20 + ['bad'], 'empty': []}[case]
    frame = pd.DataFrame({'event_time': values, 'amount': list(range(len(values)))})
    content = '分析上传数据，将其命名为experiment；交付列角色、粒度和主题候选及日期解析范围，具体分析仍需核对方法前提。'
    keys = ['columns_classified', 'grain_basis', 'theme_basis', 'date_observation', 'time_range', 'cross_dataset_hints']
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment'], 'parameters': {'interpret_output': key}}} for key in keys]
    model = _NativeProductModel(content, 'experiment', 'interpret_dataset', {'name': 'experiment'}, specs, product_filters=[{'kind': 'claim', 'tool': 'interpret_dataset', 'dataset': 'experiment', 'parameters': {'interpret_output': 'columns_classified'}}, {'kind': 'claim', 'tool': 'interpret_dataset', 'dataset': 'experiment', 'parameters': {'interpret_output': 'grain_basis'}}, {'kind': 'claim', 'tool': 'interpret_dataset', 'dataset': 'experiment', 'parameters': {'interpret_output': 'theme_basis'}}, {'kind': 'claim', 'tool': 'interpret_dataset', 'dataset': 'experiment', 'parameters': {'interpret_output': 'date_observation'}}, {'kind': 'claim', 'tool': 'interpret_dataset', 'dataset': 'experiment', 'parameters': {'interpret_output': 'time_range'}}, {'kind': 'claim', 'tool': 'interpret_dataset', 'dataset': 'experiment', 'parameters': {'interpret_output': 'cross_dataset_hints'}}], authorization_permissions='all')
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 's3_interpret_' + case
    raw = frame.to_csv(index=False).encode('utf-8')
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(raw), 'interpret.csv')}, content_type='multipart/form-data').get_json()
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
        model.ticket = ticket
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['requirement_outcomes'][-1]['status'] == 'answered', answer
    claims = [c for c in answer['source_snapshot']['claims'] if c['target']['tool'] == 'interpret_dataset']
    results = {c['basis_refs'][0]['result_path'][0]: c['value'] for c in claims}
    assert set(keys) <= results.keys() and all((c['limitations'] for c in claims))
    if case == 'bad_date':
        assert results['time_range']['range_complete'] is False
    assert results['cross_dataset_hints'] == []
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'interpret_dataset'))
    from tests.support.publication_inputs import verified_dispatch_original
    assert verified_dispatch_original(manager.get(sid), receipt)
    assert receipt['execution_binding_ref'] and receipt['required_delivery_ids'] == [d['id'] for d in receipt['execution_deliveries']]
    assert [name for name in model.calls if name != 'tool_search'] == ['load_data', 'interpret_dataset']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))


@pytest.mark.parametrize("kind",["table","measurement"])
def test_interpret_formal_product_kind_and_exact_output(engine,kind):
    loop,_=engine;scope={"datasets":["orders"],"parameters":{"interpret_output":"columns_classified"}}
    if kind=="measurement":scope["quantity"]="count"
    request(loop,"交付列角色候选",[{"kind":kind,"scope":scope}]);execute(loop,"interpret_dataset",{"name":"orders"})
    assert bool(component_snapshot(loop).as_dict()["requirements"][0]["claim_ids"])==(kind=="table")


def test_interpret_execution_scope_excludes_hidden_peers(engine):
    import pandas as pd
    from data_agent.tools.registry import registry
    from tests.support.execution_authorization import authorize_existing_request
    loop,_=engine;persist_original_data(loop,'hidden',pd.DataFrame({'channel':['A','B'],'secret':[1,2]}))
    native_operation_request(loop,'仅解释orders，不读取hidden。',['interpret_dataset'])
    operation=registry.get('interpret_dataset').execution_domain
    author=authorize_existing_request(loop,proposed=[ToolCall('selected_interpretation','interpret_dataset',{'name':'orders'})],permitted=['interpret_dataset'],business_scope={'decision':'allow',
        'businesses':[],
        'sources':[{'source_ref':_source_name,'operations':[operation],'fields':None,'row_scope':None,'allow_derived':False} for _source_name in ['orders']],
        'operations':[operation],
        'parameter_limits':[],
        'method_limits':[{'operation':operation,'methods':['interpret_dataset']}],
        'files':[],
        'answer_refs':[],
        'output_limits':[]})
    rid,result=native_tool_receipt(loop,'registry','interpret_dataset',{'name':'orders'})
    assert rid and result['dataset_reads']==['orders'] and not result['cross_dataset_hints']
    assert 'hidden' not in encode(result) and len(author.requests)==1
    assert loop.context.analysis_state.tool_receipts[-1]['data_identities'].keys()=={'orders'}


def test_interpret_peer_added_after_dispatch_remains_unread_without_permission(engine,monkeypatch):
    import pandas as pd
    from data_agent.tools.registry import registry
    from data_agent.agent.publication import native
    from tests.support.publication_runtime import native_tool_receipt
    from tests.support.source_units import unit_request,external_source_write
    loop,_=engine
    unit_request(loop,'仅解释当前orders，不读取其他对象。')
    actual=registry.execute;injected=[]
    def execute_after_capture(name,args):
        if name=='interpret_dataset' and not injected:
            external_source_write(loop,'new_peer',pd.DataFrame({'channel':['A','B']}))
            injected.append(True)
        return actual(name,args)
    monkeypatch.setattr(registry,'execute',execute_after_capture)
    rid,result=native_tool_receipt(loop,'automatic','interpret_dataset',{'name':'orders'})
    assert injected and rid and result['dataset_reads']==['orders']
    assert not result['cross_dataset_hints'] and 'new_peer' not in encode(result)
    receipt=next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)
    assert set(receipt['input_data_identities'])==set(receipt['data_identities'])=={'orders'}
    assert native.resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


@pytest.mark.parametrize("case",["75percent","native_tz","identifier","keywords"])
def test_interpret_adjacent_heuristic_candidates_and_date_observations(engine,case):
    import pandas as pd
    from data_agent.tools.registry import registry
    frames={"75percent":pd.DataFrame({"when":["2026-10-01"]*3+["bad"]}),
        "native_tz":pd.DataFrame({"when":pd.to_datetime(["2026-10-01 12:34:56.123456789+08:00",None])}),
        "identifier":pd.DataFrame({"user_id":[1,2,3,4,4],"amount":[1,2,3,4,5]}),
        "keywords":pd.DataFrame({"total_amount":[1,2,3],"sum_items":[4,5,6]})}
    loop,_=engine;frame=frames[case];persist_original_data(loop,"interpret", frame)
    native_operation_request(loop,"解释interpret的相邻启发候选，保原始日历、时区、标识符和聚合字段依据，不据此授分析权。",["interpret_dataset"])
    data=native_method_result(loop,"interpret_dataset",{"name":"interpret"}).data
    assert "可做" not in data["grain_hint"] and "确认此为" not in data["grain_hint"]
    if case=="75percent":assert data["date_observation"]["when"]["sample_parseable_count"]==3 and data["time_range"] is None
    if case=="native_tz":assert data["time_range"]["min"]=="2026-10-01T12:34:56.123456789+08:00" and data["date_observation"]["when"]["missing_count"]==1
    if case=="identifier":assert data["grain"]=="individual" and "不保证实体唯一性" in data["grain_basis"]["rule"]
    if case=="keywords":assert data["grain"]=="aggregate" and "不证明实际聚合" in data["grain_basis"]["rule"]
    pd.testing.assert_frame_equal(read_original_frame(loop,"interpret"),frame)


_InterpretMultiModel=_NativeProductModel


def test_normal_app_interpret_two_actual_upload_sources_plan_sse_save_refresh_export(engine):
    import io
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    origin, cfg = engine
    origin._reset_turn_tracking()
    content = '解释第一份上传数据，将其命名为experiment；第二份将其命名为peer；交付这两份来源之间的候选共享列与原范围，不直接批准合并。'
    specs = [{'kind': 'table', 'scope': {'datasets': ['experiment', 'peer'], 'parameters': {'interpret_output': 'cross_dataset_hints'}}}]
    model = _InterpretMultiModel(content, 'experiment', 'interpret_dataset', {'name': 'experiment'}, specs, product_filters=[{'kind': 'claim', 'tool': 'interpret_dataset', 'dataset': 'experiment', 'parameters': {'interpret_output': 'cross_dataset_hints'}}])
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 's3_interpret_two_sources'
    raws = [b'user_id,amount\n1,3\n2,4\n', b'user_id,visits\n1,2\n2,1\n']
    with app.test_client() as http:
        tickets = [http.post('/api/upload', data={'file': (io.BytesIO(raw), f'source{i}.csv')}, content_type='multipart/form-data').get_json() for i, raw in enumerate(raws)]
        assert all((t['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest() for t, raw in zip(tickets, raws)))
        model.actions = [('load_data', {'source': 'upload:' + ticket['upload_id'], 'name': name}) for name, ticket in zip(['experiment', 'peer'], tickets)] + [('interpret_dataset', {'name': 'experiment'})]
        from data_agent.tools.registry import registry
        permitted = ('load_data', 'interpret_dataset')
        operations = sorted({registry.get(name).execution_domain for name in permitted})
        model.authorization_scope = {'decision': 'allow', 'businesses': [], 'sources': [{'source_ref': 'upload:' + ticket['upload_id'], 'operations': operations, 'fields': None, 'row_scope': None, 'allow_derived': True} for ticket in tickets], 'operations': operations, 'parameter_limits': [], 'method_limits': [{'operation': operation, 'methods': [name for name in permitted if registry.get(name).execution_domain == operation]} for operation in operations], 'files': [{'path': 'upload:' + ticket['upload_id'], 'sha256': ticket['sha256']} for ticket in tickets], 'answer_refs': [], 'output_limits': []}
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': tickets})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content'] and answer['requirement_outcomes'][-1]['status'] == 'answered', answer
    claim = next((c for c in answer['source_snapshot']['claims'] if c['basis_refs'][0].get('result_path') == ['cross_dataset_hints']))
    assert claim['value'] == [{'other_dataset': 'peer', 'shared_columns': ['user_id'], 'rows_other': 2, 'overlap_pct': 1.0}]
    receipt = next((r for r in manager.get(sid).context.analysis_state.tool_receipts if r['tool_name'] == 'interpret_dataset'))
    assert set(receipt['data_identities']) == {'experiment', 'peer'} and receipt['execution_binding_ref']
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))



def _authorize_page_source(loop,path,raw):
    """Explicit component source, one current C14; page proposals grant nothing."""
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    assert path.read_bytes()==raw
    native_operation_request(loop,'读取本轮明确选定read.txt的原文，保原SHA、分页范围及字符，不授其他文件或计算权。',['read_file'])
    return authorize_existing_request(loop,permitted=['read_file'],proposed=[ToolCall('selected_page','read_file',{'path':str(path)})],
        files=[{'path':str(path.resolve()),'sha256':'sha256:'+hashlib.sha256(raw).hexdigest()}])


@pytest.mark.parametrize("raw,limit,max_chars,expected",[
    (b"alpha\nbeta\ngamma\n",1,2000,"alpha\n"),
    (b"alpha\nbeta\ngamma\n",2,2000,"alpha\nbeta\n"),
    (b"alpha\nbeta\ngamma\n",None,2000,"alpha\nbeta\ngamma\n"),
    (b"alpha\nbeta",1,3,"alp"),
    (b"alpha\n"+b"x"*3000,1,2000,"alpha\n"),
    (b"",1,2000,""),
    (b"\n\nbeta",1,2000,"\n"),
    ("你😊\r\n二\r第三\n".encode("utf-8"),2,2000,"你😊\n二\n"),
])
def test_read_page_real_content_line_character_limits_and_raw_identity(engine,raw,limit,max_chars,expected):
    loop,cfg=engine;path=cfg.project_resolved/'read.txt';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
    _authorize_page_source(loop,path,raw)
    args={'path':str(path),'limit':limit,'max_chars':max_chars}
    first,original=native_tool_receipt(loop,'direct','read_file',args,result_kind='native')
    assert isinstance(original,str)
    page=json.loads(original)
    second,other=native_tool_receipt(loop,'registry','read_file',args)
    assert first and second and page==other
    assert page['schema_version']=='file_page.v1' and page['content']==expected
    assert page['sha256']==hashlib.sha256(raw).hexdigest() and page['offset']==0
    assert page['end_offset']==page['returned_chars']==len(expected)
    assert page['total_chars']==len(raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n'))
    assert page['limit']==limit and page['max_chars']==max_chars and page['returned_lines']==len(expected.splitlines())
    assert page['next_offset']==(len(expected) if len(expected)<page['total_chars'] else None)
    assert 'more lines' not in page['content'] and path.read_bytes()==raw
    from data_agent.tools.registry import registry
    for receipt in loop.context.analysis_state.tool_receipts:
        assert receipt['method_parameters']==registry.get('read_file').effective_arguments(args)
        assert not {'view','source_answer','scope'}.intersection(receipt['file_binding']['arguments'])


@pytest.mark.parametrize("argument,value",[("limit",-1),("limit",0),("limit",True),("limit",1.5),("limit","1"),("offset",-1),("offset",True),("offset",1.5),("max_chars",0),("max_chars",2001),("max_chars",True),("max_chars",1.5)])
def test_read_page_invalid_bounds_rejected_by_direct_and_registry(engine,argument,value):
    from data_agent.tools.registry import registry
    from data_agent.agent.publication.contracts import ContractError
    loop,cfg=engine;path=cfg.project_resolved/'read.txt';path.parent.mkdir(parents=True,exist_ok=True);raw=b'secret';path.write_bytes(raw)
    _authorize_page_source(loop,path,raw)
    valid={'path':str(path),'offset':0,'limit':1,'max_chars':2000};invalid={**valid,argument:value};observed=[]
    def at_actual_dispatch():
        with pytest.raises(ContractError) as direct:registry.get('read_file').func(**invalid)
        assert direct.value.code=='execution_dispatch_binding' and 'secret' not in str(direct.value)
        rejected=registry.execute('read_file',invalid)
        assert rejected.is_error and rejected.data['error_type']=='invalid_tool_arguments' and 'secret' not in rejected.summary
        observed.append(True)
    receipt,positive=native_tool_receipt(loop,'registry','read_file',valid,before_execute=at_actual_dispatch)
    assert receipt and positive['content']=='secret' and observed==[True]
    assert len(loop.context.analysis_state.tool_receipts)==1


@pytest.mark.parametrize("offset",[0,2,5])
def test_read_page_actual_offset_and_eof_range(engine,offset):
    loop,cfg=engine;path=cfg.project_resolved/'read.txt';path.parent.mkdir(parents=True,exist_ok=True);raw=b'a\nb\nc';path.write_bytes(raw)
    _authorize_page_source(loop,path,raw)
    rid,page=native_tool_receipt(loop,'direct','read_file',{'path':str(path),'offset':offset,'limit':1,'max_chars':2})
    assert rid
    expected='a\n' if offset==0 else 'b\n' if offset==2 else ''
    assert page['content']==expected and page['offset']==offset and page['end_offset']==offset+len(expected)
    assert page['next_offset']==(offset+len(expected) if offset+len(expected)<5 else None)


def test_read_page_no_mix_after_source_replacement_and_no_replacement_characters(engine):
    loop,cfg=engine;path=cfg.project_resolved/'read.txt';path.parent.mkdir(parents=True,exist_ok=True);raw=b'alpha\nbeta\n';path.write_bytes(raw)
    _authorize_page_source(loop,path,raw)
    rid,page=native_tool_receipt(loop,'direct','read_file',{'path':str(path),'limit':1});assert rid
    prior=deepcopy(loop.context.analysis_state.tool_receipts[-1]);ref=prior['detail_ref'];original=cfg.sessions_resolved/loop.session_id/ref['path'];original_bytes=original.read_bytes()
    path.write_bytes(b'alpha\nchanged\n')
    rid,rejected=native_tool_receipt(loop,'direct','read_file',{'path':str(path),'offset':page['next_offset'],'expected_sha256':page['sha256']})
    assert not rid and rejected['error_type']=='execution_not_authorized'
    bad=b'bad-utf8-\xff';path.write_bytes(bad)
    _authorize_page_source(loop,path,bad)
    rid,rejected=native_tool_receipt(loop,'direct','read_file',{'path':str(path)},result_kind='native')
    assert not rid and isinstance(rejected,str) and rejected.startswith('Error:') and '\ufffd' not in rejected
    assert original.read_bytes()==original_bytes and loop.context.analysis_state.tool_receipts[0]==prior


@pytest.mark.parametrize("path",["../secret.txt","sessions/other/output/secret.txt","sessions/native_contract/messages.jsonl"])
def test_read_page_preserves_workspace_and_session_permission_boundary(engine,path):
    loop,cfg=engine;cfg.project_resolved.mkdir(parents=True,exist_ok=True)
    (cfg.project_resolved.parent/'secret.txt').write_bytes(b'hidden-secret')
    other=cfg.sessions_resolved/'other/output';other.mkdir(parents=True,exist_ok=True);(other/'secret.txt').write_bytes(b'hidden-secret')
    private=cfg.sessions_resolved/loop.session_id/'messages.jsonl';private.parent.mkdir(parents=True,exist_ok=True);private.write_bytes(b'hidden-secret')
    selected=cfg.project_resolved/'read.txt';selected.write_bytes(b'visible')
    _authorize_page_source(loop,selected,b'visible')
    rid,error=native_tool_receipt(loop,'registry','read_file',{'path':path})
    assert not rid and error['error_type']=='execution_not_authorized' and 'hidden-secret' not in json.dumps(error)
    assert not loop.context.analysis_state.tool_receipts


def test_read_page_full_unicode_reassembly_and_compaction_keeps_exact_page(engine):
    from data_agent.tools.registry import ToolResult
    loop,cfg=engine;path=cfg.project_resolved/'read.txt';path.parent.mkdir(parents=True,exist_ok=True)
    raw=('你😊\r\n'+'x'*2100+'\r尾\n').encode('utf-8');path.write_bytes(raw)
    author=_authorize_page_source(loop,path,raw);parts=[];offset=0;sha=hashlib.sha256(raw).hexdigest()
    for index in range(20):
        rid,original=native_tool_receipt(loop,'direct','read_file',{'path':str(path),'offset':offset,'limit':1,'max_chars':700,'expected_sha256':sha},result_kind='native')
        assert rid and isinstance(original,str)
        page=json.loads(original)
        delivered=loop._compact_tool_output(ToolResult.from_str(original),SimpleNamespace(id='read-page-'+str(index),name='read_file'))
        assert original==delivered;parts.append(page['content'])
        if page['next_offset'] is None:break
        assert page['next_offset']>offset;offset=page['next_offset']
    else:pytest.fail('paging did not reach EOF')
    assert ''.join(parts)==raw.decode('utf-8').replace('\r\n','\n').replace('\r','\n') and len(author.requests)==1


class _ReadPagingModel(_NativeProductModel):
    """Uses only actual tool messages to request a bounded continuation."""
    def __init__(self,content,args):
        specs=[{"kind":"measurement","scope":{"datasets":["experiment"],"quantity":"rows"}}]
        super().__init__(content,"experiment","describe_dataset",{"name":"experiment"},specs,[("read_file",args)],product_filters=[{"kind":"claim","tool":"describe_dataset","dataset":"experiment","statistic":"rows"}], authorization_permissions='all')
        self.reading=False;self.pages=[];self.page_args=args
    def chat(self,messages,system="",tools=None,**kw):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=tools, **{k: v for k, v in kw.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        from tests.support.execution_authorization import is_authorization_request
        if is_authorization_request(tools):
            return super().chat(messages,system,tools,**kw)
        from data_agent.llm.client import Response,ToolCall
        if self.reading:
            last=next(m for m in reversed(messages) if m.get("role")=="tool" and m.get('name')=='read_file')
            page=json.JSONDecoder().raw_decode(last["content"].lstrip())[0]
            assert page["schema_version"]=="file_page.v1";self.pages.append(page)
            if page["next_offset"] is not None:
                self.calls.append("read_file")
                return Response(tool_calls=[ToolCall("read-next-"+str(len(self.pages)),"read_file",dict(self.page_args,offset=page["next_offset"],expected_sha256=page["sha256"]))])
            self.reading=False
        response=super().chat(messages,system,tools,**kw)
        if any(c.name=="read_file" for c in response.tool_calls or []):self.reading=True
        return response


@pytest.mark.parametrize('case,raw', [('short', b'alpha\nbeta\n'), ('long', b'alpha\n' + b'x' * 2050 + b'\nbeta\n'), ('unicode', '你😊\r\n二\r第三\n'.encode('utf-8')), ('empty', b'')])
def test_normal_app_read_page_upload_plan_tool_continuation_sse_save_refresh_export(engine, case, raw):
    import io
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    origin, cfg = engine
    origin._reset_turn_tracking()
    cfg.project_resolved.mkdir(parents=True, exist_ok=True)
    source = cfg.project_resolved / 'read.txt'
    source.write_bytes(raw)
    content = '分析上传数据，将其命名为experiment；用read_file逐页核对工作目录read.txt的文本范围，正式分析交付为上传表记录数。'
    model = _ReadPagingModel(content, {'path': 'read.txt', 'limit': 1, 'max_chars': 2000})
    model.authorization_files = [{'path': 'read.txt', 'sha256': 'sha256:' + hashlib.sha256(raw).hexdigest()}]
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    sid = 's3_read_page_' + case
    upload = b'amount\n1\n2\n3\n'
    with app.test_client() as http:
        ticket = http.post('/api/upload', data={'file': (io.BytesIO(upload), 'data.csv')}, content_type='multipart/form-data').get_json()
        model.ticket = ticket
        assert ticket['sha256'] == 'sha256:' + hashlib.sha256(upload).hexdigest()
        response = http.post('/api/chat', json={'session_id': sid, 'message': content, 'uploads': [ticket]})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    assert ''.join((p['content'] for p in model.pages)) == raw.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
    assert model.pages and all((p['sha256'] == hashlib.sha256(raw).hexdigest() for p in model.pages))
    assert all((p['returned_lines'] <= 1 and p['returned_chars'] <= 2000 and (p['end_offset'] == p['offset'] + len(p['content'])) for p in model.pages))
    if case == 'long':
        assert model.pages[0]['content'] == 'alpha\n' and len(model.pages) == 4
    loop = manager.get(sid)
    receipts = [r for r in loop.context.analysis_state.tool_receipts if r['tool_name'] == 'read_file']
    assert len(receipts) == len(model.pages) and all(('plan_id' not in r and 'step_id' not in r and r['detail_ref']['sha256'] and r['execution_deliveries'] for r in receipts))
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['body'] == saved['content'] == ends[0]['reply_content'] and answer['requirement_outcomes'][-1]['status'] == 'answered'
    assert any((c['label'] == '记录数' and c['value'] == 3 for c in answer['source_snapshot']['claims']))
    file_claims = [c for c in answer['source_snapshot']['claims'] if c['target'].get('tool') == 'read_file']
    assert all((c['scope']['dataset'] is None and c['basis_refs'][0]['data_identities'] == {} for c in file_claims))
    assert not {c['id'] for c in file_claims}.intersection(answer['source_snapshot']['requirements'][-1]['claim_ids'])
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))
    assert source.read_bytes() == raw


def test_read_page_public_schema_exposes_exact_supported_bounds():
    from data_agent.tools.registry import registry
    fields=registry.get("read_file").parameters["properties"]
    assert fields["limit"]["minimum"]==1 and set(fields["limit"]["type"])=={"integer","null"}
    assert fields["offset"]["minimum"]==0 and fields["max_chars"]["minimum"]==1 and fields["max_chars"]["maximum"]==2000


def test_read_page_offset_beyond_eof_does_not_report_reversed_range(engine):
    loop,cfg=engine;path=cfg.project_resolved/'read.txt';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'abc')
    _authorize_page_source(loop,path,b'abc')
    rid,result=native_tool_receipt(loop,'direct','read_file',{'path':str(path),'offset':4},result_kind='native')
    assert not rid and isinstance(result,str) and result.startswith('Error:') and 'offset' in result
    assert not loop.context.analysis_state.tool_receipts


def test_read_page_invalid_limit_rejected_before_file_content_read(engine,monkeypatch):
    from pathlib import Path
    loop,cfg=engine;path=cfg.project_resolved/'read.txt';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'secret')
    _authorize_page_source(loop,path,b'secret')
    read=Path.read_bytes;reads=[]
    def tracked(current):
        if current.resolve()==path.resolve():reads.append(str(current))
        return read(current)
    monkeypatch.setattr(Path,'read_bytes',tracked)
    rid,result=native_tool_receipt(loop,'automatic','read_file',{'path':str(path),'limit':0})
    assert not rid and result['error_type']=='invalid_tool_arguments' and result['path']==['limit']
    assert reads==[] and not loop.context.analysis_state.tool_receipts


def _file_receipt(loop,tool,args,*,source_files=('read.txt',)):
    from tests.support.execution_authorization import authorize_existing_request
    from data_agent.llm.client import ToolCall
    from data_agent.config import get_config
    files=[{'path':name,'sha256':'sha256:'+hashlib.sha256(
        (get_config().project_resolved/name).read_bytes()).hexdigest()}
        for name in source_files if (get_config().project_resolved/name).is_file()]
    authorize_existing_request(loop,permitted=('read_file','list_files'),files=files,
        proposed=[ToolCall('selected_file',tool,args)])
    return execute(loop,tool,args)


def _file_spec(tool="read_file", **args):
    params={"file_scope":"current_readable","file_output":"content" if tool=="read_file" else "entries"}
    if tool=="read_file":params.update(file_path=args.get("path","read.txt"),file_offset=args.get("offset",0),file_max_chars=args.get("max_chars",2000),file_limit=args.get("limit"))
    else:params["file_pattern"]=args.get("pattern","*.txt")
    return {"kind":"table","scope":{"datasets":[],"parameters":params}}


@pytest.mark.parametrize("case",["text","empty","crlf","page","catalog","empty_catalog"])
def test_file_delivery_formal_scope(engine,case):
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    loop,cfg=engine;root=cfg.project_resolved;root.mkdir(parents=True,exist_ok=True)
    raw={"text":b"alpha\nbeta\n","empty":b"","crlf":"甲\r\n乙\r丙".encode(),"page":b"alpha\nbeta\n"}.get(case,b"alpha")
    if case!="empty_catalog":(root/"read.txt").write_bytes(raw)
    tool="list_files" if "catalog" in case else "read_file"
    args={"pattern":"*.txt"} if tool=="list_files" else {"path":"read.txt","offset":6 if case=="page" else 0,"limit":1}
    request(loop,"仅交付文件原文或文件目录",_file_spec(tool,**args))
    rid,result=_file_receipt(loop,tool,args)
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    (cfg.sessions_resolved.parent/'file-component.json').write_text(json.dumps({'snapshot':snap.as_dict(),'answer':loop._accepted_answer,'result':result},ensure_ascii=False),encoding='utf-8')
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered",loop._accepted_answer['requirement_outcomes']
    assert "单位未知" not in body
    assert snap.as_dict()["data_identities"]=={}
    assert persist_component_answer(loop,{"role":"assistant"},body) is None
    saved=load_session(loop.session_id)["messages"][-1]
    assert read_answer(loop.session_id,saved["answer_ref"])["body"]==body


@pytest.mark.parametrize('case', ['read', 'empty', 'artifact', 'catalog', 'empty_catalog'])
def test_file_delivery_normal_app_plan_save_refresh_export(engine, case):
    from data_agent.web.app import create_app
    from data_agent.web.agent_manager import AgentManager
    from data_agent.session.history import load_session
    from data_agent.agent.publication.accepted_answers import read_answer
    origin, cfg = engine
    origin._reset_turn_tracking()
    root = cfg.project_resolved
    root.mkdir(parents=True, exist_ok=True)
    sid = 's3_file_delivery_' + case
    path = 'sessions/' + sid + '/output/read.txt' if case == 'artifact' else 'read.txt'
    fp = cfg.sessions_resolved / sid / 'output/read.txt' if case == 'artifact' else root / path
    if case != 'empty_catalog':
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(b'' if case == 'empty' else b'alpha\nbeta\n')
    tool = 'list_files' if 'catalog' in case else 'read_file'
    args = {'pattern': '*.txt'} if tool == 'list_files' else {'path': path, 'limit': 1}
    content = '仅交付文件原文片段或文件目录，不计算文件内数据结论。'
    model = _NativeProductModel(content, None, tool, args, [_file_spec(tool, **args)], product_filters=[{'kind': 'claim', 'tool': tool}], authorization_permissions='all')
    model.authorization_files = [{'path': path, 'sha256': 'sha256:' + hashlib.sha256(fp.read_bytes()).hexdigest()}] if fp.is_file() else []
    manager = AgentManager(client_factory=lambda **kw: model, auxiliary_client_factory=lambda: model)
    app = create_app()
    app.config['agent_manager'] = manager
    with app.test_client() as http:
        response = http.post('/api/chat', json={'session_id': sid, 'message': content})
        events = [(b.split('\n', 1)[0][7:], json.loads(b.split('\ndata: ', 1)[1])) for b in response.get_data(as_text=True).split('\n\n') if b.startswith('event:')]
        ends = [d for e, d in events if e == 'turn_end']
        assert len(ends) == 1 and ends[0]['status'] == 'completed', events
        refreshed = http.get('/api/sessions/' + sid).get_json()
    saved = load_session(sid)['messages'][-1]
    answer = read_answer(sid, saved['answer_ref'])
    assert answer['requirement_outcomes'][0]['status'] == 'answered', answer
    assert answer['body'] == saved['content'] == ends[0]['reply_content']
    assert answer['source_snapshot']['data_identities'] == {}
    assert model.calls == ['tool_search', tool]
    assert not hasattr(manager.get(sid).context.analysis_state, 'analysis_plan')
    assert any((m.get('answer_ref') == saved['answer_ref'] for m in refreshed['messages']))


@pytest.mark.parametrize("fault",["content","result_sha","end_offset","path","arguments","canonical_path","session","permission","source","missing_binding"])
def test_file_delivery_rejects_tampered_receipt_range_permission_and_source(engine,fault):
    from data_agent.agent.publication.native import resolve_native_products
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;root=cfg.project_resolved;root.mkdir(parents=True,exist_ok=True);source=root/"read.txt";source.write_text("alpha\nbeta\n",encoding="utf-8")
    request(loop,"仅交付文件原文",_file_spec(limit=1));rid,result=_file_receipt(loop,"read_file",{"path":"read.txt","limit":1})
    receipt=loop.context.analysis_state.tool_receipts[-1]
    if fault in {"content","result_sha","end_offset","path"}:
        result[{"content":"content","result_sha":"sha256","end_offset":"end_offset","path":"path"}[fault]]={"content":"fake","result_sha":"0"*64,"end_offset":99,"path":"other.txt"}[fault]
        _tamper(loop,cfg,rid,result)
    elif fault=="arguments":receipt["arguments"]["offset"]=1
    elif fault=="canonical_path":receipt["file_binding"]["canonical_path"]=str(root/"other.txt")
    elif fault=="session":receipt["file_binding"]["session_id"]="other-session"
    elif fault=="permission":receipt["file_binding"]["permission_scope"]["project_root"]=str(root/"other")
    elif fault=="source":source.write_text("changed",encoding="utf-8")
    else:receipt.pop("file_binding")
    with pytest.raises(ValueError):resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


@pytest.mark.parametrize("kind",["measurement","chart","forecast","fit","series","scenario"])
def test_file_delivery_cannot_supply_dataset_or_method_identity(kind):
    from data_agent.agent.delivery_contracts import validate_business_scope
    scope=_file_spec()["scope"]
    with pytest.raises(ValueError):validate_business_scope(scope,required=True,measurement=kind=="measurement",metadata=kind=="table")


@pytest.mark.parametrize("fault",["no_path","no_offset","data_identity","mixed_catalog","wrong_output","statistic"])
def test_file_delivery_required_scope_rejects_ambiguous_or_borrowed_identity(fault):
    from data_agent.agent.delivery_contracts import validate_business_scope
    scope=_file_spec()["scope"];p=scope["parameters"]
    if fault=="no_path":p.pop("file_path")
    elif fault=="no_offset":p.pop("file_offset")
    elif fault=="data_identity":scope["datasets"]=["orders"]
    elif fault=="mixed_catalog":p.update(catalog_scope="current_visible",catalog_output="datasets")
    elif fault=="wrong_output":p["file_output"]="entries"
    else:scope["quantity"]="sum"
    with pytest.raises(ValueError):validate_business_scope(scope,required=True,metadata=True)


@pytest.mark.parametrize("fault",["path","offset","limit","sha"])
def test_file_delivery_cannot_close_different_requested_range(engine,fault):
    loop,cfg=engine;root=cfg.project_resolved;root.mkdir(parents=True,exist_ok=True);(root/"read.txt").write_text("alpha\nbeta",encoding="utf-8");(root/"other.txt").write_text("alpha\nbeta",encoding="utf-8")
    spec=_file_spec(limit=1)
    p=spec["scope"]["parameters"]
    p[{"path":"file_path","offset":"file_offset","limit":"file_limit","sha":"file_sha256"}[fault]]={"path":"other.txt","offset":1,"limit":2,"sha":"0"*64}[fault]
    request(loop,"交付指定文件范围",spec);_file_receipt(loop,"read_file",{"path":"read.txt","limit":1})
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]!="answered"


@pytest.mark.parametrize("tool",["read_file","list_files"])
def test_file_delivery_commit_rechecks_actual_source_after_render(engine,tool):
    from tests.support.publication_runtime import _NativeProductModel
    from tests.support.review_observation import observed_turn,observe_commit
    loop,cfg=engine
    root=cfg.project_resolved;root.mkdir(parents=True,exist_ok=True)
    source=root/'read.txt';source.write_text('alpha',encoding='utf-8')
    args={'path':'read.txt'} if tool=='read_file' else {'pattern':'*.txt'}
    original='交付文件范围'
    model=_NativeProductModel(original,None,tool,args,[_file_spec(tool,**args)],product_filters=[{"kind":"claim","tool":tool}], authorization_permissions='all')
    model.authorization_files=[{'path':'read.txt','sha256':'sha256:'+hashlib.sha256(source.read_bytes()).hexdigest()}]
    def change_before_commit(loop,message,body):
        assert loop._accepted_answer['requirement_outcomes'][0]['status']=='answered'
        source.write_text('changed',encoding='utf-8')
    loop.client=loop.auxiliary_llm_client=model
    with observe_commit(change_before_commit) as records:
        observed_turn(loop,original)
    assert len(records)==1,records
    record,=records
    assert record['error'],record
    assert record['before'].messages==record['after'].messages
    assert not loop.context.analysis_state.accepted_answers



@pytest.mark.parametrize("fault",["omit_entry","fake_entry","changed_source","cross_session"])
def test_file_delivery_catalogue_exact_snapshot_rejects_tamper(engine,fault):
    from data_agent.agent.publication.native import resolve_native_products
    from tests.test_r3_comparison_host_claims import _tamper
    loop,cfg=engine;root=cfg.project_resolved;root.mkdir(parents=True,exist_ok=True);source=root/"read.txt";source.write_text("alpha",encoding="utf-8")
    request(loop,"列出文件",_file_spec("list_files",pattern="*.txt"));rid,result=_file_receipt(loop,"list_files",{"pattern":"*.txt"})
    if fault=="omit_entry":result["entries"]=[];result["returned_entries"]=0;_tamper(loop,cfg,rid,result)
    elif fault=="fake_entry":result["entries"][0]["path"]="fake.txt";_tamper(loop,cfg,rid,result)
    elif fault=="changed_source":source.unlink()
    else:loop.context.analysis_state.tool_receipts[-1]["file_binding"]["session_id"]="other-session"
    with pytest.raises((ValueError,OSError)):resolve_native_products(session_id=loop.session_id,receipt_id=rid)[0]


def test_file_delivery_catalogue_retains_original_enumeration_time_without_ledger_feedback(engine):
    loop,cfg=engine;root=cfg.project_resolved;root.mkdir(parents=True,exist_ok=True);(root/"read.txt").write_text("alpha",encoding="utf-8")
    # '**/*' includes tool_outputs; persisting this receipt must not mutate its own captured catalogue.
    request(loop,"列出此时全部文件",_file_spec("list_files",pattern="**/*"));rid,result=_file_receipt(loop,"list_files",{"pattern":"**/*"})
    (root/"later.txt").write_text("later",encoding="utf-8")
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="answered"
    claim=next(c for c in snap.as_dict()["claims"] if c["basis_refs"][0]["receipt_id"]==rid)
    assert claim["value"]==result["entries"] and not any(e["path"]=="later.txt" for e in claim["value"])
    assert "枚举时点" in body and persist_component_answer(loop,{"role":"assistant"},body) is None


def test_file_delivery_list_files_discloses_inaccessible_entries_as_partial(engine,monkeypatch):
    from data_agent.tools import file_ops
    loop,cfg=engine;root=cfg.project_resolved;root.mkdir(parents=True,exist_ok=True);(root/"blocked.txt").write_text("alpha",encoding="utf-8")
    original=file_ops._file_entry
    def blocked(ref):
        if ref=="blocked.txt":raise PermissionError("injected unreadable")
        return original(ref)
    monkeypatch.setattr(file_ops,"_file_entry",blocked)
    request(loop,"列出文件目录",_file_spec("list_files",pattern="*.txt"));rid,result=_file_receipt(loop,"list_files",{"pattern":"*.txt"},source_files=("blocked.txt",))
    assert result["entries"]==[] and result["skipped_entries"]==1 and result["status"]=="partial"
    snap=component_snapshot(loop);body,error=component_candidate(loop,snapshot=snap,sections=_component_json.loads(draft(snap)).get('sections', []));assert error is None
    assert loop._accepted_answer["requirement_outcomes"][0]["status"]=="partial" and "未覆盖范围不称为空" in body




from data_agent.agent.publication.renderer import expand_presentation_slots
from tests.support.component_drafts import model_product_slots
from tests.support.execution_authorization import business_scope as scope
from tests.test_trusted_publication_semantics import engine as core_engine

@pytest.mark.parametrize('mode,expected',[
    ('clock_union',30),('calendar_day',50),('relative_month',50),
    ('clock_empty',0),('bad_empty',None),('relative_empty',None)])
def test_python_child_and_original_receipt_preserve_exact_clock_projection(core_engine,monkeypatch,mode,expected):
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import ToolCall
    from data_agent.agent.context import AgentContext,use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.facts import load_execution_binding,load_receipt_result
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.tools import sandbox
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop,cfg=core_engine
    original=pd.DataFrame({'when':pd.to_datetime(['2026-09-01T08:00:00','2026-09-01T12:00:00','2026-09-01T18:00:00']),
                           'amount':[10,20,20],'secret':[777,888,999]})
    if mode.endswith('_empty'):original=original.iloc[:0].copy()
    persist_original_data(loop,'python_clock_source',original)
    native_operation_request(loop,'Run the authorized Python sum only on amount within the exact original date/time union.', ['run_python'])
    permission=scope(datasets=('python_clock_source',),operations=('python',))
    window={'period_a':'2026-09-01T08:00:00~2026-09-01T09:00:00',
            'period_b':'2026-09-01T17:00:00~2026-09-01T18:00:00','filters':{'date_column':'when'}}
    expected_ranges=[['2026-09-01T08:00:00','2026-09-01T09:00:00'],
                     ['2026-09-01T17:00:00','2026-09-01T18:00:00']]
    if mode=='calendar_day':
        window={'start_date':'2026-09-01','end_date':'2026-09-01','filters':{'date_column':'when'}}
        expected_ranges=[['2026-09-01T00:00:00','2026-09-01T23:59:59.999999999']]
    if mode.startswith('relative_'):
        window={'period_a':'this_month','filters':{'date_column':'when'}}
        expected_ranges=[['2026-09-01T00:00:00','2026-09-01T23:59:59.999999999']]
    if mode=='bad_empty':window={'start_date':'NaT','end_date':'NaT','filters':{'date_column':'when'}}
    permission['sources'][0].update(fields=['amount'],row_scope=window)
    args={'code':"result={'sum':float(get_dataset('python_clock_source')['amount'].sum())}",
          'inputs':['python_clock_source'],'outputs':[{'key':'sum','kind':'measurement'}],
          'purpose':'original scoped amount sum'}
    author=authorize_existing_request(loop,permitted=('run_python',),business_scope=permission,
        proposed=[ToolCall('scoped_python','run_python',args)])
    execute=sandbox._execute_isolated;sent=[]
    def observe(code,timeout,datasets,stop_requested=None):
        supplied=datasets['python_clock_source']
        assert list(supplied.columns)==['amount'] and not supplied.attrs
        assert supplied.index.tolist()==list(range(len(supplied)))
        assert supplied['amount'].tolist()==([] if mode=='clock_empty' else [10,20] if mode=='clock_union' else [10,20,20])
        sent.append(supplied.copy())
        return execute(code,timeout,datasets,stop_requested)
    monkeypatch.setattr(sandbox,'_execute_isolated',observe)
    rid,result=native_tool_receipt(loop,'registry','run_python',args)
    assert bool(rid) is (expected is not None) and bool(sent) is (expected is not None)
    if rid:
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        assert result['result_data']=={'sum':expected}
        view=result['input_views']['python_clock_source']
        assert view=={'fields':['amount'],'row_scopes':[{'date_column':'when','ranges':expected_ranges}],
                      'rows':0 if mode=='clock_empty' else 2 if mode=='clock_union' else 3}
        frozen=load_execution_binding(loop.context,receipt)['operation_binding']['input_projections']['python_clock_source']
        assert frozen=={key:value for key,value in view.items() if key!='rows'}
        loop._auto_save()
        def cold_read():
            state=load_analysis_state(loop.session_id)
            cold=AgentContext(session_id=loop.session_id,project_name=state.project_name,analysis_state=state)
            assert cold.workspace._restore_persisted_snapshot('python_clock_source')
            with use_agent_context(cold):
                saved=load_receipt_result(session_id=loop.session_id,receipt_id=rid,operation=True)[2]
                effect=resolve_operation_effect(session_id=loop.session_id,receipt_id=rid)
                return saved,effect
        saved,effect=Context().run(cold_read)
        assert saved['input_views']==result['input_views'] and saved['result_data']=={'sum':expected}
        assert effect['details']['input_views']==result['input_views']
        assert len(sent)==1  # Reading the original cannot re-execute the child.
    else:
        assert result['error_type']=='execution_not_authorized'
        assert not [row for row in loop.context.analysis_state.tool_receipts if row['tool_name']=='run_python']
    assert len(author.requests)==1
    pd.testing.assert_frame_equal(read_original_frame(loop,'python_clock_source'),original)


@pytest.mark.parametrize('method', ['read_file', 'load_data', 'reload_data'])
@pytest.mark.parametrize('route', ['registry', 'direct'])
@pytest.mark.parametrize('alias', ['session', 'relative', 'absolute'])
def test_private_aa_original_does_not_become_generic_file_or_input_authority_with_full_file_source_grants(core_engine, tmp_path, method, route, alias):
    import hashlib
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.session.history import load_session
    from tests.test_completed_business_continuation import completed_original
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    from tests.support.publication_inputs import read_original_frame
    loop, cfg = core_engine
    _, _, reference, answer, raw = completed_original(loop, cfg)
    original = cfg.sessions_resolved / loop.session_id / reference['path']
    assert original.read_bytes() == raw
    persist_original_data(loop, 'reload_target', pd.DataFrame({'amount': [7, 13]}))
    independent = cfg.project_resolved / 'independent_allowed.csv'
    independent.parent.mkdir(parents=True, exist_ok=True)
    independent.write_bytes(b'amount\n10\n20\n')
    private = 'sessions/' + loop.session_id + '/' + reference['path']
    target = private if alias == 'session' else reference['path'] if alias == 'relative' else str(original)
    methods = list(dict.fromkeys(['read_file', 'list_files', method]))
    native_operation_request(loop, 'Read the independent allowed CSV first; preserve the exact accepted reply through its controlled source, without treating its private host snapshot as a generic file or dataset.', methods)
    permission = scope(datasets=(), operations=('file_read', 'reference', 'data_input'))
    permission['files'] = [{'path': str(independent), 'sha256': 'sha256:' + hashlib.sha256(independent.read_bytes()).hexdigest()}, {'path': private, 'sha256': reference['sha256']}]
    permission['sources'] = [{'source_ref': row['path'], 'operations': ['file_read', 'data_input'], 'fields': None, 'row_scope': None, 'allow_derived': False} for row in permission['files']]
    permission['sources'].append({'source_ref': 'reload_target', 'operations': ['data_input'], 'fields': None, 'row_scope': None, 'allow_derived': False})
    first = {'path': str(independent), 'max_chars': 2000}
    author = authorize_existing_request(loop, permitted=methods, business_scope=permission, proposed=[ToolCall('independent_file', 'read_file', first)])
    good, page = native_tool_receipt(loop, 'registry', 'read_file', first)
    assert good and page['content'] == 'amount\n10\n20\n'
    listed, catalog = native_tool_receipt(loop, 'registry', 'list_files', {'pattern': '**/*'})
    assert listed and any((row['canonical_path'] == str(independent.resolve()) for row in catalog['entries']))
    assert not any((row['canonical_path'] == str(original.resolve()) for row in catalog['entries']))
    before = loop.context.workspace._publication_source_identities()
    entered = []
    args = {'path': target, 'max_chars': 2000} if method == 'read_file' else {'source': target, 'name': 'reload_target' if method == 'reload_data' else 'private_host_copy', 'fmt': 'json'}
    rid, result = native_tool_receipt(loop, route, method, args, before_execute=lambda: entered.append('native body'))
    assert not rid and (not entered) and (result['error_type'] == 'execution_not_authorized')
    assert loop.context.workspace._publication_source_identities() == before
    assert not loop.context.workspace._publication_data_identity('private_host_copy')
    assert read_original_frame(loop, 'reload_target')['amount'].tolist() == [7, 13]
    assert original.read_bytes() == raw and read_answer(loop.session_id, reference) == answer
    saved = load_session(loop.session_id)
    reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
    assert len(author.requests) == 1


@pytest.mark.parametrize('method',['read_file','list_files'])
@pytest.mark.parametrize('route',['registry','direct'])
@pytest.mark.parametrize('restricted',[True,False])
def test_private_compound_file_products_keep_internal_reads_without_publishing_unknown_scope(core_engine,method,route,restricted):
    import hashlib
    import json
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.products import collect_products,tool_display_projection,public_product_view
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    from data_agent.agent.execution_authorization import receipt_output_scope
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    loop,cfg=core_engine
    persist_original_data(loop,'orders',pd.DataFrame({'amount':[40,50,60],'person':['Alice','Bob','Carol']}))
    independent=cfg.project_resolved/'independent.csv'
    independent.parent.mkdir(parents=True,exist_ok=True);independent.write_bytes(b'amount\n10\n20\n')
    methods=['preview_data','describe_dataset','read_file','list_files']
    native_operation_request(loop,'Compute the total and read the precise original result internally; publish only the permitted product scope, preserving the independent CSV.',methods)
    permission=scope(operations=('inspection','description','file_read','reference'))
    permission['files']=[{'path':str(independent),'sha256':'sha256:'+hashlib.sha256(independent.read_bytes()).hexdigest()}]
    permission['sources'].append({'source_ref':str(independent),'operations':['file_read'],'fields':None,'row_scope':None,'allow_derived':False})
    if restricted:permission['output_limits']=[{'source_ref':'orders','fields':['amount'],'row_scope':None,'granularities':['aggregate']}]
    author=authorize_existing_request(loop,permitted=methods,business_scope=permission,
        proposed=[ToolCall('original_preview','preview_data',{'name':'orders','n':3})])
    first,preview=native_tool_receipt(loop,'registry','preview_data',{'name':'orders','n':3})
    assert first and [row['amount'] for row in preview['data']]==[40,50,60]
    computed,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'orders'})
    assert computed and next(field['stats']['sum'] for field in result['field_statistics'] if field['name']=='amount')==150
    producer=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==first)
    private_path=cfg.sessions_resolved/loop.session_id/producer['detail_ref']['path'];raw=private_path.read_bytes()
    assert all(marker in raw.decode('utf-8') for marker in ('Alice','Bob','Carol'))
    arguments={'path':'sessions/'+loop.session_id+'/'+producer['detail_ref']['path'],'max_chars':2000} if method=='read_file' else {'pattern':'**/*'}
    rid,page=native_tool_receipt(loop,route,method,arguments)
    assert rid  # The original C14/source/result-handle guard still permits this internal read.
    if method=='read_file':assert 'Alice' in page['content']
    else:assert any(row['canonical_path']==str(private_path.resolve()) for row in page['entries'])
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    claims,artifacts,_,_,effects,rows,_=collect_products(loop.context.analysis_state,loop.session_id,receipt_ids={rid},_with_rows=True)
    assert claims
    original_scope,grants,authorization=receipt_output_scope(loop.context,receipt)
    excluded=disclosure_exclusions(original_scope,grants,authorization,rows,claims,artifacts,effects)
    assert all((claim['id'] in excluded)==restricted for claim in claims)
    assert public_product_view(loop.context,receipt,claims,[])[0]==[]
    public=tool_display_projection(loop.context,receipt,page)
    if restricted:
        assert public['summary']=='工具原件已保存；受限内容未公开。'
        assert all(marker not in json.dumps(public) for marker in ('Alice','Bob','Carol'))
    else:
        assert all(marker not in json.dumps(public) for marker in ('Alice','Bob','Carol'))
        assert '公开内容以本轮正式答复为准' in public['summary']
    # An independent, exactly selected file is not a private compound product.
    legal,source=native_tool_receipt(loop,route,'read_file',{'path':str(independent),'max_chars':2000})
    assert legal and source['content']=='amount\n10\n20\n'
    source_receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==legal)
    projected=tool_display_projection(loop.context,source_receipt,source)
    assert ('10' in json.dumps(projected) and '20' in json.dumps(projected))
    assert private_path.read_bytes()==raw and len(author.requests)==1


def test_old_catalogue_original_keeps_bytes_but_cannot_requalify_a_private_aa_entry(core_engine,monkeypatch):
    from data_agent.tools import file_ops
    from data_agent.agent.publication.products import read_products
    from tests.test_completed_business_continuation import completed_original
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.publication_runtime import native_operation_request
    loop,cfg=core_engine
    _,_,reference,answer,raw=completed_original(loop,cfg)
    original=cfg.sessions_resolved/loop.session_id/reference['path']
    native_operation_request(loop,'List currently readable source metadata without turning private AA originals into generic file authority.',['list_files'])
    from data_agent.llm.client import ToolCall
    author=authorize_existing_request(loop,permitted=['list_files'],business_scope=scope(datasets=(),operations=('reference',)),
        proposed=[ToolCall('original_catalogue','list_files',{'pattern':'**/*'})])
    # Controlled historical producer: capture and execute the exact old
    # catalogue rule before its immutable result is sealed. Never edit an
    # archived receipt or waive its hash to make the current refusal reachable.
    with monkeypatch.context() as old:
        old.setattr(file_ops,'_catalog_entry',file_ops._file_entry)
        rid,catalog=native_tool_receipt(loop,'registry','list_files',{'pattern':'**/*'})
        assert rid and any(row['canonical_path']==str(original.resolve()) for row in catalog['entries'])
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        assert read_products(loop.context.analysis_state,receipt)[0]
    detail=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path'];old_bytes=detail.read_bytes()
    with pytest.raises(ValueError,match='current readable role'):
        read_products(loop.context.analysis_state,receipt)
    current,now=native_tool_receipt(loop,'registry','list_files',{'pattern':'**/*'})
    assert current and not any(row['canonical_path']==str(original.resolve()) for row in now['entries'])
    assert detail.read_bytes()==old_bytes and original.read_bytes()==raw and len(author.requests)==1


@pytest.mark.parametrize('case', ['accept', 'aggregate_only', 'gap_in_clock', 'wrong_field', 'reject', 'unavailable', 'forged_slot', 'two_sources', 'two_sources_limited', 'metadata', 'metadata_gap', 'correction'])
def test_exact_python_output_uses_original_input_upper_bound_and_once_readonly_review(core_engine, case):
    import json
    from data_agent.llm.client import ToolCall
    from data_agent.agent.publication.renderer import presentation_slots
    from data_agent.agent.publication.contracts import encode, digest
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    loop, cfg = core_engine
    from tests.support.native_publication_cases import _exact_python_output_input
    original, inputs, prose, expected, args, expected_input, permission = _exact_python_output_input(case)
    for name, data in inputs.items():
        persist_original_data(loop, name, data)
    root = native_operation_request(loop, original, ['run_python'])
    declaration = _operation_spec('run_python', args, args['inputs'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    author = authorize_existing_request(loop, permitted=['run_python'], business_scope=permission, proposed=[ToolCall('exact_python', 'run_python', args)])
    rid, result = native_tool_receipt(loop, 'registry', 'run_python', args)
    assert rid and result['result_data'] == {'report': expected}
    assert result['input_views']['python_clock']['rows'] == 2
    assert result['input_views']['python_clock']['fields'] == ['amount']
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.operation_effects import _operation_effect
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions, product_detail_paths
    effect = _operation_effect(*load_receipt_result(session_id=loop.session_id, receipt_id=rid, operation=True))
    assert effect['details']['outputs'] == {'report': expected}
    output_scope = publication_output_scope(loop)
    rows = catalogue([], effects=[effect], state=loop.context.analysis_state)
    blocked = case in {'aggregate_only', 'gap_in_clock', 'wrong_field', 'two_sources_limited'}
    assert (effect['id'] in disclosure_exclusions(*output_scope, rows, [], [], [effect])) is blocked
    paths = product_detail_paths(output_scope, [], [effect])
    metadata = {path[-1] for path in paths[effect['id']] if 'input_views' in path}
    assert metadata == ({'fields', 'rows', 'row_scopes'} if case == 'metadata' else {'fields', 'rows'} if case == 'metadata_gap' else set())
    host = {'claims': [], 'artifacts': [], 'effects': [effect], 'requirements': []}
    positions = presentation_slots(host, {} if blocked else {'output': {'kind': 'effect', 'ref': effect['id']}}, identity=effect['result_sha256'], product_detail_paths=paths)
    data = [row for row in positions if row.get('readonly')]
    assert len(data) == (0 if blocked else 4 if case == 'metadata' else 3 if case == 'metadata_gap' else 1)
    for position in data:
        binding = position['source_binding']
        assert json.loads(position['original_text']) == ({'report': expected} if position['path'] == ['details', 'outputs'] else {'python_clock': {position['path'][-1]: expected_input[position['path'][-1]]}})
        assert binding['receipt_id'] == rid and binding['result_sha256'] == effect['result_sha256']
        assert binding['product_sha256'] == digest(encode(effect)) and binding['content_sha256'] == digest(position['original_text'])
    assert len(author.requests) == 1 and len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'run_python']) == 1
    assert not loop.context.analysis_state.accepted_answers


@pytest.mark.parametrize('route,case', [('registry', c) for c in ('accept', 'aggregate_only', 'metadata', 'metadata_gap', 'two_sources', 'reject', 'unavailable', 'forged_slot', 'correction')] + [('direct', 'accept'), ('automatic', 'accept')])
def test_exact_python_output_uses_original_input_upper_bound_and_once_readonly_review_publication(core_engine, route, case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.renderer import presentation_slots
    from data_agent.agent.publication.contracts import encode, digest
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view, accepted_product_detail_paths
    from data_agent.session.history import load_session
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.plan_inputs import declare_goal_deliveries
    from tests.support.native_publication_cases import _operation_spec
    loop, cfg = core_engine
    from tests.support.native_publication_cases import _exact_python_output_input
    original, inputs, prose, expected, args, expected_input, permission = _exact_python_output_input(case)
    for name, data in inputs.items():
        persist_original_data(loop, name, data)
    root = native_operation_request(loop, original, ['run_python'])
    declaration = _operation_spec('run_python', args, args['inputs'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    author = authorize_existing_request(loop, permitted=['run_python'], business_scope=permission, proposed=[ToolCall('exact_python', 'run_python', args)])
    rid, result = native_tool_receipt(loop, route, 'run_python', args)
    assert rid and result['result_data'] == {'report': expected}
    assert result['input_views']['python_clock']['rows'] == 2
    assert result['input_views']['python_clock']['fields'] == ['amount']
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    host = read.snapshot.as_dict()
    effect, = [row for row in host['effects'] if row['receipt_id'] == rid]
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    blocked = case in {'aggregate_only', 'gap_in_clock', 'wrong_field', 'two_sources_limited'}
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'effect' and row['ref'] == effect['id']]
    assert bool(selected) is (not blocked)
    assert not any((row.get('readonly') or row.get('role') == 'execution_data' for row in expand_presentation_slots(view)))

    class Review(_NativeProductModel):

        def review_live(self, request):
            assert request['current_disclosure']['output_limits'] == permission['output_limits']
            data = [row for row in request['parts'].values() if row.get('presentation_position', {}).get('readonly')]
            assert len(data) == (0 if blocked else 4 if case == 'metadata' else 3 if case == 'metadata_gap' else 1)
            for segment in data:
                position = segment['presentation_position']
                binding = position['source_binding']
                assert json.loads(segment['text']) == ({'report': expected} if position['path'] == ['details', 'outputs'] else {'python_clock': {position['path'][-1]: expected_input[position['path'][-1]]}})
                assert binding['receipt_id'] == rid and binding['result_sha256'] == effect['result_sha256']
                assert binding['product_sha256'] == digest(encode(effect)) and binding['content_sha256'] == digest(segment['text'])
            response = super().review_live(request)
            document = json.loads(response.text)
            if case == 'reject':
                for slot, part in request['parts'].items():
                    if part.get('presentation_position', {}).get('readonly') or part['kind'] == 'request':
                        document['decisions'][slot] = {'disposition': 'gap', 'reason': 'The original required output contains unapproved private prose; retain the execution only.'}
            if case == 'correction':
                for slot, part in request['parts'].items():
                    if part.get('presentation_position', {}).get('readonly'):
                        document['decisions'][slot] = {'disposition': 'accept', 'reason': 'Malformed replacement control', 'fixed_text': '999'}
            return Response(text=encode(document))
    reviewer = Review('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=not blocked, authorization_permissions='all')
    reviewer.review_execution_data = {encode({'report': expected})}
    if case in {'metadata', 'metadata_gap'}:
        reviewer.review_execution_data.update((encode({'python_clock': {key: value}}) for key, value in expected_input.items()))
    loop.auxiliary_llm_client = reviewer
    if case == 'unavailable':

        def unavailable(*args, **kwargs):
            raise RuntimeError('fixed unavailable reviewer')
        reviewer.chat_once = unavailable
    raw = {'products': selected, 'content': []}
    if case == 'forged_slot':
        positions = presentation_slots(host, {'selected': {'kind': 'effect', 'ref': effect['id']}}, identity=read.snapshot.digest, product_detail_paths=read.product_detail_paths)
        position, = [row for row in positions if row.get('readonly')]
        raw['presentation'] = [{'slot': position['slot'], 'text': '{"report":{"sum":999}}'}]
    response = Response(tool_calls=[ToolCall('exact_output_only', 'submit_answer', raw)])
    response.request_frame = frame
    prepared = prepare_terminal_draft(loop, response)
    if case == 'forged_slot':
        assert any((row['code'] == 'presentation_slot' for row in prepared.as_dict()['issues']))
    body, error = runtime.publish(loop, prepared)
    assert error is None
    accepted = not blocked and case not in {'reject', 'unavailable', 'correction'}
    assert ('Python程序输出：' in body) is accepted
    assert (prose in body) is accepted
    if blocked:
        assert '程序已实际执行' in body and '输出尚缺符合本轮披露范围的证明' in body
    assert 'private-777' not in body and 'private-888' not in body and ('private-999' not in body)
    assert not any((row['kind'] == 'claim' and row['disposition'] == 'accepted' for row in loop._accepted_answer['render_trace']))
    assert len(author.requests) == 1 and len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'run_python']) == 1
    if case == 'unavailable':
        assert not reviewer.audit_requests
    else:
        assert len(reviewer.audit_requests) == 1
    answer = loop._accepted_answer
    assert next((row for row in answer['source_snapshot']['effects'] if row['id'] == effect['id']))['details']['outputs'] == {'report': expected}
    paths = accepted_product_detail_paths(answer, 'effect', effect['id'])
    assert (['details', 'outputs'] in paths) is accepted
    metadata = {path[-1] for path in paths if 'input_views' in path}
    assert metadata == ({'fields', 'rows', 'row_scopes'} if case == 'metadata' else {'fields', 'rows'} if case == 'metadata_gap' else set())
    public, _ = build_view(answer, 'turn')
    assert (prose in encode(public)) is accepted
    if route == 'registry':
        assert runtime.commit(loop, {'role': 'assistant'}, body) is None
        reference = loop.context.analysis_state.accepted_answers[-1]
        original_raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
        assert read_answer(loop.session_id, reference) == answer
        assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
        saved = load_session(loop.session_id)
        reply = next((row for row in saved['messages'] if row.get('answer_ref') == reference))
        assert (prose in answer['body']) is accepted
        assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == original_raw
    if case == 'accept':
        from data_agent.agent.publication.service import PublicationService
        from tests.support.component_drafts import compose_component, component_draft
        from data_agent.agent.publication.contracts import PreparedDraft, ContractError
        owners = {('effect', effect['id']): [root['id']]}
        disclosure = read.review_context['current_disclosure']
        kept = runtime._retained_product_presentations(answer, read.snapshot, owners, disclosure, read.product_detail_paths)
        assert len(kept) == 1 and kept[0]['text'] == encode({'report': expected})
        changed = deepcopy(disclosure)
        changed['output_limits'][0]['fields'] = []
        assert runtime._retained_product_presentations(answer, read.snapshot, owners, changed, read.product_detail_paths) == []
        for fault in ('content_sha256', 'product_sha256', 'receipt_id'):
            broken = deepcopy(answer)
            part = next((row for row in broken['render_trace'] if row.get('presentation_position', {}).get('readonly')))
            part['presentation_position']['source_binding'][fault] = 'wrong-original'
            assert runtime._retained_product_presentations(broken, read.snapshot, owners, disclosure, read.product_detail_paths) == []
        service = PublicationService(read.snapshot, prior_context=read.review_context, retained_presentation=kept, product_detail_paths=read.product_detail_paths, quantity_refs=read.quantity_refs)
        retained = compose_component(service, selected=owners).as_dict()
        assert 'Python程序输出：' in retained['body'] and prose in retained['body']
        assert len(reviewer.audit_requests) == 1
        assert ['details', 'outputs'] in accepted_product_detail_paths(retained, 'effect', effect['id'])
        clean = component_draft(read.snapshot, selected=owners)
        payload = clean.as_dict()
        payload['presentation'] = [dict(kept[0], text='999')]
        forged = PreparedDraft(encode(payload), read.snapshot.digest, snapshot=read.snapshot, product_admissions=clean.product_admissions, product_owners=clean.product_owners)
        with pytest.raises(ContractError) as refusal:
            PublicationService(read.snapshot, product_detail_paths=read.product_detail_paths).publish(forged)
        assert refusal.value.code == 'readonly_execution_data'
        from data_agent.agent.publication.contracts import SCHEMA
        issue = {'code': 'publication_product_invalidated', 'reason': 'Independent fallback-entry readonly execution fixture.'}
        document = {'schema': SCHEMA, 'sections': [], 'issues': []}
        same = runtime._publish_fallback(loop, read.snapshot, issue, document, retain_from=answer, require_product=True)
        assert prose in same['body'] and 'Python程序输出：' in same['body']
        assert len(reviewer.audit_requests) == 1


@pytest.mark.parametrize('route', ['direct', 'automatic'])
@pytest.mark.parametrize('case', ['original_instants', 'midnight_only', 'one_contributor'])
def test_python_from_daily_child_uses_original_source_instants_not_bucket_midnight(core_engine, route, case):
    import pandas as pd
    from data_agent.llm.client import ToolCall
    from tests.support.publication_runtime import native_operation_request
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00']), 'amount': [10, 20]}))
    original = 'Resample the authorized source daily, then execute Python once on that child and deliver only its permitted raw output. A midnight bucket must not replace original contributing timestamps.'
    root = native_operation_request(loop, original, ['transform_data', 'run_python'])
    transform = {'name': 'orders', 'operation': 'resample', 'date_col': 'when', 'freq': 'D', 'resample_agg': {'amount': 'sum'}, 'save_as': 'daily'}
    args = {'code': "result={'total':float(get_dataset('daily')['amount'].sum())}", 'purpose': 'exact child execution output', 'inputs': ['daily'], 'outputs': [{'key': 'total', 'kind': 'measurement'}]}
    declaration = _operation_spec('run_python', args, ['daily'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('transformation', 'python'))
    permission['sources'][0]['allow_derived'] = True
    window = {'start_date': '2026-09-01T09:00:00', 'end_date': '2026-09-01T10:00:00', 'filters': {'date_column': 'when'}}
    if case == 'midnight_only':
        window.update(start_date='2026-09-01T00:00:00', end_date='2026-09-01T00:00:01')
    if case == 'one_contributor':
        window['end_date'] = '2026-09-01T09:00:00'
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['when', 'amount'], 'row_scope': window, 'granularities': ['records']}]
    author = authorize_existing_request(loop, permitted=['transform_data', 'run_python'], business_scope=permission, proposed=[ToolCall('actual_daily', 'transform_data', transform)])
    _, daily = native_tool_receipt(loop, route, 'transform_data', transform)
    assert daily['dataset'] == 'daily' and daily['measurement_records'] == [{'when': '2026-09-01T00:00:00.000', 'amount': 30}]
    rid, result = native_tool_receipt(loop, route, 'run_python', args)
    assert rid and result['result_data'] == {'total': 30.0} and (result['input_views']['daily']['rows'] == 1)
    from data_agent.agent.execution_authorization import publication_output_scope
    from data_agent.agent.operation_effects import _operation_effect
    from data_agent.agent.publication.facts import load_receipt_result
    from data_agent.agent.publication.deliveries import catalogue
    from data_agent.agent.publication.presentation_scope import disclosure_exclusions
    effect = _operation_effect(*load_receipt_result(session_id=loop.session_id, receipt_id=rid, operation=True))
    assert effect['details']['outputs'] == {'total': 30.0}
    rows = catalogue([], effects=[effect], state=loop.context.analysis_state)
    assert (effect['id'] not in disclosure_exclusions(*publication_output_scope(loop), rows, [], [], [effect])) == (case == 'original_instants')
    assert len(author.requests) == 1 and (not loop.context.analysis_state.accepted_answers)


@pytest.mark.parametrize('case', ['original_instants', 'midnight_only', 'one_contributor'])
def test_python_from_daily_child_uses_original_source_instants_not_bucket_midnight_publication(core_engine, case):
    import json
    import pandas as pd
    from contextvars import Context
    from data_agent.llm.client import Response, ToolCall
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.turns import RequestFrame, prepare_terminal_draft
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.answer_source import build_view
    from tests.support.publication_runtime import native_operation_request, _NativeProductModel
    from tests.support.execution_authorization import authorize_existing_request
    from tests.support.native_publication_cases import _operation_spec
    from tests.support.plan_inputs import declare_goal_deliveries
    loop, cfg = core_engine
    persist_original_data(loop, 'orders', pd.DataFrame({'when': pd.to_datetime(['2026-09-01T09:00:00', '2026-09-01T10:00:00']), 'amount': [10, 20]}))
    original = 'Resample the authorized source daily, then execute Python once on that child and deliver only its permitted raw output. A midnight bucket must not replace original contributing timestamps.'
    root = native_operation_request(loop, original, ['transform_data', 'run_python'])
    transform = {'name': 'orders', 'operation': 'resample', 'date_col': 'when', 'freq': 'D', 'resample_agg': {'amount': 'sum'}, 'save_as': 'daily'}
    args = {'code': "result={'total':float(get_dataset('daily')['amount'].sum())}", 'purpose': 'exact child execution output', 'inputs': ['daily'], 'outputs': [{'key': 'total', 'kind': 'measurement'}]}
    declaration = _operation_spec('run_python', args, ['daily'])
    declare_goal_deliveries(loop, [(root['id'], declaration['kind'], declaration['scope'])])
    permission = scope(operations=('transformation', 'python'))
    permission['sources'][0]['allow_derived'] = True
    window = {'start_date': '2026-09-01T09:00:00', 'end_date': '2026-09-01T10:00:00', 'filters': {'date_column': 'when'}}
    if case == 'midnight_only':
        window.update(start_date='2026-09-01T00:00:00', end_date='2026-09-01T00:00:01')
    if case == 'one_contributor':
        window['end_date'] = '2026-09-01T09:00:00'
    permission['output_limits'] = [{'source_ref': 'orders', 'fields': ['when', 'amount'], 'row_scope': window, 'granularities': ['records']}]
    author = authorize_existing_request(loop, permitted=['transform_data', 'run_python'], business_scope=permission, proposed=[ToolCall('actual_daily', 'transform_data', transform)])
    _, daily = native_tool_receipt(loop, 'registry', 'transform_data', transform)
    assert daily['dataset'] == 'daily' and daily['measurement_records'] == [{'when': '2026-09-01T00:00:00.000', 'amount': 30}]
    rid, result = native_tool_receipt(loop, 'registry', 'run_python', args)
    assert rid and result['result_data'] == {'total': 30.0} and (result['input_views']['daily']['rows'] == 1)
    runtime.publication_prompt(loop)
    read = loop._publication_runtime
    effect, = [row for row in read.snapshot.as_dict()['effects'] if row['receipt_id'] == rid]
    frame = RequestFrame.capture(loop, tools=loop._tools_for_current_round())
    loop._active_request_frame = frame
    view = json.loads(frame.view_json)
    selected = [slot for slot, row in model_product_slots(view).items() if row['kind'] == 'effect' and row['ref'] == effect['id']]
    allowed = case == 'original_instants'
    assert bool(selected) is allowed
    reviewer = _NativeProductModel('', None, None, None, [], review_original=original, review_proposals=[declaration], expected_result_available=allowed, authorization_permissions='all')
    reviewer.review_execution_data = {encode({'total': 30.0})}
    loop.auxiliary_llm_client = reviewer
    response = Response(tool_calls=[ToolCall('exact_child_output', 'submit_answer', {'products': selected, 'content': []})])
    response.request_frame = frame
    body, error = runtime.publish(loop, prepare_terminal_draft(loop, response))
    assert error is None and ('Python程序输出：' in body) is allowed
    if not allowed:
        assert '输出尚缺符合本轮披露范围的证明' in body
    assert len(author.requests) == 1 and len([row for row in loop.context.analysis_state.tool_receipts if row['tool_name'] == 'run_python']) == 1
    answer = loop._accepted_answer
    assert next((row for row in answer['source_snapshot']['effects'] if row['id'] == effect['id']))['details']['outputs'] == {'total': 30.0}
    public, _ = build_view(answer, 'turn')
    assert ('Python程序输出：' in encode(public)) is allowed
    assert runtime.commit(loop, {'role': 'assistant'}, body) is None
    reference = loop.context.analysis_state.accepted_answers[-1]
    raw = (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes()
    assert read_answer(loop.session_id, reference) == answer
    assert Context().run(lambda: build_view(read_answer(loop.session_id, reference), 'turn'))[0] == public
    assert (cfg.sessions_resolved / loop.session_id / reference['path']).read_bytes() == raw
