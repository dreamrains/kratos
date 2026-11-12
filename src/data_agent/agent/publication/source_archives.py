"""Prove which archived upload version owns a superseded route suggestion."""

import json

from data_agent.session.history import load_canonical_history

from .contracts import ContractError, digest
from .facts import _load_receipt_result_originals
from .native import _input_effect, _operation_origin
from .requirements import _source


def _read_operation(context, receipt):
    _, _, _, raw, _ = _load_receipt_result_originals(
        session_id=context.session_id, receipt_id=receipt['id'], operation=True)
    result = json.loads(raw)
    structured = digest(json.dumps(result, sort_keys=True, ensure_ascii=False, default=str))
    if (not isinstance(result, dict) or result.get('error') or result.get('error_type')
            or structured != receipt.get('structured_result_sha256')):
        raise ContractError('archive_receipt', '原换版工具结果不可核。')
    before, spec = _operation_origin(context, receipt)
    return result, before, spec['arguments']


def _reload_archive(context, history, owner, change, dataset, target):
    from data_agent.agent.execution_authorization import verify_original_source_change_permission
    from data_agent.web.blueprints.uploads import _object_ticket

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
    if reload_index >= replace_index or not verify_original_source_change_permission(context, root, original, (
            ('reload_data', loaded['arguments']), (replacement, replaced['arguments']))):
        return None

    old, new = change['old_identity'], change['new_identity']
    result, before, _ = _read_operation(context, replaced)
    if (before.get('permission_scope') != 'current_session_business'
            or before.get('source_message_ref') != request_id or owner['id'] not in before.get('business_ids', [])
            or before.get('business_source_identities', {}).get(owner['id'], {}).get(dataset) != old
            or before.get('original_source_identity') != new
            or result.get('status') != 'source_replaced' or result.get('source_message_ref') != request_id
            or result.get('business_requirement_id') != owner['id'] or result.get('original_request') != owner['original_text']
            or any(result.get(key) != value for key, value in args.items())):
        return None

    result, before, reload_args = _read_operation(context, loaded)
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
