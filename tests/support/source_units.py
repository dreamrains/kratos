"""Original unit, model, and transform fixtures shared by source-unit tests."""

import json

import pandas as pd

from tests.support.publication_runtime import _NativeProductModel


def source_unit_disclosures(loop):
    """Observe native unit disclosures; callers explicitly choose the owners."""
    from data_agent.agent.publication.products import collect_products
    loop._auto_save()
    return [gap['public_context'] for gap in collect_products(loop.context.analysis_state,loop.session_id)[2]
        if gap.get('public_context',{}).get('kind')=='source_unit']


def external_source_write(loop,name,frame,*,restore=False):
    """Independent real persisted producer; grants no model read permission."""
    from contextvars import Context
    def write():
        from data_agent.session.workspace import Workspace
        from data_agent.config import get_config
        writer=Workspace()
        directory=get_config().sessions_resolved/loop.session_id
        meta=directory/'workspace_meta.json'
        if meta.exists():
            for old in json.loads(meta.read_bytes()).get('datasets',{}):
                assert writer.restore_persisted_snapshot(loop.session_id,old)
            restored=writer.restore_persisted_namespace_metadata(loop.session_id)
            metadata=json.loads(meta.read_bytes()).get('workspace_state')
            if metadata and metadata.get('lineage_known'):assert restored
        result=writer.add(name,frame)
        assert not result.startswith('Error:')
        assert writer.persist_dataset(loop.session_id,name)
        writer.save_meta(loop.session_id)
        if restore:
            # This independent host producer exposes its complete new owned
            # namespace to the observed loop. The response frame, scope and
            # C14 original remain unchanged and must reject stale authority.
            loop.context.workspace=writer
    Context().run(write)



from contextlib import contextmanager


@contextmanager
def changed_original_data(loop,name,frame):
    """Persist the original prior state, write a real new version, and reopen.

    This test-owned producer grants no model permission. The caller supplies
    an explicit new request after reopening; its ordinary current C14 is still needed.
    """
    from copy import deepcopy
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.context import use_agent_context
    loop._auto_save()
    # End the prior component request before selecting a cold context. A live
    # execution context cannot be swapped, and its grant must not return when
    # this independent source-version context exits.
    loop._reset_turn_tracking()
    external_source_write(loop,name,frame)
    reopened=AgentLoop(client=loop.client,session_id=loop.session_id,
        auxiliary_llm_client=loop.auxiliary_llm_client)
    reopened.messages=deepcopy(loop.messages)
    reopened._last_jsonl_idx=len(reopened.messages)
    reopened._restore_workspace()
    with use_agent_context(reopened.context):
        yield reopened


def unit_request(loop,content,delivery=None):
    """Create the actual canonical original, with independent typed unit duties."""
    from tests.support.publication_runtime import native_operation_request,declare_review_original
    from tests.support.plan_inputs import declare_goal_deliveries
    if loop.context.workspace_scope is not None and loop.context.workspace_scope.phase=='execution':
        for name in loop.context.workspace.list_datasets():
            loop.context.workspace.persist_dataset(loop.session_id,name)
        loop.context.workspace.save_meta(loop.session_id)
    specs=delivery if isinstance(delivery,list) else [delivery] if delivery else []
    from data_agent.agent.delivery_contracts import normalize_delivery
    for index,spec in enumerate(specs):
        normalize_delivery(dict(spec,requirement_id='unit_validation',label=str(index)))
    root=native_operation_request(loop,content,[])
    if specs:declare_goal_deliveries(loop,[(root['id'],d['kind'],d['scope']) for d in specs])
    loop.context.turn_requirement_ids=[root['id']]
    declare_review_original(loop,original=content,proposals=specs)
    return root


def declare_unit_deliveries(loop,deliveries):
    """Independent original unit duties, never an executable plan or grant."""
    from copy import deepcopy
    from data_agent.agent.delivery_contracts import normalize_delivery
    from data_agent.agent.request_requirements import target_datasets
    state=loop.context.analysis_state
    existing={d['id']:d for r in state.answer_requirements
        for d in [*r.get('necessary_deliveries',()),*[o['delivery'] for o in r.get('request_obligations',())]]}
    declared=[deepcopy(existing[d['id']]) if set(d)=={'id'} else normalize_delivery(d) for d in deliveries]
    from tests.support.plan_inputs import install_declared_deliveries
    install_declared_deliveries(loop,declared)
    return declared


class _Ac25MultiInitial(_NativeProductModel):
    def __init__(self, content, specs, *, tool='describe_dataset', args=None, preparatory_calls=None):
        names=sorted({n for d in specs for n in d['scope'].get('datasets',[])}) or ['sales_a','sales_b']
        calls=[('describe_dataset',{'name':'sales_a'})] if preparatory_calls is None else list(preparatory_calls)
        # These finite multi-source fixtures explicitly ask for independent
        # typed duties; the ordinary author continues to require no registration.
        calls.insert(0,('start_analysis',{'datasets':names}))
        super().__init__(content, '', tool, args or {'name':'sales_b'}, specs,calls,
             expected_result_available=False,authorization_permissions=('tool_search','start_analysis','load_data','describe_dataset','transform_data','compare_periods'))
        self.tickets = {}


class _Ac25Continue(_NativeProductModel):
    def __init__(self, names, addition=None, *, expected_result_available=True):
        self.names, self.addition = names, addition
        content = '沿用原统计目标及原单位字段，' + ('追加同范围均值并实际计算。' if addition else '继续原业务，不重算原有来源。')
        if addition:
            assert addition['scope']['quantity'] == 'mean'
            super().__init__(content, '', 'distribution_analysis',
                {'name':names[0], 'columns':','.join(addition['scope']['metrics'])}, [addition],
                [('continue_analysis', {})], expected_result_available=expected_result_available,authorization_permissions=('tool_search','continue_analysis','distribution_analysis'))
        else:
            super().__init__(content, '', 'continue_analysis', {}, [],
                expected_result_available=expected_result_available,authorization_permissions=('tool_search','continue_analysis','distribution_analysis'))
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
