"""Private structure reuse, never cached business validation or authority."""
import data_agent.agent.operation_contracts as _owner_data_agent_agent_operation_contracts
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from data_agent.agent import analysis_plan_contracts as plans


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def _oracle():
    return json.loads(Path('tests/fixtures/s5-schema-structure-20261103/original-hashes.json').read_text('utf-8'))


def _plan():
    return {'contract_version': 'stage3c0b.v2', 'requirement_revision': 0,
            'goal': '描述原orders的amount合计，保留原始口径。',
            'created_at': '2026-11-03T00:00:00+00:00',
            'method_plan': [{'step_id': 'original_sum', 'goal': '核对原amount合计',
                'expected_output': '原始数值合计', 'evidence_requirements': ['原同范围数值'],
                'dataset_inputs': ['orders'], 'combination_mode': 'independent',
                'required_evidence_step_ids': [], 'required_deliveries': [{
                    'requirement_id': 'original_goal', 'kind': 'measurement', 'label': '原合计',
                    'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}}]}]}


@pytest.mark.parametrize('name', ['delivery_schema', 'analysis_plan_schema', 'analysis_plan_tool_schema'])
def test_cold_and_hot_public_structures_match_exact_original_builder_oracle(name):
    expected = _oracle()['canonical_sha256'][name]
    factory = getattr(plans, name)
    assert _digest(factory()) == expected
    assert _digest(factory()) == expected


def test_tool_factoring_and_caller_mutation_cannot_pollute_host_templates():
    expected = _oracle()['canonical_sha256']
    tool = plans.analysis_plan_tool_schema()
    tool['properties']['method_plan']['items']['properties'].clear()
    delivery = plans.delivery_schema()
    delivery['oneOf'].clear()
    public = plans.analysis_plan_schema()
    public['properties']['method_plan']['items']['properties']['required_deliveries']['items'].clear()
    assert _digest(plans.analysis_plan_schema()) == expected['analysis_plan_schema']
    assert _digest(plans.delivery_schema()) == expected['delivery_schema']
    assert _digest(plans.analysis_plan_tool_schema()) == expected['analysis_plan_tool_schema']
    # Tool schema generation precedes actual host validation, not just another
    # dictionary read. All fresh input checks remain active below.
    assert plans.validate_analysis_plan_contract(_plan()).ok
    bad = _plan()
    bad['method_plan'][0]['required_deliveries'][0]['scope']['quantity'] = 'invented_quantity'
    result = plans.validate_analysis_plan_contract(bad)
    assert not result.ok and result.error_type == 'invalid_required_delivery'


def test_structure_builds_once_while_each_changed_input_is_still_checked(monkeypatch, tmp_path):
    actual_delivery, actual_plan = plans._build_delivery_schema, plans._analysis_plan_schema
    calls = {'delivery': 0, 'plan': 0}

    def delivery():
        calls['delivery'] += 1
        return actual_delivery()

    def plan(declarations):
        calls['plan'] += 1
        return actual_plan(declarations)

    # The construction identity is part of the key. These are original calls
    # with counters, never supplied passing validators or cached verdicts.
    monkeypatch.setattr(plans, '_build_delivery_schema', delivery)
    monkeypatch.setattr(plans, '_analysis_plan_schema', plan)
    for _ in range(6):
        assert plans.validate_analysis_plan_contract(_plan()).ok
    assert calls == {'delivery': 1, 'plan': 1}
    original = _plan()
    assert plans.validate_analysis_plan_contract(deepcopy(original)).ok
    absent = plans.validate_analysis_plan_contract(deepcopy(original), dataset_contracts=[])
    assert not absent.ok and absent.error_type == 'missing_dataset_contract'
    revision = plans.validate_analysis_plan_contract(deepcopy(original), requirement_revision=1)
    assert not revision.ok and revision.error_type == 'requirement_revision'
    assert revision.fault_scope == 'turn' and revision.recoverability == 'stop'
    bad = deepcopy(original)
    bad['method_plan'][0]['required_deliveries'][0]['scope']['quantity'] = 'invented_quantity'
    result = plans.validate_analysis_plan_contract(bad)
    assert not result.ok and result.error_type == 'invalid_required_delivery'
    assert plans.validate_analysis_plan_contract(deepcopy(original)).ok
    assert original == _plan() and calls == {'delivery': 1, 'plan': 1}
    (tmp_path / 'structure-construction-counts.json').write_text(json.dumps({
        'calls': calls, 'repeated_host_validations': 6,
        'fresh_changed_input_checks': ['missing_dataset_contract', 'requirement_revision', 'invalid_required_delivery'],
        'whole_suite_speed_claim': False}, indent=2), encoding='utf-8')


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


def test_same_plan_declaration_is_shape_checked_once_while_public_input_stays_checked(monkeypatch):
    from jsonschema import Draft7Validator
    from data_agent.agent.publication.contracts import ContractError
    schema = plans._structure_schemas(plans._structure_schema_key())[0]
    original = Draft7Validator.iter_errors
    calls = []
    def observed(self, instance, *args, **kwargs):
        if self.schema is schema:
            calls.append(deepcopy(instance))
        yield from original(self, instance, *args, **kwargs)
    monkeypatch.setattr(Draft7Validator, 'iter_errors', observed)
    candidate = _plan()
    expected = deepcopy(candidate['method_plan'][0]['required_deliveries'][0])
    result = plans.validate_analysis_plan_contract(candidate)
    assert result.ok and calls == [expected]
    normalized = result.plan['method_plan'][0]['required_deliveries'][0]
    calls.clear()
    assert plans.normalize_delivery(deepcopy(expected)) == normalized
    assert calls == [expected]
    bad = deepcopy(expected)
    bad['scope']['quantity'] = 'invented_quantity'
    calls.clear()
    with pytest.raises(ContractError) as rejected:
        plans.normalize_delivery(bad)
    assert rejected.value.code == 'invalid_required_delivery' and calls == [bad]
    invalid_plan = _plan()
    invalid_plan['method_plan'][0]['required_deliveries'][0] = bad
    calls.clear()
    rejected_plan = plans.validate_analysis_plan_contract(invalid_plan)
    assert not rejected_plan.ok and rejected_plan.error_type == 'invalid_required_delivery'
    assert calls == [bad]
    assert candidate == _plan()
