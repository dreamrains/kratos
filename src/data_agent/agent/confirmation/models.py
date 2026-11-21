"""Immutable contracts for the confirmation runtime."""

from __future__ import annotations
from typing import Any

from dataclasses import dataclass, field, fields
from enum import Enum
from types import MappingProxyType
from typing import Mapping


class ConfirmationContractError(ValueError):
    """Raised when a confirmation contract is incomplete or unsafe."""


class ConfirmationStatus(str, Enum):
    PENDING = "pending"
    SUSPENDED = "suspended"
    RESPONSE_RECEIVED = "response_received"
    APPLYING = "applying"
    RESOLVED = "resolved"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    FAILED = "failed"


class AnswerMode(str, Enum):
    SINGLE_SELECT = "single_select"
    MULTI_SELECT = "multi_select"
    FREE_TEXT = "free_text"


# Resolution actions whose answer is only recorded (not used to drive agent
# state). These accept a custom free-text answer even in SINGLE_SELECT mode,
# mirroring the CLI ask_user_question "或直接输入回答" affordance and the web
# card's "或输入你的回答..." input. State-driving actions
# (set_analysis_stage) must stay strict because their
# action keys off a specific option value. Safe by default: any action not
# listed here keeps requiring an exact option match.
FREE_TEXT_ANSWER_ACTIONS = frozenset({"record_confirmation_answer"})


def record_only_accepts_free_text(record: Any) -> bool:
    """Discussion records accept text; an object relation requires its option."""
    return (record.resolution_action in FREE_TEXT_ANSWER_ACTIONS
            and record.spec_version not in {"upload_object_binding.v1", "rewrite_answer_choice.v1"})


