"""Commit retention must deliver an original, independently valid product."""

from data_agent.session.history import committed_answer_refs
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
    from data_agent.web.app import create_app
    from tests.test_host_source_grant import _upload

    files = ("left", "right")
    session_id = "independent_file_commit"
    with create_app().test_client() as http:
        tickets = {name: _upload(http, f"{name}.csv", f"{name}-original".encode()) for name in files}
    tool = "read_file"
    paths = [{"path": "upload:" + ticket["upload_id"], "expected_sha256": ticket["sha256"].removeprefix("sha256:")}
             for ticket in tickets.values()]
    prompt = '请读取 left.csv 和 right.csv，分别交付两个文件的原文并保留来源。'
    author = _NativeProductModel(prompt, None, tool, paths[1],
                                 [_file_spec(tool, **p) for p in paths], [(tool, paths[0])],
                                 batch_actions=True)
    author.product_filters = [{"kind": "claim", "tool": "read_file"}]
    author.review_execution_data.update({"left-original", "right-original"})
    app, manager = _app(author, deepcopy(author))
    original_commit = runtime._commit
    attempted = []

    def invalidate_before_commit(loop, message, body, **options):
        assert not attempted and 'left-original' in body and 'right-original' in body
        candidate = deepcopy(loop._accepted_answer)
        service = loop._publication_service
        before = load_canonical_history(loop.session_id)
        for name in files if lost == 'both' else [lost]:
            ticket = tickets[name]
            target = cfg.sessions_resolved / session_id / "uploads" / ticket["upload_id"] / ticket["filename"]
            assert target.read_bytes() == f"{name}-original".encode()
            target.write_bytes(f"{name}-changed".encode())
        refusal = original_commit(loop, message, body, **options)
        attempted.append((candidate, refusal))
        if lost == 'both':
            assert refusal and not committed_answer_refs(loop.session_id)
            assert loop._accepted_answer == candidate and loop._publication_service is service
            assert load_canonical_history(loop.session_id).messages == before.messages
        return refusal

    monkeypatch.setattr(runtime, '_commit', invalidate_before_commit)
    with app.test_client() as http:
        events = _events(http.post("/api/chat", json={"session_id": session_id, "message": prompt,
                                                     "uploads": list(tickets.values())}))
    terminal, = [data for event, data in events if event == 'turn_end']
    assert attempted, events
    (candidate, refusal), = attempted
    loop = manager.get(session_id)
    if lost == 'both':
        assert terminal['status'] == 'failed' and not committed_answer_refs(loop.session_id)
        return
    assert refusal is None and terminal['status'] == 'completed'
    accepted = accepted_answer_owner.read_answer(session_id, committed_answer_refs(loop.session_id)[-1])
    survivor = 'right' if lost == 'left' else 'left'
    assert survivor + '-original' in accepted['body']
    assert lost + '-original' not in accepted['body'] and '-changed' not in accepted['body']
    assert set(published_refs(accepted, 'claim')) < set(published_refs(candidate, 'claim'))
    assert any(row['status'] != 'answered' for row in accepted['requirement_outcomes'])
