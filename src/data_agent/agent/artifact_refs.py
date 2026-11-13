"""Shared hydration for compact JSON artifact references."""

from __future__ import annotations

import json
import hashlib
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def hydrate_refs(items: list[dict[str, Any]], *, trust_records: bool = False, read_proof=None) -> list[dict[str, Any]]:
    group = read_proof.begin_group(items, trust_records=trust_records) if read_proof is not None else None
    pairs = [(item, read_proof.read(item, group=group, trust_records=trust_records)
              if group is not None else _hydrate_ref(item, trust_records=trust_records))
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
    def __init__(self, state, session_id, *, reuse):
        self._state = state
        self._session_id = session_id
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
        from data_agent.agent.publication.turns import current_baseline_metadata_owner
        selection = current_baseline_metadata_owner(context)
        # The entire ledger preserves duplicate-ID detection, original method
        # parameters, business ownership and record/alias namespace changes.
        return (id(context), id(self._state), id(context.analysis_state),
            self._session_id, context.project_name,
            str(config.project_resolved.resolve()), str(config.sessions_resolved.resolve()),
            context.workspace_scope.fingerprint,
            encode(context.turn_requirement_ids), encode(selection), encode(vars(self._state)),
            encode(vars(context.analysis_state)),
            encode(context.workspace._publication_source_identities()),
            id(hydrate_refs), id(_hydrate_ref), id(_hydrate_current_trust_ref),
            id(verified_child_contract_producer), id(_receipt_bound_metadata_current))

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
        view = _hydrate_ref(item, trust_records=trust_records)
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
        return hydrate_refs(items, trust_records=True, read_proof=self)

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
                fresh = hydrate_refs(observed['items'], trust_records=observed['trust_records'])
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


def begin_collect_read_proof(state, session_id, *, reuse=True):
    """Create a local proof owner; only collect_products may retain its lifetime."""
    return _CollectTrustReadProof(state, session_id, reuse=reuse)


def _hydrate_ref(item: dict[str, Any], *, trust_records: bool = False) -> dict[str, Any]:
    artifact_path = _text(item.get("artifact_path"))
    from data_agent.agent.context import get_current_context
    if (item.get("artifact_type") in {"dataset_contract", "route_proposal", "cleaning_log", "preview_digest"}
            or (trust_records and get_current_context() is not None)):
        return _hydrate_current_trust_ref(item)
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
    derived = verified_child_contract_producer(ctx, dataset, producer_receipt_id) if producer_receipt_id else None
    if scope.phase in {"synthesis", "error"} or (scope.phase != "legacy" and dataset not in scope.allowed_datasets and derived is None):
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
                "allowed_datasets":sorted(scope.allowed_datasets)}}


