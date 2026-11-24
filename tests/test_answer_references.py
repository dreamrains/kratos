"""Bounded original-value witnesses for the single typed-reference compiler."""
from copy import deepcopy

import pytest

from data_agent.agent.publication.answer_references import (
    build_reference_catalog, compile_runs, literal_roles, part_reference_catalog,
    public_reference_catalog, selected_inline_claim_refs, slice_host_bindings,
    validate_host_bindings, verify_literal,
)
from data_agent.agent.publication.contracts import ContractError, digest


def execution_source(request, *, kind='claim'):
    from data_agent.agent.publication.contracts import encode
    product = request['claims'][1]
    return {'text':'# Alice 1000 😀 ``` <script>unsafe()</script>\nresult = 999\n',
        'origin':{'product_kind':kind,'product_ref':product['id'],
            'product_sha256':digest(encode(product)),'session_id':'s','receipt_id':'call_a',
            'method':'run_python','parameter_path':['code'],
            'execution_binding_ref':{'path':'tool_outputs/original.json','sha256':digest('dispatch')},
            'result_sha256':digest('actual result')}}


def test_archived_source_identity_numbers_do_not_become_measurement_operands():
    request,_=context()
    original=deepcopy(request['claims'][1])
    archived=deepcopy(original);archived['id']='archived_identity'
    archived['value']={'source':{'revision':999,'sheet_index':0}}
    archived['target']={'tool':'synthesize_time_series','parameters':{}}
    archived['basis_refs']=[{'result_path':['source_identities']}]
    catalog=build_reference_catalog([original,archived])
    assert not [row for row in catalog.values() if row.get('claim_id')==archived['id'] and row['kind']=='quantity']
    key,=[key for key,row in catalog.items() if row.get('claim_id')==original['id'] and row['kind']=='quantity' and row['path']==[]]
    assert '120' in compile_runs([{'ref':key}],catalog)['text']
    assert archived['value']=={'source':{'revision':999,'sheet_index':0}}


@pytest.mark.parametrize('kind',['claim','artifact','effect'])
def test_execution_text_is_a_source_only_literal_not_a_result_or_quantity(kind):
    from data_agent.agent.publication.answer_references import terminal_reference_catalog,reference_slots,resolve_run_slots,compile_literal_references
    from data_agent.agent.publication.live_review import analyze_literals
    from data_agent.agent.publication.review_sources import mechanical_source_refs
    request,part=context()
    source=execution_source(request,kind=kind)
    request['execution_texts']=[source]
    catalog=part_reference_catalog(request,part)
    key,= [key for key,row in catalog.items() if row['kind']=='execution_text']
    public=terminal_reference_catalog(catalog)
    slot=next(slot for slot,ref in reference_slots(public).items() if ref==key)
    assert slot.startswith('t') and 'text' not in public[key] and 'Alice' not in str(public)
    assert public[key]['source_product']=={'kind':kind,'ref':'total'}
    result=compile_runs([{'text':'😀 Exact recorded parameter:'},
        resolve_run_slots({'ref':slot},reference_slots(public))],catalog)
    assert source['text'] in result['text'] and '\n````\n' in result['text']
    assert result['claim_refs']==result['selected_claim_refs']==[]
    part.update(text=result['text'],host_bindings=result['host_bindings'])
    bindings,_,unbound=analyze_literals(request,part)
    assert unbound==[] and bindings[0]['proof']['origin']==source['origin']
    assert mechanical_source_refs(bindings)=={'claims':[],'requirements':[],'rules':[],
        'products':[{'kind':kind,'ref':'total'}]}
    span=bindings[0]['source']
    declared=compile_literal_references(part['text'],[dict(span,value={'ref':key})],catalog)
    assert declared['host_bindings']==bindings and declared['claim_refs']==[]
    outside=compile_runs([{'ref':key},{'text':' Actual measured result: 999.'}],catalog)
    _,_,unbound=analyze_literals(request,dict(part,text=outside['text'],host_bindings=outside['host_bindings']))
    assert [atom['literal'] for atom in unbound]==['999']
    for run in [{'ref':key,'decimals':0},{'ref':key,'display':{'style':'percent','decimals':0}},
                {'expression':{'op':'negate','inputs':[{'ref':key}]},'display':{'style':'raw','decimals':0}}]:
        with pytest.raises(ContractError):compile_runs([run],catalog)
    with pytest.raises(ContractError):verify_literal({'ref':key},catalog,'999')


