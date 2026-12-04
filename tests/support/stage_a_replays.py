"""Replay helpers for the stage A recorded originals (S1b, S2, Flash)."""
import json
import re
from pathlib import Path

from tests.support.component_drafts import model_product_slots
from tests.support.publication_runtime import expand_answer_references
from tests.support import turn_script as ts


DESCRIBE_CALL = 'call_24e858f536be4cd7aebcd835'  # the describe_dataset call whose detail S1b/S2 read


def upload_and_detail(script, request, call_id, arguments):
    """Rebind the original upload ticket and the one describe receipt detail the prefix reads."""
    if str(arguments.get('source', '')).startswith('upload:'):
        return {**arguments, 'source': script.ticket}
    if str(arguments.get('path', '')).startswith('tool_outputs/'):
        describe, = [message for message in request['messages']
                     if message.get('role') == 'tool' and message.get('tool_call_id') == DESCRIBE_CALL]
        path, = re.findall(r'tool_outputs/result-[\w-]+_detail\.json', describe['content'])
        return {**arguments, 'path': path}
    return None


def recorded(source, upto=None, rebind=upload_and_detail):
    rows = source['llm_outputs'][:upto]
    return [ts.Calls([{'id': call['id'], 'name': call['name'], 'arguments': call['arguments']} for call in row['tool_calls']],
                     row['content'] or '', rebind=rebind) for row in rows]


def archived_author(script, sid, archived_answer, candidate):
    """Use producer/field identities as the bridge from the archived draft's slots to today's."""
    from data_agent.agent.publication.answer_references import build_reference_catalog, reference_slots
    prepared = json.loads(candidate['raw_draft'])
    markdown = prepared['submission_trace']['raw_arguments']
    stored = archived_answer['source_snapshot']
    catalog = build_reference_catalog(stored['claims'], requirements=stored['requirements'])
    old = {slot: catalog[ref] for slot, ref in reference_slots(catalog).items()}

    def identity(row):
        target = row['target']
        return json.dumps([target.get('tool'), target.get('business_product'), row['scope'],
                           [basis['result_path'] for basis in row['basis_refs']]], sort_keys=True)

    def compose(view):
        loop = script.app.config['agent_manager'].get(sid)
        current = loop._publication_runtime.snapshot.as_dict()
        original_claims = {row['id']: identity(row) for row in stored['claims']}
        current_by_origin = {}
        for row in current['claims']:
            current_by_origin.setdefault(identity(row), []).append(row['id'])
        refs = expand_answer_references(view)
        replacements = {}
        for token in dict.fromkeys(re.findall(r'\bq[0-9a-f]{8,64}\b', markdown)):
            original = old.get(token)
            if not original or original.get('kind') != 'quantity':
                continue  # every unresolved reference keeps its original form
            mapped = current_by_origin.get(original_claims[original['claim_id']], ())
            matches = [slot for slot, ref in refs.items() if ref.get('claim_id') in mapped
                       and ref.get('kind') == original['kind'] and ref.get('path') == original['path']]
            if len(matches) == 1:
                replacements[token] = matches[0]
        markers = list(dict.fromkeys(re.findall(r'\[\[product:([^\]]+)\]\]', markdown)))
        archived_products = [part['ref'] for section in prepared['sections'] for part in section['parts']
                             if part['kind'] == 'claim']
        slots = model_product_slots(view)
        for slot, ref in zip(markers, archived_products):
            mapped = current_by_origin.get(original_claims[ref], ())
            matches = [key for key, row in slots.items() if row['ref'] in mapped]
            if len(matches) == 1:
                replacements[slot] = matches[0]
        assert set(markers) <= replacements.keys()
        for old_slot, new_slot in replacements.items():
            script.rebindings.append({'field': 'author_reference', 'original': old_slot, 'replay': new_slot})
        return re.sub(r'\b(?:q[0-9a-f]{8,64}|product_\d+)\b',
                      lambda match: replacements.get(match[0], match[0]), markdown)
    return compose


def s2_verdict(part, view):
    def handle(row, *, family, kind=None, parameter=None, statistic=None, x=None):
        key, = [key for key, value in row.get('correction_bindings', {}).items()
                if value['role'].get('family') == family
                and (kind is None or value['role'].get('kind') == kind)
                and (parameter is None or value['role'].get('parameter') == parameter)
                and (statistic is None or value['role'].get('statistic') == statistic)
                and (x is None or value['role'].get('x') == x)]
        return '{{' + key + '}}'

    text = part.get('text', '')
    if part['kind'] == 'request':
        return {'disposition': 'accept', 'reason': '拟合结论、模型比较、计算方法、限制及后续分析已交付。'}
    if text.startswith('# 拟合结论'):
        fixed = '# 拟合结论：在所比三族中幂律拟合最好'
    elif text.startswith('- x ='):
        fixed = ('横轴是注册后的天数，留存率按小数口径拟合。幂律最大绝对残差为 '
                 + handle(part, family='power', statistic='max_abs_residual')
                 + '。幂律第 1 天拟合值为 ' + handle(part, family='power', kind='fit_prediction', x=1) + '。')
    elif text.startswith('| 曲线族 |'):
        fixed = ('幂律在所比三族中拟合最好。对数族在观测窗口末端给出负估计。'
                 '指数族公式系数 a 为 ' + handle(part, family='exponential', parameter='a') + '，其首日拟合偏低。')
    elif text.startswith('- 数据：'):
        fixed = ('按注册日划分同期群，各留存天数按日新增人数加权。'
                 '拟合按排除零值的配置运行。源数据未声明零值语义，成熟度仍待核。')
    else:
        return {'disposition': 'accept'}
    return {'disposition': 'fix', 'fixed_text': fixed}


def s2_source():
    source = json.loads(ts.original('samples/project-S2.json'))
    attachment, = source['files']
    return source, attachment


FLASH_FILE = Path('reference/test_doc/游戏B留存.xlsx')
FLASH_SHA = '63f72f645b34f2ca5456871fabd2a2785d2cf14c5a8ae147d344e85d2f5cbbe0'


def flash_question():
    return ts.original('flash/prompt.txt').decode().strip()


def flash_chunks(count):
    return [json.loads(ts.original(f'{index:04d}-response.json')) for index in range(1, count + 1)]


def flash_rebind(script, request, call_id, arguments):
    if str(arguments.get('source', '')).startswith('upload:'):
        return {**arguments, 'source': script.ticket}
    if str(arguments.get('path', '')).startswith('tool_outputs/'):
        # The original reads address three offsets of the run_python receipt detail.
        run = script.app.config['agent_manager'].get('stage_a_flash')
        receipt, = [row for row in run.context.analysis_state.tool_receipts if row['tool_name'] == 'run_python']
        detail = receipt['detail_ref']
        assert arguments['path'] == 'tool_outputs/result-2d04df7c7079-c531d23cfdda_detail.json'
        return {**arguments, 'path': detail['path'], 'expected_sha256': detail['sha256'].removeprefix('sha256:')}
    return None


def recorded_flash(count):
    return [ts.Chunks(chunks, rebind=flash_rebind) for chunks in flash_chunks(count)]
