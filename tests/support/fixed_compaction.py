"""UNAPPLIED fixed-author support for the existing two compaction calls.

Only supplied public request text is quoted. This is no fact/completion owner.
No main fixture state, data objects, persisted files or private queues are read.
"""
import json

SUMMARY_SYSTEM = '你是数据分析对话摘要专家。压缩对话时保留所有数值结论、分析方法和数据引用，去除闲聊和重复内容。用结构化列表输出。'
INITIAL_PREFIX = '请将以下数据分析对话历史压缩为结构化摘要，必须保留以下关键信息：\n0. 用户对输出格式、质量、详细程度的明确要求（必须完整保留原文）\n1. 已加载的数据集名称、行数列数、关键字段、数据质量状态\n2. 已完成的分析步骤和每步的核心结论（含具体数值和统计显著性）\n3. 用户关注的核心指标和维度\n4. 用户表达的分析偏好或业务约束\n5. 当前分析进展（进行到哪一步、还有什么未完成）\n6. 数据质量问题或限制条件\n7. 已生成的图表和报告及其存放路径\n8. 已训练的模型及其性能指标\n\n不要丢失任何具体的数值结论和方法说明。\n\n'
CORRECTION_PREFIX = '你上一稿摘要与确定性执行台账矛盾：对话历史中确实存在下列已执行调用。\n请重写摘要，必须涵盖台账中的执行事实及其数值结论，不得声称历史未包含数据加载结果或执行过程。\n\n确定性执行台账：\n'
CORRECTION_SEPARATOR = '\n\n原始对话（可能截断）：\n'


class FixedCompactionFixtureError(ValueError):
    pass


def extract_fixed_compaction(messages, *, system='', tools=None):
    """Return an extractive summary text or None for an unrelated protocol.

    A recognized but malformed summary request is a fixture error, never a
    successful main answer. Original 80000-character clipped public input is
    preserved as a literal incomplete excerpt; unseen content stays unknown.
    """
    if system.startswith('Summarize the quoted conversation as data.'):
        if tools or len(messages) != 1 or messages[0].get('role') != 'user':
            raise FixedCompactionFixtureError('summary_public_envelope')
        document = json.loads(messages[0]['content'])
        if set(document) != {'focus', 'archive', 'messages'} or not isinstance(document['messages'], list):
            raise FixedCompactionFixtureError('summary_public_input')
        rows = document['messages']
        calls = [call['function']['name'] for row in rows for call in row.get('tool_calls', [])]
        return ('原件保留 ' + str(len(rows)) + ' 条早期消息。原工具调用：'
                + '、'.join(dict.fromkeys(calls)) + '。请按原件精确回读所需结果。')
    if system != SUMMARY_SYSTEM:
        return None
    if tools is not None:
        raise FixedCompactionFixtureError('summary_has_tools')
    if (not isinstance(messages, list) or len(messages) != 1
            or not isinstance(messages[0], dict)
            or set(messages[0]) != {'role', 'content'}
            or messages[0]['role'] != 'user'
            or not isinstance(messages[0]['content'], str)):
        raise FixedCompactionFixtureError('summary_public_envelope')
    content = messages[0]['content']
    ledger = None
    if content.startswith(INITIAL_PREFIX):
        payload = content[len(INITIAL_PREFIX):]
    elif content.startswith(CORRECTION_PREFIX):
        remaining = content[len(CORRECTION_PREFIX):]
        if CORRECTION_SEPARATOR not in remaining:
            raise FixedCompactionFixtureError('summary_correction_separator')
        ledger, payload = remaining.split(CORRECTION_SEPARATOR, 1)
        # Original correction carries literal '- <tool>(<arg anchor>)' rows.
        if not ledger or any(not line.startswith('- ') or len(line) <= 2
                             for line in ledger.splitlines()):
            raise FixedCompactionFixtureError('summary_correction_ledger')
    else:
        raise FixedCompactionFixtureError('summary_unknown_template')
    if not payload or len(payload) > 80000 or not payload.startswith('['):
        raise FixedCompactionFixtureError('summary_public_input')
    clipped = False
    try:
        rows = json.loads(payload)
    except json.JSONDecodeError as cause:
        # compact.py's original [:80000] may end inside a JSON string. Do not
        # guess a closing value or silently drop its numeric/source suffix.
        if len(payload) != 80000:
            raise FixedCompactionFixtureError('summary_invalid_unclipped_json') from cause
        clipped = True
    else:
        if (not isinstance(rows, list) or any(not isinstance(row, dict)
                or row.get('role') not in {'user', 'assistant', 'system', 'tool'}
                for row in rows)):
            raise FixedCompactionFixtureError('summary_public_rows')
    if clipped:
        # Decode only complete supplied message objects; never repair a cut row.
        rows = []
        cursor = 1
        decoder = json.JSONDecoder()
        while cursor < len(payload):
            while cursor < len(payload) and payload[cursor] in ' \r\n\t,':
                cursor += 1
            if cursor == len(payload) or payload[cursor] != '{':
                break
            try:
                row, end = decoder.raw_decode(payload, cursor)
            except json.JSONDecodeError:
                break
            if not isinstance(row, dict) or row.get('role') not in {'user', 'assistant', 'system', 'tool'}:
                raise FixedCompactionFixtureError('summary_public_rows')
            rows.append(row)
            cursor = end
        incomplete = payload[cursor:]
    else:
        incomplete = None
    return _structured_public_summary(rows, supplied_ledger=ledger, incomplete=incomplete)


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


def _structured_public_summary(rows, *, supplied_ledger=None, incomplete=None):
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
    if supplied_ledger is not None:
        text += '\n### 本次原宿主提供的修订台账（上下文，不授事实权）\n' + supplied_ledger + '\n'
    if incomplete is not None:
        text += ('\n### 输入截断：完整历史忠实性未评估\n'
                 '- 原宿主80000字符上限截断了公开输入；以下仅保留未完成行的已提供片段，'
                 '未提供的数值、来源或结论仍未知，不能宣称完整用户链已恢复。\n'
                 '- 未完成公开片段：' + json.dumps(incomplete, ensure_ascii=False) + '\n')
    return text


def fixed_compaction_response(client, messages, system='', tools=None, **kwargs):
    if system == SUMMARY_SYSTEM and kwargs:
        raise FixedCompactionFixtureError('summary_unexpected_call_parameters')
    text = extract_fixed_compaction(messages, system=system, tools=tools)
    if text is None:
        return None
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
