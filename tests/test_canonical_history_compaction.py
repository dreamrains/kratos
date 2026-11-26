"""Canonical-history and complete-turn compaction contracts.

These tests replay the R4 M03 failure shape without contacting a Provider.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask

from data_agent.agent import compact as compact_module
from data_agent.agent.compact import CompactState, _find_safe_boundary, compact_history
from data_agent.session import history
from data_agent.web.blueprints.commands import commands_bp
from data_agent.web.blueprints.sessions import sessions_bp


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
        "_session_transcripts_dir",
        lambda session_id: scoped_dir(session_id, "transcripts"),
    )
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


def test_jsonl_append_changes_hash_and_next_save_advances_revision(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    original = [{"role": "user", "content": "one"}]
    history.save_session(original, "s-append")
    before = history.load_canonical_history("s-append")
    tail = {"role": "assistant", "content": "two"}
    history.push_message("s-append", tail)
    appended = history.load_canonical_history("s-append")

    assert appended.revision == before.revision + 1
    assert appended.sha256 != before.sha256
    history.save_session(original + [tail], "s-append")
    saved = history.load_canonical_history("s-append")
    assert saved.revision >= appended.revision
    assert saved.message_count == appended.message_count == 2
    assert saved.messages[1]["content"] == "two"


def test_compaction_write_uses_revision_and_hash_cas(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    history.save_session([{"role": "user", "content": "original"}], "s3")
    snapshot = history.load_canonical_history("s3")

    history.save_session([{"role": "user", "content": "concurrent"}], "s3", merge_protect=False)

    with pytest.raises(history.CanonicalHistoryConflict):
        history.save_session(
            [{"role": "user", "content": "stale compacted"}],
            "s3",
            merge_protect=False,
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
    messages = [{"role": "user", "content": "legacy"}]
    (sdir / "conversation.json").write_text(json.dumps(messages), encoding="utf-8")
    (sdir / "meta.json").write_text(json.dumps({"session_id": "legacy"}), encoding="utf-8")

    before = history.load_canonical_history("legacy")
    assert before.revision == 0
    history.save_session(messages, "legacy", merge_protect=False)
    after = history.load_canonical_history("legacy")

    assert after.revision == 1
    meta = json.loads((sdir / "meta.json").read_text(encoding="utf-8"))
    assert meta["history_revision"] == after.revision
    assert meta["history_sha256"] == after.sha256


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
        _last_jsonl_idx=len(messages),
        _build_session_meta=lambda: {},
        invalidate_prompt_cache=MagicMock(),
    )
    loop.context = AgentContext(session_id)
    loop.session_id = session_id
    loop.compact_context = MethodType(AgentLoop.compact_context, loop)
    return loop


def test_web_compact_reads_canonical_snapshot_not_stale_cache(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    messages = _multi_turn_messages()
    history.save_session(messages, "web")
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text="earlier answers are complete")
    loop = _loop([{"role": "user", "content": "stale cache"}], client, session_id='web')

    response = _compact_app(loop).test_client().post("/api/compact", json={"session_id": "web"})

    assert response.status_code == 200
    written = history.load_canonical_history("web")
    assert loop.messages == written.messages
    assert loop._compact_state.has_compacted is True
    assert "question 0" in client.chat.call_args.kwargs["messages"][0]["content"]
    assert response.get_json()["history_revision"] == written.revision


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
    metadata = json.loads((directory / 'meta.json').read_bytes())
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
        assert len(written.messages) < message_count
        assert restored._compact_state.has_compacted
        assert client.chat.call_count == 1
    after = browser.get('/api/sessions/' + original.session_id)
    assert after.get_json()['messages'] == before.get_json()['messages']
    saved_meta = json.loads((directory / 'meta.json').read_bytes())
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
    client.chat.assert_not_called()


def test_cold_web_compact_preserves_read_only_history(tmp_path, monkeypatch):
    from data_agent.config import get_config
    from data_agent.web.agent_manager import AgentManager
    from data_agent.web.app import create_app

    sessions = _use_session_root(monkeypatch, tmp_path)
    monkeypatch.setattr(get_config(), 'sessions_dir', sessions)
    history.save_session(_multi_turn_messages(), 'read_only')
    original = (sessions / 'read_only' / 'conversation.json').read_bytes()
    manager = AgentManager(client_factory=lambda **_: pytest.fail('Read-only history must not create an execution client'))
    app = create_app()
    app.config['agent_manager'] = manager

    response = app.test_client().post('/api/compact', json={'session_id': 'read_only'})

    assert response.status_code == 409
    assert response.get_json()['error_type'] == 'legacy_session_readonly'
    assert manager.get('read_only') is None
    assert (sessions / 'read_only' / 'conversation.json').read_bytes() == original


def test_web_compact_cas_conflict_preserves_new_message_and_cache_state(tmp_path, monkeypatch):
    _use_session_root(monkeypatch, tmp_path)
    messages = _multi_turn_messages()
    history.save_session(messages, "conflict")
    snapshot = history.load_canonical_history("conflict")

    client = MagicMock()
    def concurrent_append(**kwargs):
        history.save_session(
            snapshot.messages + [{"role": "user", "content": "arrived during summary"}],
            "conflict",
            merge_protect=False,
        )
        return SimpleNamespace(text="summary")
    client.chat.side_effect = concurrent_append
    loop = _loop(snapshot.messages, client, session_id='conflict')

    response = _compact_app(loop).test_client().post("/api/compact", json={"session_id": "conflict"})

    assert response.status_code == 409
    assert response.get_json()["error"] == "canonical_history_conflict"
    assert loop._compact_state.has_compacted is False
    assert loop.messages == snapshot.messages
    assert history.load_canonical_history("conflict").messages[-1]["content"] == "arrived during summary"
    loop.invalidate_prompt_cache.assert_not_called()


@pytest.mark.parametrize('route', ['http', 'manual', 'automatic'])
def test_all_compaction_entrypoints_keep_real_session_physical_owner(tmp_path, monkeypatch, route):
    from data_agent.agent.context import get_current_context
    from scripts.testing.run_p08_real_matrix import ProviderLedger
    _use_session_root(monkeypatch, tmp_path)
    messages = _multi_turn_messages()
    history.save_session(messages, 'physical-owner')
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
        compacted = loop.compact_context(messages, loop._compact_state,
            auxiliary=route == 'automatic', token_threshold=0)
        assert len(compacted) < len(messages)
    assert seen == [loop.context] and ledger.count == 1 and not ledger._provider_fault
    assert get_current_context() is None


@pytest.mark.parametrize("publication_schema", ["", "answer_bindings.v2"])
def test_rewind_uses_canonical_snapshot_and_advances_identity(tmp_path, monkeypatch, publication_schema):
    _use_session_root(monkeypatch, tmp_path)
    messages = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "first answer"},
        {"role": "user", "content": "second"},
        {"role": "assistant", "content": "second answer"},
    ]
    history.save_session(messages, "rewind", extra_meta={"publication_schema": publication_schema})
    before = history.load_canonical_history("rewind")
    own = history._session_dir('rewind')
    raw_originals = {name:(own/name).read_bytes() for name in
                     ('conversation.json','conversation.jsonl','meta.json') if (own/name).exists()}
    loop = _loop([{"role": "user", "content": "stale cache"}], MagicMock(), session_id='rewind')

    response = _sessions_app(loop).test_client().post(
        "/api/sessions/rewind/rewind",
        json={"round": 2},
    )

    assert response.status_code == 200
    written = history.load_canonical_history("rewind")
    assert written.revision > before.revision
    assert history.load_session("rewind")["publication_schema"] == publication_schema
    assert [item["content"] for item in written.messages] == ["first", "first answer"]
    assert loop.messages == written.messages
    assert loop._last_jsonl_idx == 2
    loop.invalidate_prompt_cache.assert_called_once()
    import hashlib
    manifests = [json.loads(path.read_bytes()) for path in (own/'rewind_snapshots').glob('*.json')]
    manifest, = [data for data in manifests if isinstance(data,dict) and 'history_originals' in data]
    assert set(manifest['history_originals'])==set(raw_originals)
    for name,raw in raw_originals.items():
        reference = manifest['history_originals'][name]
        assert (own/reference['path']).read_bytes()==raw
        assert reference['sha256']=='sha256:'+hashlib.sha256(raw).hexdigest()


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
    archive = next((sessions / "two-turns" / "transcripts").glob("*.jsonl"))
    assert [json.loads(line) for line in archive.read_text("utf-8").splitlines()] == messages
    meta = json.loads(archive.with_suffix(".meta.json").read_text("utf-8"))
    assert meta["split_index"] == 27 and meta["recent_message_count"] == 2


@pytest.mark.parametrize('followup', ['好的，继续。', '请接着处理。'])
def test_unanswered_followup_after_a_summary_still_enters_the_canonical_archive(tmp_path, monkeypatch, followup):
    from data_agent.session.public_messages import _expanded_public_history

    _use_session_root(monkeypatch, tmp_path)
    client = MagicMock()
    client.chat.return_value = SimpleNamespace(text='read_data 已执行，六个来源仍分别保留。' + ' 原范围仍有效。' * 12)
    state = CompactState()
    prior = _m03_single_turn_shape()
    unanswered = {'role': 'user', 'content': followup, 'request_id': 'request_followup'}
    current = {'role': 'user', 'content': '将窗口改为四月。', 'request_id': 'request_current'}
    first = compact_history('followup', client, [*prior, unanswered], state)
    assert first[0]['canonical_transcript'] and first[1:] == [unanswered]
    client.chat.return_value = SimpleNamespace(text='保留原分析，继续要求尚未回答。')

    second = compact_history('followup', client, [*first, current], state)
    assert second[1:] == [current]
    assert _expanded_public_history(second, 'followup', strict=True) == [*prior, unanswered, current]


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
        messages = compact_history("repeated", client, messages, state, token_threshold=0)
        for message in messages[2:]:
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
    compacted = compact_history("prefix", client, original, CompactState())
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


@pytest.mark.parametrize('fault', ['conflict','state_write','after_state_write','cold_read','warm_cache'])
def test_rewind_state_transaction_keeps_every_original_on_conflict_or_storage_failure(tmp_path, monkeypatch, fault):
    from data_agent.agent import analysis_state as state_owner
    sessions = _use_session_root(monkeypatch, tmp_path)
    messages = [{'role':'user','content':'保留A','request_id':'kept_a'},
                {'role':'assistant','content':'A原答'},
                {'role':'user','content':'删除继续轮','request_id':'removed_followup'}]
    history.save_session(messages, 'rewind_atomic')
    state = state_owner.load_analysis_state('rewind_atomic')
    state.answer_requirements = [{'id':'a','source_message_ref':'kept_a','request_root':True,
                                  'lifecycle_status':'active','original_text':'保留A'}]
    state.save()
    own = sessions / 'rewind_atomic'
    originals = {path.relative_to(own):path.read_bytes() for path in own.rglob('*') if path.is_file()}
    loop = _loop(messages, MagicMock(), session_id='rewind_atomic')
    loop.context.analysis_state = state
    before_context = loop.context.analysis_state
    if fault == 'conflict':
        def conflict(*args, **kwargs):
            raise history.CanonicalHistoryConflict('new canonical identity')
        monkeypatch.setattr(history, 'save_session', conflict)
    elif fault in {'state_write','after_state_write'}:
        original_save = state_owner.AnalysisSessionState.save
        def fail_save(self, **kwargs):
            if fault == 'after_state_write':
                original_save(self, **kwargs)
            raise OSError('original state storage unavailable')
        monkeypatch.setattr(state_owner.AnalysisSessionState, 'save', fail_save)
    elif fault == 'cold_read':
        original_load = state_owner.load_analysis_state
        calls = []
        def fail_cold(*args, **kwargs):
            calls.append(args)
            if len(calls) == 2:
                raise OSError('cold readback unavailable')
            return original_load(*args, **kwargs)
        monkeypatch.setattr(state_owner, 'load_analysis_state', fail_cold)
    else:
        loop.invalidate_prompt_cache.side_effect = OSError('cache replacement unavailable')
    response = _sessions_app(loop).test_client().post('/api/sessions/rewind_atomic/rewind', json={'round':2})
    assert response.status_code == 409
    assert {path.relative_to(own):path.read_bytes() for path in own.rglob('*') if path.is_file()} == originals
    assert loop.messages == messages and loop.context.analysis_state is before_context
    assert loop._last_jsonl_idx == len(messages)


@pytest.mark.parametrize('status', ['running','cancelling','unknown'])
def test_rewind_never_truncates_an_active_or_unknown_run(tmp_path, monkeypatch, status):
    from data_agent.web.run_state import RunStates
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
    response = app.test_client().post('/api/sessions/busy_rewind/rewind', json={'round':1})
    assert response.status_code == 409 and response.json['error'] == 'session_busy'
    assert {p.relative_to(own):p.read_bytes() for p in own.rglob('*') if p.is_file()} == originals
    assert history.load_canonical_history('busy_rewind').messages == messages


def test_rewind_groups_host_confirmation_controls_with_their_original_question(tmp_path, monkeypatch):
    _use_session_root(monkeypatch,tmp_path)
    messages = [
        {'role':'user','request_id':'original_a','content':'原问题A'},
        {'role':'assistant','content':'请选择口径'},
        {'role':'user','confirmation_request_id':'original_a',
         'confirmation_display':{'question':'范围','answer':'全表'},
         'content':'<confirmation_response confirmation_id="scope">\nUser answered: all\n</confirmation_response>'},
        {'role':'assistant','content':'保留A原答'},
        {'role':'user','request_id':'original_b','content':'独立问题B'},
        {'role':'assistant','content':'B原答'},
    ]
    history.save_session(messages,'control_rounds')
    http = _sessions_app(None).test_client()
    information = http.get('/api/sessions/control_rounds/rewind-info').json
    assert len(information['rounds'])==2
    assert [r['user_text'] for r in information['rounds']]==['原问题A','独立问题B']
    response = http.post('/api/sessions/control_rounds/rewind',json={'round':2})
    assert response.status_code==200 and response.json['user_message']=='独立问题B'
    assert history.load_canonical_history('control_rounds').messages==messages[:4]
    response = http.post('/api/sessions/control_rounds/rewind',json={'round':1})
    assert response.status_code==200 and response.json['user_message']=='原问题A'
    assert not history.load_canonical_history('control_rounds').messages


@pytest.mark.parametrize('change',['history','state','source','card','old_message_snapshot','archive'])
def test_rewind_undo_refuses_changed_or_incomplete_boundary_without_touching_originals(tmp_path,monkeypatch,change):
    from data_agent.agent.analysis_state import load_analysis_state
    sessions=_use_session_root(monkeypatch,tmp_path)
    sid='undo_refusal_'+change
    messages=[{'role':'user','request_id':'original_a','content':'A'},
              {'role':'user','request_id':'original_b','content':'B'}]
    history.save_session(messages,sid)
    load_analysis_state(sid).save()
    history.rewind_session(sid,2)
    own=sessions/sid
    if change=='history':history.save_session([*history.load_canonical_history(sid).messages,{'role':'user','request_id':'new','content':'新题'}],sid,merge_protect=False)
    if change=='state':
        state=load_analysis_state(sid);state.goal='真实后续变化';state.save()
    if change=='source':(own/'workspace_meta.json').write_bytes(b'changed source original')
    if change=='card':
        path=own/'confirmations'/'events.jsonl';path.parent.mkdir(exist_ok=True);path.write_bytes(b'new original card event')
    if change=='old_message_snapshot':
        (own/'rewind_snapshots'/'rewind_99991231_235959.json').write_text(json.dumps({'messages':messages}),encoding='utf-8')
    if change=='archive':
        snapshot=json.loads(next(p for p in (own/'rewind_snapshots').glob('rewind_*.json') if '-conversation.' not in p.name and '-meta.' not in p.name).read_bytes())
        (own/snapshot['history_originals']['conversation.json']['path']).write_bytes(b'corrupted archive')
    original={p.relative_to(own):p.read_bytes() for p in own.rglob('*') if p.is_file()}
    with pytest.raises(ValueError if change=='archive' else history.CanonicalHistoryConflict):
        history.rewind_session(sid,undo=True)
    assert {p.relative_to(own):p.read_bytes() for p in own.rglob('*') if p.is_file()}==original


@pytest.mark.parametrize('fault',['state_after_write','warm_cache'])
def test_rewind_undo_storage_or_cache_failure_rolls_back_exact_boundary(tmp_path,monkeypatch,fault):
    from data_agent.agent import analysis_state as owner
    sessions=_use_session_root(monkeypatch,tmp_path)
    sid='undo_atomic_'+fault
    messages=[{'role':'user','request_id':'a','content':'A'},{'role':'user','request_id':'b','content':'B'}]
    history.save_session(messages,sid)
    owner.load_analysis_state(sid).save()
    history.rewind_session(sid,2)
    loop=_loop(history.load_canonical_history(sid).messages,MagicMock(),session_id=sid)
    loop.context.analysis_state=owner.load_analysis_state(sid)
    before_context=loop.context.analysis_state
    from copy import deepcopy
    before_messages=deepcopy(loop.messages)
    own=sessions/sid
    original={p.relative_to(own):p.read_bytes() for p in own.rglob('*') if p.is_file()}
    if fault=='warm_cache':loop.invalidate_prompt_cache.side_effect=OSError('undo cache failed')
    else:
        save=owner.AnalysisSessionState.save
        def fail(self,**kw):save(self,**kw);raise OSError('undo state failed after write')
        monkeypatch.setattr(owner.AnalysisSessionState,'save',fail)
    with pytest.raises(OSError):history.rewind_session(sid,loop=loop,undo=True)
    assert {p.relative_to(own):p.read_bytes() for p in own.rglob('*') if p.is_file()}==original
    assert loop.context.analysis_state is before_context and loop.messages==before_messages



def test_new_web_turn_cannot_cross_the_shared_cli_history_transaction(tmp_path,monkeypatch):
    import threading
    from data_agent.agent.analysis_state import load_analysis_state
    from data_agent.web.run_state import RunStates
    _use_session_root(monkeypatch,tmp_path)
    sid='rewind_begin_lock'
    messages=[{'role':'user','request_id':'a','content':'A'},{'role':'user','request_id':'b','content':'B'}]
    history.save_session(messages,sid)
    load_analysis_state(sid).save()
    runs=RunStates();attempted=threading.Event();completed=threading.Event();threads=[];errors=[]
    original=history._rewind_side_effect_identity
    def identity(session_id):
        result=original(session_id)
        if not threads:
            def begin():
                attempted.set()
                try:runs.begin(sid,'new_actual_turn')
                except BaseException as error:errors.append(error)
                finally:completed.set()
            thread=threading.Thread(target=begin);threads.append(thread);thread.start()
            assert attempted.wait(1)
            assert not completed.wait(.1),'A physical begin crossed the still-open history transaction'
        return result
    monkeypatch.setattr(history,'_rewind_side_effect_identity',identity)
    history.rewind_session(sid,2)
    threads[0].join(2)
    assert completed.is_set() and not errors
    assert runs.snapshot(sid)['status']=='running'
    assert [m['content'] for m in history.load_canonical_history(sid).messages]==['A']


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
    assert not state.answer_requirements and not state.pending_confirmations and not state.accepted_answers
    assert path.read_bytes()==raw and meta.read_bytes()==meta_raw
    assert not (own/'analysis_state.json').exists()

def test_real_named_delta_keeps_original_card_scope_and_revision_after_compaction(engine,tmp_path):
    from contextvars import Context
    from data_agent.agent.compact import compact_history,CompactState
    from data_agent.session.history import save_session,load_canonical_history
    from data_agent.llm.client import Response
    from data_agent.agent.compact import COMPACTION_INSTRUCTIONS
    from tests.support.publication_runtime import native_operation_request
    from tests.test_necessary_scope_amendment import _setup,_suspend,_CHANGE,_ORIGINAL
    from tests.test_necessary_scope import answer
    loop,cfg,frame,proposal,_=_setup(engine)
    active=_suspend(loop,frame,proposal)
    selected=answer(loop,active,'confirm_amendment')
    loop._auto_save()
    state=loop.context.analysis_state
    root,=[r for r in state.answer_requirements if r.get('request_root') and r['original_text']==_CHANGE]
    owner,=[r for r in state.answer_requirements if r.get('request_root') and r['original_text']==_ORIGINAL]
    state_path=cfg.sessions_resolved/loop.session_id/'analysis_state.json'
    from data_agent.session.public_messages import _expanded_public_history
    from copy import deepcopy
    original_root=deepcopy(root)
    original_owner=deepcopy(owner)
    original_controls=deepcopy(state.pending_confirmations)
    expanded=_expanded_public_history(loop.messages,loop.session_id,strict=True)
    change,=[m for m in expanded if m.get('request_id')==root['source_message_ref']]
    assert change['content']==_CHANGE
    assert selected.confirmation_id and selected.response_id
    # Two later independent requests move the real change out of the retained
    # tail. Bounded background material makes actual compaction worthwhile.
    native_operation_request(loop,'Archive-only background.\n'+
        'Background reference paragraph; it does not revise the orders business.\n\n'*250,[])
    for original in ('Independent consultation one.','Independent consultation two.'):
        native_operation_request(loop,original,[])
    loop._auto_save()
    private=state_path.read_bytes()
    class Summary:
        def chat(self,messages,system='',tools=None):
            assert system==COMPACTION_INSTRUCTIONS and tools is None
            supplied=json.loads(messages[0]['content'])
            assert set(supplied)=={'focus','archive','messages'}
            assert any(m.get('request_id')==root['source_message_ref'] and m['content']==_CHANGE
                       for m in supplied['messages'])
            return Response(text='The original business and typed changes remain in the canonical archive.')
    compacted=compact_history(loop.session_id,Summary(),loop.messages,CompactState(),token_threshold=1024)
    save_session(compacted,loop.session_id,merge_protect=False)
    assert all(m.get('request_id')!=root['source_message_ref'] for m in compacted)
    assert load_canonical_history(loop.session_id).messages==compacted
    expanded=Context().run(lambda:_expanded_public_history(compacted,loop.session_id,strict=True))
    restored,=[m for m in expanded if m.get('request_id')==root['source_message_ref']]
    assert restored==change and restored['content']==_CHANGE
    from data_agent.agent.analysis_state import load_analysis_state
    cold=load_analysis_state(loop.session_id)
    assert next(r for r in cold.answer_requirements if r['id']==root['id'])==original_root
    assert next(r for r in cold.answer_requirements if r['id']==owner['id'])==original_owner
    assert all(c in cold.pending_confirmations for c in original_controls)
    assert state_path.read_bytes()==private
    archive=cfg.sessions_resolved/loop.session_id/'transcripts'/compacted[0]['canonical_transcript']['filename']
    original_archive=archive.read_bytes()
    archive.write_bytes(b'changed archive')
    with pytest.raises((ValueError,OSError)):
        Context().run(lambda:_expanded_public_history(compacted,loop.session_id,strict=True))
    assert state_path.read_bytes()==private and original_archive!=archive.read_bytes()
