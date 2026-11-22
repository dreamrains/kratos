"""Independent read-only material originals installed before the reader runs.

The application exposes no authoring or lifecycle API. Tests author exact bytes
and the existing reference index as controlled fixture data, never via an agent.
"""
from uuid import uuid4
import json
from data_agent.knowledge.models import KnowledgeSource,KnowledgeStatus
from data_agent.knowledge.library import _safe_domain

def reference_item(library,title,domain,content,summary='',tags=None,
                   source=KnowledgeSource.USER,*,status=KnowledgeStatus.ACTIVE):
    identity='kn_'+uuid4().hex[:10]
    domain=_safe_domain(domain) if domain.strip() else 'general'
    relative=f'library/{domain}/{identity}.md'
    path=library.root/relative;path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(content.encode('utf-8'))
    now='2026-10-01T00:00:00'
    with library.db.connect() as conn:
        conn.execute('INSERT INTO knowledge_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (identity,title,domain,relative,summary,status.value,json.dumps(tags or [],ensure_ascii=False),
             source.value,1,now,now,'','',''))
    item=library.get(identity)
    assert item is not None and path.read_bytes()==content.encode('utf-8')
    return item

def reference_status(library,identity,status):
    """Controlled fixture state, supplied before the next read, never an API."""
    with library.db.connect() as conn:
        conn.execute('UPDATE knowledge_items SET status=? WHERE id=?',(status.value,identity))
