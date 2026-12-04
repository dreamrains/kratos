"""Independent boundaries for one collect-products read proof.

All successful views below come from real load/analysis/transform producers and
their original files. Hooks change actual inputs after real reads; none supplies
a successful proof or derives the numerical oracle from a produced answer.
"""

from data_agent.session.history import committed_answer_refs
from tests.support.publication_runtime import declare_review_original
import data_agent.agent.publication.source_archives as _owner_data_agent_agent_publication_source_archives
import data_agent.agent.publication.snapshots as _owner_data_agent_agent_publication_snapshots
import data_agent.agent.publication.products as _owner_data_agent_agent_publication_products
from data_agent.agent.publication import runtime as _publication_owner
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from copy import deepcopy
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine, execute
from tests.support.publication_runtime import request, draft
from tests.support.publication_inputs import load_original_input


def _source(engine, tmp_path, *, formal=True):
    loop, cfg = engine
    frame = pd.DataFrame({'amount': [10., 20.], 'currency': ['CNY', 'CNY']})
    source = tmp_path / 'proof-source.csv'
    frame.to_csv(source, index=False)
    receipt, loaded = load_original_input(loop, source, 'orders', action='reload_data')
    assert receipt and 'error' not in loaded and loaded.get('status') == 'loaded' and loaded.get('dataset') == 'orders', loaded
    identity = loop.context.workspace._publication_data_identity('orders')
    assert identity and loop.context.workspace._publication_persisted_identity_matches('orders', identity)
    state = loop.context.analysis_state
    ref = next(r for r in state.cleaning_logs if r['dataset'] == 'orders')
    if formal:
        from tests.support.publication_runtime import native_operation_request, native_tool_receipt
        from data_agent.llm.client import ToolCall
        calls = [ToolCall('proof-start', 'start_analysis', {'datasets': ['orders']}),
                 ToolCall('proof-describe', 'describe_dataset',
                          {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})]
        native_operation_request(loop, '报告orders的amount合计和当前记录数，保持原始数值及未知单位边界。',
                                 [call.name for call in calls], proposed=calls)
        for call in calls:
            receipt, result = native_tool_receipt(loop, 'automatic', call.name, call.arguments)
            assert receipt, result
    return loop, cfg, ref


def _amounts(claims):
    return [c for c in claims if c.get('target', {}).get('metric') == 'amount'
            and c.get('target', {}).get('statistic') == 'sum']


def _same_stat_change(path):
    """Keep JSON meaning, byte count and timestamp; change the real byte SHA."""
    path = Path(path)
    raw = path.read_bytes()
    before = path.stat()
    assert b'\n ' in raw
    changed = raw.replace(b'\n ', b' \n', 1)
    assert len(changed) == len(raw) and changed != raw and json.loads(changed) == json.loads(raw)
    path.write_bytes(changed)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    return raw


def test_same_call_byte_change_with_restored_stat_invalidates_real_trust_hit(engine, tmp_path):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
    try:
        first = hydrate_refs([ref], trust_records=True, read_proof=proof)
        assert first[0]['trust_resolution']['status'] == 'current'
        _same_stat_change(ref['artifact_path'])
        # The implementation may defer hit invalidation to the final fence,
        # but it must never certify this changed collection as stable.
        hydrate_refs([ref], trust_records=True, read_proof=proof)
        assert proof.finish() is False
        assert hydrate_refs([ref], trust_records=True)[0]['trust_resolution']['status'] == 'unassessed'
    finally:
        proof.close()


def test_collect_fence_rebuilds_from_unfiltered_products_after_real_byte_change(engine, tmp_path, monkeypatch):
    from data_agent.agent import artifact_refs
    from data_agent.agent.publication.products import collect_products

    loop, _, ref = _source(engine, tmp_path)
    assert [c['value'] for c in _amounts(collect_products(loop.context.analysis_state, loop.session_id)[0])] == [30.]
    original = _owner_data_agent_agent_publication_source_archives.trust_delivery_gap
    changed = []
    def after_real_projection(*args, **kwargs):
        result = original(*args, **kwargs)
        if not changed:
            changed.append(_same_stat_change(ref['artifact_path']))
        return result
    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, 'trust_delivery_gap', after_real_projection)
    claims, _, gaps, _, _ = collect_products(loop.context.analysis_state, loop.session_id)
    assert changed and not _amounts(claims)
    assert any(g.get('code') == 'source_trust' and 'orders' in g.get('datasets', []) for g in gaps)


