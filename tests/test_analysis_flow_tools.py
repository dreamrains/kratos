"""Research records enter current admission; their prose never proves statistics."""

from data_agent.session.history import committed_answer_refs
import json

import pandas as pd
import pytest

from data_agent.agent.context import AgentContext, use_agent_context
from data_agent.agent.publication.contracts import ContractError
from data_agent.session.workspace import Workspace
from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_operation_request, native_tool_receipt
from tests.test_trusted_publication_semantics import engine


@pytest.fixture(params=['direct', 'registry'])
def route(request):
    return request.param


def _save(loop, route, tool, field, value):
    # Strings reach the producer's inner JSON/field validator.
    _, result = native_tool_receipt(loop, route, tool, {field: value})
    return result


@pytest.fixture
def record_engine(engine):
    loop, cfg = engine
    persist_original_data(loop, 'main', pd.DataFrame({
        'day': pd.date_range('2026-09-01', periods=12), 'revenue': [10] * 6 + [20] * 6}))
    native_operation_request(loop,
        '仅描述 main 的 day/revenue 趋势并保存研究注解，原件为9月1日至12日的12条记录。'
        '自报同比、显著性及置信度不是已计算事实，不得据此关闭业务或改变假设关系。',
        ['analyze_time_series', 'record_evidence_record'])
    receipt, actual = native_tool_receipt(loop, 'registry', 'analyze_time_series',
        {'name': 'main', 'date_col': 'day', 'value_col': 'revenue'})
    assert receipt and actual['data_points'] == 12
    return loop, cfg, receipt


def _evidence(**extra):
    return {'claim': 'test', 'dataset': 'main', 'method': 'trend',
            'tool_calls': ['analyze_time_series'], 'result_summary': 'up',
            'limitations': '', 'confidence': 'high', **extra}


def _record(env, route, payload):
    return _save(env[0], route, 'record_evidence_record', 'record_json', json.dumps(payload))


class TestRecordDataRequirement:
    def test_valid_requirement(self, engine, route):
        loop, cfg = engine
        req = {'goal': 'analyze revenue', 'must_have_data': ['revenue column'],
               'recommended_data': ['time column'], 'optional_data': ['channel'],
               'missing_limitations': ['no causal claims'],
               'minimum_viable_analysis': 'describe revenue distribution'}
        native_operation_request(loop, '仅保存下面的数据需求草案：' + json.dumps(req),
                                 ['record_data_requirement'])
        result = _save(loop, route, 'record_data_requirement', 'requirement_json', json.dumps(req))
        assert result['type'] == 'data_requirement' and result['requirement_id']
        assert result['saved'].startswith('sessions/')
        path = cfg.sessions_resolved / loop.session_id / 'analysis_flow' / result['saved'].split('/')[-1]
        saved = json.loads(path.read_text(encoding='utf-8'))
        assert all(saved[k] == v for k, v in req.items())

    def test_missing_required_fields(self, engine, route):
        loop, _ = engine
        native_operation_request(loop, '保存需求草案，缺失字段应明确拒绝。', ['record_data_requirement'])
        result = _save(loop, route, 'record_data_requirement', 'requirement_json', '{"goal":"test"}')
        assert result['error_type'] == 'invalid_record_arguments'
        assert '缺少字段' in result['error'] and result['phase'] == 'admission'

    def test_invalid_json(self, engine, route):
        loop, _ = engine
        native_operation_request(loop, '保存数据需求草案，JSON损坏应拒绝。', ['record_data_requirement'])
        result = _save(loop, route, 'record_data_requirement', 'requirement_json', 'not json')
        assert result['error_type'] == 'invalid_record_arguments'

    def test_no_session_context(self, engine):
        from data_agent.tools.analysis_flow import record_data_requirement
        from data_agent.tools.registry import registry
        loop, cfg = engine
        payload = json.dumps({'goal': 'test', 'must_have_data': ['x'], 'recommended_data': [],
            'optional_data': [], 'missing_limitations': [], 'minimum_viable_analysis': 'describe'})
        before = {str(p): p.read_bytes() for p in cfg.sessions_resolved.rglob('*') if p.is_file()}
        from contextvars import Context
        def without_dispatch():
            for ctx in (None, AgentContext(session_id=loop.session_id, workspace=Workspace())):
                with use_agent_context(ctx):
                    for call in (lambda: record_data_requirement(payload),
                                 lambda: registry.execute('record_data_requirement', {'requirement_json': payload})):
                        with pytest.raises(ContractError) as refusal:
                            call()
                        assert refusal.value.code == 'request_frame'
        Context().run(without_dispatch)
        assert {str(p): p.read_bytes() for p in cfg.sessions_resolved.rglob('*') if p.is_file()} == before


