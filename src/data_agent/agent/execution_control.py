"""Turn-level execution budgets and tool recovery state."""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any


class BudgetExceeded(RuntimeError):
    """Typed policy rejection; capacity exhaustion closes further tools."""

    def __init__(self, message: str, *, code: str = "execution_guard"):
        self.code = code
        super().__init__(message)

    @property
    def closes_tools(self) -> bool:
        return self.code in {"tool_calls", "elapsed_time", "fallback_calls", "repeated_nonblocking_permission", "consecutive_tool_errors"}


# Meta tools: record intermediate analysis artifacts and interact with user.
# These are overhead, not data analysis — exempt from tool_calls budget.
_META_TOOLS: set[str] = {
    "record_evidence_record",
    "record_analysis_spec",
    "record_data_requirement",
    "ask_user_question",
}


@dataclass
class ToolExecutionBudget:
    profile: str = "analysis"
    max_tool_calls: int | None = None
    max_chart_calls: int | None = None
    max_fallback_calls: int | None = None
    max_consecutive_errors: int = 3
    max_repeated_tool_errors: int = 2
    max_elapsed_seconds: float | None = None
    soft_ratio: float = 0.75
    restrict_ratio: float = 0.85

    def __post_init__(self) -> None:
        defaults = {
            "interactive": (50, 3),
            "analysis": (130, 8),
            "deep": (200, 15),
        }
        tool_calls, fallback_calls = defaults.get(self.profile, defaults["analysis"])
        if self.max_tool_calls is None:
            self.max_tool_calls = tool_calls
        if self.max_fallback_calls is None:
            self.max_fallback_calls = fallback_calls


