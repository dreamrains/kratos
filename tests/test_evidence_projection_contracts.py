"""Offline contracts for projecting structured analysis evidence."""
from __future__ import annotations

import json

import pandas as pd

import pytest
from copy import deepcopy
from tests.test_trusted_publication_semantics import engine
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_operation_request,native_tool_receipt


def _bound_source(loop, frame):
    persist_original_data(loop,'analysis',frame)
    native_operation_request(loop,'核对analysis的实际来源、统计及观测窗口。',['describe_dataset'])
    rid,result=native_tool_receipt(loop,'registry','describe_dataset',{'name':'analysis'})
    assert rid,result
    return next(r for r in loop.context.analysis_state.tool_receipts if r['id']==rid)



def _shape_result(receipt_id,tool,result,arguments):
    # Original synthetic shapes are projection oracles, not fabricated successful
    # receipts. They never enter native products, the state or an AcceptedAnswer.
    return (tool,result,{'receipt_id':receipt_id},arguments)


def test_time_series_shape_projects_complete_evidence(engine):
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    from data_agent.tools.evidence_statistics import _project_computed_statistics

    loop,_=engine
    source=_bound_source(loop,pd.DataFrame({
        "date": pd.date_range("2021-03-01", periods=248, freq="D"),
        "video": range(248),
        "iap": range(1000, 1248),
        "banner": range(2000, 2248),
    }))
    projections = []
    for index, value_col in enumerate(("video", "iap", "banner"), start=1):
        receipt_id = f"r{index}"
        projection = _shape_result(
            receipt_id,
            "analyze_time_series",
            {
                "data_points": 248,
                "date_range": {"start": "2021-03-01T00:00:00", "end": "2021-11-03T00:00:00"},
                "statistics": {"mean": 271.187 + index, "std": 41.72},
                "trend": {"direction": "down", "slope": -0.14, "r_squared": 0.059,
                          "p_value": 0.000112, "significant": True},
                "change_points": [],
                "seasonality": {"likely_seasonal": True},
            },
            {"name": "analysis", "date_col": "date", "value_col": value_col},
        )
        projections.append(projection)
    payload = {}
    _project_computed_statistics(payload, projections)
    _mark_statistical_detail_status(payload)

    assert payload["statistical_detail_status"] == "complete"
    assert payload["time_scope"] == {
        "start": "2021-03-01T00:00:00",
        "end": "2021-11-03T00:00:00",
    }
    assert payload["sample_size"] == 248
    assert payload["statistical_inference"] is True
    assert payload["significance"]["trend"]["p_value"] == 0.000112
    assert len(payload["metrics"]) == 3


def test_run_python_shape_cannot_borrow_a_whole_dataset_date_window(engine):
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    from data_agent.tools.evidence_statistics import _project_computed_statistics

    loop,_=engine
    source=_bound_source(loop,pd.DataFrame({
        "日期": pd.to_datetime(["2020-01-16", "2020-01-17", "2020-01-19"]),
        "公司": ["内部游戏", "外部游戏", "外部游戏"],
        "卖量收入": [100.0, None, 50.0],
    }))
    run_projection = _shape_result(
        "run",
        "run_python",
        {"result_data_status":"available","result_data":{'rows': 3, 'missing_rows': 1, 'observable_revenue': 150.0}},
        {"code": 'df = get_dataset("analysis")\nresult = {"rows": len(df)}'},
    )
    transform_projection = _shape_result(
        "transform",
        "transform_data",
        {"rows": 2},
        {"source": "analysis", "operation": "group_aggregate"},
    )
    payload = {}
    _project_computed_statistics(payload, [run_projection, transform_projection])
    _mark_statistical_detail_status(payload)

    assert payload['statistical_detail_status']=='missing' and 'time_scope' in payload['statistical_detail_gaps']
    assert 'time_scope' not in payload and 'time_scope_source' not in payload
    assert payload['metrics']['run_python']=={'rows':3,'missing_rows':1,'observable_revenue':150.0}
    assert payload['metrics']['transform_data']=={'rows':2} and source['data_identities']['analysis']['version_id']