def _receipt_bound_metadata_current(ctx, dataset, identity):
    """Verify metadata of an already-read source of the selected business.

    No frame-read permission or scope is changed. Missing, stale, foreign,
    exploratory or unregistered receipts cannot authorize this projection.
    """
    from data_agent.agent.publication.requirements import (
        selected_business_owners, business_input_current, business_receipt_current)
    from data_agent.agent.publication.facts import load_receipt_result
    state = getattr(ctx, 'analysis_state', None)
    if state is None:return False
    from data_agent.agent.publication.turns import current_baseline_metadata_owner
    selection = current_baseline_metadata_owner(ctx)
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
            if (not receipt.get('plan_id') or not receipt.get('step_id')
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


def _hydrate_current_trust_ref(item):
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
    derived = verified_child_contract_producer(ctx, dataset, binding.get("producer_receipt_id")) if binding.get("producer_receipt_id") else None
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
        if scope.phase == "error" or (scope.phase not in {"legacy", "synthesis"}
                and current not in scope.allowed_datasets
                and not _receipt_bound_metadata_current(ctx, current, current_identity)):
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
            from .publication.source_archives import verified_route_archive
            view = unavailable("Current object/version or read permission no longer matches.")
            contracts = getattr(ctx.analysis_state, 'dataset_contracts', [])
            if not any(isinstance(contract, dict) and contract.get('dataset') == dataset
                       and isinstance(contract.get('source_binding'), dict)
                       and contract['source_binding'].get('data_identity') == current_identity
                       and _hydrate_current_trust_ref(contract)['trust_resolution']['status'] == 'current'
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


def unassessed_trust_records(state):
    active = getattr(state, "active_scope", {}).get("active_dataset", "")
    return [r for name in ("dataset_contracts", "route_proposals", "cleaning_logs")
        for r in hydrate_refs(getattr(state, name, []) or [], trust_records=True)
        if (not active or _trust_record_concerns(r, {active}))
        and r.get("trust_resolution", {}).get("status") == "unassessed"]


FIELD_USE_ROLES = frozenset({'numeric_x', 'numeric_value', 'weight', 'maturity',
                             'dimension', 'time', 'identifier', 'copy', 'presence', 'unknown'})


_LITERAL_BINARY_ISSUER = object()


@dataclass(frozen=True, slots=True, eq=False)
class FixedBinaryDimensionUse:
    """Ephemeral host proof atom; its normalized role remains dimension.

    No wire field, persisted decision or business/causal identity is granted.
    Ordinary dimension atoms remain separate when uses are combined.
    """
    column: str
    binding_json: str
    partition: Any = field(repr=False, compare=False)
    producer: Any = field(repr=False, compare=False)
    partition_code: Any = field(repr=False, compare=False)
    producer_code: Any = field(repr=False, compare=False)
    context: Any = field(repr=False, compare=False)
    scope: Any = field(repr=False, compare=False)
    _issuer: Any = field(repr=False, compare=False)
    _seal: str = field(default='', repr=False, compare=False)


@dataclass(frozen=True, slots=True, eq=False)
class CodedMathematicalDimensionUse(FixedBinaryDimensionUse):
    """Native original-code math only; never business meaning or permission."""
    purpose: str = ''


@dataclass(frozen=True, slots=True)
class CodedMathematicalObservation:
    """A same-file method owner observes its actual native mathematical input."""
    purpose: str
    columns: tuple[str, ...]
    values: dict


_CODED_MATHEMATICAL_PURPOSES = frozenset({
    'encoded_classification_labels', 'literal_numeric_group_arithmetic',
    'current_model_class_labels',
})


def _literal_binary_sealer():
    # A call-local host capability, not a portable token or persisted ledger.
    # A copied genuine issuer cannot authorize dataclasses.replace mutations.
    import hmac
    import secrets
    key = secrets.token_bytes(32)
    def sign(proof):
        from .publication.contracts import encode
        payload = encode([proof.column, proof.binding_json, id(proof.partition),
            id(proof.producer), id(proof.partition_code), id(proof.producer_code),
            id(proof.context), id(proof.scope), id(proof._issuer),
            id(type(proof)), getattr(proof, 'purpose', 'fixed_binary_partition')])
        return hmac.new(key, payload.encode('utf-8'), 'sha256').hexdigest()
    def valid(proof):
        try:
            return (isinstance(proof.column, str) and isinstance(proof.binding_json, str)
                and isinstance(proof._seal, str) and len(proof._seal) == 64
                and all(char in '0123456789abcdef' for char in proof._seal)
                and hmac.compare_digest(proof._seal, sign(proof)))
        except (TypeError, ValueError, UnicodeError, AttributeError):
            return False
    return sign, valid


_sign_literal_binary, _valid_literal_binary = _literal_binary_sealer()


def _literal_binary_method_identity(partition):
    import inspect
    import marshal
    from types import FunctionType
    if type(partition) is not FunctionType:
        return None
    filename = inspect.getsourcefile(partition)
    if not filename:
        return None
    path = Path(filename).resolve()
    if not path.is_relative_to(Path(__file__).resolve().parents[1]) or not path.is_file():
        return None
    return {'module': partition.__module__, 'qualname': partition.__qualname__,
            'firstlineno': partition.__code__.co_firstlineno,
            'code_sha256': hashlib.sha256(marshal.dumps(partition.__code__)).hexdigest(),
            'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def _literal_binary_binding(context, arguments, dataset, columns, partition, producer, *, expected=None, purpose=None):
    """Fresh source/method observation under the already established guard.

    The method-owned partition function performs its original input validation;
    its typed rejection propagates. No duplicate method/domain classifier lives
    in this generic consumer, and missing cells are not filled or rejected.
    """
    from dataclasses import asdict
    from .publication.contracts import digest, encode
    if context is None or not isinstance(arguments, dict):
        return None
    if purpose is not None and purpose not in _CODED_MATHEMATICAL_PURPOSES:
        return None
    scope = context.workspace_scope
    if (scope is None or scope.phase != 'execution' or scope.session_id != context.session_id
            or dataset not in scope.allowed_datasets):
        return None
    state = context.analysis_state
    if state is None or not state.active_business_requirement_id:
        return None
    owner = _literal_binary_method_identity(partition)
    actual_producer = _literal_binary_method_identity(producer)
    if (owner is None or actual_producer is None or owner['path'] != actual_producer['path']
            or owner['sha256'] != actual_producer['sha256']):
        return None
    identity = context.workspace._publication_data_identity(dataset)
    if not identity.get('version_id') or not identity.get('fingerprint'):
        return None
    columns = tuple(dict.fromkeys(columns))
    if not columns or any(not isinstance(c, str) or not c for c in columns):
        return None
    current_ids = set(context.turn_requirement_ids)
    requests = [{key: requirement.get(key) for key in (
        'id', 'source_message_ref', 'source_start', 'source_end',
        'source_history_revision', 'source_history_digest', 'original_text')}
        for requirement in state.answer_requirements if requirement['id'] in current_ids
        and requirement.get('lifecycle_status') == 'active']
    if not current_ids or {r['id'] for r in requests} != current_ids:
        return None
    records = [{'record_id': record['id'], 'source_binding': deepcopy(record['source_binding'])}
        for record in state.cleaning_logs
        if record.get('dataset') == dataset
        and record.get('source_binding', {}).get('session_id') == context.session_id
        and record['source_binding'].get('data_identity') == identity
        and record['source_binding'].get('artifact_sha256')]
    if not records:
        return None
    permission = asdict(scope)
    for key in ('allowed_datasets', 'dataset_contract_ids'):
        permission[key] = sorted(permission[key])
    method_use = ({'schema': 'literal_binary_dimension.v1', 'literal_values': [0, 1],
                   'meaning': 'fixed_literal_partition_only'} if purpose is None else
                  {'schema': 'coded_mathematical_dimension.v1', 'purpose': purpose,
                   'meaning': 'original_code_mathematical_use_only'})
    binding = {**method_use, 'business_identity': 'unassessed',
        'causal_identity': 'unassessed', 'session_id': context.session_id,
        'business_requirement_id': state.active_business_requirement_id,
        'requests': sorted(requests, key=lambda r: r['id']),
        'arguments_sha256': digest(encode(arguments)), 'dataset': dataset,
        'columns': list(columns), 'data_identity': identity,
        'permission_scope': permission, 'method_owner': owner, 'producer_owner': actual_producer,
        'risk_records': sorted(records, key=lambda r: r['record_id'])}
    # Reject an old request/parameter/version/permission proof before trying
    # to read a changed source through the original guard's old boundary.
    if expected is not None and any(expected.get(key) != value for key, value in binding.items()):
        return None
    frame = context.workspace.get(dataset)
    if frame is None:
        return None
    selected = partition(frame, arguments)
    if purpose is not None:
        if (type(selected) is not CodedMathematicalObservation or selected.purpose != purpose
                or selected.columns != columns or not isinstance(selected.values, dict)):
            return None
        observation = selected.values
        try:
            encode(observation)
        except (TypeError, ValueError, UnicodeError):
            return None
    else:
        if any(column not in selected.columns for column in columns):
            return None
        observation = {}
        for column in columns:
            values = selected[column].tolist()
            # The owner already uses its native finite/numeric conversion. bool,
            # empty and joint-dropna behavior therefore stay exactly native.
            if any(value not in (0, 1) for value in values):
                return None
            observation[column] = [float(value) for value in values]
    if (context.workspace_scope is not scope
            or context.workspace._publication_data_identity(dataset) != identity
            or digest(encode(arguments)) != binding['arguments_sha256']
            or _literal_binary_method_identity(partition) != owner
            or _literal_binary_method_identity(producer) != actual_producer):
        return None
    binding['partition_observation_sha256'] = digest(encode(observation))
    return binding


def fixed_binary_dimension_uses(context, arguments, *, dataset, columns, partition, producer):
    """Only the real producer callback may issue this call-local use proof."""
    from .publication.contracts import encode
    from dataclasses import replace
    binding = _literal_binary_binding(context, arguments, dataset, columns, partition, producer)
    if binding is None:
        return {}
    result = {}
    for column in binding['columns']:
        encoded = encode(dict(binding, proved_column=column))
        proof = FixedBinaryDimensionUse(column=column, binding_json=encoded,
            partition=partition, producer=producer, partition_code=partition.__code__,
            producer_code=producer.__code__, context=context,
            scope=context.workspace_scope, _issuer=_LITERAL_BINARY_ISSUER)
        result[column] = replace(proof, _seal=_sign_literal_binary(proof))
    return result


def coded_mathematical_dimension_uses(context, arguments, *, dataset, columns, partition, producer, purpose):
    """C15: bind one native original-code use, separately from C13's0/1 proof."""
    from .publication.contracts import encode
    from dataclasses import replace
    binding = _literal_binary_binding(context, arguments, dataset, columns, partition, producer,
                                     purpose=purpose)
    if binding is None:
        return {}
    result = {}
    for column in binding['columns']:
        encoded = encode(dict(binding, proved_column=column))
        proof = CodedMathematicalDimensionUse(column=column, binding_json=encoded,
            partition=partition, producer=producer, partition_code=partition.__code__,
            producer_code=producer.__code__, context=context, scope=context.workspace_scope,
            _issuer=_LITERAL_BINARY_ISSUER, purpose=purpose)
        result[column] = replace(proof, _seal=_sign_literal_binary(proof))
    return result


def _all_dimensions_fixed_binary(state, roles, raw_uses, risk, *, context,
                                 arguments, guarded_scope, producer):
    """Consume structure, not method/column names, text, or old resolutions."""
    from .publication.contracts import encode
    if (context is None or context.analysis_state is not state or 'unknown' in roles
            or guarded_scope is None or context.workspace_scope is not guarded_scope):
        return False
    columns = raw_uses.get(risk['dataset'], {}) if isinstance(raw_uses, dict) else {}
    if not isinstance(columns, dict):
        return False
    atoms = columns.get(risk['column'], ())
    if isinstance(atoms, (str, FixedBinaryDimensionUse)):
        atoms = [atoms]
    if not isinstance(atoms, (list, tuple, set, frozenset)):
        return False
    # A normal dimension or unknown atom cannot be hidden by union with one
    # proved use of the same column. Unit-dependency unknown also stays pending.
    if any(isinstance(atom, str) and atom in {'dimension', 'unknown'} for atom in atoms):
        return False
    proofs = [atom for atom in atoms if type(atom) in (FixedBinaryDimensionUse, CodedMathematicalDimensionUse)]
    if not proofs:
        return False
    producer_identity = _literal_binary_method_identity(producer)
    for proof in proofs:
        if (proof._issuer is not _LITERAL_BINARY_ISSUER or not _valid_literal_binary(proof)
                or proof.column != risk['column'] or proof.producer is not producer
                or proof.partition_code is not getattr(proof.partition, '__code__', None)
                or proof.producer_code is not getattr(producer, '__code__', None)
                or proof.context is not context or proof.scope is not guarded_scope):
            return False
        try:
            issued = json.loads(proof.binding_json)
        except (ValueError, TypeError):
            return False
        if (not isinstance(issued, dict) or issued.get('proved_column') != proof.column
                or not isinstance(issued.get('columns'), list)
                or any(not isinstance(column, str) for column in issued['columns'])
                or proof.column not in issued['columns']):
            return False
        purpose = proof.purpose if type(proof) is CodedMathematicalDimensionUse else None
        if purpose is not None and (purpose not in _CODED_MATHEMATICAL_PURPOSES
                                    or issued.get('purpose') != purpose):
            return False
        method_owner = _literal_binary_method_identity(proof.partition)
        if (producer_identity is None or method_owner is None
                or producer_identity['path'] != method_owner['path']
                or producer_identity['sha256'] != method_owner['sha256']):
            return False
        live = _literal_binary_binding(context, arguments, risk['dataset'],
            issued['columns'], proof.partition, producer, expected=issued, purpose=purpose)
        if live is None:
            return False
        live['proved_column'] = risk['column']
        if proof.binding_json != encode(live):
            return False
        matched = any(record['record_id'] == risk['record_id']
            and record['source_binding'].get('artifact_sha256') == risk['artifact_sha256']
            and record['source_binding'].get('data_identity') == risk['data_identity']
            and record['source_binding'].get('permission_scope') == risk['permission_scope']
            for record in live['risk_records'])
        if not matched:
            return False
    # Re-read originals, including their actual SHA. A current source version
    # alone does not authorize a changed/missing/tampered risk artifact.
    return risk in current_field_decisions(state, [risk['dataset']])



def normalize_declared_field_uses(value):
    """Normalize the original producer's fields without guessing their use.

    Existing column collections remain unknown. A typed producer may distinguish
    numerical operands, presence checks and categorical dimensions; this is an input-use proof,
    never a field-meaning confirmation or permission grant.
    """
    from data_agent.agent.publication.contracts import ContractError

    def reject():
        raise ContractError('producer_field_contract', '生产者输入字段用途不符合有界角色合同。',
                            fault_scope='call', recoverability='correct_proposal')

    if not isinstance(value, dict):
        reject()
    result = {}
    for dataset, columns in value.items():
        if not isinstance(dataset, str) or not dataset:
            reject()
        if isinstance(columns, dict):
            typed = columns.items()
        elif isinstance(columns, (set, frozenset, list, tuple)):
            typed = ((column, 'unknown') for column in columns)
        else:
            reject()
        uses = {}
        for column, roles in typed:
            if not isinstance(column, str) or not column:
                reject()
            if isinstance(roles, (str, FixedBinaryDimensionUse)):
                roles = [roles]
            if not isinstance(roles, (set, frozenset, list, tuple)) or not roles:
                reject()
            normalized = []
            for role in roles:
                if type(role) in (FixedBinaryDimensionUse, CodedMathematicalDimensionUse):
                    if (role._issuer is not _LITERAL_BINARY_ISSUER or not _valid_literal_binary(role)
                            or role.column != column):
                        reject()
                    normalized.append('dimension')
                elif isinstance(role, str) and role in FIELD_USE_ROLES:
                    normalized.append(role)
                else:
                    reject()
            uses[column] = uses.get(column, frozenset()) | frozenset(normalized)
        result[dataset] = uses
    return result


def current_field_decisions(state, datasets):
    """Read only current producer originals; compact hints grant no field risk."""
    originals = [record for record in getattr(state, 'cleaning_logs', []) or []
                 if _trust_record_concerns(record, set(datasets))]
    risks = []
    for record in hydrate_refs(originals, trust_records=True):
        if record.get('trust_resolution', {}).get('status') != 'current':
            continue
        for decision in record.get('decisions', []):
            if not isinstance(decision, dict) or decision.get('decision_type') != 'needs_confirmation':
                continue
            column = decision.get('column') or decision.get('field')
            if column:
                risks.append({'dataset': record['dataset'], 'column': column,
                    'suggested_type': decision.get('suggested_type') or decision.get('action') or '',
                    'record_id': record['id'], 'artifact_sha256': record['source_binding']['artifact_sha256'],
                    'data_identity': record['source_binding']['data_identity'],
                    'permission_scope': record['source_binding']['permission_scope']})
    return risks


def declared_field_question(state, fields_by_dataset, *, tool_name, decisions=None,
                            declared_uses=None, context=None, arguments=None,
                            guarded_scope=None, producer=None):
    """Read current cleaning originals for this producer's explicit inputs.

    The producer owns input fields; verified original decisions own risk.
    Neither a model question nor a route suggestion can supply either proof.
    Missing originals remain unassessed publication evidence, not invented
    risky values or a new global ban on the dataset.
    """
    raw_uses = fields_by_dataset if declared_uses is None else declared_uses
    fields_by_dataset = normalize_declared_field_uses(fields_by_dataset)
    if not fields_by_dataset:
        return None
    current = current_field_decisions(state, fields_by_dataset) if decisions is None else decisions
    risks = []
    for risk in current:
        roles = fields_by_dataset.get(risk['dataset'], {}).get(risk['column'], frozenset())
        if not roles:
            continue
        # The retained cleaning producer's category_maybe suggestion is
        # specifically pending categorical/dimension use (trust_contracts).
        # Its descriptive reason/impact text is never interpreted as a policy.
        # Missing or other decision types retain the original conservative gate.
        if risk.get('suggested_type') == 'category_maybe':
            if not roles.intersection({'dimension', 'unknown'}):
                continue
            if _all_dimensions_fixed_binary(state, roles, raw_uses, risk, context=context,
                    arguments=arguments, guarded_scope=guarded_scope, producer=producer):
                continue
        risks.append(risk)
    if not risks:
        return None
    from data_agent.agent.publication.contracts import encode
    labels = list(dict.fromkeys(risk['dataset'] + '：' + str(risk['column']) for risk in risks))
    # The verified original SHA already binds the suggestion. Preserve the same
    # applicability identity for an existing genuine field confirmation.
    identities = [{key: value for key, value in risk.items() if key != 'suggested_type'} for risk in risks]
    return {'question': '请先确认' + '、'.join(labels) + '的字段含义或清洗方式，再执行依赖这些字段的计算。',
        'confirmation_type': 'data_quality_confirmation',
        'blocking_reason': '当前计算明确依赖的字段存在原生产者尚未确认的业务或清洗决定。',
        'risk_fields': list(dict.fromkeys(risk['column'] for risk in risks)),
        'affected_routes': [tool_name], 'affected_operations': [tool_name],
        'blocked_surfaces': ['analysis_execution', 'report_generation'],
        'business_scope': encode({'business_requirement_id': state.active_business_requirement_id,
            'decisions': sorted(identities, key=lambda risk: (risk['dataset'], risk['column'], risk['record_id']))})}


def trust_delivery_gap(state, delivery, *, read_proof=None):
    """Read-only delivery projection; no state, migration, or extra ledger."""
    scope = delivery.get("scope", {})
    if (delivery.get("kind") == "measurement" and set(scope) == {"datasets", "quantity"}
            and scope["quantity"] == "rows"):
        return None  # Exact current full-table cardinality has no field dependency.
    names = set(scope.get("datasets", []))
    records = []
    for name in ("dataset_contracts", "route_proposals", "cleaning_logs"):
        items = getattr(state, name, []) or []
        views = (hydrate_refs(items, trust_records=True) if read_proof is None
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








def verified_child_contract_producer(context, dataset, receipt_id):
    """Original operation proof for a new child; no tool scope or unit grant."""
    if context is None or not isinstance(receipt_id,str) or not receipt_id:return None
    try:
        from data_agent.agent.publication.native import resolve_operation_effect
        effect=resolve_operation_effect(session_id=context.session_id,receipt_id=receipt_id)
        supported=bool(effect and (effect['action'] in {'top_n','derive_field','synthesize_time_series'} or effect['action']=='transform_data' and effect['arguments'].get('operation') in {'filter','select','rename','sort','group_aggregate','resample','pivot','merge'}))
        target=effect['object'].get('name') if supported else None
        if (not supported or not target or dataset is not None and dataset!=target
                or effect['object'].get('kind')!='dataset'
                or effect['permission_scope']!='current_task_dataset'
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
    from data_agent.agent.publication.requirements import business_receipt_current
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
    effect = verified_child_contract_producer(context, dataset, producer['id'])
    if effect is None or effect['action'] != 'transform_data' or effect['arguments'].get('operation') != 'filter':
        return True, None
    from data_agent.agent.publication.requirements import selected_business_owners, business_receipt_current
    consumer_owners = selected_business_owners(state, requirement_ids)
    producer_owners = selected_business_owners(state, producer.get('requirement_ids', []))
    if (not consumer_owners or set(consumer_owners) != set(producer_owners)
            or not business_receipt_current(state, producer)
            or request_requirement_id is not None and producer.get('request_requirement_id') != request_requirement_id):
        return True, None
    sources = effect['before'].get('source_data_identities', {})
    source = effect['arguments'].get('name')
    if set(sources) != {source} or effect['permission_scope'] != 'current_task_dataset':
        return True, None
    # The persisted operation spec packs filter operands into a JSON `params`
    # string while the scope contract reads top-level keys. Normalize the
    # spec shape before the storage-side proof; raw tool arguments already
    # carry top-level keys and pass through unchanged.
    arguments = effect['arguments']
    if 'condition' not in arguments and isinstance(arguments.get('params'), str):
        try:
            unpacked = json.loads(arguments['params'])
        except ValueError:
            unpacked = None
        if isinstance(unpacked, dict) and 'condition' in unpacked:
            arguments = {**arguments, **unpacked}
    proof = context.workspace._publication_filter_scope(source, dataset, arguments, sources[source], identity)
    if proof is None:
        return True, None
    proof.update(producer_receipt_id=producer['id'], producer_result_sha256=effect['result_sha256'],
                 producer_detail_ref=deepcopy(producer['detail_ref']))
    return True, proof
