"""Prove which archived upload version owns a superseded route suggestion."""

from data_agent.session.history import load_canonical_history

from .facts import _load_receipt_result_originals
from data_agent.agent.operation_effects import _input_effect, historical_source_operation, source_change_effect_matches
from data_agent.agent.request_context import _source


def _read_operation(context, receipt):
    _, _, _, raw, _ = _load_receipt_result_originals(
        session_id=context.session_id, receipt_id=receipt['id'], operation=True)
    return historical_source_operation(context, receipt, raw)


def _reload_archive(context, history, owner, change, dataset, target):
    from data_agent.agent.execution_authorization import verify_recorded_source_change
    from data_agent.session.uploads import _object_ticket

    state = context.analysis_state
    request_id = change['source_message_ref']
    original = _source(history, request_id)
    roots = [r for r in state.answer_requirements if r.get('request_root')
             and r.get('source_message_ref') == request_id]
    root, = roots
    args = {'data': dataset, 'replacement': dataset}
    replacement = 'replace_current_analysis_source'
    if (root.get('business_requirement_id') != owner['id'] or root.get('lifecycle_status') not in {'active', 'withdrawn'}
            or root.get('original_text') != original or root.get('source_start') != 0
            or root.get('source_end') != len(original) or root.get('business_request') != {
                'action': replacement, 'arguments': args, 'owner_id': owner['id'],
                'source_message_ref': request_id}):
        return None
    receipts = [(index, r) for index, r in enumerate(state.tool_receipts)
                if r.get('request_requirement_id') == root['id'] and root['id'] in r.get('requirement_ids', [])
                and not r.get('exploration_only')]
    (reload_index, loaded), = [(i, r) for i, r in receipts if r.get('id') == change['reload_receipt_id']
                               and r.get('tool_name') == 'reload_data']
    (replace_index, replaced), = [(i, r) for i, r in receipts if r.get('tool_name') == replacement
                                  and r.get('arguments') == args]
    if reload_index >= replace_index or not verify_recorded_source_change(context, root, original, (loaded, replaced)):
        return None

    old, new = change['old_identity'], change['new_identity']
    result, before, _ = _read_operation(context, replaced)
    if not source_change_effect_matches(owner, change, before, result):
        return None

    result, before, spec = _read_operation(context, loaded)
    reload_args = spec['arguments']
    archived = result.get('archived_dataset')
    if (reload_args['name'] != dataset or not reload_args['source'].startswith('upload:')
            or before.get('permission_scope') != 'current_session_data_input' or before.get('target_before') != old
            or old == new or loaded.get('data_identities') != {dataset: new}
            or not isinstance(archived, str) or not archived or archived in {target, dataset}):
        return None
    ticket = _object_ticket(context, reload_args['source'].removeprefix('upload:'))
    if before.get('input_file') != {'sha256': ticket['sha256'], 'source_id': ticket['source_id']}:
        return None
    workspace = context.workspace
    _, effect = _input_effect('reload_data', reload_args, before, result,
        lambda name, identity: workspace._receipt_identity_matches(target if name == dataset else name, identity))
    if (effect.get('source_writes', {}).get(archived) != old
            or not workspace._publication_persisted_identity_matches(archived, old, archived_from=dataset)):
        return None
    return archived


