"""Bind an explicit canonical source-scale declaration to the existing owner.

This is not a value_scale inference. Reads only rebuild the original proof;
the successful producer receipt is the sole entry that may persist a choice.
"""
from data_agent.agent.confirmation import runtime as confirmation_runtime
from typing import Any
from copy import deepcopy
import re


def declaration_proof(*, session_id, canonical_history, source_message_ref,
                      dataset, column):
    from data_agent.agent.context import get_current_context
    from data_agent.agent.publication.contracts import digest, encode
    from data_agent.agent.request_context import _source

    ctx = get_current_context()
    if ctx is None or ctx.session_id != session_id or not isinstance(column,str) or not column:
        return None
    try:
        original = _source(canonical_history, source_message_ref)
        roots = [r for r in ctx.analysis_state.answer_requirements if r.get('request_root')
                 and r.get('source_message_ref') == source_message_ref
                 and r.get('original_text') == original]
        if len(roots) != 1:
            return None
        root = roots[0]
        owner = next(r for r in ctx.analysis_state.answer_requirements
                     if r['id'] == root.get('business_requirement_id', root['id']))
        identities = owner.get('source_data_identities', {})
        identity = identities.get(dataset)
        # Rebuilds also run behind the host-only storage facade. Use the
        # receipt equality operation: no raw-data permission or proxy method
        # is assumed on the storage object used by the existing owner.
        if (not isinstance(identity,dict)
                or not ctx.workspace._receipt_identity_matches(dataset, identity)):
            return None
        # An unqualified same-name column may cover only the sources actually
        # named and bound by this original. It never locates another dataset.
        if len(identities) > 1 and any(not re.search(
                r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])', original)
                for name in identities):
            return None
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        return None
    scales = {'小数比例': 'fraction', '百分数原值': 'percentage_points'}
    names='|'.join(re.escape(name) for name in sorted(identities,key=len,reverse=True))
    pattern = re.compile(r'\s*(?:(?P<dataset>'+names+r')[.．的])?'
                         + re.escape(column) + r'\s*(?:是|为)\s*(?P<scale>小数比例|百分数原值)\s*')
    matches = []
    protected = [m.span() for m in re.finditer(r'```[\s\S]*?```|~~~[\s\S]*?~~~|'
                 r'“[^”]*”|‘[^’]*’|"[^"\n]*"|\x27[^\x27\n]*\x27', original)]
    for sentence in re.finditer(r'[^。；;\n!?！？]+', original):
        text = sentence.group()
        prefix=original[:sentence.start()]
        if column in text and any(scale in text for scale in scales) and (prefix.count('```')%2 or prefix.count('~~~')%2):
            return None
        if column not in text or not any(scale in text for scale in scales):
            continue
        # A condition, negation or quoted declaration is not an assertion of
        # the current source unit, including a declaration inside a code block.
        if (re.search(r'如果|若|假设|示例|例如|原文|引用|不要|并非|不是|不确定|未确认', text)
                or any(a < sentence.end() and sentence.start() < b for a, b in protected)):
            return None
        for clause in re.finditer(r'[^，,]+', text):
            words = clause.group()
            if column not in words or not any(scale in words for scale in scales):
                continue
            match = pattern.fullmatch(words)
            if match is None:
                return None
            named = match['dataset']
            if named and named != dataset:
                continue
            exact = words.strip()
            start = sentence.start() + clause.start() + len(words) - len(words.lstrip())
            matches.append((start, exact, scales[match['scale']]))
    # The same literal source declaration may be written in English. This
    # accepts an exact affirmative sentence, never infers a scale from values,
    # a tool parameter, a quoted example, or a conditional recommendation.
    english = re.compile(r'(?:^|[;；。\n]|\.\s+)\s*(?P<declaration>'
        r'(?:(?P<dataset>'+names+r')\.)?'+re.escape(column)+
        r'\s+(?:is|uses)\s+(?P<scale>decimal fractions?|percentage points)'
        r'(?:,\s*including zero)?)(?=\s*(?:[.;；。\n]|$))', re.IGNORECASE)
    for match in english.finditer(original):
        start,end=match.span('declaration')
        if any(a < end and start < b for a,b in protected):
            return None
        named=match['dataset']
        if named and named != dataset:
            continue
        matches.append((start,match['declaration'],
            'fraction' if match['scale'].lower().startswith('decimal') else 'percentage_points'))
    if len(matches) != 1:
        return None
    start, exact, response = matches[0]
    if original.count(exact) != 1:
        return None
    return {'schema': 'canonical_source_scale.v1', 'request_id': root['id'],
            'source_message_ref': source_message_ref, 'source_sha256': digest(original),
            'source': {'start': start, 'end': start + len(exact)}, 'text': exact,
            'dataset': dataset, 'column': column, 'data_identity': deepcopy(identity),
            'response': response, 'identity_sha256': digest(encode(identity))}


