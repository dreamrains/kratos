"""Paired original-literal witnesses for the bounded arithmetic owner.

The M02 values/spelling are from the sealed 0027 review input, not its issue
summary. These component assertions do not substitute for semantic/full-chain
acceptance or make the historical timed-out review a successful response.
"""
from copy import deepcopy
from decimal import Decimal

import pytest

from data_agent.agent.publication.answer_expressions import evaluate
from data_agent.agent.publication.answer_references import (
    build_reference_catalog, compile_runs, public_reference_catalog, quantity_run_schema,
    selected_inline_claim_refs, validate_host_bindings, verify_literal,
)
from tests.support.publication_runtime import resolve_reference
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.numeric_literals import literal_spec, literal_value_for_unit, numeric_atoms


def current():
    scope = {'dataset': 'M02-retention', 'population': '当前回执读取范围', 'time_scope': 'D1-D7'}
    limits = ['拟合只描述当前观测范围，不支持外推或因果解释。', '无留出、回测或外部验证。']
    series = {'id': 'series', 'label': '原七点', 'unit': None, 'scope': scope,
              'limitations': limits, 'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'series'}},
              'value': [{'x': i + 1, 'y': value} for i, value in enumerate([.55, .42, .31, .24, .18, .13, .10])]}
    fit = {'id': 'fit', 'label': '原拟合结果', 'unit': None, 'scope': scope, 'limitations': limits,
           'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'fit'}}, 'value': [
               {'family': 'exponential', 'formula': 'y = a*exp(b*x)',
                'parameters': {'a': .73892193, 'b': -.28583215}, 'sse': .0000851166, 'r_squared': .99946726},
               {'family': 'power', 'formula': 'y = a*x^b',
                'parameters': {'a': .67600697, 'b': -.86571711}, 'r_squared': .85626503}]}
    scenario = {'id': 'scenario', 'label': '原未验证情景', 'unit': None, 'scope': scope, 'limitations': limits,
        'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'scenario'}}, 'value': [
            {'family': 'exponential', 'x': 30, 'value': .00013948862428458315, 'status': 'unvalidated', 'validation': 'none'},
            {'family': 'logarithmic', 'x': 30, 'value': -.24328844510323921, 'status': 'unvalidated', 'validation': 'none'},
            {'family': 'power', 'x': 30, 'value': .035578040898552994, 'status': 'unvalidated', 'validation': 'none'}]}
    requirement = {'id': 'r', 'source_turn': 'original', 'source_request': '计算D1到D7；D30可以保持未知。',
                   'claim_ids': [], 'context_claim_ids': ['series', 'fit', 'scenario'], 'withdrawn': False}
    request = {'claims': [series, fit, scenario], 'requirements': [requirement]}
    catalog = build_reference_catalog(request['claims'], requirements=request['requirements'])
    return request, catalog


def reference(catalog, claim_id, path):
    return {'ref': next(ref for ref, row in catalog.items()
                        if row['kind'] == 'quantity' and row['claim_id'] == claim_id and row['path'] == path)}


def expression(op, *inputs):
    return {'op': op, 'inputs': list(inputs)}


def test_original_unicode_sse_is_one_atom_and_binary_minus_is_not_a_negative_operand():
    text = 'SSE=8.51e−05；y=0.56522−0.23771·ln(x)；b=−0.2858；1−.10/.55。'
    atoms = numeric_atoms(text)
    assert [atom['literal'] for atom in atoms] == ['8.51e−05', '0.56522', '0.23771', '−0.2858', '1', '.10', '.55']
    assert atoms[0]['number'] == '8.51e-05'
    for atom in atoms:
        assert text[atom['source']['start']:atom['source']['end']] == atom['literal']
    assert literal_spec('8.51e−05')['rounding_quantum'] == Decimal('1e-7')
    assert literal_spec('8.51e5')['rounding_quantum'] == Decimal('1e3')
    assert literal_spec('−45 个百分点')['unit'] == 'percentage_points'
    assert numeric_atoms('x=−2; y=2*-3; z=2+3')[1]['literal'] == '2'


