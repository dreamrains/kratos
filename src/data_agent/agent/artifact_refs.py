"""Declared field uses and confirmation policy over qualified source records."""

from __future__ import annotations

import json
import hashlib
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path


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
        from data_agent.agent.publication.contracts import encode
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
    from data_agent.agent.publication.contracts import digest, encode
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
    permission['allowed_datasets'] = sorted(permission['allowed_datasets'])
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
    if not context.workspace._receipt_identity_matches(dataset, identity):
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
    from data_agent.agent.publication.contracts import encode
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
    from data_agent.agent.publication.contracts import encode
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
    from data_agent.agent.publication.contracts import encode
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
                 if _owned_source_archives._trust_record_concerns(record, set(datasets))]
    risks = []
    for record in _owned_source_archives.hydrate_refs(originals, trust_records=True,metadata_selection=None):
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


import data_agent.agent.publication.source_archives as _owned_source_archives
