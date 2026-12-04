"""Bounded regression for the new owners using the saved N2 originals."""
from tests.support.rendered_text import span_text
from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from data_agent.agent.publication.contracts import digest, encode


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
    claim_traces = [row for row in renderer.trace if row.get('ref') is not None]
    assert {row['ref'] for row in claim_traces} == selected
    common_window, = [line for line in body.splitlines() if line.startswith('共同比较窗口')]
    assert '前期：2026-09-01—2026-09-01' in common_window
    assert '后期：2026-09-02—2026-09-02' in common_window
    datasets = {claim['id']: claim['scope']['dataset'] for claim in claims}
    for number in range(1, 7):
        source = f'M03-source-{number}'
        assert source in common_window
        assert body.splitlines().count(f'来源与口径：{source}') == 1
        own = [row for row in claim_traces if datasets[row['ref']] == source]
        assert own and len({(t['start'],t['end']) for t in own}) == 1
        rendered = span_text({'body': body}, own[0])
        assert f'来源与口径：{source}' in rendered
        assert f'| {number * 10}.0 | {number * 11}.0 | {number}.0 | 10.0% | 1 | 1 |' in rendered
        assert all(f'来源与口径：M03-source-{other}' not in rendered
                   for other in range(1, 7) if other != number)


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
    # The archive preserves the exact old HTML. The accepted snapshot does
    # not seal the chart grade/metadata into any of these six product refs.
    from hashlib import sha256
    from data_agent.agent.publication.deliveries import chart_publication_gap

    archived = [a for a in answer['artifact_refs'] if a['type'] == 'chart']
    assert len(archived) == 6 and set(refs['artifact']) == set()
    with ZipFile(Path('artifacts/n2-consumers-20261106-r2/real-originals.zip')) as archive:
        for chart in archived:
            assert chart_publication_gap(chart)['status'] == 'evidence_insufficient'
            assert 'chart_binding' not in chart['target']
            html, = [n for n in archive.namelist() if n.endswith('/' + chart['path'])]
            assert 'sha256:' + sha256(archive.read(html)).hexdigest() == chart['sha256']
            metadata = json.loads(archive.read(str(Path(html).with_suffix('.json')).replace('\\', '/')))
            assert metadata['publication_level'] == 'result_bound' and metadata['evidence_products']
    assert set(old['direct_product_refs']) - {a['id'] for a in archived} <= set(refs['claim'])
    assert baselines[0]['requirement_outcomes'][0]['status'] == 'partial'
    changed = deepcopy(host)
    changed_claim = next(c for c in changed['claims'] if c['id'] in refs['claim'])
    changed_claim['label'] += 'different archive value identity'
    retained, = partial_delivery_refs(changed, 'current_message', baselines)[old['id']]
    assert set(retained['products']['claim']) == set(refs['claim']) - {changed_claim['id']}
    host['requirements'][-1]['source_request'] = '继续，重新计算。'
    host['requirements'][-1]['business_context'] = {'owner_id': 'current'}
    assert not partial_delivery_refs(host, 'current_message', baselines)