@pytest.mark.parametrize('text,literal,value,unit',[
    ('The margin is -5%','-5%',-5,'percent'),
    ('The margin is: -5%','-5%',-5,'percent'),
    ('利润率为-5%','-5%',-5,'percent'),
    ('The margin is -5 percent','-5 percent',-5,'percent'),
    ('The change is -5 percentage points','-5 percentage points',-5,'percentage_points'),
    ('The change is −5 percentage point','−5 percentage point',-5,'percentage_points'),
    ('变化为-5个百分点','-5个百分点',-5,'percentage_points'),
    ('Total: 1,234.56','1,234.56',1234.56,'raw'),
    ('Total: -1,234.56','-1,234.56',-1234.56,'raw'),
])
def test_full_signed_unit_lexemes_bind_exact_original_values(text,literal,value,unit):
    from data_agent.agent.publication.answer_references import compile_literal_references
    atom,=numeric_atoms(text)
    assert atom['literal']==literal and atom['unit']==unit
    start=text.index(literal); end=start+len(literal)
    assert atom['source']=={'start':start,'end':end}
    assert literal_spec(literal)['value']==Decimal(str(value))
    claim={'id':'original','label':'Original measurement','value':value,
        'unit':None if unit=='raw' else unit,'scope':{'dataset':'original'},
        'limitations':[],'target':{'tool':'describe_dataset'}}
    catalog=build_reference_catalog([claim]); key=next(k for k,row in catalog.items() if row['kind']=='quantity')
    compiled=compile_literal_references(text,[{'start':start,'end':end,'value':{'ref':key}}],catalog)
    assert compiled['text']==text and compiled['host_bindings'][0]['literal']==literal
    wrong=dict(claim,value=-value)
    changed=build_reference_catalog([wrong]); changed_key=next(k for k,row in changed.items() if row['kind']=='quantity')
    with pytest.raises(ContractError):
        compile_literal_references(text,[{'start':start,'end':end,'value':{'ref':changed_key}}],changed)
    if unit!='raw':
        wrong_unit=dict(claim,unit='percentage_points' if unit=='percent' else 'percent')
        changed=build_reference_catalog([wrong_unit]); changed_key=next(k for k,row in changed.items() if row['kind']=='quantity')
        with pytest.raises(ContractError):
            compile_literal_references(text,[{'start':start,'end':end,'value':{'ref':changed_key}}],changed)


@pytest.mark.parametrize('literal',['1,23','12,34.56','0,123','1.234,56','5 percentage','5 percentage_points','5 percentile'])
def test_ambiguous_or_unknown_quantity_spelling_is_one_unassessed_token(literal):
    atom,=numeric_atoms('Value: '+literal)
    assert atom['literal']==literal
    assert atom['number'] is None and atom['parse_error']=='answer_reference_literal'
    with pytest.raises(ContractError): literal_spec(literal)


@pytest.mark.parametrize('literal', ['NaN', 'Infinity', '8.51e−', '1e1001', '1e' + '9' * 100, '1' * 257])
def test_malformed_or_unbounded_literal_is_not_normalized_into_a_valid_quantity(literal):
    with pytest.raises(ContractError):
        literal_spec(literal)


def test_scanner_cannot_silently_truncate_a_broken_scientific_exponent():
    atoms = numeric_atoms('SSE=8.51e−，不能把它当作8.51。')
    assert atoms[0]['literal'] == '8.51e−'
    assert atoms[0]['number'] is None and atoms[0]['parse_error']
    with pytest.raises(ContractError):
        literal_spec(atoms[0]['literal'])
    _, catalog = current()
    with pytest.raises(ContractError):
        verify_literal(reference(catalog, 'fit', [0, 'sse']), catalog, atoms[0]['literal'])


def test_known_rule_unit_conversion_does_not_authorize_unknown_source_percentages():
    atom, = numeric_atoms('5%')
    assert literal_value_for_unit(atom, 'alpha') == Decimal('.05')
    assert literal_value_for_unit(atom, 'percent') == Decimal('5')
    for unit in (None, 'records', 'distinct_groups', 'days'):
        with pytest.raises(ContractError):
            literal_value_for_unit(atom, unit)
    points, = numeric_atoms('2 个百分点')
    assert literal_value_for_unit(points, 'percentage_points') == Decimal('2')
    with pytest.raises(ContractError):
        literal_value_for_unit(points, 'alpha')
    forged = dict(atom, number='0.05')
    with pytest.raises(ContractError):
        literal_value_for_unit(forged, 'alpha')


def test_original_sse_and_r_squared_use_body_quantum_and_reject_real_wrong_rounding():
    request, catalog = current()
    sse = reference(catalog, 'fit', [0, 'sse'])
    for spelling in ('8.51e−05', '8.51e-05', '0.0000851'):
        binding = verify_literal(sse, catalog, spelling)
        assert binding['literal'] == spelling
        part = {'kind': 'text', 'part_id': 'p', 'purpose': 'interpretation', 'text': spelling,
                'claim_refs': ['fit'], 'requirement_ids': ['r'], 'host_bindings': [binding]}
        assert validate_host_bindings(request, part) == [binding]
    r2 = reference(catalog, 'fit', [1, 'r_squared'])
    assert verify_literal(r2, catalog, '0.85627')['proof']['value'] == .85626503
    for wrong in ('0.85626', '0.856270001'):
        with pytest.raises(ContractError):
            verify_literal(r2, catalog, wrong)
    large = {'id': 'large', 'label': '原值', 'value': 851166, 'unit': None, 'scope': {}, 'target': {}}
    larger = build_reference_catalog([large])
    assert verify_literal(reference(larger, 'large', []), larger, '8.51e5')['literal'] == '8.51e5'


