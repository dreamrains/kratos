"""Load a session result only when its immutable receipt still matches."""
import hashlib
import json


def structured_result_identity(tool_call_id: str, data) -> tuple[str, str]:
    """Return a bounded content address and the canonical payload digest."""
    payload_digest = structured_result_digest(data)
    return _structured_result_name(tool_call_id, payload_digest), payload_digest


def _structured_result_name(tool_call_id, payload_digest):
    call_digest = hashlib.sha256(str(tool_call_id).encode("utf-8")).hexdigest()
    return f"result-{call_digest[:12]}-{payload_digest.removeprefix('sha256:')[:12]}"



def load_result_reference(reference, *, expected_receipt_id=None):
    from data_agent.tools.file_ops import _safe_path
    from data_agent.agent.context import get_current_context

    path = _safe_path(reference)
    context = get_current_context()
    state = getattr(context, "analysis_state", None)
    if state is None or path.parent.name != "tool_outputs":
        raise ValueError("Expected a current-session tool output with a successful receipt")
    normalized=str(reference).replace("\\","/")
    matches=[r for r in state.tool_receipts
        if str((r.get('detail_ref') or {}).get('path') or '').replace("\\","/")==normalized
        and (expected_receipt_id is None or r.get('id')==expected_receipt_id)]
    if not matches:
        raise ValueError("Result file does not match its successful tool receipt")
    if len(matches) != 1:
        raise ValueError("Result reference must identify one successful tool receipt")
    # All normal and recovery consumers use the same sealed dispatch, exact
    # result bytes and current source verifier as formal publication.
    from data_agent.agent.publication.facts import load_receipt_result
    _,receipt,payload,binding=load_receipt_result(session_id=context.session_id,receipt_id=matches[0]['id'])
    return payload,binding


def structured_result_digest(payload):
    return "sha256:" + hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def verify_result_identity(receipt, reference, digest):
    if receipt.get("structured_result_sha256") != digest:
        raise ValueError("Result file does not match its successful tool receipt")
    key = _structured_result_name(receipt.get('tool_call_id') or receipt['tool_name'], digest)
    if str(reference).replace('\\','/') != 'tool_outputs/'+key+'_detail.json':
        from data_agent.agent.publication.contracts import ContractError
        raise ContractError('result_contract_mismatch','原结果内容地址与实际调用及完整结果不一致。')


def verify_result_binding(context, receipt, payload, reference, digest, *, answer_reads=None):
    verify_result_identity(receipt, reference, digest)
    identities = receipt.get("data_identities", {})
    for name, identity in identities.items():
        # Comparing an existing host receipt does not expose raw data. A
        # narrower task or synthesis scope must not turn unchanged storage
        # into a false stale-version finding.
        if not context.workspace._receipt_identity_matches(name, identity):
            raise ValueError("Result belongs to an earlier data version; choose the matching result/version")
    catalog=receipt.get("catalog_binding")
    if receipt.get("tool_name")=="list_data":
        from data_agent.agent.publication.contracts import encode
        if not isinstance(catalog,dict) or catalog.get("scope_fingerprint")!=receipt.get("scope_fingerprint"):
            raise ValueError("目录缺少执行前授权范围绑定")
        actual=context.workspace._publication_catalog_result(catalog)
        if actual["binding"]!=catalog or actual["data_identities"]!=identities or encode(actual["result"])!=encode(payload):
            raise ValueError("目录快照或当前授权可见对象已变化")
    elif catalog is not None:
        raise ValueError("Only list_data can bind directory metadata")
    file_binding=receipt.get("file_binding")
    if receipt.get("tool_name") in {"read_file","list_files"}:
        from data_agent.tools.file_ops import _verify_file_binding
        _verify_file_binding(context,receipt,payload,answer_reads=answer_reads)
    elif file_binding is not None:raise ValueError("Only file excerpt/catalogue tools can bind file ranges")
    skills_binding=receipt.get("skills_binding")
    if receipt.get("tool_name")=="list_skills":
        from data_agent.tools.skill_tools import _verify_skills_binding
        _verify_skills_binding(context,receipt,payload)
    elif skills_binding is not None:raise ValueError("Only list_skills can bind Skills catalogue metadata")
    return {**({"skills_binding":skills_binding} if skills_binding is not None else {}),**({"file_binding":file_binding} if file_binding is not None else {}),**({"catalog_binding":catalog} if catalog is not None else {}),"receipt_id": receipt["id"], "result_ref": reference,
                     "result_sha256": digest, "data_identities": identities}

def load_chart_result_reference(reference, *, dataset=""):
    """Resolve one actual chart source; data is only an identity assertion."""
    payload, binding = load_result_reference(reference)
    identities = binding.get("data_identities", {})
    if len(identities) != 1:
        raise ValueError("Chart result_ref requires exactly one receipt dataset source")
    name = next(iter(identities))
    if dataset and dataset != name:
        raise ValueError(f"Explicit chart data '{dataset}' does not match result_ref source '{name}'")
    if not isinstance(payload, dict) or not isinstance(payload.get("chart_data"), list):
        raise ValueError("Result has no chart_data array")
    from data_agent.agent.context import get_current_context
    receipt = next(row for row in get_current_context().analysis_state.tool_receipts if row['id']==binding['receipt_id'])
    if receipt['tool_name']=='compare_periods':
        from data_agent.tools.eda import comparison_chart_data
        rows,columns=comparison_chart_data(payload)
    elif receipt['tool_name']=='curve_fitting':
        from data_agent.tools.curve_fitting import curve_chart_data
        rows,columns=curve_chart_data(payload)
    else:raise ValueError('Result producer has no chart-data contract')
    if payload['chart_data']!=rows or payload.get('chart_columns')!=columns:
        raise ValueError('Chart data does not match the original producer values and columns')
    return payload, binding, name


def chart_result_output_scope(payload,receipt,selected_fields):
    """Use the actual producer's closed field/window map, never alias words."""
    if receipt['tool_name']=='compare_periods':
        from data_agent.tools.eda import comparison_chart_output_scope
        return comparison_chart_output_scope(payload,selected_fields)
    if receipt['tool_name']=='curve_fitting':
        from data_agent.tools.curve_fitting import curve_chart_output_scope
        return curve_chart_output_scope(payload,receipt['method_parameters'],selected_fields)
    raise ValueError('Result producer has no chart-scope contract')
