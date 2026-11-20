from data_agent.agent.publication.snapshots import freeze_host_snapshot
from tests.support.component_drafts import component_snapshot
import json as _component_json
from tests.support.component_drafts import compose_component
"""Original diag16 content through the single publisher and renderer boundaries."""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from data_agent.agent.publication.contracts import HostSnapshot, encode
from data_agent.agent.publication.renderer import Renderer, claim_text
from data_agent.agent.publication.service import PublicationService
from tests.test_s5_retained_publication import fixed_review
from tests.test_trusted_publication_semantics import engine


def original16(turn=1):
    directory = Path('artifacts/s5-native-diagnostic16-r1')
    manifest = json.loads((directory / 'closed-run-manifest.json').read_text('utf-8'))
    expected = (directory / f'answer-{turn}.json').read_bytes()
    with zipfile.ZipFile(directory / 'closed-run-originals.zip') as archive:
        matches = [n for n in archive.namelist() if '/analyses/answer_' in n and archive.read(n) == expected]
        assert len(matches) == 1
        raw = archive.read(matches[0])
        assert 'sha256:' + hashlib.sha256(raw).hexdigest() == manifest['files'][matches[0]]['sha256']
        chunks = json.loads(archive.read(f'provider-requests/{2 if turn == 1 else 4:04}-response.json'))
    answer = json.loads(raw)
    wire = ''.join(t.get('function', {}).get('arguments') or ''
        for c in chunks for choice in c.get('choices', [])
        for t in choice.get('delta', {}).get('tool_calls') or [])
    assert json.loads(wire) == json.loads(answer['submission_trace']['raw_arguments'])
    return answer, raw


def pair(engine):
    """Current renderer inputs from real receipts; never counterfeit diag16.

    The historical replay/read tests above/below still require original16.
    These independent presentation oracles require 12/120 and their exact
    shared source identity, which the current producer can prove directly.
    """
    import pandas as pd
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop, _ = engine
    loop.context.workspace.add('M01-sales', pd.DataFrame({
        'date':pd.date_range('2026-09-01', periods=12), 'amount':[10]*12}))
    request(loop, '报告 M01-sales 的记录数与amount合计', [
        {'kind':'measurement','scope':{'datasets':['M01-sales'],'quantity':'rows'}},
        {'kind':'measurement','scope':{'datasets':['M01-sales'],'metrics':['amount'],'quantity':'sum'}}])
    receipt, result = execute(loop, 'describe_dataset', {'name':'M01-sales',
        'record_count':True, 'sum_columns':['amount']})
    claims = component_snapshot(loop).as_dict()['claims']
    pair = [next(c for c in claims if c['target'].get('statistic') == kind
                 and (kind=='rows' or c['target'].get('metric')=='amount')) for kind in ('rows','sum')]
    assert [c['value'] for c in pair] == [12,120]
    assert all(c['basis_refs'][0]['receipt_id']==receipt for c in pair)
    return pair


@pytest.mark.parametrize('turn', [1, 2])
def test_diag16_complete_original_publish_shares_scope_and_keeps_every_fact_and_text(turn):
    old, raw = original16(turn)
    parts = []
    for t in old['render_trace']:
        if t['kind'] == 'claim':
            part = {'kind': 'claim', 'ref': t['ref']}
        elif t['kind'] == 'text':
            part = {'kind': 'text', 'purpose': t['purpose'], 'claim_refs': t['claim_refs'], 'text': t['rendered_text']}
        else:
            continue
        parts.append({'requirement_ids': t['requirement_ids'], 'parts': [part]})
    seen = []
    host = freeze_host_snapshot(**{key: value for key, value in old['source_snapshot'].items() if key != 'schema'})
    result = compose_component(PublicationService(host, auditor=fixed_review(seen)), sections=_component_json.loads(encode({
        'schema': CURRENT_ANSWER_SCHEMA, 'sections': parts})).get('sections', [])).as_dict()
    assert len(seen) == 1 and all(o['status'] == 'answered' for o in result['requirement_outcomes'])
    claims = [t for t in result['render_trace'] if t['kind'] == 'claim']
    assert len(claims) == 2 and claims[0]['start'] == claims[1]['start']
    assert {t['ref'] for t in claims} == {t['ref'] for t in old['render_trace'] if t['kind'] == 'claim'}
    assert result['body'].count('来源与口径：') == 1
    assert 'collection\\_cutoff' not in result['body'] and 'observed\\_date\\_columns' not in result['body']
    shared = claims[0]['rendered_text']
    for value in ('12 条', '120（单位未知）', '2026-09-01 00:00:00', '2026-09-12 00:00:00'):
        assert value in shared
    for limitation in old['source_snapshot']['claims'][0]['limitations']:
        assert shared.count(limitation) == 1
    assert all(t['rendered_text'] in result['body'] for t in old['render_trace'] if t['kind'] == 'text')
    assert all(result['body'][t['start']:t['end']] == t['rendered_text']
               for t in result['render_trace'] if t.get('rendered_text') is not None)
    assert old['body'].count('来源与口径：') == 2  # Historical original is not regenerated.
    assert json.loads(raw) == old


