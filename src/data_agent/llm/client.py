from __future__ import annotations

import json
import logging
import contextvars
import queue
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Optional

from data_agent.llm.request_policy import RequestPolicy, ONE_SHOT, close_stream

import litellm
from litellm import completion

from data_agent.config import get_config
from data_agent.llm.routing import normalize_model_id


logger = logging.getLogger(__name__)

# Opaque host correlation stays local; it is never a Provider argument or a
# model-generated identifier. A stream owns this binding until it is closed.
_request_frame = contextvars.ContextVar("llm_request_frame", default=None)
_request_purpose = contextvars.ContextVar("llm_request_purpose", default="main")
_request_guard = contextvars.ContextVar("llm_request_guard", default=None)


@contextmanager
def bind_request_purpose(purpose):
    if purpose not in {"main", "publication_review", "context_compaction", "auxiliary"}:
        raise ValueError("Unknown local LLM purpose")
    token = _request_purpose.set(purpose)
    try:
        yield
    finally:
        _request_purpose.reset(token)


@contextmanager
def bind_request_frame(frame):
    token = _request_frame.set(frame)
    try:
        yield
    finally:
        _request_frame.reset(token)


@contextmanager
def bind_request_guard(guard):
    token = _request_guard.set(guard)
    try:
        yield
    finally:
        _request_guard.reset(token)


class HardRequestTimeout(TimeoutError):
    """Host wall-clock deadline; intentionally not retryable while work may still be in flight."""


class AuxiliaryRequestError(RuntimeError):
    """A managed auxiliary request failed; stop its owning user turn."""


class DuplicateToolArgumentKey(ValueError):
    """A structured-argument stream repeated a key inside one JSON object.

    Raised at the incremental delta boundary where the duplicate completes,
    so a runaway repetition terminates early with the received originals
    preserved in the owning stream state.
    """

    def __init__(self, name, key):
        super().__init__(f"重复键 {key} 出现在同一 JSON 对象的参数流中。")
        self.tool_name = name
        self.key = key


class _DuplicateKeyStreamGuard:
    """Incremental duplicate-key detection for one accumulating JSON object.

    Only key-position strings of object frames are tracked: a same-name text
    inside a string value never matches, and different objects may legally
    reuse one key name. Tokens crossing delta boundaries are buffered.
    """

    __slots__ = ("_pos", "_stack", "_string", "_escape", "_token", "_key_position")

    def __init__(self):
        self._pos = 0
        self._stack = []  # dict frames: {'keys': set, 'expect_value': bool}; arrays: 'array'
        self._string = False
        self._escape = False
        self._token = []
        self._key_position = False

    def feed(self, buffer):
        i, n = self._pos, len(buffer)
        while i < n:
            ch = buffer[i]
            if self._string:
                if self._key_position and (self._escape or ch != '"'):
                    self._token.append(ch)
                if self._escape:
                    self._escape = False
                elif ch == "\\":
                    self._escape = True
                elif ch == '"':
                    self._string = False
                    if self._key_position:
                        try:
                            key = json.loads('"' + ''.join(self._token) + '"')
                        except json.JSONDecodeError:
                            key = None  # The terminal parser retains syntax diagnostics.
                        self._token, self._key_position = [], False
                        frame = self._stack[-1]
                        if key in frame["keys"]:
                            raise ValueError(key)
                        if key is not None:
                            frame["keys"].add(key)
            elif ch == '"':
                self._string = True
                frame = self._stack[-1] if self._stack else None
                self._key_position = isinstance(frame, dict) and not frame["expect_value"]
            elif ch == "{":
                self._stack.append({"keys": set(), "expect_value": False})
            elif ch == "[":
                self._stack.append("array")
            elif ch in "}]":
                if self._stack:
                    self._stack.pop()
                self._key_position = False
            elif ch == ":" and self._stack and isinstance(self._stack[-1], dict):
                self._stack[-1]["expect_value"] = True
            elif ch == "," and self._stack and isinstance(self._stack[-1], dict):
                self._stack[-1]["expect_value"] = False
            i += 1
        self._pos = n


