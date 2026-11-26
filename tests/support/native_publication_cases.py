"""Shared authored obligations, operation effects, and receipt observations."""

import json



def _save_native_case_observation(tmp_path,loop,name,**observations):
    # Test-local raw observations, not a production cache or completion ledger.
    folder=tmp_path/'native_publication_observations';folder.mkdir(exist_ok=True)
    with (folder/(name+'.json')).open('x',encoding='utf-8') as stream:
        json.dump({'session_id':loop.session_id,**observations},stream,ensure_ascii=False,indent=2)
        stream.write('\n')


def _s1_register(loop, content, specs):
    # Unit method setup with independently authored obligations on a real root.
    from tests.support.publication_runtime import declare_review_original,native_operation_request
    # Persist only the previously explicit component read scope before reset.
    if loop.context.workspace_scope and loop.context.workspace_scope.phase=='execution':
        for name in loop.context.workspace.list_datasets():loop.context.workspace.persist_dataset(loop.session_id,name)
        loop.context.workspace.save_meta(loop.session_id)
    root=native_operation_request(loop,content,[])
    state=loop.context.analysis_state
    datasets=sorted({n for s in specs for n in s.get("scope",{}).get("datasets",[])})
    purposes=list(dict.fromkeys(s['kind'] for s in specs if s['kind'] in {'knowledge','interpretation','limitation','conditional_action'}))
    root['purposes']=purposes
    ids=[root['id']]
    declare_review_original(loop,original=content,proposals=specs)
    from tests.test_native_business_contracts import seed
    seed(loop,datasets)
    from tests.support.plan_inputs import declare_goal_deliveries
    declarations=declare_goal_deliveries(loop,[(ids[0],spec['kind'],spec.get('scope',{})) for spec in specs
        if spec['kind'] not in {'knowledge','interpretation','limitation','conditional_action'}])
    loop.context.turn_requirement_ids=ids
    loop._auto_save()
    return {'requirement_ids':ids,'deliveries':declarations,'original_text':content}


def _operation_spec(tool,args,datasets=()):
    return {"kind":"operation","scope":{"datasets":list(datasets),"operation":{"action":tool,"arguments":args}}} if datasets else {"kind":"operation","scope":{"operation":{"action":tool,"arguments":args}}}


def card_method_part(method_text):
    """Authored method constants use the existing illustration contract."""
    daily='日均付费金额=支付额/最大与最小支付日期相差天数加1（含首尾）'
    bands='金额区间分布=按[0,20)、[20,40)统计支付记录数'
    prefix,found,remainder=method_text.partition(daily)
    middle,found_bands,suffix=remainder.partition(bands)
    assert found==daily and found_bands==bands
    return {'purpose':'knowledge','runs':[
        {'text':prefix},
        {'example':{'label':'日均付费金额=','constants':{'inclusive':1},'runs':[
            {'text':'日均付费金额=支付额/最大与最小支付日期相差天数加'},
            {'constant':'inclusive'},{'text':'（含首尾）'}]}},
        {'text':middle},
        {'example':{'label':'金额区间分布=','constants':{'lower':0,'middle':20,'upper':40},'runs':[
            {'text':'金额区间分布=按['},{'constant':'lower'},{'text':','},{'constant':'middle'},
            {'text':')、['},{'constant':'middle'},{'text':','},{'constant':'upper'},{'text':')统计支付记录数'}]}},
        {'text':suffix}]}


def declared_product_ids(host, kind='claim'):
    """Exact products of independently authored duties, without host promotion."""
    selected = {ref for requirement in host['requirements']
                for origin in requirement.get('obligation_origins', ()) for ref in origin.get('products', ())}
    key = {'claim':'claims','artifact':'artifacts','effect':'effects'}[kind]
    return selected.intersection(product['id'] for product in host[key])


