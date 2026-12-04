"""Identity bindings for proposed source scales and actual measurement cards.

A declaration is an input proposal, never a synthetic confirmation response.
Its meaning is reviewed in the existing publication review.
"""
from typing import Any
from copy import deepcopy


def bind_source_scale(loop, arguments, identities):
    """Bind an offered original span and actual curve input before dispatch."""
    from data_agent.agent.publication.contracts import ContractError
    from data_agent.agent.request_context import resolve_request_source, ensure_request_root
    proposal = arguments.get('source_declaration')
    if proposal is None:
        return None
    if (not isinstance(proposal, dict) or set(proposal) != {'source_ref', 'scale'}
            or proposal.get('scale') not in {'fraction', 'percentage_points', 'raw', 'unconfirmed'}):
        raise ContractError('source_scale_declaration', '源尺度声明须引用本次原文位置及明确尺度。')
    view, span = resolve_request_source(loop, proposal['source_ref'])
    name, column = arguments.get('name'), arguments.get('y_col')
    identity = identities.get(name)
    if not column or not isinstance(identity, dict):
        raise ContractError('source_scale_binding', '源尺度声明须绑定实际长表数值列及源版。')
    frame = loop.context.workspace.get(name)
    from pandas.api.types import is_numeric_dtype
    if frame is None or list(frame.columns).count(column) != 1 or not is_numeric_dtype(frame[column]):
        raise ContractError('source_scale_binding', '源尺度声明的实际数值列不可核。')
    root = ensure_request_root(loop)
    return {'schema': 'canonical_source_scale.v2', 'request_id': root['id'],
        'source_ref': {'ref': span['ref'], 'message_ref': root['source_message_ref'],
            'start': span['start'], 'end': span['end'], 'sha256': view['text_sha256'],
            'revision': root['source_history_revision']},
        'dataset': name, 'column': column, 'data_identity': deepcopy(identity),
        'scale': proposal['scale'], 'origin': 'explicit_source_declaration'}


def receipt_declaration(context, receipt):
    """Read the sealed v2 declaration; never reconstruct meaning from wording."""
    from data_agent.agent.publication.contracts import ContractError, digest
    from data_agent.agent.tool_execution import load_execution_binding
    from data_agent.agent.request_context import _source
    from data_agent.session.history import load_canonical_history
    proposal = receipt.get('source_scale_declaration')
    if proposal is None:
        return None
    dispatch = load_execution_binding(context, receipt)
    args = dispatch['method_parameters']
    roots = [row for row in context.analysis_state.answer_requirements
        if row.get('request_root') and row['id'] == proposal.get('request_id')]
    source = proposal.get('source_ref', {})
    if (receipt.get('tool_name') != 'curve_fitting' or len(roots) != 1
            or proposal.get('schema') != 'canonical_source_scale.v2'
            or proposal.get('origin') != 'explicit_source_declaration'
            or proposal.get('scale') not in {'fraction', 'percentage_points', 'raw', 'unconfirmed'}
            or source.get('message_ref') != roots[0]['source_message_ref']
            or args.get('source_declaration',{}).get('scale') != proposal['scale']
            or proposal.get('dataset') != args.get('name') or proposal.get('column') != args.get('y_col')
            or proposal.get('data_identity') != dispatch.get('input_data_identities', {}).get(proposal.get('dataset'))
            or not context.workspace._receipt_identity_matches(proposal.get('dataset'), proposal.get('data_identity'))):
        raise ContractError('source_scale_binding', '声明与实际回执、对象、列或源版不一致。')
    original = _source(load_canonical_history(context.session_id, materialize_answers=False), source['message_ref'])
    from data_agent.agent.request_context import _request_span_ref
    text_sha256 = digest(original)
    if _request_span_ref(context.session_id, source['message_ref'], text_sha256, source['start'], source['end']) != source['ref']:
        raise ContractError('source_scale_origin', '源尺度声明位置身份不一致。')
    start, end = source.get('start'), source.get('end')
    if (text_sha256 != source.get('sha256') or original != roots[0].get('original_text')
            or type(start) is not int or type(end) is not int or not 0 <= start < end <= len(original)
            or type(source.get('revision')) is not int or source['revision']!=roots[0]['source_history_revision']):
        raise ContractError('source_scale_origin', '声明的规范原文、偏移或修订不一致。')
    return deepcopy(proposal)