class ToolCall:
    __slots__ = ("id", "name", "arguments", "raw_arguments")

    def __init__(self, id: str, name: str, arguments: dict[str, Any], *, raw_arguments: str | None = None):
        self.id = id
        self.name = name
        self.arguments = arguments
        self.raw_arguments = raw_arguments


class Response:
    __slots__ = ("text", "tool_calls", "finish_reason", "reasoning_content", "reasoning_tokens", "completion_tokens", "prompt_tokens", "cached_tokens", "estimated_cost", "request_frame", "request_purpose")

    def __init__(
        self,
        text: str = "",
        tool_calls: Optional[list[ToolCall]] = None,
        finish_reason: str = "stop",
        reasoning_content: str = "",
        completion_tokens: Optional[int] = None,
        prompt_tokens: Optional[int] = None,
        cached_tokens: Optional[int] = None,
        reasoning_tokens: Optional[int] = None,
    ):
        self.text = text
        self.tool_calls = tool_calls or []
        self.finish_reason = finish_reason
        self.reasoning_content = reasoning_content
        self.completion_tokens = completion_tokens
        self.prompt_tokens = prompt_tokens
        self.cached_tokens = cached_tokens
        self.reasoning_tokens = reasoning_tokens
        self.estimated_cost = None
        self.request_frame = _request_frame.get()
        self.request_purpose = _request_purpose.get()

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0


# ── Streaming events ──────────────────────────────────────


@dataclass
class StreamTextDelta:
    text: str


@dataclass
class StreamComplete:
    response: Response


StreamEvent = StreamTextDelta | StreamComplete


def _tool_payload(tool_defs: list[dict]) -> list[dict]:
    """Use the same wire shape for request estimates and actual emission."""
    return [{"type": "function", "function": tool} for tool in tool_defs]


def _convert_tools(tool_defs: list[dict]) -> list[dict]:
    """Validate the actual emitted contracts before any external transport."""
    from jsonschema import Draft7Validator
    names = set()
    for t in tool_defs:
        name = t.get('name')
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError('Actual request contains an invalid or duplicate tool name')
        names.add(name)
        Draft7Validator.check_schema(t['parameters'])
    return _tool_payload(tool_defs)


def _sanitize(text: str) -> str:
    """清理字符串中的非法 UTF-8 代理字符。"""
    if not text:
        return text
    return text.encode("utf-8", errors="surrogatepass").decode("utf-8", errors="replace")


def provider_history(messages, client):
    """Project canonical history to the main transport without rewriting it."""
    model = getattr(client, 'model_id', None)
    model = model if isinstance(model, str) else None
    model_name = model.rsplit('/', 1)[-1].casefold() if model else ''
    persistent_reasoning = model_name.startswith(('deepseek-v4-', 'deepseek-flash', 'deepseek-pro'))
    from data_agent.session.history import message_request_id, request_message_owners
    current = next((identity for message in reversed(messages) if (identity := message_request_id(message))), None)
    allowed = {'role', 'content', 'tool_calls', 'tool_call_id', 'name'}
    projected = []
    for owner, message in request_message_owners(messages):
        if (message.get('execution_internal') or message.get('publication_rejected')
                or message.get('inherited_from') and (
                    message.get('role') == 'tool' or message.get('tool_calls') or message.get('canonical_transcript'))):
            continue
        row = {key: value for key, value in message.items() if key in allowed}
        if message.get('canonical_transcript'):
            ref = message['canonical_transcript']
            row['role'] = 'assistant'
            row['content'] = (
                'Earlier conversation summary (context only, not evidence or authorization). '
                f"Exact archive: transcripts/{ref['filename']} (expected_sha256={ref['sha256'].removeprefix('sha256:')}).\n"
                + row['content']
            )
        if 'reasoning_content' in message and message.get('role') == 'assistant' and not message.get('inherited_from'):
            origin = message.get('reasoning_model')
            same_request_tools = owner == current and message.get('tool_calls')
            if ((origin == model and (persistent_reasoning or same_request_tools))
                    or (origin is None and same_request_tools)):
                row['reasoning_content'] = message['reasoning_content']
        projected.append(row)
    return projected


