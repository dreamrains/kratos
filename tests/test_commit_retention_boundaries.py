"""Commit retention must deliver an original, independently valid product."""
from copy import deepcopy
import pytest
from tests.test_trusted_publication_semantics import engine, execute
from tests.test_publication_runtime_files import _file_spec
from tests.support.publication_runtime import request, draft, published_refs


@pytest.mark.parametrize('lost', ['left', 'right', 'both'])
def test_commit_retains_only_the_original_independent_file_delivery(engine, lost):
    from data_agent.agent.publication.runtime import read_answer
    from tests.support.publication_runtime import snapshot_for_turn
    from tests.support.publication_runtime import publish, commit
    from data_agent.session.history import load_canonical_history
    loop, cfg = engine
    root = cfg.project_resolved
    root.mkdir(parents=True, exist_ok=True)
    for name in ['left', 'right']:
        (root / (name + '.txt')).write_text(name + '-original', encoding='utf-8')
    for name in ['left', 'right']:
        request(loop, '交付原文件' + name + '.txt，保持来源。',
                _file_spec('read_file', path=name + '.txt'))
        execute(loop, 'read_file', {'path': name + '.txt'})
    snapshot = snapshot_for_turn(loop)
    body, error = publish(loop, draft(snapshot))
    assert error is None and 'left-original' in body and 'right-original' in body
    candidate = deepcopy(loop._accepted_answer)
    service = loop._publication_service
    before = load_canonical_history(loop.session_id)
    for name in ['left', 'right'] if lost == 'both' else [lost]:
        (root / (name + '.txt')).write_text(name + '-changed', encoding='utf-8')
    refusal = commit(loop, {'role': 'assistant'}, body)
    if lost == 'both':
        assert refusal and not loop.context.analysis_state.accepted_answers
        assert loop._accepted_answer == candidate and loop._publication_service is service
        assert load_canonical_history(loop.session_id).messages == before.messages
        return
    assert refusal is None
    accepted = read_answer(loop.session_id, loop.context.analysis_state.accepted_answers[-1])
    survivor = 'right' if lost == 'left' else 'left'
    assert survivor + '-original' in accepted['body']
    assert lost + '-original' not in accepted['body'] and '-changed' not in accepted['body']
    assert set(published_refs(accepted, 'claim')) < set(published_refs(candidate, 'claim'))
    assert any(row['status'] != 'answered' for row in accepted['requirement_outcomes'])
