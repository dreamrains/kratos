"""F1 native product kernels; not App or lifecycle acceptance.

Each product owns a fresh real session/ledger for each original input version.
No saved successful state, synthetic receipt, patched guard, or cached proof is
used. The separate coupon HTTP witness retains joint nine-metric publication;
the lifecycle witness retains cold/rewrite/source-replacement continuity.
"""
from data_agent.tools.registry import registry
from copy import deepcopy
import hashlib
import json

import pytest

from data_agent.config import get_config
from data_agent.tools import discover_tools
from tests.support.publication_runtime import native_operation_request, native_tool_receipt, _NativeProductModel
from tests.support.slice3_original_inputs import (
    _f1_card_case, _native_accounting_actions, _native_payment_profile_actions,
)


PRODUCTS = ('money', 'repeat', 'preference', 'frequency', 'payment', 'daily', 'bands')


def _expected(product, phase, cost):
    """Independent original values, never inferred from a result or plan."""
    total = 100 if phase == 'initial' else 110
    money = {'all_group': 1, 'amount_sum': total, 'card_amount_sum': 30}
    if cost != 'missing':
        money.update(coupon_cost_sum=6, 最终收益=total + (14 if cost == 'both' else 24))
        if cost == 'both':
            money['channel_cost_sum'] = 10
    return {
        'money': [money],
        'repeat': [{'all_group': 1, 'repeat_flag_mean': 2 / 3,
                    'repeat_flag_size': 3, 'repeat_flag_sum': 2}],
        'preference': [{'category': 'A', 'amount_sum': 50 if phase == 'initial' else 60},
                       {'category': 'B', 'amount_sum': 50}],
        'frequency': [{'user_id': 'u1', 'order_id_size': 2},
                      {'user_id': 'u2', 'order_id_size': 1},
                      {'user_id': 'u3', 'order_id_size': 2}],
        'payment': [{'amount_mean': total / 5, 'amount_sum': total, 'profile_group': 1,
                     'user_id_nunique': 3, '人均付费金额': total / 3}],
        'daily': [{'all_group': 1, 'amount_mean': total / 3}],
        'bands': [{'all_group': 1, 'high_band_sum': 3 if phase == 'initial' else 4,
                   'low_band_sum': 2 if phase == 'initial' else 1}],
    }[product]


def _dependencies(name, arguments):
    """Fixture-only action graph; this never binds a production source."""
    if name == 'derive_field':
        return arguments['name'] + '_' + arguments['field_name'], [arguments['name']]
    assert name == 'transform_data', name
    sources = [arguments['name']]
    if arguments['operation'] == 'merge':
        sources.append(arguments['other_name'])
    return arguments['save_as'], sources


def _product_actions(names, product, prefix, cost):
    """Select the exact dependency-closed subset of original native actions."""
    costs = ['coupon_cost', 'channel_cost'] if cost == 'both' else ['coupon_cost']
    accounting, money = _native_accounting_actions(names, costs, prefix,
                                                   missing_cost=cost == 'missing')
    profile, products = _native_payment_profile_actions(names, prefix)
    target = {'money': money, 'repeat': products['repeat'],
              'preference': products['preference'], 'frequency': products['frequency'],
              'payment': products['payment_summary'], 'daily': products['day_mean'],
              'bands': products['bands']}[product]
    preview = ('preview_data', {'name': target, 'n': 1 if product == 'money' else 50})
    needed = {target}
    selected = []
    for name, arguments in reversed(accounting + profile):
        if name in {'preview_data', 'describe_dataset'}:
            continue
        output, sources = _dependencies(name, arguments)
        if output not in needed:
            continue
        needed.remove(output)
        needed.update(sources)
        selected.append((name, deepcopy(arguments)))
    assert needed <= set(names), needed
    selected.reverse()
    assert all(name in {'derive_field', 'transform_data'} for name, _ in selected)
    return selected + [preview], target