def _usage_fields(usage):
    def field(obj, key):
        return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)
    def count(value):
        return value if type(value) is int and value >= 0 else None
    prompt = count(field(usage, "prompt_tokens"))
    if prompt is None: prompt = count(field(usage, "input_tokens"))
    completion = count(field(usage, "completion_tokens"))
    if completion is None: completion = count(field(usage, "output_tokens"))
    cached = count(field(field(usage, "prompt_tokens_details"), "cached_tokens"))
    if prompt is not None and cached is not None and cached > prompt: cached = None
    reasoning = count(field(field(usage, "completion_tokens_details"), "reasoning_tokens"))
    return {"prompt_tokens": prompt, "completion_tokens": completion, "cached_tokens": cached,
            "reasoning_tokens":reasoning}


def _parse_tool_arguments(raw: str):
    """Keep malformed/non-JSON numeric proposals as raw input for correction."""
    try:
        parsed = json.loads(raw) if raw else {}
        # JSON's numeric values must remain finite after Python decoding, too
        # (for example 1e309). Never pass infinity to the immutable frame codec.
        json.dumps(parsed, allow_nan=False)
    except ValueError:
        return {'raw':raw}
    return parsed


def _parse_response(resp: Any) -> Response:
    """将 LiteLLM 响应转换为统一的 Response 对象。"""
    choice = resp.choices[0]
    message = choice.message

    text = _sanitize(message.content or "")
    reasoning = getattr(message, "reasoning_content", "") or ""
    tool_calls = []
    if message.tool_calls:
        for tc in message.tool_calls:
            args = tc.function.arguments
            original_args = args if isinstance(args, str) else None
            if isinstance(args, str):
                args = _sanitize(args)
                args = _parse_tool_arguments(args)
            tool_calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args, raw_arguments=original_args))

    usage = getattr(resp, "usage", None)
    counters = _usage_fields(usage)

    return Response(
        text=text,
        tool_calls=tool_calls,
        finish_reason=choice.finish_reason or "stop",
        reasoning_content=reasoning,
        **counters,
    )


