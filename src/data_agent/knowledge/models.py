from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class KnowledgeStatus(str, Enum):
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"


class KnowledgeSource(str, Enum):
    USER = "user"
    MEMORY_PROMOTION = "memory_promotion"
    IMPORT = "import"


class EvidenceKind(str, Enum):
    MESSAGE = "message"
    TOOL_CALL = "tool_call"
    ANALYSIS_RESULT = "analysis_result"
    USER_CORRECTION = "user_correction"
    REPORT = "report"


@dataclass(frozen=True)
class KnowledgeItem:
    id: str
    title: str
    domain: str
    path: str
    summary: str
    status: KnowledgeStatus
    tags: list[str] = field(default_factory=list)
    source: KnowledgeSource = KnowledgeSource.USER
    version: int = 1
    created_at: str = ""
    updated_at: str = ""
    deprecated_at: str = ""
    supersedes: str = ""
    superseded_by: str = ""
    content: str = ""


@dataclass(frozen=True)
class EvidenceRecord:
    id: str
    session_id: str
    project_id: str
    kind: EvidenceKind
    content_ref: str
    summary: str
    created_at: str
    tags: list[str] = field(default_factory=list)
    embedding_ref: str = ""
    content: str = ""


@dataclass
class RetrievedContext:
    knowledge_items: list[KnowledgeItem] = field(default_factory=list)
    evidence_items: list[EvidenceRecord] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
