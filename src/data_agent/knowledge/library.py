from __future__ import annotations

import json
import re
from pathlib import Path

from data_agent.config import get_config
from data_agent.knowledge.models import KnowledgeItem, KnowledgeStatus
from data_agent.knowledge.sqlite_store import KnowledgeDatabase, row_to_dict, rows_to_dicts, search_limit


def _slug(text: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "-", text.strip()).strip("-").lower()
    return value or "knowledge"


def _safe_domain(domain: str) -> str:
    return _slug(domain.replace("..", " "))


class KnowledgeLibrary:
    def __init__(self, root: Path | None = None):
        self.root = root or get_config().knowledge_dir
        self.library_dir = self.root / "library"
        self.db = KnowledgeDatabase(self.root / "knowledge.sqlite3")

    def _get_with_connection(self, conn, item_id: str) -> KnowledgeItem | None:
        row = conn.execute("SELECT * FROM knowledge_items WHERE id = ?", (item_id,)).fetchone()
        return self._item_from_row(row_to_dict(row)) if row is not None else None

    def get(self, item_id: str) -> KnowledgeItem | None:
        with self.db.connect() as conn:
            return self._get_with_connection(conn, item_id)

    def list(self, domain: str = "", status: str = "") -> list[KnowledgeItem]:
        # Current reference discovery uses controlled user/import material.
        # Other stored provenance remains data available by an explicit ID.
        clauses = ["source IN ('user', 'import')"]
        params = []
        if domain:
            clauses.append("domain = ?")
            params.append(_safe_domain(domain))
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM knowledge_items {where} ORDER BY updated_at DESC",
                params,
            ).fetchall()
        return [self._item_from_row(row) for row in rows_to_dicts(rows)]

    def search(
        self,
        query: str,
        domain: str = "",
        include_deprecated: bool = False,
        limit: int = 5,
    ) -> list[KnowledgeItem]:
        limit = search_limit(limit)
        if not limit:
            return []
        terms = [term.lower() for term in query.split() if term.strip()]
        candidates = self.list(domain=domain)
        scored: list[tuple[int, KnowledgeItem]] = []
        for item in candidates:
            if item.status == KnowledgeStatus.DEPRECATED and not include_deprecated:
                continue
            haystack = " ".join([item.title, item.summary, item.content, " ".join(item.tags)]).lower()
            score = sum(haystack.count(term) for term in terms)
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:limit]]

    def _item_from_row(self, row: dict) -> KnowledgeItem:
        path = self._resolve_library_path(row["path"])
        content = path.read_bytes().decode("utf-8")
        return KnowledgeItem(
            id=row["id"],
            title=row["title"],
            domain=row["domain"],
            path=row["path"],
            summary=row["summary"],
            status=KnowledgeStatus(row["status"]),
            tags=json.loads(row["tags"] or "[]"),
            source=row["source"],
            version=int(row["version"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            deprecated_at=row["deprecated_at"],
            supersedes=row["supersedes"],
            superseded_by=row["superseded_by"],
            content=content,
        )

    def _resolve_library_path(self, path: str | Path) -> Path:
        candidate = (self.root / path).resolve()
        root = self.root.resolve()
        library_dir = self.library_dir.resolve()
        if not candidate.is_relative_to(root) or not candidate.is_relative_to(library_dir):
            raise ValueError(f"Knowledge path escapes library directory: {path}")
        return candidate
