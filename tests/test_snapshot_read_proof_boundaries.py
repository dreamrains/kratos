"""Independent boundaries for one collect-products read proof.

All successful views below come from real load/analysis/transform producers and
their original files. Hooks change actual inputs after real reads; none supplies
a successful proof or derives the numerical oracle from a produced answer.
"""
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


def _source(engine, tmp_path, *, formal=True):
    from data_agent.tools.data_io import reload_data

    loop, cfg = engine
    frame = pd.DataFrame({'amount': [10., 20.], 'currency': ['CNY', 'CNY']})
    source = tmp_path / 'proof-source.csv'
    frame.to_csv(source, index=False)
    loaded = json.loads(reload_data(str(source), 'orders'))
    assert 'error' not in loaded and loaded.get('status') == 'loaded' and loaded.get('dataset') == 'orders', loaded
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
    from data_agent.tools.data_io import load_data
    from tests.support.slice3_publication import _p1_original_call
    from tests.support.source_units import _ac25_remaining_transform_input

    loop, _ = engine
    names, frames, arguments, _, _ = _ac25_remaining_transform_input('merge')
    for name, frame in zip(names, frames):
        path = tmp_path / (name + '.csv')
        frame.to_csv(path, index=False)
        loaded = json.loads(load_data(str(path), name))
        assert 'error' not in loaded and loaded.get('status') == 'loaded' and loaded.get('dataset') == name, loaded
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
            loop.prepare_for_bound_upload()
            if fault == 'parent_version':
                loop.context.workspace.add('costs', frames[1].assign(cost=[99., 99., 99.]))
            else:
                loop.context.workspace.add('current_child', pd.DataFrame({'amount': [-1.]}))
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
    from data_agent.tools.data_io import reload_data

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
        loop.prepare_for_bound_upload()
        loaded = json.loads(reload_data(str(replacement), 'orders'))
        assert 'error' not in loaded and loaded.get('status') == 'loaded' and loaded.get('dataset') == 'orders', loaded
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
def test_later_publication_boundary_reloads_changed_originals(engine, tmp_path, boundary):
    from data_agent.agent.publication import runtime
    from data_agent.agent.publication.contracts import PreparedDraft, ContractError

    loop, _, ref = _source(engine, tmp_path, formal=boundary != 'before_commit')
    state = loop.context.analysis_state
    if boundary == 'before_commit':
        from tests.test_native_business_contracts import run
        from unittest.mock import patch
        real_commit = runtime._commit
        changed = []

        def change_at_commit(owner, message, body):
            candidate = owner._accepted_answer
            assert [claim['value'] for claim in _amounts(candidate['source_snapshot']['claims'])] == [30.]
            _same_stat_change(ref['artifact_path'])
            changed.append(candidate['answer_id'])
            return real_commit(owner, message, body)

        with patch.object(runtime, '_commit', change_at_commit):
            _, result = run(loop, '报告orders的amount合计和当前记录数，保持原始数值及未知单位边界。', [
                ('start_analysis', {'datasets': ['orders']}),
                ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})],
                bind_business=False, batch_actions=True)
        assert len(changed) == 1, result
        for reference in state.accepted_answers:
            assert reference['answer_id'] != changed[0]
            saved = accepted_answer_owner.read_answer(loop.session_id, reference)
            assert not _amounts(saved['source_snapshot']['claims'])
            assert all(outcome['status'] != 'answered' for outcome in saved['requirement_outcomes'])
        return
    first = _owner_data_agent_agent_publication_snapshots.snapshot_for_turn(loop)
    assert [c['value'] for c in _amounts(first.as_dict()['claims'])] == [30.]
    _same_stat_change(ref['artifact_path'])
    if boundary == 'new_collect':
        assert not _amounts(_owner_data_agent_agent_publication_products.collect_products(state, loop.session_id)[0])
    else:
        with pytest.raises(ContractError):
            _publication_owner.publish(loop, PreparedDraft(draft(first), first.digest))
        assert not state.accepted_answers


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
        bind_business=False, batch_actions=True)
    assert loop.context.analysis_state.accepted_answers, result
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
            assert [c['value'] for c in _amounts(collect_products(cold.context.analysis_state, cold.session_id)[0])] == [30.]
            _same_stat_change(ref['artifact_path'])
            claims, _, gaps, _, _ = collect_products(cold.context.analysis_state, cold.session_id)
            assert not _amounts(claims)
            assert any(g.get('code') == 'source_trust' for g in gaps)
    Context().run(cold_read)
    assert get_current_context() is warm_context


