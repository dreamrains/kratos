"""Current no-data recovery and durable confirmation resume hints."""
from tests.support.publication_runtime import declare_review_original

from copy import deepcopy
import json

import pytest
from tests.test_trusted_publication_semantics import engine

from data_agent.agent.analysis_state import AnalysisSessionState
from data_agent.agent.confirmation_policy import (
    is_actionable_pending_confirmation,
    pending_confirmation_gate,
)


class TestP08NoDataRecovery:

    def test_no_data_prompt_gets_short_recovery_instruction(self, engine):
        """Original no-data recovery is visible, source-backed and actionable."""
        from tests.support.publication_runtime import _NativeProductModel
        from data_agent.agent.publication.accepted_answers import read_answer
        loop, _ = engine
        for name in list(loop.context.workspace.list_datasets()):
            loop.context.workspace.remove(name)
        assert not loop.context.workspace.list_datasets()
        original = "missing_orders"
        model = _NativeProductModel(original,None,'list_data',{},[],
            expected_result_available=False,expected_root_kind='result',
            terminal_content=[{'purpose':'limitation','text':'当前没有可分析的数据，缺少 missing_orders 原始文件。'},
                              {'purpose':'conditional_action','text':'下一步：请上传 missing_orders 对应原始文件。'}])
        loop.client=loop.auxiliary_llm_client=model
        declare_review_original(loop,original=original)
        events=list(loop.stream_turn(original))
        assert not [e for e in events if e['type'] in {'error','suspended'}],events
        answer=read_answer(loop.session_id,loop.context.analysis_state.accepted_answers[-1])
        assert '缺少数据' in answer['body'] or '没有可分析的数据' in answer['body']
        assert '请上传 missing_orders' in answer['body']
        assert '路线菜单' not in answer['body']
        assert len(model.audit_requests)==1
        scoped = model.audit_requests[0]
        assert [r['text'] for r in scoped['parts'].values() if r['kind'] == 'request'] == [original]
        assert [r['tool_name'] for r in loop.context.analysis_state.tool_receipts if r['tool_name']!='tool_search']==['list_data']
        assert any(c['target']['tool']=='list_data' and c['value'] in ({},[]) for c in answer['source_snapshot']['claims'])
        assert all(o['status']!='answered' for o in answer['requirement_outcomes'])

    def test_with_data_no_recovery_block(self, tmp_path, monkeypatch):
        import pandas as pd
        from data_agent.config import get_config
        from data_agent.agent.context import use_agent_context
        from data_agent.agent.loop import AgentLoop
        from data_agent.llm.client import ToolCall
        from data_agent.session.task_manager import task_manager
        from tests.support.publication_runtime import prepare_original_request
        from tests.support.execution_authorization import authorize_existing_request

        cfg = get_config()
        monkeypatch.setattr(cfg, 'sessions_dir', tmp_path / 'sessions')
        monkeypatch.setattr(cfg, 'workspace_dir', tmp_path / 'workspace')
        monkeypatch.setattr(task_manager, '_dir', cfg.workspace_resolved / 'tasks')
        monkeypatch.setattr(task_manager, '_next_id_val', 0)
        loop = AgentLoop(client=object(), session_id="p08_with_data")
        with use_agent_context(loop.context):
            loop.context.workspace.add('sales', pd.DataFrame({'amount': [1, 2, 3, 4, 5], 'orders': [1, 1, 1, 1, 1]}))
            loop.context.workspace.persist_dataset(loop.session_id, 'sales')
            loop.context.workspace.save_meta(loop.session_id)
            assert loop.context.workspace.get('sales').shape == (5, 2)
            root = prepare_original_request(loop, '分析 sales')
            author = authorize_existing_request(
                loop, permitted=(), proposed=(ToolCall('catalog', 'list_data', {}),))
            assert root['original_text'] == '分析 sales' and len(author.requests) == 1
            prompt = loop._build_system_prompt()

        assert "<no_data_recovery>" not in prompt
