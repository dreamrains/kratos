"""Original plan, model, and transform fixtures shared by source-unit tests."""

import json

import pandas as pd

from tests.support.publication_runtime import _NativeProductModel


def source_unit_disclosures(loop):
    """Observe native unit disclosures; callers explicitly choose the owners."""
    from data_agent.agent.publication.products import collect_products
    loop._auto_save()
    return [gap['public_context'] for gap in collect_products(loop.context.analysis_state,loop.session_id)[2]
        if gap.get('public_context',{}).get('kind')=='source_unit']


def _ac25_unit_plan(loop,route,names,deliveries,marker):
    from data_agent.tools.registry import registry
    from data_agent.tools.analysis_flow import commit_analysis_plan
    state=loop.context.analysis_state
    plan=dict(contract_version='stage3c0b.v2',requirement_revision=state.requirement_revision,goal=marker,visualization_strategy=[],method_plan=[dict(step_id=marker,goal=marker,expected_output='Original independent unit-bound products',dataset_inputs=names,evidence_requirements=['original receipts'],required_deliveries=deliveries)])
    assert registry.get('record_analysis_plan') is None
    value=commit_analysis_plan(plan)['plan']
    assert value['id']
    return value


class _Ac25MultiInitial(_NativeProductModel):
    def __init__(self, content, specs, *, tool='describe_dataset', args=None, preparatory_calls=None):
        super().__init__(content, '', tool, args or {'name':'sales_b'}, specs,
            [('describe_dataset', {'name':'sales_a'})] if preparatory_calls is None else preparatory_calls,
            business_datasets=sorted({n for d in specs for n in d['scope'].get('datasets',[])}) or ['sales_a','sales_b'], expected_result_available=False)
        self.tickets = {}


class _Ac25Continue(_NativeProductModel):
    def __init__(self, names, addition=None, *, expected_result_available=True):
        self.names, self.addition = names, addition
        content = '沿用原统计目标及原单位字段，' + ('追加同范围均值并实际计算。' if addition else '继续原业务，不重算原有来源。')
        if addition:
            assert addition['scope']['quantity'] == 'mean'
            super().__init__(content, '', 'distribution_analysis',
                {'name':names[0], 'columns':','.join(addition['scope']['metrics'])}, [addition],
                [('continue_analysis', {})], expected_result_available=expected_result_available)
        else:
            super().__init__(content, '', 'continue_analysis', {}, [],
                expected_result_available=expected_result_available)
        self.pre_compute = None
    def chat(self, messages, system='', **kwargs):
        from tests.support.fixed_compaction import fixed_compaction_response
        _summary_response = fixed_compaction_response(self, messages, system=system, tools=kwargs.get('tools'), **{k: v for k, v in kwargs.items() if k not in {'system', 'tools'}})
        if _summary_response is not None:
            return _summary_response
        response = super().chat(messages, system=system, **kwargs)
        if any(c.name == ('distribution_analysis' if self.addition else 'continue_analysis')
               for c in response.tool_calls):
            self.pre_compute = json.loads(system.split('</accepted_answer_contract>\n', 1)[1])
        return response


def _ac25_remaining_transform_input(case):
    frame=pd.DataFrame(dict(key=[1,2,3,4],day=pd.date_range('2026-09-01',periods=4),segment=['A','B','A','B'],amount=[10.,20.,30.,40.],currency=['CNY','CNY','USD','USD']))
    names=['sales'];frames=[frame];metric='amount';unit='currency';extra={}
    if case=='filter':operation='filter';extra=dict(condition='amount >= 30')
    elif case=='sort':operation='sort';extra=dict(sort_by=['amount'],ascending=False)
    elif case=='rename':operation='rename';extra=dict(rename_mapping={'amount':'gross','currency':'ccy'});metric='gross';unit='ccy'
    elif case=='group':operation='group_aggregate';extra=dict(group_by=['currency'],aggregations=[dict(column='amount',functions=['sum'])]);metric='amount_sum'
    elif case=='resample':operation='resample';extra=dict(date_col='day',freq='D',resample_agg={'amount':'sum'})
    elif case=='pivot_wide':operation='pivot';extra=dict(pivot_index='currency',pivot_columns='segment',pivot_values='amount');metric='A'
    elif case=='pivot_long':operation='pivot';extra=dict(melt_id_vars=['currency'],melt_value_vars=['amount']);metric='value'
    else:
        assert case=='merge';operation='merge';extra=dict(other_name='costs',merge_on='key',merge_how='inner');names.append('costs');frames.append(pd.DataFrame(dict(key=[2,2,4],cost=[1.,2.,3.],cost_currency=['CNY','USD','USD'])))
    return names,frames,dict(name='sales',operation=operation,save_as='current_child',**extra),metric,unit