def _expected_operation_arguments(name, authored):
    """Independent spelling of this fixture's original public operation contract.

    The receipt retains authored structured parameters. Operation effects use
    the existing legacy JSON representation. Never use the production
    operation_spec/_transform_parameters to generate this independent oracle.
    """
    if name == 'derive_field':
        assert set(authored) == {'name', 'field_name', 'expression'}
        return deepcopy(authored)
    assert name == 'transform_data'
    operation = authored['operation']
    common = {'name', 'operation', 'save_as'}
    if operation == 'group_aggregate':
        assert set(authored) == common | {'group_by', 'aggregations'}
        parameters = {'group_by': authored['group_by'],
                      'agg': {row['column']: row['functions'] for row in authored['aggregations']}}
    elif operation == 'merge':
        assert set(authored) == common | {'other_name', 'merge_on', 'merge_how'}
        parameters = {'other_name': authored['other_name'],
                      'on': authored['merge_on'], 'how': authored['merge_how']}
    else:
        assert operation == 'resample'
        assert set(authored) == common | {'date_col', 'freq', 'resample_agg'}
        parameters = {'date_col': authored['date_col'], 'freq': authored['freq'],
                      'agg': authored['resample_agg']}
    return {key: authored[key] for key in ('name', 'operation', 'save_as')} | {
        'params': json.dumps(parameters, ensure_ascii=False, sort_keys=True, separators=(',', ':'))}


def _origins(identity):
    return {json.dumps(row, ensure_ascii=False, sort_keys=True)
            for row in identity['source_origins']}


