from pathlib import Path

import data_agent.config as config_module

from data_agent.agent.loop import AgentLoop
from data_agent.agent.prompts import build_system_prompt
from data_agent.config import AgentConfig
from data_agent.tools import knowledge_tools


def test_tools_search_readonly_material_and_prompt_context(tmp_path: Path, monkeypatch):
    cfg = AgentConfig(WORKSPACE_DIR=tmp_path / "workspace", SESSIONS_DIR=tmp_path / "sessions")
    monkeypatch.setattr(config_module, "_config", cfg)
    knowledge_tools.reset_knowledge_services_for_tests()

    from tests.support.reference_materials import reference_item
    from data_agent.knowledge.library import KnowledgeLibrary
    created=reference_item(KnowledgeLibrary(cfg.knowledge_dir),'GMV definition','ecommerce',
        'GMV excludes canceled orders.',summary='GMV rule',tags=['metric'])
    results=knowledge_tools.search_knowledge('canceled',domain='ecommerce')
    assert results[0]['id']==created.id and results[0]['content']=='GMV excludes canceled orders.'
    prompt=knowledge_tools.retrieve_knowledge_context('canceled',domain='ecommerce')
    assert '<retrieved_knowledge' in prompt and created.id in prompt





def test_prompt_wraps_dynamic_context_without_project_knowledge_label(monkeypatch):


    prompt = build_system_prompt(
        tool_list="search_knowledge",
        domain_knowledge="<retrieved_knowledge>GMV rule</retrieved_knowledge>",
        user_input="分析 GMV",
    )

    assert "<retrieved_context>" in prompt
    assert "<project_knowledge>" not in prompt


def test_agent_loop_uses_recent_user_message_for_retrieval_query():
    loop = AgentLoop(client=object(), session_id="s1", project_name="demo")
    loop.messages = [
        {"role": "user", "content": "旧问题"},
        {"role": "assistant", "content": "回答"},
        {"role": "user", "content": "请按 GMV 分析成交表现"},
    ]

    assert loop._build_retrieval_query(loop.messages) == "请按 GMV 分析成交表现"