def declared_delivery_gaps(loop):
    """Inspect each original declaration's real gap before semantic review."""
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.deliveries import project_deliveries
    state = loop.context.analysis_state
    claims, artifacts, gaps, _, effects = collect_products(state, loop.session_id)
    _, projection = project_deliveries(state.answer_requirements, claims, artifacts,
        effects=effects, product_gaps=gaps, state=state)
    declarations = [origin['delivery'] for requirement in state.answer_requirements
                    if requirement.get('request_root') and requirement.get('lifecycle_status') == 'active'
                    for origin in requirement.get('request_obligations', ())]
    assert declarations, 'The test must predeclare its independent original duty.'
    return [projection[delivery['id']]['gap'] for delivery in declarations if projection[delivery['id']]['gap']]


def _exact_python_output_input(case):
    import pandas as pd
    from copy import deepcopy
    from tests.support.execution_authorization import business_scope as scope
    original = 'Execute the exact Python once and deliver its declared raw output if permitted. Keep the professional-method gap; do not publish unapproved prose or input metadata.'
    frame_data = pd.DataFrame({'when': pd.to_datetime(['2026-09-01T08:00:00', '2026-09-01T12:00:00', '2026-09-01T18:00:00']), 'amount': [10, 20, 20], 'secret': ['private-777', 'private-888', 'private-999']})
    inputs = {'python_clock': frame_data}
    window = {'period_a': '2026-09-01T08:00:00~2026-09-01T09:00:00', 'period_b': '2026-09-01T17:00:00~2026-09-01T18:00:00', 'filters': {'date_column': 'when'}}
    prose = 'PRIVATE_EXECUTION_Alice' if case == 'reject' else 'literal program output, no professional-method proof'
    two = case.startswith('two_sources')
    expected = {'sum': 330.0 if two else 30.0, 'note': prose}
    args = {'code': "df=get_dataset('python_clock'); result={'report':{'sum':float(df['amount'].sum()),'note':" + repr(prose) + '}}', 'purpose': 'original raw execution output', 'inputs': ['python_clock'], 'outputs': [{'key': 'report', 'kind': 'table'}]}
    if two:
        inputs['other_clock'] = pd.DataFrame({'when': pd.to_datetime(['2026-09-01T11:00:00', '2026-09-01T12:00:00']), 'orders': [100, 200], 'private': ['other-private-1', 'other-private-2']})
        args['inputs'].append('other_clock')
        args['code'] = "left=get_dataset('python_clock'); right=get_dataset('other_clock'); result={'report':{'sum':float(left['amount'].sum()+right['orders'].sum()),'note':" + repr(prose) + '}}'
    permission = scope(datasets=tuple(args['inputs']), operations=('python',))
    permission['sources'][0].update(fields=['amount'], row_scope=window)
    expected_input = {'fields': ['amount'], 'rows': 2, 'row_scopes': [{'date_column': 'when', 'ranges': [['2026-09-01T08:00:00', '2026-09-01T09:00:00'], ['2026-09-01T17:00:00', '2026-09-01T18:00:00']]}]}
    disclosed = deepcopy(window)
    if case == 'metadata_gap':
        disclosed = {'period_a': '2026-09-01T08:00:00~2026-09-01T08:00:00', 'period_b': '2026-09-01T18:00:00~2026-09-01T18:00:00', 'filters': {'date_column': 'when'}}
    if case == 'gap_in_clock':
        disclosed = {'start_date': '2026-09-01T00:00:00', 'end_date': '2026-09-01T00:00:01', 'filters': {'date_column': 'when'}}
    permission['output_limits'] = [{'source_ref': 'python_clock', 'fields': ['secret'] if case == 'wrong_field' else ['amount'], 'row_scope': disclosed, 'granularities': ['aggregate'] if case == 'aggregate_only' else ['records']}]
    if case in {'metadata', 'metadata_gap'}:
        permission['output_limits'][0].update(fields=['amount', 'when'], granularities=['records', 'metadata'])
    if two:
        other_window = {'start_date': '2026-09-01T11:00:00', 'end_date': '2026-09-01T12:00:00', 'filters': {'date_column': 'when'}}
        permission['sources'][1].update(fields=['orders'], row_scope=other_window)
        other_limit = deepcopy(other_window)
        if case == 'two_sources_limited':
            other_limit['end_date'] = '2026-09-01T11:00:00'
        permission['output_limits'].append({'source_ref': 'other_clock', 'fields': ['orders'], 'row_scope': other_limit, 'granularities': ['records']})
    return (original, inputs, prose, expected, args, expected_input, permission)


