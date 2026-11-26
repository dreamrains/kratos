"""Bounded regression for the new owners using the saved N2 originals."""
from tests.support.rendered_text import span_text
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


def test_original_selected_comparisons_share_context_without_losing_source_or_trace():
    from data_agent.agent.publication.renderer import Renderer
    answer = original_m03()
    selected = {row['ref'] for row in answer['render_trace']
                if row['kind']=='claim' and row['disposition']=='accepted'}
    claims = [c for c in answer['source_snapshot']['claims'] if c['id'] in selected]
    renderer = Renderer()
    renderer.bind_products(claims)
    for claim in claims:
        renderer.add_claim(claim, context=claims, part_id=claim['id'], ref=claim['id'], requirement_ids=['original'])
    body = renderer.body
    assert {t['ref'] for t in renderer.trace} == selected
    for number in range(1,7):
        source = f'M03-source-{number}'
        assert body.count('来源与口径：'+source+'；') == 1
        own = [t for t in renderer.trace if next(c for c in claims if c['id']==t['ref'])['scope']['dataset']==source]
        assert own and len({(t['start'],t['end']) for t in own}) == 1
        assert source in span_text(answer, own[0])
        assert str(number*10)+'.0' in span_text(answer, own[0])
        assert str(number*11)+'.0' in span_text(answer, own[0])
        assert '10.0%' in span_text(answer, own[0])
        assert all(body[t['start']:t['end']]==span_text(answer, t) for t in own)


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
    original, = carried[old['id']]
    assert original['answer_id'] == answer['answer_id']
    refs = original['products']
    assert len(refs['artifact']) == 6
    assert set(old['direct_product_refs']) <= set(refs['claim']) | set(refs['artifact'])
    assert baselines[0]['requirement_outcomes'][0]['status'] == 'partial'
    changed = deepcopy(host)
    changed['artifacts'][0]['sha256'] = digest('a different file')
    retained, = partial_delivery_refs(changed, 'current_message', baselines)[old['id']]
    assert set(retained['products']['artifact']) == set(refs['artifact']) - {changed['artifacts'][0]['id']}
    host['requirements'][-1]['source_request'] = '继续，重新计算。'
    host['requirements'][-1]['business_context'] = {'owner_id': 'current'}
    assert not partial_delivery_refs(host, 'current_message', baselines)



@pytest.mark.parametrize('case', ['windows', 'curve'])
@pytest.mark.parametrize('wrong_source', [False, True])
def test_saved_mixed_request_settles_products_only_and_keeps_open_obligation(case, wrong_source):
    answer_id = {'windows': '8b042b8cce4c98c0ec169c27', 'curve': '9a53da836f6bc23362762825'}[case]
    with ZipFile(Path('artifacts/n2-structural-20261106-r3/real-originals.zip')) as archive:
        member, = [name for name in archive.namelist() if name.endswith('answer_' + answer_id + '.json')]
        saved = json.loads(archive.read(member))
    snapshot = saved['source_snapshot']
    root, = [req for req in snapshot['requirements'] if req.get('request_root')]
    selected = {row['ref'] for row in saved['render_trace'] if row['kind'] in {'claim', 'artifact'}
                and row['disposition'] == 'accepted' and span_text(saved, row)}
    if wrong_source:
        identity, = root['business_context']['source_data_identities'].values()
        identity['version_id'] = 'wrong_source_version'
    checks, residual = mechanical_settlements(root, snapshot['claims'], selected,
                                               artifacts=snapshot['artifacts'])
    supported = {ref for row in checks if row['kind'] == 'result' for ref in row['support_refs']}
    if wrong_source:
        assert not supported
        assert not any(row.get('purposes') for row in residual)
        return
    claims = [row for row in snapshot['claims'] if row['id'] in supported]
    open_part = next(row for row in residual if row.get('purposes'))
    assert root['source_request'][open_part['source']['start']:open_part['source']['end']] == open_part['text']
    if case == 'windows':
        claim, = claims
        assert [claim['value']['amount'][window] for window in ('period_a','period_b')] == [700,770]
        assert set(open_part['purposes']) == {'interpretation', 'conditional_action'}
        assert any('否则暂停增加预算' in row['text'] for row in residual)
    else:
        products = {tuple(row['basis_refs'][0]['result_path']): row['value'] for row in claims}
        assert set(products) == {('points',), ('scenarios',)}
        assert [row['y'] for row in products['points',]] == [.55,.42,.31,.24,.18,.13,.1]
        assert {row['family']: row['r_squared'] for row in products['scenarios',]} == {
            'exponential': .99946726, 'logarithmic': .99519237, 'power': .85626503}
        assert open_part['purposes'] == ['interpretation']
        assert any('D30' in row['text'] for row in residual)
        assert any('敏感性' in row['text'] for row in residual)