def test_supplemental_untyped_sandbox_output_does_not_erase_native_metrics(engine):
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    from data_agent.tools.evidence_statistics import _project_computed_statistics

    loop,_=engine
    source=_bound_source(loop,pd.DataFrame({
        "日期": pd.date_range("2020-07-01", periods=3),
        "D1": [0.17, 0.16, 0.15],
    }))
    native = _shape_result(
        "native",
        "curve_fitting",
        {
            "points": [{"x": 1, "y": 0.17}, {"x": 2, "y": 0.11}],
            "fits": [{"family": "power", "r_squared": 0.98}],
            "effective_n": 2,
        },
        {"name": "analysis", "series_columns": "D1"},
    )
    supplemental = _shape_result(
        "supplemental",
        "run_python",
        {
            "output": "rows=3; date range 2020-07-01 to 2020-07-03",
            "fallback_policy": {"role": "supplemental"},
        },
        {"code": 'df = get_dataset("analysis")\nprint(len(df))'},
    )
    payload = {}
    _project_computed_statistics(payload, [native, supplemental])
    _mark_statistical_detail_status(payload)

    assert payload["statistical_detail_status"] == "complete"
    assert payload["metrics"]["curve_fitting"]["fits"][0]["r_squared"] == 0.98
    assert payload["statistical_projection_gaps"][0]["blocking"] is False


def test_rejected_publication_message_is_internal_to_provider_history():
    from data_agent.session.public_messages import assistant_replies

    messages = [
        {"role": "user", "content": "分析"},
        {"role": "assistant", "content": "零值一定代表未观测。", "publication_rejected": True},
        {"role": "system", "content": "rewrite"},
        {"role": "assistant", "content": "零值含义未知。"},
    ]
    replies = assistant_replies(messages, "session")

    assert len(replies) == 1
    assert replies[0]["content"] == "零值含义未知。"
    assert "未观测" not in json.dumps(replies, ensure_ascii=False)


@pytest.mark.parametrize('fault',['missing_detail','missing_digest','old_call_id_path','changed_bytes','changed_method','changed_parameters'])
def test_statistics_reader_requires_the_current_exact_result_original(engine,fault):
    from data_agent.tools.evidence_statistics import bind_computed_statistics
    from data_agent.config import get_config
    loop,_=engine
    source=_bound_source(loop,pd.DataFrame({'date':pd.date_range('2020-01-16',periods=3),'revenue':[100.,None,50.]}))
    receipt=deepcopy(source)
    original=get_config().sessions_resolved/loop.session_id/source['detail_ref']['path']
    raw=original.read_bytes()
    if fault=='missing_detail':receipt.pop('detail_ref')
    elif fault=='missing_digest':receipt.pop('structured_result_sha256')
    elif fault=='old_call_id_path':receipt['detail_ref']['path']='tool_outputs/'+receipt['tool_call_id']+'_detail.json'
    elif fault=='changed_method':receipt['tool_name']='analyze_time_series'
    elif fault=='changed_parameters':receipt['method_parameters']['record_count']=True
    else:original.write_bytes(raw+b' ')
    with pytest.raises((ValueError,OSError)):
        bind_computed_statistics({'metrics':{'invented':999}},[receipt])
    assert loop.context.analysis_state.tool_receipts[-1]==source
    assert original.read_bytes()==(raw+b' ' if fault=='changed_bytes' else raw)


def test_statistics_reader_projects_actual_dispatch_without_a_research_registration(engine):
    from data_agent.tools.evidence_statistics import bind_computed_statistics
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    from tests.support.publication_inputs import verified_dispatch_original
    loop,_=engine
    source=_bound_source(loop,pd.DataFrame({'日期':pd.to_datetime(['2020-01-16','2020-01-17','2020-01-19']),
        '公司':['内部游戏','外部游戏','外部游戏'],'卖量收入':[100.,None,50.]}))
    binding,_=verified_dispatch_original(loop,source)
    payload={'statistical_details':{'sample_size':999,'significance':'p<0.01'}}
    bind_computed_statistics(payload,[source]);_mark_statistical_detail_status(payload)
    assert payload['sample_size']==3
    assert payload['reported_statistical_details']=={'sample_size':999,'significance':'p<0.01'}
    assert payload['method_detail'][0]['arguments']==binding['method_parameters']
    assert payload['statistical_detail_status']=='missing' and 'time_scope' in payload['statistical_detail_gaps']
    assert 'time_scope' not in payload
    observation=payload['observed_date_columns'][0]
    assert observation['receipt_id']==source['id']
    assert observation['observation']['columns']['日期']['min'].startswith('2020-01-16')
    assert observation['observation']['columns']['日期']['max'].startswith('2020-01-19')
    assert not loop.context.analysis_state.evidence_records


