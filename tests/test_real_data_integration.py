from tests.support.reference_materials import reference_item
"""Tests using real data files from test_doc directory for evidence and knowledge workflows."""

import json
from pathlib import Path

import pytest

from tests.support.real_data_manifest import REFERENCE_DATA_AVAILABLE, REFERENCE_DATA_DIR

from data_agent.knowledge.evidence import EvidenceStore
from data_agent.knowledge.library import KnowledgeLibrary
from data_agent.knowledge.retrieval import KnowledgeRetrievalService

TEST_DOC_DIR = REFERENCE_DATA_DIR


@pytest.mark.skipif(not REFERENCE_DATA_AVAILABLE, reason="canonical reference data is not installed")
class TestRealDataFiles:

    def test_create_knowledge_from_real_domain(self, tmp_path: Path):
        """Test creating knowledge items that match real data domains."""
        root = tmp_path / "knowledge"
        library = KnowledgeLibrary(root)

        # Knowledge about game analytics metrics
        kn = reference_item(library,
            title="游戏留存率定义",
            domain="游戏分析",
            content=(
                "次日留存率 = 第2日回访用户数 / 首日新增用户数 × 100%\n"
                "七日留存率 = 第7日回访用户数 / 首日新增用户数 × 100%\n"
                "留存率是衡量游戏质量和用户粘性的核心指标。"
            ),
            summary="游戏留存率指标计算方法",
            tags=["留存率", "游戏", "指标"],
        )

        assert kn.domain == "游戏分析"
        assert kn.status.value == "active"

        # Knowledge about revenue metrics
        kn2 = reference_item(library,
            title="游戏内购收入定义",
            domain="游戏分析",
            content=(
                "内购收入 = 付费用户消费金额总和\n"
                "ARPPU = 内购收入 / 付费用户数\n"
                "付费转化率 = 付费用户数 / 活跃用户数 × 100%"
            ),
            summary="游戏内购收入和付费指标定义",
            tags=["内购", "收入", "ARPPU", "付费转化率"],
        )

        results = library.search("留存率 游戏", domain="游戏分析")
        assert len(results) >= 1
        assert any("留存" in r.content for r in results)

        results = library.search("付费 ARPPU")
        assert len(results) == 1

    def test_simulated_session_with_real_data_context(self, tmp_path: Path):
        """Test evidence indexing with a simulated session about real data analysis."""
        root = tmp_path / "knowledge"
        sessions_dir = tmp_path / "sessions"

        # Create a session that simulates analyzing game retention data
        session_dir = sessions_dir / "game_retention_analysis"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps(
                {
                    "session_id": "game_retention_analysis",
                    "project_name": "游戏分析",
                    "saved_at": "2026-05-23 14:30:00",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (session_dir / "conversation.json").write_text(
            json.dumps(
                [
                    {"role": "user", "content": "请分析游戏B的留存数据，包括次日留存、七日留存和月留存"},
                    {"role": "assistant", "content": "我来分析游戏B的留存情况。首先加载留存数据文件 游戏B留存.xlsx。"},
                    {"role": "user", "content": "和游戏A的Banner数据对比一下展示效果"},
                    {"role": "assistant", "content": "游戏A的Banner汇总数据显示展示量较高，但点击率需要结合激励视频数据综合评估。"},
                    {"role": "user", "content": "还需要看内购数据"},
                    {"role": "assistant", "content": "游戏A内购数据显示付费转化率为3.5%，ARPPU为45元。建议结合省钱卡用户流水分析付费用户画像。"},
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        evidence = EvidenceStore(root, sessions_dir=sessions_dir)
        count = evidence.index_session("game_retention_analysis")
        assert count == 6

        # Search for retention-related evidence
        results = evidence.search("留存", project_id="游戏分析")
        assert len(results) >= 2

        # Search for revenue-related evidence
        results = evidence.search("内购 ARPPU 付费", project_id="游戏分析")
        assert len(results) >= 1

        # Search across all domains
        results = evidence.search("Banner")
        assert len(results) >= 1

    def test_full_retrieval_with_real_data_context(self, tmp_path: Path):
        """Test full retrieval workflow with real data domain context."""
        root = tmp_path / "knowledge"
        sessions_dir = tmp_path / "sessions"

        # Create knowledge
        library = KnowledgeLibrary(root)
        reference_item(library,
            title="省钱卡订单分析规则",
            domain="省钱卡",
            content="省钱卡订单数据用于分析用户购买行为，不包含退款订单。",
            summary="省钱卡订单数据规则",
            tags=["省钱卡", "订单"],
        )

        # Create conflicting memory
        # Create evidence session
        session_dir = sessions_dir / "savings_card"
        session_dir.mkdir(parents=True)
        (session_dir / "meta.json").write_text(
            json.dumps({"session_id": "savings_card", "project_name": "省钱卡"}),
            encoding="utf-8",
        )
        (session_dir / "conversation.json").write_text(
            json.dumps(
                [
                    {"role": "user", "content": "分析省钱卡订单数据"},
                    {"role": "assistant", "content": "省钱卡订单数据分析完成，共12345条订单记录"},
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        EvidenceStore(root, sessions_dir=sessions_dir).index_session("savings_card")

        # Full retrieval with conflict detection
        service = KnowledgeRetrievalService(root=root, sessions_dir=sessions_dir)
        context = service.retrieve(
            "省钱卡 订单 退款",
            domain="省钱卡",
            project_id="省钱卡",
            include_evidence=True,
            max_evidence_chars=1000,
        )

        # Knowledge should be found
        assert len(context.knowledge_items) >= 1

        # Memory should be found
        # Evidence should be found
        assert len(context.evidence_items) >= 1

        # Conflict should be detected (不包含 vs 包含所有)
        # Prompt context should be well-formed
        prompt = service.compose_prompt_context(context)
        assert "<retrieved_knowledge" in prompt
        assert "<session_evidence" in prompt