def confirmed_source_scale(context, receipt, mapping, choice):
    """Describe a real selected card with its own original, never a proposal."""
    from data_agent.agent.publication.contracts import ContractError, digest
    from data_agent.agent.request_context import _source, _request_span_ref
    from data_agent.session.history import load_canonical_history
    message_ref = mapping['source_message_ref']
    roots = [row for row in context.analysis_state.answer_requirements
        if row.get('request_root') and row['source_message_ref']==message_ref]
    original = _source(load_canonical_history(context.session_id, materialize_answers=False),message_ref)
    quote = mapping['exact_span']
    if len(roots)!=1 or original.count(quote)!=1:
        raise ContractError('source_scale_origin','原计量卡没有唯一规范原问出处。')
    start = original.index(quote)
    end = start+len(quote)
    text_sha256 = digest(original)
    name = receipt['method_parameters']['name']
    return {'schema':'canonical_source_scale.v2','request_id':roots[0]['id'],
        'source_ref':{'ref':_request_span_ref(context.session_id,message_ref,text_sha256,start,end),
            'message_ref':message_ref,'start':start,'end':end,'sha256':text_sha256,
            'revision':roots[0]['source_history_revision']},
        'dataset':name,'column':mapping['column'],
        'data_identity':deepcopy(receipt['data_identities'][name]),
        'scale':choice['response'],'origin':'confirmation_response',
        'confirmation':deepcopy(choice)}


import hashlib
import json
from data_agent.agent.confirmation.models import AnswerMode, ConfirmationOption, QuestionCandidate
from data_agent.agent.confirmation.decision import _apply_stable_decision_key
from data_agent.agent.confirmation.models import metric_scope_formula_description

