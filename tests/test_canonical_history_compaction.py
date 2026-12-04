"""Canonical-history and complete-turn compaction contracts.

These tests replay the R4 M03 failure shape without contacting a Provider.
"""

from __future__ import annotations

from data_agent.session.history import committed_answer_refs

import hashlib
import json
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask

from data_agent.agent import compact as compact_module
from data_agent.agent.compact import CompactState, _find_safe_boundary, compact_history, model_context_messages
from data_agent.agent.publication.contracts import SCHEMA
from data_agent.session import history
from data_agent.web.blueprints.commands import commands_bp
from data_agent.web.blueprints.sessions import sessions_bp
from tests.support.fixed_compaction import archived_transcript


def _use_session_root(monkeypatch, tmp_path):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(history.get_config(), "sessions_dir", sessions)
    def scoped_dir(session_id: str, child: str):
        path = sessions / session_id / child
        path.mkdir(parents=True, exist_ok=True)
        return path
    monkeypatch.setattr(
        compact_module,
        "_session_tool_outputs_dir",
        lambda session_id: scoped_dir(session_id, "tool_outputs"),
    )
    return sessions


def _m03_single_turn_shape() -> list[dict]:
    def assistant_calls(*ids: str) -> dict:
        return {
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": call_id,
                "type": "function",
                "function": {"name": "read_data", "arguments": json.dumps({"name": call_id})},
            } for call_id in ids],
        }

    messages: list[dict] = [
        {"role": "user", "content": "compare six uploaded sources"},
        {"role": "system", "content": "upload context"},
        assistant_calls("c0", "c1", "c2", "c3", "c4", "c5"),
        *({"role": "tool", "tool_call_id": f"c{i}", "content": "ok"} for i in range(6)),
        assistant_calls("c6", "c7"),
        {"role": "tool", "tool_call_id": "c6", "content": "ok"},
        {"role": "tool", "tool_call_id": "c7", "content": "ok"},
    ]
    for index in range(8, 14):
        messages.extend([
            assistant_calls(f"c{index}"),
            {"role": "tool", "tool_call_id": f"c{index}", "content": "ok"},
        ])
    messages.extend([
        {"role": "system", "content": "publication packet"},
        {"role": "system", "content": "publication policy"},
        {"role": "assistant", "content": "final answer with 210 -> 231"},
    ])
    assert len(messages) == 27
    return messages


def test_r4_m03_single_turn_is_not_split_into_false_early_summary(tmp_path, monkeypatch):
    sessions = _use_session_root(monkeypatch, tmp_path)
    messages = _m03_single_turn_shape()

    assert _find_safe_boundary(messages, keep_recent=10) == 0

    client = MagicMock()
    state = CompactState()
    result = compact_history("m03", client, messages, state, token_threshold=0)

    assert result == messages
    assert state.has_compacted is False
    client.chat.assert_not_called()
    meta_paths = list((sessions / "m03" / "transcripts").glob("*.meta.json"))
    assert not meta_paths  # No lossy replacement or archive transaction occurred.