def test_collect_group_snapshot_rechecks_unassessed_original_recovered_mid_projection(engine, tmp_path, monkeypatch):
    from data_agent.agent import artifact_refs
    from data_agent.agent.publication.products import collect_products

    loop, _, ref = _source(engine, tmp_path)
    state = loop.context.analysis_state
    expected = collect_products(state, loop.session_id)
    assert [claim['value'] for claim in _amounts(expected[0])] == [30.]
    path = Path(ref['artifact_path'])
    raw = _same_stat_change(path)
    original = _owner_data_agent_agent_publication_source_archives.trust_delivery_gap
    observed = []

    def restore_after_actual_gap(*args, **kwargs):
        gap = original(*args, **kwargs)
        if gap and not observed:
            observed.append(gap)
            path.write_bytes(raw)
        return gap

    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, 'trust_delivery_gap', restore_after_actual_gap)
    assert collect_products(state, loop.session_id) == expected
    assert len(observed) == 1 and 'trust_record_unassessed' in observed[0]['reason']


@pytest.mark.parametrize('fault', ['parent_version', 'child_version', 'original_permission', 'duplicate_receipt'])
def test_child_proof_hit_cannot_survive_actual_parent_child_or_owner_change(engine, tmp_path, fault):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs
    from tests.support.slice3_publication import _p1_original_call
    from tests.support.source_units import _ac25_remaining_transform_input

    loop, _ = engine
    names, frames, arguments, _, _ = _ac25_remaining_transform_input('merge')
    for name, frame in zip(names, frames):
        path = tmp_path / (name + '.csv')
        frame.to_csv(path, index=False)
        loaded_id, loaded = load_original_input(loop, path, name)
        assert loaded_id and 'error' not in loaded and loaded.get('status') == 'loaded' and loaded.get('dataset') == name, loaded
    request(loop, '生成真实双父合并对象，保留全部父源、参数及权限。',
        {'kind': 'operation', 'scope': {'datasets': names,
            'operation': {'action': 'transform_data', 'arguments': arguments}}})
    receipt_id, result, _ = _p1_original_call(loop, 'registry', 'transform_data', arguments)
    assert receipt_id and 'error' not in result and result['dataset'] == 'current_child'
    state = loop.context.analysis_state
    refs = [r for r in state.dataset_contracts if r['dataset'] == 'current_child']
    assert len(refs) == 1
    receipt = next(r for r in state.tool_receipts if r['id'] == receipt_id)
    proof = begin_collect_read_proof(state, loop.session_id,metadata_selection=None)
    try:
        assert hydrate_refs(refs, trust_records=True, read_proof=proof)[0]['trust_resolution']['status'] == 'current'
        if fault in {'parent_version', 'child_version'}:
            from tests.support.source_units import external_source_write
            external_source_write(loop,'costs' if fault=='parent_version' else 'current_child',frames[1].assign(cost=[99.,99.,99.]) if fault=='parent_version' else pd.DataFrame({'amount':[-1.]}))
        elif fault == 'original_permission':
            receipt['operation_binding']['permission_scope'] = 'another_permission'
        else:
            state.tool_receipts.append(deepcopy(receipt))
        hydrate_refs(refs, trust_records=True, read_proof=proof)
        assert proof.finish() is False
        assert hydrate_refs(refs, trust_records=True)[0]['trust_resolution']['status'] == 'unassessed'
    finally:
        proof.close()


def test_changed_reference_alias_cannot_reuse_the_prior_current_projection(engine, tmp_path):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
    try:
        assert hydrate_refs([ref], trust_records=True, read_proof=proof)[0]['trust_resolution']['status'] == 'current'
        ref['host_aliases'] = []  # Corrupt the host reference, never the authoritative original.
        second = hydrate_refs([ref], trust_records=True, read_proof=proof)
        assert second[0]['trust_resolution']['status'] == 'unassessed'
        assert proof.finish() is False
    finally:
        proof.close()