def verified_route_archive(context, dataset, old_identity, current_identity):
    """Follow this dataset's verified physical reloads, irrespective of the consumer."""
    try:
        changes = {}
        for owner in context.analysis_state.answer_requirements:
            if not owner.get('request_root') or owner.get('business_requirement_id') != owner['id']:
                continue
            for change in owner.get('business_changes', []):
                if (change.get('operation') == 'replace_source' and change.get('data') == dataset
                        and change.get('replacement') == dataset and change.get('reload_receipt_id')):
                    changes.setdefault(change['reload_receipt_id'], []).append((owner, change))
        if not changes or not context.workspace._publication_persisted_identity_matches(dataset, current_identity):
            return None
        history = load_canonical_history(context.session_id)
        target, identity = dataset, current_identity
        # A version can recur when the same ticket is loaded again. Walk the
        # physical reload occurrences in reverse receipt order. An unproved
        # occurrence breaks the chain even if an older receipt has the same version.
        for receipt in reversed(context.analysis_state.tool_receipts):
            if receipt.get('tool_name') != 'reload_data' or receipt.get('arguments', {}).get('name') != dataset:
                continue
            (owner, change), = changes.get(receipt['id'], ())
            if change['new_identity'] != identity or _source(history, owner['source_message_ref']) != owner['original_text']:
                return None
            target = _reload_archive(context, history, owner, change, dataset, target)
            if target is None:
                return None
            identity = change['old_identity']
            if identity == old_identity:
                return target
    except (ValueError, OSError, KeyError, TypeError, PermissionError):
        return None
    return None


from copy import deepcopy
from data_agent.config import get_config
from data_agent.tools.result_reference import structured_result_digest
from data_agent.agent.publication.contracts import ContractError
from data_agent.agent.publication.source_scope import filter_claim_current_identities, validate_filter_source_scope
from data_agent.agent.publication.facts import _load_receipt_result_originals, load_receipt_result

def load_filter_historical_basis(claim, receipt_id):
    """Only a child-self claim's exact added filter provenance is historical.

    This returns original receipt metadata, never parent-current authority.
    Default fresh result loading and all other proof kinds remain unchanged.
    """
    import json
    from data_agent.agent.publication.source_scope import validate_filter_source_scope, filter_claim_current_identities
    from data_agent.agent.operation_effects import _validate_transform_result, operation_spec
    from data_agent.session.history import load_canonical_history
    from data_agent.agent.request_context import _source
    proof = validate_filter_source_scope(claim)
    child = proof['child_dataset'] if proof else None
    if (proof is None or receipt_id != proof['producer_receipt_id']
            or filter_claim_current_identities(claim) != {child: proof['child_data_identity']}):
        raise ContractError('filter_historical_basis', '仅真实子表全表请求可读取这一个历史筛选来源。')
    context, receipt, path, raw, step = _load_receipt_result_originals(
        session_id=proof['session_id'], receipt_id=receipt_id, operation=True)
    if (not path.resolve().is_relative_to((get_config().sessions_resolved / proof['session_id'] / 'tool_outputs').resolve())
            or receipt['detail_ref'] != proof['producer_detail_ref']
            or receipt.get('tool_name') != 'transform_data' or receipt.get('arguments', {}).get('operation') != 'filter'
            or not receipt.get('plan_id') or not receipt.get('plan_sha256') or not receipt.get('step_id')
            or not isinstance(step, dict) or step.get('method') != 'transform_data'):
        raise ContractError('filter_historical_basis', '历史筛选来源没有精确原计划、回执或本会话原件。')
    payload = json.loads(raw)
    if isinstance(payload,dict) and (payload.get("error_type") or isinstance(payload.get("error"),str) and payload["error"]):
        raise ContractError("failed_result", "失败工具结果不能形成已核事实。")
    result_sha = structured_result_digest(payload)
    if result_sha != receipt.get('structured_result_sha256') or result_sha != proof['producer_result_sha256']:
        raise ContractError('filter_historical_basis', '历史筛选结构化原件摘要与原回执不一致。')
    identities = receipt['data_identities']
    source = proof['source_dataset']
    before = receipt.get('operation_binding', {})
    spec = operation_spec('transform_data', receipt['arguments'])
    declared = [d for d in step.get('required_deliveries', [])
                if d.get('id') in receipt.get('required_delivery_ids', []) and d.get('kind') == 'operation'
                and d.get('scope', {}).get('operation') == spec]
    if (not declared or before.get('session_id') != context.session_id or before.get('permission_scope') != 'current_task_dataset'
            or before.get('operation') != spec
            or before.get('source_data_identities') != {source: proof['source_data_identity']}
            or identities.get(source) != proof['source_data_identity'] or identities.get(child) != proof['child_data_identity']
            or payload.get('dataset') != child or payload.get('parameters', {}).get('condition') != proof['condition']
            or child in before.get('existing_objects', [])):
        raise ContractError('filter_historical_basis', '历史筛选原参数、原权限或真实直接父子身份失配。')
    state = context.analysis_state
    describes = [r for r in state.tool_receipts if r.get('id') == claim['basis_refs'][0]['receipt_id']]
    if len(describes) != 1 or describes[0].get('tool_name') != 'describe_dataset':
        raise ContractError('filter_historical_basis', '历史来源没有唯一原描述消费者。')
    roots = []
    history = load_canonical_history(context.session_id)
    for bound in (receipt, describes[0]):
        found = [r for r in state.answer_requirements if r.get('id') == bound.get('request_requirement_id')
                 and r.get('request_root') and r['id'] in bound.get('requirement_ids', [])]
        if len(found) != 1 or _source(history, found[0]['source_message_ref']) != found[0]['original_text']:
            raise ContractError('filter_historical_basis', '原生产者/消费者的规范请求归属不可核。')
        roots.append(found[0])
    business = roots[0].get('business_requirement_id')
    if not business or roots[1].get('business_requirement_id') != business:
        raise ContractError('filter_historical_basis', '历史筛选不能跨原业务借用。')
    if (not context.workspace._receipt_identity_matches(child, proof['child_data_identity'])
            or not context.workspace._publication_persisted_identity_matches(child, proof['child_data_identity'])):
        raise ContractError('filter_historical_basis', '当前子表自身版本或持久原件不可核。')
    binding = {'receipt_id': receipt_id, 'result_ref': receipt['detail_ref']['path'],
               'result_sha256': result_sha, 'data_identities': deepcopy(identities)}
    _validate_transform_result(receipt, payload, binding)
    return context, receipt, payload, binding