class LLMClient:
    """One injectable request boundary for sync, streaming and auxiliary work."""

    _DEFAULT_TIMEOUT = 120
    allow_stream_sync_fallback = False
    manages_request_timeout = True
    _RETRYABLE = (litellm.RateLimitError, litellm.APIConnectionError,
                  litellm.ServiceUnavailableError, litellm.Timeout, litellm.InternalServerError)

    def __init__(self, model_id=None, api_base=None, api_key=None, max_tokens=None,
                 timeout=None, temperature=None, *, transport: Callable | None = None,
                 request_policy: RequestPolicy | None = None):
        cfg = get_config()
        self.model_id = normalize_model_id(model_id or cfg.model_id)
        self.api_base = api_base or cfg.api_base
        self.api_key = api_key or cfg.api_key
        self.max_tokens = max_tokens if max_tokens is not None else cfg.max_tokens
        self._budget_config = cfg
        self.last_request_budget = None
        self.timeout = timeout if timeout is not None else cfg.llm_timeout_seconds
        self.temperature = temperature
        self.transport = transport
        self.request_policy = request_policy or RequestPolicy()
        self._cancelled = threading.Event()
        self._stream_lock = threading.Lock()
        self._active_stream = None

    def cancel(self):
        self._cancelled.set()
        with self._stream_lock:
            stream = self._active_stream
        if stream is not None:
            try:
                close_stream(stream)
            except Exception:
                # A Python iterator may currently be executing; the reader
                # still owns teardown, bounded by the transport timeout.
                logger.info("Cancellation requested; awaiting stream reader exit")

    def reset_cancellation(self):
        self._cancelled.clear()

    def for_purpose(self, *, max_tokens=None, timeout=None, request_policy=None):
        return LLMClient(model_id=self.model_id, api_base=self.api_base, api_key=self.api_key,
                         max_tokens=max_tokens if max_tokens is not None else self.max_tokens,
                         timeout=timeout or self.timeout, temperature=self.temperature,
                         transport=self.transport, request_policy=request_policy or ONE_SHOT)

    def _admit_request(self, kwargs):
        from .request_policy import resolve_request_budget
        policy = resolve_request_budget(self.model_id, self._budget_config, kwargs.get("max_tokens"))
        self.last_request_budget = policy.admit(kwargs["messages"], kwargs.get("tools"), response_format=kwargs.get("response_format"))
        return self.last_request_budget

    def _observe_response(self, response):
        cfg = self._budget_config
        prompt, output, cached = response.prompt_tokens, response.completion_tokens, response.cached_tokens
        incoming_rate = getattr(cfg, "input_cost_per_million", None)
        output_rate = getattr(cfg, "output_cost_per_million", None)
        cached_rate = getattr(cfg, "cached_input_cost_per_million", None)
        currency = getattr(cfg, "cost_currency", None)
        # A quote requires actual counters and explicit endpoint prices. Missing
        # usage or cached pricing is unknown, never a fabricated zero charge.
        if (prompt is not None and output is not None and cached is not None
                and incoming_rate is not None and output_rate is not None and currency
                and (cached == 0 or cached_rate is not None)):
            amount = ((prompt-cached)*incoming_rate + cached*(cached_rate or 0) + output*output_rate) / 1_000_000
            import math
            if math.isfinite(amount):
                response.estimated_cost = {"amount": amount, "currency": currency, "basis": "provider_usage_and_configured_endpoint_rates"}
        logger.info("LLM usage", extra={"extra_data": {"model": self.model_id, "purpose": _request_purpose.get(),
                    "prompt_tokens": prompt, "completion_tokens": output, "cached_tokens": cached,
                    "estimated_cost": response.estimated_cost}})
        return response

    def _request(self, kwargs):
        # Disable nested SDK retries: every physical attempt traverses this seam.
        guard = _request_guard.get()
        if guard is not None:
            guard()
        self._admit_request(kwargs)
        logger.info("LLM request budget", extra={"extra_data": {"model": self.model_id, "purpose": _request_purpose.get(), **self.last_request_budget}})
        if self._cancelled.is_set():
            raise RuntimeError("LLM request cancelled before admission")
        result_queue: queue.Queue = queue.Queue(maxsize=1)

        def invoke():
            try:
                if guard is not None:
                    guard()
                result_queue.put((True, (self.transport or completion)(
                    **{**kwargs, "num_retries": 0}
                )))
            except BaseException as exc:
                result_queue.put((False, exc))

        request_context = contextvars.copy_context()
        worker = threading.Thread(
            target=lambda: request_context.run(invoke),
            name="llm-request-deadline",
            daemon=True,
        )
        worker.start()
        try:
            ok, value = result_queue.get(timeout=float(self.timeout))
        except queue.Empty as exc:
            raise HardRequestTimeout(
                f"Provider request exceeded host wall-clock deadline of {self.timeout:g}s"
            ) from exc
        if not ok:
            raise value
        return value

    def _iter_stream_with_deadline(self, stream):
        """Pump a provider iterator behind the same host-owned wall-clock boundary."""

        events: queue.Queue = queue.Queue()
        consumed = threading.Event()
        stopped = threading.Event()

        def pump():
            try:
                for chunk in stream:
                    if stopped.is_set():
                        break
                    consumed.clear()
                    events.put(("item", chunk))
                    consumed.wait()
                    if stopped.is_set():
                        break
            except BaseException as exc:
                events.put(("error", exc))
            finally:
                events.put(("done", None))

        stream_context = contextvars.copy_context()
        worker = threading.Thread(
            target=lambda: stream_context.run(pump),
            name="llm-stream-deadline",
            daemon=True,
        )
        worker.start()
        deadline = time.monotonic() + float(self.timeout)
        try:
            while True:
                remaining = deadline - time.monotonic()
                try:
                    if remaining <= 0:
                        raise queue.Empty
                    kind, value = events.get(timeout=remaining)
                except queue.Empty as exc:
                    raise HardRequestTimeout(
                        f"Provider stream exceeded host wall-clock deadline of {self.timeout:g}s"
                    ) from exc
                if kind == "item":
                    yield value
                    consumed.set()
                elif kind == "error":
                    raise value
                else:
                    return
        except DuplicateToolArgumentKey as exc:
            stopped.set()
            consumed.set()
            worker.join(timeout=min(1.0, float(self.timeout)))
            reject = getattr(stream, 'abort_local_contract', None)
            if callable(reject):
                reject(type(exc).__name__, reader_unwound=not worker.is_alive())
            raise
        finally:
            stopped.set()
            consumed.set()

    def _base_kwargs(self, messages, tools=None, system=None):
        # Persistence/UI identity is local metadata, not a Provider field.
        messages = [
            {k: v for k, v in message.items() if k not in {"reply_id", "publication_rejected", "execution_error", "confirmation_display"}}
            for message in messages if message.get("execution_internal") is not True
        ]
        kwargs = {"model": self.model_id, "messages": messages, "timeout": self.timeout}
        if self.max_tokens is not None:
            kwargs["max_tokens"] = self.max_tokens
        if self.api_base:
            kwargs["api_base"] = self.api_base
        if self.api_key:
            kwargs["api_key"] = self.api_key
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        purpose = _request_purpose.get()
        if (purpose == 'publication_review'
                and self.model_id.rsplit('/',1)[-1].casefold() == 'glm-5.3'):
            # GLM accepts these fields even when LiteLLM's OpenAI adapter
            # does not recognize reasoning_effort for this model.
            kwargs['extra_body'] = {
                'thinking': {'type': 'enabled'},
                'reasoning_effort': self._budget_config.publication_review_reasoning_effort,
            }
        elif purpose != 'publication_review':
            # C04/P5-11: the user's filled-in effort applies to the main model's
            # own requests. An empty value means the user did not set one, so the
            # provider default stands and nothing is sent: this must never be
            # read as a downgrade, and no tier is inferred on the user's behalf.
            effort = getattr(self._budget_config, 'main_reasoning_effort', '')
            # 'unsupported' is the user's explicit answer that this model rejects
            # the parameter, so nothing is sent for it. Sending the word itself
            # would be a tier the provider does not define.
            if effort and effort != 'unsupported':
                if self.model_id.rsplit('/',1)[-1].casefold() == 'glm-5.3':
                    kwargs['extra_body'] = {'reasoning_effort': effort}
                else:
                    kwargs['reasoning_effort'] = effort
        if system:
            kwargs["messages"] = [{"role": "system", "content": system}] + list(messages)
        if tools:
            kwargs["tools"] = _convert_tools(tools)
        return kwargs

    def _pause(self, attempt):
        guard = _request_guard.get()
        remaining = guard() if guard is not None else None
        delay = self.request_policy.retry_delay_seconds * (2 ** attempt)
        if remaining is not None:
            delay = min(delay, remaining)
        if self._cancelled.wait(delay):
            raise RuntimeError("LLM request cancelled during retry delay")

    @staticmethod
    def _silent_truncation(response):
        return (response.finish_reason == "length" and not response.text.strip()
                and not response.tool_calls)

    def chat(self, messages, tools=None, system=None):
        kwargs = self._base_kwargs(messages, tools, system)
        limits = iter(self.request_policy.output_token_limits)
        for attempt in range(self.request_policy.max_attempts):
            try:
                response = self._observe_response(_parse_response(self._request(kwargs)))
            except self._RETRYABLE:
                if attempt + 1 == self.request_policy.max_attempts:
                    raise
                self._pause(attempt)
                continue
            limit = next(limits, None) if self._silent_truncation(response) else None
            if limit is None or attempt + 1 == self.request_policy.max_attempts:
                return response
            kwargs = {**kwargs, "max_tokens": limit}

    def chat_once(self, messages, tools=None, system=None, response_format=None, max_tokens=None):
        kwargs = self._base_kwargs(messages, tools, system)
        if response_format is not None:
            kwargs["response_format"] = response_format
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        return self._observe_response(_parse_response(self._request(kwargs)))

    def stream_chat_structured(self, messages, tools=None, system=None):
        kwargs = {**self._base_kwargs(messages, tools, system), "stream": True, "stream_options": {"include_usage": True}}
        limits = iter(self.request_policy.output_token_limits)
        for attempt in range(self.request_policy.max_attempts):
            published = False
            terminal = None
            stream = self._stream_attempt(kwargs)
            try:
                for event in stream:
                    if isinstance(event, StreamTextDelta):
                        published = True
                        yield event
                    else:
                        terminal = event
            except self._RETRYABLE:
                # Replaying a partial stream can duplicate visible text or tool
                # arguments. Recover only before any provider delta was received.
                if published or self._received_delta or attempt + 1 == self.request_policy.max_attempts:
                    raise
                self._pause(attempt)
                continue
            finally:
                close_stream(stream)
            if terminal is None:
                raise RuntimeError("Provider stream ended without a terminal response")
            limit = next(limits, None) if not published and self._silent_truncation(terminal.response) else None
            if limit is None or attempt + 1 == self.request_policy.max_attempts:
                yield terminal
                return
            kwargs = {**kwargs, "max_tokens": limit}

    def _stream_attempt(self, kwargs):
        full_text, reasoning = "", ""
        finish_reason = None
        counters = _usage_fields(None)
        tc_accum = {}
        guards = {}
        self._received_delta = False
        stream = self._request(kwargs)
        with self._stream_lock:
            self._active_stream = stream
        reader = self._iter_stream_with_deadline(stream)
        try:
            if self._cancelled.is_set():
                return
            for chunk in reader:
                if self._cancelled.is_set():
                    return
                usage = getattr(chunk, "usage", None)
                if usage is not None:
                    counters.update({k:v for k,v in _usage_fields(usage).items() if v is not None})
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                delta = choice.delta
                if choice.finish_reason:
                    finish_reason = choice.finish_reason
                if delta.content:
                    self._received_delta = True
                    text = _sanitize(delta.content)
                    full_text += text
                    yield StreamTextDelta(text=text)
                if getattr(delta, "reasoning_content", None):
                    self._received_delta = True
                    reasoning += delta.reasoning_content
                if delta.tool_calls:
                    self._received_delta = True
                    for item in delta.tool_calls:
                        index = getattr(item, "index", None) or 0
                        entry = tc_accum.setdefault(index, {"id": "", "name": "", "arguments": ""})
                        if item.id:
                            entry["id"] = item.id
                        if item.function:
                            if item.function.name:
                                entry["name"] = item.function.name
                            if item.function.arguments:
                                entry["arguments"] += item.function.arguments
                                # Reject a repeated key inside one JSON object
                                # at the delta boundary where it completes; the
                                # strict terminal contract already forbids it,
                                # so the stream stops before a runaway repeats.
                                guard = guards.setdefault(index, _DuplicateKeyStreamGuard())
                                try:
                                    guard.feed(entry["arguments"])
                                except ValueError as exc:
                                    raise DuplicateToolArgumentKey(entry["name"] or "", str(exc)) from None
        except DuplicateToolArgumentKey as exc:
            if callable(throw := getattr(reader, 'throw', None)):
                throw(exc)
            raise
        finally:
            try:
                if reader is not stream:
                    close_stream(reader)
                close_stream(stream)
            finally:
                with self._stream_lock:
                    self._active_stream = None
        calls = []
        for index in sorted(tc_accum):
            entry = tc_accum[index]
            raw = _sanitize(entry["arguments"])
            arguments = _parse_tool_arguments(raw)
            calls.append(ToolCall(entry["id"], entry["name"], arguments, raw_arguments=entry['arguments']))
        if finish_reason is None:
            raise RuntimeError("Provider stream ended without finish_reason")
        yield StreamComplete(self._observe_response(Response(text=full_text, tool_calls=calls, finish_reason=finish_reason,
                                      reasoning_content=reasoning, **counters)))

    def stream_chat(self, messages, tools=None, system=None):
        stream = self.stream_chat_structured(messages, tools, system)
        try:
            for event in stream:
                if isinstance(event, StreamTextDelta):
                    yield event.text
        finally:
            close_stream(stream)
