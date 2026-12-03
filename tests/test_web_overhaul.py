"""Comprehensive tests for Web UI Overhaul (Phase 1-5).
Covers: bug fixes, CLI feature parity, UI/UX, artifact downloads, visual polish.
"""
from data_agent.agent.publication.contracts import SCHEMA as CURRENT_ANSWER_SCHEMA
from tests.test_trusted_publication_semantics import engine

import json
import pytest
import sys
import os
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


@pytest.fixture
def client():
    from data_agent.web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


@pytest.fixture
def html(client):
    return client.get("/").data.decode("utf-8")


@pytest.fixture
def js(client):
    return client.get("/static/js/app.js").data.decode("utf-8")


@pytest.fixture
def css(client):
    return client.get("/static/css/app.css").data.decode("utf-8")


@pytest.fixture
def buttons_with_ancestors(html):
    """Parse actual app HTML, preserving structural locations and bindings."""
    from html.parser import HTMLParser

    class Buttons(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack, self.buttons = [], []

        def handle_starttag(self, tag, attrs):
            node = (tag, dict(attrs))
            if tag == 'button':
                self.buttons.append((node[1], list(self.stack)))
            if tag not in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
                           'link', 'meta', 'param', 'source', 'track', 'wbr'}:
                self.stack.append(node)

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index][0] == tag:
                    del self.stack[index:]
                    break

    parsed = Buttons()
    parsed.feed(html)
    return parsed.buttons


def test_rewind_dialog_action_is_bound_to_the_topbar_button(buttons_with_ancestors):
    matches = [(attrs, ancestors) for attrs, ancestors in buttons_with_ancestors
               if attrs.get('title') == '回退对话']
    assert len(matches) == 1
    attrs, ancestors = matches[0]
    assert attrs['@click'] == 'showRewindDialog()'
    assert attrs[':disabled'] == '!currentSessionId || turns.length === 0'
    assert any(tag == 'header' and 'top-bar' in parent.get('class', '').split()
               for tag, parent in ancestors)
    assert not any('x-for' in parent for _, parent in ancestors)


def test_message_rewind_action_uses_its_own_round_in_the_user_loop(buttons_with_ancestors):
    matches = [(attrs, ancestors) for attrs, ancestors in buttons_with_ancestors
               if attrs.get('@click') == 'rewindMessage(turn.roundIndex, turn.isControlResponse)']
    assert len(matches) == 1
    attrs, ancestors = matches[0]
    assert attrs['@click'] == 'rewindMessage(turn.roundIndex, turn.isControlResponse)'
    assert '回退所属问题并重新发送' in attrs[':title']
    assert attrs['x-show'] == 'currentSessionId && !isLoading'
    assert any(tag == 'template' and parent.get('x-for') == '(turn, idx) in turns'
               for tag, parent in ancestors)
    assert any(parent.get('x-show') == "turn.role === 'user'" for _, parent in ancestors)


@pytest.fixture
def sessions(client):
    resp = client.get("/api/sessions")
    return resp.get_json()


def test_static_method_material_shell_exists(html, js, css):
    assert "managementCenter" in html
    assert "methodMaterials" in html
    assert "openManagementCenter" in js and "fetch('/api/skills')" in js
    assert "mgmt-overlay" in css
    assert "mgmt-sidebar" in css


def test_management_center_uses_chinese_settings_interaction(html, js):
    assert "返回应用" in html
    assert "分析方法材料" in html
    assert "在新标签页打开" in html
    assert "\ufffd" not in html and "鍦ㄦ柊" not in html
    assert "知识库" not in html
    assert "会话搜索" not in html
    assert "方法材料由版本控制维护" in html
    assert "MCP 服务器" not in html and "记忆" not in html
    assert "添加技能" not in html and "添加服务器" not in html
    assert "openSkillDrawer" not in js and "openMcpDrawer" not in js


# =====================================================
# Phase 1: Critical Bug Fixes
# =====================================================


