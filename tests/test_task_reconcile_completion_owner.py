"""Actual completion-owner replay, not natural-model or browser acceptance."""
import data_agent.agent.publication.source_archives as _owner_data_agent_agent_publication_source_archives
import data_agent.agent.publication.products as _owner_data_agent_agent_publication_products
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time

import pytest

from tests.test_trusted_publication_semantics import engine


BASELINE = Path('tests/fixtures/task-reconcile-20261104/original.py.txt')
BASELINE_SHA = '58df6eecba9f08a94a4da7954da2c2f5181b1c9d23fc8913b4e4cb15838e381b'


def _before():
    raw = BASELINE.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == BASELINE_SHA
    namespace = {}
    exec(compile(raw, str(BASELINE), 'exec'), namespace)
    return namespace['reconcile_deliveries']


def _subject(engine):
    from tests.test_filter_scope_proof import _native_describe
    from data_agent.session.task_manager import task_manager
    loop, cfg, _, mean = _native_describe(engine)
    tasks = task_manager.list_active_for_scope(session_id=loop.session_id)
    target, = [task for task in tasks if task.get('dataset_inputs') == ['native_child']]
    assert target['status'] == 'completed' and mean['value'] == 30
    assert all(task['status'] == 'completed' for task in tasks if task_manager._is_stage3c0b_scoped_task(task))
    assert task_manager.dir.resolve().is_relative_to(cfg.workspace_resolved.resolve())
    receipt = next(row for row in loop.context.analysis_state.tool_receipts
                   if row['id'] == mean['basis_refs'][0]['receipt_id'])
    return loop, cfg, task_manager, target, receipt


def _reopen(manager, target):
    ready = manager.update(target['id'], status='in_progress', completed_by='')
    assert ready['status'] == 'in_progress' and ready['completed_by'] == ''
    projection = manager._task_delivery_projection(ready)
    assert ready['required_delivery_ids'] and all(projection[key]['gap'] is None for key in ready['required_delivery_ids'])
    return ready


def test_actual_successful_task_has_same_completion_with_one_fresh_owner(engine, monkeypatch, tmp_path):
    from data_agent.agent.publication import runtime
    loop, _, manager, target, receipt = _subject(engine)
    baseline = _before()
    originals = {path: path.read_bytes() for path in manager.dir.glob('*.json')}
    business = deepcopy(loop.context.analysis_state.answer_requirements)
    receipts = deepcopy(loop.context.analysis_state.tool_receipts)
    projection = manager._task_delivery_projection
    collect = _owner_data_agent_agent_publication_products.collect_products
    counts = {'projection': 0, 'collect': 0}
    enabled = False
    def observed(task):
        if enabled and task['id'] == target['id']:
            counts['projection'] += 1
        return projection(task)
    def collected(*args, **kwargs):
        if enabled:
            counts['collect'] += 1
        return collect(*args, **kwargs)
    monkeypatch.setattr(manager, '_task_delivery_projection', observed)
    monkeypatch.setattr(_owner_data_agent_agent_publication_products, 'collect_products', collected)
    outcomes = {}
    try:
        for route in ['before', 'current', 'direct']:
            for path, raw in originals.items():
                path.write_bytes(raw)
            _reopen(manager, target)
            counts.update(projection=0, collect=0)
            enabled = True
            started = time.perf_counter()
            try:
                if route == 'before':
                    completed = baseline(manager, loop.session_id)
                elif route == 'current':
                    completed = manager.reconcile_deliveries(loop.session_id)
                else:
                    completed = [manager.update(target['id'], status='completed', completed_by='verified_deliveries')['id']]
            finally:
                seconds = time.perf_counter() - started
                enabled = False
            actual = manager.get(target['id'])
            assert completed == [target['id']]
            assert actual['status'] == 'completed' and actual['completed_by'] == 'verified_deliveries'
            expected = 2 if route == 'before' else 1
            assert counts == {'projection': expected, 'collect': expected}
            outcomes[route] = {'seconds': seconds, 'counts': dict(counts),
                               'task': {key: value for key, value in actual.items() if key != 'completed_at'}}
        assert outcomes['before']['task'] == outcomes['current']['task'] == outcomes['direct']['task']
        assert loop.context.analysis_state.answer_requirements == business
        assert loop.context.analysis_state.tool_receipts == receipts
        (tmp_path / 'completion-owner-same-input.json').write_text(json.dumps({
            'routes': outcomes, 'original_receipt_id': receipt['id'], 'original_plan_sha': target['plan_sha256'],
            'scope': 'Same real persisted completed task reopened through original update; component replay, not normal HTTP acceptance',
            'Provider': 0}, ensure_ascii=False), 'utf-8')
    finally:
        for path, raw in originals.items():
            path.write_bytes(raw)