def _call(loop, cfg, name, arguments):
    definition = registry.get(name)
    assert definition is not None and not definition.argument_errors(arguments)
    rid, result = native_tool_receipt(loop, 'registry', name, deepcopy(arguments))
    assert rid and isinstance(result, dict) and not result.get('error'), (name, arguments, result)
    receipt, = [row for row in loop.context.analysis_state.tool_receipts if row['id'] == rid]
    assert receipt['tool_name'] == name and receipt['arguments'] == arguments
    raw = (cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']).read_bytes()
    assert receipt['detail_ref']['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
    assert json.loads(raw) == result
    return receipt, result


@pytest.mark.parametrize('product', PRODUCTS)
@pytest.mark.parametrize('cost', ('coupon', 'both', 'missing'))
def test_original_f1_product_values_parameters_and_actual_native_lineage(tmp_path, monkeypatch, product, cost):
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.agent.publication.native import resolve_native_products
    from data_agent.agent.operation_effects import resolve_operation_effect
    from data_agent.agent.publication.products import read_products
    from data_agent.agent.publication.contracts import encode

    cfg=get_config()
    monkeypatch.setattr(cfg,'sessions_dir',tmp_path/'sessions')
    monkeypatch.setattr(cfg,'workspace_dir',tmp_path/'workspace')
    discover_tools()
    _, names, originals, _, _ = _f1_card_case(cfg, cost)
    evidence = []
    for phase in ('initial', 'changed'):
        frames = [frame.copy(deep=True) for frame in originals]
        if phase == 'changed':
            frames[3].loc[0, 'amount'] += 10.
        assert len(frames[2]) == 3 and len(frames[3]) == 5
        assert all('control_group' not in frame.columns for frame in frames)
        if cost == 'missing':
            assert 'coupon_cost' not in frames[1].columns
        else:
            assert frames[1]['coupon_cost'].sum() == 6
        if cost == 'both':
            assert frames[1]['channel_cost'].tolist() == [2, 3, 5]
        session_id='f1_kernel_' + product + '_' + cost + '_' + phase
        source_files={}
        for name,frame in zip(names,frames):
            path=cfg.workspace_resolved/'inbox'/(session_id+'_'+name+'.csv')
            path.parent.mkdir(parents=True,exist_ok=True)
            raw=frame.to_csv(index=False).encode('utf-8');path.write_bytes(raw)
            source_files[name]={'path':str(path),'sha256':hashlib.sha256(raw).hexdigest()}
        author=_NativeProductModel('',None,None,{},[],authorization_permissions=(
            'load_data','start_analysis','derive_field','transform_data','preview_data'))
        author.authorization_files=[{'path':row['path'],'sha256':'sha256:'+row['sha256']} for row in source_files.values()]
        loop = AgentLoop(client=object(), session_id=session_id,auxiliary_llm_client=author)
        actions, target = _product_actions(names, product, 'kernel_' + phase, cost)
        selected_costs = 'coupon_cost和channel_cost' if cost == 'both' else 'coupon_cost'
        text = ('读取四张原始F1表并仅核' + product + '原生生产链；成本仅coupon_cost，'
                '全期仅限已提供记录；付费ARPU分母未知且无对照，不授因果结论。')
        text = text.replace('成本仅coupon_cost', '明确成本为' + selected_costs + '；缺成本列保持未知不补零')
        with use_agent_context(loop.context):
            native_operation_request(loop, text, ['load_data', 'start_analysis',
                                                  'derive_field', 'transform_data', 'preview_data'])
            inputs = {}
            for name, frame in zip(names, frames):
                _, result = _call(loop, cfg, 'load_data', {'source': source_files[name]['path'], 'name': name})
                assert result.get('status') == 'loaded'
                inputs[name] = deepcopy(loop.context.workspace._publication_data_identity(name))
                assert inputs[name]['version_id'] and inputs[name]['fingerprint']
            _, result = _call(loop, cfg, 'start_analysis', {'datasets': list(names)})
            assert result.get('status') == 'started'
            transfers = []
            for name, arguments in actions[:-1]:
                output, sources = _dependencies(name, arguments)
                before = {source: deepcopy(loop.context.workspace._publication_data_identity(source))
                          for source in sources}
                receipt, _ = _call(loop, cfg, name, arguments)
                effect = resolve_operation_effect(session_id=loop.session_id, receipt_id=receipt['id'])
                assert effect and effect['action'] == name
                assert effect['arguments'] == _expected_operation_arguments(name, arguments)
                assert effect['before']['source_data_identities'] == before
                child = deepcopy(loop.context.workspace._publication_data_identity(output))
                assert effect['object']['name'] == output and effect['object']['identity'] == child
                assert set(child['parent_version_ids']) == {identity['version_id'] for identity in before.values()}
                expected_origins = set().union(*(_origins(identity) for identity in before.values()))
                assert _origins(child) == expected_origins
                assert loop.context.workspace._publication_persisted_identity_matches(output, child)
                for source, identity in before.items():
                    assert receipt['data_identities'][source] == identity
                    assert loop.context.workspace._publication_persisted_identity_matches(source, identity)
                transfers.append({'receipt_id': receipt['id'], 'arguments': arguments,
                                  'sources': before, 'child': child})
            preview_name, preview_args = actions[-1]
            receipt, result = _call(loop, cfg, preview_name, preview_args)
            direct, direct_gaps = resolve_native_products(session_id=loop.session_id, receipt_id=receipt['id'])
            actual, gaps = read_products(loop.context.analysis_state, receipt)
            assert encode(actual) == encode(direct) and encode(gaps) == encode(direct_gaps)
            assert not gaps
            table, = [claim for claim in actual
                      if claim['basis_refs'][0]['result_path'] == ['data']]
            assert table['basis_refs'][0]['receipt_id'] == receipt['id']
            assert table['basis_refs'][0]['tool_name'] == 'preview_data'
            assert table['target']['dataset'] == table['scope']['dataset'] == target
            assert table['target']['parameters'] == registry.get(table['target']['tool']).effective_arguments(preview_args)
            assert table['target']['deliverable'] is True and not table['target'].get('completion_gap')
            assert table['target']['business_product'] == {
                'kind': 'table', 'metrics': [], 'parameters': {
                    'preview_n': preview_args['n'], 'preview_output': 'data'}, 'quantity': 'value'}
            expected = _expected(product, phase, cost)
            actual_rows = table['value']
            if product in {'frequency', 'preference'}:
                key = 'user_id' if product == 'frequency' else 'category'
                assert len(actual_rows) == len(expected)
                assert {row[key]: row for row in actual_rows} == {row[key]: row for row in expected}
            else:
                assert actual_rows == expected
            assert all(type(value) is not bool for row in actual_rows for value in row.values())
            assert result['data'] == actual_rows
            assert all('付费ARPU' not in row for row in actual_rows)
            if product == 'money' and cost == 'missing':
                assert all('最终收益' not in row and 'coupon_cost_sum' not in row for row in actual_rows)
            state = loop.context.analysis_state
            assert not any(row['tool_name'] in {'run_python', 'record_analysis_plan', 'causal_analysis'}
                           for row in state.tool_receipts)
            assert len(state.tool_receipts) == 5 + len(actions)
            assert not state.accepted_answers  # This kernel does not sign an App answer.
            evidence.append({'phase': phase, 'session_id': loop.session_id,
                             'sources': inputs, 'source_files': source_files,
                             'actions': actions, 'transfers': transfers,
                             'table': table, 'receipt_count': len(state.tool_receipts)})
    assert len(evidence) == 2 and evidence[0]['session_id'] != evidence[1]['session_id']
    assert evidence[0]['sources']['card_after']['fingerprint'] != evidence[1]['sources']['card_after']['fingerprint']
    (tmp_path / ('f1-' + product + '-' + cost + '-native-lineage.json')).write_text(json.dumps({
        'product': product, 'cost': cost, 'versions': evidence, 'Provider': 0, 'remote_MCP': 0,
        'scope': 'Native permission/admission/result/product-consumer kernels; not same-business source replacement, App, browser or natural semantics.'
    }, ensure_ascii=False, indent=2), 'utf-8')
