from data_agent.knowledge.library import KnowledgeLibrary
from data_agent.knowledge.retrieval import KnowledgeRetrievalService, _query_terms


def test_query_terms_extract_chinese_metric_words():
    terms = _query_terms("帮我分析一下这个数据，我需要知道留存率和付费转化率的关系")

    assert "留存率" in terms
    assert "付费转化率" in terms