def _synthesis_original_inputs(case):
    import pandas as pd
    from copy import deepcopy
    from data_agent.agent.publication.contracts import encode
    from tests.support.execution_authorization import business_scope as scope
    inputs = {}
    timezone = '+08:00' if case == 'same_tz' else ''
    stamp = lambda day, hour: f'2026-10-{day:02d}T{hour:02d}:00:00' + timezone
    left = pd.DataFrame({'when': [stamp(1, 9), stamp(1, 10)], 'revenue': [10, 20], 'private': ['UNSELECTED_SOURCE_Alice'] * 2})
    right = pd.DataFrame({'when': [stamp(1, 11), stamp(1, 12)], 'orders': [100, 200]})
    a = {'start_date': stamp(1, 9), 'end_date': stamp(1, 10), 'filters': {'date_column': 'when'}}
    b = {'start_date': stamp(1, 11), 'end_date': stamp(1, 12), 'filters': {'date_column': 'when'}}
    expected = [{'date': stamp(1, 0), 'left': 30, 'right': 300}]
    if case in {'gaps', 'restricted_gap'}:
        left['when'] = [stamp(1, 9), stamp(3, 10)]
        right = right.iloc[:1].copy()
        right['when'] = [stamp(2, 11)]
        a = {'period_a': stamp(1, 9) + '~' + stamp(1, 9), 'period_b': stamp(3, 10) + '~' + stamp(3, 10), 'filters': {'date_column': 'when'}}
        b = {'start_date': stamp(2, 11), 'end_date': stamp(2, 11), 'filters': {'date_column': 'when'}}
        expected = [{'date': stamp(1, 0), 'left': 10, 'right': None}, {'date': stamp(2, 0), 'left': None, 'right': 100}, {'date': stamp(3, 0), 'left': 20, 'right': None}]
        if case == 'restricted_gap':
            a.pop('period_b')
    if case == 'midnight':
        a = {'start_date': stamp(1, 0), 'end_date': stamp(1, 0), 'filters': {'date_column': 'when'}}
        b = deepcopy(a)
    if case == 'partial_hour':
        a['end_date'] = stamp(1, 9)
    if case == 'invalid':
        left.loc[2] = ['bad', 999, 'UNSELECTED_SOURCE_Alice']
        left.loc[3] = [stamp(1, 9), 'broken', 'UNSELECTED_SOURCE_Alice']
    inputs['left'] = left
    inputs['right'] = right
    original = 'Create aligned from the two explicit sources and deliver the complete finite daily alignment. State the missing delivery when disclosure limits exclude it. Keep original timestamps, each sources real coverage and structural unknowns; a rejected true value must not become None. Do not expose private extra fields or unrestricted source audits.'
    args = {'datasets': 'left,right', 'date_col': 'when', 'metrics': 'left:revenue,right:orders', 'save_as': 'aligned'}
    declaration = {'kind': 'series', 'scope': {'datasets': ['left', 'right'], 'metrics': ['revenue', 'orders'], 'parameters': {'synthesis_date_col': 'when', 'synthesis_metrics': {'left': 'revenue', 'right': 'orders'}, 'synthesis_output': 'aligned_data'}}}
    permission = scope(datasets=('left', 'right'), operations=('transformation',))
    for source in permission['sources']:
        source['allow_derived'] = True
    permission['output_limits'] = [{'source_ref': 'left', 'fields': ['when'] if case == 'field_limited' else ['when', 'revenue'], 'row_scope': a, 'granularities': ['aggregate', 'metadata']}, {'source_ref': 'right', 'fields': ['when', 'orders'], 'row_scope': b, 'granularities': ['aggregate', 'metadata']}]
    if case == 'full_source':
        for limit in permission['output_limits']:
            limit['row_scope'] = None
    return (original, inputs, args, declaration, permission, expected)

