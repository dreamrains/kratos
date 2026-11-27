"""Reuse verified arithmetic while re-opening current proof on each read."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy
import pytest

from tests.test_trusted_publication_semantics import engine
from tests.test_native_business_contracts import seed
from tests.test_n2_request_delivery import DirectMain


@pytest.mark.parametrize('fault', ['result', 'seal', 'source', 'parameters', 'metadata', 'method', 'dispatch'])
def test_sealed_comparison_keeps_current_original_fences(engine, monkeypatch, fault):
    import pandas as pd
    import json
    import hashlib
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication import products
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.tools import eda
    loop, cfg = engine
    seed(loop)
    model = DirectMain('compare_periods', {'name':'orders','date_col':'day','metrics':['amount'],
        'period_a':'2026-09-01~2026-09-06','period_b':'2026-09-07~2026-09-12'}, authorization_permissions='all')
    loop.client = loop.auxiliary_llm_client = model
    declare_review_original(loop,original='比较orders两个六日窗口的amount。')
    loop.run_turn_structured('比较orders两个六日窗口的amount。')
    state = loop.context.analysis_state
    receipt, = [r for r in state.tool_receipts if r['tool_name']=='compare_periods']
    assert receipt.get('product_ref')
    before = deepcopy(read_products(state, receipt))
    def no_reaggregation(*args, **kwargs):
        raise AssertionError('A current read reran the original aggregation.')
    monkeypatch.setattr(eda, '_period_comparison_result', no_reaggregation)
    assert read_products(state, receipt) == before
    session = cfg.sessions_resolved / loop.session_id
    if fault in {'result', 'seal'}:
        path = session / receipt['detail_ref' if fault=='result' else 'product_ref']['path']
        path.write_bytes(path.read_bytes() + b' ')
    elif fault == 'source':
        # Exercise the actual durable source selected by this workspace's
        # existing Parquet/Pickle persistence fallback, with no fake original.
        path,=[p for p in (session/'data/orders.parquet',session/'data/orders.pkl') if p.is_file()]
        read=pd.read_parquet if path.suffix=='.parquet' else pd.read_pickle
        frame=read(path)
        frame.loc[0,'amount']=999
        if path.suffix=='.parquet':frame.to_parquet(path)
        else:frame.to_pickle(path)
        assert read(path).loc[0,'amount']==999
    elif fault == 'parameters':
        receipt['arguments']['period_b'] = '2026-09-08~2026-09-12'
    elif fault == 'metadata':
        path = session/receipt['product_ref']['path']
        value = json.loads(path.read_text('utf-8'))
        value['input_binding'] = 'different-column-algebra'
        raw = json.dumps(value).encode('utf-8')
        path.write_bytes(raw)
        receipt['product_ref']['sha256'] = 'sha256:'+hashlib.sha256(raw).hexdigest()
    elif fault == 'method':
        from data_agent.tools.registry import registry
        def changed_method(*args, **kwargs):
            raise AssertionError('A reader must never execute a changed producer.')
        monkeypatch.setattr(registry.get('compare_periods'), 'func', changed_method)
    else:
        path=session/receipt['execution_binding_ref']['path']
        assert path.is_file()
        path.write_bytes(path.read_bytes()+b' ')
    # The actual method contract must reject drift before execution. The paired
    # consumer witness covers a changed verifier rebuilding without aggregation.
    with pytest.raises((ContractError, ValueError)):
        read_products(state, receipt)
