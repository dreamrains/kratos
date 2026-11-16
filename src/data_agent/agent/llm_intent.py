"""Read captured intent metadata without dispatch or authority over a current request."""

from __future__ import annotations

import json
import re


VALID_INTENT_TYPES = frozenset({
    "simple_response",
    "knowledge_qa",
    "analysis_consultation",
    "result_followup",
    "intent_negotiation",
    "data_requirement",
    "data_operation",
    "directed_analysis",
    "comprehensive_report",
})

def _extract_json(text: str) -> dict | list | None:
    text = text.strip()
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if match:
        text = match.group(1)
    else:
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start != -1 and brace_end != -1 and brace_end > brace_start:
            text = text[brace_start:brace_end + 1]
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None


def classify_intent_llm(user_input: str, session_context: str, client=None):
    """Fence the former direct Provider-backed classifier."""
    raise RuntimeError("Intent classification was retired. Read historical response bytes instead.")


def read_historical_intent(user_input: str, response_text: str | None) -> dict | None:
    """Decode a captured reply for read-only historical inspection."""
    parsed = _extract_json(response_text) if isinstance(response_text, str) else None
    if not isinstance(parsed, dict):
        return None

    intent_type = parsed.get("intent_type", "")
    if not isinstance(intent_type,str) or intent_type not in VALID_INTENT_TYPES:
        return None

    ambiguities = parsed.get("ambiguities", [])
    if not isinstance(ambiguities, list):
        ambiguities = []
    ambiguities = [row for row in ambiguities if isinstance(row,dict) and isinstance(row.get("field"),str) and isinstance(row.get("issue"),str)]

    proposed_outputs = parsed.get("requested_outputs")
    requested_outputs = []
    seen_spans = set()
    if isinstance(proposed_outputs, list) and len(proposed_outputs) <= 128:
        for item in proposed_outputs:
            if not isinstance(item, dict):
                continue
            span = item.get("exact_span")
            kind = item.get("kind")
            if (not isinstance(span, str) or not 1 <= len(span) <= 4000
                    or not isinstance(kind,str) or span not in user_input
                    or kind not in {"result", "knowledge", "presentation", "conditional_action", "gap"}):
                continue
            output = {"exact_span": span, "kind": kind}
            style = item.get("presentation_style")
            if kind == "presentation" and isinstance(style,str) and style in {
                "business", "analyst", "manager", "plain", "technical",
            }:
                output["presentation_style"] = style
            role=item.get("presentation_role")
            if kind=="presentation" and isinstance(role,str) and role in {"style","delivery","explanation","constraint"}:
                output["presentation_role"]=role
            if kind=="presentation" and role=="style" and "presentation_style" in output:
                # Preserve invalid proposals for atomic rejection by the host owner.
                output["presentation_scope"]=item.get("presentation_scope", "turn")
            source=item.get("source_answer_id")
            if isinstance(source,str) and 1<=len(source)<=128:
                output["source_answer_id"]=source
            op=item.get("op","add")
            if not isinstance(op,str) or op not in {"add","replace","withdraw","reuse"}: continue
            identity = (span, "data" if kind in {"result", "gap"} else kind, op, item.get("target_id") if op != "add" else None)
            if op != "add" and not isinstance(item.get("target_id"), str):
                continue
            if identity in seen_spans:
                continue
            seen_spans.add(identity)
            output["op"]=op
            if op!="add":
                output["target_id"]=item["target_id"]
            scope=item.get("business_scope")
            if scope is not None:
                # Preserve the proposal, including invalid fields. The canonical
                # requirement owner records a localized issue instead of widening it.
                output["business_scope"]=scope
            purposes = item.get("purposes")
            if isinstance(purposes,list) and purposes and len(purposes)<=4 and all(isinstance(v,str) and v in {"knowledge","interpretation","limitation","conditional_action"} for v in purposes) and len(set(purposes))==len(purposes):
                output["purposes"] = purposes
            requested_outputs.append(output)

    def proposals(key, required, optional):
        rows=parsed.get(key,[])
        if not isinstance(rows,list) or len(rows)>16: return []
        return [dict(row) for row in rows if isinstance(row,dict) and required<=set(row) and not set(row)-(required|optional)
                and isinstance(row.get("exact_span"),str) and user_input.count(row["exact_span"])==1 and row["exact_span"]]
    uploads=proposals("upload_bindings",{"upload_id","dataset","relation","exact_span"},{"object_span"})
    mappings=proposals("measurement_mappings",{"exact_span","dataset","column"},{"cost_scopes","x_column","x_start","x_end"})

    return {
        "intent_type": intent_type,
        "reason": parsed.get("reason", ""),
        "ambiguities": ambiguities,
        "requested_outputs": requested_outputs,
        "upload_bindings": uploads, "measurement_mappings": mappings,
        "continuation_of_plan_id": (
            parsed.get("continuation_of_plan_id")
            if isinstance(parsed.get("continuation_of_plan_id"), str) else ""
        ),
    }
