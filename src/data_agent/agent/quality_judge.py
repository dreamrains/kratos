"""LLM judge for golden answer soft dimensions.

Measurement-only. Uses a configurable judge model at temperature 0 and
parses structured JSON with one model request.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from data_agent.agent.answer_quality import SOFT_DIMENSIONS, SCENARIO_EXTRA_DIMENSIONS

_judge_client: Optional[Any] = None


def _all_dimension_specs() -> dict[str, dict[str, str]]:
    merged = dict(SOFT_DIMENSIONS)
    merged.update(SCENARIO_EXTRA_DIMENSIONS)
    return merged


def _get_judge_client():
    global _judge_client
    if _judge_client is None:
        from data_agent.config import get_config
        from data_agent.llm.client import LLMClient

        cfg = get_config()
        _judge_client = LLMClient(
            model_id=cfg.quality_judge_model,  # None -> default MODEL_ID
            max_tokens=800,
            temperature=0.0,
        )
    return _judge_client


def _rubric_block(dimensions: list[str]) -> str:
    specs = _all_dimension_specs()
    lines = []
    for key in dimensions:
        spec = specs.get(key)
        if not spec:
            continue
        lines.append(
            f"- {key}（{spec['name']}）: {spec['what']}。"
            f"1分={spec['anchor_1']}；3分={spec['anchor_3']}；5分={spec['anchor_5']}。"
        )
    return "\n".join(lines)


_SYSTEM = (
    "你是一位数据分析评审。根据业务问题、用户原话、有效上下文、提供的证据及评分维度评价最终答复；"
    "准确区分数值、单位、方法、适用边界与证据强度。只返回规定的JSON。"
)

_VALID_VERDICTS = {"better", "same", "worse"}

def _normalize_dimension(dim, metric: str) -> dict:
    """Validate one requested measurement; preserve its raw input in response."""
    reason = None
    if not isinstance(dim, dict) or set(dim) != {metric, 'rationale'}:
        reason = 'invalid_dimension_shape'
    elif not isinstance(dim['rationale'], str) or not dim['rationale'].strip():
        reason = 'invalid_rationale'
    elif metric == 'score':
        if type(dim['score']) is not int or not 1 <= dim['score'] <= 5:
            reason = 'invalid_score'
    elif not isinstance(dim['verdict'], str) or dim['verdict'].strip().lower() not in _VALID_VERDICTS:
        reason = 'invalid_verdict'
    if reason:
        return {'status': 'not_evaluated', 'reason': reason}
    value = dim[metric].strip().lower() if metric == 'verdict' else dim[metric]
    return {'status': 'checked', metric: value, 'rationale': dim['rationale']}


def _absolute_user_prompt(answer_text, question, data_brief, dimensions) -> str:
    return (
        f"Business question: {question}\n"
        f"Data brief (not raw rows): {json.dumps(data_brief, ensure_ascii=False)}\n"
        f"Answer to assess:\n{answer_text}\n\n"
        f"Score each requested dimension from 1 to 5 (integer), with a one-sentence rationale.\n"
        f"{_rubric_block(dimensions)}\n"
        f'Return only JSON: {{"dimension_key": {{"score": 1, "rationale": "..."}}}}.'
    )


def _pairwise_user_prompt(baseline_answer, new_answer, question, data_brief, dimensions) -> str:
    return (
        f"Business question: {question}\n"
        f"Data brief (not raw rows): {json.dumps(data_brief, ensure_ascii=False)}\n"
        f"Answer A (baseline):\n{baseline_answer}\n\n"
        f"Answer B (new):\n{new_answer}\n\n"
        f"Judge B relative to A for each requested dimension, with a one-sentence rationale.\n"
        f"{_rubric_block(dimensions)}\n"
        f'Return only JSON: {{"dimension_key": {{"verdict": "better|same|worse", "rationale": "..."}}}}.'
    )


def _judge(user_prompt: str, client, *, dimensions: list[str], metric: str) -> dict:
    if (not isinstance(dimensions, list) or any(not isinstance(key, str) for key in dimensions)
            or len(set(dimensions)) != len(dimensions)):
        raise ValueError('Judge dimensions must be unique string keys')
    known = _all_dimension_specs()
    rows = {key: {'status': 'not_evaluated', 'reason': 'unknown_dimension'} for key in dimensions}
    requested = [key for key in dimensions if key in known]
    result = {'dimensions': rows, 'request': None, 'response': None}
    if not requested:
        return result
    result['request'] = {'system': _SYSTEM, 'user': user_prompt}
    response = result['response'] = {'text': None, 'finish_reason': None, 'model': None}
    reason = None
    try:
        cli = client if client is not None else _get_judge_client()
        response['model'] = getattr(cli, 'model_id', None)
        resp = cli.chat(messages=[{"role": "user", "content": user_prompt}], system=_SYSTEM)
        response['text'] = resp.text if isinstance(getattr(resp, 'text', None), str) else None
        response['finish_reason'] = getattr(resp, 'finish_reason', None)
        calls = getattr(resp, 'tool_calls', ())
        if calls:
            response['tool_calls'] = [{'name': call.name, 'raw_arguments': call.raw_arguments} for call in calls]
            reason = 'unexpected_tool_calls'
        elif response['finish_reason'] != 'stop':
            reason = 'incomplete_response'
        elif response['text'] is None:
            reason = 'invalid_response_text'
    except Exception as exc:
        response['error_type'] = type(exc).__name__
        reason = 'judge_unavailable'
    if reason is None:
        def unique_object(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError('Duplicate JSON key')
                value[key] = item
            return value
        try:
            # Nonfinite numbers can be located within an otherwise complete
            # object, but are never accepted as a score. Other valid dimensions
            # remain measured; the exact response text retains invalid inputs.
            parsed = json.loads(response['text'], object_pairs_hook=unique_object)
            if not isinstance(parsed, dict):
                reason = 'invalid_response_object'
        except (ValueError, TypeError, RecursionError):
            reason = 'invalid_json'
    for key in requested:
        rows[key] = ({'status': 'not_evaluated', 'reason': reason} if reason else
                     {'status': 'not_evaluated', 'reason': 'missing_dimension'} if key not in parsed else
                     _normalize_dimension(parsed[key], metric))
    return result


def judge_absolute(answer_text, question, data_brief, dimensions, client=None) -> dict:
    return _judge(_absolute_user_prompt(answer_text, question, data_brief, dimensions), client,
                  dimensions=dimensions, metric='score')


def judge_pairwise(baseline_answer, new_answer, question, data_brief, dimensions, client=None) -> dict:
    return _judge(_pairwise_user_prompt(baseline_answer, new_answer, question, data_brief, dimensions), client,
                  dimensions=dimensions, metric='verdict')