def test_original_exp_parameter_role_supports_model_step_only_and_fake_b_does_not():
    request, catalog = current()
    rate = reference(catalog, 'fit', [0, 'parameters', 'b'])
    run = {'expression': expression('exp', rate)}
    binding = verify_literal(run, catalog, '0.7514')
    proof = binding['proof']
    assert proof['source_roles'][0]['kind'] == 'exponential_rate_parameter'
    assert proof['source_roles'][0]['x_coordinate'] == 'original_fit_coordinate'
    assert proof['authority'] == 'current_arithmetic_only'
    assert proof['method_limits'] == [request['claims'][1]['limitations']]
    assert selected_inline_claim_refs([binding]) == []
    wrong = deepcopy(request['claims'][1])
    wrong['value'][0]['formula'] = 'unrelated formula with parameter b'
    bad_catalog = build_reference_catalog([wrong])
    with pytest.raises(ContractError):
        verify_literal({'expression': expression('exp', reference(bad_catalog, 'fit', [0, 'parameters', 'b']))}, bad_catalog, '0.7514')
    with pytest.raises(ContractError):
        verify_literal({'expression': expression('exp', reference(catalog, 'series', [0, 'y']))}, catalog, '1.7333')


def test_positive_decline_and_abs_keep_order_and_do_not_turn_wrong_d1_d7_into_25_percent():
    _, catalog = current()
    change = expression('percent_change', reference(catalog, 'series', [0, 'y']), reference(catalog, 'series', [6, 'y']))
    decrease = {'expression': expression('negate', change)}
    binding = verify_literal(decrease, catalog, '81.8%')
    assert Decimal(binding['proof']['exact_result']) > 81
    assert binding['proof']['bindings'][0]['value'] == .55
    assert binding['proof']['bindings'][1]['value'] == .10
    assert selected_inline_claim_refs([binding]) == []
    with pytest.raises(ContractError):
        verify_literal(decrease, catalog, '25%')
    reverse = expression('percent_change', reference(catalog, 'series', [6, 'y']), reference(catalog, 'series', [0, 'y']))
    magnitude = verify_literal({'expression': expression('abs', reverse)}, catalog, '450%')
    # This is magnitude evidence, not a semantic proof that the series fell.
    assert magnitude['proof']['expression']['op'] == 'abs'
    assert magnitude['proof']['authority'] == 'current_arithmetic_only'


def test_scenario_ratio_ge250_is_not_equality_or_prediction_validation():
    _, catalog = current()
    ratio = expression('ratio', reference(catalog, 'scenario', [2, 'value']), reference(catalog, 'scenario', [0, 'value']))
    run = {'expression': ratio, 'assertion': {'relation': 'ge'}}
    binding = verify_literal(run, catalog, '250')
    assert binding['proof']['relation_holds'] and not binding['proof']['literal_equal']
    assert binding['proof']['body_bound'] == '250'
    assert Decimal(binding['proof']['exact_result']) > 255
    assert binding['proof']['scenario_is_observed'] is False
    assert all(role['validation'] == 'none' for role in binding['proof']['source_roles'])
    assert selected_inline_claim_refs([binding]) == []
    with pytest.raises(ContractError):
        verify_literal(run, catalog, '256')
    with pytest.raises(ContractError):
        verify_literal({'expression': ratio}, catalog, '250')
    assert verify_literal({'expression': ratio}, catalog, '255')['proof']['literal_equal']


def test_unknown_unit_cannot_become_percent_but_exact_hypothesis_stays_hypothetical():
    _, catalog = current()
    value = reference(catalog, 'series', [0, 'y'])
    with pytest.raises(ContractError):
        verify_literal(value, catalog, '55%')
    converted = {'expression': expression('percentage_display', value)}
    with pytest.raises(ContractError):
        verify_literal(converted, catalog, '55%')
    hypothetical = dict(converted, asserted_as='hypothetical', scale_binding='assume_fraction', assumption='若原量为比例')
    proof = verify_literal(hypothetical, catalog, '55%', context_text='若原量为比例，示例为55%。')['proof']
    assert proof['authority'] == 'hypothetical_only' and not proof['actual_scale_verified']
    with pytest.raises(ContractError):
        verify_literal(hypothetical, catalog, '55%', context_text='这里没有那个假设，55%。')