def build_measurement_mapping_candidate(
    *, session_id: str, turn_id: str, workspace: Any,
    canonical_history: Any, source_message_ref: str,
    exact_span: str, dataset: str, column: str, x_column: str = "",
    x_start: int | None = None, x_end: int | None = None, cost_scopes: list[list[str]] | None = None,
) -> QuestionCandidate | None:
    """Offer one version-scoped business mapping decision from a real user span.

    The caller proposes the source span and column. This host check proves
    their identity, not their semantic equivalence. Ordinary mappings need the
    user's selected answer. This constructor never answers a card.
    """
    from data_agent.session.history import CanonicalHistorySnapshot
    from data_agent.session.workspace import Workspace, WorkspaceProxy
    from pandas.api.types import is_numeric_dtype

    if (not isinstance(canonical_history, CanonicalHistorySnapshot)
            or not isinstance(canonical_history.messages, list)
            or canonical_history.message_count != len(canonical_history.messages)
            or not canonical_history.matches_records()
            or not isinstance(canonical_history.revision, int)
            or canonical_history.revision < 0
            or not all(isinstance(value, str) and value and len(value) <= 120
                       and not any(ord(char) < 32 for char in value)
                       for value in (session_id, turn_id, source_message_ref,
                                     exact_span, dataset, column))
            or not isinstance(x_column, str)
            or len(x_column) > 120
            or any(ord(char) < 32 for char in x_column)
            or (bool(x_column) != (x_start is not None and x_end is not None))
            or (x_column and (isinstance(x_start, bool) or not isinstance(x_start, int)
                              or isinstance(x_end, bool) or not isinstance(x_end, int)
                              or x_start > x_end or x_end - x_start >= 128))
            or not source_message_ref.startswith("msg_")
            or not isinstance(workspace, (Workspace, WorkspaceProxy))):
        return None
    # The same byte-bound canonical source resolver is used before and after compaction.
    from data_agent.agent.request_context import _source
    try:
        content = _source(canonical_history, source_message_ref)
    except (ValueError, OSError, KeyError, TypeError):
        return None
    if content.count(exact_span) != 1:
        return None
    try:
        frame = workspace.get(dataset)
        identity = workspace.get_data_identity(dataset)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if (frame is None or not isinstance(identity, dict)
            or list(frame.columns).count(column) != 1
            or not is_numeric_dtype(frame[column])
            or (x_column and (x_column == column
                              or list(frame.columns).count(x_column) != 1
                              or not is_numeric_dtype(frame[x_column])))
            or not isinstance(identity.get("version_id"), str)
            or not identity["version_id"]
            or not identity.get("source_fingerprint")
            or identity.get("fingerprint") != Workspace._frame_fingerprint(frame)):
        return None
    if cost_scopes is not None:
        if (x_column or not isinstance(cost_scopes,list) or not 1<=len(cost_scopes)<=4
                or any(not isinstance(costs,list) or not 1<=len(costs)<=2
                    or any(not isinstance(c,str) or not c or len(c)>96 or any(ord(ch)<32 for ch in c)
                        or c==column or list(frame.columns).count(c)!=1 or not is_numeric_dtype(frame[c]) for c in costs)
                    or len(set(costs))!=len(costs) for costs in cost_scopes)
                or len({tuple(costs) for costs in cost_scopes})!=len(cost_scopes)):
            return None
    if x_column:
        try:
            in_range = frame[frame[x_column].between(x_start, x_end, inclusive="both")]
            values = list(in_range[x_column])
            integer_values = [int(value) for value in values]
        except (TypeError, ValueError):
            return None
        if (len(values) != x_end - x_start + 1
                or set(integer_values) != set(range(x_start, x_end + 1))
                or any(value != integer for value, integer in zip(values, integer_values))):
            return None
    version_id = identity["version_id"]
    seed = json.dumps([session_id, source_message_ref, exact_span, dataset,
                       column, x_column, x_start, x_end, version_id] + ([cost_scopes] if cost_scopes is not None else []),
                      ensure_ascii=False, separators=(",", ":"))
    decision_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
    occurrence_id = hashlib.sha256(f"{decision_id}|{turn_id}".encode("utf-8")).hexdigest()[:24]
    options = (
        ConfirmationOption("对应，小数比例（例如 0.10 表示 10%）", "fraction"),
        ConfirmationOption("对应，百分数原值（例如 0.10 表示 0.10%）", "percentage_points"),
        ConfirmationOption("对应，但单位或尺度尚未确认", "raw"),
        ConfirmationOption("不对应或无法确认", "unconfirmed"),
    )
    if cost_scopes is not None:
        formulas=[{"schema_version":"metric_scope_formula.v1","dataset":dataset,"effect_column":column,"cost_columns":costs} for costs in cost_scopes]
        options=tuple(ConfirmationOption("口径 "+str(i+1)+"（成本："+"、".join(formula["cost_columns"])+"）",json.dumps(formula,ensure_ascii=False,sort_keys=True,separators=(",",":")),metric_scope_formula_description(formula)) for i,formula in enumerate(formulas))+(ConfirmationOption("不对应或无法确认","unconfirmed"),)
    candidate = QuestionCandidate(
        confirmation_id=f"measurement_{occurrence_id}",
        session_id=session_id, turn_id=turn_id,
        decision_key=f"measurement:{decision_id}",
        source="host_measurement_mapping.v1", operation="confirm_measurement",
        question=(f"请确认「{exact_span}」在当前数据「{dataset}」中的账面计算公式；每项公式与成本列见选项。" if cost_scopes is not None else (f"你提到的「{exact_span}」是否对应数据「{dataset}」中的"
                  + (f"「{x_column}」列从 {x_start} 到 {x_end} 的每个整数点，"
                     f"及「{column}」数值列？"
                     if x_column else f"「{column}」列？")
                  + "如果对应，请选择数值列的尺度。")),
        decision_impact="该映射会改变回答的指标身份和数值呈现。",
        answer_mode=AnswerMode.SINGLE_SELECT, options=options,
        blocking_surfaces=("measurement_mapping",), skippable=True,
        resolution_action="record_confirmation_answer",
        resolution_params={
            "confirmation_type": "metric_definition",
            "decision_kind": "metric_definition",
            "missing_value": exact_span,
            "affected_operations": ["answer_claim"],
            "business_scope": f"{source_message_ref}|{exact_span}|{dataset}|{column}",
            "measurement_mapping": {
                "dataset": dataset, "column": column,
                "source_message_ref": source_message_ref,
                "exact_span": exact_span,
                **({"cost_scopes":cost_scopes} if cost_scopes is not None else {}),
                **({"x_column": x_column, "x_start": x_start, "x_end": x_end}
                   if x_column else {}),
            },
        },
        data_version=version_id,
        spec_version="measurement_spec:" + hashlib.sha256(seed.encode("utf-8")).hexdigest(),
    )
    return _apply_stable_decision_key(candidate)
