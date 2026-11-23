"""Session-scoped analysis workflow state.

The state retains request, source, research and accepted-answer references.
Execution rights come from the current request and its original authorization;
historical stage labels and research annotations grant no control.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from data_agent.config import get_config


STAGES = {"discover", "scope", "plan", "execute", "report", "follow_up"}
DATA_STATES = {"no_data", "data_loaded", "insufficient_data", "unknown"}
ACTIVE_MODES = {"consulting", "data_loaded", "analysis", "artifact_review"}
DEFAULT_ACTIVE_SCOPE = {
    "active_dataset": "",
    "active_route": "",
    "active_goal": "",
    "active_mode": "consulting",
    "active_turn_id": "",
    "related_ref_ids": {},
    "updated_at": "",
}



REQUEST_REWIND_FIELDS = ('goal','stage','data_state','last_recommended_paths','analysis_spec')

BUSINESS_REWIND_FIELDS = (
    'continuation_refs', 'business_changes', 'source_binding',
    'source_data_identities', 'business_scope', 'lifecycle_status', 'retired_by',
)


class AnalysisStateRestoreError(ValueError):
    """An existing original cannot become a new empty execution state."""
    code='analysis_state_original'
    public_reason='会话分析状态无法核定，原文件与对话仍保留；请新建会话继续分析。'

    def __init__(self):
        super().__init__(self.public_reason)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _normalize_active_scope(value: Any) -> dict[str, Any]:
    source = value if isinstance(value, dict) else {}
    scope = {
        "active_dataset": "",
        "active_route": "",
        "active_goal": "",
        "active_mode": "consulting",
        "active_turn_id": "",
        "related_ref_ids": {},
        "updated_at": "",
    }
    for key in ("active_dataset", "active_route", "active_goal", "active_turn_id", "updated_at"):
        item = source.get(key)
        if isinstance(item, str):
            scope[key] = item
    mode = source.get("active_mode")
    if mode in ACTIVE_MODES:
        scope["active_mode"] = mode
    related_ref_ids = source.get("related_ref_ids")
    if isinstance(related_ref_ids, dict):
        scope["related_ref_ids"] = {
            key: [item for item in value if isinstance(item, str) and item]
            for key, value in related_ref_ids.items()
            if isinstance(key, str) and isinstance(value, list)
        }
    return scope


def _dict_list_or_empty(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        return []
    return [dict(item) for item in value]


def _state_path(session_id: str) -> Path:
    if (not isinstance(session_id,str) or not session_id or session_id in {'.','..'}
            or any(c in session_id for c in '/\\:')):
        raise ValueError('Invalid analysis-state session id')
    root=get_config().sessions_resolved.resolve()
    own=(root/session_id).resolve()
    if own==root or own!=root/session_id or not own.is_relative_to(root):
        raise ValueError('Analysis state belongs outside the owning session root')
    path=own/'analysis_state.json'
    if not path.resolve().is_relative_to(own):
        raise ValueError('Analysis-state file escapes its owning session')
    return path




@dataclass
class AnalysisSessionState:
    session_id: str
    project_name: Optional[str] = None
    goal: str = ""
    stage: str = "discover"
    data_state: str = "unknown"
    data_requirements: list[dict[str, Any]] = field(default_factory=list)
    data_pool: list[dict[str, Any]] = field(default_factory=list)
    dataset_bundles: list[dict[str, Any]] = field(default_factory=list)
    file_relationships: list[dict[str, Any]] = field(default_factory=list)
    active_bundle_id: str = ""
    analysis_spec: dict[str, Any] | None = None
    evidence_records: list[dict[str, Any]] = field(default_factory=list)
    tool_receipts: list[dict[str, Any]] = field(default_factory=list)
    insight_records: list[dict[str, Any]] = field(default_factory=list)
    dataset_contracts: list[dict[str, Any]] = field(default_factory=list)
    data_understanding_bundles: list[dict[str, Any]] = field(default_factory=list)
    cleaning_logs: list[dict[str, Any]] = field(default_factory=list)
    preview_digests: list[dict[str, Any]] = field(default_factory=list)
    route_proposals: list[dict[str, Any]] = field(default_factory=list)
    verification_reports: list[dict[str, Any]] = field(default_factory=list)
    accepted_answers: list[dict[str, Any]] = field(default_factory=list)
    workbench_answers: dict[str, Any] = field(default_factory=dict)
    answer_requirements: list[dict[str, Any]] = field(default_factory=list)
    active_business_requirement_id: str = ""
    requirement_revision: int = 0
    hypothesis_sets: list[dict[str, Any]] = field(default_factory=list)
    pending_confirmations: list[dict[str, Any]] = field(default_factory=list)
    last_recommended_paths: list[dict[str, Any]] = field(default_factory=list)
    regression_history: list[dict[str, Any]] = field(default_factory=list)
    active_scope: dict[str, Any] = field(default_factory=lambda: _normalize_active_scope(None))
    updated_at: str = field(default_factory=_now)

    @classmethod
    def from_dict(cls, data: dict[str, Any], session_id: str) -> "AnalysisSessionState":
        if not isinstance(data,dict) or data.get('session_id') not in (None,'',session_id):
            raise ValueError('Stored analysis state does not belong to the requested session')
        stage = data.get("stage") if data.get("stage") in STAGES else "discover"
        data_state = data.get("data_state") if data.get("data_state") in DATA_STATES else "unknown"
        return cls(
            session_id=session_id,
            project_name=data.get("project_name"),
            goal=data.get("goal", ""),
            stage=stage,
            data_state=data_state,
            data_requirements=list(data.get("data_requirements") or []),
            data_pool=list(data.get("data_pool") or []),
            dataset_bundles=list(data.get("dataset_bundles") or []),
            file_relationships=list(data.get("file_relationships") or []),
            active_bundle_id=data.get("active_bundle_id") or "",
            analysis_spec=data.get("analysis_spec"),
            evidence_records=list(data.get("evidence_records") or []),
            tool_receipts=list(data.get("tool_receipts") or []),
            insight_records=list(data.get("insight_records") or []),
            dataset_contracts=list(data.get("dataset_contracts") or []),
            data_understanding_bundles=_dict_list_or_empty(data.get("data_understanding_bundles")),
            cleaning_logs=list(data.get("cleaning_logs") or []),
            preview_digests=list(data.get("preview_digests") or []),
            route_proposals=list(data.get("route_proposals") or []),
            verification_reports=list(data.get("verification_reports") or []),
            accepted_answers=_dict_list_or_empty(data.get("accepted_answers")),
            workbench_answers=data["workbench_answers"] if isinstance(data.get("workbench_answers"), dict) else {},
            answer_requirements=_dict_list_or_empty(data.get("answer_requirements")),
            active_business_requirement_id=str(data.get("active_business_requirement_id") or ""),
            requirement_revision=int(data.get("requirement_revision") or 0),
            hypothesis_sets=list(data.get("hypothesis_sets") or []),
            pending_confirmations=list(data.get("pending_confirmations") or []),
            last_recommended_paths=list(data.get("last_recommended_paths") or []),
            regression_history=list(data.get("regression_history") or []),
            active_scope=_normalize_active_scope(data.get("active_scope")),
            updated_at=data.get("updated_at") or _now(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "project_name": self.project_name,
            "goal": self.goal,
            "stage": self.stage,
            "data_state": self.data_state,
            "data_requirements": self.data_requirements,
            "data_pool": self.data_pool,
            "dataset_bundles": self.dataset_bundles,
            "file_relationships": self.file_relationships,
            "active_bundle_id": self.active_bundle_id,
            "analysis_spec": self.analysis_spec,
            "evidence_records": self.evidence_records,
            "tool_receipts": self.tool_receipts,
            "insight_records": self.insight_records,
            "dataset_contracts": self.dataset_contracts,
            "data_understanding_bundles": self.data_understanding_bundles,
            "cleaning_logs": self.cleaning_logs,
            "preview_digests": self.preview_digests,
            "route_proposals": self.route_proposals,
            "verification_reports": self.verification_reports,
            "accepted_answers": self.accepted_answers,
            "workbench_answers": self.workbench_answers,
            "answer_requirements": self.answer_requirements,
            "active_business_requirement_id": self.active_business_requirement_id,
            "requirement_revision": self.requirement_revision,
            "hypothesis_sets": self.hypothesis_sets,
            "pending_confirmations": self.pending_confirmations,
            "last_recommended_paths": self.last_recommended_paths,
            "regression_history": self.regression_history,
            "active_scope": _normalize_active_scope(self.active_scope),
            "updated_at": self.updated_at,
        }

    def touch(self) -> None:
        self.updated_at = _now()



    def save(self, *, touch: bool = True, archive_current: bool = False) -> Path:
        previous_updated = self.updated_at
        if touch:
            self.touch()
        path = _state_path(self.session_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        from data_agent.utils.atomic_files import write_text_atomic, write_bytes_atomic, unlink_with_rollback
        document = self.to_dict()
        original = None
        archive = None
        archive_created = False
        replacing = False
        try:
            try:original = path.read_bytes()
            except FileNotFoundError:pass
            if original is not None:
                try:stored = json.loads(original)
                except (ValueError,TypeError) as exc:raise AnalysisStateRestoreError() from exc
                if (not isinstance(stored,dict)
                        or stored.get('session_id') not in (None,'',self.session_id)
                        or stored.get('project_name') and stored['project_name']!=document.get('project_name')):
                    raise AnalysisStateRestoreError()
                archive_current = archive_current or bool(stored.keys() - document.keys())
                if archive_current:
                    # Preserve removed/unknown fields as opaque original data.
                    # No archived plan, task or permission is loaded back.
                    import hashlib
                    archive = path.parent / 'archives' / ('analysis-state-' + hashlib.sha256(original).hexdigest() + '.json')
                    if archive.resolve()!=archive or not archive.resolve().is_relative_to(path.parent.resolve()):
                        raise ValueError('Analysis-state original archive is not a canonical file in its owning session')
                    archive.parent.mkdir(parents=True,exist_ok=True)
                    if archive.exists():
                        if archive.read_bytes() != original:
                            raise OSError('Analysis-state original archive identity collision')
                    else:
                        archive_created = True
                        write_bytes_atomic(archive,original)
                        if archive.read_bytes() != original:
                            raise OSError('Analysis-state original archive could not be read back')
            serialized = json.dumps(document, ensure_ascii=False, indent=2)
            replacing = True
            write_text_atomic(path, serialized)
            if path.read_bytes() != serialized.encode('utf-8'):
                raise OSError('Analysis state readback differs from the saved snapshot')
        except BaseException as failure:
            self.updated_at = previous_updated
            rollback_errors = []
            if replacing:
                try:
                    if original is None:unlink_with_rollback(path)
                    else:write_bytes_atomic(path,original)
                except OSError as exc:rollback_errors.append(exc)
            if archive_created:
                try:unlink_with_rollback(archive)
                except OSError as exc:rollback_errors.append(exc)
            if rollback_errors:
                raise RuntimeError('Analysis-state original save rollback incomplete') from failure
            raise
        return path

    def rewind_requests(self, messages, original_messages):
        """Project the retained canonical prefix without replaying tool effects.

        Raw state, receipts, answers and events remain in their original files
        and the existing state archive. Only current ownership is changed here.
        """
        from copy import deepcopy
        from data_agent.agent.publication.facts import load_execution_binding
        from data_agent.agent.publication.contracts import digest, encode, fields, text, ContractError
        from data_agent.agent.operation_contracts import BUSINESS_OPERATIONS, RECORD_OPERATIONS, operation_spec

        kept_sources = {m['request_id'] for m in messages
                        if m.get('role') == 'user' and m.get('request_id')}
        originals = {m['request_id']:m for m in original_messages
                     if m.get('role') == 'user' and m.get('request_id')}
        if len(originals) != sum(m.get('role')=='user' and bool(m.get('request_id')) for m in original_messages):
            raise ContractError('rewind_request_original', '规范请求身份重复，未回退。')
        rows = {row['id']:row for row in self.answer_requirements}
        kept_ids = {row['id'] for row in self.answer_requirements
                    if row.get('source_message_ref') in kept_sources}
        removed_ids = set(rows) - kept_ids
        removed_roots = [row for source in originals for row in self.answer_requirements
                         if row.get('request_root') and row.get('source_message_ref') == source
                         and row['id'] in removed_ids]
        unproved = set()
        for receipt in reversed(self.tool_receipts):
            if receipt.get('request_requirement_id') not in removed_ids or receipt.get('tool_name') not in BUSINESS_OPERATIONS | RECORD_OPERATIONS.keys():
                continue
            binding = load_execution_binding(self, receipt)
            before = binding.get('operation_binding', {})
            if receipt['tool_name'] in RECORD_OPERATIONS:
                from types import SimpleNamespace
                from data_agent.agent.publication.facts import verify_record_request_origin
                context = SimpleNamespace(session_id=self.session_id, analysis_state=self)
                verify_record_request_origin(context,receipt,before)
                projection = before.get('analysis_preimage')
                field = {'record_data_requirement':'data_requirements',
                    'record_analysis_spec':'analysis_spec','record_evidence_record':'evidence_records'}[receipt['tool_name']]
                if projection is None:
                    # The exact saved record can exit current supply, but its
                    # old result cannot prove a predecessor. Keep other records.
                    from data_agent.agent.publication.facts import _load_receipt_result_originals
                    from data_agent.agent.operation_effects import _operation_effect
                    _, _, _, raw, dispatch = _load_receipt_result_originals(
                        session_id=self.session_id, receipt_id=receipt['id'], operation=True, context=context)
                    result = json.loads(raw)
                    from data_agent.tools.result_reference import verify_result_binding, structured_result_digest
                    proof=verify_result_binding(context,receipt,result,receipt['detail_ref']['path'],structured_result_digest(result))
                    _operation_effect(context, receipt, result, proof)
                    record_id = result[RECORD_OPERATIONS[receipt['tool_name']][1]]
                    if field == 'analysis_spec':
                        if self.analysis_spec and self.analysis_spec.get('id') == record_id:
                            self.analysis_spec = None
                    else:
                        collection = getattr(self, field)
                        index = next((i for i in reversed(range(len(collection)))
                                      if collection[i].get('id') == record_id), None)
                        if index is not None:
                            del collection[index]
                    continue
                if projection['field'] != field:
                    raise ContractError('rewind_record_origin', '研究记录前像类型与实际方法不一致。')
                if field == 'analysis_spec':
                    self.analysis_spec = deepcopy(projection['value'])
                else:
                    prefix = getattr(self, field)[:projection['length']]
                    if digest(encode(prefix)) != projection['prefix_sha256']:
                        raise ContractError('rewind_record_origin', '研究记录前缀与原事务不一致。')
                    setattr(self, field, prefix)
                self.goal, self.stage = projection['goal'], projection['stage']
                continue
            preimage = before.get('business_preimage')
            if preimage is None:
                # Old originals prove that a change happened, not its inverse.
                # Never reconstruct a scope from hashes or current results.
                if receipt['tool_name'] in {'withdraw_current_analysis','replace_current_analysis_source'}:
                    unproved.update(kept_ids.intersection(receipt.get('requirement_ids', ())))
                continue
            source = preimage['source_message_ref']
            if (source not in originals or source in kept_sources
                    or before.get('source_message_ref') != source
                    or preimage.get('source_request_sha256') != digest(originals[source]['content'])
                    or before.get('operation') != operation_spec(receipt['tool_name'], receipt['method_parameters'])):
                raise ContractError('rewind_business_origin', '业务前像不属于被删除的准确原请求。')
            request = rows.get(receipt['request_requirement_id'])
            if request is None or request.get('source_message_ref') != source:
                raise ContractError('rewind_business_origin', '业务前像与原回执请求不一致。')
            for saved in preimage['requirements']:
                if saved['id'] not in kept_ids:
                    continue
                target = rows[saved['id']]
                if set(saved['fields']) - set(BUSINESS_REWIND_FIELDS):
                    raise ContractError('rewind_business_origin', '业务前像包含非所属字段。')
                for key in BUSINESS_REWIND_FIELDS:
                    target.pop(key, None)
                target.update(deepcopy(saved['fields']))
            self.active_business_requirement_id = preimage['active_business_requirement_id']
        # Only register_rewrite_style's exact retirement can be reversed:
        # it withdraws a formerly active style when the replacement is saved.
        # Other withdrawals, a different scope, and retained replacements keep
        # their authority. These rows confer presentation, never execution.
        removed_styles = [row for row in self.answer_requirements
            if row['id'] in removed_ids and row.get('presentation_role') == 'style'
            and row.get('presentation_style') and row.get('semantic_kind') == 'presentation'
            and row.get('source_start') == 0
            and row.get('source_end') == len(originals.get(row.get('source_message_ref'), {}).get('content', ''))
            and row.get('original_text') == originals.get(row.get('source_message_ref'), {}).get('content')]
        for row in self.answer_requirements:
            if (row['id'] in kept_ids and row.get('presentation_role') == 'style'
                    and row.get('presentation_style') and row.get('lifecycle_status') == 'withdrawn'
                    and any(row.get('retired_by') == {key:style[key] for key in
                                ('source_message_ref','source_start','source_end')}
                            and row.get('presentation_scope','session') == style.get('presentation_scope','session')
                            and (style.get('presentation_scope','session') == 'session'
                                 or row.get('source_message_ref') == style['source_message_ref'])
                            for style in removed_styles)):
                row['lifecycle_status'] = 'active'
                row.pop('retired_by', None)
        self.answer_requirements = [row for row in self.answer_requirements if row['id'] in kept_ids]
        for row in self.answer_requirements:
            if 'continuation_refs' in row:
                row['continuation_refs'] = [ref for ref in row['continuation_refs']
                                            if ref.get('source_message_ref') in kept_sources]
            if row['id'] in unproved or row.get('business_requirement_id') in unproved or any(change.get('source_message_ref') not in kept_sources
                                           for change in row.get('business_changes', ())):
                row.update(lifecycle_status='retired', retired_by={'reason':'rewind_preimage_unavailable'})
        from data_agent.session.workspace_metadata import workspace_metadata_datasets
        metadata_path = _state_path(self.session_id).parent / 'workspace_meta.json'
        metadata = workspace_metadata_datasets(json.loads(metadata_path.read_bytes())) if metadata_path.exists() else {}
        for row in self.answer_requirements:
            if any(any(metadata.get(name, {}).get('data_identity', {}).get(key) != identity.get(key)
                       for key in ('version_id','fingerprint'))
                   for name, identity in row.get('source_data_identities', {}).items()):
                row.update(lifecycle_status='retired', retired_by={'reason':'rewind_source_unavailable'})
        self.tool_receipts = [r for r in self.tool_receipts if r.get('request_requirement_id') not in removed_ids]
        answer_ids = {m['answer_ref']['answer_id'] for m in messages if m.get('answer_ref')}
        self.accepted_answers = [ref for ref in self.accepted_answers if ref['answer_id'] in answer_ids]
        answer_shas = {ref['sha256'] for ref in self.accepted_answers}
        self.workbench_answers = {key:value for key,value in self.workbench_answers.items() if key in answer_shas}
        # Candidate files are immutable. Read their exact source binding; a
        # removed source cannot remain an active hypothesis-set reference.
        own = _state_path(self.session_id).parent.resolve()
        hypotheses = []
        for ref in self.hypothesis_sets:
            path = Path(ref['artifact_path']).resolve()
            if not path.is_relative_to(own):
                raise ContractError('rewind_hypothesis_origin', '竞争假设原件不属于本会话。')
            raw = path.read_bytes()
            if digest(raw.decode('utf-8')) != ref['sha256']:
                raise ContractError('rewind_hypothesis_origin', '竞争假设原件摘要不符。')
            if json.loads(raw).get('source_message_ref') in kept_sources:
                hypotheses.append(ref)
        self.hypothesis_sets = hypotheses
        active = {r['id'] for r in self.answer_requirements if r.get('lifecycle_status') == 'active'
                  and r.get('request_root') and (r.get('uses_data')
                      or r.get('business_requirement_id') == r['id'])}
        if self.active_business_requirement_id not in active:
            self.active_business_requirement_id = next((r.get('business_requirement_id', r['id'])
                for message in reversed(messages) for r in self.answer_requirements
                if message.get('role') == 'user' and message.get('request_id') == r.get('source_message_ref')
                and r.get('business_requirement_id', r['id']) in active), '')
        from data_agent.agent.confirmation.store import ConfirmationStore
        records = ConfirmationStore(get_config().sessions_resolved, self.session_id).read_only()
        if records.integrity_status != 'ok':
            raise ContractError('rewind_confirmation_original', '确认原件完整性不可核。')
        self.pending_confirmations = [item for item in self.pending_confirmations
            if (record := records.records.get(item.get('confirmation_id', item.get('id')))) is not None
            and record.continuation_context.get('request_id') in kept_sources]
        reference = removed_roots[0].get('projection_before_ref') if removed_roots else None
        if reference is not None:
            fields(reference, {'path','sha256'})
            text(reference['path'], limit=1024)
            own = _state_path(self.session_id).parent.resolve()
            path = (own / reference['path']).resolve()
            if path.parent != own / 'tool_outputs' or not reference['path'].startswith('tool_outputs/') or path.stat().st_size > 8_000_000:
                raise ContractError('rewind_request_original', '请求前像不属于本会话原件。')
            raw = path.read_bytes()
            if digest(raw.decode('utf-8')) != reference['sha256']:
                raise ContractError('rewind_request_original', '请求前像原字节摘要不符。')
            before = json.loads(raw)
            source = removed_roots[0]['source_message_ref']
            if (before.get('session_id') != self.session_id or before.get('source_message_ref') != source
                    or before.get('source_request_sha256') != digest(originals[source]['content'])
                    or set(before.get('projection', {})) != set(REQUEST_REWIND_FIELDS)):
                raise ContractError('rewind_request_original', '请求前像与被删除的规范原文不一致。')
            for key,value in before['projection'].items():
                setattr(self,key,value)
        else:
            # Missing old preimages cannot restore an applied advisory action.
            # Clear that current projection; archived records remain unchanged.
            self.goal, self.stage, self.data_state = '', 'discover', 'unknown'
            self.last_recommended_paths, self.analysis_spec = [], None
        self.active_scope = _normalize_active_scope(None)
        self.requirement_revision += 1

    def add_data_requirement(self, requirement: dict[str, Any]) -> dict[str, Any]:
        item = dict(requirement)
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault("created_at", _now())
        self.data_requirements.append(item)
        self.goal = item.get("goal") or self.goal
        self.stage = "scope"
        return item

    def set_analysis_spec(self, spec: dict[str, Any]) -> dict[str, Any]:
        item = dict(spec)
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault("created_at", _now())
        self.analysis_spec = item
        self.goal = item.get("goal") or self.goal
        self.stage = "plan"
        return item

    def add_evidence_record(self, record: dict[str, Any]) -> dict[str, Any]:
        item = dict(record)
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault("created_at", _now())
        self.evidence_records.append(item)
        self.stage = "execute"
        return item

    def add_tool_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        """Persist one successful tool result as an auditable execution receipt."""
        item = dict(receipt)
        item.setdefault("id", "tr_" + uuid.uuid4().hex[:12])
        item.setdefault("created_at", _now())
        self.tool_receipts.append(item)
        return item

    def upsert_evidence_record(self, record: dict[str, Any]) -> dict[str, Any]:
        item = dict(record)
        item.setdefault("id", uuid.uuid4().hex[:10])
        item_id = item.get("id")
        for index, existing in enumerate(self.evidence_records):
            if existing.get("id") == item_id:
                item.setdefault("created_at", existing.get("created_at") or _now())
                merged = dict(existing)
                merged.update(item)
                self.evidence_records[index] = merged
                self.stage = "execute"
                return merged
        item.setdefault("created_at", _now())
        self.evidence_records.append(item)
        self.stage = "execute"
        return item

    def add_insight_record(self, record: dict[str, Any]) -> dict[str, Any]:
        item = dict(record)
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault("created_at", _now())
        item.setdefault("output_type", "finding")
        self.insight_records.append(item)
        self.stage = "execute"
        return item

    def _upsert_ref(self, collection: list[dict[str, Any]], ref: dict[str, Any]) -> dict[str, Any]:
        item = dict(ref)
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault("created_at", _now())
        item_id = item.get("id")
        if item_id is not None:
            for index, existing in enumerate(collection):
                if existing.get("id") == item_id:
                    collection[index] = item
                    return item
        collection.append(item)
        return item

    def _upsert_ref_by_key(self, collection: list[dict[str, Any]], ref: dict[str, Any], key: str) -> dict[str, Any]:
        item = dict(ref)
        key_value = str(item.get(key) or item.get("id") or "")
        if key_value:
            item[key] = key_value
            item["id"] = key_value
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault(key, item["id"])
        item.setdefault("created_at", _now())
        for index, existing in enumerate(collection):
            if existing.get(key) == item.get(key) or existing.get("id") == item.get("id"):
                merged = dict(existing)
                merged.update(item)
                collection[index] = merged
                return merged
        collection.append(item)
        return item

    def _active_related_refs(self) -> dict[str, list[str]]:
        related = self.active_scope.get("related_ref_ids")
        if not isinstance(related, dict):
            related = {}
        normalized: dict[str, list[str]] = {}
        for key, value in related.items():
            if isinstance(key, str) and isinstance(value, list):
                normalized[key] = [item for item in value if isinstance(item, str) and item]
        self.active_scope["related_ref_ids"] = normalized
        return normalized

    def _add_active_ref(self, key: str, ref_id: str | None) -> None:
        if not isinstance(ref_id, str) or not ref_id:
            return
        related = self._active_related_refs()
        refs = related.setdefault(key, [])
        if ref_id not in refs:
            refs.append(ref_id)

    def set_active_dataset(self, dataset: str, related_ref_id: str | None = None) -> None:
        self.active_scope = _normalize_active_scope(self.active_scope)
        self.active_scope["active_dataset"] = dataset
        self.active_scope["active_route"] = ""
        self.active_scope["active_mode"] = "data_loaded"
        self.active_scope["updated_at"] = _now()
        self._add_active_ref("dataset_contracts", related_ref_id)

    def set_active_route(
        self,
        route: str,
        goal: str = "",
        dataset: str = "",
        related_ref_id: str | None = None,
    ) -> None:
        self.active_scope = _normalize_active_scope(self.active_scope)
        if dataset:
            self.active_scope["active_dataset"] = dataset
        self.active_scope["active_route"] = route
        self.active_scope["active_goal"] = goal
        self.active_scope["active_mode"] = "analysis"
        self.active_scope["updated_at"] = _now()
        self._add_active_ref("route_proposals", related_ref_id)

    def set_consulting_mode(self, goal: str = "") -> None:
        self.active_scope = _normalize_active_scope(self.active_scope)
        self.active_scope["active_route"] = ""
        self.active_scope["active_goal"] = goal
        self.active_scope["active_mode"] = "consulting"
        self.active_scope["updated_at"] = _now()

    def add_dataset_contract_ref(self, ref: dict[str, Any]) -> dict[str, Any]:
        self.data_state = "data_loaded"
        item = self._upsert_ref(self.dataset_contracts, ref)
        dataset = item.get("dataset")
        if isinstance(dataset, str) and dataset:
            self.set_active_dataset(dataset, related_ref_id=item.get("id"))
        return item

    def add_data_understanding_bundle_ref(self, ref: dict[str, Any]) -> dict[str, Any]:
        item = dict(ref)
        item_id = item.get("id")
        if isinstance(item_id, str) and item_id:
            for index, existing in enumerate(self.data_understanding_bundles):
                if existing.get("id") == item_id:
                    existing_fingerprint = existing.get("data_fingerprint")
                    incoming_fingerprint = item.get("data_fingerprint")
                    if not (
                        isinstance(existing_fingerprint, str)
                        and existing_fingerprint.strip()
                        and isinstance(incoming_fingerprint, str)
                        and incoming_fingerprint.strip()
                    ):
                        raise ValueError(
                            f"Data understanding bundle {item_id!r} requires a non-empty string data_fingerprint on both records."
                        )
                    if existing_fingerprint != incoming_fingerprint:
                        raise ValueError(
                            f"Data understanding bundle {item_id!r} has a different data_fingerprint."
                        )
                    merged = dict(existing)
                    merged.update(item)
                    merged.setdefault("created_at", existing.get("created_at") or _now())
                    self.data_understanding_bundles[index] = merged
                    item = merged
                    break
            else:
                item.setdefault("created_at", _now())
                self.data_understanding_bundles.append(item)
        else:
            item = self._upsert_ref(self.data_understanding_bundles, item)

        self.data_state = "data_loaded"
        dataset = item.get("dataset")
        if isinstance(dataset, str) and dataset:
            self.set_active_dataset(dataset)
        else:
            self.active_scope = _normalize_active_scope(self.active_scope)
            self.active_scope["active_mode"] = "data_loaded"
            self.active_scope["updated_at"] = _now()
        self._add_active_ref("data_understanding_bundles", item.get("id"))
        return item

    def add_cleaning_log_ref(self, ref: dict[str, Any]) -> dict[str, Any]:
        return self._upsert_ref(self.cleaning_logs, ref)

    def add_preview_digest_ref(self, ref: dict[str, Any]) -> dict[str, Any]:
        return self._upsert_ref(self.preview_digests, ref)

    def add_data_pool_file(self, ref: dict[str, Any]) -> dict[str, Any]:
        item = self._upsert_ref_by_key(self.data_pool, ref, "file_id")
        item.setdefault("status", "available")
        return item

    def set_active_bundle(self, bundle: dict[str, Any]) -> dict[str, Any]:
        item = self._upsert_ref_by_key(self.dataset_bundles, bundle, "bundle_id")
        bundle_id = str(item.get("bundle_id") or item.get("id") or "")
        item["bundle_id"] = bundle_id
        self.active_bundle_id = bundle_id
        # Inventory membership is metadata, never a source selector. Current
        # business/source owners retain their independently established scope.
        self._add_active_ref('dataset_bundles',bundle_id)
        return item

    def active_bundle(self) -> dict[str, Any] | None:
        for bundle in self.dataset_bundles:
            if bundle.get("bundle_id") == self.active_bundle_id or bundle.get("id") == self.active_bundle_id:
                return bundle
        return None


    def add_route_proposal_ref(self, ref: dict[str, Any]) -> dict[str, Any]:
        return self._upsert_ref(self.route_proposals, ref)

    def add_verification_report_ref(self, ref: dict[str, Any]) -> dict[str, Any]:
        return self._upsert_ref(self.verification_reports, ref)

    def add_hypothesis_set_ref(self, ref: dict[str, Any]) -> dict[str, Any]:
        return self._upsert_ref(self.hypothesis_sets, ref)

    def add_confirmation(self, confirmation: dict[str, Any]) -> dict[str, Any]:
        item = dict(confirmation)
        item.setdefault("id", uuid.uuid4().hex[:10])
        item.setdefault("created_at", _now())
        item.setdefault("status", "pending")
        self.pending_confirmations.append(item)
        return item

    def resolve_confirmation(self, confirmation_id: str, answer: str) -> dict[str, Any] | None:
        for item in self.pending_confirmations:
            if item.get("id") == confirmation_id or item.get("suspension_id") == confirmation_id:
                item["status"] = "resolved"
                item["answer"] = answer
                item["resolved_at"] = _now()
                self.apply_state_updates(item.get("state_updates"), answer=answer)
                return item
        return None

    def apply_state_updates(self, updates: Any, answer: Any = None) -> None:
        if isinstance(updates, str) and updates.strip():
            try:
                updates = json.loads(updates)
            except json.JSONDecodeError:
                return
        if not isinstance(updates, dict):
            return
        for key in ("goal", "stage", "data_state", "last_recommended_paths"):
            if key in updates:
                value = updates[key]
                if key == "stage" and value not in STAGES:
                    continue
                if key == "data_state" and value not in DATA_STATES:
                    continue
                setattr(self, key, value)
        if "analysis_spec" in updates and isinstance(updates["analysis_spec"], dict):
            self.analysis_spec = updates["analysis_spec"]


def load_analysis_state(session_id: str, project_name: Optional[str] = None) -> AnalysisSessionState:
    path=_state_path(session_id)
    try:
        raw=path.read_bytes()
    except FileNotFoundError:
        state=AnalysisSessionState(session_id=session_id)
    except OSError as exc:
        raise AnalysisStateRestoreError() from exc
    else:
        try:
            state=AnalysisSessionState.from_dict(json.loads(raw),session_id)
        except (ValueError,TypeError,KeyError,AttributeError) as exc:
            raise AnalysisStateRestoreError() from exc
    if project_name and state.project_name and state.project_name != project_name:
        raise AnalysisStateRestoreError()
    if project_name and state.project_name != project_name:
        state.project_name=project_name
    return state


def reset_analysis_state(session_id: str, project_name: Optional[str] = None) -> AnalysisSessionState:
    if project_name is None:
        project_name=load_analysis_state(session_id).project_name
    state = AnalysisSessionState(session_id=session_id, project_name=project_name)
    state.save(archive_current=True)
    return state


def current_analysis_state() -> AnalysisSessionState | None:
    try:
        from data_agent.agent.context import get_current_context
        ctx = get_current_context()
        if ctx is None:
            return None
        if getattr(ctx, "analysis_state", None) is None:
            ctx.analysis_state = load_analysis_state(ctx.session_id, ctx.project_name)
        return ctx.analysis_state
    except Exception:
        return None


def _compact_trust_refs(items: Any, fields: tuple[str, ...], limit: int = 3) -> list[str]:
    if not isinstance(items, list):
        return []
    lines: list[str] = []
    for index, item in enumerate([i for i in items if isinstance(i, dict)][-limit:], 1):
        parts = []
        for field_name in fields:
            value = item.get(field_name)
            if not isinstance(value, (str, int, float, bool)):
                continue
            if isinstance(value, str) and not value:
                continue
            parts.append(f"{field_name}={value}")
        if parts:
            lines.append(f"{index}. " + ", ".join(parts))
    return lines


def analysis_state_summary(state: AnalysisSessionState | None) -> str:
    if state is None:
        return ""
    from data_agent.agent.confirmation_policy import is_actionable_pending_confirmation

    pending = [
        item for item in state.pending_confirmations
        if is_actionable_pending_confirmation(item)
    ]
    active_scope = _normalize_active_scope(state.active_scope)
    lines = [
        f"- session_id: {state.session_id}",
        f"- project_name: {state.project_name or '-'}",
        f"- goal: {state.goal or '-'}",
        f"- stage: {state.stage}",
        f"- data_state: {state.data_state}",
        (
            f"- active_scope: mode={active_scope.get('active_mode') or '-'}, "
            f"dataset={active_scope.get('active_dataset') or '-'}, "
            f"route={active_scope.get('active_route') or '-'}"
        ),
        f"- data_requirements: {len(state.data_requirements)}",
        f"- has_analysis_spec: {bool(state.analysis_spec)}",
        f"- evidence_records: {len(state.evidence_records)}",
        f"- insight_records: {len(state.insight_records)}",
        f"- dataset_contracts: {len(state.dataset_contracts)}",
        f"- data_understanding_bundles: {len(state.data_understanding_bundles)}",
        f"- cleaning_logs: {len(state.cleaning_logs)}",
        f"- preview_digests: {len(state.preview_digests)}",
        f"- route_proposals: {len(state.route_proposals)}",
        f"- verification_reports: {len(state.verification_reports)}",
        f"- accepted_answers: {len(state.accepted_answers)}",
        f"- hypothesis_sets: {len(state.hypothesis_sets)}",
        f"- pending_confirmations: {len(pending)}",
    ]
    contract_refs = _compact_trust_refs(
        state.dataset_contracts,
        ("id", "dataset", "quality_status"),
    )
    if contract_refs:
        lines.append("- recent_dataset_contracts:\n  " + "\n  ".join(contract_refs))
    route_refs = _compact_trust_refs(
        state.route_proposals,
        ("id", "direction", "budget_level"),
    )
    if route_refs:
        lines.append("- recent_route_proposals:\n  " + "\n  ".join(route_refs))
    verification_refs = _compact_trust_refs(
        state.verification_reports,
        ("id", "overall_status"),
    )
    if verification_refs:
        lines.append("- recent_verification_reports:\n  " + "\n  ".join(verification_refs))
    hypothesis_refs = _compact_trust_refs(
        state.hypothesis_sets,
        ("id", "dataset", "route", "count"),
    )
    if hypothesis_refs:
        lines.append("- recent_hypothesis_sets:\n  " + "\n  ".join(hypothesis_refs))
    if state.last_recommended_paths:
        paths = []
        for i, path in enumerate(state.last_recommended_paths[:3], 1):
            if isinstance(path, dict):
                paths.append(f"{i}. {path.get('title') or path.get('name') or path.get('goal') or path}")
            else:
                paths.append(f"{i}. {path}")
        lines.append("- last_recommended_paths:\n  " + "\n  ".join(paths))
    if state.regression_history:
        last = state.regression_history[-1]
        lines.append(f"- last_regression: {last.get('from_stage')} → {last.get('to_stage')} ({last.get('reason')})")
    return "\n".join(lines)