def test_new_source_reference_group_uses_fresh_supersession_inside_same_proof(engine, tmp_path):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs

    loop, _, _ = _source(engine, tmp_path, formal=False)
    state = loop.context.analysis_state
    original = [r for r in state.dataset_contracts if r['dataset'] == 'orders']
    proof = begin_collect_read_proof(state, loop.session_id,metadata_selection=None)
    try:
        first = hydrate_refs(original, trust_records=True, read_proof=proof)
        assert any(v['trust_resolution']['status'] == 'current' for v in first)
        old_version = original[0]['source_binding']['data_identity']['version_id']
        replacement = tmp_path / 'replacement.csv'
        pd.DataFrame({'amount': [10., 20., 30.], 'currency': ['CNY']*3}).to_csv(replacement, index=False)
        loaded_id, loaded = load_original_input(loop, replacement, 'orders', action='reload_data')
        assert loaded_id and 'error' not in loaded and loaded.get('status') == 'loaded' and loaded.get('dataset') == 'orders', loaded
        refs = [r for r in state.dataset_contracts if r['dataset'] == 'orders']
        reused = hydrate_refs(refs, trust_records=True, read_proof=proof)
        fresh = hydrate_refs(refs, trust_records=True)
        assert reused == fresh
        assert any(v['trust_resolution']['status'] == 'current' for v in fresh)
        current_orders = [v for v in fresh if v['dataset'] == 'orders'
                          and v['trust_resolution']['status'] == 'current']
        assert current_orders and all(v['source_binding']['data_identity']['version_id'] != old_version
                                      for v in current_orders)
        assert proof.finish() is False
    finally:
        proof.close()


def test_unassessed_original_is_not_cached_as_a_success_or_a_sticky_failure(engine, tmp_path):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    path = Path(ref['artifact_path'])
    raw = _same_stat_change(path)
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
    try:
        bad = hydrate_refs([ref], trust_records=True, read_proof=proof)
        assert bad[0]['trust_resolution']['status'] == 'unassessed'
        path.write_bytes(raw)
        recovered = hydrate_refs([ref], trust_records=True, read_proof=proof)
        assert recovered[0]['trust_resolution']['status'] == 'current'
        assert proof.finish() is False
    finally:
        proof.close()


def test_finish_rechecks_seen_unassessed_input_recovered_after_last_hit(engine, tmp_path):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs

    loop, _, good = _source(engine, tmp_path)
    state = loop.context.analysis_state
    other = next(r for r in state.dataset_contracts if r['dataset'] == 'orders')
    path = Path(other['artifact_path'])
    raw = _same_stat_change(path)
    frozen_refs = deepcopy([good, other])
    proof = begin_collect_read_proof(state, loop.session_id,metadata_selection=None)
    try:
        before = hydrate_refs([good, other], trust_records=True, read_proof=proof)
        assert [v['trust_resolution']['status'] for v in before] == ['current', 'unassessed']
        hydrate_refs([good], trust_records=True, read_proof=proof)  # Last successful hit.
        path.write_bytes(raw)  # Only the failed original recovers; expected refs/SHA are unchanged.
        assert [good, other] == frozen_refs
        assert proof.finish() is False
    finally:
        proof.close()


def test_returned_hydrated_projection_cannot_mutate_another_hit_or_original(engine, tmp_path):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    raw = Path(ref['artifact_path']).read_bytes()
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
    try:
        first = hydrate_refs([ref], trust_records=True, read_proof=proof)
        expected = deepcopy(first)
        first[0]['summary']['needs_confirmation'] = 999
        first[0]['decisions'].append({'column': 'invented', 'decision_type': 'blocked'})
        first[0]['source_binding']['permission_scope']['project_root'] = 'invented'
        assert hydrate_refs([ref], trust_records=True, read_proof=proof) == expected
        assert ref['source_binding'] == expected[0]['source_binding']
        assert Path(ref['artifact_path']).read_bytes() == raw
        assert proof.finish() is True
    finally:
        proof.close()