class TestArtifactFileServing:
    """Exact original files remain scoped to their receipt and byte identity."""

    @pytest.mark.parametrize('scope', ['project', 'sessions'])
    def test_owned_file_bytes_remain_readable_and_same_prefix_sibling_is_denied(self, tmp_path, monkeypatch, scope, engine):
        import hashlib
        from contextvars import Context
        from urllib.parse import urlencode
        from data_agent.llm.client import ToolCall
        from data_agent.agent.publication.products import tool_display_projection
        from data_agent.web.app import create_app
        from tests.support.publication_runtime import native_operation_request,native_tool_receipt
        loop,cfg=engine
        monkeypatch.setattr(cfg,'project_dir',tmp_path/'project')
        base=cfg.project_resolved if scope=='project' else cfg.sessions_resolved
        base.mkdir(parents=True,exist_ok=True)
        sibling=base.with_name(base.name+'-sibling');sibling.mkdir()
        raw=b'owned original\r\n\x00\xff'
        path=base/'original.dat' if scope=='project' else base/loop.session_id/'output'/'original.dat'
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        (sibling/'foreign.dat').write_bytes(b'foreign original')
        reference=path.relative_to(base).as_posix()
        prefix='sessions/' if scope=='sessions' else ''
        file_reference=prefix+reference if scope=='sessions' else str(path)
        if scope=='sessions':
            from data_agent.session.artifact_paths import resolve_reference
            with pytest.raises(ValueError,match='Path escapes workspace'):
                resolve_reference(str(path),project=cfg.project_resolved,
                                  sessions=cfg.sessions_resolved,session_id=loop.session_id)
        methods=['list_files','read_file']
        native_operation_request(loop,'Deliver exactly the selected original file bytes; directory access grants no other source.',methods)
        rid,result=native_tool_receipt(loop,'registry','list_files',{'pattern':'**/*'})
        if scope == 'project':
            # A loose project file does not become a registered reference by
            # changing the project root. The session's output is tested below.
            assert rid and all(row['canonical_path'] != str(path.resolve()) for row in result['entries'])
            def denied_unregistered():
                with create_app().test_client() as http:
                    query = urlencode({'session_id': loop.session_id, 'receipt_id': rid})
                    assert http.get('/api/files/original.dat?' + query).status_code == 403
                    assert http.get('/api/files/' + sibling.name + '/foreign.dat?' + query).status_code == 404
            Context().run(denied_unregistered)
            return
        assert rid and any(row['canonical_path']==str(path.resolve()) and row['sha256']==hashlib.sha256(raw).hexdigest() for row in result['entries'])
        receipt=next(row for row in loop.context.analysis_state.tool_receipts if row['id']==rid)
        display=tool_display_projection(loop.context,receipt,{'summary':'Exact catalogue','data':result})
        query=urlencode({'session_id':loop.session_id,'receipt_id':rid})
        url='/api/files/'+prefix+reference+'?'+query
        assert url in display['summary']
        loop.context.analysis_state.save()
        def download():
            with create_app().test_client() as http:
                response=http.get(url)
                assert response.status_code==200 and response.data==raw
                assert http.get('/api/files/'+prefix+reference).status_code==403
                denied=http.get('/api/files/'+prefix+'%2e%2e/'+sibling.name+'/foreign.dat?'+query)
                assert denied.status_code==403 and denied.get_json()=={'error':'Access denied'}
                assert http.get('/api/files/'+prefix+reference+'?'+urlencode({'session_id':'other','receipt_id':rid})).status_code==403
                assert http.get('/api/files/'+prefix+reference+'?'+urlencode({'session_id':loop.session_id,'receipt_id':'missing'})).status_code==403
        download();Context().run(download)
        path.write_bytes(b'overwritten working copy')
        try:
            with create_app().test_client() as http:assert http.get(url).status_code==403
        finally:path.write_bytes(raw)
        original=cfg.sessions_resolved/loop.session_id/receipt['detail_ref']['path']
        original_raw=original.read_bytes()
        try:
            original.write_bytes(b'corrupted original')
            with create_app().test_client() as http:assert http.get(url).status_code==403
        finally:original.write_bytes(original_raw)
        assert path.read_bytes()==raw and (sibling/'foreign.dat').read_bytes()==b'foreign original'

    def test_sessions_path_returns_404_not_403(self, client):
        """sessions/ prefixed paths should resolve to sessions_resolved, return 404 if file missing."""
        resp = client.get("/api/files/sessions/nonexist/charts/test.html")
        assert resp.status_code == 404
        data = resp.get_json()
        assert data["error"] == "File not found"

    def test_sessions_path_no_access_denied(self, client):
        """sessions/ paths should NOT return 403 (access denied)."""
        resp = client.get("/api/files/sessions/nonexist/test.html")
        assert resp.status_code != 403

    def test_project_path_still_works(self, client):
        """Non-sessions paths should still use project_resolved."""
        resp = client.get("/api/files/data/nonexist.csv")
        assert resp.status_code == 404