@pytest.mark.parametrize('changed',['product_ref','receipt_id','session_id','method','parameter_path','execution_binding_ref','result_sha256','product_sha256'])
def test_execution_text_proof_never_borrows_equal_text_from_a_different_original(changed):
    request,part=context();source=execution_source(request)
    request['execution_texts']=[source]
    catalog=part_reference_catalog(request,part)
    key,=[key for key,row in catalog.items() if row['kind']=='execution_text']
    result=compile_runs([{'ref':key}],catalog)
    part.update(text=result['text'],host_bindings=result['host_bindings'])
    assert validate_host_bindings(request,part)
    source['origin'][changed]=(['other'] if changed=='parameter_path' else
        {'path':'tool_outputs/other.json','sha256':digest('other')} if changed=='execution_binding_ref' else 'other')
    with pytest.raises(ContractError):validate_host_bindings(request,part)


VALUES = [.55, .42, .31, .24, .18, .13, .10]  # Original M02 seven observations.
ORIGINAL = '计算D1至D7原值，D30可以保持未知。分析文件: M02-retention.csv。窗口2026-09-01至2026-09-07。'


def context():
    curve = {'id': 'curve', 'label': '原七点', 'value': [{'x': i + 1, 'y': v} for i, v in enumerate(VALUES)],
             'unit': None, 'scope': {'dataset': 'M02-retention', 'population': 'same seven', 'time_scope': 'D1-D7'},
             'limitations': ['未验证外推'],
             'target': {'tool': 'curve_fitting', 'business_product': {'kind': 'series'}},
             'basis': {'host_only_receipt_proof': 'never a model operand'}}
    total = {'id': 'total', 'label': '原12行合计', 'value': 120, 'unit': None,
             'scope': {'dataset': 'M01-sales'}, 'target': {'tool': 'describe_dataset'}}
    req = {'id': 'r', 'source_turn': 'msg', 'source_request': ORIGINAL,
           'claim_ids': ['curve', 'total'], 'context_claim_ids': ['curve', 'total']}
    request = {'claims': [curve, total], 'requirements': [req]}
    part = {'kind': 'text', 'part_id': 'p', 'purpose': 'interpretation',
            'text': '', 'claim_refs': ['curve', 'total'], 'requirement_ids': ['r']}
    return request, part


def ref(catalog, claim, path, kind='quantity'):
    return next(key for key, row in catalog.items()
                if row['kind'] == kind and row.get('claim_id') == claim and row.get('path') == path)


@pytest.mark.parametrize('expression',[False,True])
def test_current_quantity_membership_fences_direct_bindings_and_review_corrections(expression):
    request,part=context();catalog=build_reference_catalog(request['claims'],requirements=request['requirements'])
    allowed=ref(catalog,'curve',[0,'y']);forbidden=ref(catalog,'curve',[1,'y'])
    request['_quantity_refs']=[allowed]
    scoped=part_reference_catalog(request,part)
    assert allowed in scoped and forbidden not in scoped
    original=deepcopy(request['claims'])
    for selected,permitted in [(allowed,True),(forbidden,False)]:
        run=({'expression':{'op':'negate','inputs':[{'ref':selected}]},'display':{'style':'raw','decimals':2}}
            if expression else {'ref':selected})
        # A real binding compiled against the complete private parent cannot
        # acquire public membership merely because its number and SHA match.
        compiled=compile_runs([run],catalog)
        proposed=dict(part,text=compiled['text'],host_bindings=compiled['host_bindings'])
        if permitted:assert validate_host_bindings(request,proposed)==compiled['host_bindings']
        else:
            with pytest.raises(ContractError):validate_host_bindings(request,proposed)
            with pytest.raises(ContractError):compile_runs([run],scoped)
    assert request['claims']==original


