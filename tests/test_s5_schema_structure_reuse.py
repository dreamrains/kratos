"""Current declaration structures are isolated; no cached validation authority."""
from copy import deepcopy
import pytest
from data_agent.agent import delivery_contracts as plans
import data_agent.agent.operation_contracts as _owner_data_agent_agent_operation_contracts
def test_delivery_caller_mutation_does_not_change_host_schema_or_fresh_validation():
    from data_agent.agent.publication.contracts import ContractError
    original=plans.delivery_schema();mutated=plans.delivery_schema();mutated['oneOf'].clear()
    assert plans.delivery_schema()==original
    candidate={'requirement_id':'original_goal','kind':'measurement','label':'Original total',
        'scope':{'datasets':['orders'],'metrics':['amount'],'quantity':'sum'}}
    expected=plans.normalize_delivery(deepcopy(candidate))
    bad=deepcopy(candidate);bad['scope']['quantity']='invented_quantity'
    with pytest.raises(ContractError) as rejected:plans.normalize_delivery(bad)
    assert rejected.value.code=='invalid_required_delivery'
    assert plans.normalize_delivery(deepcopy(candidate))==expected
    assert plans.delivery_schema()==original


def test_changed_structure_vocabulary_is_not_hidden_by_an_old_template(monkeypatch):
    from data_agent.agent.publication import native
    before = plans.delivery_schema()
    marker = 'structure_test_only_not_an_executable_tool'
    with monkeypatch.context() as context:
        context.setattr(_owner_data_agent_agent_operation_contracts, 'OPERATION_TOOLS', frozenset(_owner_data_agent_agent_operation_contracts.OPERATION_TOOLS) | {marker})
        changed = plans.delivery_schema()
        op = next(v for v in changed['oneOf'] if v.get('properties', {}).get('kind') == {'const': 'operation'})
        assert marker in op['properties']['scope']['properties']['operation']['properties']['action']['enum']
        assert changed != before
    assert plans.delivery_schema() == before
