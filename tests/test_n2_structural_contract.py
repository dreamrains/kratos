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