@pytest.mark.parametrize('route', ['before', 'current', 'direct'])
@pytest.mark.parametrize('fault', ['result_bytes', 'task_binding'])
def test_update_handoff_still_checks_actual_fresh_originals(engine, monkeypatch, tmp_path, route, fault):
    from data_agent.agent.publication import facts
    loop, cfg, manager, target, receipt = _subject(engine)
    _reopen(manager, target)
    original_update = manager.update
    original_projection = manager._task_delivery_projection
    original_loader = facts._load_receipt_result_originals
    reached = {'handoff': 0, 'projection': 0, 'loader_errors': []}
    path = (cfg.sessions_resolved / loop.session_id / receipt['detail_ref']['path']).resolve()
    assert path.is_relative_to((cfg.sessions_resolved / loop.session_id).resolve())
    original_bytes = path.read_bytes()
    def projected(task):
        if task['id'] == target['id']:
            reached['projection'] += 1
        return original_projection(task)
    def loaded(**kwargs):
        try:
            return original_loader(**kwargs)
        except ValueError as error:
            if kwargs.get('receipt_id') == receipt['id']:
                reached['loader_errors'].append(getattr(error, 'code', None))
            raise
    def handoff(tid, *args, **kwargs):
        if tid == target['id'] and kwargs.get('status') == 'completed':
            reached['handoff'] += 1
            if fault == 'result_bytes':
                path.write_bytes(original_bytes + b'\n')
            else:
                actual = manager.get(tid)
                actual['plan_sha256'] = 'sha256:' + '0' * 64
                manager._save(actual)  # Real isolated task artifact tamper, no mocked guard result.
        return original_update(tid, *args, **kwargs)
    monkeypatch.setattr(manager, '_task_delivery_projection', projected)
    monkeypatch.setattr(manager, 'update', handoff)
    monkeypatch.setattr(facts, '_load_receipt_result_originals', loaded)
    try:
        if route == 'before':
            result = _before()(manager, loop.session_id)
        elif route == 'current':
            result = manager.reconcile_deliveries(loop.session_id)
        else:
            result = manager.update(target['id'], status='completed', completed_by='verified_deliveries')
        assert result == ([] if route != 'direct' else None)
        assert reached['handoff'] == 1
        assert reached['projection'] == (2 if route == 'before' else 1)
        actual = manager.get(target['id'])
        assert actual['status'] == 'in_progress' and actual['completed_by'] == ''
        if fault == 'result_bytes':
            assert path.read_bytes() == original_bytes + b'\n'
            assert 'result_file_digest' in reached['loader_errors']
        else:
            assert actual['plan_sha256'] == 'sha256:' + '0' * 64
        (tmp_path / 'completion-owner-fresh-refusal.json').write_text(json.dumps({
            'route': route, 'fault': fault, 'reached': reached, 'actual_task': actual,
            'original_receipt_id': receipt['id'], 'detail_path': str(path),
            'original_bytes_sha256': hashlib.sha256(original_bytes).hexdigest(),
            'observed_bytes_sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'Provider': 0}, ensure_ascii=False), 'utf-8')
    finally:
        path.write_bytes(original_bytes)



@pytest.mark.parametrize('fault', ['source_bytes', 'plan_binding'])
def test_task_projection_rechecks_original_after_last_shared_trust_read(engine, monkeypatch, fault):
    from data_agent.agent import artifact_refs
    from data_agent.agent.publication import deliveries
    from tests.test_snapshot_read_proof_boundaries import _same_stat_change

    loop, _, manager, target, _ = _subject(engine)
    _reopen(manager, target)
    ref = next(row for row in loop.context.analysis_state.dataset_contracts
               if row['dataset'] == 'native_child')
    path = Path(ref['artifact_path'])
    raw = path.read_bytes()
    state = loop.context.analysis_state
    original_plan = deepcopy(state.analysis_plan)
    original_projection = deliveries.project_deliveries
    original_finish = _owner_data_agent_agent_publication_source_archives._CollectTrustReadProof.finish
    attempts = []
    fences = []

    def project_then_change(*args, **kwargs):
        projected = original_projection(*args, **kwargs)
        proof = kwargs.get('_trust_read_proof')
        if proof is not None:
            gaps = [projected[1][key]['gap'] for key in target['required_delivery_ids']]
            attempts.append((proof._reuse, gaps))
            if proof._reuse:
                assert proof._reused and all(gap is None for gap in gaps)
                if fault == 'source_bytes':
                    _same_stat_change(path)
                else:
                    state.analysis_plan['plan_sha256'] = 'sha256:' + '0' * 64
        return projected

    def observe_fence(proof):
        stable = original_finish(proof)
        fences.append((proof._reuse, stable))
        return stable

    monkeypatch.setattr(deliveries, 'project_deliveries', project_then_change)
    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives._CollectTrustReadProof, 'finish', observe_fence)
    try:
        assert manager.update(target['id'], status='completed', completed_by='verified_deliveries') is None
        if fault == 'source_bytes':
            assert [reuse for reuse, _ in attempts] == [True, False]
            assert any(gap is not None for gap in attempts[1][1])
            assert fences == [(True, False), (False, True)]
        else:
            # The old task/plan pair is refused before another collection.
            assert [reuse for reuse, _ in attempts] == [True]
            assert fences == [(True, False)]
        actual = manager.get(target['id'])
        assert actual['status'] == 'in_progress' and actual['completed_by'] == ''
    finally:
        path.write_bytes(raw)
        state.analysis_plan = original_plan