@pytest.mark.parametrize('boundary', ['new_collect', 'issued_view', 'before_commit'])
@pytest.mark.parametrize('fault', ['source_bytes', 'result_bytes', 'execution_binding_bytes'])
def test_later_publication_boundary_reloads_changed_originals(engine, tmp_path, boundary, fault):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import PreparedDraft, ContractError

    loop, cfg, ref = _source(engine, tmp_path, formal=boundary != 'before_commit')
    state = loop.context.analysis_state
    mutated = []
    def change_actual_original():
        if fault == 'source_bytes':
            path = Path(ref['artifact_path'])
            raw = path.read_bytes()
            _same_stat_change(path)
        else:
            receipt = next(r for r in reversed(state.tool_receipts) if r['tool_name'] == 'describe_dataset')
            original_ref = receipt['detail_ref' if fault == 'result_bytes' else 'execution_binding_ref']
            path = cfg.sessions_resolved / loop.session_id / original_ref['path']
            raw = path.read_bytes()
            import hashlib
            assert original_ref['sha256'] == 'sha256:' + hashlib.sha256(raw).hexdigest()
            path.write_bytes(raw + b'\n')
        (tmp_path / ('late-original-' + fault + '.bin')).write_bytes(raw)
        assert path.read_bytes() != raw
        mutated.append(path)
    if boundary == 'before_commit':
        from tests.test_native_business_contracts import run
        from unittest.mock import patch
        real_commit = runtime._commit
        changed = []

        def change_at_commit(owner, message, body):
            candidate = owner._accepted_answer
            assert [claim['value'] for claim in _amounts(candidate['source_snapshot']['claims'])] == [30.]
            change_actual_original()
            changed.append(candidate['answer_id'])
            return real_commit(owner, message, body)

        with patch.object(runtime, '_commit', change_at_commit):
            _, result = run(loop, '报告orders的amount合计和当前记录数，保持原始数值及未知单位边界。', [
                ('start_analysis', {'datasets': ['orders']}),
                ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})],
                batch_actions=True)
        assert len(changed) == len(mutated) == 1, result
        for reference in committed_answer_refs(state.session_id):
            assert reference['answer_id'] != changed[0]
            saved = accepted_answer_owner.read_answer(loop.session_id, reference)
            assert not _amounts(saved['source_snapshot']['claims'])
            assert all(outcome['status'] != 'answered' for outcome in saved['requirement_outcomes'])
        return
    first = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    assert [c['value'] for c in _amounts(first.as_dict()['claims'])] == [30.]
    change_actual_original()
    assert len(mutated) == 1
    if boundary == 'new_collect':
        assert not _amounts(_owner_data_agent_agent_publication_products.collect_products(state, loop.session_id)[0])
    else:
        with pytest.raises(ContractError):
            _publication_owner.publish(loop, PreparedDraft(draft(first), first.digest))
        assert not committed_answer_refs(state.session_id)


def test_native_cold_read_has_no_warm_collect_proof_authority(engine, tmp_path):
    from contextvars import Context
    from data_agent.agent.context import get_current_context, use_agent_context
    from data_agent.agent.publication.products import collect_products
    from data_agent.web.agent_manager import AgentManager
    from tests.test_native_business_contracts import run

    loop, _, ref = _source(engine, tmp_path, formal=False)
    _, result = run(loop, '报告orders的amount合计，保留源单位未知边界。', [
        ('start_analysis', {'datasets': ['orders']}),
        ('describe_dataset', {'name': 'orders', 'record_count': False, 'sum_columns': ['amount']})],
        batch_actions=True)
    assert committed_answer_refs(loop.session_id), result
    assert [c['value'] for c in _amounts(collect_products(loop.context.analysis_state, loop.session_id)[0])] == [30.]
    warm_context = get_current_context()
    assert warm_context is loop.context
    def cold_read():
        # A real cold request has no active warm-turn authority to replace.
        manager = AgentManager(client_factory=lambda **kwargs: object(),
                               auxiliary_client_factory=lambda: object())
        cold = manager.get_or_create(session_id=loop.session_id)
        assert cold is not loop
        with use_agent_context(cold.context):
            target,=[r for r in cold.context.analysis_state.tool_receipts if r['tool_name']=='describe_dataset']
            # Select this exact existing receipt's business for read-only
            # metadata, as the isolated receipt reader does. No turn executes.
            cold.context.turn_requirement_ids=list(target['requirement_ids'])
            assert cold.context.workspace_scope.phase=='idle'
            assert [c['value'] for c in _amounts(collect_products(cold.context.analysis_state, cold.session_id)[0])] == [30.]
            _same_stat_change(ref['artifact_path'])
            claims, _, gaps, _, _ = collect_products(cold.context.analysis_state, cold.session_id)
            assert not _amounts(claims)
            assert any(g.get('code') == 'source_trust' for g in gaps)
            assert cold.context.workspace_scope.phase=='idle'
    Context().run(cold_read)
    assert get_current_context() is warm_context


def test_current_snapshot_cannot_be_constructed_from_unchecked_encoded_bytes():
    from data_agent.agent.publication.contracts import HostSnapshot
    with pytest.raises(TypeError, match='freeze_host_snapshot'):
        HostSnapshot('{"claims":[]}')
