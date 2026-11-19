"""Explicit inputs for publication component tests, never a request interpreter.

These records confer no request root, business, confirmation or execution right.
Normal chains create their records through the production request lifecycle.
"""
from copy import deepcopy
import hashlib

from data_agent.agent.publication.contracts import encode
from data_agent.agent.publication.requirements import ORIGIN


def requirement_fixture(session_id, history, source_ref, original_text, *,
                        semantic_kind, business_scope, source_start=0, attributes=None):
    end = source_start + len(original_text)
    identity = [session_id, source_ref, source_start, end, semantic_kind]
    return dict(id='rq_' + hashlib.sha256(encode(identity).encode()).hexdigest()[:20],
        original_text=original_text, semantic_kind=semantic_kind, lifecycle_status='active',
        origin=ORIGIN, business_scope=deepcopy(business_scope), source_message_ref=source_ref,
        source_start=source_start, source_end=end, source_history_revision=history.revision,
        source_history_digest=history.sha256, **deepcopy(attributes or {}))


def install_requirement_fixtures(state, records):
    state.answer_requirements.extend(deepcopy(records))
    state.requirement_revision += 1
    return [record['id'] for record in records]