class TestRecordAnalysisSpec:
    @staticmethod
    def _spec():
        return {'goal': 'evaluate savings card', 'question_type': 'evaluation',
                'metrics': ['revenue', 'retention'], 'dimensions': ['channel'], 'required_data': ['orders'],
                'method_plan': [{'step': 'profile data', 'node_type': 'data_check',
                    'required_capability': 'data.profile', 'expected_output': 'summary',
                    'evidence_requirements': ['schema']}], 'limitations': ['non-randomized']}

    def test_valid_spec(self, engine, route):
        loop, _ = engine
        spec = self._spec()
        native_operation_request(loop, '仅保存评估储蓄卡方案草案：' + json.dumps(spec), ['record_analysis_spec'])
        result = _save(loop, route, 'record_analysis_spec', 'spec_json', json.dumps(spec))
        assert result['type'] == 'analysis_spec' and result['analysis_spec_id']
        assert all(loop.context.analysis_state.analysis_spec[k] == v for k, v in spec.items())

    def test_saved_specification_does_not_create_workflow(self, engine, route):
        loop, _ = engine
        spec = self._spec()
        native_operation_request(loop, '仅保存下面方案，不执行任何步骤：' + json.dumps(spec), ['record_analysis_spec'])
        result = _save(loop, route, 'record_analysis_spec', 'spec_json', json.dumps(spec))
        assert result['type'] == 'analysis_spec' and result['analysis_spec_id']
        assert loop.context.analysis_state.analysis_spec['goal'] == spec['goal']
        assert 'workflow' not in result and not hasattr(loop.context.analysis_state, 'analysis_plan')
        assert not any(r['tool_name'] == 'quick_profile' for r in loop.context.analysis_state.tool_receipts)

    def test_missing_fields(self, engine, route):
        loop, _ = engine
        native_operation_request(loop, '保存分析方案草案。', ['record_analysis_spec'])
        result = _save(loop, route, 'record_analysis_spec', 'spec_json', '{"goal":"test"}')
        assert result['error_type'] == 'invalid_record_arguments' and '缺少字段' in result['error']

    def test_invalid_json(self, engine, route):
        loop, _ = engine
        native_operation_request(loop, '保存分析方案草案。', ['record_analysis_spec'])
        result = _save(loop, route, 'record_analysis_spec', 'spec_json', 'invalid')
        assert result['error_type'] == 'invalid_record_arguments'