def ratio(catalog):
    return {'expression': {'op': 'ratio', 'inputs': [{'ref': ref(catalog, 'curve', [6, 'y'])}, {'ref': ref(catalog, 'curve', [0, 'y'])}]},
            'display': {'style': 'percent', 'decimals': 1}}


def test_decimal_reference_uses_the_same_bounded_raw_format_and_exact_proof():
    request, part = context()
    catalog = part_reference_catalog(request, part)
    key = ref(catalog, 'curve', [0, 'y'])
    short = compile_runs([{'ref':key, 'decimals':3}],catalog)
    explicit = compile_runs([{'ref':key, 'display':{'style':'raw','decimals':3}}],catalog)
    assert short['text'] == explicit['text'] == '0.550'
    assert short['host_bindings'][0]['proof'] == explicit['host_bindings'][0]['proof']
    part.update(text=short['text'],host_bindings=short['host_bindings'])
    assert validate_host_bindings(request,part)
    changed = deepcopy(request)
    changed['claims'][0]['value'][0]['y'] = .42
    with pytest.raises(ContractError): validate_host_bindings(changed,part)


@pytest.mark.parametrize('run', [
    {'ref':'foreign','decimals':2}, {'ref':'q','decimals':True},
    {'ref':'q','decimals':9}, {'ref':'q','decimals':-1},
    {'ref':'q','decimals':2,'display':'raw'}, {'ref':'q','decimals':2,'text':'value'}])
def test_decimal_reference_never_repairs_foreign_or_conflicting_fields(run):
    request, part = context()
    catalog = part_reference_catalog(request,part)
    if run['ref']=='q': run=dict(run,ref=ref(catalog,'curve',[0,'y']))
    with pytest.raises(ContractError):compile_runs([run],catalog)


def test_original_m02_label_raw_value_ratio_and_free_text_share_one_compiler():
    request, part = context()
    catalog = part_reference_catalog(request, part)
    label = next(key for key, row in catalog.items() if row.get('text') == 'M02-retention.csv')
    original = deepcopy(catalog)
    compiled = compile_runs([
        {'text': '来源：'}, {'ref': label, 'display': 'label'}, {'text': '；D7原值为'},
        {'ref': ref(catalog, 'curve', [6, 'y']), 'display': {'style': 'raw', 'decimals': 2}},
        {'text': '；D7/D1约为'}, ratio(catalog), {'text': '。D30仍未知。'}], catalog)
    assert compiled['text'] == '来源：M02-retention.csv；D7原值为0.10；D7/D1约为18.2%。D30仍未知。'
    assert compiled['claim_refs'] == ['curve'] and compiled['selected_claim_refs'] == []
    assert catalog == original
    part.update(text=compiled['text'], host_bindings=compiled['host_bindings'])
    assert validate_host_bindings(request, part) == compiled['host_bindings']
    assert selected_inline_claim_refs(compiled['host_bindings']) == []
    free = compile_runs([{'text': compiled['text']}], catalog)
    assert free == {'text': compiled['text'], 'host_bindings': [], 'claim_refs': [], 'selected_claim_refs': []}
    assert verify_literal(ratio(catalog), catalog, '18.2％')['proof']['exact_result'].startswith('18.1818')


def test_only_whole_scalar_ref_selects_product_and_public_projection_has_same_handles():
    request, part = context()
    full = build_reference_catalog(request['claims'], {'product_0': {'kind': 'claim', 'ref': 'total'}}, request['requirements'])
    public_claims = [{k: v for k, v in c.items() if k != 'basis'} for c in reversed(request['claims'])]
    public = build_reference_catalog(public_claims, requirements=request['requirements'])
    assert set(full) == set(public)
    assert all('_claim' not in entry and 'basis' not in entry for entry in public_reference_catalog(full).values())
    compiled = compile_runs([{'text': '合计'}, {'ref': ref(full, 'total', [])}], full)
    assert compiled['text'] == '合计120' and compiled['selected_claim_refs'] == ['total']
    part.update(text=compiled['text'], host_bindings=compiled['host_bindings'])
    checked = validate_host_bindings({'claims': public_claims, 'requirements': request['requirements']}, part)
    assert selected_inline_claim_refs(checked) == ['total']


