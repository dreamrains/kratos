"""Q42: reading back the exact old answer, its method members and a partial state.

The plan asks for direct evidence, not a new feature: two distinguishable formal
answers persisted in one session, a cold read by named id (never "the latest"),
the original bytes and members, and a refusal when the stored identity is
tampered with. It also asks that a partial answer keeps its recorded gap, and
that a cold read recomputes nothing.
"""
from __future__ import annotations

from data_agent.session.history import committed_answer_refs

import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: E402,F401

ROWS = 12
AMOUNT = 10


def _publish_two_answers(loop, cfg, dataset="audit_orders"):
    """Publish two real answers in one session and return their identities."""
    from tests.support.component_drafts import (
        component_candidate, component_snapshot, persist_component_answer,
    )
    from tests.support.publication_inputs import persist_original_data
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    persist_original_data(loop, dataset, pd.DataFrame({"amount": [AMOUNT] * ROWS}))
    identities = []
    for question, statistic, label in (("计算记录数。", "rows", "记录数"),
                                       ("计算金额合计。", "sum", "合计")):
        root = request(loop, question,
                       {"kind": "measurement",
                        "scope": {"datasets": [dataset], "quantity": statistic}})
        execute(loop, "describe_dataset",
                {"name": dataset, "record_count": True, "sum_columns": ["amount"]})
        snapshot = component_snapshot(loop)
        claim = next(c for c in snapshot.as_dict()["claims"]
                     if c["target"].get("statistic") == statistic)
        body, error = component_candidate(
            loop, snapshot=snapshot,
            sections=[{"requirement_ids": [root["id"]], "parts": [{
                "kind": "text", "purpose": "explanation",
                "runs": [{"text": f"{label}如下。"}]}]}],
            selected={("claim", claim["id"]): [root["id"]]})
        assert error is None, error
        assert persist_component_answer(loop, {"role": "assistant"}, body) is None
        # The session's own reference is the addressable identity a cold read
        # takes: path plus both digests, not just the id.
        reference = committed_answer_refs(loop.session_id)[-1]
        identities.append({"answer": json.loads(json.dumps(loop._accepted_answer)),
                           "reference": json.loads(json.dumps(reference)),
                           "value": claim["value"], "claim_id": claim["id"]})
    return identities


def test_two_answers_are_distinguishable_and_read_back_by_named_id(engine):
    """A cold read names the answer it wants; it never falls back to the latest."""
    from data_agent.agent.publication.accepted_answers import read_answer

    loop, cfg = engine
    first, second = _publish_two_answers(loop, cfg)
    assert first["answer"]["answer_id"] != second["answer"]["answer_id"]
    assert first["value"] != second["value"], (first, second)

    # Reading each answer by its own reference returns that same answer.
    stored_first = read_answer(loop.session_id, first["reference"])
    stored_second = read_answer(loop.session_id, second["reference"])
    assert stored_first["answer_id"] != stored_second["answer_id"]
    assert str(first["value"]) in stored_first["body"], stored_first["body"]
    assert str(second["value"]) in stored_second["body"], stored_second["body"]
    # The two bodies are not interchangeable.
    assert stored_first["body"] != stored_second["body"]


def test_a_tampered_original_identity_is_refused(engine):
    """A forged answer identity is refused, not served as the old answer."""
    from data_agent.agent.publication.accepted_answers import read_answer
    from data_agent.agent.publication.contracts import ContractError

    loop, cfg = engine
    first, _second = _publish_two_answers(loop, cfg, "tamper_orders")
    # A forged digest is refused rather than matched to the nearest stored answer.
    forged = dict(first["reference"], sha256="sha256:" + "0" * 64)
    with pytest.raises((ContractError, ValueError, KeyError, FileNotFoundError)):
        read_answer(loop.session_id, forged)
    # And a forged answer identity inside an otherwise real reference is refused.
    wrong = dict(first["reference"], answer_id="ans_" + "0" * 64)
    with pytest.raises((ContractError, ValueError, KeyError, FileNotFoundError)):
        read_answer(loop.session_id, wrong)


def test_a_cold_read_returns_the_same_bytes_and_recomputes_nothing(engine, monkeypatch):
    """Two reads agree byte for byte; no new receipt or calculation appears."""
    from data_agent.agent.publication.accepted_answers import read_answer

    loop, cfg = engine
    from contextvars import Context
    from functools import wraps
    from data_agent.tools.registry import registry

    producer = registry.get("describe_dataset")
    original = producer.func
    calls = []

    @wraps(original)
    def observed(*args, **kwargs):
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(producer, "func", observed)
    first, second = _publish_two_answers(loop, cfg, "cold_orders")
    assert len(calls) == 2
    assert [first["value"], second["value"]] == [12, 120]
    receipts_before = len(loop.context.analysis_state.tool_receipts)
    path = cfg.sessions_resolved / loop.session_id / first["reference"]["path"]
    persisted = path.read_bytes()
    for _ in range(2):
        assert Context().run(read_answer, loop.session_id, first["reference"]) == json.loads(persisted)
    assert path.read_bytes() == persisted
    assert len(calls) == 2
    assert len(loop.context.analysis_state.tool_receipts) == receipts_before


def test_a_partial_answer_keeps_its_original_gap(engine):
    """A partial formal answer records the gap it disclosed, and stays partial."""
    from data_agent.agent.publication.accepted_answers import read_answer
    from tests.support.component_drafts import component_candidate, component_snapshot
    from tests.support.publication_inputs import persist_original_data
    from tests.test_trusted_publication_runtime import request

    loop, cfg = engine
    persist_original_data(loop, "gap_orders", pd.DataFrame({"amount": [AMOUNT] * ROWS}))
    root = request(loop, "计算 gap_orders 的记录数。",
                   {"kind": "measurement",
                    "scope": {"datasets": ["gap_orders"], "quantity": "rows"}})
    limitation = "尚未计算：本轮没有取得可核读数。"
    reviewer = loop.auxiliary_llm_client
    reviewer.review_texts.add(limitation)
    reviewer.expected_result_available = False
    snapshot = component_snapshot(loop)
    body, error = component_candidate(loop, snapshot=snapshot, sections=[
        {"requirement_ids": [root["id"]], "parts": [{
            "kind": "text", "purpose": "limitation",
            "runs": [{"text": limitation}]}]}])
    assert error is None, error
    from tests.support.component_drafts import persist_component_answer
    assert persist_component_answer(loop, {"role": "assistant"}, body) is None
    stored = read_answer(loop.session_id,
                         committed_answer_refs(loop.session_id)[-1])
    outcomes = {row["requirement_id"]: row for row in stored["requirement_outcomes"]}
    assert len(reviewer.audit_requests) == 1
    assert outcomes[root["id"]]["status"] == "partial", outcomes
    assert limitation in stored["body"] and stored["body"] == body
    assert any(row["kind"] == "gap" and row.get("ref") == root["id"] for row in stored["render_trace"])
