"""Source-free duties use the current request and actual effects, without a data plan."""
from tests.support.publication_runtime import declare_review_original
from copy import deepcopy

import pytest

from tests.test_trusted_publication_semantics import engine
from tests.support.publication_runtime import _NativeProductModel
from data_agent.agent.operation_contracts import operation_spec


@pytest.mark.parametrize('name,arguments,obligations', [
    ('load_data', {'source':'inbox.csv','name':'orders'}, [{'kind':'operation','action_index':0}]),
    ('describe_dataset', {'name':'orders'}, [{'kind':'operation','action_index':0}]),
])
def test_empty_sources_never_admit_missing_meaning_or_data_operations(engine, name, arguments, obligations):
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_requirements import bind_proposed_analysis_obligations
    from tests.support.publication_runtime import prepare_original_request
    loop, _=engine
    root=prepare_original_request(loop,'只说明下一步，不读取或分析数据。')
    before=deepcopy(loop.context.analysis_state.__dict__)
    with pytest.raises(ContractError):
        bind_proposed_analysis_obligations(loop,root,{'datasets':[], 'obligations':obligations},
            proposed_calls=[{'id':'actual_proposed','name':name,'arguments':arguments}])
    assert loop.context.analysis_state.__dict__==before
