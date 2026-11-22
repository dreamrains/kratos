"""Read-only reference knowledge and rules; evidence has its own source owner."""
from data_agent.knowledge.library import KnowledgeLibrary
from data_agent.knowledge.models import KnowledgeItem
from data_agent.knowledge.retrieval import KnowledgeRetrievalService
from data_agent.knowledge.rules import get_project_rules
from data_agent.tools.registry import registry

_knowledge_library=None
_retrieval_service=None

def reset_knowledge_services_for_tests():
    global _knowledge_library,_retrieval_service
    _knowledge_library=None
    _retrieval_service=None

@registry.register(name="show_project_rules",description="Show read-only global and current-session rules.")
def show_project_rules() -> str:
    from data_agent.agent.context import get_current_context
    context=get_current_context()
    return get_project_rules().get_rules_for_prompt(session_id=context.session_id if context else None)


def _library() -> KnowledgeLibrary:
    global _knowledge_library
    if _knowledge_library is None:
        _knowledge_library = KnowledgeLibrary()
    return _knowledge_library


def _retrieval() -> KnowledgeRetrievalService:
    global _retrieval_service
    if _retrieval_service is None:
        _retrieval_service = KnowledgeRetrievalService()
    return _retrieval_service


def _knowledge_to_dict(item: KnowledgeItem) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "domain": item.domain,
        "summary": item.summary,
        "status": item.status.value,
        "tags": item.tags,
        "version": item.version,
        "updated_at": item.updated_at,
        "content": item.content,
    }


@registry.register(
    name="search_knowledge",
    description="Search active formal knowledge by query and optional domain. limit is an integer count (not bool, float or string); zero or negative returns no items.",
)
def search_knowledge(query: str, domain: str = "", limit: int = 5) -> list[dict]:
    return [
        _knowledge_to_dict(item)
        for item in _library().search(query, domain=domain, limit=limit)
    ]


@registry.register(
    name="retrieve_knowledge_context",
    description="Retrieve read-only reference knowledge for the current request.",
)
def retrieve_knowledge_context(query: str, domain: str = "", project_id: str = "") -> str:
    context = _retrieval().retrieve(query, domain=domain, project_id=project_id)
    return _retrieval().compose_prompt_context(context)