@pytest.mark.parametrize('free_literal', ['120.0', '+120', '120'])
def test_free_scalar_binding_rechecks_exact_original_spelling(free_literal):
    request, part = context()
    catalog = part_reference_catalog(request, part)
    run = {'ref': ref(catalog, 'total', [])}
    binding = verify_literal(run, catalog, free_literal)
    assert binding['literal'] == free_literal
    part.update(text=free_literal, host_bindings=[binding])
    assert validate_host_bindings(request, part) == [binding]
    assert selected_inline_claim_refs(part['host_bindings']) == ['total']


def test_free_and_generated_rounded_whole_scalar_keep_the_same_selection_authority():
    request, part = context()
    request['claims'][1]['value'] = 2.272727272727273
    catalog = part_reference_catalog(request, part)
    key = ref(catalog, 'total', [])
    compiled = compile_runs([{'ref': key, 'display': {'style': 'raw', 'decimals': 2}}], catalog)
    assert compiled['text'] == '2.27'
    free = verify_literal({'ref': key}, catalog, '2.27')
    assert free['proof'] == compiled['host_bindings'][0]['proof']
    assert selected_inline_claim_refs([free]) == selected_inline_claim_refs(compiled['host_bindings']) == ['total']
    assert free['proof']['value'] == 2.272727272727273
    part.update(text='2.27', host_bindings=[free])
    assert validate_host_bindings(request, part) == [free]
    with pytest.raises(ContractError):
        verify_literal({'ref': key}, catalog, '2.28')


def test_free_ratio_binding_keeps_unicode_percent_but_rejects_wrong_precision_or_unit():
    request, part = context()
    catalog = part_reference_catalog(request, part)
    run = ratio(catalog)
    binding = verify_literal(run, catalog, '18.2％')
    part.update(text='18.2％', host_bindings=[binding])
    assert validate_host_bindings(request, part) == [binding]
    for wrong in ('18.20％', '18.2', '18.3％'):
        with pytest.raises(ContractError):
            verify_literal(run, catalog, wrong)


@pytest.mark.parametrize('fault', ['foreign', 'unknown_unit', 'arity', 'ordinary_arithmetic', 'wrong_value'])
def test_nearby_reference_misuses_do_not_gain_proof(fault):
    request, part = context()
    catalog = part_reference_catalog(request, part)
    run = ratio(catalog)
    if fault == 'foreign': run['expression']['inputs'][0] = {'ref': 'q_foreign'}
    elif fault == 'unknown_unit':
        run = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': ref(catalog, 'curve', [0, 'y'])}]},
               'display': {'style': 'percent', 'decimals': 0}}
    elif fault == 'arity': run['expression']['inputs'].pop()
    elif fault == 'ordinary_arithmetic': run['expression']['inputs'] = [{'ref': ref(catalog, 'total', [])}] * 2
    with pytest.raises(ContractError):
        if fault == 'wrong_value': verify_literal(run, catalog, '19.2%')
        else: compile_runs([run], catalog)


@pytest.mark.parametrize('fault', ['stale', 'literal', 'proof', 'overlap'])
def test_current_allowed_claims_and_exact_spans_revalidate_host_bindings(fault):
    request, part = context()
    catalog = part_reference_catalog(request, part)
    compiled = compile_runs([{'ref': ref(catalog, 'total', [])}], catalog)
    part.update(text=compiled['text'], host_bindings=deepcopy(compiled['host_bindings']))
    if fault == 'stale': request['claims'][1]['value'] = 121
    elif fault == 'literal': part['text'] = '121'
    elif fault == 'proof': part['host_bindings'][0]['proof']['value'] = 121
    elif fault == 'overlap': part['host_bindings'].append(deepcopy(part['host_bindings'][0]))
    with pytest.raises(ContractError): validate_host_bindings(request, part)