@dataclass
class TurnExecutionState:
    budget: ToolExecutionBudget = field(default_factory=ToolExecutionBudget)
    started_at: float = field(default_factory=time.monotonic)
    llm_rounds: int = 0
    tool_calls: int = 0
    chart_calls: int = 0
    fallback_calls: int = 0
    consecutive_errors: int = 0
    repeated_errors: dict[str, int] = field(default_factory=dict)
    seen_calls: dict[str, int] = field(default_factory=dict)
    successful_calls: set[str] = field(default_factory=set)
    _last_call_key: str = ""
    tool_errors: list[dict[str, Any]] = field(default_factory=list)
    tool_receipt_ids: list[str] = field(default_factory=list)
    discovered_tools: list[str] = field(default_factory=list)
    detailed_tools: list[str] = field(default_factory=list)
    _call_order: list = field(default_factory=list)

    def checkpoint(self) -> dict:
        """Persist this same execution state in the original confirmation."""
        from dataclasses import asdict
        value=asdict(self)
        value.pop('started_at')
        value['successful_calls']=sorted(self.successful_calls)
        return {'schema':'turn_execution_checkpoint.v1','captured_at':time.time(),
            'elapsed_seconds':self.elapsed_seconds,'state':value}

    @classmethod
    def from_checkpoint(cls,value):
        from copy import deepcopy
        from dataclasses import fields
        if (not isinstance(value,dict) or set(value)!={'schema','captured_at','elapsed_seconds','state'}
                or value['schema']!='turn_execution_checkpoint.v1'):
            raise ValueError('invalid_execution_checkpoint')
        data=deepcopy(value['state'])
        expected={f.name for f in fields(cls)}-{'started_at'}
        optional = {'discovered_tools', 'detailed_tools'}
        if not isinstance(data,dict) or set(data)-optional != expected-optional:
            raise ValueError('invalid_execution_checkpoint_state')
        for field_name in optional:
            discovered = data.setdefault(field_name, [])
            if (not isinstance(discovered, list) or any(not isinstance(name, str) or not name for name in discovered)
                    or len(discovered) != len(set(discovered))):
                raise ValueError('invalid_execution_checkpoint_discovery')
        if not set(data['detailed_tools']) <= set(data['discovered_tools']):
            raise ValueError('invalid_execution_checkpoint_discovery')
        # The confirmation store binds these original bytes. Reject corrupted
        # types rather than silently resetting allowances or error history.
        for key in ('llm_rounds','tool_calls','chart_calls','fallback_calls','consecutive_errors'):
            if type(data[key]) is not int or data[key]<0:raise ValueError('invalid_execution_checkpoint_count')
        if (not isinstance(data['budget'],dict) or set(data['budget'])!={f.name for f in fields(ToolExecutionBudget)}
                or not isinstance(data['successful_calls'],list) or not all(isinstance(v,str) for v in data['successful_calls'])
                or not isinstance(data['seen_calls'],dict) or not isinstance(data['repeated_errors'],dict)
                or any(not isinstance(k,str) or type(v) is not int or v<0 for key in ('seen_calls','repeated_errors') for k,v in data[key].items())
                or any(not isinstance(data[key],list) for key in ('tool_errors','tool_receipt_ids','_call_order'))
                or not isinstance(data['_last_call_key'],str)):
            raise ValueError('invalid_execution_checkpoint_state')
        for key in ('captured_at','elapsed_seconds'):
            if type(value[key]) not in (int,float) or not math.isfinite(value[key]) or value[key]<0:
                raise ValueError('invalid_execution_checkpoint_time')
        budget=data['budget']
        if (not isinstance(budget['profile'],str) or any(type(budget[k]) is not int or budget[k]<0
                for k in ('max_tool_calls','max_fallback_calls','max_consecutive_errors','max_repeated_tool_errors'))
                or any(budget[k] is not None and (type(budget[k]) not in (int,float) or not math.isfinite(budget[k]) or budget[k]<0)
                    for k in ('max_chart_calls','max_elapsed_seconds','soft_ratio','restrict_ratio'))):
            raise ValueError('invalid_execution_checkpoint_budget')
        data['budget']=ToolExecutionBudget(**budget)
        data['successful_calls']=set(data['successful_calls'])
        elapsed=value['elapsed_seconds']+max(0,time.time()-value['captured_at'])
        return cls(**data,started_at=time.monotonic()-elapsed)

    @property
    def should_converge(self) -> bool:
        return self.tool_calls >= math.ceil((self.budget.max_tool_calls or 0) * self.budget.soft_ratio)

    @property
    def should_restrict_exploration(self) -> bool:
        tool_limit = self.tool_calls >= math.ceil((self.budget.max_tool_calls or 0) * self.budget.restrict_ratio)
        fallback_limit = self.fallback_calls >= math.ceil((self.budget.max_fallback_calls or 0) * self.budget.restrict_ratio)
        return tool_limit or fallback_limit

    @property
    def should_stop_meta_only(self) -> bool:
        count = 0
        for name in reversed(self._call_order):
            if name in _META_TOOLS:
                count += 1
            else:
                break
        return count >= 4

    @property
    def elapsed_seconds(self) -> float:
        return time.monotonic() - self.started_at

    @property
    def remaining_seconds(self) -> float | None:
        limit = self.budget.max_elapsed_seconds
        return None if limit is None else limit - self.elapsed_seconds

    @property
    def deadline_reached(self) -> bool:
        remaining = self.remaining_seconds
        return remaining is not None and remaining <= 0

    def ensure_time_remaining(self) -> float | None:
        remaining = self.remaining_seconds
        if remaining is not None and remaining <= 0:
            raise BudgetExceeded("Time budget reached; summarize current evidence and stop calling tools.", code="elapsed_time")
        return remaining

    def record_llm_round(self) -> None:
        self.llm_rounds += 1

    def ensure_can_call(
        self, tool_name: str, args: dict[str, Any] | None = None, *, source_version: str = "",
    ) -> None:
        args = args or {}
        is_meta = tool_name in _META_TOOLS

        self.ensure_time_remaining()

        # Meta tools: only error safety checks remain (bypass budget, fallback, resolution)
        if is_meta:
            key = self._error_key(tool_name, args)
            if self.repeated_errors.get(key, 0) >= self.budget.max_repeated_tool_errors:
                raise BudgetExceeded(f"Repeated tool error for {tool_name}; do not retry the same call.")
            return

        # --- Budget checks (non-meta tools) ---
        if self.tool_calls >= (self.budget.max_tool_calls or 0):
            raise BudgetExceeded("Tool call budget reached; summarize current evidence and stop calling tools.", code="tool_calls")
        if tool_name == "run_python" and self.fallback_calls >= (self.budget.max_fallback_calls or 0):
            raise BudgetExceeded("Fallback Python budget reached; use structured tools or ask for clarification.", code="fallback_calls")
        if self._is_low_value_duplicate(tool_name, args, source_version=source_version):
            raise BudgetExceeded(f"Low-value duplicate tool call for {tool_name}; reuse existing evidence or change the analysis angle.")

        # --- Error safety (non-meta tools) ---
        key = self._error_key(tool_name, args)
        if self.repeated_errors.get(key, 0) >= self.budget.max_repeated_tool_errors:
            raise BudgetExceeded(f"Repeated tool error for {tool_name}; do not retry the same call.")
        if tool_name == "run_python":
            python_errors = sum(1 for err in self.tool_errors if err.get("tool_name") == "run_python")
            if python_errors >= self.budget.max_repeated_tool_errors:
                raise BudgetExceeded("Repeated run_python failure; use structured tools or ask the user.")

    def record_tool_call(
        self, tool_name: str, args: dict[str, Any] | None = None, *, source_version: str = "",
    ) -> None:
        if tool_name not in _META_TOOLS:
            self.tool_calls += 1
        key = self._error_key(tool_name, args or {})
        self._last_call_key = self._success_key(tool_name, args or {}, source_version)
        self.seen_calls[key] = self.seen_calls.get(key, 0) + 1
        self._call_order.append(tool_name)
        if tool_name == "create_chart":
            self.chart_calls += 1
        if tool_name == "run_python":
            self.fallback_calls += 1

    def record_tool_success(self) -> None:
        self.consecutive_errors = 0
        if self._last_call_key:
            self.successful_calls.add(self._last_call_key)

    def record_tool_error(self, tool_name: str, args: dict[str, Any] | None, error: dict | str) -> None:
        from data_agent.tools.registry import ToolResult
        issue = ToolResult.from_str(error).data if isinstance(error, str) else error
        issue = issue if isinstance(issue, dict) else {}
        key = self._error_key(tool_name, args or {})
        self.repeated_errors[key] = self.repeated_errors.get(key, 0) + 1
        self.consecutive_errors += 1
        self.tool_errors.append({
            "tool_name": tool_name,
            "error_category": issue.get('code') or issue.get('error_type') or 'tool_error',
            "arguments_hash": self._args_hash(args or {}),
            "retry_count": self.repeated_errors[key],
        })

    def record_nonblocking_permission(self, host_scope: dict[str, Any]) -> bool:
        """Use the existing invalid-call allowance after host adjudication."""
        key = self._error_key("ask_user_question", host_scope)
        self.record_tool_error("ask_user_question", host_scope,
                               {'code':'nonblocking_permission','fault_scope':'call','recoverability':'continue'})
        return self.repeated_errors[key] >= self.budget.max_repeated_tool_errors

    def prompt_hint(self) -> str:
        hints = []
        if self.tool_calls == 0:
            return ""
        if self.tool_calls >= (self.budget.max_tool_calls or 0):
            hints.append("Execution budget reached. Stop calling tools and summarize evidence, limits, and next steps.")
        # Context occupancy is not cumulative Provider consumption. Compaction
        # owns context limits; execution policy does not invent a token spend.
        if self.consecutive_errors >= self.budget.max_consecutive_errors:
            hints.append("Several tools failed. Correct reported arguments or record limitations; do not repeat failed calls.")
        if not hints:
            if self.should_restrict_exploration:
                hints.append("Execution budget is nearly exhausted. Do not start new exploratory tool paths; only record evidence or summarize.")
            elif self.should_converge:
                hints.append("Execution budget is past the soft threshold. Converge on the current evidence and avoid unnecessary tools.")
        if self.should_stop_meta_only:
            hints.append("Too many consecutive meta tool calls. Produce user-visible output now instead of recording more artifacts.")
        return " ".join(hints)

    def _error_key(self, tool_name: str, args: dict[str, Any]) -> str:
        return f"{tool_name}:{self._args_hash(args)}"

    def _is_low_value_duplicate(
        self, tool_name: str, args: dict[str, Any], *, source_version: str = "",
    ) -> bool:
        low_value_tools = {
            "create_chart",
            "preview_data",
            "describe_dataset",
            "quick_profile",
            "detect_data_quality",
            "transform_data",
            "assess_readiness",
        }
        if tool_name not in low_value_tools:
            return False
        return self._success_key(tool_name, args, source_version) in self.successful_calls

    def _success_key(self, tool_name: str, args: dict[str, Any], source_version: str) -> str:
        key = self._error_key(tool_name, args)
        # New source versions or newly predeclared products are new work.
        # Error retries and the total tool budget retain their original keys.
        if source_version:
            return f"{key}|source_version:{source_version}"
        return key

    @staticmethod
    def _args_hash(args: dict[str, Any]) -> str:
        raw = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
