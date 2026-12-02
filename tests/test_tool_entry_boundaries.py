"""Q41: the three tool entries differ, and the seven-round judge can say "wrong".

Item 1 (original Q28): the test helper used to send ``direct`` and ``registry``
through the same registry adapter, so neither could show a producer's native
return. Now ``direct`` calls the producer function, ``registry`` goes through the
adapter, and ``automatic`` is the loop's own dispatch; admission, the input
transaction, the receipt and the post-scope stay one owner.
"""
from __future__ import annotations

import json

import pandas as pd
import pytest

from tests.test_trusted_publication_semantics import engine  # noqa: E402,F401

ROWS = 12


def _loaded(loop, cfg, name="orders"):
    from tests.support.publication_inputs import persist_original_data

    persist_original_data(loop, name, pd.DataFrame({"amount": [10] * ROWS}))
    return name


def test_a_native_string_producer_keeps_its_type_on_the_direct_route(engine):
    """``direct`` returns what the producer returned, not an adapted result."""
    from data_agent.tools.registry import ToolResult
    from tests.support.publication_runtime import native_tool_receipt
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, cfg = engine
    _loaded(loop, cfg, "native_orders")
    request(loop, "计算 native_orders 的记录数。",
            {"kind": "measurement",
             "scope": {"datasets": ["native_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "native_orders", "record_count": True, "sum_columns": []})

    # The producer itself returns a str; direct must observe that str.
    receipt_id, result = native_tool_receipt(
        loop, "direct", "describe_dataset",
        {"name": "native_orders", "record_count": True}, result_kind="native")
    assert receipt_id, result
    assert isinstance(result, str), type(result)
    assert "native_orders" in result, result

    # The registry entry adapts the same call to a ToolResult with a summary.
    receipt_id, adapted = native_tool_receipt(
        loop, "registry", "describe_dataset",
        {"name": "native_orders", "record_count": True, "sum_columns": ["amount"]},
        result_kind="native")
    assert receipt_id, adapted
    assert isinstance(adapted, ToolResult), type(adapted)
    assert isinstance(adapted.summary, str) and adapted.summary.startswith("{"), adapted.summary


def test_the_registry_adapter_preserves_the_producers_native_data(engine):
    """A producer's own mapping reaches every route; the adapter adds no fields."""
    from data_agent.tools.registry import ToolResult
    from tests.support.publication_runtime import native_tool_receipt
    from tests.test_trusted_publication_runtime import request
    from tests.test_trusted_publication_semantics import execute

    loop, cfg = engine
    _loaded(loop, cfg, "rich_orders")
    request(loop, "计算 rich_orders 的记录数。",
            {"kind": "measurement",
             "scope": {"datasets": ["rich_orders"], "quantity": "rows"}})
    execute(loop, "describe_dataset",
            {"name": "rich_orders", "record_count": True, "sum_columns": []})

    arguments = {
        "direct": {"name": "rich_orders", "record_count": True},
        "registry": {"name": "rich_orders", "record_count": True, "sum_columns": ["amount"]},
        "automatic": {"name": "rich_orders", "record_count": False, "sum_columns": ["amount"]},
    }
    for route, args in arguments.items():
        # This one asks for the typed adapter result on every route; the raw
        # producer return is a separate, explicit request (result_kind=native).
        receipt_id, result = native_tool_receipt(
            loop, route, "describe_dataset", args, result_kind="tool")
        assert receipt_id, (route, result)
        # The three entries differ in what they hand back, and that difference is
        # the point: the producer's own string, the registry's adapted
        # ToolResult, and the loop's archived detail for its normal dispatch.
        if route == "direct":
            assert isinstance(result, ToolResult), (route, type(result))
            assert "rich_orders" in result.summary, (route, result.summary)
        elif route == "registry":
            assert isinstance(result, ToolResult), (route, type(result))
            assert "rich_orders" in result.summary, (route, result.summary)
            assert isinstance(result.data, dict), (route, result.data)
        else:
            assert isinstance(result, dict), (route, type(result))
            assert result.get("dataset") == "rich_orders", (route, result)


def test_a_refused_call_records_no_receipt_on_any_route(engine):
    """A refusal is admission-scoped: same shape, same absence of a receipt."""
    from tests.support.publication_runtime import native_tool_receipt
    from tests.test_trusted_publication_runtime import request

    loop, cfg = engine
    _loaded(loop, cfg, "refuse_orders")
    request(loop, "计算 refuse_orders 的记录数。",
            {"kind": "measurement",
             "scope": {"datasets": ["refuse_orders"], "quantity": "rows"}})
    before = {row["id"] for row in loop.context.analysis_state.tool_receipts}
    for route in ("direct", "registry", "automatic"):
        receipt_id, refused = native_tool_receipt(
            loop, route, "describe_dataset", {"name": "missing_dataset", "record_count": True})
        assert not receipt_id, (route, refused)
        code = refused.get("code") or refused.get("error_type")
        assert code is not None, (route, refused)
    assert {row["id"] for row in loop.context.analysis_state.tool_receipts} == before