class TestMermaidChartRendering:
    """1.2 Fix mermaid/chart rendering."""

    def test_mermaid_typeof_guard(self, js):
        assert "typeof mermaid" in js

    def test_mutation_observer_setup(self, js):
        assert "_setupRenderObserver" in js
        assert "_setupRenderObserver()" in js  # Called in init

    def test_observer_uses_mutationobserver(self, js):
        assert "new MutationObserver" in js

    def test_render_guard_for_undefined_mermaid(self, js):
        """Guard should check mermaid is defined before rendering."""
        # Find the method definition (async _renderMermaidInElement)
        idx = js.find("async _renderMermaidInElement(el)")
        if idx < 0:
            idx = js.find("_renderMermaidInElement(el)")
        assert idx > 0
        # Check guard is inside the method body
        method_text = js[idx : idx + 3000]
        assert "typeof mermaid" in method_text


    def test_empty_chart_reference_is_replaced_by_visible_missing_reference_notice(self, js):
        assert r"\[\[chart:([^\]\n]*)\]\]" in js

    def test_unreferenced_charts_render_after_markdown_as_supplemental(self, html, js):
        assert "renderMarkdown(turn.content, turn)" in html
        assert "Supplemental charts" in html or "补充图表" in html
        assert "supplementalArtifacts(turn)" in html
        assert "supplementalArtifacts(turn)" in js

    def test_saved_result_uses_the_accepted_reply_artifacts(self, js):
        assert "turn.acceptedChartArtifacts = data.reply_artifacts" in js
        assert "currentAssistant.acceptedChartArtifacts = msg.accepted_artifacts" in js


    def test_chart_references_can_resolve_session_level_artifacts(self, js):
        assert "_chartSearchArtifacts(turn)" in js
        assert "this.sessionArtifacts" in js
        assert "_replaceChartReferences(text, turn)" in js

    def test_live_artifact_updates_are_scoped_to_current_session(self, js):
        assert "_artifactBelongsToSession" in js
        assert "sessionId === this.currentSessionId" in js
        assert "this._addTurnArtifact(turn, art, sessionId)" in js

    def test_data_backed_mermaid_charts_are_blocked(self, js):
        assert "_isDataBackedMermaid" in js
        assert "xychart-beta" in js
        assert "Data-backed Mermaid charts are blocked" in js


