from data_agent.knowledge.models import (
    EvidenceKind,
    KnowledgeStatus,
    RetrievedContext,
)


def test_model_enums_have_phase1_values():
    assert KnowledgeStatus.ACTIVE.value == "active"
    assert KnowledgeStatus.DEPRECATED.value == "deprecated"
    assert EvidenceKind.MESSAGE.value == "message"
def test_retrieved_context_defaults_to_empty_sections():
    context = RetrievedContext()

    assert context.knowledge_items == []
    assert context.evidence_items == []