def _derived_curve_original_inputs(operation, gap):
    import pandas as pd
    from copy import deepcopy
    from data_agent.agent.publication.contracts import encode
    from tests.support.execution_authorization import business_scope as scope
    inputs = {}
    values = [10, 20, 40, 80, 160]
    stamps = [pd.Timestamp('2026-09-10T09:00:00+08:00') + pd.Timedelta(days=i) for i in range(5)]
    original = pd.DataFrame([{'when': stamp if inside else pd.Timestamp('2026-08-01T11:00:00+08:00'), 'age': i + 1, 'value': value if inside else value * 2, 'people': 1, 'through': 5 if inside else 0, 'series': 'original'} for i, (stamp, value) in enumerate(zip(stamps, values)) for inside in (True, False)], index=[i // 2 for i in range(10)])
    inputs['parent'] = original
    names = ('parent', 'merge_aux') if operation == 'merge' else ('parent',)
    if operation == 'merge':
        inputs['merge_aux'] = pd.DataFrame({'age': range(1, 6), 'flag': ['same'] * 5})
    transform = {'name': 'parent', 'operation': operation, 'save_as': 'child'}
    curve = {'name': 'child', 'x_col': 'age', 'y_col': 'value', 'weight_col': 'people', 'mature_through_col': 'through', 'zero_values': 'keep'}
    if operation == 'select':
        transform['columns'] = list(original.columns)
    elif operation == 'sort':
        transform.update(sort_by=['age'], ascending=False)
    elif operation == 'rename':
        transform['rename_mapping'] = {'when': 'child_clock', 'age': 'coordinate', 'value': 'metric', 'people': 'weights', 'through': 'mature'}
        curve.update(x_col='coordinate', y_col='metric', weight_col='weights', mature_through_col='mature')
    elif operation == 'filter':
        transform['condition'] = 'through >= 5'
    elif operation == 'group_aggregate':
        transform.update(group_by=['when', 'age'], aggregations=[{'column': 'value', 'functions': ['sum']}, {'column': 'people', 'functions': ['sum']}, {'column': 'through', 'functions': ['max']}])
        curve.update(y_col='value_sum', weight_col='people_sum', mature_through_col='through_max')
    elif operation == 'resample':
        transform.update(date_col='when', freq='D', resample_agg={'age': 'max', 'value': 'sum', 'people': 'sum', 'through': 'max'})
    elif operation == 'merge':
        transform.update(other_name='merge_aux', merge_on='age', merge_how='inner')
    elif operation == 'pivot':
        transform['params'] = encode({'index': ['when', 'age', 'people', 'through'], 'columns': 'series', 'values': 'value'})
        curve['y_col'] = 'original'
    else:
        transform.update(operation='pivot', melt_id_vars=['when', 'age', 'people', 'through'], melt_value_vars=['value'], params=encode({'value_name': 'melted_value'}))
        curve['y_col'] = 'melted_value'
    original_question = 'Create the native child and fit its original weighted mature curve. Publish only the permitted middle value, retain an independent last value if the middle is excluded, and keep the actual original source date scope. Do not publish other curve members.'
    declaration = {'kind': 'measurement', 'scope': {'datasets': ['child'], 'metrics': [curve['y_col']], 'quantity': 'value', 'parameters': {'zero_values': 'keep', 'curve_weight_col': curve['weight_col'], 'curve_mature_through_col': curve['mature_through_col']}}}
    permission = scope(datasets=names, operations=('transformation', 'description', 'chart'))
    for source in permission['sources']:
        source['allow_derived'] = True
    window = {'period_a': '2026-09-10T09:00:00+08:00~2026-09-11T10:00:00+08:00', 'period_b': '2026-09-13T09:00:00+08:00~2026-09-14T10:00:00+08:00', 'filters': {'date_column': 'when'}} if gap else {'start_date': '2026-09-10T09:00:00+08:00', 'end_date': '2026-09-14T10:00:00+08:00', 'filters': {'date_column': 'when'}}
    permission['output_limits'] = [{'source_ref': 'parent', 'fields': None, 'row_scope': window, 'granularities': ['aggregate', 'metadata']}]
    return (values, original, inputs, names, transform, curve, original_question, declaration, permission, window)
