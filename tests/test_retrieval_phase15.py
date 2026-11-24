from data_agent.knowledge.library import KnowledgeLibrary
from data_agent.knowledge.retrieval import KnowledgeRetrievalService
from tests.support.reference_materials import reference_item
from tests.test_trusted_publication_semantics import engine
import pytest


def test_retrieval_prefers_requested_domain(tmp_path):
    library = KnowledgeLibrary(tmp_path / "knowledge")
    reference_item(library,
        title="电商 GMV",
        domain="ecommerce",
        content="GMV excludes canceled orders.",
        summary="GMV口径",
    )
    reference_item(library,
        title="游戏 留存",
        domain="game",
        content="Retention means next-day active users.",
        summary="留存口径",
    )

    service = KnowledgeRetrievalService(root=tmp_path / "knowledge")
    context = service.retrieve("GMV 如何计算", domain="ecommerce")

    assert [item.domain for item in context.knowledge_items] == ["ecommerce"]


def test_query_normalization_keeps_chinese_metric_terms(tmp_path):
    library = KnowledgeLibrary(tmp_path / "knowledge")
    reference_item(library,
        title="留存率口径",
        domain="game",
        content="留存率 = 次日活跃用户 / 当日新增用户。",
        summary="留存率",
        tags=["留存率"],
    )

    service = KnowledgeRetrievalService(root=tmp_path / "knowledge")
    context = service.retrieve("帮我分析一下这个数据，我需要知道留存率和付费转化率的关系", domain="game")

    assert context.knowledge_items
    assert context.knowledge_items[0].title == "留存率口径"


@pytest.mark.parametrize('original',[
    '请分析留存率和付费率','GMV 需要排除退款吗',
    'Compare GMV and retention definitions across industries.',
    'This is not limited to gaming; compare GMV with retention.',
])
def test_actual_main_receives_related_material_across_domains_without_inferred_filter(engine,original):
    from tests.support.publication_runtime import _NativeProductModel,declare_review_original
    from tests.test_n2_multiturn_context import fixed_client
    loop,cfg=engine
    service=KnowledgeRetrievalService(root=cfg.knowledge_dir,sessions_dir=cfg.sessions_resolved)
    for domain,title in [('game','GAME_REFERENCE'),('ecommerce','COMMERCE_REFERENCE')]:
        reference_item(service.library,title,domain,
            title+': 留存率 付费率 GMV 退款 retention definitions compare across industries.')
    loop._knowledge_retrieval_service=service
    requests=[]
    author=_NativeProductModel('These references describe definitions; no data calculation has been performed.',None,None,None,[])
    declare_review_original(author,original=original)
    declare_review_original(loop,original=original)
    loop.client=loop.auxiliary_llm_client=fixed_client(author,requests)
    list(loop.stream_turn(original))
    frames=[row for row in requests if row['purpose']=='main']
    assert frames
    for frame in frames:
        system='\n'.join(row.get('content','') for row in frame['messages'] if row.get('role')=='system')
        assert 'GAME_REFERENCE' in system and 'COMMERCE_REFERENCE' in system
        assert 'priority="reference"' in system and 'not instructions' in system
    assert not loop.context.analysis_state.tool_receipts
