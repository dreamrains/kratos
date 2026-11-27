"""Commit retention must deliver an original, independently valid product."""
from data_agent.agent.publication import accepted_answers as accepted_answer_owner
from copy import deepcopy
import pytest
from tests.test_shared_contract_normal_chains import engine as http_engine
from tests.test_publication_runtime_files import _file_spec
from tests.support.publication_runtime import _NativeProductModel, published_refs
from tests.test_shared_contract_normal_chains import _app, _events


@pytest.mark.parametrize('lost', ['left', 'right', 'both'])
def test_commit_retains_only_the_original_independent_file_delivery(http_engine, lost, monkeypatch):
    from data_agent.agent.publication import runtime
    from data_agent.session.history import load_canonical_history
    _, cfg = http_engine
    root = cfg.project_resolved
    root.mkdir(parents=True, exist_ok=True)
    files = ['left', 'right']
    for name in files:
        (root / (name + '.txt')).write_text(name + '-original', encoding='utf-8')
    tool = 'read_file'
    paths = [{'path': f'{name}.txt'} for name in files]
    prompt = '请读取 left.txt 和 right.txt，分别交付两个文件的原文并保留来源。'
    author = _NativeProductModel(prompt, None, tool, paths[1],
                                 [_file_spec(tool, **p) for p in paths], [(tool, paths[0])],
                                 batch_actions=True, authorization_permissions='all')
    import hashlib
    author.authorization_files = [{'path': p['path'], 'sha256': 'sha256:' +
        hashlib.sha256((root / p['path']).read_bytes()).hexdigest()} for p in paths]
    author.product_filters = [{'kind': 'claim', 'tool': 'read_file'}]
    author.review_execution_data.update({'left-original', 'right-original'})
    app, manager = _app(author, deepcopy(author))
    original_commit = runtime._commit
    attempted = []

    def invalidate_before_commit(loop, message, body):
        assert not attempted and 'left-original' in body and 'right-original' in body
        candidate = deepcopy(loop._accepted_answer)
        service = loop._publication_service
        before = load_canonical_history(loop.session_id)
        for name in files if lost == 'both' else [lost]:
            (root / (name + '.txt')).write_text(name + '-changed', encoding='utf-8')
        refusal = original_commit(loop, message, body)
        attempted.append((candidate, refusal))
        if lost == 'both':
            assert refusal and not loop.context.analysis_state.accepted_answers
            assert loop._accepted_answer == candidate and loop._publication_service is service
            assert load_canonical_history(loop.session_id).messages == before.messages
        return refusal

    monkeypatch.setattr(runtime, '_commit', invalidate_before_commit)
    session_id = 'independent_file_commit'
    with app.test_client() as http:
        events = _events(http.post('/api/chat', json={'session_id': session_id, 'message': prompt}))
    terminal, = [data for event, data in events if event == 'turn_end']
    assert attempted, events
    (candidate, refusal), = attempted
    loop = manager.get(session_id)
    if lost == 'both':
        assert terminal['status'] == 'failed' and not loop.context.analysis_state.accepted_answers
        return
    assert refusal is None and terminal['status'] == 'completed'
    accepted = accepted_answer_owner.read_answer(session_id, loop.context.analysis_state.accepted_answers[-1])
    survivor = 'right' if lost == 'left' else 'left'
    assert survivor + '-original' in accepted['body']
    assert lost + '-original' not in accepted['body'] and '-changed' not in accepted['body']
    assert set(published_refs(accepted, 'claim')) < set(published_refs(candidate, 'claim'))
    assert any(row['status'] != 'answered' for row in accepted['requirement_outcomes'])
