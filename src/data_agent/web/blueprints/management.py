"""Read-only reference materials and session evidence index."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from data_agent.knowledge.evidence import EvidenceStore
from data_agent.knowledge.library import KnowledgeLibrary
from data_agent.knowledge.models import EvidenceRecord, KnowledgeItem

management_bp = Blueprint("management", __name__)


def _knowledge_to_dict(item: KnowledgeItem) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "domain": item.domain,
        "summary": item.summary,
        "status": item.status.value,
        "tags": item.tags,
        "source": item.source.value,
        "version": item.version,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
        "deprecated_at": item.deprecated_at,
        "supersedes": item.supersedes,
        "superseded_by": item.superseded_by,
        "content": item.content,
    }


def _evidence_to_dict(record: EvidenceRecord) -> dict:
    return {
        "id": record.id,
        "session_id": record.session_id,
        "project_id": record.project_id,
        "kind": record.kind.value,
        "content_ref": record.content_ref,
        "summary": record.summary,
        "content": record.content,
        "created_at": record.created_at,
        "tags": record.tags,
    }


@management_bp.get("/management/knowledge")
def list_knowledge():
    status = request.args.get("status", "")
    domain = request.args.get("domain", "")
    items = KnowledgeLibrary().list(domain=domain, status=status)
    return jsonify([_knowledge_to_dict(item) for item in items])


@management_bp.get("/management/knowledge/search")
def search_knowledge():
    query = request.args.get("q", "")
    domain = request.args.get("domain", "")
    items = KnowledgeLibrary().search(query, domain=domain)
    return jsonify([_knowledge_to_dict(item) for item in items])


@management_bp.post("/management/evidence/index")
def index_evidence():
    data = request.get_json(silent=True) or {}
    session_id = (data.get("session_id") or "").strip()
    if not session_id:
        return jsonify({"error": "session_id is required"}), 400
    indexed = EvidenceStore().index_session(session_id)
    return jsonify({"indexed": indexed})


@management_bp.get("/management/search")
def global_search():
    query = request.args.get("q", "")
    domain = request.args.get("domain", "")
    project_id = request.args.get("project_id", "")
    return jsonify(
        {
            "knowledge": [
                _knowledge_to_dict(item)
                for item in KnowledgeLibrary().search(query, domain=domain, limit=8)
            ],
            "evidence": [
                _evidence_to_dict(item)
                for item in EvidenceStore().search(query, project_id=project_id, limit=8)
            ],
        }
    )


@management_bp.get("/management/domains")
def list_domains():
    domains: set[str] = set()
    for item in KnowledgeLibrary().list():
        if item.domain:
            domains.add(item.domain)
    return jsonify({"domains": sorted(domains)})


@management_bp.get("/management/evidence/search")
def search_evidence():
    query = request.args.get("q", "")
    project_id = request.args.get("project_id", "")
    records = EvidenceStore().search(query, project_id=project_id)
    return jsonify([_evidence_to_dict(record) for record in records])