def receipt_declaration(context, receipt):
    from data_agent.session.history import load_canonical_history
    args = receipt.get('arguments', {})
    roots = [r for r in context.analysis_state.answer_requirements
             if r['id'] == receipt.get('request_requirement_id') and r.get('request_root')]
    if len(roots) != 1 or receipt.get('tool_name') != 'curve_fitting':
        return None
    proof = declaration_proof(session_id=context.session_id,
        canonical_history=load_canonical_history(context.session_id),
        source_message_ref=roots[0]['source_message_ref'],
        dataset=args.get('name'), column=args.get('y_col', ''))
    if proof and receipt.get('data_identities', {}).get(proof['dataset']) == proof['data_identity']:
        return proof
    return None


def bind_receipt_declaration(loop, receipt):
    from data_agent.session.history import load_canonical_history

    proof = receipt_declaration(loop.context, receipt)
    if proof is None:
        return
    service = confirmation_runtime.confirmation_service(loop)
    loaded = service._store(loop.session_id).read_only()
    if loaded.integrity_status != 'ok':
        return
    # An existing material choice (including raw/unconfirmed or a skip) is
    # never overridden by this automatic bridge. Native read guards remain.
    if any(r.source == 'host_measurement_mapping.v1'
           and r.data_version == proof['data_identity']['version_id']
           and r.resolution_params.get('measurement_mapping', {}).get('dataset') == proof['dataset']
           and r.resolution_params.get('measurement_mapping', {}).get('column') == proof['column']
           for r in loaded.records.values()):
        return
    args = receipt['arguments']
    frame = loop.context.workspace.get(proof['dataset'])
    x = args.get('x_col', '')
    if not x or x not in frame:
        return
    try:
        values = list(frame[x])
        if not values or any(type(v) is bool or int(v) != v for v in values):
            return
        start, end = min(int(v) for v in values), max(int(v) for v in values)
    except (TypeError, ValueError, OverflowError):
        return
    candidate = build_measurement_mapping_candidate(session_id=loop.session_id,
        turn_id='source_declaration_' + proof['source_message_ref'], workspace=loop.context.workspace,
        canonical_history=load_canonical_history(loop.session_id),
        source_message_ref=proof['source_message_ref'], exact_span=proof['text'],
        dataset=proof['dataset'], column=proof['column'], x_column=x,
        x_start=start, x_end=end, source_declaration=True)
    if candidate is None:
        return
    # The owner validates the exact canonical proof again. It records the
    # already-provided declaration without creating a user suspension/reply.
    service.bind_source_declaration(candidate)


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
    source_declaration: bool = False,
) -> QuestionCandidate | None:
    """Offer one version-scoped business mapping decision from a real user span.

    The caller proposes the source span and column. This host check proves
    their identity, not their semantic equivalence. Ordinary mappings need the
    user's selected answer. An explicit canonical scale declaration has its
    separately rebuilt host proof; neither path schedules a question here.
    """
    from data_agent.session.history import CanonicalHistorySnapshot, _history_sha256
    from data_agent.session.workspace import Workspace, WorkspaceProxy
    from pandas.api.types import is_numeric_dtype

    if (not isinstance(canonical_history, CanonicalHistorySnapshot)
            or not isinstance(canonical_history.messages, list)
            or canonical_history.message_count != len(canonical_history.messages)
            or canonical_history.sha256 != _history_sha256(canonical_history.messages)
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
    if type(source_declaration) is not bool:return None
    declaration = None
    if source_declaration:
        declaration = declaration_proof(session_id=session_id, canonical_history=canonical_history,
            source_message_ref=source_message_ref, dataset=dataset, column=column)
        if declaration is None or declaration['text'] != exact_span or cost_scopes is not None:
            return None
    version_id = identity["version_id"]
    seed = json.dumps([session_id, source_message_ref, exact_span, dataset,
                       column, x_column, x_start, x_end, version_id] + ([cost_scopes] if cost_scopes is not None else []),
                      ensure_ascii=False, separators=(",", ":"))
    if declaration is not None:
        seed += json.dumps(declaration,ensure_ascii=False,sort_keys=True,separators=(',',':'))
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
    if declaration is not None:
        from copy import deepcopy
        from dataclasses import replace
        parameters=deepcopy(dict(candidate.resolution_params))
        parameters['measurement_mapping']['source_declaration']=True
        parameters['source_declaration']=declaration
        candidate=replace(candidate,question=f"沿用规范原问已声明的源尺度：「{exact_span}」。",
                          resolution_params=parameters)
    return _apply_stable_decision_key(candidate)
