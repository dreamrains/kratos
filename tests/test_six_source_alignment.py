"""P2-12: six independent sources all reach the aligned result, each on its own.

The plan's criterion: six sources must all be really computed / drawn / carried
through to the tail facts, an independent failure must stay isolated, and no
source's units or time window may be merged into another's.

This is the six-source case of the multifile path. The existing family covers
three real game files; these witnesses use six synthetic datasets so the
per-source facts can be checked exactly, and they add the two isolation cases
the criterion names.
"""
import json

import pandas as pd
import pytest

from tests.support.publication_inputs import persist_original_data
from tests.support.publication_runtime import native_method_result, native_operation_request
from tests.test_trusted_publication_semantics import engine


def _seed_six(loop):
    """Six independent sources on a shared calendar, each with its own metric."""
    days = pd.date_range('2026-09-01', periods=4)
    names = []
    for index in range(6):
        name = 'src_%d' % (index + 1)
        persist_original_data(loop, name, pd.DataFrame({
            'day': days,
            'value_%d' % (index + 1): [float(index * 10 + step) for step in range(4)],
        }))
        names.append(name)
    return names


def _call(loop, names, save_as='six_aligned'):
    metrics = ','.join('%s:value_%d' % (name, index + 1) for index, name in enumerate(names))
    # This witness inspects the producer's typed result, so it asks for the
    # ToolResult entry rather than the summary-text entry.
    return native_method_result(loop, 'synthesize_time_series',
                                {'datasets': ','.join(names), 'date_col': 'day',
                                 'metrics': metrics, 'save_as': save_as})


def test_all_six_sources_reach_the_aligned_result_with_their_own_values(engine):
    loop, _ = engine
    names = _seed_six(loop)
    native_operation_request(
        loop,
        '按共同原日期对齐六个来源，保每源自己的数值与覆盖，未知保持未知。',
        ['synthesize_time_series'])
    result = _call(loop, names)
    data = result.data
    assert data['status'] == 'supported', data
    # Every source appears with its own coverage, and the alignment is complete.
    assert set(data['coverage']) == set(names), data['coverage']
    assert data['aligned_rows'] == 4
    assert all(item['distinct_dates'] == 4 for item in data['coverage'].values())
    # No source is missing an aligned date: nothing was silently dropped.
    assert all(value == 0 for value in data['missing_aligned_dates'].values()), data['missing_aligned_dates']
    # The derived object records all six parents.
    identity = data['derived_identity']
    assert len(identity['parent_version_ids']) == 6, identity['parent_version_ids']


def test_each_source_keeps_its_own_metric_rather_than_a_merged_total(engine):
    """No mixing: source N's values stay source N's, they are not summed together."""
    loop, _ = engine
    names = _seed_six(loop)
    native_operation_request(loop, '按共同日期对齐六源，每源保留自己的指标。', ['synthesize_time_series'])
    result = _call(loop, names, save_as='six_metrics')
    rows = result.data['aligned_rows']
    stored = loop.context.workspace.get('six_metrics')
    assert len(stored) == rows
    # The aligned table keeps one column per source, named after that source;
    # none collapsed into a single total.
    metric_columns = [c for c in stored.columns if c != 'date']
    assert len(metric_columns) == 6, list(stored.columns)
    # Each column carries its own source's arithmetic, unchanged.
    for index, column in enumerate(names):
        assert list(stored[column]) == [float(index * 10 + step) for step in range(4)], column


def test_a_source_with_missing_values_keeps_the_other_five_independent(engine):
    """Isolation: a source that lacks values on some dates does not erase the rest.

    A source with no usable observation at all is refused outright (the producer
    says so), which is a different condition: alignment across sources needs each
    one to contribute at least one real instant. What must not happen is a source
    with *partial* data taking the others down with it, and that is what this
    witness pins - the result is partial, every source is still named, and the
    five complete ones keep all their dates and values.
    """
    loop, _ = engine
    names = _seed_six(loop)
    # src_3 loses one value but keeps its dates: partial, not absent.
    persist_original_data(loop, 'src_3', pd.DataFrame({
        'day': pd.date_range('2026-09-01', periods=4), 'value_3': [20.0, None, 22.0, 23.0]}))
    native_operation_request(loop, '按共同日期对齐六源；单源缺值不得抹掉其他源。', ['synthesize_time_series'])
    result = _call(loop, names, save_as='six_partial')
    data = result.data
    assert data['status'] == 'partial', data
    # All six sources are still named, and the five complete ones keep 4 dates.
    assert set(data['coverage']) == set(names), data['coverage']
    for name in names:
        if name == 'src_3':
            continue
        assert data['coverage'][name]['distinct_dates'] == 4, (name, data['coverage'][name])
    # Exactly the one missing value is reported, not five.
    assert data['missing_aligned_dates']['src_3'] == 1, data['missing_aligned_dates']
    assert sum(1 for value in data['missing_aligned_dates'].values() if value) == 1
    # The five complete sources keep their own arithmetic in the saved table.
    stored = loop.context.workspace.get('six_partial')
    for index, name in enumerate(names):
        if name == 'src_3':
            continue
        assert list(stored[name]) == [float(index * 10 + step) for step in range(4)], name


def test_a_source_from_another_session_cannot_be_pulled_into_the_alignment(engine):
    """A source outside this session is refused rather than aligned as if present."""
    loop, _ = engine
    names = _seed_six(loop)
    native_operation_request(loop, '按共同日期对齐六源。', ['synthesize_time_series'])
    # A name outside this session is refused at admission: the host cannot
    # resolve a source version for it, so no alignment happens and nothing is
    # saved. The refusal names the condition rather than the dataset, which is
    # the composition gate's own wording.
    result = _call(loop, names + ['not_in_this_session'], save_as='six_foreign')
    payload = json.loads(result) if isinstance(result, str) else result.data
    assert payload['error_type'] == 'source_missing', payload
    assert payload['phase'] == 'admission'
    assert loop.context.workspace.get('six_foreign') is None