def _required_text(value: Any, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ConfirmationContractError(f"{field_name} is required")
    return text


def _tuple_of_text(values: Any, field_name: str) -> tuple[str, ...]:
    result = tuple(str(value).strip() for value in (values or ()) if str(value).strip())
    if not result:
        raise ConfirmationContractError(f"{field_name} is required")
    if len(set(result)) != len(result):
        raise ConfirmationContractError(f"{field_name} values must be unique")
    return result


def _mapping(value: Any) -> Mapping[str, Any]:
    if value is None:
        return MappingProxyType({})
    if not isinstance(value, Mapping):
        raise ConfirmationContractError("resolution_params must be an object")
    return MappingProxyType(dict(value))


def _known_fields(cls, payload: Mapping[str, Any]) -> dict[str, Any]:
    names = {item.name for item in fields(cls)}
    return {key: value for key, value in payload.items() if key in names}


@dataclass(frozen=True)
class ConfirmationOption:
    label: str
    value: str
    description: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "label", _required_text(self.label, "option label"))
        object.__setattr__(self, "value", _required_text(self.value, "option value"))
        object.__setattr__(self, "description", str(self.description or "").strip())

    def to_dict(self) -> dict[str, str]:
        return {
            "label": self.label,
            "value": self.value,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ConfirmationOption":
        return cls(
            label=payload.get("label", ""),
            value=payload.get("value", ""),
            description=payload.get("description", ""),
        )


@dataclass(frozen=True)
class QuestionCandidate:
    """A producer proposal that policy may accept, reuse, or downgrade."""

    confirmation_id: str
    session_id: str
    turn_id: str
    decision_key: str
    source: str
    operation: str
    question: str
    decision_impact: str
    answer_mode: AnswerMode
    options: tuple[ConfirmationOption, ...]
    blocking_surfaces: tuple[str, ...]
    skippable: bool
    resolution_action: str
    resolution_params: Mapping[str, Any] = field(default_factory=dict)
    continuation_context: Mapping[str, Any] = field(default_factory=dict)
    data_version: str = ""
    spec_version: str = ""
    safe_default: str = ""

    def __post_init__(self) -> None:
        for name in (
            "confirmation_id",
            "session_id",
            "turn_id",
            "decision_key",
            "source",
            "question",
            "decision_impact",
        ):
            object.__setattr__(self, name, _required_text(getattr(self, name), name))
        mode = self.answer_mode
        if not isinstance(mode, AnswerMode):
            mode = AnswerMode(mode)
        object.__setattr__(self, "answer_mode", mode)
        options = tuple(self.options or ())
        if any(not isinstance(option, ConfirmationOption) for option in options):
            raise ConfirmationContractError("options must contain ConfirmationOption values")
        object.__setattr__(self, "options", options)
        object.__setattr__(
            self,
            "blocking_surfaces",
            tuple(str(value).strip() for value in (self.blocking_surfaces or ()) if str(value).strip()),
        )
        object.__setattr__(self, "operation", str(self.operation or "").strip())
        object.__setattr__(self, "resolution_action", str(self.resolution_action or "").strip())
        object.__setattr__(self, "resolution_params", _mapping(self.resolution_params))
        object.__setattr__(self, "continuation_context", _mapping(self.continuation_context))
        object.__setattr__(self, "data_version", str(self.data_version or "").strip())
        object.__setattr__(self, "spec_version", str(self.spec_version or "").strip())
        object.__setattr__(self, "safe_default", str(self.safe_default or "").strip())


@dataclass(frozen=True)
class ConfirmationRequest:
    confirmation_id: str
    session_id: str
    turn_id: str
    decision_key: str
    source: str
    operation: str
    question: str
    decision_impact: str
    answer_mode: AnswerMode
    options: tuple[ConfirmationOption, ...]
    blocking_surfaces: tuple[str, ...]
    skippable: bool
    resolution_action: str
    resolution_params: Mapping[str, Any] = field(default_factory=dict)
    continuation_context: Mapping[str, Any] = field(default_factory=dict)
    data_version: str = ""
    spec_version: str = ""
    safe_default: str = ""

    def __post_init__(self) -> None:
        for name in (
            "confirmation_id",
            "session_id",
            "turn_id",
            "decision_key",
            "source",
            "question",
            "decision_impact",
            "resolution_action",
        ):
            object.__setattr__(self, name, _required_text(getattr(self, name), name))
        object.__setattr__(self, "operation", str(self.operation or "").strip())
        mode = self.answer_mode
        if not isinstance(mode, AnswerMode):
            mode = AnswerMode(mode)
        object.__setattr__(self, "answer_mode", mode)
        options = tuple(self.options or ())
        if any(not isinstance(option, ConfirmationOption) for option in options):
            raise ConfirmationContractError("options must contain ConfirmationOption values")
        option_values = [option.value for option in options]
        if len(set(option_values)) != len(option_values):
            raise ConfirmationContractError("option values must be unique")
        if mode in {AnswerMode.SINGLE_SELECT, AnswerMode.MULTI_SELECT} and not options:
            raise ConfirmationContractError("select answer modes require options")
        if mode == AnswerMode.FREE_TEXT and options:
            raise ConfirmationContractError("free_text answer mode cannot define options")
        object.__setattr__(self, "options", options)
        object.__setattr__(
            self,
            "blocking_surfaces",
            _tuple_of_text(self.blocking_surfaces, "blocking_surfaces"),
        )
        object.__setattr__(self, "resolution_params", _mapping(self.resolution_params))
        object.__setattr__(self, "continuation_context", _mapping(self.continuation_context))
        object.__setattr__(self, "data_version", str(self.data_version or "").strip())
        object.__setattr__(self, "spec_version", str(self.spec_version or "").strip())
        object.__setattr__(self, "safe_default", str(self.safe_default or "").strip())

    def to_dict(self) -> dict[str, Any]:
        return {
            "confirmation_id": self.confirmation_id,
            "session_id": self.session_id,
            "turn_id": self.turn_id,
            "decision_key": self.decision_key,
            "source": self.source,
            "operation": self.operation,
            "question": self.question,
            "decision_impact": self.decision_impact,
            "answer_mode": self.answer_mode.value,
            "options": [option.to_dict() for option in self.options],
            "blocking_surfaces": list(self.blocking_surfaces),
            "skippable": self.skippable,
            "resolution_action": self.resolution_action,
            "resolution_params": dict(self.resolution_params),
            **({"continuation_context":dict(self.continuation_context)} if self.continuation_context else {}),
            "data_version": self.data_version,
            "spec_version": self.spec_version,
            "safe_default": self.safe_default,
        }

    @classmethod
    def from_candidate(cls, candidate: QuestionCandidate) -> "ConfirmationRequest":
        return cls(
            confirmation_id=candidate.confirmation_id,
            session_id=candidate.session_id,
            turn_id=candidate.turn_id,
            decision_key=candidate.decision_key,
            source=candidate.source,
            operation=candidate.operation,
            question=candidate.question,
            decision_impact=candidate.decision_impact,
            answer_mode=candidate.answer_mode,
            options=candidate.options,
            blocking_surfaces=candidate.blocking_surfaces,
            skippable=candidate.skippable,
            resolution_action=candidate.resolution_action,
            resolution_params=candidate.resolution_params,
            continuation_context=candidate.continuation_context,
            data_version=candidate.data_version,
            spec_version=candidate.spec_version,
            safe_default=candidate.safe_default,
        )

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ConfirmationRequest":
        values = _known_fields(cls, payload)
        values["answer_mode"] = AnswerMode(values.get("answer_mode", ""))
        values["options"] = tuple(
            ConfirmationOption.from_dict(option)
            for option in values.get("options", ())
        )
        values["blocking_surfaces"] = tuple(values.get("blocking_surfaces", ()))
        return cls(**values)


@dataclass(frozen=True)
class ConfirmationRecord(ConfirmationRequest):
    status: ConfirmationStatus = ConfirmationStatus.PENDING
    version: int = 1
    created_at: str = ""
    updated_at: str = ""
    suspension_id: str = ""
    response: Any = None
    response_id: str = ""
    failure_reason: str = ""

    def __post_init__(self) -> None:
        super().__post_init__()
        status = self.status
        if not isinstance(status, ConfirmationStatus):
            status = ConfirmationStatus(status)
        object.__setattr__(self, "status", status)
        if int(self.version) < 1:
            raise ConfirmationContractError("version must be at least 1")
        object.__setattr__(self, "version", int(self.version))
        object.__setattr__(self, "created_at", _required_text(self.created_at, "created_at"))
        object.__setattr__(self, "updated_at", _required_text(self.updated_at, "updated_at"))
        object.__setattr__(self, "suspension_id", str(self.suspension_id or "").strip())
        object.__setattr__(self, "response_id", str(self.response_id or "").strip())
        object.__setattr__(self, "failure_reason", str(self.failure_reason or "").strip())

    @classmethod
    def from_request(cls, request: ConfirmationRequest, *, now: str) -> "ConfirmationRecord":
        request_values = {
            item.name: getattr(request, item.name)
            for item in fields(ConfirmationRequest)
        }
        return cls(
            **request_values,
            status=ConfirmationStatus.PENDING,
            version=1,
            created_at=now,
            updated_at=now,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload.update({
            "status": self.status.value,
            "version": self.version,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "suspension_id": self.suspension_id,
            "response": self.response,
            "response_id": self.response_id,
            "failure_reason": self.failure_reason,
        })
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ConfirmationRecord":
        values = _known_fields(cls, payload)
        values["answer_mode"] = AnswerMode(values.get("answer_mode", ""))
        values["status"] = ConfirmationStatus(values.get("status", ""))
        values["options"] = tuple(
            ConfirmationOption.from_dict(option)
            for option in values.get("options", ())
        )
        values["blocking_surfaces"] = tuple(values.get("blocking_surfaces", ()))
        return cls(**values)


@dataclass(frozen=True)
class ConfirmationEvent:
    event_id: str
    confirmation_id: str
    session_id: str
    event_type: str
    version: int
    occurred_at: str
    record: ConfirmationRecord

    def __post_init__(self) -> None:
        for name in ("event_id", "confirmation_id", "session_id", "event_type", "occurred_at"):
            object.__setattr__(self, name, _required_text(getattr(self, name), name))
        if self.record.confirmation_id != self.confirmation_id:
            raise ConfirmationContractError("event confirmation_id must match record")
        if self.record.session_id != self.session_id:
            raise ConfirmationContractError("event session_id must match record")
        if int(self.version) != self.record.version:
            raise ConfirmationContractError("event version must match record")
        object.__setattr__(self, "version", int(self.version))

    @classmethod
    def requested(cls, record: ConfirmationRecord, *, event_id: str) -> "ConfirmationEvent":
        return cls(
            event_id=event_id,
            confirmation_id=record.confirmation_id,
            session_id=record.session_id,
            event_type="requested",
            version=record.version,
            occurred_at=record.updated_at,
            record=record,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "confirmation_id": self.confirmation_id,
            "session_id": self.session_id,
            "event_type": self.event_type,
            "version": self.version,
            "occurred_at": self.occurred_at,
            "record": self.record.to_dict(),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ConfirmationEvent":
        values = _known_fields(cls, payload)
        values["record"] = ConfirmationRecord.from_dict(values["record"])
        return cls(**values)


from dataclasses import dataclass

@dataclass
class SuspendedForConfirmation:
    """Agent paused at ask_user_question; awaiting user response."""
    suspension_id: str
    question: str
    options: list[dict]
    context: str
    snapshot: dict  # serialized messages
    confirmation_id: str = ""
    version: int = 1
    multi_select: bool = False
    allow_free_text: bool = True
    confirmation_type: str = ""
    blocking_reason: str = ""
    state_updates: str = ""
    related_task_id: int = 0
    related_spec_id: str = ""

class UserConfirmationRequired(Exception):
    """Raised by ask_user_question in non-CLI mode to trigger suspension."""
    def __init__(
        self,
        question: str,
        options: list[dict],
        context: str = "",
        multi_select: bool = False,
        confirmation_type: str = "",
        blocking_reason: str = "",
        state_updates: str = "",
        related_task_id: int = 0,
        related_spec_id: str = "",
        decision_context: dict | None = None,
        measurement_mapping: dict | str = "",
        reuse_decision_id: str = "",
        necessary_scope: dict | str = "",
        upload_object_binding: str = "",
    ):
        self.reuse_decision_id = reuse_decision_id
        self.question = question
        self.options = options
        self.context = context
        self.multi_select = multi_select
        self.confirmation_type = confirmation_type
        self.blocking_reason = blocking_reason
        self.state_updates = state_updates
        self.related_task_id = related_task_id
        self.related_spec_id = related_spec_id
        # IC1：直接询问携带结构化决策上下文（decision_kind/missing_value/
        # affected_operations/scope_data_version），模型自报字段仍经宿主校验。
        self.decision_context = dict(decision_context or {})
        from copy import deepcopy
        self.measurement_mapping = deepcopy(measurement_mapping) if isinstance(measurement_mapping,dict) else str(measurement_mapping or "")
        self.necessary_scope = deepcopy(necessary_scope)
        self.upload_object_binding = upload_object_binding
        super().__init__(question)


def confirmation_record_belongs_to_request(record, *, session_id, root, associated, sources):
    """Read original card membership independently of the current task cursor."""
    if record.session_id != session_id:
        return False
    continuation = record.continuation_context
    if record.source == 'rewrite_answer_choice.v1':
        choice = record.resolution_params.get('rewrite_choice', {})
        return (root['id'] in continuation.get('requirement_ids', ())
                and root['source_message_ref'] == continuation.get('request_id') == choice.get('request_id'))
    binding = record.resolution_params.get('host_binding', {})
    original_ids = set(continuation.get('requirement_ids', []))
    if binding.get('status') == 'request_only':
        return (root['id'] in original_ids and binding.get('session_id') == session_id
                and binding.get('request_id') == continuation.get('turn_id'))
    original_ids.update(r['id'] for r in binding.get('requirements', []))
    mapping = record.resolution_params.get('measurement_mapping', {})
    return bool(associated.intersection(original_ids)
                or (record.source == 'host_measurement_mapping.v1'
                    and mapping.get('source_message_ref') in sources))

def confirmation_reference(record):
    """Exact durable response identity shared by publication and replay."""

    if record is None or not record.response_id or record.status not in {
            ConfirmationStatus.RESOLVED, ConfirmationStatus.SKIPPED, ConfirmationStatus.CANCELLED}:
        return None
    return dict({key: getattr(record, key) for key in ('confirmation_id', 'response_id',
        'session_id', 'decision_key', 'data_version', 'spec_version', 'response', 'status')},
        record_version=record.version)


import json

def normalize_confirmation_answer(record: ConfirmationRecord, answer: Any) -> Any:
    if record.resolution_params.get("question_bindings"):
        return normalize_question_answers(record, answer)
    values = {option.value for option in record.options}
    if record.answer_mode == AnswerMode.SINGLE_SELECT:
        if isinstance(answer, str) and answer in values:
            return answer
        # Record-only confirmations (e.g. ask_user_question) accept a custom
        # free-text answer, matching the CLI / web "type your own answer"
        # affordance. State-driving actions stay strict (see
        # FREE_TEXT_ANSWER_ACTIONS).
        if (
            record_only_accepts_free_text(record)
            and isinstance(answer, str)
            and answer.strip()
        ):
            return answer.strip()
        raise ConfirmationAnswerError("answer must match one available option")
    if record.answer_mode == AnswerMode.MULTI_SELECT:
        if not isinstance(answer, (list, tuple)) or not answer:
            raise ConfirmationAnswerError("answer must select one or more options")
        normalized = [str(value).strip() for value in answer if str(value).strip()]
        if not normalized:
            raise ConfirmationAnswerError("answer must select one or more options")
        if len(set(normalized)) != len(normalized):
            raise ConfirmationAnswerError("answer contains duplicate options")
        # Record-only confirmations accept free-text entries alongside
        # option values (parity with single-select + CLI). State-driving
        # actions stay strict because they key off specific option values.
        if (
            not record_only_accepts_free_text(record)
            and any(value not in values for value in normalized)
        ):
            raise ConfirmationAnswerError("answer contains invalid options")
        return normalized
    if not isinstance(answer, str) or not answer.strip():
        raise ConfirmationAnswerError("answer must contain text")
    return answer.strip()

def normalize_question_answers(record, answer):
    try:
        supplied = json.loads(answer) if isinstance(answer, str) else answer
    except ValueError as exc:
        raise ConfirmationAnswerError("multi-question answer must be JSON") from exc
    bindings = record.resolution_params["question_bindings"]
    pending = [b for b in bindings if b["disposition"] == "confirmation"]
    if not isinstance(supplied, list) or len(supplied) != len(pending):
        raise ConfirmationAnswerError("answer must cover each displayed question exactly once")
    answers = {}
    for binding, item in zip(pending, supplied):
        payload = binding["request"]
        if (not isinstance(item, dict) or item.get("question_id") != binding["question_id"]
                or item.get("question") != payload["question"]
                or type(item.get("is_free_input")) is not bool
                or "answer" not in item):
            raise ConfirmationAnswerError("answer question identity or shape does not match")
        raw = item["answer"]; free = item["is_free_input"]
        status = raw if not free and isinstance(raw, str) and raw in {"skipped", "cancelled"} else "resolved"
        if status != "resolved":
            if not record.skippable:
                raise ConfirmationAnswerError("question cannot be skipped")
            normalized = raw
        else:
            request = ConfirmationRequest.from_dict(payload)
            child = ConfirmationRecord.from_request(request, now=record.updated_at)
            options = {o.value for o in request.options}
            if not free and options:
                valid = (isinstance(raw, str) and raw in options if request.answer_mode == AnswerMode.SINGLE_SELECT
                         else isinstance(raw, list) and bool(raw) and all(isinstance(v,str) and v in options for v in raw))
                if not valid:
                    raise ConfirmationAnswerError("selected answer must match the question options")
            if free and child.answer_mode == AnswerMode.MULTI_SELECT and isinstance(raw,str):
                raw = [raw]
            normalized = normalize_confirmation_answer(child, raw)
        answers[binding["question_id"]] = dict(question_id=binding["question_id"],
            question=payload["question"], answer=normalized, is_free_input=free, status=status,
            **{key:payload[key] for key in ("decision_key","data_version","spec_version")})
    result = []
    for binding in bindings:
        qid = binding["question_id"]; payload = binding["request"]
        result.append(answers[qid] if qid in answers else dict(question_id=qid,
            question=payload["question"], answer=binding.get("answer"), is_free_input=False,
            status=binding["disposition"],
            **{key:payload[key] for key in ("decision_key","data_version","spec_version")}))
    return json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class ConfirmationAnswerError(ValueError):
    """Raised when an answer does not satisfy the request contract."""



def confirmation_response_origin(raw, loaded, *, root, associated, sources, answer):
    """Recognize a stored resume message through the card and the actual AA."""
    import ast
    import re

    if loaded.integrity_status != 'ok' or not isinstance(raw, str):
        return None
    header = re.match(r'<confirmation_response confirmation_id="([^"\r\n]+)" '
                      r'suspension_id="\1" version="([1-9][0-9]{0,17})">\n', raw)
    if header is not None:
        version = int(header.group(2))
    else:
        # The native CLI writer stores the same durable card without an inline
        # version. The exact version then comes from the AA's Store reference.
        header = re.match(r'<confirmation_response suspension_id="([^"\r\n]+)">\n', raw)
        if header is None:
            return None
        version = None
    card_id = header.group(1)
    record = loaded.records.get(card_id)
    ref = confirmation_reference(record)
    if (ref is None
            or not confirmation_record_belongs_to_request(record, session_id=answer['session_id'],
                root=root, associated=associated, sources=sources)
            or record.continuation_context.get('turn_id', record.turn_id) != answer['turn_id']):
        return None
    refs = [ref for ref in answer['source_snapshot'].get('confirmation_refs', [])
            if ref.get('confirmation_id') == card_id]
    if refs != [ref]:
        return None
    if version is not None and version != record.version:
        # Earlier wrappers can name the persisted open checkpoint. Require the
        # last actual open event preceding this exact terminal record.
        open_versions = [event.version for event in (loaded.events_by_id or {}).values()
            if event.confirmation_id == card_id and event.version < record.version
            and event.record.status in {ConfirmationStatus.PENDING, ConfirmationStatus.SUSPENDED}]
        if not open_versions or version != max(open_versions):
            return None
    prefix = f'Question: {record.question}\nUser answered: '
    suffix = '\n</confirmation_response>'
    payload = raw[header.end():]
    if not payload.startswith(prefix) or not payload.endswith(suffix):
        return None
    response = payload[len(prefix):-len(suffix)]
    if record.status in {ConfirmationStatus.SKIPPED, ConfirmationStatus.CANCELLED}:
        return card_id if response.strip().lower() == record.response else None
    if record.resolution_params.get('question_bindings'):
        return card_id if response == record.response else None
    if record.answer_mode == AnswerMode.MULTI_SELECT:
        values = [part.strip() for part in response.split(',') if part.strip()]
        if response.lstrip().startswith(('[', '(')):
            try:
                sequence = ast.literal_eval(response)
            except (ValueError, SyntaxError, RecursionError):
                sequence = None
            if isinstance(sequence, (list, tuple)):
                try:
                    if normalize_confirmation_answer(record, sequence) == record.response:
                        return card_id
                except ConfirmationAnswerError:
                    pass
        response = values
    else:
        response = response.strip()
    try:
        return card_id if normalize_confirmation_answer(record, response) == record.response else None
    except ConfirmationAnswerError:
        return None


import json

def measurement_mapping_schema():
    """The same bounded proposal fields consumed by the original mapping owner."""
    text = {'type':'string','minLength':1,'maxLength':120}
    properties = {key:dict(text) for key in ('exact_span','dataset','column','x_column')}
    properties.update(source_message_ref={**text,'pattern':r'^msg_'},
        x_start={'type':'integer'}, x_end={'type':'integer'},
        cost_scopes={'type':'array','minItems':1,'maxItems':4,'items':{
            'type':'array','minItems':1,'maxItems':2,'uniqueItems':True,'items':dict(text)}})
    return {'type':'object','additionalProperties':False,'properties':properties,
        'oneOf':[{'required':list(keys),'not':{'anyOf':[{'required':[key]} for key in excluded]}}
            for keys,excluded in [
                (('exact_span','dataset','column'), ('cost_scopes','x_column','x_start','x_end')),
                (('exact_span','dataset','column','cost_scopes'), ('x_column','x_start','x_end')),
                (('exact_span','dataset','column','x_column','x_start','x_end'), ('cost_scopes',))]]}

def metric_scope_formula_description(formula: dict[str, Any]) -> str:
    """One user-visible arithmetic choice; it claims no causal attribution."""
    quoted = lambda value: json.dumps(value, ensure_ascii=False)
    expression = " - ".join(
        f"SUM({quoted(column)})" for column in
        [formula["effect_column"], *formula["cost_columns"]]
    )
    return (f"按数据集 {quoted(formula['dataset'])}：账面净收益 = {expression}。"
            "所选列的业务对应关系由本次选择确认；文件列名不证明促销因果。")
