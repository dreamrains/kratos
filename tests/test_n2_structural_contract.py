"""Bounded regression for the new owners using the saved N2 originals."""
from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from data_agent.agent.publication.contracts import digest, encode
from data_agent.agent.publication.presentation_scope import mechanical_settlements


def original_m03():
    path = Path('artifacts/n2-consumers-20261106-r2/real-originals.zip')
    with ZipFile(path) as archive:
        member, = [n for n in archive.namelist() if n.endswith('answer_bb87c3ae2b460927c7f3efeb.json')]
        return json.loads(archive.read(member))


@pytest.mark.parametrize('fault', ['none', 'missing_table', 'wrong_chart_source', 'added_explanation'])
def test_original_m03_body_settles_real_comparison_presentation(fault):
    answer = original_m03()
    snapshot = answer['source_snapshot']
    requirement, = [r for r in snapshot['requirements'] if r.get('request_root')]
    selected = {row['ref'] for row in answer['render_trace']
                if row['kind'] in {'claim', 'artifact'} and row['disposition'] == 'accepted'}
    if fault == 'missing_table':
        selected.remove('c_32b0b8fee2a29ac9580df973')
    elif fault == 'wrong_chart_source':
        snapshot['artifacts'][0]['target']['data_identities'] = snapshot['artifacts'][1]['target']['data_identities']
    elif fault == 'added_explanation':
        requirement['source_request'] += '\n还请解释为何增长，并判断是否支持因果。'
    checks, remainder = mechanical_settlements(requirement, snapshot['claims'], selected,
                                               artifacts=snapshot['artifacts'])
    if fault == 'none':
        assert not remainder and len(checks) == 10
        assert all(set(check['support_refs']) <= selected for check in checks)
        assert set(checks[-1]['support_refs']) == {a['id'] for a in snapshot['artifacts']}
    elif fault == 'missing_table':
        assert not checks and len(remainder) == 10
    else:
        assert checks and len(remainder) == 1
        assert ('图表' if fault == 'wrong_chart_source' else '因果') in remainder[0]['text']


def test_original_partial_answer_defers_only_current_delivered_products():
    from data_agent.agent.publication.continuation_view import partial_delivery_refs

    answer = original_m03()
    host = deepcopy(answer['source_snapshot'])
    old, = [r for r in host['requirements'] if r.get('request_root')]
    maps = {kind: {p['id']: p for p in host[key]} for kind, key in
            (('claim', 'claims'), ('artifact', 'artifacts'), ('effect', 'effects'))}
    products = [{'kind': row['kind'], 'ref': row['ref'], 'requirement_ids': row['requirement_ids'],
                 'product_sha256': digest(encode(maps[row['kind']][row['ref']]))}
                for row in answer['render_trace'] if row['kind'] in maps and row['disposition'] == 'accepted']
    baselines = [{'answer_id': answer['answer_id'], 'requirements': deepcopy(host['requirements']),
                  'published_products': products, 'requirement_outcomes': answer['requirement_outcomes']}]
    host['requirements'].append({
        **old, 'id': 'current', 'source_turn': 'current_message', 'source_request': '好的，继续。'})
    carried = partial_delivery_refs(host, 'current_message', baselines)
    assert set(carried) == {old['id']}
    assert carried[old['id']]['answer_id'] == answer['answer_id']
    refs = carried[old['id']]['products']
    assert len(refs['artifact']) == 6
    assert set(old['direct_product_refs']) <= set(refs['claim']) | set(refs['artifact'])
    assert baselines[0]['requirement_outcomes'][0]['status'] == 'partial'
    changed = deepcopy(host)
    changed['artifacts'][0]['sha256'] = digest('a different file')
    assert not partial_delivery_refs(changed, 'current_message', baselines)
    host['requirements'][-1]['source_request'] = '继续，重新计算。'
    assert not partial_delivery_refs(host, 'current_message', baselines)