def test_label_bindings_keep_only_the_verified_origins_offered_to_the_author():
    request, part = context()
    total = request['claims'][1]
    total['scope']['time_scope'] = '2026-09-01至2026-09-12'
    total['basis_refs'] = [{'data_identities': {'M01-sales': {'version_id': 'dv_sealed'}}}]
    offered = build_reference_catalog([total], requirements=request['requirements'])
    labels = [key for key, row in offered.items() if row.get('text') in {
        'M01-sales', 'dv_sealed', '2026-09-12'}]
    assert len(labels) == 3
    runs = [item for key in labels for item in ({'ref': key}, {'text': ' '})]
    compiled = compile_runs(runs, offered)
    request['claims'].append(dict(deepcopy(total), id='other_current_metric', value=12))
    part.update(text=compiled['text'], host_bindings=compiled['host_bindings'])
    assert all(binding['proof']['source_claim_refs'] == ['total'] for binding in validate_host_bindings(request, part))

    for wrong in ('foreign_claim', 'curve'):
        changed = deepcopy(part)
        changed['host_bindings'][0]['proof']['source_claim_refs'] = [wrong]
        with pytest.raises(ContractError, match='宿主绑定与当前真实引用'):
            validate_host_bindings(request, changed)


def test_hypothetical_scale_keeps_exact_assumption_and_never_becomes_factual():
    request, part = context()
    catalog = part_reference_catalog(request, part)
    assumption = '仅作假设：若源值采用0—1比例尺度'
    run = {'expression': {'op': 'percentage_display', 'inputs': [{'ref': ref(catalog, 'curve', [0, 'y'])}]},
           'display': {'style': 'percent', 'decimals': 0}, 'asserted_as': 'hypothetical',
           'scale_binding': 'assume_fraction', 'assumption': assumption}
    compiled = compile_runs([{'text': assumption + '，示例为'}, run, {'text': '，并未确认实际单位。'}], catalog)
    assert '55%' in compiled['text']
    assert compiled['host_bindings'][0]['proof']['authority'] == 'hypothetical_only'
    part.update(text=compiled['text'], host_bindings=compiled['host_bindings'])
    assert validate_host_bindings(request, part)
    assert verify_literal(run, catalog, '55%', context_text=compiled['text'])['proof']['status'] == 'illustrative'
    with pytest.raises(ContractError): compile_runs([run], catalog)
    wrong = deepcopy(run)
    wrong['asserted_as'] = 'factual'
    with pytest.raises(ContractError): compile_runs([{'text': assumption}, wrong], catalog)


def test_public_display_capabilities_come_from_the_same_current_scale_owner():
    from data_agent.agent.publication.answer_references import public_reference_catalog
    request, part = context()
    catalog = part_reference_catalog(request, part)
    key = ref(catalog, 'curve', [0, 'y'])
    public = public_reference_catalog(catalog)[key]
    assert public['display_styles'] == ['raw']
    assert 'ratio' in public['expression_operations']
    assert 'percentage_display' not in public['expression_operations']
    assert public['hypothetical_scales'] == ['assume_fraction', 'assume_percentage_points']
    request['claims'][0]['target']['curve_scale_binding'] = {'unit': 'proportion'}
    catalog = part_reference_catalog(request, part)
    key = ref(catalog, 'curve', [0, 'y'])
    public = public_reference_catalog(catalog)[key]
    assert public['display_styles'] == ['raw', 'percent']
    assert 'percentage_display' in public['expression_operations']
    assert compile_runs([{'ref': key, 'display': {'style': 'percent', 'decimals': 0}}], catalog)['text'] == '55%'


def test_whole_labels_dates_and_syntax_roles_do_not_certify_measurements():
    request, part = context()
    part['text'] = '1. 方法：数据 M02-retention.csv，窗口2026-09-01。\n2. D30仍未知，提升40%没有依据。'
    roles = literal_roles(request, part)
    assert any(r['literal'] == 'M02-retention.csv' and r['kind'] == 'identifier' for r in roles)
    assert any(r['literal'] == '2026-09-01' and r['kind'] == 'date' for r in roles)
    assert [r['literal'] for r in roles if r['kind'] == 'list_marker'] == ['1', '2']
    assert any(r['literal'] == 'D30' and r['kind'] == 'coordinate_label' for r in roles)
    forty = part['text'].index('40%')
    assert not any(r['source']['start'] <= forty < r['source']['end'] for r in roles)
    part['text'] = '方法：M02-foreign.csv。'
    assert not literal_roles(request, part)


