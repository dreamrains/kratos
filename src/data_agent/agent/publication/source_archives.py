"""Original source records, trust hydration and exact archived-version proofs.

Selection data comes from the caller; readers never select an answer or ask
publication admission for current authority.
"""

from data_agent.session.history import load_canonical_history

from .facts import _load_receipt_result_originals
from data_agent.agent.operation_contracts import _input_effect, source_change_effect_matches
from data_agent.agent.publication.facts import historical_source_operation
from data_agent.agent.request_context import _source


def _read_operation(context, receipt):
    _, _, _, raw, _ = _load_receipt_result_originals(
        session_id=context.session_id, receipt_id=receipt['id'], operation=True)
    return historical_source_operation(context, receipt, raw)


def _reload_archive(context, history, owner, change, dataset, target):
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
    from data_agent.agent.operation_contracts import _validate_transform_result
    from data_agent.agent.operation_contracts import operation_spec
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
    declared = [d for d in step.get('execution_deliveries', [])
                if d.get('id') in receipt.get('required_delivery_ids', []) and d.get('kind') == 'operation'
                and d.get('scope', {}).get('operation') == spec]
    if (not declared or before.get('session_id') != context.session_id or before.get('permission_scope') != 'current_request_dataset'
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


import json
import hashlib
from pathlib import Path
from typing import Any

def hydrate_refs(items: list[dict[str, Any]], *, trust_records: bool = False, read_proof=None,
                 metadata_selection=None) -> list[dict[str, Any]]:
    if read_proof is not None and metadata_selection != read_proof._metadata_selection:
        raise ContractError('source_metadata_scope','来源读取与本次证明的明确选择范围不同。')
    selection = metadata_selection
    group = read_proof.begin_group(items, trust_records=trust_records) if read_proof is not None else None
    pairs = [(item, read_proof.read(item, group=group, trust_records=trust_records)
              if group is not None else _hydrate_ref(item, trust_records=trust_records, metadata_selection=selection))
             for item in items if isinstance(item, dict)]
    current = {}
    for original, view in pairs:
        if view.get("trust_resolution", {}).get("status") == "current":
            current.setdefault((view.get("dataset"), original.get("artifact_type")), []).append(original)
    result = []
    for original, view in pairs:
        binding = original.get("source_binding")
        binding = binding if isinstance(binding, dict) else {}
        identity = binding.get("data_identity")
        identity = identity if isinstance(identity, dict) else {}
        old_version = identity.get("version_id")
        aliases = original.get("host_aliases")
        aliases = aliases if isinstance(aliases, dict) else {}
        group_names = {name for name in [original.get("dataset"), view.get("dataset"), *aliases] if isinstance(name, str)}
        fresh = [r for name in group_names for r in current.get((name, original.get("artifact_type")), [])]
        # Only a verified new producer in the same original owner/permission
        # namespace proves a version historical. No stored record is rewritten.
        permission = binding.get("permission_scope")
        permission = permission if isinstance(permission, dict) else {}
        if (view.get("trust_resolution", {}).get("status") == "unassessed" and old_version
                and any(r["source_binding"]["session_id"] == binding.get("session_id")
                    and all(r["source_binding"]["permission_scope"][key] == permission.get(key)
                            for key in ("project_root", "sessions_root"))
                    and r["source_binding"]["data_identity"]["version_id"] != old_version for r in fresh)):
            continue
        result.append(view)
    if group is not None:
        read_proof.observe_group(group, result)
        return deepcopy(result)
    return result

class _CollectTrustReadProof:
    """One collect's successful reads, fenced by fresh original group proofs.

    No caller receives this object in a product, context, or persisted state.
    Failed/unknown individual reads are never memoized. Delivery checks in
    one collect may share a projected group; finish independently re-reads
    every member, including unassessed records and historical suppression.
    """
    def __init__(self, state, session_id, *, reuse, metadata_selection):
        self._state = state
        self._session_id = session_id
        self._metadata_selection = deepcopy(metadata_selection)
        self._reuse = reuse
        self._started = False
        self._closed = False
        self._passthrough = False
        self._reused = False
        self._unstable = False
        self._anchor = None
        self._manifest = None
        self._cache = {}
        self._groups = {}

    def _live_anchor(self):
        from data_agent.agent.context import get_current_context
        from data_agent.config import get_config
        from data_agent.agent.publication.contracts import encode
        context = get_current_context()
        if (context is None or context.session_id != self._session_id
                or getattr(self._state, 'session_id', None) != self._session_id
                or context.analysis_state is None or context.workspace_scope is None):
            return None
        config = get_config()
        # The entire ledger preserves duplicate-ID detection, original method
        # parameters, business ownership and record/alias namespace changes.
        return (id(context), id(self._state), id(context.analysis_state),
            self._session_id, context.project_name,
            str(config.project_resolved.resolve()), str(config.sessions_resolved.resolve()),
            context.workspace_scope.fingerprint,
            encode(context.turn_requirement_ids), encode(self._metadata_selection), encode(vars(self._state)),
            encode(vars(context.analysis_state)),
            encode(context.workspace._publication_source_identities()),
            id(hydrate_refs), id(_hydrate_ref), id(_hydrate_current_trust_ref),
            id(verified_dataset_contract_producer), id(_receipt_bound_metadata_current))

    def _manifest_stamp(self):
        from data_agent.config import get_config
        root = get_config().sessions_resolved.resolve()
        own = (root / self._session_id).resolve()
        if not own.is_relative_to(root):
            raise ValueError('Trust proof session is outside its original root')
        try:
            raw = (own / 'artifacts.json').read_bytes()
        except FileNotFoundError:
            return None
        return hashlib.sha256(raw).hexdigest()

    def begin_group(self, items, *, trust_records):
        if self._closed or self._passthrough:
            return None
        from data_agent.agent.publication.contracts import encode
        try:
            anchor = self._live_anchor()
        except (ValueError, TypeError, OSError, PermissionError):
            if self._started:
                self._unstable = True
            else:
                self._passthrough = True
            return None
        try:
            if not self._started and anchor is None:
                self._passthrough = True
                return None  # Optimization adds no new context precondition.
            if self._started and (anchor is None or anchor != self._anchor):
                self._unstable = True
            key = (bool(trust_records), encode(items))
            if not self._started:
                manifest = self._manifest_stamp()
                self._anchor, self._manifest = anchor, manifest
                self._started = True
            if anchor is None or anchor != self._anchor:
                self._unstable = True
            self._groups.setdefault(key, {'items': deepcopy(items), 'trust_records': trust_records, 'view': None})
            return key
        except (ValueError, TypeError, OSError, PermissionError):
            if not self._reused and not self._unstable:
                # No authority has been borrowed. Unsupported optimization
                # input must retain the original independent read behavior.
                self._passthrough = True
                self._cache.clear()
                self._groups.clear()
                return None
            self._unstable = True
            return None  # This read still follows the original uncached path.

    def read(self, item, *, group, trust_records):
        from data_agent.agent.publication.contracts import encode
        key = (group, encode(item))
        if self._reuse and not self._unstable and trust_records and key in self._cache:
            self._reused = True
            return deepcopy(self._cache[key])
        view = _hydrate_ref(item, trust_records=trust_records, metadata_selection=self._metadata_selection)
        if (self._reuse and not self._unstable and trust_records
                and view.get('trust_resolution', {}).get('status') == 'current'):
            self._cache[key] = deepcopy(view)
        return view

    def _delivery_records(self, items):
        """Share the same fenced group among read-only delivery checks."""
        if self._reuse:
            group = self.begin_group(items, trust_records=True)
            if group is not None and not self._unstable:
                view = self._groups[group]['view']
                if view is not None:
                    self._reused = True
                    return view
        return hydrate_refs(items, trust_records=True, read_proof=self,metadata_selection=self._metadata_selection)

    def observe_group(self, group, result):
        observed = self._groups[group]
        if observed['view'] is not None and observed['view'] != result:
            self._unstable = True
        if observed['view'] is None:
            observed['view'] = deepcopy(result)

    def finish(self):
        if self._closed:
            return False
        if self._passthrough:
            return True
        if not self._started:
            return True
        try:
            if self._live_anchor() != self._anchor or self._manifest_stamp() != self._manifest:
                return False
            # Re-run full ORIGINAL groups with NO memo, including unassessed
            # inputs. A newly current producer can suppress an older positive
            # record even when neither compact reference nor expected SHA changed.
            for observed in self._groups.values():
                fresh = hydrate_refs(observed['items'], trust_records=observed['trust_records'],
                                     metadata_selection=self._metadata_selection)
                if fresh != observed['view']:
                    return False
            return (not self._unstable and self._anchor is not None
                and self._live_anchor() == self._anchor and self._manifest_stamp() == self._manifest)
        except (ValueError, TypeError, OSError, PermissionError):
            return False

    def close(self):
        self._closed = True
        self._cache.clear()
        self._groups.clear()
        self._state = None
        self._anchor = None
        self._manifest = None
        self._metadata_selection = None

def begin_collect_read_proof(state, session_id, *, metadata_selection, reuse=True):
    """Create a local proof owner; only collect_products may retain its lifetime."""
    return _CollectTrustReadProof(state, session_id, reuse=reuse,metadata_selection=metadata_selection)

def _hydrate_ref(item: dict[str, Any], *, trust_records: bool = False, metadata_selection=None) -> dict[str, Any]:
    artifact_path = _text(item.get("artifact_path"))
    from data_agent.agent.context import get_current_context
    if (item.get("artifact_type") in {"dataset_contract", "route_proposal", "cleaning_log", "preview_digest"}
            or (trust_records and get_current_context() is not None)):
        return _hydrate_current_trust_ref(item,metadata_selection=metadata_selection)
    if not artifact_path:
        return item
    artifact = _read_json_artifact(artifact_path)
    if artifact is None:
        return item
    hydrated = {**item, **artifact}
    if item.get("host_aliases"):
        from data_agent.agent.context import get_current_context
        ctx = get_current_context()
        if ctx is not None:
            aliases = [name for name, identity in item["host_aliases"].items()
                       if identity and ctx.workspace._publication_data_identity(name) == identity]
            if len(aliases) == 1:
                hydrated["dataset"] = aliases[0]
    return hydrated

def _read_json_artifact(artifact_path: str) -> dict[str, Any] | None:
    try:
        path = Path(artifact_path)
        if path.suffix.lower() != ".json" or not path.is_file():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None

def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""

def bind_trust_record(path, *, state, dataset, frame, producer_receipt_id=None):
    """The actual producer binds its original bytes to the current host object."""
    from data_agent.agent.context import get_current_context
    from data_agent.config import get_config
    from data_agent.session.workspace import Workspace
    ctx = get_current_context()
    if ctx is None or ctx.analysis_state is not state or ctx.session_id != state.session_id:
        return None
    identity = ctx.workspace._publication_data_identity(dataset)
    scope = ctx.workspace_scope
    derived = verified_dataset_contract_producer(ctx, dataset, producer_receipt_id) if producer_receipt_id else None
    if scope.phase == "error" or (scope.phase != "legacy" and not ctx.workspace.exists(dataset) and derived is None):
        return None
    if producer_receipt_id and derived is None:return None
    if not identity or identity.get("fingerprint") != Workspace._frame_fingerprint(frame):
        return None
    cfg = get_config()
    return {"session_id":ctx.session_id, "dataset":dataset, "data_identity":identity,
            **({"producer_receipt_id":producer_receipt_id} if derived is not None else {}),
            "artifact_sha256":hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            "permission_scope":{"project_root":str(cfg.project_resolved.resolve()),
                "sessions_root":str(cfg.sessions_resolved.resolve()), "phase":scope.phase,
                "allowed_datasets":sorted(scope.allowed_datasets | {dataset})}}

def _receipt_bound_metadata_current(ctx, dataset, identity, *, metadata_selection):
    """Verify metadata of an already-read source of the selected business.

    No frame-read permission or scope is changed. Missing, stale, foreign,
    exploratory or unregistered receipts cannot authorize this projection.
    """
    from data_agent.agent.request_requirements import selected_business_owners, business_input_current, business_receipt_current
    from data_agent.agent.publication.facts import load_receipt_result
    state = getattr(ctx, 'analysis_state', None)
    if state is None:return False
    selection = metadata_selection
    owners = selected_business_owners(state, getattr(ctx, 'turn_requirement_ids', []))
    if selection is not None and selection['data_identities'].get(dataset) == identity:
        # Exact old source selection is independent of the mutable active
        # business cursor. Preserve old-plan reuse, not a global owner union.
        by_id = {r['id']: r for r in state.answer_requirements}
        for rid in selection['root_ids']:
            root = by_id.get(rid, {})
            owner = by_id.get(root.get('business_requirement_id', rid))
            if (root.get('lifecycle_status') == 'active' and owner is not None
                    and owner.get('lifecycle_status') == 'active'):
                owners = {**owners, owner['id']: owner}
    for owner in owners.values():
        if not business_input_current(state, owner, dataset, identity):continue
        members = {owner['id']} | {r['id'] for r in state.answer_requirements
                   if r.get('business_requirement_id') == owner['id']}
        for receipt in state.tool_receipts:
            if (not receipt.get('execution_binding_ref')
                    or receipt.get('exploration_only')
                    or not members.intersection(receipt.get('requirement_ids', []))
                    or receipt.get('data_identities', {}).get(dataset) != identity
                    or not business_receipt_current(state, receipt)):
                continue
            try:
                load_receipt_result(session_id=ctx.session_id, receipt_id=receipt['id'])
                return True
            except (ValueError,OSError,KeyError,TypeError,PermissionError):
                continue
    return False

def _hydrate_current_trust_ref(item, *, metadata_selection=None):
    from data_agent.agent.context import get_current_context
    from data_agent.config import get_config
    from data_agent.session.artifact_paths import resolve_reference, ARTIFACT_DIRS
    ctx = get_current_context()
    def unavailable(reason):
        # Neither compact self-reported fields nor stale expanded bytes grant authority.
        return {key:value for key,value in dict(item,
            trust_resolution={"status":"unassessed", "reason":reason}).items()
            if key not in {"field_roles", "evidence_requirements", "decisions", "risk_fields", "quality"}}
    binding = item.get("source_binding")
    if ctx is None or not isinstance(binding, dict) or binding.get("session_id") != ctx.session_id:
        return unavailable("Original host object/version/permission binding is unavailable.")
    cfg = get_config()
    permission = binding.get("permission_scope", {})
    if not isinstance(permission, dict):
        return unavailable("Original permission binding is malformed.")
    if (permission.get("project_root") != str(cfg.project_resolved.resolve())
            or permission.get("sessions_root") != str(cfg.sessions_resolved.resolve())):
        return unavailable("Original artifact permission roots changed.")
    dataset = item.get("dataset") if isinstance(item.get("dataset"), str) else ""
    expected = binding.get("data_identity")
    if binding.get("dataset") != dataset or not isinstance(expected, dict) or not expected.get("version_id"):
        return unavailable("Original dataset identity is missing.")
    derived = verified_dataset_contract_producer(ctx, dataset, binding.get("producer_receipt_id")) if binding.get("producer_receipt_id") else None
    if binding.get("producer_receipt_id") and derived is None:
        return unavailable("Original supported child producer/parent/child receipt cannot be verified.")
    if permission.get("phase") != "legacy" and dataset not in permission.get("allowed_datasets", []) and derived is None:
        return unavailable("Original producer had no declared dataset permission.")
    aliases = item.get("host_aliases", {})
    if not isinstance(aliases, dict):
        return unavailable("Host aliases are malformed.")
    try:
        matches = [name for name, identity in aliases.items()
            if identity == expected and ctx.workspace._publication_data_identity(name) == expected]
        if len(matches) > 1:
            return unavailable("Host alias is not unique.")
        current = matches[0] if matches else dataset
        # Control-plane identity checks do not acquire raw-frame permission.
        # Publication synthesis still verifies the exact originally read object.
        current_identity = ctx.workspace._publication_data_identity(current)
        historical_route = (item.get('artifact_type') == 'route_proposal' and not aliases
                            and current_identity and current_identity != expected)
        if current_identity != expected and not historical_route:
            return unavailable("Current object/version or read permission no longer matches.")
        scope = ctx.workspace_scope
        if scope.phase == "error" or (scope.phase not in {"legacy"}
                and current not in scope.allowed_datasets
                and not _receipt_bound_metadata_current(ctx, current, current_identity,metadata_selection=metadata_selection)):
            return unavailable("Current scope cannot read this original.")
        own = cfg.sessions_resolved.resolve() / ctx.session_id
        original = Path(item["artifact_path"]).resolve()
        relative = original.relative_to(own)
        if not relative.parts or relative.parts[0] not in ARTIFACT_DIRS:
            return unavailable("Original is not a readable session artifact.")
        path = resolve_reference("sessions/"+ctx.session_id+"/"+relative.as_posix(),
            project=cfg.project_resolved, sessions=cfg.sessions_resolved, session_id=ctx.session_id)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != binding.get("artifact_sha256"):
            return unavailable("Original artifact bytes changed.")
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("id") != item.get("id") or payload.get("dataset") != dataset:
            return unavailable("Original record does not match its reference.")
        if historical_route:
            view = unavailable("Current object/version or read permission no longer matches.")
            contracts = getattr(ctx.analysis_state, 'dataset_contracts', [])
            if not any(isinstance(contract, dict) and contract.get('dataset') == dataset
                       and isinstance(contract.get('source_binding'), dict)
                       and contract['source_binding'].get('data_identity') == current_identity
                       and _hydrate_current_trust_ref(contract,metadata_selection=metadata_selection)['trust_resolution']['status'] == 'current'
                       for contract in contracts):
                return view
            archived = verified_route_archive(ctx, dataset, expected, current_identity)
            if archived:
                # Only the dependency changes. The old route is still unavailable
                # as current evidence, including for a request that uses its archive.
                view['dataset'] = archived
                view['trust_resolution']['archived_from'] = dataset
            return view
        return dict(item, **{key:value for key,value in payload.items() if key != "dataset"},
                    dataset=current, trust_resolution={"status":"current"})
    except (ValueError, OSError, KeyError, TypeError, PermissionError, UnicodeError):
        return unavailable("Original artifact cannot be verified in the current permission scope.")

def unassessed_trust_records(state, *, metadata_selection=None):
    active = getattr(state, "active_scope", {}).get("active_dataset", "")
    return [r for name in ("dataset_contracts", "route_proposals", "cleaning_logs")
        for r in hydrate_refs(getattr(state, name, []) or [], trust_records=True,metadata_selection=metadata_selection)
        if (not active or _trust_record_concerns(r, {active}))
        and r.get("trust_resolution", {}).get("status") == "unassessed"]

def trust_delivery_gap(state, delivery, *, read_proof=None, metadata_selection=None):
    """Read-only delivery projection; no state, migration, or extra ledger."""
    if read_proof is not None and metadata_selection != read_proof._metadata_selection:
        raise ContractError('source_metadata_scope','成员投影与来源证明的明确选择范围不同。')
    scope = delivery.get("scope", {})
    if (delivery.get("kind") == "measurement" and set(scope) == {"datasets", "quantity"}
            and scope["quantity"] == "rows"):
        return None  # Exact current full-table cardinality has no field dependency.
    names = set(scope.get("datasets", []))
    records = []
    for name in ("dataset_contracts", "route_proposals", "cleaning_logs"):
        items = getattr(state, name, []) or []
        views = (hydrate_refs(items, trust_records=True,metadata_selection=metadata_selection) if read_proof is None
                 else read_proof._delivery_records(items))
        records.extend(view for view in views if _trust_record_concerns(view, names))
    unresolved = [r for r in records if r.get("trust_resolution", {}).get("status") == "unassessed"]
    if unresolved:
        return {"status":"evidence_insufficient", "reason":"trust_record_unassessed: "
            +"; ".join(dict.fromkeys(r["trust_resolution"]["reason"] for r in unresolved))}
    # Generic profile thresholds are diagnostics, not method preconditions.
    # Actual selected-column results are verified by their original producer.
    return None

def _trust_record_concerns(record, names):
    binding = record.get("source_binding")
    binding = binding if isinstance(binding, dict) else {}
    identity = binding.get("data_identity")
    identity = identity if isinstance(identity, dict) else {}
    if (record.get("trust_resolution", {}).get("status") == "unassessed"
            and (not binding.get("dataset") or not identity.get("version_id"))):
        return True  # An unbound label cannot prove that a dependency is unrelated.
    if record.get('trust_resolution', {}).get('archived_from') == binding.get('dataset') and binding.get('dataset'):
        return record['dataset'] in names
    aliases = record.get("host_aliases")
    aliases = aliases if isinstance(aliases, dict) else {}
    associated = {name for name in [record.get("dataset"), binding.get("dataset"), *aliases] if isinstance(name, str)}
    return bool(names.intersection(associated))

def verified_dataset_contract_producer(context, dataset, receipt_id):
    """Actual persisted child or interpretation producer; no scope or unit grant."""
    if context is None or not isinstance(receipt_id,str) or not receipt_id:return None
    try:
        from data_agent.agent.publication.facts import resolve_source_operation, load_receipt_result
        receipt = next((r for r in context.analysis_state.tool_receipts if r.get('id') == receipt_id), None)
        if receipt and receipt.get('tool_name') == 'interpret_dataset':
            _, actual, payload, binding = load_receipt_result(session_id=context.session_id, receipt_id=receipt_id)
            target = actual['arguments']['name']
            identity = actual['data_identities'].get(target)
            if (dataset not in (None, target) or payload.get('dataset') != target
                    or not isinstance(payload.get('columns_classified'), dict)
                    or identity != context.workspace._publication_data_identity(target)
                    or not context.workspace._publication_persisted_identity_matches(target, identity)):
                return None
            return {'action':'interpret_dataset', 'receipt_id':receipt_id,
                    'object':{'kind':'dataset_metadata','name':target,'identity':identity}}
        effect=resolve_source_operation(session_id=context.session_id,receipt_id=receipt_id)
        supported=bool(effect and (effect['action'] in {'top_n','derive_field','synthesize_time_series'} or effect['action']=='transform_data' and effect['arguments'].get('operation') in {'filter','select','rename','sort','group_aggregate','resample','pivot','merge'}))
        target=effect['object'].get('name') if supported else None
        if (not supported or not target or dataset is not None and dataset!=target
                or effect['object'].get('kind')!='dataset'
                or effect['permission_scope']!='current_request_dataset'
                or effect['object'].get('identity')!=context.workspace._publication_data_identity(target)):
            return None
        originals={**effect['before']['source_data_identities'],target:effect['object']['identity']}
        if any(not context.workspace._publication_persisted_identity_matches(n,i) for n,i in originals.items()):return None
        return effect
    except (ValueError,OSError,KeyError,TypeError):return None

def verified_filter_scope_producer(context, dataset, describe_receipt):
    """One original direct-filter proof for one actual describe resolution.

    The first return value is a restrictive child-subject fence. An absent or
    unsupported proof never converts a filtered child into its whole parent.
    """
    if context is None or context.session_id != describe_receipt.get('operation_binding', {}).get('session_id', context.session_id):
        return False, None
    from data_agent.agent.request_requirements import business_receipt_current
    filtered, proof = verified_filter_scope(context, dataset, describe_receipt.get('requirement_ids', []))
    return filtered, proof if proof and business_receipt_current(context.analysis_state, describe_receipt) else None

def verified_filter_scope(context, dataset, requirement_ids, *, request_requirement_id=None):
    """Verify the original filter and current subject before reading its child."""
    identity = context.workspace._publication_data_identity(dataset)
    if not identity:
        return False, None
    state = context.analysis_state
    candidates = [r for r in state.tool_receipts
                  if r.get('tool_name') == 'transform_data' and r.get('arguments', {}).get('operation') == 'filter'
                  and r.get('data_identities', {}).get(dataset) == identity
                  and dataset not in r.get('operation_binding', {}).get('source_data_identities', {})]
    # The immutable execution expression only restricts missing-producer
    # children; it is never used to grant a range or reconstruct a predicate.
    filtered = bool(candidates) or identity.get('expression', '').startswith('filter: ')
    if not filtered or len(candidates) != 1:
        return filtered, None
    producer = candidates[0]
    effect = verified_dataset_contract_producer(context, dataset, producer['id'])
    if effect is None or effect['action'] != 'transform_data' or effect['arguments'].get('operation') != 'filter':
        return True, None
    from data_agent.agent.request_requirements import selected_business_owners, business_receipt_current
    consumer_owners = selected_business_owners(state, requirement_ids)
    producer_owners = selected_business_owners(state, producer.get('requirement_ids', []))
    if (not consumer_owners or set(consumer_owners) != set(producer_owners)
            or not business_receipt_current(state, producer)
            or request_requirement_id is not None and producer.get('request_requirement_id') != request_requirement_id):
        return True, None
    sources = effect['before'].get('source_data_identities', {})
    source = effect['arguments'].get('name')
    if set(sources) != {source} or effect['permission_scope'] != 'current_request_dataset':
        return True, None
    proof = context.workspace._publication_filter_scope(
        source, dataset, effect['arguments'], sources[source], identity)
    if proof is None:
        return True, None
    proof.update(producer_receipt_id=producer['id'], producer_result_sha256=effect['result_sha256'],
                 producer_detail_ref=deepcopy(producer['detail_ref']))
    return True, proof


def _product_trust_gaps(state, rows, *, read_proof):

    for row in rows:
        if not row['data_identities'] or row.get('effect_ids'):
            continue
        scope = {'datasets': sorted(row['data_identities'])}
        for key in ('parameters', 'metrics'):
            if row[key]:
                scope[key] = row[key]
        if row['quantity'] is not None:
            scope['quantity'] = row['quantity']
        if gap := trust_delivery_gap(state, {'kind': row['kind'], 'scope': scope}, read_proof=read_proof,
                                    metadata_selection=read_proof._metadata_selection):
            yield row, gap, scope

def verify_publication_source_trust(state, rows, *, metadata_selection):

    proof = begin_collect_read_proof(state, state.session_id,metadata_selection=metadata_selection)
    try:
        if next(_product_trust_gaps(state, rows, read_proof=proof), None) or not proof.finish():
            raise ContractError('source_trust_changed', '当前来源证明无法复核。')
    finally:
        proof.close()




from data_agent.agent.publication.contracts import digest
from data_agent.agent.request_requirements import upload_input_requested
from data_agent.agent.request_requirements import _upload_origins

def _create_recorded_source_reader():
    # Historical proof uses the same original reader as current permission,
    # captured once; public module replacement cannot substitute a verdict.
    from data_agent.agent.publication.facts import read_authorization_record
    from data_agent.agent.publication.contracts import ContractError
    def verify_recorded_source_change(context, root, original, receipts):
        """Verify authorization provenance of completed same-request effects."""
        from types import SimpleNamespace
        from data_agent.config import get_config
        from data_agent.agent.authorization_contracts import SCOPED_SCHEMA
        from data_agent.agent.operation_contracts import operation_spec

        if any(fn.__code__ is not code for fn, code in proof_reader_codes):
            raise ContractError('execution_authorization_owner', '原来源变更证明的读取代码身份已变化。')

        authorization = root.get('execution_authorization')
        if root.get('original_text') != original:
            return False
        operations = []
        for receipt in receipts:
            name = receipt.get('tool_name')
            if (name not in {'load_data', 'reload_data', 'replace_current_analysis_source'}
                    or receipt.get('request_requirement_id') != root['id']
                    or root['id'] not in receipt.get('requirement_ids', ()) or receipt.get('exploration_only')):
                return False
            action = operation_spec(name, receipt['arguments'])
            before = receipt.get('operation_binding', {})
            if before.get('session_id') != context.session_id or before.get('operation') != action:
                return False
            operations.append({'name': name, 'action': action})
        if not operations:
            return False
        if not isinstance(authorization, dict) or authorization.get('schema') != SCOPED_SCHEMA:
            return False
        cfg = get_config()
        binding = {'session_id': context.session_id, 'request_id': root['source_message_ref'],
                   'source_sha256': digest(original), 'project_name': context.project_name,
                   'project_root': str(cfg.project_resolved.resolve()),
                   'sessions_root': str(cfg.sessions_resolved.resolve())}
        record = read_authorization_record(context.session_id, root, binding)
        if record is None or record['status'] != 'decided':
            return False
        from data_agent.agent.publication.facts import load_execution_binding
        from data_agent.tools.data_io import _resolve_source
        scope=record['business_scope']
        if scope['decision']!='allow':return False
        if root.get('business_requirement_id') not in (None,root['id']) and root['business_requirement_id'] not in scope['businesses']:
            return False
        catalog=record['request_original']['tool_catalog_original']
        for receipt in receipts:
            dispatch=load_execution_binding(context,receipt)
            if dispatch.get('execution_authorization_ref')!=record['request_ref']:return False
            rows=[r for r in catalog.values() if r['name']==receipt['tool_name']]
            if len(rows)!=1:return False
            contract=rows[0]['contract'];domain=contract['execution_domain']
            if domain not in scope['operations'] or any(limit['operation']==domain and receipt['tool_name'] not in limit['methods'] for limit in scope.get('method_limits',[])):return False
            args={**contract['defaults'],**dispatch['method_parameters']}
            if args.get('task_id') not in (None,root['id']) and args['task_id'] not in scope['businesses']:
                return False
            for limit in scope['parameter_limits']:
                if limit['tool']!=receipt['tool_name']:continue
                value=args.get(limit['parameter'])
                if ('values' in limit and not any(encode(value)==encode(v) for v in limit['values'])
                        or 'minimum' in limit and (type(value) not in {int,float} or value<limit['minimum'])
                        or 'maximum' in limit and (type(value) not in {int,float} or value>limit['maximum'])):return False
            if receipt['tool_name'] in {'load_data','reload_data'}:
                before=dispatch['operation_binding']['input_file']
                matches=[file for file in scope['files'] if file['sha256']==before['sha256']
                    and digest(str(_resolve_source(file['path']).resolve()))==before['source_id']]
                if len(matches)!=1:return False
        return True
    proof_reader_codes=tuple((fn,fn.__code__) for fn in (read_authorization_record,))
    return verify_recorded_source_change

verify_recorded_source_change = _create_recorded_source_reader()
del _create_recorded_source_reader