class TestRecordEvidenceRecord:
    def test_valid_evidence(self, record_engine, route):
        result = _record(record_engine, route, _evidence(claim='Revenue increased by 15%',
            method='trend analysis', tool_calls=[{'name': 'analyze_time_series'}],
            result_summary='Revenue grew 15% YoY', limitations='Only covers 6 months'))
        assert result['type'] == 'evidence_record' and result['evidence_id']
        assert result['statistical_detail_status']
        state = record_engine[0].context.analysis_state
        saved = state.evidence_records[-1]
        assert saved['claim'] == 'Revenue increased by 15%'  # Preserved annotation.
        assert saved['tool_receipt_ids'] == [record_engine[2]] and saved['sample_size'] == 12
        assert not committed_answer_refs(state.session_id)

    def test_invalid_confidence(self, record_engine, route):
        result = _record(record_engine, route, _evidence(confidence='super_high', tool_calls=[]))
        assert result['error_type'] == 'invalid_confidence'

    @pytest.mark.parametrize('confidence', ['high', 'medium', 'low', 'speculative'])
    def test_valid_confidence_values(self, record_engine, route, confidence):
        assert 'error' not in _record(record_engine, route, _evidence(confidence=confidence))
        saved = record_engine[0].context.analysis_state.evidence_records[-1]
        assert saved['confidence'] == confidence and saved['tool_receipt_ids'] == [record_engine[2]]

    def test_missing_required_fields(self, record_engine, route):
        result = _record(record_engine, route, {'claim': 'test'})
        assert result['error_type'] == 'invalid_record_arguments' and '缺少字段' in result['error']

    def test_invalid_json(self, record_engine, route):
        result = _save(record_engine[0], route, 'record_evidence_record', 'record_json', 'not json')
        assert result['error_type'] == 'invalid_record_arguments'

    def test_empty_tool_selection_cannot_self_report_statistics(self, record_engine, route):
        result = _record(record_engine, route, _evidence(tool_calls=[]))
        assert result['error_type'] == 'missing_tool_receipt'
        assert not record_engine[0].context.analysis_state.evidence_records

    @pytest.mark.parametrize('annotation,code', [
        ({'claim': '省钱卡功能直接净收益为-1,752元', 'result_summary': '净收益=销售收入-代金券成本',
          'confidence': 'high', 'tool_calls': []}, 'missing_tool_receipt'),
        ({'claim': '游戏B的新用户留存率遵循幂律衰减模型。',
          'result_summary': '幂律模型R²=0.9825，已生成拟合曲线和预测曲线。',
          'tool_calls': ['run_python', 'create_chart'], 'metrics': {'sample_size': 56, 'r2': 0.9825}},
         'unbound_tool_receipt'),
    ])
    def test_original_unexecuted_savings_and_retention_notes_cannot_complete_business(self, record_engine, route,
                                                                                   annotation, code):
        # Originals from the mixed TaskManager suite: keep their numbers and
        # strength after the general todo/plan status authority has exited.
        result = _record(record_engine, route, _evidence(**annotation))
        assert result['error_type'] == code
        state = record_engine[0].context.analysis_state
        assert not state.evidence_records and not state.hypothesis_sets and not committed_answer_refs(state.session_id)
        if code == 'unbound_tool_receipt':
            assert set(result['missing_tool_receipts']) == {'run_python', 'create_chart'}

    def test_statistical_detail_status_marked(self):
        from data_agent.tools.evidence_statistics import _project_computed_statistics
        from data_agent.tools.analysis_flow import _mark_statistical_detail_status
        payload = _evidence(tool_calls=[], confidence='medium')
        _project_computed_statistics(payload, [])
        _mark_statistical_detail_status(payload)
        assert payload['statistical_detail_status'] == 'missing'
        assert {'metrics', 'time_scope', 'statistical_projection'} <= set(payload['statistical_detail_gaps'])

    def test_all_reported_fields_do_not_replace_actual_statistics(self, record_engine, route):
        reported = {'metrics': {'revenue': '15% growth'}, 'sample_size': '10000',
            'time_scope': '2024-Q1 to Q4', 'calculation_method': 'YoY comparison',
            'method_detail': 'year-over-year', 'significance': 'p < 0.05',
            'correlation': '0.8', 'confidence_interval': '[12%, 18%]'}
        assert 'error' not in _record(record_engine, route, _evidence(**reported))
        saved = record_engine[0].context.analysis_state.evidence_records[-1]
        assert saved['reported_statistical_details'] == reported
        assert saved['sample_size'] == 12 and saved['calculation_method'] == ['analyze_time_series']
        assert saved['time_scope'] != reported['time_scope'] and saved['metrics'] != reported['metrics']
        assert saved.get('correlation') != '0.8' and saved.get('confidence_interval') != '[12%, 18%]'
        assert saved['computed_statistics_sources'][0]['receipt_id'] == record_engine[2]

    def test_invalid_insight_type(self, record_engine, route):
        result = _record(record_engine, route, _evidence(insight_type='invalid_type'))
        assert result['error_type'] == 'invalid_insight_type'

    @pytest.mark.parametrize('insight_type', ['trend', 'anomaly', 'contribution', 'driver', 'evaluation'])
    def test_valid_insight_types(self, record_engine, route, insight_type):
        assert 'error' not in _record(record_engine, route, _evidence(insight_type=insight_type))

    def test_competing_hypotheses_must_be_list(self, record_engine, route):
        result = _record(record_engine, route, _evidence(competing_hypotheses='not a list'))
        assert result['error_type'] == 'invalid_evidence_arguments'
        assert any(item['path'] == 'record_json.competing_hypotheses' for item in result['details'])

    def test_competing_hypotheses_valid_list(self, record_engine, route):
        annotation = [{'hypothesis': 'seasonality', 'excluded': True}]
        assert 'error' not in _record(record_engine, route, _evidence(competing_hypotheses=annotation))
        state = record_engine[0].context.analysis_state
        assert state.evidence_records[-1]['competing_hypotheses'] == annotation
        assert not state.hypothesis_sets and not committed_answer_refs(state.session_id)