def revalidate_filter_source_scope(claim):
    """Fresh original receipt, permission, full source/child and predicate fence."""
    proof = validate_filter_source_scope(claim)
    if proof is None:
        return None
    from data_agent.agent.context import get_current_context
    from data_agent.agent.artifact_refs import verified_filter_scope_producer
    context = get_current_context()
    if context is None or context.session_id != proof['session_id']:
        raise ContractError('filter_scope_current', '筛选证明没有本次真实会话上下文。')
    receipts = [r for r in context.analysis_state.tool_receipts if r.get('id') == claim['basis_refs'][0]['receipt_id']]
    if (len(receipts) != 1 or receipts[0].get('tool_name') != 'describe_dataset'
            or receipts[0].get('arguments') != claim['target']['parameters']):
        raise ContractError('filter_scope_current', '描述原回执不再唯一可核。')
    _, _, _, binding = load_receipt_result(session_id=context.session_id, receipt_id=receipts[0]['id'])
    if (binding['data_identities'].get(proof['child_dataset']) != proof['child_data_identity']
            or binding['result_sha256'] != claim['basis_refs'][0]['result_sha256']):
        raise ContractError('filter_scope_current', '描述来源版本或实际原件已经变化。')
    child = proof['child_dataset']
    current_identities = filter_claim_current_identities(claim)
    if current_identities == {child: proof['child_data_identity']}:
        # A genuine child whole-table request does not assert that its parent
        # is still the current source/window. Retain its original own-source
        # fresh guarantees; this branch returns no parent range authority.
        if (not context.workspace._receipt_identity_matches(child, proof['child_data_identity'])
                or not context.workspace._publication_persisted_identity_matches(child, proof['child_data_identity'])):
            raise ContractError('filter_scope_current', '子表自身版本或持久原件无法重新核定。')
        load_filter_historical_basis(claim, proof['producer_receipt_id'])
        return None
    filtered, actual = verified_filter_scope_producer(context, proof['child_dataset'], receipts[0])
    if not filtered or actual != proof:
        raise ContractError('filter_scope_current', '原筛选条件、完整来源/子表、原件或权限无法重新核定。')
    return actual