def test_two_actual_ab_tests_keep_each_result_and_its_effective_units(engine):
    from data_agent.agent.context import use_agent_context
    from data_agent.tools.evidence_statistics import bind_computed_statistics, _project_computed_statistics
    from tests.support.publication_inputs import verified_dispatch_original
    loop, cfg = engine
    frame = pd.DataFrame({'day': pd.date_range('2026-09-01', periods=12),
                          'group': ['A']*6 + ['B']*6,
                          'amount': [10., 12., 13., 11., 15., 14., 20., 22., 23., 21., 25., 24.],
                          'cost': [1., 2., None, 4., 5., 6., 7., None, 9., 10., None, 12.]})
    persist_original_data(loop, 'analysis', frame)
    native_operation_request(loop, '分别按group检验analysis的amount和cost，保留各自有效样本及检验条件。', ['ab_test'])
    originals, receipts = [], []
    for metric, sizes in [('amount', [6, 6]), ('cost', [5, 4])]:
        args = dict(name='analysis', group_col='group', metric_col=metric, method='ttest', unit_col='')
        rid, result = native_tool_receipt(loop, 'registry', 'ab_test', args)
        assert rid and sorted(group['n'] for group in result['groups'].values()) == sorted(sizes), result
        receipt = next(row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid)
        binding, _ = verified_dispatch_original(loop, receipt)
        assert binding['method_parameters']['metric_col'] == metric
        path = cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']
        receipts.append(receipt)
        originals.append((result, path, path.read_bytes()))
    payload = {}
    with use_agent_context(loop.context):
        bind_computed_statistics(payload, receipts)
    assert set(payload['metrics']) == {'ab_test', 'ab_test:' + receipts[1]['id']}
    assert list(payload['metrics'].values()) == [
        {key: value for key, value in result.items() if key != '_suggested_next'}
        for result, _, _ in originals]
    assert [row['receipt_id'] for row in payload['method_detail']] == [row['id'] for row in receipts]
    assert 'sample_size' not in payload and 'sample_size_source' not in payload
    assert [row['sample_size'] for row in payload['method_detail']]==[12,9]
    assert all(row['sample_size_source']=={'receipt_id':receipt['id'],'field':'groups.*.n','aggregation':'sum'}
        for row,receipt in zip(payload['method_detail'],receipts))
    for detail,(result,_,_) in zip(payload['method_detail'],originals):
        assert detail['significance']=={key:result[key] for key in ('test','wilcoxon_signed_rank') if key in result}
        assert detail['confidence_interval']==result.get('difference',{}).get('confidence_interval_95')

    assert all(path.read_bytes() == raw for _, path, raw in originals)
    assert not loop.context.analysis_state.evidence_records
    # An absent sample is unknown; an explicitly observed zero remains zero.
    for result, expected in [({'test': {}}, None), ({'test': {}, 'paired_sample_size': 0}, 0)]:
        unknown = {}
        _project_computed_statistics(unknown, [_shape_result('shape-only', 'ab_test', result, {})])
        assert unknown.get('sample_size') == expected