def test_complete_previous_turn_is_the_only_compaction_unit():
    messages = [
        {"role": "user", "content": "first request"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "a", "function": {"name": "read", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "a", "content": "result"},
        {"role": "assistant", "content": "first final"},
        {"role": "user", "content": "second request"},
        {"role": "assistant", "content": "second final"},
    ]

    assert _find_safe_boundary(messages, keep_recent=2) == 4


def test_canonical_snapshot_merges_json_and_jsonl_deterministically(tmp_path, monkeypatch):
    sessions = _use_session_root(monkeypatch, tmp_path)
    sdir = sessions / "s1"
    sdir.mkdir()
    base = [{"role": "user", "content": "one"}]
    tail = {"role": "assistant", "content": "two"}
    (sdir / "conversation.json").write_text(json.dumps(base), encoding="utf-8")
    (sdir / "conversation.jsonl").write_text(json.dumps(tail) + "\n", encoding="utf-8")
    (sdir / "meta.json").write_text(json.dumps({"history_revision": 7}), encoding="utf-8")

    first = history.load_canonical_history("s1")
    second = history.load_canonical_history("s1")

    assert first.messages == base + [tail]
    assert first.revision == 7
    assert first.message_count == 2
    assert first.sha256 == second.sha256


def test_canonical_hash_detects_same_length_content_change(tmp_path, monkeypatch):
    sessions = _use_session_root(monkeypatch, tmp_path)
    sdir = sessions / "s2"
    sdir.mkdir()
    path = sdir / "conversation.json"
    path.write_text(json.dumps([{"role": "user", "content": "left"}]), encoding="utf-8")
    before = history.load_canonical_history("s2")
    path.write_text(json.dumps([{"role": "user", "content": "right"}]), encoding="utf-8")
    after = history.load_canonical_history("s2")

    assert before.message_count == after.message_count == 1
    assert before.sha256 != after.sha256


def test_canonical_append_changes_hash_and_repeated_save_keeps_revision(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    original = [{"role": "user", "content": "one"}]
    history.save_session(original, "s-append")
    before = history.load_canonical_history("s-append")
    tail = {"role": "assistant", "content": "two"}
    from tests.support.publication_inputs import append_canonical_inputs
    append_canonical_inputs("s-append", [tail])
    appended = history.load_canonical_history("s-append")

    assert appended.revision == before.revision + 1
    assert appended.sha256 != before.sha256
    history.save_session(original + [tail], "s-append")
    saved = history.load_canonical_history("s-append")
    assert saved.revision == appended.revision
    assert not (history._sessions_dir() / "s-append" / "conversation.jsonl").exists()
    assert saved.message_count == appended.message_count == 2
    assert saved.messages[1]["content"] == "two"


def test_compaction_write_uses_revision_and_hash_cas(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    history.save_session([{"role": "user", "content": "original"}], "s3")
    snapshot = history.load_canonical_history("s3")

    history.save_session([{"role": "user", "content": "concurrent"}], "s3",
                         expected_history_revision=snapshot.revision, expected_history_sha256=snapshot.sha256)

    with pytest.raises(history.CanonicalHistoryConflict):
        history.save_session([{"role": "user", "content": "original"},
                              {"role": "user", "content": "late append"}], "s3")

    with pytest.raises(history.CanonicalHistoryConflict):
        history.save_session(
            [{"role": "user", "content": "stale compacted"}],
            "s3",
            expected_history_revision=snapshot.revision,
            expected_history_sha256=snapshot.sha256,
        )

    assert history.load_canonical_history("s3").messages == [
        {"role": "user", "content": "concurrent"}
    ]


def test_legacy_session_gets_identity_on_first_safe_write(tmp_path, monkeypatch):
    sessions = _use_session_root(monkeypatch, tmp_path)
    sdir = sessions / "legacy"
    sdir.mkdir()
    messages = [{"role": "user", "content": "legacy", "request_id": "msg_legacy"}]
    tail = [
        {"role": "assistant", "content": "", "tool_calls": [{"id": "call_original",
            "type": "function", "function": {"name": "describe_dataset", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call_original", "content": "original receipt"},
        {"role": "assistant", "content": "archived result"},
    ]
    (sdir / "conversation.json").write_text(json.dumps(messages), encoding="utf-8")
    (sdir / "conversation.jsonl").write_text("".join(json.dumps(row) + "\n" for row in tail), encoding="utf-8")
    (sdir / "meta.json").write_text(json.dumps({"session_id": "legacy"}), encoding="utf-8")
    (sdir / "run_state.json").write_text('{"status":"running","turn_id":"old_attempt"}', encoding="utf-8")
    originals = {path.name: path.read_bytes() for path in sdir.iterdir()}

    from data_agent.session.public_messages import assistant_replies
    from data_agent.session.run_state import read_durable_run

    before = history.load_canonical_history("legacy")
    assert before.revision == 0 and before.messages == messages + tail
    public_before = assistant_replies(before.messages, "legacy")
    assert read_durable_run("legacy") == {}
    history.save_session(before.messages, "legacy")
    after = history.load_canonical_history("legacy")
    assert after.revision == 1
    meta = history.read_session_metadata("legacy")
    assert meta["history_revision"] == after.revision
    assert meta["history_sha256"] == after.sha256
    assert assistant_replies(after.messages, "legacy") == public_before
    assert [m["role"] for m in after.messages] == ["user", "assistant", "tool", "assistant"]
    assert after.messages[1]["tool_calls"] == tail[0]["tool_calls"]
    assert after.messages[2] == tail[1]
    assert not history.committed_answer_refs("legacy") and read_durable_run("legacy") == {}
    assert {name: (sdir / name).read_bytes() for name in originals} == originals
    assert meta["archive_import"].keys() == originals.keys()
    (sdir / "conversation.jsonl").write_bytes(b"invalid archive tail")
    assert history.load_canonical_history("legacy") == after


def _multi_turn_messages() -> list[dict]:
    messages = []
    for index in range(8):
        messages.extend([
            {"role": "user", "content": f"question {index}"},
            {"role": "assistant", "content": f"answer {index}"},
        ])
    return messages


def _compact_app(loop):
    app = Flask(__name__)
    app.config["agent_manager"] = SimpleNamespace(get=lambda session_id: loop)
    app.register_blueprint(commands_bp, url_prefix="/api")
    return app


def _sessions_app(loop):
    app = Flask(__name__)
    app.config["agent_manager"] = SimpleNamespace(get=lambda session_id: loop)
    app.register_blueprint(sessions_bp, url_prefix="/api")
    return app


def _loop(messages, client, *, session_id='unbound_compact_fixture'):
    from data_agent.agent.context import AgentContext
    from data_agent.agent.loop import AgentLoop
    from types import MethodType
    loop = SimpleNamespace(
        messages=list(messages),
        client=client,
        _compact_state=CompactState(),
        _last_data_file="",
        _interrupt_event=Event(),
        _build_session_meta=lambda: {},
        invalidate_prompt_cache=MagicMock(),
    )
    loop.context = AgentContext(session_id)
    loop.session_id = session_id
    loop.compact_context = MethodType(AgentLoop.compact_context, loop)
    loop.compact_model_context = MethodType(AgentLoop.compact_model_context, loop)
    return loop


def test_web_compact_reads_canonical_snapshot_not_stale_cache(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    messages = _multi_turn_messages()
    history.save_session(messages, "web", extra_meta={"publication_schema": SCHEMA})
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text="earlier answers are complete")
    loop = _loop([{"role": "user", "content": "stale cache"}], client, session_id='web')

    response = _compact_app(loop).test_client().post("/api/compact", json={"session_id": "web"})

    assert response.status_code == 200
    written = history.load_canonical_history("web")
    assert written.messages == messages
    assert loop.messages == [{"role": "user", "content": "stale cache"}]
    assert loop._compact_state.has_compacted is True
    assert "question 0" in client.chat.call_args.kwargs["messages"][0]["content"]
    assert response.get_json()["history_revision"] == written.revision
    projection = model_context_messages(written.messages, history.load_model_context("web"))
    with pytest.raises(ValueError, match="model summary cannot replace"):
        history.save_session(projection, "web", expected_history_revision=written.revision,
                             expected_history_sha256=written.sha256)
    assert history.load_canonical_history("web") == written


@pytest.mark.parametrize('message_count', [2, 16])
def test_cold_web_compact_restores_saved_session_and_preserves_sources(tmp_path, monkeypatch, message_count):
    import pandas as pd
    from data_agent.agent.context import use_agent_context
    from data_agent.agent.loop import AgentLoop
    from data_agent.config import get_config
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    sessions = _use_session_root(monkeypatch, tmp_path)
    cfg = get_config()
    monkeypatch.setattr(cfg, 'sessions_dir', sessions)
    monkeypatch.setattr(cfg, 'workspace_dir', tmp_path / 'workspace')
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text='Earlier answers remain in their original transcript.')
    original = AgentLoop(client=client, session_id='cold_compact')
    from tests.support.publication_inputs import persist_original_data
    persist_original_data(original,'orders',pd.DataFrame({'amount':[10,20]}))
    original.messages = _multi_turn_messages()[:message_count]
    original._last_data_file = 'original-orders.csv'
    with use_agent_context(original.context):
        original._auto_save()
    directory = sessions / original.session_id
    source_bytes = {p.relative_to(directory): p.read_bytes() for p in (directory / 'data').rglob('*') if p.is_file()}
    metadata = history.read_session_metadata(original.session_id)
    workspace_meta = (directory / 'workspace_meta.json').read_bytes()
    with use_agent_context(original.context):
        identity = original.context.workspace._publication_data_identity('orders')
    assert identity

    manager = AgentManager(client_factory=lambda **_: client)
    app = create_app()
    app.config['agent_manager'] = manager
    browser = app.test_client()
    before = browser.get('/api/sessions/' + original.session_id)
    assert before.status_code == 200 and manager.get(original.session_id) is None

    response = browser.post('/api/compact', json={'session_id': original.session_id})

    assert response.status_code == 200
    restored = manager.get(original.session_id)
    written = history.load_canonical_history(original.session_id)
    if message_count == 2:
        assert response.get_json()['message'] == '对话历史较短，无需压缩。'
        assert written.messages == original.messages
        client.chat.assert_not_called()
    else:
        assert written.messages == original.messages
        summary = history.load_model_context(original.session_id)
        projected = model_context_messages(written.messages, summary)
        assert len(projected) < message_count
        second_manager = AgentManager(client_factory=lambda **_: client)
        cold_loop = second_manager.get_or_create(session_id=original.session_id)
        assert cold_loop.messages == written.messages
        assert cold_loop._provider_messages()[0]["content"] == projected[0]["content"]
        assert restored._compact_state.has_compacted
        assert client.chat.call_count == 1
    after = browser.get('/api/sessions/' + original.session_id)
    assert after.get_json()['messages'] == before.get_json()['messages']
    saved_meta = history.read_session_metadata(original.session_id)
    assert saved_meta['data_file'] == metadata['data_file']
    assert saved_meta['datasets'] == metadata['datasets']
    assert (directory / 'workspace_meta.json').read_bytes() == workspace_meta
    with use_agent_context(restored.context):
        assert restored.context.workspace._publication_data_identity('orders') == identity
        assert not restored.context.workspace.get_data_identity('orders')
    assert {p: (directory / p).read_bytes() for p in source_bytes} == source_bytes


def test_cold_web_compact_does_not_create_an_unknown_session(tmp_path, monkeypatch):
    from data_agent.config import get_config
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    sessions = _use_session_root(monkeypatch, tmp_path)
    monkeypatch.setattr(get_config(), 'sessions_dir', sessions)
    client = MagicMock()
    manager = AgentManager(client_factory=lambda **_: client)
    app = create_app()
    app.config['agent_manager'] = manager

    response = app.test_client().post('/api/compact', json={'session_id': 'missing'})

    assert response.status_code == 404 and manager.get('missing') is None
    assert history.load_session('missing') is None
    assert history.list_artifacts('missing') == []
    assert history.session_charts_dir('missing') == sessions / 'missing' / 'charts'
    assert not (sessions / 'missing').exists()
    client.chat.assert_not_called()


def test_cold_web_compact_preserves_read_only_history(tmp_path, monkeypatch):
    from data_agent.config import get_config
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    sessions = _use_session_root(monkeypatch, tmp_path)
    monkeypatch.setattr(get_config(), 'sessions_dir', sessions)
    original_path = history._session_dir('read_only') / 'conversation.json'
    original = json.dumps(_multi_turn_messages(), ensure_ascii=False).encode('utf-8')
    original_path.write_bytes(original)
    manager = AgentManager(client_factory=lambda **_: pytest.fail('Read-only history must not create an execution client'))
    app = create_app()
    app.config['agent_manager'] = manager

    response = app.test_client().post('/api/compact', json={'session_id': 'read_only'})

    assert response.status_code == 409
    assert response.get_json()['error_type'] == 'legacy_session_readonly'
    assert manager.get('read_only') is None
    assert original_path.read_bytes() == original


def test_web_compact_cas_conflict_preserves_new_message_and_cache_state(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    messages = _multi_turn_messages()
    history.save_session(messages, "conflict", extra_meta={"publication_schema": SCHEMA})
    snapshot = history.load_canonical_history("conflict")

    client = MagicMock()
    def concurrent_append(**kwargs):
        history.save_session(
            snapshot.messages + [{"role": "user", "content": "arrived during summary"}],
            "conflict",
        )
        return SimpleNamespace(text="summary")
    client.chat.side_effect = concurrent_append
    loop = _loop(snapshot.messages, client, session_id='conflict')

    response = _compact_app(loop).test_client().post("/api/compact", json={"session_id": "conflict"})

    assert response.status_code == 409
    assert response.get_json()["error"] == "canonical_history_conflict"
    assert loop._compact_state.has_compacted is False
    assert loop.messages == snapshot.messages
    assert not history.load_model_context("conflict")
    assert history.load_canonical_history("conflict").messages[-1]["content"] == "arrived during summary"
    loop.invalidate_prompt_cache.assert_not_called()


@pytest.mark.parametrize('route', ['http', 'manual', 'automatic'])
def test_all_compaction_entrypoints_keep_real_session_physical_owner(tmp_path, monkeypatch, route):
    from data_agent.agent.context import get_current_context
    from scripts.testing.run_p08_real_matrix import ProviderLedger
    _use_session_root(monkeypatch, tmp_path)
    messages = _multi_turn_messages()
    history.save_session(messages, 'physical-owner', extra_meta={"publication_schema": SCHEMA})
    ledger = ProviderLedger(tmp_path / 'physical.jsonl', 20, scenario_caps={'M03': 20})
    ledger.begin_scenario('M03')
    seen = []
    def summarize(**kwargs):
        from litellm import ModelResponse
        seen.append(get_current_context())
        return ModelResponse(choices=[{'message': {'role': 'assistant',
            'content': 'The earlier original answers remain in the canonical transcript.'}, 'finish_reason': 'stop'}])
    from data_agent.llm.client import LLMClient
    client = LLMClient(transport=ledger.wrap(summarize))
    loop = _loop(messages, client, session_id='physical-owner')
    loop.auxiliary_llm_client = client
    assert get_current_context() is None
    if route == 'http':
        response = _compact_app(loop).test_client().post('/api/compact', json={'session_id': loop.session_id})
        assert response.status_code == 200
    else:
        _, compacted = loop.compact_model_context(history.load_canonical_history(loop.session_id),
            auxiliary=route == 'automatic', token_threshold=0)
        assert len(compacted) < len(messages)
    assert history.load_canonical_history(loop.session_id).messages == messages
    assert seen == [loop.context] and ledger.count == 1 and not ledger._provider_fault
    assert get_current_context() is None




def test_long_complete_analysis_then_short_followup_is_actually_compacted(tmp_path, monkeypatch):
    sessions = _use_session_root(monkeypatch, tmp_path)
    messages = _m03_single_turn_shape() + [
        {"role": "user", "content": "好的，继续。"},
        {"role": "assistant", "content": "six sources remain independently available"},
    ]
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text="read_data 已执行，六个来源仍分别保留。")
    state = CompactState()
    compacted = compact_history("two-turns", client, messages, state, token_threshold=0)
    assert state.has_compacted and len(compacted) == 3
    assert compacted[1:] == messages[-2:]
    assert "read_data" in compacted[0]["content"]
    assert state.covered_count == 27 and state.covered_sha256 == history._history_sha256(messages[:27])
    assert not (sessions / "two-turns").exists()


@pytest.mark.parametrize('followup', ['好的，继续。', '请接着处理。'])
def test_unanswered_followup_after_a_summary_remains_canonical(tmp_path, monkeypatch, followup):
    _use_session_root(monkeypatch, tmp_path)
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text='read_data 已执行，六个来源仍分别保留。' + ' 原范围仍有效。' * 12)
    state = CompactState()
    prior = _m03_single_turn_shape()
    unanswered = {'role': 'user', 'content': followup, 'request_id': 'request_followup'}
    current = {'role': 'user', 'content': '将窗口改为四月。', 'request_id': 'request_current'}
    first = compact_history('followup', client, [*prior, unanswered], state)
    assert first[1:] == [unanswered] and state.covered_count == len(prior)
    client.chat.return_value = SimpleNamespace(text='保留原分析，继续要求尚未回答。')

    original = [*prior, unanswered, current]
    second = compact_history('followup', client, original, state, focus=current["content"])
    assert second[1:] == [unanswered, current]
    assert json.loads(client.chat.call_args.kwargs["messages"][0]["content"])["messages"][0] == prior[0]
    assert original == [*prior, unanswered, current]


@pytest.mark.parametrize("changed_field", ["reply_id", "tool_preview"])
def test_repeated_compaction_preserves_each_original_turn_once(tmp_path, monkeypatch, changed_field):
    """Retained messages may change without becoming another original turn."""
    from copy import deepcopy
    from data_agent.session.public_messages import public_messages

    _use_session_root(monkeypatch, tmp_path)
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text="read_data executed: 12 observations")
    state = CompactState()

    def pair(value):
        # Reuse across closed blocks is legal; it must not be global-deduped.
        return [
            {"role": "assistant", "content": "", "reply_id": "before",
             "tool_calls": [{"id": "reusable", "type": "function",
                             "function": {"name": "read_data", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "reusable", "content": value},
        ]

    messages = [{"role": "user", "request_id": "request_first", "content": "same original question"}]
    for i in range(5):
        messages.extend(pair(f"first result {i}"))
    messages.append({"role": "assistant", "content": "first accepted original", "answer_id": "answer_first"})
    messages.append({"role": "user", "request_id": "request_second", "content": "same original question"})
    for i in range(5):
        messages.extend(pair(f"second result {i}"))
    for generation in range(3):
        compact_history("repeated", client, messages, state, token_threshold=0)
        for message in messages[state.covered_count + 1:]:
            if changed_field == "reply_id" and message.get("role") == "assistant":
                message["reply_id"] = f"after_{generation}"
            elif changed_field == "tool_preview" and message.get("role") == "tool":
                message["content"] = f"[Compacted: result_{generation}.txt]"
        messages.extend(pair(f"new result {generation}"))
    messages.append({"role": "assistant", "content": "second accepted original", "answer_id": "answer_second"})
    before = deepcopy(messages)

    public = public_messages(messages, "repeated")

    assert messages == before  # Expansion is read-only.
    assert [m["request_id"] for m in public if m.get("role") == "user"] == ["request_first", "request_second"]
    assert [m["answer_id"] for m in public if m.get("answer_id")] == ["answer_first", "answer_second"]
    assert [m["content"] for m in public if m.get("answer_id")] == ["first accepted original", "second accepted original"]
    assert len([m for m in public if m.get("role") == "tool"]) == 13


def _historical_prefix(session_id, original, stop):
    archive = archived_transcript(session_id, original)
    raw = archive.read_bytes()
    sha = lambda block: "sha256:" + hashlib.sha256(block).hexdigest()
    reference = {"filename": archive.name, "sha256": sha(raw), "early_range": {
        "schema": "canonical_prefix.v2", "stop": stop, "sha256": sha(b"".join(raw.splitlines(keepends=True)[:stop])),
    }}
    return [{"role": "assistant", "canonical_transcript": reference,
             "content": "[Context compressed at turn boundary]\nsummary"}, *original[stop:]]


@pytest.mark.parametrize("fault", [None, "legacy", "range", "prefix_sha", "unknown", "legacy_unknown", "cycle"])
def test_archive_prefix_requires_verified_codec_and_complete_range(tmp_path, monkeypatch, fault):
    from copy import deepcopy
    from data_agent.session.public_messages import public_messages

    sessions = _use_session_root(monkeypatch, tmp_path)
    original = _m03_single_turn_shape() + [
        {"role": "user", "content": "followup", "request_id": "last"},
        {"role": "assistant", "content": "last answer"},
    ]
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text="read_data executed")
    compacted = _historical_prefix("prefix", original, len(original) - 2)
    ref = compacted[0]["canonical_transcript"]
    archive = sessions / "prefix" / "transcripts" / ref["filename"]
    before = archive.read_bytes()
    if fault in {"legacy", "legacy_unknown"}:
        ref.pop("early_range")
        compacted[0]["role"] = "user"
        compacted[0]["content"] += (
            "[Instruction: This is a compressed summary of earlier conversation. "
            "Do NOT re-acknowledge or re-summarize this context. "
            "Continue the conversation naturally from the recent messages below.]"
        )
        # An unsigned sidecar cannot select a different early range.
        archive.with_suffix(".meta.json").write_text('{"split_index":1}', encoding="utf-8")
        if fault == "legacy_unknown": compacted[0]["content"] = "unknown codec"
    if fault == "range": ref["early_range"]["stop"] = True
    if fault == "prefix_sha": ref["early_range"]["sha256"] = "sha256:" + "0" * 64
    if fault == "unknown": ref["early_range"]["schema"] = "unknown"
    if fault == "cycle":
        monkeypatch.setattr(history, "read_canonical_prefix", lambda *a: [deepcopy(compacted[0])])
    public = public_messages(compacted, "prefix")
    assert archive.read_bytes() == before
    if fault in {None, "legacy"}:
        assert [m["content"] for m in public] == [m["content"] for m in original]
    else:
        assert any("历史归档不可核" in m.get("content", "") for m in public)
    assert [m.get("request_id") for m in public if m.get("request_id")] == ["last"]




@pytest.mark.parametrize('status', ['running','cancelling','unknown'])
@pytest.mark.parametrize('action', ['branch', 'compact'])
def test_session_history_edit_refuses_active_or_unknown_run(tmp_path, monkeypatch, status, action):
    from data_agent.session.run_state import RunStates
    sessions = _use_session_root(monkeypatch, tmp_path)
    messages = [{'role':'user','content':'保留原请求','request_id':'original'}]
    history.save_session(messages, 'busy_rewind')
    runs = RunStates()
    if status == 'unknown':
        runs._write('busy_rewind', {'turn_id':'unsettled','status':'unknown'})
    else:
        runs.begin('busy_rewind', 'in_flight')
        if status == 'cancelling':
            runs.request_stop('busy_rewind','in_flight',lambda:None)
    own = sessions / 'busy_rewind'
    originals = {p.relative_to(own):p.read_bytes() for p in own.rglob('*') if p.is_file()}
    app = _sessions_app(None)
    app.config['agent_manager'].runs = runs
    if action == 'branch':
        response = app.test_client().post('/api/sessions/busy_rewind/branch', json={'through_round':1})
    else:
        from data_agent.web.blueprints.commands import commands_bp
        app.register_blueprint(commands_bp, url_prefix='/api')
        # The manager has no model or restore method: the refusal must precede both.
        response = app.test_client().post('/api/compact', json={'session_id':'busy_rewind'})
    assert response.status_code == 409 and response.json['error'] == 'session_busy'
    assert {p.relative_to(own):p.read_bytes() for p in own.rglob('*') if p.is_file()} == originals
    assert history.load_canonical_history('busy_rewind').messages == messages











from tests.test_trusted_publication_semantics import engine

@pytest.mark.parametrize('sid,messages',[
    ('s1',[
        {'role':'assistant','content':'','tool_calls':[{'id':'call_1','function':{'name':'record_evidence_record','arguments':'{}'}}]},
        {'role':'tool','tool_call_id':'call_1','name':'record_evidence_record','content':'{"claim":"GMV excludes canceled orders","confidence":0.9}'},
        {'role':'user','content':'纠正一下：GMV 还要排除退款订单'}]),
    ('words',[{'role':role,'content':text} for role,text in [
        ('assistant','This is correct.'),('assistant','This is incorrect.'),
        ('user','引用“不是”：请解释这句话。'),('user','不要按这条更正改变范围。'),
        ('user','Correction: use October instead of September.')]])])
def test_original_tool_pair_roles_and_correction_words_remain_canonical_data(tmp_path,monkeypatch,sid,messages):
    from contextvars import Context
    from data_agent.config import get_config
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.analysis_state import load_analysis_state
    monkeypatch.setattr(get_config(),'sessions_dir',tmp_path/'sessions')
    own=tmp_path/'sessions'/sid;own.mkdir(parents=True)
    path=own/'conversation.json';raw=json.dumps(messages,ensure_ascii=False).encode('utf-8');path.write_bytes(raw)
    meta=own/'meta.json';meta_raw=json.dumps({'project_name':'ecommerce','saved_at':'2026-05-23T10:00:00'},ensure_ascii=False).encode('utf-8');meta.write_bytes(meta_raw)
    cold=Context().run(load_canonical_history,sid)
    assert [{key:row.get(key) for key in original} for row,original in zip(cold.messages,messages)]==messages
    assert cold.message_count==len(messages)
    state=Context().run(load_analysis_state,sid)
    assert not state.answer_requirements and not state.pending_confirmations and not committed_answer_refs(state.session_id)
    assert path.read_bytes()==raw and meta.read_bytes()==meta_raw
    assert not (own/'analysis_state.json').exists()


@pytest.mark.parametrize("through", [0, 1, 6])
def test_web_branch_at_original_round_after_real_compaction(tmp_path, monkeypatch, through):
    sessions = _use_session_root(monkeypatch, tmp_path)
    original = _multi_turn_messages()
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text="earlier answers are complete")
    history.save_session(original, "parent", extra_meta={"publication_schema": SCHEMA})
    base = history.load_canonical_history("parent")
    _, compressed = _loop(base.messages, client, session_id="parent").compact_model_context(base, token_threshold=0)
    assert len(compressed) < len(original)
    folder = sessions / "parent"
    before = {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    http = _sessions_app(None).test_client()
    info = http.get("/api/sessions/parent/rewind-info")
    assert [r["user_text"] for r in info.json["rounds"]] == [f"question {i}" for i in range(8)]
    response = http.post("/api/sessions/parent/branch", json={"through_round": through})
    assert response.status_code == 200, response.json
    assert response.json["user_message"] == f"question {through}"
    child = history.load_canonical_history(response.json["session_id"])
    assert [(m["role"], m["content"]) for m in child.messages] == [
        (m["role"], m["content"]) for m in original[:2 * through]]
    assert {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before


def test_damaged_compacted_history_cannot_offer_or_create_a_partial_branch(tmp_path, monkeypatch):
    sessions = _use_session_root(monkeypatch, tmp_path)
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text="summary")
    compressed = _historical_prefix("parent", _multi_turn_messages(), 12)
    history.save_session(compressed, "parent")
    archive = sessions / "parent" / "transcripts" / compressed[0]["canonical_transcript"]["filename"]
    with archive.open("ab") as stream:
        stream.write(b"changed")
    def durable_files():
        return {p: p.read_bytes() for p in sessions.rglob("*")
                if p.is_file() and ".active-runs" not in p.relative_to(sessions).parts}

    before = durable_files()
    http = _sessions_app(None).test_client()
    assert http.get("/api/sessions/parent/rewind-info").status_code == 409
    response = http.post("/api/sessions/parent/branch", json={"through_round": 1})
    assert response.status_code == 400 and response.json["error_type"] == "branch_source_unavailable"
    assert durable_files() == before