def _assert_original_legacy_plan_receipt(loop, cfg, receipt):
    """Observe actual component receipt/state; never remove a sealed field."""
    import hashlib
    assert "plan_artifact_locator" not in receipt
    actual = [r for r in loop.context.analysis_state.tool_receipts if r["id"] == receipt["id"]]
    assert len(actual) == 1 and "plan_artifact_locator" not in actual[0]
    if actual[0].get("product_ref"):
        ref = actual[0]["product_ref"]
        raw = (cfg.sessions_resolved / loop.session_id / ref["path"]).read_bytes()
        assert "sha256:" + hashlib.sha256(raw).hexdigest() == ref["sha256"]
        sealed = json.loads(raw)
        assert sealed["receipt"]["id"] == receipt["id"]
        assert "plan_artifact_locator" not in sealed["receipt"]


def _historical_execution_plan(engine, tmp_path, monkeypatch=None):
    """A real receipt whose registered plan has earlier and later revisions."""
    from data_agent.session.history import list_artifacts

    loop, cfg, _ = _source(engine, tmp_path, formal=False)
    for index in range(2):
        request(loop, f'先前请求{index}：报告orders记录数。',
                {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    request(loop, '报告orders的amount原合计30，不改来源和未知单位边界。',
            {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}})
    receipt_id, result = execute(loop, 'describe_dataset',
                                 {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})
    assert next(row for row in result['field_statistics'] if row['name'] == 'amount')['stats']['sum'] == 30.
    state = loop.context.analysis_state
    actual_receipt = next(r for r in state.tool_receipts if r['id'] == receipt_id)
    _assert_original_legacy_plan_receipt(loop, cfg, actual_receipt)
    receipt = deepcopy(actual_receipt)
    plan = deepcopy(state.analysis_plan)
    request(loop, '后续独立请求：仍报告orders记录数。',
            {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    assert state.analysis_plan['id'] != receipt['plan_id']
    own = cfg.sessions_resolved / loop.session_id
    prefix = 'sessions/' + loop.session_id + '/'
    originals = []
    for row in list_artifacts(loop.session_id):
        if row.get('type') != 'analysis_plan':
            continue
        assert row['path'].startswith(prefix)
        path = own / row['path'][len(prefix):]
        body = json.loads(path.read_bytes())
        if body.get('id') == receipt['plan_id'] and body.get('plan_sha256') == receipt['plan_sha256']:
            originals.append(path)
    assert len(originals) == 1
    _assert_original_legacy_plan_receipt(loop, cfg, receipt)
    if monkeypatch is not None:
        from data_agent.agent.publication import facts
        original_load = facts.load_execution_plan
        def observe_actual_legacy_state_reader(context, candidate):
            if candidate.get("id") == receipt_id:
                _assert_original_legacy_plan_receipt(loop, cfg, candidate)
            return original_load(context, candidate)
        # Original tests imported the direct plan reader before this hook.
        # Actual load_receipt_result resolves this module-global reader and
        # therefore observes its true state-owned nohint receipt as well.
        monkeypatch.setattr(facts, "load_execution_plan", observe_actual_legacy_state_reader)
    return loop, cfg, receipt, plan, originals[0]


def _register_execution_plan_variant(loop, cfg, plan):
    from data_agent.tools.analysis_flow import _write_analysis_artifact

    stored = _write_analysis_artifact('analysis_plan', plan)
    assert 'error' not in stored
    prefix = 'sessions/' + loop.session_id + '/'
    assert stored['saved'].startswith(prefix)
    return cfg.sessions_resolved / loop.session_id / stored['saved'][len(prefix):]


def test_execution_plan_matching_headers_only_prioritize_complete_real_validation(engine, tmp_path, monkeypatch):
    from data_agent.agent import analysis_plan_contracts
    from data_agent.agent.publication.facts import load_execution_plan, load_receipt_result

    loop, cfg, receipt, target, _ = _historical_execution_plan(engine, tmp_path, monkeypatch)
    equivalent = deepcopy(target)
    equivalent['created_at'] = '2026-10-27 00:00:01'
    actual = analysis_plan_contracts.validate_analysis_plan_contract
    checked = actual(equivalent)
    assert checked.ok and checked.plan['id'] == target['id'] and checked.plan['plan_sha256'] == target['plan_sha256']
    _register_execution_plan_variant(loop, cfg, equivalent)
    calls = []
    def counted(plan, **kwargs):
        calls.append(deepcopy(plan))
        return actual(plan, **kwargs)
    monkeypatch.setattr(analysis_plan_contracts, 'validate_analysis_plan_contract', counted)
    selected = load_execution_plan(loop.context, receipt)
    assert len(calls) == 1
    assert calls[0]['id'] == receipt['plan_id'] and calls[0]['plan_sha256'] == receipt['plan_sha256']
    assert selected['id'] == target['id'] and selected['plan_sha256'] == target['plan_sha256']
    assert selected['created_at'] in {target['created_at'], equivalent['created_at']}
    _, _, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
    assert next(row for row in result['field_statistics'] if row['name'] == 'amount')['stats']['sum'] == 30.


def test_execution_plan_missing_or_wrong_digest_uses_full_normalized_fallback(engine, tmp_path, monkeypatch):
    from data_agent.agent import analysis_plan_contracts
    from data_agent.agent.publication.facts import load_execution_plan, load_receipt_result

    loop, cfg, receipt, target, original_path = _historical_execution_plan(engine, tmp_path, monkeypatch)
    # Keep every registered file, but make the original byte proof unavailable.
    # Each replacement below is separately registered with its actual byte SHA.
    _same_stat_change(original_path)
    actual = analysis_plan_contracts.validate_analysis_plan_contract
    calls = []
    def counted(plan, **kwargs):
        calls.append(deepcopy(plan))
        return actual(plan, **kwargs)
    monkeypatch.setattr(analysis_plan_contracts, 'validate_analysis_plan_contract', counted)
    for header in ('missing', 'wrong'):
        variant = deepcopy(target)
        if header == 'missing':
            variant.pop('plan_sha256')
        else:
            variant['plan_sha256'] = 'sha256:' + '0' * 64
        checked = actual(variant)
        assert checked.ok and checked.plan['id'] == receipt['plan_id'] and checked.plan['plan_sha256'] == receipt['plan_sha256']
        path = _register_execution_plan_variant(loop, cfg, variant)
        calls.clear()
        selected = load_execution_plan(loop.context, receipt)
        assert len(calls) > 1  # Earlier unrelated originals were fully normalized.
        assert selected['id'] == target['id'] and selected['plan_sha256'] == target['plan_sha256']
        _, _, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
        assert next(row for row in result['field_statistics'] if row['name'] == 'amount')['stats']['sum'] == 30.
        _same_stat_change(path)  # The following call cannot borrow this success.


def test_execution_plan_forged_header_cannot_override_body_bytes_or_owner(engine, tmp_path, monkeypatch):
    from data_agent.agent import analysis_plan_contracts
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.context import AgentContext, use_agent_context
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.publication.facts import load_execution_plan, load_receipt_result

    loop, cfg, receipt, target, original_path = _historical_execution_plan(engine, tmp_path, monkeypatch)
    forged = deepcopy(target)
    forged['goal'] = '伪造匹配头，实际业务正文已变更。'
    actual = analysis_plan_contracts.validate_analysis_plan_contract
    checked = actual(forged)
    assert checked.ok and checked.plan['plan_sha256'] != receipt['plan_sha256']
    forged_path = _register_execution_plan_variant(loop, cfg, forged)
    manifest = cfg.sessions_resolved / loop.session_id / 'artifacts.json'
    entries = json.loads(manifest.read_bytes())
    forged_entry = next(e for e in entries if e['path'].endswith('/' + forged_path.name))
    # A registered, genuinely SHA-bound malicious candidate is searched first.
    # Its matching stored header cannot stand in for complete normalization.
    manifest.write_text(json.dumps([forged_entry] + [e for e in entries if e is not forged_entry],
                                   ensure_ascii=False, indent=2), encoding='utf-8')
    calls = []
    def counted(plan, **kwargs):
        calls.append(deepcopy(plan))
        return actual(plan, **kwargs)
    monkeypatch.setattr(analysis_plan_contracts, 'validate_analysis_plan_contract', counted)
    selected = load_execution_plan(loop.context, receipt)
    assert calls[0]['goal'] == forged['goal'] and len(calls) == 2
    assert selected['goal'] == target['goal'] and selected['plan_sha256'] == target['plan_sha256']
    original = _same_stat_change(original_path)
    assert load_execution_plan(loop.context, receipt) == {}
    with pytest.raises(ContractError) as rejected:
        load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
    assert rejected.value.code == 'execution_plan_binding'
    original_path.write_bytes(original)
    from contextvars import Context
    from data_agent.agent.context import get_current_context
    parent_context = get_current_context()
    foreign = AgentContext(session_id='foreign_plan_reader', analysis_state=AnalysisSessionState('foreign_plan_reader'))
    def foreign_read():
        with use_agent_context(foreign):
            assert load_execution_plan(loop.context, receipt) == {}
    Context().run(foreign_read)
    assert get_current_context() is parent_context
    assert load_execution_plan(loop.context, receipt)['plan_sha256'] == target['plan_sha256']
    _, _, result, _ = load_receipt_result(session_id=loop.session_id, receipt_id=receipt['id'])
    assert next(row for row in result['field_statistics'] if row['name'] == 'amount')['stats']['sum'] == 30.


def test_execution_plan_rechecks_parse_bytes_after_actual_artifact_verification(engine, tmp_path, monkeypatch):
    from data_agent.agent.publication import facts

    loop, _, receipt, target, original_path = _historical_execution_plan(engine, tmp_path, monkeypatch)
    original_resolve = facts.resolve_artifact
    changed = []
    def verified_then_changed(**kwargs):
        proof = original_resolve(**kwargs)
        if kwargs['path'].endswith('/' + original_path.name) and not changed:
            changed.append(_same_stat_change(original_path))
        return proof
    monkeypatch.setattr(facts, 'resolve_artifact', verified_then_changed)
    assert facts.load_execution_plan(loop.context, receipt) == {}
    assert len(changed) == 1
    original_path.write_bytes(changed[0])
    # A subsequent call still delegates verification and normalization anew.
    selected = facts.load_execution_plan(loop.context, receipt)
    assert selected['id'] == target['id'] and selected['plan_sha256'] == target['plan_sha256']


def _locator_native_result(engine, tmp_path, monkeypatch, *, metadata_available=True,
                           historical=False, observe_first_seal=False):
    """One real native producer; hooks observe or remove optional metadata only."""
    import hashlib
    from data_agent.session import history
    from data_agent.agent.publication import products
    from data_agent.agent.publication import turns
    from tests.test_native_business_contracts import PublicModel
    from tests.test_filter_scope_proof import _run_filter_actions

    loop, cfg, _ = _source(engine, tmp_path, formal=False)
    if historical:
        for index in range(2):
            request(loop, f'定位器原先请求{index}：报告orders记录数。',
                {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    # Register the existing source in a preceding native transaction. The
    # literal historical question remains intact and selects that business
    # explicitly before producing the locator-bearing result.
    _, ((started_id, started),) = _run_filter_actions(loop, '为orders登记当前定位器核验业务。', [
        ('start_analysis', {'datasets': ['orders']})])
    assert started_id and started['status'] == 'started'
    model = PublicModel([('continue_analysis', {}),
        ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})], batch_actions=True)
    model.bind_new_business = False
    content = '报告orders的amount原合计30和记录数2，保持原始数值及未知单位边界。'
    model.content = content
    original_chat = model.chat
    requests = []
    def observed_chat(messages, system='', tools=None, **kwargs):
        requests.append(deepcopy({'messages': messages, 'system': system, 'tools': tools}))
        return original_chat(messages, system=system, tools=tools, **kwargs)
    model.chat = observed_chat
    loop.client = loop.auxiliary_llm_client = model
    original_metadata = history._registered_analysis_plan_locator
    original_seal = products.seal_products
    original_admission = turns.admit_native_call
    metadata_observations, seals = [], []
    admissions = []
    def observed_admission(owner, frame, call, tool, arguments, **kwargs):
        result = original_admission(owner, frame, call, tool, arguments, **kwargs)
        if call.name == 'describe_dataset':
            admissions.append(result is True)
        return result
    def metadata_unavailable(*args, **kwargs):
        observed = original_metadata(*args, **kwargs)
        metadata_observations.append(deepcopy(observed))
        return None  # Only optional metadata unavailable; original registration ran.
    def first_seal(owner, receipt):
        before = deepcopy(receipt)
        result = original_seal(owner, receipt)
        if receipt.get('tool_name') == 'describe_dataset':
            seals.append({'before': before, 'after': deepcopy(receipt), 'result': result})
        return result
    with monkeypatch.context() as hook:
        if not metadata_available:
            hook.setattr(history, '_registered_analysis_plan_locator', metadata_unavailable)
        if observe_first_seal:
            hook.setattr(products, 'seal_products', first_seal)
            hook.setattr(turns, 'admit_native_call', observed_admission)
        declare_review_original(loop,original=content)
        answer_result = loop.run_turn_structured(content)
    if observe_first_seal:
        assert admissions == [True]
        for row in seals:
            row['formal_admission_is_original_True'] = True
    state = loop.context.analysis_state
    receipts = [r for r in state.tool_receipts if r.get('tool_name') == 'describe_dataset']
    assert len(receipts) == 1, answer_result
    receipt = receipts[0]
    assert bool(receipt.get('plan_artifact_locator')) is metadata_available
    if not metadata_available:
        assert metadata_observations and all(type(x) is dict for x in metadata_observations)
    own = cfg.sessions_resolved / loop.session_id
    detail = json.loads((own / receipt['detail_ref']['path']).read_bytes())
    assert next(row for row in detail['field_statistics'] if row['name'] == 'amount')['stats']['sum'] == 30.
    registered = [row for row in history.list_artifacts(loop.session_id)
        if row.get('type') == 'analysis_plan'
        and row.get('sha256') == 'sha256:' + hashlib.sha256(
            (own / row['path'].split('/', 2)[2]).read_bytes()).hexdigest()
        and json.loads((own / row['path'].split('/', 2)[2]).read_bytes()).get('id') == receipt['plan_id']
        and json.loads((own / row['path'].split('/', 2)[2]).read_bytes()).get('plan_sha256') == receipt['plan_sha256']]
    assert len(registered) == 1
    entry = registered[0]
    path = own / entry['path'].split('/', 2)[2]
    plan = json.loads(path.read_bytes())  # Actual registered bytes, not a later RAM projection.
    assert plan['id'] == receipt['plan_id'] and plan['plan_sha256'] == receipt['plan_sha256']
    if metadata_available:
        assert receipt['plan_artifact_locator'] == {
            key: entry[key] for key in ('id', 'path', 'type', 'sha256')}
    if historical:
        entries = history.list_artifacts(loop.session_id)
        position = next(i for i, row in enumerate(entries) if row['id'] == entry['id'])
        assert any(row.get('type') == 'analysis_plan' for row in entries[:position])
        request(loop, '定位器后续独立请求：报告orders记录数。',
            {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
        assert state.analysis_plan['plan_sha256'] != receipt['plan_sha256']
    return loop, cfg, receipt, plan, path, entry, model, requests, seals


@pytest.mark.parametrize('metadata_available', [True, False])
def test_native_plan_locator_is_captured_before_first_seal_persists_cold_and_stays_private(
        engine, tmp_path, monkeypatch, metadata_available):
    from contextvars import Context
    from data_agent.agent.context import get_current_context, use_agent_context
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.web.agent_manager import AgentManager

    loop, cfg, receipt, _, _, _, model, requests, seals = _locator_native_result(
        engine, tmp_path, monkeypatch, metadata_available=metadata_available, observe_first_seal=True)
    assert len(seals) == 1 and seals[0]['result'] is True
    assert seals[0]['formal_admission_is_original_True'] is True
    assert 'product_ref' not in seals[0]['before'] and seals[0]['after']['product_ref']
    assert bool(seals[0]['before'].get('plan_artifact_locator')) is metadata_available
    sealed_path = cfg.sessions_resolved / loop.session_id / receipt['product_ref']['path']
    sealed = json.loads(sealed_path.read_bytes())
    assert sealed['receipt'] == seals[0]['before']
    persisted = load_analysis_state(loop.session_id, loop.context.project_name)
    stored = [r for r in persisted.tool_receipts if r['id'] == receipt['id']]
    assert len(stored) == 1 and stored[0] == receipt
    answer = read_answer(loop.session_id, persisted.accepted_answers[-1])
    assert all(row['status'] == 'answered' for row in answer['requirement_outcomes'])
    assert 30. in [claim['value'] for claim in answer['source_snapshot']['claims']]
    assert len(model.audit_requests) == 1
    for public in (requests, model.audit_requests, answer['source_snapshot']):
        text = json.dumps(public, ensure_ascii=False, default=str)
        assert 'plan_artifact_locator' not in text and '_formal_plan_artifact' not in text
    warm = get_current_context()
    def cold_read():
        manager = AgentManager(client_factory=lambda **kwargs: object(),
                               auxiliary_client_factory=lambda: object())
        cold = manager.get_or_create(session_id=loop.session_id)
        assert cold is not loop
        with use_agent_context(cold.context):
            loaded = [r for r in cold.context.analysis_state.tool_receipts if r['id'] == receipt['id']]
            assert len(loaded) == 1 and loaded[0] == receipt
            assert [c['value'] for c in _amounts(
                collect_products(cold.context.analysis_state, cold.session_id)[0])] == [30.]
    Context().run(cold_read)
    assert get_current_context() is warm


def test_plan_locator_optional_metadata_and_bad_hints_keep_real_original_fallback(
        engine, tmp_path, monkeypatch):
    from data_agent.agent.publication import facts
    from data_agent.session import history
    from data_agent.tools.analysis_flow import _write_analysis_artifact

    loop, cfg, receipt, target, path, entry, _, _, _ = _locator_native_result(
        engine, tmp_path, monkeypatch, historical=True)
    from data_agent.agent.analysis_plan_contracts import validate_analysis_plan_contract
    forged = deepcopy(target)
    forged['goal'] = '伪造匹配头不能替换原请求的实际执行计划。'
    reconstructed = validate_analysis_plan_contract(deepcopy(forged))
    assert reconstructed.ok and reconstructed.plan['id'] == receipt['plan_id']
    assert reconstructed.plan['plan_sha256'] != receipt['plan_sha256']
    forged_path = _register_execution_plan_variant(loop, cfg, forged)
    manifest = cfg.sessions_resolved / loop.session_id / 'artifacts.json'
    raw_manifest, raw_target = manifest.read_bytes(), path.read_bytes()
    entries = json.loads(raw_manifest)
    earlier = next(row for row in entries if row.get('type') == 'analysis_plan'
                   and row['id'] != entry['id'])
    forged_entry = next(row for row in entries if row['path'].endswith('/' + forged_path.name))
    original_resolve = facts.resolve_artifact
    visits = []
    def observed_resolve(**kwargs):
        visits.append(kwargs['artifact_id'])
        return original_resolve(**kwargs)
    monkeypatch.setattr(facts, 'resolve_artifact', observed_resolve)
    # Registration idempotence returns detached actual metadata; no proof stub.
    again = _write_analysis_artifact('analysis_plan', target, _include_plan_locator=True)
    assert again['_plan_artifact_locator'] == receipt['plan_artifact_locator']
    again['_plan_artifact_locator']['id'] = 'caller_mutated_copy'
    assert manifest.read_bytes() == raw_manifest and path.read_bytes() == raw_target
    try:
        # Original any() succeeds before the malformed tail. The optional scan
        # must not turn that old successful registration into a new error.
        manifest.write_text(json.dumps(entries + [None], ensure_ascii=False), encoding='utf-8')
        malformed_tail = manifest.read_bytes()
        saved = _write_analysis_artifact('analysis_plan', target, _include_plan_locator=True)
        assert saved['saved'] == entry['path'] and '_plan_artifact_locator' not in saved
        assert manifest.read_bytes() == malformed_tail and path.read_bytes() == raw_target
        manifest.write_text(json.dumps([None] + entries, ensure_ascii=False), encoding='utf-8')
        # This is an ORIGINAL registration error, not a hint-observation error.
        with pytest.raises(AttributeError):
            _write_analysis_artifact('analysis_plan', target, _include_plan_locator=True)
    finally:
        manifest.write_bytes(raw_manifest)
    missing = deepcopy(receipt)
    missing.pop('plan_artifact_locator')
    malformed = deepcopy(receipt)
    malformed['plan_artifact_locator'] = ['not', 'metadata']
    foreign = deepcopy(receipt)
    foreign['plan_artifact_locator']['path'] = foreign['plan_artifact_locator']['path'].replace(
        '/'+loop.session_id+'/', '/foreign_locator/')
    wrong_actual = deepcopy(receipt)
    wrong_actual['plan_artifact_locator'] = {key: earlier[key] for key in ('id', 'path', 'type', 'sha256')}
    wrong_sha = deepcopy(receipt)
    wrong_sha['plan_artifact_locator']['sha256'] = 'sha256:' + '0' * 64
    extra = deepcopy(receipt)
    extra['plan_artifact_locator']['extra'] = 'unsupported'
    wrong_body = deepcopy(receipt)
    wrong_body['plan_artifact_locator'] = {
        key: forged_entry[key] for key in ('id', 'path', 'type', 'sha256')}
    metadata_inputs = [('absent_component_hint', missing), ('malformed', malformed),
        ('foreign', foreign), ('other_real_producer', wrong_actual), ('wrong_sha', wrong_sha),
        ('extra_field', extra), ('same_plan_id_forged_header_actual_other_sha', wrong_body)]
    observed = []
    # These challenge COPIES at load_execution_plan only. State keeps its
    # first-sealed real hint; no load_receipt_result here is called "legacy".
    for label, candidate in metadata_inputs:
        visits.clear()
        selected = facts.load_execution_plan(loop.context, candidate)
        assert selected['id'] == target['id'] and selected['plan_sha256'] == target['plan_sha256']
        assert selected['goal'] == target['goal'] and selected['method_plan'] == target['method_plan']
        assert earlier['id'] in visits and entry['id'] in visits, (label, visits)
        if label == 'same_plan_id_forged_header_actual_other_sha':
            assert visits[0] == forged_entry['id']
        observed.append({'case': label, 'candidate_ids': list(visits)})
    try:
        for label, duplicate in [
            ('exact_tuple', deepcopy(entry)),
            ('same_id_other_path', dict(entry, path=earlier['path'])),
            ('same_path_other_id_sha', dict(entry, id='artifact_'+'f'*24, sha256='sha256:'+'f'*64)),
        ]:
            manifest.write_text(json.dumps(entries + [duplicate], ensure_ascii=False), encoding='utf-8')
            visits.clear()
            selected = facts.load_execution_plan(loop.context, receipt)
            assert selected['id'] == target['id'] and selected['plan_sha256'] == target['plan_sha256']
            assert selected['goal'] == target['goal'] and selected['method_plan'] == target['method_plan']
            assert visits[0] == earlier['id'] and entry['id'] in visits, (label, visits)
            observed.append({'case': label, 'candidate_ids': list(visits)})
    finally:
        manifest.write_bytes(raw_manifest)
    assert path.read_bytes() == raw_target
    state_receipt = next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt['id'])
    assert state_receipt == receipt and state_receipt['plan_artifact_locator'] == {
        key: entry[key] for key in ('id', 'path', 'type', 'sha256')}
    (tmp_path/'plan-locator-fallback-cases.json').write_text(
        json.dumps(observed, ensure_ascii=False, indent=2), encoding='utf-8')


def test_plan_locator_target_unknown_errors_foreign_context_and_allowed_unrelated_skip(
        engine, tmp_path, monkeypatch):
    from contextvars import Context
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.context import AgentContext, get_current_context, use_agent_context
    from data_agent.agent.publication import facts
    from data_agent.session.history import list_artifacts

    loop, _, receipt, target, _, entry, _, _, _ = _locator_native_result(
        engine, tmp_path, monkeypatch, historical=True)
    earlier = next(row for row in list_artifacts(loop.session_id)
        if row.get('type') == 'analysis_plan' and row['id'] != entry['id'])
    actual = facts.resolve_artifact
    visited = []
    def unrelated_unknown(**kwargs):
        visited.append(kwargs['artifact_id'])
        if kwargs['artifact_id'] == earlier['id']:
            raise RuntimeError('LOCATOR_UNRELATED_ORIGINAL_FAILURE')
        return actual(**kwargs)
    with monkeypatch.context() as hook:
        hook.setattr(facts, 'resolve_artifact', unrelated_unknown)
        assert facts.load_execution_plan(loop.context, receipt)['plan_sha256'] == target['plan_sha256']
        assert visited == [entry['id']]  # User-approved changed unrelated read/error order.
        header_only = {'plan_id': receipt['plan_id'], 'plan_sha256': receipt['plan_sha256']}
        with pytest.raises(RuntimeError, match='LOCATOR_UNRELATED_ORIGINAL_FAILURE'):
            facts.load_execution_plan(loop.context, header_only)
    reached = []
    def target_unknown(**kwargs):
        proof = actual(**kwargs)  # Actual owner/path/bytes check first.
        if kwargs['artifact_id'] == entry['id']:
            reached.append(kwargs['artifact_id'])
            raise RuntimeError('LOCATOR_TARGET_ORIGINAL_FAILURE')
        return proof
    with monkeypatch.context() as hook:
        hook.setattr(facts, 'resolve_artifact', target_unknown)
        with pytest.raises(RuntimeError, match='LOCATOR_TARGET_ORIGINAL_FAILURE'):
            facts.load_execution_plan(loop.context, receipt)
    assert reached == [entry['id']]
    warm = get_current_context()
    foreign = AgentContext(session_id='foreign_locator_reader',
        analysis_state=AnalysisSessionState('foreign_locator_reader'))
    from data_agent.agent.publication.contracts import ContractError
    foreign_target_rejections = []
    def observed_foreign_guard(**kwargs):
        try:
            return actual(**kwargs)
        except ContractError as error:
            if kwargs['artifact_id'] == entry['id']:
                foreign_target_rejections.append({'artifact_id': kwargs['artifact_id'], 'code': error.code})
            raise
    def foreign_read():
        with use_agent_context(foreign):
            assert facts.load_execution_plan(loop.context, receipt) == {}
    with monkeypatch.context() as hook:
        hook.setattr(facts, 'resolve_artifact', observed_foreign_guard)
        Context().run(foreign_read)
    assert foreign_target_rejections
    assert all(row == {'artifact_id': entry['id'], 'code': 'artifact_session'}
               for row in foreign_target_rejections)
    assert get_current_context() is warm
    assert facts.load_execution_plan(loop.context, receipt)['plan_sha256'] == target['plan_sha256']


def test_native_child_plan_locator_bad_then_restore_same_proof_and_second_byte_read(
        engine, tmp_path, monkeypatch):
    from data_agent.agent.publication.source_archives import begin_collect_read_proof, hydrate_refs
    from data_agent.agent.publication import facts
    from tests.test_filter_scope_proof import _run_filter_actions

    loop, cfg, _ = _source(engine, tmp_path, formal=False)
    _, ((_, started), (rid, derived)) = _run_filter_actions(loop,
        '从orders按amount * 2派生scaled新列，保留原表及原来源，不授新权限。', [
            ('start_analysis', {'datasets': ['orders']}),
            ('derive_field', {'name': 'orders', 'field_name': 'scaled', 'expression': 'amount * 2'})])
    assert started['status'] == 'started'
    assert rid and derived['dataset'] == 'orders_scaled'
    state = loop.context.analysis_state
    receipt = next(r for r in state.tool_receipts if r['id'] == rid)
    locator = receipt['plan_artifact_locator']
    path = cfg.sessions_resolved / loop.session_id / locator['path'].split('/', 2)[2]
    refs = [r for r in state.dataset_contracts if r['dataset'] == 'orders_scaled']
    assert len(refs) == 1 and refs[0]['source_binding']['producer_receipt_id'] == rid
    request(loop, '后续仅核orders记录数。',
        {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}})
    assert state.analysis_plan['plan_sha256'] != receipt['plan_sha256']
    assert hydrate_refs(refs, trust_records=True)[0]['trust_resolution']['status'] == 'current'
    original = _same_stat_change(path)
    proof = begin_collect_read_proof(state, loop.session_id,metadata_selection=None)
    from data_agent.agent.publication.contracts import ContractError
    original_resolve = facts.resolve_artifact
    bad_target_rejections = []
    def observed_actual_bad_target(**kwargs):
        try:
            return original_resolve(**kwargs)
        except ContractError as error:
            if kwargs['artifact_id'] == locator['id']:
                bad_target_rejections.append({'artifact_id': kwargs['artifact_id'], 'code': error.code})
            raise
    try:
        with monkeypatch.context() as hook:
            hook.setattr(facts, 'resolve_artifact', observed_actual_bad_target)
            assert hydrate_refs(refs, trust_records=True, read_proof=proof)[0]['trust_resolution']['status'] == 'unassessed'
            assert bad_target_rejections
            assert all(row == {'artifact_id': locator['id'], 'code': 'artifact_digest'}
                       for row in bad_target_rejections)
            path.write_bytes(original)
            assert hydrate_refs(refs, trust_records=True, read_proof=proof)[0]['trust_resolution']['status'] == 'current'
            assert proof.finish() is False
    finally:
        path.write_bytes(original)
        proof.close()
    resolve = facts.resolve_artifact
    changed = []
    def actual_verified_then_changed(**kwargs):
        observed = resolve(**kwargs)
        if kwargs['artifact_id'] == locator['id'] and not changed:
            changed.append(_same_stat_change(path))
        return observed
    with monkeypatch.context() as hook:
        hook.setattr(facts, 'resolve_artifact', actual_verified_then_changed)
        assert facts.load_execution_plan(loop.context, receipt) == {}
    assert changed == [original]
    path.write_bytes(original)
    assert facts.load_execution_plan(loop.context, receipt)['plan_sha256'] == receipt['plan_sha256']
    assert hydrate_refs(refs, trust_records=True)[0]['trust_resolution']['status'] == 'current'


def test_native_historical_plan_locator_local_lookup_cost_is_attributable_not_batch_speed(
        engine, tmp_path, monkeypatch):
    import time
    from data_agent.agent.publication import facts
    from data_agent.session.history import list_artifacts

    loop, _, receipt, target, path, entry, _, _, _ = _locator_native_result(
        engine, tmp_path, monkeypatch, historical=True)
    assert any(row.get('type') == 'analysis_plan' and row['id'] != entry['id']
               for row in list_artifacts(loop.session_id))
    original_resolve, original_read = facts.resolve_artifact, facts.read_artifact_bytes
    target_ref = entry['path'].split('/', 2)[2]
    visits, target_reads = [], []
    def observed_resolve(**kwargs):
        visits.append(kwargs['artifact_id'])
        return original_resolve(**kwargs)
    def observed_read(session_id, path, expected_sha256):
        raw = original_read(session_id, path, expected_sha256)
        if session_id == loop.session_id and path == target_ref:
            target_reads.append(len(raw))
        return raw
    # Comparison is the plan-loader seam only. The compatibility input omits
    # optional metadata; the actual state receipt/seal is never edited.
    header_only = {'plan_id': receipt['plan_id'], 'plan_sha256': receipt['plan_sha256']}
    measurements, plans = [], []
    with monkeypatch.context() as hook:
        hook.setattr(facts, 'resolve_artifact', observed_resolve)
        hook.setattr(facts, 'read_artifact_bytes', observed_read)
        for label, candidate in [('legacy_header_reader_only', header_only), ('native_hint', receipt)]:
            visits.clear(); target_reads.clear()
            start = time.perf_counter()
            plan = facts.load_execution_plan(loop.context, candidate)
            elapsed = time.perf_counter() - start
            plans.append(plan)
            assert plan['id'] == target['id'] and plan['plan_sha256'] == target['plan_sha256']
            assert len(target_reads) == 2  # Original target double-read retained in BOTH lanes.
            measurements.append({'lane': label, 'elapsed_seconds': elapsed,
                'candidate_ids': list(visits), 'candidate_visits': len(visits),
                'target_byte_reads': len(target_reads), 'target_read_lengths': list(target_reads)})
    assert plans[0] == plans[1]
    assert measurements[1]['candidate_ids'] == [entry['id']]
    assert measurements[0]['candidate_visits'] > measurements[1]['candidate_visits']
    assert receipt == next(r for r in loop.context.analysis_state.tool_receipts if r['id'] == receipt['id'])
    (tmp_path/'plan-locator-local-measurement.json').write_text(json.dumps({
        'input': {'source_amount': [10., 20.], 'expected_sum': 30., 'expected_rows': 2},
        'scope': 'same real native producer/registered target; plan-loader only, not user-chain or whole batch',
        'measurement_order': 'legacy header first, hint second; filesystem warm/order effects and observers included',
        'runs_per_lane': 1, 'measurements': measurements,
        'authority': 'Original fresh manifest, target double bytes/SHA and full validator; no proof stubs or cache.',
        'not_claimed': 'No elapsed-time speed assertion or whole-suite prediction; actual trace counts plus local observed time only.',
    }, ensure_ascii=False, indent=2), encoding='utf-8')


def test_current_snapshot_cannot_be_constructed_from_unchecked_encoded_bytes():
    from data_agent.agent.publication.contracts import HostSnapshot
    with pytest.raises(TypeError, match='freeze_host_snapshot'):
        HostSnapshot('{"claims":[]}')