@pytest.mark.parametrize('fault', ['foreign', 'same_value_foreign_source', 'arity', 'depth', 'constant', 'zero_division'])
def test_expression_boundaries_never_search_for_an_alternative_source(fault):
    request, catalog = current()
    a = reference(catalog, 'series', [0, 'y'])
    tree = expression('ratio', a, reference(catalog, 'series', [6, 'y']))
    if fault == 'foreign':
        tree['inputs'][0] = {'ref': 'q_foreign'}
    elif fault == 'same_value_foreign_source':
        other = deepcopy(request['claims'][0]); other['id'] = 'foreign'; other['scope']['dataset'] = 'different source'
        catalog = build_reference_catalog([*request['claims'], other])
        tree['inputs'][0] = reference(catalog, 'foreign', [0, 'y'])
    elif fault == 'arity':
        tree['inputs'].pop()
    elif fault == 'depth':
        for _ in range(4):
            tree = expression('negate', tree)
    elif fault == 'constant':
        tree['inputs'][0] = {'value': .55}
    elif fault == 'zero_division':
        tree['inputs'][1] = expression('difference', a, a)
    with pytest.raises(ContractError):
        evaluate(tree, catalog)


def test_true_and_false_strict_boundaries_do_not_use_rounded_values():
    _, catalog = current()
    # A direct expression leaf still supplies no formal product selection.
    value = reference(catalog, 'series', [0, 'y'])
    for relation in ('ge', 'le'):
        proof = verify_literal({'expression': value, 'assertion': {'relation': relation}}, catalog, '.55')
        assert proof['proof']['relation_holds'] and selected_inline_claim_refs([proof]) == []
    for relation in ('gt', 'lt'):
        with pytest.raises(ContractError):
            verify_literal({'expression': value, 'assertion': {'relation': relation}}, catalog, '.55')


def test_exp_resource_bound_is_explicit_and_never_returns_infinity_or_zero():
    claim = {'id': 'dimensionless', 'label': '原无量纲值', 'value': 701, 'unit': 'dimensionless',
             'scope': {}, 'target': {}}
    catalog = build_reference_catalog([claim])
    with pytest.raises(ContractError, match='指数输入'):
        evaluate(expression('exp', reference(catalog, 'dimensionless', [])), catalog)
    claim['value'] = -701
    catalog = build_reference_catalog([claim])
    with pytest.raises(ContractError, match='指数输入'):
        evaluate(expression('exp', reference(catalog, 'dimensionless', [])), catalog)


def test_new_professional_handles_cannot_render_as_numbers_and_remain_source_bound():
    record = {'aggregation': {'operator': 'sum'}, 'observation': {
        'period_a': {'effective_rows': 1}, 'period_b': {'effective_rows': 2}}, 'period_a': 10, 'period_b': 20}
    claim = {'id': 'window', 'label': '原两期比较', 'value': {'amount': record}, 'unit': None,
             'scope': {'dataset': 'same'}, 'target': {'tool': 'compare_periods', 'business_product': {'kind': 'table'}}}
    requirement = {'id': 'r', 'source_turn': 'msg', 'source_request': '已确认参数',
                   'necessary_scope': {'results': [{'scope': {'parameters': {'minimum': 7, 'range': [2, 3]}}}]}}
    catalog = build_reference_catalog([claim], requirements=[requirement])
    window, = [key for key, row in catalog.items() if row['kind'] == 'window_record']
    scope = next(key for key, row in catalog.items() if row['kind'] == 'confirmed_scope' and row['value'] == 7)
    assert window.startswith('w_') and scope.startswith('k_')
    assert resolve_reference(catalog, window, kind='window_record')['path'] == ['amount']
    assert resolve_reference(catalog, scope, kind='confirmed_scope')['path'] == ['results', 0, 'scope', 'parameters', 'minimum']
    assert public_reference_catalog(catalog)[scope]['value'] == 7
    for handle in (scope, window):
        with pytest.raises(ContractError):
            compile_runs([{'ref': handle}], catalog)
        with pytest.raises(ContractError):
            verify_literal({'ref': handle}, catalog, '7')
    with pytest.raises(ContractError):
        resolve_reference(catalog, window, kind='quantity')


def test_free_intent_retires_display_and_string_input_protocol_without_rewriting_it():
    from jsonschema import Draft7Validator
    _, catalog = current()
    value = reference(catalog, 'series', [0, 'y'])
    schema = Draft7Validator(quantity_run_schema(catalog))
    assert schema.is_valid(value)
    assert not schema.is_valid(dict(value, display={'style': 'raw', 'decimals': 2}))
    legacy = {'expression': {'op': 'ratio', 'inputs': [value['ref'], value['ref']]},
              'display': {'style': 'raw', 'decimals': 2}}
    with pytest.raises(ContractError):
        verify_literal(legacy, catalog, '1.00')