class TestSessionSorting:
    """1.3 Fix session sorting by time."""

    def test_sessions_returned_as_list(self, client):
        resp = client.get("/api/sessions")
        assert resp.status_code == 200
        assert isinstance(resp.get_json(), list)

    def test_sessions_sorted_by_saved_at_desc(self, client, sessions):
        """P7/R3：不再因隔离目录空而跳过；用两个合成会话验证排序。"""
        if len(sessions) <= 1:
            sessions = self._seed_two_sessions(client)
        dates = [s.get("saved_at", "") for s in sessions]
        for i in range(len(dates) - 1):
            if dates[i] and dates[i + 1]:
                assert dates[i] >= dates[i + 1], (
                    f"Sessions not sorted: {dates[i]} should >= {dates[i+1]}"
                )

    @staticmethod
    def _seed_two_sessions(client):
        import json as _json

        from data_agent.config import get_config
        from data_agent.session.history import save_session

        messages = [
            {"role": "user", "content": "你好"},
            {"role": "assistant", "content": "你好，请上传数据。"},
        ]
        for session_id, saved_at in (
            ("web_overhaul_sort_newer", "2026-09-06 21:00:00"),
            ("web_overhaul_sort_older", "2026-09-06 20:00:00"),
        ):
            save_session(messages, session_id)
            meta_path = get_config().sessions_resolved / session_id / "meta.json"
            meta = _json.loads(meta_path.read_text(encoding="utf-8"))
            meta["saved_at"] = saved_at
            meta_path.write_text(_json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return client.get("/api/sessions").get_json()


class TestPopoverOverflow:
    """1.5 Fix popover overflow for bottom items."""

    def test_popover_viewport_detection(self, js):
        assert "viewportHeight" in js
        assert "requestAnimationFrame" in js

    def test_popover_above_button_logic(self, js):
        assert "rect.top - ph" in js
        assert "global-popover" in js


# =====================================================
# Phase 2: CLI Feature Parity
# =====================================================


class TestRewindUI:
    """2.1 Interactive rewind UI."""

    def test_rewind_modal_data_property(self, js):
        assert "rewindModal" in js

    def test_show_rewind_dialog_method(self, js):
        assert "showRewindDialog" in js

    def test_do_rewind_method(self, js):
        assert "doRewind" in js

    def test_rewind_info_api_call(self, js):
        assert "/rewind-info" in js

    def test_rewind_modal_html(self, html):
        assert "Rewind Conversation" in html or "回退对话" in html
        assert "rewindModal.show" in html
        assert "selectedRound" in html


    def test_rewind_info_endpoint_exists(self, client, sessions):
        """P7/R3：不再因隔离目录空而跳过；准备合成会话验证端点。"""
        if not sessions:
            from data_agent.session.history import save_session

            save_session(
                [
                    {"role": "user", "content": "分析数据"},
                    {"role": "assistant", "content": "结论：收入下降。"},
                ],
                "web_overhaul_rewind_probe",
            )
            sessions = client.get("/api/sessions").get_json()
        sid = sessions[0]["session_id"]
        resp = client.get(f"/api/sessions/{sid}/rewind-info")
        assert resp.status_code == 200

    def test_show_toast_after_rewind(self, js):
        assert "showToast" in js
        # Q22: going back forks; the toast says so and the parent is preserved.
        assert "已从 Round" in js and "原会话保留" in js
        assert "已回滚到 Round" not in js


    def test_live_user_turn_round_index_is_one_based(self, js):
        assert "roundIndex: this._countUserTurns(state.turns) + 1" in js

    def test_rewind_forks_and_the_parent_keeps_its_history(self, tmp_path: Path, monkeypatch):
        from data_agent import config as config_module
        from data_agent.config import AgentConfig
        from data_agent.session.history import load_session, save_session
        from data_agent.web.app import create_app

        cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
        monkeypatch.setattr(config_module, "_config", cfg)

        session_id = "rewind_persist"
        save_session(
            [
                {"role": "user", "content": "round 1"},
                {"role": "assistant", "content": "answer 1"},
                {"role": "user", "content": "round 2"},
                {"role": "assistant", "content": "answer 2"},
                {"role": "user", "content": "round 3"},
                {"role": "assistant", "content": "answer 3"},
            ],
            session_id,
            extra_meta={"publication_schema":CURRENT_ANSWER_SCHEMA},
        )

        app = create_app()
        app.config["TESTING"] = True
        response = app.test_client().post(f"/api/sessions/{session_id}/branch",
                                          json={"through_round": 1})

        assert response.status_code == 200
        # The parent is untouched; the branch keeps only the first round.
        parent = load_session(session_id)
        assert [m["content"] for m in parent["messages"]] == [
            "round 1", "answer 1", "round 2", "answer 2", "round 3", "answer 3"]
        branch = load_session(response.get_json()["session_id"])
        assert [m["content"] for m in branch["messages"]] == ["round 1", "answer 1"]

    def test_save_session_can_intentionally_truncate_for_rewind(self, tmp_path: Path, monkeypatch):
        from data_agent import config as config_module
        from data_agent.config import AgentConfig
        from data_agent.session.history import load_session, save_session

        cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
        monkeypatch.setattr(config_module, "_config", cfg)

        session_id = "rewind_save"
        save_session(
            [
                {"role": "user", "content": "round 1"},
                {"role": "assistant", "content": "answer 1"},
                {"role": "user", "content": "round 2"},
                {"role": "assistant", "content": "answer 2"},
            ],
            session_id,
        )

        save_session(
            [{"role": "user", "content": "round 1"}, {"role": "assistant", "content": "answer 1"}],
            session_id,
            merge_protect=False,
        )

        persisted = load_session(session_id)
        assert [m["content"] for m in persisted["messages"]] == ["round 1", "answer 1"]


class TestCompactFocus:
    """2.2 Enhanced compact with focus parameter."""

    def test_compact_dialog_data(self, js):
        assert "compactDialog" in js

    def test_do_compact_method(self, js):
        assert "doCompact" in js

    def test_compact_dialog_html(self, html):
        assert "Compress Context" in html or "压缩上下文" in html
        assert "compactDialog.focus" in html

    def test_focus_input_placeholder(self, html):
        assert "key findings" in html or "focus" in html

    def test_backend_accepts_focus_param(self):
        """Verify commands.py reads focus from request body."""
        from data_agent.web.blueprints.commands import compact_context
        import inspect
        source = inspect.getsource(compact_context)
        assert "focus" in source


# =====================================================
# Phase 3: UI/UX Improvements
# =====================================================


class TestThinkingAnimation:
    """3.1 Dynamic analyzing status animation."""

    def test_thinking_states_array(self, js):
        assert "_thinkingStates" in js
        assert "思考中" in js
        assert "分析数据" in js
        assert "生成洞察" in js

    def test_start_thinking_cycle(self, js):
        assert "_startThinkingCycle" in js

    def test_stop_thinking_cycle(self, js):
        assert "_stopThinkingCycle" in js

    def test_thinking_cycle_on_llm_call_start(self, js):
        assert "_startThinkingCycle(turn)" in js

    def test_thinking_cycle_stops_on_sse_end(self, js):
        assert "_stopThinkingCycle()" in js

    def test_pulsing_dot_html(self, html):
        assert "animate-ping" in html
        assert "bg-blue-400" in html
        assert "bg-blue-500" in html

    def test_chinese_fallback_text(self, html):
        assert "正在分析本轮问题" in html

    def test_streamed_reply_keeps_process_and_formal_body_separate(self, html, js):
        assert 'data-testid="reply-process"' in html
        assert ':open="turn.isResponding && !turn.replyId"' in html
        assert 'data-testid="reply-body"' in html
        assert 'turn.isResponding = false' in js


class TestSessionIndicator:
    """3.2 Session processing indicator in sidebar."""

    def test_session_loading_check(self, html):
        assert "_sessionStates[s.session_id]" in html

    def test_focus_refresh_keeps_actual_session_and_run_identity(self, js):
        assert "visibilitychange" in js
        assert "this._loadObservedSession(sid, state, state._serverRun || null)" in js
        assert "this._watchRunState(sid, state)" in js

    def test_ping_animation_class(self, html):
        assert "animate-ping" in html


class TestLineSpacing:
    """3.5 Unified response line spacing."""

    def test_prose_font_size(self, css):
        assert "font-size: 0.875rem" in css

    def test_prose_p_margin(self, css):
        assert "margin-top: 0.625em" in css
        assert "margin-bottom: 0.625em" in css


class TestComposerAndKratosIcons:
    """Chat composer alignment and requested Kratos icon replacements."""

    def test_composer_alignment_styles(self, html, css):
        assert "composer-input" in html
        assert "composer-actions" in html
        assert ".composer-input" in css
        assert "min-height: 3.5rem" in css
        assert "top: 50%" in css

    def test_kratos_icons_are_used_for_requested_actions(self, html):
        assert "icons/kratos-compress.svg" in html
        assert "icons/kratos-rewind.svg" in html
        assert "kratos-icon-compact" in html
        assert "kratos-icon-rewind" in html

    def test_kratos_icon_assets_are_served(self, client):
        for filename in [
            "kratos-compress.svg",
            "kratos-rewind.svg",
        ]:
            resp = client.get(f"/static/icons/{filename}")
            assert resp.status_code == 200
            assert resp.mimetype == "image/svg+xml"


# =====================================================
# Artifact downloads
# =====================================================


class TestArtifactDownloads:
    """Retained graph and data files are not truncated in the download list."""


    def test_artifacts_section_unlimited(self, html):
        assert "Artifacts" in html
        assert "sessionArtifacts.slice(0, 8)" not in html


# =====================================================
# Phase 5: Visual Polish
# =====================================================


class TestVisualPolish:
    """5.1-5.3 Empty state, scrollbar, dark mode."""

    def test_gradient_empty_state(self, html):
        assert "from-blue-50" in html
        assert "to-indigo-100" in html

    def test_prompt_suggestions(self, html):
        assert "Analyze the trends" in html or "分析趋势" in html or "分析数据趋势" in html
        assert "What insights" in html or "有什么洞察" in html or "你能发现什么洞察" in html
        assert "Create a visualization" in html or "创建可视化" in html or "创建数据可视化" in html

    def test_suggestions_set_input_text(self, html):
        assert "inputText = " in html

    def test_firefox_scrollbar(self, css):
        assert "scrollbar-width: thin" in css

    def test_sidebar_active_state(self, css):
        assert ":active" in css

    def test_mermaid_dark_mode_observer(self, html):
        assert "MutationObserver" in html


# =====================================================
# Regression: Core features still work
# =====================================================


class TestCoreRegression:
    """Ensure existing features are not broken."""

    def test_homepage_loads(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert b"Data Agent" in resp.data

    def test_capabilities_api(self, client):
        resp = client.get("/api/capabilities")
        assert resp.status_code == 200

    def test_models_api(self, client):
        resp = client.get("/api/models")
        assert resp.status_code == 200

    def test_projects_api(self, client):
        resp = client.get("/api/projects")
        assert resp.status_code == 200

    def test_static_js(self, client):
        resp = client.get("/static/js/app.js")
        assert resp.status_code == 200

    def test_static_css(self, client):
        resp = client.get("/static/css/app.css")
        assert resp.status_code == 200

    def test_alpinejs_loaded(self, html):
        assert "alpinejs" in html

    def test_tailwind_loaded(self, html):
        assert "tailwindcss" in html

    def test_marked_loaded(self, html):
        assert "marked" in html

    def test_mermaid_loaded(self, html):
        assert "mermaid" in html

    def test_highlightjs_loaded(self, html):
        assert "highlight" in html

    def test_chat_input_exists(self, html):
        assert "inputBox" in html
        assert "sendMessage()" in html

    def test_file_upload_exists(self, html):
        assert "uploadFile" in html

    def test_pause_button_exists(self, html):
        assert "interruptTurn()" in html

    def test_confirmation_dialog_exists(self, html):
        assert "confirmation" in html
        assert "Submit" in html or "提交" in html

    def test_config_modal_exists(self, html):
        assert "configModal" in html

    def test_artifacts_modal_exists(self, html):
        assert "artifactsModal" in html

    def test_sessions_list_in_sidebar(self, html):
        assert "sessionSearch" in html

    def test_projects_section_in_sidebar(self, html):
        assert "Projects" in html

    def test_js_syntax_valid(self):
        """Verify JS file is syntactically valid."""
        import subprocess
        result = subprocess.run(
            ["node", "-c", "src/data_agent/web/static/js/app.js"],
            capture_output=True, text=True
        )
        assert result.returncode == 0, f"JS syntax error: {result.stderr}"

    def test_python_artifacts_syntax(self):
        import ast
        for f in [
            "src/data_agent/web/blueprints/artifacts.py",
            "src/data_agent/web/blueprints/commands.py",
            "src/data_agent/session/history.py",
        ]:
            with open(f, encoding="utf-8") as fh:
                ast.parse(fh.read())


class TestConfirmationRuntimeRestore:
    def test_resume_payload_uses_runtime_confirmation_contract(self, js):
        assert "confirmation_id: confirmation.confirmation_id" in js
        assert "expected_version: confirmation.version" in js
        assert "idempotency_key: confirmation._idempotencyKey" in js
        assert "suspension_id: suspensionId" not in js


def test_analysis_state_endpoint_emits_strict_json_without_changing_raw_measurements(tmp_path,monkeypatch):
    from data_agent.config import get_config
    cfg=get_config();monkeypatch.setattr(cfg,'sessions_dir',tmp_path/'sessions')
    sid = "state_nonfinite"
    path=tmp_path/'sessions'/sid/'analysis_state.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps({'session_id': sid, 'evidence_records': [{'id': 'ev_actual', 'dataset': 'orders', 'measurements': [{'metric': 'amount', 'value': 120}, {'metric': 'undefined_statistic', 'value': float('nan')}, {'metric': 'unbounded_statistic', 'value': float('inf')}, {'metric': 'negative_unbounded', 'value': -float('inf')}]}]},ensure_ascii=False),encoding='utf-8')
    before = path.read_bytes()
    from data_agent.web.app import create_app
    response = create_app().test_client().get(f"/api/sessions/{sid}/analysis")
    def invalid_constant(value): raise AssertionError("nonstandard JSON constant: "+value)
    payload = json.loads(response.get_data(as_text=True), parse_constant=invalid_constant)
    assert response.status_code == 200
    assert "state" not in payload and "goal" not in payload["summary"]
    from data_agent.web.event_bus import _json_safe
    internal_projection=_json_safe(json.loads(before))
    assert [m["value"] for m in internal_projection["evidence_records"][0]["measurements"]] == [120,None,None,None]
    assert payload["summary"]["evidence_records"] == 1
    assert path.read_bytes() == before


def test_web_analysis_state_endpoint_and_reset(tmp_path, monkeypatch):
    from data_agent.config import get_config
    cfg = get_config()
    monkeypatch.setattr(cfg, 'sessions_dir', tmp_path / 'sessions')
    session_id = 'web_analysis_state'
    state_dir = tmp_path / 'sessions' / session_id
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / 'analysis_state.json').write_text(json.dumps({'session_id': session_id, 'project_name': 'Revenue', 'goal': '分析收入下降原因', 'stage': 'execute', 'data_state': 'data_loaded', 'data_requirements': [{'id': 'req_1', 'goal': '收入分析'}], 'analysis_spec': {'id': 'spec_1', 'goal': '收入下降归因'}, 'evidence_records': [{'id': 'ev_1', 'claim': '收入下降主要来自渠道 A'}], 'pending_confirmations': [{'id': 'cf_1', 'status': 'pending', 'question': 'private workflow original'}], 'file_relationships': [{'evidence': 'private relationship evidence', 'uncertainties': 'private relationship uncertainties', 'diagnostic_only': True}]}, ensure_ascii=False), encoding='utf-8')
    from data_agent.web.app import create_app
    client = create_app().test_client()
    resp = client.get(f'/api/sessions/{session_id}/analysis')
    assert resp.status_code == 200
    body = resp.get_json()
    assert 'state' not in body and 'goal' not in body['summary']
    from data_agent.agent.analysis_state import load_analysis_state
    assert load_analysis_state(session_id).goal == '分析收入下降原因'
    assert body['summary']['requirements'] == 1
    assert body['summary']['has_spec'] is True
    assert body['summary']['evidence_records'] == 1
    assert body['summary']['workflow_notes'] == 1
    assert body['summary']['pending_confirmations'] == 0
    public_json=json.dumps(body)
    assert all(value not in public_json for value in ('private workflow original',
        'private relationship evidence','private relationship uncertainties','diagnostic_only'))
    reset_resp = client.post(f'/api/sessions/{session_id}/analysis/reset')
    assert reset_resp.status_code == 200
    reset_body = reset_resp.get_json()
    assert 'state' not in reset_body and 'goal' not in reset_body['summary']
    assert load_analysis_state(session_id).goal == ''
    assert reset_body['summary']['stage'] == 'discover'
    assert reset_body['summary']['evidence_records'] == 0
