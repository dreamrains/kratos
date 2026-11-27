"""Local successful-read reuse and a bounded fresh reconstruction.

All views come from actual producer files. Reader hooks count real calls or
change original bytes; they never fabricate a successful proof or an oracle.
"""
import data_agent.agent.publication.source_archives as _owner_data_agent_agent_publication_source_archives
from copy import deepcopy
import json
from pathlib import Path

import pytest

from tests.test_trusted_publication_semantics import engine, execute
from tests.support.publication_runtime import request


def _source(engine):
    from tests.support.publication_inputs import load_original_input
    loop, cfg = engine
    path = cfg.workspace_resolved / 'inbox' / 'read-proof.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'amount,currency\n10,CNY\n20,CNY\n')
    receipt, loaded = load_original_input(loop, path, 'proof_input')
    assert receipt, loaded
    assert loaded.get('status') == 'loaded' and loaded['dataset'] == 'proof_input', loaded
    state = loop.context.analysis_state
    record = next(item for item in state.cleaning_logs if item['dataset'] == 'proof_input')
    return loop, record


def test_success_is_reused_with_an_unrelated_unassessed_item_in_the_same_group(engine, monkeypatch):
    from data_agent.agent import artifact_refs
    loop, good = _source(engine)
    missing = deepcopy(good)
    missing['artifact_path'] = str(Path(good['artifact_path']).with_name('missing-original.json'))
    group = [good, missing]
    original = _owner_data_agent_agent_publication_source_archives._hydrate_ref
    reads = []
    def counted(item, **kwargs):
        reads.append(item['artifact_path'])
        return original(item, **kwargs)
    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, '_hydrate_ref', counted)
    proof = _owner_data_agent_agent_publication_source_archives.begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
    try:
        expected = None
        for _ in range(3):
            view = _owner_data_agent_agent_publication_source_archives.hydrate_refs(group, trust_records=True, read_proof=proof)
            assert [row['trust_resolution']['status'] for row in view] == ['current', 'unassessed']
            if expected is None:
                expected = deepcopy(view)
            assert view == expected
        assert reads.count(good['artifact_path']) == 1
        assert reads.count(missing['artifact_path']) == 3
        assert proof.finish() is True
        assert reads.count(good['artifact_path']) == 2  # Fresh original group fence.
        assert reads.count(missing['artifact_path']) == 4
    finally:
        proof.close()
    next_proof = _owner_data_agent_agent_publication_source_archives.begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
    try:
        assert _owner_data_agent_agent_publication_source_archives.hydrate_refs(group, trust_records=True, read_proof=next_proof) == expected
        assert reads.count(good['artifact_path']) == 3
    finally:
        next_proof.close()


def test_success_for_one_reference_group_is_not_borrowed_by_another_group(engine, monkeypatch):
    from data_agent.agent import artifact_refs
    loop, good = _source(engine)
    original = _owner_data_agent_agent_publication_source_archives._hydrate_ref
    reads = []
    def counted(item, **kwargs):
        reads.append(item['artifact_path'])
        return original(item, **kwargs)
    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, '_hydrate_ref', counted)
    proof = _owner_data_agent_agent_publication_source_archives.begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
    try:
        _owner_data_agent_agent_publication_source_archives.hydrate_refs([good], trust_records=True, read_proof=proof)
        _owner_data_agent_agent_publication_source_archives.hydrate_refs([good], trust_records=True, read_proof=proof)
        assert reads.count(good['artifact_path']) == 1
        _owner_data_agent_agent_publication_source_archives.hydrate_refs([good, deepcopy(good)], trust_records=True, read_proof=proof)
        assert reads.count(good['artifact_path']) == 2
        assert proof.finish() is True
    finally:
        proof.close()


def test_initial_unavailable_optimization_context_keeps_original_fail_closed_reads(engine, monkeypatch):
    from data_agent.agent import artifact_refs
    from data_agent.agent.analysis_state import AnalysisSessionState
    from data_agent.agent.context import AgentContext, use_agent_context
    loop, record = _source(engine)
    raw = Path(record['artifact_path']).read_bytes()
    original = _owner_data_agent_agent_publication_source_archives._hydrate_ref
    reads = []
    def counted(item, **kwargs):
        reads.append(item['artifact_path'])
        return original(item, **kwargs)
    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, '_hydrate_ref', counted)
    foreign = AgentContext(session_id='other_read_proof_owner',
        analysis_state=AnalysisSessionState('other_read_proof_owner'))
    from contextvars import Context
    def foreign_read():
        with use_agent_context(foreign):
            baseline = _owner_data_agent_agent_publication_source_archives.hydrate_refs([record], trust_records=True)
            assert baseline[0]['trust_resolution']['status'] == 'unassessed'
            proof = _owner_data_agent_agent_publication_source_archives.begin_collect_read_proof(loop.context.analysis_state, loop.session_id,metadata_selection=None)
            try:
                assert _owner_data_agent_agent_publication_source_archives.hydrate_refs([record], trust_records=True, read_proof=proof) == baseline
                assert _owner_data_agent_agent_publication_source_archives.hydrate_refs([record], trust_records=True, read_proof=proof) == baseline
                assert proof.finish() is True  # No reuse, no added context requirement.
            finally:
                proof.close()
    Context().run(foreign_read)
    assert len(reads) == 3 and Path(record['artifact_path']).read_bytes() == raw


def test_two_real_original_changes_stop_after_one_uncached_reconstruction(engine, monkeypatch):
    from data_agent.agent import artifact_refs
    from data_agent.agent.publication.products import collect_products
    from data_agent.agent.publication.contracts import ContractError
    loop, record = _source(engine)
    request(loop, '交付proof_input的amount原合计30，不改变原来源或单位。',
        {'kind': 'measurement', 'scope': {'datasets': ['proof_input'], 'metrics': ['amount'], 'quantity': 'sum'}})
    receipt, result = execute(loop, 'describe_dataset', {'name': 'proof_input', 'sum_columns': ['amount']})
    assert receipt and next(row for row in result['field_statistics'] if row['name'] == 'amount')['stats']['sum'] == 30
    path = Path(record['artifact_path'])
    raw = path.read_bytes()
    assert b'\n ' in raw
    changed = raw.replace(b'\n ', b' \n', 1)
    assert changed != raw and json.loads(changed) == json.loads(raw)
    original = _owner_data_agent_agent_publication_source_archives.begin_collect_read_proof
    attempts, closed = [], []
    class ChangingBoundary:
        def __init__(self, proof, number):
            self.proof, self.number = proof, number
        def __getattr__(self, name):
            return getattr(self.proof, name)
        def finish(self):
            # First invalidate a current original. In the uncached attempt,
            # restore that previously unassessed original only at the fence.
            path.write_bytes(changed if self.number == 1 else raw)
            return self.proof.finish()
        def close(self):
            closed.append(self.number)
            self.proof.close()
    def changing(state, session_id, **kwargs):
        attempts.append(kwargs.get('reuse', True))
        return ChangingBoundary(original(state, session_id, **kwargs), len(attempts))
    monkeypatch.setattr(_owner_data_agent_agent_publication_source_archives, 'begin_collect_read_proof', changing)
    with pytest.raises(ContractError) as rejected:
        collect_products(loop.context.analysis_state, loop.session_id)
    assert rejected.value.code == 'source_trust_changed'
    assert attempts == [True, False] and closed == [1, 2]