class TestCompetingHypothesesSchema:
    def _record(self, engine, route, competing):
        loop, _ = engine
        persist_original_data(loop, 'sales', pd.DataFrame({
            'day': pd.date_range('2026-09-01', periods=12), 'revenue': [10] * 6 + [20] * 6}))
        native_operation_request(loop, '比较 sales 的9月1日至6日与7日至12日 revenue，只保存关系提议，尚未审核。',
                                 ['compare_periods', 'record_evidence_record'])
        receipt, actual = native_tool_receipt(loop, 'registry', 'compare_periods', {'name': 'sales',
            'date_col': 'day', 'metrics': 'revenue', 'period_a': '2026-09-01~2026-09-06',
            'period_b': '2026-09-07~2026-09-12'})
        assert receipt and actual['metrics']['revenue']['diff'] == 60
        return _save(loop, route, 'record_evidence_record', 'record_json', json.dumps({
            'claim': '结构化关系校验', 'dataset': 'sales', 'method': 'period compare',
            'tool_calls': ['compare_periods'], 'result_summary': 'revenue delta computed',
            'limitations': [], 'confidence': 'medium', 'competing_hypotheses': competing}, ensure_ascii=False))

    def test_structured_relation_requires_complete_fields(self, engine, route):
        result = self._record(engine, route, [{'hypothesis_id': 'hyps_sales_period_compare_h1',
            'relation': 'supports', 'observed': 'increased'}])
        assert result['error_type'] == 'invalid_competing_hypotheses'

    def test_structured_relation_rejects_unknown_direction(self, engine, route):
        result = self._record(engine, route, [{'hypothesis_id': 'hyps_sales_period_compare_h1',
            'relation': 'supports', 'metric': 'revenue', 'observed': 'exploded'}])
        assert result['error_type'] == 'invalid_evidence_arguments'
        assert any(item['path'] == 'record_json.competing_hypotheses[0].observed' for item in result['details'])

    def test_structured_relation_valid_entry_passes(self, engine, route):
        proposal = [{'hypothesis_id': 'hyps_sales_period_compare_h1', 'relation': 'supports',
                     'metric': 'revenue', 'observed': 'increased'}]
        assert 'error' not in self._record(engine, route, proposal)
        state = engine[0].context.analysis_state
        assert state.evidence_records[-1]['competing_hypotheses'] == proposal
        assert not state.hypothesis_sets and not committed_answer_refs(state.session_id)

    def test_freeform_annotation_has_no_hypothesis_authority(self, engine, route):
        proposal = [{'hypothesis': 'seasonality', 'excluded': True}]
        assert 'error' not in self._record(engine, route, proposal)
        state = engine[0].context.analysis_state
        assert state.evidence_records[-1]['competing_hypotheses'] == proposal
        assert not state.hypothesis_sets and not committed_answer_refs(state.session_id)


@pytest.mark.parametrize('operation',['group_aggregate','resample','pivot'])
def test_aggregate_output_rows_do_not_become_statistical_sample_size(engine,route,operation):
    from data_agent.agent.publication.facts import load_receipt_result
    loop,_=engine
    persist_original_data(loop,'main',pd.DataFrame({'day':pd.date_range('2026-09-01',periods=12),
        'group':['all']*12,'slot':[f'p{i}' for i in range(12)],'amount':[10]*12}))
    original=('按group合计main.amount' if operation=='group_aggregate' else
        '按day以ME月末重采样合计main.amount' if operation=='resample' else '按group和slot将main.amount透视为宽表')
    native_operation_request(loop,original+'；保原12条观测与完整结果，记录备注时不把输出1行当统计样本1。',
        ['transform_data','record_evidence_record'])
    parameters=({'group_by':['group'],'aggregations':[{'column':'amount','functions':['sum']}]}
        if operation=='group_aggregate' else {'date_col':'day','freq':'ME','resample_agg':{'amount':'sum'}}
        if operation=='resample' else {'pivot_index':'group','pivot_columns':'slot','pivot_values':'amount'})
    rid,actual=native_tool_receipt(loop,route,'transform_data',{'name':'main','operation':operation,
        'save_as':'grouped',**parameters})
    assert rid and actual['rows']==1 and len(actual['measurement_records'])==1
    values=[v for k,v in actual['measurement_records'][0].items() if k not in {'group','day'}]
    assert sum(values)==120
    if operation=='pivot':assert len(values)==12 and all(v==10 for v in values)
    else:assert values==[120]
    payload=_evidence(claim='仅记录实际表形与原结果，不猜统计样本量',dataset='main',method=operation,
        tool_calls=['transform_data'],result_summary='12条原记录形成1行输出，完整数值保原件',sample_size=999)
    result=_save(loop,route,'record_evidence_record','record_json',payload)
    assert result['type']=='evidence_record'
    saved=loop.context.analysis_state.evidence_records[-1]
    assert saved['reported_statistical_details']['sample_size']==999 and 'sample_size' not in saved
    assert saved['metrics']['transform_data']['rows']==1 and saved['tool_receipt_ids']==[rid]
    _,receipt,original,_=load_receipt_result(session_id=loop.session_id,receipt_id=rid)
    assert original==actual
    if operation=='group_aggregate':
        assert original['source_observation']['rows']==12
        assert original['aggregate_measurements']==[{'metric':'amount','quantity':'sum','value':120,
            'population':'all_source_rows','source_rows':12}]
    elif operation=='resample':
        assert original['resample_audit']=={'source_rows':12,'effective_rows':12,'excluded_rows':0,
            'missing_date_rows':0,'invalid_date_rows':0,
            'method':{'date_column':'day','frequency':'ME','aggregation':{'amount':'sum'}}}
    assert saved['computed_statistics_sources'][0]['receipt_id']==receipt['id']
    assert not committed_answer_refs(loop.session_id)
