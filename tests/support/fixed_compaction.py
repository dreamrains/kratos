"""Fixed extractive author for the current single compaction request.

Only the actual supplied public document is quoted. No files, model private
queues, hidden expected answers or legacy correction protocol are consulted.
"""
import json
from time import time_ns
from data_agent.agent.compact import COMPACTION_INSTRUCTIONS


class FixedCompactionFixtureError(ValueError):
    pass


def extract_fixed_compaction(messages, *, system='', tools=None):
    if system != COMPACTION_INSTRUCTIONS:
        return None
    if tools is not None:
        raise FixedCompactionFixtureError('summary_has_tools')
    if (not isinstance(messages,list) or len(messages)!=1 or not isinstance(messages[0],dict)
            or set(messages[0])!={'role','content'} or messages[0]['role']!='user'
            or not isinstance(messages[0]['content'],str)):
        raise FixedCompactionFixtureError('summary_public_envelope')
    from data_agent.agent.publication.contracts import strict_loads
    try:
        document=strict_loads(messages[0]['content'],max_bytes=len(messages[0]['content'].encode('utf-8')))
    except ValueError as exc:
        raise FixedCompactionFixtureError('summary_public_input') from exc
    if (not isinstance(document,dict) or set(document)!={'focus','canonical_range','messages'}
            or not isinstance(document['canonical_range'],dict)
            or document['focus'] is not None and not isinstance(document['focus'],str)
            or not isinstance(document['messages'],list)
            or any(not isinstance(row,dict) or row.get('role') not in {'user','assistant','system','tool'}
                   for row in document['messages'])):
        raise FixedCompactionFixtureError('summary_public_input')
    return _structured_public_summary(document['messages'])


def archived_transcript(session_id, messages):
    """Build historical bytes for legacy integrity and write-protection witnesses."""
    from data_agent.config import get_config

    folder = get_config().sessions_resolved / session_id / "transcripts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"transcript_{time_ns()}.jsonl"
    path.write_bytes(b"".join(json.dumps(row, ensure_ascii=False, default=str).encode("utf-8") + b"\n"
                              for row in messages))
    return path


def _paragraphs(text):
    """Lossless within-one-text paragraph interning, never merging fact owners."""
    blocks = []
    order = []
    indexes = {}
    for block in text.split('\n\n'):
        if block not in indexes:
            indexes[block] = len(blocks)
            blocks.append(block)
        order.append(indexes[block])
    return {'paragraphs': blocks, 'original_order': order}


def _structured_public_summary(rows):
    requirements = []
    sources = []
    methods = []
    returns = []
    answers = []
    unknown = []
    discovery = []
    source_request = None
    for index, row in enumerate(rows):
        role = row['role']
        text = row.get('content', '')
        if not isinstance(text, str):
            raise FixedCompactionFixtureError('summary_public_content')
        if role == 'user':
            if row.get('request_id'):
                source_request = row['request_id']
            requirements.append({'source_message': source_request, 'original_text': text})
        elif role == 'system':
            if text.startswith('<analysis_wrap_up_guard>') and text.endswith('</analysis_wrap_up_guard>'):
                continue  # Scheduling protocol, not a business conclusion.
            sources.append({'source_message': source_request, 'public_context': _paragraphs(text)})
        elif role == 'assistant':
            for call in row.get('tool_calls') or []:
                function = call.get('function') or {}
                # Keep each occurrence separate; same alias/value never proves
                # identical source/version, and raw argument lexemes stay exact.
                methods.append({'source_message': source_request, 'call_id': call.get('id'),
                                'method': function.get('name'), 'original_arguments': function.get('arguments')})
            if text:
                if not row.get('answer_ref') and not row.get('tool_calls') and text in {'好的，继续。', '好的，继续', '好的。'}:
                    continue  # Exact conversational acknowledgements only.
                if row.get('answer_ref'):
                    answers.append({'source_message': source_request, 'answer_ref': row['answer_ref'],
                                    'accepted_text': _paragraphs(text)})
                else:
                    unknown.append({'source_message': source_request, 'original_text': text})
        elif role == 'tool':
            if row.get('name') == 'tool_search':
                # Discovery schemas are neither performed measurements nor data
                # conclusions. Its call/keyword remains in methods and original
                # description text remains in the canonical transcript.
                import re
                discovery.append({'call_id': row.get('tool_call_id'),
                                  'original_references': re.findall(r'(?:tool_outputs/[^\s\]\}]+|\[Compacted:[^\]]+\])', text),
                                  'scope': 'tool-discovery descriptions omitted, not data results'})
            else:
                returns.append({'source_message': source_request, 'call_id': row.get('tool_call_id'),
                                'tool': row.get('name'), 'original_return': _paragraphs(text)})
    sections = [('用户原文要求与真实确认（不更换口径）', requirements),
                ('公开来源、身份、上传与限制', sources),
                ('原方法与参数的有序调用（不将提议自动记为成功）', methods),
                ('实际可见返回、暂停或错误（未展示的详情不补值）', returns),
                ('原已接受关键数值、方法和限制', answers),
                ('其他公开说明与未决', unknown)]
    text = ('## 数据分析历史结构化摘要\n'
            '每条来源/版本/方法保持原身份与顺序；段落数组仅压缩同一条原文本内的重复文字，'
            'original_order可完整恢复该条原文，不跨来源合并结论。\n')
    for title, values in sections:
        text += '\n### ' + title + '\n'
        if not values:
            text += '- 此公开片段未提供该类条目。\n'
        for value in values:
            text += '- ' + json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n'
    if discovery:
        text += '\n### 工具发现上下文（不是数据结果）\n'
        for value in discovery:
            text += '- ' + json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n'
    return text


def fixed_compaction_response(client, messages, system='', tools=None, **kwargs):
    if system == COMPACTION_INSTRUCTIONS and kwargs:
        raise FixedCompactionFixtureError('summary_unexpected_call_parameters')
    text = extract_fixed_compaction(messages, system=system, tools=tools)
    if text is None:
        return None
    fixed = getattr(client, 'fixed_compaction_text', None)
    if fixed is not None:
        if not isinstance(fixed, str) or not fixed:
            raise FixedCompactionFixtureError('summary_fixed_response')
        text = fixed
    # These imports run only after approved application in a real fixture.
    # They use the original host budget owner, never change a call argument.
    from data_agent.config import get_config
    from data_agent.llm.request_policy import resolve_request_budget, count_request_tokens
    from data_agent.llm.client import Response
    cfg = get_config()
    model = getattr(client, 'model_id', None)
    if not isinstance(model, str):
        model = cfg.model_id
    output = getattr(client, 'max_tokens', None)
    if type(output) is not int:
        output = cfg.max_tokens
    policy = resolve_request_budget(model, cfg, output)
    estimate = count_request_tokens(model, [{'role': 'assistant', 'content': text}],
                                    tokenizer_path=policy.tokenizer_path)
    if estimate['tokens'] > policy.output_reserved:
        raise FixedCompactionFixtureError('summary_output_exceeds_original_allowance')
    return Response(text=text)