def test_reference_slicing_keeps_identity_and_rejects_partial_quantity():
    request, part = context()
    catalog = part_reference_catalog(request, part)
    compiled = compile_runs([{'text': 'A。合计'}, {'ref': ref(catalog, 'total', [])}, {'text': '。B。'}], catalog)
    start, end = 2, len(compiled['text']) - 2
    sliced = slice_host_bindings(compiled['text'], compiled['host_bindings'], start, end)
    part.update(text=compiled['text'][start:end], host_bindings=sliced)
    assert validate_host_bindings(request, part) == sliced
    assert sliced[0]['text_sha256'] == digest(part['text'])
    span = compiled['host_bindings'][0]['source']
    with pytest.raises(ContractError):
        slice_host_bindings(compiled['text'], compiled['host_bindings'], span['start'] + 1, span['end'])


@pytest.mark.parametrize('value', [float('nan'), float('inf'), float('-inf')])
def test_nonfinite_products_never_enter_numeric_reference_catalog(value):
    request, _ = context()
    request['claims'][1]['value'] = value
    with pytest.raises(ContractError): build_reference_catalog(request['claims'])


@pytest.mark.parametrize('selection',['y','coordinate','expression'])
def test_curve_quantity_source_does_not_publish_sibling_point_members(selection):
    import json
    from data_agent.agent.publication.answer_source import build_view
    from data_agent.agent.publication.contracts import encode
    from data_agent.agent.publication.answer_references import compile_literal_references
    request,part=context()
    curve=request['claims'][0]
    for point in curve['value']:
        point.update(weight_sum=1000,n_observed=2,n_excluded_immature=1,private_note='PRIVATE_POINT_Alice')
    catalog=part_reference_catalog(request,part)
    assert all(row['coordinate'] is None or set(row['coordinate'])=={'x'} for row in catalog.values()
        if row['kind'] in {'quantity','coordinate'})
    q=ref(catalog,'curve',[6,'y'])
    run=({'ref':q} if selection=='y' else {'ref':ref(catalog,'curve',[6,'y'],'coordinate'),'display':'coordinate'}
         if selection=='coordinate' else ratio(catalog))
    compiled=compile_runs([run],catalog)
    part.update(text=compiled['text'],host_bindings=compiled['host_bindings'])
    assert validate_host_bindings(request,part)
    if selection=='y':
        assert compiled['host_bindings'][0]['proof']['coordinate'] is None
        bound=compile_literal_references(compiled['text'],[{'start':0,'end':len(compiled['text']),'value':{'ref':q}}],catalog)
        assert bound['host_bindings']==compiled['host_bindings']
    proof=compiled['host_bindings'][0]['proof']
    assert 'PRIVATE_POINT_Alice' not in encode(proof) and 'weight_sum' not in encode(proof)
    answer={'answer_id':'unit_exact_quote','content_sha256':digest(compiled['text']),'body':compiled['text'],
        'source_snapshot':{'claims':[curve],'artifacts':[],'effects':[]},
        'requirement_outcomes':[], 'render_trace':[{'kind':'text','part_id':'quote','disposition':'accepted',
            'start':0,'end':len(compiled['text']),'rendered_text':compiled['text'],
            'claim_refs':compiled['claim_refs'],'host_bindings':compiled['host_bindings']}]}
    public,selected=build_view(answer,'turn')
    assert public['body']==compiled['text'] and public['claims']==[]
    assert 'PRIVATE_POINT_Alice' not in encode(public) and 'weight_sum' not in encode(public) and 'n_excluded_immature' not in encode(public)
    assert {row['kind'] for row in selected.values()}==({'coordinate'} if selection=='coordinate' else {'quantity'})
    if selection!='coordinate':assert all(row.get('coordinate') is None for row in selected.values())
    else:assert all(row['value']==7 and row['coordinate']=={'x':7} for row in selected.values())
    # The complete input evidence, including private sibling values, is intact.
    assert all(point['weight_sum']==1000 and point['private_note']=='PRIVATE_POINT_Alice' for point in curve['value'])
    assert json.loads(encode(answer))['source_snapshot']['claims'][0]==curve
