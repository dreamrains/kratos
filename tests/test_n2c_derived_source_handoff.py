"""Exact C14 dependencies need successful same-request producer effects."""
from copy import deepcopy
from tests.support.publication_inputs import load_original_input, read_original_frame
from tests.support.source_units import external_source_write

import pandas as pd
import pytest

from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.execution_authorization import require_tool_permission
from data_agent.llm.client import ToolCall
from tests.support.execution_authorization import authorize_existing_request
from tests.support.publication_runtime import prepare_original_request, native_tool_receipt
from tests.test_trusted_publication_semantics import engine  # noqa: F401


QUESTION = '报告orders的amount原合计。另将orders的amount乘2派生成doubled，并报告新结果合计。'
PRODUCE = {'name': 'orders', 'field_name': 'doubled', 'expression': 'amount * 2'}
CONSUME = {'name': 'orders_doubled', 'record_count': False, 'sum_columns': ['doubled']}
SIBLING = {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']}


def _setup(loop, *, producer=True, expression=None):
    from data_agent.config import get_config
    # A real pre-existing file supplies lineage without a new-request upload.
    frame = pd.DataFrame({'day': pd.date_range('2026-09-01', periods=12),
                          'amount': [10] * 6 + [20] * 6})
    source = get_config().workspace_resolved / 'prior-orders.csv'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(frame.to_csv(index=False), encoding='utf-8')
    input_receipt,loaded=load_original_input(loop,source,'orders',action='reload_data')
    assert input_receipt and loaded['status']=='loaded',loaded
    prepare_original_request(loop, QUESTION)
    args = {**PRODUCE, **({'expression': expression} if expression else {})}
    actions = [ToolCall('start', 'start_analysis', {'datasets': ['orders']}),
               ToolCall('producer', 'derive_field', args),
               ToolCall('consumer', 'describe_dataset', CONSUME)]
    author = authorize_existing_request(loop, permitted=('start_analysis', 'derive_field', 'describe_dataset') if producer
                                        else ('start_analysis', 'describe_dataset'), proposed=actions)
    receipt, result = native_tool_receipt(loop, 'automatic', 'start_analysis', {'datasets': ['orders']})
    assert receipt, result
    return author, args


def test_no_new_upload_same_c14_derivation_can_be_consumed_across_frames(engine):
    loop, _ = engine
    author, args = _setup(loop)
    receipt, result = native_tool_receipt(loop, 'automatic', 'derive_field', args)
    assert receipt, result
    assert result['dataset'] == 'orders_doubled'
    consumer, result = native_tool_receipt(loop, 'automatic', 'describe_dataset', CONSUME)
    assert consumer
    column, = [c for c in result['field_statistics'] if c['name'] == 'doubled']
    assert column['stats']['sum'] == 360
    assert len(author.requests) == 1


@pytest.mark.parametrize('fault', ['producer_not_approved', 'producer_failed', 'no_receipt',
                                  'forged_receipt', 'malformed_receipt', 'changed_output', 'cross_request'])
def test_unproved_dependency_is_refused_without_effect_and_independent_sibling_survives(engine, fault, monkeypatch):
    loop, _ = engine
    author, args = _setup(loop, producer=fault != 'producer_not_approved',
                          expression='missing * 2' if fault == 'producer_failed' else None)
    state = loop.context.analysis_state
    if fault in {'producer_not_approved', 'no_receipt'}:
        if fault == 'producer_not_approved':
            with pytest.raises(ContractError):
                require_tool_permission(loop, 'derive_field', args)
        frame=read_original_frame(loop,'orders')
        frame['doubled']=frame['amount']*2
        external_source_write(loop,'orders_doubled',frame)
        from data_agent.session.workspace import _read_persisted_snapshot
        assert _read_persisted_snapshot(loop.session_id,'orders_doubled') is not None
    else:
        receipt, result = native_tool_receipt(loop, 'automatic', 'derive_field', args)
        if fault == 'producer_failed':
            assert not receipt and result.get('error_type')
        else:
            assert receipt
        if fault == 'forged_receipt':
            row = next(r for r in state.tool_receipts if r['id'] == receipt)
            row['arguments']['expression'] = 'amount * 3'
        elif fault == 'malformed_receipt':
            row = next(r for r in state.tool_receipts if r['id'] == receipt)
            row['arguments'].pop('expression')
        elif fault == 'changed_output':
            changed=read_original_frame(loop,'orders_doubled')
            changed['doubled']+=1
            external_source_write(loop,'orders_doubled',changed)
        elif fault == 'cross_request':
            previous = next(r for r in state.answer_requirements if r.get('execution_authorization'))
            old = deepcopy(previous['execution_authorization'])
            root = prepare_original_request(loop, QUESTION + '这是新一轮，请保留独立原合计。')
            root['execution_authorization'] = old
    before = len(state.tool_receipts)
    with pytest.raises(ContractError):
        require_tool_permission(loop,'describe_dataset',CONSUME)
    consumer,refused=native_tool_receipt(loop,'registry','describe_dataset',CONSUME)
    assert not consumer and refused.get('error'),refused
    assert len(state.tool_receipts) == before
    if fault != 'cross_request':
        receipt, result = native_tool_receipt(loop, 'automatic', 'describe_dataset', SIBLING)
        assert receipt
        assert next(c for c in result['field_statistics'] if c['name'] == 'amount')['stats']['sum'] == 180
    assert len(author.requests) == 1
