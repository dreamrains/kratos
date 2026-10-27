"""Independent boundaries for one collect-products read proof.

All successful views below come from real load/analysis/transform producers and
their original files. Hooks change actual inputs after real reads; none supplies
a successful proof or derives the numerical oracle from a produced answer.
"""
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
        request(loop, '报告orders的amount合计和当前记录数，保持原始数值及未知单位边界。', [
            {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'metrics': ['amount'], 'quantity': 'sum'}},
            {'kind': 'measurement', 'scope': {'datasets': ['orders'], 'quantity': 'rows'}}])
        execute(loop, 'describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})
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
    from data_agent.agent.artifact_refs import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id)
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
    from data_agent.agent.publication.runtime import collect_products

    loop, _, ref = _source(engine, tmp_path)
    assert [c['value'] for c in _amounts(collect_products(loop.context.analysis_state, loop.session_id)[0])] == [30.]
    original = artifact_refs.trust_delivery_gap
    changed = []
    def after_real_projection(*args, **kwargs):
        result = original(*args, **kwargs)
        if not changed:
            changed.append(_same_stat_change(ref['artifact_path']))
        return result
    monkeypatch.setattr(artifact_refs, 'trust_delivery_gap', after_real_projection)
    claims, _, gaps, _, _ = collect_products(loop.context.analysis_state, loop.session_id)
    assert changed and not _amounts(claims)
    assert any(g.get('code') == 'source_trust' and 'orders' in g.get('datasets', []) for g in gaps)


@pytest.mark.parametrize('fault', ['parent_version', 'child_version', 'original_permission', 'duplicate_receipt'])
def test_child_proof_hit_cannot_survive_actual_parent_child_or_owner_change(engine, tmp_path, fault):
    from data_agent.agent.artifact_refs import begin_collect_read_proof, hydrate_refs
    from data_agent.tools.data_io import load_data
    from tests.test_slice3_method_integrity import _p1_original_call
    from tests.test_source_unit_boundary import _ac25_remaining_transform_input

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
    proof = begin_collect_read_proof(state, loop.session_id)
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
    from data_agent.agent.artifact_refs import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id)
    try:
        assert hydrate_refs([ref], trust_records=True, read_proof=proof)[0]['trust_resolution']['status'] == 'current'
        ref['host_aliases'] = []  # Corrupt the host reference, never the authoritative original.
        second = hydrate_refs([ref], trust_records=True, read_proof=proof)
        assert second[0]['trust_resolution']['status'] == 'unassessed'
        assert proof.finish() is False
    finally:
        proof.close()


def test_new_source_reference_group_uses_fresh_supersession_inside_same_proof(engine, tmp_path):
    from data_agent.agent.artifact_refs import begin_collect_read_proof, hydrate_refs
    from data_agent.tools.data_io import reload_data

    loop, _, _ = _source(engine, tmp_path, formal=False)
    state = loop.context.analysis_state
    original = [r for r in state.dataset_contracts if r['dataset'] == 'orders']
    proof = begin_collect_read_proof(state, loop.session_id)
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
    from data_agent.agent.artifact_refs import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    path = Path(ref['artifact_path'])
    raw = _same_stat_change(path)
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id)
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
    from data_agent.agent.artifact_refs import begin_collect_read_proof, hydrate_refs

    loop, _, good = _source(engine, tmp_path)
    state = loop.context.analysis_state
    other = next(r for r in state.dataset_contracts if r['dataset'] == 'orders')
    path = Path(other['artifact_path'])
    raw = _same_stat_change(path)
    frozen_refs = deepcopy([good, other])
    proof = begin_collect_read_proof(state, loop.session_id)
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
    from data_agent.agent.artifact_refs import begin_collect_read_proof, hydrate_refs

    loop, _, ref = _source(engine, tmp_path)
    raw = Path(ref['artifact_path']).read_bytes()
    proof = begin_collect_read_proof(loop.context.analysis_state, loop.session_id)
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
    from data_agent.agent.publication.runtime import collect_products, snapshot_for_turn, publish, commit
    from data_agent.agent.publication.contracts import PreparedDraft, ContractError

    loop, _, ref = _source(engine, tmp_path)
    state = loop.context.analysis_state
    first = snapshot_for_turn(loop)
    assert [c['value'] for c in _amounts(first.as_dict()['claims'])] == [30.]
    if boundary == 'before_commit':
        body, error = publish(loop, draft(first))
        assert error is None
    _same_stat_change(ref['artifact_path'])
    if boundary == 'new_collect':
        assert not _amounts(collect_products(state, loop.session_id)[0])
    elif boundary == 'issued_view':
        with pytest.raises(ContractError):
            publish(loop, PreparedDraft(draft(first), first.digest))
        assert not state.accepted_answers
    else:
        assert commit(loop, {'role': 'assistant'}, body)
        assert not state.accepted_answers


def test_native_cold_read_has_no_warm_collect_proof_authority(engine, tmp_path):
    from contextvars import Context
    from data_agent.agent.context import get_current_context, use_agent_context
    from data_agent.agent.publication.runtime import collect_products
    from data_agent.web.agent_manager import AgentManager
    from tests.test_native_business_contracts import run

    loop, _, ref = _source(engine, tmp_path, formal=False)
    _, result = run(loop, '报告orders的amount合计，保留源单位未知边界。', [
        ('describe_dataset', {'name': 'orders', 'record_count': True, 'sum_columns': ['amount']})])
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


def _historical_execution_plan(engine, tmp_path):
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
    receipt = deepcopy(next(r for r in state.tool_receipts if r['id'] == receipt_id))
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

    loop, cfg, receipt, target, _ = _historical_execution_plan(engine, tmp_path)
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

    loop, cfg, receipt, target, original_path = _historical_execution_plan(engine, tmp_path)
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

    loop, cfg, receipt, target, original_path = _historical_execution_plan(engine, tmp_path)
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

    loop, _, receipt, target, original_path = _historical_execution_plan(engine, tmp_path)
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