@pytest.mark.parametrize('reversed_columns',[False,True])
@pytest.mark.parametrize('names',[('business_day','collection_date'),('业务日','采集时间')])
def test_actual_python_subset_never_becomes_first_date_column_scope(engine,reversed_columns,names):
    from data_agent.tools.evidence_statistics import bind_computed_statistics
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    loop,_=engine
    business,collection=names
    fields={business:pd.to_datetime(['2020-01-16','2020-01-17','2020-01-19']),
        collection:pd.to_datetime(['2025-03-01','2025-03-02','2025-03-03']),
        'amount':[100.,None,50.]}
    if reversed_columns:fields=dict(reversed(list(fields.items())))
    source=_bound_source(loop,pd.DataFrame(fields))
    observed={}
    bind_computed_statistics(observed,[source])
    assert set(observed['observed_date_columns'][0]['observation']['columns'])=={business,collection}
    assert 'time_scope' not in observed
    native_operation_request(loop,'Read the exact analysis input; compute only the row for the specified business day.',['run_python'])
    code=('df = get_dataset("analysis")\nselected = df[df['+repr(business)+'] == "2020-01-19"]\n'
          'result = {"rows": int(len(selected)), "observable_revenue": float(selected["amount"].sum())}')
    rid,result=native_tool_receipt(loop,'registry','run_python',{'code':code,'inputs':['analysis'],
        'outputs':[{'key':'rows','kind':'measurement'},{'key':'observable_revenue','kind':'measurement'}]})
    assert rid and result['result_data_status']=='available',result
    assert result['result_data']=={'rows':1,'observable_revenue':50.0}
    receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
    payload={}
    bind_computed_statistics(payload,[receipt]);_mark_statistical_detail_status(payload)
    assert payload['metrics']['run_python']=={'rows':1,'observable_revenue':50.0}
    assert 'time_scope' not in payload and 'time_scope_source' not in payload
    assert payload['statistical_detail_status']=='missing' and 'time_scope' in payload['statistical_detail_gaps']


def test_distinct_actual_result_windows_keep_receipt_ownership_and_do_not_read_source(engine,monkeypatch):
    from data_agent.tools.evidence_statistics import _project_computed_statistics
    from data_agent.session.workspace import workspace
    def forbidden(*args,**kwargs):raise AssertionError('Projection must not scan an unrelated source for a window')
    monkeypatch.setattr(workspace,'get',forbidden)
    first={'start':'2021-03-01','end':'2021-03-04'}
    second={'start':'2022-04-01','end':'2022-04-05'}
    projections=[_shape_result(rid,'analyze_time_series',{'date_range':window,'data_points':count}, {})
        for rid,window,count in [('first',first,4),('second',second,5)]]
    payload={}
    _project_computed_statistics(payload,projections)
    assert payload['time_scope']=={'receipts':[{'receipt_id':'first','scope':first},{'receipt_id':'second','scope':second}]}
    assert payload['time_scope_source']=={'type':'actual_result_windows','receipt_ids':['first','second']}


@pytest.mark.parametrize('reverse',[False,True])
def test_different_real_result_shapes_keep_each_inference_instead_of_a_last_common_value(reverse):
    from data_agent.tools.evidence_statistics import _project_computed_statistics
    from data_agent.tools.analysis_flow import _mark_statistical_detail_status
    # As above these are formatting originals, not successful execution receipts.
    # The independent counts, p-values and intervals must survive either order.
    first=_shape_result('paired','ab_test',{'design':'paired','paired_sample_size':4,
        'test':{'method':'paired_t','p_value':.01},'difference':{'confidence_interval_95':[1,3]}},
        {'name':'paired_source','value_col':'amount','design':'paired'})
    second=_shape_result('unpaired','ab_test',{'design':'independent','groups':{'a':{'n':3},'b':{'n':5}},
        'test':{'method':'welch','p_value':.8},'difference':{'confidence_interval_95':[-2,2]}},
        {'name':'unpaired_source','value_col':'amount','design':'independent'})
    payload={}
    _project_computed_statistics(payload,[second,first] if reverse else [first,second])
    _mark_statistical_detail_status(payload)
    assert not {'sample_size','significance','confidence_interval'}.intersection(payload)
    details={row['receipt_id']:row for row in payload['method_detail']}
    assert details['paired']['sample_size']==4 and details['unpaired']['sample_size']==8
    assert details['paired']['sample_size_source']['field']=='paired_sample_size'
    assert details['unpaired']['sample_size_source']['field']=='groups.*.n'
    assert details['paired']['significance']['test']['p_value']==.01
    assert details['unpaired']['significance']['test']['p_value']==.8
    assert details['paired']['confidence_interval']==[1,3] and details['unpaired']['confidence_interval']==[-2,2]
    assert len(payload['metrics'])==2
    assert 'time_scope' in payload['statistical_detail_gaps']
    assert not {'sample_size','significance','confidence_interval'}.intersection(payload['statistical_detail_gaps'])
