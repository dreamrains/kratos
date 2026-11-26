from tests.support.rendered_text import span_text
from tests.support.component_drafts import component_snapshot
"""Current presentation and identity boundaries; lost originals archived."""
from copy import deepcopy
import hashlib
import json

import pytest

from data_agent.agent.publication.contracts import encode
from data_agent.agent.publication.renderer import Renderer, claim_text
from tests.test_trusted_publication_semantics import engine


def test_slot_collection_preserves_full_table_positions_without_formatting_fact_cells(monkeypatch, tmp_path):
    from tests.test_trusted_publication_pipeline import claim
    from data_agent.agent.publication import renderer
    rows=[{'record':f'original row {i}', 'amount':i+0.25, 'missing':None} for i in range(3000)]
    product=claim('complete_table',rows)
    seen=[]
    cell=renderer._cell

    def observed(value):
        if isinstance(value,(float,int)) or isinstance(value,str) and value.startswith('original row '):
            seen.append(value)
        return cell(value)

    monkeypatch.setattr(renderer,'_cell',observed)
    positions=renderer.presentation_slots({'claims':[product]},
        {'table':{'kind':'claim','ref':product['id']}},identity='independent full table')
    collection_calls=len(seen)
    body=renderer.claim_text(product)
    rendered_calls=len(seen)-collection_calls
    (tmp_path/'table-slot-cost.json').write_text(json.dumps({
        'rows':3000,'collection_fact_cell_calls':collection_calls,
        'render_fact_cell_calls':rendered_calls,'positions':positions,
        'body_sha256':hashlib.sha256(body.encode()).hexdigest()},ensure_ascii=False,indent=2),encoding='utf8')
    assert all(f'original row {i}' in body and str(i+0.25) in body for i in range(3000))
    assert '未知' in body and any(p['path']==['value','unknown'] for p in positions)
    assert rendered_calls==6000
    assert collection_calls==0


def test_curve_coverage_keeps_exact_cells_without_rendering_tables(monkeypatch):
    from tests.test_trusted_publication_pipeline import claim
    from data_agent.agent.publication import renderer
    parent=claim('points',[{'x':i,'y':i/1000} for i in range(365)])
    parent['basis_refs'][0]['result_path']=['points']
    parent['target']={'tool':'curve_fitting','metric':'retention','parameters':{}}
    child=deepcopy(parent)
    child.update(id='point17',value=parent['value'][17]['y'])
    child['basis_refs'][0]['result_path']=['points',17,'y']
    rendered=[]
    table=renderer._curve_product_table
    def observed(*args,**kwargs):
        rendered.append(True)
        return table(*args,**kwargs)
    monkeypatch.setattr(renderer,'_curve_product_table',observed)
    assert renderer.Renderer._curve_cell_covered(child,[parent])
    changed=deepcopy(child);changed['value']+=1
    assert not renderer.Renderer._curve_cell_covered(changed,[parent])
    changed=deepcopy(child);changed['basis_refs'][0]['result_sha256']='sha256:'+'b'*64
    assert not renderer.Renderer._curve_cell_covered(changed,[parent])
    assert not rendered




def assert_complete_current_presentation(answer, content):
    """Independent new text/12/120 oracle; never reconstruct lost diag16 prose."""
    claims = [t for t in answer['render_trace'] if t['kind']=='claim' and t['disposition']=='accepted']
    assert len(claims)==2 and claims[0]['start']==claims[1]['start']
    originals = {c['id']:c for c in answer['source_snapshot']['claims']}
    facts = [originals[t['ref']] for t in claims]
    assert {c['value'] for c in facts}=={12,120}
    identity=lambda c:[{k:b[k] for k in ('session_id','receipt_id','result_sha256','data_identities')} for b in c['basis_refs']]
    assert all(identity(c)==identity(facts[0]) and c['scope']==facts[0]['scope']
               and c['limitations']==facts[0]['limitations'] for c in facts)
    shared=span_text(answer, claims[0])
    for value in ('12 条','120（单位未知）','2026-09-01 00:00:00','2026-09-12 00:00:00'):
        assert value in shared
    assert answer['body'].count('来源与口径：')==1
    assert 'collection\\_cutoff' not in answer['body'] and 'observed\\_date\\_columns' not in answer['body']
    assert all(shared.count(limit)==answer['body'].count(limit)==1 for limit in facts[0]['limitations'])
    accepted=[span_text(answer, t) for t in answer['render_trace'] if t['kind']=='text' and t['disposition']=='accepted']
    assert accepted==[p['text'] for p in content]
    assert all(answer['body'].count(p['text'])==1 for p in content)
    assert all(answer['body'][t['start']:t['end']]==span_text(answer, t)
               for t in answer['render_trace'] if span_text(answer, t) is not None)


def assert_current_stored_read_controls(sid, reference, raw, sessions):
    """Tamper controls copied from a real new AA; no fabricated historical format."""
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import ContractError
    original=json.loads(raw)
    path=sessions/sid/'analyses/synthetic-read-tamper.json'
    for fault,code in [('hash','answer_digest'),('body','answer_body'),('identity','answer_identity'),
                       ('session','answer_identity'),('schema','answer_identity'),('path','answer_path')]:
        answer=deepcopy(original); ref=deepcopy(reference)
        ref['path']='analyses/synthetic-read-tamper.json'
        if fault=='body':answer['body']+='tamper'
        if fault=='identity':answer['answer_id']='synthetic-wrong-answer'
        if fault=='session':answer['session_id']='synthetic-wrong-session'
        if fault=='schema':answer['schema']='synthetic-retired-schema'
        data=json.dumps(answer,ensure_ascii=False).encode()
        path.write_bytes(data)
        ref['sha256']='sha256:'+hashlib.sha256(data).hexdigest()
        if fault=='hash':ref['sha256']='sha256:'+'0'*64
        if fault=='path':ref['path']='../outside.json'
        with pytest.raises(ContractError) as exc:read_answer(sid,ref)
        assert exc.value.code==code
    assert (sessions/sid/reference['path']).read_bytes()==raw


def pair(engine):
    """Current renderer inputs from real receipts; never counterfeit diag16.

    Historical exact replay source is non-executable audit data.
    These independent presentation oracles require 12/120 and their exact
    shared source identity, which the current producer can prove directly.
    """
    import pandas as pd
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute
    loop, _ = engine
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(loop,'M01-sales', pd.DataFrame({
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
    fact['target']['observed_date_columns'] = deepcopy(scope)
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




def test_observed_date_labels_escape_source_text_without_changing_source(engine):
    fact = pair(engine)[0]
    scope = json.loads(fact['scope']['time_scope'])
    scope['columns']['date|<img src=x>'] = scope['columns'].pop('date')
    fact['scope']['time_scope'] = encode(scope)
    fact['target']['observed_date_columns'] = deepcopy(scope)
    original = deepcopy(fact)
    shown = claim_text(fact)
    assert '<img' not in shown and '&lt;img' in shown and '\\|' in shown
    assert fact == original