@pytest.mark.parametrize('difference', [
    'same', 'session', 'receipt', 'result', 'version', 'dataset', 'window',
    'grain', 'limits', 'owner', 'unit_proof', 'intervening',
])
def test_shared_presentation_requires_full_identity_and_preserves_body_ownership(difference, engine):
    a, b = pair(engine)
    if difference == 'session': b['basis_refs'][0]['session_id'] = 'other_session'
    if difference == 'receipt': b['basis_refs'][0]['receipt_id'] = 'other_receipt'
    if difference == 'result': b['basis_refs'][0]['result_sha256'] = 'sha256:' + 'f' * 64
    if difference == 'version': b['basis_refs'][0]['data_identities']['M01-sales']['version_id'] = 'other_version'
    if difference == 'dataset': b['scope']['dataset'] = 'other_dataset'
    if difference == 'window': b['scope']['time_scope'] = 'another window'
    if difference == 'grain': b['scope']['grain'] = 'another grain'
    if difference == 'limits': b['limitations'].append('第二指标独有的必要限制。')
    if difference == 'unit_proof': b['target']['source_unit_proof'] = {'render_as_source_label': True, 'units': ['USD']}
    original = deepcopy([a, b])
    view = Renderer()
    view.add_claim(a, part_id='first', ref=a['id'], requirement_ids=['owner'])
    if difference == 'intervening': view.add('原位图表', part_id='chart', kind='artifact', ref='chart')
    view.add_claim(b, part_id='second', ref=b['id'], requirement_ids=['other'] if difference == 'owner' else ['owner'])
    body = view.body
    first, second = (next(t for t in view.trace if t['part_id'] == p) for p in ('first', 'second'))
    assert (first['start'] == second['start']) == (difference == 'same')
    assert [a, b] == original
    assert all(body[t['start']:t['end']] == t['rendered_text'] for t in view.trace)
    if difference == 'intervening': assert first['end'] < body.index('原位图表') < second['start']
    if difference == 'limits':
        assert '第二指标独有' not in first['rendered_text'] and '第二指标独有' in second['rendered_text']
    if difference == 'owner': assert first['requirement_ids'] == ['owner'] and second['requirement_ids'] == ['other']


@pytest.mark.parametrize('values,units', [((0, None), ('条', None)), ((12, 120), ('EUR', 'USD'))])
def test_shared_scope_never_combines_values_converts_units_or_turns_unknown_into_zero(values, units, engine):
    facts = pair(engine)
    view = Renderer()
    for i, (c, value, unit) in enumerate(zip(facts, values, units)):
        c.update(value=value, unit=unit)
        view.add_claim(c, part_id=str(i), ref=c['id'], requirement_ids=['owner'])
    body = view.body
    assert len(view.trace) == 2 and view.trace[0]['start'] == view.trace[1]['start']
    if values[1] is None:
        assert '0 条' in body and '未知' in body
    else:
        assert '12 EUR' in body and '120 USD' in body and '132' not in body


@pytest.mark.parametrize('variant', ['known', 'null', 'empty', 'extra', 'extra_column_field', 'unknown_kind'])
def test_date_scope_human_labels_keep_precision_unknowns_and_uncovered_fields(variant, engine):
    fact = pair(engine)[0]
    scope = json.loads(fact['scope']['time_scope'])
    if variant == 'null': scope['columns']['date'].update(min=None, max=None, non_null_rows=None, distinct_values=None)
    if variant == 'empty': scope['columns'] = {}
    if variant == 'extra': scope['future_scope'] = 'must survive'
    if variant == 'extra_column_field': scope['columns']['date']['future_date_rule'] = 'must survive'
    if variant == 'unknown_kind': scope['kind'] = 'future_scope_kind'
    fact['scope']['time_scope'] = encode(scope)
    before = deepcopy(fact)
    shown = claim_text(fact)
    assert fact == before
    if variant in {'known', 'null', 'empty'}:
        assert 'collection\\_cutoff' not in shown and 'observed\\_date\\_columns' not in shown
        assert '未知' in shown
        if variant == 'known':
            assert '2026-09-01 00:00:00' in shown and '2026-09-12 00:00:00' in shown
    else:
        assert ('must survive' if variant != 'unknown_kind' else 'future\\_scope\\_kind') in shown


def test_historical_answer_read_is_exact_and_does_not_call_the_new_renderer(engine, monkeypatch):
    from data_agent.agent.publication.accepted_answers import read_answer
    old, raw = original16()
    _, cfg = engine
    root = cfg.sessions_resolved / old['session_id'] / 'analyses'
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'historical.json'
    path.write_bytes(raw)
    reference = {'path': 'analyses/historical.json', 'answer_id': old['answer_id'],
        'sha256': 'sha256:' + hashlib.sha256(raw).hexdigest(), 'content_sha256': old['content_sha256']}
    def forbidden(*args, **kwargs): raise AssertionError('Stored answer must not be regenerated')
    monkeypatch.setattr(Renderer, 'add_claim', forbidden)
    assert read_answer(old['session_id'], reference) == old
    assert path.read_bytes() == raw


def test_observed_date_labels_escape_source_text_without_changing_source(engine):
    fact = pair(engine)[0]
    scope = json.loads(fact['scope']['time_scope'])
    scope['columns']['date|<img src=x>'] = scope['columns'].pop('date')
    fact['scope']['time_scope'] = encode(scope)
    original = deepcopy(fact)
    shown = claim_text(fact)
    assert '<img' not in shown and '&lt;img' in shown and '\\|' in shown
    assert fact == original
